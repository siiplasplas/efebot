"""
Canlı ayar katmanı — botu yeniden başlatmadan davranışını değiştirmek için.

Katman sırası:  .env (varsayılan)  ->  SQLite (panelden yapılan değişiklik)

Kullanım:
    from settings import A, ayarla
    A.SILENCE_SEC              # her okumada güncel değer
    ayarla("SILENCE_SEC", 0.6, kaynak="panel")

Aşağıdaki SEMA hem tip dönüşümünü hem panelin kontrollerini besler — tek kaynak.
Buraya bir satır eklemek, panelde o ayarın kaydırıcısını da oluşturur.

Sırlar (token, API anahtarı) ve kimlik bilgileri (ses id, sahip listesi) bilerek
buraya alınmadı: canlı değiştirilmeleri anlamsız, panelden görünmeleri risklidir.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from dotenv import load_dotenv

import settings_en
import store

load_dotenv(override=True)
log = logging.getLogger("efebot.ayarlar")


@dataclass
class Ayar:
    anahtar: str
    tip: str                       # float | int | bool | metin | secim
    varsayilan: Any
    grup: str
    etiket: str
    aciklama: str = ""
    alt: float | None = None
    ust: float | None = None
    adim: float | None = None
    secenekler: list[str] = field(default_factory=list)
    yeniden_baslat: bool = False   # True ise değişiklik ancak yeniden başlatınca geçer


SEMA: list[Ayar] = [
    # ---- zamanlama: gecikmenin sabit maliyeti burada -----------------------
    Ayar("SILENCE_SEC", "float", 0.9, "zamanlama", "Sessizlik eşiği",
         "Cümlenin bittiğine karar vermek için beklenen sessizlik. Düşürmek hızlandırır "
         "ama insanların sözünü kesmeye başlar.", 0.2, 3.0, 0.05),
    Ayar("DECIDER_WAIT", "float", 0.5, "zamanlama", "Birleştirme beklemesi",
         "Üst üste gelen cümleleri tek cevapta toplamak için beklenen süre.", 0.0, 2.0, 0.05),
    Ayar("MAX_UTTER_SEC", "float", 14.0, "zamanlama", "En uzun cümle",
         "Bu süreyi aşan konuşma zorla kesilip yazıya dökülür.", 3.0, 30.0, 1.0),
    Ayar("VOICE_RMS", "float", 0.012, "zamanlama", "Ses eşiği",
         "Bu değerin altı sessizlik/gürültü sayılır. Canlı ses göstergesine bakarak ayarla.",
         0.001, 0.1, 0.001),

    # ---- beyin ------------------------------------------------------------
    Ayar("ANTHROPIC_MODEL", "secim", "claude-sonnet-5", "beyin", "Model",
         "Cevabı üreten model.", secenekler=["claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5", "claude-haiku-4-5"]),
    Ayar("CLAUDE_EFFORT", "secim", "low", "beyin", "Düşünme derinliği",
         "Yüksek değer daha çok düşünme token'ı harcar; ölçümde kaliteye belirgin katkısı çıkmadı.",
         secenekler=["low", "medium", "high", "xhigh", "max"]),
    Ayar("CLAUDE_THINKING", "bool", True, "beyin", "Düşünme açık",
         "Kapatmak 0.13 sn kazandırıyor ama gecikme oynaklığını üçe katlıyor. Açık kalması önerilir."),
    Ayar("CLAUDE_MAX_TOKENS", "int", 2000, "beyin", "En çok token",
         "Düşünme token'ları da bu sayıya dahildir.", 200, 8000, 100),
    Ayar("ORNEK_SAYISI", "int", 10, "beyin", "Örnek sayısı",
         "Her cevapta havuzdan gösterilen gerçek replik sayısı. Cache'siz token'ın çoğu buradan gelir.",
         2, 30, 1),
    Ayar("TEKRAR_HAFIZASI", "int", 12, "beyin", "Tekrar hafızası",
         "'Bunları az önce dedin' listesinin uzunluğu.", 0, 40, 1),

    # ---- ses --------------------------------------------------------------
    Ayar("ELEVEN_MODEL", "secim", "eleven_flash_v2_5", "ses", "Ses modeli",
         "Ölçülen ilk-bayt: flash 0.64 sn, turbo 0.62, multilingual 1.18, v3 1.64-7.23 (oynak).",
         secenekler=["eleven_flash_v2_5", "eleven_turbo_v2_5", "eleven_multilingual_v2", "eleven_v3"]),
    Ayar("TTS_STABILITY", "float", 1.0, "ses", "Kararlılık", "", 0.0, 1.0, 0.05),
    Ayar("TTS_SIMILARITY", "float", 1.0, "ses", "Benzerlik", "", 0.0, 1.0, 0.05),
    Ayar("TTS_STYLE", "float", 0.0, "ses", "Stil abartısı", "", 0.0, 1.0, 0.05),
    Ayar("TTS_SPEED", "float", 1.0, "ses", "Hız", "", 0.7, 1.2, 0.05),
    Ayar("TTS_BOOST", "bool", True, "ses", "Konuşmacı vurgusu"),

    Ayar("SES_SEVIYESI", "float", 1.0, "ses", "Ses seviyesi",
         "Botun kanaldaki yuksekligi — hem konusmasi hem calinan klipler icin. "
         "1.0 normal, 0.5 yarim, 1.5 gur.", 0.05, 2.0, 0.05),
    Ayar("KLIP_SEVIYESI", "float", 1.0, "ses", "Klip seviyesi (ek çarpan)",
         "Ses tahtasindan calinan klipler icin ayrica carpan. Klipler konusmadan "
         "gur geliyorsa burayi dusur.", 0.05, 2.0, 0.05),

    # ---- kayıt / stüdyo ---------------------------------------------------
    Ayar("KAYIT_ACIK", "bool", True, "kayit", "Cümle klipleri",
         "Her cümlenin sesini ayrı opus dosyası olarak saklar (yazıya dökmeyi "
         "denetlemek ve havuz için). Kapatırsan sadece metin kalır."),
    Ayar("STUDYO_ACIK", "bool", True, "kayit", "Stüdyo kaydı",
         "Kanaldaki HER paketi kişi başı ayrı, kesintisiz ve zaman hizalı kaydeder — "
         "şarkı yapmak için asıl kaynak bu. Bir sonraki sese girişte geçerli olur."),
    Ayar("STUDYO_BICIM", "secim", "flac", "kayit", "Stüdyo biçimi",
         "flac = kayıpsız; konuşurken ~3 MB/dk ama SESSİZLİK neredeyse bedava, yani "
         "normal bir sohbette kişi başı ~1 MB/dk'ya denk gelir. opus 128k = herkes "
         "sussa bile sabit ~1 MB/dk. wav = ham, ~5.8 MB/dk/kişi. "
         "Bir sonraki sese girişte geçerli olur.", secenekler=["flac", "opus", "wav"]),
    Ayar("STUDYO_MIX", "bool", True, "kayit", "Çıkışta karışım üret",
         "Oturum bitince tüm parçaları tek karisim.ogg'de toplar — kesmeden önce "
         "dinlemek için."),

    # ---- davranış ---------------------------------------------------------
    Ayar("HAVUZ_ESIK", "int", 15, "davranis", "Havuz önerisi eşiği",
         "Bir oturumda gercek Efecan bu kadar replik verince panel 'havuza ekle' onerir. "
         "0 = kapali.", 0, 200, 5),
    Ayar("KONUSMA_ACIK", "bool", True, "davranis", "Konuşma açık",
         "Kapatirsan bot dinlemeye ve yaziya dokmeye devam eder ama SESLI CEVAP VERMEZ. "
         "Cevap uretimi de atlanir, yani Claude cagrisi yapilmaz — para da harcamaz. "
         "Panelden elle konusturmak ve klip calmak yine calisir."),
    Ayar("ALWAYS_REPLY", "bool", True, "davranis", "Her cümlede karar ver",
         "Kapalıyken sadece adı geçince cevap verir. Açıkken her cümle bir Claude çağrısı demek — "
         "susma kararları da tam ücretlidir."),
    Ayar("AUTO_JOIN", "bool", True, "davranis", "Sese otomatik gel"),
    Ayar("TRIGGER_REGEX", "metin", r"\b(efe|efecan|efo|efeci[gğ]im)\b", "davranis", "Tetikleyici kalıp",
         "'Her cümlede karar ver' kapalıyken kullanılır."),
    Ayar("IDLE_MIN_SEC", "float", 45.0, "davranis", "Kendiliğinden konuşma — en erken",
         "0 yaparsan tamamen kapanır.", 0.0, 600.0, 5.0),
    Ayar("IDLE_MAX_SEC", "float", 90.0, "davranis", "Kendiliğinden konuşma — en geç", "", 0.0, 900.0, 5.0),
    Ayar("IDLE_GAP_SEC", "float", 150.0, "davranis", "İki laf arası en az", "", 0.0, 1800.0, 10.0),

    # ---- kimlik ve dil ----------------------------------------------------
    # Persona adi arayuzun her yerinde geciyordu ("Efecan soundpad", "Efecan
    # bunu nasil derdi?"). Ayar olunca proje baskasinin arkadasi icin de
    # kurulabilir hale geliyor.
    Ayar("PERSONA_NAME", "metin", "Persona", "kimlik", "Persona adı",
         "Taklit edilen kişinin arayüzde görünecek adı."),
    Ayar("LANG", "secim", "tr", "kimlik", "Dil / Language",
         "Panel arayüzünün dili.", secenekler=["tr", "en"]),
]

INDEKS: dict[str, Ayar] = {a.anahtar: a for a in SEMA}


def _cevir(a: Ayar, ham: Any) -> Any:
    if ham is None:
        return a.varsayilan
    if a.tip == "bool":
        if isinstance(ham, bool):
            return ham
        return str(ham).strip().lower() in ("1", "true", "evet", "on", "yes")
    if a.tip == "int":
        return int(float(ham))
    if a.tip == "float":
        return float(ham)
    return str(ham)


def _coz(ham: Any) -> Any:
    """Depoya json.dumps ile yazilan degeri geri cozer.

    Sayi ve bool icin ham metin de calisiyordu (float("0.9"), "false" -> False),
    o yuzden hata uzun sure gorunmedi. Ama metin ve secim tipinde tirnaklar
    degerin icinde kaliyordu: "en" yerine '"en"'. Secim tipinde bu dogrulamayi
    patlatip varsayilana dusuruyor, metin tipinde ise sessizce bozuk bir deger
    birakiyordu - panelden degistirilen model adi yeniden baslatmayi atlatamazdi.
    """
    try:
        return json.loads(ham)
    except (TypeError, ValueError):
        return ham


def _sinirla(a: Ayar, d: Any) -> Any:
    if a.tip in ("int", "float"):
        if a.alt is not None:
            d = max(a.alt, d)
        if a.ust is not None:
            d = min(a.ust, d)
        return int(d) if a.tip == "int" else float(d)
    if a.tip == "secim" and a.secenekler and d not in a.secenekler:
        raise ValueError(f"{a.anahtar}: '{d}' geçerli değil. Seçenekler: {a.secenekler}")
    return d


class _Degerler:
    """A.SILENCE_SEC şeklinde canlı okuma sağlar."""

    def __init__(self) -> None:
        object.__setattr__(self, "_d", {})

    def __getattr__(self, k: str) -> Any:
        d = object.__getattribute__(self, "_d")
        if k not in d:
            raise AttributeError(f"bilinmeyen ayar: {k}")
        return d[k]

    def __setattr__(self, k: str, v: Any) -> None:
        raise AttributeError("ayarları doğrudan değiştirme — ayarla() kullan")


A = _Degerler()
_aboneler: list[Callable[[str, Any], None]] = []


def yukle() -> None:
    """.env varsayılanlarını al, üstüne SQLite'taki değişiklikleri uygula."""
    d = object.__getattribute__(A, "_d")
    for a in SEMA:
        d[a.anahtar] = _cevir(a, os.getenv(a.anahtar))
    try:
        for satir in store.oku("SELECT anahtar, deger FROM ayar"):
            a = INDEKS.get(satir["anahtar"])
            if a:
                try:
                    d[a.anahtar] = _sinirla(a, _cevir(a, _coz(satir["deger"])))
                except Exception:
                    log.warning("kayıtlı ayar okunamadı: %s", a.anahtar)
    except Exception:
        log.warning("ayar tablosu okunamadı, .env varsayılanları kullanılıyor", exc_info=True)


def ayarla(anahtar: str, deger: Any, kaynak: str = "panel") -> Any:
    a = INDEKS.get(anahtar)
    if a is None:
        raise KeyError(f"bilinmeyen ayar: {anahtar}")
    yeni = _sinirla(a, _cevir(a, deger))
    d = object.__getattribute__(A, "_d")
    eski = d.get(anahtar)
    if eski == yeni:
        return yeni
    d[anahtar] = yeni
    store.yaz("INSERT INTO ayar (anahtar, deger, guncellendi) VALUES (?,?,?) "
             "ON CONFLICT(anahtar) DO UPDATE SET deger=excluded.deger, guncellendi=excluded.guncellendi",
             (anahtar, json.dumps(yeni, ensure_ascii=False), time.time()))
    store.yaz("INSERT INTO ayar_gecmis (zaman, anahtar, eski, yeni, kaynak) VALUES (?,?,?,?,?)",
             (time.time(), anahtar, str(eski), str(yeni), kaynak))
    log.info("ayar: %s  %s -> %s  (%s)", anahtar, eski, yeni, kaynak)
    for f in list(_aboneler):
        try:
            f(anahtar, yeni)
        except Exception:
            log.exception("ayar abonesi hata verdi")
    return yeni


def sifirla(anahtar: str) -> Any:
    """Ayarı .env / şema varsayılanına döndürür."""
    a = INDEKS[anahtar]
    store.yaz("DELETE FROM ayar WHERE anahtar=?", (anahtar,))
    return ayarla(anahtar, _cevir(a, os.getenv(a.anahtar)), kaynak="sıfırla")


def dinle(f: Callable[[str, Any], None]) -> None:
    _aboneler.append(f)


def hepsi() -> list[dict]:
    """Panel için: şema + güncel değer + varsayılandan sapma."""
    d = object.__getattribute__(A, "_d")
    # Etiketler panelin dilinde. Sema Turkce; settings_en.py yalnizca metni
    # cevirir, eksik anahtar Turkceye duser.
    ing = d.get("LANG") == "en"
    out = []
    for a in SEMA:
        vars_ = _cevir(a, os.getenv(a.anahtar))
        etiket, aciklama = a.etiket, a.aciklama
        if ing:
            etiket, aciklama = settings_en.EN.get(a.anahtar, (etiket, aciklama))
        out.append({
            "anahtar": a.anahtar, "tip": a.tip, "grup": a.grup, "etiket": etiket,
            "aciklama": aciklama, "alt": a.alt, "ust": a.ust, "adim": a.adim,
            "secenekler": a.secenekler, "deger": d.get(a.anahtar),
            "varsayilan": vars_, "degisti": d.get(a.anahtar) != vars_,
            "yeniden_baslat": a.yeniden_baslat,
        })
    return out


def imza() -> str:
    """Güncel ayarların kısa parmak izi — her turla birlikte kaydedilir ki
    'şu ayarla ortalama gecikme neydi' sorusu sonradan cevaplanabilsin."""
    d = object.__getattribute__(A, "_d")
    ham = json.dumps({k: d[k] for k in sorted(d)}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(ham.encode("utf-8")).hexdigest()[:10]


def gecmis(n: int = 50) -> list[dict]:
    return store.oku("SELECT * FROM ayar_gecmis ORDER BY id DESC LIMIT ?", (n,))


yukle()
