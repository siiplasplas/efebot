"""
Ses kütüphanesi — panelden çalınabilecek her şey.

Üç kaynak:
  1. Yüklenen dosyalar        -> sesler/ klasörü
  2. Gerçek kayıtlardan klip  -> kayitlar/*.flac içinden kesit (GERÇEK Efecan sesi,
                                 TTS'e para vermeden, üstelik hakiki)
  3. Freesound efektleri      -> önizleme indirilir (OAuth gerekmez, sadece api key)

Klipler ffmpeg ile normalize edilip mp3'e çevrilir; Discord tarafı zaten
FFmpegPCMAudio kullandığı için oynatma bedava geliyor.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(override=True)
log = logging.getLogger("efebot.ses")
ROOT = Path(__file__).parent
KLASOR = Path(os.getenv("SESLER_KLASOR") or ROOT / "sesler")
KAYITLAR = Path(os.getenv("KAYITLAR_KLASOR") or ROOT / "kayitlar")
FFMPEG = os.getenv("FFMPEG_PATH", "ffmpeg")
KLASOR.mkdir(exist_ok=True)

GUVENLI = re.compile(r"[^\w\-. ()]+", re.UNICODE)


def _guvenli_ad(ad: str) -> str:
    ad = GUVENLI.sub("_", (ad or "klip").strip())[:60]
    return ad or "klip"


AYAR_DOSYA = KLASOR / "_ayar.json"


def _ayarlar() -> dict:
    """Klip basina kalici ayarlar (simdilik sadece baslangic noktasi)."""
    if AYAR_DOSYA.exists():
        try:
            return json.loads(AYAR_DOSYA.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def baslangic_yaz(dosya: str, saniye: float) -> float:
    """Klibin kacinci saniyeden calmaya baslayacagini kaydeder.

    Bastaki sessizligi ya da isinma kismini atlamak icin — her calista
    yeniden girmek yerine klibin ozelligi olarak durur.
    """
    d = _ayarlar()
    sn = max(0.0, float(saniye))
    ad = Path(dosya).name
    if sn <= 0:
        d.pop(ad, None)
    else:
        d[ad] = round(sn, 2)
    AYAR_DOSYA.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return sn


def baslangic_oku(dosya: str) -> float:
    return float(_ayarlar().get(Path(dosya).name, 0.0))


def liste() -> list[dict]:
    """sesler/ klasöründeki tüm klipler, süresiyle."""
    ayar = _ayarlar()
    out = []
    for p in sorted(KLASOR.glob("*.*")):
        if p.name.startswith(".") or p.name == "_ayar.json":
            continue
        if p.suffix.lower() not in (".mp3", ".ogg", ".wav", ".flac", ".m4a", ".opus"):
            continue
        out.append({"ad": p.stem, "dosya": p.name,
                    "boyut": p.stat().st_size,
                    "sn": round(sure(p), 1),
                    "baslangic": float(ayar.get(p.name, 0.0)),
                    "eklendi": p.stat().st_mtime})
    return sorted(out, key=lambda x: -x["eklendi"])


def sure(yol: Path) -> float:
    try:
        r = subprocess.run([FFMPEG, "-hide_banner", "-i", str(yol)],
                           capture_output=True, timeout=12)
        m = re.search(rb"Duration: (\d+):(\d+):(\d+\.\d+)", r.stderr)
        if m:
            h, d, s = m.groups()
            return int(h) * 3600 + int(d) * 60 + float(s)
    except Exception:
        pass
    return 0.0


def yol(dosya: str) -> Path:
    """Klasör dışına çıkmayı engelleyerek dosya yolu döndürür."""
    p = (KLASOR / Path(dosya).name).resolve()
    if not str(p).startswith(str(KLASOR.resolve())):
        raise ValueError("geçersiz dosya")
    if not p.exists():
        raise FileNotFoundError(dosya)
    return p


def sil(dosya: str) -> None:
    yol(dosya).unlink()


def kaydet_yukleme(ad: str, veri: bytes, uzanti: str = ".mp3") -> dict:
    """Panelden yüklenen dosyayı normalize edip kütüphaneye alır."""
    ham = KLASOR / f".ham_{int(time.time())}{uzanti}"
    ham.write_bytes(veri)
    hedef = KLASOR / f"{_guvenli_ad(ad)}.mp3"
    n = 1
    while hedef.exists():
        hedef = KLASOR / f"{_guvenli_ad(ad)}_{n}.mp3"
        n += 1
    try:
        r = subprocess.run(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(ham),
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "libmp3lame",
             "-b:a", "128k", "-ac", "2", str(hedef)],
            capture_output=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    finally:
        ham.unlink(missing_ok=True)
    return {"ad": hedef.stem, "dosya": hedef.name, "sn": round(sure(hedef), 1)}


# ---- gerçek kayıtlardan klip --------------------------------------------

def kayit_listesi() -> list[dict]:
    if not KAYITLAR.exists():
        return []
    out = []
    for p in sorted(KAYITLAR.glob("*.flac")):
        out.append({"dosya": p.name, "boyut": p.stat().st_size,
                    "sn": round(sure(p), 1)})
    return out


def klip_kes(kayit: str, baslangic: float, uzunluk: float, ad: str) -> dict:
    """kayitlar/<kayit> içinden kesit alıp kütüphaneye ekler — GERÇEK ses."""
    kaynak = (KAYITLAR / Path(kayit).name).resolve()
    if not str(kaynak).startswith(str(KAYITLAR.resolve())) or not kaynak.exists():
        raise ValueError("kayıt bulunamadı")
    uzunluk = max(0.3, min(float(uzunluk), 30.0))
    hedef = KLASOR / f"{_guvenli_ad(ad)}.mp3"
    n = 1
    while hedef.exists():
        hedef = KLASOR / f"{_guvenli_ad(ad)}_{n}.mp3"
        n += 1
    r = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
         "-ss", str(max(0.0, float(baslangic))), "-t", str(uzunluk), "-i", str(kaynak),
         "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "libmp3lame",
         "-b:a", "128k", "-ac", "2", str(hedef)],
        capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    return {"ad": hedef.stem, "dosya": hedef.name, "sn": round(sure(hedef), 1)}


# ---- freesound ----------------------------------------------------------

FS_ANAHTAR = os.getenv("FREESOUND_API_KEY", "")


def freesound_ara(sorgu: str, n: int = 12) -> list[dict]:
    """Efekt arar. Önizlemeler OAuth gerektirmez, sadece api key yeter."""
    if not FS_ANAHTAR:
        raise RuntimeError("FREESOUND_API_KEY yok (.env)")
    r = httpx.get("https://freesound.org/apiv2/search/text/",
                  params={"query": sorgu, "page_size": min(n, 30),
                          "fields": "id,name,duration,previews,license,username",
                          "filter": "duration:[0.3 TO 20]"},
                  headers={"Authorization": f"Token {FS_ANAHTAR}"}, timeout=25)
    r.raise_for_status()
    out = []
    for s in r.json().get("results", []):
        on = (s.get("previews") or {})
        url = on.get("preview-hq-mp3") or on.get("preview-lq-mp3")
        if url:
            out.append({"id": s["id"], "ad": s["name"], "sn": round(s.get("duration", 0), 1),
                        "kim": s.get("username"), "lisans": s.get("license"), "url": url})
    return out


def freesound_indir(url: str, ad: str) -> dict:
    if not FS_ANAHTAR:
        raise RuntimeError("FREESOUND_API_KEY yok")
    r = httpx.get(url, headers={"Authorization": f"Token {FS_ANAHTAR}"},
                  timeout=60, follow_redirects=True)
    r.raise_for_status()
    return kaydet_yukleme(ad, r.content, ".mp3")


# ---- URL'den (YouTube vb.) ----------------------------------------------

def url_indir(url: str, ad: str = "", baslangic: float = 0.0,
              uzunluk: float = 0.0) -> dict:
    """YouTube ve benzeri bir baglantidan sesi alip kutuphaneye ekler.

    baslangic/uzunluk verilirse sadece o kesit alinir — tam videoyu indirip
    beklemek yerine dogrudan parcayi ceker.
    """
    import yt_dlp
    gecici = KLASOR / f".yt_{int(time.time())}.%(ext)s"
    secenek = {
        "format": "bestaudio/best",
        "outtmpl": str(gecici),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "postprocessors": [{"key": "FFmpegExtractAudio",
                            "preferredcodec": "mp3", "preferredquality": "128"}],
    }
    if uzunluk and uzunluk > 0:
        son = float(baslangic) + float(uzunluk)
        secenek["download_ranges"] = yt_dlp.utils.download_range_func(
            None, [(float(baslangic), son)])
        secenek["force_keyframes_at_cuts"] = True
    with yt_dlp.YoutubeDL(secenek) as y:
        bilgi = y.extract_info(url, download=True)
    basligi = ad or (bilgi.get("title") or "klip")
    inen = next(KLASOR.glob(gecici.name.replace(".%(ext)s", ".*")), None)
    if inen is None:
        raise RuntimeError("indirilen dosya bulunamadı")
    try:
        veri = inen.read_bytes()
    finally:
        inen.unlink(missing_ok=True)
    return kaydet_yukleme(basligi, veri, ".mp3")


# ---- gerçek kayıttan otomatik soundpad ----------------------------------

SEGMENT = KAYITLAR / "segments.json"


def _sade(t: str) -> str:
    return re.sub(r"[^\wçğıöşü ]+", "", (t or "").lower()).strip()


def persona_klipleri(konusmaci: str = "", n: int = 40,
                    en_kisa: float = 0.6, en_uzun: float = 4.0) -> list[dict]:
    """Kayıttaki segmentlerden soundpad'e uygun replikleri puanlayıp sıralar.

    Puan: kısa ve vurucu olması + aynı lafın kayıtta tekrar etmesi (kalıp laf
    olma ihtimali). Kesme yapmaz, sadece aday listesi döndürür — hangisini
    istediğine sen karar ver.
    """
    if not SEGMENT.exists():
        return []
    veri = json.loads(SEGMENT.read_text(encoding="utf-8"))
    segler = [s for s in veri if (s.get("speaker") or "") == konusmaci]
    sik = {}
    for s in segler:
        a = _sade(s.get("text", ""))
        if a:
            sik[a] = sik.get(a, 0) + 1
    out = []
    for s in segler:
        sn = float(s.get("end", 0)) - float(s.get("start", 0))
        metin = (s.get("text") or "").strip()
        if not (en_kisa <= sn <= en_uzun) or len(metin) < 4:
            continue
        tekrar = sik.get(_sade(metin), 1)
        # kısa + tekrar eden = kalıp laf; çok uzun = soundpad'e uymaz
        puan = tekrar * 3 + max(0, 40 - len(metin)) / 8 + max(0, 3 - abs(sn - 1.6))
        out.append({"metin": metin, "baslangic": round(float(s["start"]), 2),
                    "sn": round(sn, 2), "dosya": s.get("file"),
                    "tekrar": tekrar, "puan": round(puan, 1),
                    "_a": _sade(metin)})
    # ayni laftan tek ornek: sure olarak en ideal olani (1.6 sn civari) tut,
    # yoksa soundpad ayni cumlenin 7 kopyasiyla dolar
    en_iyi = {}
    for x in out:
        v = en_iyi.get(x["_a"])
        if v is None or abs(x["sn"] - 1.6) < abs(v["sn"] - 1.6):
            en_iyi[x["_a"]] = x
    liste_ = sorted(en_iyi.values(), key=lambda x: -x["puan"])
    for x in liste_:
        x.pop("_a", None)
    return liste_[:n]


def kesit_akit(kayit: str, baslangic: float, uzunluk: float) -> bytes:
    """Kayittan bir kesiti DOSYAYA YAZMADAN mp3 olarak dondurur.

    Soundpad adaylarini kesmeden once dinleyebilmek icin: kutuphaneyi
    begenmedigin kliplerle doldurmadan onizleme yapilir.
    """
    kaynak = (KAYITLAR / Path(kayit).name).resolve()
    if not str(kaynak).startswith(str(KAYITLAR.resolve())) or not kaynak.exists():
        raise ValueError("kayit bulunamadi")
    uzunluk = max(0.3, min(float(uzunluk), 30.0))
    r = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error",
         "-ss", str(max(0.0, float(baslangic))), "-t", str(uzunluk), "-i", str(kaynak),
         "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "libmp3lame",
         "-b:a", "128k", "-ac", "2", "-f", "mp3", "pipe:1"],
        capture_output=True, timeout=60)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    return r.stdout


# ---- video (sahne icin) --------------------------------------------------
# Discord'un bot API'si video gondermeyi desteklemiyor (selfbot disinda yolu yok,
# o da ToS ihlali). Bunun yerine panel /sahne diye tam ekran bir sayfa sunuyor;
# kullanici o pencereyi Go Live ile paylasiyor, panelden hangi videonun oynayacagi
# secilıyor. Sonuc ayni, hesap riski yok.

VIDEO = Path(os.getenv("VIDEOLAR_KLASOR") or ROOT / "videolar")
VIDEO.mkdir(exist_ok=True)
VIDEO_UZANTI = (".mp4", ".webm", ".mkv", ".mov", ".m4v")


def video_liste() -> list[dict]:
    out = []
    for p in sorted(VIDEO.glob("*.*")):
        if p.name.startswith(".") or p.suffix.lower() not in VIDEO_UZANTI:
            continue
        out.append({"ad": p.stem, "dosya": p.name, "boyut": p.stat().st_size,
                    "sn": round(sure(p), 1), "eklendi": p.stat().st_mtime})
    return sorted(out, key=lambda x: -x["eklendi"])


def video_yol(dosya: str) -> Path:
    p = (VIDEO / Path(dosya).name).resolve()
    if not str(p).startswith(str(VIDEO.resolve())):
        raise ValueError("gecersiz dosya")
    if not p.exists():
        raise FileNotFoundError(dosya)
    return p


def video_sil(dosya: str) -> None:
    video_yol(dosya).unlink()


def video_kaydet(ad: str, veri: bytes, uzanti: str = ".mp4") -> dict:
    hedef = VIDEO / f"{_guvenli_ad(ad)}{uzanti if uzanti in VIDEO_UZANTI else '.mp4'}"
    n = 1
    while hedef.exists():
        hedef = VIDEO / f"{_guvenli_ad(ad)}_{n}.mp4"
        n += 1
    hedef.write_bytes(veri)
    return {"ad": hedef.stem, "dosya": hedef.name, "sn": round(sure(hedef), 1)}


def video_url_indir(url: str, ad: str = "", baslangic: float = 0.0,
                    uzunluk: float = 0.0, kalite: int = 720) -> dict:
    """YouTube vb. baglantidan video ceker. Tarayicida oynayabilmesi icin mp4."""
    import yt_dlp
    gecici = VIDEO / f".yt_{int(time.time())}.%(ext)s"
    secenek = {
        "format": f"bestvideo[height<={kalite}][ext=mp4]+bestaudio[ext=m4a]/"
                  f"best[height<={kalite}][ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(gecici), "quiet": True, "no_warnings": True, "noplaylist": True,
    }
    if uzunluk and uzunluk > 0:
        secenek["download_ranges"] = yt_dlp.utils.download_range_func(
            None, [(float(baslangic), float(baslangic) + float(uzunluk))])
        secenek["force_keyframes_at_cuts"] = True
    with yt_dlp.YoutubeDL(secenek) as y:
        bilgi = y.extract_info(url, download=True)
    inen = next(VIDEO.glob(gecici.name.replace(".%(ext)s", ".*")), None)
    if inen is None:
        raise RuntimeError("indirilen dosya bulunamadi")
    hedef = VIDEO / f"{_guvenli_ad(ad or bilgi.get('title') or 'video')}.mp4"
    n = 1
    while hedef.exists():
        hedef = VIDEO / f"{_guvenli_ad(ad or bilgi.get('title') or 'video')}_{n}.mp4"
        n += 1
    inen.rename(hedef)
    return {"ad": hedef.stem, "dosya": hedef.name, "sn": round(sure(hedef), 1)}
