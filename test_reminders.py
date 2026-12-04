import sqlite3
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from bot import Bot, OWNER
from review import INTERVALS


def ts(day=4, hour=7, minute=0):
    return datetime(2026,11,day,hour,minute,tzinfo=timezone.utc).timestamp()

class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.calls=[]
        self.api=lambda method,**kw:self.calls.append((method,kw))
        self.bot=Bot(self.db,self.api)
        self.bot.add('Hallo','Hello')
        self.db.execute("INSERT OR REPLACE INTO reminders(user_id,timezone) VALUES (?, 'UTC')", (OWNER,))
        self.db.commit()
        self.calls.clear()
    def start(self, token=None, now=None):
        token=token or self.db.execute('SELECT token FROM reminders WHERE user_id=?',(OWNER,)).fetchone()[0]
        with patch('bot.time.time',return_value=now or ts()):
            self.bot.handle({'callback_query':{'id':'q','from':{'id':OWNER},'message':{'chat':{'id':OWNER,'type':'private'}},'data':'scheduled:'+token}})
    def test_slots_quiet_hours_and_restart(self):
        self.bot.tick(ts(hour=6,minute=59));self.assertEqual(self.calls,[])
        for hour in range(7,23):
            self.bot.tick(ts(hour=hour))
            self.assertFalse(self.bot.queue)
            self.assertEqual(self.calls[-1][1]['text'],'1 cards need review now.')
            count=len(self.calls)
            self.bot=Bot(self.db,self.api)
            self.bot.tick(ts(hour=hour)+10)
            self.assertEqual(len(self.calls),count)
        self.bot.tick(ts(hour=23));self.assertEqual(len(self.calls),16)
        self.assertEqual(self.db.execute('SELECT first_sent FROM review_waiting').fetchone()[0],ts())
    def test_start_only_due_one_by_one_and_stale(self):
        self.bot.add('Danke','Thanks')
        self.bot.add('Morgen','Morning')
        self.db.execute('UPDATE schedule SET due=? WHERE card_id=3',(ts()+99999,));self.db.commit()
        self.bot.tick(ts())
        token=self.db.execute('SELECT token FROM reminders').fetchone()[0]
        self.start(token)
        self.assertEqual(self.bot.queue,[1,2])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM review_waiting').fetchone()[0],0)
        with patch('bot.time.time',return_value=ts()+1):self.bot.grade('Hallo'); self.bot.finish_grade(self.bot.last_grade[0])
        self.assertEqual(self.bot.queue,[2])
        self.start(token,ts()+2);self.assertEqual(self.bot.queue,[2])
    def test_deadline_once_exact_boundary_and_restart(self):
        self.db.execute('UPDATE schedule SET stage=4');self.db.commit()
        self.bot.tick(ts())
        self.bot=Bot(self.db,self.api)
        self.bot.tick(ts(day=5)-1)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],4)
        self.bot.tick(ts(day=5))
        expected=(2,ts(day=5)+INTERVALS[2])
        self.assertEqual(self.db.execute('SELECT stage,due FROM schedule').fetchone(),expected)
        self.bot.tick(ts(day=5)+10)
        self.assertEqual(self.db.execute('SELECT stage,due FROM schedule').fetchone(),expected)
    def test_start_after_deadline_cannot_escape_penalty(self):
        self.bot.tick(ts());self.start(now=ts(day=5))
        self.assertFalse(self.bot.queue)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],0)
    def test_started_session_timeout_is_not_missed_start(self):
        self.bot.tick(ts());self.start()
        self.bot.tick(ts()+301)
        self.assertFalse(self.bot.queue)
        self.bot.tick(ts(day=5))
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],-1)
    def test_timezone(self):
        self.db.execute("INSERT OR REPLACE INTO reminders(user_id,timezone) VALUES (?, 'Europe/Berlin')",(OWNER,));self.db.commit()
        self.bot.tick(ts(hour=5,minute=59));self.assertEqual(self.calls,[])
        self.bot.tick(ts(hour=6));self.assertEqual(len(self.calls),1)
    def test_failed_delivery_does_not_start_deadline(self):
        self.bot.api=lambda *a,**kw: (_ for _ in ()).throw(RuntimeError())
        with self.assertRaises(RuntimeError):self.bot.tick(ts())
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM review_waiting').fetchone()[0],0)
        self.assertIsNone(self.db.execute('SELECT slot FROM reminders').fetchone()[0])
    def test_account_isolation_and_pause(self):
        other=Bot(self.db,self.api,123);other.add('Privat','Private')
        other.tick(ts());self.bot.tick(ts())
        self.bot.handle({'message':{'from':{'id':OWNER},'chat':{'id':OWNER,'type':'private'},'text':'/pause'}})
        self.assertEqual(self.db.execute('SELECT card_id FROM review_waiting').fetchall(),[(2,)])
        self.bot.tick(ts(day=5));other.tick(ts(day=5))
        self.assertEqual(self.db.execute('SELECT stage FROM schedule ORDER BY card_id').fetchall(),[(-1,),(0,)])
    def test_hash_entry_without_semicolons(self):
        self.bot.quick_add('Eins>\nOne\n#\nZwei>\nTwo\n#\nDrei>\nThree')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0],4)
        self.assertFalse(self.bot.queue)

    def test_random_practice_does_not_apply_missed_start(self):
        self.db.execute('UPDATE schedule SET stage=4');self.db.commit()
        self.bot.tick(ts())
        with patch('bot.time.time',return_value=ts(day=5)):
            self.bot.review_status()
            token = next(iter(self.bot.status_batches))
            self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': OWNER}, 'message': {'chat': {'id': OWNER, 'type': 'private'}}, 'data': 'random:'+token}})
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],4)
        self.assertEqual(self.bot.queue,[1])

    def tracked_api(self, method, **kw):
        self.calls.append((method, kw))
        if method == 'sendMessage':
            return {'message_id': len(self.calls)}

    def test_hourly_replacement_fresh_count_restart_and_deadlines(self):
        self.bot.api = self.tracked_api
        self.bot.add('Danke', 'Thanks', silent=True)
        self.db.execute('UPDATE schedule SET due=? WHERE card_id=2', (ts(hour=8),))
        self.db.commit()
        self.bot.tick(ts())
        first = self.calls[-1]
        token = self.db.execute('SELECT token FROM reminders').fetchone()[0]
        self.assertEqual(first[1]['text'], '1 cards need review now.')
        self.bot = Bot(self.db, self.tracked_api)
        self.bot.tick(ts(hour=8)-1)
        self.assertEqual(len(self.calls), 1)
        self.bot.tick(ts(hour=8))
        self.assertEqual(self.calls[-2][1]['text'], '2 cards need review now.')
        self.assertEqual(self.calls[-1], ('deleteMessages', {'chat_id': OWNER, 'message_ids': [1]}))
        self.assertEqual(self.db.execute('SELECT card_id,first_sent FROM review_waiting ORDER BY card_id').fetchall(), [(1, ts()), (2, ts(hour=8))])
        self.start(token, ts(hour=8))
        self.assertFalse(self.bot.queue)
        self.start(now=ts(hour=8))
        self.assertEqual(self.bot.queue, [1, 2])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM reminder_messages').fetchone()[0], 0)

    def test_replacement_failure_keeps_old_reminder_and_slot(self):
        self.bot.api = self.tracked_api
        self.bot.tick(ts())
        old = self.db.execute('SELECT slot,token FROM reminders').fetchone()
        self.bot.api = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError())
        with self.assertRaises(RuntimeError):
            self.bot.tick(ts(hour=8))
        self.assertEqual(self.db.execute('SELECT slot,token FROM reminders').fetchone(), old)
        self.assertEqual(self.db.execute('SELECT message_id FROM reminder_messages').fetchall(), [(1,)])

    def test_deletion_failure_retries_after_restart(self):
        self.bot.api = self.tracked_api
        self.bot.tick(ts())
        def fail_delete(method, **kw):
            if method == 'deleteMessages':
                raise RuntimeError()
            return self.tracked_api(method, **kw)
        self.bot.api = fail_delete
        self.bot.tick(ts(hour=8))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM reminder_messages').fetchone()[0], 2)
        self.bot = Bot(self.db, self.tracked_api)
        self.bot.tick(ts(hour=9))
        self.assertEqual(self.calls[-1][1]['message_ids'], [1, 2])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM reminder_messages').fetchone()[0], 1)

    def test_zero_due_clears_old_reminder(self):
        self.bot.api = self.tracked_api
        self.bot.tick(ts())
        self.db.execute('UPDATE schedule SET due=?', (ts(day=6),))
        self.db.commit()
        self.bot.tick(ts(hour=8))
        self.assertEqual(self.calls[-1][0], 'deleteMessages')
        self.assertIsNone(self.db.execute('SELECT token FROM reminders').fetchone()[0])

    def test_due_format_is_relative_and_card_list(self):
        now = ts(day=6, hour=9)
        with patch('bot.time.time', return_value=now):
            fmt = self.bot.format_due
            self.assertEqual(fmt(now - 5), 'Due now')
            self.assertEqual(fmt(now + 600), 'in less than 1 hour')
            self.assertEqual(fmt(now + 3600), 'in 1 hour')
            self.assertEqual(fmt(now + 8.85*3600), 'in 9 hours')
            self.assertEqual(fmt(now + 20*3600), 'in 20 hours')
            self.assertEqual(fmt(now + 47*3600), 'in 2 days')
            self.assertEqual(fmt(now + 86400), 'in 1 day')
            self.assertEqual(fmt(now + 10*86400), 'in 10 days')
            self.db.execute('UPDATE schedule SET due=?', (now + 2*86400,))
            self.bot.choose_card('list')
        text = self.calls[-1][1]['text']
        self.assertIn('Next due:', text)
        self.assertIn('— in 2 days', text)

    def test_committed_grade_saves_due_without_confirmation(self):
        self.db.execute("UPDATE reminders SET timezone='Europe/Berlin'")
        self.bot.queue = [1]
        with patch('bot.time.time', return_value=ts(day=6,hour=6,minute=28)):
            self.bot.grade('Hallo')
            self.assertNotIn('Next due', self.calls[-1][1]['text'])
            self.assertEqual([row[0]['text'] for row in self.calls[-1][1]['reply_markup']['inline_keyboard']], ['🟢 Easy', '🔵 Medium', '🔴 Hard'])
            self.bot.finish_grade(self.bot.last_grade[0], rating='correct')
        self.assertEqual(self.db.execute('SELECT due FROM schedule').fetchone()[0], ts(day=6,hour=9,minute=28))
        self.assertFalse(any('Next review:' in kw.get('text','') for _, kw in self.calls))
