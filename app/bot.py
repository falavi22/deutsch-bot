"""Private Telegram flashcards. Python standard library; no browser sync."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import fcntl
import html
import json
import os
import random
import re
import secrets
import sqlite3
import time
import unicodedata
import urllib.request
from review import INTERVALS, mark_answer, matches, next_stage
from config import default_timezone, owner_id, state_dir, validate

STATE = state_dir()
OWNER = owner_id()
MENU_COMMANDS = [('start', '🏠 Start'), ('add', '➕ Add card'),
                 ('edit', '✏️ Edit card'), ('list', '🗂 My cards'),
                 ('videos', '🎬 My Videos'), ('review', '📚 Review'),
                 ('pause', '⏸ Pause reviews'),
                 ('delete', '🗑 Delete card'), ('cancel', '✖️ Cancel'),
                 ('help', '❓ Help')]
HELP = ('Deutsch flashcards 🇩🇪\n\n/add — add a card step by step\n'
        '/add Guten Morgen>Good morning; /add Danke>Thanks; — quick add (one or many)\nMultiline: /add, then German>English; repeat /add on its own line for each card, or separate blocks with #.\n/review — due cards (Review All) or practise a folder (Review my folders)\n'
        '/list — show cards\n/videos — My Videos folders\n/edit ID — edit a card\n/delete ID — delete one card\n'
        '/help — show this guide\n\nReview: English prompt → German text or voice answer. Matching voice answers are checked immediately; choose Easy to save correct, Medium to keep the current schedule, or Hard to save wrong; unmatched transcripts need confirmation before grading. Correct answers: 3h → 10h → 1d → 3d → 5d → 10d (then stays at 10d). Wrong: back two steps, minimum 3h. Automatic reminders: hourly from 07:00 through 22:00 in your configured timezone, counting only cards already due. Each new reminder replaces the previous unanswered reminder. Press Start to review due cards one by one. Cards not started within 24 hours of their first reminder count as wrong. Repeated reminders do not reset that deadline. Pause reviews cancels pending deadlines. Progress is saved. Matching ignores capitals/punctuation, not grammar; save alternatives separated by spaced / or correct a verdict with the button. Use English translations on cards for English prompts.\n\nSend German voice/audio/video to split into 1, 2 or 4 complete learning sentences per clip (no six-word limit); video uploads return only video clips, with German text and English/Persian translation in their captions. Up to 19 MB. After every 10 phrases, choose Continue or Stop. Under each video, choose Add flashcard only (asks a card folder) or Save video only (asks a My Videos folder). Saved videos live in 🎬 My Videos, separate from flashcards: open a folder to Show, Practise, Rename or Delete it. For long recordings, choose a 10-minute section first. Switching menu commands stops media processing.\n\nCards are stored privately by this bot, separately from your browser app.')

ALL_FOLDER = 'All'
DEFAULT_FOLDER = 'General'
NEW_FOLDER_LABEL = '➕ Create new folder'
NEW_VIDEO_FOLDER_LABEL = '➕ Create video folder'
MAIN_MENU_LABEL = '⬅️ Main menu'
SUPERSCRIPT = str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹')


class Bot:
    def __init__(self, db, api, owner=None):
        self.db, self.api = db, api
        db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)')
        row = db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()
        original_owner = int(row[0]) if row else OWNER
        self.owner = original_owner if owner is None else owner
        columns = [r[1] for r in db.execute('PRAGMA table_info(cards)')]
        with db:
            if columns and 'user_id' not in columns:
                db.execute('ALTER TABLE cards RENAME TO legacy_cards')
            db.execute('CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, front TEXT NOT NULL, back TEXT NOT NULL, UNIQUE(user_id,front,back))')
            if columns and 'user_id' not in columns:
                db.execute('INSERT INTO cards(id,user_id,front,back) SELECT id,?,front,back FROM legacy_cards', (original_owner,))
                db.execute('DROP TABLE legacy_cards')
            db.execute('CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY)')
            db.execute('INSERT OR IGNORE INTO users VALUES (?)', (original_owner,))
            db.execute('CREATE TABLE IF NOT EXISTS invites(token TEXT PRIMARY KEY, expires INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS media_saved_cards(user_id INTEGER NOT NULL, token TEXT NOT NULL, card_id INTEGER NOT NULL, PRIMARY KEY(user_id,token))')
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS schedule(card_id INTEGER PRIMARY KEY, stage INTEGER NOT NULL DEFAULT -1, due REAL NOT NULL DEFAULT 0, notified REAL NOT NULL DEFAULT 0)')
            db.execute('CREATE TABLE IF NOT EXISTS review_settings(user_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL)')
            db.execute("CREATE TABLE IF NOT EXISTS reminders(user_id INTEGER PRIMARY KEY, timezone TEXT NOT NULL DEFAULT 'Europe/Berlin', slot TEXT, token TEXT)")
            db.execute('CREATE TABLE IF NOT EXISTS review_waiting(card_id INTEGER PRIMARY KEY, first_sent REAL NOT NULL)')
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS review_messages(user_id INTEGER NOT NULL, message_id INTEGER NOT NULL, sent REAL NOT NULL, PRIMARY KEY(user_id,message_id))')
            db.execute('CREATE TABLE IF NOT EXISTS command_messages(user_id INTEGER NOT NULL, message_id INTEGER NOT NULL, sent REAL NOT NULL, PRIMARY KEY(user_id,message_id))')
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS reminder_messages(user_id INTEGER NOT NULL, message_id INTEGER NOT NULL, sent REAL NOT NULL, PRIMARY KEY(user_id,message_id))')
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS folders(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL)')
            if 'folder_id' not in [r[1] for r in db.execute('PRAGMA table_info(cards)')]:
                db.execute('ALTER TABLE cards ADD COLUMN folder_id INTEGER')
            db.execute('CREATE TABLE IF NOT EXISTS saved_videos(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, folder_id INTEGER NOT NULL, file_id TEXT NOT NULL, caption TEXT NOT NULL, token TEXT NOT NULL, UNIQUE(user_id,token))')
            db.execute('CREATE TABLE IF NOT EXISTS media_picks(user_id INTEGER NOT NULL, token TEXT NOT NULL, kind TEXT NOT NULL, message_id INTEGER NOT NULL, markup TEXT NOT NULL, file_id TEXT NOT NULL, picker_id INTEGER, PRIMARY KEY(user_id,token,kind))')
            db.execute('CREATE TABLE IF NOT EXISTS media_markups(user_id INTEGER NOT NULL, message_id INTEGER NOT NULL, markup TEXT NOT NULL, PRIMARY KEY(user_id,message_id))')
        with db:
            fresh = not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='video_folders'").fetchone()
            db.execute('CREATE TABLE IF NOT EXISTS video_folders(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL)')
            if fresh:
                # Videos used to live in card folders; move them into matching My Videos folders.
                names, created = dict(db.execute('SELECT id,name FROM folders')), {}
                for ident, uid, fid in db.execute('SELECT id,user_id,folder_id FROM saved_videos').fetchall():
                    if (uid, fid) not in created:
                        created[(uid, fid)] = db.execute('INSERT INTO video_folders(user_id,name) VALUES (?,?)',
                                                         (uid, names.get(fid, DEFAULT_FOLDER))).lastrowid
                    db.execute('UPDATE saved_videos SET folder_id=? WHERE id=?', (created[(uid, fid)], ident))
        self.media = None
        self.video_review = None
        self.video_list_ids = []
        self.add_choice = False
        self.add_text = None
        self.add_folder = None
        # Existing cards (and cards saved without a choice) live in General.
        with db:
            db.execute('UPDATE cards SET folder_id=? WHERE user_id=? AND (folder_id IS NULL OR folder_id NOT IN (SELECT id FROM folders WHERE user_id=?))',
                       (self.general_id(), self.owner, self.owner))
        with db:
            self.video_general_id()
        self.voice_notice_ids = set()
        self.status_batches = {}
        self.card_search = None
        self.practice = False
        self.last_grade = None
        self.voice_draft = None
        self.prompt_text, self.prompt_id = '', None
        self.header_reuse_id, self.header_reused, self.header_id = None, False, None
        self.pending = None
        self.queue = []
        self.reviewed_count = 0
        self.ratings = {'easy': 0, 'medium': 0, 'hard': 0}
        self.requeued = set()
        self.review_total = 0
        self.nonce = None
        self.revealed = False
        self.deadline = None

    def send(self, text, **kw):
        result = self.api('sendMessage', chat_id=self.owner, text=text, **kw)
        self.track_command_message(result)
        return result

    def track_command_message(self, message):
        if isinstance(message, dict) and message.get('message_id'):
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO command_messages VALUES (?,?,?)',
                                (self.owner, message['message_id'], time.time()))

    def clear_command_messages(self):
        # Only recorded command conversations, never guessed history IDs or media.
        with self.db:
            self.db.execute('DELETE FROM command_messages WHERE user_id=? AND sent<=?',
                            (self.owner, time.time()-48*3600))
        ids = [row[0] for row in self.db.execute(
            'SELECT message_id FROM command_messages WHERE user_id=? ORDER BY message_id',
            (self.owner,))]
        for offset in range(0, len(ids), 100):
            batch = ids[offset:offset+100]
            try:
                self.api('deleteMessages', chat_id=self.owner, message_ids=batch)
            except Exception:
                print('Command message cleanup deferred', flush=True)
                break
            with self.db:
                for table in ('command_messages', 'review_messages'):
                    self.db.executemany(f'DELETE FROM {table} WHERE user_id=? AND message_id=?',
                                        [(self.owner, ident) for ident in batch])
            self.voice_notice_ids.difference_update(batch)
            if self.header_id in batch:
                self.header_id = None

    def review_zone(self):
        row = self.db.execute('SELECT timezone FROM reminders WHERE user_id=?', (self.owner,)).fetchone()
        return ZoneInfo(row[0] if row else default_timezone())

    def format_due(self, due):
        if due <= 0:
            return 'Due now (new card)'
        seconds = due - time.time()
        if seconds <= 0:
            return 'Due now'
        if seconds < 3600:
            return 'in less than 1 hour'
        if seconds < 24*3600:
            hours = max(1, int(seconds/3600 + 0.5))
            if hours < 24:
                return f'in {hours} hour{"" if hours == 1 else "s"}'
        days = max(1, int(seconds/86400 + 0.5))
        return f'in {days} day{"" if days == 1 else "s"}'

    def clear_reminders(self, now, keep_id=None):
        # Only known reminder IDs; keep failures for a later retry/restart.
        with self.db:
            self.db.execute('DELETE FROM reminder_messages WHERE user_id=? AND sent<=?',
                            (self.owner, now-48*3600))
        ids = [r[0] for r in self.db.execute(
            'SELECT message_id FROM reminder_messages WHERE user_id=? ORDER BY message_id', (self.owner,))
            if r[0] != keep_id]
        for offset in range(0, len(ids), 100):
            batch = ids[offset:offset+100]
            try:
                self.api('deleteMessages', chat_id=self.owner, message_ids=batch)
            except Exception:
                print('Reminder cleanup deferred', flush=True)
                break
            with self.db:
                for table in ('reminder_messages', 'command_messages', 'review_messages'):
                    self.db.executemany(f'DELETE FROM {table} WHERE user_id=? AND message_id=?',
                                        [(self.owner, ident) for ident in batch])

    def show_menu(self, guide=False, command='start'):
        buttons = [{'text': label}
                   for command, label in MENU_COMMANDS if command not in {'start', 'cancel', 'delete', 'pause'}]
        self.send(HELP if guide else dict(MENU_COMMANDS).get(command, '🏠 Start'), reply_markup={
            'keyboard': [buttons[i:i+2] for i in range(0, len(buttons), 2)],
            'resize_keyboard': True, 'is_persistent': True,
            'one_time_keyboard': False})

    def general_id(self):
        row = self.db.execute('SELECT id FROM folders WHERE user_id=? AND name=? ORDER BY id', (self.owner, DEFAULT_FOLDER)).fetchone()
        if row:
            return row[0]
        return self.db.execute('INSERT INTO folders(user_id,name) VALUES (?,?)', (self.owner, DEFAULT_FOLDER)).lastrowid

    def folders(self):
        self.general_id()
        return self.db.execute('SELECT id,name FROM folders WHERE user_id=? ORDER BY id', (self.owner,)).fetchall()

    def folder_name(self, fid):
        if not fid:
            return ALL_FOLDER
        row = self.db.execute('SELECT name FROM folders WHERE id=? AND user_id=?', (fid, self.owner)).fetchone()
        return row[0] if row else None

    def folder_labels(self):
        """(folder id or 0 for All, button label like General⁵: number of cards)."""
        counts = dict(self.db.execute('SELECT folder_id,COUNT(*) FROM cards WHERE user_id=? GROUP BY folder_id', (self.owner,)))

        def label(name, cards):
            return f'{name}{str(cards).translate(SUPERSCRIPT)}'
        result = [(0, label(ALL_FOLDER, sum(counts.values())))]
        for fid, name in self.folders():
            result.append((fid, label(name, counts.get(fid, 0))))
        return result

    def show_folder_menu(self, text='🗂 My cards\nChoose a folder.'):
        labels = [label for _, label in self.folder_labels()]
        rows = [labels[i:i+2] for i in range(0, len(labels), 2)]
        rows += [[NEW_FOLDER_LABEL], [MAIN_MENU_LABEL]]
        self.send(text, reply_markup={
            'keyboard': [[{'text': label} for label in row] for row in rows],
            'resize_keyboard': True, 'is_persistent': True, 'one_time_keyboard': False})

    def folder_button(self, text):
        """Handle a tap on the folder keyboard; True when the text was one."""
        if text == MAIN_MENU_LABEL:
            self.clear_command_messages()
            self.show_menu()
            return True
        if text == NEW_FOLDER_LABEL:
            self.pending = ('folder_name', None)
            self.send('Send the name of the new folder (max 30 characters). /cancel stops.')
            return True
        for fid, label in self.folder_labels():
            if text == label or text == (self.folder_name(fid) or ''):
                self.choose_card('list', 0, folder=fid)
                return True
        return False

    def valid_folder_name(self, name, own_id=None, video=False):
        """Normalised name when acceptable, else None (after telling the user why)."""
        name = ' '.join(name.split())
        existing = self.video_folders() if video else self.folders()
        taken = {n.casefold() for fid, n in existing if fid != own_id} | {ALL_FOLDER.casefold()}
        if not 0 < len(name) <= 30 or name.startswith('/') or name in (NEW_FOLDER_LABEL, NEW_VIDEO_FOLDER_LABEL, MAIN_MENU_LABEL):
            self.send('A folder name must be 1–30 characters and not start with /. Try again or /cancel.')
            return None
        if name.casefold() in taken:
            self.send('A folder with that name already exists. Send another name or /cancel.')
            return None
        return name

    def create_folder(self, name, context):
        video = context == 'video' or (isinstance(context, str) and context.startswith('media:v:'))
        name = self.valid_folder_name(name, video=video)
        if name is None:
            return
        with self.db:
            fid = self.db.execute(f'INSERT INTO {"video_folders" if video else "folders"}(user_id,name) VALUES (?,?)',
                                  (self.owner, name)).lastrowid
        self.pending = None
        if context == 'video':
            self.show_video_folder_menu(f'📁 Video folder “{name}” created.\n🎬 My Videos')
        elif context == 'add':
            self.add_choice = True
            self.use_add_folder(fid)
        elif isinstance(context, str) and context.startswith('media:'):
            _, kind, token = context.split(':', 2)
            self.media_pick_done(kind, token, fid)
        else:
            self.show_folder_menu(f'📁 Folder “{name}” created.\n🗂 My cards')

    def editable_folder(self, fid):
        """Name of a user-created folder; All and General are fixed defaults."""
        if not fid or fid == self.general_id():
            return None
        return self.folder_name(fid)

    def start_rename_folder(self, fid):
        name = self.editable_folder(fid)
        if name is None:
            self.send('This folder no longer exists or cannot be renamed.')
            return
        self.pending = ('folder_rename', fid)
        self.send(f'Send the new name for “{name}” (max 30 characters). /cancel stops.')

    def rename_folder(self, fid, text):
        old = self.editable_folder(fid)
        if old is None:
            self.pending = None
            self.send('This folder no longer exists or cannot be renamed.')
            return
        name = self.valid_folder_name(text, own_id=fid)
        if name is None:
            return
        with self.db:
            self.db.execute('UPDATE folders SET name=? WHERE id=? AND user_id=?', (name, fid, self.owner))
        self.pending = None
        self.show_folder_menu(f'✏️ Folder “{old}” renamed to “{name}”.\n🗂 My cards')

    def ask_delete_folder(self, fid):
        name = self.editable_folder(fid)
        if name is None:
            self.send('This folder no longer exists or cannot be deleted.')
            return
        count = self.db.execute('SELECT COUNT(*) FROM cards WHERE user_id=? AND folder_id=?', (self.owner, fid)).fetchone()[0]
        self.send(f'Delete folder “{name}” and its {count} card{"" if count == 1 else "s"}? This cannot be undone.',
                  reply_markup={'inline_keyboard': [[
                      {'text': '🗑 Delete folder and cards', 'callback_data': f'folderdelyes:{fid}'},
                      {'text': 'Keep folder', 'callback_data': 'menu:list'}]]})

    def delete_folder(self, fid):
        name = self.editable_folder(fid)
        if name is None:
            self.send('This folder no longer exists or cannot be deleted.')
            return
        ids = [r[0] for r in self.db.execute('SELECT id FROM cards WHERE user_id=? AND folder_id=?', (self.owner, fid))]
        with self.db:
            for ident in ids:
                self.db.execute('DELETE FROM schedule WHERE card_id=?', (ident,))
                self.db.execute('DELETE FROM review_waiting WHERE card_id=?', (ident,))
                self.db.execute('DELETE FROM media_saved_cards WHERE user_id=? AND card_id=?', (self.owner, ident))
            self.db.execute('DELETE FROM cards WHERE user_id=? AND folder_id=?', (self.owner, fid))
            self.db.execute('DELETE FROM folders WHERE id=? AND user_id=?', (fid, self.owner))
        if self.add_folder == fid:
            self.add_folder = None
        if ids:
            self.last_grade = None
            deleted = set(ids)
            current_gone = bool(self.queue) and self.queue[0] in deleted
            self.queue = [i for i in self.queue if i not in deleted]
            if current_gone:
                self.show()
        self.show_folder_menu(f'🗑 Folder “{name}” and its {len(ids)} card{"" if len(ids) == 1 else "s"} deleted.\n🗂 My cards')

    def ask_folder(self, text=None):
        """First step of adding a card: pick the destination folder."""
        self.add_choice, self.add_text = True, text
        buttons = [[{'text': name, 'callback_data': f'addfolder:{fid}'}] for fid, name in self.folders()]
        buttons.append([{'text': NEW_FOLDER_LABEL, 'callback_data': 'addfolder:new'}])
        self.send('Which folder should the new card be saved in?', reply_markup={'inline_keyboard': buttons})

    def use_add_folder(self, fid):
        if not self.add_choice or self.folder_name(fid) is None or not fid:
            return
        text, self.add_choice, self.add_text = self.add_text, False, None
        self.add_folder = fid
        if text is None:
            self.pending = ('front', '')
            self.send(f'Folder: {self.folder_name(fid)}\nSend the German word or question (front of the card).')
        elif '>' in text:
            self.quick_add(text, fid)
        else:
            self.add(*text.split('|', 1), folder=fid)

    def choose_card(self, action, page=0, message_id=None, folder=0):
        searching = action == 'edit' and self.card_search is not None
        folder_label = self.folder_name(folder) if action == 'list' else None
        if folder_label is None and action == 'list':
            folder, folder_label = 0, ALL_FOLDER
        scope, args = ('', (self.owner,)) if not folder else (' AND folder_id=?', (self.owner, folder))
        if searching:
            query = self.phrase_key(self.card_search).casefold()
            matches = [(ident, front) for ident, front in self.db.execute(
                'SELECT id,front FROM cards WHERE user_id=? ORDER BY id', (self.owner,))
                if query in self.phrase_key(front).casefold()]
            rows = matches[page*8:page*8+9]
        else:
            rows = self.db.execute('SELECT id,front FROM cards WHERE user_id=?'+(scope if action == 'list' else '')+' ORDER BY id LIMIT 9 OFFSET ?',
                                   (args if action == 'list' else (self.owner,))+(page*8,)).fetchall()
        buttons = [[{'text': f'{ident}. {front[:45]}', 'callback_data':
                     f'deleteask:{ident}' if action == 'delete' else f'edit:{ident}'}]
                   for ident, front in rows[:8]]
        navigation = []
        if page:
            navigation.append({'text': '← Back', 'callback_data': f'pick:{action}:{page-1}'+(f':{folder}' if action == 'list' else '')})
        if len(rows) > 8:
            navigation.append({'text': 'Next →', 'callback_data': f'pick:{action}:{page+1}'+(f':{folder}' if action == 'list' else '')})
        if navigation:
            buttons.append(navigation)
        if action == 'list' and self.editable_folder(folder):
            buttons.append([{'text': '✏️ Rename folder', 'callback_data': f'folderren:{folder}'},
                            {'text': '🗑 Delete folder', 'callback_data': f'folderdel:{folder}'}])
        if action == 'edit':
            buttons.append([{'text': '🔎 Search', 'callback_data': 'search:edit'}])
        text = ('My cards:' if action == 'list' else f'Choose a card to {action}:') if rows else 'No cards here.'
        if searching:
            text = (f'Search: {self.card_search}\n'
                    + (f'Matching cards: {page*8+1}–{page*8+min(len(rows), 8)} of {len(matches)}'
                       if rows else 'No matching cards. Try another search.'))
        if action == 'list':
            total = self.db.execute('SELECT COUNT(*) FROM cards WHERE user_id=?'+scope, args).fetchone()[0]
            text = f'🗂 My cards / {folder_label}\n🃏 {total} flashcard{"" if total == 1 else "s"}'
        if action == 'list' and rows:
            text += f'\nShowing flashcards {page*8+1}–{page*8+min(len(rows), 8)}'
            text += '\nNext due:'
            for ident, front in rows[:8]:
                due = self.db.execute('SELECT due FROM schedule WHERE card_id=?', (ident,)).fetchone()
                text += f'\n{ident}. {front[:60]} — {self.format_due(due[0] if due else 0)}'
        markup = {'inline_keyboard': buttons}
        if message_id is not None:
            self.api('editMessageText', chat_id=self.owner, message_id=message_id,
                     text=text, reply_markup=markup)
        else:
            self.send(text, reply_markup=markup)

    def send_review(self, text, **kw):
        result = self.send(text, **kw)
        self.track_review_message(result)
        return result

    def track_review_message(self, result):
        if isinstance(result, dict) and result.get('message_id'):
            with self.db:
                self.db.execute('DELETE FROM review_messages WHERE user_id=? AND sent<=?',
                                (self.owner, time.time()-48*3600))
                self.db.execute('INSERT OR REPLACE INTO review_messages VALUES (?,?,?)',
                                (self.owner, result['message_id'], time.time()))

    def track_voice_notice(self, result):
        self.track_review_message(result)
        if isinstance(result, dict) and result.get("message_id"):
            self.voice_notice_ids.add(result["message_id"])

    def clear_voice_notices(self):
        self.clear_review_messages(time.time(), only_ids=self.voice_notice_ids)

    def clear_review_messages(self, now, only_ids=None, keep_header=False):
        # Recorded review prompts, status notices, and user answers only.
        with self.db:
            self.db.execute('DELETE FROM review_messages WHERE user_id=? AND sent<=?',
                            (self.owner, now-48*3600))
        ids = [r[0] for r in self.db.execute(
            'SELECT message_id FROM review_messages WHERE user_id=? ORDER BY message_id',
            (self.owner,))]
        if only_ids is not None:
            ids = [ident for ident in ids if ident in only_ids]
        if keep_header and self.header_id:
            ids = [ident for ident in ids if ident != self.header_id]
        for offset in range(0, len(ids), 100):
            batch = ids[offset:offset+100]
            try:
                self.api('deleteMessages', chat_id=self.owner, message_ids=batch)
            except Exception:
                # A Telegram failure must not prevent stopping the review.
                # Keep these IDs to retry on the next timeout.
                print('Review message cleanup deferred', flush=True)
                break
            self.voice_notice_ids.difference_update(batch)
            with self.db:
                for table in ('review_messages', 'command_messages'):
                    self.db.executemany(f'DELETE FROM {table} WHERE user_id=? AND message_id=?',
                                        [(self.owner, ident) for ident in batch])

    @staticmethod
    def phrase_key(front):
        # Preserve punctuation and German letters; normalize only presentation.
        return ' '.join(unicodedata.normalize('NFC', front).lower().split())

    def existing_phrases(self):
        return {self.phrase_key(row[0]) for row in self.db.execute(
            'SELECT front FROM cards WHERE user_id=?', (self.owner,))}

    def add(self, front, back, silent=False, folder=None):
        if not all(0 < len(s.strip()) <= 1800 for s in (front, back)):
            self.send('Each side must contain 1–1800 characters. Try /add again.')
            return
        with self.db:
            existing = next((ident for ident, saved_front in self.db.execute(
                'SELECT id,front FROM cards WHERE user_id=?', (self.owner,))
                if self.phrase_key(saved_front) == self.phrase_key(front)), None)
            if existing is not None:
                if not silent:
                    self.send('Skipped duplicate: that German phrase already exists.')
                return existing
            cur = self.db.execute('INSERT OR IGNORE INTO cards(user_id,front,back,folder_id) VALUES (?,?,?,?)', (self.owner, front.strip(), back.strip(), folder or self.general_id()))
            if cur.rowcount:
                self.db.execute('INSERT OR REPLACE INTO schedule VALUES (?,-1,0,0)', (cur.lastrowid,))
                self.db.execute('INSERT OR REPLACE INTO review_settings VALUES (?,1)', (self.owner,))
        if not silent:
            self.send('Card saved. Automatic reviews enabled.' if cur.rowcount else 'That card already exists.')
        return cur.lastrowid if cur.rowcount else None

    def quick_add(self, text, folder=None):
        """Validate the whole batch before saving; duplicates keep their schedule."""
        if re.search(r'^\s*#\s*$', text, flags=re.M):
            # Hash-only lines delimit multiline cards; inner semicolons are text.
            entries = re.split(r'^\s*#\s*$', text, flags=re.M)
            entries = [entry.strip().removesuffix(';').rstrip() for entry in entries]
        else:
            entries = []
            # A new /add line starts another card without requiring a semicolon.
            blocks = re.split(r'\r?\n[ \t]*/add(?:@[A-Za-z0-9_]+)?(?=\s|$)', text, flags=re.I)
            for block in blocks:
                parts = block.split(';')
                if not parts[-1].strip() and len(parts) > 1:
                    parts.pop()
                entries.extend(parts)
        cards = []
        for index, entry in enumerate(entries, 1):
            entry = re.sub(r'^/add(?:@[A-Za-z0-9_]+)?\s+', '', entry.strip(), flags=re.I)
            front, separator, back = entry.partition('>')
            if not separator or not all(0 < len(side.strip()) <= 1800 for side in (front, back)):
                self.send(f'Entry {index} is invalid. Nothing saved. Use /add German>English; /add German>English; (1–1800 characters per side).')
                return
            cards.append((front.strip(), back.strip()))
        saved = []
        with self.db:
            seen = self.existing_phrases()
            for front, back in cards:
                key = self.phrase_key(front)
                if key in seen:
                    continue
                cur = self.db.execute('INSERT OR IGNORE INTO cards(user_id,front,back,folder_id) VALUES (?,?,?,?)', (self.owner, front, back, folder or self.general_id()))
                if cur.rowcount:
                    seen.add(key)
                    saved.append(cur.lastrowid)
                    self.db.execute('INSERT OR REPLACE INTO schedule VALUES (?,-1,0,0)', (cur.lastrowid,))
            if saved:
                self.db.execute('INSERT OR REPLACE INTO review_settings VALUES (?,1)', (self.owner,))
        self.pending = None
        self.send(f'Saved {len(saved)} card(s). Skipped {len(cards)-len(saved)} duplicate(s).'
                  + (f' Folder: {self.folder_name(folder or self.general_id())}. Automatic reviews enabled.' if saved else ''))

    def remaining_count(self):
        return sum(bool(self.db.execute(
            'SELECT 1 FROM cards WHERE id=? AND user_id=?', (ident, self.owner)).fetchone())
            for ident in self.queue)

    def review_summary(self):
        remaining = self.remaining_count()
        text = f'Reviewed: {self.reviewed_count} cards'
        if not self.practice and any(self.ratings.values()):
            text += (f"\n🟢 Easy: {self.ratings['easy']} · 🔵 Medium: {self.ratings['medium']}"
                     f" · 🔴 Hard: {self.ratings['hard']}")
        if remaining:
            text += f'\nRemaining: {remaining} cards in this review.'
        return text

    def show(self):
        self.last_grade = None
        self.revealed = False
        self.nonce = secrets.token_hex(6)
        while self.queue:
            card = self.db.execute('SELECT front,back FROM cards WHERE id=? AND user_id=?',(self.queue[0], self.owner)).fetchone()
            if card: break
            self.queue.pop(0)
        if not self.queue:
            self.deadline = None
            if self.header_id:
                self.clear_review_messages(time.time(), only_ids={self.header_id})
                self.header_id = None
            self.send('Review complete!\n'+self.review_summary())
            return
        self.voice_draft = None
        self.deadline = time.time() + 300
        prompt = re.sub(r'^(?:🇬🇧\s*)+', '', card[1].strip())
        header = f'📚 Review ({min(self.reviewed_count + 1, self.review_total)}/{self.review_total})'
        reuse, self.header_reuse_id = self.header_reuse_id, None
        if reuse:
            self.header_id = reuse   # the "N cards due" status message becomes the header
        edited = False
        if self.header_id:
            # One header message for the whole review; only its count is modified.
            try:
                self.api('editMessageText', chat_id=self.owner, message_id=self.header_id, text=header,
                         reply_markup={'inline_keyboard': []})
                edited = True
            except Exception as exc:
                edited = 'not modified' in str(exc).lower()
            if edited:
                self.track_review_message({'message_id': self.header_id})
            else:
                self.header_id = None
        self.header_reused = bool(reuse and edited)
        if not edited:
            sent_header = self.send_review(header)
            self.header_id = sent_header.get('message_id') if isinstance(sent_header, dict) else None
        self.prompt_text = '🇬🇧 <b><i>'+html.escape(prompt)+'</i></b>'
        sent = self.send_review(self.prompt_text, parse_mode='HTML', reply_markup={'inline_keyboard': [[{'text':'Show answer','callback_data':'flip:'+self.nonce}]]})
        self.prompt_id = sent.get('message_id') if isinstance(sent, dict) else None
        self.clear_reminders(time.time())
        with self.db:
            self.db.execute('UPDATE reminders SET token=NULL WHERE user_id=?', (self.owner,))

    def show_heard(self, transcript):
        # Put the transcript on the review card itself; Show answer then checks it.
        text = self.prompt_text + '\n\n🗣️ ' + html.escape(transcript)
        markup = {'inline_keyboard': [[{'text':'Show answer','callback_data':'flip:'+self.nonce}]]}
        if self.prompt_id:
            try:
                self.api('editMessageText', chat_id=self.owner, message_id=self.prompt_id,
                         text=text, parse_mode='HTML', reply_markup=markup)
                return
            except Exception:
                pass
        sent = self.send_review(text, parse_mode='HTML', reply_markup=markup)
        self.prompt_id = sent.get('message_id') if isinstance(sent, dict) else None

    def grade(self, answer='', correct=None, voice=False):
        if not self.queue or self.pending or self.last_grade:
            return
        ident = self.queue[0]
        card = self.db.execute('SELECT front,back FROM cards WHERE id=? AND user_id=?', (ident, self.owner)).fetchone()
        if not card:
            self.show(); return
        if correct is None:
            correct = matches(answer, card[0])
        row = self.db.execute('SELECT stage FROM schedule WHERE card_id=?', (ident,)).fetchone()
        previous = row[0] if row else -1
        self.voice_draft = None
        token = secrets.token_hex(6)
        self.last_grade = (token, ident, previous, correct, bool(answer))
        self.nonce = token  # invalidate voice jobs and old prompt buttons
        self.deadline = time.time() + 300
        buttons = [[{'text': '🟢 Easy', 'style': 'success', 'callback_data': 'correct:'+token}],
                   [{'text': '🔵 Medium', 'style': 'primary', 'callback_data': 'medium:'+token}],
                   [{'text': '🔴 Hard', 'style': 'danger', 'callback_data': 'hard:'+token}]]
        if self.practice:
            buttons = [[{'text': 'Next', 'callback_data': 'next:'+token}]]
        shown = html.escape(answer or 'No answer')
        if answer and not correct:
            try: shown = mark_answer(answer, card[0])
            except Exception: pass
        result = ('✅ ' if correct else '❌ ') + ('🗣️ ' if voice and answer else '') + shown
        prompt = re.sub(r'^(?:🇬🇧\s*)+', '', card[1].strip())
        self.send_review(f'(ID {ident}) <b>'+html.escape(prompt)+'</b>\n\n'+result+'\n\n✅ 🇩🇪 '+html.escape(card[0])
                         + ('\n\nRandom practice: due time and progress unchanged.' if self.practice else ''),
                         parse_mode='HTML', reply_markup={'inline_keyboard':buttons})

    def finish_grade(self, token, accept=False, rating=None):
        if not self.last_grade or self.last_grade[0] != token or self.pending:
            return
        _, ident, previous, correct, has_answer = self.last_grade
        if not self.queue or self.queue[0] != ident or (accept and (correct or not has_answer)):
            return
        now = time.time()
        if self.db.execute('SELECT 1 FROM cards WHERE id=? AND user_id=?', (ident, self.owner)).fetchone():
            stage = next_stage(previous, correct or accept)
            requeue = not self.practice and rating in ('medium', 'hard')
            with self.db:
                if requeue:
                    # Medium/Hard: the card counts as reviewed in this round, but comes due again
                    # soon (at least 30 minutes) so it appears in the next review.
                    if ident not in self.requeued:
                        if rating == 'hard':
                            stage = next_stage(previous, False)
                            due = now + max(1800, INTERVALS[stage])
                        else:
                            stage = previous
                            due = now + 1800
                        self.db.execute('INSERT OR REPLACE INTO schedule VALUES (?,?,?,0)', (ident, stage, due))
                    self.requeued.add(ident)
                elif not self.practice:
                    stage = next_stage(previous, rating == 'correct' if rating else correct or accept)
                    self.db.execute('INSERT OR REPLACE INTO schedule VALUES (?,?,?,0)', (ident, stage, now+INTERVALS[stage]))
                if not self.practice:
                    self.db.execute('DELETE FROM review_waiting WHERE card_id=?', (ident,))
            self.reviewed_count += 1
            if not self.practice:
                level = {'correct': 'easy', 'medium': 'medium', 'hard': 'hard'}.get(rating) or ('easy' if correct or accept else 'hard')
                self.ratings[level] += 1
        self.last_grade = None
        self.queue.pop(0)
        self.clear_review_messages(now, keep_header=True)
        self.show()

    def stop_review(self, now, message):
        summary = self.review_summary()
        self.clear_review_messages(now)
        if not self.practice:
            with self.db:
                self.db.executemany('UPDATE schedule SET notified=? WHERE card_id=?', [(now,i) for i in self.queue])
        self.queue = []
        self.nonce = None
        self.voice_draft = None
        self.last_grade = None
        self.deadline = None
        if message is not None:
            self.send(message+'\n\n'+summary)
        self.reviewed_count = 0
        self.ratings = {'easy': 0, 'medium': 0, 'hard': 0}
        self.requeued = set()

    def cancel_activity(self):
        self.pending = None
        self.card_search = None
        self.add_choice, self.add_text = False, None
        self.video_review = None
        self.stop_review(time.time(), None)
        self.status_batches = {}

    def expire_review(self, now):
        if self.queue and not self.pending and self.deadline is not None and now >= self.deadline:
            self.stop_review(now, 'Review stopped after five minutes without an answer. Saved progress kept; unfinished cards unchanged. /review opens today’s reviews and random practice.')
            return True
        return False

    def expire_waiting(self, now):
        # Deadlines are elapsed time, including quiet hours; never send overnight.
        rows = self.db.execute('SELECT s.card_id,s.stage FROM schedule s JOIN cards c ON c.id=s.card_id JOIN review_waiting w ON w.card_id=s.card_id WHERE c.user_id=? AND w.first_sent<=?', (self.owner, now-86400)).fetchall()
        with self.db:
            for ident, previous in rows:
                stage = next_stage(previous, False)
                self.db.execute('UPDATE schedule SET stage=?,due=?,notified=0 WHERE card_id=?', (stage,now+INTERVALS[stage],ident))
                self.db.execute('DELETE FROM review_waiting WHERE card_id=?', (ident,))

    def review_status(self):
        now = time.time()
        rows = self.db.execute('SELECT c.id,s.due,s.stage FROM cards c JOIN schedule s ON s.card_id=c.id WHERE c.user_id=? ORDER BY s.due,c.id', (self.owner,)).fetchall()
        self.status_batches = {}
        batch = [row for row in rows if row[1] <= now]
        token = secrets.token_hex(8)
        self.status_batches[token] = batch
        lines = [f'{len(batch)} cards due to review until now!']
        if not batch:
            lines.append('you reviewed all cards!' if rows else 'No cards yet. Use /add.')
        if self.queue:
            lines.append(f'Review in progress: {len(self.queue)} remaining. Finish or /cancel first.')
        buttons = [[{'text': 'Review All', 'callback_data': 'early:'+token}],
                   [{'text': 'Review my folders', 'callback_data': 'folders:'+token}]]
        self.send('\n'.join(lines), reply_markup={'inline_keyboard':buttons})

    def review_folders(self, token):
        if token not in self.status_batches:
            self.send('This status button is no longer current. Send /review again.')
            return
        buttons = []
        for fid, name in self.folders():
            count = self.db.execute('SELECT COUNT(*) FROM cards WHERE user_id=? AND folder_id=?', (self.owner, fid)).fetchone()[0]
            buttons.append([{'text': f'📁 {name} ({count})', 'callback_data': f'foldrev:{fid}'}])
        buttons.append([{'text': '← Back', 'callback_data': 'menu:review'}])
        self.send('🗂 Review my folders\nChoose a folder. Its cards are practised in random order; due times stay unchanged.',
                  reply_markup={'inline_keyboard': buttons})

    def find_card(self, front):
        return next((ident for ident, saved in self.db.execute('SELECT id,front FROM cards WHERE user_id=?', (self.owner,))
                     if self.phrase_key(saved) == self.phrase_key(front)), None)

    # --- saving media phrases / clips into folders ---
    def media_pick_start(self, kind, token, msg):
        video = msg.get('video') or {}
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO media_picks VALUES (?,?,?,?,?,?,NULL)',
                            (self.owner, token, kind, msg.get('message_id') or 0,
                             json.dumps(msg.get('reply_markup') or {}), video.get('file_id') or ''))
        folders = self.folders() if kind == 'c' else self.video_folders()
        buttons = [[{'text': name, 'callback_data': f'mcf:{token}:{kind}:{fid}'}] for fid, name in folders]
        buttons.append([{'text': NEW_FOLDER_LABEL if kind == 'c' else NEW_VIDEO_FOLDER_LABEL, 'callback_data': f'mcf:{token}:{kind}:new'}])
        result = self.send(f'Choose a {"folder" if kind == "c" else "My Videos folder"} for this {"flashcard" if kind == "c" else "video"}:',
                           reply_markup={'inline_keyboard': buttons})
        if isinstance(result, dict) and result.get('message_id'):
            with self.db:
                self.db.execute('UPDATE media_picks SET picker_id=? WHERE user_id=? AND token=? AND kind=?',
                                (result['message_id'], self.owner, token, kind))

    def mark_media_button(self, message_id, source, replacement, markup=None):
        """Swap one button of a clip message, keeping every other button."""
        if not message_id:
            return
        row = self.db.execute('SELECT markup FROM media_markups WHERE user_id=? AND message_id=?', (self.owner, message_id)).fetchone()
        try:
            keyboard = json.loads(row[0] if row else (markup or '{}')).get('inline_keyboard', [])
        except ValueError:
            return
        if not keyboard:
            return
        new = {'inline_keyboard': [[replacement if b.get('callback_data') == source else b for b in line] for line in keyboard]}
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO media_markups VALUES (?,?,?)', (self.owner, message_id, json.dumps(new)))
        self.api('editMessageReplyMarkup', chat_id=self.owner, message_id=message_id, reply_markup=new)

    def media_pick_done(self, kind, token, fid):
        row = self.db.execute('SELECT message_id,markup,file_id,picker_id FROM media_picks WHERE user_id=? AND token=? AND kind=?',
                              (self.owner, token, kind)).fetchone()
        if not row or not fid or (self.folder_name(fid) if kind == 'c' else self.video_folder_name(fid)) is None:
            self.send('This folder choice is no longer current. Tap the button under the clip again.')
            return
        message_id, markup, file_id, picker_id = row
        if kind == 'c':
            phrase = self.media.draft(self.owner, token) if self.media else None
            if not phrase:
                self.send('That phrase is unavailable. Please send the recording again.')
                return
            ident = self.add(*phrase, silent=True, folder=fid)
            if ident is None:
                return
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO media_saved_cards VALUES (?,?,?)', (self.owner, token, ident))
            source, replacement = 'mediacard:' + token, {'text': '✅Card Saved => Edit Card?', 'callback_data': f'edit:{ident}'}
        else:
            caption = self.media.clip(self.owner, token) if self.media else None
            if not caption or not file_id:
                self.send('That video is unavailable. Please send the recording again.')
                return
            with self.db:
                self.db.execute('INSERT OR IGNORE INTO saved_videos(user_id,folder_id,file_id,caption,token) VALUES (?,?,?,?,?)',
                                (self.owner, fid, file_id, caption, token))
            source, replacement = 'mediavid:' + token, {'text': '✅ Video saved', 'callback_data': 'vsaved:' + token}
        with self.db:
            self.db.execute('DELETE FROM media_picks WHERE user_id=? AND token=? AND kind=?', (self.owner, token, kind))
        if picker_id:
            try:
                self.api('deleteMessage', chat_id=self.owner, message_id=picker_id)
            except Exception:
                pass
        self.mark_media_button(message_id, source, replacement, markup)

    # --- My Videos: video folders, separate from flashcard folders ---
    VIDEO_PAGE = 5

    def video_general_id(self):
        row = self.db.execute('SELECT id FROM video_folders WHERE user_id=? AND name=? ORDER BY id', (self.owner, DEFAULT_FOLDER)).fetchone()
        if row:
            return row[0]
        return self.db.execute('INSERT INTO video_folders(user_id,name) VALUES (?,?)', (self.owner, DEFAULT_FOLDER)).lastrowid

    def video_folders(self):
        self.video_general_id()
        return self.db.execute('SELECT id,name FROM video_folders WHERE user_id=? ORDER BY id', (self.owner,)).fetchall()

    def video_folder_name(self, fid):
        row = self.db.execute('SELECT name FROM video_folders WHERE id=? AND user_id=?', (fid, self.owner)).fetchone()
        return row[0] if row else None

    def video_folder_labels(self):
        """(video folder id, button label like General⁵ᵛ: number of videos)."""
        counts = dict(self.db.execute('SELECT folder_id,COUNT(*) FROM saved_videos WHERE user_id=? GROUP BY folder_id', (self.owner,)))
        return [(fid, f'{name}{str(counts.get(fid, 0)).translate(SUPERSCRIPT)}ᵛ') for fid, name in self.video_folders()]

    def show_video_folder_menu(self, text='🎬 My Videos\nChoose a folder.'):
        labels = [label for _, label in self.video_folder_labels()]
        rows = [labels[i:i+2] for i in range(0, len(labels), 2)]
        rows += [[NEW_VIDEO_FOLDER_LABEL], [MAIN_MENU_LABEL]]
        self.send(text, reply_markup={
            'keyboard': [[{'text': label} for label in row] for row in rows],
            'resize_keyboard': True, 'is_persistent': True, 'one_time_keyboard': False})

    def video_folder_button(self, text):
        """Handle a tap on the My Videos keyboard; True when the text was one."""
        if text == NEW_VIDEO_FOLDER_LABEL:
            self.pending = ('folder_name', 'video')
            self.send('Send the name of the new video folder (max 30 characters). /cancel stops.')
            return True
        for fid, label in self.video_folder_labels():
            if text == label:
                self.show_video_folder(fid)
                return True
        return False

    def video_count(self, fid):
        return self.db.execute('SELECT COUNT(*) FROM saved_videos WHERE user_id=? AND folder_id=?', (self.owner, fid)).fetchone()[0]

    def editable_video_folder(self, fid):
        """Name of a user-created video folder; General is a fixed default."""
        if not fid or fid == self.video_general_id():
            return None
        return self.video_folder_name(fid)

    def show_video_folder(self, fid, message_id=None):
        name = self.video_folder_name(fid)
        if name is None:
            self.send('This video folder no longer exists.')
            return
        total = self.video_count(fid)
        buttons = [[{'text': '👁 Show', 'callback_data': f'vshow:{fid}:0'}]]
        if total:
            buttons.append([{'text': '🎲 Practise', 'callback_data': f'foldvid:{fid}'}])
        if self.editable_video_folder(fid):
            buttons.append([{'text': '✏️ Rename', 'callback_data': f'vfren:{fid}'},
                            {'text': '🗑 Delete', 'callback_data': f'vfdel:{fid}'}])
        text = f'🎬 My Videos / {name}\n🎬 {total} video{"" if total == 1 else "s"}'
        markup = {'inline_keyboard': buttons}
        if message_id is not None:
            self.api('editMessageText', chat_id=self.owner, message_id=message_id, text=text, reply_markup=markup)
        else:
            self.send(text, reply_markup=markup)

    def start_rename_video_folder(self, fid):
        name = self.editable_video_folder(fid)
        if name is None:
            self.send('This video folder no longer exists or cannot be renamed.')
            return
        self.pending = ('video_folder_rename', fid)
        self.send(f'Send the new name for “{name}” (max 30 characters). /cancel stops.')

    def rename_video_folder(self, fid, text):
        old = self.editable_video_folder(fid)
        if old is None:
            self.pending = None
            self.send('This video folder no longer exists or cannot be renamed.')
            return
        name = self.valid_folder_name(text, own_id=fid, video=True)
        if name is None:
            return
        with self.db:
            self.db.execute('UPDATE video_folders SET name=? WHERE id=? AND user_id=?', (name, fid, self.owner))
        self.pending = None
        self.show_video_folder_menu(f'✏️ Video folder “{old}” renamed to “{name}”.\n🎬 My Videos')

    def ask_delete_video_folder(self, fid):
        name = self.editable_video_folder(fid)
        if name is None:
            self.send('This video folder no longer exists or cannot be deleted.')
            return
        count = self.video_count(fid)
        self.send(f'Delete folder “{name}” and its {count} video{"" if count == 1 else "s"}? This cannot be undone.',
                  reply_markup={'inline_keyboard': [[
                      {'text': '🗑 Delete folder and videos', 'callback_data': f'vfdelyes:{fid}'},
                      {'text': 'Keep folder', 'callback_data': f'vopen:{fid}'}]]})

    def delete_video_folder(self, fid):
        name = self.editable_video_folder(fid)
        if name is None:
            self.send('This video folder no longer exists or cannot be deleted.')
            return
        count = self.video_count(fid)
        with self.db:
            self.db.execute('DELETE FROM saved_videos WHERE user_id=? AND folder_id=?', (self.owner, fid))
            self.db.execute('DELETE FROM video_folders WHERE id=? AND user_id=?', (fid, self.owner))
        self.show_video_folder_menu(f'🗑 Folder “{name}” and its {count} video{"" if count == 1 else "s"} deleted.\n🎬 My Videos')

    def show_saved_videos(self, fid, page, message_id=None):
        """Send one page of saved videos (5 at a time) followed by a Back/Next message."""
        name = self.video_folder_name(fid)
        if name is None:
            self.send('This video folder no longer exists.')
            return
        total = self.video_count(fid)
        page = max(0, min(page, max(0, (total - 1) // self.VIDEO_PAGE)))
        # Remove the previous page so the chat does not fill up.
        old = [m for m in getattr(self, 'video_list_ids', []) if m]
        if message_id and message_id not in old:
            old.append(message_id)
        if old:
            try:
                self.api('deleteMessages', chat_id=self.owner, message_ids=old)
            except Exception:
                pass
        self.video_list_ids = []
        if not total:
            self.send(f'🎬 My Videos / {name}\nNo saved videos here.', reply_markup={'inline_keyboard': [
                [{'text': '⬅️ Folder', 'callback_data': f'vopen:{fid}'}]]})
            return
        rows = self.db.execute('SELECT file_id,caption FROM saved_videos WHERE user_id=? AND folder_id=? ORDER BY id LIMIT ? OFFSET ?',
                               (self.owner, fid, self.VIDEO_PAGE, page * self.VIDEO_PAGE)).fetchall()
        for n, (file_id, caption) in enumerate(rows, page * self.VIDEO_PAGE + 1):
            try:
                result = self.api('sendVideo', chat_id=self.owner, video=file_id, caption=(f'🎬 {n}/{total}\n\n{caption}')[:1024])
            except Exception:
                result = self.api('sendMessage', chat_id=self.owner, text=f'🎬 {n}/{total}: I couldn’t load this video.')
            self.track_command_message(result)
            if isinstance(result, dict) and result.get('message_id'):
                self.video_list_ids.append(result['message_id'])
        nav = []
        if page:
            nav.append({'text': '← Back', 'callback_data': f'vshow:{fid}:{page-1}'})
        if (page + 1) * self.VIDEO_PAGE < total:
            nav.append({'text': 'Next →', 'callback_data': f'vshow:{fid}:{page+1}'})
        buttons = [nav] if nav else []
        buttons.append([{'text': '⬅️ Folder', 'callback_data': f'vopen:{fid}'}])
        result = self.send(f'🎬 {name} · videos {page * self.VIDEO_PAGE + 1}–{page * self.VIDEO_PAGE + len(rows)} of {total}',
                           reply_markup={'inline_keyboard': buttons})
        if isinstance(result, dict) and result.get('message_id'):
            self.video_list_ids.append(result['message_id'])

    def start_video_review(self, fid):
        if self.queue or self.pending:
            self.send('Finish or /cancel your current activity first.')
            return
        ids = [r[0] for r in self.db.execute('SELECT id FROM saved_videos WHERE user_id=? AND folder_id=?', (self.owner, fid))]
        if not ids or self.video_folder_name(fid) is None:
            self.send('No saved videos in this folder yet.')
            return
        random.shuffle(ids)
        self.video_review = dict(nonce=secrets.token_hex(6), ids=ids, i=0, revealed=False, message_id=None, caption='')
        self.show_video()

    def show_video(self):
        vr = self.video_review
        while vr['i'] < len(vr['ids']):
            row = self.db.execute('SELECT file_id,caption FROM saved_videos WHERE id=? AND user_id=?', (vr['ids'][vr['i']], self.owner)).fetchone()
            if row:
                break
            vr['i'] += 1
        else:
            self.video_review = None
            self.send('🎬 Video review finished.')
            return
        vr['revealed'], vr['caption'] = False, row[1]
        header = f"🎬 {vr['i'] + 1}/{len(vr['ids'])}"
        try:
            result = self.api('sendVideo', chat_id=self.owner, video=row[0], caption=header,
                              reply_markup={'inline_keyboard': [[{'text': 'Next ▶', 'callback_data': 'vnext:' + vr['nonce']}]]})
        except Exception:
            self.send('I couldn’t load this video. Skipping it.')
            vr['i'] += 1
            self.show_video()
            return
        self.track_command_message(result)
        vr['message_id'] = result.get('message_id') if isinstance(result, dict) else None

    def video_next(self, nonce):
        vr = self.video_review
        if not vr or vr['nonce'] != nonce:
            self.send('This video practice is no longer current. Open 🎬 My Videos and start it again.')
            return
        message_id = vr['message_id']
        if not vr['revealed']:
            vr['revealed'] = True
            last = vr['i'] + 1 >= len(vr['ids'])
            if message_id:
                self.api('editMessageCaption', chat_id=self.owner, message_id=message_id,
                         caption=(f"🎬 {vr['i'] + 1}/{len(vr['ids'])}\n\n{vr['caption']}")[:1024],
                         reply_markup={'inline_keyboard': [[{'text': '✅ Finish' if last else 'Next video ▶', 'callback_data': 'vnext:' + nonce}]]})
            return
        if message_id:
            try:
                self.api('editMessageReplyMarkup', chat_id=self.owner, message_id=message_id, reply_markup={'inline_keyboard': []})
            except Exception:
                pass
        vr['i'] += 1
        self.show_video()

    def start_random(self, folder=0):
        if self.queue or self.pending:
            self.send('Finish or /cancel your current activity first.')
            return
        if folder and self.folder_name(folder) is None:
            self.send('This folder no longer exists. Send /review again.')
            return
        self.practice = True
        self.reviewed_count = 0
        self.ratings = {'easy': 0, 'medium': 0, 'hard': 0}
        self.requeued = set()
        scope, args = (' AND folder_id=?', (self.owner, folder)) if folder else ('', (self.owner,))
        self.queue = [r[0] for r in self.db.execute('SELECT id FROM cards WHERE user_id=?'+scope+' ORDER BY id', args)]
        random.shuffle(self.queue)
        self.review_total = len(self.queue)
        self.status_batches = {}
        if self.queue:
            self.show()
            return bool(self.queue)
        else:
            self.practice = False
            self.send('No cards in this folder yet.' if folder else 'No cards yet. Use /add.')

    def start_early(self, token):
        batch = self.status_batches.get(token)
        if token not in self.status_batches:
            self.send('This status button is no longer current. Send /review again.')
            return
        if self.queue or self.pending:
            self.send('Finish or /cancel your current activity first, then press Start.')
            return
        if not batch:
            self.send('you reviewed all cards!')
            return
        self.practice = False
        self.expire_waiting(time.time())
        # A snapshot cannot pull in newly rescheduled or other users' cards.
        current = set(self.db.execute('SELECT c.id,s.due,s.stage FROM cards c JOIN schedule s ON s.card_id=c.id WHERE c.user_id=?', (self.owner,)))
        self.reviewed_count = 0
        self.ratings = {'easy': 0, 'medium': 0, 'hard': 0}
        self.requeued = set()
        self.queue = [row[0] for row in batch if row in current]
        self.review_total = len(self.queue)
        self.status_batches = {}
        self.last_grade = None
        with self.db:
            self.db.executemany('DELETE FROM review_waiting WHERE card_id=?', [(i,) for i in self.queue])
        if self.queue:
            self.show()
            return bool(self.queue)
        else:
            self.send('Those cards have changed. Send /review for updated review times.')

    def start_scheduled(self, token):
        row = self.db.execute('SELECT token FROM reminders WHERE user_id=?', (self.owner,)).fetchone()
        if not row or not token or row[0] != token:
            self.send('This reminder is no longer current. Use the newest Start button or /review.')
            return
        if self.queue or self.pending:
            self.send('Finish or /cancel your current activity first, then press Start.')
            return
        self.practice = False
        self.expire_waiting(time.time())
        self.reviewed_count = 0
        self.ratings = {'easy': 0, 'medium': 0, 'hard': 0}
        self.requeued = set()
        self.queue = [r[0] for r in self.db.execute('SELECT c.id FROM cards c JOIN schedule s ON s.card_id=c.id JOIN review_waiting w ON w.card_id=c.id WHERE c.user_id=? AND s.due<=? ORDER BY s.due,c.id', (self.owner,time.time()))]
        self.review_total = len(self.queue)
        with self.db:
            self.db.executemany('DELETE FROM review_waiting WHERE card_id=?', [(i,) for i in self.queue])
            self.db.execute('UPDATE reminders SET token=NULL WHERE user_id=?', (self.owner,))
        if self.queue:
            self.show()
        else:
            self.send('No cards from this reminder remain due.')

    def tick(self, now):
        self.expire_review(now)
        enabled = self.db.execute('SELECT enabled FROM review_settings WHERE user_id=?', (self.owner,)).fetchone()
        if not enabled or not enabled[0]:
            return
        self.expire_waiting(now)
        if self.queue or self.pending:
            return
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO reminders(user_id,timezone) VALUES (?,?)', (self.owner, default_timezone()))
        timezone, last_slot = self.db.execute('SELECT timezone,slot FROM reminders WHERE user_id=?', (self.owner,)).fetchone()
        local = datetime.fromtimestamp(now, ZoneInfo(timezone))
        if local.hour < 7 or local.hour > 22:
            return
        slot_hour = local.hour
        slot = f'{local.date()}:{slot_hour:02d}'
        if last_slot == slot:
            return
        rows = self.db.execute('SELECT c.id FROM cards c JOIN schedule s ON c.id=s.card_id WHERE c.user_id=? AND s.due<=? ORDER BY s.due,c.id', (self.owner,now)).fetchall()
        if rows:
            token = secrets.token_hex(8)
            # Failed sends keep the old button, slot and missed-start deadlines.
            result = self.api('sendMessage', chat_id=self.owner,
                              text=f'{len(rows)} cards need review now.',
                              reply_markup={'inline_keyboard': [[{'text':'Start','callback_data':'scheduled:'+token}]]})
            message_id = result.get('message_id') if isinstance(result, dict) else None
            with self.db:
                self.db.executemany('INSERT OR IGNORE INTO review_waiting VALUES (?,?)', [(r[0],now) for r in rows])
                self.db.execute('UPDATE reminders SET slot=?,token=? WHERE user_id=?', (slot,token,self.owner))
                if message_id:
                    self.db.execute('INSERT OR REPLACE INTO reminder_messages VALUES (?,?,?)', (self.owner,message_id,now))
            self.clear_reminders(now, keep_id=message_id)
        else:
            with self.db:
                self.db.execute('UPDATE reminders SET slot=?,token=NULL WHERE user_id=?', (slot,self.owner))
            self.clear_reminders(now)

    def start_edit(self, ident):
        self.pending = None
        card = self.db.execute('SELECT front,back FROM cards WHERE id=? AND user_id=?', (ident, self.owner)).fetchone()
        if not card:
            self.send('Card not found. Find your card ID with /list.')
            return
        self.last_grade = None
        self.pending = ('edit_front', (ident, *card))
        template = html.escape(f'/edit {ident}\n{card[0]} > {card[1]}')
        self.send(f'Copy, modify and send back:\n<pre>{template}</pre>', parse_mode='HTML')

    def quick_edit(self, ident, text):
        if '>' not in text:
            self.send('Use /edit ID followed by German > English. No changes saved.')
            return
        front, back = (side.strip() for side in text.split('>', 1))
        if not all(0 < len(side) <= 1800 for side in (front, back)):
            self.send('Each side must contain 1–1800 characters. No changes saved.')
            return
        if not self.db.execute('SELECT 1 FROM cards WHERE id=? AND user_id=?', (ident, self.owner)).fetchone():
            self.send('Card not found. Find your card ID with /list.')
            return
        self.last_grade = None
        self.pending = ('edit_back', (ident, front, back))
        self.edit_input(back)

    def edit_input(self, text, skip=False):
        stage, (ident, front, back) = self.pending
        if not skip and not 0 < len(text.strip()) <= 1800:
            self.send('Each side must contain 1–1800 characters. Try again or /cancel.')
            return
        if stage == 'edit_front':
            self.pending = ('edit_back', (ident, front if skip else text.strip(), back))
            self.send(f'Translation: {back}\n\nSend the new translation, or /skip to keep it. /cancel discards changes.')
            return
        try:
            with self.db:
                cur = self.db.execute('UPDATE cards SET front=?,back=? WHERE id=? AND user_id=?',
                                      (front, back if skip else text.strip(), ident, self.owner))
        except sqlite3.IntegrityError:
            self.send('That card already exists. Send a different translation or /cancel. No changes saved.')
            return
        self.pending = None
        self.send('Card updated.' if cur.rowcount else 'Card not found. No changes saved.')
        # Refresh the current review so old answers/buttons cannot grade edited text.
        if cur.rowcount and self.queue and self.queue[0] == ident:
            self.show()

    def handle(self, update):
        cb = update.get('callback_query')
        msg = cb.get('message', {}) if cb else update.get('message', {})
        sender = cb.get('from', {}) if cb else msg.get('from', {})
        chat = msg.get('chat', {})
        if sender.get('id') != self.owner or chat.get('id') != self.owner or chat.get('type') != 'private':
            return
        self.expire_review(time.time())
        if cb:
            # Also remember pre-update picker screens once interacted with.
            self.track_command_message(msg)
            self.api('answerCallbackQuery', callback_query_id=cb['id'])
            action, _, nonce = cb.get('data','').partition(':')
            if action == 'menu' and nonce in dict(MENU_COMMANDS):
                self.handle({'message': {'from': sender, 'chat': chat, 'text': '/'+nonce}})
                return
            if action == 'pick':
                operation, _, page = nonce.partition(':')
                page, _, folder = page.partition(':')
                folder = folder or '0'
                if (operation in ('edit', 'delete', 'list') and page.isascii() and page.isdigit() and len(page) < 7
                        and folder.isascii() and folder.isdigit() and len(folder) < 19):
                    self.choose_card(operation, int(page), message_id=msg.get('message_id'), folder=int(folder))
                return
            if action == 'addfolder':
                if not self.add_choice:
                    self.send('This folder choice is no longer current. Send /add again.')
                elif nonce == 'new':
                    self.pending = ('folder_name', 'add')
                    self.send('Send the name of the new folder (max 30 characters). /cancel stops.')
                elif nonce.isascii() and nonce.isdigit() and len(nonce) <= 18:
                    self.use_add_folder(int(nonce))
                return
            if action in ('folderren', 'folderdel', 'folderdelyes'):
                if not (nonce.isascii() and nonce.isdigit() and len(nonce) <= 18):
                    return
                if action == 'folderren':
                    self.start_rename_folder(int(nonce))
                elif action == 'folderdel':
                    self.ask_delete_folder(int(nonce))
                else:
                    self.delete_folder(int(nonce))
                return
            if action == 'search' and nonce == 'edit':
                self.cancel_activity()
                self.clear_command_messages()
                self.show_menu(command='edit')
                self.pending = ('search', '')
                self.send('Send a German word or sentence to search your cards.')
                return
            if action in ('deleteask', 'deleteyes') and nonce.isascii() and nonce.isdigit() and len(nonce) <= 18:
                card = self.db.execute('SELECT front FROM cards WHERE id=? AND user_id=?', (int(nonce), self.owner)).fetchone()
                if not card:
                    self.send('Card not found.'); return
                if action == 'deleteask':
                    self.send('Delete this card?\n'+card[0], reply_markup={'inline_keyboard': [[
                        {'text': '🗑 Delete', 'callback_data': 'deleteyes:'+nonce},
                        {'text': 'Keep card', 'callback_data': 'menu:start'}]]})
                else:
                    self.handle({'message': {'from': sender, 'chat': chat, 'text': '/delete '+nonce}})
                return
            if action == 'folders':
                current = nonce in self.status_batches
                self.review_folders(nonce)
                if current and msg.get('message_id'):
                    # Clear the "N cards due" message once the folder list is shown.
                    self.track_review_message(msg)
                    self.clear_review_messages(time.time(), only_ids={msg['message_id']})
                return
            if action == 'vopen' and nonce.isascii() and nonce.isdigit() and len(nonce) <= 18:
                if msg.get('message_id') in getattr(self, 'video_list_ids', []):
                    # Leaving the video list: drop the videos, then show the folder as a new message.
                    ids, self.video_list_ids = self.video_list_ids, []
                    try:
                        self.api('deleteMessages', chat_id=self.owner, message_ids=ids)
                    except Exception:
                        pass
                    self.show_video_folder(int(nonce))
                else:
                    self.show_video_folder(int(nonce), message_id=msg.get('message_id'))
                return
            if action == 'vshow':
                fid, _, page = nonce.partition(':')
                if fid.isascii() and fid.isdigit() and len(fid) <= 18 and page.isascii() and page.isdigit() and len(page) < 7:
                    self.show_saved_videos(int(fid), int(page), message_id=msg.get('message_id'))
                return
            if action in ('vfren', 'vfdel', 'vfdelyes'):
                if not (nonce.isascii() and nonce.isdigit() and len(nonce) <= 18):
                    return
                if action == 'vfren':
                    self.start_rename_video_folder(int(nonce))
                elif action == 'vfdel':
                    self.ask_delete_video_folder(int(nonce))
                else:
                    self.delete_video_folder(int(nonce))
                return
            if action == 'foldvid' and nonce.isascii() and nonce.isdigit() and len(nonce) <= 18:
                self.start_video_review(int(nonce))
                return
            if action == 'vnext':
                self.video_next(nonce)
                return
            if action == 'mcf':
                token, _, rest = nonce.partition(':')
                kind, _, fid = rest.partition(':')
                if kind in ('c', 'v') and re.fullmatch(r'[\w-]{1,40}', token):
                    if fid == 'new':
                        self.pending = ('folder_name', f'media:{kind}:{token}')
                        self.send('Send the name of the new folder (max 30 characters). /cancel stops.')
                    elif fid.isascii() and fid.isdigit() and len(fid) <= 18:
                        self.media_pick_done(kind, token, int(fid))
                return
            if action == 'foldcards':
                action = 'foldrev'
            if action in ('random', 'early', 'foldrev'):
                if action == 'foldrev':
                    if not (nonce.isascii() and nonce.isdigit() and len(nonce) <= 18):
                        return
                elif action == 'random' and nonce not in self.status_batches:
                    self.send('This status button is no longer current. Send /review again.')
                    return
                self.header_reuse_id, self.header_reused = msg.get('message_id'), False
                started = (self.start_random(int(nonce)) if action == 'foldrev' else
                           self.start_random() if action == 'random' else self.start_early(nonce))
                self.header_reuse_id = None
                if started and msg.get('message_id') and not self.header_reused:
                    # Remove only the originating summary, after sending the first
                    # card; retain the separate persistent-keyboard carrier.
                    self.track_review_message(msg)
                    self.clear_review_messages(time.time(), only_ids={msg['message_id']})
                return
            if action == 'scheduled':
                self.start_scheduled(nonce)
                return
            if action == 'edit' and nonce.isascii() and nonce.isdigit() and len(nonce) <= 18:
                self.handle({'message': {'from': sender, 'chat': chat, 'text': f'/edit {nonce}'}})
                return
            if action in ('correct', 'medium', 'hard'):
                self.finish_grade(nonce, rating=action)
                return
            if action in ('accept', 'next'):
                self.finish_grade(nonce, accept=action == 'accept')
                return
            if self.last_grade:
                return
            if not self.queue or nonce != self.nonce or self.pending:
                return
            if action == 'flip':
                draft = self.voice_draft
                self.clear_review_messages(time.time(), keep_header=True)
                if draft:
                    self.grade(draft, voice=True)
                else:
                    self.grade(correct=False)
            elif action == 'voiceconfirm' and self.voice_draft is not None:
                self.clear_voice_notices()
                self.grade(self.voice_draft, voice=True)
            elif action == 'voiceretry':
                self.voice_draft = None
                self.nonce = secrets.token_hex(6)
                self.show()
            return
        text = msg.get('text','').strip()
        if not text:
            self.send('Please send text. Use /help for commands.'); return
        parts = text.split(None, 1)
        first, rest = parts[0], parts[1] if len(parts) > 1 else ''
        command = first.split('@')[0].lower()
        if command in {'/'+name for name, _ in MENU_COMMANDS} | {'/menu'}:
            if command != '/cancel':
                self.cancel_activity()
            # Include the tapped command itself, and replace the deleted keyboard
            # carrier before sending screens with inline card buttons.
            self.track_command_message(msg)
            self.clear_command_messages()
            if command not in ('/start', '/menu', '/help', '/list', '/videos'):
                self.show_menu(command=command[1:])
        else:
            self.track_command_message(msg)
        if command in ('/start','/menu','/help'):
            self.show_menu(guide=command == '/help', command=command[1:])
        elif command == '/review':
            self.review_status()
        elif command == '/cancel':
            self.pending = None
            self.card_search = None
            self.stop_review(time.time(), 'Cancelled. /review shows today’s reviews.')
        elif command == '/add':
            self.pending = None
            if '>' in rest or '|' in rest:
                self.ask_folder(rest)
            else:
                self.ask_folder()
        elif command == '/edit':
            if not rest:
                self.choose_card('edit'); return
            edit_parts = rest.split(None, 1)
            ident = edit_parts[0] if edit_parts else ''
            if not ident.isascii() or not ident.isdigit() or len(ident) > 18:
                self.send('Use /edit ID. Find the card ID with /list.'); return
            if len(edit_parts) == 2:
                self.quick_edit(int(ident), edit_parts[1])
            else:
                self.start_edit(int(ident))
        elif command == '/skip' and self.pending and self.pending[0].startswith('edit_'):
            self.edit_input('', skip=True)
        elif command == '/pause':
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO review_settings VALUES (?,0)', (self.owner,))
                self.db.execute('DELETE FROM review_waiting WHERE card_id IN (SELECT id FROM cards WHERE user_id=?)', (self.owner,))
                self.db.execute('UPDATE reminders SET token=NULL WHERE user_id=?', (self.owner,))
            self.queue = []
            self.nonce = None
            self.send('Automatic reviews paused. Adding a card resumes them; /review lets you review manually.')
        elif command == '/list':
            self.show_folder_menu()
        elif command == '/videos':
            self.show_video_folder_menu()
        elif command == '/delete':
            if not rest:
                self.choose_card('delete'); return
            if not rest.isascii() or not rest.isdigit() or len(rest)>18:
                self.send('Use /delete ID. Find the card ID with /list.'); return
            with self.db:
                cur = self.db.execute('DELETE FROM cards WHERE id=? AND user_id=?',(int(rest), self.owner))
                if cur.rowcount:
                    self.db.execute('DELETE FROM schedule WHERE card_id=?', (int(rest),))
                    self.db.execute('DELETE FROM review_waiting WHERE card_id=?', (int(rest),))
            if cur.rowcount:
                self.last_grade = None
                if self.queue and self.queue[0] == int(rest):
                    self.show()
            self.send('Card deleted.' if cur.rowcount else 'Card not found.')
        elif not text.startswith('/') and not self.queue and not self.pending and (self.folder_button(text) or self.video_folder_button(text)):
            pass
        elif text.startswith('/'):
            self.send('Unknown command. Use /help.')
        elif self.pending:
            if self.pending[0] == 'search':
                if len(text) > 1800:
                    self.send('Please keep your search under 1801 characters.')
                    return
                self.pending = None
                self.card_search = text
                self.clear_command_messages()
                self.show_menu(command='edit')
                self.choose_card('edit')
                return
            if self.pending[0] == 'folder_name':
                self.create_folder(text, self.pending[1])
                return
            if self.pending[0] == 'folder_rename':
                self.rename_folder(self.pending[1], text)
                return
            if self.pending[0] == 'video_folder_rename':
                self.rename_video_folder(self.pending[1], text)
                return
            if self.pending[0].startswith('edit_'):
                self.edit_input(text)
                return
            if len(text)>1800:
                self.send('Please keep this side under 1801 characters.'); return
            stage, front = self.pending
            if stage == 'front':
                self.pending = ('back',text)
                self.send('Now send the meaning or answer (back of the card).')
            else:
                self.pending = None
                self.add(front,text,folder=self.add_folder)
        elif self.queue:
            self.track_review_message(msg)
            if self.last_grade:
                return
            if len(text) > 1800:
                self.send('Please keep your answer under 1801 characters.'); return
            self.grade(text)
        else:self.send('Use /add to save a card or /review to practice.')


class MultiUserBot:
    """Invite-only accounts with distinct cards and in-memory review state."""
    def __init__(self, db, api, media=None, voice=None):
        self.db, self.api, self.media = db, api, media
        self.voice = voice
        initial = Bot(db, api)
        initial.media = media
        self.sessions = {initial.owner: initial}

    def handle(self, update):
        cb = update.get('callback_query')
        msg = cb.get('message', {}) if cb else update.get('message', {})
        sender = cb.get('from', {}) if cb else msg.get('from', {})
        uid = sender.get('id')
        chat = msg.get('chat', {})
        if not isinstance(uid, int) or chat.get('type') != 'private' or chat.get('id') != uid:
            return
        text = msg.get('text', '').strip()
        linked = False
        if not cb and text.startswith('/start '):
            token = text.split(' ', 1)[1]
            with self.db:
                used = self.db.execute('DELETE FROM invites WHERE token=? AND expires>?', (token, int(time.time())))
                if used.rowcount:
                    self.db.execute('INSERT OR IGNORE INTO users VALUES (?)', (uid,))
                    linked = True
        if not self.db.execute('SELECT 1 FROM users WHERE id=?', (uid,)).fetchone():
            return
        # Reply-keyboard buttons arrive as text, not callbacks. Normalize before
        # media/pending-answer routing so Cancel and other commands work there.
        keyboard_command = {label: '/'+command for command, label in MENU_COMMANDS}.get(text)
        if not cb and keyboard_command:
            msg = dict(msg, text=keyboard_command)
            update = dict(update, message=msg)
        if uid not in self.sessions:
            self.sessions[uid] = Bot(self.db, self.api, uid)
            self.sessions[uid].media = self.media
        session = self.sessions[uid]
        session.media = self.media
        session.expire_review(time.time())
        if not cb:
            command = msg.get('text', '').split(None, 1)
            command = command[0].split('@')[0].lower() if command else ''
            if self.media and command in {'/'+name for name, _ in MENU_COMMANDS} | {'/menu'} and command != '/cancel':
                self.media.handle(uid, dict(msg, text='/cancel'))
        if cb and cb.get('data', '').startswith('menu:'):
            command = cb['data'].partition(':')[2]
            if command in dict(MENU_COMMANDS):
                self.api('answerCallbackQuery', callback_query_id=cb['id'])
                # Re-enter the full router so Cancel also stops media jobs.
                self.handle({'message': {'from': sender, 'chat': chat, 'text': '/'+command}})
            return
        if cb and cb.get('data', '').startswith('mediacard:') and self.media:
            token = cb['data'].split(':', 1)[1]
            phrase = self.media.draft(uid, token)
            self.api('answerCallbackQuery', callback_query_id=cb['id'])
            if phrase:
                saved = self.db.execute('SELECT c.id FROM media_saved_cards m JOIN cards c ON c.id=m.card_id AND c.user_id=m.user_id WHERE m.user_id=? AND m.token=?', (uid, token)).fetchone()
                ident = saved[0] if saved else session.find_card(phrase[0])
                if ident is not None:
                    # Already saved (or the phrase already exists): link it, no folder question.
                    with self.db:
                        self.db.execute('INSERT OR REPLACE INTO media_saved_cards VALUES (?,?,?)', (uid, token, ident))
                    session.mark_media_button(msg.get('message_id'), cb['data'],
                                              {'text': '✅Card Saved => Edit Card?', 'callback_data': f'edit:{ident}'},
                                              json.dumps(msg.get('reply_markup') or {}))
                else:
                    session.media_pick_start('c', token, msg)
            else:
                session.send('That phrase is unavailable. Please send the recording again.')
            return
        if cb and cb.get('data', '').startswith('mediavid:') and self.media:
            token = cb['data'].split(':', 1)[1]
            self.api('answerCallbackQuery', callback_query_id=cb['id'])
            if not self.media.clip(uid, token) or not (msg.get('video') or {}).get('file_id'):
                session.send('That video is unavailable. Please send the recording again.')
            elif self.db.execute('SELECT 1 FROM saved_videos WHERE user_id=? AND token=?', (uid, token)).fetchone():
                session.mark_media_button(msg.get('message_id'), cb['data'],
                                          {'text': '✅ Video saved', 'callback_data': 'vsaved:' + token},
                                          json.dumps(msg.get('reply_markup') or {}))
            else:
                session.media_pick_start('v', token, msg)
            return
        if cb and cb.get('data', '').startswith('vsaved:'):
            self.api('answerCallbackQuery', callback_query_id=cb['id'])
            return
        if not cb and 'voice' in msg and session.queue and not session.pending and not session.last_grade and self.voice:
            session.deadline = time.time() + 300
            session.track_review_message(msg)
            notice = self.voice.submit(uid, session.nonce, msg['voice'])
            session.track_voice_notice(notice)
            return
        if self.media and self.media.handle(uid, msg, cb):
            return
        if linked:
            self.sessions[uid].send('Connected! This account has its own private flashcards.')
            self.sessions[uid].show_menu()
        else:
            self.sessions[uid].handle(update)

    def tick(self):
        for session in self.sessions.values():
            session.expire_review(time.time())
        if self.voice:
            for uid, nonce, transcript in self.voice.results():
                session = self.sessions.get(uid)
                if not session or not session.queue or session.pending or session.last_grade or session.nonce != nonce:
                    continue
                if not transcript:
                    session.send_review('I couldn’t transcribe that. Try voice again or type your answer. Progress unchanged.')
                    continue
                session.deadline = time.time() + 300
                card = self.db.execute('SELECT front,back FROM cards WHERE id=? AND user_id=?', (session.queue[0], uid)).fetchone()
                if card and matches(transcript, card[0]):
                    session.clear_voice_notices()
                    session.grade(transcript, voice=True)
                    continue
                session.voice_draft = transcript
                session.clear_voice_notices()
                session.show_heard(transcript)
        for (uid,) in self.db.execute('SELECT user_id FROM review_settings WHERE enabled=1').fetchall():
            if uid not in self.sessions:
                self.sessions[uid] = Bot(self.db,self.api,uid)
            self.sessions[uid].tick(time.time())


def main():
    os.umask(0o077)
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    lock = open(STATE/'bot.lock','w')
    try:fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:raise SystemExit('Bot already running')
    if OWNER <= 0:raise SystemExit('Set DEUTSCH_BOT_OWNER_ID to your numeric Telegram user ID')
    validate()  # timezone, Whisper model and thread settings
    # The token never reaches child processes (media pipeline, voice worker).
    token = os.environ.pop('TELEGRAM_BOT_TOKEN', '').strip()
    if not token:
        token_file = STATE/'token'
        if not token_file.is_file():raise SystemExit('Set TELEGRAM_BOT_TOKEN or create the token file in DEUTSCH_BOT_STATE')
        token = token_file.read_text().strip()
    from media_bot import TelegramAPI, MediaManager
    api = TelegramAPI(token)
    identity = api('getMe')
    expected = os.environ.get('DEUTSCH_BOT_USERNAME', '').strip().lstrip('@').lower()
    if expected and identity.get('username','').lower() != expected:raise SystemExit('Unexpected bot identity')
    if api('getWebhookInfo').get('url'):raise SystemExit('Existing webhook detected; left unchanged')
    db = sqlite3.connect(STATE/'cards.sqlite3')
    from voice_review import VoiceAnswers
    bot = MultiUserBot(db, api, MediaManager(api, STATE), VoiceAnswers(api, STATE))
    commands = [('menu', 'Open command buttons')] + [
        (command, label) for command, label in MENU_COMMANDS if command not in {'pause', 'cancel'}]
    api('setMyCommands',commands=[{'command':c,'description':d} for c,d in commands])
    row = db.execute("SELECT value FROM meta WHERE key='offset'").fetchone()
    offset = int(row[0]) if row else 0
    print('Ready: @'+identity['username'],flush=True)
    while True:
        try:
            bot.tick()
            for update in api('getUpdates',offset=offset,timeout=10,allowed_updates=['message','callback_query']):
                bot.handle(update)
                offset = update['update_id']+1
                with db:db.execute("INSERT OR REPLACE INTO meta VALUES ('offset',?)",(str(offset),))
        except Exception as exc:
            # Exception text may include credential-bearing URLs; never log it.
            print('Retrying after '+type(exc).__name__,flush=True)
            time.sleep(5)

if __name__ == '__main__': main()
