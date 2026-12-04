import sqlite3
import unittest
from bot import Bot, MultiUserBot, OWNER


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.calls = []
        self.bot = MultiUserBot(self.db, lambda method, **kw: self.calls.append((method, kw)))

    def message(self, text, uid=OWNER):
        self.bot.handle({'message': {'from': {'id': uid}, 'chat': {'id': uid, 'type': 'private'}, 'text': text}})

    def tap(self, data, uid=OWNER):
        self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': uid},
            'message': {'chat': {'id': uid, 'type': 'private'}, 'message_id': 1}, 'data': data}})

    def keyboard(self):
        return [[b['text'] for b in row] for row in self.calls[-1][1]['reply_markup']['keyboard']]

    def inline(self):
        return [b for row in self.calls[-1][1]['reply_markup']['inline_keyboard'] for b in row]

    def folder_id(self, name):
        return self.db.execute('SELECT id FROM folders WHERE user_id=? AND name=?', (OWNER, name)).fetchone()[0]

    def test_menu_has_all_general_and_create(self):
        self.message('🗂 My cards')
        self.assertEqual(self.calls[-1][1]['text'], '🗂 My cards\nChoose a folder.')
        self.assertEqual(self.keyboard(), [['All⁰', 'General⁰'], ['➕ Create new folder'], ['⬅️ Main menu']])
        self.assertTrue(self.calls[-1][1]['reply_markup']['is_persistent'])

    def test_existing_cards_move_to_general(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE cards(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, front TEXT NOT NULL, back TEXT NOT NULL, UNIQUE(user_id,front,back))')
        db.execute("INSERT INTO cards VALUES (1,?, 'alt','old')", (OWNER,))
        Bot(db, lambda *a, **k: None)
        self.assertEqual(db.execute('SELECT f.name FROM cards c JOIN folders f ON f.id=c.folder_id').fetchall(), [('General',)])

    def test_add_asks_for_folder_first_and_saves_there(self):
        self.message('/add')
        self.assertEqual(self.calls[-1][1]['text'], 'Which folder should the new card be saved in?')
        self.assertEqual([b['text'] for b in self.inline()], ['General', '➕ Create new folder'])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 0)
        self.tap(f'addfolder:{self.folder_id("General")}')
        self.assertIn('Folder: General', self.calls[-1][1]['text'])
        self.message('Hallo'); self.message('Hello')
        self.assertEqual(self.db.execute('SELECT f.name,c.front FROM cards c JOIN folders f ON f.id=c.folder_id').fetchall(), [('General', 'Hallo')])

    def test_create_folder_from_my_cards_and_browse(self):
        self.message('🗂 My cards')
        self.message('➕ Create new folder')
        self.message('Verbs')
        self.assertEqual(self.keyboard(), [['All⁰', 'General⁰'], ['Verbs⁰'], ['➕ Create new folder'], ['⬅️ Main menu']])
        self.message('/add')
        self.tap(f'addfolder:{self.folder_id("Verbs")}')
        self.message('gehen'); self.message('to go')
        self.message('/add Hallo>Hello;')
        self.tap(f'addfolder:{self.folder_id("General")}')
        self.message('🗂 My cards')
        self.assertEqual(self.keyboard()[:2], [['All²', 'General¹'], ['Verbs¹']])
        self.message('Verbs¹')
        text = self.calls[-1][1]['text']
        self.assertEqual(text.splitlines()[0], '🗂 My cards / Verbs')
        self.assertIn('gehen', text); self.assertNotIn('Hallo', text)
        self.message('General¹')
        self.assertEqual(self.calls[-1][1]['text'].splitlines()[0], '🗂 My cards / General')
        self.assertIn('Hallo', self.calls[-1][1]['text']); self.assertNotIn('gehen', self.calls[-1][1]['text'])
        self.message('All²')
        self.assertEqual(self.calls[-1][1]['text'].splitlines()[0], '🗂 My cards / All')
        self.assertIn('gehen', self.calls[-1][1]['text']); self.assertIn('Hallo', self.calls[-1][1]['text'])

    def test_create_folder_during_add_continues_add(self):
        self.message('/add')
        self.tap('addfolder:new')
        self.message('Travel')
        self.assertIn('Folder: Travel', self.calls[-1][1]['text'])
        self.message('Bahnhof'); self.message('station')
        self.assertEqual(self.db.execute('SELECT f.name FROM cards c JOIN folders f ON f.id=c.folder_id').fetchall(), [('Travel',)])

    def test_folder_name_validation_and_privacy(self):
        self.message('➕ Create new folder')
        for bad in ('All', 'general', 'x' * 31):
            self.message(bad)
            self.assertIn('Send another name' if bad != 'x' * 31 else '1–30', self.calls[-1][1]['text'])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM folders').fetchone()[0], 1)
        self.db.execute('INSERT INTO users VALUES (123)')
        self.message('/add', 123)
        self.assertNotIn('Verbs', str(self.calls[-1]))
        self.tap('addfolder:%d' % self.folder_id('General'), 123)  # another user's folder id
        self.assertIsNone(self.bot.sessions[123].pending)

    def test_stale_folder_choice_rejected(self):
        self.tap(f'addfolder:{self.folder_id("General")}')
        self.assertIn('no longer current', self.calls[-1][1]['text'])

    def test_main_menu_button(self):
        self.message('🗂 My cards')
        self.message('⬅️ Main menu')
        labels = {b['text'] for row in self.calls[-1][1]['reply_markup']['keyboard'] for b in row}
        self.assertIn('➕ Add card', labels)

    def make_folder(self, name):
        self.message('➕ Create new folder'); self.message(name)
        return self.folder_id(name)

    def add_card(self, fid, front, back):
        self.message('/add'); self.tap(f'addfolder:{fid}'); self.message(front); self.message(back)

    def test_custom_folder_view_offers_rename_and_delete_but_defaults_do_not(self):
        fid = self.make_folder('Verbs')
        self.message('Verbs')
        self.assertEqual([b['text'] for b in self.inline()], ['✏️ Rename folder', '🗑 Delete folder'])
        self.message('General')
        self.assertFalse([b for b in self.inline() if 'folder' in b['text'].lower()])
        self.message('All')
        self.assertFalse([b for b in self.inline() if 'folder' in b['text'].lower()])
        self.tap(f'folderren:{self.folder_id("General")}'); self.tap(f'folderdel:{self.folder_id("General")}')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM folders').fetchone()[0], 2)

    def test_rename_folder_keeps_cards(self):
        fid = self.make_folder('Verbs')
        self.add_card(fid, 'gehen', 'to go')
        self.tap(f'folderren:{fid}')
        self.assertIn('new name for “Verbs”', self.calls[-1][1]['text'])
        self.message('General')  # duplicate rejected, stays pending
        self.assertIn('already exists', self.calls[-1][1]['text'])
        self.message('Actions')
        self.assertIn('renamed to “Actions”', self.calls[-1][1]['text'])
        self.assertEqual(self.keyboard(), [['All¹', 'General⁰'], ['Actions¹'], ['➕ Create new folder'], ['⬅️ Main menu']])
        self.message('Actions')
        self.assertEqual(self.calls[-1][1]['text'].splitlines()[0], '🗂 My cards / Actions')
        self.assertIn('gehen', self.calls[-1][1]['text'])

    def test_rename_allows_changing_only_case_and_cancel(self):
        fid = self.make_folder('verbs')
        self.tap(f'folderren:{fid}'); self.message('Verbs')
        self.assertEqual(self.folder_id('Verbs'), fid)
        self.tap(f'folderren:{fid}'); self.message('/cancel')
        self.assertIsNone(self.bot.sessions[OWNER].pending)
        self.assertEqual(self.folder_id('Verbs'), fid)

    def test_delete_folder_removes_its_cards_only_after_confirmation(self):
        fid = self.make_folder('Verbs')
        self.add_card(fid, 'gehen', 'to go')
        self.add_card(self.folder_id('General'), 'Hallo', 'Hello')
        self.tap(f'folderdel:{fid}')
        self.assertIn('Delete folder “Verbs” and its 1 card?', self.calls[-1][1]['text'])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 2)
        self.tap(f'folderdelyes:{fid}')
        self.assertIn('Folder “Verbs” and its 1 card deleted', self.calls[-1][1]['text'])
        self.assertEqual(self.db.execute('SELECT front FROM cards').fetchall(), [('Hallo',)])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM schedule').fetchone()[0], 1)
        self.assertEqual(self.keyboard(), [['All¹', 'General¹'], ['➕ Create new folder'], ['⬅️ Main menu']])

    def test_folder_actions_cannot_touch_another_users_folder(self):
        fid = self.make_folder('Verbs')
        self.db.execute('INSERT INTO users VALUES (123)')
        self.tap(f'folderdelyes:{fid}', 123); self.tap(f'folderren:{fid}', 123)
        self.assertEqual(self.folder_id('Verbs'), fid)
        self.assertIsNone(self.bot.sessions[123].pending)


    def test_review_my_folders_lists_counts_and_practises_without_changing_due(self):
        verbs = self.make_folder('Verbs')
        self.add_card(verbs, 'gehen', 'to go'); self.add_card(verbs, 'laufen', 'to run')
        self.add_card(self.folder_id('General'), 'Hallo', 'Hello')
        self.message('/review')
        self.assertEqual([b['text'] for b in self.inline()], ['Review All', 'Review my folders'])
        token = self.inline()[1]['callback_data']
        self.assertTrue(token.startswith('folders:'))
        self.tap(token)
        # The folder list is sent first, then the "N cards due" message (id 1 in this fake) is cleared.
        self.assertEqual(self.calls[-1], ('deleteMessages', {'chat_id': OWNER, 'message_ids': [1]}))
        listing = next(kw for m, kw in reversed(self.calls) if m == 'sendMessage')
        self.assertTrue(listing['text'].startswith('🗂 Review my folders'))
        self.assertEqual([b['text'] for row in listing['reply_markup']['inline_keyboard'] for b in row],
                         ['📁 General (1)', '📁 Verbs (2)', '← Back'])
        before = self.db.execute('SELECT card_id,stage,due FROM schedule ORDER BY card_id').fetchall()
        self.tap(f'foldrev:{verbs}')
        session = self.bot.sessions[OWNER]
        self.assertTrue(session.practice)
        self.assertEqual(sorted(session.queue), [r[0] for r in self.db.execute("SELECT id FROM cards WHERE front IN ('gehen','laufen')")])
        self.assertEqual(session.review_total, 2)
        session.last_grade = None
        session.grade('x')
        self.tap('next:' + session.last_grade[0])
        self.assertEqual(before, self.db.execute('SELECT card_id,stage,due FROM schedule ORDER BY card_id').fetchall())

    def test_review_folder_empty_or_foreign_folder(self):
        empty = self.make_folder('Empty')
        self.message('/review')
        self.tap(self.inline()[1]['callback_data'])
        self.tap(f'foldrev:{empty}')
        self.assertEqual(self.calls[-1][1]['text'], 'No cards in this folder yet.')
        self.assertFalse(self.bot.sessions[OWNER].practice)
        self.db.execute('INSERT INTO users VALUES (123)')
        self.tap(f'foldrev:{empty}', 123)
        self.assertEqual(self.calls[-1][1]['text'], 'This folder no longer exists. Send /review again.')


if __name__ == '__main__':
    unittest.main()
