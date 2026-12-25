"""./vx backup and ./vx restore: what makes this Viventium yours, copied out of the project and checked.

    python -m core.backup save               a new backup; prints where it is
    python -m core.backup list               the backups there are, newest first
    python -m core.backup restore [NAME] [--yes]   put one back (the newest, or by name); says first what changes

What is kept: the state folder (the conversation, what you are owed, reminders, Feelings, what the settings page
keeps, who Telegram answers) and your private profile lines (profiles/*.local.env), with the profile it last ran
and the connected bot's name.
What never is: your Life folder (it is yours and is read in place: back it up as you do your documents), the
Keychain (a key never leaves it), models, logs, and what is rebuilt from Life (state/memory: the index).

A backup is a dated folder under ~/Library/Application Support/Viventium Light/backups/ with a manifest of
every file's SHA-256. It is kept only if every copied file reads back identical to what was read; the last
KEEP are kept, with a separate KEEP for before-restore copies. Restore checks paths and hashes first,
saves what is there now, and leaves a durable marker until every file is back. The next start finishes
an interrupted restore, or rolls back to that safety copy. vx refuses to restore while Viventium is running.
"""
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from core.paths import data, home as data_home

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home() / "Library" / "Application Support" / "Viventium Light" / "backups"
KEEP = 7
MANIFEST = "manifest.json"
# Inside state/: rebuilt from Life or only about this moment, so never kept. Files the user sent (inbox) stay only on this
# Mac, for 30 days (core/attachments.py); a backup keeps their references in the conversation, never the files.
SKIP_FOLDERS = ("memory", "installs", "inbox", "notes-earlier.noindex")
# (notes-earlier.noindex: the earlier copies of Life files a night changed, brain/earlier.py: the person's private notes, never
# in a backup or an export; they stay on this Mac, 30 days.)
# ...and what must not come back from a backup: Sleep's and Dreaming's own copies of their Life (state/core/night-copies:
# made again each night), and the phone's keys (state/core/phone: a restore makes the phone pair again).
SKIP_PATHS = ("core/night-copies/", "core/phone/root.key", "core/phone/doors.key", "core/call-live.d/")  # (and who holds a call)
SKIP_NAMES = ("call-live",)
# ...and, never saved, a pass's own temporary copies: Getting to know you's copy of Self (state/core/night/<routine>/self-*;
# once a save copied a leftover one, 47 GB) and the copy of Life's text files Sleep, Dreaming and each pass make
# (brain/night.COPIES, state/night-copies: never under core/, so the entry above never matched it). A backup made before
# that keeps their names: it still restores.
# An earlier build's own earlier copies of a pass (core/night/<routine>/earlier) are the person's notes too: never saved.
PASS_COPY = re.compile(r"(night-copies|core/night/[^/]+/(?:self-[^/]*|earlier))(/|$)")
SKIP_ENDINGS = (".lock", ".tmp")
ALSO = ("logs/profile", "logs/telegram-bot.json")  # which profile it last ran; the connected bot's name
UNDO = "before-restore"  # the name a restore gives to what it saved first
RESTORING = "restore-in-progress.json"  # in logs/, outside the files a backup can replace


def home() -> Path:
    return Path(os.environ.get("VX_BACKUPS") or (data_home() / "backups" if os.environ.get("VX_HOME") else HOME))


def _base(root: Path, top: str) -> Path:
    if os.environ.get("VX_HOME") or root.resolve() == ROOT.resolve():
        if top == "logs" and os.environ.get("VX_LOGS") and root.resolve() == ROOT.resolve():
            return Path(os.environ["VX_LOGS"]).absolute()  # (this instance's own logs, as in release 51)
        return data(top, root).absolute()
    return (root / top).absolute()


def _path(base: Path, rel: str) -> Path:
    """No links in the root or the path below it, including dangling links and hard-linked files."""
    at = base
    for part in (None, *rel.split("/")):
        at = at / part if part else at
        try:
            info = at.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1):
            raise OSError(f"Restore refuses a link: {at}")
    return at


def _allowed(rel: str) -> bool:
    if not isinstance(rel, str) or "\\" in rel or "\0" in rel:
        return False
    parts = rel.split("/")
    if len(parts) < 2 or any(p in ("", ".", "..") for p in parts):
        return False
    top, *inside = parts
    if top == "state":
        where = "/".join(inside)
        return (inside[0] not in SKIP_FOLDERS and inside[-1] not in SKIP_NAMES
                and not inside[-1].endswith(SKIP_ENDINGS)
                and not any(where == skip or where.startswith(skip) for skip in SKIP_PATHS))
    return rel in ALSO or (top == "profiles" and len(inside) == 1 and inside[0].endswith(".local.env"))


def place(root: Path, rel: str) -> Path:
    """Where a kept file lives. Its name in a backup is always state/..., logs/... or profiles/...; state and logs are
    where this instance keeps them (VX_STATE, VX_LOGS: core/state.py), so a backup of an instance with its own state is
    of that state, never the checkout's (with VX_STATE set, a save kept the default state and said it worked)."""
    if not _allowed(rel) and rel != "state/":
        raise OSError(f"This backup names a file outside Viventium AI's backup scope: {rel}")
    top, _, rest = rel.partition("/")
    return _path(_base(root, top), rest)


def _skipped(where: str) -> bool:
    """A folder of state/ a backup never goes into (its own path inside state/, with a closing /)."""
    return (where.split("/")[0] in SKIP_FOLDERS or bool(PASS_COPY.match(where))
            or any(where.startswith(skip) for skip in SKIP_PATHS if skip.endswith("/")))


def files(root: Path) -> list[str]:
    """Every file that is kept, as its name in a backup (state/..., profiles/..., logs/...). Links are never followed,
    and a folder never kept is never even listed (a pass's copy of Self can hold tens of thousands of files)."""
    found = []
    state = place(root, "state/")
    for top, folders, names in os.walk(state, followlinks=False) if state.is_dir() else ():
        here = Path(top)
        folders[:] = [f for f in folders if not (here / f).is_symlink()
                      and not _skipped((here / f).relative_to(state).as_posix() + "/")]
        for name in names:
            path = here / name
            inside = path.relative_to(state).parts
            where = "/".join(inside)
            if (path.is_symlink() or not path.is_file() or inside[0] in SKIP_FOLDERS or path.name in SKIP_NAMES
                    or path.name.endswith(SKIP_ENDINGS) or PASS_COPY.match(where)
                    or any(where == skip or where.startswith(skip) for skip in SKIP_PATHS)):
                continue
            found.append(inside)
    found = ["state/" + "/".join(inside) for inside in sorted(found)]  # (in the order of their parts, as before)
    profiles = _path(_base(root, "profiles"), "")
    found += ["profiles/" + p.name for p in sorted(profiles.glob("*.local.env")) if p.is_file() and not p.is_symlink()]
    found += [name for name in ALSO if place(root, name).is_file() and not place(root, name).is_symlink()]
    return found


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sync(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _marker(root: Path) -> Path:
    """Keep legacy markers readable, but never adopt or overwrite another instance's marker."""
    base = _base(root, "logs")
    for found in sorted(base.glob("restore-in-progress*.json")):
        marker = _path(base, found.name)
        try:
            if _belongs(json.loads(marker.read_text())["roots"], root, state_only=True):
                return marker
        except (OSError, ValueError, KeyError, TypeError):
            return marker  # uncertain ownership: keep normal writers stopped
        else:
            from core.state import closed_file
            notice = _path(base, f"restore-foreign-{_identity(root)}-{digest(str(marker.resolve()).encode())[:16]}.noted")
            try:
                with closed_file(notice, "x"):
                    pass
            except FileExistsError:
                pass
            else:
                with closed_file(_path(base, "app.log"), "a") as log:
                    log.write("Ignored a restore marker for different state folders; left it untouched.\n")
    available = _path(base, RESTORING)
    n = 0
    while available.exists():
        n += 1
        available = _path(base, f"restore-in-progress-{_identity(root)}-{n}.json")
    return available


def pending(root: Path = ROOT) -> bool:
    return _marker(root).exists()


def _identity(root: Path) -> str:
    return digest(json.dumps(_roots(root), sort_keys=True).encode())[:16]


def problem(root: Path = ROOT) -> str:
    marker = _marker(root)
    if marker.exists():
        try:
            failure = json.loads(marker.read_text()).get("failure")
            if isinstance(failure, str) and failure:
                return failure
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    file = _path(_base(root, "logs"), "blocked")
    prefix = f"restore {_identity(root)} "
    text = file.read_text().strip() if file.exists() else ""
    return text[len(prefix):] if text.startswith(prefix) else ""


def _blocked(root: Path, error: Exception) -> None:
    from core.state import closed_file
    reason = str(error).replace("\n", " ").strip().rstrip(".")
    said = f"{reason}. Restore is incomplete; backup copies were kept. Choose another backup in Settings."
    marker = _marker(root)
    try:
        record = json.loads(marker.read_text())
        record["failure"] = said
    except (OSError, ValueError, TypeError):
        pass
    else:
        _record(root, record)  # failure belongs to this instance even if another shares logs/blocked
    with closed_file(_path(_base(root, "logs"), "blocked"), "w") as out:
        out.write(f"restore {_identity(root)} {said}\n")


def recovery_view(root: Path = ROOT) -> dict:
    """Read-only repair view. No profile, model, sign-in or normal state writer is needed."""
    waiting = pending(root)
    copies = []
    if waiting:
        for p in backups():
            if not damaged(p) and not _incomplete(p):
                copies.append({"name": p.name, "made": _when(p)})
    return {"pending": waiting,
            "reason": (problem(root) or "Restore is incomplete. Choose a backup to finish it.") if waiting else "",
            "backups": copies}


def _undo(folder: Path) -> bool:
    return folder.name.endswith(UNDO) or UNDO + "_" in folder.name




def save(root: Path = ROOT, tag: str = "", *, protect: tuple[Path, ...] = ()) -> Path:
    """A new backup. Each file is read once, written, and read back: the copy must be what was read."""
    from core.state import closed_file
    marker = _marker(root)
    if marker.exists():
        # Keeping the current mixed state is a way out, not permission to start normal writers.
        try:
            record = json.loads(marker.read_text())
            protect = (*protect, Path(record["source"]), Path(record["before"]))
        except (ValueError, KeyError, TypeError):
            pass
        tag = tag or UNDO + "_incomplete"
    base = _path(home().absolute(), "")
    base.mkdir(parents=True, exist_ok=True)
    os.chmod(base, 0o700)
    name = stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S") + (f"_{tag}" if tag else "")
    for n in range(2, 100):  # (two in one second: the later one says so)
        if not (base / name).exists():
            break
        name = f"{stamp}_{n}"
    work = base / (name + ".partial")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(mode=0o700)
    listed = {}
    for rel in files(root):
        data = place(root, rel).read_bytes()
        copy = work / rel
        with closed_file(copy, "wb") as out:  # (0600, its folders 0700: core/state.py)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if digest(copy.read_bytes()) != digest(data):
            shutil.rmtree(work, ignore_errors=True)
            raise OSError(f"The copy of {rel} did not read back the same. Nothing was kept; try again.")
        listed[rel] = {"sha256": digest(data), "bytes": len(data)}
    with closed_file(work / MANIFEST, "w") as out:
        out.write(json.dumps({"made": dt.datetime.now().isoformat(timespec="seconds"), "files": listed,
                              "incomplete": marker.exists()}, indent=1))
        out.flush()
        os.fsync(out.fileno())
    final = base / name
    work.rename(final)  # (whole, or not there)
    _sync(base)
    retain((*protect, final))
    return final


def retain(protect=()):
    """Update snapshots share the ordinary backup budget; never prune a live transaction's copies."""
    from core.updates import mutate
    base = home()
    if not base.exists():
        return
    protected = {p.resolve() for p in protect}
    # Journals are next to their installation, named by snapshot provenance.
    snapshots = [p for p in base.iterdir() if p.is_dir() and (p / 'update-manifest.json').is_file()]
    for snapshot in snapshots:
        record = json.loads((snapshot / 'update-manifest.json').read_text())
        root = record.get('root')
        if root:
            journal = Path(root).with_name(Path(root).name + '-update.json')
            if journal.exists():
                pending = json.loads(journal.read_text())
                protected.update(Path(pending[k]).resolve() for k in ('snapshot', 'backup') if pending.get(k))
    for snapshot in snapshots:
        if snapshot.resolve() not in protected:
            _drop_log_ins(snapshot)
    for safety in (False, True):
        pool = sorted([p for p in [*backups(), *snapshots] if _undo(p) == safety], reverse=True)
        eligible = [p for p in reversed(pool) if p.resolve() not in protected]
        for old in eligible[:max(0, len(pool) - KEEP)]:
            mutate('remove', old)
    for left in base.glob('*.partial'):
        if left.resolve() not in protected:
            mutate('remove', left)


def _drop_log_ins(snapshot: Path) -> None:
    """An update's safety copy that an earlier release made loses the log-in files in it: the files first, their names in
    its list last, so that one cut short is finished the next time (a way back passes over those names)."""
    from core.updates import atomic
    record = json.loads((snapshot / 'update-manifest.json').read_text())
    held = {rel for rel in record['files'] if Path(rel).name in LOG_INS}
    if held:
        for rel in held:
            (snapshot / rel).unlink(missing_ok=True)
        atomic(snapshot / 'update-manifest.json', {**record, 'files': {
            rel: value for rel, value in record['files'].items() if rel not in held}})


def backups() -> list[Path]:
    """Whole backups, newest first."""
    base = _path(home().absolute(), "")
    return sorted((p for p in base.iterdir() if not p.is_symlink() and not p.name.endswith(".partial")
                   and p.is_dir() and (p / MANIFEST).is_file()), reverse=True) if base.is_dir() else []


def manifest(folder: Path) -> dict:
    listed = json.loads(_path(folder, MANIFEST).read_text())["files"]
    if not isinstance(listed, dict):
        raise OSError("This backup's manifest is not a file list.")
    for rel, was in listed.items():
        if (not _allowed(rel) or not isinstance(was, dict) or not isinstance(was.get("sha256"), str)
                or len(was["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in was["sha256"])
                or type(was.get("bytes")) is not int or was["bytes"] < 0):
            raise OSError(f"This backup has an unsafe or invalid entry: {rel}")
    return listed


def _incomplete(folder: Path) -> bool:
    return json.loads(_path(folder, MANIFEST).read_text()).get("incomplete") is True


def damaged(folder: Path) -> list[str]:
    """The files of a backup that are missing or no longer what its manifest says ([] when it is whole)."""
    try:
        listed = manifest(folder)
    except (OSError, ValueError, KeyError, TypeError):
        return [MANIFEST]
    bad = []
    for rel, was in listed.items():
        try:
            copy = _path(folder, rel)
            if not copy.is_file() or copy.stat().st_size != was["bytes"] or digest(copy.read_bytes()) != was["sha256"]:
                bad.append(rel)
        except OSError:
            bad.append(rel)
    return bad


def plan(root: Path, folder: Path) -> dict:
    """What a restore would do to the project: files replaced, files brought back, files taken away (they are
    in the kind of place a backup keeps, and this backup does not have them), and files already the same."""
    listed, now = manifest(folder), files(root)
    for rel in listed:
        target = place(root, rel)  # check every destination before reading one or making a safety copy
        if target.exists() and not target.is_file():
            raise OSError(f"Restore needs a regular file here, but found something else: {rel}")
    same = [rel for rel in listed if place(root, rel).is_file() and digest(place(root, rel).read_bytes()) == listed[rel]["sha256"]]
    todo = {"replace": [rel for rel in listed if place(root, rel).is_file() and rel not in same],
            "bring_back": [rel for rel in listed if not place(root, rel).is_file()],
            "take_away": [rel for rel in now if rel not in listed], "same": same}
    for rel in todo["replace"] + todo["bring_back"]:
        target = place(root, rel)
        _path(target.parent, target.name + ".restoring.tmp")
    return todo


def _apply(root: Path, folder: Path) -> None:
    """Idempotent: a second pass finishes replacements and deletions left by an interrupted pass."""
    from core.state import closed_file
    listed, todo = manifest(folder), plan(root, folder)
    for rel in todo["replace"] + todo["bring_back"]:
        target = place(root, rel)
        tmp = target.with_name(target.name + ".restoring.tmp")
        _path(target.parent, tmp.name)
        data = _path(folder, rel).read_bytes()
        if digest(data) != listed[rel]["sha256"]:
            raise OSError(f"{rel} changed in the backup. Restore remains pending.")
        with closed_file(tmp, "wb") as out:  # (what comes back is accessible only to the user, like the folders made for it)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        tmp.replace(target)
        _sync(target.parent)
        if digest(target.read_bytes()) != listed[rel]["sha256"]:
            raise OSError(f"{rel} did not come back whole. Restore remains pending.")
    for rel in todo["take_away"]:
        target = place(root, rel)
        target.unlink(missing_ok=True)
        _sync(target.parent)
    # What comes back was chosen: a model its files do not name is the one Settings showed (settings/service.undecided).
    _path(_base(root, "logs"), ".models-first").unlink(missing_ok=True)
    unseen(root)


def unseen(root: Path) -> None:
    """Her window's picture of the conversation goes with the conversation it shows (tools/menubar/main.swift LastSeen)."""
    for name in ("last-seen", "last-seen.part"):
        (_base(root, "window") / name).unlink(missing_ok=True)


def _roots(root: Path) -> dict:
    return {top: str(_base(root, top).resolve()) for top in ("state", "profiles", "logs")}


def _belongs(roots: dict, root: Path, *, state_only: bool = False) -> bool:
    if not isinstance(roots, dict) or any(not isinstance(roots.get(top), str) or not Path(roots[top]).is_absolute()
                                          for top in ("state", "profiles", "logs")):
        raise ValueError("The restore marker does not name its state folders")
    recorded = {top: str(Path(roots[top]).resolve()) for top in ("state", "profiles", "logs")}
    current = _roots(root)
    # Shared state must stay gated, but recovery may only apply the original owner's profiles.
    return recorded["state"] == current["state"] if state_only else recorded == current


def _record(root: Path, record: dict) -> None:
    from core.state import closed_file
    marker = _marker(root)
    temp = _path(marker.parent, marker.name + ".tmp")
    with closed_file(temp, "w") as out:
        json.dump(record, out)
        out.flush()
        os.fsync(out.fileno())
    temp.replace(marker)
    _sync(marker.parent)


def _complete(root: Path) -> None:
    marker = _marker(root)
    marker.unlink()
    _sync(marker.parent)
    if problem(root):
        _path(_base(root, "logs"), "blocked").unlink()
        _sync(marker.parent)


def recover(root: Path = ROOT) -> str:
    """Before startup: finish the selected copy, or durably choose the safety copy if the source was lost."""
    marker = _marker(root)
    if not marker.exists():
        return ""
    try:
        record = json.loads(marker.read_text())
        if not _belongs(record["roots"], root):
            raise OSError("The interrupted restore belongs to different state folders")
        folder = Path(record["source"])
        if damaged(folder) or _incomplete(folder):
            folder = Path(record["before"])
            if damaged(folder) or _incomplete(folder):
                raise OSError("Both restore copies are damaged or incomplete")
            record["source"] = str(folder)
            _record(root, record)  # a second interruption must continue the same rollback
        _apply(root, folder)
        _complete(root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        _blocked(root, error)
        raise
    return f"Recovered interrupted restore from {folder.name}."


def restore(root: Path, folder: Path) -> Path:
    """Validate first, keep the selected backup and safety copy, then mark the restore until it is whole."""
    if bad := damaged(folder):
        raise OSError("This backup is damaged and was not used: " + ", ".join(bad[:5]))
    if _incomplete(folder):
        raise OSError("This copy keeps incomplete files. Choose a complete backup to restart Viventium AI")
    plan(root, folder)
    before = save(root, tag=UNDO, protect=(folder,))
    _record(root, {"source": str(folder.absolute()), "before": str(before.absolute()), "roots": _roots(root)})
    try:
        _apply(root, folder)
        _complete(root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        _blocked(root, error)
        raise
    return before


def _when(folder: Path) -> str:
    try:
        made = json.loads(_path(folder, MANIFEST).read_text())["made"]
        return made.replace("T", " ") if isinstance(made, str) else folder.name
    except (OSError, ValueError, KeyError, TypeError):
        return folder.name



# Inside an update's scopes, never kept and never touched by its restore: what is made again, and the credential folder
# ./vx gives the place of the Workers on this Mac (brain/state-local/claude-store: Claude Code's own, never the user's).
# The log-in files of Codex, Grok and Claude Code, as each program names its own, and of her Workers' service, where an earlier
# release may have left one: never copied, and never put back (the program renews its own, and an earlier one is used up:
# it would sign the person out).
LOG_INS = {"auth.json", ".credentials.json", ".codex-auth"}
UPDATE_SKIP = {"downloads", "venvs", "__pycache__", "claude-store", "notes-earlier.noindex", *LOG_INS}  # (and brain/earlier.py's)


def _update_scopes(data_root: Path) -> list[Path]:
    return [data_root / "state", *sorted((data_root / "brain").glob("state-*")),
            *sorted((data_root / "profiles").glob("*.local.env")), data_root / "logs/profile"]


def _update_sources(data_root: Path):
    """Each file an update's backup keeps (DATA_ROOT is her data's home): its path, its name in the backup, and whether it is
    a SQLite database (copied whole through SQLite; every other file is an APFS clone)."""
    for scope in _update_scopes(data_root):
        for source in scope.rglob("*") if scope.is_dir() else ([scope] if scope.is_file() else []):
            relative = source.relative_to(scope)
            if any(part in UPDATE_SKIP or part.startswith("downloads.before-update") for part in relative.parts):
                continue
            if source.is_symlink() or not source.is_file() or source.name.endswith((".lock", "-wal", "-shm")):
                continue
            with source.open("rb") as f:
                database = f.read(16) == b"SQLite format 3\0"
            yield source, source.relative_to(data_root).as_posix(), database


def update_bytes(root: Path) -> int:
    """The space an update's backup of this install takes: each database written whole (a clone takes none)."""
    return sum(source.stat().st_size for source, _, database in _update_sources(data_home(root)) if database)


def save_bytes(root: Path) -> int:
    """The space a backup (save) of the data in ROOT takes: every file it keeps, written whole."""
    return sum(place(root, rel).stat().st_size for rel in files(root))


def save_update(root: Path) -> Path:
    """Required pre-switch safety backup, including SQLite WAL and private profiles.

    This is the sole update backup. Plain rollback never restores it.
    Models/environments are immutable caches; logs stay with carried data.
    """
    from core.updates import mutate, atomic
    target = home() / (dt.datetime.now().strftime("%Y-%m-%d_%H%M%S_%f") + "_update")
    work = target.with_name(target.name + ".partial")
    mutate('mkdir', work)
    install = root
    root = data_home(root)
    listed = {}
    for source, rel, database in _update_sources(root):
        copy = work / rel
        mutate('mkdir', copy.parent)
        if database:
            mutate('sqlite', copy, source)
        else:
            mutate('copy', copy, source)
            if digest(copy.read_bytes()) != digest(source.read_bytes()):
                raise OSError(f"Data changed during update backup: {rel}")
        mutate('chmod', copy, value=0o600)
        with copy.open('rb') as f: os.fsync(f.fileno())
        listed[rel] = digest(copy.read_bytes())
    atomic(work / 'update-manifest.json', {"root": str(install.absolute()), "files": listed,
           "scopes": [p.relative_to(root).as_posix() for p in _update_scopes(root)]})
    mutate('rename', work, target)
    retain((target,))
    return target


def restore_update(root: Path, folder: Path) -> None:
    """Restore only the fixed mutable scopes; keep caches, environments and logs in place."""
    from core.updates import mutate
    root = data_home(root)
    record = json.loads((folder / "update-manifest.json").read_text())
    scopes = record["scopes"]
    if any(s != 'state' and s != 'logs/profile' and not (
            len(Path(s).parts) == 2 and (s.startswith('brain/state-') or
            (s.startswith('profiles/') and s.endswith('.local.env')))) for s in scopes):
        raise OSError('Unsafe update backup scope')
    for rel, expected in record['files'].items():
        parts = Path(rel).parts
        if Path(rel).is_absolute() or '..' in parts or not any(rel == s or rel.startswith(s + '/') for s in scopes):
            raise OSError('Unsafe update backup path')
        if Path(rel).name not in LOG_INS and digest((folder / rel).read_bytes()) != expected:
            raise OSError(f'Update backup is damaged: {rel}')
    for path in (root / 'profiles').glob('*.local.env'):
        if path.is_file() and not path.is_symlink() and path.relative_to(root).as_posix() not in record['files']:
            mutate('unlink', path)
    if 'logs/profile' not in record['files']:
        mutate('unlink', root / 'logs/profile')
    for scope in scopes:
        base = root / scope
        for path in base.rglob('*') if base.is_dir() else []:
            rel = path.relative_to(root).as_posix()
            if any(p in UPDATE_SKIP or p.startswith('downloads.before-update') for p in path.relative_to(base).parts):
                continue
            if path.is_file() and not path.is_symlink() and rel not in record['files']:
                mutate('unlink', path)
    for name in ('last-seen', 'last-seen.part'):  # (her window's picture of the conversation goes with it: unseen)
        if (root / 'window' / name).is_file():
            mutate('unlink', root / 'window' / name)
    for rel in record['files']:
        if Path(rel).name in LOG_INS:
            continue
        destination = root / rel
        _path(root, rel)
        mutate('mkdir', destination.parent)
        tmp = destination.with_name(destination.name + '.update-restore')
        mutate('copy', tmp, folder / rel)
        mutate('rename', tmp, destination)
        _sync(destination.parent)

def main(argv: list[str]) -> int:
    action = argv[0] if argv else ""
    if action == "pending":
        try:
            return 0 if pending() else 1
        except (OSError, ValueError, KeyError, TypeError):
            return 0  # an unreadable guard must never start normal writers
    if action == "blocked":
        return 0 if pending() and problem() else 1
    if action == "status":
        print(json.dumps(recovery_view()))
        return 0
    if action == "doctor":
        print(problem() or "Restore is incomplete. Choose another backup in Settings.")
        print("Normal work stays paused. Settings can save the current files or restore a checked backup.")
        return 1
    if action == "reason":
        print(problem() or "Restore is incomplete. Choose a backup in Settings.")
        return 0
    if action == "recover":
        if said := recover():
            print(said)
        return 0
    if action == "save":
        made = save()
        print(f"Backed up {len(manifest(made))} files, each checked: {made}")
        print("Not in it, on purpose: your Life folder, your keys (they stay in the Keychain), models and logs.")
        return 0
    if action == "list":
        found = backups()
        for folder in found:
            undo = "   (what was there before a restore)" if UNDO in folder.name else ""
            incomplete = "   (incomplete files; kept for recovery only)" if _incomplete(folder) else ""
            print(f"{folder.name}   {_when(folder)}   {len(manifest(folder))} files{undo}{incomplete}")
        if not found:
            print("No backups yet. Make one: ./vx backup")
        return 0
    if action == "restore":
        names = [a for a in argv[1:] if not a.startswith("--")]
        found = backups()
        # No name: the newest one you made. (What a restore saved first is its undo: ask for it by name.)
        yours = [f for f in found if not _undo(f)]
        folder = next((f for f in found if f.name == names[0]), None) if names else (yours[0] if yours else None)
        if folder is None:
            print("No such backup. See them: ./vx backup list" if names else "No backups yet. Make one: ./vx backup")
            return 1
        if bad := damaged(folder):
            print(f"The backup {folder.name} is damaged and was not used: " + ", ".join(bad[:5]))
            return 1
        if _incomplete(folder):
            raise OSError("This copy keeps incomplete files. Choose a complete backup to restart Viventium AI")
        todo = plan(ROOT, folder)
        if not pending() and not (todo["replace"] or todo["bring_back"] or todo["take_away"]):
            print(f"Everything is already as it was in {folder.name} ({_when(folder)}). Nothing to do.")
            return 0
        print(f"Restoring the backup from {_when(folder)} will:")
        for title, key in (("replace", "replace"), ("bring back", "bring_back"), ("take away (not in that backup)", "take_away")):
            for rel in todo[key]:
                print(f"  {title}: {rel}")
        print("What is there now is saved first as its own backup, so this can be undone.")
        if "--yes" not in argv:
            if not sys.stdin.isatty():
                print("Not done: nobody is here to say yes. Run it in a terminal, or add --yes.")
                return 1
            if input("Go ahead? Type yes: ").strip().lower() != "yes":
                print("Not done.")
                return 1
        before = restore(ROOT, folder)
        print(f"Restored. To undo: ./vx restore {before.name}")
        print("Start Viventium AI again: ./vx up")
        return 0
    print("python -m core.backup save | list | restore [NAME] [--yes]")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Backup/restore stopped: {error}")
        sys.exit(1)
