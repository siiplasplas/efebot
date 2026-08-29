"""
Kalıcı depo — SQLite. Bot ve panel aynı süreçte olduğu için tek bağlantı yeter.

Neden SQLite: kurulum yok, tek dosya, Python'da yerleşik. Bot yeniden başlasa da
geçmiş, maliyet, ayar değişiklikleri ve ölçüm sonuçları kalır — panelin tarihçe,
grafik ve "hangi ayar daha iyiydi" karşılaştırması yapabilmesinin ön koşulu bu.

Yazma işlemleri kilit altında; okumalar WAL sayesinde yazmayı bloklamaz.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import os
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger("efebot.depo")
ROOT = Path(__file__).parent
# Demo ve testin gercek gecmisi, maliyeti ve egitim kuyrugunu gormemesi
# icin yol disaridan verilebiliyor.
DB = Path(os.getenv("EFEBOT_DB") or ROOT / "efebot.db")

_kilit = threading.RLock()
_baglanti: sqlite3.Connection | None = None

SEMA = """
CREATE TABLE IF NOT EXISTS oturum (
    id          INTEGER PRIMARY KEY,
    baslangic   REAL NOT NULL,
    bitis       REAL,
    kanal       TEXT,
    katilimcilar TEXT
);

CREATE TABLE IF NOT EXISTS tur (
    id          INTEGER PRIMARY KEY,
    zaman       REAL NOT NULL,
    oturum_id   INTEGER REFERENCES oturum(id),
    konusan     TEXT,
    metin       TEXT,
    cevap       TEXT,                       -- NULL ise bot sustu
    stt_ms      INTEGER DEFAULT 0,
    beyin_ms    INTEGER DEFAULT 0,
    tts_ms      INTEGER DEFAULT 0,
    toplam_ms   INTEGER DEFAULT 0,
    giris_tok   INTEGER DEFAULT 0,
    cache_tok   INTEGER DEFAULT 0,
    cikis_tok   INTEGER DEFAULT 0,
    usd         REAL DEFAULT 0,
    model       TEXT,
    tts_model   TEXT,
    ayar_imza   TEXT,                       -- o anki ayarların parmak izi
    prompt      TEXT,                       -- Claude'a giden tam metin
    ornekler    TEXT,                       -- JSON: seçilen örnekler + skorlar
    oy          INTEGER DEFAULT 0,          -- -1 kötü / 0 nötr / +1 iyi
    oy_sebep    TEXT
);
CREATE INDEX IF NOT EXISTS ix_tur_zaman ON tur(zaman);
CREATE INDEX IF NOT EXISTS ix_tur_oy    ON tur(oy);

CREATE TABLE IF NOT EXISTS olay (
    id       INTEGER PRIMARY KEY,
    zaman    REAL NOT NULL,
    tur      TEXT,          -- bilgi | hata | kopma | ayar | sistem
    seviye   TEXT,          -- bilgi | uyari | hata
    mesaj    TEXT,
    detay    TEXT
);
CREATE INDEX IF NOT EXISTS ix_olay_zaman ON olay(zaman);

CREATE TABLE IF NOT EXISTS ayar (
    anahtar     TEXT PRIMARY KEY,
    deger       TEXT,
    guncellendi REAL
);

CREATE TABLE IF NOT EXISTS ayar_gecmis (
    id      INTEGER PRIMARY KEY,
    zaman   REAL NOT NULL,
    anahtar TEXT,
    eski    TEXT,
    yeni    TEXT,
    kaynak  TEXT
);

CREATE TABLE IF NOT EXISTS ornek (
    id          INTEGER PRIMARY KEY,
    ctx         TEXT,
    reply       TEXT,
    kaynak      TEXT,
    kalite      INTEGER DEFAULT 0,    -- elle etiket: -1 kötü, 0 belirsiz, 1 iyi
    secildi     INTEGER DEFAULT 0,    -- kaç kez prompt'a girdi
    son_secim   REAL,
    aktif       INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS sahne (
    id           INTEGER PRIMARY KEY,
    olusturuldu  REAL NOT NULL,
    mod          TEXT,        -- gercek | tekrar | uretilmis
    baglam       TEXT,        -- konusma dokumu (son birkac satir)
    gercek_cevap TEXT,        -- mod=gercek ise: Efecan o an ne demis (altin standart)
    kaynak       TEXT,        -- nereden geldi (havuz indeksi, tur id...)
    kazanan_id   INTEGER,     -- secilen aday
    notlar       TEXT,
    puanlandi    REAL,
    atlandi      INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_sahne_durum ON sahne(puanlandi, atlandi);

CREATE TABLE IF NOT EXISTS aday (
    id         INTEGER PRIMARY KEY,
    sahne_id   INTEGER REFERENCES sahne(id),
    metin      TEXT,          -- NULL/bos = [SUS]
    model      TEXT,
    ayar_imza  TEXT,
    uretim     TEXT,          -- JSON: bu adayda neyi degistirdik
    ms         INTEGER,
    tok_giris  INTEGER, tok_cache INTEGER, tok_cikis INTEGER, usd REAL,
    -- bes boyut, 1-5 (0 = puanlanmadi)
    agiz INTEGER DEFAULT 0, icerik INTEGER DEFAULT 0, baglam INTEGER DEFAULT 0,
    tazelik INTEGER DEFAULT 0, karar INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_aday_sahne ON aday(sahne_id);

CREATE TABLE IF NOT EXISTS degerlendirme (
    id         INTEGER PRIMARY KEY,
    zaman      REAL NOT NULL,
    ayar_imza  TEXT,
    model      TEXT,
    n          INTEGER,
    uslup      REAL,      -- üslup mesafesi (düşük = iyi)
    susma      REAL,      -- susma isabeti (yüksek = iyi)
    drift      REAL,
    notlar     TEXT
);
"""


# Semaya sonradan eklenen sutunlar. CREATE TABLE IF NOT EXISTS mevcut bir
# tabloyu degistirmez, yani yeni bir sutun yalnizca temiz kurulumda olusur ve
# eski veritabani sessizce eksik kalir. Bunun tersi de yasandi: gelistirme
# veritabaninda elle eklenen sutunlar semaya hic girmedi, depoyu klonlayan
# herkes "no such column: duzeltme" ile karsilasti. Liste her iki yonu de
# kapatiyor.
_EK_SUTUNLAR: dict[str, dict[str, str]] = {
    "aday": {
        "oy": "INTEGER DEFAULT 0",
        "etiket": "TEXT",
        "duzeltme": "TEXT",
    },
}


def _goc(c: sqlite3.Connection) -> None:
    """Eksik sutunlari ekler. Var olan veriye dokunmaz."""
    for tablo, sutunlar in _EK_SUTUNLAR.items():
        mevcut = {r[1] for r in c.execute(f"PRAGMA table_info({tablo})")}
        if not mevcut:
            continue  # tablo yok; SEMA zaten olusturacak
        for ad, tip in sutunlar.items():
            if ad not in mevcut:
                c.execute(f"ALTER TABLE {tablo} ADD COLUMN {ad} {tip}")
                log.info("goc: %s.%s eklendi", tablo, ad)


def baglan() -> sqlite3.Connection:
    global _baglanti
    with _kilit:
        if _baglanti is None:
            _baglanti = sqlite3.connect(DB, check_same_thread=False)
            _baglanti.row_factory = sqlite3.Row
            _baglanti.execute("PRAGMA journal_mode=WAL")
            _baglanti.execute("PRAGMA synchronous=NORMAL")
            _baglanti.executescript(SEMA)
            _goc(_baglanti)
            _baglanti.commit()
            log.info("depo hazır: %s", DB.name)
        return _baglanti


def yaz(sql: str, parametre: Iterable = ()) -> int:
    with _kilit:
        c = baglan()
        im = c.execute(sql, tuple(parametre))
        c.commit()
        return im.lastrowid or 0


def oku(sql: str, parametre: Iterable = ()) -> list[dict]:
    with _kilit:
        c = baglan()
        return [dict(r) for r in c.execute(sql, tuple(parametre)).fetchall()]


def tek(sql: str, parametre: Iterable = ()) -> dict | None:
    r = oku(sql, parametre)
    return r[0] if r else None


# ---- yüksek seviye yardımcılar ------------------------------------------

def tur_ekle(**a: Any) -> int:
    a.setdefault("zaman", time.time())
    for k in ("ornekler",):
        if isinstance(a.get(k), (list, dict)):
            a[k] = json.dumps(a[k], ensure_ascii=False)
    alanlar = ", ".join(a)
    yer = ", ".join("?" * len(a))
    return yaz(f"INSERT INTO tur ({alanlar}) VALUES ({yer})", a.values())


def olay_ekle(tur: str, mesaj: str, seviye: str = "bilgi", detay: str = "") -> int:
    return yaz("INSERT INTO olay (zaman, tur, seviye, mesaj, detay) VALUES (?,?,?,?,?)",
               (time.time(), tur, seviye, mesaj, detay))


def oy_ver(tur_id: int, oy: int, sebep: str = "") -> None:
    yaz("UPDATE tur SET oy=?, oy_sebep=? WHERE id=?", (oy, sebep, tur_id))


def oturum_ac(kanal: str, katilimcilar: list[str] | None = None) -> int:
    return yaz("INSERT INTO oturum (baslangic, kanal, katilimcilar) VALUES (?,?,?)",
               (time.time(), kanal, json.dumps(katilimcilar or [], ensure_ascii=False)))


def oturum_kapat(oturum_id: int) -> None:
    yaz("UPDATE oturum SET bitis=? WHERE id=? AND bitis IS NULL", (time.time(), oturum_id))


def gunluk_harcama(gun: int = 14) -> list[dict]:
    """Son N günün günlük toplamı — panelin maliyet grafiği için."""
    return oku("""
        SELECT date(zaman, 'unixepoch', 'localtime') AS gun,
               COUNT(*) AS tur,
               SUM(CASE WHEN cevap IS NOT NULL THEN 1 ELSE 0 END) AS konustu,
               ROUND(SUM(usd), 5) AS usd
        FROM tur
        WHERE zaman > ?
        GROUP BY gun ORDER BY gun
    """, (time.time() - gun * 86400,))


def ozet(saat: int = 24) -> dict:
    r = tek("""
        SELECT COUNT(*) AS tur,
               SUM(CASE WHEN cevap IS NOT NULL THEN 1 ELSE 0 END) AS konustu,
               ROUND(SUM(usd), 5) AS usd,
               ROUND(SUM(CASE WHEN cevap IS NULL THEN usd ELSE 0 END), 5) AS susma_usd,
               SUM(cache_tok) AS cache_tok, SUM(giris_tok) AS giris_tok
        FROM tur WHERE zaman > ?
    """, (time.time() - saat * 3600,)) or {}
    return {k: (v or 0) for k, v in r.items()}
