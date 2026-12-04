# Status

## Current state
Working bot, used privately during development and prepared for release:
Docker Compose deployment, configuration through environment variables, no
personal data in code or history.

## Test results (2026-12-04)

### Unit tests
**154 passed** on Python 3.12 with `python -m unittest`: locally, in the
Docker image via `docker compose run --rm bot python -m unittest`, and in the
image with the network disabled (in-memory SQLite, fake Telegram API).

### Docker deployment
Docker 29.8.1, Compose 5.5.1, x86-64; clean build, then re-verified after the
move to the `app/`, `scripts/`, `tests/`, `web/` layout. A test owner ID and an
invalid token were used, so online starts ended at Telegram's rejection of the
token, as intended.

| Check | Result |
|---|---|
| Clean build | ✅ Image 2.5 GB, non-root user; contains only `app/`, `scripts/`, `tests/` and the lock file |
| Unit tests in the image | ✅ 154 passed, network disabled |
| Missing owner or token, invalid setting | ✅ Clear message before any download |
| First start | ✅ Whisper `small` (464 MB) and Argos de→en, en→fa (287 MB) stored in the volume |
| Restart with network disabled | ✅ No download; models and spaCy cache ready offline |
| Changing `WHISPER_MODEL` | ✅ Only the new model downloaded |
| Persistence | ✅ Data written by one container read by a new one |
| Image contents | ✅ No `.env`, token or secrets in files, environment or build history |
| `docker compose up` | ✅ Restart policy and log output as expected |

### Offline AI
Fresh container, network disabled, models read-only; input: a synthetic
13-second German recording (espeak-ng) of six sentences.

| Check | Result |
|---|---|
| Voice answer transcription | ✅ 5 of 6 sentences exact |
| Audio lesson → English | ✅ 3 Ogg clips, lengths match timestamps; recognised sentences translated correctly |
| Video lesson → Persian | ✅ 3 MP4 clips with audio and video; 4 of 5 recognised sentences translated correctly |

### Scope
Live operation with a real bot token, real recordings and Telegram clients was
not part of this verification. Recognition and translation quality varies with
the audio.

## Operational notes
- Telegram needs outbound internet access; all AI processing runs offline.
- Invites are created with a one-line command (see README).
- Review sessions and media jobs in progress do not survive a restart; cards
  and schedules do.
- One media job runs at a time, with up to three queued.
- Values in `.env` are visible via `docker inspect`; a `token` file in the
  volume avoids exposing the token there.
- Changing `DEUTSCH_BOT_OWNER_ID` does not revoke access of the previous owner.
