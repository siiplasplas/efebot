"""
Eğitim odası — botu izlemekten çıkıp eğitmeye geçtiğimiz yer.

Çark:  sahne  ->  çok aday  ->  beş boyutlu puanlama  ->  tercih çifti  ->  ince ayar

Tasarım kararları ve sebepleri:

1. Sahne UYDURULMAZ, gerçek andan gelir (varsayılan mod). Havuzdaki her kayıt
   hakiki bir konuşma anı + gerçek Efecan'ın o an verdiği cevap. Bu altın standart
   sayesinde puanladıktan sonra "gerçekte ne demiş" görülebiliyor.

2. Sızıntı engeli: sahne havuzun i. kaydından geldiyse, o kayıt adayların
   prompt'undan ÇIKARILIR. Yoksa model cevabı zaten görmüş olur ve puan anlamsızlaşır.

3. Çeşitlilik sıcaklıktan gelemez — Sonnet 5 / Opus 5'te temperature parametresi
   kaldırıldı (gönderilirse 400 döner). Onun yerine adaylar farklı ÖRNEK KÜMESİ ve
   gerektiğinde farklı effort/model ile üretilir. Örnekler zaten her çağrıda
   rastgele seçildiği için doğal çeşitlilik buradan gelir.

4. Adaylar İSTENDİĞİNDE üretilir, toplu değil — her aday bir Claude çağrısı, yani
   para. Sahne kuyruğu bedava, üretim sahne açılınca olur.
"""
from __future__ import annotations

import json
import logging
import random
import time
from typing import Any

import brain
import store
from settings import A

log = logging.getLogger("efebot.egitim")

BOYUTLAR = ["agiz", "icerik", "baglam", "tazelik", "karar"]
BOYUT_ETIKET = {
    "agiz": "Ağız", "icerik": "İçerik", "baglam": "Bağlam",
    "tazelik": "Tazelik", "karar": "Karar",
}

# Aday tarifleri: neyi değiştirerek farklı aday üretiyoruz
TARIFLER = [
    {"ad": "normal", "effort": None, "ornek": None},
    {"ad": "normal-2", "effort": None, "ornek": None},      # farklı örnek kümesi
    {"ad": "az örnek", "effort": None, "ornek": 4},
    {"ad": "derin", "effort": "medium", "ornek": None},
]


# ---- sahne üretimi -------------------------------------------------------

def sahne_uret_gercek(n: int = 20) -> int:
    """Havuzdaki gerçek anlardan sahne kuyruğu doldurur (bedava, Claude çağrısı yok)."""
    kullanilan = {int(r["kaynak"]) for r in store.oku(
        "SELECT kaynak FROM sahne WHERE mod='gercek' AND kaynak IS NOT NULL")
        if str(r["kaynak"]).isdigit()}
    aday_indeks = [i for i in range(len(brain.POOL)) if i not in kullanilan]
    if not aday_indeks:
        return 0
    random.shuffle(aday_indeks)
    eklendi = 0
    for i in aday_indeks[:n]:
        e = brain.POOL[i]
        store.yaz("INSERT INTO sahne (olusturuldu, mod, baglam, gercek_cevap, kaynak) "
                 "VALUES (?,?,?,?,?)",
                 (time.time(), "gercek", "\n".join(e["ctx"]), e["reply"], str(i)))
        eklendi += 1
    return eklendi


def sahne_uret_tekrar(n: int = 20) -> int:
    """Botun seste gerçekten verdiği cevapları sahneye çevirir (gerçek cevap yok)."""
    turlar = store.oku("""
        SELECT t.id, t.metin, t.konusan FROM tur t
        WHERE t.metin IS NOT NULL AND t.metin != ''
          AND NOT EXISTS (SELECT 1 FROM sahne s WHERE s.mod='tekrar' AND s.kaynak=CAST(t.id AS TEXT))
        ORDER BY t.id DESC LIMIT ?""", (n,))
    for t in turlar:
        store.yaz("INSERT INTO sahne (olusturuldu, mod, baglam, kaynak) VALUES (?,?,?,?)",
                 (time.time(), "tekrar", f"{t['konusan']}: {t['metin']}", str(t["id"])))
    return len(turlar)


# ---- aday üretimi --------------------------------------------------------

async def _tek_aday(baglam: str, haric: set[int] | None, tarif: dict) -> dict:
    """Bir aday üretir. brain'in makinesini kullanır ama geçmişe dokunmaz."""
    n_ornek = tarif.get("ornek")
    ex = brain.pick_examples(baglam, n=n_ornek, haric=haric)
    sistem = brain.load_persona() + brain.SYS_SUFFIX
    kullanici = brain.build_user_message(baglam, [], ex=ex)
    t0 = time.monotonic()
    msg = await brain.client.messages.create(
        model=A.ANTHROPIC_MODEL,
        max_tokens=A.CLAUDE_MAX_TOKENS,
        output_config={"effort": tarif.get("effort") or A.CLAUDE_EFFORT},
        **({} if A.CLAUDE_THINKING else {"thinking": {"type": "disabled"}}),
        system=[{"type": "text", "text": sistem,
                 "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
        messages=[{"role": "user", "content": kullanici}],
    )
    ms = int((time.monotonic() - t0) * 1000)
    u = msg.usage
    giris = (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    cache = getattr(u, "cache_read_input_tokens", 0) or 0
    metin = brain.clean_reply("".join(b.text for b in msg.content if b.type == "text"))
    import panel as panel_mod
    usd = panel_mod.claude_maliyet(A.ANTHROPIC_MODEL, giris, cache, u.output_tokens or 0)
    return {"metin": metin, "ms": ms, "tok_giris": giris, "tok_cache": cache,
            "tok_cikis": u.output_tokens or 0, "usd": usd,
            "uretim": json.dumps({**tarif, "n_ornek": len(ex)}, ensure_ascii=False)}


async def adaylar_uret(sahne_id: int, n: int = 2) -> list[dict]:
    """Sahne için n aday üretir. Zaten üretilmişse onları döndürür (para harcamaz)."""
    var = store.oku("SELECT * FROM aday WHERE sahne_id=? ORDER BY id", (sahne_id,))
    if var:
        return var
    s = store.tek("SELECT * FROM sahne WHERE id=?", (sahne_id,))
    if not s:
        raise ValueError("sahne yok")
    haric = {int(s["kaynak"])} if s["mod"] == "gercek" and str(s["kaynak"]).isdigit() else None
    imza_ = __import__("ayarlar").imza()
    for tarif in TARIFLER[:max(2, min(n, len(TARIFLER)))]:
        try:
            a = await _tek_aday(s["baglam"], haric, tarif)
        except Exception:
            log.exception("aday üretilemedi")
            continue
        store.yaz("INSERT INTO aday (sahne_id, metin, model, ayar_imza, uretim, ms, "
                 "tok_giris, tok_cache, tok_cikis, usd) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (sahne_id, a["metin"], A.ANTHROPIC_MODEL, imza_, a["uretim"], a["ms"],
                  a["tok_giris"], a["tok_cache"], a["tok_cikis"], a["usd"]))
    return store.oku("SELECT * FROM aday WHERE sahne_id=? ORDER BY id", (sahne_id,))


# ---- kuyruk --------------------------------------------------------------

def sirada(strateji: str = "karisik") -> dict | None:
    """Puanlanmayı bekleyen sıradaki sahne.

    strateji:
      rastgele  — kontrol grubu (literatürde rastgeleyi yenmek zor çıkıyor)
      ayrisma   — adayları en çok ayrışan sahneler önce (üretilmiş adayı olanlar)
      karisik   — yarı yarıya; hangisinin daha iyi veri ürettiğini ölçebilmek için
    """
    if strateji == "karisik":
        strateji = random.choice(["rastgele", "ayrisma"])
    if strateji == "ayrisma":
        r = store.oku("""
            SELECT s.*, COUNT(a.id) AS aday_n FROM sahne s
            LEFT JOIN aday a ON a.sahne_id = s.id
            WHERE s.puanlandi IS NULL AND s.atlandi = 0
            GROUP BY s.id HAVING aday_n > 0 ORDER BY RANDOM() LIMIT 1""")
        if r:
            r[0]["secim"] = "ayrisma"
            return r[0]
    r = store.oku("SELECT * FROM sahne WHERE puanlandi IS NULL AND atlandi = 0 "
                 "ORDER BY RANDOM() LIMIT 1")
    if not r:
        return None
    r[0]["secim"] = "rastgele"
    return r[0]


def puanla(sahne_id: int, kazanan_id: int | None, puanlar: dict[int, dict],
           notlar: str = "") -> None:
    """puanlar: {aday_id: {agiz:1-5, icerik:..., ...}}"""
    for aday_id, p in (puanlar or {}).items():
        alan = ", ".join(f"{b}=?" for b in BOYUTLAR if b in p)
        if not alan:
            continue
        store.yaz(f"UPDATE aday SET {alan} WHERE id=?",
                 [max(0, min(5, int(p[b]))) for b in BOYUTLAR if b in p] + [int(aday_id)])
    store.yaz("UPDATE sahne SET kazanan_id=?, notlar=?, puanlandi=? WHERE id=?",
             (kazanan_id, notlar, time.time(), sahne_id))


def atla(sahne_id: int) -> None:
    store.yaz("UPDATE sahne SET atlandi=1 WHERE id=?", (sahne_id,))


# ---- istatistik ve dışa aktarım -----------------------------------------

def istatistik() -> dict:
    t = store.tek("""SELECT COUNT(*) AS toplam,
        SUM(CASE WHEN puanlandi IS NOT NULL THEN 1 ELSE 0 END) AS puanli,
        SUM(atlandi) AS atlanan,
        SUM(CASE WHEN puanlandi IS NULL AND atlandi=0 THEN 1 ELSE 0 END) AS bekleyen
        FROM sahne""") or {}
    ort = store.tek(f"""SELECT {', '.join(f'ROUND(AVG(NULLIF({b},0)),2) AS {b}' for b in BOYUTLAR)},
        COUNT(*) AS aday, ROUND(SUM(usd),4) AS usd FROM aday""") or {}
    cift = store.tek("SELECT COUNT(*) AS n FROM sahne WHERE kazanan_id IS NOT NULL") or {}
    duz = store.tek("SELECT COUNT(*) AS n FROM aday WHERE duzeltme IS NOT NULL AND duzeltme != ''") or {}
    return {"duzeltme": duz.get("n") or 0,
            "sahne": {k: (v or 0) for k, v in t.items()},
            "boyut": {b: ort.get(b) for b in BOYUTLAR},
            "aday_sayisi": ort.get("aday") or 0,
            "harcama": ort.get("usd") or 0,
            "tercih_cifti": cift.get("n") or 0,
            "havuz": len(brain.POOL)}


def disa_aktar(bicim: str = "dpo", min_puan: int = 4) -> list[dict]:
    """bicim=dpo  -> {baglam, secilen, elenen}   (tercih çiftleri)
       bicim=sft  -> {baglam, cevap}             (yüksek puanlı cevaplar)
       bicim=olcum-> {baglam, gercek}            (altın standartlı ölçüm kümesi)"""
    if bicim == "olcum":
        return [{"baglam": r["baglam"], "gercek": r["gercek_cevap"]}
                for r in store.oku("SELECT baglam, gercek_cevap FROM sahne "
                                  "WHERE mod='gercek' AND gercek_cevap IS NOT NULL")]
    if bicim == "sft":
        ort = " + ".join(BOYUTLAR)
        return [{"baglam": r["baglam"], "cevap": r["metin"]}
                for r in store.oku(f"""SELECT s.baglam, a.metin FROM aday a
                    JOIN sahne s ON s.id=a.sahne_id
                    WHERE a.metin IS NOT NULL AND a.metin != ''
                      AND ({ort})/5.0 >= ?""", (min_puan,))]
    # dpo
    out = []
    for s in store.oku("SELECT * FROM sahne WHERE kazanan_id IS NOT NULL"):
        adaylar = store.oku("SELECT * FROM aday WHERE sahne_id=?", (s["id"],))
        kaz = next((a for a in adaylar if a["id"] == s["kazanan_id"]), None)
        if not kaz:
            continue
        for a in adaylar:
            if a["id"] == kaz["id"] or (a["metin"] or "") == (kaz["metin"] or ""):
                continue
            out.append({"baglam": s["baglam"],
                        "secilen": kaz["metin"] or "[SUS]",
                        "elenen": a["metin"] or "[SUS]"})
    return out


# =========================================================================
#  YENIDEN TASARIM — neden degisti
#
#  Ilk tasarimda "gercek an" sahnelerinde 3 aday uretip insana sectiriyordum.
#  Bu yanlisti: o anin GERCEK cevabi zaten elimizde. Dogru cevap belliyken
#  iki vasat uretim arasinda secim yapmak insan emegini bosa harciyor.
#
#  Dogrusu:
#    * Gercek anlar  -> insan HIC dokunmaz. Baglam+gercek cevap zaten mukemmel
#                       bir SFT ornegi (bedava, binlerce tane). Olcum de otomatik:
#                       modelin cevabini gercek cevaba benzerligiyle puanla.
#    * Insan emegi   -> sadece CEVABI BILINMEYEN durumlara: kayitlarda gecmemis
#                       ama olmasi muhtemel anlar. Katki ancak orada gercek.
#
#  Ve puanlama yerine DUZELTME: "kotu" demek yerine "boyle demeliydi" yazmak
#  hem daha hizli hem cok daha degerli — tek hamlede altin SFT ornegi VE
#  tercih cifti (duzeltme kazanir, modelin cevabi kaybeder) uretir.
# =========================================================================

DURUMLAR = [
    "oyunda bir sey ters gitti", "biri gec kaldi", "para/borc konusu",
    "yemek siparisi", "birine sataşma", "plan yapma (bu aksam ne yapiyoruz)",
    "biri ortadan kayboldu", "yeni bir oyun onerisi", "birinin sevgilisi/ailesi",
    "internet/bilgisayar sorunu", "gecmis bir olayin dalgasi", "kimse konusmuyor",
    "biri Efecan'a laf attı", "birinin dogum gunu", "mac/spor muhabbeti",
]

ETIKETLER = ["robot gibi", "fazla kibar", "tekrar etti", "alakasız",
             "konuyu anlamamış", "fazla uzun", "küfür dozu yanlış",
             "susmalıydı", "konuşmalıydı"]


async def sahne_uret_yeni(n: int = 6) -> int:
    """Kayitlarda GECMEYEN ama olmasi muhtemel anlar uretir.

    Insan puanlamasinin gercekten katki sagladigi tek yer burasi: cevabi
    bilinmeyen durumlar. Uretim modele yaptirilir ama gruba demirlenir —
    isimler, persona ve durum listesi verilir ki uydurma kacmasin.
    """
    import os
    isimler = [v.strip() for p in os.getenv("NAME_MAP", "").split(",")
               if "=" in p for v in [p.split("=", 1)[1]]] or ["Halit", "Mustafa", "Kafa"]
    secilen = random.sample(DURUMLAR, min(n, len(DURUMLAR)))
    istem = (
        "Asagida bir arkadas grubunun ses kanalindaki konusma tarzini taniyorsun.\n"
        f"Gruptakiler: {', '.join(isimler)}.\n\n"
        f"Su {len(secilen)} durum icin, her biri icin GERCEKCI bir konusma ani yaz:\n"
        + "\n".join(f"{i+1}. {d}" for i, d in enumerate(secilen)) + "\n\n"
        "Her an 2-3 satir olsun, sadece DIGER kisiler konussun (Efecan konusmasin) ve\n"
        "son satirdan sonra Efecan'in soz alacagi bir bosluk kalsin.\n"
        "Bicim — her an arasinda '---' koy, baska hicbir sey yazma:\n"
        "Halit: ...\nMustafa: ...\n---\nKafa: ...\nHalit: ..."
    )
    msg = await brain.client.messages.create(
        model=A.ANTHROPIC_MODEL, max_tokens=1600,
        output_config={"effort": "low"},
        system=[{"type": "text", "text": brain.load_persona(),
                 "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
        messages=[{"role": "user", "content": istem}],
    )
    ham = "".join(b.text for b in msg.content if b.type == "text")
    eklendi = 0
    for parca in ham.split("---"):
        satirlar = [l.strip() for l in parca.strip().splitlines()
                    if l.strip() and ":" in l and not l.strip().startswith("Efecan:")]
        if len(satirlar) < 2:
            continue
        store.yaz("INSERT INTO sahne (olusturuldu, mod, baglam, kaynak) VALUES (?,?,?,?)",
                 (time.time(), "yeni", "\n".join(satirlar[:4]), "uretim"))
        eklendi += 1
    return eklendi


async def tek_cevap(sahne_id: int) -> dict:
    """Sahne icin TEK cevap uretir (4 aday yerine). Zaten varsa onu dondurur."""
    var = store.oku("SELECT * FROM aday WHERE sahne_id=? ORDER BY id LIMIT 1", (sahne_id,))
    if var:
        return var[0]
    s = store.tek("SELECT * FROM sahne WHERE id=?", (sahne_id,))
    if not s:
        raise ValueError("sahne yok")
    haric = {int(s["kaynak"])} if s["mod"] == "gercek" and str(s["kaynak"]).isdigit() else None
    a = await _tek_aday(s["baglam"], haric, TARIFLER[0])
    import settings as _ay
    yeni_id = store.yaz(
        "INSERT INTO aday (sahne_id, metin, model, ayar_imza, uretim, ms, "
        "tok_giris, tok_cache, tok_cikis, usd) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (sahne_id, a["metin"], A.ANTHROPIC_MODEL, _ay.imza(), a["uretim"], a["ms"],
         a["tok_giris"], a["tok_cache"], a["tok_cikis"], a["usd"]))
    return store.tek("SELECT * FROM aday WHERE id=?", (yeni_id,))


def geribildirim(sahne_id: int, aday_id: int, oy: int,
                 etiketler: list[str] | None = None, duzeltme: str = "") -> dict:
    """iyi/kotu + neden + 'boyle demeliydi'.

    Sadece kaydetmez — ANINDA etki eder:
      * duzeltme yazildiysa havuza girer, sonraki cevapta tarz ornegi olur
      * o turda kullanilan ornekler oya gore +1 / -1 kalite alir
    """
    oy = max(-1, min(1, int(oy)))
    store.yaz("UPDATE aday SET oy=?, etiket=?, duzeltme=? WHERE id=?",
             (oy, json.dumps(etiketler or [], ensure_ascii=False),
              (duzeltme or "").strip(), aday_id))
    store.yaz("UPDATE sahne SET kazanan_id=?, puanlandi=? WHERE id=?",
             (aday_id if oy > 0 else None, time.time(), sahne_id))

    sonuc = {"havuza_eklendi": False, "ornek_puanlandi": 0}
    # 1) duzeltme -> havuz (aninda)
    if duzeltme and duzeltme.strip():
        try:
            sonuc["havuza_eklendi"] = duzeltmeyi_havuza(sahne_id, duzeltme)
        except Exception:
            log.exception("duzeltme havuza yazilamadi")
    # 2) kullanilan orneklere kalite puani
    try:
        a = store.tek("SELECT uretim FROM aday WHERE id=?", (aday_id,))
        s = store.tek("SELECT baglam FROM sahne WHERE id=?", (sahne_id,))
        if s and oy:
            ex = brain.pick_examples(s["baglam"])   # ayni secim mantigi
            sonuc["ornek_puanlandi"] = ornek_puanla(ex, 1 if oy > 0 else -1)
    except Exception:
        log.exception("ornek puanlanamadi")
    return sonuc


def sirada_yeni() -> dict | None:
    """Once cevabi bilinmeyen (uretilmis) sahneler — insan katkisinin oldugu yer."""
    r = store.oku("SELECT * FROM sahne WHERE puanlandi IS NULL AND atlandi=0 "
                 "AND mod='yeni' ORDER BY RANDOM() LIMIT 1")
    if r:
        r[0]["secim"] = "yeni"
        return r[0]
    r = store.oku("SELECT * FROM sahne WHERE puanlandi IS NULL AND atlandi=0 "
                 "AND mod='tekrar' ORDER BY RANDOM() LIMIT 1")
    if r:
        r[0]["secim"] = "tekrar"
        return r[0]
    return None


def bedava_sft() -> list[dict]:
    """Gercek anlardan SFT kumesi — insan emegi SIFIR, uretim maliyeti SIFIR.
    Havuzdaki her kayit zaten (baglam -> gercek cevap) ciftidir."""
    return [{"baglam": "\n".join(e["ctx"]), "cevap": e["reply"]} for e in brain.POOL]


def disa_aktar2(bicim: str = "sft") -> list[dict]:
    """sft  -> bedava gercek anlar + insan duzeltmeleri (ikisi de altin)
       dpo  -> duzeltme kazanan / modelin cevabi kaybeden"""
    if bicim == "dpo":
        out = []
        for a in store.oku("SELECT a.*, s.baglam FROM aday a JOIN sahne s ON s.id=a.sahne_id "
                          "WHERE a.duzeltme IS NOT NULL AND a.duzeltme != ''"):
            if (a["metin"] or "") == a["duzeltme"]:
                continue
            out.append({"baglam": a["baglam"], "secilen": a["duzeltme"],
                        "elenen": a["metin"] or "[SUS]"})
        return out
    out = bedava_sft()
    for a in store.oku("SELECT a.duzeltme, a.metin, a.oy, s.baglam FROM aday a "
                      "JOIN sahne s ON s.id=a.sahne_id "
                      "WHERE (a.duzeltme IS NOT NULL AND a.duzeltme != '') OR a.oy > 0"):
        cevap = a["duzeltme"] or a["metin"]
        if cevap:
            out.append({"baglam": a["baglam"], "cevap": cevap})
    return out


# =========================================================================
#  CANLI ETKI — egitim odasinin "formalite" olmaktan cikmasi
#
#  Sorun: oy ve duzeltmeler veritabanina yaziliyordu ama botun davranisina
#  hicbir etkisi yoktu; sadece ileride yapilacak ince ayar icin bekliyordu.
#
#  Iki mekanizma bunu ANINDA etkiye cevirir:
#
#   1) Duzeltme -> havuza. "Efecan bunu soyle derdi" yazdigin sey zaten
#      (baglam -> ideal cevap) ciftidir, yani havuzun tam formati. Havuza
#      girince bir sonraki cevapta tarz ornegi olarak modele gosterilir.
#
#   2) Ornek kalite puani. Her turda hangi orneklerin prompta girdigini
#      kaydediyoruz. Tur "iyi" oylanirsa o ornekler +1, "kotu" oylanirsa -1
#      alir. pick_examples zehirli ornekleri eler, iyi olanlari one alir.
#      Yani kotu bir replik havuzda kalsa bile secilme sansi duser.
# =========================================================================

ZEHIRLI_ESIK = -3      # bu puanin altindaki ornek artik prompta girmez


def _anahtar(reply: str) -> str:
    return (reply or "").strip()[:200]


def ornek_puanla(ornekler: list[dict], delta: int) -> int:
    """Bir turda kullanilan orneklerin kalite puanini gunceller."""
    n = 0
    for o in ornekler or []:
        a = _anahtar(o.get("reply"))
        if not a:
            continue
        var = store.tek("SELECT id, kalite FROM ornek WHERE reply=?", (a,))
        if var:
            store.yaz("UPDATE ornek SET kalite=kalite+?, secildi=secildi+1, son_secim=? WHERE id=?",
                     (delta, time.time(), var["id"]))
        else:
            store.yaz("INSERT INTO ornek (ctx, reply, kaynak, kalite, secildi, son_secim) "
                     "VALUES (?,?,?,?,1,?)",
                     (json.dumps(o.get("ctx") or [], ensure_ascii=False), a,
                      "oy", delta, time.time()))
        n += 1
    return n


def zehirli_ornekler() -> set[str]:
    """Tekrar tekrar kotu sonuc veren replikler — prompta girmesinler."""
    return {r["reply"] for r in
            store.oku("SELECT reply FROM ornek WHERE kalite <= ?", (ZEHIRLI_ESIK,))}


def duzeltmeyi_havuza(sahne_id: int, duzeltme: str) -> bool:
    """Yazdigin dogru cevabi ANINDA havuza ekler — bir sonraki cevapta gorunur."""
    duzeltme = (duzeltme or "").strip()
    if not duzeltme:
        return False
    s = store.tek("SELECT baglam FROM sahne WHERE id=?", (sahne_id,))
    if not s:
        return False
    ctx = [l for l in (s["baglam"] or "").split("\n") if l.strip()]
    if not ctx:
        return False
    import recorder as _k
    n = _k.havuza_yaz([{"ctx": ctx[-3:], "reply": duzeltme}])
    if n:
        brain.POOL = brain.load_pool()      # calisan bota aninda yansisin
    return bool(n)
