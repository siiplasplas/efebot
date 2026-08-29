"""Calisma klasorlerinin adlari - tek yerde.

Varsayilan adlar Ingilizce. Ama bu proje bir sure Turkce adlarla calisti ve
o klasorlerde gercek kayitlar duruyor; ad degistirmek onlari gorunmez
yapardi. Bu yuzden **eski klasor varsa o kullanilir**, yoksa Ingilizcesi
olusturulur. Boylece mevcut kurulum bozulmuyor, temiz kurulum Ingilizce
basliyor.

Her klasor ayrica ortam degiskeniyle baska bir yere alinabilir - demo ve
ekran goruntusu betikleri bunu kullanip gercek veriye hic dokunmuyor.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# (ortam degiskeni, yeni ad, eski Turkce ad)
_KLASORLER = (
    ("AUDIO_DIR", "audio", "sesler"),
    ("RECORDINGS_DIR", "recordings", "kayitlar"),
    ("SESSIONS_DIR", "sessions", "oturumlar"),
    ("VIDEO_DIR", "video", "videolar"),
)


def _coz(degisken: str, yeni: str, eski: str) -> Path:
    disaridan = os.getenv(degisken)
    if disaridan:
        return Path(disaridan)
    if (ROOT / eski).is_dir() and not (ROOT / yeni).is_dir():
        return ROOT / eski
    return ROOT / yeni


AUDIO, RECORDINGS, SESSIONS, VIDEO = (_coz(*k) for k in _KLASORLER)

__all__ = ["ROOT", "AUDIO", "RECORDINGS", "SESSIONS", "VIDEO"]
