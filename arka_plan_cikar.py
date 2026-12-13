"""Eski Discord transkriptlerinden (Arkadas-Transkriptler) kalici arka plan bilgisi cikarir.
Cikti: persona/arka_plan_soldierboy.json — hafiza.metin() bunu "ESKI BILGI" olarak ekler.
Calistirma: .venv\\Scripts\\python.exe arka_plan_cikar.py"""
import asyncio, json, os, sys
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).with_name(".env"), override=True)
import anthropic

KAYNAK = Path(r"C:\Users\Admin\Desktop\Arkadas-Transkriptler")
CIKTI = Path(__file__).parent / "persona" / "arka_plan_soldierboy.json"
client = anthropic.AsyncAnthropic()

SEMA = {"type": "object", "additionalProperties": False,
        "required": ["kisiler", "kalici_bilgiler", "ic_sakalar", "terimler"],
        "properties": {
            "kisiler": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                        "required": ["kullanici_adi", "ad", "notlar"],
                        "properties": {"kullanici_adi": {"type": "string"},
                                       "ad": {"type": "string", "description": "konuşmada çağrıldığı ad/lakap"},
                                       "notlar": {"type": "array", "items": {"type": "string"}}}}},
            "kalici_bilgiler": {"type": "array", "items": {"type": "string"},
                                "description": "Zamanla değişmeyen grup bilgileri: oynadıkları oyunlar, alışkanlıklar, ilişkiler"},
            "ic_sakalar": {"type": "array", "items": {"type": "string"}},
            "terimler": {"type": "array", "items": {"type": "string"},
                         "description": "Sık geçen özel adlar: oyun, futbolcu, yer, lakap (doğru yazımıyla)"}}}

TALIMAT = """Aşağıda bir arkadaş grubunun Discord ses kanalı konuşmasının otomatik dökümü var
(yazıya çevirme hatalı olabilir; anlamsız kelimeleri yorumlamaya zorlama). Bu kayıt ESKİDİR.
Bir ses botunun bu grubu tanıması için KALICI bilgileri çıkar: kim kimdir (kullanıcı adı -> gerçek ad/lakap),
her kişinin kalıcı özellikleri (ne oynar, nasıl konuşur, neyle uğraşır, kimle nasıl), grubun ortak
alışkanlıkları, iç şakaları, sık geçen özel adlar.
Anlık/geçici olayları (o gün nereye gittiler, o an ne oldu, o akşamki maç) YAZMA; sadece aylar sonra da
doğru olacak şeyleri yaz. Emin olmadığın şeyi yazma. Kısa maddeler, Türkçe."""


async def cikar(dosya: Path):
    metin = dosya.read_text(encoding="utf-8", errors="replace")
    async with client.messages.stream(
            model="claude-opus-5-5", max_tokens=16000,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SEMA}},
            system=TALIMAT,
            messages=[{"role": "user", "content": f"# DÖKÜM ({dosya.parent.name})\n{metin}"}]) as s:
        m = await s.get_final_message()
    return json.loads("".join(b.text for b in m.content if b.type == "text"))


async def main():
    dosyalar = sorted(KAYNAK.rglob("transkript.txt"))
    print("dosyalar:", [str(d.relative_to(KAYNAK)) for d in dosyalar])
    parcalar = await asyncio.gather(*[cikar(d) for d in dosyalar])
    async with client.messages.stream(
            model="claude-opus-5-5", max_tokens=16000,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SEMA}},
            system="Aynı grubun farklı günlerinden çıkarılmış bilgi listelerini birleştir: tekrarları "
                   "kaldır, çelişkide çoğunluğa uy, aynı kişiyi tek kayıtta topla, sadece kalıcı bilgileri tut. "
                   "Kişi başına en fazla 8 not, kalici_bilgiler en fazla 15, ic_sakalar en fazla 10, terimler en fazla 40.",
            messages=[{"role": "user", "content": json.dumps(parcalar, ensure_ascii=False)}]) as s:
        m = await s.get_final_message()
    son = json.loads("".join(b.text for b in m.content if b.type == "text"))
    son["kaynak"] = "Eylül 2026 civarı eski ses kayıtları"
    CIKTI.write_text(json.dumps(son, ensure_ascii=False, indent=1), encoding="utf-8")
    print("yazildi:", CIKTI, len(son["kisiler"]), "kisi")


asyncio.run(main())
