# Deutsch Bot

**A private Telegram bot for learning German, with speech recognition and translation running entirely on your own machine.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Telegram Bot API](https://img.shields.io/badge/Telegram-Bot%20API-26A5E4?logo=telegram&logoColor=white)
![faster-whisper](https://img.shields.io/badge/ASR-faster--whisper-5A5A5A)
![Argos Translate](https://img.shields.io/badge/MT-Argos%20Translate-5A5A5A)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![Unit tests](https://img.shields.io/badge/unit%20tests-154-2EA44F)
![Cloud AI APIs](https://img.shields.io/badge/cloud%20AI%20APIs-none-2EA44F)

Deutsch Bot keeps German flashcards on a spaced-repetition schedule, reminds you
when cards are due, grades typed or spoken answers, and turns German audio and
video into short, sentence-aligned study clips with English or Persian
translations. No cloud AI service or AI API key is needed; the only credential
is a Telegram bot token, and Telegram is the only external service.

## Highlights

| | |
|---|---|
| **Spaced repetition** | Six-step ladder from 3 hours to 10 days, Easy / Medium / Hard grading, hourly reminders in each user's timezone |
| **Voice answers** | Spoken answers transcribed locally with Whisper; strict matching with word-level corrections |
| **Media → lessons** | Upload German voice, audio or video; get clips of 1, 2 or 4 complete sentences with translations, saved as flashcards or videos |
| **Local AI** | faster-whisper, pysbd, Argos Translate and FFmpeg run offline on the CPU |
| **Multi-user** | Invite-only; cards, folders, schedule and timezone kept separate per account |
| **One-command deployment** | `docker compose up --build`; models are downloaded once and kept in a volume |

## Architecture

```
┌────────────┐  HTTPS long polling   ┌──────────────────────────────────┐
│  Telegram  │◄─────────────────────►│  bot.py  polling loop            │
└────────────┘   (outbound only)     │  MultiUserBot: invites, routing  │
                                     │  Bot (per user) ──► SQLite       │
                                     └───────┬──────────────────┬───────┘
                                             │                  │
                              ┌──────────────▼──────┐  ┌────────▼───────────────┐
                              │  Voice answers      │  │  Media lessons         │
                              │  long-lived Whisper │  │  one subprocess / job  │
                              │  worker, stops      │  │  queue of 3, timeouts, │
                              │  after 10 min idle  │  │  /cancel kills it      │
                              └─────────────────────┘  └────────────────────────┘
```

**Media lesson pipeline**

```
German voice / audio / video (≤ 19 MB; longer files: pick a 10-minute section)
   │
   ├─ Whisper ─────── transcript with word timestamps
   ├─ pysbd ───────── complete German sentences (never cut by word count)
   ├─ Argos ───────── German → English, or German → English → Persian
   └─ FFmpeg ──────── Opus audio or H.264/AAC video clips
   │
   ▼
~10 sentences at a time ─► Add flashcard · Save video
```

## Quick start

Requires Docker with Compose and about 3.5 GB of disk.

```sh
git clone https://github.com/falavi22/deutsch-bot.git && cd deutsch-bot
cp .env.example .env        # set DEUTSCH_BOT_OWNER_ID and TELEGRAM_BOT_TOKEN
docker compose up --build -d
docker compose logs -f bot  # "Ready: @your_bot" once started
```

- **Telegram bot token (required):** create a bot with
  [@BotFather](https://t.me/BotFather). No cloud AI API key is needed.
- **Owner ID:** your numeric Telegram user ID. Only this account can use the bot
  until you invite others.
- **First start:** downloads Whisper `small` and two Argos Translate packages
  (about 750 MB) into the `deutsch_bot_data` volume. Later starts reuse them.
- **Internet:** Telegram always needs outbound HTTPS. Recognition, translation
  and clip cutting work offline. No inbound port is opened.
- **Data:** SQLite databases and models live in the volume at `/data`.
  `docker compose down` keeps them; `down -v` deletes them.

## Configuration

Settings are environment variables in `.env`. Invalid values stop the start
with a clear message before anything is downloaded.

| Variable | Default | Purpose |
|---|---|---|
| `DEUTSCH_BOT_OWNER_ID` | required | Owner's numeric Telegram user ID |
| `TELEGRAM_BOT_TOKEN` | required | Bot token, or a `token` file in `/data` |
| `DEUTSCH_BOT_USERNAME` | empty | If set, refuse to start with another bot's token |
| `DEUTSCH_BOT_TIMEZONE` | `Europe/Berlin` | Reminder timezone for new accounts |
| `WHISPER_MODEL` | `small` | Multilingual faster-whisper model, e.g. `base`, `medium` |
| `MEDIA_CPU_THREADS` / `VOICE_CPU_THREADS` | `2` / `4` | Whisper threads for lessons / voice answers |
| `ARGOS_INTRA_THREADS`, `OMP_NUM_THREADS` | `2` | Translation threads |

Changing `WHISPER_MODEL` downloads only the new model at the next start.

## Using the bot

| Command | Action |
|---|---|
| `/add` | Add a card, guided or in bulk: `/add Hallo>Hello; Danke>Thanks;` |
| `/review` | Review due cards, or practise one folder without changing the schedule |
| `/list` | Folders with card counts and due times; rename or delete |
| `/edit [ID]` | Edit a card through a copyable template; search by German text |
| `/videos` | Saved video clips: play, practise, rename, delete |
| `/delete [ID]` · `/menu` · `/help` | Delete with confirmation · button menu · guide |
| `/cancel` · `/pause` · `/skip` | Stop the activity · pause reminders · keep a side while editing |

Outside a review, send German voice, audio or video to start a media lesson.

**Inviting users.** Create a single-use invite valid for 24 hours:

```sh
docker compose exec bot python -c "import secrets,sqlite3,time; t=secrets.token_urlsafe(16); db=sqlite3.connect('/data/cards.sqlite3'); db.execute('INSERT INTO invites VALUES (?,?)',(t,int(time.time())+86400)); db.commit(); print(t)"
```

The invited person opens `https://t.me/<your_bot>?start=<token>`.

## How reviews work

```
3 h ──► 10 h ──► 1 d ──► 3 d ──► 5 d ──► 10 d
Easy: one step up · Medium: same step, again in 30 min · Hard: two steps back
```

- The prompt is the English side; the answer is German, typed or spoken.
- Matching is exact after normalising case, punctuation, spacing and Unicode,
  so wrong articles, endings or negation are not accepted. Alternatives are
  stored as `Hallo / Guten Tag`.
- Reminders run hourly from 07:00 to 22:00 for due cards only. A card not
  started within 24 hours of its first reminder counts as wrong.

## Local AI stack

| Task | Component | Notes |
|---|---|---|
| Speech recognition | faster-whisper `small` | CTranslate2, CPU, int8 |
| Sentence splitting | pysbd | German rules |
| Translation | Argos Translate | de→en, en→fa (Persian via English) |
| Audio / video | FFmpeg (imageio-ffmpeg) | Opus, H.264, AAC |

Answer grading is rule-based, not AI-based.

## Security and privacy

- Private chats only; every update is checked against authorised users;
  invites are single-use and expire.
- Buttons carry one-time tokens; stale or replayed buttons do nothing.
- Bound SQL parameters, HTML-escaped user text, per-user queries.
- FFmpeg reads local files only; size, duration and queue limits; subprocess
  timeouts with process-group kill.
- The running bot logs only exception types, never tokens, URLs or speech; the
  token is removed from the environment before workers start.
- Container runs as a non-root user; no secrets in the image; state files are
  private (`umask 077`). Values in `.env` are visible via `docker inspect`; a
  `token` file in the volume avoids that.

## Testing

```sh
docker compose run --rm bot python -m unittest   # or locally: python -m unittest
```

154 unit tests with in-memory SQLite and a fake Telegram API, no network or
models needed. The Docker deployment was also verified end to end: clean build,
model download and persistence, restart without network, and offline
transcription, translation and clip encoding in a fresh container. Results:
[STATUS.md](STATUS.md#test-results-2026-12-04).

<details>
<summary><b>Running without Docker</b></summary>

Python 3.11+ (tested with 3.12) on Linux or macOS, about 3 GB of disk.

```sh
python3 -m venv ~/.deutsch-bot/venv
~/.deutsch-bot/venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu "$(grep '^torch==' requirements.lock.txt)"
~/.deutsch-bot/venv/bin/pip install -r requirements.lock.txt
cp .env.example .env    # set the owner ID and token
scripts/run.sh
```

`scripts/run.sh` loads `.env`, validates the settings, downloads missing models
(first start only) and starts the bot. State is stored in `~/.deutsch-bot`
unless `DEUTSCH_BOT_STATE` is set; a second instance is refused.
</details>

## Operational notes

- Telegram requires outbound internet access; AI processing runs offline.
- Reviews and media jobs in progress do not survive a restart; cards and
  schedules do. One media job runs at a time, up to three are queued.
- Recognition and translation quality depends on the audio; recognition is not
  pronunciation scoring.

Full list: [STATUS.md](STATUS.md#operational-notes).

## Repository layout

```
app/                  bot source code
├─ bot.py             polling loop, invites, per-user sessions, reviews
├─ review.py          review ladder, answer matching, corrections
├─ media_bot.py       Telegram client, media job queue and delivery
├─ media_pipeline.py  Whisper → pysbd → Argos → FFmpeg (subprocess)
├─ voice_review.py    voice-answer worker
└─ config.py          environment settings and validation
scripts/              run.sh, setup_models.py, docker-entrypoint.sh
tests/                unit tests (154) and test helpers
web/                  standalone browser app
Dockerfile · compose.yaml · requirements*.txt · .env.example
```

| Document | Contents |
|---|---|
| [REASONING.md](REASONING.md) | Engineering decisions, their effects and code locations |
| [STATUS.md](STATUS.md) | Test results and operational notes |
| [CLAUDE.md](CLAUDE.md) | Instructions for AI coding agents |

## Browser app (separate)

`web/` holds a standalone flashcard page without
dependencies: add, edit, search and practise cards, with JSON export and import,
stored in the browser's localStorage. It shares no data with the bot and has no
spaced repetition. Open `web/index.html` directly or serve it with
`python3 -m http.server 8080 --bind 127.0.0.1 -d web`.

## Development

Built with Codex in an OpenClaw environment. The bot depends on neither: it
talks to the Telegram Bot API directly and runs all processing locally.
