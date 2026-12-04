#!/bin/sh
# Container start: check settings, download missing models once, start the bot.
# With arguments (e.g. python -m unittest ...) it runs those instead.
set -eu
cd /app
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
python -c 'import config; config.validate()'
umask 077
# Needs the internet only for models that are missing from the volume.
python -u setup_models.py
exec ./run.sh
