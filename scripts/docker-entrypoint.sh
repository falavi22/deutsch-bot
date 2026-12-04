#!/bin/sh
# Container start: check the required settings, then scripts/run.sh downloads
# missing models once and starts the bot. With arguments (e.g. python -m
# unittest) it runs those instead.
set -eu
if [ "$#" -gt 0 ]; then
    exec "$@"
fi
if [ -z "${DEUTSCH_BOT_OWNER_ID:-}" ]; then
    echo 'Set DEUTSCH_BOT_OWNER_ID in .env (see .env.example).' >&2
    exit 1
fi
if [ -z "${TELEGRAM_BOT_TOKEN:-}" ] && [ ! -f "$DEUTSCH_BOT_STATE/token" ]; then
    echo 'Set TELEGRAM_BOT_TOKEN in .env, or store the token as /data/token in the volume.' >&2
    exit 1
fi
exec ./scripts/run.sh
