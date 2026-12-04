#!/bin/sh
set -eu
cd "$(dirname "$0")"
# Optional local configuration (copy .env.example to .env); never commit .env.
if [ -f .env ]; then
    set -a
    . ./.env
    set +a
fi
DEUTSCH_BOT_STATE="${DEUTSCH_BOT_STATE:-$HOME/.deutsch-bot}"
export DEUTSCH_BOT_STATE
export ARGOS_PACKAGES_DIR="$DEUTSCH_BOT_STATE/models/argos"
export ARGOS_DEVICE_TYPE=cpu
export ARGOS_CHUNK_TYPE=SPACY
export ARGOS_INTRA_THREADS="${ARGOS_INTRA_THREADS:-2}"
export ARGOS_COMPUTE_TYPE=int8
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"
# Models are local; only Telegram needs the internet at runtime.
export HF_HUB_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1
exec "${DEUTSCH_BOT_PYTHON:-$DEUTSCH_BOT_STATE/venv/bin/python}" -u bot.py
