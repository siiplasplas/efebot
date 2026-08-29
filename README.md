# efebot

A Discord voice bot that talks in a friend's voice and personality. It listens
to a voice channel, transcribes what is said, decides whether it was addressed,
writes a reply in that person's style, and speaks it back in a cloned voice.

```
VC audio ──► Groq Whisper (STT) ──► Claude (persona) ──► ElevenLabs (voice clone) ──► plays in VC
```

> ⚠️ **Consent is not optional.** Only clone someone who has explicitly agreed.
> This was written for a friend group where everyone knew and wanted it.

> 🇹🇷 Türkçe: [README.tr.md](README.tr.md)

---

## What it looks like

The panel runs on `localhost` next to the bot — same process, same event loop,
so it reads the bot's own objects instead of polling a second service.

[![Cockpit](docs/screenshots/en/01-cockpit.png)](docs/screenshots/en/01-cockpit.png)

**Cockpit.** Make it speak, cut it off mid-sentence, play clips into the
channel, cut a clip out of a real recording, and run the Go Live stage.

|  |  |
|:--|:--|
| [<img src="docs/screenshots/en/03-training.png" alt="Training room">](docs/screenshots/en/03-training.png) | [<img src="docs/screenshots/en/05-settings.png" alt="Settings">](docs/screenshots/en/05-settings.png) |
| **Training room** — the bot answers a scene, you rate it, and the most valuable input is writing what the person would *actually* have said. That correction goes straight into the example pool. | **Settings** — every knob is live; there is no save button and no restart. The help text carries the measured cost of each choice, not a guess. |
| [<img src="docs/screenshots/en/06-recordings.png" alt="Recordings">](docs/screenshots/en/06-recordings.png) | [<img src="docs/screenshots/en/07-cost.png" alt="Cost">](docs/screenshots/en/07-cost.png) |
| **Recordings** — every session, sentence by sentence. When Whisper mishears something you correct it, and the words you type go into the Whisper prompt hint so the same mistake stops repeating. | **Cost** — daily spend, cache hit rate, and the share of the bill spent on *deciding to stay silent*. That last one is the number that matters. |

The interface, and the bot's own wording, speak **English or Turkish** — the
`TR`/`EN` button in the header, or the `LANG` setting.

To look at the panel without a Discord token or any API key:

```bash
python demo_panel.py --lang en --port 8766
```

---

## Why py-cord and PR #3159

Since March 2026 Discord uses **DAVE end-to-end encryption** on every voice
channel. `discord.py` with `discord-ext-voice-recv` can still *send* audio but
cannot decrypt what comes back — every packet is a corrupted stream. The only
working Python path for the receive side is py-cord's
[#3159](https://github.com/Pycord-Development/pycord/pull/3159) branch plus
`davey`.

> If that receive problem is *all* you came for, the minimal working
> example is its own repository:
> [discord-dave-voice-receive](https://github.com/siiplasplas/discord-dave-voice-receive)

---

## Install

```bash
python -m venv .venv2
.venv2\Scripts\pip install -r requirements.txt
```

- **ffmpeg** must be on PATH (`winget install Gyan.FFmpeg`).
- Copy `.env.example` to `.env` and fill it in:
  - `DISCORD_TOKEN` — bot token from the Developer Portal (Message Content Intent on)
  - `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` (`claude-opus-5` recommended)
  - `ELEVENLABS_API_KEY`, `ELEVEN_VOICE_ID` (after an Instant Voice Clone)
  - `GROQ_API_KEY` (free Whisper large-v3-turbo)
  - `OWNER_IDS` — Discord user IDs allowed to run commands
  - `NAME_MAP` — Discord display name → the name used in the persona file
  - `PERSONA_NAME`, `PERSONA_FILE` — who the bot is imitating
  - `CLAUDE_EFFORT` — **set it explicitly.** Left empty, a `CLAUDE_EFFORT` from
    your system environment leaks in and the bot runs slower and costlier than
    you expect.

---

## Building the personality

1. Record the voice channel **multitrack** with the Craig bot (one file per person).
2. `python transcribe.py recordings` → a timestamped, speaker-labelled transcript
   (local VAD + Groq).
3. `python make_clip.py recordings/<person>.flac` → a clean 2-minute sample for
   an ElevenLabs Instant Clone.
4. `python build_examples.py` → pulls real lines out of the transcript into
   `persona/example_pool.json`, filtered for quality by Claude.
   **This is the thing that breaks repetition.**
5. Copy `persona/example_persona.md` and fill it in as your own persona file.
6. Add hand-written correction examples for tone — as style, not as sentences
   to be copied.

### Why it does not repeat itself

Give a model a fixed handful of examples and it will copy them verbatim.
Instead:

- `build_examples.py` extracts hundreds of real lines, and the bot sees a
  **different** sample from the pool on every reply (`ORNEK_SAYISI`).
- Each session remembers its recent replies and appends them to the prompt as
  "you just said these" (`TEKRAR_HAFIZASI`) — ask the same question twice and
  it gets annoyed rather than repeating itself.
- The prompt states plainly that the examples are a style signal, not lines to
  reuse.

The prompt logic lives in `brain.py`. `bot.py` (voice) and `test_chat.py`
(text) share the same brain, so what you test in a terminal is what you hear in
voice.

---

## Running

```bash
.venv2\Scripts\python bot.py
```

- The bot joins when an owner joins voice and leaves when they do (`AUTO_JOIN=1`).
- On every sentence the model decides "was that aimed at me?" and stays silent
  if not (`ALWAYS_REPLY=1`). Set it to `0` to answer only when named.
- After 45–90 s of silence it speaks up on its own (`IDLE_MIN_SEC=0` disables it).

Commands (owners only). English and Turkish names both work:

| English | Türkçe | What it does |
|---|---|---|
| `!join` | `!gel` | join your voice channel |
| `!leave` | `!git` | leave |
| `!mute` | `!sus` | stop replying |
| `!unmute` | `!konus` | start replying again |
| `!say <text>` | `!de <metin>` | speak this text |
| `!ask <text>` | `!sor <metin>` | answer this as the persona |
| `!grant @user` | `!yetki @kişi` | give someone command access |
| `!rec` | `!kayit` | recording status; `!rec stop` ends the studio track |

---

## Latency

Measured 2026-08 on a home connection with 15 Mbit/s upload:

| Step | Time | Setting |
|---|---|---|
| deciding the sentence ended | 0.90 s | `SILENCE_SEC` |
| waiting to merge sentences | 0.50 s | `DECIDER_WAIT` |
| Groq Whisper (5 s of audio) | 0.45 s | |
| Claude Opus 5, effort=low, warm cache | 2.60 s | `CLAUDE_EFFORT`, `CLAUDE_THINKING` |
| ElevenLabs first byte (`multilingual_v2`) | 0.68 s | `ELEVEN_MODEL` |
| ElevenLabs first byte (`flash_v2_5`) | 0.15 s | |
| **total** | **~5.1 s** | |

If you want it faster, with the measured price of each:

- `ELEVEN_MODEL=eleven_flash_v2_5` → −0.5 s, the clone gets a little shallower.
  Cheapest win available.
- `SILENCE_SEC=0.6` + `DECIDER_WAIT=0.25` → −0.55 s, and it starts cutting
  people off.
- `CLAUDE_THINKING=0` → −0.4 s, but the decision to stay silent gets duller
  (2 of 3 cases where it should have stayed quiet, instead of 3 of 3). Rarely
  worth it.
- `claude-sonnet-5` → same latency as Opus in measurement, not worth switching.

The floor for this architecture is about 3.5 s. Going below it needs a
different design: streaming STT, streaming LLM and streaming TTS end to end.

**When measuring the network:** Groq and Claude latency can spike 10× for a
while. Do not redesign around a single slow sample — check your own line with
`speed.cloudflare.com` first.

---

## Cost

Roughly, for two weeks of use by a friend group:

| Item | Amount |
|---|---|
| ElevenLabs Starter (30k credits ≈ 300 replies) | $5–6 |
| Claude Opus 5, prompt caching + effort=low | ~$0.005 per reply |
| Groq Whisper | free tier |

---

## Recording — two separate things

While the bot listens it keeps two recordings at once:

1. **Sentence clips** (`recorder.py`) — each sentence as its own opus file plus a
   `sentences.jsonl` line (who, what, how long). For auditing Whisper and growing
   the example pool.
2. **Studio recording** (`studio.py`) — **every packet** in the channel, one
   track per person, gapless and time-aligned. This is the source for songs and
   samples. Unlike the sentence clips it keeps silence, laughter, breathing,
   people talking over each other, and **singing** — the audio is kept even
   when Whisper returns nothing.

```
sessions/2026-08-26_2130/
    sentences.jsonl                per sentence: who, text, seconds, offset
    ses/0001_Alex.opus             sentence clips
    studyo/1-Alex.flac  2-Sam.flac one gapless track per person
    studyo/karisim.ogg             optional mixdown
```

> Working folders are `audio/`, `recordings/`, `sessions/` and `video/`. An
> installation that still has the older Turkish folders (`sesler/`,
> `kayitlar/`, `oturumlar/`, `videolar/`) keeps using them, so existing
> recordings do not become invisible; the same goes for the old
> `kayit.jsonl` inside a session. Point any of them elsewhere with
> `AUDIO_DIR`, `RECORDINGS_DIR`, `SESSIONS_DIR`, `VIDEO_DIR`.

The `ofs` + `sn` fields in `sentences.jsonl` let you cut the lossless version of
that line straight out of the stem:

```python
import studio
studio.kes("2026-08-26_2130", "1-Alex.flac", 12.4, 3.0)   # -> studyo/kesitler/*.wav
```

From Discord, `!rec` reports status (duration, track count, MB) and `!rec stop`
ends the studio track. The panel has the same controls under **Settings →
Recording**; the format and the on/off state take effect on the next voice join.
If free disk falls below `STUDYO_MIN_MB` the recording stops itself, and
`STUDYO_KLASOR` writes it to another drive.

**How alignment works:** a person's first packet is placed by wall clock and
everything after it by RTP timestamp (the 48 kHz sample clock), so jitter does
not drift the track and silence is written for whoever is not speaking. Drop the
tracks into a DAW on top of each other and everyone is talking at the right
second.

---

## Files

| File | What it is |
|---|---|
| `bot.py` | the bot itself (py-cord) |
| `brain.py` | persona + rotating examples + repetition guard + the Claude call (shared by bot and test) |
| `panel.py`, `panel_ui.html` | control panel, served in the bot's own process |
| `settings.py`, `settings_en.py` | live settings: `.env` defaults, overridden by the panel, stored in SQLite; the second file holds the English labels |
| `paths.py` | where the working folders live, in one place |
| `store.py` | SQLite store — history, cost, setting changes, measurements |
| `training.py` | training room: scenes, scoring, preference pairs |
| `build_examples.py` | transcript → `persona/example_pool.json` example pool |
| `stt.py` | Groq / local faster-whisper, with a hallucination filter |
| `audio.py` | the sound library: uploads, clips cut from recordings, audio from links |
| `recorder.py` | session recording: sentence clips + `sentences.jsonl` + pool candidates |
| `studio.py` | gapless, per-person, time-aligned multitrack recording |
| `music/` | the song engine — synthesis and audio processing over the studio stems |
| `demo_panel.py` | runs the panel on synthetic data, no Discord and no API keys |
| `screenshots.py` | generates the screenshots in this README |
| `transcribe.py`, `make_clip.py` | turning raw recordings into a transcript and a clone sample |
| `persona/` | personality files (the real ones stay out of git) |

---

## Privacy

This project processes recordings of real people. What is in `.gitignore` is
there deliberately:

- `.env*` — every one of them. A hand-made `.env.yedek` holds real keys too.
- `persona/*` except the example — the pool is built from one person's actual
  speech.
- `efebot.db`, `recordings/`, `sessions/`, `audio/`, `video/` (and their older
  Turkish names) — recordings, transcripts, generated audio.

`demo_panel.py` points the database and every media folder at a temporary
directory, so a demo or a screenshot can never reach into real data.

---

## Development

The screenshots are generated, not taken by hand:

```bash
python demo_panel.py --lang en --port 8766
```

```bash
PANEL_URL=http://127.0.0.1:8766/ python screenshots.py
```

The script asks the panel which language it is in and writes into
`docs/screenshots/<lang>/`.
