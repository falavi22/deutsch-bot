# Status

## Current state
Working bot, used privately during development, prepared for public release:
configuration through environment variables, Docker Compose deployment, no
personal data in code or history. No licence has been chosen yet.

## Verification scope (2026-12-04)

**Unit tests.** 154 tests pass on Python 3.12, locally and inside the Docker
image with the network disabled. They use in-memory SQLite and a fake Telegram
API.

**Docker** (Docker 29.8.1, Compose 5.5.1, x86-64, 8 CPU cores). Run with a
made-up owner ID and an invalid token, so each online start ended at Telegram's
rejection of the token, as intended.

| Check | Result |
|---|---|
| Clean build | Succeeded; image 2.5 GB, runs as non-root user |
| Unit tests in the image | 154 passed, network disabled |
| Missing owner or token, invalid setting | Clear message, exit 1, nothing downloaded |
| First start | Whisper `small` (464 MB) and Argos de→en, en→fa (287 MB) downloaded into the volume |
| Restart with network disabled | No download; models found |
| Changing `WHISPER_MODEL` | Only the new model downloaded |
| Persistence | Data written by one container read by a new one |
| Image contents | No `.env`, token or secrets in files, environment or build history |
| `docker compose up` without `.env` | Restart policy active; missing-owner message in the logs |

**Offline AI** (fresh container, network disabled, volume read-only, synthetic
13-second espeak-ng recording of six German sentences):

| Check | Result |
|---|---|
| Voice answer | Transcribed; 5 of 6 sentences exact |
| Audio lesson → English, 2 sentences per clip | 3 Ogg clips, lengths match timestamps; all correctly recognised sentences translated correctly |
| Video lesson → Persian, 2 sentences per clip | 3 MP4 clips with audio and video; 4 of 5 recognised sentences translated correctly (one wrong tense) |

**Not verified:** use with a real bot token and real recordings; how messages
and buttons look in Telegram clients; behaviour under load or over long
uptimes. A synthetic voice is not representative of real speech.

## Open points
User-facing limitations are listed in the [README](README.md#limitations).

- No CI; tests are run manually.
- Changing `DEUTSCH_BOT_OWNER_ID` does not revoke the previous owner's access.
- A rejected token or unreachable Telegram at startup ends with a Python
  traceback instead of a short message (no token or URL is printed).
- Timezones of existing accounts can only be changed in the database.
- Deleting a card leaves related rows behind (no foreign keys).
- `bot.py` is a single large module (~1,600 lines).
