"""
EfeBot (py-cord sürümü) — Discord ses kanalında dinleyen, Efecan gibi cevap veren bot.
DAVE (E2EE) uyumlu alım için py-cord PR #3159 + davey kullanır. .venv2 ile çalıştır:
  .venv2\\Scripts\\python bot.py

Komutlar: !gel  !git  !sus  !konus  !de <metin>  !sor <metin>
"""
import asyncio
import collections
import json
import datetime
import io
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
import hafiza
import store
import recorder as kayit_mod
import panel as panel_mod
import audio as ses_mod
import stt
import studio as studyo_mod
import canli as canli_mod
from settings import A

load_dotenv(override=True)   # .env sistemdeki ortam değişkenlerini ezsin
warnings.filterwarnings("ignore", message=".*Voice reception is currently broken.*")
log = logging.getLogger("efebot")
# disk uyarisi panele de dussun
studyo_mod.UYARICI = lambda m: panel_mod.panel.bilgi(m)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("discord.voice.receive.reader").setLevel(logging.WARNING)

ROOT = Path(__file__).parent
FFMPEG = os.getenv("FFMPEG_PATH") or "ffmpeg"
ROOT_DIR = Path(__file__).resolve().parent

DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
ELEVEN_VOICE_ID = os.getenv("ELEVEN_VOICE_ID", "")
MIN_UTTER_SEC = 0.3
KISA_SESLI_SN = float(os.getenv("KISA_SESLI_SN", "0.8"))   # bundan kisa sesli parca devamini bekler
KISA_BEKLE_SN = float(os.getenv("KISA_BEKLE_SN", "0.8"))   # ne kadar fazladan beklenir
HISTORY_LINES = 40
OWNER_IDS = {int(x) for x in os.getenv("OWNER_IDS", "").split(",") if x.strip().isdigit()}
# Zamanlama, beyin, ses ve davranis ayarlari artik settings.py'de CANLI (A.* ile okunur).
# Panelden degistirilince bot yeniden baslamadan devreye girer.

_trigger_kalip: re.Pattern | None = None


def bozuk_duyulus(text: str) -> bool:
    """Iki STT okumasi birbirini hic tutmuyorsa satir guvenilmez (09.12: "Sibel'e ne dedin" / "Sirve lame oder adam")."""
    import difflib
    m = re.search(r"^(.*?)\s*\[başka duyuluş:\s*(.*?)\]\s*$", text, re.S)
    if not m:
        return False
    a, b = (re.sub(r"[^\w]", "", x.lower()) for x in m.groups())
    if not a or not b:
        return True
    if re.search(r"\b(aç\w*|kapat\w*|geç\w*|kıs\w*|çal\w*|kes|durdur|söyle\w*)\b", m.group(1), re.I):
        return False   # istek iceren satir atilmaz
    return difflib.SequenceMatcher(None, a, b).ratio() < 0.4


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
intents.message_content = os.getenv("MESSAGE_CONTENT", "0") == "1"   # portalda Message Content Intent acikse 1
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
        # konusma baslamadan onceki ~0.4 sn: "s", "f", "h" gibi kisik baslangiclar kesilmesin
        self.onceki: dict[int, collections.deque] = {}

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
        # paketler internette karisik sirayla gelebilir: RTP zaman damgasiyla sakla, flush'ta sirala
        rtp = getattr(getattr(data, "packet", None), "timestamp", None)
        self.sayac = getattr(self, "sayac", 0) + 1
        pcm = (rtp if isinstance(rtp, int) else None, self.sayac, pcm)
        buf = self.buffers.setdefault(uid, [])
        on = self.onceki.setdefault(uid, collections.deque(maxlen=20))
        if rms >= A.VOICE_RMS:
            if not buf:
                buf.extend(on)
                on.clear()
                self.started[uid] = now
                self.basofs[uid] = self.studyo.gecen() if self.studyo is not None else -1.0
                self.voiced[uid] = 0.0
            self.last_seen[uid] = now
            self.voiced[uid] = self.voiced.get(uid, 0.0) + len(a) / (48000 * 2)
            buf.append(pcm)
        elif buf:
            buf.append(pcm)   # konuşma arası kısa boşlukları koru
        else:
            on.append(pcm)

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
            # Kisa parcayi hemen gonderme, devami gelebilir: yarim cumle yaziya cevrilince bos ya da
            # saçma donuyor, birlesik hali dogru (10.12 test: "Cevap versenize"+"Bu benim" ->
            # birlesik "Cevap versene oğlum, ne dedim?"). Kisa parca icin esik KISA_BEKLE_SN uzar.
            esik = A.SILENCE_SEC + (KISA_BEKLE_SN if self.voiced.get(uid, 0.0) < KISA_SESLI_SN else 0.0)
            if idle >= esik or too_long:
                pcm = self._sirala(chunks)
                voiced = self.voiced.get(uid, 0.0)
                self.buffers[uid] = []
                self.voiced[uid] = 0.0
                if voiced >= MIN_UTTER_SEC:
                    log.debug("cümle: %s %.1fs (sesli %.1fs)", self.names.get(uid), len(pcm) / 192000, voiced)
                    self.loop.call_soon_threadsafe(
                        self.queue.put_nowait,
                        (uid, self.names.get(uid, "?"), pcm, self.basofs.get(uid, -1.0)))
                else:   # 10.12: kisa cumleler kayboluyordu, nerede kayboldugu gorunsun
                    log.info("kisa ses atlandi: %s %.1fs (sesli %.2fs)", self.names.get(uid), len(pcm) / 192000, voiced)

    def _sirala(self, chunks) -> bytes:
        """Paketleri RTP zaman damgasina gore siraya koyar, cift gelenleri atar."""
        damgali = [c for c in chunks if c[0] is not None]
        if len(damgali) < len(chunks) * 0.8:
            return b"".join(c[2] for c in sorted(chunks, key=lambda c: c[1]))
        ilk = damgali[0][0]
        anahtar = lambda c: ((c[0] - ilk + 2**31) % 2**32 - 2**31) if c[0] is not None else 0
        varis = [anahtar(c) for c in chunks if c[0] is not None]
        ters = sum(1 for i in range(1, len(varis)) if varis[i] < varis[i - 1])
        sirali, gorulen, cift = [], set(), 0
        for c in sorted(chunks, key=lambda c: (anahtar(c), c[1])):
            if c[0] is not None and c[0] in gorulen:
                cift += 1
                continue
            gorulen.add(c[0])
            sirali.append(c[2])
        boyutlar = collections.Counter(len(c[2]) for c in chunks)
        log.info("cumle paketleri: %d paket, %d sirasi karisik, %d cift, boyutlar %s",
                 len(chunks), ters, cift, dict(boyutlar.most_common(3)))
        return b"".join(sirali)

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
def calmayi_durdur(vc) -> None:
    """Sadece calmayi durdurur. Bu py-cord surumunde vc.stop() DINLEMEYI de kapatiyor
    (self._reader.stop()): sarki acinca/kesince bot sagirlasiyordu."""
    if vc._player:
        vc._player.stop()
    if vc._player_future:
        vc.loop.call_soon_threadsafe(vc._set_future_result_if_pending, vc._player_future, None)
    vc._player = None
    vc._player_future = None


class AkisSesi(discord.AudioSource):
    """Buyuyen 48 kHz mono s16 tampondan 20 ms'lik stereo kareler verir."""
    KARE = 1920  # 960 ornek * 2 bayt (mono)

    def __init__(self, volume: float = 1.0):
        self._buf = bytearray()
        self._pos = 0
        self._bitti = False
        self._cv = threading.Condition()
        self.volume = volume
        self._bitti_okundu = False

    def yaz(self, b: bytes):
        with self._cv:
            self._buf.extend(b)
            self._cv.notify_all()

    def bitir(self):
        with self._cv:
            self._bitti = True
            self._cv.notify_all()

    def bos_ve_bitti(self) -> bool:
        return self._bitti and not self._buf

    def tukendi(self) -> bool:
        return self._bitti_okundu

    def read(self) -> bytes:
        with self._cv:
            while len(self._buf) - self._pos < self.KARE and not self._bitti:
                self._cv.wait(0.5)
            parca = bytes(self._buf[self._pos:self._pos + self.KARE])
            self._pos += len(parca)
        if not parca:
            self._bitti_okundu = True
            return b""
        if len(parca) < self.KARE:
            parca += bytes(1) * (self.KARE - len(parca))
        a = np.frombuffer(parca, dtype=np.int16).astype(np.float32) * self.volume
        a = np.clip(a, -32768, 32767).astype(np.int16)
        return np.repeat(a, 2).tobytes()   # mono -> stereo

    def is_opus(self) -> bool:
        return False


class CanliCalar:
    """Realtime'dan gelen 24 kHz mono ses parcalarini kanalda aninda calar."""

    def __init__(self, oturum):
        self.o = oturum
        self.kaynak = None
        self._artik = b""
        self.t0 = 0.0

    def yaz(self, b: bytes):
        b = self._artik + b
        self._artik = b[len(b) - len(b) % 2:]
        b = b[: len(b) - len(b) % 2]
        if not b:
            return
        if self.kaynak is None:
            self.kaynak = AkisSesi(volume=max(0.05, min(2.0, A.SES_SEVIYESI)))
            vc = self.o.vc
            if vc.is_playing():
                calmayi_durdur(vc)
            vc.play(self.kaynak)
        self.kaynak.yaz(np.repeat(np.frombuffer(b, dtype=np.int16), 2).tobytes())   # 24k -> 48k mono

    async def bitir(self):
        k, self.kaynak, self._artik = self.kaynak, None, b""
        if k is None:
            return
        k.bitir()
        t = time.monotonic()
        while not k.tukendi() and time.monotonic() - t < 60:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.1)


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
        if os.getenv("CANLI", "0") == "1":
            # OpenAI Realtime: ses dogrudan modele gider, model sesle cevap verir (11.12)
            self.brain.canli = canli_mod.Canli()
            self.brain.canli_cal = CanliCalar(self)
            asyncio.get_running_loop().create_task(self._canli_isit())
        self.hafiza = hafiza.H
        self.speaking = asyncio.Lock()
        self.last_activity = time.monotonic()
        self.pending = False
        self.last_text = 0.0
        self.last_idle_talk = 0.0
        self.son_bot_konusma = time.monotonic()
        self.idle_threshold = random.uniform(A.IDLE_MIN_SEC, A.IDLE_MAX_SEC)
        self.tasks = [asyncio.create_task(self._ticker()), asyncio.create_task(self._worker()),
                      asyncio.create_task(self._idle_loop()), asyncio.create_task(self._decider()),
                      asyncio.create_task(self._selam())]
        vc.start_recording(self.sink, self._on_stop)

    async def _selam(self):
        """Sese girince kisa bir selam."""
        await asyncio.sleep(3.0)
        if getattr(self, "okuma", None):
            return
        try:   # uye onbellegi bos olabilir: ses durumlarindan say
            insan = len([u for u in self.vc.channel.voice_states if u != self.vc.guild.me.id])
        except Exception:
            insan = 1
        if insan == 0:
            log.info("selam: kanalda kimse yok")
            return
        metin = random.choice(["Napıyonuz beyler?", "Selam beyler, napıyonuz?", "Geldim beyler, napıyonuz?",
                               "Hayırdır beyler, napıyoruz?"])
        log.info("selam: %s", metin)
        await self.selam_soyle(metin)

    async def selam_soyle(self, metin: str):
        self.history.append(f"{brain.AD}: {metin}")
        try:
            async with self.speaking:
                await self.say(metin)
        except Exception:
            log.exception("selam soylenemedi")

    async def _canli_isit(self):
        try:
            await self.brain.canli.baglan()
        except Exception:
            log.exception("realtime on baglanti kurulamadi (ilk cevapta tekrar denenecek)")

    def _on_stop(self, exc):
        if exc:
            log.error("dinleme durdu: %r", exc)

    async def close(self):
        try:
            await asyncio.wait_for(self.hafiza.guncelle(brain.client), 20)
        except Exception:
            pass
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
        if getattr(self.brain, "canli", None):
            try:
                await self.brain.canli.kapat()
            except Exception:
                pass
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
            # uye onbellegi bos gelebiliyor: ses durumlarindan bul (09.12)
            ids = [u for u in self.vc.channel.voice_states if u != self.vc.guild.me.id]
            uyeler = [m for m in (self.vc.guild.get_member(u) for u in ids) if m and not m.bot]
            kim = [persona_name(m.display_name) for m in uyeler]
            if kim:
                satir.append("Ses kanalında şu an: " + ", ".join(kim) +
                             ". Burada olmayan birine seslenme.")
            if len(ids) == 1:
                satir.append("Kanalda senden başka TEK KİŞİ var: söylediği her şey sana söylenmiştir, cevap ver.")
            if any(is_rakip(m.display_name) or is_rakip(m.name) for m in uyeler):
                satir.append(RAKIP_TALIMAT)
        except Exception:
            pass
        try:
            satir.append("Sunucudaki ses kanalları: " + ", ".join(
                f"{c.name} ({len([u for u in c.voice_states if u != self.vc.guild.me.id])} kişi)"
                for c in self.vc.guild.voice_channels) + f". Sen şu an '{self.vc.channel.name}' kanalındasın.")
            if getattr(self, "sarki_caliyor", False):
                satir.append("Şu an senin açtığın bir şarkı çalıyor.")
        except Exception:
            pass
        hm = self.hafiza.metin()
        if hm:
            satir.append("# HAFIZAN\n" + hm)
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
            # uye onbellegi bos gelebiliyor (selamda da oldu): ses durumlarindan say
            return len([u for u in self.vc.channel.voice_states if u != self.vc.guild.me.id])
        except Exception:
            return 0

    async def _idle_loop(self):
        while True:
            await asyncio.sleep(3)
            now = time.monotonic()
            # arada sohbet acsin: millet surekli konusurken tam sessizlik olmuyor; bot uzun suredir
            # susuyorsa kisa bir duraklamada da lafa girer (09.12 istek)
            sohbet_ac = float(os.getenv("SOHBET_AC_SN", "300"))
            uzun_sustu = (sohbet_ac > 0 and now - self.son_bot_konusma >= sohbet_ac
                          and now - self.last_activity >= 6)
            if (A.IDLE_MIN_SEC > 0 and self.humans_in_vc() > 0 and not self.vc.is_playing()
                    and (now - self.last_activity >= self.idle_threshold or uzun_sustu)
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
            asyncio.create_task(self._handle_utterance(name, pcm, reply=not self.speaking.locked(),
                                                       basofs=basofs))

    async def _handle_utterance(self, name: str, pcm: bytes, reply: bool = True,
                                basofs: float = -1.0):
        _t0 = time.monotonic()
        if getattr(self, "okuma", None):
            try:
                await self._okuma_isle(name, pcm)
            except Exception:
                log.exception("okuma testi hatası")
            return
        # Onceki parcasi bos donduyse (cumle ortasinda duraksayinca bolunen kisa parca) bu parcanin
        # basina ekle: birlikte yaziya dokulunce anlasiliyor (10.12 canli: kisa cumleler kayboluyordu)
        bos = getattr(self, "_bos_parca", {}).pop(name, None)
        if bos and time.monotonic() - bos[0] <= 4.0:
            pcm = bos[1] + bytes(38400) + pcm   # araya 0,2 sn sessizlik (48 kHz stereo 16-bit)
            log.info("bos parca sonrakiyle birlestirildi: %s", persona_name(name))
        try:
            text = await asyncio.to_thread(self.transcribe, pcm, self.stt_hint())
        except Exception:
            log.exception("stt hatası")
            text = ""
        pname = persona_name(name)
        if not text:
            log.info("bos duyulus: %s %.1fs (sonraki parcayla denenecek)", pname, len(pcm) / 192000)
            if not hasattr(self, "_bos_parca"):
                self._bos_parca = {}
            self._bos_parca[name] = (time.monotonic(), pcm[-192000 * 4:])   # en fazla son 4 sn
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
        if re.search(r"okuma test", text, re.I):   # "asker okuma testi" -> yazi okuma testi baslar
            await self.okuma_baslat()
            return
        self.last_activity = time.monotonic()
        if bozuk_duyulus(text) and not (trigger().search(text) or re.search(r"\bbot\w*", text, re.I)):
            # iki STT okumasi birbirini tutmuyor ve bota hitap yok: saçma satiri beyne/hafizaya alma
            log.info("[bozuk, alinmadi] %s", text[:80])
            return
        self.history.append(f"{pname}: {text}")
        self.brain.canli_son_ses = (pname, pcm)
        self.hafiza.ekle(f"{pname}: {text}", brain.client)
        # bot konusurken gelen cumle ona hitap ediyorsa ("asker kapat") yine cevapla: decider
        # konusma bitince sirayla isler
        if reply or re.search(brain.ADRES, text, re.I):
            reply = True
        if reply and (A.ALWAYS_REPLY or trigger().search(text)):
            self.pending = True
            self.last_text = time.monotonic()

    async def _decider(self):
        """Son cümleden DECIDER_WAIT sn sonra (başka cümle gelmediyse) tek seferde cevap üret."""
        while True:
            await asyncio.sleep(0.15)
            if self.pending and not self.speaking.locked() and time.monotonic() - self.last_text >= A.DECIDER_WAIT:
                self.pending = False
                try:
                    await self.respond()
                except Exception:
                    log.exception("cevap hatası")

    # ---- OKUMA TESTI: sahibi ekrandaki cumleyi okur, ses + iki okuma dogru cumleyle kaydedilir ----
    async def okuma_baslat(self):
        p = Path(__file__).resolve().parent
        liste = [s.strip() for s in (p / "persona" / "okuma_cumleleri.txt").read_text(encoding="utf-8").splitlines()
                 if s.strip() and not s.startswith("#")]
        klasor = p / "kayitlar" / "okuma" / time.strftime("%Y%m%d_%H%M%S")
        klasor.mkdir(parents=True, exist_ok=True)
        self.okuma = {"liste": liste, "i": 0, "klasor": klasor, "kisi": os.getenv("OKUMA_KISI", "Mentalist")}
        await self._okuma_yaz("**OKUMA TESTİ** başladı. Her cümleyi normal sesinle bir kez oku. "
                              "Komutlar (tek kelime söyle): **tekrar** = son cümleyi baştan, **atla**, **bitir**.")
        await self._okuma_gonder()

    async def _okuma_yaz(self, metin: str):
        try:
            await self.vc.channel.send(metin)   # ses kanalinin kendi yazi sohbeti
        except Exception:
            if self.text_channel:
                await self.text_channel.send(metin)

    async def _okuma_gonder(self):
        o = self.okuma
        if o["i"] >= len(o["liste"]):
            await self._okuma_yaz(f"Bitti, {len(o['liste'])} cümle kaydedildi. Teşekkürler!")
            log.info("okuma testi bitti: %s", o["klasor"])
            self.okuma = None
            return
        await self._okuma_yaz(f"**{o['i'] + 1}/{len(o['liste'])}**  {o['liste'][o['i']]}")

    async def _okuma_isle(self, name: str, pcm: bytes):
        o = self.okuma
        if persona_name(name) != o["kisi"] or len(pcm) < 48000 * 4 * 0.5:   # baskasi ya da cok kisa ses
            return
        terim = self.stt_terimleri()
        ana, alt = await asyncio.gather(asyncio.to_thread(stt.transcribe_pcm48, pcm, terim, False),
                                        asyncio.to_thread(stt.transcribe_pcm48, pcm, None, False))
        komut = re.sub(r"[^\wçğıöşü]", "", (alt or ana).lower())
        if komut in ("bitir", "bitti"):
            await self._okuma_yaz("Test durdu.")
            self.okuma = None
            return
        if komut == "atla":
            o["i"] += 1
            return await self._okuma_gonder()
        if komut == "tekrar":
            o["i"] = max(0, o["i"] - 1)
            return await self._okuma_gonder()
        i, dogru = o["i"], o["liste"][o["i"]]
        a = np.frombuffer(pcm[: len(pcm) - len(pcm) % 4], dtype=np.int16).reshape(-1, 2).mean(axis=1).astype(np.int16)
        import wave
        with wave.open(str(o["klasor"] / f"{i + 1:03d}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000); w.writeframes(a.tobytes())
        with open(o["klasor"] / "sonuc.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"n": i + 1, "dogru": dogru, "ana": ana, "alt": alt, "terim": terim},
                               ensure_ascii=False) + "\n")
        await self._okuma_yaz(f"duydum: _{ana or '—'}_" + (f"  |  2. okuma: _{alt}_" if alt and alt != ana else ""))
        o["i"] += 1
        await self._okuma_gonder()

    def transcribe(self, pcm: bytes, hint: str = "") -> str:
        c = getattr(self.brain, "canli", None)
        if c is not None:
            # Canli modda yazi da Realtime'dan (12.12: ayri STT servisi yok); olmazsa yalniz bu cumle eski yoldan
            try:
                return stt.clean_text(c.yaziya_dok_esz(pcm, 5.0))
            except Exception as ex:
                log.warning("realtime yaziya dokme olmadi (%s), STT servisine dusuluyor", type(ex).__name__)
        if stt.BACKEND == "eleven":
            # Iki duyulus paralel: anahtar kelimeli (komutlarda iyi) + yalin (kelime listesinin
            # yanlis kelime sokustugu yerde iyi). Farkliysa beyin baglama uyani secer.
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(2) as ex:
                f1 = ex.submit(stt.transcribe_pcm48, pcm, self.stt_terimleri())
                f2 = ex.submit(stt.transcribe_pcm48, pcm, None, False)
                ana = f1.result()
                try:
                    alt = f2.result()
                except Exception:
                    alt = ""
            if not ana:
                return alt
            sade = lambda x: re.sub(r"[^\wçğıöşü]+", " ", x.lower()).strip()
            if alt and sade(alt) != sade(ana):
                return f"{ana} [başka duyuluş: {alt}]"
            return ana
        if stt.BACKEND == "openai":
            return stt.transcribe_pcm48(pcm, self.stt_terimleri())
        return stt.transcribe_array(pcm48k_stereo_to_16k_mono(pcm), hint)

    def stt_terimleri(self) -> list[str]:
        """Yazıya çeviriciye önceden verilen kelimeler: isimler + sık laflar."""
        sabit = ["asker", "SoldierBOY", "sesim", "geliyor mu", "ne yapıyorsun", "şarkı aç",
                 "sesi kıs", "sesi aç", "sesten çık", "FC 27", "overall", "kaç coin",
                 "ne açtın", "kapat", "geç", "şarkıyı kapat", "ne dedin",
                 # okuma testinde (09.12, 50 cumle) bu eklerle hata %26-30 -> %21-23'e indi
                 "Galatasaray", "Müslüm Gürses", "Tarkan", "Sezen Aksu", "ses ver", "yeter",
                 "tanıyor musun", "laf sok", "Mbappe", "Semih"]
        ek = [   # grubun dinledigi rapciler (09.12 canli: "Wegh" -> "Wack", "Lvbel C5" -> "Level C5")
                          "Wegh", "Lvbel C5", "Güldüğün Gün", "Tak Tak", "Ezhel", "Uzi", "Motive", "Blok3",
                 "Sefo", "Reckol", "Çakal", "Batuflex", "Semicenk", "Sagopa Kajmer", "Ceza", "Ben Fero",
                 "Murda", "Heijan", "Mero", "Efecan", "Mustafa", "Ömer", "AWP", "CS2"]   # kanallardan sonra, 50 siniri
        try:
            kanallar = [k.name for k in self.vc.guild.voice_channels]
        except Exception:
            kanallar = []
        temiz = []
        for t in sabit + kanallar + ek:
            t = re.sub(r"[^\wçğıöşüÇĞİÖŞÜ ]", "", str(t)).strip()
            if t and t not in temiz and len(t) <= 40:
                temiz.append(t)
        return temiz[:50]

    def stt_hint(self) -> str:
        """Whisper'a son konuşulanları ver — isimleri ve oyun terimlerini doğru yazsın."""
        return " ".join(h.split(": ", 1)[-1] for h in list(self.history)[-4:])

    async def respond(self, idle: bool = False):
        # Konusma kapaliyken cevap URETILMEZ de: Claude cagrisi yapilmaz, para gitmez.
        # Dinleme ve yaziya dokme devam eder; panelden elle konusturmak yine calisir.
        if not A.KONUSMA_ACIK or getattr(self, "okuma", None):
            return
        async with self.speaking:
            convo = "\n".join(self.history)
            _tb = time.monotonic()
            _son = self.history[-1] if self.history else ""
            self.brain.canli_sessiz = bool(getattr(self, "sarki_caliyor", False) and not trigger().search(_son))
            self.brain.canli_konustu = False
            try:
                reply = await self.brain.reply(convo, idle=idle, durum=self.durum())
            except Exception:
                log.exception("claude hatası")
                return
            beyin_ms = int((time.monotonic() - _tb) * 1000)
            self.son_tts_ms = 0
            eylemler = list(getattr(self.brain, "last_eylemler", []) or [])
            adlar = {a for a, _ in eylemler}
            # aninda yapilacaklar: konusmadan once (sarkiyi kapat, sesi ayarla)
            for ad, arg in eylemler:
                if ad in ("sarki_durdur", "ses_ayarla"):
                    log.info("[EYLEM] %s %s", ad, arg)
                    await self.eylem(ad, arg)
            # sarki calarken konusmak sarkiyi keser: sadece dogrudan seslenildiyse ya da sarki kapandiysa konus
            son = self.history[-1] if self.history else ""
            # sohbet acarken eski satira "anlamadim / cevap verdim zaten" demesin (10.12 canli: 1 dk sonra
            # "sana cevap verdim zaten, tekrar eder misin" dedi)
            canli_konustu = getattr(self.brain, "canli_konustu", False)
            if reply and idle and not canli_konustu and re.search(r"anlamad|duymad|tekrar (eder|et|söyle)|cevap verdim|ne dedi(n|ğini)",
                                             reply, re.I):
                log.info("[EFECAN] (sohbet acma eski satira donuyordu, sustu) %s", reply)
                reply = ""
            if reply and not canli_konustu and getattr(self, "sarki_caliyor", False) and not trigger().search(son):
                log.info("[EFECAN] (sarki caliyor, sustu) %s", reply)
                reply = ""
            if not reply:
                log.info("[EFECAN] (sustu)")
                self._panel_tur(None, beyin_ms)
            else:
                if canli_konustu:
                    sc = getattr(self.brain, "son_canli", {}) or {}
                    log.info("[EFECAN] %s (canli, ilk ses %s ms)", reply, sc.get("ilk_ms"))
                else:
                    log.info("[EFECAN] %s (beyin %d ms)", reply, beyin_ms)
                self.history.append(f"{os.getenv('PERSONA_NAME', 'Efecan')}: {reply}")
                self.hafiza.ekle(f"{os.getenv('PERSONA_NAME', 'Efecan')}: {reply}", brain.client)
                if not canli_konustu:
                    await self.say(reply)
                self.son_bot_konusma = time.monotonic()
                self._panel_tur(reply, beyin_ms)
        for ad, arg in eylemler:
            if ad not in ("sarki_durdur", "ses_ayarla"):
                log.info("[EYLEM] %s %s", ad, arg)
                asyncio.create_task(self.eylem(ad, arg))

    async def eylem(self, ad: str, arg):
        arg = arg if isinstance(arg, dict) else {}
        try:
            if ad == "sesten_cik":
                await asyncio.sleep(0.3)
                await _kmt_kanal_cik()
            elif ad == "kanal_degistir":
                hedef = str(arg.get("kanal", "")).lower().strip()
                kanallar = list(self.vc.guild.voice_channels)
                k = next((c for c in kanallar if c.name.lower() == hedef), None) or                     next((c for c in kanallar if hedef and (hedef in c.name.lower() or c.name.lower() in hedef)), None)
                if k:
                    await _kmt_kanal_gir(str(k.id))
                else:
                    log.warning("kanal bulunamadi: %s", hedef)
            elif ad == "sarki_ac" and arg.get("arama"):
                await self.sarki_cal(str(arg["arama"]))
            elif ad == "ses_ayarla":
                simdi = getattr(self, "muzik_seviye", 0.35)
                if arg.get("seviye") is not None:
                    yeni = max(0, min(100, int(arg["seviye"]))) / 100 * 0.7
                elif arg.get("yon") == "artir":
                    yeni = min(0.7, simdi * 1.6 + 0.05)
                else:
                    yeni = max(0.03, simdi / 1.8)
                self.muzik_seviye = yeni
                kaynak = getattr(self.vc, "source", None)
                if kaynak is not None and hasattr(kaynak, "volume") and getattr(self, "sarki_caliyor", False):
                    kaynak.volume = yeni
                log.info("muzik sesi: %.2f -> %.2f", simdi, yeni)
            elif ad == "sarki_durdur":
                self.sarki_caliyor = False
                self.kes()
        except Exception:
            log.exception("eylem hatası: %s %s", ad, arg)

    async def sarki_cal(self, arama: str):
        import subprocess, tempfile
        klasor = Path(tempfile.gettempdir()) / "soldierboy_sarki"
        klasor.mkdir(exist_ok=True)
        for eski in sorted(klasor.glob("*"), key=lambda f: f.stat().st_mtime)[:-2]:
            eski.unlink(missing_ok=True)
        ytdlp = ROOT_DIR.parent / "SoldierBOY" / ".venv" / "Scripts" / "yt-dlp.exe"
        cikti = klasor / f"{int(time.time())}.%(ext)s"
        # modelin eklediği laf kalabalığını at: "Güldüğün Gün, Mentalist'in istediği şarkı" -> "Güldüğün Gün"
        arama = re.sub(r"\b\w+'?\w* istediği şarkı\b|\bşarkısı\b|\bşarkıyı\b|\bşarkı\b", "", arama, flags=re.I)
        arama = re.sub(r"\s*,\s*$", "", re.sub(r"\s+", " ", arama)).strip(" ,")
        r = None
        for sorgu in dict.fromkeys([f"ytsearch3:{arama}", f"ytsearch3:{arama.split(',')[0]}"]):
            r = await asyncio.to_thread(lambda: subprocess.run(
                [str(ytdlp), sorgu, "-f", "bestaudio", "--no-playlist", "--max-downloads", "1",
                 "--match-filter", "duration < 600", "-o", str(cikti), "--print", "after_move:filepath",
                 "--quiet", "--no-warnings"],
                capture_output=True, text=True, timeout=90, creationflags=0x08000000))
            if (r.stdout or "").strip():
                break   # ilk 3 sonuctan 10 dakikadan kisa olan ilki indi
        yol = (r.stdout or "").strip().splitlines()
        if not yol or not Path(yol[-1]).exists():
            log.error("sarki indirilemedi: %s %s", arama, (r.stderr or "")[:300])
            return
        log.info("sarki caliyor: %s", Path(yol[-1]).name)
        self.sarki_caliyor = True
        try:
            await self.cal_dosya(yol[-1], seviye=getattr(self, "muzik_seviye", 0.35))
        finally:
            self.sarki_caliyor = False

    async def cal_dosya(self, dosya_yolu: str, seviye: float | None = None,
                        baslangic: float = 0.0) -> None:
        """Hazir bir ses dosyasini kanalda calar (TTS yok, para harcamaz).

        baslangic: klibin kacinci saniyesinden baslasin (ffmpeg -ss).
        seviye verilmezse canli ayarlardan okunur (SES_SEVIYESI * KLIP_SEVIYESI).
        """
        if self.vc.is_playing():
            calmayi_durdur(self.vc)
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        onceki = f"-ss {max(0.0, float(baslangic))}" if baslangic else None
        kaynak = discord.FFmpegPCMAudio(str(dosya_yolu), executable=FFMPEG,
                                        before_options=onceki)
        vol = (A.SES_SEVIYESI * A.KLIP_SEVIYESI) if seviye is None else seviye
        kaynak = discord.PCMVolumeTransformer(kaynak, volume=max(0.05, min(2.0, vol)))
        self.vc.play(kaynak, after=lambda e: loop.call_soon_threadsafe(done.set))
        await self._calma_bitsin(done, azami=600.0)

    def kes(self) -> bool:
        """Konusmayi/calmayi aninda durdurur."""
        if self.vc.is_playing():
            calmayi_durdur(self.vc)
            return True
        return False

    async def say(self, text: str):
        """ElevenLabs'tan 48 kHz PCM akisi al, ilk parca gelir gelmez calmaya basla."""
        if getattr(self.brain, "canli", None) is not None:
            # Canli modda sabit lafi da Realtime okur: ayni ses, ping'li baglanti (12.12: OpenAI TTS akisi
            # bu agda takildi, selam yarida kesildi ve bot 20 sn kilitli kaldi)
            try:
                _tt = time.monotonic()
                s = await self.brain.canli.cevap(
                    "Sen bir seslendiricisin. Mesajdaki cümleyi kelimesi kelimesine, doğal, samimi ve hızlı bir "
                    "genç Türk erkeği gibi seslendir. Hiçbir şey ekleme, çıkarma, cevap verme.",
                    self.brain.canli_cal.yaz, None, araclar=False, son=text)
                self.son_tts_ms = s.get("ilk_ms") or 0
                await self.brain.canli_cal.bitir()
                log.info("canli seslendirme: ilk ses %s ms", s.get("ilk_ms"))
                return
            except Exception:
                log.exception("canli seslendirme olmadi, TTS'e dusuluyor")
                try:
                    await self.brain.canli_cal.bitir()
                except Exception:
                    pass
        kaynak = AkisSesi(volume=max(0.05, min(2.0, A.SES_SEVIYESI)))
        _tt = time.monotonic()
        ilk = asyncio.Event()

        async def besle_openai():
            # OpenAI TTS: 24 kHz mono PCM akar -> 48 kHz mono (Realtime ile ayni ses: cedar)
            artik = b""
            try:
                async with _httpx.AsyncClient(timeout=6.0) as hc:
                    async with hc.stream(
                        "POST", "https://api.openai.com/v1/audio/speech",
                        headers={"Authorization": "Bearer " + os.getenv("OPENAI_API_KEY", "")},
                        json={"model": os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"), "input": text,
                              "voice": os.getenv("CANLI_SES", "cedar"), "response_format": "pcm",
                              "instructions": "Genç, samimi bir Türk erkeği; arkadaşlarıyla Discord'da takılıyor. Doğal ve hızlı konuş."},
                    ) as r:
                        if r.status_code != 200:
                            log.error("openai tts %s: %s", r.status_code, (await r.aread())[:300])
                            return
                        async for c in r.aiter_bytes():
                            c = artik + c
                            artik = c[len(c) - len(c) % 2:]
                            c = c[: len(c) - len(c) % 2]
                            if c:
                                kaynak.yaz(np.repeat(np.frombuffer(c, dtype=np.int16), 2).tobytes())
                                ilk.set()
            except Exception:
                log.exception("openai tts hatası")
            finally:
                kaynak.bitir()
                ilk.set()

        async def besle():
            if os.getenv("TTS_BACKEND", "eleven") == "openai":
                return await besle_openai()
            try:
                async with _httpx.AsyncClient(timeout=20.0) as hc:
                    async with hc.stream(
                        "POST",
                        f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE_ID}/stream?output_format=pcm_48000&optimize_streaming_latency=2",
                        headers={"xi-api-key": os.getenv("ELEVENLABS_API_KEY", "")},
                        json={"text": text, "model_id": A.ELEVEN_MODEL, "voice_settings": tts_settings()},
                    ) as r:
                        if r.status_code != 200:
                            log.error("elevenlabs %s: %s", r.status_code, (await r.aread())[:300])
                            return
                        async for c in r.aiter_bytes():
                            kaynak.yaz(c)
                            ilk.set()
            except Exception:
                log.exception("elevenlabs hatası")
            finally:
                kaynak.bitir()
                ilk.set()

        gorev = asyncio.create_task(besle())
        await ilk.wait()
        self.son_tts_ms = int((time.monotonic() - _tt) * 1000)
        if kaynak.bos_ve_bitti():
            return
        log.info("tts ilk parca: %d ms", self.son_tts_ms)
        if self.vc.is_playing():
            calmayi_durdur(self.vc)
        self.vc.play(kaynak)
        while not kaynak.tukendi() and time.monotonic() - _tt < 60:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.15)
        await gorev

    async def _calma_bitsin(self, done: asyncio.Event, azami: float = 120.0):
        """py-cord PR surumunde after-callback her zaman cagrilmiyor; is_playing ile de bak."""
        t0 = time.monotonic()
        await asyncio.sleep(0.3)
        while not done.is_set() and time.monotonic() - t0 < azami:
            if not self.vc.is_playing():
                break
            await asyncio.sleep(0.1)
        if not done.is_set() and self.vc.is_playing():
            import sys, traceback
            log.warning("calma %0.f sn'de bitmedi, thread dokumu:", azami)
            for tid, fr in sys._current_frames().items():
                log.warning("THREAD %s | %s", tid, "".join(traceback.format_stack(fr)[-6:]))
            calmayi_durdur(self.vc)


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
    # botun kanalina biri girince kisa selam ("Napıyon la Efe?")
    s = sessions.get(member.guild.id) if not member.bot else None
    if (s and after.channel and before.channel != after.channel
            and after.channel == getattr(s.vc, "channel", None) and not getattr(s, "okuma", None)):
        ad = brain.HITAP.get(persona_name(member.display_name), persona_name(member.display_name))
        ad = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", re.sub(r"\s*\(.*?\)", "", ad)).strip())[-1].capitalize() if ad else ""
        if ad:
            metin = random.choice([f"Napıyon la {ad}?", f"Hoş geldin {ad}, napıyon?", f"Oo {ad} gelmiş, napıyon la?"])
            if ad == "Efe":
                metin = random.choice(["Oo AWP'nin kralı gelmiş, napıyon la Efe?", "Napıyon la Efe, AWP'yi kuşandın mı?",
                                       "Efe geldi beyler, kafalara dikkat. Napıyon la?"])

            async def _selamla():
                await asyncio.sleep(1.5)
                log.info("hos geldin: %s", metin)
                await s.selam_soyle(metin)
            asyncio.create_task(_selamla())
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
        o.history.append(f"{os.getenv('PERSONA_NAME', 'Efecan')}: {metin}")
    await o.say(metin)
    panel_mod.panel.bilgi(f"panelden {'(kendi lafi) ' if kendi else ''}konustu: {metin[:60]}")
    return "ok"


async def _kmt_sarki(arama: str) -> str:
    """Panelden YouTube'dan sarki actirir (sesli istekle ayni yol)."""
    o = _aktif_oturum()
    if not o:
        raise RuntimeError("bot ses kanalinda degil")
    if not arama.strip():
        raise RuntimeError("sarki adi bos")
    asyncio.create_task(o.eylem("sarki_ac", {"arama": arama.strip()}))
    panel_mod.panel.bilgi(f"panelden sarki: {arama[:60]}")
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


class _SifreBekcisi(logging.Filter):
    """Discord ses sifresi (DAVE) yeniden baglanmadan sonra bozulunca bot sagir kalip saniyede onlarca hata
    yaziyordu (12.12 22:03: kopma -> otomatik baglanti -> "Decryption failed" seli, surec dustu).
    Seli bastirir; 3 sn'de 40 hata gelirse kanala temiz yeniden girer."""

    def __init__(self):
        super().__init__()
        self.zamanlar = collections.deque(maxlen=40)
        self.son_onarim = 0.0
        self.sayac = 0

    def filter(self, r: logging.LogRecord) -> bool:
        m = r.msg if isinstance(r.msg, str) else ""
        if "CryptoError while decoding" not in m and "Critical error at AEAD" not in m:
            return True
        now = time.monotonic()
        self.zamanlar.append(now)
        if len(self.zamanlar) >= 40 and now - self.zamanlar[0] < 3 and now - self.son_onarim > 30:
            self.son_onarim = now
            try:
                bot.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(_sifre_onar()))
            except Exception:
                pass
        self.sayac += 1
        if self.sayac % 500 == 1:   # 500'de bir, izsiz kaydet
            r.exc_info, r.exc_text = None, None
            return True
        return False


async def _sifre_onar():
    for s in list(sessions.values()):
        kanal = getattr(s.vc, "channel", None)
        if kanal is not None:
            log.warning("ses sifresi bozuldu (DAVE), kanala yeniden giriliyor: %s", kanal.name)
            try:
                await _kmt_kanal_gir(str(kanal.id))
            except Exception:
                log.exception("kanala yeniden girilemedi")


logging.getLogger("discord.voice.receive.reader").addFilter(_SifreBekcisi())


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


# --- Trol butonu: masaustundeki "CS Trol" kisayolu buraya istek atar ------------------------
# Ses onceden ham PCM olarak bellekte durur: indirme yok, ffmpeg yok, basildigi an calar.
TROL_DOSYA = ROOT_DIR / "audio" / "cs_ayak.pcm"
TROL_SEVIYE = float(os.getenv("TROL_SEVIYE", "1.5"))   # 1.0 = dosyanin kendi (zaten yuksek) seviyesi
try:
    TROL_PCM = TROL_DOSYA.read_bytes()
except OSError:
    TROL_PCM = b""


async def _kmt_trol(_: str = "") -> str:
    """Sahibin bulundugu ses kanalina girer (zaten oradaysa girmez) ve CS ayak sesini aninda calar.
    Ikinci basista calan trol sesini durdurur."""
    if not TROL_PCM:
        raise RuntimeError("trol sesi yok: audio/cs_ayak.pcm")
    hedef = None
    for g in bot.guilds:
        for ch in g.voice_channels:
            if any(u in OWNER_IDS for u in ch.voice_states):
                hedef = ch
                break
        if hedef:
            break
    o = _aktif_oturum()
    if hedef is not None and (o is None or o.vc.channel.id != hedef.id):
        await _kmt_kanal_gir(str(hedef.id))
        o = _aktif_oturum()
    if o is None:
        raise RuntimeError("sen ses kanalinda degilsin, bot da degil")
    if getattr(o, "trol_caliyor", False) and o.vc.is_playing():
        calmayi_durdur(o.vc)   # ikinci basis: sustur
        o.trol_caliyor = o.sarki_caliyor = False
        return "durdu"
    if o.vc.is_playing():
        calmayi_durdur(o.vc)
    kaynak = discord.PCMVolumeTransformer(discord.PCMAudio(io.BytesIO(TROL_PCM)), volume=TROL_SEVIYE)
    o.trol_caliyor = o.sarki_caliyor = True   # sarki gibi: bot araya konusup kesmesin

    def bitti(_e):
        o.trol_caliyor = o.sarki_caliyor = False
    o.vc.play(kaynak, after=bitti)
    log.info("TROL: cs ayak sesi caliyor (%s)", o.vc.channel.name)
    return "caliyor"


panel_mod.panel.komut.update({
    "konus": _kmt_konus, "trol": _kmt_trol, "cal": _kmt_cal, "kes": _kmt_kes, "sarki": _kmt_sarki,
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
    # GIRIS_KANAL verildiyse (baslatirken), o adli ses kanalina dogrudan gir
    hedef = re.sub(r"\s+", "", os.getenv("GIRIS_KANAL", "")).lower()
    if hedef:
        for g in bot.guilds:
            for ch in g.voice_channels:
                if hedef in re.sub(r"\s+", "", ch.name).lower() and g.id not in sessions:
                    try:
                        ad = await _kmt_kanal_gir(str(ch.id))
                        log.info("GIRIS_KANAL ile girdim: %s", ad)
                        if os.getenv("OKUMA_TESTI") == "1" and g.id in sessions:
                            await sessions[g.id].okuma_baslat()
                    except Exception:
                        log.exception("GIRIS_KANAL girilemedi")
                    return
        log.warning("GIRIS_KANAL bulunamadi: %s", hedef)
    # Sahip zaten bir ses kanalindaysa yeniden girmesini bekleme, hemen yanina git
    if A.AUTO_JOIN:
        from types import SimpleNamespace
        for g in bot.guilds:
            for ch in g.voice_channels:
                for uid in list(ch.voice_states):
                    if uid in OWNER_IDS and g.id not in sessions:
                        uye = g.get_member(uid) or await g.fetch_member(uid)
                        log.info("sahip zaten seste: %s / %s", g.name, ch.name)
                        await on_voice_state_update(uye, SimpleNamespace(channel=None),
                                                    SimpleNamespace(channel=ch))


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
