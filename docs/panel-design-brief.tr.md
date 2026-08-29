# Efebot Kontrol Merkezi — UI tasarım brief'i

Bunu Claude'a olduğu gibi yapıştır. Sonunda ne istediğim yazıyor.

---

## 1. Ne tasarlıyorsun

`localhost:8765`'te çalışan, tek sayfalık bir kontrol paneli. Arkasında bir Discord ses
botu var: arkadaş grubunun ses kanalına giriyor, konuşulanı dinliyor, gruptan birinin
(Efecan'ın) kişiliğini taklit ederek cevap veriyor ve klonlanmış sesiyle konuşuyor.

Panel botla **aynı süreçte** koşuyor. Görevi üç şey:

1. **Sürmek** — botu konuşturmak, ses çalmak, kanala sokup çıkarmak
2. **İzlemek** — ne duydu, ne dedi, kaç saniyede, kaç kuruşa
3. **Eğitmek** — cevaplarını değerlendirip düzelterek eğitim verisi biriktirmek

Bu bir SaaS gösterge paneli değil. Tek kullanıcısı var, kimseye satılmıyor, kayıt ekranı
yok, pazarlama yok. Bir alet — kişisel, yoğun kullanılan, hızlı olması gereken bir alet.

## 2. Kullanıcı ve kullanım anı — tasarımı asıl bu belirler

Kullanıcı 20'li yaşlarında, Türk, arkadaşlarıyla Discord'da oyun oynuyor ve muhabbet
ediyor. Paneli **tam da o muhabbetin ortasında**, ikinci ekranda açık tutuyor. Yani:

- **Bir eli klavyede, gözü oyunda.** Panele bakışı yarım saniye sürüyor.
- **Ses tahtasından klip çalmak refleks olmalı.** Konuşma bir saniyede geçiyor; "şimdi
  'YAAA!' çalsam komik olur" ile tıklama arasında düşünme payı yok.
- **Durumu bilmek istiyor ama bakmak istemiyor.** Bot kanalda mı, konuşuyor mu, para
  yakıyor mu — göz ucuyla anlaşılmalı.
- **Eğitim ekranı ise tam tersi:** oturup odaklanacağı, arka arkaya 50-100 karar
  vereceği bir mod. Orada hız klavyeden gelir, ekranda tek bir şey olmalı.

Bu ikilik tasarımın belkemiği: **kokpit refleks, eğitim odası odak.** Aynı görsel dille
ama farklı yoğunlukla çözülmeli.

## 3. Ekranlar — altı ayrı tasarım problemi

Bunlar "aynı dashboard'un altı sekmesi" değil, altı farklı iş. Her birinin kendi
düzen mantığı olmalı.

### Kokpit — eylem yüzeyi
En çok kullanılan ekran. İçinde:
- **Konuştur:** metin kutusu + "Söylet". Bir de "kendi lafıymış gibi" anahtarı (açıkken
  bot söylediğini hatırlıyor, kapalıyken saf kukla). Bu ayrımın görsel olarak anlaşılması
  lazım, çünkü sonucu farklı.
- **Önce ben duyayım:** sesi üretip Discord'a göndermeden panelde dinletir.
- **Sözünü kes:** bot konuşurken anında durdurur. Acil düğme hissi vermeli.
- **Ses tahtası:** kayıtlı klipler. Her klipte "kanalda çal" ve "ben dinleyeyim" ayrı.
  **En kritik bileşen bu** — hedefler büyük, tek tıkla çalmalı, çalarken belli olmalı.
- **Efecan soundpad:** gerçek kayıttan otomatik çıkarılmış laf adayları. Her birinin
  önizlemesi var; dinle, beğendiğini seç, toplu kes.
- **Gerçek Efecan arşivi:** 82 dakikalık kayıttan başlangıç/uzunluk vererek klip kesme.
- **Bağlantıdan ses:** YouTube linki + isteğe bağlı kesit.
- **Ses kanalı:** sunucudaki kanallar, kimin içinde olduğu, tek tıkla gir/çık.

### Canlı — göz ucu ekranı
Akan konuşma dökümü (kim ne dedi, bot ne cevap verdi, nerede sustu) + tur başına
gecikme kırılımı + birkaç sayaç. SSE ile anlık akıyor, yenileme yok.
**Zorluk:** akış hızlı akıyor; okunabilir kalmalı ama dikkat çalmamalı.

### Eğitim odası — odak modu
Ekranda tek bir sahne: 3 satırlık konuşma bağlamı, altında botun verdiği **tek** cevap.
Kullanıcı ya **iyi** der, ya **kötü** deyip etiket seçer (9 etiket: "robot gibi",
"fazla kibar", "tekrar etti", "alakasız", "konuyu anlamamış", "fazla uzun",
"küfür dozu yanlış", "susmalıydı", "konuşmalıydı"), ya da **"Efecan bunu nasıl derdi"**
kutusuna doğrusunu yazar — en değerli girdi bu, görsel olarak da öyle durmalı.
Klavye: `1` iyi, `2` kötü, `D` düzeltme kutusu, `Boşluk` kaydet+sıradaki, `S` atla.
**Zorluk:** arka arkaya 100 karar verilecek. Her fazladan tık, her göz gezdirme çarpılıyor.

### Arşiv — yoğun veri
Solda turlar tablosu (saat, kim, cevap, ms, $, oy), sağda seçilen turun detayı:
ölçümler, seçilen örnekler ve skorları, ve Claude'a giden **tam prompt metni** (uzun,
kaydırmalı). Ara, filtrele, oy ver.

### Ayarlar — form
22 ayar, dört grup (zamanlama / beyin / ses / davranış). Kaydırıcı, sayı kutusu,
açma-kapama, açılır liste, metin. Her ayarın bir açıklaması var (bazıları uzun).
Varsayılandan sapanlar işaretli ve tek tıkla geri alınabiliyor. Yanında değişiklik
geçmişi. **Değişiklikler anında geçiyor, kaydet düğmesi yok** — bunun hissettirilmesi lazım.

### Maliyet — grafikler
Günlük harcama sütun grafiği + birkaç oran (cache isabeti, susmaya giden para payı).

## 4. Gerçek veri — uydurma içerik kullanma

Tasarımı bu içerikle kur, lorem ipsum ya da "Sample Item 1" yazma.

**Kişiler:** Halit, Mustafa, Kafa, !luntrex, Öteki Efecan
**Bot:** Efecan

**Gerçek akış örneği:**
```
Halit          Efecan lan sen yine mi kaybettin?
!luntrex       Adam resmen atıyor ya.
EFECAN         Kol bozuk lan, ananı sikiyim, atmıyorum ki ben.
               4.22 sn · stt 310 · beyin 3580 · tts 330 · tok 1760+7806c/44 · $0.00731
EFECAN         [sustu]
               3.69 sn · stt 280 · beyin 3410 · tts 0 · tok 1760+7806c/7 · $0.00519
```

**Gerçek soundpad klipleri** (kayıttan çıkarıldı, tekrar sayılarıyla):
`Ananı sikiyim ×7` · `Mustafa ×4` · `Aynen ×3` · `YAAA!` · `Lan!` · `Bir sus!` ·
`Gel lan buraya` · `SOLDERBOY` · `Bu kim?` · `Orospi çocuğu` · `Bizim evde kalamayız`

Evet, küfürlü. Ortam bu, sterilize etme.

**Gerçek rakamlar:**
- Ortanca gecikme 4.22 sn (beyin 3.58 · TTS 0.33 · STT 0.30 · sabit bekleme 1.58)
- Susma oranı %66 hedef · susmaya giden para faturanın %71'i
- Tur başına ~$0.005 · oturum başına $2-3
- Havuz 293 replik · 854 Efecan ses segmenti · 82 dakika kayıt

**Gerçek ayar örneği:**
> **Sessizlik eşiği** — 0.90 sn
> Cümlenin bittiğine karar vermek için beklenen sessizlik. Düşürmek hızlandırır ama
> insanların sözünü kesmeye başlar.

## 5. Teknik kısıtlar — bunlar pazarlık konusu değil

- **Tek HTML dosyası.** Tüm CSS ve JS gömülü.
- **Sıfır dış bağımlılık.** CDN yok, framework yok, ikon fontu yok, grafik kütüphanesi
  yok. Sebep: kullanıcının interneti düşebiliyor ve panel tam o anda lazım oluyor.
  Google Fonts tek istisna, o da yedek yazı tipi zinciriyle.
- **İkonlar** ya inline SVG ya da emoji. Üçüncü yol yok.
- **Grafikler** Canvas ile elle çizilecek.
- **Açık ve koyu tema.** Üç durum var: `data-theme="dark"`, `data-theme="light"` ve
  hiçbiri (o zaman `prefers-color-scheme` karar verir). Renkleri CSS değişkeni olarak
  `:root`'ta tanımla; sadece medya sorgusu içinde tanımlanan renk = okunamayan sayfa.
- **Türkçe.** Kelimeler İngilizceden uzun ("Kendiliğinden konuşma — en erken"). Düzen
  taşmayı kaldırmalı, etiketler kırpılmamalı.
- **SSE ile canlı akış.** Yeni satırlar üstten giriyor; sayfa zıplamamalı.
- **Mobil uyumlu** ama öncelik masaüstü (ikinci ekran, 1280-1920px).
- **Erişilebilirlik:** klavyeyle çalışılabilir, odak halkaları görünür,
  `prefers-reduced-motion` saygılı.

## 6. Şu an ne var, neyi değiştirebilirsin

Mevcut panel çalışıyor ama görsel dili zayıf: teal aksan (`#0E7C86` açık / `#4FC4CE`
koyu), soğuk gri zemin, Archivo + JetBrains Mono.

**Yazı tipi, palet ve düzen üzerinde tamamen serbestsin.** Tek şart: seçimlerin bu
işe özel olsun — bir ses botu kokpiti gibi dursun, herhangi bir analitik panosu gibi
değil. Ses, gecikme, kanal, canlı yayın — bu dünyanın kendi görsel dili var, oradan besle.

## 7. Yapma — bunlar slop işareti

- Sıcak krem zemin + serif başlık + terracotta aksan
- Neredeyse siyah zemin + tek bir asit yeşili/vermilyon vurgu
- Mor-maviye giden degrade kahraman bölümü
- Inter ya da Space Grotesk'i "güvenli seçim" diye kullanmak
- Her yere `border-radius: 12px` ve her karta sol tarafta renkli şerit
- Bölüm başlıklarına emoji, `01 / 02 / 03` numaralandırma (sıra bilgi taşımıyorsa)
- Her şeyi ortalamak
- Kocaman boş bir kahraman alanı — bu bir alet, açılış sayfası değil
- Gerçek veri varken lorem ipsum
- Aynı bileşeni altı sekmede tekrar kullanıp "tutarlı" demek — ekranların işleri farklı

## 8. Ne teslim etmeni istiyorum

1. **Kısa bir tasarım planı** (kod yazmadan önce): 4-6 renk adı+hex, iki yazı tipi ve
   hangi rolde, düzen fikri bir-iki cümle. Neden bu seçimler bu işe uygun.
2. **Tek dosyalık çalışan HTML** — altı sekmenin hepsi, gerçek içerikle doldurulmuş,
   sahte veriyle çalışan JS (API henüz bağlı değilmiş gibi; ben bağlarım).
3. Kokpit'te ses tahtası ve Eğitim odasında klavye akışı **gerçekten çalışsın** —
   bu ikisi tasarımın sınandığı yerler.

Nedenini açıkla ama uzun yazma. Kod konuşsun.
