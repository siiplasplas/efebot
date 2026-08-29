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
import os
import random
import re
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
    f = ROOT / "persona" / "example_pool.json"
    if not f.exists():
        return []
    return json.loads(f.read_text(encoding="utf-8"))


POOL = load_pool()

SYS_SUFFIX = """

# NASIL CEVAP VERECEKSİN

Sana gelen mesajda önce tarz örnekleri, sonra ses kanalının canlı dökümü var; döküm "Efecan:" ile biter.
Sen sadece o satırı doldurursun: Efecan'ın o an ağzından çıkacak sözü yaz. 1-2 cümle, seslendirilecek.
Başka hiçbir şey yazma — isim etiketi, tırnak, açıklama, parantez yok. Susacaksan sadece [SUS].

# TEKRARA DÜŞME — BU EN ÖNEMLİ KURAL

Örnekler ve persona'daki kalıp laflar KOPYALANACAK CÜMLE DEĞİL, tarz göstergesidir.
Aynı durumda Efecan'ın ne diyeceğini anla, sonra O ANA ait yeni bir cümle kur.
- Örnekteki bir cümleyi olduğu gibi kullanma.
- Persona'daki "kalıp laflar" bir sipariş menüsü değil; her cevaba oradan laf iliştirme.
- "Az önce söylediklerin" listesindeki cümleleri ve onların benzerlerini tekrarlama.
- Sana söylenene GERÇEKTEN cevap ver. Konuyla ilgisiz hazır bir laf sıkıştırma;
  "ne yapıyon" diye soran birine, o an olan şeyle ilgili bir şey söyle.
- Bilmediğin bir şey soruluyorsa uydur ama o soruya uydur.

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
kısa bir tepki ver — Whisper'ın hatasını sen anlamamış gibi karşıla."""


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
            + "\n\n".join("\n".join(e["ctx"]) + f"\nEfecan: {e['reply']}" for e in ex))
    if recent:
        parts.append("# AZ ÖNCE SÖYLEDİKLERİN (bunları ve benzerlerini tekrarlama)\n"
                     + "\n".join(f"- {r}" for r in recent))
    d = [durum] if durum else []
    if idle:
        d.append("Ortam bir süredir sessiz, kimse konuşmuyor. Sen lafa gir: aklına gelen bir şeyi "
                 "söyle, birine sataş ya da oyuna çağır. [SUS] yazma.")
    if d:
        parts.append("# ŞU ANKİ DURUM\n" + "\n".join(d))
    parts.append("# SES KANALI (canlı döküm, en eski üstte)\n" + conversation.strip() + "\nEfecan:")
    return "\n\n".join(parts)


def clean_reply(text: str) -> str:
    text = text.strip().split("\n")[0].strip().strip('"')
    text = re.sub(r"^\s*efecan\s*:\s*", "", text, flags=re.I).strip()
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

    async def reply(self, conversation: str, idle: bool = False, durum: str = "") -> str:
        ex = pick_examples(conversation)
        sistem = load_persona() + SYS_SUFFIX
        kullanici = build_user_message(conversation, list(self.recent), idle, durum, ex=ex)
        self.last_system, self.last_prompt, self.last_ornekler = sistem, kullanici, ex
        msg = await client.messages.create(
            model=A.ANTHROPIC_MODEL,
            max_tokens=A.CLAUDE_MAX_TOKENS,
            output_config={"effort": A.CLAUDE_EFFORT},
            **({} if A.CLAUDE_THINKING else {"thinking": {"type": "disabled"}}),
            system=[{"type": "text", "text": sistem,
                     "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
            messages=[{"role": "user", "content": kullanici}],
        )
        u = msg.usage
        self.last_usage = {
            "giris": (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0),
            "cache": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cikis": u.output_tokens or 0,
        }
        text = clean_reply("".join(b.text for b in msg.content if b.type == "text"))
        if text:
            self.recent.append(text)
        return text
