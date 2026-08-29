# Efebot — logo brief'i

Claude'a olduğu gibi yapıştır.

---

## İş

`localhost`'ta çalışan bir kontrol panelinin sol üst köşesindeki **marka işareti**. Şu an
orada dört dikey çubuktan oluşan bir ses seviyesi göstergesi var — jenerik, değiştirmek
istiyorum. Yerine geçecek şeyi tasarla.

## Ürün ne — işaret bunu anlatmalı

Discord ses kanalına giren bir bot. Arkadaş grubunun konuşmasını dinliyor, gruptan
birinin (**Efecan**'ın) kişiliğini ve **klonlanmış sesini** kullanarak cevap veriyor.

En ayırt edici tarafı şu: **bot, gerçek Efecan'ın kendisi olduğunu iddia ediyor.** Gerçek
Efecan da o kanalda. İkisi karşılaşınca bot pes etmiyor, "sen benim sesimi çalmışsın"
diye kavga ediyor. Yani bu bir "ses asistanı" değil — bir **ikiz**, bir taklitçi,
bir doppelgänger.

Mevcut işaret bunu hiç anlatmıyor; herhangi bir müzik uygulamasının logosu olabilir.
Aradığım şey: küçücük bir alanda "burada birinin kopyası var" hissini verebilen bir işaret.

Kavram alanı serbest — ses dalgası, maske, çift/gölge, üst üste binen iki form, konuşma
balonu, yayın ışığı, hepsi masada. Ama **tek başına dalga formu yeterli değil**, o zaten
şimdiki hâli.

## Sert kısıtlar

- **Inline SVG.** Ayrı dosya, harici kaynak, ikon kütüphanesi yok.
- **Renkler CSS değişkeninden gelmeli** — `fill="var(--air)"` gibi. Sabit hex yazma,
  çünkü panel açık ve koyu temada çalışıyor ve değişkenler tema ile değişiyor.
- **Boyut: 22×22 px** (en fazla 26). Yanında `EFEBOT` yazısı var, onu ezmemeli.
- **16 px'te de okunabilmeli** — favicon olarak da kullanacağım. Küçüldüğünde dağılan
  ince çizgi, gradyan, gölge kullanma.
- **Tek renk düşmesi** de çalışmalı: bütün parçalar `--ink` olduğunda hâlâ tanınabilsin.
- Animasyon **isteğe bağlı** ve varsa çok ölçülü olmalı; `prefers-reduced-motion`
  altında durmalı. Panel sürekli açık duruyor, kıpırdayan logo sinir bozar.

## Palet — panelin kendi değişkenleri

Koyu tema (varsayılan):
```
--air   #ff7a1a   turuncu, ana vurgu
--ok    #8db829   zeytin yeşili, "iyi" durumu
--money #d9a514   hardal, para göstergeleri
--bad   #e05545   kırmızı, uyarı
--ink   #e8e6d6   metin
--mut   #9a9c86   soluk metin
--faint #6d7059   en soluk
--bg    #15170e   zemin (koyu zeytin)
--panel #1d2013   kart zemini
```
Açık temada bunlar koyulaşıyor (`--air` → `#e05e00`, `--ink` → `#23261a`, `--bg` → `#f1f0e6`).
En fazla **iki** değişken kullan — üç ve üstü bu boyutta çamur olur.

Tipografi (yanındaki yazı): `Sofia Sans Condensed` 800, `letter-spacing:.06em`.
İşaret bu daralmış, sert grotesk ile aynı havada durmalı — yuvarlak ve yumuşak bir
form oraya yapışmaz.

## Yapma

- Mikrofon simgesi, kulaklık, ses hoparlörü — klişe
- Sadece dalga formu / eşitleyici çubukları (şimdiki hâli, sorun bu)
- Robot kafası, devre kartı deseni, beyin
- Mor-mavi gradyan, cam efekti, uzun gölge
- Yuvarlak köşeli kare içine sıkıştırılmış harf ("E" rozeti)
- Fazla detay — 22 pikselde en çok 4-6 şekil taşır

## Teslim

1. **Üç ayrı yön** üret, her biri farklı bir fikirden gitsin (aynı fikrin üç varyasyonu
   değil). Her birinin altına bir cümle: bu ne anlatıyor.
2. Her yönü **tek bir HTML sayfasında** yan yana göster: 22 px, 32 px ve 64 px
   boyutlarında, hem koyu hem açık zeminde, bir de tek renk (`--ink`) hâlinde.
3. Yanında `EFEBOT` yazısıyla birlikte, gerçek kullanımdaki gibi bir üst bar önizlemesi.
4. Kazananın SVG kodunu ayrıca temiz şekilde ver — panele yapıştırabileyim.

Açıklamayı kısa tut. Şekiller konuşsun.
