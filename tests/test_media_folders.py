import json
import sqlite3
import tempfile
import unittest
from bot import MultiUserBot, OWNER
from media_bot import MediaManager


class MediaFolderTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.next_id = 100

        def api(method, **kw):
            self.calls.append((method, kw))
            self.next_id += 1
            return {'message_id': self.next_id}
        self.api = api
        self.state_dir = tempfile.TemporaryDirectory()
        self.media = MediaManager(api, self.state_dir.name, start_worker=False)
        self.db = sqlite3.connect(':memory:')
        self.bot = MultiUserBot(self.db, api, self.media)
        self.session = self.bot.sessions[OWNER]
        self.verbs = self.db.execute('INSERT INTO folders(user_id,name) VALUES (?,?)', (OWNER, 'Verbs')).lastrowid
        self.vverbs = self.db.execute('INSERT INTO video_folders(user_id,name) VALUES (?,?)', (OWNER, 'Verbs')).lastrowid
        self.media.draft(OWNER, 'card1', dict(text='Ich gehe.', translation='I go.'))
        self.media.clip(OWNER, 'clip1', 'Ich gehe.\nI go.')
        self.keyboard = [[{'text': '🃏 Add flashcard only', 'callback_data': 'mediacard:card1'}],
                         [{'text': '🎬 Save video only', 'callback_data': 'mediavid:clip1'}]]

    def tearDown(self):
        self.db.close()
        self.state_dir.cleanup()

    def tap(self, data, message_id=77, video=True, keyboard=None, uid=OWNER):
        message = {'message_id': message_id, 'chat': {'id': uid, 'type': 'private'}}
        if video:
            message['video'] = {'file_id': 'FILE-1'}
            message['reply_markup'] = {'inline_keyboard': keyboard or self.keyboard}
        self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': uid}, 'data': data, 'message': message}})

    def picker(self):
        method, kw = next((m, k) for m, k in reversed(self.calls) if m == 'sendMessage')
        return kw, {b['text']: b['callback_data'] for row in kw['reply_markup']['inline_keyboard'] for b in row}

    def last_markup(self):
        return [k for m, k in self.calls if m == 'editMessageReplyMarkup' and k['message_id'] == 77][-1]['reply_markup']['inline_keyboard']

    def msg(self, text, uid=OWNER):
        self.bot.handle({'message': {'from': {'id': uid}, 'chat': {'id': uid, 'type': 'private'}, 'text': text}})

    def add_video(self, fid, n, caption=None):
        self.db.execute('INSERT INTO saved_videos(user_id,folder_id,file_id,caption,token) VALUES (?,?,?,?,?)',
                        (OWNER, fid, f'F{n}', caption or f'Satz {n}\nSentence {n}', f't{n}-{fid}'))

    def last_text(self):
        return [k for m, k in self.calls if m in ('sendMessage', 'editMessageText')][-1]

    def keyboard_rows(self):
        return [[b['text'] for b in row] for row in self.last_text()['reply_markup']['keyboard']]

    def inline_texts(self):
        return [b['text'] for row in self.last_text()['reply_markup']['inline_keyboard'] for b in row]

    def test_main_menu_has_my_videos_next_to_my_cards(self):
        self.msg('/menu')
        rows = [[b['text'] for b in row] for row in self.last_text()['reply_markup']['keyboard']]
        self.assertIn(['🗂 My cards', '🎬 My Videos'], rows)

    def test_my_videos_menu_shows_superscript_counts_and_create_button(self):
        self.add_video(self.vverbs, 1)
        self.add_video(self.vverbs, 2)
        self.msg('🎬 My Videos')
        self.assertEqual(self.last_text()['text'], '🎬 My Videos\nChoose a folder.')
        self.assertEqual(self.keyboard_rows(), [['General⁰ᵛ', 'Verbs²ᵛ'], ['➕ Create video folder'], ['⬅️ Main menu']])
        self.msg('⬅️ Main menu')
        self.assertEqual(self.last_text()['text'], '🏠 Start')

    def test_my_cards_menu_has_no_videos(self):
        self.add_video(self.vverbs, 1)
        self.msg('🗂 My cards')
        self.assertEqual(self.keyboard_rows(), [['All⁰', 'General⁰'], ['Verbs⁰'], ['➕ Create new folder'], ['⬅️ Main menu']])
        self.msg('Verbs')
        self.assertEqual(self.last_text()['text'], '🗂 My cards / Verbs\n🃏 0 flashcards')

    def test_create_video_folder(self):
        self.msg('🎬 My Videos')
        self.msg('➕ Create video folder')
        self.assertIn('video folder', self.last_text()['text'])
        self.msg('Songs')
        self.assertEqual(self.db.execute("SELECT count(*) FROM video_folders WHERE name='Songs'").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM folders WHERE name='Songs'").fetchone()[0], 0)
        self.assertIn('Songs⁰ᵛ', [b for row in self.keyboard_rows() for b in row])
        self.msg('➕ Create video folder')
        self.msg('songs')
        self.assertIn('already exists', self.last_text()['text'])
        self.msg('/cancel')
        self.assertEqual(self.db.execute('SELECT count(*) FROM video_folders').fetchone()[0], 3)

    def test_open_video_folder_shows_count_and_show_rename_delete(self):
        for n in range(3):
            self.add_video(self.vverbs, n)
        self.msg('Verbs³ᵛ')
        kw = self.last_text()
        self.assertEqual(kw['text'], '🎬 My Videos / Verbs\n🎬 3 videos')
        self.assertEqual(self.inline_texts(), ['👁 Show', '🎲 Practise', '✏️ Rename', '🗑 Delete'])
        self.msg('General⁰ᵛ')
        self.assertEqual(self.last_text()['text'], '🎬 My Videos / General\n🎬 0 videos')
        self.assertEqual(self.inline_texts(), ['👁 Show'])   # the default folder is fixed

    def test_show_pages_videos_five_at_a_time(self):
        for n in range(7):
            self.add_video(self.vverbs, n)
        self.calls.clear()
        self.tap(f'vshow:{self.vverbs}:0', video=False)
        sent = [k for m, k in self.calls if m == 'sendVideo']
        self.assertEqual([k['video'] for k in sent], ['F0', 'F1', 'F2', 'F3', 'F4'])
        self.assertIn('Satz 0', sent[0]['caption'])
        nav = [k for m, k in self.calls if m == 'sendMessage'][-1]
        self.assertIn('videos 1–5 of 7', nav['text'])
        self.assertEqual([b['text'] for row in nav['reply_markup']['inline_keyboard'] for b in row], ['Next →', '⬅️ Folder'])
        self.calls.clear()
        self.tap(f'vshow:{self.vverbs}:1', video=False)
        self.assertEqual([k['video'] for m, k in self.calls if m == 'sendVideo'], ['F5', 'F6'])
        nav = [k for m, k in self.calls if m == 'sendMessage'][-1]
        self.assertIn('videos 6–7 of 7', nav['text'])
        self.assertEqual([b['text'] for row in nav['reply_markup']['inline_keyboard'] for b in row], ['← Back', '⬅️ Folder'])
        self.assertTrue(any(m == 'deleteMessages' for m, _ in self.calls))
        self.calls.clear()
        self.session.video_list_ids = [900, 901]
        self.tap(f'vopen:{self.vverbs}', message_id=901, video=False)
        self.assertTrue(any(m == 'deleteMessages' and k['message_ids'] == [900, 901] for m, k in self.calls))
        self.assertEqual(self.last_text()['text'], '🎬 My Videos / Verbs\n🎬 7 videos')

    def test_show_videos_in_empty_folder(self):
        self.tap(f'vshow:{self.vverbs}:0', video=False)
        self.assertIn('No saved videos here.', self.calls[-1][1]['text'])

    def test_rename_video_folder(self):
        self.add_video(self.vverbs, 1)
        self.tap(f'vfren:{self.vverbs}', video=False)
        self.msg('General')
        self.assertIn('already exists', self.last_text()['text'])
        self.msg('Grammar')
        self.assertEqual(self.db.execute('SELECT name FROM video_folders WHERE id=?', (self.vverbs,)).fetchone(), ('Grammar',))
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos WHERE folder_id=?', (self.vverbs,)).fetchone()[0], 1)
        self.assertIn('Grammar¹ᵛ', [b for row in self.keyboard_rows() for b in row])
        self.tap(f'vfren:{self.session.video_general_id()}', video=False)   # General cannot be renamed
        self.assertIsNone(self.session.pending)

    def test_delete_video_folder_needs_confirmation_and_keeps_cards(self):
        self.add_video(self.vverbs, 1)
        self.add_video(self.vverbs, 2)
        self.db.execute('INSERT INTO cards(user_id,front,back,folder_id) VALUES (?,?,?,?)', (OWNER, 'Hallo', 'Hello', self.verbs))
        self.tap(f'vfdel:{self.vverbs}', video=False)
        self.assertIn('and its 2 videos?', self.last_text()['text'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 2)
        self.tap(f'vfdelyes:{self.vverbs}', video=False)
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM video_folders WHERE id=?', (self.vverbs,)).fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 1)
        self.assertIn('deleted', self.last_text()['text'])
        self.tap(f'vfdelyes:{self.session.video_general_id()}', video=False)   # General cannot be deleted
        self.assertEqual(self.db.execute("SELECT count(*) FROM video_folders WHERE name='General'").fetchone()[0], 1)

    def test_save_video_only_lists_video_folders_and_keeps_it_out_of_cards(self):
        self.tap('mediavid:clip1')
        kw, buttons = self.picker()
        self.assertEqual(kw['text'], 'Choose a My Videos folder for this video:')
        self.assertEqual(list(buttons), ['General', 'Verbs', '➕ Create video folder'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 0)
        self.tap(buttons['Verbs'], message_id=500, video=False)
        self.assertEqual(self.db.execute('SELECT folder_id,file_id,caption FROM saved_videos').fetchone(),
                         (self.vverbs, 'FILE-1', 'Ich gehe.\nI go.'))
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 0)
        self.assertEqual(self.last_markup()[1][0], {'text': '✅ Video saved', 'callback_data': 'vsaved:clip1'})
        self.assertEqual(self.last_markup()[0], self.keyboard[0])
        self.assertTrue(any(m == 'deleteMessage' for m, _ in self.calls))  # picker removed
        self.tap('mediavid:clip1')  # repeat taps do not ask again
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 1)

    def test_flashcard_only_asks_card_folder_and_card_and_video_buttons_both_survive(self):
        self.tap('mediacard:card1')
        self.assertEqual(self.db.execute('SELECT count(*) FROM cards').fetchone()[0], 0)
        kw, buttons = self.picker()
        self.assertEqual(kw['text'], 'Choose a folder for this flashcard:')
        self.assertIn('➕ Create new folder', buttons)
        self.tap('mediavid:clip1')   # second pick while the first is pending
        _, vbuttons = self.picker()
        self.tap(buttons['Verbs'], message_id=500, video=False)
        self.assertEqual(self.db.execute('SELECT folder_id FROM cards').fetchone(), (self.verbs,))
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 0)
        self.tap(vbuttons['General'], message_id=501, video=False)
        self.assertEqual(self.db.execute('SELECT folder_id FROM saved_videos').fetchone(), (self.session.video_general_id(),))
        final = self.last_markup()
        self.assertEqual(final[0][0]['text'], '✅Card Saved => Edit Card?')
        self.assertEqual(final[1][0]['text'], '✅ Video saved')

    def test_new_video_folder_from_picker(self):
        self.tap('mediavid:clip1')
        _, buttons = self.picker()
        self.tap(buttons['➕ Create video folder'], message_id=500, video=False)
        self.msg('Songs')
        fid = self.db.execute("SELECT id FROM video_folders WHERE name='Songs'").fetchone()[0]
        self.assertEqual(self.db.execute('SELECT folder_id FROM saved_videos').fetchone(), (fid,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM folders WHERE name='Songs'").fetchone()[0], 0)

    def test_stale_or_foreign_choice_is_rejected(self):
        self.tap('mediavid:clip1')
        _, buttons = self.picker()
        self.db.execute('INSERT INTO users VALUES (123)')
        self.tap(buttons['Verbs'], message_id=500, video=False, uid=123)
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 0)
        self.tap('mcf:nothing:v:%d' % self.vverbs, video=False)
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 0)
        self.tap('mcf:clip1:v:999', video=False)   # unknown video folder
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 0)

    def test_practise_shows_video_then_caption_then_next(self):
        for n, (token, cap) in enumerate([('a', 'Eins\nOne'), ('b', 'Zwei\nTwo')]):
            self.db.execute('INSERT INTO saved_videos(user_id,folder_id,file_id,caption,token) VALUES (?,?,?,?,?)',
                            (OWNER, self.vverbs, f'F{n}', cap, token))
        self.tap(f'foldvid:{self.vverbs}', video=False)
        first = [k for m, k in self.calls if m == 'sendVideo'][-1]
        self.assertEqual(first['caption'], '🎬 1/2')           # video alone, no German/English yet
        nonce = first['reply_markup']['inline_keyboard'][0][0]['callback_data']
        self.tap(nonce, video=False)
        edit = [k for m, k in self.calls if m == 'editMessageCaption'][-1]
        self.assertTrue(edit['caption'].startswith('🎬 1/2\n\n'))
        self.assertRegex(edit['caption'], r'(Eins\nOne|Zwei\nTwo)')
        self.assertEqual(edit['reply_markup']['inline_keyboard'][0][0]['text'], 'Next video ▶')
        self.tap(nonce, video=False)
        second = [k for m, k in self.calls if m == 'sendVideo'][-1]
        self.assertEqual(second['caption'], '🎬 2/2')
        self.tap(nonce, video=False)
        edit = [k for m, k in self.calls if m == 'editMessageCaption'][-1]
        self.assertEqual(edit['reply_markup']['inline_keyboard'][0][0]['text'], '✅ Finish')
        self.tap(nonce, video=False)
        self.assertEqual([k for m, k in self.calls if m == 'sendMessage'][-1]['text'], '🎬 Video review finished.')
        self.tap(nonce, video=False)
        self.assertIn('no longer current', [k for m, k in self.calls if m == 'sendMessage'][-1]['text'])

    def test_review_folders_are_cards_only(self):
        self.add_video(self.vverbs, 1)
        self.db.execute('INSERT INTO cards(user_id,front,back,folder_id) VALUES (?,?,?,?)', (OWNER, 'Hallo', 'Hello', self.verbs))
        self.db.execute('INSERT INTO schedule VALUES ((SELECT id FROM cards),-1,0,0)')
        self.session.review_status()
        token = next(iter(self.session.status_batches))
        self.tap('folders:' + token, video=False)
        self.assertNotIn('🎬', str(self.last_text()['reply_markup']))
        self.tap(f'foldrev:{self.verbs}', video=False)
        self.assertTrue(self.session.queue)

    def test_deleting_a_card_folder_leaves_videos_alone(self):
        self.add_video(self.vverbs, 1)
        self.tap(f'folderdelyes:{self.verbs}', video=False)
        self.assertEqual(self.db.execute('SELECT count(*) FROM saved_videos').fetchone()[0], 1)

    def test_existing_videos_move_into_my_videos_once(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE folders(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL)')
        db.execute('CREATE TABLE saved_videos(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, folder_id INTEGER NOT NULL, file_id TEXT NOT NULL, caption TEXT NOT NULL, token TEXT NOT NULL, UNIQUE(user_id,token))')
        db.execute("INSERT INTO folders VALUES (7, ?, 'Old')", (OWNER,))
        db.execute("INSERT INTO saved_videos VALUES (1, ?, 7, 'F', 'c', 't1')", (OWNER,))
        db.execute("INSERT INTO saved_videos VALUES (2, ?, 7, 'G', 'c', 't2')", (OWNER,))
        MultiUserBot(db, self.api, self.media)
        folders = db.execute('SELECT id,name FROM video_folders WHERE name=?', ('Old',)).fetchall()
        self.assertEqual(len(folders), 1)
        self.assertEqual(db.execute('SELECT DISTINCT folder_id FROM saved_videos').fetchall(), [(folders[0][0],)])
        MultiUserBot(db, self.api, self.media)   # a restart must not duplicate anything
        self.assertEqual(db.execute('SELECT count(*) FROM video_folders WHERE name=?', ('Old',)).fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT DISTINCT folder_id FROM saved_videos').fetchall(), [(folders[0][0],)])

    def test_checking_notice_turns_into_clear_result(self):
        job = {'uid': OWNER, 'check_message_id': 55}
        self.media.finish_check(job, '✅ Recording checked · 1:05 long')
        self.assertEqual(self.calls[-1], ('editMessageText', {'chat_id': OWNER, 'message_id': 55, 'text': '✅ Recording checked · 1:05 long'}))
        self.assertNotIn('check_message_id', job)
        count = len(self.calls)
        self.media.finish_check(job, 'again')
        self.assertEqual(len(self.calls), count)

    def test_checking_message_id_is_remembered(self):
        self.bot.handle({'message': {'from': {'id': OWNER}, 'chat': {'id': OWNER, 'type': 'private'},
                                     'video': {'file_id': 'v', 'duration': 0}}})
        self.assertIsNotNone(self.media.jobs[OWNER].get('check_message_id'))


if __name__ == '__main__':
    unittest.main()
