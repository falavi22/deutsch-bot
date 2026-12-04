import sqlite3
import unittest
from bot import MultiUserBot, OWNER, MENU_COMMANDS
from tests.folder_test_helper import pick_general


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.calls = []
        self.bot = MultiUserBot(self.db, lambda method, **kw: self.calls.append((method, kw)))

    def message(self, text, uid=OWNER):
        self.bot.handle({'message': {'from': {'id': uid},
            'chat': {'id': uid, 'type': 'private'}, 'text': text}})
        pick_general(self.bot.handle, self.db, self.calls, uid)

    def tap(self, data, uid=OWNER):
        self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': uid},
            'message': {'chat': {'id': uid, 'type': 'private'}, 'message_id': 1}, 'data': data}})
        pick_general(self.bot.handle, self.db, self.calls, uid)

    def buttons(self):
        return [b for row in self.calls[-1][1]['reply_markup']['inline_keyboard'] for b in row]

    def test_menu_and_help_during_entry(self):
        self.message('/add')
        self.message('/menu')
        self.assertEqual(self.calls[-1][1]['text'], '🏠 Start')
        markup = self.calls[-1][1]['reply_markup']
        self.assertEqual({b['text'] for row in markup['keyboard'] for b in row},
                         {label for command, label in MENU_COMMANDS if command not in {'start', 'cancel', 'delete', 'pause'}})
        self.assertTrue(markup['is_persistent'])
        self.assertFalse(markup['one_time_keyboard'])
        self.assertIsNone(self.bot.sessions[OWNER].pending)
        self.tap('menu:help')
        self.assertIn('Deutsch flashcards', self.calls[-1][1]['text'])

    def test_add_edit_and_confirmed_delete(self):
        self.tap('menu:add')
        self.message('Hallo'); self.message('Hello')
        self.tap('menu:edit')
        self.assertEqual(self.buttons()[0]['callback_data'], 'edit:1')
        self.tap('edit:1')
        self.assertIn('/edit 1', self.calls[-1][1]['text'])
        self.tap('menu:delete')
        self.tap('deleteask:1')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 1)
        self.assertIn('Delete this card?', self.calls[-1][1]['text'])
        self.tap('deleteyes:1')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 0)

    def test_pagination_and_private_card_callbacks(self):
        for n in range(10):
            self.message(f'/add Hallo {n}>Hello {n}')
        self.message('/edit')
        self.assertIn('pick:edit:1', [b['callback_data'] for b in self.buttons()])
        self.assertNotIn('menu:start', [b['callback_data'] for b in self.buttons()])
        sent_before = sum(method == 'sendMessage' for method, _ in self.calls)
        self.tap('pick:edit:1')
        self.assertEqual(self.calls[-1][0], 'editMessageText')
        self.assertEqual(self.calls[-1][1]['message_id'], 1)
        self.assertEqual(self.buttons()[0]['callback_data'], 'edit:9')
        self.assertNotIn('menu:start', [b['callback_data'] for b in self.buttons()])
        self.tap('pick:edit:0')
        self.assertEqual(self.calls[-1][0], 'editMessageText')
        self.assertEqual(self.calls[-1][1]['message_id'], 1)
        self.assertEqual(self.buttons()[0]['callback_data'], 'edit:1')
        self.assertEqual(sum(method == 'sendMessage' for method, _ in self.calls), sent_before)
        self.db.execute('INSERT INTO users VALUES (123)')
        self.tap('deleteask:1', 123)
        self.assertEqual(self.calls[-1][1]['text'], 'Card not found.')
        self.tap('deleteyes:1', 123)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 10)

    def test_my_cards_paginate_in_place(self):
        for n in range(10):
            self.message(f'/add Wort {n}>Word {n}')
        self.db.execute('INSERT INTO users VALUES (123)')
        self.message('/add Privat>Private', 123)
        self.message('🗂 My cards')
        self.assertEqual(self.calls[-1][1]['text'], '🗂 My cards\nChoose a folder.')
        self.message('All')
        self.assertEqual(self.calls[-1][1]['text'].splitlines()[:3], ['🗂 My cards / All', '🃏 10 flashcards', 'Showing flashcards 1–8'])
        self.assertEqual(len(self.buttons()), 9)
        self.assertIn('pick:list:1:0', [b['callback_data'] for b in self.buttons()])
        sent_before = sum(method == 'sendMessage' for method, _ in self.calls)
        self.tap('pick:list:1:0')
        self.assertEqual(self.calls[-1][1]['text'].splitlines()[:3], ['🗂 My cards / All', '🃏 10 flashcards', 'Showing flashcards 9–10'])
        self.assertEqual(self.calls[-1][0], 'editMessageText')
        self.assertEqual(self.calls[-1][1]['message_id'], 1)
        self.assertEqual([b['callback_data'] for b in self.buttons()],
                         ['edit:9', 'edit:10', 'pick:list:0:0'])
        self.tap('pick:list:0:0')
        self.assertEqual(self.calls[-1][1]['text'].splitlines()[:3], ['🗂 My cards / All', '🃏 10 flashcards', 'Showing flashcards 1–8'])
        self.assertEqual(self.calls[-1][0], 'editMessageText')
        self.assertEqual(self.buttons()[0]['callback_data'], 'edit:1')
        self.assertEqual(sum(method == 'sendMessage' for method, _ in self.calls), sent_before)

    def test_cancel_button_reaches_media_router(self):
        class Media:
            def __init__(self): self.seen = []
            def handle(self, uid, msg, cb=None):
                self.seen.append((uid, msg.get('text'), cb))
                return False
        media = Media()
        self.bot.media = media
        self.tap('menu:add')
        self.message(dict(MENU_COMMANDS)['cancel'])
        self.assertIn((OWNER, '/cancel', None), media.seen)
        self.assertIsNone(self.bot.sessions[OWNER].pending)

    def test_keyboard_commands_override_pending_card_input(self):
        self.message('➕ Add card')
        self.assertEqual(self.bot.sessions[OWNER].pending, ('front', ''))
        self.message('✏️ Edit card')
        self.assertIsNone(self.bot.sessions[OWNER].pending)
        self.assertEqual(self.calls[-1][1]['text'], 'No cards here.')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 0)
        self.message('❓ Help')
        self.assertIn('keyboard', self.calls[-1][1]['reply_markup'])

    def test_switch_cancels_review_and_unsaved_edit_without_grading(self):
        self.message('/add Hallo>Hello')
        session = self.bot.sessions[OWNER]
        session.start_random()
        nonce = session.nonce
        schedule = self.db.execute('SELECT * FROM schedule').fetchall()
        self.message('✏️ Edit card')
        self.assertEqual(session.queue, [])
        self.assertIsNone(session.nonce)
        self.assertIsNone(session.deadline)
        self.tap('hard:'+nonce)
        self.assertEqual(self.db.execute('SELECT * FROM schedule').fetchall(), schedule)
        self.tap('edit:1')
        self.message('Geändert')
        self.assertIsNotNone(session.pending)
        self.message('📚 Review')
        self.assertIsNone(session.pending)
        self.assertEqual(self.db.execute('SELECT front,back FROM cards').fetchall(), [('Hallo', 'Hello')])
        self.assertIn('Review All', str(self.calls[-1]))

    def test_unlinked_user_cannot_open_menu(self):
        self.tap('menu:start', 123)
        self.assertEqual(self.calls, [])

    def test_switch_commands_clears_previous_conversation_after_restart(self):
        def api(method, **kw):
            self.calls.append((method, kw))
            if method == 'sendMessage':
                return {'message_id': 100 + len(self.calls)}
        self.bot = MultiUserBot(self.db, api)
        self.message('/add Wort>Word')
        self.message('✏️ Edit card')
        picker_id = 100 + len(self.calls)
        keyboard_id = picker_id - 1
        self.bot = MultiUserBot(self.db, api)
        self.bot.handle({'message': {'message_id': 200, 'from': {'id': OWNER},
            'chat': {'id': OWNER, 'type': 'private'}, 'text': '🗂 My cards'}})
        self.assertEqual(self.calls[-2], ('deleteMessages',
                         {'chat_id': OWNER, 'message_ids': [keyboard_id, picker_id, 200]}))
        self.assertTrue(self.calls[-1][1]['reply_markup']['is_persistent'])
        self.assertEqual(self.calls[-1][1]['text'], '🗂 My cards\nChoose a folder.')
        self.assertIn('keyboard', self.calls[-1][1]['reply_markup'])
        self.assertEqual(self.db.execute('SELECT front,back FROM cards').fetchall(), [('Wort', 'Word')])
        self.message('/help')
        self.assertNotIn(200, self.calls[-2][1]['message_ids'])

    def test_switch_from_old_edit_callback_clears_source_and_restores_keyboard(self):
        def api(method, **kw):
            self.calls.append((method, kw))
            if method == 'sendMessage':
                return {'message_id': 100 + len(self.calls)}
        self.bot = MultiUserBot(self.db, api)
        self.message('/add Wort>Word')
        self.tap('edit:1')  # A picker sent before tracking existed.
        deleted = [kw for method, kw in self.calls if method == 'deleteMessages']
        self.assertIn(1, deleted[-1]['message_ids'])
        self.message('🗂 My cards')
        self.assertEqual(self.calls[-2][0], 'deleteMessages')
        self.assertTrue(self.calls[-1][1]['reply_markup']['is_persistent'])
        self.assertIn('keyboard', self.calls[-1][1]['reply_markup'])

    def test_cleanup_is_private_batched_and_retries_failure(self):
        session = self.bot.sessions[OWNER]
        for ident in range(1, 103):
            session.track_command_message({'message_id': ident})
        with self.db:
            self.db.execute('INSERT INTO command_messages VALUES (123,999,?)', (__import__('time').time(),))
        original_api = session.api
        def failing(method, **kw):
            if method == 'deleteMessages':
                raise RuntimeError('temporary failure')
            return original_api(method, **kw)
        session.api = failing
        self.message('/list')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM command_messages WHERE user_id=?', (OWNER,)).fetchone()[0], 102)
        self.message('All')
        self.assertEqual(self.calls[-1][1]['text'], '🗂 My cards / All\n🃏 0 flashcards')
        session.api = original_api
        self.message('/edit')
        deletions = [kw for method, kw in self.calls if method == 'deleteMessages']
        self.assertEqual([len(kw['message_ids']) for kw in deletions], [100, 2])
        self.assertTrue(all(kw['chat_id'] == OWNER for kw in deletions))
        self.assertEqual(self.db.execute('SELECT user_id,message_id FROM command_messages').fetchall(), [(123,999)])


if __name__ == '__main__':
    unittest.main()
