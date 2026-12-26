#!/usr/bin/env python3
"""Refresh the reviewed file list from the SHA-256-pinned upstream archive and this patch series."""
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.downloads import digest, files


def record(archive):
    pin, expected = (ROOT / 'brain/xperfect.archive.sha256.txt').read_text().split()
    if digest(archive) != expected:
        raise SystemExit('The upstream archive did not verify; the file list was left unchanged.')
    with tempfile.TemporaryDirectory(prefix='vx-file-list-') as temp:
        with tarfile.open(archive) as package:
            package.extractall(temp, filter='data')
        xp = Path(temp) / ('xPerfect-' + pin)
        patches = sorted((ROOT / 'brain/patches').glob('xperfect-*.patch'))
        for patch in patches:
            subprocess.run(['git', '-C', str(xp), 'apply', '--whitespace=nowarn', str(patch)], check=True)
        proof = {'pin': pin, 'patches': {p.name: {"sha256": digest(p)} for p in patches}, 'files': files(xp)}
        target = ROOT / 'brain/xperfect.files.json'
        target.write_text(json.dumps(proof, indent=2, sort_keys=True) + '\n')
        # (asked in the app's first setup, before these files are there: core/offered.py)
        asks = xp / 'runtime_phase1/src/workers_projects_runtime/native_models.py'
        (ROOT / 'core/native_models.py').write_bytes(asks.read_bytes())


if __name__ == '__main__':
    record(Path(sys.argv[1]))
