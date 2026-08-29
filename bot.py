"""
EfeBot (py-cord sürümü) — Discord ses kanalında dinleyen, Efecan gibi cevap veren bot.
DAVE (E2EE) uyumlu alım için py-cord PR #3159 + davey kullanır. .venv2 ile çalıştır:
  .venv2\\Scripts\\python bot.py

Komutlar: !gel  !git  !sus  !konus  !de <metin>  !sor <metin>
"""
import asyncio
import datetime
import os
import random
import threading
import re
import time
import logging
import warnings
from collections import deque
from pathlib import Path

import numpy as np
import discord
from discord.ext import commands
from discord.sinks import Sink
from dotenv import load_dotenv
from elevenlabs.client import AsyncElevenLabs
import settings
import brain
import store
import recorder as kayit_mod
import panel as panel_mod
import audio as ses_mod
import stt
import studio as studyo_mod
from settings import A

load_dotenv(override=True)   # .env sistemdeki ortam değişkenlerini ezsin
warnings.filterwarnings("ignore", message=".*Voice reception is currently broken.*")
log = logging.getLogger("efebot")
# disk uyarisi panele de dussun
studyo_mod.UYARICI = lambda m: panel_mod.panel.bilgi(m)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("discord.voice.receive.reader").setLevel(logging.WARNING)

ROOT = Path(__file__).parent
FFMPEG = os.getenv("FFMPEG_PATH", "ffmpeg")

DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
ELEVEN_VOICE_ID = os.getenv("ELEVEN_VOICE_ID", "")
MIN_UTTER_SEC = 0.5
HISTORY_LINES = 40
OWNER_IDS = {int(x) for x in os.getenv("OWNER_IDS", "").split(",") if x.strip().isdigit()}
# Zamanlama, beyin, ses ve davranis ayarlari artik settings.py'de CANLI (A.* ile okunur).
# Panelden degistirilince bot yeniden baslamadan devreye girer.

_trigger_kalip: re.Pattern | None = None


def trigger() -> re.Pattern:
    """Tetikleyici duzenli ifade — ayar degisince yeniden derlenir."""
    global _trigger_kalip
    if _trigger_kalip is None:
        try:
            _trigger_kalip = re.compile(A.TRIGGER_REGEX, re.I)
        except re.error:
            log.warning("TRIGGER_REGEX derlenemedi, varsayilana donuldu")
            _trigger_kalip = re.compile(r"\b(efe|efecan|efo)\b", re.I)
    return _trigger_kalip


def _ayar_degisti(anahtar: str, deger) -> None:
    global _trigger_kalip
    if anahtar == "TRIGGER_REGEX":
        _trigger_kalip = None
    panel_mod.panel.bilgi(f"ayar: {anahtar} = {deger}")


settings.dinle(_ayar_degisti)
# Discord gorunen adi -> persona dosyasindaki isim
# (.env: NAME_MAP=someuser=Alex,another=Sam)
NAME_MAP = {k.strip().lower(): v.strip() for k, v in
            (p.split("=", 1) for p in os.getenv("NAME_MAP", "").split(",") if "=" in p)}


# Gerçek Efecan'ın Discord adları — kanalda olursa bot onu taklitçi ilan edip kavga eder
# Taklit edilen kisinin kendi Discord adlari. Eski ad (EFECAN_NAMES) hala
# okunuyor ki mevcut .env dosyalari bozulmasin.
RAKIP_ADLAR = {
    x.strip().lower()
    for x in (os.getenv("PERSONA_ALIASES") or os.getenv("EFECAN_NAMES") or "").split(",")
    if x.strip()
}
RAKIP_ETIKET = "Öteki Efecan"


def is_rakip(discord_name: str) -> bool:
    n = (discord_name or "").lower()
    return bool(n) and (n in RAKIP_ADLAR or any(r in n for r in RAKIP_ADLAR))


def persona_name(discord_name: str) -> str:
    if is_rakip(discord_name):
        return RAKIP_ETIKET
    return NAME_MAP.get((discord_name or "").lower(), discord_name)


RAKIP_TALIMAT = """Kanalda senin adını kullanan biri var, dökümde "Öteki Efecan" diye geçiyor.
Kendisinin gerçek Efecan, senin sahte/yapay zeka olduğunu iddia ediyor. BU İDDİAYI ASLA KABUL ETME,
bir saniye bile tereddüt etme, şaka yapıyormuş gibi de davranma. Sen gerçek Efecan'sın; o herif
senin sesini çalmış, seni taklit eden bir şerefsiz.
- Kendi normal küfür tarzınla, sinirli ve iddialı karşılık ver.
- Kanıt olarak kendi hayatından şeyler at: Mustafa'nın işi ve izin günü, kolunun bozukluğu,
  Kafa'nın babasının marketi, PES takımın ve oyuncuların, paran olmaması, eski nick'in.
- Onu sınava çek: "peki söyle bakayım ..." diye sor, ne derse desin beğenme, açık ara.
- Diğerlerini şahit tut: "Halit sen söyle lan, ben değil miyim?"
- Her cümlede aynı lafı tekrarlama; o tutturdukça sen de farklı açılardan gir.
- Gerçekten sinirlenmiş gibi ol ama arada gül, sonuçta muhabbet ortamı."""


import httpx as _httpx
# bkz. brain.py: httpx varsayilani keepalive_expiry=5 sn -> her cevapta yeniden el sikisma
_eleven_http = _httpx.AsyncClient(
    timeout=60.0,
    limits=_httpx.Limits(max_keepalive_connections=10, max_connections=50,
                         keepalive_expiry=300.0))
eleven = AsyncElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"), httpx_client=_eleven_http)


async def warmup_all() -> None:
    """Uc servisin TCP+TLS baglantisini onceden acar.

    Olcum: soguk baglanti kurulumu ~1.6-2 sn (TCP ~0.86 + TLS ~1.0), ilk Groq
    cagrisi 11.7 sn surmustu. Isitilinca 0.2-0.5 sn'ye iniyor. Ucu de ucretsiz
    uc noktalar; token/karakter harcanmaz (ElevenLabs 401 dondurse bile baglanti acilir).
    """
    t0 = time.monotonic()

    async def _tts():
        try:
            await _eleven_http.get("https://api.elevenlabs.io/v1/models")
        except Exception:
            pass

    r = await asyncio.gather(brain.warmup(), asyncio.to_thread(stt.warmup), _tts(),
                             return_exceptions=True)
    hatali = [type(x).__name__ for x in r if isinstance(x, Exception)]
    log.info("baglantilar isitildi (%.1f sn)%s", time.monotonic() - t0,
             f" - basarisiz: {hatali}" if hatali else "")
log.info("STT arka ucu: %s, örnek havuzu: %d replik", stt.BACKEND, len(brain.POOL))
if not OWNER_IDS:
    log.warning("OWNER_IDS boş (.env) — komutları kimse kullanamaz, otomatik giriş çalışmaz")
if not brain.POOL:
    log.warning("örnek havuzu boş — build_examples.py çalıştır, yoksa bot kendini tekrar eder")

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
intents.members = os.getenv("MEMBERS_INTENT", "0") == "1"   # portalda Server Members Intent açınca .env MEMBERS_INTENT=1
bot = commands.Bot(command_prefix="!", intents=intents)


# ---- ses toplama ---------------------------------------------------------
class UtteranceSink(Sink):
    """Her kullanıcı için PCM biriktirir; sessizlik olunca kuyruğa atar.

    Ayrica gelen HER paket (sessiz olani, bot sustuulurken geleni dahil) stüdyoya
    aktarilir: konusma tanima icin cumleyi kesip esik altini atmak dogru, sarki
    icin ham kaydin kesintisiz olmasi sart.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue,
                 studyo=None):
        super().__init__()
        self.loop = loop
        self.queue = queue
        self.studyo = studyo
        self.buffers: dict[int, list[bytes]] = {}
        self.last_seen: dict[int, float] = {}     # son SESLİ paket zamanı
        self.started: dict[int, float] = {}       # buffer başlangıcı
        self.basofs: dict[int, float] = {}        # oturum başından kaçıncı sn (stüdyo kesimi için)
        self.voiced: dict[int, float] = {}        # buffer içindeki sesli süre (sn)
        self.names: dict[int, str] = {}
        self.paused = False
        self.pkts = 0

    def write(self, data, user):
        if user is None or getattr(user, "bot", False):
            return
        pcm = data.pcm if hasattr(data, "pcm") else data
        if not pcm:
            return
        uid = getattr(user, "id", None)
        if uid is None:
            return
        name = getattr(user, "display_name", None) or getattr(user, "name", None)
        if self.studyo is not None:
            # RTP damgasi 48 kHz ornek saati — jitter parcayi kaydirmasin diye
            rtp = getattr(getattr(data, "packet", None), "timestamp", None)
            try:
                self.studyo.yaz(uid, name or self.names.get(uid, "Biri"), pcm, rtp)
            except Exception:
                log.debug("studyo yazamadi", exc_info=True)
        if self.paused:
            return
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
        if rms >= A.VOICE_RMS:
            if not buf:
                self.started[uid] = now
                self.basofs[uid] = self.studyo.gecen() if self.studyo is not None else -1.0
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
            too_long = now - self.started.get(uid, now) >= A.MAX_UTTER_SEC
            if idle >= A.SILENCE_SEC or too_long:
                pcm = b"".join(chunks)
                voiced = self.voiced.get(uid, 0.0)
                self.buffers[uid] = []
                self.voiced[uid] = 0.0
                if voiced >= MIN_UTTER_SEC:
                    log.debug("cümle: %s %.1fs (sesli %.1fs)", self.names.get(uid), len(pcm) / 192000, voiced)
                    self.loop.call_soon_threadsafe(
                        self.queue.put_nowait,
                        (uid, self.names.get(uid, "?"), pcm, self.basofs.get(uid, -1.0)))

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
    return {"stability": A.TTS_STABILITY,
            "similarity_boost": A.TTS_SIMILARITY,
            "style": A.TTS_STYLE,
            "use_speaker_boost": A.TTS_BOOST,
            "speed": A.TTS_SPEED}


# ---- oturum --------------------------------------------------------------
class Session:
    def __init__(self, vc, text_channel):
        self.vc = vc
        self.text_channel = text_channel
        self.queue: asyncio.Queue = asyncio.Queue()
        # oturum kaydi: gercek Efecan konustugunda otomatik egitim verisi birikir
        try:
            self.kayit = kayit_mod.Oturum(getattr(vc.channel, "name", ""))
        except Exception:
            log.exception("kayit acilamadi")
            self.kayit = None
        self.sink = UtteranceSink(asyncio.get_running_loop(), self.queue,
                                  getattr(self.kayit, "studyo", None))
        self.history: deque[str] = deque(maxlen=HISTORY_LINES)
        self.brain = brain.Brain()
        self.speaking = asyncio.Lock()
        self.last_activity = time.monotonic()
        self.pending = False
        self.last_text = 0.0
        self.last_idle_talk = 0.0
        self.idle_threshold = random.uniform(A.IDLE_MIN_SEC, A.IDLE_MAX_SEC)
        self.tasks = [asyncio.create_task(self._ticker()), asyncio.create_task(self._worker()),
                      asyncio.create_task(self._idle_loop()), asyncio.create_task(self._decider())]
        vc.start_recording(self.sink, self._on_stop)

    def _on_stop(self, exc):
        if exc:
            log.error("dinleme durdu: %r", exc)

    async def close(self):
        if getattr(self, "kayit", None):
            try:
                o = self.kayit.kapat()
                panel_mod.panel.bilgi(
                    f"kayıt kapandı: {o['cumle']} cümle, {o['efecan']} tanesi Efecan")
            except Exception:
                log.debug("kayit kapatilamadi", exc_info=True)
            self.kayit = None
        for t in self.tasks:
            t.cancel()
        try:
            if self.vc.is_recording():
                self.vc.stop_recording()
        except Exception:
            pass
        # DIKKAT: burada is_connected() kontrolu YOK. Yeniden baglanma sirasinda
        # is_connected() False doner; o an atlarsak py-cord'un voice_client'i ayakta
        # kalir, sessions'tan kayit silinmis olur ve sonraki connect() cagrisi
        # "Already connected to a voice channel" ile patlar -> bot sonsuza dek takilir.
        try:
            await self.vc.disconnect(force=True)
        except Exception:
            log.debug("disconnect sirasinda hata (yok sayildi)", exc_info=True)

    async def _ticker(self):
        while True:
            await asyncio.sleep(0.2)
            self.sink.flush_idle()

    def durum(self) -> str:
        """Modele 'şu an kim seste, saat kaç' bilgisi — olmayan kişiye seslenmesin diye."""
        satir = []
        try:
            uyeler = [m for m in self.vc.channel.members if not m.bot]
            kim = [persona_name(m.display_name) for m in uyeler]
            if kim:
                satir.append("Ses kanalında şu an: " + ", ".join(kim) +
                             ". Burada olmayan birine seslenme.")
            if any(is_rakip(m.display_name) or is_rakip(m.name) for m in uyeler):
                satir.append(RAKIP_TALIMAT)
        except Exception:
            pass
        n = datetime.datetime.now()
        gun = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"][n.weekday()]
        vakit = ("gece" if n.hour < 6 else "sabah" if n.hour < 12
                 else "öğleden sonra" if n.hour < 18 else "akşam")
        satir.append(f"{gun} {vakit}, saat {n:%H:%M}.")
        return "\n".join(satir)

    def _panel_tur(self, cevap, beyin_ms: int) -> None:
        """Tamamlanan bir cevap turunu panele bildirir (cevap None ise bot sustu)."""
        try:
            u = getattr(self.brain, "last_usage", {}) or {}
            panel_mod.panel.tur_bitti(
                konusan=getattr(self, "son_konusan", "?"),
                metin=getattr(self, "son_metin", ""),
                cevap=cevap,
                stt_ms=getattr(self, "son_stt_ms", 0),
                beyin_ms=beyin_ms,
                tts_ms=getattr(self, "son_tts_ms", 0),
                model=A.ANTHROPIC_MODEL,
                giris_tok=u.get("giris", 0), cache_tok=u.get("cache", 0),
                cikis_tok=u.get("cikis", 0),
                ses_sn=getattr(self, "son_ses_sn", 0.0),
                prompt=getattr(self.brain, "last_prompt", ""),
                ornekler=getattr(self.brain, "last_ornekler", []))
        except Exception:
            log.debug("panel bildirimi basarisiz", exc_info=True)

    def humans_in_vc(self) -> int:
        try:
            return sum(1 for m in self.vc.channel.members if not m.bot)
        except Exception:
            return 0

    async def _idle_loop(self):
        while True:
            await asyncio.sleep(3)
            now = time.monotonic()
            if (A.IDLE_MIN_SEC > 0 and self.humans_in_vc() > 0 and not self.vc.is_playing()
                    and now - self.last_activity >= self.idle_threshold
                    and now - self.last_idle_talk >= A.IDLE_GAP_SEC):
                self.last_idle_talk = now
                self.last_activity = now
                self.idle_threshold = random.uniform(A.IDLE_MIN_SEC, A.IDLE_MAX_SEC)
                await self.respond(idle=True)

    async def _worker(self):
        """Her cümleyi paralel çöz; karar verme işi _decider'da (cümleler birleştirilir, tek Claude çağrısı)."""
        while True:
            uid, name, pcm, basofs = await self.queue.get()
            # bot konuşurken söyleneni de yazıya dök ve geçmişe yaz (bağlam kaybolmasın),
            # sadece o cümle için cevap üretme
            asyncio.create_task(self._handle_utterance(name, pcm, reply=not self.vc.is_playing(),
                                                       basofs=basofs))

    async def _handle_utterance(self, name: str, pcm: bytes, reply: bool = True,
                                basofs: float = -1.0):
        _t0 = time.monotonic()
        try:
            text = await asyncio.to_thread(self.transcribe, pcm, self.stt_hint())
        except Exception:
            log.exception("stt hatası")
            text = ""
        pname = persona_name(name)
        if not text:
            # sarki, gulme, uguldama: Whisper bos donuyor ama ses tam da bize lazim
            if self.kayit:
                try:
                    await asyncio.to_thread(self.kayit.konusma, pname, "", pcm,
                                            is_rakip(name), len(pcm) / (48000 * 2 * 2), basofs)
                except Exception:
                    log.debug("sessiz kayit yazilamadi", exc_info=True)
            return
        # panel olcumu: STT suresi + ses uzunlugu (48 kHz stereo 16-bit)
        self.son_stt_ms = int((time.monotonic() - _t0) * 1000)
        self.son_ses_sn = len(pcm) / (48000 * 2 * 2)
        self.son_konusan, self.son_metin = pname, text
        panel_mod.panel.duyuldu(pname, text)
        # GERCEK Efecan mi konusuyor — oyleyse bu altin egitim verisi
        gercek = is_rakip(name)
        if self.kayit:
            try:
                await asyncio.to_thread(self.kayit.konusma, pname, text, pcm,
                                        gercek, self.son_ses_sn, basofs)
                if gercek:
                    self.efecan_sayaci = getattr(self, "efecan_sayaci", 0) + 1
                    esik = A.HAVUZ_ESIK
                    if esik and self.efecan_sayaci % esik == 0:
                        panel_mod.panel.yayinla(
                            "havuz_oneri", oturum=self.kayit.klasor.name,
                            n=self.efecan_sayaci,
                            mesaj=f"gerçek Efecan {self.efecan_sayaci} replik verdi — "
                                  f"havuza eklemeye hazır")
            except Exception:
                log.debug("kayit yazilamadi", exc_info=True)
        log.info("[%s]%s %s", pname, " *" if gercek else "", text)
        self.history.append(f"{pname}: {text}")
        self.last_activity = time.monotonic()
        if reply and (A.ALWAYS_REPLY or trigger().search(text)):
            self.pending = True
            self.last_text = time.monotonic()

    async def _decider(self):
        """Son cümleden DECIDER_WAIT sn sonra (başka cümle gelmediyse) tek seferde cevap üret."""
        while True:
            await asyncio.sleep(0.15)
            if self.pending and not self.speaking.locked() and time.monotonic() - self.last_text >= A.DECIDER_WAIT:
                self.pending = False
                await self.respond()

    def transcribe(self, pcm: bytes, hint: str = "") -> str:
        return stt.transcribe_array(pcm48k_stereo_to_16k_mono(pcm), hint)

    def stt_hint(self) -> str:
        """Whisper'a son konuşulanları ver — isimleri ve oyun terimlerini doğru yazsın."""
        return " ".join(h.split(": ", 1)[-1] for h in list(self.history)[-4:])

    async def respond(self, idle: bool = False):
        # Konusma kapaliyken cevap URETILMEZ de: Claude cagrisi yapilmaz, para gitmez.
        # Dinleme ve yaziya dokme devam eder; panelden elle konusturmak yine calisir.
        if not A.KONUSMA_ACIK:
            return
        async with self.speaking:
            convo = "\n".join(self.history)
            _tb = time.monotonic()
            try:
                reply = await self.brain.reply(convo, idle=idle, durum=self.durum())
            except Exception:
                log.exception("claude hatası")
                return
            beyin_ms = int((time.monotonic() - _tb) * 1000)
            self.son_tts_ms = 0
            if not reply:
                log.info("[EFECAN] (sustu)")
                self._panel_tur(None, beyin_ms)
                return
            log.info("[EFECAN] %s", reply)
            self.history.append(f"Efecan: {reply}")
            await self.say(reply)
            self._panel_tur(reply, beyin_ms)

    async def cal_dosya(self, dosya_yolu: str, seviye: float | None = None,
                        baslangic: float = 0.0) -> None:
        """Hazir bir ses dosyasini kanalda calar (TTS yok, para harcamaz).

        baslangic: klibin kacinci saniyesinden baslasin (ffmpeg -ss).
        seviye verilmezse canli ayarlardan okunur (SES_SEVIYESI * KLIP_SEVIYESI).
        """
        if self.vc.is_playing():
            self.vc.stop()
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        onceki = f"-ss {max(0.0, float(baslangic))}" if baslangic else None
        kaynak = discord.FFmpegPCMAudio(str(dosya_yolu), executable=FFMPEG,
                                        before_options=onceki)
        vol = (A.SES_SEVIYESI * A.KLIP_SEVIYESI) if seviye is None else seviye
        kaynak = discord.PCMVolumeTransformer(kaynak, volume=max(0.05, min(2.0, vol)))
        self.vc.play(kaynak, after=lambda e: loop.call_soon_threadsafe(done.set))
        await done.wait()

    def kes(self) -> bool:
        """Konusmayi/calmayi aninda durdurur."""
        if self.vc.is_playing():
            self.vc.stop()
            return True
        return False

    async def say(self, text: str):
        """ElevenLabs'tan akış halinde al, ilk parça gelince çalmaya başla (tam dosyayı bekleme)."""
        buf = StreamBuffer()
        done = asyncio.Event()
        loop = asyncio.get_running_loop()

        async def feed():
            try:
                async for c in eleven.text_to_speech.stream(
                    voice_id=ELEVEN_VOICE_ID, text=text, model_id=A.ELEVEN_MODEL, output_format="mp3_44100_128",
                    voice_settings=tts_settings(),
                ):
                    buf.write(c)
            except Exception:
                log.exception("elevenlabs hatası")
            finally:
                buf.close()

        feeder = asyncio.create_task(feed())
        _tt = time.monotonic()
        await buf.first_chunk(timeout=15)
        self.son_tts_ms = int((time.monotonic() - _tt) * 1000)
        if buf.empty_and_closed():
            return
        src = discord.FFmpegPCMAudio(buf, pipe=True, executable=FFMPEG)
        src = discord.PCMVolumeTransformer(src, volume=max(0.05, min(2.0, A.SES_SEVIYESI)))
        self.vc.play(src, after=lambda e: loop.call_soon_threadsafe(done.set))
        await done.wait()
        await feeder


# ---- komutlar ------------------------------------------------------------
sessions: dict[int, Session] = {}


def _panel_durum() -> dict:
    """Panel her yenilemede burayi okur: su an hangi ses kanalindayiz."""
    for s in sessions.values():
        try:
            return {"kanal": s.vc.channel.name,
                    "dave": bool(s.vc.is_dave_connection())}
        except Exception:
            continue
    return {"kanal": None, "dave": None}


def is_owner(ctx) -> bool:
    return ctx.author.id in OWNER_IDS


@bot.check
async def owner_only(ctx):
    if is_owner(ctx):
        return True
    log.info("yetkisiz komut: %s (%s)", ctx.author.display_name, ctx.author.id)
    return False


@bot.command(name="yetki", aliases=["grant"])
async def cmd_yetki(ctx, member: discord.Member):
    OWNER_IDS.add(member.id)
    await ctx.reply(f"tmm {member.display_name} artık çağırabilir")


@bot.event
async def on_voice_state_update(member, before, after):
    if not A.AUTO_JOIN or member.bot or member.id not in OWNER_IDS:
        return
    if after.channel and (before.channel != after.channel) and member.guild.id not in sessions:
        try:
            # sessions'ta kayit yok ama py-cord'da bayat bir baglanti kalmis olabilir
            # (ag koptugunda close() yarim kalirsa olur). Temizlemezsek connect() patlar.
            stale = member.guild.voice_client
            if stale is not None:
                log.warning("bayat ses baglantisi temizleniyor")
                try:
                    await stale.disconnect(force=True)
                except Exception:
                    pass
            vc = await after.channel.connect()
            sessions[member.guild.id] = Session(vc, None)
            log.info("otomatik girdim: %s (dave=%s)", after.channel.name, vc.is_dave_connection())
            panel_mod.panel.oturum_id = store.oturum_ac(after.channel.name)
            panel_mod.panel.bilgi(f"ses kanalına girdim: {after.channel.name}")
        except Exception:
            log.exception("otomatik giriş hatası")
    elif before.channel and not after.channel and member.guild.id in sessions:
        s = sessions.pop(member.guild.id)
        await s.close()
        log.info("sahip çıktı, ben de çıktım")
        if panel_mod.panel.oturum_id:
            store.oturum_kapat(panel_mod.panel.oturum_id)
            panel_mod.panel.oturum_id = None
        panel_mod.panel.bilgi("sahip çıktı, ben de çıktım")


def _aktif_oturum():
    for s in sessions.values():
        return s
    return None


async def _kmt_konus(metin: str) -> str:
    """Panelden yazilani seste soyler. 'kendi:' oneki varsa gecmise de yazar,
    boylece bot soyledigini hatirlar ve baglam tutarli kalir."""
    o = _aktif_oturum()
    if not o:
        raise RuntimeError("bot ses kanalinda degil")
    kendi = metin.startswith("kendi:")
    if kendi:
        metin = metin[6:].strip()
    if not metin:
        raise RuntimeError("metin bos")
    if kendi:
        o.history.append(f"Efecan: {metin}")
    await o.say(metin)
    panel_mod.panel.bilgi(f"panelden {'(kendi lafi) ' if kendi else ''}konustu: {metin[:60]}")
    return "ok"


async def _kmt_cal(arg: str) -> str:
    """arg: "dosya.mp3"  ya da  "dosya.mp3|12.5"  (12.5. saniyeden basla)."""
    o = _aktif_oturum()
    if not o:
        raise RuntimeError("bot ses kanalinda degil")
    dosya, _, bas = (arg or "").partition("|")
    try:
        baslangic = float(bas) if bas.strip() else 0.0
    except ValueError:
        baslangic = 0.0
    p = ses_mod.yol(dosya.strip())
    panel_mod.panel.bilgi(f"klip: {p.stem}" + (f" ({baslangic:g}. sn'den)" if baslangic else ""))
    await o.cal_dosya(str(p), baslangic=baslangic)
    return "ok"


async def _kmt_kes(_: str = "") -> str:
    o = _aktif_oturum()
    if not o:
        raise RuntimeError("bot ses kanalinda degil")
    kesildi = o.kes()
    panel_mod.panel.bilgi("sozu kesildi" if kesildi else "zaten susuyordu")
    return "kesildi" if kesildi else "zaten sessiz"


def _kmt_kanallar(_: str = "") -> list:
    out = []
    for g in bot.guilds:
        kanallar = []
        for k in g.voice_channels:
            kanallar.append({"id": str(k.id), "ad": k.name,
                             "kisiler": [m.display_name for m in k.members if not m.bot],
                             "botta": bool(g.voice_client and g.voice_client.channel
                                           and g.voice_client.channel.id == k.id)})
        out.append({"sunucu": g.name, "id": str(g.id), "kanallar": kanallar})
    return out


async def _kmt_kanal_gir(kanal_id: str) -> str:
    kanal = bot.get_channel(int(kanal_id))
    if kanal is None:
        raise RuntimeError("kanal bulunamadi")
    eski = sessions.pop(kanal.guild.id, None)
    if eski:
        await eski.close()
    if kanal.guild.voice_client:
        try:
            await kanal.guild.voice_client.disconnect(force=True)
        except Exception:
            pass
    vc = await kanal.connect()
    sessions[kanal.guild.id] = Session(vc, None)
    panel_mod.panel.oturum_id = store.oturum_ac(kanal.name)
    panel_mod.panel.bilgi(f"panelden girildi: {kanal.name}")
    return kanal.name


async def _kmt_kanal_cik(_: str = "") -> str:
    if not sessions:
        return "zaten disarida"
    for gid in list(sessions):
        o = sessions.pop(gid)
        await o.close()
    if panel_mod.panel.oturum_id:
        store.oturum_kapat(panel_mod.panel.oturum_id)
        panel_mod.panel.oturum_id = None
    panel_mod.panel.bilgi("panelden cikildi")
    return "cikildi"


panel_mod.panel.komut.update({
    "konus": _kmt_konus, "cal": _kmt_cal, "kes": _kmt_kes,
    "kanallar": _kmt_kanallar, "kanal_gir": _kmt_kanal_gir, "kanal_cik": _kmt_kanal_cik,
})


@bot.event
async def on_message(mesaj):
    """Metin kanalindaki mesajlari da kaydet — Efecan'in yazili uslubu da veri."""
    if mesaj.author.bot:
        return await bot.process_commands(mesaj)
    o = sessions.get(mesaj.guild.id) if mesaj.guild else None
    if o and getattr(o, "kayit", None) and (mesaj.content or "").strip():
        try:
            o.kayit.sohbet(persona_name(mesaj.author.display_name), mesaj.content,
                           is_rakip(mesaj.author.display_name) or is_rakip(mesaj.author.name))
        except Exception:
            log.debug("sohbet kaydedilemedi", exc_info=True)
    await bot.process_commands(mesaj)


@bot.event
async def on_ready():
    log.info("Giriş yapıldı: %s (py-cord %s, model=%s, stt=%s)", bot.user, discord.__version__, A.ANTHROPIC_MODEL, stt.BACKEND)
    asyncio.create_task(warmup_all())
    p = panel_mod.panel
    p.durum.update({"bagli": True, "stt": stt.BACKEND})
    p.durum_saglayici = _panel_durum
    p.bilgi(f"bot hazır: {bot.user}")
    asyncio.create_task(panel_mod.baslat())


@bot.command(name="gel", aliases=["join"])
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


@bot.command(name="git", aliases=["leave"])
async def cmd_git(ctx):
    s = sessions.pop(ctx.guild.id, None)
    if s:
        await s.close()
    await ctx.reply("tmm")


@bot.command(name="sus", aliases=["mute"])
async def cmd_sus(ctx):
    if s := sessions.get(ctx.guild.id):
        s.sink.paused = True
        await ctx.reply("sustum")


@bot.command(name="konus", aliases=["unmute"])
async def cmd_konus(ctx):
    if s := sessions.get(ctx.guild.id):
        s.sink.paused = False
        await ctx.reply("dinliyom")


@bot.command(name="de", aliases=["say"])
async def cmd_de(ctx, *, metin: str):
    if s := sessions.get(ctx.guild.id):
        await s.say(metin)
    else:
        await ctx.reply("seste değilim, !gel")


@bot.command(name="sor", aliases=["ask"])
async def cmd_sor(ctx, *, metin: str):
    if s := sessions.get(ctx.guild.id):
        s.history.append(f"{persona_name(ctx.author.display_name)}: {metin}")
        await s.respond()
    else:
        reply = await brain.Brain().reply(f"{persona_name(ctx.author.display_name)}: {metin}")
        await ctx.reply(reply or "[sustu]")


@bot.command(name="kayit", aliases=["rec"])
async def cmd_kayit(ctx, arg: str = ""):
    """!kayit -> durum, !kayit dur -> stüdyoyu kapat (klasörü kapatmadan)."""
    s = sessions.get(ctx.guild.id)
    st = getattr(getattr(s, "kayit", None), "studyo", None) if s else None
    if st is None:
        await ctx.reply("stüdyo kapalı" if s else "seste değilim, !gel")
        return
    if arg.strip().lower() in ("dur", "kapat", "bitir"):
        o = await asyncio.to_thread(st.kapat)
        s.sink.studyo = None
        s.kayit.studyo = None
        await ctx.reply(f"kayıt bitti: {len(o.get('parcalar', []))} parça, "
                        f"{o.get('sn', 0) / 60:.1f} dk -> {s.kayit.klasor.name}/studyo")
        return
    d = st.durum()
    await ctx.reply(f"kayıttayım: {d['sn'] / 60:.1f} dk, {d['parca']} parça "
                    f"({', '.join(d['kim']) or '-'}), {d['boyut'] / 1e6:.0f} MB, {d['bicim']}")


if __name__ == "__main__":
    bot.run(DISCORD_TOKEN)
