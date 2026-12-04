"""Runtime configuration read from environment variables (see .env.example)."""
import os
from pathlib import Path
import re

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


def default_timezone():
    """IANA timezone given to accounts without a stored timezone (existing ones keep theirs)."""
    from zoneinfo import ZoneInfo
    name = os.environ.get('DEUTSCH_BOT_TIMEZONE', '').strip() or 'Europe/Berlin'
    try:
        ZoneInfo(name)
    except Exception:
        raise SystemExit(f'DEUTSCH_BOT_TIMEZONE is not a valid IANA timezone: {name}')
    return name


def whisper_model():
    """faster-whisper model size or name, e.g. small (default), base, medium, large-v3."""
    name = os.environ.get('WHISPER_MODEL', '').strip() or 'small'
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', name):
        raise SystemExit('WHISPER_MODEL must be a model name such as small or medium')
    return name


def whisper_dir(state):
    """One directory per model, so changing WHISPER_MODEL never mixes model files."""
    return Path(state) / 'models' / f'whisper-{whisper_model()}'


def threads(name, default):
    """Positive integer thread count from the environment."""
    value = os.environ.get(name, '').strip()
    if not value:
        return default
    if not value.isascii() or not value.isdigit() or int(value) < 1:
        raise SystemExit(f'{name} must be a positive whole number')
    return int(value)


def validate():
    """Fail fast at startup instead of inside a worker."""
    owner_id()
    default_timezone()
    whisper_model()
    threads('MEDIA_CPU_THREADS', 2)
    threads('VOICE_CPU_THREADS', 4)
