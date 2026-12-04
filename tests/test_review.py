import sqlite3
import unittest
from unittest.mock import patch
from tests.folder_test_helper import pick_general
from bot import Bot, MultiUserBot, OWNER
from review import INTERVALS, matches, next_stage

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.calls = []
        self.api = lambda method, **kw: self.calls.append((method,kw))
        self.bot = Bot(self.db,self.api)
        self.bot.add('Ich bin müde', 'I am tired')
    def msg(self,text):
        # Scheduling/voice tests use a normal early-review batch, not random practice.
        if text == '/review':
            self.bot.queue = []
            self.bot.pending = None
            self.bot.status_batches['test'] = self.db.execute('SELECT c.id,s.due,s.stage FROM cards c JOIN schedule s ON c.id=s.card_id WHERE c.user_id=? ORDER BY c.id', (OWNER,)).fetchall()
            self.bot.start_early('test')
            return
        self.bot.handle({'message':{'from':{'id':OWNER},'chat':{'id':OWNER,'type':'private'},'text':text}})
        pick_general(self.bot.handle, self.db, self.calls, OWNER)
    def cb(self,data):
        self.bot.handle({'callback_query':{'id':'q','from':{'id':OWNER},'message':{'chat':{'id':OWNER,'type':'private'}},'data':data}})
    def test_show_answer_bold_english_and_safe_html(self):
        self.bot.api = self.recording_api
        self.db.execute("UPDATE cards SET front=?,back=?", ('🇩🇪 VPN <Test>', '🇬🇧 VPN & settings'))
        self.db.execute('UPDATE schedule SET stage=0')
        self.msg('/review')
        old_ids = [row[0] for row in self.db.execute('SELECT message_id FROM review_messages') if row[0] != self.bot.header_id]
        before = self.db.execute('SELECT * FROM schedule').fetchall()
        call_start = len(self.calls)
        with patch('bot.time.time', return_value=100000):
            self.cb('flip:' + self.bot.nonce)
        message = self.calls[-1][1]
        self.assertEqual(message['parse_mode'], 'HTML')
        self.assertEqual(message['text'], '(ID 1) <b>VPN &amp; settings</b>\n\n❌ No answer\n\n✅ 🇩🇪 🇩🇪 VPN &lt;Test&gt;')
        calls = self.calls[call_start:]
        deleted = next(kw['message_ids'] for method, kw in calls if method == 'deleteMessages')
        self.assertEqual(deleted, old_ids)
        self.assertLess(next(i for i, (method, _) in enumerate(calls) if method == 'deleteMessages'),
                        next(i for i, (method, _) in enumerate(calls) if method == 'sendMessage'))
        self.assertEqual(self.db.execute('SELECT count(*) FROM review_messages').fetchone()[0], 2)  # header stays
        self.assertEqual(self.db.execute('SELECT * FROM schedule').fetchall(), before)

    def test_matching_does_not_hide_meaning_errors(self):
        self.assertTrue(matches(' ICH bin müde! ', 'Ich bin müde.'))
        self.assertTrue(matches('Guten Tag', 'Hallo / Guten Tag'))
        self.assertFalse(matches('Ich bin nicht müde','Ich bin müde'))
        self.assertFalse(matches('Ich bist müde','Ich bin müde'))
        self.assertFalse(matches('Ich bin mude','Ich bin müde'))
        self.assertFalse(matches('','Hallo'))
    def test_full_ladder_and_wrong_two_steps(self):
        for previous in range(-1,6):
            self.assertEqual(next_stage(previous,True),min(previous+1,5))
            self.assertEqual(next_stage(previous,False),max(0,previous-2))
        now=100000
        for stage,interval in enumerate(INTERVALS):
            with patch('bot.time.time',return_value=now):
                self.msg('/review'); self.msg('Ich bin müde'); self.cb('next:'+self.bot.last_grade[0])
            self.assertEqual(self.db.execute('SELECT stage,due FROM schedule').fetchone(),(stage,now+interval))
            now+=interval
        with patch('bot.time.time',return_value=now):
            self.msg('/review'); self.msg('wrong'); self.cb('next:'+self.bot.last_grade[0])
        self.assertEqual(self.db.execute('SELECT stage,due FROM schedule').fetchone(),(3,now+INTERVALS[3]))
    def test_three_ratings_override_verdict_and_preserve_medium(self):
        for answer in ('wrong', 'Ich bin müde', ''):
            for rating in ('correct', 'medium', 'hard'):
                for due in (42, 999999):
                    with self.subTest(answer=answer, rating=rating, due=due):
                        self.db.execute('UPDATE schedule SET stage=3,due=?,notified=12', (due,))
                        with patch('bot.time.time', return_value=1000):
                            self.msg('/review')
                            self.bot.grade(answer)
                            token = self.bot.last_grade[0]
                            buttons = self.calls[-1][1]['reply_markup']['inline_keyboard']
                            self.assertEqual([row[0].get('style') for row in buttons], ['success', 'primary', 'danger'])
                            self.cb(rating+':'+token)
                            expected = {'medium': (3, 1000+1800, 0), 'hard': (1, 1000+INTERVALS[1], 0),
                                        'correct': (4, 1000+INTERVALS[4], 0)}[rating]
                            self.assertEqual(self.db.execute('SELECT stage,due,notified FROM schedule').fetchone(), expected)
                            # Medium/Hard: counted as reviewed this round, due again in 30+ minutes (next review).
                            self.assertEqual(self.bot.reviewed_count, 1)
                            self.assertFalse(self.bot.queue)
                            self.cb('hard:'+token)  # stale token must not change anything
                            self.assertEqual(self.db.execute('SELECT stage,due,notified FROM schedule').fetchone(), expected)
                            self.assertEqual(self.bot.reviewed_count, 1)

    def test_medium_hard_cards_count_as_reviewed_and_return_in_next_review(self):
        for rating in ('medium', 'hard'):
            with self.subTest(rating=rating):
                self.db.execute('UPDATE schedule SET stage=0,due=0')
                self.db.execute("INSERT OR IGNORE INTO cards(id,user_id,front,back,folder_id) SELECT 99,user_id,'Zwei','Two',folder_id FROM cards WHERE id=1")
                self.db.execute('INSERT OR REPLACE INTO schedule VALUES (99,0,0,0)')
                with patch('bot.time.time', return_value=1000):
                    self.msg('/review')
                    self.bot.queue = [1, 99]
                    self.bot.review_total = 2
                    self.bot.reviewed_count = 0
                    self.bot.show()
                    self.bot.grade('wrong')
                    self.cb(rating+':'+self.bot.last_grade[0])
                    # Counted now, not asked again this round, but due again after 30+ minutes.
                    self.assertEqual(self.bot.queue, [99])
                    self.assertEqual(self.bot.reviewed_count, 1)
                    due = self.db.execute('SELECT due FROM schedule WHERE card_id=1').fetchone()[0]
                    self.assertGreaterEqual(due, 1000+1800)
                    self.bot.grade('wrong')
                    self.cb('correct:'+self.bot.last_grade[0])
                    self.assertFalse(self.bot.queue)
                    self.assertEqual(self.bot.reviewed_count, 2)

    def test_pause_and_cancel(self):
        self.msg('/review');self.msg('wrong')
        self.msg('/pause');self.bot.tick(9999999999)
        self.assertFalse(self.bot.queue)
        self.assertEqual(self.db.execute('SELECT enabled FROM review_settings').fetchone()[0],0)
    def test_correct_verdict_once_and_stale(self):
        self.msg('/review');self.msg('wrong')
        token=self.bot.last_grade[0]
        self.cb('accept:'+token)
        row=self.db.execute('SELECT stage,due FROM schedule').fetchone()
        self.cb('accept:'+token)
        self.assertEqual(self.db.execute('SELECT stage,due FROM schedule').fetchone(),row)
    def test_delete_does_not_transfer_schedule_to_new_card(self):
        self.msg('/review');self.msg('wrong');self.msg('/delete 1')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM schedule').fetchone()[0],0)
        self.msg('/add Neu | New');self.msg('/review')
        self.assertTrue(self.bot.queue)
    def test_schedule_isolation(self):
        self.msg('/review');self.msg('wrong')
        self.cb('next:'+self.bot.last_grade[0])
        other=Bot(self.db,self.api,123)
        other.tick(9999999999)
        self.assertFalse(other.queue)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],0)
    def test_voice_routing_confirmation_and_stale_result(self):
        class Voice:
            submitted=[]
            output=[]
            def submit(v,*args): v.submitted.append(args)
            def results(v):
                results=v.output; v.output=[]; return results
        class Media:
            calls=0
            def handle(m,*args): m.calls+=1;return False
        voice,media=Voice(),Media()
        multi=MultiUserBot(self.db,self.api,media,voice)
        self.bot=multi.sessions[OWNER]
        self.msg('/review')
        nonce=self.bot.nonce
        multi.handle({'message':{'from':{'id':OWNER},'chat':{'id':OWNER,'type':'private'},'voice':{'file_id':'test'}}})
        self.assertEqual(media.calls,0)
        self.assertEqual(voice.submitted[0][:2],(OWNER,nonce))
        voice.output=[(OWNER,nonce,'Ich bin nicht müde')];multi.tick()
        self.assertIsNotNone(self.bot.voice_draft)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],-1)
        self.cb('voiceconfirm:'+nonce)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],-1)
        self.cb('next:'+self.bot.last_grade[0])
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],0)
        self.msg('/review')
        fresh_nonce=self.bot.nonce
        self.calls.clear()
        voice.output=[(OWNER,fresh_nonce,'ICH bin müde!'), (OWNER,fresh_nonce,'ICH bin müde!')];multi.tick()
        self.assertIsNone(self.bot.voice_draft)
        self.cb('next:'+self.bot.last_grade[0])
        self.assertFalse(self.bot.queue)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],1)
        self.assertEqual(sum('✅ 🗣️ ICH bin müde!' in kw.get('text','') for _,kw in self.calls),1)
        self.assertFalse(any('Confirm this transcript' in kw.get('text','') for _,kw in self.calls))
        count=len(self.calls)
        voice.output=[(OWNER,nonce,'wrong')];multi.tick()
        self.assertEqual(len(self.calls),count)
    def test_voice_failure_no_penalty_and_retry_invalidates(self):
        self.msg('/review'); nonce=self.bot.nonce
        self.bot.voice_draft='bad recognition'
        self.cb('voiceretry:'+nonce)
        self.cb('voiceconfirm:'+nonce)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],-1)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],-1)
        self.assertTrue(self.bot.queue)

    def test_add_enables_without_prompt_and_duplicate_does_not_reset(self):
        self.assertEqual(self.bot.queue, [])
        self.assertEqual(self.db.execute('SELECT enabled FROM review_settings').fetchone(), (1,))
        self.msg('/review'); self.msg('Ich bin müde'); self.cb('next:'+self.bot.last_grade[0])
        before = self.db.execute('SELECT * FROM schedule').fetchall()
        self.bot.add('Ich bin müde', 'I am tired')
        self.assertEqual(self.db.execute('SELECT * FROM schedule').fetchall(), before)
        self.assertFalse(self.bot.queue)

    def test_manual_review_includes_future_cards_shuffled(self):
        self.bot.add('Hallo', 'Hello')
        self.db.execute('UPDATE schedule SET due=9999999999')
        with patch('bot.random.shuffle', side_effect=lambda q:q.reverse()) as shuffle:
            self.bot.start_random()
        shuffle.assert_called_once()
        self.assertEqual(self.bot.queue, [2,1])

    def test_stop_and_timeout_leave_progress_unchanged(self):
        for command in ('stop', 'timeout'):
            self.msg('/review')
            nonce = self.bot.nonce
            before = self.db.execute('SELECT card_id,stage,due FROM schedule').fetchall()
            if command == 'stop':
                self.msg('/cancel')
                now = __import__('time').time()
            else:
                now = self.bot.deadline
                self.bot.tick(now - .01)
                self.assertTrue(self.bot.queue)
                self.bot.tick(now)
            self.assertFalse(self.bot.queue)
            self.cb('flip:' + nonce)
            self.bot.tick(now + 10)
            self.assertFalse(self.bot.queue)
            self.assertEqual(self.db.execute('SELECT card_id,stage,due FROM schedule').fetchall(), before)

    def headers(self):
        return [kw['text'] for m, kw in self.calls
                if m in ('sendMessage', 'editMessageText') and kw['text'].startswith('📚 Review (')]

    def recording_api(self, method, **kw):
        self.calls.append((method, kw))
        return {'message_id': len(self.calls)} if method == 'sendMessage' else True

    def test_timeout_deletes_only_review_messages_and_preserves_progress(self):
        self.bot.api = self.recording_api
        self.bot.add('Hallo', 'Hello')
        self.msg('/review')
        self.bot.grade(correct=True)
        self.bot.send_review('I heard: test')
        self.msg('/status')
        expected = [r[0] for r in self.db.execute('SELECT message_id FROM review_messages')]
        self.assertEqual(len(expected), 4)  # header, prompt, pending verdict, voice confirmation
        before = self.db.execute('SELECT card_id,stage,due FROM schedule').fetchall()
        deadline = self.bot.deadline
        self.assertFalse(self.bot.expire_review(deadline-.01))
        self.assertTrue(self.bot.expire_review(deadline))
        deletes = [kw for method,kw in self.calls if method == 'deleteMessages']
        self.assertEqual(deletes, [{'chat_id': OWNER, 'message_ids': expected}])
        self.assertIn('Review stopped after five minutes', self.calls[-1][1]['text'])
        self.assertEqual(self.db.execute('SELECT card_id,stage,due FROM schedule').fetchall(), before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM review_messages').fetchone()[0], 0)
        self.assertFalse(self.bot.expire_review(deadline+1))

    def test_cleanup_persists_isolates_users_and_batches(self):
        now = __import__('time').time()
        with self.db:
            self.db.executemany('INSERT INTO review_messages VALUES (?,?,?)',
                               [(OWNER,i,now) for i in range(1,106)] + [(123,1,now), (OWNER,999,now-48*3600)])
        restarted = Bot(self.db, self.recording_api)
        restarted.clear_review_messages(now)
        batches = [kw for method,kw in self.calls if method == 'deleteMessages']
        self.assertEqual([len(b['message_ids']) for b in batches], [100,5])
        self.assertTrue(all(b['chat_id'] == OWNER for b in batches))
        self.assertEqual(self.db.execute('SELECT user_id,message_id FROM review_messages').fetchall(), [(123,1)])

    def test_delete_failure_still_stops_and_keeps_ids_for_retry(self):
        self.bot.api = self.recording_api
        self.msg('/review')
        def failed_delete(method, **kw):
            if method == 'deleteMessages':
                raise RuntimeError('temporary failure')
            return self.recording_api(method, **kw)
        self.bot.api = failed_delete
        self.assertTrue(self.bot.expire_review(self.bot.deadline))
        self.assertFalse(self.bot.queue)
        self.assertIn('Review stopped', self.calls[-1][1]['text'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM review_messages').fetchone()[0], 2)
        self.bot.api = self.recording_api
        self.bot.clear_review_messages(__import__('time').time())
        self.assertEqual(self.db.execute('SELECT count(*) FROM review_messages').fetchone()[0], 0)

    def test_verdict_waits_then_saves_cleans_and_advances(self):
        for action, expected_stage in [('accept', 4), ('next', 1)]:
            with self.subTest(action=action):
                self.bot.api = self.recording_api
                self.bot.add('Hallo', 'Hello')
                self.db.execute('UPDATE schedule SET stage=3,due=42 WHERE card_id=1')
                self.bot.queue = [1, 2]
                with patch('bot.time.time', return_value=1000):
                    self.bot.show()
                    self.bot.voice_draft = 'wrong transcript'
                    self.cb('voiceconfirm:' + self.bot.nonce)
                token = self.bot.last_grade[0]
                self.assertEqual(self.bot.queue, [1, 2])
                self.assertEqual(self.db.execute('SELECT stage,due FROM schedule WHERE card_id=1').fetchone(), (3, 42))
                buttons = self.calls[-1][1]['reply_markup']['inline_keyboard']
                self.assertEqual([row[0]['text'] for row in buttons], ['🟢 Easy', '🔵 Medium', '🔴 Hard'])
                old_ids = [r[0] for r in self.db.execute('SELECT message_id FROM review_messages')]
                self.calls.clear()
                with patch('bot.time.time', return_value=1100):
                    self.cb(action + ':' + token)
                self.assertEqual(self.db.execute('SELECT stage,due FROM schedule WHERE card_id=1').fetchone(), (expected_stage, 1100 + INTERVALS[expected_stage]))
                self.assertEqual(self.bot.queue, [2])
                deletion = next(i for i, (method, _) in enumerate(self.calls) if method == 'deleteMessages')
                prompt = next(i for i, (method, kw) in enumerate(self.calls) if method == 'editMessageText' and kw['text'].startswith('📚 Review ('))
                self.assertLess(deletion, prompt)
                self.assertEqual(set(self.calls[deletion][1]['message_ids']), set(old_ids) - {self.bot.header_id})
                before = self.db.execute('SELECT * FROM schedule').fetchall()
                with patch('bot.time.time', return_value=1101):
                    self.cb(action + ':' + token)
                self.assertEqual(self.db.execute('SELECT * FROM schedule').fetchall(), before)
                self.assertEqual(self.bot.queue, [2])

    def test_answer_and_listening_cleanup_for_both_choices(self):
        from voice_review import VoiceAnswers
        for choice in ('correct', 'medium', 'hard'):
            with self.subTest(choice=choice):
                self.calls.clear()
                with patch('voice_review.threading.Thread'):
                    voice = VoiceAnswers(self.recording_api, '/unused')
                multi = MultiUserBot(self.db, self.recording_api, voice=voice)
                self.bot = multi.sessions[OWNER]
                self.msg('/review')
                def incoming(ident, **fields):
                    multi.handle({'message': {'message_id': ident, 'from': {'id': OWNER},
                        'chat': {'id': OWNER, 'type': 'private'}, **fields}})
                incoming(900, text='/status')  # unrelated command must remain
                incoming(901, voice={'file_id': 'test', 'duration': 2})
                listening_id = len(self.calls)
                self.assertEqual(self.calls[-1][1]['text'], 'Listening to your German answer…')
                incoming(902, text='wrong answer')
                expected = {r[0] for r in self.db.execute('SELECT message_id FROM review_messages WHERE user_id=?', (OWNER,))}
                self.assertTrue({901, 902, listening_id}.issubset(expected))
                self.assertNotIn(900, expected)
                self.assertIn(self.bot.header_id, expected)
                self.assertFalse(any(method == 'deleteMessages' for method, _ in self.calls))
                self.cb(choice + ':' + self.bot.last_grade[0])
                deleted = {ident for method, kw in self.calls if method == 'deleteMessages' for ident in kw['message_ids']}
                self.assertEqual(deleted, expected)
                # Every rating counts the card as reviewed; Medium/Hard only come due again sooner.
                self.assertEqual(bool(self.bot.queue), False)

    def test_voice_check_removes_only_notices_before_verdict(self):
        from voice_review import VoiceAnswers
        for answer in ('Ich werde ihm anrufen.', 'Ich bin müde'):
            with self.subTest(answer=answer):
                self.calls.clear()
                with patch('voice_review.threading.Thread'):
                    voice = VoiceAnswers(self.recording_api, '/unused')
                multi = MultiUserBot(self.db, self.recording_api, voice=voice)
                self.bot = multi.sessions[OWNER]
                self.msg('/review')
                prompt_id = len(self.calls)
                nonce = self.bot.nonce
                before = self.db.execute('SELECT * FROM schedule').fetchall()
                multi.handle({'message': {'message_id': 901, 'from': {'id': OWNER},
                    'chat': {'id': OWNER, 'type': 'private'},
                    'voice': {'file_id': 'test', 'duration': 2}}})
                notices = {len(self.calls)}
                with patch.object(voice, 'results', return_value=[(OWNER, nonce, answer)]):
                    multi.tick()
                if answer != 'Ich bin müde':
                    edits = [kw for m, kw in self.calls if m == 'editMessageText']
                    self.assertEqual(len(edits), 1)
                    self.assertEqual(edits[0]['message_id'], prompt_id)
                    self.assertTrue(edits[0]['text'].endswith('\n\n🗣️ ' + answer))
                    self.assertEqual([[b['text'] for b in row] for row in edits[0]['reply_markup']['inline_keyboard']], [['Show answer']])
                    self.assertFalse(any('Confirm this transcript' in kw.get('text', '') for _, kw in self.calls))
                    deleted = {i for m, kw in self.calls if m == 'deleteMessages' for i in kw['message_ids']}
                    self.assertEqual(deleted, notices)
                    self.cb('flip:' + nonce)
                    deleted = {i for m, kw in self.calls if m == 'deleteMessages' for i in kw['message_ids']}
                    self.assertTrue({prompt_id, 901}.issubset(deleted))
                else:
                    deleted = {i for m, kw in self.calls if m == 'deleteMessages' for i in kw['message_ids']}
                    self.assertEqual(deleted, notices)
                    remaining = {r[0] for r in self.db.execute('SELECT message_id FROM review_messages')}
                    self.assertTrue({prompt_id, 901}.issubset(remaining))
                verdict = self.calls[-1][1]['text']
                shown = answer if answer == 'Ich bin müde' else 'Ich <s>werde</s> <s>ihm</s> <s>anrufen</s>. <b>(bin müde)</b>'
                prefix = '✅ ' if answer == 'Ich bin müde' else '❌ '
                self.assertEqual(verdict, '(ID 1) <b>I am tired</b>\n\n' + prefix + '🗣️ ' + shown + '\n\n✅ 🇩🇪 Ich bin müde')
                self.assertEqual(self.db.execute('SELECT * FROM schedule').fetchall(), before)
                call_count = len(self.calls)
                self.cb('flip:' + nonce)
                self.assertFalse(any(m == 'sendMessage' for m, _ in self.calls[call_count:]))
                self.msg('/cancel')

    def test_mark_answer_shows_inline_corrections(self):
        from review import mark_answer
        self.assertEqual(mark_answer('Ich kann meine Reisenpass nicht finden. Ich bin schon in meiner Jacke und auf in dem Hotelzimmer gesucht.',
                                     '🇩🇪 Ich kann meinen Reisepass nicht finden! Ich habe schon in meiner Jacke und in dem Hotelzimmer gesucht.'),
                         'Ich kann meine<b><u>(n)</u></b> <s>Reisenpass</s> <b>(Reisepass)</b> nicht finden. '
                         'Ich <s>bin</s> <b>(habe)</b> schon in meiner Jacke und <s>auf</s> in dem Hotelzimmer gesucht.')
        self.assertEqual(mark_answer('Ich müde', 'Ich bin müde / Ich bin sehr müde'), 'Ich <b>(bin)</b> müde')

    def test_summary_counts_committed_cards_and_completion(self):
        self.bot.api = self.recording_api
        self.bot.add('Hallo', 'Hello')
        self.msg('/review')
        self.assertEqual(self.headers(), ['📚 Review (1/2)'])
        self.assertEqual([kw['text'] for m, kw in self.calls if m == 'sendMessage'][-1], '🇬🇧 <b><i>I am tired</i></b>')
        self.bot.grade(answer='wrong', correct=False)
        self.assertIn('Reviewed: 0 cards', self.bot.review_summary())
        token = self.bot.last_grade[0]
        self.cb('accept:'+token)
        self.cb('accept:'+token)
        # One header message, edited in place (never deleted or re-sent mid-review).
        self.assertEqual(self.headers(), ['📚 Review (1/2)', '📚 Review (2/2)'])
        self.assertEqual([kw['text'] for m, kw in self.calls if m == 'sendMessage'][-1], '🇬🇧 <b><i>Hello</i></b>')
        self.assertIn('Reviewed: 1 cards', self.bot.review_summary())
        self.assertIn('Remaining: 1 cards', self.bot.review_summary())
        self.bot.grade(correct=False)
        self.cb('next:'+self.bot.last_grade[0])
        summary = self.calls[-1][1]['text']
        self.assertIn('Review complete!', summary)
        self.assertIn('Reviewed: 2 cards', summary)
        self.assertNotIn('Remaining:', summary)
        self.assertEqual(self.db.execute('SELECT count(*) FROM review_messages').fetchone()[0], 0)
        self.assertFalse(any('Next review:' in kw.get('text', '') for _, kw in self.calls))
        self.calls.clear()
        self.msg('/review')
        self.assertEqual(self.headers(), ['📚 Review (1/2)'])
        self.assertEqual([kw['text'] for m, kw in self.calls if m == 'sendMessage'][-1], '🇬🇧 <b><i>I am tired</i></b>')

    def test_summary_on_timeout_and_manual_stop_keeps_pending_card(self):
        self.bot.add('Hallo', 'Hello')
        for stop in ('timeout', 'manual'):
            self.msg('/review')
            self.bot.grade(correct=True)
            self.cb('next:'+self.bot.last_grade[0])
            self.bot.grade(correct=True)  # verdict not committed
            before = self.db.execute('SELECT card_id,stage,due FROM schedule').fetchall()
            if stop == 'timeout':
                self.bot.expire_review(self.bot.deadline)
            else:
                self.msg('/cancel')
            summary = self.calls[-1][1]['text']
            self.assertIn('Reviewed: 1 cards', summary)
            self.assertIn('Remaining: 1 cards', summary)
            self.assertEqual(self.db.execute('SELECT card_id,stage,due FROM schedule').fetchall(), before)
            count = len(self.calls)
            self.bot.expire_review(__import__('time').time()+600)
            self.assertEqual(len(self.calls), count)

    def test_deleted_cards_not_counted_as_reviewed_or_remaining(self):
        self.bot.add('Hallo', 'Hello')
        self.msg('/review')
        ident = self.bot.queue[-1]
        # Simulate a card disappearing without issuing a menu-switch command.
        with self.db:
            self.db.execute('DELETE FROM cards WHERE id=?', (ident,))
            self.db.execute('DELETE FROM schedule WHERE card_id=?', (ident,))
        self.assertIn('Remaining: 1 cards', self.bot.review_summary())
        self.bot.grade(correct=True)
        self.cb('next:'+self.bot.last_grade[0])
        self.assertIn('Reviewed: 1 cards', self.calls[-1][1]['text'])
        self.assertNotIn('Remaining:', self.calls[-1][1]['text'])

    def test_new_card_waits_for_next_session(self):
        self.msg('/review')
        nonce = self.bot.nonce
        self.bot.add('Hallo', 'Hello')
        self.assertEqual(self.bot.queue, [1])
        self.assertEqual(self.bot.nonce, nonce)

if __name__=='__main__':unittest.main()
