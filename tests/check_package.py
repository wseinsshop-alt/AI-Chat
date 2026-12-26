"""Test the committed panel archive without outside services or live credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from package_panel import EXAMPLE, FILES


def check():
    env = {k: v for k, v in os.environ.items() if not k.startswith('AI_CHAT_')}
    with tempfile.TemporaryDirectory() as temp, ZipFile(ROOT / 'dist/AI-Chat-Pterodactyl.zip') as archive:
        root = Path(temp)
        expected = {name: (ROOT / name).read_bytes() for name in FILES}
        expected['config.example.json'] = EXAMPLE.encode()
        if sorted(archive.namelist()) != sorted(expected):
            raise RuntimeError('Unexpected files in panel distribution')
        for name, content in expected.items():
            if archive.read(name) != content:
                raise RuntimeError(f'{name} differs from source. Run python package_panel.py')
        archive.extractall(root)
        template = json.loads((root / 'config.example.json').read_text())
        if template != {'telegram_token': '', 'admin_ids': [], 'data_dir': './data'}:
            raise RuntimeError('The ZIP must ship with empty credentials')
        config = root / 'config.json'
        template.update(telegram_token='123:' + 'X' * 24, admin_ids=[42])
        config.write_text(json.dumps(template), encoding='utf-8')
        before = config.read_bytes()
        subprocess.run([sys.executable, '-B', 'main.py', '--check'], cwd=root, env=env, check=True)
        marker = root / 'data' / 'keep'
        marker.write_text('persistent')
        archive.extractall(root)
        if config.read_bytes() != before or marker.read_text() != 'persistent':
            raise RuntimeError('Update changed local data')
    print('AI Chat · ZIP verified')


if __name__ == '__main__':
    check()
