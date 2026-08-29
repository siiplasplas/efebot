"""
Sesi olmadan, terminalden 'sahte Efecan' ile yazışma testi.
bot2.py ile AYNI beyni (brain.py) kullanır — burada gördüğün cevap seste duyacağınla aynıdır.

Kullanım:  .venv2\\Scripts\\python test_chat.py            (model .env'den)
           .venv2\\Scripts\\python test_chat.py claude-opus-5
Komutlar:  /model <id>  model değiştir   /reset  geçmişi sil
           /prompt      modele gönderilen mesajı olduğu gibi göster
           /q           çık
"""
import asyncio
import sys
from collections import deque

import brain

if len(sys.argv) > 1:
    brain.MODEL = sys.argv[1]
history: deque[str] = deque(maxlen=40)
me = "Halit"
bot = brain.Brain()

print(f"model: {brain.MODEL} | effort: {brain.EFFORT} | havuz: {len(brain.POOL)} replik | sen: {me} | /q çık\n")


async def main():
    global bot
    while True:
        try:
            text = input(f"{me}: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text == "/q":
            break
        if text == "/reset":
            history.clear()
            bot = brain.Brain()
            print("(sıfırlandı)")
            continue
        if text == "/prompt":
            print(brain.build_user_message("\n".join(history), list(bot.recent)))
            continue
        if text.startswith("/model "):
            brain.MODEL = text.split(None, 1)[1]
            print(f"(model: {brain.MODEL})")
            continue

        history.append(f"{me}: {text}")
        reply = await bot.reply("\n".join(history))
        if reply:
            history.append(f"Efecan: {reply}")
            print(f"Efecan: {reply}")
        else:
            print("Efecan: (sustu)")


asyncio.run(main())
