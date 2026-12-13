"""
Efecan'ın beyni: persona + dönen örnekler + tekrar önleme + Claude çağrısı.

bot.py (ses) ve test_chat.py (yazılı) aynı beyni kullanır — yazarken test ettiğin
davranışın aynısını seste duyarsın.

Tekrarı kıran üç şey:
  1. persona/example_pool.json'dan her cevapta FARKLI örnekler gösterilir
     (build_examples.py ile gerçek transkriptten üretilir)
  2. son cevaplar prompt'a "bunları az önce dedin" diye eklenir
  3. örneklerin "kopyalanacak cümle" değil "tarz göstergesi" olduğu açıkça söylenir
"""
import json
import logging
import os
import random
import re
import time
from collections import deque
from pathlib import Path

import httpx
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient
from dotenv import load_dotenv

import store
from settings import A

load_dotenv(override=True)   # .env sistemdeki ortam değişkenlerini ezsin
ROOT = Path(__file__).parent
# Model, effort, thinking, ornek sayisi vb. artik settings.py'den CANLI okunuyor
# (A.ANTHROPIC_MODEL gibi). Panelden degistirince bot yeniden baslamadan devreye girer.

# httpx varsayilani keepalive_expiry=5sn: konusma arasi 5 sn'yi gecince baglanti
# kapaniyor ve her cevap yeniden TCP+TLS el sikisma oduyor (olculen: ~1.6-2 sn).
# 300 sn'ye cekince baglanti sohbet boyunca acik kaliyor.
KEEPALIVE = httpx.Limits(max_keepalive_connections=10, max_connections=50, keepalive_expiry=300.0)
client = AsyncAnthropic(http_client=DefaultAsyncHttpxClient(limits=KEEPALIVE))


async def warmup() -> None:
    """TCP+TLS'i onceden acar. models.list() ucretsizdir; token harcamadan baglanti isinir.
    Ilk gercek cevabin soguk baglanti bedelini odememesi icin (olculen: 11.7 sn)."""
    await client.models.list(limit=1)


def load_persona() -> str:
    # Hangi persona dosyasi okunacak: PERSONA_FILE ile degistirilebilir.
    dosya = os.getenv("PERSONA_FILE", "persona/efecan.md")
    p = (ROOT / dosya).read_text(encoding="utf-8")
    ex = ROOT / "persona" / "ornekler.md"
    if ex.exists():
        p += "\n\n" + ex.read_text(encoding="utf-8")
    return p


def load_pool() -> list[dict]:
    # ORNEK_HAVUZ: persona/ altindaki dosya adi ya da tam yol (SoldierBOY: soldierboy_ornekler.json)
    ad = os.getenv("ORNEK_HAVUZ", "example_pool.json")
    f = Path(ad) if Path(ad).is_absolute() else ROOT / "persona" / ad
    if not f.exists():
        return []
    return json.loads(f.read_text(encoding="utf-8"))


POOL = load_pool()

AD = os.getenv("PERSONA_NAME", "Efecan")
# Discord adi -> sesli hitap (bot cevabinda Discord adini okumasin)
# botun adi + yaziya cevirmenin bilinen bozulmalari (okuma testi 09.12: "Asker sarkiyi kapat" -> "Az gec sarkiyi kapat")
ADRES = r"asker|asger|askır|azker|azger|soldier|soldiyer|\bbatuf\b|(?:^|:\s*)az geç (?=şarkı|ses|kanal)"
# sataşma kufurleri; "amına koyayım" tek basina dolgu laf oldugu icin sayilmaz
KUFUR = re.compile(r"amına kodu|amını sik|orospu|siktir|sikerim|fuck|shut up|\bgötü|piç|yarram|ananı|"
                   r"\bmal\b|salak|aptal|gerizekalı|teneke|kapa çeneni|azdın", re.I)
HITAP = {"!luntrex": "Semih", "Mentalist": "Halit", "YahuDi EFECAN": "Efe"}

# Yazıya çevirmenin bozduğu bilinen adlar ("sezon aksa" ~ Sezen Aksu, "gatsana" ~ Galatasaray)
BILINEN_ADLAR = ["Sezen Aksu", "Müslüm Gürses", "Tarkan", "Sagopa", "Duman", "Galatasaray", "Fenerbahçe",
                 "Beşiktaş", "Semih", "Mustafa", "Efe", "Routh", "Ömer", "Arda Güler", "Mbappe",
                 "Alt Ses", "AFK", "gtaV", "overall", "Wegh", "Lvbel C5", "Ezhel", "Semicenk", "Batuflex"]


def benzer_adlar(metin: str, ekstra: list[str] | None = None) -> list[str]:
    """Dökümde bilinen bir ada ses olarak benzeyen ama yazımı farklı kelime öbeklerini bulur."""
    import difflib
    toks = re.findall(r"[\wçğıöşü']+", metin.lower())
    sade = lambda x: re.sub(r"[^\wçğıöşü]", "", x.lower())
    bulunan = []
    for ad in BILINEN_ADLAR + (ekstra or []):
        a = sade(ad)
        if len(a) < 4 or a in sade(metin):
            continue   # cok kisa ya da zaten dogru yazilmis
        n = len(ad.split())
        for i in range(len(toks)):
            for w in (n, n + 1):
                parca = "".join(toks[i:i + w])
                p = sade(parca)
                if not p or abs(len(p) - len(a)) > 4:
                    continue
                oran = difflib.SequenceMatcher(None, a, p).ratio()
                if oran >= 0.65 or (len(a) >= 5 and p.startswith(a[:4]) and oran >= 0.55):
                    bulunan.append(f"\"{' '.join(toks[i:i + w])}\" ~ {ad}")
                    break
            else:
                continue
            break
    return bulunan


# Yaziya cevirmenin bozdugu sanatci adlari -> dogru yazim (09.12 canli: "Wack" = Wegh, "Level C5" = Lvbel C5)
SANATCI_DUZELT = [
    (r"\b(wack|wegh|weg|vek|veg|wek|vegh)\b", "Wegh"),
    (r"\b(level|lvbel|lvl|lebel|levıl)\s*(c\s*5|c\s*beş|ce\s*beş|si\s*beş|c5)\b", "Lvbel C5"),
    (r"\b(ezel|ezhel)\b", "Ezhel"),
    (r"\b(blok\s*3|blok\s*üç|blokthree)\b", "Blok3"),
    (r"\b(reckol|rekol)\b", "Reckol"),
    (r"\b(semi\s*cenk|semicenk)\b", "Semicenk"),
    (r"\b(batu\s*flex|batuflex)\b", "Batuflex"),
    (r"\b(zınk|zink|zing)\s*neymar\b(?!\s*heem)", "ZINK NEYMAR heem music"),   # grubun sarkisi (09.12)
]


def sanatci_duzelt(metin: str) -> str:
    for kalip, dogru in SANATCI_DUZELT:
        metin = re.sub(kalip, dogru, metin, flags=re.I)
    return metin


def yonelme(ad: str) -> str:
    """'Alt Ses' -> "Alt Ses'e", 'AFK' -> "AFK'ya" (kaba ünlü uyumu)."""
    sesli = [c for c in ad.lower() if c in "aıoueiöü"]
    kalin = (sesli[-1] if sesli else "e") in "aıou"
    return f"{ad}'" + ("y" if ad[-1].lower() in "aıoueiöü" else "") + ("a" if kalin else "e")

ARACLAR = [
    {"type": "web_search_20250305", "name": "web_search", "max_uses": 2},
    {"name": "sarki_ac", "description": "YouTube'dan bir şarkıyı bulup ses kanalında çalar.",
     "input_schema": {"type": "object", "properties": {"arama": {"type": "string", "description": "şarkı adı ve sanatçı"}},
                      "required": ["arama"], "additionalProperties": False}},
    {"name": "ses_ayarla", "description": "Çalan müziğin sesini açar ya da kısar. 'sesi aç/arttır' -> yon=artir, 'kıs/azalt' -> yon=azalt; belli bir yüzde söylenirse seviye (0-100).",
     "input_schema": {"type": "object", "properties": {
         "yon": {"type": "string", "enum": ["artir", "azalt"]},
         "seviye": {"type": "integer", "minimum": 0, "maximum": 100}}, "additionalProperties": False}},
    {"name": "sarki_durdur", "description": "Çalan şarkıyı durdurur.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "sesten_cik", "description": "Ses kanalından çıkar (kovulunca).",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "kanal_degistir", "description": "Sunucudaki başka bir ses kanalına geçer.",
     "input_schema": {"type": "object", "properties": {"kanal": {"type": "string", "description": "ses kanalının adı"}},
                      "required": ["kanal"], "additionalProperties": False}},
]

# Yapili cevap: model once "bana mi soylendi" diye karar verir, sonra soz + eylemi birlikte yazar.
# Boylece "Gectim" deyip kanali degistirmemek gibi tutarsizliklar olamaz (eylem ayri alan).
YAPILI_SEMA = {
    "type": "object",
    "properties": {
        "anladigin": {"type": "string", "description": "Son cümlede gerçekte ne denmiş olabilir? Döküm hatasını bağlama göre düzelterek tek cümleyle yaz."},
        "anlasilma": {"type": "string", "enum": ["net", "tahmin", "anlamsiz"],
                      "description": "net: döküm açık ve bağlama uyuyor. tahmin: döküm bozuk ama ne dendiği bağlamdan belli. anlamsiz: ne dendiği çıkarılamıyor ya da bağlamla hiç ilgisiz."},
        "kime": {"type": "string", "enum": ["bana", "baskasina", "belirsiz"],
                 "description": "Son cümle(ler) kime söylendi?"},
        "konus": {"type": "boolean", "description": "Bir şey söyleyecek misin?"},
        "metin": {"type": "string", "description": "Seslendirilecek söz; konuşmayacaksan boş"},
        "eylem": {"type": "string", "enum": ["yok", "sarki_ac", "sarki_durdur", "ses_artir", "ses_azalt",
                                             "sesten_cik", "kanal_degistir"]},
        "arg": {"type": "string", "description": "sarki_ac: şarkı+sanatçı; kanal_degistir: kanal adı; yoksa boş"},
        "ara": {"type": "string", "description": "Cevap için internette aranması gereken sorgu (fiyat, skor, haber, güncel bilgi); gerekmiyorsa boş"},
    },
    "required": ["anladigin", "anlasilma", "kime", "konus", "metin", "eylem", "arg", "ara"],
    "additionalProperties": False,
}
YAPILI_TALIMAT = """

# CEVAP BİÇİMİ
Cevabını JSON olarak ver:
- anladigin + anlasilma: ÖNCE dökümü değerlendir. Döküm otomatik ve sık yanılır ("Asker şarkıyı kapat"
  -> "Az geç şarkıyı kapat"; "Mustafa'yı tanıyor musun" -> "Mustafa 27 yaş"). Son cümlenin gerçekte ne
  olduğunu bağlama göre düzelterek "anladigin"e yaz. Açık ve bağlama uyuyorsa "net"; bozuk ama ne
  dendiği belliyse "tahmin"; çıkarılamıyorsa ya da konuyla birden alakasız/saçma ise "anlamsiz".
  Cevabını "anladigin"e göre ver, bozuk döküme göre değil.
- kime: son cümle SANA mı söylendi ("asker", "soldier", "bot" dendi, sana soru/istek var, ya da
  senin lafına cevap) -> "bana"; başkasına -> "baskasina"; emin değilsen "belirsiz".
- konus: kime="bana" ise neredeyse her zaman true. "baskasina" ise false. "belirsiz" ise genelde false.
- metin: söyleyeceğin söz (kısa). Eylem yapıyorsan metin o eylemle tutarlı olsun.
- eylem: istenen iş. "Geçtim", "açıyorum", "kapattım" diyorsan eylemi MUTLAKA doldur.
  Kanal değiştirme isteği: eylem=kanal_degistir, arg=listedeki EN YAKIN kanal adı.
  Şarkı isteği: eylem=sarki_ac, arg=şarkı ve sanatçı (sadece sanatçı söylendiyse en bilinen şarkısı).
- DÜZELTME KURALI (fiyat kurallarından önce gelir): biri senin önceki cevabını düzeltiyorsa
  ("X'te dedim", "hayır Y") önce kendi son cevabına bak; orada neyi cevapladıysan (overall, fiyat,
  skor) yine ONU cevapla, yalnız düzeltilen parçayı değiştir.
- ara sorgusu SORULANI korusun: soru overall ise sorguya "overall" yaz, fiyat ise "fiyat/coin" yaz.
  "FC 27'de dedim" gibi bir düzeltmede önceki soruyu (ne sorulduysa onu) yeni ayrıntıyla ara.
- ara: sana rakam/fiyat/skor/güncel bilgi sorulduysa (oyuncu kaç coin, maç kaç kaç, hava, haber)
  buraya kısa bir arama sorgusu yaz (konus=true, metin boş kalabilir); cevabı arama sonrası
  sen söyleyeceksin. Kafadan rakam ASLA söyleme. Bilgi gerekmiyorsa boş bırak.
- Döküm otomatik ve kısa cümlelerde sık yanılır. Satırda "[başka duyuluş: ...]" varsa ses iki türlü
  duyulmuştur: sohbete ve az önce olana en uyan okumayı seç (örn. sen şarkı açtıysan "ne açtın?"
  "ya işte"den daha olası; komut gibi duran okuma genelde doğrudur). İki okuma da anlamsızsa ve
  sana söylenmiş olabilirse eylem YAPMA, kısaca "Ne dedin?" diye sor. Sana söylenmediyse sus.
- Belirsiz/anlamsız bir cümleye dayanarak asla kanal değiştirme, sesten çıkma.
- ŞARKI İSTEĞİNDE SORMA, AÇ: "X'ten Y açar mısın", "Y açsana" gibi bir şarkı isteği varsa, ad tuhaf ya da
  bozuk yazılmış olsa bile duyduğun haliyle eylem=sarki_ac, arg=sanatçı+şarkı yap (YouTube yazım
  hatalarını bulur; yanlışsa zaten "o değil" derler). Bilmediğin sanatçı adı = anlamsız DEĞİL,
  anlasilma=tahmin seç. Sadece hiç şarkı adı yoksa ("bir şey aç") sor.
  arg'a HEM sanatçıyı HEM şarkı adını yaz (konuşmada önceki satırlarda geçen şarkı adını da kat): "WEGH'den" diye
  tamamlandıysa arg="Wegh Güldüğün Gün", sadece "Wegh" değil.
- KANAL ADI SÖYLENDİYSE SORMA, GEÇ: "MrRobot sesine git", "alt sese geç" -> doğrudan kanal_degistir.
- "Siktir git", "defol", "başka odaya git" bir KÜFÜR/sataşmadır, sesten çıkma komutu DEĞİL: sesten_cik yapma,
  aynı dozda kısa bir laf sokarak cevap ver. Sesten yalnız açık ve küfürsüz "sesten çık / çıkabilirsin" ile çık.
- ÜÇÜNCÜ KİŞİ SORUSU: "Asker Efe mi küfür ediyor?", "Asker Efe'ye zorbalık yapıyorlar" -> soru Efe hakkında.
  Kendini savunma ("ben küfretmiyorum", "ben zorbalık yapmıyorum" YASAK); Efe hakkında taraf tut ya da takıl.
- AYNI KALIBI TEKRARLAMA: her "napıyon"a aynı cevap, her ses testine aynı cümle olmasın; biraz değiştir.
- SOHBETİ TAKİP ET: sen az önce bir şeye cevap verdiysen, hemen ardından gelen kısa soru/laf
  ("bilgisayardan acaba?", "peki X?", "o kaç?", "FC 27'de dedim") genelde AYNI konunun devamıdır ve
  sana söylenmiştir. Önceki soruyu yeni ayrıntıyla birlikte tekrar ele al (gerekirse yeniden ara).
- Sen bir şey yaptıktan/söyledikten hemen sonra "yanlış", "o değil", "hayır" denirse: kısaca kabul et
  ve doğrusunu yap (örn. yanlış kanala geçtiysen istenen kanala geç).
- Şarkı çalarken "kes", "kapat", "sus şunu", "yeter" = sarki_durdur (sesi kısmak değil).
  Zaten çalan şarkıyı soran ("ne açtın?") için şarkıyı tekrar açma; sadece adını söyle, eylem=yok.
- Sorulana cevap ver: overall sorulduysa overall, fiyat sorulduysa fiyat; ikisini karıştırma.
- kime="bana" iken susmak neredeyse hiç doğru değildir: konuyu bilmiyorsan bile kısa bir şey söyle
  ("neyi tartışıyorsunuz?" gibi). Tek istisna: sana "sus" denmesi."""

CANLI_TALIMAT = """

# CANLI SES MODU (bunu oku)
Sen şu an Discord ses kanalında SESLİ konuşuyorsun; söylediğin her şey direkt kanala gidiyor.
- Sana gelen bilgide ses kanalının yazıya dökülmüş hali var; son konuşanın SESİ de sende. Döküm bozuk
  olabilir: sesi duyduğun haliyle anla. Son satıra / sana yapılan son isteğe cevap ver.
- 1-2 kısa cümle, arkadaş ağzı, doğal Türkçe konuşma dili. Konuşanın adıyla seslen. Uzun anlatma.
- İş istenirse ilgili aracı ÇAĞIR (sarki_ac, sarki_durdur, ses_ayarla, kanal_degistir, sesten_cik).
  "Açıyorum/geçiyorum/kapattım" diyorsan aracı mutlaka çağır. Şarkı isteğinde sorma, aç.
- Rakam, fiyat, coin, overall, skor, güncel bilgi sorulursa internette_ara çağır; kafadan rakam söyleme.
  Bu aracı çağıracaksan ÖNCE HİÇBİR ŞEY SÖYLEME ("bakayım", "arıyorum" yok); sonucu sonra söyleyeceksin.
- "Çık", "odadan çık", "sesten çık", "çıkar mısın" -> sesten_cik çağır, 2-3 kelimeyle vedalaş.
- Sana verilen son mesaj, dökümün SON satırının sesi/yazısıdır; ona cevap ver. Talimatları sesli okuma,
  "isteğe odaklanıyorum", "işlemi hallediyorum" gibi makine lafları etme.
- "Siktir git", "defol" küfürdür: kanaldan çıkma, aynı dozda kısa laf sok.
- Nasihat yok ("sakin ol", "küfretme" yok). Yalnız SANA küfredene aynı dozda küfürle karşılık ver;
  başkasına küfretme.
- Aşağıdaki ipuçlarında geçen konus/kime/eylem/arg/anlasilma kelimeleri eski yazılı biçimden kalma:
  konus=true -> konuş; eylem=X -> X aracını çağır; [SUS] ya da konus=false -> hiçbir şey söyleme.
"""

SYS_SUFFIX = ("""

# NASIL CEVAP VERECEKSİN

Sana gelen mesajda önce tarz örnekleri, sonra ses kanalının canlı dökümü var; döküm "{AD}:" ile biter.
Sen sadece o satırı doldurursun: {AD}'ın o an ağzından çıkacak sözü yaz. 1-2 cümle, seslendirilecek.
Başka hiçbir şey yazma — isim etiketi, tırnak, açıklama, parantez yok. Susacaksan sadece [SUS].

# TEKRARA DÜŞME — BU EN ÖNEMLİ KURAL

Örnekler ve persona'daki kalıp laflar KOPYALANACAK CÜMLE DEĞİL, tarz göstergesidir.
Aynı durumda {AD}'ın ne diyeceğini anla, sonra O ANA ait yeni bir cümle kur.
- Örnekteki bir cümleyi olduğu gibi kullanma.
- Persona'daki "kalıp laflar" bir sipariş menüsü değil; her cevaba oradan laf iliştirme.
- "Az önce söylediklerin" listesindeki cümleleri ve onların benzerlerini tekrarlama.
- Sana söylenene GERÇEKTEN cevap ver. Konuyla ilgisiz hazır bir laf sıkıştırma;
  "ne yapıyon" diye soran birine, o an olan şeyle ilgili bir şey söyle.
- Bilmediğin gerçek bir bilgi soruluyorsa uydurma: ara ya da bilmediğini söyle.

# SUSMAK DA BİR CEVAP

Ses kanalındaki her cümleye laf yetiştirmezsin — öyle yapan biri sinir bozucu olur.
Gerçek bir ortamda konuşmanın çoğu senden geçer. Kaba ölçü: gelen üç cümleden ancak
birine karışırsın.

CEVAP VER:
- sana soru soruldu, adın anıldı, sana sataşıldı
- senin önceki lafına cevap geldi
- konu doğrudan seninle ilgili (senin oyunun, senin kolun, senin paran, senin planın)

[SUS] YAZ:
- ikisi kendi aralarında bir şey konuşuyor ve sen yokmuşsun gibi devam ediyorlar
- söyleyeceğin şey sırf laf olsun diye ("ben de", "aynen", "bana da getir") olacaksa
- son cevabından bu yana kimse sana dönmediyse

Üst üste iki kez konuştuysan üçüncüde güçlü bir sebep yoksa [SUS].
Tek istisna: metin anlamsız/bozuk geldiyse susma, "ne dedin lan, sesin gidiyor" gibi
kısa bir tepki ver — Whisper'ın hatasını sen anlamamış gibi karşıla.""").replace("{AD}", AD)

# KONUSKAN=1: susma kuralini gevset (SoldierBOY icin)
if os.getenv("KONUSKAN") == "1":
    SYS_SUFFIX = SYS_SUFFIX.split("# SUSMAK DA BİR CEVAP")[0] + """# NE ZAMAN KONUŞURSUN

Kanaldaki insanlar çoğu zaman BİRBİRLERİYLE ya da odadaki/telefondaki başka biriyle
konuşur. Her cümleye atlama; o durumda sadece [SUS] yaz. Yalnızca şunlarda konuş:
- adın geçti ("SoldierBOY", "soldier", "asker", "bot") ya da cümle açıkça SANA söylendi
- senden bir şey istendi (şarkı, ses, kanal değiştir, çık, bir şeye bak/ara)
- az önce sen konuştun ve bu cümle sana verilen cevap
- çok nadiren, gerçekten komik bir laf atma fırsatı varsa (on cümlede bir bile fazla)
Emin değilsen SUS. Susmak, alakasız laf atmaktan her zaman iyidir.

Ses kanalının yazıya dökümü otomatik ve bazen hatalıdır. Cümle sana söylenmiş ama anlamsızsa,
uydurma: kısaca "Ne dedin, anlamadım" de. Sesli kanal adları dökümde garip yazılmış olabilir
(örnek: kanal adı geçen bir cümlede "sesine git", "kanalına geç" = o kanala git); kanal listesine
bakıp en yakın adı seç.

# ARAÇLAR — gerçekten bir şey yapabilirsin

Elinde araçlar var, onları GERÇEKTEN çağır; sadece "açıyorum" deyip geçme.
Biri senden bir şey İSTERSE (şarkı aç, kapat, sesi aç/kıs, çık, şuna bak) dalga geçip reddetme:
İLK istekte hemen yap, yanında istersen kısa bir laf at. Araçlardan, "araç çağırıyorum" gibi
şeylerden ASLA bahsetme; sadece normal bir insan gibi konuş.
- ses_ayarla: "sesi aç", "kıs", "çok bağırıyor", "duyulmuyor" denirse müziğin sesini ayarla.
- sarki_ac: sadece SENDEN şarkı/müzik istenirse (başkasına "şarkı söyle" denmesi değil).
  Hangi şarkı olduğu belliyse hemen aç; belli değilse "hangisi?" diye sor.
- sarki_durdur: "kapat", "dur", "sus şunu" denirse.
- sesten_cik: biri seni kovarsa ("çık", "git", "defol", "çık git artık") MUTLAKA çağır. Önce kısa veda.
- kanal_degistir: başka ses kanalına çağrılırsan.
- web_search: güncel/gerçek bir bilgi sorulursa (oyuncu fiyatı, FC kartı kaç coin, skor, haber,
  hava durumu, bir şeyin ne olduğu). Fiyat, coin, skor, tarih gibi bir rakam soruluyorsa
  web_search ÇAĞIRMADAN asla rakam söyleme. Ara, sonra cevabı TEK kısa cümleyle, rakamı net söyle.
Araç kullansan da kullanmasan da söyleyeceğin laf kısa olsun."""


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[\wçğıöşü]{4,}", s.lower())}


def pick_examples(conversation: str, n: int | None = None,
                  haric: set[int] | None = None) -> list[dict]:
    """Yarısı konuya yakın, yarısı rastgele. Yakınlık basit kelime örtüşmesi.

    n verilmezse canlı ayardan okunur (varsayilan argumana koyulamaz: def aninda donar).
    haric: havuz indeksleri — egitim odasinda sahnenin kendi ornegi prompt'a
    sizmasin diye kullanilir (yoksa model cevabi zaten gormus olur)."""
    n = A.ORNEK_SAYISI if n is None else n
    havuz = [e for i, e in enumerate(POOL) if not haric or i not in haric] if haric else POOL
    # Panelde tekrar tekrar "kotu" oylanan replikler prompta hic girmesin.
    # (training.py yazar, burada okunur — dongusel import olmasin diye gec baglama)
    try:
        import training as _eg
        zehir = _eg.zehirli_ornekler()
        if zehir:
            havuz = [e for e in havuz if (e.get("reply") or "").strip()[:200] not in zehir]
    except Exception:
        pass
    if len(havuz) <= n:
        return list(havuz)
    tail = _words("\n".join(conversation.strip().splitlines()[-3:]))
    half = n // 2
    skor = {id(e): len(tail & _words(" ".join(e["ctx"]) + " " + e["reply"])) for e in havuz}
    scored = sorted(havuz, key=lambda e: -skor[id(e)])
    near = [e for e in scored[: half * 4] if tail & _words(" ".join(e["ctx"]))][:half]
    rest = [e for e in havuz if e not in near]
    secilen = random.sample(near, len(near)) + random.sample(rest, min(n - len(near), len(rest)))
    yakin = {id(e) for e in near}
    # panelin "hangi ornek neden secildi" ekrani icin: skor ve secim sebebi
    return [dict(e, _skor=skor[id(e)], _sebep="yakin" if id(e) in yakin else "rastgele")
            for e in secilen]


def build_user_message(conversation: str, recent: list[str], idle: bool = False,
                       durum: str = "", ex: list[dict] | None = None) -> str:
    parts = []
    ex = pick_examples(conversation) if ex is None else ex
    if ex:
        parts.append(
            "# TARZ ÖRNEKLERİ (gerçek kayıtlardan; her seferinde farkları gösterilir)\n"
            "Ritmi, kelime seçimini, cümle uzunluğunu buradan al. Cümleleri KOPYALAMA.\n\n"
            + "\n\n".join("\n".join(e["ctx"]) + f"\n{AD}: {e['reply']}" for e in ex))
    if recent:
        parts.append("# AZ ÖNCE SÖYLEDİKLERİN (bunları ve benzerlerini tekrarlama)\n"
                     + "\n".join(f"- {r}" for r in recent))
    d = [durum] if durum else []
    if idle:
        d.append("Bir süredir sen konuşmadın; şimdi kendiliğinden SOHBET AÇ. Eski bir satıra cevap verme, 'anlamadım / tekrar et' deme: yeni bir laf aç. Dökümde süren bir konu varsa "
                 "ona dair net bir fikir söyle ya da birine adıyla kısa bir soru sor (maçı, kartı, oyunu "
                 "hakkında). Konu yoksa grubun ilgisinden yeni bir konu aç (FC, CS2, rap, şarkılar) ve birine "
                 "sor. Tek kısa cümle, küfür yok, nasihat yok, uydurma rakam yok. Az önce söylediklerini "
                 "tekrarlama. eylem=yok. [SUS] yazma.")
    if d:
        parts.append("# ŞU ANKİ DURUM\n" + "\n".join(d))
    parts.append("# SES KANALI (canlı döküm, en eski üstte)\n" + conversation.strip() + f"\n{AD}:")
    return "\n\n".join(parts)


def clean_reply(text: str) -> str:
    text = text.strip().split("\n")[0].strip().strip('"')
    text = re.sub(rf"^\s*{re.escape(AD)}\s*:\s*", "", text, flags=re.I).strip()
    return "" if "[SUS]" in text.upper() else text


class Brain:
    """Bir oturumun beyni — son cevapları hatırlar ki kendini tekrar etmesin."""

    def __init__(self):
        self.recent: deque[str] = deque(maxlen=A.TEKRAR_HAFIZASI)
        # son cagrinin token kullanimi — panel maliyet hesabi icin okur
        self.last_usage: dict[str, int] = {"giris": 0, "cache": 0, "cikis": 0}
        # panelin prompt denetleyicisi bunlari okur
        self.last_prompt: str = ""
        self.last_system: str = ""
        self.last_ornekler: list[dict] = []
        self.last_eylemler: list = []
        self.last_arama = False

    @staticmethod
    def bota_mi(satirlar: list[str], kullanici: str = "") -> bool:
        """Son cumle bota mi soylendi? Hayirsa model hic cagrilmaz (hiz + gereksiz konusma yok)."""
        if not satirlar:
            return False
        son = satirlar[-1]
        ad = ADRES
        govde = son.split(":", 1)[-1]
        kisa_adlar = {re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", v).strip())[-1].lower()
                      for v in HITAP.values() if v} - {"", "soldierboy"} | {"halit", "efe", "mustafa", "ömer", "semih", "routh"}
        baska_ad = any(re.search(r"\b" + re.escape(a) + r"\w*", govde.lower()) for a in kisa_adlar)
        if re.search(ad + r"|\bbot(u|a|un|la|cuk|ta|tan)?\b", son, re.I):
            # "Mustafa, bota şarkı açtırabilirsin" botu ANLATIYOR, bota soylemiyor (09.12 hakem)
            if not re.search(ad, son, re.I) and re.search(r"\bbot(a|un|tan|la)\b", govde, re.I) \
                    and baska_ad and not re.search(r"\b(sen|sana|seni|senin)\b", govde, re.I):
                return False
            # oyundaki yapay zeka da "bot": "ananı sikeyim tuttu botu" kaleciye (09.12 hakem)
            if not re.search(ad, son, re.I) and re.search(r"\b(tuttu|kurtardı|kaleci\w*|gol\w*|şut\w*|attı|"
                                                             r"pas\w*|maç\w*|rakip|takım\w*|oyun\w*)\b", govde, re.I):
                return False
            return True   # "amına kodumun botu", "bota söyle" da hitap
        cogul = re.search(r"\b(kapatın|açın|gidin|konuşun|susun|bakın|gelin|yapın|olun|edin|"
                          r"\w+ (?:olur|eder|yapar|verir) musunuz|\w+ (?:misiniz|mısınız)|beyler|arkadaşlar)\b", govde, re.I)
        if "TEK KİŞİ var" in kullanici:
            return True   # kanalda bir kisi kaldiysa her lafi bota (09.12 hakem: Halit tekken susuyordu)
        if re.search(r"\b(bob|boss|chatgpt|chat gpt|botçum|botçuk)\b", govde, re.I):
            return True   # yaziya cevirmenin bozdugu hitaplar
        if re.match(r"\s*(selam\w*|merhaba\w*|selamünaleyküm|sa|naber)\b(?!\s+söyle)", govde, re.I) \
                and len(govde.split()) <= 8 and not baska_ad:
            return True   # kanala gelip selam veren: bot da selam alir (09.12 hakem: "Merhaba abi"ye sustu)
        if re.search(r"\bsesten çık", govde, re.I) and not baska_ad:
            return True   # adsiz "sesten cik" bota (insanlara "sesten cik" denirken ad soylenir)
        son3 = []   # botun son konusmasindan sonraki en fazla 3 satir
        for x in reversed(satirlar[-3:]):
            if x.startswith(AD + ":"):
                break
            son3.append(x)
        if any(re.search(r"\b(açtığın|çaldığın)\b|\bne açtın\b", x.split(":", 1)[-1], re.I) for x in son3):
            return True   # "az önce açtığın şarkı neydi" -> sarkiyi bot acar
        if len(govde.split()) <= 5 and re.search(r"z[ıi]n[kg]\w*|neymar|\bwegh\b|lvbel|level c5|güldüğün gün|tak tak|tangam",
                                                 govde, re.I) \
                and any(re.search(r"şarkı|\baç\w*|\bçal\w*", x, re.I) for x in satirlar[-6:-1]):
            return True   # sarki konusulurken yalniz sarki adi: "Zınk Neymar" -> ac
        if re.search(r"\bşarkı\w*\b[^.?!]{0,25}\b(aç|çal|kapat|kes|durdur|devam|değiştir|geç|full)\w*"
                     r"|\b(aç|çal|kapat|devam ettir)\w*\b[^.?!]{0,15}\bşarkı", govde, re.I):
            return True   # sesli kanalda sarkiyi ancak bot acar: adsiz sarki komutu da bota
        if re.search(r"niye sus|neden sus|cevap ver|konuşsana|niye konuşmuyo|sesin çıkmıyo", govde, re.I) \
                and any(x.startswith(AD + ":") or re.search(ad + r"|\bbot\w*", x, re.I) for x in satirlar[-7:-1]):
            return True   # "niye susuyorsun, cevap ver" -> bota sitem
        onceki = satirlar[-2] if len(satirlar) >= 2 else ""
        if onceki.startswith(AD + ":") and not cogul:   # cogul emir gruba: "soğuk geliyor kapatın", "sessiz olur musunuz"
            # bota cevap: yalniz botun az once seslendigi kisi (09.12 canli: bot konusunca herkesin
            # oyun lafini kendine sanip 38 kez alakasiz cevap verdi)
            kim = son.split(":", 1)[0].strip()
            hitap = HITAP.get(kim, kim)
            kisa = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", hitap).strip())[-1].lower() if hitap else ""
            bot_lafi = onceki.split(":", 1)[-1].lower()
            if kisa and kisa in bot_lafi and (
                    "?" in bot_lafi   # bot ona soru sordu: her cevap gecer ("Güldüğün gün")
                    or re.search(r"\?|\b(sen|sana|seni|senin|niye|neden|nasıl|hangi|kaç)\b|"
                                 r"\b(aç\w*|kapat\w*|geç\w*|kıs\w*|çal\w*|söyle\w*|\w+sana|\w+sene|yanlış|ters)\b",
                                 son.split(":", 1)[-1], re.I)):
                return True
            adlar_ = set(HITAP.values()) | {"beyler"}
            for s_ in satirlar[-12:]:
                k_ = s_.split(":", 1)[0].strip()
                h_ = HITAP.get(k_, k_)
                p_ = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", h_).strip())
                if p_ and p_[-1] and k_ != AD:
                    adlar_.add(p_[-1])
            if not re.search(r"|".join(re.escape(v.lower()) for v in adlar_), bot_lafi) \
                    and re.search(r"\?|\b(sen|sana|seni|senin|görüşürüz|hoşça\w*|bay bay|çık\w*|git)\b|"
                                  r"\b(aç\w*|kapat\w*|geç\w*|kıs\w*|çal\w*|söyle\w*|yanlış|ters)\b", son, re.I):
                return True   # bot kimseye adla seslenmediyse ona donen soru
        if onceki and not onceki.startswith(AD + ":") and re.search(ad + r"|\bbot\b", onceki, re.I) and (
                "?" in onceki or re.search(r"\b(aç\w*|kapat\w*|geç\w*|kıs\w*|çal\w*|söyle\w*)\b", onceki, re.I)):
            return True   # bota sorulan soruya arada biri tek laf girdi
        if Brain.bekleyen_hitap(satirlar):
            return True   # bot konusurken biri ona seslendi, sonra baskalari konustu
        if Brain.kufur_bota(satirlar) and any(s.startswith(AD + ":") for s in satirlar[-5:-1]):
            return True   # bot az once konustu, ardindan kufur: buyuk ihtimalle bota
        if Brain.ses_testi_mi(son):
            return True   # ses testi: adsiz da olsa cevaplanir
        if Brain.sarki_caliyor(satirlar, kullanici) and re.search(r"\b(kes|kapat|yeter|durdur|kıs)", son, re.I):
            return True   # sarki calarken adsiz "kes sunu / kis" bota
        if Brain.duzeltme_mi(satirlar):
            return True   # botun son isine "ters yaptin / yanlis" (araya biri girmis olabilir)
        if Brain.parcali_istek(satirlar):
            return True   # "Asker bana bir" ... (araya laf) ... "sarki ac, Sagopa olsun"
        if Brain.sohbet_devam_istek(satirlar) and not cogul:
            return True   # bot az once bu kisiyle konustu, ayni kisi adsiz istekte bulundu ("Level C5 tak tak acsana")
        return False

    @staticmethod
    def kufur_bota(satirlar: list[str]) -> bool:
        """Kufur gercekten BOTA mi: satirda bot/asker geciyor, ya da bot bir onceki satirda bu kisiye konustu."""
        son = satirlar[-1] if satirlar else ""
        kim = son.split(":", 1)[0].strip()
        onceki = satirlar[-2] if len(satirlar) >= 2 else ""

        def bota(satir: str, arka: str) -> bool:
            if not KUFUR.search(satir):
                return False
            if re.search(ADRES + r"|\bbot\w*", satir, re.I):
                return True
            hitap = HITAP.get(kim, kim)
            kisa = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", hitap).strip())[-1] if hitap else ""
            return arka.startswith(AD + ":") and bool(kisa) and kisa.lower() in arka.lower()

        if bota(son, onceki):
            return True
        # "Azdın mı?" gibi devam: ayni kisi bir onceki satirda bota kufretti
        iki = satirlar[-3] if len(satirlar) >= 3 else ""
        return onceki.split(":", 1)[0].strip() == kim and bota(onceki, iki)

    @staticmethod
    def bekleyen_hitap(satirlar: list[str]) -> str:
        """Botun son sozunden sonra (en fazla 4 satir) bota seslenilmis ama cevapsiz kalmis satir."""
        for s in reversed(satirlar[-4:-1]):
            if s.startswith(AD + ":"):
                return ""
            if re.search(ADRES + r"|\bbot(u|a|un)?\b", s, re.I) and (
                    "?" in s or re.search(r"\b(aç\w*|kapat\w*|geç\w*|kıs\w*|çal\w*|söyle\w*|\w+sana|\w+sene)\b",
                                          s.split(":", 1)[-1], re.I)):
                return s   # acik bir soru/istek (tek basina "asker ne yapiyor" degil)
        return ""

    def karisabilir(self, satirlar: list[str]) -> bool:
        """Bota soylenmemis cumleye kendiliginden katilma: tartisma/fikir var, bot bir suredir sustu."""
        oran = float(os.getenv("KARISMA_ORANI", "0.25"))
        if oran <= 0 or not satirlar:
            return False
        if time.monotonic() - getattr(self, "_son_karisma", 0.0) < float(os.getenv("KARISMA_ARA_SN", "90")):
            return False
        if any(s.startswith(AD + ":") for s in satirlar[-4:-1]):
            return False   # zaten az once konustu
        son = satirlar[-1].split(":", 1)[-1]
        if len(son.split()) < 4:
            return False
        tartisma = re.search(
            r"daha iyi|en iyi|en kötü|bence|sence|bana göre|katılmıyorum|yok öyle|saçma|abartma|haksız|"
            r"kim daha|hangisi|hangi(si)? daha|değil mi|mi daha|olur mu|olmaz|imkansız|kesin|asla|"
            r"\bmal\b|berbat|efsane|bok gibi|çok iyi|çok kötü|neden|niye|\?", son, re.I)
        return bool(tartisma) and random.random() < oran

    @staticmethod
    def sohbet_devam_istek(satirlar: list[str]) -> bool:
        if len(satirlar) < 2:
            return False
        son = satirlar[-1]
        kim = son.split(":", 1)[0].strip()
        govde = son.split(":", 1)[-1]
        # istek ya da bota soru: "aç", "bana X de", "eder misin", "ne diyon"
        if not re.search(r"\b(aç\w*|kapat\w*|geç\w*|kıs\w*|çal\w*|söyle\w*|bak\w*|ara\w*|versene|desene|de|"
                         r"misin|mısın|musun|müsün|diyon|diyorsun|napıyon|ne yapıyorsun)\b|\?", govde, re.I):
            return False
        hitap = HITAP.get(kim, kim)
        kisa = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", hitap).strip())[-1] if hitap else ""
        pencere = satirlar[-7:-1]
        for i in range(len(pencere) - 1, -1, -1):
            if pencere[i].startswith(AD + ":"):
                once = pencere[i - 1] if i >= 1 else ""
                adla = (hitap.lower() in pencere[i].lower()
                        or (len(kisa) >= 3 and re.search(r"\b" + re.escape(kisa) + r"\b", pencere[i], re.I)))
                herkese = bool(re.search(r"\bbeyler\b", pencere[i], re.I)
                               and re.search(r"\b(sen|sende|sen de|asıl sen)\b", govde, re.I))
                return bool(adla) or herkese or once.split(":", 1)[0].strip() == kim
        return False

    @staticmethod
    def ses_testi_mi(son: str) -> bool:
        return bool(re.search(r"ses(im|imi|ler|i)? (geliyor|duyuyor|gidiyor|var mı|gidiyor mu)|duyuluyor mu"
                              r"|duyuyor musun|beni duyan|sesim var mı", son, re.I))

    @staticmethod
    def sarki_caliyor(satirlar: list[str], kullanici: str = "") -> bool:
        return "şarkı çalıyor" in kullanici or any(
            s.startswith(AD + ":") and re.search(r"açıyorum|açtım", s) for s in satirlar[-5:])

    @staticmethod
    def duzeltme_mi(satirlar: list[str]) -> bool:
        son = satirlar[-1] if satirlar else ""
        return any(s.startswith(AD + ":") for s in satirlar[-4:-1]) and bool(
            re.search(r"yanlış|o değil|öyle değil|ters yaptın|tersini|olmadı|dedim", son, re.I))

    @staticmethod
    def parcali_istek(satirlar: list[str]) -> bool:
        """Ayni kisinin son 4 satir icindeki onceki parcasinda ad gectiyse ve arada bot konusmadiysa."""
        if not satirlar or ":" not in satirlar[-1]:
            return False
        kim, devam = satirlar[-1].split(":", 1)
        # devam parcasi bir istek gibi olmali ("sarki ac, Sagopa olsun"), duz sohbet degil
        if not re.search(r"\b(aç|kapat|geç|kıs|olsun|söyle|bak|ara|çal)\b", devam, re.I):
            return False
        for s in reversed(satirlar[-4:-1]):
            if s.startswith(AD + ":"):
                return False
            if s.split(":", 1)[0] == kim and re.search(ADRES, s, re.I):
                return len(s.split(":", 1)[1].split()) <= 4   # yarim kalmis kisa parca ("Asker bana bir")
        return False

    async def reply(self, conversation: str, idle: bool = False, durum: str = "") -> str:
        conversation = sanatci_duzelt(conversation)   # "Wack'ten güldüğün gün" -> Wegh (model de dogru adi gorsun)
        ex = pick_examples(conversation)
        yapili = os.getenv("YAPILI", "0") == "1"
        sistem = load_persona() + SYS_SUFFIX + (YAPILI_TALIMAT if yapili else "")
        kullanici = build_user_message(conversation, list(self.recent), idle, durum, ex=ex)
        self.last_system, self.last_prompt, self.last_ornekler = sistem, kullanici, ex
        if yapili:
            satirlar = [s for s in conversation.strip().splitlines() if s.strip()]
            son = satirlar[-1] if satirlar else ""
            self._son_satir = son
            self._satirlar = satirlar
            self._karisma = False
            govde = son.split(":", 1)[-1]
            hitapli = re.search(ADRES + r"|\bbot\w*", govde, re.I)
            # "Bot sus, beş dakika sus" -> gercekten sustur (09.12 canli: sus dendi, 12 sn sonra konustu)
            m = re.search(r"\b(sus|sessiz ol|kapa çeneni|konuşma)\b", govde, re.I)
            baskasina = re.search(r"(sus|sessiz ol)\s*(de|desene|diyin|diyesin)\b|'[ae] sus", govde, re.I)
            if hitapli and m and not baskasina and not re.search(r"susma|konuşabilirsin|konuş artık", govde, re.I):
                dk = re.search(r"(\d+|bir|iki|üç|beş|on)\s*dakika", govde, re.I)
                sayi = {"bir": 1, "iki": 2, "üç": 3, "beş": 5, "on": 10}
                n = (int(dk.group(1)) if dk and dk.group(1).isdigit() else sayi.get((dk.group(1).lower() if dk else ""), 2))
                self._sessiz_bitis = time.monotonic() + 60 * min(max(n, 1), 30)
                self.last_eylemler, self.last_karar, self.last_arama = [], {"konus": False, "sebep": "sus dendi"}, False
                return ""
            if hitapli and re.search(r"konuş|susma|sesini aç|cevap ver|\?", govde, re.I):   # bota dogrudan soru da susmayi bitirir
                self._sessiz_bitis = 0.0
            if time.monotonic() < getattr(self, "_sessiz_bitis", 0.0):
                # sessizken yalniz acik is istegi (sarki/kanal/ses) yapilir, sohbet yok
                if not (hitapli and re.search(r"\b(aç\w*|kapat\w*|geç\w*|kıs\w*|çal\w*|çık)\b", govde, re.I)):
                    self.last_eylemler, self.last_karar, self.last_arama = [], {"konus": False, "sebep": "sessiz"}, False
                    return ""
            kim_ad = son.split(":", 1)[0].strip()
            kim_hitap = HITAP.get(kim_ad, kim_ad)
            kim_kisa = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", kim_hitap).strip())[-1].capitalize() if kim_hitap else ""
            kullanici += (f"\n\n(SON SATIRI SÖYLEYEN: {kim_ad} -> adı {kim_kisa}. Cevap veriyorsan ona '{kim_kisa}' "
                          "diye seslen; başka birinin adını kullanma. Yalnız SON satıra / sana yapılan son isteğe "
                          "cevap ver, eski konulara dönme.)")
            if not idle and not self.bota_mi(satirlar, kullanici):
                if not self.karisabilir(satirlar):
                    self.last_eylemler, self.last_karar, self.last_arama = [], {"konus": False, "sebep": "bota degil"}, False
                    return ""
                # sohbete kendiliginden katilma: tartisma/fikir konusu, bot bir suredir susuyor
                self._karisma = True
                self._son_karisma = time.monotonic()
                kullanici += ("\n\n(BU TURDA ARAYA GİRİYORSUN: son cümle sana söylenmedi ama bir tartışma/fikir/soru "
                              "var ve sen de bu grubun bir üyesisin. konus=true yap ve gerçek bir arkadaş gibi araya gir: "
                              "bir tarafı tut, itiraz et, kendi fikrini söyle ya da kısa bir laf at (tek cümle, konuşanın "
                              "adıyla, kesin konuş). Oyun/futbol/maç konusunda bildiğin bir şey varsa söyle (örn. "
                              "Donnarumma mı başka kaleci mi, hangi tuş kombinasyonu). 'Sizce' diye gruba sorulduysa "
                              "MUTLAKA cevap ver. Yalnız cümle tamamen anlamsızsa konus=false. Eylem ve arama yok. "
                              "Bu durumda 'baskasina ise susma' kuralı geçersiz. Kendiliğinden araya girerken KÜFÜR YOK, nasihat yok ('sakin ol' yok); sadece konuya dair fikir.)")
                return await self._yapili(sistem, kullanici)
            son2 = " ".join(satirlar[-2:])
            bekleyen = self.bekleyen_hitap(satirlar)
            if bekleyen and not re.search(ADRES + r"|\bbot", son, re.I):
                kullanici += (f"\n\n(İPUCU: şu satır sana söylendi ama sen konuşurken geldi, cevapsız kaldı: "
                              f"\"{bekleyen}\". Son satırı değil, ONU cevapla / isteneni yap; 'tartış, laf sok, de' dendiyse duyurma ('tamam başlıyor' yok), "
                              "doğrudan yap. kime=bana, konus=true.)")
            elif re.search(ADRES + r"|\bbot\b", son, re.I) or (
                    re.search(ADRES, son2, re.I) and "?" in son2):
                kullanici += ("\n\n(İPUCU: son cümlede adın geçiyor, yani SANA söylendi: kime=bana, konus=true. "
                              "Bir istek varsa eylemi doldur. Sadece 'sus' denirse sus.)")
            elif self.duzeltme_mi(satirlar) or (len(satirlar) >= 2 and satirlar[-2].startswith(AD + ":")
                                                and re.search(r"hayır", son, re.I)):
                kullanici += ("\n\n(İPUCU: son cümle senin son işine DÜZELTME: sana söylendi, konus=true. "
                              "İlk istenen şeyi doğru yap: kanalsa doğru kanala kanal_degistir, ses ters "
                              "ayarlandıysa ters yönde ses_artir/ses_azalt, şarkı yanlışsa doğru şarkıyı sarki_ac; "
                              "soruysa önceki sorunun türünü (overall/fiyat/skor) koruyarak yalnız doğru cevabı ver.)")
            elif self.parcali_istek(satirlar):
                kim = son.split(":", 1)[0]
                kullanici += (f"\n\n(İPUCU: {kim} sana bir isteği parça parça söyledi, araya başkaları girdi. "
                              f"{kim}'in son satırlarını birleştirip isteği yap.)")
            elif self.bekleyen_hitap(satirlar) and not re.search(ADRES + r"|\bbot", son, re.I):
                b = self.bekleyen_hitap(satirlar)
                kullanici += (f"\n\n(İPUCU: şu satır sana söylendi ama sen konuşurken geldi, cevapsız kaldı: \"{b}\". "
                              "Son satırı değil, ONU cevapla / isteneni yap. kime=bana.)")
            elif Brain.kufur_bota(satirlar) and (any(s.startswith(AD + ":") for s in satirlar[-5:-1])
                                                 or re.search(ADRES + r"|\bbot", son.split(":", 1)[-1], re.I)):
                kim = son.split(":", 1)[0]
                kullanici += (f"\n\n(İPUCU: {kim} sana küfrediyor/sataşıyor. Susma: aynı dozda küfürlü, "
                              "kısa, esprili bir karşılık ver, adıyla. kime=bana.)")
            elif self.sohbet_devam_istek(satirlar) and not re.search(ADRES + r"|\bbot", son, re.I):
                kim = son.split(":", 1)[0]
                kullanici += (f"\n\n(İPUCU: {kim} az önce seninle konuşuyordu; bu soru/istek büyük ihtimalle SANA. "
                              "kime=bana, kısa cevap ver ya da isteneni yap.)")
            elif self.ses_testi_mi(son):
                kullanici += "\n\n(İPUCU: bu bir ses testi, sana soruluyor: 'Geliyor <isim>, net.' de.)"
            elif self.sarki_caliyor(satirlar, kullanici) and re.search(r"\b(kes|kapat|yeter|durdur)", son, re.I):
                kullanici += "\n\n(İPUCU: senin açtığın şarkı çalıyor; 'kes/kapat' şarkı için: sarki_durdur.)"
            elif len(satirlar) >= 2 and satirlar[-2].startswith(AD + ":"):
                kullanici += "\n\n(İPUCU: bir önceki satır senindi; son cümle sana cevap olabilir.)"
            onceki = satirlar[-2] if len(satirlar) >= 2 else ""
            if (onceki and not onceki.startswith(AD + ":") and re.search(ADRES + r"|\bbot\b", onceki, re.I)
                    and not re.search(ADRES + r"|\bbot\b", son, re.I)):
                kullanici += ("\n\n(İPUCU: bir önceki satırda sana bir istek/soru var ve henüz cevap vermedin; "
                              "araya başkası girdi. O isteği yap, kime=bana.)")
            # dokum guveni: iki okuma cok farkliysa ya da bilinen bir ada benzeyen bozuk kelime varsa soyle
            benzer = benzer_adlar(son)
            if benzer:
                kullanici += ("\n\n(DÖKÜM NOTU: son satırda bilinen adlara benzeyen bozuk yazımlar var: "
                              + "; ".join(benzer) + ". Bağlama uyuyorsa böyle anla.)")
            m = re.search(r"^(.*?)\s*\[başka duyuluş: (.*)\]\s*$", son.split(":", 1)[-1])
            if m:
                import difflib
                sd = lambda x: re.sub(r"[^\wçğıöşü]", "", x.lower())
                if difflib.SequenceMatcher(None, sd(m.group(1)), sd(m.group(2))).ratio() < 0.6:
                    kullanici += ("\n\n(DÖKÜM NOTU: iki okuma birbirinden çok farklı, döküm güvenilmez. "
                                  "Ne dendiği bağlamdan net çıkmıyorsa anlasilma=anlamsiz ya da tahmin seç; "
                                  "okumalardan birine güvenip cevap verme, arama yapma, iş yapma.)")
            return await self._yapili(sistem, kullanici)
        msg = await client.messages.create(
            model=A.ANTHROPIC_MODEL,
            max_tokens=max(A.CLAUDE_MAX_TOKENS, 1024),
            output_config={"effort": A.CLAUDE_EFFORT},
            **({} if A.CLAUDE_THINKING else {"thinking": {"type": "between_tools" if "sonnet-5-5" in A.ANTHROPIC_MODEL else "disabled"}}),
            system=[{"type": "text", "text": sistem,
                     "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
            tools=ARACLAR,
            messages=[{"role": "user", "content": kullanici}],
        )
        u = msg.usage
        self.last_usage = {
            "giris": (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0),
            "cache": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cikis": u.output_tokens or 0,
        }
        # web aramasi yapildiysa, son arama sonucundan SONRAKI metin asil cevaptir
        bloklar = list(msg.content)
        son_arama = max((i for i, b in enumerate(bloklar) if b.type == "web_search_tool_result"), default=-1)
        ham = " ".join(b.text.strip() for b in bloklar[son_arama + 1:] if b.type == "text")
        self.last_eylemler = [(b.name, b.input) for b in bloklar if b.type == "tool_use"]
        self.last_arama = son_arama >= 0
        text = clean_reply(ham)
        if text:
            self.recent.append(text)
        return text

    def _canli_yasak(self, metin: str) -> bool:
        """Realtime konusurken yazisi akan cevapta yasak laf cikarsa ses kesilir."""
        if re.search(r"sakin ol|sakin kal|sakinleş|küfretme|küfür etme|ağzını topla|kavga etmeyelim|sohbeti bozma|"
                     r"söylediğim (laf|bir laf)|lafıydı|kastettim", metin, re.I):
            return True
        if getattr(self, "_canli_idle", False) and re.search(
                r"anlamad|duymad|tekrar (eder|et|söyle)|cevap verdim|ne dedi(n|ğini)", metin, re.I):
            return True
        kufurlu = KUFUR.search(metin) or re.search(r"amına|sikeyim|ananı", metin, re.I)
        son = getattr(self, "_son_satir", "").split(":", 1)[-1]
        bota_kufur = self.kufur_bota(getattr(self, "_satirlar", [])) or (
            re.search(ADRES + r"|\bbot\w*", son, re.I) and re.search(r"\b(amk|aq|mk|amq|sg|siktir\w*|oç|piç)\b", son, re.I))
        if kufurlu and (getattr(self, "_karisma", False) or not bota_kufur):
            return True
        return False

    async def _canli(self, sistem: str, kullanici: str) -> str:
        """Realtime ile sesli cevap: ses dogrudan kanala akar; eylemler kurallardan gecip last_eylemler'e yazilir."""
        c = self.canli
        satirlar = getattr(self, "_satirlar", [])
        son = getattr(self, "_son_satir", "")
        govde = son.split(":", 1)[-1]
        kim = son.split(":", 1)[0].strip()
        kim = HITAP.get(kim, kim)
        kim = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", kim).strip())[-1].capitalize() if kim else kim
        self._canli_idle = "kendiliğinden SOHBET AÇ" in kullanici
        karisma = getattr(self, "_karisma", False)
        self.last_eylemler, self.last_arama = [], False
        self.last_karar = {"canli": True}
        sarki_acik = any(re.match(re.escape(AD) + r":.*\baçıyorum\b", x, re.I) for x in satirlar[-10:])
        # --- kesin kurallar (modelden once): durdur / devam ettir / rastgele sarki ---
        if sarki_acik and re.search(r"\b(durdur\w*|dur dur|açma açma|açma\b|kes şunu|kes şu|kapat\w*)", govde, re.I) \
                and not re.search(r"\b(açma(yı|ya)|kapatma)\b|ışı|kapıyı|pencere|mikrofon|kamera|oyunu", govde, re.I):
            self.last_eylemler = [("sarki_durdur", {})]
            return ""
        on_soz = ""
        if re.search(r"devam ettir|deminki|demin açtığın|az önceki|baştan aç|tekrar aç|full aç", govde, re.I):
            onceki = getattr(self, "_son_sarki", "")
            if onceki:
                self.last_eylemler = [("sarki_ac", {"arama": onceki})]
                on_soz = f"Sadece şunu söyle, başka bir şey ekleme: \"{onceki} açıyorum.\""
        if not on_soz and re.search(r"\b(bir|güzel|iyi|herhangi|rastgele)\s+(bir\s+)?şarkı\w*\s+(aç|çal)", govde, re.I):
            arg = random.choice(["ZINK NEYMAR heem music", "Lvbel C5 Tak Tak", "Wegh Güldüğün Gün"])
            self._son_sarki = arg
            self.last_eylemler = [("sarki_ac", {"arama": arg})]
            ad_ = arg.replace(" heem music", "").title() if "ZINK" in arg else arg
            on_soz = f"Sadece şunu söyle: \"{ad_} açıyorum, sevmezseniz söylersiniz.\""
        cal = self.canli_cal
        talimat = load_persona() + CANLI_TALIMAT + "\n\n" + kullanici
        if on_soz:
            sonuc = await c.cevap(talimat + "\n\n(" + on_soz + ")", cal.yaz, None, araclar=False, son=son)
            await cal.bitir()
            self.canli_konustu = bool(sonuc["metin"])
            self.son_canli = sonuc
            return sonuc["metin"]
        # son konusanin sesini modele ver (dokum bozuksa bile sesi duysun); yalniz son satirin sahibininse
        ses = getattr(self, "canli_son_ses", None)
        if not ses or self._canli_idle or not son.startswith(str(ses[0]) + ":"):
            ses = None
        sonuc = await c.cevap(talimat, cal.yaz, self._canli_yasak, araclar=not karisma, ses=ses, son=son)
        metin = sonuc["metin"]
        eylemler, sorgu = [], ""
        sade = lambda x: re.sub(r"[^\wçğıöşü]", "", x.lower())
        for ad, arg, call_id in sonuc["araclar"]:
            arg = arg if isinstance(arg, dict) else {}
            if ad == "internette_ara":
                sorgu = str(arg.get("sorgu") or govde).strip()
            elif ad == "sesten_cik":
                if re.search(r"siktir|defol|başka odaya|s\*ktir", govde, re.I) or not re.search(
                        r"asker|soldier|bot|\bçık|\bcik", son, re.I):
                    continue   # kufurlu "siktir git" / belirsiz laf: cikma (09.12)
                eylemler.append(("sesten_cik", {}))
            elif ad == "kanal_degistir":
                hedef = str(arg.get("kanal", ""))
                if hedef and sade(hedef)[:3] in sade(" ".join(satirlar[-3:])):
                    eylemler.append(("kanal_degistir", {"kanal": hedef}))
            elif ad == "sarki_ac":
                a = sanatci_duzelt(str(arg.get("arama", "")))
                if a and not re.search(r"rastgele|bir şarkı|herhangi", a, re.I):
                    self._son_sarki = a
                    eylemler.append(("sarki_ac", {"arama": a}))
            elif ad in ("sarki_durdur", "ses_ayarla"):
                eylemler.append((ad, arg))
        self.last_eylemler = eylemler
        if sorgu:
            self.last_arama = True
            await cal.bitir()
            bulunan = await self._ara_cevapla(sistem, kullanici, sorgu) or "Bilmiyorum, bulamadım."
            s2 = await c.cevap(talimat + f"\n\n(Arama sonucu, bunu kendi ağzınla kısaca söyle, rakamı aynen koru: \"{bulunan}\")",
                               cal.yaz, None, araclar=False, son=son)
            metin = (metin + " " + s2["metin"]).strip()
        elif not metin and eylemler and eylemler[0][0] in ("sarki_ac", "kanal_degistir"):
            s2 = await c.cevap(talimat + "\n\n(İsteneni yaptın; bunu 3-5 kelimeyle söyle, araç çağırma.)", cal.yaz, None,
                               araclar=False, son=son)
            metin = s2["metin"]
        await cal.bitir()
        if sonuc["iptal"]:
            logging.getLogger("brain").info("canli cevap kesildi (yasak laf): %s", metin)
            metin = ""
        self.canli_konustu = bool(metin)
        self.son_canli = sonuc
        if metin:
            self.recent.append(metin)
        return metin

    async def _ara_cevapla(self, sistem: str, kullanici: str, sorgu: str) -> str:
        """Internette arar ve sonucu tek kisa cumleyle soyler."""
        try:
            msg = await client.messages.create(
                model=A.ANTHROPIC_MODEL,
                max_tokens=1500,
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": {
                    "type": "object", "properties": {"metin": {"type": "string", "description": "sesli okunacak tek kısa cümle"},
                                                   "kaynak": {"type": "string", "description": "rakamı gördüğün arama sonucunun başlığı, aynen; rakam yoksa boş"}},
                    "required": ["metin", "kaynak"], "additionalProperties": False}}},
                thinking={"type": "between_tools" if "sonnet-5-5" in A.ANTHROPIC_MODEL else "disabled"},
                system=load_persona(),
                tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 2}],
                tool_choice={"type": "auto" if "sonnet-5-5" in A.ANTHROPIC_MODEL else "any"},   # "bakiyorum" deyip aramadan kalmasin: once mutlaka ara
                messages=[{"role": "user", "content":
                           kullanici + f"\n\n(Bugün {time.strftime('%d.%m.%Y')}." + (" Güncel EA FC oyunu FC 27." if re.search(r"\bfc\b|fifa|coin|overall|kart", sorgu, re.I) else "") + f" Önce web_search ile şunu ara: {sorgu}. Sadece sorulan şeyi söyle (overall sorulduysa overall, fiyat sorulduysa fiyat). Sonra SADECE "
                           "seslendirilecek cevabını yaz: TEK kısa cümle (en fazla 15 kelime), rakamı net söyle, kaynağı "
                           "ya da aradığını anlatma. Yazdığın HER kelime sesli okunacak, iç düşünce yazma. "
                           "Sonuçlar birden fazla seçenek veriyorsa (örn. farklı kartlar) en bilineninin "
                           "rakamını söyle ya da hangisini sorduğunu kısaca sor. Bulamadıysan 'bulamadım' de.)"}],
            )
            self.last_arama = any(b.type == "web_search_tool_result" for b in msg.content)
            bloklar = list(msg.content)
            son = max((i for i, b in enumerate(bloklar) if b.type == "web_search_tool_result"), default=-1)
            ham = "".join(b.text for b in bloklar[son + 1:] if b.type == "text")
            j = json.loads(ham[ham.find("{"): ham.rfind("}") + 1])
            metin = clean_reply(j.get("metin", ""))
            # Rakam denetimi: sonuc icerigi sifreli, ama basliklar okunur. Rakam soyluyorsa
            # gercek bir sonucun basligini gostermeli; sonuc yoksa ya da baslik uydurmaysa rakam soyleme.
            basliklar = [getattr(r, "title", "") or "" for b in bloklar if b.type == "web_search_tool_result"
                         for r in (b.content if isinstance(b.content, list) else [])]
            adsiz_ = re.sub(r"\b(fc|fifa|pes|gta|cs|c|metin)\s*\d+\b|\bcs2\b", "", metin, flags=re.I)
            if re.search(r"\d", adsiz_) and not re.search(r"bulamadım|bilmiyorum", metin, re.I):
                kel = lambda x: set(re.findall(r"[a-zçğıöşü0-9]{3,}", x.lower()))
                k = kel(j.get("kaynak") or "")
                # baslik birebir kopyalanmayabilir: kelimelerinin yarisi bir gercek baslikta olsun
                if not basliklar or not k or not any(len(k & kel(t)) >= max(2, len(k) // 2) for t in basliklar if t):
                    logging.getLogger("brain").info("rakam kaynaksiz, soylenmedi: %r kaynak=%r", metin, j.get("kaynak"))
                    return "Net bir rakam bulamadım."
            return metin
        except Exception:
            logging.getLogger("brain").exception("arama cevabi alinamadi: %s", sorgu)
            return ""

    async def _yapili(self, sistem: str, kullanici: str) -> str:
        self.canli_konustu = False
        if getattr(self, "canli", None) is not None and not getattr(self, "canli_sessiz", False):
            try:
                return await self._canli(sistem, kullanici)
            except Exception:
                logging.getLogger("brain").exception("realtime hatasi, Haiku yoluna dusuldu")
                self.canli_konustu = False
        msg = await client.messages.create(
            model=A.ANTHROPIC_MODEL,
            max_tokens=max(A.CLAUDE_MAX_TOKENS, 1500),
            output_config={"effort": A.CLAUDE_EFFORT,
                           "format": {"type": "json_schema", "schema": YAPILI_SEMA}},
            **({} if A.CLAUDE_THINKING else {"thinking": {"type": "between_tools" if "sonnet-5-5" in A.ANTHROPIC_MODEL else "disabled"}}),
            system=[{"type": "text", "text": sistem, "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
            tools=[ARACLAR[0]],
            messages=[{"role": "user", "content": kullanici}],
        )
        u = msg.usage
        self.last_usage = {
            "giris": (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0),
            "cache": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cikis": u.output_tokens or 0,
        }
        bloklar = list(msg.content)
        son_arama = max((i for i, b in enumerate(bloklar) if b.type == "web_search_tool_result"), default=-1)
        self.last_arama = son_arama >= 0
        ham = "".join(b.text for b in bloklar[son_arama + 1:] if b.type == "text").strip()
        try:
            j = json.loads(ham[ham.find("{"): ham.rfind("}") + 1])
            if getattr(self, "_karisma", False):   # kendiliginden katilmada is yapma, arama yapma
                j["eylem"], j["arg"], j["ara"] = "yok", "", ""
                if j.get("konus") and j.get("metin"):
                    j["kime"] = "bana"
        except Exception:
            self.last_eylemler, self.last_karar = [], {}
            return ""
        self.last_karar = j
        e, arg = j.get("eylem", "yok"), (j.get("arg") or "").strip()
        son_govde = getattr(self, "_son_satir", "").split(":", 1)[-1]
        if re.search(r"devam ettir|deminki|demin açtığın|az önceki|baştan aç|tekrar aç|full aç", son_govde, re.I) \
                and (e in ("sarki_ac", "yok", "ses_artir", "sarki_durdur")) and not (e == "sarki_ac" and arg and not re.search(r"rastgele|son|önceki|demin", arg, re.I)):
            # "sarkiya devam ettir / deminkini full ac": son acilan sarkiyi yeniden ac (09.12 hakem)
            onceki_sarki = getattr(self, "_son_sarki", "")
            if not onceki_sarki:
                for s_ in reversed(getattr(self, "_satirlar", [])):
                    m_ = re.match(re.escape(AD) + r":\s*(?:Tamam\s+\w+,\s*)?(.+?)\s*(?:'[ıiuü]|'y[ıiuü])?\s+açıyorum", s_, re.I)
                    if m_:
                        onceki_sarki = m_.group(1).strip(" ,.'")
                        break
            if onceki_sarki:
                e, arg = "sarki_ac", onceki_sarki
                j["eylem"], j["arg"], j["konus"] = "sarki_ac", arg, True
                if not (j.get("metin") or "").strip():
                    j["metin"] = "Açıyorum."
        # sarki acikken "bot durdur", "açma açma", "kes şunu": model "yok" dese de durdur (09.12 hakem)
        sarki_acik = any(re.match(re.escape(AD) + r":.*\baçıyorum\b", x, re.I) for x in getattr(self, "_satirlar", [])[-10:])
        if e in ("yok", "ses_artir", "ses_azalt") and sarki_acik and re.search(
                r"\b(durdur\w*|dur dur|açma açma|açma\b|kes şunu|kes şu|kapat\w*)", son_govde, re.I) \
                and not re.search(r"\b(açma(yı|ya)|kapatma)\b|ışı|kapıyı|pencere|mikrofon|kamera|oyunu", son_govde, re.I):
            e, arg = "sarki_durdur", ""
            j["eylem"], j["konus"] = "sarki_durdur", True
            if not (j.get("metin") or "").strip() or re.search(r"kapatmıyorum|devam|açıyorum", j.get("metin") or "", re.I):
                j["metin"] = "Tamam, kapattım."
        if e == "sarki_ac":
            arg = sanatci_duzelt(arg)
            if arg and not re.search(r"rastgele|bir şarkı|herhangi", arg, re.I):
                self._son_sarki = arg
        esle = {"sarki_ac": ("sarki_ac", {"arama": arg}), "sarki_durdur": ("sarki_durdur", {}),
                "ses_artir": ("ses_ayarla", {"yon": "artir"}), "ses_azalt": ("ses_ayarla", {"yon": "azalt"}),
                "sesten_cik": ("sesten_cik", {}), "kanal_degistir": ("kanal_degistir", {"kanal": arg})}
        son_satir = getattr(self, "_son_satir", "")
        kim = son_satir.split(":", 1)[0].strip()
        kim = HITAP.get(kim, kim)
        kim = re.split(r"[_\s]+", re.sub(r"[^\w\s]", " ", kim).strip())[-1].capitalize() if kim else kim   # so_mustafa -> Mustafa
        anl = j.get("anlasilma", "net")
        if anl == "anlamsiz" and not (e == "sarki_ac" and arg):   # sarki istegi risksiz: duyulani ac
            # yanlis duyulmus olabilir: hicbir is yapma; konusacaksa yalniz tekrar iste
            self.last_eylemler = []
            text = f"Ne dedin {kim}, anlamadım?" if j.get("konus") and j.get("kime") == "bana" else ""
            if text:
                self.recent.append(text)
            return text
        if anl == "tahmin" and e in ("sesten_cik", "kanal_degistir"):
            # bozuk dokume dayanarak riskli is yapma: once kisaca sor
            self.last_eylemler = []
            text = (f"Çıkayım mı {kim}?" if e == "sesten_cik" else f"{yonelme(arg)} {'mı' if yonelme(arg).endswith('a') else 'mi'} geçeyim {kim}?" if arg else f"Hangi kanala geçeyim {kim}?")
            self.recent.append(text)
            return text
        if e == "sesten_cik" and not re.search(r"asker|soldier|bot|\bçık|\bcik|defol", son_satir, re.I):
            e = "yok"   # "gorusuruz" gibi belirsiz bir laf yuzunden kanaldan cikma
        onceki = getattr(self, "_satirlar", [])[-2:-1]
        sarki_var = self.sarki_caliyor(getattr(self, "_satirlar", []), kullanici)
        if e in ("yok", "ses_azalt") and sarki_var and not re.search(r"kıs|alçalt", son_satir, re.I) and re.search(r"\b(kes\b|kapat|yeter|durdur)", son_satir, re.I):
            e = "sarki_durdur"   # sarki calarken "kes sunu" = sarkiyi durdur
        hedef, adlar = None, []
        sade = lambda x: re.sub(r"[^\wçğıöşü]", "", x.lower())
        if e == "kanal_degistir":
            m = re.search(r"Sunucudaki ses kanalları: (.*?)(?:\. Sen şu an|\n|$)", kullanici)
            adlar = [re.sub(r"\s*\(\d+ kişi\)\s*$", "", x).strip() for x in (m.group(1).split(",") if m else [])]
            sade = lambda x: re.sub(r"[^\wçğıöşü]", "", x.lower())
            # hedef kanal, son 3 satirda gercekten (bozuk duyulmus olsa da) gecmeli: yoksa tahminle gecme
            import difflib
            toks = re.findall(r"[\wçğıöşü]+", " ".join(getattr(self, "_satirlar", [])[-3:]).lower())
            def gecti(k):
                ws = re.findall(r"[\wçğıöşü]+", k.lower())
                # "ses", "kanal" gibi genel kelimeler tek basina kanal secmesin
                ayirt = [w for w in ws if w not in ("ses", "kanal", "kanalı", "kanali")] or ws
                n = sum(any(t.startswith(w) or (len(t) >= 2 and w.startswith(t))
                            or difflib.SequenceMatcher(None, w, t).ratio() >= 0.75 for t in toks) for w in ayirt)
                return n == len(ayirt) or (len(ayirt) >= 3 and n >= len(ayirt) - 1)
            hedef = next((k for k in adlar if sade(arg) and (sade(arg) in sade(k) or sade(k) in sade(arg))), None)
            if adlar and (hedef is None or not gecti(hedef)):
                self.last_eylemler = []   # listede olmayan kanala (yanlis duyulmus) gecme, sor
                kim = son_satir.split(":", 1)[0].strip()
                kim = HITAP.get(kim, kim)
                text = (f"Şarkı mı açayım kanal mı geçeyim {kim}?"
                        if re.search(r"şarkı|aç", son_satir, re.I) else f"Hangi kanala geçeyim {kim}?")
                self.recent.append(text)
                return text
        belirsiz_istek = re.search(r"\b(bir|güzel|iyi|herhangi|rastgele)\s+(bir\s+)?şarkı\w*\s+(aç|çal)", son_govde, re.I)
        if belirsiz_istek and (e == "sarki_ac" and (not arg or re.search(r"rastgele|bir şarkı|herhangi", arg, re.I))
                               or e == "yok" and re.search(r"hangi şarkı|ne açayım|hangisini", j.get("metin") or "", re.I)):
            # "güzel bir şarkı aç": sorma, kendi favorilerinden birini ac (09.12 hakem: hep "hangi sarki?" diyordu)
            arg = random.choice(["ZINK NEYMAR heem music", "Lvbel C5 Tak Tak", "Wegh Güldüğün Gün"])
            e, j["eylem"], j["konus"] = "sarki_ac", "sarki_ac", True
            ad_ = arg.replace(" heem music", "").title() if arg.isupper() or "ZINK" in arg else arg
            j["metin"] = f"{ad_} açıyorum, sevmezseniz söylersiniz."
            self._son_sarki = arg
        if e == "sarki_ac" and (not arg or re.search(r"rastgele|bir şarkı|herhangi", arg, re.I)):
            self.last_eylemler = []   # onceki turun eylemi tekrar calismasin
            return ""   # ne acacagi belli degil: kafasina gore sarki acma, susup bekle
        if e == "sesten_cik" and re.search(r"siktir|defol|başka odaya|s\*ktir", son_govde, re.I):
            e = "yok"   # kufurlu "siktir git" sesten cikma komutu degil (09.12: "Bot siktir git baska odaya" -> cikti)
            if re.search(r"gidiyorum|çıkıyorum|görüşürüz", j.get("metin") or "", re.I):
                j["metin"] = ""
        self.last_eylemler = [esle[e]] if e in esle else []
        text = clean_reply(j.get("metin", "")) if j.get("konus") else ""
        if len(text.split()) > 14:   # az konussun: uzun cevapta yalniz ilk cumle
            ilk = re.split(r"(?<=[.!?])\s+", text)[0]
            if len(ilk.split()) >= 3:
                text = ilk
        if re.search(r"sakin ol|sakin kal|sakinleş|küfretme|küfür etme|ağzını topla|kavga etmeyelim|sohbeti bozma|saygı", text, re.I):
            text = ""   # nasihat istemiyorlar (09.12 canli)
        if getattr(self, "_karisma", False) and KUFUR.search(text):
            text = ""   # kendiliginden araya girerken kufur yok
        satirlar_ = getattr(self, "_satirlar", [])
        if (KUFUR.search(text) or re.search(r"amına|sikeyim|ananı", text, re.I)) and not self.kufur_bota(satirlar_):
            text = ""   # bota kufredilmediyse kufur yok (09.12: Mustafa'nin sorusuna Efe'ye kufur etti)
        if re.search(r"söylediğim (laf|bir laf)|lafıydı|kastettim|demek istediğim|o laf .* demek", text, re.I):
            text = ""   # kendi eski lafini aciklama
        if e == "yok" and re.search(r"^(tamam|peki)\b[^.?!]*\b(söylüyorum|söylerim|bekliyorum|kalıyorum|"
                                    r"karışmayayım|dinleyeyim|sustum|anladım|dinliyorum|takılıyorum işte|sorun yok)\b", text, re.I):
            text = ""   # hicbir sey katmayan dolgu cevap ("Tamam Mustafa, Efe'ye söylüyorum")
        if e == "kanal_degistir" and hedef and text and (
                sade(hedef) not in sade(text)
                or any(sade(k) in sade(text) for k in adlar if k != hedef and sade(k) not in sade(hedef))):
            sesli = [c for c in hedef.lower() if c in "aıoueiöü"]
            kalin = (sesli[-1] if sesli else "e") in "aıou"
            ek = ("y" if hedef[-1].lower() in "aıoueiöü" else "") + ("a" if kalin else "e")
            text = f"Tamamdır, {hedef}'{ek} geçiyom."   # soz ile eylem ayni kanali soylesin
        if e == "sarki_durdur" and re.search(r"\bkes\b|\bsus\b|sesini kes", son_satir, re.I):
            text = ""   # "kes/sus" ile durdurulduysa sessizce durdur
        if re.search(r"\bsus\b|sesini kes|kapa çeneni", son_satir, re.I) and e == "yok":
            text = ""   # "sus" denince onaylamadan sus
        sorgu = (j.get("ara") or "").strip()
        if not sorgu and re.search(r"bak[ıi]yorum|bakay[ıi]m|ar[ıi]yorum|arayay[ıi]m", text, re.I):
            sorgu = getattr(self, "_son_satir", "").split(":", 1)[-1].strip()   # "bakiyorum" deyip aramayi unuttuysa
        zorla_ara = False
        # uydurma bilgi bekcisi (09.12 canli: "FC 27'de Jota'nin Gamechanger ozelligiyle trivela", "1,2 milyon coin")
        detay = re.compile(r"\d|coin|overall|milyon|gamechanger|game changer|playstyle|özelliğ|istatistik|"
                           r"\b[LR][12]\b|tuşu|tuşa|kombinasyon|kartı|reyting|rating|maaş|bonservis|transfer ücret", re.I)
        # oyun/sanatci adlarindaki rakamlar bilgi degil (CS2, FC 27, Lvbel C5, Blok3, GTA 6, Metin2)
        adsiz = re.sub(r"\b(?:CS\s?2|CS:?GO|FC\s?\d+|FIFA\s?\d+|PES\s?\d+|GTA\s?\d|C\s?5|Blok\s?3|Metin\s?2)\w*", "", text, flags=re.I)
        if not sorgu and text and e == "yok" and not self.last_arama and detay.search(adsiz):
            soru = son_satir.split(":", 1)[-1].strip()
            if getattr(self, "_karisma", False):
                text = ""   # araya girerken kafadan bilgi verme
            elif re.search(r"\?|\bnasıl\b|\bkaç\b|\bhangi\b|\bne\b|\bmi\b|\bmı\b|\bmu\b|\bmü\b|söyle|tarif", soru, re.I):
                sorgu, zorla_ara = soru, True   # gercek bilgi sorusu: aramadan cevaplama
            else:
                text = ""   # kimse sormadan rakam/oyun detayi sallama
        if sorgu:
            bulunan = await self._ara_cevapla(sistem, kullanici, sorgu)
            text = bulunan or ("Bilmiyorum, bulamadım." if zorla_ara else text)
        for discord_adi, gercek in HITAP.items():   # "!luntrex" degil "Semih" desin
            text = re.sub(r"(?<!\w)" + re.escape(discord_adi) + r"(?!\w)", gercek, text)
        if text:
            self.recent.append(text)
        return text
