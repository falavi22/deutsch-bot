"""Bounded background media jobs. No Codex/OpenClaw API dependency."""
import json
from contextlib import closing
import math
import os
from pathlib import Path
import queue
import secrets
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

MAX_BYTES = 19 * 1024 * 1024

def clock_label(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f'{minutes}:{seconds:02d}'


class TelegramAPI:
    def __init__(self, token):
        self.base = 'https://api.telegram.org/bot' + token + '/'
        self.files = 'https://api.telegram.org/file/bot' + token + '/'

    def __call__(self, method, **params):
        data = json.dumps(params).encode()
        req = urllib.request.Request(self.base + method, data=data, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=45) as response:
            result = json.load(response)
        if not result.get('ok'):
            raise RuntimeError('Telegram API failure')
        return result['result']

    def download(self, file_id, destination):
        info = self('getFile', file_id=file_id)
        if info.get('file_size', 0) > MAX_BYTES:
            raise ValueError('File too large')
        with urllib.request.urlopen(self.files + info['file_path'], timeout=60) as response, open(destination, 'wb') as out:
            size = 0
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError('File too large')
                out.write(chunk)

    def upload(self, uid, path, video=False, document=False, caption='', reply_markup=None):
        method, field = ('sendDocument', 'document') if document else (('sendVideo', 'video') if video else ('sendVoice', 'voice'))
        boundary = secrets.token_hex(16)
        body = bytearray()
        params = {'chat_id': str(uid), 'caption': caption}
        if reply_markup is not None:
            params['reply_markup'] = json.dumps(reply_markup)
        if video:
            params['supports_streaming'] = 'true'
        for key, value in params.items():
            body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        mime = 'text/plain' if document else ('video/mp4' if video else 'audio/ogg')
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{path.name}"\r\nContent-Type: {mime}\r\n\r\n'.encode())
        body.extend(path.read_bytes())
        body.extend(f'\r\n--{boundary}--\r\n'.encode())
        req = urllib.request.Request(self.base + method, data=body, headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})
        with urllib.request.urlopen(req, timeout=120) as response:
            result = json.load(response)
        if not result.get('ok'):
            raise RuntimeError('Telegram upload failure')
        return result['result']


class MediaManager:
    def __init__(self, api, state, start_worker=True):
        self.api, self.state = api, Path(state)
        self.jobs = {}
        self.lock = threading.Lock()
        self.queue = queue.Queue(maxsize=3)
        if start_worker:
            threading.Thread(target=self.worker, daemon=True, name='media-worker').start()

    def send(self, uid, text, **params):
        return self.api('sendMessage', chat_id=uid, text=text, **params)

    def handle(self, uid, msg, cb=None):
        # Called ONLY after private-chat and linked-user authorization.
        # Callback messages retain their original video/audio attachment. Only
        # media-selection callbacks belong here; card edits are not new uploads.
        if cb and not cb.get('data', '').startswith('media:'):
            return False
        text = msg.get('text', '').strip().split('@')[0]
        if text == '/cancel':
            with self.lock:
                job = self.jobs.get(uid)
                if job:
                    job['cancel'].set()
                    if job['stage'] in ('section', 'count', 'language', 'waiting'):
                        self.cleanup(job)
                        del self.jobs[uid]
            return False  # flashcard handler sends the acknowledgment too
        if cb and cb.get('data', '').startswith('media:'):
            self.api('answerCallbackQuery', callback_query_id=cb['id'])
            parts = cb['data'].split(':')
            with self.lock:
                job = self.jobs.get(uid)
                if len(parts) != 4 or not job or parts[1] != job['nonce'] or job['cancel'].is_set():
                    self.send(uid, 'That selection expired. Please send the file again.')
                    return True
                _, _, action, value = parts
                if action == 'continue' and job['stage'] == 'waiting' and value == str(job['cursor']):
                    job['stage'] = 'delivery'
                    try:
                        self.queue.put_nowait(job)
                    except queue.Full:
                        job['stage'] = 'waiting'
                        self.send(uid, 'The queue is full. Please try Continue again shortly.')
                elif action == 'stop' and job['stage'] == 'waiting' and value == str(job['cursor']):
                    job['cancel'].set()
                    self.cleanup(job)
                    del self.jobs[uid]
                    self.send(uid, 'Stopped. Your saved flashcards are kept.')
                elif action == 'page' and job['stage'] == 'section' and value.isdigit():
                    self.show_sections(job, int(value))
                elif action == 'section' and job['stage'] == 'section' and value.isdigit():
                    index = int(value)
                    if index >= math.ceil(job['duration'] / 600):
                        return True
                    job['start'] = index * 600
                    job['stage'] = 'language'
                    self.ask_language(job)
                elif action == 'lang' and job['stage'] == 'language' and value in ('en', 'fa'):
                    job['language'], job['stage'] = value, 'count'
                    self.delete_message(uid, cb.get('message', {}).get('message_id'))
                    self.ask_count(job)
                elif action == 'count' and job['stage'] == 'count' and value in ('1', '2', '4'):
                    job['count'], job['stage'] = int(value), 'queued'
                    self.delete_message(uid, job.pop('count_message_id', None) or cb.get('message', {}).get('message_id'))
                    result = self.send(uid, 'Processing your recording locally…')
                    if isinstance(result, dict):
                        job['processing_message_id'] = result.get('message_id')
                    try:
                        self.queue.put_nowait(job)
                    except queue.Full:
                        self.cleanup(job)
                        del self.jobs[uid]
                        self.send(uid, 'The media queue is full. Please try again later.')
                    return True
            return True
        media, kind = None, None
        for field in ('voice', 'audio', 'video', 'video_note', 'document'):
            if field in msg:
                media, kind = msg[field], field
                break
        if not media:
            return False
        mime = media.get('mime_type', '')
        if kind == 'document' and not mime.startswith(('audio/', 'video/')):
            self.send(uid, 'Please send an audio or video file.')
            return True
        if media.get('file_size', 0) > MAX_BYTES:
            self.send(uid, 'Please compress the recording to 19 MB or less. Long recordings are processed one 10-minute section at a time.')
            return True
        with self.lock:
            old = self.jobs.get(uid)
            if old and old['stage'] not in ('section', 'count', 'language'):
                self.send(uid, 'You already have a media job. Wait for it or use /cancel.')
                return True
            nonce = secrets.token_hex(5)
            duration = media.get('duration', 0)
            if not isinstance(duration, (int, float)) or not 0 < duration <= 86400:
                duration = 0
            job = dict(uid=uid, nonce=nonce, file_id=media['file_id'], video=kind in ('video', 'video_note') or mime.startswith('video/'), stage='probe' if not duration else ('section' if duration > 600 else 'language'), duration=duration, start=0, cancel=threading.Event())
            self.jobs[uid] = job
            if not duration:
                try:
                    self.queue.put_nowait(job)
                except queue.Full:
                    del self.jobs[uid]
                    self.send(uid, 'The media queue is full. Please try again later.')
                    return True
        if not duration:
            result = self.send(uid, 'Checking the recording length so you can choose a section…')
            if isinstance(result, dict):
                job['check_message_id'] = result.get('message_id')
        elif duration > 600:
            self.show_sections(job)
        else:
            self.ask_language(job)
        return True

    def finish_check(self, job, text):
        """Turn the 'Checking…' notice into a clear result."""
        message_id = job.pop('check_message_id', None)
        if message_id is not None:
            try:
                self.api('editMessageText', chat_id=job['uid'], message_id=message_id, text=text)
            except Exception:
                pass

    def delete_message(self, uid, message_id):
        if message_id is not None:
            try:
                self.api('deleteMessage', chat_id=uid, message_id=message_id)
            except Exception:
                pass  # Deleted/expired messages must not stop media delivery.

    def ask_language(self, job):
        self.send(job['uid'], 'Translate into which language?', reply_markup={'inline_keyboard': [[{'text': label, 'callback_data': f"media:{job['nonce']}:lang:{lang}"} for lang, label in [('en', 'English'), ('fa', 'فارسی')]]]})

    def ask_count(self, job):
        start = job['start']
        end = min(start + 600, job['duration'])
        label = f"{clock_label(start)}–{clock_label(end)}"
        job['label'] = label
        result = self.send(job['uid'], 'How many phrases per clip?', reply_markup={'inline_keyboard': [[{'text': str(n), 'callback_data': f"media:{job['nonce']}:count:{n}"} for n in (1, 2, 4)]]})
        if isinstance(result, dict):
            job['count_message_id'] = result.get('message_id')

    def show_sections(self, job, page=0):
        total = math.ceil(job['duration'] / 600)
        if not 0 <= page < math.ceil(total / 10):
            return
        buttons = []
        for i in range(page * 10, min(total, (page + 1) * 10)):
            end = min((i + 1) * 600, job['duration'])
            buttons.append([{'text': f'{i + 1}: {clock_label(i * 600)}–{clock_label(end)}', 'callback_data': f"media:{job['nonce']}:section:{i}"}])
        nav = []
        if page:
            nav.append({'text': '← Earlier', 'callback_data': f"media:{job['nonce']}:page:{page - 1}"})
        if (page + 1) * 10 < total:
            nav.append({'text': 'Later →', 'callback_data': f"media:{job['nonce']}:page:{page + 1}"})
        if nav:
            buttons.append(nav)
        self.send(job['uid'], 'Which 10-minute section should I process? Only the selected section will be transcribed and split. Send the recording again to choose another section.', reply_markup={'inline_keyboard': buttons})

    def probe(self, job):
        import av
        root = self.state / 'media-tmp'
        root.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            source = Path(folder) / 'source'
            self.api.download(job['file_id'], source)
            with av.open(str(source), options={'protocol_whitelist': 'file,pipe'}) as container:
                duration = float(container.duration or 0) / av.time_base
                if not container.streams.audio or not 0 < duration <= 86400:
                    raise ValueError('Invalid recording')
        with self.lock:
            if job['cancel'].is_set():
                return
            job['duration'] = duration
            job['stage'] = 'section' if duration > 600 else 'language'
            self.finish_check(job, f'✅ Recording checked · {clock_label(duration)} long')
            if duration > 600:
                self.show_sections(job)
            else:
                self.ask_language(job)

    def worker(self):
        while True:
            job = self.queue.get()
            keep_job = False
            try:
                if not job['cancel'].is_set():
                    if job['stage'] == 'probe':
                        self.probe(job)
                        keep_job = not job['cancel'].is_set()
                    else:
                        if job['stage'] == 'delivery':
                            self.deliver(job)
                        else:
                            self.run(job)
                        keep_job = job['stage'] in ('waiting', 'delivery') and not job['cancel'].is_set()
            except Exception as exc:
                print('Media job failed: ' + type(exc).__name__, flush=True)
                if job['stage'] == 'probe':
                    self.finish_check(job, '❌ I couldn’t read this recording.')
                if not job['cancel'].is_set():
                    try:
                        self.send(job['uid'], 'I couldn’t finish that recording. Any clips already sent are partial. Try a clear German recording (up to 19 MB) with an audio track and choose an available 10-minute section.')
                    except Exception:
                        pass
            finally:
                with self.lock:
                    if self.jobs.get(job['uid']) is job and (job['cancel'].is_set() or not keep_job):
                        self.cleanup(job)
                        del self.jobs[job['uid']]
                self.queue.task_done()

    def run(self, job):
        uid, cancel = job['uid'], job['cancel']
        job['stage'] = 'processing'
        root = self.state / 'media-tmp'
        root.mkdir(mode=0o700, exist_ok=True)
        job['temp'] = tempfile.TemporaryDirectory(dir=root)
        try:
            folder = Path(job['temp'].name)
            job['folder'] = folder
            source = folder / 'source'
            self.api.download(job['file_id'], source)
            if cancel.is_set():
                return
            command = [sys.executable, str(Path(__file__).with_name('media_pipeline.py')), str(source), str(folder), str(job['count']), job['language'], 'video' if job['video'] else 'audio', str(job.get('start', 0))]
            proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            deadline = time.monotonic() + 1800
            try:
                while proc.poll() is None:
                    if cancel.wait(0.5) or time.monotonic() >= deadline:
                        os.killpg(proc.pid, signal.SIGTERM)
                        try:
                            proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            os.killpg(proc.pid, signal.SIGKILL)
                            proc.wait()
                        if cancel.is_set():
                            return
                        raise TimeoutError('Media timeout')
                if proc.returncode:
                    raise RuntimeError('Processing failed')
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            groups = json.loads((folder / 'result.json').read_text())
            if any(g.get('estimated_phrases') for g in groups):
                self.send(uid, 'Some recognized speech has no sentence-ending punctuation; it is kept together to avoid incomplete phrases. Recognition and translation may be imperfect.')
            job['groups'], job['cursor'], job['sent'] = groups, 0, 0
            self.deliver(job)
        finally:
            if job['stage'] not in ('waiting', 'delivery'):
                self.cleanup(job)

    def cleanup(self, job):
        self.delete_message(job['uid'], job.pop('processing_message_id', None))
        temp = job.pop('temp', None)
        if temp:
            temp.cleanup()

    def draft(self, uid, token, phrase=None):
        # Separate connections: media worker writes; bot's main thread reads.
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.state / 'media-cards.sqlite3')) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS drafts(token TEXT PRIMARY KEY, uid INTEGER, front TEXT, back TEXT)')
            if phrase is not None:
                db.execute('INSERT INTO drafts VALUES (?,?,?,?)', (token, uid, phrase['text'], phrase['translation']))
            else:
                return db.execute('SELECT front,back FROM drafts WHERE token=? AND uid=?', (token, uid)).fetchone()

    def clip(self, uid, token, caption=None):
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.state / 'media-cards.sqlite3')) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS clips(token TEXT PRIMARY KEY, uid INTEGER, caption TEXT)')
            if caption is not None:
                db.execute('INSERT OR REPLACE INTO clips VALUES (?,?,?)', (token, uid, caption))
            else:
                row = db.execute('SELECT caption FROM clips WHERE token=? AND uid=?', (token, uid)).fetchone()
                return row[0] if row else None

    def deliver(self, job):
        uid, cancel = job['uid'], job['cancel']
        job['stage'] = 'sending'
        groups = job['groups']
        batch_phrases = 0
        while job['cursor'] < len(groups):
            if cancel.is_set():
                return
            index = job['cursor']
            group = groups[index]
            header = f"Part {index + 1}/{len(groups)} · {group['start']:.1f}–{group['end']:.1f}s"
            clip = job['folder'] / group['file']
            if job['video']:
                captions, buttons = [header], []
                for number, phrase in enumerate(group['sentences'], 1):
                    token = secrets.token_hex(12)
                    self.draft(uid, token, phrase)
                    captions.append(f"{number}. {phrase['text']}\n{phrase['translation']}")
                    label = '🃏 Add flashcard only' if len(group['sentences']) == 1 else f'🃏 Add flashcard {number} only'
                    buttons.append([{'text': label, 'callback_data': 'mediacard:' + token}])
                video_token = secrets.token_hex(12)
                self.clip(uid, video_token, '\n\n'.join(f"{p['text']}\n{p['translation']}" for p in group['sentences']))
                buttons.append([{'text': '🎬 Save video only', 'callback_data': 'mediavid:' + video_token}])
                self.api.upload(uid, clip, video=True, caption='\n\n'.join(captions),
                                reply_markup={'inline_keyboard': buttons})
            else:
                self.api.upload(uid, clip, caption=header)
            self.delete_message(uid, job.pop('processing_message_id', None))
            for phrase in ([] if job['video'] else group['sentences']):
                if cancel.is_set():
                    return
                token = secrets.token_hex(12)
                self.draft(uid, token, phrase)
                self.send(uid, phrase['text'] + '\n' + phrase['translation'], reply_markup={'inline_keyboard': [[{'text': 'Add flashcard', 'callback_data': 'mediacard:' + token}]]})
                cancel.wait(1.1)
            batch_phrases += len(group['sentences'])
            job['sent'] += len(group['sentences'])
            job['cursor'] += 1
            if batch_phrases >= 10 and job['cursor'] < len(groups):
                with self.lock:
                    if cancel.is_set():
                        return
                    job['stage'] = 'waiting'
                    self.send(uid, f"Sent {job['sent']} phrases. Continue with the next 10?", reply_markup={'inline_keyboard': [[{'text': 'Continue', 'callback_data': f"media:{job['nonce']}:continue:{job['cursor']}"}, {'text': 'Stop', 'callback_data': f"media:{job['nonce']}:stop:{job['cursor']}"}]]})
                return
        job['stage'] = 'done'
