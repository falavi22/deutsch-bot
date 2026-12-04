"""One-time free local model download. Run with the dedicated virtualenv."""
import os
from config import state_dir
state = state_dir()
os.environ.setdefault('ARGOS_PACKAGES_DIR', str(state / 'models' / 'argos'))
os.environ.setdefault('ARGOS_DEVICE_TYPE', 'cpu')
os.environ.setdefault('ARGOS_CHUNK_TYPE', 'DEFAULT')
from faster_whisper.utils import download_model
import argostranslate.package
print('Downloading multilingual Whisper small', flush=True)
download_model('small', output_dir=str(state / 'models' / 'whisper-small'))
argostranslate.package.update_package_index()
packages = argostranslate.package.get_available_packages()
for source, target in [('de', 'en'), ('en', 'fa')]:
    existing = argostranslate.package.get_installed_packages()
    if any(p.from_code == source and p.to_code == target for p in existing):
        continue
    package = next(p for p in packages if p.from_code == source and p.to_code == target)
    print(f'Downloading offline translation {source} -> {target}', flush=True)
    argostranslate.package.install_from_path(package.download())
print('Local models ready', flush=True)
