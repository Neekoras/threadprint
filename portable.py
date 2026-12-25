"""Rebuild the offline kit from its source and fictional data only."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parent
SOURCES = ('README.txt', 'portable.py', 'site/index.html', 'site/wrapped.py',
           'tests/fiction.py', 'tests/journey.cjs', 'tests/playback.cjs', 'tests/recipient.cjs', 'tests/test_archive.py')


def build():
    files = {name: (ROOT / name).read_bytes() for name in SOURCES}
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        home = folder / 'sample'
        env = dict(os.environ, T3_HOME=str(home), PYTHONUTF8='1')
        for script, args in [
            ('tests/fiction.py', [home, '50000']),
            ('site/wrapped.py', ['--db', home / 'userdata/statev2.sqlite',
                                 '--story', ROOT / 'site/index.html', '--zip',
                                 '--year', '2026', '--timezone', 'UTC', '--words']),
        ]:
            subprocess.run([sys.executable, '-B', ROOT / script, *args],
                           cwd=folder, env=env, check=True, stdout=subprocess.DEVNULL)
        summary = (folder / 'threadprint.json').read_bytes()
        if json.loads(summary)['counts']['prompts'] != 50000:
            raise ValueError('Incomplete fictional fixture')
        files['threadprint-demo.json'] = summary
        files['threadprint-demo.zip'] = (folder / 'threadprint.zip').read_bytes()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as kit:
        for name, content in files.items():
            member = zipfile.ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o600 << 16
            kit.writestr(member, content)
    return buffer.getvalue()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='New ZIP path (must not exist)')
    output = parser.parse_args().output
    data = build()
    with output.open('xb') as archive:
        archive.write(data)
    print(hashlib.sha256(data).hexdigest(), output)
