"""Prepare a release, stop, exchange code, start. Persistent data never moves."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

PYTHON = os.path.realpath(sys.executable)
SCHEMA = 1
LIMIT = 3
SWITCH_SECONDS = 840  # (her parts wait one after another, her local model's first load alone up to 180 s: a slow Mac's start fits)
OPEN = '/usr/bin/open'
# A start that stops at a step only the person can take (vx's typed logs/blocked kinds: a sign-in, a key) is a new
# install's normal state before that step. When the old release stood at that step or before it (not signed in yet),
# a new one stopping there is no reason to roll back: the release's parts and page are judged instead (vx
# update-health). An update must never cost a signed-in install its sign-in: there it is a failure (SignInLost).
PERSON_STEPS = frozenset({'signin', 'small-signin', 'key', 'small-key'})
# (vx's own checks that come before its sign-in in every start; space and a connection are asked at any download)
BEFORE_SIGN_IN = frozenset({'chip', 'memory'})
# Only a start that passed the sign-in shows there was one to lose: one that left no mark (as one that ended whole
# does), or one stopped by another program on her ports, which vx looks at after it. No other kind can tell, nor one a
# later release adds: space, a connection, a download, her tools, a part not verified, a restore, or a mind that did
# not answer (its sign-in may be what was refused). A new release stopping at the sign-in after one of those is an
# ordinary failure, tried again.
PAST_SIGN_IN = frozenset({None, 'held'})
# Her provider refused the request, sign-in, payment or allowance (vx's mark by its HTTP status). vx asks her mind last,
# with every part and her page up: it says nothing of the release, and the one put back would stop there too. A mark that
# goes on ("backup load": her backup on this Mac failed as well) is no such word: that model runs from the release's parts.
# (" other" at its end, in a first setup, only says that another account is ready.)
PLAN_REFUSALS = frozenset(f'mind refused {code}' for code in (401, 402, 403, 429))
REFUSED_REQUEST = ['mind', 'refused', '400']  # (a request its provider will not take: the release's fault, or the account's)
REBUILD = {'.venv', '__pycache__', '.next', '.next-test', 'node_modules', '.build'}
# What a release's own build writes into it at these paths: its Workers' programs (the Claude and Codex harnesses), the
# Grok build, xPerfect's source from its pinned archive, the picture tools' source; Next.js and TypeScript write the
# last two beside the page at every build.
BUILDS = {'tools/harnesses', 'tools/grok-build', 'brain/xperfect', 'tools/media/sdcpp-source',
          'call/ui/next-env.d.ts', 'call/ui/tsconfig.tsbuildinfo'}


def mutate(operation, file, other=None, *, value=None):
    """Durable filesystem operations, also used by schema backups."""
    file = Path(file)
    if operation == 'mkdir':
        file.mkdir(mode=0o700, parents=True, exist_ok=True)
        sync(file.parent)
    elif operation == 'write':
        with open(file, 'wb', opener=lambda p, f: os.open(p, f, 0o600)) as out:
            out.write(value)
            out.flush()
            os.fsync(out.fileno())
        sync(file.parent)
    elif operation == 'rename':
        file.replace(other)
        sync(file.parent)
        sync(Path(other).parent)
    elif operation == 'exchange':
        # APFS exchanges both directory names in one kernel operation. The public
        # vx path must exist even if power fails between source-switch steps.
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == 'darwin':
            result = libc.renamex_np(os.fsencode(file), os.fsencode(other), 2)
        else:
            result = libc.renameat2(-100, os.fsencode(file), -100, os.fsencode(other), 2)
        if result:
            number = ctypes.get_errno()
            raise OSError(number, os.strerror(number), str(file))
        sync(file.parent)
        sync(Path(other).parent)
    elif operation == 'copy':
        subprocess.run(['cp', '-cp', str(other), str(file)], check=True)
        with file.open('rb') as source:
            os.fsync(source.fileno())
        sync(file.parent)
    elif operation == 'unlink':
        file.unlink(missing_ok=True)
        if file.parent.exists():
            sync(file.parent)
    elif operation == 'remove':
        if file.is_dir() and not file.is_symlink():
            shutil.rmtree(file)
        else:
            file.unlink(missing_ok=True)
        if file.parent.exists():
            sync(file.parent)
    elif operation == 'chmod':
        file.chmod(value)
        sync(file.parent)
    elif operation == 'sqlite':
        import sqlite3
        with sqlite3.connect(Path(other).as_uri() + '?mode=ro', uri=True) as source, sqlite3.connect(file) as target:
            source.backup(target)
        with file.open('rb') as source:
            os.fsync(source.fileno())
        sync(file.parent)
    elif operation == 'tree':
        subprocess.run(['cp', '-cR', str(other), str(file)], check=True)
        sync(file.parent)
    elif operation == 'symlink':
        file.symlink_to(other)
        sync(file.parent)
    else:
        raise ValueError(operation)


def checkpoint(name):
    """One checkpoint protocol for Python, shell and native transaction writers."""
    address = os.environ.get('VX_UPDATE_CHECKPOINT')
    if address:
        import socket
        host, port = address.split(':')
        with socket.create_connection((host, int(port)), timeout=30) as stream:
            stream.sendall((name + '\n').encode())
            if stream.recv(1) != b'1':
                raise RuntimeError('Checkpoint controller disconnected')


def atomic(file: Path, value) -> None:
    mutate('mkdir', file.parent)
    tmp = file.with_name(file.name + '.tmp')
    mutate('write', tmp, value=json.dumps(value).encode())
    mutate('rename', tmp, file)




def sync(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read(file: Path, default=None):
    try:
        return json.loads(file.read_text())
    except FileNotFoundError:
        return default


def schema(state: Path, *, write=False) -> None:
    file = state / 'schema.json'
    number = read(file, {'schema': 0})['schema']
    if type(number) is not int or number > SCHEMA:
        raise RuntimeError(f'This release supports data schema {SCHEMA}; your data needs {number}. Open the newer app.')
    if write and number < SCHEMA:
        atomic(file, {'schema': SCHEMA})


def supported_schema(root):
    """The previous release owns its schema ceiling, not its current data marker."""
    import ast
    file = root / 'core/updates.py'
    for node in ast.parse(file.read_text()).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'SCHEMA' for t in node.targets):
            number = ast.literal_eval(node.value)
            if type(number) is int:
                return number
    raise RuntimeError('The installed release has no data schema version.')


def version(root: Path) -> str:
    file = root / '.vx-version'
    return file.read_text().strip() if file.exists() else (root / '.vx-release').read_text().strip()


def shown(root: Path) -> str:
    """The number About and Settings show: a release's own (version). A folder with no release mark is a development
    copy, and says so beside the number its own source states: the changelog's newest heading, which a release is built
    from only when it names that release's version (tools/package/whats_new.py). With none to read, no number is
    guessed. Only for showing: what the updater does is decided by the release's stamps, never by this."""
    if (root / '.vx-release').exists():
        return version(root)
    try:
        lines = (root / 'CHANGELOG.md').read_text().splitlines()
    except (OSError, ValueError):
        lines = []
    heading = next((line for line in lines if line.startswith('## ')), '## ')[3:].split()
    if heading and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', heading[0]):
        return f'{heading[0]}, development copy'
    return 'development copy'


def notice_path(root: Path) -> Path:
    return root.with_name(root.name + '-update-status.json')


MICROPHONE = 'Update waits · Goes in once the microphone is off.'


def status(root: Path) -> dict:
    reason = read(notice_path(root), {}).get('reason', '')
    if reason == MICROPHONE:  # (off by now: the next try, up to two minutes away, need not come before the line goes)
        from core import live
        if not any(c.get('ears') for c in live.conversations()):
            reason = ''
    return {'version': shown(root), 'reason': reason}


def size(root: Path) -> int:
    return sum(p.lstat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink())


def private_paths(root: Path) -> list[str]:
    """Anything outside the release manifest or explicit rebuild outputs is a fault."""
    owned = set((root / '.vx-owned-files').read_text().splitlines())
    allowed = {'.vx-release', '.vx-owned-files', '.vx-version', '.vx-complete',
               '.vx-complete.tmp'}  # (the ready mark half written at a power cut)
    found = []
    def walk(folder):
        for p in sorted(folder.iterdir()):
            rel = p.relative_to(root).as_posix()
            if (rel in allowed or rel in BUILDS or p.name in REBUILD or p.name.startswith('.next-')
                    # (xPerfect half unpacked when the Mac lost power or was shut down: vx unpacks a new copy, and this
                    # one goes with its release. Refused, no later try and no later update ever got past it)
                    or rel.startswith('brain/.xperfect.')):
                continue
            if p.is_symlink():
                found.append(rel)
                continue
            if p.name == '.DS_Store' and p.is_file():
                continue  # (macOS leaves one wherever Finder looked: nothing of hers, and refused, it would hold every update back)
            if rel in owned:
                pass
            elif not any(s.startswith(rel + '/') for s in owned):
                if p.is_dir() and all(c.name == '.DS_Store' and c.is_file() and not c.is_symlink() for c in p.iterdir()):
                    continue  # (an empty folder, one Finder looked into too, holds nothing of hers; it moves aside with
                    # the release)
                found.append(rel)
                continue
            if p.is_dir() and not p.is_symlink():
                walk(p)
    walk(root)
    return found


class Unowned(RuntimeError):
    """Something in a release's folder is not the release's (`paths`): it is never moved or removed with it."""
    def __init__(self, paths):
        super().__init__('Release contains unowned data: ' + ', '.join(paths))
        self.paths = paths


def assert_release(root):
    if extra := private_paths(root):
        raise Unowned(extra)


# A packaged release from before the lifecycle gate (releases 45 to 62) keeps her data inside its own folder. It is
# adopted once (Update.adopt): its own stop and its own checked backup, then each of her folders and files is renamed
# into the home beside it (the same volume: nothing is copied or deleted), checked, and this release is switched in as
# for any update. Each rename is journalled before it is made; a failure or an interruption renames each one back, so
# the older release is left as it was. The older folder is kept as -previous, marked. At the next update (this release
# has run) its runtime code goes, and anything of hers this list does not name is kept aside in it, never removed.
ADOPTED = '.vx-adopted'
HEARS = 'state/plan-hears'  # (that a connected plan hears by itself: no start writes it while which_hearing.PLANS is empty)
LEAVING = '-previous-leaving'  # (the way back being replaced: here by one rename, whole, until the new one is named)
REMOVING = '-previous-removing'  # (then here, before its removal: a copy half removed never has a way back's name)
OLDER_DATA = ('logs', 'state', '.vx-app', 'call/ui/.env.local')
OLDER_GLOBS = ('profiles/*.local.env',)
# Her Workers' xPerfect states move entry by entry. Their environments (STATE_BUILDS) are runtime code: each release
# builds its own beside it and links them in, so the older release's stay with it, whole if it comes back, and go with
# its code once this release has run (prune_code).
OLDER_STATES = 'brain/state-*'
STATE_BUILDS = {'venvs'}
# Folders that hold the release's own files and hers: what is not the release's moves, entry by entry (the local
# Workers' Codex home and its settings, the picture tools' weights and programs, voices made on this Mac).
OLDER_MIXED = {'brain/codex-home-local': 'brain/codex-home-local', 'tools/media': 'tools/media',
               'call/ui/public/samples': 'speech/tts/samples'}
ASIDE = '.before-adoption'
MARKS = {'.vx-release', '.vx-version', ADOPTED}  # (what names an adopted folder: kept with anything of hers)
CHECKOUT = 'A checkout updates with git: it is never updated or adopted here, and nothing in it was changed.'


def older(root) -> bool:
    """A packaged release from before the gate, in the one place the app installs it: stamped, no gate, no checkout.
    A checkout (a development Light) is never one."""
    root = Path(root)
    stamp = root / '.vx-release'
    return (root.name == '.viventium-light' and root.parent == Path.home() and not root.is_symlink()
            and stamp.is_file() and stamp.stat().st_size > 0
            and not (root / 'core/update_gate.py').exists() and not (root / '.git').exists())


def older_moves(root: Path, owned=frozenset()) -> list[tuple[str, str]]:
    """Her data inside an older release, as (where it is, where this release keeps it in its home)."""
    moves = [(rel, rel) for rel in OLDER_DATA if os.path.lexists(root / rel)]
    for pattern in OLDER_GLOBS:
        moves += [(p.relative_to(root).as_posix(),) * 2 for p in sorted(root.glob(pattern))]
    for state in sorted(root.glob(OLDER_STATES)):
        if state.is_symlink() or not state.is_dir():  # (as it is: a link is refused before anything moves)
            moves.append((state.relative_to(root).as_posix(),) * 2)
            continue
        moves += [(p.relative_to(root).as_posix(),) * 2 for p in sorted(state.iterdir())
                  if p.name not in STATE_BUILDS and p.name not in REBUILD]
    for src, dst in OLDER_MIXED.items():
        folder = root / src
        if not folder.is_dir() or folder.is_symlink():
            continue
        for child in sorted(folder.iterdir()):
            rel = f'{src}/{child.name}'
            if rel in owned or rel in BUILDS or child.name in REBUILD or any(o.startswith(rel + '/') for o in owned):
                continue
            moves.append((rel, f'{dst}/{child.name}'))
    return moves


def volume(path) -> int:
    return os.stat(path).st_dev


def adoption_steps(root: Path, home: Path, moves) -> list[list[str]]:
    """Each rename, in order. A folder the app has already made in the home (its own logs) takes her entries one by
    one; an entry of the app's under the same name is set aside first (ASIDE). Refuses, before anything moves, a
    link or another volume where her data is, and anything else already in the home."""
    device = volume(root)
    if volume(home if home.exists() else home.parent) != device:
        raise RuntimeError('Viventium AI’s folder and the place beside it for your files are on different disks.')
    steps = []
    def take(src, dst):
        source = root / src
        if source.is_symlink():
            raise RuntimeError(f'{src} is a link; your files were left where they are.')
        for folder, dirs, files in os.walk(source):
            for name in [folder] + [os.path.join(folder, n) for n in dirs + files]:
                if os.lstat(name).st_dev != device:
                    raise RuntimeError(f'Part of {src} is on another disk; your files were left where they are.')
        target = home / dst
        if not os.path.lexists(target):
            steps.append(['move', src, dst]); return
        if not (source.is_dir() and target.is_dir() and not target.is_symlink()):
            raise RuntimeError(f'{dst} is already beside Viventium AI’s folder; your files were left where they are.')
        for child in sorted(source.iterdir()):
            inner = f'{dst}/{child.name}'
            if os.path.lexists(home / inner):
                if os.path.lexists(home / (inner + ASIDE)):
                    raise RuntimeError(f'{inner} is in both places; your files were left where they are.')
                steps.append(['aside', inner, inner + ASIDE])
            steps.append(['move', f'{src}/{child.name}', inner])
    for src, dst in moves:
        take(src, dst)
    return steps


def listing(top: Path) -> list[tuple[str, str, int]]:
    """Everything under one moved path: name, kind and size (logs may grow while they move: compared apart)."""
    if not os.path.lexists(top):
        return []
    found = []
    def entry(path, name):
        st = os.lstat(path)
        kind = 'link' if os.path.islink(path) else 'dir' if os.path.isdir(path) else 'file'
        reach = '' if kind != 'link' else ('+' if os.path.exists(path) else '-')
        found.append((name, kind + reach, st.st_size if kind == 'file' else 0))
    entry(top, '.')
    if top.is_dir() and not top.is_symlink():
        for folder, dirs, files in os.walk(top):
            for n in sorted(dirs + files):
                path = os.path.join(folder, n)
                entry(path, os.path.relpath(path, top))
    return sorted(found)


def same_listing(before, after, growing=False) -> bool:
    if not growing:
        return before == after
    later = {name: (kind, size) for name, kind, size in after}
    return all(name in later and later[name][0] == kind and later[name][1] >= size for name, kind, size in before)


def databases(home: Path, tops) -> list[str]:
    """Each SQLite database among her moved state, opened and checked where it now is."""
    import sqlite3
    bad = []
    for top in tops:
        for folder, _, files in os.walk(home / top):
            for name in files:
                path = Path(folder) / name
                if path.is_symlink():
                    continue
                with path.open('rb') as head:
                    if head.read(16) != b'SQLite format 3\x00':
                        continue
                try:
                    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
                        said = db.execute('PRAGMA quick_check').fetchone()[0]
                except sqlite3.Error as error:
                    said = str(error)
                if said != 'ok':
                    bad.append(f'{path.relative_to(home)}: {said}')
    return bad


def prune_code(folder: Path, owned) -> list[str]:
    """Runtime code out of an adopted older release: each file at a path a release here owns, and each rebuilt
    environment (REBUILD, and its Workers' xPerfect environments, STATE_BUILDS), and what its build wrote (BUILDS). A
    link is never followed; folders left empty go. Returns what is left, other than its stamps and its adoption mark:
    never anything this cannot name as code."""
    for rel in sorted(BUILDS):
        if os.path.lexists(folder / rel):
            mutate('remove', folder / rel)
    for top, dirs, files in os.walk(folder):
        here = Path(top)
        state = here.parent == folder / 'brain' and here.match(OLDER_STATES.split('/')[-1])
        for name in list(dirs):
            path = here / name
            if path.is_symlink():  # (a link to a folder: a file here, never walked into)
                dirs.remove(name); files.append(name)
            elif name in REBUILD or (state and name in STATE_BUILDS):
                mutate('remove', path); dirs.remove(name)
        for name in files:
            if (here / name).relative_to(folder).as_posix() in owned:
                mutate('remove', here / name)
    for top, _, _ in os.walk(folder, topdown=False):
        here = Path(top)
        if here != folder and not here.is_symlink() and not any(here.iterdir()):
            here.rmdir()
    left = []
    for top, dirs, files in os.walk(folder):
        here = Path(top)
        for name in files + [d for d in dirs if (here / d).is_symlink()]:
            rel = (here / name).relative_to(folder).as_posix()
            if rel not in MARKS:
                left.append(rel)
    return sorted(left)


def keeper_plist() -> Path:
    return Path.home() / 'Library/LaunchAgents/ai.viventium-light.package.keep.plist'


def reload_keeper(plist) -> bool:
    """launchd holds a loaded keeper's settings as they were at login: one that is loaded is loaded again, a moment after
    this update's own process has ended, so it logs where her logs are now. One that is not loaded is left alone."""
    label = f'gui/{os.getuid()}/{Path(plist).stem}'
    if subprocess.run(['/bin/launchctl', 'print', label], capture_output=True).returncode:
        return False
    subprocess.Popen(['/bin/sh', '-c', 'sleep 5; /bin/launchctl bootout "$1"; /bin/launchctl bootstrap "${1%/*}" "$2"',
                      'keeper', label, str(plist)], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def repoint(files, pairs) -> list[str]:
    """Paths written into her settings (her Workers' settings, the login keeper) name where her data was: point them
    at where it is now, longest first. Returns the files changed; the same call with each pair reversed undoes it."""
    pairs = sorted(pairs, key=lambda p: -len(p[0]))
    changed = []
    for file in map(Path, files):
        try:
            text = file.read_text()
        except (FileNotFoundError, UnicodeDecodeError):
            continue
        fixed = text
        for old, new in pairs:
            fixed = fixed.replace(old, new)
        if fixed != text:
            mutate('write', file, value=fixed.encode())
            changed.append(str(file))
    return changed


def repoint_pairs(root: Path, home: Path, moves) -> list[tuple[str, str]]:
    pairs = {(f'{root}/{a}', f'{home}/{b}') for a, b in moves}
    pairs |= {(f'{root}/{a}', f'{home}/{b}') for a, b in OLDER_MIXED.items()}
    pairs |= {(f'{root}/{rel}', f'{home}/{rel}') for rel in (p.relative_to(root).as_posix() for p in root.glob(OLDER_STATES))}
    return sorted(pairs)


class SpaceWait(RuntimeError):
    pass


class ReleaseHeld(RuntimeError):
    """Something still uses the release after her stop: wait and try later; it is not a failed update."""


class SignInLost(RuntimeError):
    """A new release asked a signed-in install to sign in again: rolled back, and never tried again on this install
    (a newer release is)."""


RESERVE = 3_500_000_000


def running_instance(folder):
    """The supervisor owns service.lock through startup, work and shutdown."""
    lock = folder / 'service.lock'
    if not lock.exists():
        return False
    with lock.open('a') as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def restore_mark(mark: Path, text) -> None:
    """An older install's mark of where its last start stopped, written back as it was before an adoption when it is
    missing. A mark there is left alone. Safe to run again: a rollback cut short runs again from the journal."""
    if text is None or os.path.lexists(mark):
        return
    tmp = mark.with_name(mark.name + '.tmp')
    mutate('mkdir', mark.parent)
    mutate('write', tmp, value=text.encode())
    mutate('rename', tmp, mark)


def require_space(root, staged=None, phase='all', need=0):
    # APFS clones and cache links have no useful apparent-size prediction. NEED: what is about to be written before the
    # next check (a backup), which the 3.5 GB kept free must still be there after.
    free = shutil.disk_usage(root.parent).free
    if free <= RESERVE + need:
        shortfall = RESERVE + need - free + 1
        reason = f'Update waits · Needs {shortfall / 1e9:.2f} GB more free (3.5 GB kept free).'
        notice = notice_path(root)
        atomic(notice, {**read(notice, {}), 'reason': reason, 'space_wait_at': time.time(),
                        'shortfall_bytes': shortfall})
        raise SpaceWait(reason)
    return free


@contextmanager
def preparing(root, staged=None):
    """One prepare at a time, and nothing cleared beside it: a kernel lock, so it goes with whoever held it (GUARDIAN
    keeps a prepare's until its own processes have ended). Yields its descriptor, or None while another holds it. The
    file keeps which copy a prepare last began in (STAGED): the folder itself, not its name, which a newer release
    takes."""
    with open(root.with_name(root.name + '-prepare.lock'), 'a', opener=lambda p, f: os.open(p, f, 0o600)) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield None
            return
        if staged is not None:
            lock.truncate(0)
            lock.write(str(staged.stat().st_ino))
            lock.flush()
        yield lock.fileno()


def begun(root, staged):
    """The last prepare began in this very copy."""
    try:
        return root.with_name(root.name + '-prepare.lock').read_text() == str(staged.stat().st_ino)
    except FileNotFoundError:
        return False


def whole(staged):
    """Every file this release owns is in this copy of it."""
    try:
        owned = (staged / '.vx-owned-files').read_text().splitlines()
    except FileNotFoundError:
        return False
    return all(os.path.lexists(staged / rel) for rel in ('.vx-release', *owned))


def space_run(root, command, staged=None, **kwargs):
    """Measure throughout heavy work; stop its entire process group at the floor, or once another copy has taken the
    place of the one it works in (STAGED)."""
    def room():
        require_space(root)
        if staged is not None and not begun(root, staged):
            raise RuntimeError('Another release has taken the place of this copy.')
    room()
    with subprocess.Popen(command, start_new_session=True, **kwargs) as process:
        try:
            while process.poll() is None:
                room()
                time.sleep(.1)
            room()
        except BaseException:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            raise
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)




def prune(root, staged):
    """Only current, previous and staged releases can own retained environments."""
    keep = set()
    for source in (root, root.with_name(root.name + '-previous'), staged):
        if (source / '.vx-release').exists():
            keep.add((source / '.vx-release').read_text().split()[0])
    envs = root.with_name(root.name + '-envs')
    if envs.exists():
        for folder in envs.iterdir():
            if folder.is_dir() and not folder.is_symlink() and folder.name not in keep:
                mutate('remove', folder)
    from core.backup import retain
    retain()


def clean_temporary(root):
    for suffix in ('-update.json.tmp', '-update-status.json.tmp'):
        root.with_name(root.name + suffix).unlink(missing_ok=True)


# Only this short-lived guardian inherits the coordinator's lock descriptor.
# Its child and all runtime services use close_fds=True. On coordinator death it
# ends the writer before closing the last lock reference, so recovery cannot race it.
GUARDIAN = r"""
import os, signal, subprocess, sys, time
parent, timeout, grouped = int(sys.argv[1]), float(sys.argv[2]), sys.argv[3] == '1'
child = subprocess.Popen(sys.argv[4:], start_new_session=grouped)
def interrupted(*_):
    raise InterruptedError('coordinator cancelled')
signal.signal(signal.SIGTERM, interrupted)
deadline = time.monotonic() + timeout if timeout > 0 else float('inf')
try:
    while child.poll() is None:
        if os.getppid() != parent:
            raise InterruptedError('coordinator ended')
        if time.monotonic() >= deadline:
            raise TimeoutError('runtime writer deadline expired')
        time.sleep(.05)
except BaseException:
    if child.poll() is None:
        if grouped:
            victims = None
        else:
            rows = [list(map(int, line.split())) for line in subprocess.check_output(['ps', '-axo', 'pid=,ppid='], text=True).splitlines()]
            victims = {child.pid}
            while True:
                found = victims | {pid for pid, ppid in rows if ppid in victims}
                if found == victims: break
                victims = found
        def stop(sig):
            if grouped:
                try: os.killpg(child.pid, sig)
                except ProcessLookupError: pass
            else:
                for pid in victims:
                    try: os.kill(pid, sig)
                    except ProcessLookupError: pass
        stop(signal.SIGTERM)
        try: child.wait(timeout=2)
        except subprocess.TimeoutExpired: pass
        stop(signal.SIGKILL)
        child.wait()
    raise
sys.exit(child.returncode)
"""


class Runtime:
    """Run the release's own startup and shutdown criteria, with one fixed home."""
    def __init__(self, root, home=None):
        self.root = root
        # Imports used after the exchange must resolve before the stage path moves.
        from core.backup import restore_update
        from core.worker_store import mend
        self._restore_update, self._mend = restore_update, mend
        from core.paths import home as fixed
        self.home = Path(home) if home is not None else fixed(root)

    def run(self, root, *args, capture=False, lock=None):
        from core.update_gate import descriptor
        held = descriptor(self.root)
        env = dict(os.environ, VX_NO_OPEN='1', VX_FROM_APP='1', VX_KEEPING='1',
                   VX_UPDATE_ROOT=str(self.root), VX_HOME=str(self.home),
                   VX_STATE=str(self.home / 'state'), VX_LOGS=str(self.home / 'logs'))
        env.pop('VX_UPDATE_CHECKPOINT', None)
        env['PATH'] = str(self.root / '.venv/bin') + os.pathsep + env.get('PATH', '')
        if held is not None:
            env['VX_START_ADMITTED'] = '1'
        command = ['/bin/bash', str(root / 'vx'), *args]
        kwargs = dict(cwd=root, env=env, stdin=subprocess.DEVNULL, text=True)
        if held is not None:
            # (her start may use all that is left of the switch: a busy 16 GB Mac had every part but the page up at 90 s)
            timeout = min(SWITCH_SECONDS if args[:1] == ('up',) else 90,
                          max(1, getattr(self, 'deadline', time.monotonic() + SWITCH_SECONDS) - time.monotonic()))
            command = [PYTHON, '-c', GUARDIAN, str(os.getpid()), str(timeout), '1', *command]
            kwargs['pass_fds'] = (held,)
        if lock is not None:  # (a prepare: as long as it takes, its lock held until its own processes have ended, and
            # behind any other work on this Mac; the switch is not: its stop and start have their limits)
            command = [PYTHON, '-c', GUARDIAN, str(os.getpid()), '0', '1', '/usr/bin/nice', '-n', '15', *command]
            return space_run(self.root, command, staged=root, **{**kwargs, 'pass_fds': (lock,)})
        return subprocess.run(command, **kwargs, stdout=subprocess.PIPE if capture else None, check=True)

    def prepare(self, staged, lock):
        self.staged = staged
        self.run(staged, 'update-prepare', str(self.root), lock=lock)

    def busy(self):
        # A stopped runtime need not have a reachable Worker API.
        if (self.home / 'logs/stopped').exists():
            from core.processes import groups
            live = groups(self.home / 'logs', exclude=('menubar',))
            states = any(running_instance(p) for p in (self.home / 'brain').glob('state-*'))
            if not live and not states:
                return []
        return json.loads(self.run(self.staged, 'update-signals', str(self.root), capture=True).stdout)

    def backup(self):
        from core.backup import save_update
        return str(save_update(self.root))

    def stop(self):
        self.run(self.root, 'down')
        self.assert_stopped()

    def assert_stopped(self, *others):
        from core.processes import groups, stop, using_release
        leaving = getattr(self, 'leaving', 3)
        deadline = min(getattr(self, 'deadline', time.monotonic() + leaving), time.monotonic() + leaving)
        while holders := using_release(self.root, *others):
            # Only recorded sessions are ours to stop. Other holders get time to leave.
            stop(self.home / 'logs', exclude=('menubar',))
            if time.monotonic() >= deadline:
                raise ReleaseHeld('Viventium AI did not stop: release held by PIDs ' + str(holders))
            time.sleep(.1)
        alive = groups(self.home / 'logs', exclude=('menubar',))
        states = [p for p in (self.home / 'brain').glob('state-*') if running_instance(p)]
        if alive or states:
            raise RuntimeError('Viventium AI did not stop: ' + str(alive + [str(p) for p in states]))

    def up(self):
        """Her start, once more when a power cut had damaged a database of her Workers: every release up to 0.5.3 (159) ends
        its start there and cannot mend it, so an update cut short could neither go back nor go on, nor any later one."""
        try:
            return self.run(self.root, 'up')
        except subprocess.CalledProcessError:
            if self.mark() or not [line for state in sorted((self.home / 'brain').glob('state-*'))
                                   if not running_instance(state) for line in self._mend(state)]:
                raise
        self.run(self.root, 'up')

    def start(self, same_as=None, judge=True, mark_before=None):
        """Release-owned waits and mind_answers are the health gate. A start that stops at the step the old release
        stood at before the switch (`same_as`), or at the person's own step when the old release stood there or before
        it, is no worse than before: a new release is then judged by its parts and page (`judge`). A stop at the
        person's own step after the old release had passed it (signed in) is SignInLost. One whose plan refused the
        request has started (PLAN_REFUSALS), whichever release it is. A new release whose request is refused as such
        (REFUSED_REQUEST) is put back, unless the old one's was already (`mark_before`, its whole mark): then it is
        their account's, and every update would be undone, the one that helps too. An old release a rollback put
        back (`judge` false) that stops at the person's own step waits for them there, whatever it stood at before, and
        one whose mind did not answer is up with every part: the rollback ends. Stopped at any other step it did not
        stand at before (0.5.1's "offline" is a download it could not finish), it raises, and the rollback stays
        open."""
        # (vx clears the mark only part-way into `up`: a start that fails before that must never read the old one's)
        (self.home / 'logs/blocked').unlink(missing_ok=True)
        try:
            self.up()
        except subprocess.CalledProcessError as error:
            kind, mark = self.blocked(), (self.mark() or '').split()
            if judge and mark[:3] == REFUSED_REQUEST and (mark_before or '').split()[:3] != REFUSED_REQUEST:
                raise
            if kind is not None and kind == same_as:
                pass
            elif ' '.join(mark).removesuffix(' other') in PLAN_REFUSALS:
                pass
            elif not judge and kind == 'mind':
                pass  # The restored release is up, its page with it: only its mind did not answer, asked last (vx).
            elif kind in PERSON_STEPS and (not judge or same_as in PERSON_STEPS | BEFORE_SIGN_IN or self.never_answered()):
                pass
            elif kind in PERSON_STEPS and same_as in PAST_SIGN_IN:
                raise SignInLost(f'The new release stopped at {kind}; this install was past it.') from error
            else:
                raise
            if judge:
                self.run(self.root, 'update-health')

    def blocked(self):
        """The typed step her last start stopped at (vx's logs/blocked kind), or None."""
        kind = (self.mark() or '').split()
        return kind[0] if kind else None

    def stood_at(self):
        """Where this release stood before a switch (the journal's blocked_before): its mark, and with none, a first setup
        that never came to her first answer stood before the sign-in. Quit or a shutdown in its downloads ends the start
        with no mark written, and logs/.first-run stays until vx's first_choice, after the downloads."""
        kind = self.blocked()
        return 'signin' if kind is None and self.never_answered() else kind

    def never_answered(self):
        """A first setup that never came to her first answer has no sign-in to lose, whatever stopped it (a Python that
        verified no download): a new release that waits at the sign-in goes in, or its cure was put back."""
        logs = self.home / 'logs'
        return (any((logs / name).exists() for name in ('.first-run', '.first-conversation-pending'))
                and not (logs / '.first-ready').exists() and not (self.home / 'state/core/conversation.jsonl').exists())

    def mark(self):
        """Her last start's mark as vx wrote it (the kind and its detail), or None."""
        try:
            return (self.home / 'logs/blocked').read_text()
        except FileNotFoundError:
            return None

    def restore(self, backup):
        self._restore_update(self.root, Path(backup))


class OlderRuntime(Runtime):
    """An older release (see `older`) as it runs itself: its data inside its folder, and none of this release's home
    paths in its environment (it would honour VX_STATE). This release's own commands (preparation, the quiet check)
    read the older release's data where it is."""
    def __init__(self, root):
        super().__init__(root, home=root)

    def run(self, root, *args, capture=False, lock=None):
        if Path(root) != Path(self.root):
            return super().run(root, *args, capture=capture, lock=lock)
        return subprocess.run(['/bin/bash', str(Path(root) / 'vx'), *args], cwd=root, env=self.environment(),
                              stdin=subprocess.DEVNULL, text=True, stdout=subprocess.PIPE if capture else None,
                              check=True, timeout=900)

    def environment(self):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith('VX_') and k not in ('PYTHONPATH', 'PYTHONDONTWRITEBYTECODE', 'LIFE')}
        env.update(VX_NO_OPEN='1', VX_FROM_APP='1')
        env['PATH'] = str(self.root / '.venv/bin') + os.pathsep + env.get('PATH', '')
        return env

    def holders(self, *others):
        """Processes using the older release (its parts run from inside it), other than this one and its parents. One
        whose only use of it is a log it writes holds none of her data (launchd's keeper writes logs/keep.log): a rename
        on the same volume keeps its writes in the moved file."""
        mine, pid = set(), os.getpid()
        while pid > 1 and pid not in mine:
            mine.add(pid)
            try:
                pid = int(subprocess.run(['/bin/ps', '-o', 'ppid=', '-p', str(pid)], capture_output=True, text=True).stdout)
            except ValueError:
                break
        roots = [str(Path(p).resolve()) for p in (self.root, *others)]
        logs = str((self.root / 'logs').resolve()) + '/'
        from core.processes import open_files
        found, pid, fd = set(), None, ''
        for line in open_files(roots, 'pfn').splitlines():
            if line.startswith('p'):
                pid, fd = int(line[1:]), ''
            elif line.startswith('f'):
                fd = line[1:]
            elif line.startswith('n/') and pid is not None and pid not in mine:
                name = line[1:]
                if any(name == root or name.startswith(root + '/') for root in roots):
                    if not (fd.isdigit() and name.startswith(logs)):  # (cwd, program, library or her data: held)
                        found.add(pid)
        return sorted(found)

    def busy(self):
        busy = [] if not self.holders() else super().busy()
        try:  # (a start of its own at work: its display lock names a live process)
            os.kill(int((self.root / 'logs/up.lock/pid').read_text()), 0)
            busy.append('start')
        except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
            pass
        return busy

    def stop(self):
        self.run(self.root, 'down')
        self.assert_stopped()

    def assert_stopped(self, *others):
        deadline = time.monotonic() + 10
        while holders := self.holders(*others):
            if time.monotonic() >= deadline:
                raise ReleaseHeld('Viventium AI did not stop: release held by PIDs ' + str(holders))
            time.sleep(.2)
        if states := [str(p) for p in (self.root / 'brain').glob('state-*') if running_instance(p)]:
            raise RuntimeError('Viventium AI did not stop: ' + str(states))

    def own_backup_bytes(self):
        """About what its own backup takes: the files a backup keeps of the data in its folder, as this release reads
        them (the check after its backup measures what it took)."""
        from core import backup
        kept = {name: os.environ.pop(name) for name in ('VX_HOME', 'VX_STATE', 'VX_LOGS') if name in os.environ}
        try:  # (its data is in its own folder, never this instance's home)
            return backup.save_bytes(self.root)
        finally:
            os.environ.update(kept)

    def own_backup(self):
        """Its own backup (./vx backup), checked by its own reader, before anything of hers moves."""
        said = self.run(self.root, 'backup', 'save', capture=True).stdout
        if 'each checked: ' not in said:
            raise RuntimeError('The backup before the move did not say where it is.')
        folder = said.split('each checked: ', 1)[1].splitlines()[0].strip()
        code = ('import sys\nfrom pathlib import Path\ntry:\n    from core.backup import damaged\n'
                'except ImportError:\n    sys.exit(3)\nbad = damaged(Path(sys.argv[1]))\nprint(bad)\nsys.exit(1 if bad else 0)\n')
        check = subprocess.run([str(self.root / '.venv/bin/python'), '-c', code, folder], cwd=self.root,
                               env={**self.environment(), 'PYTHONPATH': str(self.root)}, capture_output=True,
                               text=True, timeout=900)
        if check.returncode == 3:  # (its reader has no check of its own: this release's reads the same manifest)
            from core.backup import damaged
            bad = damaged(Path(folder))
        else:
            bad = [check.stdout.strip() or check.stderr.strip()[-300:]] if check.returncode else []
        if bad:
            raise RuntimeError('The backup before the move did not check: ' + ', '.join(map(str, bad))[:300])
        return folder


def signals() -> list[str]:
    """Fail closed on unknown work; no log parsing, no guessed text states."""
    from core import state, jobs, schedules
    from brain.feelings import her_turn
    busy = []
    if state.call_live():
        busy.append('call')
    if her_turn():
        busy.append('turn')
    if any(e.get('running') if e.get('id') in schedules.NIGHT else e.get('firing_at') for e in schedules._load('due')):
        busy.append('scheduled')  # includes awareness beats until schedules.done; a night routine only while its run is
        # going: one that waits (every route it may use rests) would hold an update until her night ends
    if os.environ.get('VX_SIGNAL_OFFLINE'):
        busy.append('offline')  # (vx update-signals: her online mind could not answer the new release's start)
    from core.paths import data
    pending = read(data('logs/settings-pending.json'), {})
    if pending.get('state') in {'waiting', 'restarting'}:
        try:
            pid = int(data('logs/settings-apply.pid').read_text())
            if pid > 0:
                os.kill(pid, 0)
                busy.append('settings')
        except (FileNotFoundError, ProcessLookupError, PermissionError, ValueError):
            pass  # (gone; or, after a restart of this Mac, its number is another's now)
    outbox = read(state.STATE_ROOT / 'core/telegram-outbox.json', [])
    if any(e.get('state') == 'sending' and jobs._alive(e.get('pid')) for e in outbox):  # (its sender gone: nothing goes out)
        busy.append('telegram-delivery')
    configured = os.environ.get('VX_SIGNAL_STATES', '')
    folders = [Path(p) for p in configured.split(os.pathsep) if p]
    active = queued = 0
    for folder in folders:
        if not running_instance(folder):
            continue
        port = read(folder / 'config.json', {}).get('ports', {}).get('api')
        if not port:
            busy.append('xperfect-unknown'); continue
        try:
            token = read(folder / 'secrets.json')['api_token']
            request = urllib.request.Request(f'http://127.0.0.1:{port}/v1/metrics/summary', headers={'Authorization': 'Bearer ' + token})
            with urllib.request.urlopen(request, timeout=5) as reply:
                counts = json.load(reply)
            active, queued = active + counts['active_runs'], queued + counts['queued_runs']
            if any(counts[k] for k in ('due_schedules', 'callback_pending', 'callback_delivering')):
                busy.append('xperfect')
        except Exception:
            busy.append('xperfect-unknown')
    # (Unreachable work is still owed; never assume it stopped. A job nobody follows, its conversation closed, is written
    # down as at work until somebody is back, though its Worker is long done: it holds an update only while a run is there.)
    if jobs.at_work(strict=True, followed=not (active or queued)):
        busy.append('worker')
    # (xPerfect counts a Worker that waits for an answer as active: only an answer moves those)
    asking = sum(map(jobs.waits_for_them, jobs.open_jobs(strict=True)))
    if active > asking or (queued and not active):
        busy.append('xperfect')
    return busy


def documents_answered() -> None:
    """macOS holds the first read of a person's Documents until they answer its question. It is read here, before
    anything of hers stops and before the switch's clock runs: she goes on as she is, however long they are away."""
    try:
        os.listdir(Path.home() / 'Documents')
    except OSError:  # (refused, or no such folder: as at any start, she runs without it)
        pass


def open_new_app(root, home) -> None:
    """The switch is whole. The app this version came in opens in place of an older program still running (its
    --after-update says so, and leaves the mark of an update's relaunch); with none, nothing opens. Nothing here can undo
    or fail the update."""
    quiet = dict(stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    try:
        marker = home / '.vx-app'
        candidate = os.environ.get('VX_UPDATE_APP')
        app = Path(candidate or marker.read_text().strip())
        if (app / 'Contents/Resources/Light/.vx-release').read_text() != (root / '.vx-release').read_text():
            return
        if candidate and (not marker.exists() or marker.read_text().strip() != candidate):
            tmp = marker.with_suffix('.tmp')
            mutate('write', tmp, value=(candidate + '\n').encode())
            mutate('rename', tmp, marker)
            subprocess.run(['/bin/bash', str(root / 'vx'), 'update-login'], stdout=subprocess.DEVNULL, **quiet)
        mark = subprocess.run([str(app / 'Contents/MacOS/Viventium'), str(root), '--after-update'],
                              stdout=subprocess.PIPE, text=True, **quiet).stdout.strip()
        if mark and subprocess.run([OPEN, '-g', '-n', str(app)], stdout=subprocess.DEVNULL, **quiet).returncode:
            Path(mark).unlink(missing_ok=True)
    except (OSError, UnicodeDecodeError, subprocess.TimeoutExpired):
        pass


class Update:
    def __init__(self, root, staged, runtime=None, checkpoint=lambda step: None):
        from core.paths import home
        self.root, self.staged = root.absolute(), staged.absolute()
        self.home = home(self.root)
        self.previous = root.with_name(root.name + '-previous')
        self.journal = root.with_name(root.name + '-update.json')
        self.notice = notice_path(root)
        self.runtime = runtime or Runtime(self.root)
        self.checkpoint = checkpoint
        self.record = {}

    def step(self, name):
        self.checkpoint(name)
        checkpoint(name)

    def held(self, by, reason=''):
        """What holds this update back, in the words Settings of the version in use shows (`status`): BY 'files', 'parts' or
        'work'. With no REASON, BY holds it no more, and only its own words go. The rest of the notice stays: a build's
        count of failures is in it."""
        before = read(self.notice, {})
        if not reason and before.get('held') != by:
            return
        after = {**before, 'held': by if reason else '', 'reason': reason}
        if after != before:  # (a try comes every two minutes: written once)
            atomic(self.notice, after)

    def busy(self):
        """Her work that a switch would cut off, told; [] when there is none."""
        try:
            busy = self.runtime.busy()
        except Exception:  # (not known is not free: it waits, and says that too)
            self.held('work', 'Update waits · It could not see whether Viventium AI is at work. It tries again by itself.')
            raise
        self.held('work', '' if not busy else
                  MICROPHONE if 'call' in busy else
                  'Update waits · Goes in once this Mac is online.' if 'offline' in busy else
                  'Update waits · Goes in once Viventium AI has finished its work.')
        return busy

    def ready(self):
        """`prepared`, told when it ends in an error: in a log alone, nobody learns why a Mac stays on its version."""
        mark, began = self.home / 'logs/blocked', time.time() - 1
        try:
            done = self.prepared()
        except SpaceWait:  # (its own words are there: require_space)
            raise
        except Exception:
            # (vx says there what a download ran into; only what this try wrote is about this try)
            said = mark.read_text().split() if mark.exists() and mark.stat().st_mtime >= began else []
            self.held('parts', f'Update waits · Needs {said[1]} GB free.' if said[:1] == ['disk'] and len(said) > 1 else
                      'Update waits · Its parts could not be fetched yet. It tries again by itself.')
            raise
        if done:
            self.held('parts')
        return done

    def counted(self, backup):
        """The space check again, now that the backup is made (it was counted before it: this is what it took). Under the
        3.5 GB kept free, that backup is removed and the update waits, its rollback counting no failure."""
        try:
            require_space(self.root, self.staged)
        except SpaceWait:
            mutate('remove', Path(backup))
            raise

    def receipt(self, result, reason='', naming=False):
        """The update's result, told (its notice) and logged. Its journal closes with it, except at the end of a switch
        (naming): there it stays, marked, until the way back is named, so a stop before that is finished by the next
        start or the app's next try (_recover), never undone."""
        self.record.update(result=result, reason=reason)
        if naming:
            atomic(self.journal, {**self.record, 'naming': True})
        atomic(self.notice, self.record)
        self.log(self.record)
        if not naming:
            self.journal.unlink(missing_ok=True)
        sync(self.root.parent)
        return result

    def log(self, line):
        logs = self.home / 'logs'
        try:
            logs.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = logs / 'updates.jsonl'
            previous = logs / 'updates.jsonl.1'
            if previous.exists() and time.time() - previous.stat().st_mtime > 14 * 86400:
                previous.unlink()
            if path.exists():
                with path.open('rb') as old:
                    first = old.readline(65536)
                try:
                    row = json.loads(first)
                    age = time.time() - float(row.get('at') or row.get('started') or 0)
                except (ValueError, TypeError, AttributeError, RecursionError):
                    age = 0
                if age > 7 * 86400 or path.stat().st_size > 262144:
                    path.replace(previous)
            with open(path, 'a', opener=lambda p, f: os.open(p, f, 0o600)) as out:
                out.write(json.dumps(line) + '\n')
                out.flush()
                os.fsync(out.fileno())
        except OSError:
            pass  # The durable update receipt is separate. A full log must never undo it.

    def unanswered(self, home):
        """What this release's start answered about who hears (HEARS) goes with a switch that is taken back, where nothing was
        answered before: the release put back knows no such answer, and a plan connected there would hear from the next try on
        with no press. Behind her stop, and before the older program stands there again: that one knows no undo of it."""
        if self.record.get('plan_hears') is False:
            (home / HEARS).unlink(missing_ok=True)

    def rollback(self):
        if self.record.get('adopt'):
            return self._adopt_rollback()
        self.step('rollback_stop')
        original = self.record['from_stamp']
        def stamp(folder):
            try: return (folder / '.vx-release').read_text()
            except FileNotFoundError: return None
        # Exchange is atomic: root always names one whole executable release.
        exchanged = stamp(self.root) != original
        if exchanged:
            # She is down until this ends, so it has its own time (a start that ran out may have used the switch's), and
            # what is still leaving gets longer than a switch gives it, where a refusal only means later.
            self.runtime.deadline, self.runtime.leaving = time.monotonic() + 90, 20
        try:
            self.runtime.stop()
        except Exception:
            if exchanged:
                raise
            # Nothing was swapped: the intact previous release only needs to start again. A process that is not
            # hers (a Terminal in the folder) or one that would not stop must never leave her down.
        if exchanged:
            old = next((p for p in (self.previous, self.staged) if stamp(p) == original), None)
            if old is None:
                raise RuntimeError('Previous release is missing; kept all data for recovery.')
            self.runtime.assert_stopped(old)
            self.unanswered(self.home)
            mutate('exchange', self.root, old)
        self.step('rollback_rename')
        if self.record.get('backup'):
            number = read(self.home / 'state/schema.json', {'schema': 0})['schema']
            # Restore intent persists across a kill during schema restoration.
            if not self.record.get('restore_done') and (self.record.get('restore') or number > self.record['previous_schema']):
                self.record['restore'] = True
                atomic(self.journal, self.record)
                self.runtime.restore(self.record['backup'])
                self.record['restore_done'] = True
                atomic(self.journal, self.record)
        self.runtime.deadline = time.monotonic() + SWITCH_SECONDS
        self.step('rollback_start')
        self.runtime.start(same_as=self.record.get('blocked_before'), judge=False)
        self.step('rollback_health')

    def _recover(self):
        if not self.journal.exists():
            self.clear_stage()
            clean_temporary(self.root)
            return False
        self.record = read(self.journal)
        self.staged = Path(self.record['staged'])
        if self.record.pop('naming', False):  # (its switch ended, receipt written: only the naming is left)
            self.name_way_back()
            return False
        self.rollback()
        if self.record.get('adopt'):
            self.receipt('rolled_back', 'Not moved to this version yet · It was interrupted; your files are where they '
                                        'were. It tries again by itself.')
        else:
            self.receipt('rolled_back', 'The update was interrupted. The previous version is running.')
        return True

    def recover(self):
        from core.update_gate import closed
        with closed(self.root):
            return self._recover()

    def clear_stage(self):
        """What an interrupted prepare or copy left in the stage goes. A copy being prepared is left to it (its lock),
        and a whole one no prepare has begun in is the app's new copy: it lets go of its own lock before it starts the
        updater there, and a start of hers that waited for that lock comes first."""
        stage = self.root.with_name(self.root.name + '-next')
        def left():
            return stage.exists() and not (stage / '.vx-complete').exists() and (
                begun(self.root, stage) or not whole(stage))
        if left():
            with preparing(self.root) as lock:
                if lock is not None and left():  # (a prepare may just have ended, its copy ready)
                    shutil.rmtree(stage)

    def prepared(self):
        """This release made ready in its stage, beside the running one; its complete marker is written last. False
        while another prepare works: the app's rounds start this again every two minutes, however long one takes."""
        done = self.staged / '.vx-complete'
        if done.exists():
            return True
        with preparing(self.root, self.staged) as lock:
            if lock is None:
                return False
            if not done.exists():
                self.runtime.prepare(self.staged, lock)
                from core.update_gate import closed
                with closed(self.root):  # The app takes this lock to replace the staged copy.
                    if not begun(self.root, self.staged):
                        return False
                    assert_release(self.staged)
                    atomic(done, {'release': version(self.staged)})
            return True

    def failed_out(self):
        """A build that failed here LIMIT times waits for a newer one: its count is read before anything is prepared for
        it (an interrupted switch, its journal, is undone first)."""
        before = read(self.notice, {})
        return (not self.journal.exists() and before.get('failures', 0) >= LIMIT
                and before.get('to_release') == (self.staged / '.vx-release').read_text())

    def keep_way_back(self):
        """The release this one replaced ran until the switch, and this one's switch has ended (started, its receipt
        written): only now is the replaced one the way back (-previous), and the one before it set aside. Until then a
        failure exchanges back with the stage and never touches -previous, so it always holds a release that ran, and a
        build that failed waits whole in its stage, tried again from there: not copied or prepared again.
        Each step is one rename, the removal last, so -previous is never a half copy, and it goes on from wherever a
        stop left it (name_way_back): the one before is moved aside (LEAVING), the replaced one takes its name, then
        the one aside is set aside (set_aside). A replaced release already gone (a newer copy took the stage first)
        leaves the way back as it was."""
        leaving = self.root.with_name(self.root.name + LEAVING)
        def stamp(folder):
            try: return (folder / '.vx-release').read_text()
            except FileNotFoundError: return None
        if stamp(self.staged) == self.record['from_stamp']:
            if self.previous.exists():
                if os.path.lexists(leaving):  # (one left aside by an earlier naming: its way back was named since)
                    self.set_aside(leaving)
                mutate('rename', self.previous, leaving)
                self.step('aside')
            mutate('rename', self.staged, self.previous)
            self.step('renamed')
        elif os.path.lexists(leaving) and not os.path.lexists(self.previous):
            mutate('rename', leaving, self.previous)
        if self.set_aside(leaving):
            self.step('set_aside')

    def name_way_back(self):
        """The end of a switch whose receipt is written (its journal marked naming): the way back named, from wherever
        a stop left it, the receipt written if the stop came first, the journal closed, old environments pruned. Nothing
        of the switch is undone: the release that ran well stays. The journal never outlives a named way back (autostart
        and every newer build wait while it is there): one that cannot be moved stays the way back, and is logged."""
        self.step('naming')
        try:
            self.keep_way_back()
        except OSError as error:
            if not self.previous.exists():
                raise  # (none stands: the journal stays, and the next start goes on from here)
            self.log({'result': 'way_back_kept', 'reason': str(error), 'at': time.time()})
        told = read(self.notice, {})
        if told.get('result') == 'updated' and told.get('started') == self.record.get('started'):
            self.journal.unlink(missing_ok=True)
            sync(self.root.parent)
        else:
            self.receipt('updated')
        prune(self.root, self.staged)

    def set_aside(self, folder):
        """An earlier release is removed when the way back moves on (keep_way_back, once it is moved aside), under its
        own name (REMOVING). One that cannot be removed holds nothing: it is logged, stays under that name with what
        could not go, and is tried again here at each update. Returns whether there was any."""
        name = self.root.name + REMOVING
        if os.path.lexists(folder):
            mutate('rename', folder, self.free(name))
        earlier = sorted(p for p in self.root.parent.iterdir() if p.name.startswith(name))
        for old in earlier:
            try:
                self.remove_release(old)
            except OSError as error:
                self.log({'result': 'not_removed', 'folder': old.name, 'reason': str(error), 'at': time.time()})
        return bool(earlier)

    def free(self, name):
        target, n = self.root.with_name(name), 2
        while os.path.lexists(target):
            target, n = self.root.with_name(f'{name}-{n}'), n + 1
        return target

    def remove_release(self, folder):
        """An adopted older one (ADOPTED) is set aside at the update after the one that adopted it, which has run: its
        runtime code goes (prune_code), and only what is left, anything of hers the adoption did not name, is kept
        aside, once. With nothing left, it goes too."""
        def remove():
            shutil.rmtree(folder, ignore_errors=True)  # (past what cannot go, so only that is left)
            if os.path.lexists(folder):
                shutil.rmtree(folder)  # (and why it cannot)
        if not (folder / ADOPTED).exists():
            remove()
            return
        owned = set()
        for release in (self.root, self.staged):
            try:
                owned |= set((release / '.vx-owned-files').read_text().splitlines())
            except FileNotFoundError:
                pass
        if not prune_code(folder, owned):
            remove()
            return
        mutate('rename', folder, self.free(self.root.name + '-adopted'))

    def begin_anew(self):
        """A first setup that never came to her first answer (never_answered) is set up as on a new Mac: this release in
        its place at once, and what it needs comes behind Connect as the app starts her. The release before is no way back:
        it goes, but for the programs it fetched. The exchange is the only step that counts, so no journal is kept."""
        from core.update_gate import closed
        with closed(self.root):
            require_space(self.root, self.staged)
            schema(self.home / 'state')
            self.record = {'from': version(self.root), 'to': version(self.staged), 'started': time.time(),
                           'to_release': (self.staged / '.vx-release').read_text()}
            self.runtime.deadline = time.monotonic() + SWITCH_SECONDS
            self.runtime.stop()
            self.runtime.assert_stopped(self.staged)
            for part in ('tools/harnesses', 'tools/grok-build'):
                if (self.root / part).is_dir() and not (self.staged / part).exists():
                    mutate('rename', self.root / part, self.staged / part)
            for name in ('.setup-done*', '.first-parts', '.parts-laid', '.first-loaded', '.hello-loaded', 'blocked', 'stopped'):  # (what setup had come to)
                for mark in (self.home / 'logs').glob(name):
                    mark.unlink()
            (self.home / 'logs/.first-run').touch()
            mutate('exchange', self.root, self.staged)
            self.receipt('updated')
            mutate('remove', self.staged)
            prune(self.root, self.staged)
        return 'updated'

    def adoption_waits(self, reason):
        atomic(self.notice, {**read(self.notice, {}), 'reason': reason})
        return 'waiting'

    def adopt(self):
        """Adopt an older install (see `older`): her data into the home beside it, checked, then this release in."""
        from core.update_gate import closed
        home = self.home = self.root.with_name(self.root.name + '-home')
        old = self.runtime = OlderRuntime(self.root)
        old.staged = self.staged
        assert_release(self.staged)
        if self.failed_out():
            return 'waiting'
        if not self.ready():
            return 'waiting'
        if old.busy():
            return self.adoption_waits('Moves to this version once Viventium AI is not busy.')
        documents_answered()
        with closed(self.root):
            if self._recover():
                return 'rolled_back'
            if not older(self.root) or not (self.staged / '.vx-complete').exists():  # (a newer copy took its place)
                return 'waiting'
            if old.busy():
                return self.adoption_waits('Moves to this version once Viventium AI is not busy.')
            before = read(self.notice, {})
            release = (self.staged / '.vx-release').read_text()
            failures = before.get('failures', 0) if before.get('to_release') == release else 0
            if failures >= LIMIT:
                return 'waiting'
            require_space(self.root, self.staged, need=old.own_backup_bytes())
            owned = set((self.staged / '.vx-owned-files').read_text().splitlines())
            moves = older_moves(self.root, owned)
            try:
                steps = adoption_steps(self.root, home, moves)
            except RuntimeError as error:
                return self.adoption_waits(f'Not moved to this version · {error}')
            self.record = {'from': version(self.root), 'to': version(self.staged), 'to_release': release,
                           'staged': str(self.staged), 'from_stamp': (self.root / '.vx-release').read_text(),
                           'previous_schema': 0, 'failures': failures, 'blocked_before': old.stood_at(),
                           'started': time.time(), 'plan_hears': (self.root / HEARS).exists(),
                           'adopt': {'home': str(home), 'running': bool(old.holders()), 'mark': old.mark(),
                                     'steps': [], 'pairs': repoint_pairs(self.root, home, moves), 'repointed': []}}
            old.deadline = time.monotonic() + SWITCH_SECONDS
            atomic(self.journal, self.record)
            try:
                self.step('adopt_stop')
                old.stop()
                self.step('adopt_backup')
                self.record['adopt']['backup'] = old.own_backup()
                self.counted(self.record['adopt']['backup'])
                # (its own stop changes its logs: the plan checked before it is made again for what is there now)
                moves = older_moves(self.root, owned)
                steps = adoption_steps(self.root, home, moves)
                self.record['adopt']['pairs'] = repoint_pairs(self.root, home, moves)
                atomic(self.journal, self.record)
                old.assert_stopped()  # (again, just before anything of hers moves: its backup ran in it)
                was = {b: listing(self.root / a) for kind, a, b in steps if kind == 'move'}
                mutate('mkdir', home)
                for number, step in enumerate(steps, 1):
                    # (journalled before it is made: an undo renames back only what is in the new place)
                    self.record['adopt']['steps'].append(step)
                    atomic(self.journal, self.record)
                    self.step(f'adopt_move_{number}')
                    kind, a, b = step
                    mutate('mkdir', (home / b).parent)
                    mutate('rename', (self.root if kind == 'move' else home) / a, home / b)
                self.step('adopt_check')
                for b, listed in was.items():
                    if not same_listing(listed, listing(home / b), growing=b == 'logs' or b.startswith('logs/')):
                        raise RuntimeError(f'{b} did not arrive whole beside Viventium AI’s folder.')
                # (each whole state folder, wherever its entries moved one by one: a database in it is checked)
                tops = sorted({'state' if b.split('/')[0] == 'state' else '/'.join(b.split('/')[:2])
                               for _, _, b in steps if b.split('/')[0] == 'state' or b.startswith('brain/state-')})
                if bad := databases(home, tops):
                    raise RuntimeError('A database did not open where it was moved: ' + '; '.join(bad)[:300])
                files = [*map(str, sorted(home.glob('brain/state-*/config.json'))), str(keeper_plist())]
                self.record['adopt']['repointed'] = files  # (journalled first: an undo reverses each pair)
                atomic(self.journal, self.record)
                self.record['adopt']['repointed'] = repoint(files, self.record['adopt']['pairs'])
                atomic(self.journal, self.record)
                atomic(self.root / ADOPTED, {'release': self.record['from_stamp'].strip(), 'at': time.time()})
                new = Runtime(self.root, home=home)
                new.deadline = time.monotonic() + SWITCH_SECONDS
                self.step('rename')
                new.assert_stopped(self.staged)
                mutate('exchange', self.root, self.staged)
                self.step('exchanged')
                # (the older install waits in the stage until this one has started: as in apply, the way back is
                # named only once the switch has ended, so an undo never leaves the build that failed as previous)
                new.start(same_as=self.record['blocked_before'], mark_before=self.record['adopt']['mark'])
                self.step('start')
                schema(home / 'state', write=True)
                self.step('health')
                notes = self.root / 'brain/whats-new.md'
                if notes.exists():
                    atomic(home / 'state/core/update-greeting.json', {'version': self.record['to'], 'news': notes.read_text()})
                result = self.receipt('updated', naming=True)
                if str(keeper_plist()) in self.record['adopt']['repointed']:
                    reload_keeper(keeper_plist())
            except Exception as error:
                waits = isinstance(error, SpaceWait)  # (the check after its backup: that backup is gone, nothing failed)
                held = isinstance(error, ReleaseHeld) and (self.root / '.vx-release').read_text() == self.record['from_stamp']
                if not held and not waits:
                    self.record['failures'] += 1
                if isinstance(error, SignInLost):
                    self.record['failures'] = max(self.record['failures'], LIMIT)
                self.record['failure'] = str(error)
                self.rollback()
                if waits:
                    return self.receipt('waiting', str(error))
                if held:
                    return self.receipt('waiting', 'Moves to this version once nothing else uses Viventium AI’s folder.')
                if self.record['failures'] >= LIMIT:
                    return self.receipt('rolled_back', 'Not moved to this version · Your files are where they were. '
                                                       'A newer version will try again by itself.')
                return self.receipt('rolled_back', 'Not moved to this version yet · Your files are where they were. '
                                                   'It tries again by itself.')
            # (the switch has ended, its receipt written: nothing after this undoes it)
            self.name_way_back()
            return result

    def _adopt_rollback(self):
        """Undo an adoption: this release out if it came in, every rename back, the older release as it was (its mark of
        where its last start stopped included; started again if it was running)."""
        self.step('rollback_stop')
        adopt = self.record['adopt']
        home = Path(adopt['home'])
        original = self.record['from_stamp']
        def stamp(folder):
            try: return (folder / '.vx-release').read_text()
            except FileNotFoundError: return None
        if stamp(self.root) != original:
            new = Runtime(self.root, home=home)
            new.deadline, new.leaving = time.monotonic() + 90, 20
            new.stop()
            old = next((p for p in (self.previous, self.staged) if stamp(p) == original), None)
            if old is None:
                raise RuntimeError('Previous release is missing; kept all data for recovery.')
            new.assert_stopped(old)
            self.unanswered(home)
            mutate('exchange', self.root, old)
        self.step('rollback_rename')
        repoint(adopt.get('repointed', []), [(new, old) for old, new in adopt['pairs']])
        for kind, a, b in reversed(adopt['steps']):
            back = (self.root if kind == 'move' else home) / a
            if os.path.lexists(home / b) and not os.path.lexists(back):
                mutate('mkdir', back.parent)
                mutate('rename', home / b, back)
            folder = (home / b).parent  # (the folders made to hold it: empty again, so they hold nothing)
            while folder != home and folder.is_dir() and not folder.is_symlink() and not any(folder.iterdir()):
                folder.rmdir()
                folder = folder.parent
        (self.root / ADOPTED).unlink(missing_ok=True)
        # (this release's start removes the mark before it writes its own; interrupted between, the older one had none,
        # and every later try read a stop it had already made as a new one)
        restore_mark(self.root / 'logs/blocked', adopt.get('mark'))
        self.step('rollback_start')
        if adopt.get('running'):
            older_runtime = OlderRuntime(self.root)
            older_runtime.deadline = time.monotonic() + SWITCH_SECONDS
            older_runtime.start(same_as=self.record.get('blocked_before'), judge=False)
        self.step('rollback_health')

    def apply(self):
        from core.update_gate import closed
        if (self.root / '.git').exists():
            raise RuntimeError(CHECKOUT)
        if read(self.journal, {}).get('naming'):  # (a switch that ended before its way back was named: named first)
            self.recover()
            return 'updated'
        if older(self.root):
            return self.adopt()
        self.runtime.staged = self.staged
        try:
            assert_release(self.root)
        except Unowned as error:
            self.held('files', f'Update waits · “{error.paths[0]}” in Viventium AI’s folder is not part of it. '
                               'Move it out and the update goes in.')
            raise
        self.held('files')
        assert_release(self.staged)
        if self.runtime.never_answered() and not self.journal.exists():
            return self.begin_anew()
        if self.failed_out():
            return 'waiting'
        if not self.ready():  # (no checkpoints and no data copies in it)
            return 'waiting'
        if self.busy():
            return 'waiting'
        documents_answered()
        with closed(self.root):
            if self._recover():
                return 'rolled_back'
            if not (self.staged / '.vx-complete').exists():  # (a newer release's copy took its place meanwhile)
                return 'waiting'
            self.step('lock')
            assert_release(self.root)
            assert_release(self.staged)
            if self.busy():
                return 'waiting'
            before = read(self.notice, {})
            target = version(self.staged)
            # (one version names many builds, 0.5.0 every release from 45 on: failures count for the build that failed,
            # by its release stamp, so a newer build is always tried)
            release = (self.staged / '.vx-release').read_text()
            failures = before.get('failures', 0) if before.get('to_release') == release else 0
            if failures >= LIMIT:
                return 'waiting'
            from core.backup import update_bytes
            require_space(self.root, self.staged,
                          need=update_bytes(self.root) if SCHEMA > supported_schema(self.root) else 0)
            schema(self.home / 'state')
            self.record = {'from': version(self.root), 'to': target, 'to_release': release, 'staged': str(self.staged),
                           'from_stamp': (self.root / '.vx-release').read_text(),
                           'previous_schema': supported_schema(self.root), 'failures': failures,
                           'blocked_before': self.runtime.stood_at(), 'mark_before': self.runtime.mark(),
                           'started': time.time(),
                           'plan_hears': (self.home / HEARS).exists()}
            self.runtime.deadline = time.monotonic() + SWITCH_SECONDS
            # One intent protects both directions of the exchange. Data paths are never journalled.
            atomic(self.journal, self.record)
            try:
                self.step('stop')
                self.runtime.stop()
                self.runtime.assert_stopped()
                self.step('stopped')
                if SCHEMA > self.record['previous_schema']:
                    self.record['backup'] = self.runtime.backup()
                    atomic(self.journal, self.record)
                    self.counted(self.record['backup'])
                self.step('rename')
                self.runtime.assert_stopped(self.staged)
                mutate('exchange', self.root, self.staged)
                self.step('exchanged')
                self.runtime.start(same_as=self.record['blocked_before'], mark_before=self.record['mark_before'])
                self.step('start')
                schema(self.home / 'state', write=True)
                self.step('health')
                notes = self.root / 'brain/whats-new.md'
                if notes.exists():
                    atomic(self.home / 'state/core/update-greeting.json', {'version': target, 'news': notes.read_text()})
                self.receipt('updated', naming=True)
            except Exception as error:
                waits = isinstance(error, SpaceWait)  # (the check after its backup: that backup is gone, nothing failed)
                held = isinstance(error, ReleaseHeld) and (self.root / '.vx-release').read_text() == self.record['from_stamp']
                if not held and not waits:
                    self.record['failures'] += 1
                if isinstance(error, SignInLost):
                    self.record['failures'] = max(self.record['failures'], LIMIT)
                self.record['failure'] = str(error)
                self.rollback()
                if waits:
                    return self.receipt('waiting', str(error))
                if held:
                    return self.receipt('waiting', 'Update waits · Another app is using Viventium AI’s folder.')
                return self.receipt('rolled_back', 'Update paused · Current version kept.')
            # (the switch has ended, its receipt written: nothing after this undoes it)
            self.name_way_back()
            return 'updated'


def developer(root: Path) -> int:
    def git(*args, **kw):
        return subprocess.run(['git', '-C', str(root), *args], text=True, check=True, **kw)
    git('fetch', '--tags', '--no-recurse-submodules')
    tags = git('tag', '--list', 'v[0-9]*', '--sort=-version:refname', capture_output=True).stdout.splitlines()
    import re
    tags = [t for t in tags if re.fullmatch(r'v\d+\.\d+\.\d+(-\d+)?', t)]  # (the newest build of a version comes first)
    if not tags:
        print('There is no release tag yet.')
        return 1
    if git('status', '--porcelain', '--untracked-files=normal', '--ignore-submodules=none', capture_output=True).stdout.strip():
        print('Local changes are present, including submodules. Commit or move them, then run ./vx update again.')
        return 1
    git('merge-base', '--is-ancestor', 'HEAD', tags[0])
    runtime = Runtime(root)
    runtime.run(root, 'backup')
    git('merge', '--ff-only', tags[0])
    runtime.run(root, 'up')
    return 0


def greeting() -> str:
    """Consume a fact once when a greeting writer asks. Never insert fixed spoken words."""
    from core.state import STATE_ROOT
    file = STATE_ROOT / 'core/update-greeting.json'
    claim = file.with_suffix('.claimed')
    try:
        file.rename(claim)
    except FileNotFoundError:
        return ''
    try:
        note = read(claim)
        return f"Updated to {note['version']}. What is new:\n{note['news']}\nMention this only if useful in this greeting."
    finally:
        claim.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['adopt', 'recover', 'developer', 'signals', 'schema', 'space', 'mutate'])
    parser.add_argument('root', nargs='?', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('operands', nargs='*')
    args = parser.parse_args()
    if args.action == 'mutate':
        operation, file, *other = args.operands
        mutate(operation, file, other[0] if other else None)
        return 0
    if args.action == 'space':
        require_space(args.root, Path(__file__).resolve().parents[1], os.environ.get('VX_UPDATE_PHASE', 'all')); return 0
    if args.action == 'signals':
        print(json.dumps(signals())); return 0
    if args.action == 'schema':
        from core.state import STATE_ROOT
        schema(STATE_ROOT, write=os.environ.get('VX_SCHEMA_WRITE') == '1'); return 0
    if args.action == 'developer':
        from core.update_gate import closed
        with closed(args.root):
            return developer(args.root)
    staged = Path(__file__).resolve().parents[1]
    args.root = args.root.absolute()
    if (args.root / '.git').exists():
        print(CHECKOUT, file=sys.stderr)
        return 1
    from core.paths import home
    # (never inside a release being exchanged; an older one is its own home until adopted)
    place = args.root.with_name(args.root.name + '-home') if older(args.root) else home(args.root)
    place.mkdir(parents=True, exist_ok=True)
    os.chdir(place)
    update = Update(args.root, staged)
    if args.action == 'recover':
        update.recover()
        return 1 if update.record.get('result') == 'unavailable' else 0
    try:
        result = update.apply()
    except SpaceWait as error:
        print(f'Update paused: {error}', file=sys.stderr)
        return 28  # (no room, as core/downloads.py says it: the app names that cause for it alone)
    if result == 'updated':
        open_new_app(args.root, update.home)
    return 0 if result in ('updated', 'waiting', 'rolled_back') else 1


if __name__ == '__main__':
    sys.modules['core.updates'] = sys.modules[__name__]
    os.environ.pop('VX_EXEC_PYTHON', None)
    try:
        sys.exit(main())
    except Exception as error:
        print(f'Update paused: {error}', file=sys.stderr)
        sys.exit(1)
