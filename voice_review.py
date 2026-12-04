"""Bounded offline voice transcription; DB writes stay on the polling thread."""
import json
from pathlib import Path
import queue
import select
import subprocess
import sys
import tempfile
import threading
from config import state_dir, threads, whisper_dir

class VoiceAnswers:
    def __init__(self, api, state):
        self.api, self.state = api, Path(state)
        self.work = queue.Queue(maxsize=3)
        self.done = queue.Queue()
        self.busy = set()
        self.child = None
        self.lock = threading.Lock()
        threading.Thread(target=self.worker, daemon=True, name='review-voice').start()

    def submit(self, uid, nonce, voice):
        if voice.get('duration', 0) > 60 or voice.get('file_size', 0) > 2*1024*1024:
            return self.api('sendMessage', chat_id=uid, text='Please use a voice answer up to 60 seconds and 2 MB.')
        with self.lock:
            if uid in self.busy:
                return self.api('sendMessage', chat_id=uid, text='Your voice answer is still processing. You can also type your answer.')
            self.busy.add(uid)
            try:
                self.work.put_nowait((uid,nonce,voice['file_id']))
            except queue.Full:
                self.busy.discard(uid)
                return self.api('sendMessage', chat_id=uid, text='Voice processing is busy. Please type your answer or try again shortly.')
        threading.Thread(target=self.prewarm, daemon=True).start()
        return self.api('sendMessage', chat_id=uid, text='Listening to your German answer…')

    def results(self):
        while True:
            try:
                yield self.done.get_nowait()
            except queue.Empty:
                return

    def prewarm(self):
        try:
            self.start_child()
        except Exception:
            pass

    def start_child(self):
        child = self.child
        if child and child.poll() is None:
            return child
        self.child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--serve'],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True)
        return self.child

    def transcribe_file(self, source):
        # One long-lived child keeps the Whisper model loaded; it exits when idle to free RAM.
        for attempt in (0, 1):
            child = self.start_child()
            try:
                child.stdin.write(json.dumps(str(source)) + '\n')
                child.stdin.flush()
                ready, _, _ = select.select([child.stdout], [], [], 180)
                line = child.stdout.readline() if ready else ''
                if not line:
                    raise RuntimeError('voice child unavailable')
                return json.loads(line)['text']
            except Exception:
                child.kill()
                child.wait()
                self.child = None
                if attempt:
                    raise

    def worker(self):
        while True:
            uid, nonce, file_id = self.work.get()
            transcript = ''
            try:
                root = self.state / 'review-tmp'
                root.mkdir(mode=0o700, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=root) as temp:
                    source = Path(temp)/'source'
                    self.api.download(file_id, source)
                    if source.stat().st_size > 2*1024*1024:
                        raise ValueError('Too large')
                    transcript = self.transcribe_file(source)[:1800]
            except Exception:
                pass
            finally:
                self.done.put((uid,nonce,transcript))
                with self.lock:
                    self.busy.discard(uid)
                self.work.task_done()

_MODEL = None

def load_model(state):
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel
        _MODEL = WhisperModel(str(whisper_dir(state)), device='cpu', compute_type='int8', cpu_threads=threads('VOICE_CPU_THREADS', 4), local_files_only=True)
        _MODEL.transcribe(np_silence(), language='de', beam_size=1)  # warm-up
    return _MODEL

def np_silence():
    import numpy
    return numpy.zeros(16000, dtype='float32')

def transcribe(source):
    import av
    from media_pipeline import ffmpeg
    with av.open(str(source), options={'protocol_whitelist':'file,pipe'}) as recording:
        duration = float(recording.duration or 0)/av.time_base
        if not recording.streams.audio or not 0 < duration <= 61:
            raise ValueError('Invalid recording')
    wav = source.with_suffix('.wav')
    ffmpeg('-protocol_whitelist','file,pipe','-i',source,'-t',61,'-vn','-ac',1,'-ar',16000,wav)
    state = state_dir()
    model = load_model(state)
    segments, _ = model.transcribe(str(wav), language='de', vad_filter=True, beam_size=1, condition_on_previous_text=False)
    return ' '.join(s.text.strip() for s in segments).strip()

def serve(idle=600):
    state = state_dir()
    load_model(state)
    while select.select([sys.stdin], [], [], idle)[0]:
        line = sys.stdin.readline()
        if not line:
            break
        try:
            out = {'text': transcribe(Path(json.loads(line)))}
        except Exception:
            out = {'text': ''}
        print(json.dumps(out), flush=True)

if __name__ == '__main__':
    if sys.argv[1:] == ['--serve']:
        serve()
    else:
        print(json.dumps({'text':transcribe(Path(sys.argv[1]))}))
