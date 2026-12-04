# Agent instructions

## Project
Private, invite-only Telegram bot for learning German: spaced-repetition
flashcards, local voice answers, and audio/video lessons with local
transcription and translation. The browser app in `web/` is separate and shares no data with the bot.

## Context files
Read at the start of every session:
1. README.md – what the bot does, setup, configuration
2. STATUS.md – test results, operational notes
3. REASONING.md – engineering decisions

## Module map
| File | Role |
|---|---|
| `app/bot.py` | Polling loop, `MultiUserBot` (invites, routing), `Bot` (per-user commands, reviews, folders, schema) |
| `app/review.py` | Review ladder, answer matching, correction markup |
| `app/media_bot.py` | Telegram HTTP client, media job queue and delivery |
| `app/media_pipeline.py` | Subprocess: Whisper → pysbd → Argos → FFmpeg clips |
| `app/voice_review.py` | Voice-answer queue and long-lived Whisper child |
| `app/config.py` | All environment settings and their validation |
| `scripts/setup_models.py` | Validates settings; downloads missing models only |
| `scripts/run.sh` | Loads `.env`, runs model setup, starts the bot offline |
| `scripts/docker-entrypoint.sh`, `Dockerfile`, `compose.yaml` | Container setup |
| `tests/` | Unit tests; `tests/__init__.py` puts `app/` on the import path |
| `web/` | Standalone browser app |

## Commands
- Tests: `python -m unittest` from the repository root (needs `pysbd`), or
  `docker compose run --rm bot python -m unittest`
- Run: `docker compose up --build` (needs `.env`), or `scripts/run.sh`

## Rules
- Everything except Telegram runs locally. No cloud or paid AI APIs.
- The bot core stays standard-library only; ML and media packages
  (faster-whisper, argostranslate, pysbd, av) are imported lazily inside workers.
- No personal data in code, tests or docs: IDs, usernames, tokens, names, paths.
  Every setting comes from `app/config.py`.
- Never log exception text, tokens, URLs or user speech.
- SQL: bound parameters only; every query is scoped to the user.
- Escape user text before sending it with `parse_mode='HTML'`.
- Callback data is `prefix:value`; validate numbers (`isdigit`, length) and
  reject stale buttons through their nonce or token.
- Schema changes go into `Bot.__init__` and must be safe to run on every start.
- Every behaviour change gets a test: in-memory SQLite, fake API, no network.

## Permissions
- Without asking: code and tests, STATUS.md, REASONING.md
- Ask first: requirements*, Dockerfile, compose.yaml, .env.example, README.md
- Never: commit, push, rewrite git history, read `.env` or tokens, change
  Docker resources of other projects

## Known pitfalls
- Docker may need `sudo` with a password: give the user the exact command.
- 7 media tests fail without `pysbd` (not a code error).
- Models and the image need several GB of disk.
- Telegram Bot API downloads are limited to 20 MB (the bot uses 19 MB).
- Argos Translate needs spaCy's sentence-model cache; without it, it calls
  `spacy download` (network). `scripts/setup_models.py` builds the cache offline; do not
  import `argostranslate.translate` or `.sbd` there before that step.

## Workflow
1. Read the context files.
2. Propose a short plan and wait for approval.
3. Implement and run the tests.
4. Summarise what was done; update STATUS.md and REASONING.md.
5. Commit only after approval.
