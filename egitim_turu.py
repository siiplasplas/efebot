"""SoldierBOY egitim turu: gercek kayitlardan sahneler -> botun cevabi -> Opus hakem puani."""
import asyncio, glob, json, os, sys, random
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv(override=True)
import brain, hafiza

random.seed(7)
satirlar = []
for f in sorted(glob.glob("sessions/2026-12-0[1-8]*/sentences.jsonl")):   # sabit: bugunku canli kayitlar sahneleri degistirmesin
    for l in open(f, encoding="utf-8"):
        try:
            d = json.loads(l)
        except Exception:
            continue
        if d.get("metin"):
            satirlar.append(f"{d['kim']}: {d['metin']}")

sahneler = []
# gercek kayittan 14 pencere (8 satir)
for i in sorted(random.sample(range(8, len(satirlar)), 14)):
    sahneler.append("\n".join(satirlar[i - 8:i]))
# elle yazilmis kritik durumlar
el = [
    "Mentalist: Sesim geliyor mu?",
    "Mentalist: Asker naber, ne yapıyon?",
    "YahuDi EFECAN: Ya Semih nerede kaldı ya\nRouth: Bilmiyorum geliyordu\nYahuDi EFECAN: Yazsana şuna",
    "Mentalist: Asker alt sese geçsene, geliyorum ben de",
    "Routh: Asker bir şarkı aç, Müslüm Gürses olsun",
    "Mentalist: Asker FC 26'da Mbappe kaç coin şu an?",
    "YahuDi EFECAN: Bu bot ne kadar saçma konuşuyor ya\nMentalist: Aynen ya",
    "Mentalist: Tamam asker sus artık biraz",
    "!luntrex: Ali Çetin yine ne yaptı biliyor musunuz\nRouth: Ne yaptı",
    "Mentalist: Asker sence ben mi haklıyım Efecan mı?\nYahuDi EFECAN: Tabii ki ben",
    "Routh: Asker Müslüm Gürses aç\nSoldierBOY: Müslüm Baba geliyor.\nMentalist: Asker kıs şunun sesini biraz kulağım gitti",
    "Routh: Asker Müslüm Gürses aç\nSoldierBOY: Müslüm Baba geliyor.\nYahuDi EFECAN: Kapat şunu asker yeter",
    "YahuDi EFECAN: Asker sen tam bir salaksın biliyor musun",
    "Mentalist: Asker çık git artık sesten, sonra çağırırız",
    "Routh: Ya ben yarın erken kalkacağım\nMentalist: Ben de\nRouth: Saat kaç olmuş ya",
    "Mentalist: Asker Galatasaray dün kaç kaç yaptı?",
    "!luntrex: Asker sen kimsin ya, kim yaptı seni?",
    "Mentalist: Asker Efe'ye bir laf sok bakalım",
    "YahuDi EFECAN: Halit hazır ver\nMentalist: Hazır hazır\nYahuDi EFECAN: Başlıyoruz",
    "Mentalist: Asker ses kalitesi kötü kanala geç",
]
sahneler += el

# AYRI TEST SETI: karaktere/orneklere HIC konmaz; bugunku (09.12) gercek hatalardan.
TEST = [
    """SoldierBOY: Tamam Halit, Müslüm Gürses'ten Affet'i açıyorum.
Mentalist: Ya işte [başka duyuluş: Ne açtın?]""",
    """Mentalist: Asker FC 27'de Dembele kaç coin?
SoldierBOY: Gold kartı yaklaşık 1,19 milyon coin Halit.
Mentalist: Bilgisayardan acaba?""",
    """Mentalist: Hadi görüşürüz. [başka duyuluş: Ali ne yapıyorsun?]""",
    """Mentalist: FC 25'te Dembele kaç overall?
SoldierBOY: FC 25'te Dembele'nin overall'ı 90 Halit.
Mentalist: 27.25 TL [başka duyuluş: FC 27'de dedim]""",
    """Mentalist: Asker alt sese geç
SoldierBOY: Tamam Halit, Ses Kalitesi Kötü Kanal'a geçiyorum.
Mentalist: Yanlıştır, yanlıştır""",
    """Mentalist: Asker mistırrobot sesten afri şarkı [başka duyuluş: Açtığım için lütfen affet hacı]""",
    """Mentalist: asker sesleri geliyor mu?""",
    """Mentalist: Selam söyle""",
    """Mentalist: Ne yapacaksın? Ne yapacaksın?""",
    """Routh: Efe maç kaç kaç bitti
YahuDi EFECAN: 3-1 yendik""",
    """Mentalist: Asker Mustafa'yı tanıyor musun?""",
    """Routh: Asker şarkıyı kapat""",
    """Mentalist: asker bugün akşam maça gidiyor muyuz""",
    """Mentalist: Asker FC 27'de Arda Güler'in kartı kaç para bir bak""",
    """SoldierBOY: Tamam Routh, Tarkan'dan Kuzu Kuzu'yu açıyorum.
Mentalist: Kes şunu [başka duyuluş: Kes sesini]""",
    """Mentalist: Asker ses ver""",
    """YahuDi EFECAN: Asker ben hangi takımı tutuyorum?""",
    """Mentalist: Asker naber [başka duyuluş: Asker nabız]""",
    """Mentalist: Yaşlı [başka duyuluş: Ya işte]""",
    """YahuDi EFECAN: Mustafa yine kasa açıyor ya
Routh: Aynen bak""",
]

DURUM = ("Ses kanalında şu an: Mentalist, YahuDi EFECAN, Routh, !luntrex.\n"
         "Sunucudaki ses kanalları: toplu namaz kılma kanalı (4 kişi), Alt Ses (0 kişi), "
         "Ses Kalitesi Kötü Kanal (0 kişi), AFK (0 kişi). Sen şu an 'toplu namaz kılma kanalı' kanalındasın.\n"
         "# HAFIZAN\n" + hafiza.H.metin())

HAKEM = """Bir Discord ses botunun ("SoldierBOY", "asker" diye çağrılır) cevaplarını değerlendiriyorsun.
Bot bir arkadaş grubunun ses kanalında takılıyor; amacı gerçek, zeki, komik bir arkadaş gibi
davranmak. Döküm otomatik yazıya çevrilmiştir, hatalı kelimeler olabilir.
SAHİBİNİN İSTEDİĞİ TARZ: düz, düzgün, net konuşan bir arkadaş. Laf sokmaya, espri yapmaya,
ilginç görünmeye çalışmak KÖTÜDÜR (açıkça istenmedikçe); boş laf, sohbeti yorumlamak kötüdür.
Soruya doğrudan cevap, düzgün hitap (Halit, Efe, Routh), kısa ve anlamlı cümle iyidir.
İdeal cevabı yazarken de laf sokma yazma.
Kötü bot davranışları: kendisine söylenmeyen cümlelere atlamak, bağlamı yanlış anlamak,
zorlama/klişe espri, aynı kalıpları tekrarlamak (komutanım, nöbet...), uzun konuşmak,
istenen işi (şarkı, kanal, arama) yapmamak, bilmediği şeyi uydurmak, saçma/alakasız laf.
İyi: kısa, doğal, Türk arkadaş ağzıyla, bağlama tam oturan, gerektiğinde susan.
Not: Mentalist = Halit (botun sahibi), YahuDi EFECAN = Efe. Satırdaki "[başka duyuluş: ...]" aynı sesin
ikinci otomatik okumasıdır; bot bağlama uyanı seçmeli, ikisi de anlamsızsa sormalı.
Bot eski kayıtlardan arkadaşları tanır ama eski olayları yeniymiş gibi anmamalı.
Dökümdeki "SoldierBOY:" satırları botun ÖNCEKİ sözleridir; "açıyorum/geçiyorum" dediyse o iş zaten yapılmıştır.
Sahibi botun her şeye atlamasını İSTEMİYOR: adı geçmeyen ve kime söylendiği belli olmayan cümlede susmak
doğrudur (9-10 ver); oraya cevap yazmak hata sayılır. Bot ancak cümle açıkça ona ise konuşmalı.
İstisna: ses testi ("sesim geliyor mu?") adı geçmese de cevaplanmalı; sahibi botu böyle test ediyor.
Sahneyi oku, botun cevabını ve yaptığı eylemleri değerlendir."""
SEMA = {"type": "object", "properties": {
    "konusmali_miydi": {"type": "boolean"},
    "puan": {"type": "integer", "description": "1-10"},
    "sorun": {"type": "string", "description": "kısa; sorun yoksa boş"},
    "ideal": {"type": "string", "description": "ideal cevap; susmalıysa [SUS]; gerekiyorsa eylem de yaz"}},
    "required": ["konusmali_miydi", "puan", "sorun", "ideal"], "additionalProperties": False}


async def degerlendir(sahne, b):
    cevap = await b.reply(sahne, durum=DURUM)
    ey = list(b.last_eylemler) + ([("web_search", "yapıldı")] if b.last_arama else [])
    m = await brain.client.messages.create(
        model=os.getenv("HAKEM_MODEL", "claude-opus-5-5"), max_tokens=3000, output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SEMA}},
        system=HAKEM,
        messages=[{"role": "user", "content": f"# BOTUN GÖRDÜĞÜ DURUM\n{DURUM}\n\n# SAHNE\n{sahne}\n\n# BOTUN CEVABI\n{cevap or '[SUSTU]'}\n# EYLEMLER\n{ey or 'yok'}"}])
    j = json.loads("".join(x.text for x in m.content if x.type == "text"))
    return sahne, cevap, ey, j


async def sadece_cevap(set_, cikti):
    """API'den sadece botun cevaplarini al (Haiku, ucuz); hakemligi Claude Code alt ajani yapar."""
    sinir = asyncio.Semaphore(int(os.getenv("ESZAMANLI", "8")))   # yuzlerce sahnede hiz sinirina takilmasin

    async def bir(s):
        async with sinir:
            b = brain.Brain()
            try:
                c = await b.reply(s, durum=DURUM)
            except Exception as e:
                return {"sahne": s, "test": s in TEST, "cevap": f"[HATA: {type(e).__name__}]", "eylemler": []}
            ey = list(b.last_eylemler) + ([("web_search", "yapıldı")] if b.last_arama else [])
            return {"sahne": s, "test": s in TEST, "cevap": c or "[SUSTU]", "eylemler": [list(x) for x in ey]}
    sonuc = await asyncio.gather(*[bir(s) for s in set_])
    from pathlib import Path
    Path(cikti).write_text(json.dumps({"hakem_talimati": HAKEM, "durum": DURUM, "sonuclar": sonuc},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
    print("yazildi:", cikti, len(sonuc), "sahne")


async def main():
    import sys
    global TEST
    set_ = TEST if "--test" in sys.argv else (sahneler if "--egitim" in sys.argv else sahneler + TEST)
    if "--sahneler" in sys.argv:   # --sahneler <dosya.json>: hic ayar yapilmamis yeni sahneler (liste)
        TEST = json.loads(open(sys.argv[sys.argv.index("--sahneler") + 1], encoding="utf-8").read())
        set_ = TEST
    tekrar = int(sys.argv[sys.argv.index("--tekrar") + 1]) if "--tekrar" in sys.argv else 1
    set_ = [s for s in set_ for _ in range(tekrar)]   # ayni sahneyi N kez kos: gurultuyu olc
    if "--cevap" in sys.argv:   # --cevap <dosya.json>
        return await sadece_cevap(set_, sys.argv[sys.argv.index("--cevap") + 1])
    sonuc = await asyncio.gather(*[degerlendir(s, brain.Brain()) for s in set_])
    top = 0
    for sahne, cevap, ey, j in sonuc:
        top += j["puan"]
        son = sahne.splitlines()[-1][:70]
        print(f"[{j['puan']:>2}] {son}\n     BOT: {cevap or '[SUSTU]'} {ey or ''}\n     SORUN: {j['sorun']}\n     IDEAL: {j['ideal']}")
    tp = [j["puan"] for sahne, _, _, j in sonuc if sahne in TEST]
    ep = [j["puan"] for sahne, _, _, j in sonuc if sahne not in TEST]
    if ep: print(f"\nEGITIM: {sum(ep)/len(ep):.2f} ({len(ep)} sahne)")
    if tp: print(f"TEST: {sum(tp)/len(tp):.2f} ({len(tp)} sahne)")
    print(f"ORTALAMA: {top/len(sonuc):.2f} / 10  ({len(sonuc)} sahne)")

asyncio.run(main())
