"""
Sesi olmadan, terminalden 'sahte Efecan' ile yazışma testi.
Kullanım:  .venv\\Scripts\\python test_chat.py            (model .env'den)
           .venv\\Scripts\\python test_chat.py claude-opus-5
Komutlar:  /model <id>  model değiştir    /reset  geçmişi sil    /q  çık
"""
import os
import re
import sys
from collections import deque
from pathlib import Path

from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()
PERSONA = (Path(__file__).parent / "persona" / "efecan.md").read_text(encoding="utf-8")
model = sys.argv[1] if len(sys.argv) > 1 else os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")
client = Anthropic()
history: deque[str] = deque(maxlen=40)
me = "Halit"

print(f"model: {model}  |  sen: {me}  |  /q çık\n")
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
        history.clear(); print("(sıfırlandı)"); continue
    if text.startswith("/model "):
        model = text.split(None, 1)[1]; print(f"(model: {model})"); continue

    history.append(f"{me}: {text}")
    msg = client.messages.create(
        model=model,
        max_tokens=220,
        system=[{"type": "text", "text": PERSONA, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content":
            "Ses kanalındaki son konuşma (en eski üstte):\n\n" + "\n".join(history) +
            "\n\nŞimdi Efecan konuşuyor. SADECE Efecan'ın söyleyeceği sözü yaz, isim etiketi, tırnak veya "
            "açıklama yazma. Söyleyecek bir şeyi yoksa sadece [SUS] yaz."}],
    )
    reply = "".join(b.text for b in msg.content if b.type == "text").strip()
    reply = re.sub(r"^\s*efecan\s*:\s*", "", reply, flags=re.I).strip().strip('"')
    if "[SUS]" in reply.upper():
        print("Efecan: (sustu)")
    else:
        history.append(f"Efecan: {reply}")
        print(f"Efecan: {reply}")
