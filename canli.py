"""OpenAI Realtime (gpt-realtime) ile canli ses: konusanin sesi modele gider, model sesle cevap verir.

Kapi (bota mi soylendi) ve ipuclari brain.py'de kalir; bu modul yalniz baglanti + tek tur cevaptir.
Ag notu (11.12): bu bilgisayarda gelen websocket verisi biz bir sey gondermeden bekletiliyor
(20 sn'lik ping araligiyla toplu geliyordu). 0,1 sn ping ile anlik akiyor.
"""
import asyncio
import base64
import json
import logging
import os
import threading
import time
from collections import deque

import numpy as np
import websockets

log = logging.getLogger("canli")

MODEL = os.getenv("CANLI_MODEL", "gpt-realtime-2.1")
SES = os.getenv("CANLI_SES", "cedar")
AZAMI_OGE = int(os.getenv("CANLI_AZAMI_OGE", "16"))   # baglamda tutulan son ses/cevap ogesi
ILK_OLAY_SN = float(os.getenv("CANLI_ILK_OLAY_SN", "3"))
DOKUM_MODEL = os.getenv("CANLI_DOKUM_MODEL", "gpt-transcribe")
DOKUM_IPUCU = ("Discord sesli sohbet, Türkçe argo. Adlar: asker, SoldierBOY, bot, Halit, Efe, Mustafa, Ömer, Semih, "
               "Routh, Wegh, Lvbel C5, FC 27, CS2.")
EFOR = os.getenv("CANLI_EFOR", "")   # bos: modelin varsayilani; low/medium/high

ARACLAR = [
    {"type": "function", "name": "sarki_ac", "description": "YouTube'dan bir şarkıyı bulup ses kanalında çalar.",
     "parameters": {"type": "object", "properties": {"arama": {"type": "string", "description": "sanatçı ve şarkı adı"}},
                    "required": ["arama"]}},
    {"type": "function", "name": "sarki_durdur", "description": "Çalan şarkıyı durdurur ('kes', 'kapat', 'yeter').",
     "parameters": {"type": "object", "properties": {}}},
    {"type": "function", "name": "ses_ayarla",
     "description": "Çalan müziğin sesini açar ya da kısar. yon=artir/azalt; belli yüzde söylenirse seviye 0-100.",
     "parameters": {"type": "object", "properties": {"yon": {"type": "string", "enum": ["artir", "azalt"]},
                                                     "seviye": {"type": "integer"}}}},
    {"type": "function", "name": "sesten_cik",
     "description": "Ses kanalından çıkar: 'çık', 'odadan çık', 'sesten çık', 'çıkar mısın' denince çağır. 'Siktir git', 'defol' küfürdür, onlarda çağırma.",
     "parameters": {"type": "object", "properties": {}}},
    {"type": "function", "name": "kanal_degistir", "description": "Sunucudaki başka bir ses kanalına geçer.",
     "parameters": {"type": "object", "properties": {"kanal": {"type": "string", "description": "ses kanalının adı"}},
                    "required": ["kanal"]}},
    {"type": "function", "name": "internette_ara",
     "description": "Rakam, fiyat, coin, overall, skor, güncel haber sorulunca HİÇ konuşmadan hemen çağır. Kafadan rakam söyleme.",
     "parameters": {"type": "object", "properties": {"sorgu": {"type": "string"}}, "required": ["sorgu"]}},
]


def pcm48s_24m(pcm: bytes) -> bytes:
    """Discord 48 kHz stereo -> Realtime 24 kHz mono."""
    a = np.frombuffer(pcm[: len(pcm) - len(pcm) % 4], dtype=np.int16).reshape(-1, 2).astype(np.float32).mean(axis=1)
    a = a[: len(a) // 2 * 2].reshape(-1, 2).mean(axis=1)
    tepe = float(np.abs(a).max()) if len(a) else 0.0
    if 0 < tepe < 20000:                      # sessiz konusani yukselt (stt.py ile ayni)
        a = a * min(4.0, 26000.0 / tepe)
    return np.clip(a, -32768, 32767).astype(np.int16).tobytes()


class _CanliIc:
    """Realtime baglantisi; kendi is parcaciginin olay dongusunde calisir (bkz. Canli)."""

    def __init__(self):
        self.ws = None
        self.q: asyncio.Queue | None = None
        self._okuyucu = None
        self._acilis = 0.0
        self._kilit = asyncio.Lock()
        self._ogeler: deque[str] = deque()
        self.son_kullanim = {}
        self._dokum_kilit = asyncio.Lock()
        self._commit_bekleyen: deque = deque()     # sirayla commit edilen seslerin future'lari
        self._dokum_bekleyen: dict = {}            # item_id -> yazi future'i

    def acik(self) -> bool:
        return self.ws is not None and self._okuyucu is not None and not self._okuyucu.done()

    async def baglan(self):
        if not hasattr(self, "_baglan_kilit"):
            self._baglan_kilit = asyncio.Lock()
        async with self._baglan_kilit:   # ayni anda gelen istekler birbirinin baglantisini kapatmasin
            await self._baglan()

    async def _baglan(self):
        # oturum en fazla 60 dk; 50 dk'da tazele
        if self.acik() and time.monotonic() - self._acilis < 50 * 60:
            return
        await self.kapat()
        t = time.monotonic()
        self.ws = await websockets.connect(
            "wss://api.openai.com/v1/realtime?model=" + MODEL,
            additional_headers={"Authorization": "Bearer " + os.getenv("OPENAI_API_KEY", "")},
            max_size=None, ping_interval=None, open_timeout=6)
        self._acilis = time.monotonic()
        self.q = asyncio.Queue()
        self._ogeler.clear()
        await self._gonder({"type": "session.update", "session": {
            "type": "realtime", "output_modalities": ["audio"],
            "instructions": "Sen SoldierBOY'sun. Kısa, samimi, Türkçe konuş.",
            "audio": {"input": {"format": {"type": "audio/pcm", "rate": 24000}, "turn_detection": None,
                                "transcription": {"model": DOKUM_MODEL, "language": "tr", "prompt": DOKUM_IPUCU}},
                      "output": {"format": {"type": "audio/pcm", "rate": 24000}, "voice": SES}},
            "tools": ARACLAR, "tool_choice": "auto",
            **({"reasoning": {"effort": EFOR}} if EFOR else {})}})
        self._okuyucu = asyncio.create_task(self._oku())
        self._nabiz = asyncio.create_task(self._nabiz_at())
        log.info("realtime baglandi (%s, %d ms)", MODEL, int((time.monotonic() - t) * 1000))

    async def _nabiz_at(self):
        """Her 50 ms bir ping: bu agda gelen veri ancak bizden paket cikinca ilerliyor (12.12).
        Kutuphanenin kendi ping'i pong gelmeden yenisini atmiyor; takilma aninda sustugu icin kilit kendini
        besliyordu. Bu nabiz pong beklemez."""
        try:
            while self.ws is not None:
                try:
                    await self.ws.ping()
                except Exception:
                    return
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            pass

    async def kapat(self):
        if getattr(self, "_nabiz", None):
            self._nabiz.cancel()
        if self._okuyucu:
            self._okuyucu.cancel()
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
        self.ws, self._okuyucu = None, None
        for f in list(self._commit_bekleyen) + list(self._dokum_bekleyen.values()):
            if not f.done():
                f.set_exception(ConnectionError("realtime kapandi"))
        self._commit_bekleyen.clear()
        self._dokum_bekleyen.clear()

    async def _gonder(self, olay: dict):
        await self.ws.send(json.dumps(olay))

    async def _oku(self):
        try:
            async for ham in self.ws:
                m = json.loads(ham)
                t = m.get("type", "")
                if t == "conversation.item.added":
                    oid = (m.get("item") or {}).get("id")
                    if oid:
                        self._ogeler.append(oid)
                        while len(self._ogeler) > AZAMI_OGE:   # eski sesleri at: her cevapta yeniden okunup para yakmasin
                            await self._gonder({"type": "conversation.item.delete", "item_id": self._ogeler.popleft()})
                    continue
                if t == "error" and "item" in json.dumps(m.get("error", {})) and "delete" in json.dumps(m):
                    continue
                if t == "error" and "input_audio_buffer" in json.dumps(m.get("error", {})):
                    if self._commit_bekleyen:   # bos/kisa ses commit edilemedi: sira kaymasin
                        f = self._commit_bekleyen.popleft()
                        if not f.done():
                            f.set_exception(RuntimeError((m.get("error") or {}).get("code", "commit hatasi")))
                    continue
                if t == "input_audio_buffer.committed":
                    if self._commit_bekleyen:
                        f = self._commit_bekleyen.popleft()
                        if not f.done():
                            f.set_result(m.get("item_id"))
                    continue
                if t.startswith("conversation.item.input_audio_transcription."):
                    if t.endswith(".completed") or t.endswith(".failed"):
                        f = self._dokum_bekleyen.pop(m.get("item_id"), None)
                        if f and not f.done():
                            f.set_result((m.get("transcript") or "").strip() if t.endswith(".completed") else "")
                    continue
                await self.q.put(m)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("realtime baglantisi kapandi: %s", e)
        if self.q:
            await self.q.put({"type": "_kapandi"})

    async def yaziya_dok(self, pcm48s: bytes, sure: float = 10.0) -> str:
        """Konusmayi ayni Realtime baglantisinda yaziya doker (ayri STT servisi yok)."""
        await self.baglan()
        b = pcm48s_24m(pcm48s)
        b = bytes(12000) + b + bytes(12000)   # basa/sona 0,25 sn sessizlik: ilk/son hece kaybolmasin
        loop = asyncio.get_running_loop()
        async with self._dokum_kilit:   # append+commit sirasi karismasin
            cf = loop.create_future()
            self._commit_bekleyen.append(cf)
            for i in range(0, len(b), 96000):
                await self._gonder({"type": "input_audio_buffer.append",
                                    "audio": base64.b64encode(b[i:i + 96000]).decode()})
            await self._gonder({"type": "input_audio_buffer.commit"})
            item_id = await asyncio.wait_for(cf, 5)
        df = loop.create_future()
        self._dokum_bekleyen[item_id] = df
        try:
            return await asyncio.wait_for(df, sure)
        except asyncio.TimeoutError:
            await self.kapat()   # takilan baglantiyi birak; sonraki cumle tazesini acar
            raise
        finally:
            self._dokum_bekleyen.pop(item_id, None)

    async def ses_ekle(self, kim: str, pcm48s: bytes):
        """Konusanin sesini baglama ekler (cevap istemez)."""
        await self.baglan()
        await self._gonder({"type": "conversation.item.create", "item": {
            "type": "message", "role": "user", "content": [
                {"type": "input_text", "text": f"[{kim} konuşuyor]"},
                {"type": "input_audio", "audio": base64.b64encode(pcm48s_24m(pcm48s)).decode()}]}})

    async def arac_sonucu(self, call_id: str, cikti: str):
        await self._gonder({"type": "conversation.item.create", "item": {
            "type": "function_call_output", "call_id": call_id, "output": cikti}})

    async def cevap(self, talimat: str, ses_cb, iptal_fn=None, araclar: bool = True,
                    ses: tuple | None = None, son: str = "") -> dict:
        """Tek, bagimsiz cevap uretir (conversation=none): baglam talimattaki dokumde, ses yalniz son konusaninki.
        Ortak konusma hafizasi kullanilmaz: 11.12 testinde eski arac cagrisina donup yanlis satira cevap verdi.
        ses_cb(bytes24k_mono) her ses parcasinda cagrilir. iptal_fn(metin) True donerse cevap kesilir."""
        async with self._kilit:
            await self.baglan()
            while not self.q.empty():
                self.q.get_nowait()
            t0 = time.monotonic()
            icerik = [{"type": "input_text", "text": son or "(kanal sessiz)"}]
            if ses:   # once ses, sonra dokumu: model sesi duyar, yazi yalniz yardimci
                icerik = [{"type": "input_audio", "audio": base64.b64encode(pcm48s_24m(ses[1])).decode()},
                          {"type": "input_text", "text": f"(yazıya dökülmüş hali, bozuk olabilir: {son})"}]
            yanit = {"conversation": "none", "instructions": talimat, "output_modalities": ["audio"],
                     "input": [{"type": "message", "role": "user", "content": icerik}],
                     "tools": ARACLAR if araclar else [], "tool_choice": "auto" if araclar else "none"}
            await self._gonder({"type": "response.create", "response": yanit})
            metin, cagri, ilk, iptal, durum = "", [], None, False, ""
            bekle = ILK_OLAY_SN
            while True:
                try:
                    m = await asyncio.wait_for(self.q.get(), bekle)
                except asyncio.TimeoutError:
                    await self.kapat()
                    raise TimeoutError("realtime cevap vermedi")
                bekle = 15.0
                t = m.get("type", "")
                if t == "_kapandi":
                    raise ConnectionError("realtime baglantisi koptu")
                if t == "error" and (m.get("error") or {}).get("code") == "response_cancel_not_active":
                    continue   # kesmek istedigimizde cevap zaten bitmisti
                if t == "error":
                    raise RuntimeError(json.dumps(m.get("error"), ensure_ascii=False)[:300])
                if t == "response.output_audio.delta" and not iptal:
                    if ilk is None:
                        ilk = int((time.monotonic() - t0) * 1000)
                    ses_cb(base64.b64decode(m["delta"]))
                elif t == "response.output_audio_transcript.delta":
                    metin += m.get("delta", "")
                    if not iptal and iptal_fn and iptal_fn(metin):
                        iptal = True
                        await self._gonder({"type": "response.cancel"})
                elif t == "response.function_call_arguments.done":
                    try:
                        arg = json.loads(m.get("arguments") or "{}")
                    except Exception:
                        arg = {}
                    cagri.append((m.get("name"), arg, m.get("call_id")))
                elif t == "response.done":
                    r = m.get("response") or {}
                    durum = r.get("status", "")
                    self.son_kullanim = r.get("usage") or {}
                    break
            return {"metin": metin.strip(), "araclar": cagri, "durum": durum, "ilk_ms": ilk, "iptal": iptal,
                    "toplam_ms": int((time.monotonic() - t0) * 1000)}


class Canli:
    """Realtime'i botun Discord dongusunden ayri bir is parcaciginda calistirir.
    12.12 canli: bot icinde cevaplar 3-4 sn hic gelmiyordu (ayni baglanti test betiginde sorunsuz);
    Discord ses islemesi donguyu tikayinca websocket okunamiyordu. Takilirsa yeni baglantiyla bir kez daha dener."""

    def __init__(self):
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, name="realtime", daemon=True).start()
        self._ic = _CanliIc()          # cevap baglantisi
        self._dokum_ic = _CanliIc()    # yaziya dokme ayri baglantida (12.12: ikisi bir arada 4 kisilik kanalda tikandi)

    async def _calistir(self, coro):
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, self._loop))

    @property
    def son_kullanim(self):
        return self._ic.son_kullanim

    async def baglan(self):
        await self._calistir(self._dokum_ic.baglan())
        return await self._calistir(self._ic.baglan())

    def yaziya_dok_esz(self, pcm48s: bytes, sure: float = 10.0) -> str:
        """Is parcacigindan (asyncio.to_thread) cagrilir; sonucu bekler."""
        return asyncio.run_coroutine_threadsafe(self._dokum_ic.yaziya_dok(pcm48s, sure), self._loop).result(sure + 6)

    async def kapat(self):
        await self._calistir(self._dokum_ic.kapat())
        return await self._calistir(self._ic.kapat())

    async def cevap(self, talimat: str, ses_cb, iptal_fn=None, araclar: bool = True,
                    ses: tuple | None = None, son: str = "") -> dict:
        ana = asyncio.get_running_loop()
        geldi = [False]

        def cb(b: bytes):   # ses parcasi ana donguye (Discord) aktarilir, sirasi korunur
            geldi[0] = True
            ana.call_soon_threadsafe(ses_cb, b)

        for deneme in (1, 2):
            try:
                return await self._calistir(self._ic.cevap(talimat, cb, iptal_fn, araclar, ses, son))
            except (TimeoutError, ConnectionError) as e:
                if deneme == 2 or geldi[0]:
                    raise
                log.warning("realtime takildi (%s), yeni baglantiyla tekrar deneniyor", e)
                await self._calistir(self._ic.kapat())
