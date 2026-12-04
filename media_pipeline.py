"""Offline German transcription, sentence alignment, translation, and media cutting."""
import json
import os
from pathlib import Path
import subprocess
import sys
from config import state_dir, threads, whisper_dir


def sentences_from_words(words):
    import pysbd
    text = ''
    aligned = []
    for w in words:
        # Whisper word entries can omit leading spaces at segment boundaries.
        # Joining them verbatim hides sentence boundaries (e.g. 'Ende.Anfang').
        if text and w['word'] and w['word'][0].isalnum() and not text[-1].isspace():
            text += ' '
        start = len(text)
        text += w['word']
        aligned.append((start + len(w['word']) - len(w['word'].lstrip()), len(text.rstrip()), w))
    sentences = []
    for span in pysbd.Segmenter(language='de', clean=False, char_span=True).segment(text):
        overlap = [w for a, b, w in aligned if b > span.start and a < span.end]
        if overlap and span.sent.strip():
            sentences.append({'text': span.sent.strip(), 'start': overlap[0]['start'], 'end': overlap[-1]['end']})
    return sentences


def learning_phrases(words):
    """Keep complete recognized sentences as study units.

    Use the existing German sentence segmenter, not word counts, conjunctions,
    Whisper segment starts or pauses: none of those prove a thought is complete.
    Preserve an unpunctuated span intact rather than inventing fragment boundaries.
    """
    sentences = sentences_from_words(words)
    estimated = any(not s['text'].rstrip().endswith(('.', '!', '?', '…'))
                    for s in sentences)
    return sentences, estimated


def group_sentences(sentences, count, duration):
    if count not in (1, 2, 4):
        raise ValueError('Unsupported sentence count')
    groups = []
    start = 0.0
    i = 0
    while i < len(sentences):
        following = min(i + count, ((i // 10) + 1) * 10, len(sentences))
        batch = sentences[i:following]
        end = duration if following >= len(sentences) else (batch[-1]['end'] + sentences[following]['start']) / 2
        end = min(duration, max(start + 0.01, end))
        groups.append({'start': start, 'end': end, 'sentences': batch})
        start = end
        i = following
    return groups


def ffmpeg(*args):
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-y', *map(str, args)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)


def process(source, output, count, language, video, start=0):
    state = state_dir()
    os.environ.setdefault('ARGOS_PACKAGES_DIR', str(state / 'models' / 'argos'))
    os.environ.setdefault('ARGOS_DEVICE_TYPE', 'cpu')
    os.environ.setdefault('ARGOS_CHUNK_TYPE', 'SPACY')
    os.environ.setdefault('ARGOS_INTRA_THREADS', '2')
    os.environ.setdefault('ARGOS_COMPUTE_TYPE', 'int8')
    import av
    from faster_whisper import WhisperModel
    import argostranslate.translate
    state = state_dir()
    with av.open(str(source), options={'protocol_whitelist': 'file,pipe'}) as container:
        if not container.streams.audio:
            raise ValueError('No audio track')
        duration = float(container.duration or 0) / av.time_base
    if not 0 < duration <= 86400 or start < 0 or start >= duration or start % 600:
        raise ValueError('Invalid recording or section')
    section_duration = min(600, duration - start)
    wav = output / 'speech.wav'
    ffmpeg('-ss', start, '-protocol_whitelist', 'file,pipe', '-i', source, '-t', section_duration, '-vn', '-ac', '1', '-ar', '16000', wav)
    model = WhisperModel(str(whisper_dir(state)), device='cpu', compute_type='int8', cpu_threads=threads('MEDIA_CPU_THREADS', 2), local_files_only=True)
    def recognize(vad):
        segments, _ = model.transcribe(str(wav), language='de', word_timestamps=True,
                                       vad_filter=vad, beam_size=5)
        return [dict(word=w.word, start=w.start, end=w.end, segment_start=i == 0)
                for seg in segments for i, w in enumerate(seg.words or [])]

    words = recognize(True)
    # Music or quiet speech can be discarded by VAD. Retry sparse/unpunctuated
    # results without it, keeping the retry only when it recovers more words.
    if section_duration >= 15 and len(sentences_from_words(words)) <= 1:
        retry = recognize(False)
        if len(retry) > len(words):
            words = retry
    sentences, estimated = learning_phrases(words)
    del model
    if not sentences:
        raise ValueError('No speech detected')
    if len(sentences) > 1000:
        raise ValueError('Too many phrases (maximum 1000)')
    installed = argostranslate.translate.get_installed_languages()
    german = next(l for l in installed if l.code == 'de')
    target = next(l for l in installed if l.code == language)
    translator = german.get_translation(target)
    for sentence in sentences:
        sentence['translation'] = translator.translate(sentence['text'])
    groups = group_sentences(sentences, count, section_duration)
    for group in groups:
        group['estimated_phrases'] = estimated
        group['start'] += start
        group['end'] += start
        for sentence in group['sentences']:
            sentence['start'] += start
            sentence['end'] += start
    for index, group in enumerate(groups, 1):
        clip = output / (f'part-{index:03d}.mp4' if video else f'part-{index:03d}.ogg')
        args = ['-ss', group['start'], '-protocol_whitelist', 'file,pipe', '-i', source, '-t', group['end'] - group['start']]
        if video:
            args += ['-map', '0:v:0', '-map', '0:a:0', '-vf', 'scale=min(854\\,iw):-2', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '28', '-c:a', 'aac', '-b:a', '96k', '-movflags', '+faststart']
        else:
            args += ['-vn', '-c:a', 'libopus', '-b:a', '48k']
        ffmpeg(*args, clip)
        if clip.stat().st_size > 49 * 1024 * 1024:
            raise ValueError('Output clip too large')
        group['file'] = clip.name
    (output / 'result.json').write_text(json.dumps(groups, ensure_ascii=False))


if __name__ == '__main__':
    try:
        process(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5] == 'video', int(sys.argv[6]) if len(sys.argv) > 6 else 0)
    except Exception as exc:
        # Never print external URLs or private speech in service logs.
        print('Media processing failed: ' + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
