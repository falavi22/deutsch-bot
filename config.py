"""Runtime configuration read from environment variables (see .env.example)."""
import os
from pathlib import Path

DEFAULT_STATE = Path.home() / '.deutsch-bot'


def state_dir():
    """Private directory for the token file, SQLite databases, models and temp media."""
    return Path(os.environ.get('DEUTSCH_BOT_STATE') or DEFAULT_STATE).expanduser()


def owner_id():
    """Numeric Telegram user ID of the first authorised account; 0 when unset."""
    value = os.environ.get('DEUTSCH_BOT_OWNER_ID', '').strip()
    if not value:
        return 0
    if not value.isascii() or not value.isdigit():
        raise SystemExit('DEUTSCH_BOT_OWNER_ID must be a numeric Telegram user ID')
    return int(value)
