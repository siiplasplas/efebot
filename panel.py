"""
Efebot kontrol merkezi — localhost'ta çalışan canlı gösterge ve yönetim paneli.

Bot ile AYNI süreçte, aynı asyncio döngüsünde koşar (bot.py içinden başlatılır);
böylece botun kendi nesnelerine doğrudan bakar, ayrı süreç senkronizasyonu gerekmez.

Canlı akış SSE ile gider. Dış bağımlılık (CDN, htmx, grafik kütüphanesi) yok —
ağ koptuğunda panelin de çökmemesi için tüm JS/CSS dosyanın içinde, grafikler Canvas.

    http://127.0.0.1:8765
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import deque
from typing import Any, Callable

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

import settings
import store
import training
import recorder as kayit_mod
import audio as ses_mod
from settings import A

log = logging.getLogger("efebot.panel")

PORT = int(os.getenv("PANEL_PORT", "8765"))
HOST = os.getenv("PANEL_HOST", "127.0.0.1")
MAX_OLAY = 400
MAX_OLCUM = 200

# $/1M token (girdi, çıktı). Cache okuma girdinin 0.1'i.
FIYAT = {"claude-opus-5": (5.0, 25.0), "claude-sonnet-5": (2.0, 10.0),
         "claude-haiku-4-5": (1.0, 5.0)}
TTS_FIYAT = {"eleven_flash_v2_5": 0.05, "eleven_turbo_v2_5": 0.05,
             "eleven_multilingual_v2": 0.10, "eleven_v3": 0.10}
STT_SAAT = 0.04


def claude_maliyet(model: str, giris: int, cache: int, cikis: int) -> float:
    pi, po = FIYAT.get(model, (2.0, 10.0))
    return (giris * pi + cache * pi * 0.1 + cikis * po) / 1e6


class Panel:
    def __init__(self) -> None:
        self.olaylar: deque[dict] = deque(maxlen=MAX_OLAY)
        self.turlar: deque[dict] = deque(maxlen=MAX_OLCUM)
        self.aboneler: set[asyncio.Queue] = set()
        self.baslangic = time.time()
        self.sayac = 0
        self.harcama = {"beyin": 0.0, "tts": 0.0, "stt": 0.0}
        self.oturum_id: int | None = None
        self.durum: dict[str, Any] = {"bagli": False, "kanal": None, "dave": None, "stt": None}
        self.durum_saglayici: Callable[[], dict] | None = None
        self.komut: dict[str, Callable] = {}
        self.sahne: dict[str, Any] = {}      # /sahne sayfasinin son durumu
        self.sahne_kalp: float = 0.0         # sahne sayfasi en son ne zaman haber verdi      # bot2 doldurur: konus, sustur, cik...

    # ---- yayın ----------------------------------------------------------
    def yayinla(self, tur: str, **alanlar) -> None:
        ev = {"tur": tur, "t": time.time(), "id": self.sayac, **alanlar}
        self.sayac += 1
        self.olaylar.append(ev)
        paket = json.dumps(ev, ensure_ascii=False)
        for q in list(self.aboneler):
            try:
                q.put_nowait(paket)
            except asyncio.QueueFull:
                pass

    def duyuldu(self, konusan: str, metin: str) -> None:
        self.yayinla("duyuldu", konusan=konusan, metin=metin)

    def bilgi(self, mesaj: str, seviye: str = "bilgi") -> None:
        self.yayinla("bilgi", mesaj=mesaj, seviye=seviye)
        try:
            store.olay_ekle("bilgi", mesaj, seviye)
        except Exception:
            pass

    def tur_bitti(self, *, konusan: str, metin: str, cevap: str | None,
                  stt_ms: int, beyin_ms: int, tts_ms: int,
                  model: str, giris_tok: int, cache_tok: int, cikis_tok: int,
                  ses_sn: float = 0.0, prompt: str = "", ornekler: list | None = None) -> None:
        tts_model = A.ELEVEN_MODEL
        usd_b = claude_maliyet(model, giris_tok, cache_tok, cikis_tok)
        usd_t = (len(cevap or "") / 1000.0) * TTS_FIYAT.get(tts_model, 0.05)
        usd_s = (ses_sn / 3600.0) * STT_SAAT
        self.harcama["beyin"] += usd_b
        self.harcama["tts"] += usd_t
        self.harcama["stt"] += usd_s
        kayit = {
            "konusan": konusan, "metin": metin, "cevap": cevap,
            "stt_ms": stt_ms, "beyin_ms": beyin_ms, "tts_ms": tts_ms,
            "toplam_ms": stt_ms + beyin_ms + tts_ms,
            "giris_tok": giris_tok, "cache_tok": cache_tok, "cikis_tok": cikis_tok,
            "usd": usd_b + usd_t + usd_s, "model": model, "tts_model": tts_model,
        }
        try:
            kayit["id"] = store.tur_ekle(
                oturum_id=self.oturum_id, ayar_imza=settings.imza(),
                prompt=prompt, ornekler=ornekler or [], **kayit)
        except Exception:
            log.exception("tur kaydedilemedi")
            kayit["id"] = None
        self.turlar.append(kayit)
        self.yayinla("tur", **kayit)

    # ---- istatistik -----------------------------------------------------
    def _ortanca(self, alan: str) -> int:
        v = sorted(t[alan] for t in self.turlar)
        return int(v[len(v) // 2]) if v else 0

    def istatistik(self) -> dict:
        n = len(self.turlar)
        konustu = sum(1 for t in self.turlar if t["cevap"])
        susma_usd = sum(t["usd"] for t in self.turlar if not t["cevap"])
        toplam_usd = sum(self.harcama.values())
        return {
            "tur": n, "konustu": konustu, "sustu": n - konustu,
            "susma_orani": round((n - konustu) / n * 100) if n else 0,
            "susma_usd_oran": round(susma_usd / toplam_usd * 100) if toplam_usd else 0,
            "stt_ms": self._ortanca("stt_ms"), "beyin_ms": self._ortanca("beyin_ms"),
            "tts_ms": self._ortanca("tts_ms"), "toplam_ms": self._ortanca("toplam_ms"),
            "harcama": {k: round(v, 5) for k, v in self.harcama.items()},
            "harcama_toplam": round(toplam_usd, 5),
            "calisma_sn": int(time.time() - self.baslangic),
            "imza": settings.imza(),
        }

    def anlik(self) -> dict:
        d = dict(self.durum)
        d.update({"model": A.ANTHROPIC_MODEL, "tts_model": A.ELEVEN_MODEL,
                  "persona": A.PERSONA_NAME, "dil": A.LANG})
        if self.durum_saglayici:
            try:
                d.update(self.durum_saglayici())
            except Exception:
                pass
        return {"durum": d, "istatistik": self.istatistik(),
                "olaylar": list(self.olaylar)[-120:]}


panel = Panel()
app = FastAPI(title="Efebot Kontrol Merkezi", docs_url=None, redoc_url=None)


# ---- API ----------------------------------------------------------------
class AyarIstek(BaseModel):
    anahtar: str
    deger: Any


class OyIstek(BaseModel):
    oy: int
    sebep: str = ""


class MetinIstek(BaseModel):
    metin: str


@app.get("/api/durum")
async def api_durum():
    return JSONResponse(panel.anlik())


@app.get("/api/ayarlar")
async def api_ayarlar():
    return JSONResponse({"ayarlar": settings.hepsi(), "imza": settings.imza(),
                         "gecmis": settings.gecmis(25)})


@app.post("/api/ayarlar")
async def api_ayar_degistir(istek: AyarIstek):
    try:
        yeni = settings.ayarla(istek.anahtar, istek.deger, kaynak="panel")
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"anahtar": istek.anahtar, "deger": yeni, "imza": settings.imza()}


@app.post("/api/ayarlar/sifirla")
async def api_ayar_sifirla(istek: AyarIstek):
    try:
        return {"deger": settings.sifirla(istek.anahtar), "imza": settings.imza()}
    except KeyError as e:
        raise HTTPException(400, str(e))


@app.get("/api/turlar")
async def api_turlar(limit: int = 60, q: str = "", oy: int | None = None):
    kosul, par = ["1=1"], []
    if q:
        kosul.append("(metin LIKE ? OR cevap LIKE ? OR konusan LIKE ?)")
        par += [f"%{q}%"] * 3
    if oy is not None:
        kosul.append("oy = ?")
        par.append(oy)
    par.append(min(limit, 300))
    return JSONResponse(store.oku(
        f"SELECT id, zaman, konusan, metin, cevap, stt_ms, beyin_ms, tts_ms, toplam_ms, "
        f"giris_tok, cache_tok, cikis_tok, usd, model, tts_model, ayar_imza, oy "
        f"FROM tur WHERE {' AND '.join(kosul)} ORDER BY id DESC LIMIT ?", par))


@app.get("/api/tur/{tur_id}")
async def api_tur(tur_id: int):
    r = store.tek("SELECT * FROM tur WHERE id=?", (tur_id,))
    if not r:
        raise HTTPException(404, "tur bulunamadı")
    try:
        r["ornekler"] = json.loads(r.get("ornekler") or "[]")
    except Exception:
        r["ornekler"] = []
    return JSONResponse(r)


@app.post("/api/tur/{tur_id}/oy")
async def api_oy(tur_id: int, istek: OyIstek):
    store.oy_ver(tur_id, max(-1, min(1, istek.oy)), istek.sebep)
    return {"ok": True}


@app.get("/api/maliyet")
async def api_maliyet(gun: int = 14):
    return JSONResponse({"gunluk": store.gunluk_harcama(gun), "ozet24": store.ozet(24)})


@app.post("/api/komut/{ad}")
async def api_komut(ad: str, istek: MetinIstek | None = None):
    f = panel.komut.get(ad)
    if not f:
        raise HTTPException(404, f"komut yok: {ad}")
    try:
        sonuc = f(istek.metin if istek else "")
        if asyncio.iscoroutine(sonuc):
            sonuc = await sonuc
        return {"ok": True, "sonuc": sonuc}
    except Exception as e:
        raise HTTPException(500, str(e))


class GeriIstek(BaseModel):
    sahne_id: int
    aday_id: int
    oy: int = 0
    etiketler: list[str] = []
    duzeltme: str = ""


class PuanIstek(BaseModel):
    sahne_id: int
    kazanan_id: int | None = None
    puanlar: dict[str, dict] = {}
    notlar: str = ""


@app.get("/api/egitim/durum")
async def api_eg_durum():
    return JSONResponse(training.istatistik())


@app.post("/api/egitim/sahne-uret")
async def api_eg_sahne(istek: MetinIstek):
    mod = (istek.metin or "yeni").strip()
    if mod == "tekrar":
        return {"eklendi": training.sahne_uret_tekrar(25), "mod": mod}
    return {"eklendi": await training.sahne_uret_yeni(8), "mod": "yeni"}


@app.get("/api/egitim/disa-aktar2")
async def api_eg_export2(bicim: str = "sft"):
    veri = training.disa_aktar2(bicim)
    satirlar = "\n".join(json.dumps(x, ensure_ascii=False) for x in veri)
    return StreamingResponse(iter([satirlar]), media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="efecan-{bicim}.jsonl"'})


@app.get("/api/egitim/sirada")
async def api_eg_sirada():
    """Cevabi BILINMEYEN sahneler — insan katkisinin gercekten oldugu yer.
    Gercek anlar buraya girmez; onlar bedava SFT verisi ve otomatik olcum icin."""
    sahne = training.sirada_yeni()
    if not sahne:
        return JSONResponse({"bitti": True})
    aday = await training.tek_cevap(sahne["id"])
    return JSONResponse({"sahne": sahne, "aday": aday,
                         "etiketler": training.ETIKETLER,
                         "istatistik": training.istatistik()})


@app.post("/api/egitim/geribildirim")
async def api_eg_geri(istek: GeriIstek):
    sonuc = training.geribildirim(istek.sahne_id, istek.aday_id, istek.oy,
                                istek.etiketler, istek.duzeltme)
    import brain as _b
    return {"ok": True, **(sonuc or {}), "havuz": len(_b.POOL)}


@app.post("/api/egitim/puanla")
async def api_eg_puanla(istek: PuanIstek):
    training.puanla(istek.sahne_id, istek.kazanan_id,
                  {int(k): v for k, v in istek.puanlar.items()}, istek.notlar)
    return {"ok": True}


@app.post("/api/egitim/atla")
async def api_eg_atla(istek: PuanIstek):
    training.atla(istek.sahne_id)
    return {"ok": True}


@app.get("/api/egitim/disa-aktar")
async def api_eg_export(bicim: str = "dpo"):
    veri = training.disa_aktar(bicim)
    satirlar = "\n".join(json.dumps(x, ensure_ascii=False) for x in veri)
    return StreamingResponse(iter([satirlar]), media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="efecan-{bicim}.jsonl"'})


class KlipIstek(BaseModel):
    kayit: str
    baslangic: float
    uzunluk: float
    ad: str


class FsIstek(BaseModel):
    url: str
    ad: str


@app.get("/api/ses/liste")
async def api_ses_liste():
    return JSONResponse({"klipler": ses_mod.liste(), "kayitlar": ses_mod.kayit_listesi(),
                         "freesound": bool(ses_mod.FS_ANAHTAR)})


@app.post("/api/ses/yukle")
async def api_ses_yukle(dosya: UploadFile = File(...), ad: str = Form("")):
    veri = await dosya.read()
    if len(veri) > 25 * 1024 * 1024:
        raise HTTPException(400, "dosya 25 MB'den büyük")
    import os as _os
    uz = _os.path.splitext(dosya.filename or "")[1] or ".mp3"
    try:
        return ses_mod.kaydet_yukleme(ad or _os.path.splitext(dosya.filename or "klip")[0], veri, uz)
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.post("/api/ses/klip")
async def api_ses_klip(istek: KlipIstek):
    try:
        return ses_mod.klip_kes(istek.kayit, istek.baslangic, istek.uzunluk, istek.ad)
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.get("/api/ses/freesound")
async def api_freesound(q: str):
    try:
        return JSONResponse(ses_mod.freesound_ara(q))
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.post("/api/ses/freesound-indir")
async def api_freesound_indir(istek: FsIstek):
    try:
        return ses_mod.freesound_indir(istek.url, istek.ad)
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.post("/api/ses/onizle")
async def api_ses_onizle(istek: MetinIstek):
    """Metni seslendirir ama Discord'a GONDERMEZ — panelde dinlenir.
    Sacma bir cumleyi kanalda calmadan once duymayi saglar."""
    import httpx as _hx
    metin = (istek.metin or "").strip()
    if not metin:
        raise HTTPException(400, "metin bos")
    anahtar = os.getenv("ELEVENLABS_API_KEY", "")
    ses_id = os.getenv("ELEVEN_VOICE_ID", "")
    if not anahtar or not ses_id:
        raise HTTPException(400, "ElevenLabs ayarlari eksik")
    async with _hx.AsyncClient(timeout=60) as c:
        r = await c.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{ses_id}",
            headers={"xi-api-key": anahtar},
            json={"text": metin, "model_id": A.ELEVEN_MODEL,
                  "voice_settings": {"stability": A.TTS_STABILITY,
                                     "similarity_boost": A.TTS_SIMILARITY,
                                     "style": A.TTS_STYLE, "speed": A.TTS_SPEED}})
    if r.status_code != 200:
        raise HTTPException(400, r.text[:200])
    return StreamingResponse(iter([r.content]), media_type="audio/mpeg")


class UrlIstek(BaseModel):
    url: str
    ad: str = ""
    baslangic: float = 0.0
    uzunluk: float = 0.0


class PadIstek(BaseModel):
    secim: list[int] = []
    n: int = 40


@app.post("/api/ses/url")
async def api_ses_url(istek: UrlIstek):
    """YouTube vb. baglantidan ses ceker. Uzun videoda baslangic+uzunluk ver,
    tamamini indirmeden sadece o kesiti alir."""
    try:
        return await asyncio.to_thread(
            ses_mod.url_indir, istek.url, istek.ad, istek.baslangic, istek.uzunluk)
    except Exception as e:
        raise HTTPException(400, str(e)[:250])


class BaslangicIstek(BaseModel):
    dosya: str
    baslangic: float


@app.post("/api/ses/baslangic")
async def api_ses_baslangic(istek: BaslangicIstek):
    """Klibin kacinci saniyeden calacagini kalici olarak kaydeder."""
    try:
        return {"baslangic": ses_mod.baslangic_yaz(istek.dosya, istek.baslangic)}
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.get("/api/ses/kayit-onizle")
async def api_kayit_onizle(kayit: str, baslangic: float, sn: float):
    """Kayittan kesiti dosyaya yazmadan akitir — adayi kesmeden once dinlemek icin."""
    try:
        veri = await asyncio.to_thread(ses_mod.kesit_akit, kayit, baslangic, sn)
    except Exception as e:
        raise HTTPException(400, str(e)[:200])
    return StreamingResponse(iter([veri]), media_type="audio/mpeg")


@app.get("/api/ses/soundpad")
async def api_soundpad(n: int = 40):
    """Kayittan cikarilmis, en cok kullandigi kisa replikler."""
    return JSONResponse(ses_mod.persona_klipleri(n=n))


@app.post("/api/ses/soundpad-kes")
async def api_soundpad_kes(istek: PadIstek):
    """Secilen adaylari gercek kayittan kesip kutuphaneye ekler."""
    adaylar = ses_mod.persona_klipleri(n=max(istek.n, max(istek.secim or [0]) + 1))
    eklendi = []
    for i in (istek.secim or []):
        if not (0 <= i < len(adaylar)):
            continue
        a = adaylar[i]
        try:
            eklendi.append(await asyncio.to_thread(
                ses_mod.klip_kes, a["dosya"], max(0.0, a["baslangic"] - 0.12),
                a["sn"] + 0.28, a["metin"][:38]))
        except Exception as e:
            log.warning("klip kesilemedi: %s", e)
    return {"eklendi": eklendi}


@app.get("/api/ses/dinle/{dosya}")
async def api_ses_dinle(dosya: str):
    try:
        return FileResponse(ses_mod.yol(dosya), media_type="audio/mpeg")
    except Exception:
        raise HTTPException(404, "klip yok")


@app.delete("/api/ses/{dosya}")
async def api_ses_sil(dosya: str):
    try:
        ses_mod.sil(dosya)
        return {"ok": True}
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


class VideoUrlIstek(BaseModel):
    url: str
    ad: str = ""
    baslangic: float = 0.0
    uzunluk: float = 0.0
    kalite: int = 720


class SahneIstek(BaseModel):
    dosya: str = ""
    komut: str = "oynat"       # oynat | dur | devam | bitir
    baslangic: float = 0.0
    dongu: bool = False


@app.get("/api/video/liste")
async def api_video_liste():
    return JSONResponse(ses_mod.video_liste())


@app.post("/api/video/yukle")
async def api_video_yukle(dosya: UploadFile = File(...), ad: str = Form("")):
    veri = await dosya.read()
    if len(veri) > 400 * 1024 * 1024:
        raise HTTPException(400, "dosya 400 MB'den büyük")
    import os as _os
    uz = _os.path.splitext(dosya.filename or "")[1] or ".mp4"
    try:
        return ses_mod.video_kaydet(ad or _os.path.splitext(dosya.filename or "video")[0], veri, uz)
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.post("/api/video/url")
async def api_video_url(istek: VideoUrlIstek):
    try:
        return await asyncio.to_thread(ses_mod.video_url_indir, istek.url, istek.ad,
                                       istek.baslangic, istek.uzunluk, istek.kalite)
    except Exception as e:
        raise HTTPException(400, str(e)[:250])


@app.get("/api/video/dosya/{dosya}")
async def api_video_dosya(dosya: str):
    try:
        return FileResponse(ses_mod.video_yol(dosya))
    except Exception:
        raise HTTPException(404, "video yok")


@app.delete("/api/video/{dosya}")
async def api_video_sil(dosya: str):
    try:
        ses_mod.video_sil(dosya)
        return {"ok": True}
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.post("/api/sahne")
async def api_sahne(istek: SahneIstek):
    """Sahneye komut yollar. /sahne sayfasi SSE ile dinliyor."""
    panel.sahne = {"dosya": istek.dosya, "komut": istek.komut,
                   "baslangic": istek.baslangic, "dongu": istek.dongu}
    panel.yayinla("sahne", **panel.sahne)
    return {"ok": True, **panel.sahne}


@app.get("/api/sahne")
async def api_sahne_durum():
    import time as _t
    son = getattr(panel, "sahne_kalp", 0)
    return JSONResponse({**(getattr(panel, "sahne", {}) or {}),
                         "acik": bool(son and _t.time() - son < 25),
                         "son_gorulme": son})


@app.post("/api/sahne/merhaba")
async def api_sahne_merhaba():
    """Sahne sayfasi acik oldugunu bildirir — panel 'yayin hazir' gosterebilsin."""
    import time as _t
    panel.sahne_kalp = _t.time()
    return {"ok": True}


@app.get("/api/kayit/oturumlar")
async def api_kayit_oturumlar():
    return JSONResponse(kayit_mod.oturumlar())


@app.get("/api/kayit/{oturum}")
async def api_kayit_satirlar(oturum: str, efecan: int = 0):
    try:
        return JSONResponse(kayit_mod.satirlar(oturum, bool(efecan)))
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.get("/api/kayit/{oturum}/ses/{dosya}")
async def api_kayit_ses(oturum: str, dosya: str):
    try:
        return FileResponse(kayit_mod.ses_yolu(oturum, dosya), media_type="audio/ogg")
    except Exception:
        raise HTTPException(404, "ses yok")


@app.get("/api/kayit/{oturum}/havuz-adaylari")
async def api_kayit_adaylar(oturum: str):
    try:
        return JSONResponse(kayit_mod.havuz_adaylari(oturum))
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


@app.post("/api/kayit/{oturum}/havuza-ekle")
async def api_kayit_havuza(oturum: str):
    try:
        adaylar = kayit_mod.havuz_adaylari(oturum)
        n = kayit_mod.havuza_yaz(adaylar)
        import brain as _b
        _b.POOL = _b.load_pool()
        return {"eklendi": n, "havuz": len(_b.POOL)}
    except Exception as e:
        raise HTTPException(400, str(e)[:200])


class SttIstek(BaseModel):
    oturum: str
    satir: int
    duyulan: str
    dogru: str
    ses: str = ""


@app.post("/api/stt/duzeltme")
async def api_stt_duzeltme(istek: SttIstek):
    """'Yanlis duydu' duzeltmesi. Girilen dogru metnin kelimeleri Whisper
    ipucuna girer, yani ayni hata bir daha yapilmasin diye beslenir."""
    import time as _t
    store.yaz("INSERT INTO stt_duzeltme (zaman, oturum, satir, duyulan, dogru, ses) "
             "VALUES (?,?,?,?,?,?)",
             (_t.time(), istek.oturum, istek.satir, istek.duyulan, istek.dogru, istek.ses))
    import stt as _stt
    _stt.ipucu(taze=True)          # ipucunu hemen yenile
    return {"ok": True, "ipucu_uzunluk": len(_stt.ipucu())}


@app.get("/api/stt/durum")
async def api_stt_durum():
    """Duzeltmeler + uretilen ipucu + en cok yanlis duyulan kelimeler."""
    import stt as _stt
    import collections
    duz = store.oku("SELECT * FROM stt_duzeltme ORDER BY id DESC LIMIT 200")
    sayac: collections.Counter = collections.Counter()
    for d in duz:
        duyulan = {k.lower() for k in _stt._kelimeler(d["duyulan"])}
        for k in _stt._kelimeler(d["dogru"]):
            if k.lower() not in duyulan and k.lower() not in _stt.YAYGIN:
                sayac[k] += 1
    return JSONResponse({
        "duzeltme": duz[:60],
        "toplam": len(duz),
        "ipucu": _stt.ipucu(),
        "kacirilan": [{"kelime": k, "n": n} for k, n in sayac.most_common(25)],
    })


@app.get("/sahne", response_class=HTMLResponse)
async def sahne_sayfasi():
    return HTMLResponse(SAHNE)


@app.get("/akis")
async def akis():
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    panel.aboneler.add(q)

    async def uret():
        try:
            yield "data: {\"tur\":\"baglandi\"}\n\n"
            while True:
                try:
                    yield f"data: {await asyncio.wait_for(q.get(), timeout=20.0)}\n\n"
                except asyncio.TimeoutError:
                    yield ": kalp\n\n"
        finally:
            panel.aboneler.discard(q)

    return StreamingResponse(uret(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


UI_DOSYA = __import__("pathlib").Path(__file__).parent / "panel_ui.html"


@app.get("/", response_class=HTMLResponse)
async def kok():
    """Arayuzu panel_ui.html'den sunar.

    Eskiden burada gomulu bir yedek arayuz vardi. Iki arayuz birbirinden
    kayiyordu (yedek surumde Kayitlar sekmesi hic yoktu) ve hangisinin
    goruldugu belirsizdi. Dosya depoyla birlikte geliyor; yoksa bu bir
    paketleme hatasidir, calisma zamaninda gizlenecek bir durum degil.
    """
    try:
        return HTMLResponse(UI_DOSYA.read_text(encoding="utf-8"))
    except OSError as exc:
        log.error("panel_ui.html okunamadi: %s", exc)
        return HTMLResponse(
            "<h1>panel_ui.html bulunamadi</h1>"
            f"<p>Beklenen yer: <code>{UI_DOSYA}</code></p>",
            status_code=500,
        )


SAHNE = r"""<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><title>Efebot Sahne</title>
<style>
html,body{margin:0;height:100%;background:#000;overflow:hidden}
video{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:#000}
.katman{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;
 justify-content:center;gap:14px;text-align:center;font:600 22px/1.4 system-ui,sans-serif;
 letter-spacing:.04em;color:#2f2f2f;background:#000}
.katman.gizle{display:none}
.katman small{font-size:14px;font-weight:400;color:#1e1e1e;max-width:40ch;line-height:1.6}
.nasil{text-align:left;font-size:14px;font-weight:400;color:#3a3a3a;line-height:1.7;
 max-width:46ch;margin:0;padding-left:22px}
.nasil b{color:#5a5a5a}
kbd{font:600 12px/1 ui-monospace,monospace;background:#1a1a1a;color:#777;
 padding:3px 6px;border-radius:3px;border:1px solid #262626}
#tikla{background:#000c;color:#ff7a1a;cursor:pointer}
#tikla b{font-size:30px;letter-spacing:.06em}
#tikla small{color:#8a8a8a}
#bitti{background:none;pointer-events:none;justify-content:flex-end;padding-bottom:34px}
#bitti span{background:#0009;color:#666;font-size:13px;font-weight:500;padding:5px 14px;border-radius:3px}
</style></head><body>
<video id="v" playsinline></video>

<div class="katman" id="bos">
  <b>SAHNE HAZIR</b>
  <ol class="nasil">
    <li>Discord'da <b>ses kanalına gir</b></li>
    <li>Sol altta, sesin/mikrofonun yanındaki <b>ekran paylaşma</b> simgesine bas
        (içinde ok olan monitör)</li>
    <li>Açılan pencerede <b>Uygulamalar</b> sekmesinden <b>bu pencereyi</b> seç
        (Efebot Sahne)</li>
    <li><b>Ses</b> anahtarının açık olduğundan emin ol — kapalıysa video sessiz gider</li>
    <li><b>Canlı Yayına Geç</b>'e bas</li>
  </ol>
  <small><kbd>F</kbd> tam ekran yapar — tarayıcı çubukları görünmesin diye önce ona bas.
  Sonra panelden video seç, burada oynar.</small>
</div>

<div class="katman gizle" id="tikla">
  <b>BAŞLATMAK İÇİN TIKLA</b>
  <small>Tarayıcı sesli videoyu kendiliğinden başlatmıyor. Bir kez tıkla — bu pencere
  açık kaldığı sürece bir daha sormaz.</small>
</div>

<div class="katman gizle" id="bitti"><span>video bitti — panelden yenisini seç</span></div>

<script>
const v=document.getElementById("v"),bos=document.getElementById("bos"),
      tikla=document.getElementById("tikla"),bitti=document.getElementById("bitti");
const goster=el=>{[bos,tikla,bitti].forEach(x=>x.classList.toggle("gizle",x!==el));
                  if(!el)[bos,tikla,bitti].forEach(x=>x.classList.add("gizle"))};
let acildi=false;   // kullanici bir kez tikladiysa otomatik oynatma serbest

function oynat(){
  return v.play().then(()=>{acildi=true;goster(null)})
    .catch(()=>{ if(!acildi)goster(tikla) });
}
function uygula(s){
  if(!s||!s.komut)return;
  if(s.komut==="bitir"){v.pause();v.removeAttribute("src");v.load();goster(bos);return}
  if(s.komut==="dur"){v.pause();return}
  if(s.komut==="devam"){oynat();return}
  if(s.komut==="oynat"&&s.dosya){
    goster(null);
    v.loop=!!s.dongu;
    v.src="/api/video/dosya/"+encodeURIComponent(s.dosya);
    v.onloadedmetadata=()=>{ if(s.baslangic)v.currentTime=s.baslangic; oynat(); };
  }
}
/* Video bitince siyah katman ACMIYORUZ — son kare ekranda kalir, yayinin
   ortasinda ekran kararmaz. Sadece kucuk bir not dusulur. */
v.onended=()=>{ if(!v.loop)goster(bitti) };
v.onplay=()=>{ if(!bitti.classList.contains("gizle"))goster(null) };

tikla.onclick=()=>{ acildi=true; oynat() };
addEventListener("keydown",e=>{
  if(e.key===" "){e.preventDefault(); v.paused?oynat():v.pause()}
  else if(e.key.toLowerCase()==="f"){ e.preventDefault();
    document.fullscreenElement?document.exitFullscreen()
      :document.documentElement.requestFullscreen().catch(()=>{}) }
});

const kalp=()=>fetch("/api/sahne/merhaba",{method:"POST"}).catch(()=>{});
kalp(); setInterval(kalp,10000);
fetch("/api/sahne").then(r=>r.json()).then(uygula).catch(()=>{});
const es=new EventSource("/akis");
es.onmessage=m=>{ try{const e=JSON.parse(m.data); if(e.tur==="sahne")uygula(e)}catch(x){} };
</script></body></html>
"""


_sunucu_acik = False


async def baslat() -> None:
    """Panel sunucusunu baslatir; zaten acikken cagrilirsa hemen doner.

    Bot'un on_ready'si HER yeniden baglanista tetikleniyor. Koruma olmadan
    ikinci cagri 8765'i tekrar baglamaya calisip OSError 10048 firlatiyor ve
    yakalanmadigi icin tum sureci oldurüyordu (26 Agu, DNS kopmasi sonrasi).
    """
    global _sunucu_acik
    if _sunucu_acik:
        log.debug("panel zaten acik, yeniden baslatilmadi")
        return
    _sunucu_acik = True
    import uvicorn
    cfg = uvicorn.Config(app, host=HOST, port=PORT, log_level="warning",
                         access_log=False, lifespan="off")
    log.info("panel: http://%s:%d", HOST, PORT)
    try:
        await uvicorn.Server(cfg).serve()
    finally:
        _sunucu_acik = False


