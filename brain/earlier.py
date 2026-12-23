"""Earlier copies of the Life folder for every night routine: Sleep, Dreaming and Getting to know you.

Before a night's Worker starts, the night opens: its marker, a list of every file of the Life folder by its stat
(path, inode, size, modified and changed times; nothing is read or hashed), and an APFS clone of each file in
Viventium's own state (Getting to know you: only the folders it may look at, Self/ and its two places). A clone shares the file's blocks: it takes no room and reads nothing, and a later write to the
file leaves the clone with the earlier bytes. A file that cannot be cloned is never copied another way: the night is
refused with a typed reason, its Worker does not start, and nothing of it is left.

After the run, or at the next start while the night is still open (a Worker or a process that died), the night is
finished: each file whose stat is not as listed (changed, rewritten, cut short, removed) keeps its clone, every other
clone goes, new files are listed by name, and the marker closes. So no standing second copy of the Life folder is ever
kept: only the earlier bytes of what a night changed or removed, DAYS days, at most CAP bytes in all; over the cap the
oldest night's go first, never the night just finished.

A file only in the cloud (not downloaded) is listed as not copied and is never read or cloned. The folder's own .git
is never cloned. The copies live under HOME, outside the Life folder; no backup, update backup or export saves them
(core/backup.py), and what a line or a receipt says of them is file names only.

The way back: put_back(routine, night, name) puts one earlier version back in its place, keeping the version it
replaces first as a put-back of its own (routine "put-back"), so a put-back can itself be undone.

    python -m brain.earlier list                              (each night's kept versions, by name)
    python -m brain.earlier put-back <routine> <night> <name>  (one put back; it prints how to undo it)
"""
import ctypes
import errno
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

from core.state import STATE_ROOT, private_dir, private_file

log = logging.getLogger("earlier")

HOME = STATE_ROOT / "notes-earlier.noindex"  # (Spotlight skips a .noindex folder)
DAYS = 30  # days a night's earlier copies are kept
CAP = 512 * 1024 ** 2  # bytes of earlier copies kept in all, the night just finished always among them
RECENT = 48 * 3600  # seconds: the copies of any night finished this recently are never taken for the cap
SF_DATALESS = 0x40000000  # (st_flags of a file whose bytes are only in the cloud: sys/stat.h)
CLONE_NOFOLLOW = 0x0001
REASONS = {errno.EXDEV: "other_disk", errno.ENOTSUP: "no_clone", errno.ENOSPC: "no_room"}
SAID = {"other_disk": "the Life folder is on another disk than Viventium AI's own state",
        "no_clone": "this disk cannot clone files", "no_room": "this Mac has no room left",
        "not_cloned": "a file of it could not be cloned", "not_listed": "a folder of it could not be listed",
        "not_written": "Viventium AI's own state could not be written",
        "not_finished": "its earlier copies could not be sorted yet; the next start does it"}
_LIBC = None


def _clone(src, dst) -> None:
    """dst an APFS clone of src (clonefile(2)), never through a link; OSError where none can be made."""
    global _LIBC
    if _LIBC is None:
        try:
            _LIBC = ctypes.CDLL(None, use_errno=True)
            _LIBC.clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
        except (OSError, AttributeError):
            _LIBC = False
    if not _LIBC:
        raise OSError(errno.ENOTSUP, "files cannot be cloned here", str(src))
    if _LIBC.clonefile(os.fsencode(src), os.fsencode(dst), CLONE_NOFOLLOW) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(src))


def _cloud(path, st) -> bool:
    """Whether a file's bytes are only in the cloud (reading or cloning it would download it)."""
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


def said(reason: str) -> str:
    """A typed reason in plain words, for a line."""
    return SAID.get(reason, reason)


def _night(routine: str, key: str) -> Path:
    return HOME / routine / key


def kept(routine: str, key: str) -> Path:
    """Where a finished night's earlier copies are, each at its own path in the Life folder."""
    return _night(routine, key) / "kept"


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    spare = path.with_name(path.name + ".tmp")
    with private_file(spare, "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(spare, path)


def _mark(st: os.stat_result) -> list[int]:
    return [st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _walk(root: Path, places=()):
    """(path relative to root, path, stat) of each file, links and every .git folder aside; OSError (not_listed) for a
    folder that cannot be listed: a list that is not whole is never taken for one. places: only these folders of root
    (a routine that may look nowhere else); one that is not there, or is a link, has nothing."""
    folders = [Path(root)] if not places else [Path(root) / p.strip("/") for p in places
                                                if (Path(root) / p.strip("/")).is_dir()
                                                and not (Path(root) / p.strip("/")).is_symlink()]
    while folders:
        here = folders.pop()
        with os.scandir(here) as entries:
            found = sorted(entries, key=lambda e: e.name)
        for entry in found:
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                if entry.name != ".git":
                    folders.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                path = Path(entry.path)
                yield path.relative_to(root).as_posix(), path, entry.stat(follow_symlinks=False)


def _drop(folder: Path) -> None:
    """A folder of clones taken away whole: a locked file's lock is lifted on its clone alone."""
    def unlock(func, path, _error) -> None:
        try:
            for at in (os.path.dirname(path), path):
                if os.lstat(at).st_flags:
                    os.chflags(at, 0, follow_symlinks=False)
            func(path)
        except OSError:
            pass
    if folder.is_dir() and not folder.is_symlink():
        shutil.rmtree(folder, onexc=unlock)


def begin(routine: str, key: str, root: Path | None = None, places=()) -> dict:
    """A night opened before its Worker starts: {"files": n, "not_copied": [names]} or {"failed": reason} (REASONS,
    "not_cloned", "not_listed", "not_written"), when nothing of it is left and no Worker may start. A night already
    open keeps its first list and clone (one stopped and started again never takes the Worker's edits for earlier); a
    night begun again after it finished (a catch-up) keeps what it kept then."""
    if root is None:
        from core import life
        root = life.life()
    if root is None:
        return {"files": 0, "not_copied": []}
    at = _night(routine, key)
    held = _read(at / "open.json")
    if held.get("state") == "open":
        return {"files": len(held.get("files") or {}), "not_copied": held.get("not_copied") or []}

    def undo() -> None:  # (nothing of this try is left; what an earlier run of this night kept stays)
        _drop(at / "clone")
        (at / "open.json").unlink(missing_ok=True)
        if at.is_dir() and not any(at.iterdir()):
            at.rmdir()
    undo()
    try:
        private_dir(at)
        _write(at / "open.json", {"state": "cloning", "routine": routine, "key": key, "at": time.time()})
    except OSError as e:
        undo()
        log.warning("%s: no earlier copy (%s)", routine, type(e).__name__)
        return {"failed": "no_room" if e.errno == errno.ENOSPC else "not_written"}
    files, cloud, made, where = {}, [], set(), "not_listed"
    try:
        for rel, path, st in _walk(Path(root), places):
            if _cloud(path, st):
                cloud.append(rel)
                continue
            where = "not_cloned"
            copy = at / "clone" / rel
            if copy.parent not in made:
                private_dir(copy.parent)
                made.add(copy.parent)
            _clone(path, copy)
            files[rel] = _mark(st)
            where = "not_listed"
        _write(at / "open.json", {"state": "open", "routine": routine, "key": key, "root": str(root),
                                  "places": list(places), "at": time.time(), "files": files, "not_copied": cloud})
    except OSError as e:
        undo()
        reason = REASONS.get(e.errno, where)
        log.warning("%s: no earlier copy of the Life folder: %s", routine, reason)
        return {"failed": reason}
    return {"files": len(files), "not_copied": cloud}


def end(routine: str, key: str) -> dict:
    """A night finished: {"kept", "removed", "new", "not_copied"}, file names only. Each step is done once and again
    safely after a crash: what changed is written first, its clones moved to kept/, the rest taken away, the marker
    closed last. A night already finished answers what it kept."""
    at = _night(routine, key)
    held = _read(at / "open.json")
    if not held:
        return {k: v for k, v in _read(at / "done.json").items() if k in ("kept", "removed", "new", "not_copied")}
    if held.get("state") != "open":  # (died while cloning: its Worker never started; what the night kept before stays)
        _drop(at / "clone")
        (at / "open.json").unlink(missing_ok=True)
        if at.is_dir() and not any(at.iterdir()):
            at.rmdir()
        return {}
    try:
        return _end(routine, key, at, held)
    except OSError as e:  # (a full disk, a copy that cannot move: said by its type, the night stays open for the next start)
        reason = REASONS.get(e.errno, "not_finished")
        log.warning("%s: its earlier copies could not be sorted yet: %s", routine, reason)
        return {"failed": reason}


def _end(routine: str, key: str, at: Path, held: dict) -> dict:
    if "kept" not in held:
        now = {}
        try:
            now = {rel: _mark(st) for rel, _, st in _walk(Path(held["root"]), held.get("places") or ())}
        except OSError:
            now = None  # (the Life folder could not be listed whole: every clone is kept)
        files = held.get("files") or {}
        if now is None:
            changed, new = sorted(files), []
        else:
            changed = sorted(rel for rel, mark in files.items() if now.get(rel) != mark)
            new = sorted(rel for rel in now if rel not in files and rel not in (held.get("not_copied") or []))
        held.update(kept=changed, removed=sorted(rel for rel in changed if now is not None and rel not in now), new=new)
        _write(at / "open.json", held)
    for rel in held["kept"]:
        copy, to = at / "clone" / rel, kept(routine, key) / rel
        if copy.is_file() and not copy.is_symlink() and not to.exists():
            private_dir(to.parent)
            if os.lstat(copy).st_flags:  # (a file locked in the Life folder is locked in its clone: lifted there alone)
                os.chflags(copy, 0, follow_symlinks=False)
            os.replace(copy, to)
    _drop(at / "clone")
    before = _read(at / "done.json")  # (this night's earlier run, a catch-up's: its copies stay, the first bytes)
    out = {k: sorted(set(before.get(k) or []) | set(held.get(k) or [])) for k in ("kept", "removed", "new", "not_copied")}
    _write(at / "done.json", {"routine": routine, "key": key, "at": held.get("at") or time.time(), "done_at": time.time(),
                              "root": held.get("root") or before.get("root", ""), **out})
    (at / "open.json").unlink(missing_ok=True)
    prune(keep=key)
    return out


def finish_open(routine: str, keep: str = "", limit: float = 0.0) -> list[str]:
    """At a start: every night of this routine still open, but `keep` (one whose Worker may still be writing),
    finished; `keep` too once it was opened more than `limit` seconds ago (a run that never reports its end: finished
    as a dead one). The nights finished."""
    done = []
    if keep and limit and time.time() - float(_read(_night(routine, keep) / "open.json").get("at") or time.time()) > limit:
        keep = ""
    for at in sorted((HOME / routine).glob("*")) if (HOME / routine).is_dir() else []:
        if at.name != keep and at.is_dir() and not at.is_symlink() and (at / "open.json").exists():
            if end(routine, at.name).get("failed") and \
                    time.time() - float(_read(at / "open.json").get("at") or 0) > DAYS * 86400:
                _drop(at / "clone")  # (a finish that failed on every start for DAYS: dropped, never left standing)
                (at / "open.json").unlink(missing_ok=True)
            done.append(at.name)
    prune(keep=keep, by_cap=False)  # (past DAYS even when no night has finished since)
    return done


def _size(folder: Path) -> int:
    total = 0
    for top, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(top, name)).st_size
            except OSError:
                pass
    return total


def prune(keep: str = "", by_cap: bool = True) -> None:
    """Finished nights' copies kept DAYS, and at most CAP bytes in all: the oldest go first, never those of the night
    `keep`, and never those of any night finished within RECENT (by time, whatever the routine or key)."""
    nights = []
    for at in HOME.glob("*/*") if HOME.is_dir() else []:
        record = _read(at / "done.json")
        if record and not (at / "open.json").exists():
            nights.append((float(record.get("at") or 0), at))
    nights.sort()
    sizes = {at: _size(at / "kept") for _, at in nights}
    total = sum(sizes.values())
    for when, at in nights:
        record = _read(at / "done.json")
        if (keep and at.name == keep) or time.time() - float(record.get("done_at") or when) < RECENT:
            continue
        if time.time() - when > DAYS * 86400 or (by_cap and total > CAP):
            total -= sizes[at]
            _drop(at)


def put_back(routine: str, key: str, name: str) -> dict:
    """The earlier version of one note a night kept, put back in its place in the Life folder: {"put_back": name,
    "undo": [routine, night, name]} (the version it replaced, kept first, so it can be put back the same way), or
    {"failed": why}. Never outside the Life folder, never through a link, never a note with no earlier version."""
    from brain.night import life_path
    from core import life
    record = _read(_night(routine, key) / "done.json")
    root, now = Path(record.get("root") or ""), life.life()
    try:
        same = bool(record.get("root")) and now is not None and os.path.samefile(root, now)
    except OSError:
        same = False
    if not same:  # (never the old place: the notes folder of that night is not today's)
        return {"failed": "notes_folder_moved"}
    rel = life_path(root, name) if record.get("root") and not os.path.isabs(name) else None
    source = kept(routine, key) / rel if rel else None
    if not rel or source.is_symlink() or not source.is_file():
        return {"failed": "no earlier version of that note is kept for that night"}
    target = root / rel
    stamp = time.strftime("%Y-%m-%dT%H%M%S") + f".{time.time_ns() % 10 ** 9:09d}"
    if target.is_symlink():
        return {"failed": "that note is a link; nothing was changed"}
    if target.exists():  # (the version it replaces, kept first: the way back of this way back)
        at = _night("put-back", stamp)
        private_dir((at / "kept" / rel).parent)
        _clone(target, at / "kept" / rel)
        _write(at / "done.json", {"routine": "put-back", "key": stamp, "at": time.time(), "done_at": time.time(),
                                  "root": str(root), "kept": [rel], "removed": [], "new": [], "not_copied": []})
    target.parent.mkdir(parents=True, exist_ok=True)
    spare = target.with_name(f".{target.name}.put-back")
    try:
        try:
            _clone(source, spare)
        except OSError:
            shutil.copyfile(source, spare)
        os.replace(spare, target)
    finally:
        spare.unlink(missing_ok=True)
    return {"put_back": rel, **({"undo": ["put-back", stamp, rel]} if (_night("put-back", stamp)).exists() else {})}


if __name__ == "__main__":
    if sys.argv[1:2] == ["list"]:
        for record in sorted((_read(p) for p in HOME.glob("*/*/done.json")), key=lambda r: r.get("done_at") or 0):
            for rel in record.get("kept") or []:
                print(record.get("routine"), record.get("key"), rel)
    elif sys.argv[1:2] == ["put-back"] and len(sys.argv) == 5:
        print(json.dumps(put_back(*sys.argv[2:5])))
    else:
        print(__doc__.split("\n\n")[-1])
