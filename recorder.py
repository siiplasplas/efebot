"""
Oturum kaydı — botun duyduğu her şeyi eğitim verisi olarak saklar.

Neden değerli: bot zaten kişi başı ayrı ses akışı alıyor. Şu ana kadar cümleyi
yazıya döktükten sonra sesi çöpe atıyorduk. Saklarsak:

  1. GERÇEK Efecan konuştuğunda otomatik altın veri birikir — Craig ile elle
     kayıt alıp sonra transkript çıkarma döngüsüne gerek kalmaz.
  2. "Bot bunu nasıl duydu" diye dinlenebilir; Whisper'ın Türkçe argoyu yanlış
     yazdığı yerler görünür hale gelir.
  3. Her oturum, persona havuzunu büyütecek ham madde bırakır.

Klasör düzeni:
    oturumlar/2026-08-26_0150/
        sentences.jsonl    her cümle: zaman, kim, metin, efecan mi, ses dosyası
        sohbet.jsonl       Discord metin mesajları
        ses/0001_Halit.opus
        studyo/1-Efecan.flac   kesintisiz, zaman hizali stem (studio.py)
"""
from __future__ import annotations

import io
import json
import logging
import os
import subprocess
import time
import wave
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

import studio as studyo_mod
from settings import A
import paths

load_dotenv(override=True)
log = logging.getLogger("efebot.kayit")

ROOT = Path(__file__).parent
KOK = paths.SESSIONS
FFMPEG = os.getenv("FFMPEG_PATH", "ffmpeg")
KBPS = os.getenv("KAYIT_OPUS_KBPS", "32k")
# Panelden anlik acilip kapanabilsin diye settings.py uzerinden okunur; A yoksa .env.
def _acik(anahtar: str) -> bool:
    try:
        return bool(getattr(A, anahtar))
    except Exception:
        return os.getenv(anahtar, "1") == "1"


class Oturum:
    """Bir ses oturumunun kaydı. Bot kanala girince açılır, çıkınca kapanır."""

    def __init__(self, kanal: str = "") -> None:
        self.klasor = KOK / time.strftime("%Y-%m-%d_%H%M")
        n = 1
        while self.klasor.exists():
            self.klasor = KOK / (time.strftime("%Y-%m-%d_%H%M") + f"_{n}")
            n += 1
        (self.klasor / "ses").mkdir(parents=True, exist_ok=True)
        self.sayac = 0
        self.kanal = kanal
        self.baslangic = time.time()
        (self.klasor / "bilgi.json").write_text(
            json.dumps({"kanal": kanal, "baslangic": self.baslangic}, ensure_ascii=False),
            encoding="utf-8")
        self.studyo = None
        if _acik("STUDYO_ACIK"):
            try:
                self.studyo = studyo_mod.Studyo(self.klasor, kanal)
            except Exception:
                log.exception("stüdyo açılamadı — cümle klipleri yine de tutulur")
        log.info("kayıt açıldı: %s", self.klasor.name)

    # ---- yazma ----------------------------------------------------------
    def _ekle(self, dosya: str, kayit: dict) -> None:
        with io.open(self.klasor / dosya, "a", encoding="utf-8") as f:
            f.write(json.dumps(kayit, ensure_ascii=False) + "\n")

    def konusma(self, konusan: str, metin: str, pcm48k: bytes | None = None,
                efecan: bool = False, sn: float = 0.0, ofs: float = -1.0) -> dict:
        """Bir cümleyi (ve istenirse sesini) kaydeder.

        ofs: cümlenin oturum başından kaçıncı saniyede başladığı. Stüdyo parçasından
        aynı repliği kayıpsız kesmek için gerekli -> studio.kes(oturum, dosya, ofs, sn).
        metin boş olabilir: şarkı/uğultu Whisper'dan boş döner ama ses yine saklanır.
        """
        self.sayac += 1
        ses_ad = ""
        if pcm48k and _acik("KAYIT_ACIK"):
            try:
                ses_ad = self._ses_yaz(self.sayac, konusan, pcm48k)
            except Exception:
                log.debug("ses kaydedilemedi", exc_info=True)
        k = {"n": self.sayac, "t": round(time.time(), 2), "kim": konusan,
             "metin": metin, "efecan": bool(efecan), "sn": round(sn, 2), "ses": ses_ad,
             "ofs": round(ofs, 2) if ofs >= 0 else -1}
        self._ekle(CUMLE_DOSYA, k)
        return k

    def sohbet(self, yazan: str, metin: str, efecan: bool = False) -> None:
        """Discord metin kanalındaki mesaj."""
        self._ekle("sohbet.jsonl", {"t": round(time.time(), 2), "kim": yazan,
                                    "metin": metin, "efecan": bool(efecan)})

    def _ses_yaz(self, n: int, konusan: str, pcm48k: bytes) -> str:
        """48 kHz stereo 16-bit PCM -> opus. Ham WAV'ın ~%10'u kadar yer tutar."""
        güvenli = "".join(c for c in konusan if c.isalnum() or c in " _-")[:24].strip() or "kim"
        ad = f"{n:04d}_{güvenli}.opus"
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(pcm48k)
        r = subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", "pipe:0",
             "-c:a", "libopus", "-b:a", KBPS, "-ac", "1", str(self.klasor / "ses" / ad)],
            input=buf.getvalue(), capture_output=True, timeout=30)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[:200])
        return ad

    def kapat(self) -> dict:
        if self.studyo:
            try:
                self.studyo.kapat()
            except Exception:
                log.exception("stüdyo kapatılamadı")
            self.studyo = None
        ozet = self.ozet()
        (self.klasor / "bilgi.json").write_text(
            json.dumps({"kanal": self.kanal, "baslangic": self.baslangic,
                        "bitis": time.time(), **ozet}, ensure_ascii=False),
            encoding="utf-8")
        log.info("kayıt kapandı: %s (%d cümle, %d Efecan)",
                 self.klasor.name, ozet["cumle"], ozet["efecan"])
        return ozet

    def ozet(self) -> dict:
        satirlar = oku(self.klasor)
        return {"cumle": len(satirlar),
                "efecan": sum(1 for s in satirlar if s.get("efecan")),
                "sesli": sum(1 for s in satirlar if s.get("ses"))}


# Cumle gunlugunun dosya adi. Eski oturumlarda "kayit.jsonl" olarak duruyor;
# okurken ikisine de bakiyoruz ki mevcut kayitlar gorunmez olmasin.
CUMLE_DOSYA = "sentences.jsonl"
CUMLE_ESKI = "kayit.jsonl"


def cumle_dosyasi(klasor: Path) -> Path:
    """O oturumun cumle gunlugu - yeni ad yoksa eskisine duser."""
    yeni = klasor / CUMLE_DOSYA
    if yeni.exists():
        return yeni
    eski = klasor / CUMLE_ESKI
    return eski if eski.exists() else yeni


# ---- okuma / listeleme ---------------------------------------------------

def oku(klasor: Path) -> list[dict]:
    f = cumle_dosyasi(klasor)
    if not f.exists():
        return []
    out = []
    for l in io.open(f, encoding="utf-8"):
        l = l.strip()
        if l:
            try:
                out.append(json.loads(l))
            except Exception:
                pass
    return out


def oturumlar() -> list[dict]:
    if not KOK.exists():
        return []
    out = []
    for d in sorted(KOK.iterdir(), reverse=True):
        if not d.is_dir():
            continue
        try:
            bilgi = json.loads((d / "bilgi.json").read_text(encoding="utf-8"))
        except Exception:
            bilgi = {}
        satirlar = oku(d)
        out.append({"ad": d.name, "kanal": bilgi.get("kanal", ""),
                    "baslangic": bilgi.get("baslangic"), "bitis": bilgi.get("bitis"),
                    "cumle": len(satirlar),
                    "efecan": sum(1 for s in satirlar if s.get("efecan")),
                    "boyut": sum(f.stat().st_size for f in d.rglob("*") if f.is_file()),
                    "studyo": sum(1 for _ in (d / "studyo").glob("*.*"))
                    if (d / "studyo").exists() else 0})
    return out


def satirlar(oturum: str, sadece_efecan: bool = False) -> list[dict]:
    d = (KOK / Path(oturum).name).resolve()
    if not str(d).startswith(str(KOK.resolve())):
        raise ValueError("geçersiz oturum")
    s = oku(d)
    return [x for x in s if x.get("efecan")] if sadece_efecan else s


def ses_yolu(oturum: str, dosya: str) -> Path:
    p = (KOK / Path(oturum).name / "ses" / Path(dosya).name).resolve()
    if not str(p).startswith(str(KOK.resolve())):
        raise ValueError("geçersiz yol")
    if not p.exists():
        raise FileNotFoundError(dosya)
    return p


# ---- eğitim verisine dönüştürme -----------------------------------------

def havuz_adaylari(oturum: str, once: int = 3) -> list[dict]:
    """Gerçek Efecan'ın konuştuğu her an -> (bağlam, cevap) çifti.

    Bu tam olarak persona/example_pool.json'un formatı: bot artık her oturumda
    kendi eğitim verisini topluyor, ayrıca Craig'le kayıt alıp transkript
    çıkarmaya gerek kalmıyor.
    """
    s = satirlar(oturum)
    out = []
    for i, x in enumerate(s):
        if not x.get("efecan") or not (x.get("metin") or "").strip():
            continue
        ctx = [f"{y['kim']}: {y['metin']}" for y in s[max(0, i - once):i]
               if (y.get("metin") or "").strip()]
        if ctx:
            out.append({"ctx": ctx, "reply": x["metin"], "_kaynak": f"{oturum}#{x['n']}"})
    return out


def havuza_yaz(adaylar: list[dict]) -> int:
    """Seçilen adayları persona/example_pool.json'a ekler (tekrarları atlar)."""
    f = ROOT / "persona" / "example_pool.json"
    havuz = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    varolan = {(x.get("reply") or "").strip() for x in havuz}
    eklendi = 0
    for a in adaylar:
        r = (a.get("reply") or "").strip()
        if not r or r in varolan:
            continue
        havuz.append({"ctx": a["ctx"], "reply": r})
        varolan.add(r)
        eklendi += 1
    if eklendi:
        f.write_text(json.dumps(havuz, ensure_ascii=False, indent=1), encoding="utf-8")
    return eklendi
