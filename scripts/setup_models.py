"""Validate the settings and download the free local models once.

Run by scripts/run.sh before every start: only missing models are downloaded,
so a complete state directory needs no network. Each WHISPER_MODEL has its own
directory.
"""
import os
from pathlib import Path
import shutil
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'app'))
from config import state_dir, validate, whisper_dir, whisper_model
validate()  # fail before any download
state = state_dir()
os.environ.setdefault('ARGOS_PACKAGES_DIR', str(state / 'models' / 'argos'))
os.environ.setdefault('ARGOS_DEVICE_TYPE', 'cpu')
os.environ.setdefault('ARGOS_CHUNK_TYPE', 'DEFAULT')
WHISPER_FILES = ('model.bin', 'config.json', 'tokenizer.json')
PAIRS = [('de', 'en'), ('en', 'fa')]  # German -> Persian is translated through English


def ensure_whisper():
    name, target = whisper_model(), whisper_dir(state)
    if all((target / f).is_file() for f in WHISPER_FILES):
        print(f'Whisper {name}: present', flush=True)
        return
    from faster_whisper.utils import download_model
    partial = target.with_name(target.name + '.partial')
    shutil.rmtree(partial, ignore_errors=True)
    print(f'Downloading multilingual Whisper {name}', flush=True)
    download_model(name, output_dir=str(partial))
    shutil.rmtree(target, ignore_errors=True)
    partial.rename(target)  # a model directory only appears once complete


def ensure_argos():
    import argostranslate.package
    def missing():
        installed = argostranslate.package.get_installed_packages()
        return [(s, t) for s, t in PAIRS if not any(p.from_code == s and p.to_code == t for p in installed)]
    if not missing():
        print('Argos Translate de->en, en->fa: present', flush=True)
        return
    argostranslate.package.update_package_index()
    available = argostranslate.package.get_available_packages()
    for source, target in missing():
        package = next(p for p in available if p.from_code == source and p.to_code == target)
        print(f'Downloading offline translation {source} -> {target}', flush=True)
        argostranslate.package.install_from_path(package.download())


def ensure_spacy_cache():
    # Argos Translate splits sentences with spaCy's xx_sent_ud_sm from its cache
    # directory; if the cache is missing it calls `spacy download`, which needs
    # GitHub. Build the cache from the installed package (requirements.lock.txt)
    # without network. The cache is outside the state directory, so in Docker it
    # is rebuilt in every new container (a few seconds, offline).
    from argostranslate import settings
    cache = settings.cache_dir / 'spacy'
    if (cache / 'senter' / 'model').exists():
        print('spaCy sentence model: present', flush=True)
        return
    import spacy
    partial = cache.with_name('spacy.partial')
    shutil.rmtree(partial, ignore_errors=True)
    spacy.load('xx_sent_ud_sm', exclude=['parser']).to_disk(partial)
    shutil.rmtree(cache, ignore_errors=True)
    partial.rename(cache)
    print('spaCy sentence model: cached from installed package', flush=True)


ensure_whisper()
ensure_argos()
ensure_spacy_cache()
print('Local models ready', flush=True)
