"""
ElevenLabs Instant Voice Clone için ~2 dakikalık temiz örnek üretir.

Kullanım:
  .venv\\Scripts\\python make_clip.py kayitlar\\3-efecan3132.flac [hedef_saniye=120]
Çıktı:
  kayitlar\\efecan_clone_sample.wav  (44.1 kHz mono)
  kayitlar\\efecan_clone_sample.txt  (seçilen parçaların zamanları, transkriptle karşılaştırmak için)

Seçim kriteri: 3-15 sn uzunluk, kanal ortalamasına yakın ses seviyesi (bağırma/fısıltı yok),
klip yok, parçanın içinde seviye dalgalanması düşük (gülme/öksürük ele). Kayıt boyunca yayılmış seçer.
"""
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper.audio import decode_audio
from faster_whisper.vad import get_speech_timestamps, VadOptions

SR = 44100
src = Path(sys.argv[1])
target = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0

audio = decode_audio(str(src), sampling_rate=SR)
audio16 = decode_audio(str(src), sampling_rate=16000)
ts = get_speech_timestamps(audio16, VadOptions(min_silence_duration_ms=500, speech_pad_ms=250, min_speech_duration_ms=800))

pieces = []
for t in ts:
    s, e = t["start"] / 16000, t["end"] / 16000
    if pieces and s - pieces[-1][1] < 0.4:
        pieces[-1] = (pieces[-1][0], e)
    else:
        pieces.append((s, e))


def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9)


cands = []
for s, e in pieces:
    dur = e - s
    if not (3.0 <= dur <= 15.0):
        continue
    seg = audio[int(s * SR):int(e * SR)]
    if np.max(np.abs(seg)) > 0.98:          # klip
        continue
    frames = seg[: len(seg) // 2205 * 2205].reshape(-1, 2205)   # 50 ms
    fdb = np.array([rms_db(fr) for fr in frames])
    fdb = fdb[fdb > -50]                                          # sessiz frame'leri at
    if len(fdb) < 20:
        continue
    cands.append({"start": s, "end": e, "dur": dur, "level": float(np.median(fdb)), "spread": float(np.std(fdb))})

if not cands:
    sys.exit("uygun parça bulunamadı")

levels = np.array([c["level"] for c in cands])
med = float(np.median(levels))
for c in cands:
    # düşük skor = iyi: seviye medyana yakın, dalgalanma az, 5-10 sn ideal
    c["score"] = abs(c["level"] - med) / 3 + c["spread"] / 4 + abs(c["dur"] - 7) / 5

# kayıt boyunca yayılım için zamanı 8 dilime böl, her dilimden sırayla en iyileri al
total_len = pieces[-1][1]
bins = [[] for _ in range(8)]
for c in sorted(cands, key=lambda c: c["score"]):
    bins[min(7, int(c["start"] / total_len * 8))].append(c)
chosen, acc, i = [], 0.0, 0
while acc < target and any(bins):
    b = bins[i % 8]
    if b:
        c = b.pop(0); chosen.append(c); acc += c["dur"]
    i += 1
    if i > 10000:
        break
chosen.sort(key=lambda c: c["start"])

gap = np.zeros(int(0.35 * SR), dtype=np.float32)
out = []
for c in chosen:
    seg = audio[int(c["start"] * SR):int(c["end"] * SR)].astype(np.float32)
    seg *= 10 ** ((-20 - rms_db(seg)) / 20)     # her parçayı -20 dBFS RMS'e getir
    out.append(seg); out.append(gap)
mix = np.concatenate(out)
mix = np.clip(mix / max(1.0, np.max(np.abs(mix)) / 0.95), -1, 1)

dst = src.with_name("efecan_clone_sample.wav")
sf.write(str(dst), mix, SR, subtype="PCM_16")
src.with_name("efecan_clone_sample.txt").write_text(
    "\n".join(f"{int(c['start'])//60:02d}:{int(c['start'])%60:02d} - {int(c['end'])//60:02d}:{int(c['end'])%60:02d}  "
              f"({c['dur']:.1f}s, {c['level']:.0f} dB)" for c in chosen), encoding="utf-8")
print(f"{len(chosen)} parça, {acc:.0f} sn -> {dst}")
