"""One kernel lock for lifecycle operations. Data writers never take it."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import threading

_held = threading.local()


def path(root=None):
    root = Path(root or os.environ.get('VX_UPDATE_ROOT') or Path(__file__).resolve().parents[1])
    return root.with_name(root.name + '-admission.lock')


def descriptor(root):
    return getattr(_held, 'fd', None) if getattr(_held, 'file', None) == path(root) else None


@contextmanager
def closed(root):
    if descriptor(root) is not None:
        yield
        return
    with path(root).open('a') as lock:
        os.chmod(path(root), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        _held.file, _held.fd = path(root), lock.fileno()
        try:
            yield
        finally:
            _held.file = _held.fd = None




def start(root, args):
    from core.updates import Update, GUARDIAN
    from core.paths import home
    root = root.absolute()
    home(root).mkdir(parents=True, exist_ok=True)
    os.chdir(home(root))  # The coordinator must not itself hold the release being exchanged.
    with closed(root):
        Update(root, root)._recover()
        from core.paths import data
        import shutil
        shutil.rmtree(data('logs/up.lock', root), ignore_errors=True)
        command = [sys.executable, '-c', GUARDIAN, str(os.getpid()), '0', '1',
                   '/bin/bash', str(root / 'vx'), *args]
        env = dict(os.environ, VX_START_ADMITTED='1')
        env.pop('VX_EXEC_PYTHON', None)
        return subprocess.run(command, env=env, pass_fds=(descriptor(root),)).returncode


if __name__ == '__main__':
    sys.modules['core.update_gate'] = sys.modules[__name__]
    sys.exit(start(Path(sys.argv[1]), sys.argv[2:]))
