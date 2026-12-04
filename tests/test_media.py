import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tests.folder_test_helper import pick_general
from bot import MultiUserBot, OWNER
from media_bot import MediaManager, MAX_BYTES
from media_pipeline import group_sentences, sentences_from_words


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.api = lambda method, **kw: self.calls.append((method, kw))
        self.state_dir = tempfile.TemporaryDirectory()
        self.media = MediaManager(self.api, self.state_dir.name, start_worker=False)
        self.db = sqlite3.connect(':memory:')
        self.bot = MultiUserBot(self.db, self.api, self.media)
        self.db.execute('INSERT INTO users VALUES (123)')

    def tearDown(self):
        self.db.close()
        self.state_dir.cleanup()

    def message(self, uid=OWNER, **kw):
        for field in ('voice', 'audio', 'video', 'document'):
            if field in kw:
                kw[field].setdefault('duration', 10)
        self.bot.handle({'message': {'from': {'id': uid}, 'chat': {'id': uid, 'type': 'private'}, **kw}})
        pick_general(self.bot.handle, self.db, self.calls, uid) if hasattr(self, 'calls') else None

    def callback(self, uid, data):
        self.bot.handle({'callback_query': {'id': 'cb', 'from': {'id': uid}, 'message': {'chat': {'id': uid, 'type': 'private'}}, 'data': data}})
        pick_general(self.bot.handle, self.db, self.calls, uid)

    def choose_folder(self, name='General', uid=OWNER):
        """Tap a folder button of the latest 'Choose a folder…' prompt."""
        method, kw = self.calls[-1]
        self.assertEqual(method, 'sendMessage')
        self.assertTrue(kw['text'].startswith('Choose a folder for this'), kw['text'])
        button = next(b for row in kw['reply_markup']['inline_keyboard'] for b in row if b['text'] == name)
        self.bot.handle({'callback_query': {'id': 'pick', 'from': {'id': uid}, 'data': button['callback_data'],
                         'message': {'message_id': 900, 'chat': {'id': uid, 'type': 'private'}}}})

    def test_flow_and_duplicate_selection(self):
        self.message(voice={'file_id': 'audio', 'duration': 10})
        job = self.media.jobs[OWNER]
        nonce = job['nonce']
        self.callback(OWNER, f'media:{nonce}:lang:fa')
        self.callback(OWNER, f'media:{nonce}:count:4')
        self.assertEqual(job['count'], 4)
        self.callback(OWNER, f'media:{nonce}:lang:fa')
        self.assertEqual(self.media.queue.qsize(), 1)
        self.assertEqual(job['language'], 'fa')
        self.message(text='/cancel')
        self.assertTrue(job['cancel'].is_set())

    def test_menu_switch_cancels_waiting_and_running_media(self):
        self.message(video={'file_id': 'waiting', 'duration': 10})
        job = self.media.jobs[OWNER]
        self.message(text='📚 Review')
        self.assertTrue(job['cancel'].is_set())
        self.assertNotIn(OWNER, self.media.jobs)
        self.assertIn('Review All', str(self.calls[-1]))
        self.message(document={'file_id': 'running', 'mime_type': 'video/mp4', 'duration': 0})
        job = self.media.jobs[OWNER]
        self.callback(OWNER, 'menu:add')
        self.assertTrue(job['cancel'].is_set())
        self.assertEqual(self.bot.sessions[OWNER].pending, ('front', ''))

    def test_compact_prompt_deleted_and_single_processing_status(self):
        def api(method, **params):
            self.calls.append((method, params))
            return {'message_id': len(self.calls)}
        self.media.api = api
        self.message(video={'file_id': 'video'})
        job = self.media.jobs[OWNER]
        self.callback(OWNER, f"media:{job['nonce']}:lang:en")
        prompt_id = job['count_message_id']
        self.assertEqual(self.calls[-1][1]['text'], 'How many phrases per clip?')
        self.assertEqual([b['text'] for b in self.calls[-1][1]['reply_markup']['inline_keyboard'][0]], ['1', '2', '4'])
        self.callback(OWNER, f"media:{job['nonce']}:count:2")
        self.assertIn(('deleteMessage', {'chat_id': OWNER, 'message_id': prompt_id}), self.calls)
        self.assertEqual(self.calls[-1][1]['text'], 'Processing your recording locally…')
        self.assertEqual(job['stage'], 'queued')
        self.callback(OWNER, f"media:{job['nonce']}:count:2")
        self.assertEqual(self.media.queue.qsize(), 1)
        self.assertEqual(sum(p.get('text') == 'Processing your recording locally…' for _, p in self.calls), 1)

    def test_processing_deleted_only_after_first_successful_upload(self):
        import threading
        from unittest.mock import Mock
        for video in (False, True):
            with self.subTest(video=video):
                events = []
                api = Mock(side_effect=lambda method, **kw: events.append(method))
                api.upload.side_effect = lambda *a, **kw: events.append('upload')
                manager = MediaManager(api, self.state_dir.name, start_worker=False)
                job = dict(uid=OWNER, nonce='test', video=video, cancel=threading.Event(),
                           folder=Path(self.state_dir.name), cursor=0, sent=0, processing_message_id=77,
                           groups=[dict(file='clip', start=0, end=1, sentences=[dict(text='Hallo', translation='Hello')])])
                api.upload.side_effect = RuntimeError('upload failed')
                with self.assertRaises(RuntimeError):
                    manager.deliver(job)
                self.assertEqual(job['processing_message_id'], 77)
                self.assertNotIn('deleteMessage', events)
                api.upload.side_effect = lambda *a, **kw: events.append('upload')
                with patch.object(job['cancel'], 'wait', return_value=False):
                    manager.deliver(job)
                self.assertLess(events.index('upload'), events.index('deleteMessage'))
                self.assertEqual(events.count('deleteMessage'), 1)
                self.assertNotIn('processing_message_id', job)

    def test_authorization_and_nonce_isolation(self):
        self.message(uid=555, voice={'file_id': 'secret'})
        self.assertFalse(self.media.jobs)
        self.message(voice={'file_id': 'one'})
        nonce = self.media.jobs[OWNER]['nonce']
        self.message(uid=123, video={'file_id': 'two'})
        self.callback(123, f'media:{nonce}:count:4')
        self.assertEqual(self.media.jobs[123]['stage'], 'language')
        self.message(voice={'file_id': 'replacement'})
        self.callback(OWNER, f'media:{nonce}:count:4')
        self.assertEqual(self.media.jobs[OWNER]['stage'], 'language')

    def test_limits_and_cancel_waiting(self):
        self.message(voice={'file_id': 'large', 'file_size': MAX_BYTES + 1})
        self.assertFalse(self.media.jobs)
        self.message(voice={'file_id': 'ok'})
        self.message(text='/cancel')
        self.assertFalse(self.media.jobs)

    def test_sentence_alignment_and_full_coverage(self):
        pieces = [' Hallo', ' Welt.', ' Wie', ' geht', ' es', ' dir?', ' Gut!', ' Danke.', ' Tschüss.']
        words = [dict(word=w, start=i, end=i+0.8) for i, w in enumerate(pieces)]
        sentences = sentences_from_words(words)
        self.assertEqual(len(sentences), 5)
        self.assertEqual(sentences[0]['end'], 1.8)
        self.assertEqual(sentences[1]['start'], 2)
        for n, sizes in [(1, [1, 1, 1, 1, 1]), (2, [2, 2, 1]), (4, [4, 1])]:
            groups = group_sentences(sentences, n, 12)
            self.assertEqual([len(g['sentences']) for g in groups], sizes)
            self.assertEqual(groups[0]['start'], 0)
            self.assertEqual(groups[-1]['end'], 12)
            self.assertTrue(all(a['end'] == b['start'] for a, b in zip(groups, groups[1:])))

    def test_abbreviations(self):
        words = [dict(word=w, start=i, end=i+0.5) for i, w in enumerate([' Dr.', ' Müller', ' kommt.', ' Das', ' ist', ' gut.'])]
        self.assertEqual(len(sentences_from_words(words)), 2)

    def test_group_validation(self):
        with self.assertRaises(ValueError):
            group_sentences([], 3, 10)

    def test_section_first_and_partial_final(self):
        self.message(video={'file_id': 'long', 'duration': 1505})
        job = self.media.jobs[OWNER]
        self.assertEqual(job['stage'], 'section')
        buttons = self.calls[-1][1]['reply_markup']['inline_keyboard']
        self.assertEqual(len(buttons), 3)
        self.callback(OWNER, f"media:{job['nonce']}:count:2")
        self.assertEqual(job['stage'], 'section')
        self.callback(OWNER, f"media:{job['nonce']}:section:3")
        self.assertEqual(job['stage'], 'section')
        self.callback(OWNER, f"media:{job['nonce']}:section:2")
        self.assertEqual(job['start'], 1200)
        self.assertEqual(job['stage'], 'language')
        self.callback(OWNER, f"media:{job['nonce']}:lang:en")
        self.assertIn('20:00–25:05', job['label'])
        self.callback(OWNER, f"media:{job['nonce']}:count:4")
        self.assertEqual(self.media.queue.get_nowait()['start'], 1200)

    def test_exact_ten_minutes_and_section_pagination(self):
        self.message(video={'file_id': 'ten', 'duration': 600})
        self.assertEqual(self.media.jobs[OWNER]['stage'], 'language')
        self.message(video={'file_id': 'long', 'duration': 7500})
        job = self.media.jobs[OWNER]
        self.callback(OWNER, f"media:{job['nonce']}:page:1")
        buttons = self.calls[-1][1]['reply_markup']['inline_keyboard']
        self.assertEqual(len(buttons), 4)
        self.assertIn('100:00–110:00', buttons[0][0]['text'])
        self.message(text='/cancel')
        self.assertNotIn(OWNER, self.media.jobs)

    def test_unknown_document_duration_queues_probe(self):
        self.message(document={'file_id': 'unknown', 'mime_type': 'video/mp4', 'duration': 0})
        job = self.media.jobs[OWNER]
        self.assertEqual(job['stage'], 'probe')
        self.assertIs(self.media.queue.get_nowait(), job)
        self.message(text='/cancel')
        self.assertTrue(job['cancel'].is_set())

    def test_video_inputs_preserve_video(self):
        for field, media in [('video', {'file_id': 'video', 'duration': 1500}), ('video_note', {'file_id': 'round', 'duration': 40}), ('document', {'file_id': 'document', 'mime_type': 'video/mp4', 'duration': 1500})]:
            self.message(**{field: media})
            job = self.media.jobs[OWNER]
            self.assertTrue(job['video'])
            if job['stage'] == 'section':
                self.callback(OWNER, f"media:{job['nonce']}:section:1")
                self.assertEqual(job['start'], 600)
            self.assertEqual(job['stage'], 'language')
            self.message(text='/cancel')

    def test_thirty_sentences_all_parts_delivered_without_txt(self):
        import json
        import threading
        from unittest.mock import Mock
        words = [dict(word=' Hallo.', start=i * 0.6, end=i * 0.6 + 0.5) for i in range(30)]
        sentences = sentences_from_words(words)
        self.assertEqual(len(sentences), 30)
        for sentence in sentences:
            sentence['translation'] = 'Hello.'
        for count, expected in [(1, 30), (2, 15), (4, 9)]:
            with self.subTest(count=count), tempfile.TemporaryDirectory() as state:
                groups = group_sentences(sentences, count, 20)
                self.assertEqual(len(groups), expected)
                self.assertEqual(sum(len(g['sentences']) for g in groups), 30)
                self.assertEqual(groups[-1]['end'], 20)
                api = Mock()
                manager = MediaManager(api, state, start_worker=False)
                def pipeline(command, **kwargs):
                    folder = Path(command[3])
                    for i, group in enumerate(groups):
                        group['file'] = f'part-{i}.ogg'
                        (folder / group['file']).write_bytes(b'test audio')
                    (folder / 'result.json').write_text(json.dumps(groups))
                    return Mock(poll=Mock(return_value=0), returncode=0)
                cancel = threading.Event()
                job = dict(uid=OWNER, nonce='fixture', count=count, language='en', video=False,
                           file_id='fixture', start=0, cancel=cancel)
                with patch('media_bot.subprocess.Popen', side_effect=pipeline), patch.object(cancel, 'wait', return_value=False):
                    manager.run(job)
                    self.assertEqual(job['sent'], 10)
                    self.assertEqual(job['stage'], 'waiting')
                    self.assertTrue(job['folder'].exists())
                    while job['stage'] == 'waiting':
                        manager.deliver(job)
                    manager.cleanup(job)
                self.assertEqual(api.upload.call_count, expected)
                for i, call in enumerate(api.upload.call_args_list, 1):
                    self.assertFalse(call.kwargs.get('document', False))
                    self.assertFalse(call.kwargs.get('video', False))
                    self.assertIn(f'Part {i}/{expected}', call.kwargs['caption'])
                messages = [c.kwargs['text'] for c in api.call_args_list]
                self.assertEqual(sum(t.count('Hello.') for t in messages), 30)
                self.assertFalse(any(t.startswith('Done:') for t in messages))
                self.assertEqual(job['stage'], 'done')



    def test_exact_ten_phrase_boundaries_and_remainder(self):
        sentences = [dict(text=str(i), start=i, end=i+.8) for i in range(23)]
        groups = group_sentences(sentences, 4, 24)
        self.assertEqual([len(g['sentences']) for g in groups], [4,4,2,4,4,2,3])
        self.assertEqual([s for g in groups for s in g['sentences']], sentences)
        self.assertTrue(all(a['end'] == b['start'] for a,b in zip(groups, groups[1:])))

    def test_flashcard_buttons_private_persistent_and_duplicate_safe(self):
        token = 'test-card'
        self.media.draft(OWNER, token, dict(text='Guten Morgen', translation='Good morning'))
        self.callback(123, 'mediacard:' + token)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 0)
        # It remains available even through a fresh manager instance (restart).
        self.assertEqual(MediaManager(self.api, self.state_dir.name, start_worker=False).draft(OWNER, token), ('Guten Morgen', 'Good morning'))
        self.callback(OWNER, 'mediacard:' + token)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 0)  # folder first
        self.choose_folder('General')
        ident = self.db.execute('SELECT id FROM cards').fetchone()[0]
        self.db.execute('UPDATE schedule SET stage=3,due=123456 WHERE card_id=?', (ident,))
        self.callback(OWNER, 'mediacard:' + token)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT stage,due FROM schedule').fetchone(), (3,123456))

    def test_save_button_silent_edit_persistent_and_preserves_siblings(self):
        token = 'saved-edit'
        self.media.draft(OWNER, token, dict(text='Hallo', translation='Hello'))
        keyboard = [[{'text': '1. Add flashcard', 'callback_data': 'mediacard:' + token}],
                    [{'text': '2. Add flashcard', 'callback_data': 'mediacard:other'}]]
        update = {'callback_query': {'id': 'save', 'from': {'id': OWNER},
                  'message': {'message_id': 77, 'chat': {'id': OWNER, 'type': 'private'},
                              'reply_markup': {'inline_keyboard': keyboard}},
                  'data': 'mediacard:' + token}}
        self.bot.handle(update)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 0)
        self.choose_folder('General')
        self.assertEqual([m for m, _ in self.calls if m == 'sendMessage'].__len__(), 1)  # only the picker
        ident = self.db.execute('SELECT id FROM cards').fetchone()[0]
        method, params = self.calls[-1]
        self.assertEqual(method, 'editMessageReplyMarkup')
        self.assertEqual(params['message_id'], 77)
        changed = params['reply_markup']['inline_keyboard']
        self.assertEqual(changed[0][0], {'text': '✅Card Saved => Edit Card?', 'callback_data': f'edit:{ident}'})
        self.assertEqual(changed[1], keyboard[1])
        self.assertEqual(self.db.execute('SELECT enabled FROM review_settings WHERE user_id=?', (OWNER,)).fetchone(), (1,))
        self.callback(123, f'edit:{ident}')
        self.assertIsNone(self.bot.sessions[123].pending)
        self.callback(OWNER, changed[0][0]['callback_data'])
        button_prompt = self.calls[-1]
        self.message(text=f'/edit {ident}')
        self.assertEqual(self.calls[-1], button_prompt)
        self.assertEqual(self.bot.sessions[OWNER].pending[1][0], ident)
        self.message(text=f'/edit {ident}\nGuten Tag > Good day')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards').fetchone(), ('Guten Tag', 'Good day'))
        # The original save callback must still point at the same card after an edit/restart.
        self.bot = MultiUserBot(self.db, self.api, MediaManager(self.api, self.state_dir.name, start_worker=False))
        self.calls.clear()
        self.bot.handle(update)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 1)
        self.assertFalse(any(method == 'sendMessage' for method, _ in self.calls))
        self.callback(OWNER, f'edit:{ident}')
        self.assertEqual(self.bot.sessions[OWNER].pending[1], (ident, 'Guten Tag', 'Good day'))

    def test_save_duplicate_button_links_existing_card_without_notice(self):
        self.bot.sessions[OWNER].add('Hallo', 'Hello')
        ident = self.db.execute('SELECT id FROM cards').fetchone()[0]
        self.db.execute('UPDATE schedule SET stage=3,due=123456 WHERE card_id=?', (ident,))
        self.media.draft(OWNER, 'duplicate', dict(text='HALLO', translation='Hi'))
        self.calls.clear()
        self.callback(OWNER, 'mediacard:duplicate')
        self.assertFalse(any(method == 'sendMessage' for method, _ in self.calls))
        self.assertEqual(self.db.execute('SELECT card_id FROM media_saved_cards').fetchone(), (ident,))
        self.assertEqual(self.db.execute('SELECT stage,due FROM schedule').fetchone(), (3,123456))

    def test_saved_card_edit_on_video_does_not_restart_media_flow(self):
        ident = self.bot.sessions[OWNER].add('Ich bin heute in der Schule.', 'I am at school today.', silent=True)
        self.calls.clear()
        self.bot.handle({'callback_query': {
            'id': 'edit-video', 'from': {'id': OWNER}, 'data': f'edit:{ident}',
            'message': {'message_id': 77, 'chat': {'id': OWNER, 'type': 'private'},
                        'video': {'file_id': 'lesson-clip', 'duration': 10},
                        'caption': 'Ich bin heute in der Schule.'}}})
        self.assertNotIn(OWNER, self.media.jobs)
        messages = [kw['text'] for method, kw in self.calls if method == 'sendMessage']
        self.assertEqual(messages, ['✏️ Edit card', f'Copy, modify and send back:\n<pre>/edit {ident}\nIch bin heute in der Schule. &gt; I am at school today.</pre>'])
        self.message(text=f'/edit {ident}\nIch bin auch heute in der Schule. > I am also at school today.')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards WHERE id=?', (ident,)).fetchone(),
                         ('Ich bin auch heute in der Schule.', 'I am also at school today.'))

    def test_continue_stale_buttons_and_stop_cleanup(self):
        import threading
        self.message(audio={'file_id': 'one'})
        job = self.media.jobs[OWNER]
        job.update(stage='waiting', cursor=3, temp=tempfile.TemporaryDirectory())
        folder = Path(job['temp'].name)
        self.callback(OWNER, f"media:{job['nonce']}:continue:2")
        self.assertEqual(job['stage'], 'waiting')
        self.callback(OWNER, f"media:{job['nonce']}:continue:3")
        self.callback(OWNER, f"media:{job['nonce']}:continue:3")
        self.assertEqual(self.media.queue.qsize(), 1)
        job['stage'], job['cursor'] = 'waiting', 6
        self.callback(OWNER, f"media:{job['nonce']}:stop:3")
        self.assertIn(OWNER, self.media.jobs)
        self.callback(OWNER, f"media:{job['nonce']}:stop:6")
        self.assertNotIn(OWNER, self.media.jobs)
        self.assertFalse(folder.exists())

    def test_video_only_delivery_with_caption_and_individual_buttons(self):
        import threading
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as state:
            api = Mock()
            manager = MediaManager(api, state, start_worker=False)
            cancel = threading.Event()
            job = dict(uid=OWNER, nonce='fixture', video=True, folder=Path(state),
                       cancel=cancel, cursor=0, sent=0, groups=[dict(file='part.mp4', start=0, end=2,
                       sentences=[dict(text='Hallo', translation='Hello'), dict(text='Danke', translation='Thanks')])])
            with patch.object(cancel, 'wait', return_value=False):
                manager.deliver(job)
            self.assertEqual([c.args[1].suffix for c in api.upload.call_args_list], ['.mp4'])
            upload = api.upload.call_args.kwargs
            self.assertTrue(upload['video'])
            self.assertIn('1. Hallo\nHello', upload['caption'])
            self.assertIn('2. Danke\nThanks', upload['caption'])
            buttons = upload['reply_markup']['inline_keyboard']
            self.assertEqual(len(buttons), 3)
            self.assertEqual([b[0]['text'] for b in buttons], ['🃏 Add flashcard 1 only', '🃏 Add flashcard 2 only', '🎬 Save video only'])
            video_token = buttons[2][0]['callback_data'].removeprefix('mediavid:')
            self.assertEqual(manager.clip(OWNER, video_token), 'Hallo\nHello\n\nDanke\nThanks')
            self.assertIsNone(manager.clip(123, video_token))
            for row, expected in zip(buttons, [('Hallo', 'Hello'), ('Danke', 'Thanks')]):
                token = row[0]['callback_data'].removeprefix('mediacard:')
                self.assertEqual(manager.draft(OWNER, token), expected)
                self.assertIsNone(manager.draft(123, token))
            self.assertFalse(any('Hallo' in c.kwargs.get('text', '') for c in api.call_args_list))
            self.assertEqual(job['stage'], 'done')

    def test_sentence_boundaries_without_leading_word_spaces(self):
        for pieces in [
            ['Hallo.', 'Wie', 'geht', 'es', 'dir?', 'Mir', 'geht', 'es', 'gut.', 'Danke.'],
            [' Hallo.', 'Wie', ' geht', ' es', ' dir?', 'Mir', ' geht', ' es', ' gut.', 'Danke.'],
        ]:
            words = [dict(word=w, start=i, end=i + 0.8) for i, w in enumerate(pieces)]
            sentences = sentences_from_words(words)
            self.assertEqual([s['text'] for s in sentences],
                             ['Hallo.', 'Wie geht es dir?', 'Mir geht es gut.', 'Danke.'])
            groups = group_sentences(sentences, 2, 12)
            self.assertEqual(len(groups), 2)
            self.assertEqual(sentences[1]['start'], 1)
            self.assertEqual(sentences[1]['end'], 4.8)

    def test_complete_sentence_not_split_at_six_words_or_pause(self):
        from media_pipeline import learning_phrases
        tokens = 'Durch die Tür geht es in dein Zimmer. Hier schlafen wir.'.split()
        words = [dict(word=' ' + w, start=i*.5, end=i*.5+.4,
                      segment_start=i in (0, 6)) for i,w in enumerate(tokens)]
        # Even a pause/Whisper boundary inside the prepositional phrase must not split it.
        for w in words[6:]:
            w['start'] += 1.2
            w['end'] += 1.2
        phrases, estimated = learning_phrases(words)
        self.assertFalse(estimated)
        self.assertEqual([p['text'] for p in phrases],
                         ['Durch die Tür geht es in dein Zimmer.', 'Hier schlafen wir.'])
        self.assertEqual(phrases[0]['start'], words[0]['start'])
        self.assertEqual(phrases[0]['end'], words[7]['end'])
        for count in (1, 2, 4):
            groups = group_sentences(phrases, count, words[-1]['end'])
            self.assertEqual(groups[0]['sentences'][0], phrases[0])
            self.assertEqual(groups[-1]['end'], words[-1]['end'])

    def test_unpunctuated_speech_not_split_into_arbitrary_fragments(self):
        from media_pipeline import learning_phrases
        text = 'Durch die Tür geht es in dein Zimmer und dort steht ein Bett'
        for ending in ('', '.'):
            tokens = (text + ending).split()
            words = [dict(word=' '+w, start=i*1.5, end=i*1.5+.3,
                          segment_start=i in (0, 6, 10)) for i,w in enumerate(tokens)]
            phrases, estimated = learning_phrases(words)
            self.assertEqual([p['text'] for p in phrases], [text + ending])
            self.assertEqual(estimated, not bool(ending))

    def test_subordinate_clauses_and_abbreviations_stay_together(self):
        from media_pipeline import learning_phrases
        text = 'Dr. Müller sagt, dass wir morgen in die Schule gehen. Danach essen wir.'
        words = [dict(word=' '+w, start=i*.3, end=(i+1)*.3)
                 for i,w in enumerate(text.split())]
        phrases, estimated = learning_phrases(words)
        self.assertEqual([p['text'] for p in phrases],
                         ['Dr. Müller sagt, dass wir morgen in die Schule gehen.', 'Danach essen wir.'])
        self.assertFalse(estimated)
