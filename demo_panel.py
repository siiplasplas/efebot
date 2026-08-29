"""Paneli sahte veriyle ayaga kaldirir - Discord ve API anahtari gerekmez.

    python demo_panel.py
    python demo_panel.py --lang en --port 8766

Amac arayuzu gelistirirken ve ekran goruntusu alirken botu calistirmak
zorunda kalmamak. Gercek kullanim icin bot2.py.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import pathlib
import random
import tempfile
import time
import wave

# Klasorleri import'tan ONCE ayarla: ses.py ve kayit.py yollari modul
# yuklenirken okuyor. Demo, gercek ses kutuphanesini ve kayitlari gormemeli.
_GECICI = pathlib.Path(tempfile.mkdtemp(prefix="efebot-demo-"))
for _ad in ("sesler", "kayitlar", "oturumlar", "videolar"):
    (_GECICI / _ad).mkdir()
os.environ["SESLER_KLASOR"] = str(_GECICI / "sesler")
os.environ["KAYITLAR_KLASOR"] = str(_GECICI / "kayitlar")
os.environ["OTURUMLAR_KLASOR"] = str(_GECICI / "oturumlar")
os.environ["VIDEOLAR_KLASOR"] = str(_GECICI / "videolar")
# Gercek veritabani demoda hic acilmasin: gecmis, maliyet ve egitim
# kuyrugu gercek kisilerin konusmalarindan olusuyor.
os.environ["EFEBOT_DB"] = str(_GECICI / "demo.db")

import ayarlar  # noqa: E402
import depo  # noqa: E402
import panel as panel_mod  # noqa: E402
import ses as ses_mod  # noqa: E402
from ayarlar import A  # noqa: E402

TR = [
    ("Halit", "efe naptin lan", "hicbir sey amk oturuyorum"),
    ("Kaan", "aksam raid var mi", None),
    ("Halit", "efecan sen ne dersin", "bana ne soruyorsun ya"),
    ("Mert", "bu adam bot mu", "senin baban bot"),
    ("Kaan", "yarin gelecek misin", None),
]
EN = [
    ("Alex", "yo what are you doing", "nothing man just sitting here"),
    ("Sam", "raid tonight?", None),
    ("Alex", "hey what do you think", "why are you asking me"),
    ("Jordan", "is this guy a bot", "your dad is a bot"),
    ("Sam", "coming tomorrow?", None),
]


KLIPLER = {
    "tr": ["ne diyon lan", "hayir", "tamam ya", "aynen", "bu kim", "gel buraya"],
    "en": ["what are you on about", "nope", "fine then", "exactly", "who is this",
           "get over here"],
}


def sahte_klipler(lang: str) -> None:
    """Ses tahtasi bos gorunmesin diye birkac sessiz wav birakir.

    Gercek klip kullanmiyoruz: ekran goruntusu depoya giriyor ve orada baska
    birinin sesinden cikmis dosya adlarinin isi yok.
    """
    klasor = pathlib.Path(os.environ["SESLER_KLASOR"])
    for i, ad in enumerate(KLIPLER[lang]):
        p = klasor / f"{ad}.wav"
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(bytes(2 * int(24000 * (1.0 + i * 0.3))))


SAHNE = {
    "tr": ("\n".join([
        "Mert: bu adam yine kalede gol yedi bak",
        "Kaan: valla oyun onun elinde felaket oluyor",
        "Mert: cevap versene",
    ]),
           "kol bozuk ya, ben mi yiyorum golu simdi"),
    "en": ("\n".join([
        "Jordan: he let another one in, look at that",
        "Sam: honestly the game falls apart with him in goal",
        "Jordan: say something then",
    ]),
           "my arm is broken, am i the one letting them in now"),
}


def sahte_sahne(lang: str) -> None:
    """Egitim odasina uydurma bir sahne birakir ve aday cevabi sabitler.

    Gercek aday uretimi Claude cagriyor; demoda anahtar yok ve olsa da
    ekran goruntusu icin para harcamanin anlami yok.
    """
    import egitim

    baglam, cevap = SAHNE[lang]
    sahne_id = depo.yaz(
        "INSERT INTO sahne (olusturuldu, mod, baglam, kaynak) VALUES (?,?,?,?)",
        (time.time() - 60, "yeni", baglam, "demo"))

    async def _sabit(_id):
        return {"id": 1, "sahne_id": sahne_id, "metin": cevap, "model": A.ANTHROPIC_MODEL}

    egitim.tek_cevap = _sabit


def doldur(lang: str) -> None:
    """Panele gecmis bir oturumun izlerini birakir."""
    p = panel_mod.panel
    p.baslangic = time.time() - 4200
    p.durum.update({"bagli": True, "kanal": "game-room" if lang == "en" else "oyun-odasi",
                    "dave": True, "stt": "groq"})
    rng = random.Random(1907)

    for konusan, metin, cevap in (EN if lang == "en" else TR):
        p.duyuldu(konusan, metin)
        p.tur_bitti(
            konusan=konusan, metin=metin, cevap=cevap,
            stt_ms=rng.randint(380, 520), beyin_ms=rng.randint(2100, 3200),
            tts_ms=rng.randint(140, 700) if cevap else 0,
            model=A.ANTHROPIC_MODEL, giris_tok=rng.randint(3000, 4200),
            cache_tok=rng.randint(2400, 3600), cikis_tok=rng.randint(15, 60),
            ses_sn=rng.uniform(1.5, 5.0),
            prompt="(demo)", ornekler=[],
        )
    p.bilgi("demo modu - sahte veri" if lang == "tr" else "demo mode - synthetic data")


async def main() -> None:
    ap = argparse.ArgumentParser(description="Efebot demo paneli")
    ap.add_argument("--lang", choices=("tr", "en"), default="tr")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--persona", default=None)
    args = ap.parse_args()

    ayarlar.ayarla("LANG", args.lang, kaynak="demo")
    ayarlar.ayarla("PERSONA_NAME",
                   args.persona or ("Alex" if args.lang == "en" else "Efecan"),
                   kaynak="demo")
    sahte_klipler(args.lang)
    doldur(args.lang)
    sahte_sahne(args.lang)

    import uvicorn
    cfg = uvicorn.Config(panel_mod.app, host="127.0.0.1", port=args.port,
                         log_level="warning", access_log=False)
    print(f"\n  Demo panel ({args.lang}): http://127.0.0.1:{args.port}/\n")
    await uvicorn.Server(cfg).serve()


if __name__ == "__main__":
    import contextlib
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
