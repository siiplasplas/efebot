"""
Stüdyo kaydı — ses kanalındaki HER paketi, kişi başı ayrı ve kesintisiz saklar.

Neden ayrı bir modül: recorder.py cümle cümle klip tutuyor (Whisper yazıya dökebildiyse,
32 kbps opus). Bu yazıya dökme için yeter, şarkı için yetmez:

  * biri şarkı söylerse STT boş döner, ses kaydedilmezdi — en çok istediğimiz an;
  * cümle araları (gülme, nefes, arkadan gelen laf) hiç kaydedilmiyordu;
  * 32 kbps mono, kesip pitch'lemeye uygun değil.

Burada Craig mantığı var: kanaldaki her insan için bir parça (stem), 48 kHz,
kayıpsız FLAC, ve parçalar birbirine ZAMAN HİZALI. Kimse konuşmazken sessizlik
yazılır — FLAC sessizliği neredeyse sıfır yer kaplar — böylece dört parçayı bir
DAW'a üst üste atınca herkes doğru saniyede konuşuyor olur.

Hizalama: ilk paket geldiğinde o kişinin "oturum başından kaç saniye sonra
girdiği" duvar saatinden alınır; sonraki paketler RTP zaman damgasıyla (48 kHz
örnek saati) yerleştirilir, yani ağ gecikmesi/jitter parçayı kaydırmaz.

Klasör:
    oturumlar/2026-08-26_2130/studyo/
        1-Efecan.flac      kanal boyunca kesintisiz
        2-Halit.flac
        karisim.ogg        hepsi tek dosyada (kulakla dinlemek için)
        parcalar.json      kim, dosya, süre, kaç bayt

Dışarıdan kullanım:
    s = Studyo(oturum_klasoru, "kanal adı")
    s.yaz(uid, "Efecan", pcm48k_stereo, rtp_ts)     # ses alma thread'inden
    s.kapat()
    studio.kes(oturum, "1-Efecan.flac", 12.4, 3.0)  # örnek çıkarmak için
"""
from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)
log = logging.getLogger("efebot.studyo")

ROOT = Path(__file__).parent
KOK = ROOT / "oturumlar"
FFMPEG = os.getenv("FFMPEG_PATH", "ffmpeg")

SR = 48000
KANAL = 2                      # Discord bize stereo çözülmüş veriyor
BAYT_KARE = KANAL * 2          # 16-bit
RTP_SARMA = 1 << 32
SESSIZLIK = bytes(SR * BAYT_KARE)   # 1 sn'lik sessizlik, tekrar tekrar kullanılır

# Panel/bot buraya bir fonksiyon koyabilir; disk uyarısı oraya da düşer.
UYARICI = None


def _uyar(mesaj: str) -> None:
    log.warning("%s", mesaj)
    if callable(UYARICI):
        try:
            UYARICI(mesaj)
        except Exception:
            log.debug("uyarı iletilemedi", exc_info=True)


def _ac(anahtar: str, varsayilan: str) -> str:
    """Ayar degeri: once panel (settings.py), sonra .env. Import donguse girmesin diye gec."""
    try:
        from settings import A
        d = getattr(A, anahtar)
        if isinstance(d, bool):
            return "1" if d else "0"
        if d not in (None, ""):
            return str(d)
    except Exception:
        pass
    return os.getenv(anahtar, varsayilan)


def _bicim() -> str:
    b = _ac("STUDYO_BICIM", "flac").lower().strip()
    return b if b in ("flac", "opus", "wav") else "flac"


def _kok(oturum_klasoru: Path) -> Path:
    """Kayıt nereye yazılacak. STUDYO_KLASOR verilirse (ör. harici disk) oraya."""
    dis = os.getenv("STUDYO_KLASOR", "").strip()
    if dis:
        return Path(dis) / Path(oturum_klasoru).name / "studyo"
    return Path(oturum_klasoru) / "studyo"


def bos_mb(yol: Path) -> float:
    try:
        return shutil.disk_usage(yol).free / 1e6
    except Exception:
        return float("inf")


def _kodlayici(bicim: str, hedef: Path) -> list[str]:
    ortak = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
             "-f", "s16le", "-ar", str(SR), "-ac", str(KANAL), "-i", "pipe:0",
             "-ac", "1"]   # iki kanal birebir ayni geliyor; mono yari yer tutar
    if bicim == "opus":
        return ortak + ["-c:a", "libopus", "-b:a", _ac("STUDYO_KBPS", "128k"), str(hedef)]
    if bicim == "wav":
        return ortak + ["-c:a", "pcm_s16le", str(hedef)]
    return ortak + ["-c:a", "flac", "-compression_level", "8", str(hedef)]


class Parca:
    """Tek kişinin kesintisiz parçası. Yazma işi kendi thread'inde döner.

    Ses alma thread'ini asla bekletmemek şart: uzun bir sessizliğin dolgusu
    yüzlerce MB sıfır demek, onu ffmpeg'e ana yolda yazsak ses paketleri düşerdi.
    Bu yüzden kuyruğa sadece (kaç kare sessizlik, ses) çifti bırakılır.
    """

    def __init__(self, klasor: Path, uid: int, isim: str, sira: int, bicim: str) -> None:
        guvenli = "".join(c for c in isim if c.isalnum() or c in " _-").strip()[:24] or str(uid)
        self.isim = isim
        self.uid = uid
        self.dosya = klasor / f"{sira}-{guvenli}.{bicim}"
        self.kuyruk: queue.Queue = queue.Queue(maxsize=4000)
        self.kare = 0             # dosyaya yazilan kare (ornek/kanal) sayisi
        self.hedef_kare = 0       # olmasi gereken kare — hizalama buradan cikar
        self.rtp0: int | None = None
        self.rtp_kare0 = 0
        self.dusen = 0
        self.acik = True
        self.proc = subprocess.Popen(_kodlayici(bicim, self.dosya), stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.thread = threading.Thread(target=self._dongu, name=f"studyo-{guvenli}", daemon=True)
        self.thread.start()

    # ---- ses alma thread'inden cagrilir, bloklamaz ----------------------
    def koy(self, pcm: bytes, rtp_ts: int | None, gecen: float) -> None:
        kare = len(pcm) // BAYT_KARE
        if not kare:
            return
        if self.rtp0 is None:
            # kişinin ilk konuştuğu an: duvar saatiyle yerleştir
            self.rtp0 = rtp_ts
            self.rtp_kare0 = max(0, int(gecen * SR))
            self.hedef_kare = self.rtp_kare0
        elif rtp_ts is not None:
            fark = (rtp_ts - self.rtp0) % RTP_SARMA
            if fark > SR * 3600 * 6:        # ssrc sifirlandi ya da sacma damga
                self.rtp0, self.rtp_kare0 = rtp_ts, max(self.kare, int(gecen * SR))
                fark = 0
            self.hedef_kare = self.rtp_kare0 + fark
        else:
            self.hedef_kare = max(self.hedef_kare, int(gecen * SR))
        bosluk = self.hedef_kare - self.kare
        if bosluk < SR // 50:               # 20 ms altı kayma: dolgu yapma
            bosluk = 0
        try:
            self.kuyruk.put_nowait((bosluk, pcm))
        except queue.Full:
            self.dusen += 1
            return
        self.kare += bosluk + kare
        self.hedef_kare = self.kare

    # ---- yazici thread --------------------------------------------------
    def _dongu(self) -> None:
        while True:
            iş = self.kuyruk.get()
            if iş is None:
                break
            bosluk, pcm = iş
            try:
                while bosluk > 0:
                    n = min(bosluk, SR)
                    self.proc.stdin.write(SESSIZLIK[: n * BAYT_KARE])
                    bosluk -= n
                if pcm:
                    self.proc.stdin.write(pcm)
            except Exception:
                log.debug("parça yazılamadı: %s", self.dosya.name, exc_info=True)
                break
        try:
            self.proc.stdin.close()
        except Exception:
            pass

    def kapat(self, son_kare: int = 0) -> dict:
        """son_kare: oturumun toplam uzunluğu — parçalar aynı boyda bitsin diye."""
        if self.acik:
            self.acik = False
            if son_kare > self.kare:
                try:
                    self.kuyruk.put_nowait((son_kare - self.kare, b""))
                    self.kare = son_kare
                except queue.Full:
                    pass
            self.kuyruk.put(None)
        self.thread.join(timeout=60)
        try:
            self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        return {"kim": self.isim, "uid": self.uid, "dosya": self.dosya.name,
                "sn": round(self.kare / SR, 2), "dusen_paket": self.dusen,
                "boyut": self.dosya.stat().st_size if self.dosya.exists() else 0}


class Studyo:
    """Bir oturumun tüm parçaları."""

    def __init__(self, oturum_klasoru: Path, kanal: str = "") -> None:
        self.klasor = _kok(oturum_klasoru)
        self.klasor.mkdir(parents=True, exist_ok=True)
        self.kanal = kanal
        self.bicim = _bicim()
        self.t0 = time.monotonic()
        self.baslangic = time.time()
        self.parcalar: dict[int, Parca] = {}
        self.kilit = threading.Lock()
        self.kapanma = threading.Lock()
        self.acik = True
        self.durduran = ""
        self.esik_mb = float(os.getenv("STUDYO_MIN_MB", "1200"))
        self.bekci = threading.Thread(target=self._bekci, name="studyo-disk", daemon=True)
        self.bekci.start()
        log.info("stüdyo açık: %s (%s, boş disk %.0f MB)",
                 self.klasor, self.bicim, bos_mb(self.klasor))

    def _bekci(self) -> None:
        """Disk dolmadan kaydı durdur — bilgisayarı kilitleyen bir kayıt işe yaramaz."""
        while self.acik:
            time.sleep(15)
            if not self.acik:
                return
            bos = bos_mb(self.klasor)
            if bos < self.esik_mb:
                self.durduran = f"disk doldu ({bos:.0f} MB kaldı), stüdyo kaydı durdu"
                _uyar(self.durduran)
                try:
                    self.kapat()
                except Exception:
                    log.exception("stüdyo acil kapatılamadı")
                return

    def gecen(self) -> float:
        return time.monotonic() - self.t0

    def yaz(self, uid: int, isim: str, pcm: bytes, rtp_ts: int | None = None) -> None:
        if not self.acik or not pcm:
            return
        p = self.parcalar.get(uid)
        if p is None:
            with self.kilit:
                p = self.parcalar.get(uid)
                if p is None:
                    try:
                        p = Parca(self.klasor, uid, isim, len(self.parcalar) + 1, self.bicim)
                    except Exception:
                        log.exception("parça açılamadı: %s", isim)
                        self.acik = False
                        return
                    self.parcalar[uid] = p
                    log.info("stüdyo parçası: %s -> %s", isim, p.dosya.name)
        p.koy(pcm, rtp_ts, self.gecen())

    def durum(self) -> dict:
        return {"acik": self.acik, "durduran": self.durduran,
                "bos_mb": round(bos_mb(self.klasor)), "sn": round(self.gecen(), 1),
                "parca": len(self.parcalar), "bicim": self.bicim,
                "kim": [p.isim for p in self.parcalar.values()],
                "boyut": sum(p.dosya.stat().st_size for p in self.parcalar.values()
                             if p.dosya.exists())}

    def kapat(self, karisim: bool | None = None) -> dict:
        with self.kapanma:
            if not self.acik:
                return {}
            self.acik = False
            son = int(self.gecen() * SR)
            bilgi = [p.kapat(son) for p in self.parcalar.values()]
            ozet = {"kanal": self.kanal, "baslangic": self.baslangic, "bitis": time.time(),
                    "bicim": self.bicim, "sn": round(son / SR, 2), "parcalar": bilgi}
            if karisim is None:
                karisim = _ac("STUDYO_MIX", "1") == "1"
            if karisim and len(bilgi) > 1:
                try:
                    ozet["karisim"] = self._karistir()
                except Exception:
                    log.debug("karışım üretilemedi", exc_info=True)
            (self.klasor / "parcalar.json").write_text(
                json.dumps(ozet, ensure_ascii=False, indent=1), encoding="utf-8")
            log.info("stüdyo kapandı: %d parça, %.1f dk", len(bilgi), son / SR / 60)
            return ozet

    def _karistir(self) -> str:
        """Parçaları tek dosyada topla — kesip biçmeden önce dinlemek için."""
        dosyalar = [p.dosya for p in self.parcalar.values() if p.dosya.exists()]
        if len(dosyalar) < 2:
            return ""
        hedef = self.klasor / "karisim.ogg"
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
        for d in dosyalar:
            cmd += ["-i", str(d)]
        cmd += ["-filter_complex",
                f"amix=inputs={len(dosyalar)}:normalize=0,alimiter=limit=0.95",
                "-c:a", "libopus", "-b:a", "128k", str(hedef)]
        r = subprocess.run(cmd, capture_output=True, timeout=900)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[:200])
        return hedef.name


# ---- oturum sonrası: örnek çıkarma --------------------------------------

def _studyo_yolu(oturum: str) -> Path:
    ad = Path(oturum).name
    d = (KOK / ad / "studyo").resolve()
    if not str(d).startswith(str(KOK.resolve())):
        raise ValueError("geçersiz oturum")
    if d.exists():
        return d
    dis = os.getenv("STUDYO_KLASOR", "").strip()
    return (Path(dis) / ad / "studyo").resolve() if dis else d


def parcalar(oturum: str) -> dict:
    f = _studyo_yolu(oturum) / "parcalar.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def kes(oturum: str, dosya: str, basla: float, sure: float,
        hedef: Path | str | None = None, pay: float = 0.25) -> Path:
    """Parçadan bir aralığı 48 kHz wav olarak çıkarır — sesler/ bankasına hazır.

    sentences.jsonl'daki her cümlede 'ofs' (oturum başından saniye) ve 'sn' var;
    ikisini buraya verince o repliğin temiz hali dosya olur.
    """
    kaynak = (_studyo_yolu(oturum) / Path(dosya).name).resolve()
    if not kaynak.exists():
        raise FileNotFoundError(dosya)
    basla = max(0.0, basla - pay)
    sure = sure + 2 * pay
    if hedef is None:
        hedef = kaynak.parent / "kesitler" / f"{Path(dosya).stem}_{basla:.1f}.wav"
    hedef = Path(hedef)
    hedef.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{basla:.3f}",
         "-t", f"{sure:.3f}", "-i", str(kaynak), "-ar", "48000", "-ac", "1",
         "-c:a", "pcm_s16le", str(hedef)], capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:200])
    return hedef
