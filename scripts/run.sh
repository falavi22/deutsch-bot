#!/bin/sh
# Start the bot: load .env, download missing models once, then run offline.
set -eu
cd "$(dirname "$0")/.."
# Optional local configuration (copy .env.example to .env); never commit .env.
if [ -f .env ]; then
    set -a
    . ./.env
    set +a
fi
umask 077
DEUTSCH_BOT_STATE="${DEUTSCH_BOT_STATE:-$HOME/.deutsch-bot}"
export DEUTSCH_BOT_STATE
export ARGOS_PACKAGES_DIR="$DEUTSCH_BOT_STATE/models/argos"
export ARGOS_DEVICE_TYPE=cpu
export ARGOS_CHUNK_TYPE=SPACY
export ARGOS_INTRA_THREADS="${ARGOS_INTRA_THREADS:-2}"
export ARGOS_COMPUTE_TYPE=int8
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
export HF_HUB_DISABLE_TELEMETRY=1
PYTHON="${DEUTSCH_BOT_PYTHON:-$DEUTSCH_BOT_STATE/venv/bin/python}"
# Checks the settings; needs the internet only for models that are missing.
"$PYTHON" -u scripts/setup_models.py
# Models are local from here on; only Telegram needs the internet.
export HF_HUB_OFFLINE=1
exec "$PYTHON" -u app/bot.py
