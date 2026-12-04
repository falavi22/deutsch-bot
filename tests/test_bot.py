import sqlite3
import tempfile
import unittest
from bot import Bot, OWNER
from tests.folder_test_helper import pick_general

class BotTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        self.db=sqlite3.connect(':memory:')
        self.bot=Bot(self.db, lambda method,**kw:self.calls.append((method,kw)))
    def message(self,text,owner=OWNER):
        self.bot.handle({'message':{'from':{'id':owner},'chat':{'id':owner,'type':'private'},'text':text}})
        pick_general(self.bot.handle, self.db, self.calls, owner)
        if text == '/review' and owner == OWNER:
            token = next(iter(self.bot.status_batches))
            self.callback('random', token)
    def callback(self,action,nonce=None):
        self.bot.handle({'callback_query':{'id':'q','from':{'id':OWNER},'message':{'message_id':1,'chat':{'id':OWNER,'type':'private'}},'data':action+':'+(nonce or self.bot.nonce)}})
    def test_add_duplicate_and_delete(self):
        self.message('/add'); self.message('Hallo'); self.message('Hello')
        self.message('/add Hallo | Hello')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0],1)
        self.message('/delete 1')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0],0)
    def test_quick_batch_and_duplicate_schedule(self):
        self.message('/add Hallo>Hello; /add Danke>Thanks;\n/add Guten Tag>Good day;')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards ORDER BY id').fetchall(),
                         [('Hallo','Hello'), ('Danke','Thanks'), ('Guten Tag','Good day')])
        self.assertEqual(len(self.bot.queue), 0)
        self.assertEqual(sum('English:' in c[1].get('text','') for c in self.calls), 0)
        self.message('Hallo')
        previous = self.db.execute('SELECT * FROM schedule WHERE card_id=1').fetchone()
        self.message('/add Hallo>Hello; /add Neu>New; /add Neu>New;')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 4)
        self.assertEqual(self.db.execute('SELECT * FROM schedule WHERE card_id=1').fetchone(), previous)
        self.assertEqual(len(self.bot.queue), 0)
        self.assertIn('Saved 1 card(s). Skipped 2', self.calls[-1][1]['text'])

    def test_repeated_add_lines(self):
        self.message('/add\nGerman_txt1>English_txt1\n\n/add\nGerman_txt2>English_txt2')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards ORDER BY id').fetchall(),
                         [('German_txt1', 'English_txt1'), ('German_txt2', 'English_txt2')])
        self.message('/add\nGERMAN_txt1>Another translation\n\n/add@example_bot\nDanke>Thanks')
        self.assertIn('Saved 1 card(s). Skipped 1', self.calls[-1][1]['text'])
        self.message('/add\nHallo>Hello;\n/add\nTschüss>Bye;')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 5)

    def test_repeated_add_lines_invalid_atomic(self):
        for text in ('/add\nHallo>Hello\n\n/add\nBroken',
                     '/add\nHallo>Hello\n/add'):
            self.message(text)
            self.assertIn('Nothing saved', self.calls[-1][1]['text'])
            self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 0)

    def test_hash_multiline_batch(self):
        self.message('/add\ngerman_txt1>\nEnglish_txt1;\n\n#\ngerman_txt2>\nEnglish_txt2;\n\n#\ngerman_txt3>\nEnglish_txt;3')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards ORDER BY id').fetchall(),
                         [('german_txt1', 'English_txt1'), ('german_txt2', 'English_txt2'),
                          ('german_txt3', 'English_txt;3')])
        self.assertEqual(len(self.bot.queue), 0)

    def test_phrase_duplicates_all_add_paths_preserve_progress(self):
        self.message('/add Guten Morgen | Good morning')
        with self.db:
            self.db.execute('UPDATE schedule SET stage=3,due=123456,notified=111')
            self.db.execute('UPDATE review_settings SET enabled=0')
        previous = self.db.execute('SELECT * FROM schedule').fetchall()
        self.message('/add'); self.message('  GUTEN   MORGEN '); self.message('Morning')
        self.message('/add guten morgen | Another translation')
        self.message('/add guten morgen>New meaning;')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards').fetchall(),
                         [('Guten Morgen','Good morning')])
        self.assertEqual(self.db.execute('SELECT * FROM schedule').fetchall(), previous)
        self.assertEqual(self.db.execute('SELECT enabled FROM review_settings').fetchone()[0], 0)
        self.message('/add Danke>Thanks; DANKE>Thank you; guten morgen>Morning;')
        self.assertIn('Saved 1 card(s). Skipped 2', self.calls[-1][1]['text'])

    def test_phrase_duplicates_unicode_existing_data_and_isolation(self):
        with self.db:
            self.db.execute('INSERT INTO cards(user_id,front,back) VALUES (?,?,?)',
                            (OWNER, 'Schön', 'Beautiful'))
        self.message('/add Scho\u0308n>Nice;\n#\nSCHÖN>Pretty;')
        self.assertIn('Saved 0 card(s). Skipped 2', self.calls[-1][1]['text'])
        other = Bot(self.db, lambda *a, **k: None, owner=123)
        other.quick_add('Schön>Lovely; SCHÖN>Nice;')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards WHERE user_id=123').fetchone()[0], 1)
        self.message('/add Schon>Already; Straße>Street; Strasse>Street spelling;')
        self.assertIn('Saved 3 card(s)', self.calls[-1][1]['text'])

    def test_hash_multiline_invalid_atomic(self):
        for text in ('/add Hallo>Hello;\n#\nbroken;',
                     '/add Hallo>Hello;\n#\n>;',
                     '/add Hallo>Hello;\n#\n#\nDanke>Thanks;'):
            self.message(text)
            self.assertIn('Nothing saved', self.calls[-1][1]['text'])
            self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 0)

    def test_quick_batch_invalid_atomic(self):
        for text in ('/add Hallo>Hello; /add broken;', '/add >Hello;',
                     '/add Hallo>;', '/add Hallo>Hello;;', '/add '+ 'x'*1801 + '>Hello;'):
            self.message(text)
            self.assertIn('Nothing saved', self.calls[-1][1]['text'])
            self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 0)
        self.message('/add\n Hallo > Hello ;\n/add@example_bot Danke > Thanks ;')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 2)

    def test_review_answers_and_rejects_stale_buttons(self):
        self.message('/add Hallo | Hello');self.message('/review')
        first=self.bot.nonce
        prompt = next(kw['text'] for method, kw in reversed(self.calls) if method == 'sendMessage')
        self.assertIn('🇬🇧 <b><i>Hello</i></b>', prompt)
        self.assertNotIn('Hallo', prompt)
        self.callback('known');self.assertEqual(len(self.bot.queue),1)
        self.message('HALLO!')
        self.callback('next',self.bot.last_grade[0])
        self.assertEqual(self.bot.queue,[])
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],-1)
        self.callback('flip',first)
        self.assertEqual(self.db.execute('SELECT stage FROM schedule').fetchone()[0],-1)
    def test_private_owner_only(self):
        self.message('/add private | secret',123)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0],0)
        self.bot.handle({'message':{'from':{'id':OWNER},'chat':{'id':-10,'type':'group'},'text':'/list'}})
        self.assertEqual(self.calls,[])
    def test_database_survives_restart(self):
        with tempfile.TemporaryDirectory() as path:
            db=sqlite3.connect(path+'/cards.db')
            bot=Bot(db,lambda *a,**k:None);bot.add('Danke','Thanks');db.close()
            db=sqlite3.connect(path+'/cards.db');Bot(db,lambda *a,**k:None)
            self.assertEqual(db.execute('SELECT front,back FROM cards').fetchone(),('Danke','Thanks'))
            db.close()

    def test_edit_atomic_cancel_skip_and_review(self):
        self.message('/add Hallo | Hello')
        self.message('/review')
        old_nonce = self.bot.nonce
        self.callback('edit', '1')
        self.message('Guten Tag')
        self.assertEqual(self.db.execute('SELECT front FROM cards').fetchone()[0], 'Hallo')
        self.message('/cancel')
        self.message('/edit 1'); self.message('/skip'); self.message('Hi')
        self.assertEqual(self.db.execute('SELECT id,front,back FROM cards').fetchone(), (1,'Hallo','Hi'))
        self.message('/review')
        self.assertNotEqual(self.bot.nonce, old_nonce)
        self.assertFalse(self.bot.revealed)
        self.message('/edit 1'); self.message('Guten Tag'); self.message('/skip')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards').fetchone(), ('Guten Tag','Hi'))

    def test_copyable_edit_and_roundtrip(self):
        self.bot.add('Hallo & du', 'Hello <friend>')
        self.message('/review')
        nonce = self.bot.nonce
        progress = self.db.execute('SELECT * FROM schedule').fetchall()
        self.callback('edit', '1')
        payload = self.calls[-1][1]
        self.assertEqual(payload['parse_mode'], 'HTML')
        self.assertIn('<pre>/edit 1\nHallo &amp; du &gt; Hello &lt;friend&gt;</pre>', payload['text'])
        self.message('/edit 1\nGuten Tag > Good day')
        self.assertEqual(self.db.execute('SELECT id,front,back FROM cards').fetchone(), (1, 'Guten Tag', 'Good day'))
        self.assertEqual(self.db.execute('SELECT * FROM schedule').fetchall(), progress)
        self.assertNotEqual(self.bot.nonce, nonce)
        self.assertIsNone(self.bot.pending)
        self.message('/edit@example_bot 1\nHallo>Hello')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards').fetchone(), ('Hallo','Hello'))

    def test_quick_edit_validation_and_isolation(self):
        self.message('/add A | B'); self.message('/add C | D')
        for text in ('/edit 1\nBroken', '/edit 1\n>English', '/edit 1\nGerman>',
                     '/edit 1\n'+'x'*1801+'>English', '/edit 999\nX>Y', '/edit 1\nC>D'):
            self.message(text)
            self.assertEqual(self.db.execute('SELECT front,back FROM cards WHERE id=1').fetchone(), ('A','B'))
        other = Bot(self.db, lambda *a, **k: None, owner=123)
        other.quick_edit(1, 'Stolen>Changed')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards WHERE id=1').fetchone(), ('A','B'))

    def test_edit_validation_duplicate_and_missing(self):
        self.message('/add A | B'); self.message('/add C | D')
        for value in ('abc', '999999999999999999999999', '²'):
            self.message('/edit '+value)
            self.assertIn('Use /edit', self.calls[-1][1]['text'])
        self.message('/edit 1'); self.message('x'*1801)
        self.assertEqual(self.bot.pending[0], 'edit_front')
        self.message('C'); self.message('D')
        self.assertIn('already exists', self.calls[-1][1]['text'])
        self.assertEqual(self.db.execute('SELECT front,back FROM cards WHERE id=1').fetchone(), ('A','B'))
        self.message('/cancel'); self.message('/edit 999')
        self.assertIsNone(self.bot.pending)
        self.message('/edit 1'); self.message('New'); self.message('/delete 1'); self.message('Back')
        self.assertIsNone(self.bot.pending)
        self.assertIsNone(self.db.execute('SELECT id FROM cards WHERE id=1').fetchone())


class MultiUserTests(unittest.TestCase):
    def setUp(self):
        from bot import MultiUserBot
        self.db = sqlite3.connect(':memory:')
        self.calls = []
        self.bot = MultiUserBot(self.db, lambda method, **kw: self.calls.append((method, kw)))
        self.db.execute('INSERT INTO invites VALUES (?,?)', ('invite', 4102444800))
    def msg(self, uid, text):
        self.bot.handle({'message': {'from': {'id': uid}, 'chat': {'id': uid, 'type': 'private'}, 'text': text}})
        pick_general(self.bot.handle, self.db, self.calls, uid)
    def test_invite_and_isolation(self):
        self.msg(OWNER, '/add private | original')
        self.msg(123, '/start invite')
        self.msg(456, '/start invite')
        self.assertIsNone(self.db.execute('SELECT 1 FROM users WHERE id=456').fetchone())
        self.msg(123, '/list')
        self.msg(123, 'All')
        self.assertIn('0 flashcards', self.calls[-1][1]['text'])
        self.msg(123, '/delete 1')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 1)
        self.msg(123, '/add private | original')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM cards').fetchone()[0], 2)
        self.msg(OWNER, '/add'); self.msg(OWNER, 'first front')
        self.msg(123, '/add'); self.msg(123, 'second front')
        self.msg(OWNER, 'first back'); self.msg(123, 'second back')
        self.msg(OWNER, '/review'); self.msg(123, '/review')
        one, two = self.bot.sessions[OWNER], self.bot.sessions[123]
        one.start_random(); two.start_random()
        self.assertNotEqual(one.nonce, two.nonce)
        self.assertTrue(set(one.queue).isdisjoint(two.queue))
        self.bot.handle({'callback_query': {'id':'q', 'from':{'id':123}, 'message':{'message_id':1,'chat':{'id':123,'type':'private'}}, 'data':'flip:'+one.nonce}})
        self.assertFalse(two.revealed)
        self.msg(OWNER, '/list')
        self.msg(OWNER, 'All')
        self.assertNotIn('second front', self.calls[-1][1]['text'])
        self.assertEqual(self.calls[-1][1]['chat_id'], OWNER)
    def test_migrates_to_actual_owner_and_reopens(self):
        from bot import MultiUserBot
        with tempfile.TemporaryDirectory() as path:
            db = sqlite3.connect(path+'/old.db')
            db.execute('CREATE TABLE cards(id INTEGER PRIMARY KEY, front TEXT, back TEXT, UNIQUE(front,back))')
            db.execute('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT)')
            db.execute("INSERT INTO meta VALUES ('owner','789')")
            db.execute("INSERT INTO cards VALUES (7,'old','card')")
            db.commit()
            MultiUserBot(db, lambda *a, **k: None)
            db.close()
            db = sqlite3.connect(path+'/old.db')
            MultiUserBot(db, lambda *a, **k: None)
            self.assertEqual(db.execute('SELECT * FROM cards').fetchone(), (7,789,'old','card',1))
            self.assertEqual(db.execute('SELECT id FROM users').fetchall(), [(789,)])
            db.close()
    def test_expired_invite(self):
        self.db.execute('INSERT INTO invites VALUES (?,?)', ('expired', 1))
        self.msg(999, '/start expired')
        self.assertEqual(self.calls, [])

    def test_edit_isolation(self):
        self.msg(OWNER, '/add private | original')
        self.msg(123, '/start invite')
        self.msg(123, '/edit 1')
        self.assertIn('not found', self.calls[-1][1]['text'])
        self.bot.handle({'callback_query': {'id':'q', 'from':{'id':123}, 'message':{'message_id':1,'chat':{'id':123,'type':'private'}}, 'data':'edit:1'}})
        self.assertIsNone(self.bot.sessions[123].pending)
        self.msg(123, '/add other | meaning')
        self.msg(123, '/edit 2'); self.msg(123, 'changed'); self.msg(123, '/skip')
        self.assertEqual(self.db.execute('SELECT front,back FROM cards WHERE id=1').fetchone(), ('private','original'))
        self.assertEqual(self.db.execute('SELECT front FROM cards WHERE id=2').fetchone()[0], 'changed')

if __name__=='__main__':unittest.main()
