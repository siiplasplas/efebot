# efebot — arkadaşının sesiyle ve kişiliğiyle konuşan Discord ses botu

Discord ses kanalını dinler, konuşulanı yazıya çevirir, belirlediğin kişiliğe göre cevap üretir ve klonlanmış sesle kanalda konuşur.

```
VC sesi ──► Groq Whisper (STT) ──► Claude (persona) ──► ElevenLabs (ses klonu) ──► VC'de çalar
```

> ⚠️ Sesini klonladığın kişinin **açık rızası** olmalı. Bu proje arkadaş grubunda, herkesin bilgisi dahilinde eğlence için yazıldı.

> 🇬🇧 English: [README.md](README.md)

---

## Nasıl görünüyor

Panel botla **aynı süreçte** koşuyor — ayrı bir servisi yoklamak yerine botun
kendi nesnelerine bakıyor.

[![Kokpit](docs/screenshots/tr/01-cockpit.png)](docs/screenshots/tr/01-cockpit.png)

**Kokpit.** Konuştur, sözünü kes, kanala klip çal, gerçek kayıttan kesit al,
Go Live sahnesini yönet.

|  |  |
|:--|:--|
| [<img src="docs/screenshots/tr/03-training.png" alt="Eğitim odası">](docs/screenshots/tr/03-training.png) | [<img src="docs/screenshots/tr/05-settings.png" alt="Ayarlar">](docs/screenshots/tr/05-settings.png) |
| **Eğitim odası** — bot bir sahneye cevap veriyor, sen puanlıyorsun. En değerli girdi, o kişinin *gerçekte* ne diyeceğini yazman; o düzeltme doğrudan örnek havuzuna giriyor. | **Ayarlar** — her düğme canlı, kaydet düğmesi ve yeniden başlatma yok. Açıklamalarda her seçimin **ölçülmüş** bedeli yazıyor, tahmini değil. |
| [<img src="docs/screenshots/tr/06-recordings.png" alt="Kayıtlar">](docs/screenshots/tr/06-recordings.png) | [<img src="docs/screenshots/tr/07-cost.png" alt="Maliyet">](docs/screenshots/tr/07-cost.png) |
| **Kayıtlar** — her oturum, cümle cümle. Whisper yanlış duyduğunda düzeltiyorsun ve yazdığın kelimeler Whisper ipucuna girip aynı hatayı bir daha yapmasını engelliyor. | **Maliyet** — günlük harcama, önbellek isabeti ve faturanın **susma kararına** giden payı. Asıl bakılacak sayı sonuncusu. |

Arayüz ve botun kendi metinleri **Türkçe ya da İngilizce** konuşuyor —
üstteki `TR`/`EN` düğmesi veya `LANG` ayarı.

Panele Discord token'ı ve API anahtarı olmadan bakmak için:

```bash
python demo_panel.py --lang tr
```

Görüntüler `screenshots.py` ile üretiliyor, elle çekilmiyor.

---

## Neden py-cord + PR #3159?

Discord, Mart 2026'dan beri tüm ses kanallarında **DAVE uçtan uca şifreleme** kullanıyor. `discord.py` + `discord-ext-voice-recv` ses gönderebiliyor ama gelen sesi çözemiyor (her paket "corrupted stream"). Alım tarafını düzelten tek çalışan Python yolu py-cord'un [#3159](https://github.com/Pycord-Development/pycord/pull/3159) dalı + `davey`.

> Sadece bu alım sorunu için geldiysen, en küçük çalışan örnek ayrı bir
> depoda: [discord-dave-voice-receive](https://github.com/siiplasplas/discord-dave-voice-receive)

## Kurulum

```bash
python -m venv .venv2
.venv2\Scripts\pip install -r requirements.txt
```

- **ffmpeg** PATH'te olmalı (`winget install Gyan.FFmpeg`).
- `.env.example` → `.env` kopyala, doldur:
  - `DISCORD_TOKEN` — Developer Portal'dan bot token (Message Content Intent açık)
  - `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` (`claude-opus-5` önerilir)
  - `ELEVENLABS_API_KEY`, `ELEVEN_VOICE_ID` (Instant Voice Clone sonrası)
  - `GROQ_API_KEY` (ücretsiz Whisper large-v3-turbo)
  - `OWNER_IDS` — komut kullanabilecek Discord kullanıcı ID'leri
  - `NAME_MAP` — Discord görünen adı → persona'daki isim (`someuser=Alex,another=Sam`)
  - `CLAUDE_EFFORT` — **mutlaka yaz.** Boş bırakırsan sistemdeki `CLAUDE_EFFORT` ortam
    değişkeni sızar ve bot beklediğinden yavaş/pahalı çalışır.

## Kişilik

1. Craig botuyla VC'yi **multitrack** kaydet (kişi başı ayrı dosya).
2. `python transcribe.py kayitlar` → zaman damgalı, kişi etiketli transkript (lokal VAD + Groq).
3. `python make_clip.py kayitlar/<kisi>.flac` → ElevenLabs Instant Clone için 2 dakikalık temiz örnek.
4. `python build_examples.py` → transkriptteki gerçek replikleri `persona/example_pool.json`'a
   çıkarır (Claude ile kalite süzgecinden geçirir). **Tekrarı kıran asıl şey budur.**
5. `persona/example_persona.md`'yi kopyalayıp `persona/efecan.md` olarak doldur.
6. `persona/ornekler.md`'ye elle düzeltme örnekleri ekle — ton için, kopyalanacak cümle olarak değil.

## Neden hep aynı şeyleri demiyor

Sabit birkaç örnek verilirse model onları birebir kopyalar. Bunun yerine:

- `build_examples.py` transkriptten yüzlerce gerçek replik çıkarır, bot her cevapta
  havuzdan **farklı** örnekler görür (`ORNEK_SAYISI`).
- Her oturum son cevaplarını hatırlar ve prompt'a "bunları az önce dedin" diye ekler
  (`TEKRAR_HAFIZASI`) — aynı soruyu üst üste sorarsan sinirlenir, aynı lafı tekrarlamaz.
- Prompt'ta örneklerin kopyalanacak cümle değil tarz göstergesi olduğu açıkça yazar.

Prompt mantığı `brain.py`'de; `bot.py` (ses) ve `test_chat.py` (yazılı) aynı beyni kullanır,
yani terminalde test ettiğin davranışın aynısını seste duyarsın.

## Çalıştırma

```bash
.venv2\Scripts\python bot.py
```

- Sahip ses kanalına girince bot otomatik gelir, çıkınca çıkar (`AUTO_JOIN=1`).
- Her cümlede model "bana mı söylendi?" diye karar verir, değilse susar (`ALWAYS_REPLY=1`). Sadece adı geçince cevap için `0`.
- Ortam 45-90 sn sessiz kalınca kendiliğinden lafa girer (`IDLE_MIN_SEC=0` kapatır).
- Komutlar (sadece sahipler): `!gel` `!git` `!sus` `!konus` `!de <metin>` `!sor <metin>` `!yetki @kişi` `!kayit`
  Hepsinin İngilizce takma adı da var: `!join` `!leave` `!mute` `!unmute` `!say` `!ask` `!grant` `!rec`

## Gecikme

Ölçüm (2026-08, ev bağlantısı 15 Mbit/sn upload):

| Adım | Süre | Ayar |
|---|---|---|
| cümle bitti sayılması | 0.90 sn | `SILENCE_SEC` |
| cümle birleştirme beklemesi | 0.50 sn | `DECIDER_WAIT` |
| Groq Whisper (5 sn ses) | 0.45 sn | |
| Claude Opus 5, effort=low, cache sıcak | 2.60 sn | `CLAUDE_EFFORT`, `CLAUDE_THINKING` |
| ElevenLabs ilk ses (`multilingual_v2`) | 0.68 sn | `ELEVEN_MODEL` |
| ElevenLabs ilk ses (`flash_v2_5`) | 0.15 sn | |
| **toplam** | **~5.1 sn** | |

Hızlandırmak istersen, ölçülmüş bedelleriyle:

- `ELEVEN_MODEL=eleven_flash_v2_5` → -0.5 sn, ses klonu biraz sığlaşır. En ucuz kazanç.
- `SILENCE_SEC=0.6` + `DECIDER_WAIT=0.25` → -0.55 sn, insanların sözünü kesme riski artar.
- `CLAUDE_THINKING=0` → -0.4 sn, ama susma kararı köreliyor (susması gereken 3 durumdan
  3'ü yerine 2'si). Bu takas genelde değmez.
- `claude-sonnet-5` → opus ile aynı hızda çıktı, geçmeye değmez.

Bu mimarinin tabanı ~3.5 sn. Altına inmek streaming STT + streaming LLM + streaming TTS'li
baştan farklı bir tasarım ister.

**Ağ ölçerken dikkat:** Groq/Claude gecikmesi geçici olarak 10 kat artabiliyor. Tek seferlik
yavaşlığa bakıp mimari değiştirme; `speed.cloudflare.com` ile önce kendi hattını doğrula.

## Maliyet (2 haftalık arkadaş grubu kullanımı, yaklaşık)

| Kalem | Tutar |
|---|---|
| ElevenLabs Starter (30k kredi ≈ 300 cevap) | $5-6 |
| Claude Opus 5, prompt caching + effort=low | ~$0.005 / cevap |
| Groq Whisper | ücretsiz kota |

## Kayıt — iki ayrı şey

Bot seste dinlerken iki kayıt birden tutar:

1. **Cümle klipleri** (`recorder.py`) — her cümlenin sesi ayrı opus dosyası + `sentences.jsonl`
   satırı (kim, ne dedi, kaç saniye). Whisper'ı denetlemek ve örnek havuzunu büyütmek için.
2. **Stüdyo kaydı** (`studio.py`) — kanaldaki **her paket**, kişi başı ayrı, kesintisiz ve
   zaman hizalı. Şarkı/sample kaynağı budur. Cümle kliplerinin aksine: sessizlik, gülme,
   nefes, üst üste konuşma ve **şarkı** da içeride (Whisper boş dönse bile ses saklanır).

```
oturumlar/2026-08-26_2130/
    sentences.jsonl        her cümle: kim, metin, sn, ofs  <- ofs = stüdyodaki saniye
    ses/0001_Efecan.opus
    studyo/1-Efecan.flac   2-Halit.flac   karisim.ogg   parcalar.json
```

`sentences.jsonl`'daki `ofs` + `sn` ile o repliğin kayıpsız hali stem'den kesilir:

```python
import studio
studio.kes("2026-08-26_2130", "1-Efecan.flac", 12.4, 3.0)   # -> studyo/kesitler/*.wav
```

Discord'dan: `!kayit` durumu söyler (süre, kaç parça, kaç MB), `!kayit dur` stüdyoyu kapatır.
Panelde **Kayıt** grubundan açılıp kapanır, biçim seçilir. Biçim ve açık/kapalı bir sonraki
sese girişte geçerli olur. Disk `STUDYO_MIN_MB`'nin altına inerse kayıt kendini durdurur;
`STUDYO_KLASOR` verilirse kayıtlar başka bir diske yazılır.

Hizalama nasıl: kişinin ilk paketi duvar saatiyle yerleştirilir, sonrası RTP zaman
damgasıyla (48 kHz örnek saati) — jitter parçayı kaydırmaz, konuşmayan için sessizlik
yazılır. Yani parçaları DAW'a üst üste atınca herkes doğru saniyede konuşuyor olur.

## Dosyalar

- `bot.py` — bot (py-cord). `bot.py` eski discord.py sürümü, DAVE yüzünden dinleyemez; referans.
- `brain.py` — persona + dönen örnekler + tekrar önleme + Claude çağrısı (bot ve test ortak).
- `build_examples.py` — transkript → `persona/example_pool.json` örnek havuzu.
- `stt.py` — Groq / lokal faster-whisper, halüsinasyon filtresi.
- `recorder.py` — oturum kaydı: cümle klipleri + `sentences.jsonl` + havuz adayları.
- `studio.py` — kesintisiz, kişi başı, zaman hizalı çok kanallı kayıt (şarkı için).
- `transcribe.py`, `make_clip.py` — kayıt işleme.
- `persona/` — kişilik dosyaları (gerçek olanlar git'e girmez).
