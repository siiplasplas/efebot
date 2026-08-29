# -*- coding: utf-8 -*-
"""Ayar semasinin Ingilizce etiketleri.

Kaynak sema settings.py'de Turkce; burasi yalnizca gorunen metni cevirir.
Anahtar, deger araligi ve tip orada tanimli - iki yerde tutulmasi gereken
tek sey metin.

Eksik anahtar sorun degil: panel Turkce etikete duser.
"""
from __future__ import annotations

# anahtar -> (etiket, aciklama)
EN: dict[str, tuple[str, str]] = {
    "SILENCE_SEC": (
        "Silence threshold",
        "How much silence means the sentence ended. Lowering it is faster but "
        "starts cutting people off mid-sentence.",
    ),
    "DECIDER_WAIT": (
        "Merge wait",
        "How long to wait so back-to-back sentences are answered together.",
    ),
    "MAX_UTTER_SEC": (
        "Longest utterance",
        "Speech longer than this is cut off and transcribed anyway.",
    ),
    "VOICE_RMS": (
        "Voice threshold",
        "Below this counts as silence/noise. Tune it against the live level meter.",
    ),
    "ANTHROPIC_MODEL": ("Model", "The model that writes the reply."),
    "CLAUDE_EFFORT": (
        "Thinking depth",
        "Higher spends more thinking tokens; measurement showed no clear quality gain.",
    ),
    "CLAUDE_THINKING": (
        "Thinking on",
        "Turning it off saves 0.13 s but triples the latency jitter. Keeping it on "
        "is recommended.",
    ),
    "CLAUDE_MAX_TOKENS": ("Max tokens", "Thinking tokens count towards this number too."),
    "ORNEK_SAYISI": (
        "Example count",
        "How many real lines from the pool are shown per reply. Most of the "
        "uncached tokens come from here.",
    ),
    "TEKRAR_HAFIZASI": (
        "Repetition memory",
        "Length of the 'you just said these' list.",
    ),
    "ELEVEN_MODEL": (
        "Voice model",
        "Measured time to first byte: flash 0.64 s, turbo 0.62, multilingual 1.18, "
        "v3 1.64-7.23 (erratic).",
    ),
    "TTS_STABILITY": ("Stability", ""),
    "TTS_SIMILARITY": ("Similarity", ""),
    "TTS_STYLE": ("Style exaggeration", ""),
    "TTS_SPEED": ("Speed", ""),
    "TTS_BOOST": ("Speaker boost", ""),
    "SES_SEVIYESI": (
        "Volume",
        "How loud the bot is in the channel — both its speech and the clips it "
        "plays. 1.0 normal, 0.5 half, 1.5 loud.",
    ),
    "KLIP_SEVIYESI": (
        "Clip volume (extra multiplier)",
        "An extra multiplier for soundboard clips. Turn it down if clips come "
        "through louder than speech.",
    ),
    "KAYIT_ACIK": (
        "Sentence clips",
        "Stores each sentence as its own opus file (to audit the transcript and "
        "grow the example pool). Turned off, only the text is kept.",
    ),
    "STUDYO_ACIK": (
        "Studio recording",
        "Records EVERY packet in the channel, one track per person, gapless and "
        "time-aligned — this is the real source for making songs. Takes effect "
        "on the next voice join.",
    ),
    "STUDYO_BICIM": (
        "Studio format",
        "flac = lossless; ~3 MB/min while talking but SILENCE is nearly free, so "
        "a normal conversation lands around 1 MB/min per person. opus 128k = a "
        "flat ~1 MB/min even when everyone is quiet. wav = raw, ~5.8 MB/min per "
        "person. Takes effect on the next voice join.",
    ),
    "STUDYO_MIX": (
        "Render a mix on exit",
        "Collects every track into one karisim.ogg when the session ends — for "
        "listening before you start cutting.",
    ),
    "HAVUZ_ESIK": (
        "Pool suggestion threshold",
        "Once the real person has said this many lines in a session, the panel "
        "offers 'add to pool'. 0 = off.",
    ),
    "KONUSMA_ACIK": (
        "Talking on",
        "Turned off, the bot keeps listening and transcribing but NEVER SPEAKS. "
        "Reply generation is skipped too, so no Claude call is made and nothing "
        "is spent. Speaking manually from the panel and playing clips still work.",
    ),
    "ALWAYS_REPLY": (
        "Decide on every sentence",
        "Turned off, it only replies when its name comes up. Turned on, every "
        "sentence is a Claude call — decisions to stay silent cost full price too.",
    ),
    "AUTO_JOIN": ("Join voice automatically", ""),
    "TRIGGER_REGEX": (
        "Trigger pattern",
        "Used when 'decide on every sentence' is off.",
    ),
    "IDLE_MIN_SEC": (
        "Speaks up on its own — earliest",
        "Set to 0 to turn it off completely.",
    ),
    "IDLE_MAX_SEC": ("Speaks up on its own — latest", ""),
    "IDLE_GAP_SEC": ("Minimum gap between remarks", ""),
    "PERSONA_NAME": (
        "Persona name",
        "The name of the imitated person as it appears in the interface.",
    ),
    "LANG": ("Dil / Language", "Language of the panel interface."),
}
