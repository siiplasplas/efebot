"""
Craig multitrack kaydını (kişi başına ayrı flac/wav) zaman damgalı tek transkripte çevirir.

- Her kanalda lokal VAD (Silero) ile konuşma bölgeleri bulunur, sessizlikler atılır
  (Groq kotası ve süre için; 5 saat ham ses -> ~1 saat konuşma).
- Konuşma parçaları ~9 dk'lık chunk'larda birleştirilip Groq Whisper'a gönderilir.
- Zaman damgaları orijinal kayda geri eşlenir.

Kullanım:
  .venv\\Scripts\\python transcribe.py kayitlar
Çıktı:
  kayitlar\\transkript.txt   -> "[hh:mm:ss] İsim: söz" satırları, zamana göre sıralı
  kayitlar\\segments.json    -> ham segmentler (kesit seçimi için)
  kayitlar\\speech.json      -> kanal başına konuşma bölgeleri (klon kesiti için)
"""
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from dotenv import load_dotenv
from faster_whisper.audio import decode_audio
from faster_whisper.vad import get_speech_timestamps, VadOptions

import stt

load_dotenv()
SR = 16000
CHUNK_SEC = 540          # Groq 25 MB sınırının çok altında
GAP_SEC = 0.5            # parçalar arası eklenen sessizlik
AUDIO_EXT = {".flac", ".wav", ".mp3", ".ogg", ".m4a", ".aac", ".opus"}

folder = Path(sys.argv[1])
files = sorted(p for p in folder.iterdir() if p.suffix.lower() in AUDIO_EXT and not p.name.startswith("_"))
if not files:
    sys.exit(f"{folder} içinde ses dosyası yok")
work = folder / "_vadchunks"
work.mkdir(exist_ok=True)


def with_retry(fn, tries=8):
    for k in range(tries):
        try:
            return fn()
        except Exception as e:
            msg = str(e)
            m = re.search(r"try again in ([\d.]+)s", msg)
            wait = float(m.group(1)) + 1 if m else min(90, 5 * 2 ** k)
            print(f"   hata: {msg[:100]} -> {wait:.0f}s bekle")
            time.sleep(wait)
    raise RuntimeError("çok fazla hata")


all_segments, speech_map = [], {}
for f in files:
    name = re.sub(r"^\d+-", "", f.stem)
    print(f"-> {name} ({f.name})")
    audio = decode_audio(str(f), sampling_rate=SR)
    ts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=700, speech_pad_ms=300,
                                                 min_speech_duration_ms=300))
    pieces = []  # (start_s, end_s) orijinal zaman
    for t in ts:
        s, e = t["start"] / SR, t["end"] / SR
        if pieces and s - pieces[-1][1] < 0.8:
            pieces[-1] = (pieces[-1][0], e)
        else:
            pieces.append((s, e))
    speech_sec = sum(e - s for s, e in pieces)
    speech_map[name] = pieces
    print(f"   konuşma: {speech_sec/60:.1f} dk, {len(pieces)} parça")

    # parçaları chunk'lara paketle
    chunks, cur, cur_len = [], [], 0.0
    for s, e in pieces:
        if cur and cur_len + (e - s) > CHUNK_SEC:
            chunks.append(cur); cur, cur_len = [], 0.0
        cur.append((s, e)); cur_len += (e - s) + GAP_SEC
    if cur:
        chunks.append(cur)

    n = 0
    gap = np.zeros(int(GAP_SEC * SR), dtype=np.float32)
    for ci, chunk in enumerate(chunks):
        path = work / f"{f.stem}_{ci:03d}.flac"
        mapping, buf, pos = [], [], 0.0
        for s, e in chunk:
            seg = audio[int(s * SR):int(e * SR)]
            mapping.append((pos, pos + len(seg) / SR, s))   # chunk_start, chunk_end, orig_start
            buf.append(seg); buf.append(gap)
            pos += len(seg) / SR + GAP_SEC
        if not path.exists():
            sf.write(str(path), np.concatenate(buf), SR, format="FLAC")
        segs = with_retry(lambda: stt.transcribe_file_segments(str(path)))
        for sg in segs:
            mid = (sg["start"] + sg["end"]) / 2
            piece = min(mapping, key=lambda m: 0 if m[0] <= mid < m[1] else min(abs(mid - m[0]), abs(mid - m[1])))
            orig = piece[2] + max(0.0, sg["start"] - piece[0])
            all_segments.append({"start": orig, "end": orig + (sg["end"] - sg["start"]),
                                 "speaker": name, "text": sg["text"], "file": f.name})
        n += len(segs)
        print(f"   chunk {ci+1}/{len(chunks)}: {len(segs)} segment")
    print(f"   toplam {n} segment")

all_segments.sort(key=lambda s: s["start"])


def hms(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


out = folder / "transkript.txt"
out.write_text("\n".join(f"[{hms(s['start'])}] {s['speaker']}: {s['text']}" for s in all_segments), encoding="utf-8")
(folder / "segments.json").write_text(json.dumps(all_segments, ensure_ascii=False, indent=1), encoding="utf-8")
(folder / "speech.json").write_text(json.dumps(speech_map, ensure_ascii=False), encoding="utf-8")
print(f"\nBitti: {out}  ({len(all_segments)} satır)")
