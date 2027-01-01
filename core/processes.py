"""Recorded sessions. Helpers keep the session; its leader stays until its children end."""
import calendar
import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time


class _StatFS(ctypes.Structure):  # struct statfs with 64-bit inodes, <sys/mount.h> (2168 bytes)
    _fields_ = [('f_bsize', ctypes.c_uint32), ('f_iosize', ctypes.c_int32), ('f_blocks', ctypes.c_uint64),
                ('f_bfree', ctypes.c_uint64), ('f_bavail', ctypes.c_uint64), ('f_files', ctypes.c_uint64),
                ('f_ffree', ctypes.c_uint64), ('f_fsid', ctypes.c_int32 * 2), ('f_owner', ctypes.c_uint32),
                ('f_type', ctypes.c_uint32), ('f_flags', ctypes.c_uint32), ('f_fssubtype', ctypes.c_uint32),
                ('f_fstypename', ctypes.c_char * 16), ('f_mntonname', ctypes.c_char * 1024),
                ('f_mntfromname', ctypes.c_char * 1024), ('f_flags_ext', ctypes.c_uint32),
                ('f_reserved', ctypes.c_uint32 * 7)]


def _mounts():
    """(mount point, device) of every mounted file system, from the mount table (getfsstat), asking none of them."""
    libc = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    try:
        getfsstat = libc['getfsstat$INODE64']  # (an Intel Mac's 64-bit-inode name; Apple silicon has only getfsstat)
    except AttributeError:
        getfsstat = libc.getfsstat
    count = getfsstat(None, 0, 2)  # 2 = MNT_NOWAIT: the table as it is
    mounts = (_StatFS * max(count + 8, 1))()
    count = getfsstat(mounts, ctypes.sizeof(mounts), 2)
    if count < 0:
        raise RuntimeError('Cannot check processes holding the release: the mount table cannot be read')
    return [(os.fsdecode(mount.f_mntonname), mount.f_fsid[0]) for mount in mounts[:count]]


def unreadable_devices(wait=2.0):
    """The devices of mounted file systems whose mount point cannot be read: a Time Machine snapshot mount left in the
    table after its snapshot went fails at once, and a mount that does not answer within `wait` seconds counts too
    (each is asked on a thread of its own that is never waited for again, so a hung network mount never holds this)."""
    readable, asked = set(), []
    for path, device in _mounts():
        def read(path=path, device=device):
            try:
                os.stat(path)
                readable.add((path, device))
            except OSError:
                pass
        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        asked.append((thread, path, device))
    deadline = time.monotonic() + wait
    for thread, _, _ in asked:
        thread.join(max(0.0, deadline - time.monotonic()))
    return {device for thread, path, device in asked if thread.is_alive() or (path, device) not in readable}


def open_files(roots, fields):
    """lsof's -F records of every process, read to find the ones using the release roots. Fails closed: a root that
    cannot be read, a warning while no mount is unreadable, an unreadable mount on a root's own device, or anything
    lsof writes on stderr with -w, refuses."""
    devices = set()
    for root in roots:
        try:
            devices.add(os.stat(root).st_dev)
        except OSError as error:
            raise RuntimeError(f'Cannot check processes holding the release: {error}') from None
    def lsof(*options):
        result = subprocess.run(['/usr/sbin/lsof', *options, '-nP', '-F' + fields], capture_output=True, text=True,
                                timeout=60)  # (0.5 s on a quiet Mac, 10 s seen on a busy one)
        if result.returncode:
            raise RuntimeError('Cannot check processes holding the release: ' + result.stderr.strip())
        return result
    for _ in range(4):  # (a disk image or a stick that comes or goes in this very second: looked at again once it has)
        result = lsof()
        if not result.stderr.strip():
            return result.stdout
        if unreadable := unreadable_devices():
            break
        time.sleep(1)
    # lsof warned. Only when the mount table shows unreadable mounts, none of them on a root's own device, is it asked
    # again with -w (its warnings about those mounts left out: it lists every other file system in full, the
    # release's own included). Otherwise, or if lsof still writes anything, the check refuses as it always did.
    if not unreadable or unreadable & devices:
        raise RuntimeError('Cannot check processes holding the release: ' + result.stderr.strip())
    result = lsof('-w')
    if result.stderr.strip():
        raise RuntimeError('Cannot check processes holding the release: ' + result.stderr.strip())
    return result.stdout


def using_release(root, *others):
    """Read the kernel's paths, independent of our session records. Never match process names."""
    roots = [str(Path(p).resolve()) for p in (root, *others)]
    found, pid = set(), None
    for line in open_files(roots, 'pn').splitlines():
        if line.startswith('p'):
            pid = int(line[1:])
        elif line.startswith('n/') and pid is not None:
            # lsof includes cwd, executable text, mapped libraries and every open file.
            if any(line[1:] == root or line.startswith('n' + root + '/') for root in roots):
                found.add(pid)
    return sorted(found)


class _BSDInfo(ctypes.Structure):  # struct proc_bsdinfo, <sys/proc_info.h>
    _fields_ = [('flags', ctypes.c_uint32), ('status', ctypes.c_uint32), ('xstatus', ctypes.c_uint32),
                ('pid', ctypes.c_uint32), ('ppid', ctypes.c_uint32), ('ids', ctypes.c_uint32 * 7),
                ('comm', ctypes.c_char * 16), ('name', ctypes.c_char * 32), ('nfiles', ctypes.c_uint32),
                ('pgid', ctypes.c_uint32), ('pjobc', ctypes.c_uint32), ('tdev', ctypes.c_uint32),
                ('tpgid', ctypes.c_uint32), ('nice', ctypes.c_int32), ('start_sec', ctypes.c_uint64),
                ('start_usec', ctypes.c_uint64)]


def table():
    """pid -> (pgid, state, start) from the kernel (libproc), as ps prints them, without running ps: /bin/ps is
    setuid root, and a sandboxed caller (the settings page under test) may not start it."""
    libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    count = libproc.proc_listallpids(None, 0) + 64
    pids = (ctypes.c_int * count)()
    pids = pids[:libproc.proc_listallpids(pids, ctypes.sizeof(pids))]
    rows, info = {}, _BSDInfo()
    for pid in pids:
        # 3 = PROC_PIDTBSDINFO; a process gone (or a zombie without its task) returns less and is left out.
        if pid and libproc.proc_pidinfo(pid, 3, 0, ctypes.byref(info), ctypes.sizeof(info)) == ctypes.sizeof(info):
            started = time.strftime('%a %b %e %H:%M:%S %Y', time.localtime(info.start_sec))  # (ps's lstart)
            rows[pid] = (info.pgid, 'Z' if info.status == 5 else 'S', started)  # 5 = SZOMB
    return rows


def began(pid):
    """When a process started, in seconds since 1970, the same in every time zone; None when it is not there."""
    info = _BSDInfo()
    size = ctypes.sizeof(info)
    libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    return info.start_sec if libproc.proc_pidinfo(pid, 3, 0, ctypes.byref(info), size) == size else None


def ended(pid):
    """Whether a process has ended and only waits for its parent to ask how: it keeps its number until then."""
    info = _BSDInfo()
    size = ctypes.sizeof(info)
    libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    # (1: one that has ended is named as well; 5 = SZOMB)
    return libproc.proc_pidinfo(pid, 3, ctypes.c_uint64(1), ctypes.byref(info), size) == size and info.status == 5


def same(item, pid, born, file):
    """Whether a session record names this very process (`born`: its start as table() prints it here). A record keeps
    that start twice: as the zone of its day printed it ('born', what an older release reads) and in seconds ('start').
    One without 'start' must have been written once the process had started, and read the same here or, kept in another
    zone (quarter hours apart), have been written within seconds of that start. Before, a Mac taken to another time zone
    lost every record: Turn off's sweep dropped them and left her parts running."""
    if item.get('start'):
        return began(pid) == item['start']
    here = item.get('born') == born
    try:
        said = None if here else calendar.timegm(time.strptime(item['born'], '%a %b %d %H:%M:%S %Y'))
        start, written = began(pid), file.stat().st_mtime
    except (KeyError, OSError, TypeError, ValueError):
        return False
    if start is None:  # (nothing there to compare the record's own time with)
        return here
    return written >= start and (here or (written - start <= 10 and (said - start) % 900 == 0))


def members(session, rows=None):
    found = []
    for pid, (_, state, _) in (rows or table()).items():
        if state.startswith('Z'):
            continue
        try:
            if os.getsid(pid) == session:
                found.append(pid)
        except ProcessLookupError:
            pass
    return found


def groups(logs, exclude=()):
    rows = table()
    found = []
    for file in (Path(logs) / 'processes').glob('*.json'):
        try:
            item = json.loads(file.read_text())
        except FileNotFoundError:
            continue  # A session can finish between listing and reading its record.
        pid = item['pid']
        row = rows.get(pid)
        if item['name'] in exclude:
            continue
        if row and not same(item, pid, row[2], file):
            file.unlink(missing_ok=True)
            continue
        if row and row[0] == pid and not row[1].startswith('Z'):
            found.append(pid)
        elif members(pid, rows):
            # A group with a dead leader still belongs to that leader until its last member exits.
            found.append(pid)
        else:
            file.unlink(missing_ok=True)
    return found


def stop(logs, exclude=()):
    targets = groups(logs, exclude)
    for sig, seconds in ((signal.SIGTERM, 3), (signal.SIGKILL, 3)):
        for pid in targets:
            try:
                for member in members(pid):
                    os.kill(member, sig)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            targets = groups(logs, exclude)
            if not targets:
                return
            time.sleep(.05)
    raise RuntimeError('Viventium AI processes did not stop: ' + ', '.join(map(str, targets)))


def launch(logs, name, command):
    pid = os.getpid()
    inherited = os.environ.get('VX_PROCESS_SESSION') == str(os.getsid(0))
    if inherited:
        # Helpers keep their parent's recorded session, including the interval before exec.
        os.setpgid(0, 0)
    elif os.getsid(0) != pid:
        os.setsid()
    directory = Path(logs) / 'processes'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = directory / f'{pid}.json'
    if not inherited:
        pending = file.with_suffix('.pending')
        pending.write_text(json.dumps({'pid': pid, 'born': table()[pid][2], 'start': began(pid), 'name': name}))
        pending.chmod(0o600)
        pending.replace(file)
        os.environ['VX_PROCESS_SESSION'] = str(pid)
    if os.environ.pop('VX_PROCESS_NOTIFY', ''):
        ready = Path(logs) / 'process-ready'
        ready.mkdir(mode=0o700, parents=True, exist_ok=True)
        (ready / str(pid)).touch(mode=0o600)
    # Keep each private Ollama listener in its recorded PID. A dead wrapper
    # could otherwise leave its socket behind, blocking the keeper's next retry.
    if inherited or name in ('embed-model', 'model', 'worker-model'):
        os.execvp(command[0], command)
    child = subprocess.Popen(command)
    stopping = False
    def terminate(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    while not stopping:
        result = child.poll()
        if result is not None:
            if result or not [p for p in members(pid) if p != pid]:
                break
        time.sleep(1 if result is not None else .1)
    # Natural helper exit leaves its descendants supervised until they finish or down stops them.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    # The Workers' manager is told first, alone, and ends its Workers itself: it then knows the stop for what it is and
    # keeps their jobs for the next start. Told together, a Worker could be gone first, and its job was written as failed.
    if stopping and name.startswith('xperfect') and child.poll() is None:
        child.terminate()
        try: child.wait(8)  # (within the 15 s xPerfect gives each of its services)
        except subprocess.TimeoutExpired: pass
    for member in members(pid):
        if member != pid:
            try: os.kill(member, signal.SIGTERM)
            except ProcessLookupError: pass
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        child.poll()
        remaining = [p for p in members(pid) if p != pid]
        if not remaining:
            file.unlink(missing_ok=True)
            return child.returncode or 0
        time.sleep(.05)
    for member in members(pid):
        if member != pid:
            try: os.kill(member, signal.SIGKILL)
            except ProcessLookupError: pass
    child.wait()
    file.unlink(missing_ok=True)
    return child.returncode or 0


if __name__ == '__main__':
    if sys.argv[1] == 'stop':
        stop(sys.argv[2], sys.argv[3:])
    elif sys.argv[1] == 'check':
        if live := groups(sys.argv[2], sys.argv[3:]):
            raise RuntimeError('Viventium AI processes are still alive: ' + str(live))
    else:
        sys.exit(launch(sys.argv[2], sys.argv[3], sys.argv[4:]))
