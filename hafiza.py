"""
Kalici hafiza: bot konustukca insanlari, ortami ve kendi hatalarini ogrenir.

persona/hafiza_<PERSONA_NAME>.json dosyasinda durur, bot kapanip acilinca da hatirlar.
Her ~15 yeni cumlede bir (ya da birkac dakikada bir) arka planda ucuz bir modelle
(Haiku) hafiza guncellenir: yeni dokumden ogrenilenler eskisiyle birlestirilir.
"""
import asyncio
import json
import re
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("hafiza")
ROOT = Path(__file__).parent
DOSYA = ROOT / "persona" / f"hafiza_{os.getenv('PERSONA_NAME', 'bot').lower()}.json"
MODEL = os.getenv("HAFIZA_MODEL", "claude-haiku-5-5")

ARKA_PLAN = ROOT / "persona" / f"arka_plan_{os.getenv('PERSONA_NAME', 'bot').lower()}.json"


def arka_plan_metni() -> str:
    """Eski transkriptlerden cikarilmis kalici bilgi (arka_plan_cikar.py). Guncel degil: botu uyar."""
    try:
        d = json.loads(ARKA_PLAN.read_text(encoding="utf-8"))
    except Exception:
        return ""
    p = ["# ESKİ ARKA PLAN BİLGİSİ (aylar önceki kayıtlardan; GÜNCEL DEĞİL)\n"
         "Bunu sadece insanları tanımak için kullan. Bu bilgileri yeni olmuş gibi anma, "
         "\"şuraya gittin mi\", \"geçen gün şunu yapmıştın\" deme; kimse sormadıkça hiç açma. "
         "Biri sorarsa \"eskiden\" diyerek kısaca anlat (örn. \"eskiden CS2 oynardınız\"). "
         "Bu bilgiler DOĞRU, sadece eski: sorulursa düz söyle, \"galiba\", \"emin değilim\" deme."]
    # aşağılayıcı eski notlar (kim kötü oynar, kim ağlar) bota laf sokma malzemesi oluyordu: verilmez
    asagilama = re.compile(r"dalga geçilen|kötü oyna|ağlak|ağla|\bmal\b|sinirlen|küfür", re.I)
    for k in d.get("kisiler", []):
        notlar = [n for n in k.get("notlar", []) if not asagilama.search(n)]
        p.append(f"- {k.get('ad')}: " + "; ".join(notlar))
    if d.get("kalici_bilgiler"):
        p.append("Grup: " + "; ".join(d["kalici_bilgiler"]))
    if d.get("ic_sakalar"):
        sakalar = [x for x in d["ic_sakalar"] if not re.search(r"ağla|(?<!\w)mal(?!\w)|kötü oyna", x, re.I)]
        p.append("İç şakalar (sen başlatma, biri açarsa anla): " + "; ".join(sakalar))
    return "\n".join(p)


SEMA = {
    "type": "object",
    "properties": {
        "kisiler": {
            "type": "array",
            "description": "Kanaldaki insanlar hakkinda bilinenler",
            "items": {
                "type": "object",
                "properties": {
                    "ad": {"type": "string"},
                    "notlar": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["ad", "notlar"],
                "additionalProperties": False,
            },
        },
        "ortam": {"type": "array", "items": {"type": "string"},
                  "description": "Grubun genel durumu: oynadiklari oyunlar, iç şakalar, süren olaylar"},
        "dersler": {"type": "array", "items": {"type": "string"},
                    "description": "Botun kendi hatalarindan cikardigi dersler (yanlis anlama, sinir etme, istenmeyen davranis)"},
        "terimler": {"type": "array", "items": {"type": "string"},
                     "description": "Konusmada sik gecen ozel isimler/kelimeler (yazıya çevirici icin)"},
    },
    "required": ["kisiler", "ortam", "dersler", "terimler"],
    "additionalProperties": False,
}

TALIMAT = """Sen bir Discord ses botunun hafızasını tutuyorsun. Bot "{ad}" adlı bir karakter.
Elinde botun mevcut hafızası ve ses kanalının yeni dökümü var. Döküm otomatik yazıya
çevrildiği için bazı kelimeler yanlış olabilir; anlamı bağlamdan çıkar.

Görev: hafızayı güncelle ve TAMAMINI geri ver.
- kisiler: her insan için kalıcı, işe yarar bilgiler (kim olduğu, neyi sever, nasıl konuşur,
  botla ilişkisi, lakapları). Kişi başı en fazla 10 kısa not. Geçici şeyleri ("şu an aç") yazma.
- ortam: grubun oyunları, iç şakaları, süren olaylar. En fazla 15 not.
- dersler: botun hatalarından dersler. Örn. biri "yanlış anladın", "sus", "saçmalama",
  "sinir bozucu" dediyse neden olduğunu ve bir dahakine ne yapması gerektiğini yaz.
  En fazla 15 not, en önemlisi başta.
  Sabit kurallarla çelişen ders YAZMA: bota küfredene aynı dozda karşılık vermek doğru davranıştır
  ("küfre karışma / sakin kal / cevap verme" dersi yazma); net isteği sormadan yapmak doğrudur
  ("önce sor / netleştir" dersi yazma). Bu iki ders listede kalsın:
  "Sana küfreden ya da sataşana adıyla, aynı dozda kısa ve esprili karşılık ver; susma, nasihat etme",
  "Net bir istek (şarkı aç, kanala geç, sesi kıs) gelince sormadan yap; yalnız gerçekten anlaşılmayanı sor".
- terimler: sık geçen özel isimler ve kelimeler (oyuncu adları, oyun terimleri). En fazla 30.
Eski notlarla çelişen yeni bilgi gelirse eskisini düzelt. Tekrar eden notları birleştir.
- Botun ("{ad}") kendi söyledikleri BİLGİ DEĞİLDİR, bot sık sık uydurur: onun cümlelerinden kişi/ortam
  notu çıkarma. Yalnız insanların söylediklerini yaz.
- Kesin bir bilgiyi ("çok iyi oyuncu") "net bilinmiyor" gibi belirsiz bir nota çevirme; insan açıkça
  aksini söylemedikçe eski kesin notu koru.
Notlar Türkçe ve kısa olsun."""


class Hafiza:
    def __init__(self):
        self.veri = {"kisiler": [], "ortam": [], "dersler": [], "terimler": []}
        self.yeni_satirlar: list[str] = []
        self.son_guncelleme = time.monotonic()
        self._kilit = asyncio.Lock()
        try:
            if DOSYA.exists():
                self.veri.update(json.loads(DOSYA.read_text(encoding="utf-8")))
        except Exception:
            log.exception("hafiza okunamadi")

    @property
    def arka_plan_terimleri(self) -> list[str]:
        try:
            return list(json.loads(ARKA_PLAN.read_text(encoding="utf-8")).get("terimler", []))
        except Exception:
            return []

    def terimler(self) -> list[str]:
        return list(self.veri.get("terimler", []))

    def metin(self) -> str:
        """Prompt'a giren ozet."""
        v = self.veri
        p = []
        if v.get("kisiler"):
            p.append("Tanıdığın insanlar:\n" + "\n".join(
                f"- {k['ad']}: " + "; ".join(k.get("notlar", [])) for k in v["kisiler"]))
        if v.get("ortam"):
            p.append("Grup hakkında bildiklerin:\n" + "\n".join(f"- {x}" for x in v["ortam"]))
        if v.get("dersler"):
            p.append("Geçmiş hatalarından çıkardığın dersler (bunlara uy):\n" +
                     "\n".join(f"- {x}" for x in v["dersler"]))
        p.append(arka_plan_metni())
        return "\n\n".join(x for x in p if x)

    def ekle(self, satir: str, client) -> None:
        """Her yeni dokum satirinda cagrilir; yeterince birikince arka planda gunceller."""
        self.yeni_satirlar.append(satir)
        dolu = len(self.yeni_satirlar) >= 15
        zaman = len(self.yeni_satirlar) >= 4 and time.monotonic() - self.son_guncelleme > 240
        if (dolu or zaman) and not self._kilit.locked():
            asyncio.create_task(self.guncelle(client))

    async def guncelle(self, client) -> None:
        if not self.yeni_satirlar:
            return
        async with self._kilit:
            satirlar, self.yeni_satirlar = self.yeni_satirlar, []
            self.son_guncelleme = time.monotonic()
            try:
                msg = await client.messages.create(
                    model=MODEL,
                    max_tokens=16000,   # hafiza ~9 KB'a buyudu; 4000'de yarim kaliyordu (09.12)
                    output_config={"effort": "low", "format": {"type": "json_schema", "schema": SEMA}},
                    thinking={"type": "disabled"},
                    system=TALIMAT.replace("{ad}", os.getenv("PERSONA_NAME", "bot")),
                    messages=[{"role": "user", "content":
                               "# MEVCUT HAFIZA\n" + json.dumps(self.veri, ensure_ascii=False) +
                               "\n\n# YENİ DÖKÜM\n" + "\n".join(satirlar)}],
                )
                if msg.stop_reason != "end_turn":
                    log.warning("hafiza guncellenemedi: %s", msg.stop_reason)
                    self.yeni_satirlar = satirlar[-60:] + self.yeni_satirlar   # satirlar kaybolmasin
                    return
                yeni = json.loads("".join(b.text for b in msg.content if b.type == "text"))
                self.veri = yeni
                gecici = DOSYA.with_suffix(".tmp")
                gecici.write_text(json.dumps(yeni, ensure_ascii=False, indent=1), encoding="utf-8")
                gecici.replace(DOSYA)
                log.info("hafiza guncellendi: %d kisi, %d ders", len(yeni["kisiler"]), len(yeni["dersler"]))
            except Exception:
                log.exception("hafiza guncelleme hatasi")
                self.yeni_satirlar = satirlar + self.yeni_satirlar


H = Hafiza()
