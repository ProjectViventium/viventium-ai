"""Persistent paths. VX_HOME is fixed beside packaged releases; an unset home is the checkout."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def home(root=ROOT):
    if os.environ.get('VX_HOME'):
        return Path(os.environ['VX_HOME']).absolute()
    root = Path(root)
    beside = root.with_name(root.name + '-home')
    # A packaged release keeps her data in its home beside it, also when started by hand (vx does the same).
    if (root / '.vx-release').is_file() and (root / '.vx-release').stat().st_size and beside.is_dir():
        return beside.absolute()
    return root.absolute()


def data(relative, root=ROOT):
    """A Light's own folder under its home. VX_STATE moves her state (a test's, the bench's). VX_LOGS is never read
    here: it is where a run writes its own log lines (core/state.py logs()), while her markers (profile, pids, the
    settings page's) stay in the logs of her home, as in release 51; beside a release vx sets both to the same folder."""
    top, *parts = Path(relative).parts
    override = {'state': 'VX_STATE'}.get(top)
    base = Path(os.environ[override]) if override and os.environ.get(override) else home(root) / top
    return base.joinpath(*parts)


def cached(name, root=ROOT):
    """The big files of hers called NAME (a glob) that are here: in ~/.cache, else in her own folder, where vx (cached) puts what a
    closed ~/.cache cannot take."""
    return [found for base in (Path.home() / '.cache', data('cache', root)) for found in sorted(base.glob(name)) if os.access(found, os.R_OK)]


def checkout_data(relative, root):
    """Safety inventory of another checkout, independent of this process's home and overrides."""
    return Path(root) / relative
