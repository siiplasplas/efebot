"""
EfeBot — Discord ses kanalında dinleyen, Efecan gibi cevap veren bot.

Akış: VC sesi (kullanıcı başına) -> sessizlik algılama -> faster-whisper -> Claude (persona) -> ElevenLabs -> VC'de çal
Komutlar (text kanalında):
  !gel      -> senin bulunduğun ses kanalına girer ve dinlemeye başlar
  !git      -> ayrılır
  !sus / !konus -> dinlemeyi duraklat / devam
  !de <metin>    -> metni direkt Efecan sesiyle söyler (test)
  !sor <metin>   -> yazılı soruyu Efecan olarak cevaplar ve seslendirir (test)
"""
import asyncio
import io
import os
import re
import time
import tempfile
import logging
from collections import deque
from pathlib import Path

import numpy as np
import discord
from discord.ext import commands, voice_recv
from dotenv import load_dotenv
from anthropic import AsyncAnthropic
from elevenlabs.client import AsyncElevenLabs
import stt

load_dotenv()
log = logging.getLogger("efebot")

# ---- voice_recv yaması: bozuk bir opus paketi dinleme thread'ini öldürmesin ----
from discord.ext.voice_recv import opus as _vr_opus
from discord.opus import Decoder as _OpusDecoder, OpusError as _OpusError

_orig_decode_packet = _vr_opus.PacketDecoder._decode_packet


def _safe_decode_packet(self, packet):
    try:
        return _orig_decode_packet(self, packet)
    except _OpusError as e:
        logging.getLogger("efebot").warning("opus paketi atlandı (%s), decoder sıfırlandı", e)
        self._decoder = _OpusDecoder()
        silence = b"\x00" * (_OpusDecoder.SAMPLES_PER_FRAME * _OpusDecoder.CHANNELS * 2)
        return packet, silence


_vr_opus.PacketDecoder._decode_packet = _safe_decode_packet
logging.getLogger("discord.ext.voice_recv.reader").setLevel(logging.CRITICAL)  # CryptoError spam'i sustur
logging.getLogger("discord.ext.voice_recv.rtp").setLevel(logging.WARNING)     # rtcp spam'i sustur
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

ROOT = Path(__file__).parent
FFMPEG = os.getenv("FFMPEG_PATH", "ffmpeg")

# ---- ayarlar -------------------------------------------------------------
DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")
ELEVEN_VOICE_ID = os.getenv("ELEVEN_VOICE_ID", "")
ELEVEN_MODEL = os.getenv("ELEVEN_MODEL", "eleven_flash_v2_5")
SILENCE_SEC = float(os.getenv("SILENCE_SEC", "0.9"))        # bu kadar sessizlik = cümle bitti
MIN_UTTER_SEC = 0.5                                           # bundan kısa sesleri at
TRIGGER = re.compile(os.getenv("TRIGGER_REGEX", r"\b(efe|efecan|efo|efeci[gğ]im)\b"), re.I)
ALWAYS_REPLY = os.getenv("ALWAYS_REPLY", "0") == "1"        # 1 = ismi geçmese de cevap ver
HISTORY_LINES = 40

PERSONA = (ROOT / "persona" / "efecan.md").read_text(encoding="utf-8")

# ---- istemciler ----------------------------------------------------------
claude = AsyncAnthropic()
eleven = AsyncElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))
log.info("STT arka ucu: %s", stt.BACKEND)

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
bot = commands.Bot(command_prefix="!", intents=intents)


# ---- ses toplama ---------------------------------------------------------
class UtteranceSink(voice_recv.AudioSink):
    """Her kullanıcı için PCM biriktirir; sessizlik olunca kuyruğa atar."""

    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue):
        super().__init__()
        self.loop = loop
        self.queue = queue
        self.buffers: dict[int, list[bytes]] = {}
        self.last_seen: dict[int, float] = {}
        self.names: dict[int, str] = {}
        self.paused = False

    def wants_opus(self) -> bool:
        return False  # decode edilmiş 48kHz stereo s16le PCM istiyoruz

    def write(self, user, data: voice_recv.VoiceData):
        if self.paused or user is None or user.bot:
            return
        self.buffers.setdefault(user.id, []).append(data.pcm)
        self.last_seen[user.id] = time.monotonic()
        self.names[user.id] = user.display_name

    def flush_idle(self):
        """Sessizliğe düşmüş kullanıcıların buffer'ını kuyruğa gönder."""
        now = time.monotonic()
        for uid, chunks in list(self.buffers.items()):
            if chunks and now - self.last_seen.get(uid, now) >= SILENCE_SEC:
                pcm = b"".join(chunks)
                self.buffers[uid] = []
                dur = len(pcm) / (48000 * 2 * 2)
                if dur >= MIN_UTTER_SEC:
                    self.loop.call_soon_threadsafe(self.queue.put_nowait, (uid, self.names.get(uid, "?"), pcm))

    def cleanup(self):
        self.buffers.clear()


def pcm48k_stereo_to_16k_mono(pcm: bytes) -> np.ndarray:
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    a = a.reshape(-1, 2).mean(axis=1)             # mono
    n = len(a) - len(a) % 3
    a = a[:n].reshape(-1, 3).mean(axis=1)         # 48k -> 16k (basit decimation)
    return a.astype(np.float32)


# ---- oturum --------------------------------------------------------------
class Session:
    def __init__(self, vc: voice_recv.VoiceRecvClient, text_channel: discord.abc.Messageable):
        self.vc = vc
        self.text_channel = text_channel
        self.queue: asyncio.Queue = asyncio.Queue()
        self.sink = UtteranceSink(asyncio.get_running_loop(), self.queue)
        self.history: deque[str] = deque(maxlen=HISTORY_LINES)
        self.speaking = asyncio.Lock()
        self.tasks = [
            asyncio.create_task(self._ticker()),
            asyncio.create_task(self._worker()),
        ]
        vc.listen(self.sink)

    async def close(self):
        for t in self.tasks:
            t.cancel()
        if self.vc.is_connected():
            await self.vc.disconnect(force=True)

    async def _ticker(self):
        while True:
            await asyncio.sleep(0.2)
            self.sink.flush_idle()

    async def _worker(self):
        while True:
            uid, name, pcm = await self.queue.get()
            if self.vc.is_playing():
                continue  # bot konuşurken gelen sesleri yok say
            try:
                text = await asyncio.to_thread(self.transcribe, pcm)
            except Exception:
                log.exception("whisper hatası")
                continue
            if not text:
                continue
            log.info("[%s] %s", name, text)
            self.history.append(f"{name}: {text}")
            if ALWAYS_REPLY or TRIGGER.search(text):
                await self.respond()

    def transcribe(self, pcm: bytes) -> str:
        return stt.transcribe_array(pcm48k_stereo_to_16k_mono(pcm))

    async def respond(self, extra_user_text: str | None = None):
        async with self.speaking:
            convo = "\n".join(self.history)
            if extra_user_text:
                convo += f"\nHalit: {extra_user_text}"
            try:
                reply = await ask_claude(convo)
            except Exception:
                log.exception("claude hatası")
                return
            if not reply:
                return
            log.info("[EFECAN] %s", reply)
            self.history.append(f"Efecan: {reply}")
            await self.say(reply)

    async def say(self, text: str):
        try:
            audio = await tts(text)
        except Exception:
            log.exception("elevenlabs hatası")
            return
        path = Path(tempfile.gettempdir()) / f"efebot_{int(time.time()*1000)}.mp3"
        path.write_bytes(audio)
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        src = discord.FFmpegPCMAudio(str(path), executable=FFMPEG)
        self.vc.play(src, after=lambda e: loop.call_soon_threadsafe(done.set))
        await done.wait()
        try:
            path.unlink()
        except OSError:
            pass


async def ask_claude(conversation: str) -> str:
    msg = await claude.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=220,
        system=[{"type": "text", "text": PERSONA, "cache_control": {"type": "ephemeral"}}],
        messages=[{
            "role": "user",
            "content": (
                "Ses kanalındaki son konuşma (en eski üstte):\n\n"
                f"{conversation}\n\n"
                "Şimdi Efecan konuşuyor. SADECE Efecan'ın söyleyeceği sözü yaz, "
                "isim etiketi, tırnak veya açıklama yazma. Söyleyecek bir şeyi yoksa sadece [SUS] yaz."
            ),
        }],
    )
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    text = re.sub(r"^\s*efecan\s*:\s*", "", text, flags=re.I).strip().strip('"')
    return "" if "[SUS]" in text.upper() else text


async def tts(text: str) -> bytes:
    if not ELEVEN_VOICE_ID:
        raise RuntimeError("ELEVEN_VOICE_ID ayarlı değil (.env)")
    chunks = []
    async for c in eleven.text_to_speech.convert(
        voice_id=ELEVEN_VOICE_ID,
        text=text,
        model_id=ELEVEN_MODEL,
        output_format="mp3_44100_128",
        voice_settings={"stability": 0.45, "similarity_boost": 0.8, "style": 0.3, "use_speaker_boost": True},
    ):
        chunks.append(c)
    return b"".join(chunks)


# ---- komutlar ------------------------------------------------------------
sessions: dict[int, Session] = {}


@bot.event
async def on_ready():
    log.info("Giriş yapıldı: %s (model=%s, stt=%s)", bot.user, ANTHROPIC_MODEL, stt.BACKEND)


@bot.command(name="gel")
async def cmd_gel(ctx: commands.Context):
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.reply("önce sese gir la")
    if ctx.guild.id in sessions:
        await sessions[ctx.guild.id].close()
    vc = await ctx.author.voice.channel.connect(cls=voice_recv.VoiceRecvClient)
    sessions[ctx.guild.id] = Session(vc, ctx.channel)
    st = getattr(vc, "_connection", None)
    info = f"mode={getattr(st, 'mode', '?')} dave_ver={getattr(st, 'dave_protocol_version', '?')} downgraded={getattr(st, 'dave_downgraded', '?')}"
    log.info("VC bağlandı: %s", info)
    await ctx.reply(f"geldim ({info})")


@bot.command(name="git")
async def cmd_git(ctx: commands.Context):
    s = sessions.pop(ctx.guild.id, None)
    if s:
        await s.close()
    await ctx.reply("tmm")


@bot.command(name="sus")
async def cmd_sus(ctx: commands.Context):
    if s := sessions.get(ctx.guild.id):
        s.sink.paused = True
        await ctx.reply("sustum")


@bot.command(name="konus")
async def cmd_konus(ctx: commands.Context):
    if s := sessions.get(ctx.guild.id):
        s.sink.paused = False
        await ctx.reply("dinliyom")


@bot.command(name="de")
async def cmd_de(ctx: commands.Context, *, metin: str):
    if s := sessions.get(ctx.guild.id):
        await s.say(metin)
    else:
        await ctx.reply("seste değilim, !gel")


@bot.command(name="sor")
async def cmd_sor(ctx: commands.Context, *, metin: str):
    if s := sessions.get(ctx.guild.id):
        s.history.append(f"{ctx.author.display_name}: {metin}")
        await s.respond()
    else:
        reply = await ask_claude(f"{ctx.author.display_name}: {metin}")
        await ctx.reply(reply or "[sustu]")


if __name__ == "__main__":
    bot.run(DISCORD_TOKEN, log_handler=None)
