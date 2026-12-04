import sqlite3
import unittest

from tests.folder_test_helper import pick_general
from bot import Bot, MultiUserBot, OWNER


class CardSearchTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.calls = []
        self.ident = 100
        def api(method, **kw):
            self.calls.append((method, kw))
            if method == 'sendMessage':
                self.ident += 1
                return {'message_id': self.ident}
        self.bot = MultiUserBot(self.db, api)
        self.message('/edit')
        self.session = self.bot.sessions[OWNER]

    def message(self, text):
        self.bot.handle({'message': {'message_id': 1, 'from': {'id': OWNER},
            'chat': {'id': OWNER, 'type': 'private'}, 'text': text}})
        pick_general(self.bot.handle, self.db, self.calls, OWNER)

    def tap(self, data):
        self.bot.handle({'callback_query': {'id': 'q', 'from': {'id': OWNER},
            'message': {'message_id': self.ident, 'chat': {'id': OWNER, 'type': 'private'}},
            'data': data}})

    def buttons(self):
        return [b for row in self.calls[-1][1]['reply_markup']['inline_keyboard'] for b in row]

    def test_unicode_literal_search_private_results_and_edit(self):
        self.session.add('Ich möchte Äpfel kaufen.', 'I want apples.')
        self.session.add('Andere Wörter', 'ÄPFEL in translation only')
        other = Bot(self.db, self.session.api, 123)
        other.add('Äpfel privat', 'Private')
        self.message('/edit')
        self.assertIn('search:edit', [b['callback_data'] for b in self.buttons()])
        self.tap('search:edit')
        self.assertEqual(self.session.pending[0], 'search')
        self.message('ÄPFEL')
        self.assertIn('of 1', self.calls[-1][1]['text'])
        card = self.buttons()[0]
        self.assertIn('Ich möchte', card['text'])
        self.tap(card['callback_data'])
        self.assertEqual(self.session.pending[0], 'edit_front')
        self.assertIn('Ich möchte', self.calls[-1][1]['text'])

    def test_filtered_pagination_and_new_search_clear_old_messages(self):
        for i in range(11):
            self.session.add(f'Heute lerne ich Wort {i}', 'Learning')
        self.session.add('Morgen', 'Tomorrow')
        self.message('/edit')
        picker = self.ident
        self.tap('search:edit')
        self.assertTrue(any(m == 'deleteMessages' and picker in kw['message_ids']
                            for m, kw in self.calls))
        prompt = self.ident
        self.calls.clear()
        self.message('LERNE ich')
        self.assertTrue(any(m == 'deleteMessages' and prompt in kw['message_ids'] and 1 in kw['message_ids']
                            for m, kw in self.calls))
        self.assertIn('1–8 of 11', self.calls[-1][1]['text'])
        self.assertTrue(self.calls[-2][1]['reply_markup']['is_persistent'])
        self.tap('pick:edit:1')
        self.assertEqual(self.calls[-1][0], 'editMessageText')
        self.assertIn('9–11 of 11', self.calls[-1][1]['text'])
        self.assertNotIn('pick:edit:2', [b['callback_data'] for b in self.buttons()])
        self.tap('pick:edit:0')
        self.assertIn('1–8 of 11', self.calls[-1][1]['text'])
        self.tap('search:edit')
        self.message('%_')
        self.assertIn('No matching cards', self.calls[-1][1]['text'])
        self.assertEqual([b['callback_data'] for b in self.buttons()], ['search:edit'])

    def test_menu_switch_cancels_search_and_resets_filter(self):
        self.tap('search:edit')
        self.message('/list')
        self.assertIsNone(self.session.pending)
        self.assertIsNone(self.session.card_search)
        self.message('/edit')
        self.tap('search:edit')
        self.message('nothing')
        self.message('/edit')
        self.assertIsNone(self.session.card_search)
        self.assertNotIn('Search:', self.calls[-1][1]['text'])


if __name__ == '__main__':
    unittest.main()
