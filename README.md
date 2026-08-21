# efebot — arkadaşının sesiyle ve kişiliğiyle konuşan Discord ses botu

Discord ses kanalını dinler, konuşulanı yazıya çevirir, belirlediğin kişiliğe göre cevap üretir ve klonlanmış sesle kanalda konuşur.

```
VC sesi ──► Groq Whisper (STT) ──► Claude (persona) ──► ElevenLabs (ses klonu) ──► VC'de çalar
```

> ⚠️ Sesini klonladığın kişinin **açık rızası** olmalı. Bu proje arkadaş grubunda, herkesin bilgisi dahilinde eğlence için yazıldı.

## Neden py-cord + PR #3159?

Discord, Mart 2026'dan beri tüm ses kanallarında **DAVE uçtan uca şifreleme** kullanıyor. `discord.py` + `discord-ext-voice-recv` ses gönderebiliyor ama gelen sesi çözemiyor (her paket "corrupted stream"). Alım tarafını düzelten tek çalışan Python yolu py-cord'un [#3159](https://github.com/Pycord-Development/pycord/pull/3159) dalı + `davey`.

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
  - `NAME_MAP` — Discord görünen adı → persona'daki isim (`MentaList=Halit,efe=Kafa`)

## Kişilik

1. Craig botuyla VC'yi **multitrack** kaydet (kişi başı ayrı dosya).
2. `python transcribe.py kayitlar` → zaman damgalı, kişi etiketli transkript (lokal VAD + Groq).
3. `python make_clip.py kayitlar/<kisi>.flac` → ElevenLabs Instant Clone için 2 dakikalık temiz örnek.
4. `persona/ornek_persona.md`'yi kopyalayıp `persona/efecan.md` olarak doldur (transkriptten birebir örneklerle).
5. `persona/ornekler.md`'ye zamanla "Kim: ... / İsim: ..." düzeltme örnekleri ekle — en etkili "eğitim" bu.

## Çalıştırma

```bash
.venv2\Scripts\python bot2.py
```

- Sahip ses kanalına girince bot otomatik gelir, çıkınca çıkar (`AUTO_JOIN=1`).
- Her cümlede model "bana mı söylendi?" diye karar verir, değilse susar (`ALWAYS_REPLY=1`). Sadece adı geçince cevap için `0`.
- Ortam 45-90 sn sessiz kalınca kendiliğinden lafa girer (`IDLE_MIN_SEC=0` kapatır).
- Komutlar (sadece sahipler): `!gel` `!git` `!sus` `!konus` `!de <metin>` `!sor <metin>` `!yetki @kişi`

## Maliyet (2 haftalık arkadaş grubu kullanımı, yaklaşık)

| Kalem | Tutar |
|---|---|
| ElevenLabs Starter (30k kredi ≈ 300 cevap) | $5-6 |
| Claude Opus 5, prompt caching + effort=low | ~$0.004 / cevap |
| Groq Whisper | ücretsiz kota |

## Dosyalar

- `bot2.py` — bot (py-cord). `bot.py` eski discord.py sürümü, DAVE yüzünden dinleyemez; referans.
- `stt.py` — Groq / lokal faster-whisper, halüsinasyon filtresi.
- `transcribe.py`, `make_clip.py` — kayıt işleme.
- `persona/` — kişilik dosyaları (gerçek olanlar git'e girmez).
