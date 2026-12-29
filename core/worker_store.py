"""Her Workers' manager (xPerfect) keeps its jobs, accounts and sessions in SQLite files. A Mac that loses its power in the
middle of a write can leave one damaged, and then that manager never starts again. vx (xp_up) asks here once it did not:

    python -m core.worker_store STATE_DIR                  set a damaged database aside; the last sound copy takes its place
    python -m core.worker_store STATE_DIR --without-copy   the manager did not start on that copy either: aside with it too

Ends with 0 when something was set aside (another start is worth it), and with 3 when nothing here is damaged: the reason is
another one, and nothing was touched.

Only SQLite's own word counts as damage ("malformed", "not a database", a failed integrity check), never a file that is
locked, unreadable or on a full disk; and an owner without a password (UNFINISHED). Each file is looked at on a clone
with its journal, which takes no room: opening the file itself would write that journal into it. A damaged
one is renamed with its journal into brain/damaged/ (outside the
manager's folder, which every update backs up), never deleted. The copies are the ones each update makes while no job runs
(core/backup.save_update); one counts only if it is the file its list names and SQLite finds it sound. What came after that
copy is not in it; her reminders and her record of a job are kept by her, not there.
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

ENDINGS = (".db", ".sqlite3")
JOURNALS = ("-wal", "-shm")  # (its journal and that journal's index: they belong to the file, and move with it)
CORRUPT, NO_DATABASE = 11, 26  # SQLite's own codes (SQLITE_CORRUPT, SQLITE_NOTADB)
# The manager's first start writes its owner, then the owner's password. Ended between the two it refuses every later start.
UNFINISHED = """SELECT 1 FROM auth_principals WHERE subject = 'owner' AND disabled_at IS NULL
    AND (SELECT COUNT(*) FROM auth_principals) = 1 AND NOT EXISTS (SELECT 1 FROM auth_local_credentials)"""


def _clone(source: Path, target: Path) -> None:
    subprocess.run(["/bin/cp", "-cp", str(source), str(target)], check=True, capture_output=True, timeout=60)


def damage(path: Path, beside: Path | None = None) -> str:
    """What SQLite says is wrong with this database and its journal, "" when it is sound. Raises when it cannot be told.
    The clone is made in BESIDE (its own folder, else): a backup is never written into."""
    with tempfile.TemporaryDirectory(dir=beside or path.parent, prefix=".look-") as folder:
        copy = Path(folder) / path.name
        _clone(path, copy)
        if (journal := Path(f"{path}-wal")).is_file():  # (its index is made again from it)
            _clone(journal, Path(f"{copy}-wal"))
        try:
            with closing(sqlite3.connect(copy)) as db:
                said = str(db.execute("PRAGMA integrity_check(1)").fetchone()[0])
                if said == "ok" and db.execute("SELECT 1 FROM sqlite_master WHERE name = 'auth_local_credentials'").fetchone():
                    said = "its owner has no password" if db.execute(UNFINISHED).fetchone() else said
        except sqlite3.DatabaseError as error:
            if getattr(error, "sqlite_errorcode", 0) & 0xFF not in (CORRUPT, NO_DATABASE):
                raise
            said = str(error)
    return "" if said == "ok" else said


def _folder(state: Path) -> Path:
    return state.parent / "damaged"


def _mark(state: Path) -> Path:
    """Names what stands in STATE from a copy, until the manager has started on it (vx xp_up removes it then)."""
    return _folder(state) / f"{state.name}.from-copy"


def _sync(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def set_aside(state: Path, path: Path) -> Path:
    """PATH and its journal, renamed into a folder of their own. The file goes last: cut short, the next start does it again."""
    top = _folder(state)
    top.mkdir(mode=0o700, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=top, prefix=f"{state.name}-{dt.datetime.now():%Y-%m-%d_%H%M%S}-"))
    for name in (*(path.name + journal for journal in JOURNALS), path.name):
        if (path.parent / name).is_file():
            os.rename(path.parent / name, folder / name)
    _sync(folder)
    _sync(path.parent)
    return folder


def copies(state: Path, path: Path) -> Iterator[tuple[Path, Path]]:
    """The sound copies of this file in the updates' backups, newest first: (the backup's folder, the copy)."""
    from core import backup
    base, rel = backup.home(), path.relative_to(state.parents[1]).as_posix()
    for folder in sorted(base.glob("*_update"), reverse=True) if base.is_dir() else ():
        copy = folder / rel
        try:
            listed = json.loads((folder / "update-manifest.json").read_text())["files"][rel]
            with copy.open("rb") as file:
                same = hashlib.file_digest(file, "sha256").hexdigest() == listed
            if copy.is_symlink() or not same or damage(copy, path.parent):
                continue
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError):
            continue
        yield folder, copy


def _put(copy: Path, path: Path) -> None:
    """COPY in PATH's place, whole or not at all."""
    part = path.with_name(f".{path.name}.partial")
    _clone(copy, part)
    os.chmod(part, 0o600)
    with part.open("rb") as file:
        os.fsync(file.fileno())
    os.rename(part, path)
    _sync(path.parent)


def mend(state: Path) -> list[str]:
    """Each damaged database of STATE set aside, the last sound copy in its place. What was done, a line each."""
    _mark(state).unlink(missing_ok=True)  # (one an older release left: it never removes it)
    done = []
    for path in sorted((state / "data").glob("*")):
        if path.suffix not in ENDINGS or path.is_symlink() or not path.is_file():
            continue
        try:
            why = damage(path)
        except (OSError, sqlite3.Error, subprocess.SubprocessError) as error:
            print(f"{path.name} could not be looked at ({type(error).__name__}); left as it is", file=sys.stderr)
            continue
        if not why:
            continue
        found = next(copies(state, path), None)
        said = f"{path.name} was damaged and is set aside in {set_aside(state, path)}"
        if found:
            with _mark(state).open("a") as marked:
                marked.write(path.name + "\n")
            _put(found[1], path)
            said += f"; its last sound copy is back, of {found[0].name[:10]}"
        done.append(said)
    return done


def without_copy(state: Path) -> list[str]:
    """What mend just put there from a copy, set aside as well: the manager makes a new one."""
    try:
        names = _mark(state).read_text().split()
    except OSError:
        return []
    done = [f"{name}: the manager did not start on its copy either; it is set aside in {set_aside(state, state / 'data' / name)}"
            for name in dict.fromkeys(names) if (state / "data" / name).is_file()]
    _mark(state).unlink(missing_ok=True)
    return done


def main(args: list[str]) -> int:
    state = Path(args[0]).resolve()
    for left in (state / "data").glob(".look-*"):  # (a look cut short: clones of this file's own, nothing else is named so)
        shutil.rmtree(left, ignore_errors=True)
    done = without_copy(state) if "--without-copy" in args[1:] else mend(state)
    for line in done:
        print("  her Workers' records: " + line)
    return 0 if done else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
