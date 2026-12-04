import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import config
from bot import Bot, OWNER

SETTINGS = ('DEUTSCH_BOT_TIMEZONE', 'WHISPER_MODEL', 'MEDIA_CPU_THREADS', 'VOICE_CPU_THREADS')


class ConfigTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, {})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in SETTINGS:
            os.environ.pop(name, None)

    def test_defaults_match_previous_hardcoded_values(self):
        self.assertEqual(config.default_timezone(), 'Europe/Berlin')
        self.assertEqual(config.whisper_model(), 'small')
        self.assertEqual(config.whisper_dir('/state'), Path('/state/models/whisper-small'))
        self.assertEqual(config.threads('MEDIA_CPU_THREADS', 2), 2)
        self.assertEqual(config.threads('VOICE_CPU_THREADS', 4), 4)
        config.validate()

    def test_overrides(self):
        os.environ.update(DEUTSCH_BOT_TIMEZONE='America/New_York', WHISPER_MODEL='large-v3',
                          MEDIA_CPU_THREADS='3', VOICE_CPU_THREADS='6')
        self.assertEqual(config.default_timezone(), 'America/New_York')
        self.assertEqual(config.whisper_dir('/state'), Path('/state/models/whisper-large-v3'))
        self.assertEqual(config.threads('MEDIA_CPU_THREADS', 2), 3)
        self.assertEqual(config.threads('VOICE_CPU_THREADS', 4), 6)

    def test_invalid_values_stop_startup(self):
        for name, value in [('DEUTSCH_BOT_TIMEZONE', 'Mars/Base'), ('WHISPER_MODEL', '../etc'),
                            ('WHISPER_MODEL', 'a/b'), ('MEDIA_CPU_THREADS', '0'),
                            ('VOICE_CPU_THREADS', 'four')]:
            with self.subTest(name=name, value=value), patch.dict(os.environ, {name: value}):
                with self.assertRaises(SystemExit):
                    config.validate()

    def test_timezone_applies_only_to_accounts_without_one(self):
        db = sqlite3.connect(':memory:')
        bot = Bot(db, lambda method, **kw: {}, OWNER)
        db.execute('INSERT OR REPLACE INTO review_settings VALUES (?,1)', (OWNER,))
        db.execute('INSERT INTO reminders(user_id,timezone) VALUES (?,?)', (OWNER + 1, 'Asia/Tokyo'))
        with patch.dict(os.environ, {'DEUTSCH_BOT_TIMEZONE': 'America/New_York'}):
            bot.tick(1800000000)
            self.assertEqual(str(bot.review_zone()), 'America/New_York')
        rows = dict(db.execute('SELECT user_id,timezone FROM reminders'))
        self.assertEqual(rows, {OWNER: 'America/New_York', OWNER + 1: 'Asia/Tokyo'})


if __name__ == '__main__':
    unittest.main()
