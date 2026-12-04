import sqlite3
import unittest
from unittest.mock import patch
from bot import Bot, OWNER

class StatusTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.calls = []
        self.bot = Bot(self.db, lambda method, **kw: self.calls.append((method, kw)))
        self.now = 1800000000
        for front in ('Eins', 'Zwei', 'Drei'):
            self.bot.add(front, front+' English')
        self.db.executemany('UPDATE schedule SET due=? WHERE card_id=?', [(self.now-1,1),(self.now+3601,2),(self.now+3610,3)])
        self.db.commit()
    def status(self):
        with patch('bot.time.time', return_value=self.now):
            self.bot.handle({'message':{'from':{'id':OWNER},'chat':{'id':OWNER,'type':'private'},'text':'/review'}})
        return self.calls[-1][1]
    def test_old_status_command_removed(self):
        self.bot.handle({'message': {'from': {'id': OWNER}, 'chat': {'id': OWNER, 'type': 'private'}, 'text': '/status'}})
        self.assertNotIn('reply_markup', self.calls[-1][1])
        self.assertFalse(self.bot.status_batches)

    def test_review_buttons_turn_summary_into_header(self):
        for action in ('early', 'random'):
            with self.subTest(action=action):
                self.bot.cancel_activity()
                def api(method, **kw):
                    self.calls.append((method, kw))
                    if method == 'sendMessage':
                        return {'message_id': len(self.calls)}
                self.bot.api = api
                self.status()
                summary_id = len(self.calls)
                token = next(iter(self.bot.status_batches))
                self.calls.clear()
                self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': OWNER},
                    'message': {'message_id': summary_id, 'chat': {'id': OWNER, 'type': 'private'}},
                    'data': action+':'+token}})
                self.assertTrue(self.bot.queue)
                # The summary itself becomes the "📚 Review (1/N)" header; no new header, no deletion.
                self.assertFalse(any(m == 'deleteMessages' for m, _ in self.calls))
                edit = next(kw for m, kw in self.calls if m == 'editMessageText')
                self.assertEqual(edit['message_id'], summary_id)
                self.assertEqual(edit['text'], '📚 Review (1/%d)' % self.bot.review_total)
                self.assertEqual(edit['reply_markup'], {'inline_keyboard': []})
                sent = [kw['text'] for m, kw in self.calls if m == 'sendMessage']
                self.assertEqual(len(sent), 1)
                self.assertIn('English', sent[0])

    def test_empty_review_keeps_summary(self):
        self.db.execute('UPDATE schedule SET due=?', (self.now+3*86400,))
        self.status()
        token = next(iter(self.bot.status_batches))
        self.calls.clear()
        self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': OWNER},
            'message': {'message_id': 90, 'chat': {'id': OWNER, 'type': 'private'}},
            'data': 'early:'+token}})
        self.assertFalse(self.bot.queue)
        self.assertFalse(any(method == 'deleteMessages' for method, _ in self.calls))

    def test_summary_deletion_failure_keeps_review_and_retries_cleanup(self):
        self.status()
        token = next(iter(self.bot.status_batches))
        def api(method, **kw):
            self.calls.append((method, kw))
            if method == 'deleteMessages':
                raise RuntimeError('Unavailable')
        self.bot.api = api
        self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': OWNER},
            'message': {'message_id': 90, 'chat': {'id': OWNER, 'type': 'private'}},
            'data': 'random:'+token}})
        self.assertTrue(self.bot.queue)
        self.assertEqual(self.db.execute('SELECT message_id FROM review_messages').fetchall(), [(90,)])

    def test_counts_rounding_and_read_only(self):
        before = self.db.execute('SELECT * FROM schedule').fetchall()
        result = self.status()
        self.assertEqual('1 cards due to review until now!', result['text'])
        self.assertEqual(len(result['reply_markup']['inline_keyboard']), 2)
        self.assertEqual(before, self.db.execute('SELECT * FROM schedule').fetchall())
        self.assertFalse(self.bot.queue)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM review_waiting').fetchone()[0],0)
    def test_early_batch_and_schedule_from_answer(self):
        self.db.execute('UPDATE schedule SET due=?', (self.now,))
        self.status()
        token = list(self.bot.status_batches)[0]
        with patch('bot.time.time', return_value=self.now):
            self.bot.start_early(token)
            self.assertEqual(self.bot.queue,[1,2,3])
            self.bot.grade('Eins'); self.bot.finish_grade(self.bot.last_grade[0])
        self.assertEqual(self.db.execute('SELECT stage,due FROM schedule WHERE card_id=1').fetchone(),(0,self.now+10800))
        self.assertEqual(self.bot.queue,[2,3])
        self.bot.start_early(token)
        self.assertEqual(self.bot.queue,[2,3])
    def test_stale_cross_user_and_active_guard(self):
        self.status()
        token = list(self.bot.status_batches)[0]
        other = Bot(self.db,self.bot.api,123)
        other.start_early(token)
        self.assertFalse(other.queue)
        self.bot.pending = ('front','')
        self.bot.start_early(token)
        self.assertFalse(self.bot.queue)
        self.bot.pending = None
        self.db.execute('UPDATE schedule SET due=due+100 WHERE card_id IN (1,2,3)')
        with patch('bot.time.time',return_value=self.now):self.bot.start_early(token)
        self.assertFalse(self.bot.queue)
        self.status()
        old = next(iter(self.bot.status_batches))
        self.status()
        self.bot.start_early(old)
        self.assertFalse(self.bot.queue)
    def test_due_start_clears_only_selected_deadlines(self):
        self.db.executemany('INSERT INTO review_waiting VALUES (?,?)',[(1,self.now-10),(2,self.now-10)])
        self.status()
        token = next(iter(self.bot.status_batches))
        with patch('bot.time.time',return_value=self.now):self.bot.start_early(token)
        self.assertEqual(self.bot.queue,[1])
        self.assertEqual(self.db.execute('SELECT card_id FROM review_waiting').fetchall(),[(2,)])
    def test_empty_paused_and_long_list(self):
        self.db.execute('INSERT OR REPLACE INTO review_settings VALUES (?,0)',(OWNER,))
        self.assertNotIn('Automatic reminders:',self.status()['text'])
        for i in range(12):
            self.bot.add(str(i),str(i))
            self.db.execute('UPDATE schedule SET due=? WHERE card_id=?',(self.now+(i+5)*3600,i+4))
        result=self.status()
        self.assertLessEqual(len(result['reply_markup']['inline_keyboard']),2)
        self.assertNotIn('In ',result['text'])
        self.db.execute('DELETE FROM cards')
        self.assertIn('No cards yet',self.status()['text'])
    def test_expired_deadline_not_bypassed(self):
        self.db.execute('INSERT INTO review_waiting VALUES (?,?)',(1,self.now-86400))
        self.status()
        token=next(iter(self.bot.status_batches))
        with patch('bot.time.time',return_value=self.now):self.bot.start_early(token)
        self.assertEqual(self.bot.queue, [])
        self.assertEqual(self.db.execute('SELECT stage FROM schedule WHERE card_id=1').fetchone()[0],0)

    def test_due_now_includes_exact_boundary_and_excludes_future(self):
        self.db.executemany('UPDATE schedule SET due=? WHERE card_id=?',
                            [(self.now-1,1),(self.now,2),(self.now+0.01,3)])
        result = self.status()
        self.assertEqual(result['text'], '2 cards due to review until now!')
        self.assertEqual([r[0] for r in next(iter(self.bot.status_batches.values()))], [1,2])

    def test_berlin_midnight_boundary(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        self.now = datetime(2026, 11, 4, 23, 30, tzinfo=ZoneInfo('Europe/Berlin')).timestamp()
        self.db.execute("INSERT OR REPLACE INTO reminders(user_id,timezone) VALUES (?, 'Europe/Berlin')", (OWNER,))
        self.db.executemany('UPDATE schedule SET due=? WHERE card_id=?', [(self.now-1,1),(self.now+1799,2),(self.now+1800,3)])
        result = self.status()
        self.assertEqual('1 cards due to review until now!', result['text'])
        self.assertEqual([r[0] for r in list(self.bot.status_batches.values())[0]], [1])

    def test_zero_due_and_random_button(self):
        self.db.execute('UPDATE schedule SET due=?', (self.now+3*86400,))
        result = self.status()
        self.assertIn('you reviewed all cards!', result['text'])
        buttons = result['reply_markup']['inline_keyboard']
        self.assertEqual([r[0]['text'] for r in buttons], ['Review All', 'Review my folders'])
        self.bot.start_early(next(iter(self.bot.status_batches)))
        self.assertEqual(self.calls[-1][1]['text'], 'you reviewed all cards!')
        self.assertFalse(self.bot.queue)

    def test_random_callbacks_preserve_schedule_and_pending_reminders(self):
        self.db.executemany('INSERT INTO review_waiting VALUES (?,?)', [(1,self.now-90000),(2,self.now)])
        self.db.execute('UPDATE schedule SET stage=3,notified=123')
        self.db.execute('INSERT OR REPLACE INTO review_settings VALUES (?,0)', (OWNER,))
        before = self.db.execute('SELECT * FROM schedule').fetchall()
        waiting = self.db.execute('SELECT * FROM review_waiting').fetchall()
        result = self.status()
        data = 'random:'+next(iter(self.bot.status_batches))  # legacy button still works
        def click(data):
            self.bot.handle({'callback_query':{'id':'q','from':{'id':OWNER},'message':{'chat':{'id':OWNER,'type':'private'}},'data':data}})
        with patch('bot.time.time',return_value=self.now):
            click(data)
            self.assertEqual(set(self.bot.queue),{1,2,3})
            for rating in ('next','correct','hard'):
                self.bot.grade('wrong')
                self.assertIn('progress unchanged', self.calls[-1][1]['text'])
                token = self.bot.last_grade[0]
                click(rating+':'+token)
                click(rating+':'+token)
        self.assertFalse(self.bot.queue)
        self.assertEqual(before,self.db.execute('SELECT * FROM schedule').fetchall())
        self.assertEqual(waiting,self.db.execute('SELECT * FROM review_waiting').fetchall())
        self.assertEqual(self.db.execute('SELECT enabled FROM review_settings').fetchone(),(0,))
        click(data)
        self.assertFalse(self.bot.queue)

    def test_random_cancel_timeout_and_scheduled_mode_reset(self):
        for stop in ('cancel','timeout'):
            self.bot.start_random()
            before = self.db.execute('SELECT * FROM schedule').fetchall()
            if stop == 'cancel':
                self.bot.handle({'message':{'from':{'id':OWNER},'chat':{'id':OWNER,'type':'private'},'text':'/cancel'}})
            else:
                self.bot.expire_review(self.bot.deadline)
            self.assertEqual(before,self.db.execute('SELECT * FROM schedule').fetchall())
        self.status()
        with patch('bot.time.time',return_value=self.now):
            self.bot.start_early(next(iter(self.bot.status_batches)))
            self.assertFalse(self.bot.practice)
            self.bot.grade('Eins')
            self.bot.finish_grade(self.bot.last_grade[0],rating='correct')
        self.assertEqual(self.db.execute('SELECT due FROM schedule WHERE card_id=1').fetchone(),(self.now+10800,))

    def test_dst_midnight_uses_calendar_day(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        zone = ZoneInfo('Europe/Berlin')
        for month, day in ((3,29),(10,25)):
            self.now = datetime(2026,month,day,0,0,tzinfo=zone).timestamp()
            midnight = datetime(2026,month,day+1,0,0,tzinfo=zone).timestamp()
            self.db.executemany('UPDATE schedule SET due=? WHERE card_id=?', [(self.now-100,1),(midnight-.1,2),(midnight,3)])
            self.status()
            self.assertEqual([r[0] for r in next(iter(self.bot.status_batches.values()))],[1])
