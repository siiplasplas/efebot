"""
Konuşma -> yazı. İki arka uç:
  STT_BACKEND=groq   -> Groq Whisper large-v3-turbo (hızlı, doğru, ucuz)  [varsayılan]
  STT_BACKEND=local  -> faster-whisper (CPU/GPU), internetsiz yedek
"""
import io
import os
import re
import subprocess
import wave
import numpy as np
from dotenv import load_dotenv

load_dotenv(override=True)   # .env sistemdeki ortam değişkenlerini ezsin
BACKEND = os.getenv("STT_BACKEND", "groq")
GROQ_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
# 5 sn ses ham WAV'da 156 KB, opus'ta 17 KB. Normal bağlantıda kazanç küçük
# (0.33 -> 0.26 sn), ama hat yavaşladığında ya da mobil bağlantıda fark açılıyor.
UPLOAD = os.getenv("GROQ_UPLOAD_FORMAT", "opus")        # opus | flac | wav
OPUS_KBPS = os.getenv("GROQ_OPUS_KBPS", "32k")
FFMPEG = os.getenv("FFMPEG_PATH", "ffmpeg")
# Whisper'a "bu kelimeler geçebilir" ipucu; isimleri ve argoyu doğru yazmasına yardım eder
PROMPT = os.getenv("STT_PROMPT", "Halit, Efecan, Efe, Taner, Tenur, Mustafa, Musti, Kafa, Sude, CS, Rocket League, amk, lan, olm")

_groq = None
_local = None

# Whisper'ın sessizlik/gürültüde uydurduğu klasik cümleler
HALLUC = re.compile(r"(izlediğiniz için|altyazı|abone ol|teşekkür ederim|subtitles?|thanks for watching|m\.k\.)", re.I)
REPEAT = re.compile(r"\b(\w{2,})(?:\W+\1\b){3,}", re.I)   # aynı kelime 4+ kez art arda


def clean_text(t: str) -> str:
    t = (t or "").strip()
    if not t or HALLUC.search(t) or REPEAT.search(t):
        return ""
    return t


def _pcm_to_wav_bytes(audio16k: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((np.clip(audio16k, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def _encode(audio16k: np.ndarray) -> tuple[bytes, str]:
    """Yüklemeden önce sıkıştır. ffmpeg/soundfile yoksa sessizce WAV'a düşer."""
    wav = _pcm_to_wav_bytes(audio16k)
    if UPLOAD == "opus":
        try:
            r = subprocess.run(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                 "-c:a", "libopus", "-b:a", OPUS_KBPS, "-ac", "1", "-f", "ogg", "pipe:1"],
                input=wav, capture_output=True, timeout=15)
            if r.returncode == 0 and r.stdout:
                return r.stdout, "utt.ogg"
        except Exception:
            pass
    if UPLOAD in ("opus", "flac"):
        try:
            import soundfile as sf
            buf = io.BytesIO()
            sf.write(buf, audio16k, 16000, format="FLAC")
            return buf.getvalue(), "utt.flac"
        except Exception:
            pass
    return wav, "utt.wav"


def _client():
    global _groq
    if _groq is None:
        import httpx
        from groq import Groq, DefaultHttpxClient
        # bkz. brain.py: httpx varsayilani 5 sn, konusma arasinda baglanti kopuyor
        _groq = Groq(http_client=DefaultHttpxClient(
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=50,
                                keepalive_expiry=300.0)))
    return _groq


def _seg_get(s, k):
    return s[k] if isinstance(s, dict) else getattr(s, k)


_eleven_stt = None


def _eleven_transcribe(audio16k: np.ndarray) -> str:
    """ElevenLabs Scribe (toplu istek). Groq anahtari gerekmez."""
    global _eleven_stt
    import httpx
    if _eleven_stt is None:
        _eleven_stt = httpx.Client(timeout=30.0, limits=httpx.Limits(keepalive_expiry=300.0))
    data, name = _encode(audio16k)
    r = _eleven_stt.post(
        "https://api.elevenlabs.io/v1/speech-to-text",
        headers={"xi-api-key": os.getenv("ELEVENLABS_API_KEY", "")},
        data={"model_id": os.getenv("ELEVEN_STT_MODEL", "scribe_v2"), "language_code": "tr",
              "tag_audio_events": "false", "temperature": "0"},
        files={"file": (name, data)},
    )
    r.raise_for_status()
    return clean_text(r.json().get("text", ""))


def transcribe_pcm48(pcm: bytes, terimler: list[str] | None = None, kaydet: bool = True) -> str:
    """Discord'un 48 kHz stereo PCM'ini kayipsiz (48 kHz mono WAV) ElevenLabs'a yollar.
    Eski yol 16 kHz'e kaba ortalamayla indirip bir de opus'a sikistiriyordu: kelimeler bozuluyordu."""
    global _eleven_stt
    import httpx, io, wave
    a = np.frombuffer(pcm[: len(pcm) - len(pcm) % 4], dtype=np.int16).reshape(-1, 2).astype(np.float32).mean(axis=1)
    tepe = float(np.abs(a).max()) if len(a) else 0.0
    if 0 < tepe < 20000:                      # sessiz konusani yukselt
        a = a * min(4.0, 26000.0 / tepe)
    # basa/sona 0,5 sn sessizlik: kisa cumlelerde ilk/son hece kayboluyordu (okuma testi: tam dogru 20 -> 26 / 50)
    z = np.zeros(24000, dtype=np.float32)
    a = np.concatenate([z, a, z])
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(np.clip(a, -32768, 32767).astype(np.int16).tobytes())
    if _eleven_stt is None:
        _eleven_stt = httpx.Client(timeout=30.0, limits=httpx.Limits(keepalive_expiry=300.0))
    if BACKEND == "openai":
        # OpenAI gpt-transcribe: 8 klipte gpt-4o-transcribe'dan belirgin iyi (11.12). Terimler ipucu olarak gider.
        r = _eleven_stt.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": "Bearer " + os.getenv("OPENAI_API_KEY", "")},
            data={"model": os.getenv("OPENAI_STT_MODEL", "gpt-transcribe"), "language": "tr",
                  **({"prompt": "Discord sesli sohbet, Türkçe argo. Geçebilecek adlar: " + ", ".join(terimler[:50])}
                     if terimler else {})},
            files=[("file", ("utt.wav", b.getvalue(), "audio/wav"))],
        )
        r.raise_for_status()
        metin = clean_text(r.json().get("text", ""))
        if metin and terimler and re.search(r"Geçebilecek adlar|Discord sesli sohbet", metin):   # ipucunu geri okuduysa
            return transcribe_pcm48(pcm, None, kaydet)
        return metin
    r = _eleven_stt.post(
        "https://api.elevenlabs.io/v1/speech-to-text",
        headers={"xi-api-key": os.getenv("ELEVENLABS_API_KEY", "")},
        data={"model_id": os.getenv("ELEVEN_STT_MODEL", "scribe_v2"), "language_code": "tr",
              "tag_audio_events": "false", "temperature": "0"},
        files=[("file", ("utt.wav", b.getvalue(), "audio/wav"))] +
              [("keyterms", (None, t)) for t in (terimler or [])[:50]],
    )
    if r.status_code == 400 and terimler:      # bir terim reddedildiyse terimsiz dene
        return transcribe_pcm48(pcm, None, kaydet)
    r.raise_for_status()
    metin = clean_text(r.json().get("text", ""))
    if not metin and terimler:                 # terimler yuzunden bos donduyse terimsiz bir daha dene
        return transcribe_pcm48(pcm, None, kaydet)
    if not kaydet:
        return metin
    try:                                        # son 300 cumle: yanlis anlamayi incelemek icin (test seti)
        import pathlib, time as _t
        # Temp gunluk temizlikte siliniyor; proje icinde (gitignore'daki kayitlar/) en fazla 300 klip tut
        d = pathlib.Path(__file__).resolve().parent / "kayitlar" / "stt"
        d.mkdir(parents=True, exist_ok=True)
        for f in sorted(d.glob("*.wav"))[:-300]:
            f.unlink(missing_ok=True)
        (d / f"{_t.strftime('%Y%m%d_%H%M%S')}_{re.sub(r'[^0-9A-Za-z]+', '_', metin)[:40]}.wav").write_bytes(b.getvalue())
    except Exception:
        pass
    return metin


def warmup() -> None:
    """TCP+TLS'i onceden acar. models.list() ucretsizdir; ses gondermeden baglanti isinir."""
    if BACKEND != "groq":
        return
    _client().models.list()


def transcribe_array(audio16k: np.ndarray, hint: str = "") -> str:
    """16 kHz mono float32 numpy -> metin. hint = son konuşulanlar (Whisper doğruluğunu artırır)."""
    if BACKEND == "eleven":
        return _eleven_transcribe(audio16k)
    if BACKEND == "groq":
        data, name = _encode(audio16k)
        return transcribe_bytes(data, name, hint)
    return _local_transcribe(audio16k, hint)


def transcribe_bytes(data: bytes, filename: str = "audio.wav", hint: str = "") -> str:
    r = _client().audio.transcriptions.create(
        file=(filename, data),
        model=GROQ_MODEL,
        language="tr",
        prompt=(ipucu() + " " + hint).strip()[-880:],   # Whisper prompt sınırı ~224 token
        response_format="verbose_json",
        temperature=0.0,
    )
    segs = getattr(r, "segments", None) or []
    if not segs:
        return clean_text(getattr(r, "text", "") or "")
    out = []
    for s in segs:
        if _seg_get(s, "no_speech_prob") > 0.5 or _seg_get(s, "avg_logprob") < -1.0:
            continue
        out.append((_seg_get(s, "text") or "").strip())
    return clean_text(" ".join(x for x in out if x))


def transcribe_file_segments(path: str) -> list[dict]:
    """Dosya -> [{start, end, text}] (Groq verbose_json)."""
    with open(path, "rb") as f:
        r = _client().audio.transcriptions.create(
            file=(os.path.basename(path), f.read()),
            model=GROQ_MODEL,
            language="tr",
            prompt=ipucu(),
            response_format="verbose_json",
            temperature=0.0,
        )
    out = []
    for s in getattr(r, "segments", None) or []:
        t = (_seg_get(s, "text") or "").strip()
        if not t or _seg_get(s, "no_speech_prob") > 0.6:
            continue
        out.append({"start": float(_seg_get(s, "start")), "end": float(_seg_get(s, "end")), "text": t})
    return out


def _local_transcribe(audio16k: np.ndarray, hint: str = "") -> str:
    global _local
    if _local is None:
        from faster_whisper import WhisperModel
        _local = WhisperModel(os.getenv("WHISPER_MODEL", "small"),
                              device=os.getenv("WHISPER_DEVICE", "cpu"),
                              compute_type=os.getenv("WHISPER_COMPUTE", "int8"))
    segments, _ = _local.transcribe(audio16k, language="tr", beam_size=1, vad_filter=True,
                                    condition_on_previous_text=False,
                                    initial_prompt=(ipucu() + " " + hint).strip()[-880:])
    return clean_text(" ".join(s.text.strip() for s in segments))


# ==========================================================================
#  Whisper ipucu (prompt) — tanima kalitesini en cok etkileyen tek ayar
#
#  Whisper'a "bu seste su kelimeler gecebilir" diye verilen liste, ozel isim ve
#  argonun dogru yazilmasini saglar. Elle yazilmis 15 kelimelik liste yerine
#  asil kelime dagarcigini KENDI kayitlarindan cikariyoruz: ornek havuzu +
#  panelden girilen duzeltmeler.
#
#  Sinir ~224 token; o yuzden en ayirt edici kelimeler oncelikli.
# ==========================================================================

# Turkce'de zaten cok yaygin olan, Whisper'in zaten bildigi kelimeler — bunlari
# ipucuna koymak yer israfi olur.
YAYGIN = set("""
bir bu su ne ya lan da de ki mi mu mi̇ ben sen o biz siz onlar var yok icin gibi
ama ve veya ile cok az daha en hep hic her sey seyi seyler oldu olur olacak
diye dedi diyor demek yap yapti yapiyor gel geldi gidiyor git bak bana sana ona
bende sende evet hayir tamam iyi kotu simdi sonra once zaman gun gece sabah
anla anladim biliyorum bilmiyorum galiba herhalde yani zaten iste falan filan
""".split())

_ipucu_onbellek: tuple[float, str] | None = None


def _kelimeler(metin: str):
    return re.findall(r"[A-Za-zÇĞİÖŞÜçğıöşü][\wçğıöşüÇĞİÖŞÜ']{2,}", metin or "")


def ipucu_uret(sinir: int = 700) -> str:
    """Ornek havuzu + duzeltmelerden Whisper ipucu metni uretir.

    Oncelik sirasi:
      1. Isimler (NAME_MAP, EFECAN_NAMES) — en cok yanlis yazilanlar
      2. Duzeltmelerde gecen kelimeler — bunlar zaten yanlis duyuldugu kanitlanmis
      3. Havuzda 2+ kez gecen, yaygin olmayan kelimeler
    """
    import collections
    import json as _json
    from pathlib import Path as _P

    kok = _P(__file__).parent
    oncelikli: list[str] = []

    for anahtar in ("NAME_MAP", "EFECAN_NAMES"):
        ham = os.getenv(anahtar, "")
        for parca in ham.split(","):
            for ad in parca.split("="):
                ad = ad.strip()
                if len(ad) > 1 and ad.lower() not in {x.lower() for x in oncelikli}:
                    oncelikli.append(ad)

    # panelden girilen duzeltmeler: yanlis duyuldugu kanitlanmis kelimeler
    try:
        import store
        for r in store.oku("SELECT dogru FROM stt_duzeltme ORDER BY id DESC LIMIT 300"):
            for k in _kelimeler(r["dogru"]):
                if k.lower() not in YAYGIN and k not in oncelikli:
                    oncelikli.append(k)
    except Exception:
        pass

    sayac: collections.Counter = collections.Counter()
    try:
        havuz = _json.loads((kok / "persona" / "example_pool.json").read_text(encoding="utf-8"))
        for e in havuz:
            for metin in [e.get("reply", "")] + list(e.get("ctx", [])):
                for k in _kelimeler(metin):
                    if k.lower() not in YAYGIN:
                        sayac[k] += 1
    except Exception:
        pass

    out, gorulen = [], set()
    for k in oncelikli + [k for k, n in sayac.most_common() if n >= 2]:
        a = k.lower()
        if a in gorulen:
            continue
        gorulen.add(a)
        out.append(k)
        if len(", ".join(out)) > sinir:
            break
    return ", ".join(out)


def ipucu(taze: bool = False) -> str:
    """Uretilmis ipucu (5 dakika onbellekli). STT_PROMPT elle yazilmissa o kazanir."""
    global _ipucu_onbellek
    elle = os.getenv("STT_PROMPT", "").strip()
    if elle and os.getenv("STT_PROMPT_OTOMATIK", "1") != "1":
        return elle
    import time as _t
    if not taze and _ipucu_onbellek and _t.time() - _ipucu_onbellek[0] < 300:
        return _ipucu_onbellek[1]
    try:
        u = ipucu_uret()
    except Exception:
        u = elle or PROMPT
    if elle:
        u = (elle + ", " + u)[:900]
    _ipucu_onbellek = (_t.time(), u)
    return u
