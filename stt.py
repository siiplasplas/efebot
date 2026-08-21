"""
Konuşma -> yazı. İki arka uç:
  STT_BACKEND=groq   -> Groq Whisper large-v3-turbo (hızlı, doğru, ucuz)  [varsayılan]
  STT_BACKEND=local  -> faster-whisper (CPU/GPU), internetsiz yedek
"""
import io
import os
import re
import wave
import numpy as np
from dotenv import load_dotenv

load_dotenv()
BACKEND = os.getenv("STT_BACKEND", "groq")
GROQ_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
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


def _client():
    global _groq
    if _groq is None:
        from groq import Groq
        _groq = Groq()
    return _groq


def _seg_get(s, k):
    return s[k] if isinstance(s, dict) else getattr(s, k)


def transcribe_array(audio16k: np.ndarray) -> str:
    """16 kHz mono float32 numpy -> metin"""
    if BACKEND == "groq":
        return transcribe_bytes(_pcm_to_wav_bytes(audio16k), "utt.wav")
    return _local_transcribe(audio16k)


def transcribe_bytes(data: bytes, filename: str = "audio.wav") -> str:
    r = _client().audio.transcriptions.create(
        file=(filename, data),
        model=GROQ_MODEL,
        language="tr",
        prompt=PROMPT,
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
            prompt=PROMPT,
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


def _local_transcribe(audio16k: np.ndarray) -> str:
    global _local
    if _local is None:
        from faster_whisper import WhisperModel
        _local = WhisperModel(os.getenv("WHISPER_MODEL", "small"),
                              device=os.getenv("WHISPER_DEVICE", "cpu"),
                              compute_type=os.getenv("WHISPER_COMPUTE", "int8"))
    segments, _ = _local.transcribe(audio16k, language="tr", beam_size=1, vad_filter=True,
                                    condition_on_previous_text=False, initial_prompt=PROMPT)
    return clean_text(" ".join(s.text.strip() for s in segments))
