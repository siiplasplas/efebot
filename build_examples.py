"""
kayitlar/transkript.txt -> persona/example_pool.json

Efecan'ın gerçek repliklerini, öncesindeki 1-3 satırlık bağlamla birlikte çıkarır.
Bot her cevapta bu havuzdan rastgele birkaç tanesini gösterir; böylece hep aynı
3 örneği kopyalamak yerine yüzlerce gerçek replikten tarz öğrenir.

İki aşama:
  1) transkriptten aday çıkarma (yerel, bedava)
  2) Claude ile kalite süzgeci — Whisper hurdası, anlamsız ve ırkçı satırları eler

Kullanım:
  .venv2/Scripts/python build_examples.py                 (süzgeçli)
  .venv2/Scripts/python build_examples.py --hizli         (süzgeçsiz, sadece yerel)
"""
import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
import paths

load_dotenv(override=True)   # .env sistemdeki ortam değişkenlerini ezsin
ROOT = Path(__file__).parent
args = [a for a in sys.argv[1:] if not a.startswith("-")]
SRC = Path(args[0]) if args else paths.RECORDINGS / "transcript.txt"
DST = ROOT / "persona" / "example_pool.json"
FILTER = "--hizli" not in sys.argv

# transkriptteki kanal adı -> persona'daki isim
# Kayit dosyasi adi -> transkriptte gorunecek isim.
# .env icindeki NAME_MAP ile ayni bicim: "dosyaadi=Isim,dosyaadi2=Isim2"
SPEAKERS = dict(
    p.split("=", 1) for p in os.getenv("SPEAKERS", "").split(",") if "=" in p
)
ME = "Efecan"

TURN_GAP = 6.0      # bu kadar boşluktan sonrası yeni replik sayılır
CTX_WINDOW = 30.0   # bağlam için geriye bakılacak saniye
CTX_LINES = 3
MIN_LEN, MAX_LEN = 12, 160
BATCH = 50

LINE = re.compile(r"^\[(\d+):(\d+):(\d+)\]\s+([^:]+):\s*(.*)$")
REPEAT = re.compile(r"\b(\w{2,})(?:\W+\1\b){2,}", re.I)


def parse(path: Path):
    out = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        m = LINE.match(ln)
        if not m:
            continue
        h, mi, s, who, text = m.groups()
        text = text.strip()
        if text:
            out.append((int(h) * 3600 + int(mi) * 60 + int(s), SPEAKERS.get(who, who), text))
    return out


def merge_turns(rows):
    """Aynı kişinin arka arkaya gelen kısa segmentlerini tek repliğe birleştirir."""
    turns = []
    for t, who, text in rows:
        if turns and turns[-1][1] == who and t - turns[-1][3] <= TURN_GAP:
            turns[-1][2] += " " + text
            turns[-1][3] = t
        else:
            turns.append([t, who, text, t])
    return [(a, b, c.strip()) for a, b, c, _ in turns]


def norm(s: str) -> str:
    return re.sub(r"[^\wçğıöşü ]+", "", s.lower()).strip()


def extract(turns):
    pool, seen = [], set()
    for i, (t, who, text) in enumerate(turns):
        if who != ME or not (MIN_LEN <= len(text) <= MAX_LEN) or REPEAT.search(text):
            continue
        if BLOCK.search(text):
            continue
        ctx = []
        for j in range(i - 1, -1, -1):
            pt, pwho, ptext = turns[j]
            if t - pt > CTX_WINDOW or len(ctx) >= CTX_LINES:
                break
            ctx.append(f"{pwho}: {ptext[:200]}")
        ctx.reverse()
        if any(BLOCK.search(c) for c in ctx):
            continue
        if not any(not c.startswith(ME + ":") for c in ctx):   # önünde başkasının lafı yoksa örnek olmaz
            continue
        k = norm(text)
        if len(k) < 8 or k in seen:
            continue
        seen.add(k)
        pool.append({"ctx": ctx, "reply": text})
    return pool


JUDGE = """Aşağıda bir Discord ses kaydının otomatik dökümünden çıkarılmış diyalog parçaları var.
Bunlar "Efecan" adlı kişinin konuşma tarzını öğretmek için örnek olarak kullanılacak.

Her örnek için EVET veya HAYIR ver.

EVET: cevap anlaşılır bir Türkçe cümle ve öncesindeki bağlama makul biçimde oturuyor.
      Küfür, argo, saçmalama, yarım cümle SORUN DEĞİL — adam öyle konuşuyor, bunlar EVET.
HAYIR: konuşma tanıma hatası yüzünden anlamsız kelime salatası olmuş; ya da bağlamla
      hiç ilgisi kurulamıyor; ya da ırkçı/etnik bir aşağılama içeriyor.

Çıktı formatı — başka hiçbir şey yazma, her satır tek örnek:
<numara> EVET
<numara> HAYIR
"""


def judge(pool):
    from anthropic import Anthropic
    client = Anthropic()
    keep = []
    for start in range(0, len(pool), BATCH):
        batch = pool[start:start + BATCH]
        listing = "\n\n".join(
            f"{start + i}.\n" + "\n".join(e["ctx"]) + f"\nEfecan: {e['reply']}"
            for i, e in enumerate(batch))
        msg = client.messages.create(
            model=os.getenv("ANTHROPIC_MODEL", "claude-opus-5"),
            max_tokens=4000,
            output_config={"effort": "low"},
            system=JUDGE,
            messages=[{"role": "user", "content": listing}],
        )
        text = "".join(b.text for b in msg.content if b.type == "text")
        verdict = {int(m.group(1)): m.group(2).upper() == "EVET"
                   for m in re.finditer(r"^\s*(\d+)[.\s]+(EVET|HAYIR)\s*$", text, re.M | re.I)}
        kept = [e for i, e in enumerate(batch) if verdict.get(start + i, False)]
        keep += kept
        print(f"   {start + len(batch)}/{len(pool)} -> {len(kept)}/{len(batch)} tuttu")
    return keep


rows = parse(SRC)
turns = merge_turns(rows)
pool = extract(turns)
print(f"{len(rows)} satır -> {len(turns)} replik -> {len(pool)} aday")

if FILTER:
    print("kalite süzgeci (Claude)...")
    pool = judge(pool)

DST.write_text(json.dumps(pool, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(pool)} örnek -> {DST}")
