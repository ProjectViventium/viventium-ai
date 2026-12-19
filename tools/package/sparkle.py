#!/usr/bin/env python3
"""Build-only Sparkle distribution. The official release and digest are pinned together."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import urllib.request


def fetch(destination):
    pin = json.loads(Path(__file__).with_name('sparkle.json').read_text())
    expected = f"https://github.com/sparkle-project/Sparkle/releases/download/{pin['version']}/Sparkle-{pin['version']}.tar.xz"
    if pin['url'] != expected:
        raise ValueError('Sparkle must come from its official pinned GitHub release')
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / f"Sparkle-{pin['version']}.tar.xz"
    if not archive.exists():
        pending = archive.with_suffix('.part')
        urllib.request.urlretrieve(pin['url'], pending)
        pending.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != pin['sha256']:
        raise ValueError('Sparkle archive checksum does not match its pin')
    # Always extract the checked archive afresh. An old unpacked cache is not proof.
    stage = Path(tempfile.mkdtemp(prefix='verified-', dir=destination))
    # Official archive has framework-internal symlinks; tar preserves those.
    with tarfile.open(archive) as packed:
        for item in packed:
            if Path(item.name).is_absolute() or '..' in Path(item.name).parts:
                raise ValueError('Unsafe Sparkle archive path')
    subprocess.run(['tar', '-xf', str(archive), '-C', str(stage)], check=True)
    return stage


if __name__ == '__main__':
    print(fetch(Path(sys.argv[1]).absolute()))
