"""
EfeBot (py-cord sürümü) — Discord ses kanalında dinleyen, Efecan gibi cevap veren bot.
DAVE (E2EE) uyumlu alım için py-cord PR #3159 + davey kullanır. .venv2 ile çalıştır:
  .venv2\\Scripts\\python bot2.py

Komutlar: !gel  !git  !sus  !konus  !de <metin>  !sor <metin>
"""
import asyncio
import os
import random
import threading
import re
import time
import tempfile
import logging
import warnings
from collections import deque
from pathlib import Path

import numpy as np
import discord
from discord.ext import commands
from discord.sinks import Sink
from dotenv import load_dotenv
from anthropic import AsyncAnthropic
from elevenlabs.client import AsyncElevenLabs
import stt

load_dotenv()
warnings.filterwarnings("ignore", message=".*Voice reception is currently broken.*")
log = logging.getLogger("efebot")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("discord.voice.receive.reader").setLevel(logging.WARNING)

ROOT = Path(__file__).parent
FFMPEG = os.getenv("FFMPEG_PATH", "ffmpeg")

DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")
ELEVEN_VOICE_ID = os.getenv("ELEVEN_VOICE_ID", "")
ELEVEN_MODEL = os.getenv("ELEVEN_MODEL", "eleven_flash_v2_5")
SILENCE_SEC = float(os.getenv("SILENCE_SEC", "0.9"))
MIN_UTTER_SEC = 0.5
MAX_UTTER_SEC = float(os.getenv("MAX_UTTER_SEC", "14"))   # bundan uzun olursa zorla kes
VOICE_RMS = float(os.getenv("VOICE_RMS", "0.012"))        # bu eşiğin altı sessizlik/gürültü sayılır (0-1)
TRIGGER = re.compile(os.getenv("TRIGGER_REGEX", r"\b(efe|efecan|efo|efeci[gğ]im)\b"), re.I)
ALWAYS_REPLY = os.getenv("ALWAYS_REPLY", "1") == "1"   # 1 = her cümlede Claude karar verir (adı geçmese de kendine söylendiyse cevap verir)
HISTORY_LINES = 40
OWNER_IDS = {int(x) for x in os.getenv("OWNER_IDS", "1230960253051342880").split(",") if x.strip().isdigit()}
AUTO_JOIN = os.getenv("AUTO_JOIN", "1") == "1"
IDLE_MIN = float(os.getenv("IDLE_MIN_SEC", "45"))     # en az bu kadar sessizlik olunca kendiliğinden konuşabilir
IDLE_MAX = float(os.getenv("IDLE_MAX_SEC", "90"))     # rastgele eşik üst sınırı
IDLE_GAP = float(os.getenv("IDLE_GAP_SEC", "150"))    # iki kendiliğinden laf arası en az bu kadar
# Discord görünen adı -> Efecan'ın bildiği isim (.env: NAME_MAP=MentaList=Halit,efe=Kafa,so_mustafa=Mustafa)
NAME_MAP = {k.strip().lower(): v.strip() for k, v in
            (p.split("=", 1) for p in os.getenv("NAME_MAP", "MentaList=Halit,efe=Kafa,so_mustafa=Mustafa").split(",") if "=" in p)}


def persona_name(discord_name: str) -> str:
    return NAME_MAP.get((discord_name or "").lower(), discord_name)

def load_persona() -> str:
    p = (ROOT / "persona" / "efecan.md").read_text(encoding="utf-8")
    ex = ROOT / "persona" / "ornekler.md"
    if ex.exists():
        p += "\n\n" + ex.read_text(encoding="utf-8")
    return p


PERSONA = load_persona()
EFFORT = os.getenv("CLAUDE_EFFORT", "low")   # low = düşünmeden hızlı/ucuz cevap; sohbet için yeterli

claude = AsyncAnthropic()
eleven = AsyncElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))
log.info("STT arka ucu: %s", stt.BACKEND)

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
intents.members = os.getenv("MEMBERS_INTENT", "0") == "1"   # portalda Server Members Intent açınca .env MEMBERS_INTENT=1
bot = commands.Bot(command_prefix="!", intents=intents)


# ---- ses toplama ---------------------------------------------------------
class UtteranceSink(Sink):
    """Her kullanıcı için PCM biriktirir; sessizlik olunca kuyruğa atar."""

    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue):
        super().__init__()
        self.loop = loop
        self.queue = queue
        self.buffers: dict[int, list[bytes]] = {}
        self.last_seen: dict[int, float] = {}     # son SESLİ paket zamanı
        self.started: dict[int, float] = {}       # buffer başlangıcı
        self.voiced: dict[int, float] = {}        # buffer içindeki sesli süre (sn)
        self.names: dict[int, str] = {}
        self.paused = False
        self.pkts = 0

    def write(self, data, user):
        if self.paused or user is None or getattr(user, "bot", False):
            return
        pcm = data.pcm if hasattr(data, "pcm") else data
        if not pcm:
            return
        uid = getattr(user, "id", None)
        if uid is None:
            return
        name = getattr(user, "display_name", None) or getattr(user, "name", None)
        if name:
            self.names[uid] = name
        elif uid not in self.names:
            self.names[uid] = "Biri"
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._resolve_name(uid)))
        self.pkts += 1
        if self.pkts == 1:
            log.info("ilk ses paketi geldi: %s, %d byte", self.names.get(uid), len(pcm))
        a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(a * a))) if len(a) else 0.0
        now = time.monotonic()
        buf = self.buffers.setdefault(uid, [])
        if rms >= VOICE_RMS:
            if not buf:
                self.started[uid] = now
                self.voiced[uid] = 0.0
            self.last_seen[uid] = now
            self.voiced[uid] = self.voiced.get(uid, 0.0) + len(a) / (48000 * 2)
            buf.append(pcm)
        elif buf:
            buf.append(pcm)   # konuşma arası kısa boşlukları koru

    async def _resolve_name(self, uid: int):
        try:
            guild = self.vc.guild if self.vc else None
            m = guild.get_member(uid) if guild else None
            if m is None and guild is not None:
                m = await guild.fetch_member(uid)
            if m is None:
                m = await bot.fetch_user(uid)
            self.names[uid] = m.display_name
            log.info("isim çözüldü: %s -> %s", uid, m.display_name)
        except Exception as e:
            log.warning("isim çözülemedi %s: %s", uid, e)

    def flush_idle(self):
        now = time.monotonic()
        for uid, chunks in list(self.buffers.items()):
            if not chunks:
                continue
            idle = now - self.last_seen.get(uid, now)
            too_long = now - self.started.get(uid, now) >= MAX_UTTER_SEC
            if idle >= SILENCE_SEC or too_long:
                pcm = b"".join(chunks)
                voiced = self.voiced.get(uid, 0.0)
                self.buffers[uid] = []
                self.voiced[uid] = 0.0
                if voiced >= MIN_UTTER_SEC:
                    log.debug("cümle: %s %.1fs (sesli %.1fs)", self.names.get(uid), len(pcm) / 192000, voiced)
                    self.loop.call_soon_threadsafe(self.queue.put_nowait, (uid, self.names.get(uid, "?"), pcm))

    def cleanup(self):
        self.buffers.clear()


def pcm48k_stereo_to_16k_mono(pcm: bytes) -> np.ndarray:
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if len(a) % 2:
        a = a[:-1]
    a = a.reshape(-1, 2).mean(axis=1)
    n = len(a) - len(a) % 3
    a = a[:n].reshape(-1, 3).mean(axis=1)
    return a.astype(np.float32)


class StreamBuffer:
    """ffmpeg'in stdin'ine akan, bloklayan okuma yapan basit tampon."""

    def __init__(self):
        self._chunks = []
        self._pos = 0
        self._closed = False
        self._cv = threading.Condition()
        self._first = asyncio.Event()
        self._loop = asyncio.get_running_loop()

    def write(self, data: bytes):
        with self._cv:
            self._chunks.append(data)
            self._cv.notify_all()
        if not self._first.is_set():
            self._loop.call_soon_threadsafe(self._first.set)

    def close(self):
        with self._cv:
            self._closed = True
            self._cv.notify_all()
        self._loop.call_soon_threadsafe(self._first.set)

    async def first_chunk(self, timeout: float):
        try:
            await asyncio.wait_for(self._first.wait(), timeout)
        except asyncio.TimeoutError:
            pass

    def empty_and_closed(self) -> bool:
        return self._closed and not self._chunks

    def read(self, n: int = -1) -> bytes:
        with self._cv:
            while not self._chunks and not self._closed:
                self._cv.wait(timeout=0.5)
            if not self._chunks:
                return b""
            data = self._chunks.pop(0)
            return data


def tts_settings() -> dict:
    return {"stability": float(os.getenv("TTS_STABILITY", "1.0")),
            "similarity_boost": float(os.getenv("TTS_SIMILARITY", "1.0")),
            "style": float(os.getenv("TTS_STYLE", "0.0")),
            "use_speaker_boost": os.getenv("TTS_BOOST", "1") == "1",
            "speed": float(os.getenv("TTS_SPEED", "1.0"))}


# ---- oturum --------------------------------------------------------------
class Session:
    def __init__(self, vc, text_channel):
        self.vc = vc
        self.text_channel = text_channel
        self.queue: asyncio.Queue = asyncio.Queue()
        self.sink = UtteranceSink(asyncio.get_running_loop(), self.queue)
        self.history: deque[str] = deque(maxlen=HISTORY_LINES)
        self.speaking = asyncio.Lock()
        self.last_activity = time.monotonic()
        self.pending = False
        self.last_text = 0.0
        self.last_idle_talk = 0.0
        self.idle_threshold = random.uniform(IDLE_MIN, IDLE_MAX)
        self.tasks = [asyncio.create_task(self._ticker()), asyncio.create_task(self._worker()),
                      asyncio.create_task(self._idle_loop()), asyncio.create_task(self._decider())]
        vc.start_recording(self.sink, self._on_stop)

    def _on_stop(self, exc):
        if exc:
            log.error("dinleme durdu: %r", exc)

    async def close(self):
        for t in self.tasks:
            t.cancel()
        try:
            if self.vc.is_recording():
                self.vc.stop_recording()
        except Exception:
            pass
        if self.vc.is_connected():
            await self.vc.disconnect(force=True)

    async def _ticker(self):
        while True:
            await asyncio.sleep(0.2)
            self.sink.flush_idle()

    def humans_in_vc(self) -> int:
        try:
            return sum(1 for m in self.vc.channel.members if not m.bot)
        except Exception:
            return 0

    async def _idle_loop(self):
        while True:
            await asyncio.sleep(3)
            now = time.monotonic()
            if (IDLE_MIN > 0 and self.humans_in_vc() > 0 and not self.vc.is_playing()
                    and now - self.last_activity >= self.idle_threshold
                    and now - self.last_idle_talk >= IDLE_GAP):
                self.last_idle_talk = now
                self.last_activity = now
                self.idle_threshold = random.uniform(IDLE_MIN, IDLE_MAX)
                await self.respond(idle=True)

    async def _worker(self):
        """Her cümleyi paralel çöz; karar verme işi _decider'da (cümleler birleştirilir, tek Claude çağrısı)."""
        while True:
            uid, name, pcm = await self.queue.get()
            if self.vc.is_playing():
                continue
            asyncio.create_task(self._handle_utterance(name, pcm))

    async def _handle_utterance(self, name: str, pcm: bytes):
        try:
            text = await asyncio.to_thread(self.transcribe, pcm)
        except Exception:
            log.exception("stt hatası")
            return
        if not text:
            return
        pname = persona_name(name)
        log.info("[%s] %s", pname, text)
        self.history.append(f"{pname}: {text}")
        self.last_activity = time.monotonic()
        if ALWAYS_REPLY or TRIGGER.search(text):
            self.pending = True
            self.last_text = time.monotonic()

    async def _decider(self):
        """Yeni cümle geldikten 0.5 sn sonra (başka cümle gelmediyse) tek seferde cevap üret."""
        while True:
            await asyncio.sleep(0.15)
            if self.pending and not self.speaking.locked() and time.monotonic() - self.last_text >= 0.5:
                self.pending = False
                await self.respond()

    def transcribe(self, pcm: bytes) -> str:
        return stt.transcribe_array(pcm48k_stereo_to_16k_mono(pcm))

    async def respond(self):
        async with self.speaking:
            convo = "\n".join(self.history)
            try:
                reply = await ask_claude(convo)
            except Exception:
                log.exception("claude hatası")
                return
            if not reply:
                log.info("[EFECAN] (sustu)")
                return
            log.info("[EFECAN] %s", reply)
            self.history.append(f"Efecan: {reply}")
            await self.say(reply)

    async def say(self, text: str):
        """ElevenLabs'tan akış halinde al, ilk parça gelince çalmaya başla (tam dosyayı bekleme)."""
        buf = StreamBuffer()
        done = asyncio.Event()
        loop = asyncio.get_running_loop()

        async def feed():
            try:
                async for c in eleven.text_to_speech.stream(
                    voice_id=ELEVEN_VOICE_ID, text=text, model_id=ELEVEN_MODEL, output_format="mp3_44100_128",
                    voice_settings=tts_settings(),
                ):
                    buf.write(c)
            except Exception:
                log.exception("elevenlabs hatası")
            finally:
                buf.close()

        feeder = asyncio.create_task(feed())
        await buf.first_chunk(timeout=15)
        if buf.empty_and_closed():
            return
        src = discord.FFmpegPCMAudio(buf, pipe=True, executable=FFMPEG)
        self.vc.play(src, after=lambda e: loop.call_soon_threadsafe(done.set))
        await done.wait()
        await feeder


SYS_SUFFIX = (
    "\n\nKullanıcı mesajı ses kanalının canlı dökümüdür ve 'Efecan:' ile biter. Sen o satırı doldurursun: "
    "sadece Efecan'ın o an ağzından çıkacak sözü yaz (1-2 cümle, seslendirilecek). Başka hiçbir şey yazma. Susacaksan [SUS]."
)


async def ask_claude(conversation: str) -> str:
    msg = await claude.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=400,
        output_config={"effort": EFFORT},
        system=[{"type": "text", "text": PERSONA + SYS_SUFFIX, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": conversation + "\nEfecan:"}],
    )
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    text = text.split("\n")[0].strip().strip('"')
    text = re.sub(r"^\s*efecan\s*:\s*", "", text, flags=re.I).strip()
    return "" if "[SUS]" in text.upper() else text


async def tts(text: str) -> bytes:
    if not ELEVEN_VOICE_ID:
        raise RuntimeError("ELEVEN_VOICE_ID ayarlı değil (.env)")
    chunks = []
    async for c in eleven.text_to_speech.convert(
        voice_id=ELEVEN_VOICE_ID, text=text, model_id=ELEVEN_MODEL, output_format="mp3_44100_128",
        voice_settings={"stability": float(os.getenv("TTS_STABILITY", "1.0")), "similarity_boost": float(os.getenv("TTS_SIMILARITY", "1.0")), "style": float(os.getenv("TTS_STYLE", "0.0")), "use_speaker_boost": os.getenv("TTS_BOOST", "1") == "1", "speed": float(os.getenv("TTS_SPEED", "1.0"))},
    ):
        chunks.append(c)
    return b"".join(chunks)


# ---- komutlar ------------------------------------------------------------
sessions: dict[int, Session] = {}


def is_owner(ctx) -> bool:
    return ctx.author.id in OWNER_IDS


@bot.check
async def owner_only(ctx):
    if is_owner(ctx):
        return True
    log.info("yetkisiz komut: %s (%s)", ctx.author.display_name, ctx.author.id)
    return False


@bot.command(name="yetki")
async def cmd_yetki(ctx, member: discord.Member):
    OWNER_IDS.add(member.id)
    await ctx.reply(f"tmm {member.display_name} artık çağırabilir")


@bot.event
async def on_voice_state_update(member, before, after):
    if not AUTO_JOIN or member.bot or member.id not in OWNER_IDS:
        return
    if after.channel and (before.channel != after.channel) and member.guild.id not in sessions:
        try:
            vc = await after.channel.connect()
            sessions[member.guild.id] = Session(vc, None)
            log.info("otomatik girdim: %s (dave=%s)", after.channel.name, vc.is_dave_connection())
        except Exception:
            log.exception("otomatik giriş hatası")
    elif before.channel and not after.channel and member.guild.id in sessions:
        s = sessions.pop(member.guild.id)
        await s.close()
        log.info("sahip çıktı, ben de çıktım")


@bot.event
async def on_ready():
    log.info("Giriş yapıldı: %s (py-cord %s, model=%s, stt=%s)", bot.user, discord.__version__, ANTHROPIC_MODEL, stt.BACKEND)


@bot.command(name="gel")
async def cmd_gel(ctx):
    if not ctx.author.voice or not ctx.author.voice.channel:
        return await ctx.reply("önce sese gir la")
    if ctx.guild.id in sessions:
        await sessions[ctx.guild.id].close()
    vc = await ctx.author.voice.channel.connect()
    sessions[ctx.guild.id] = Session(vc, ctx.channel)
    st = getattr(vc, "_connection", None) or getattr(vc, "ws", None)
    dave = getattr(vc, "is_dave_connection", lambda: "?")()
    log.info("VC bağlandı: dave=%s mode=%s", dave, getattr(st, "mode", "?"))
    await ctx.reply(f"geldim (dave={dave})")


@bot.command(name="git")
async def cmd_git(ctx):
    s = sessions.pop(ctx.guild.id, None)
    if s:
        await s.close()
    await ctx.reply("tmm")


@bot.command(name="sus")
async def cmd_sus(ctx):
    if s := sessions.get(ctx.guild.id):
        s.sink.paused = True
        await ctx.reply("sustum")


@bot.command(name="konus")
async def cmd_konus(ctx):
    if s := sessions.get(ctx.guild.id):
        s.sink.paused = False
        await ctx.reply("dinliyom")


@bot.command(name="de")
async def cmd_de(ctx, *, metin: str):
    if s := sessions.get(ctx.guild.id):
        await s.say(metin)
    else:
        await ctx.reply("seste değilim, !gel")


@bot.command(name="sor")
async def cmd_sor(ctx, *, metin: str):
    if s := sessions.get(ctx.guild.id):
        s.history.append(f"{persona_name(ctx.author.display_name)}: {metin}")
        await s.respond()
    else:
        reply = await ask_claude(f"{persona_name(ctx.author.display_name)}: {metin}")
        await ctx.reply(reply or "[sustu]")


if __name__ == "__main__":
    bot.run(DISCORD_TOKEN)
