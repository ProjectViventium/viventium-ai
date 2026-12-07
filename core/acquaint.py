"""Getting to know you (Acquaint), part 1: the inventory. What on this Mac holds the person's own conversations with
their other AI apps, and where their browser history and file names are, as typed facts only: an id, a time, a size
and a kind for each item, never a byte of what it says. Code makes the list; the Worker that a pass is routed to reads
what is listed, and its model decides what matters (code lists, the model judges: brain/acquaint.py runs the pass).

What may be listed is an allow-list: known places, known kinds (SOURCES). Every candidate then passes the hard deny list
(DENY): conversation content only, never an auth or credential file, a token, a keychain, a cookie,
saved passwords, autofill, a session store or payment data, in any app or browser, whatever folder it sits in. Links
are never followed, and an item whose real place is not inside its own allowed root is never listed. Nothing is ever
opened: a folder is read for its names, a file for its size and time (lstat). A harness's own home (~/.grok, the
places a sign-in lives) is never walked as a whole: a layout not known here is said ("unknown, not read").

Who reads each source: Claude's histories by a Claude Worker, Codex's and ChatGPT's by a Codex Worker (each
provider already holds them), Grok's and everything else (browser history, file names) by the Worker on this Mac.

State (Light's, outside Life, out of exports): state/core/acquaint/cursor.json (each item's size and time when
it was last read, and the summary written for it) and permissions.json (what the person said yes to after the first
conversation).

    python -m core.acquaint plan      (counts per source; no paths, no names)
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.state import STATE_ROOT, private_dir, private_file, setting  # noqa: E402

CLAUDE, CODEX, MAC = "claude", "codex", "mac"  # who reads a source's content, as brain/acquaint.py routes them


def on() -> bool:
    """Whether Getting to know you may run, and what it learned be read with her view (off until its evals pass)."""
    return os.environ.get("ACQUAINT") == "on" or setting("acquaint") is True
RECENT = 30 * 86400  # s: the first pass goes through the newest month first
IN_USE = 10 * 60  # s: a provider whose history changed this recently is in use now: its pass waits (file times only)
MOST = 20_000  # items listed per source at most (said when cut)
HOME_ENV = "ACQUAINT_HOME"  # (a test's own made-up home)

# The hard deny list, on every name below an allowed root and on the file's own name, without case. Exact names,
# then parts of a name. A conversation whose own folder carries one of these words is not listed either: failing
# closed, said in the counts by its kind, never by its name.
DENY_NAMES = {
    "session store": {"sessions", "session storage", "current session", "last session", "current tabs", "last tabs",
                      "sessionstore-backups", "local storage", "indexeddb", "service worker", "sync data",
                      "shared storage", "network persistent state", "transportsecurity"},
    "saved passwords": {"login data", "login data for account", "logins.json", "logins-backup.json", "key3.db", "key4.db",
                        "signons.sqlite", "passwords.db"},
    "autofill or payment": {"web data", "web data-journal", "formhistory.sqlite", "autofill-profiles.json"},
    "keychain": {"keychains"},
}
DENY_PARTS = {
    "auth or credential": ("auth", "credential", "oauth", "secret", ".netrc", "apikey", "api_key", "api-key", "id_rsa",
                           "id_ed25519", ".pem", ".p12", ".pfx", ".key"),
    "token": ("token",),
    "cookie": ("cookie",),
    "saved passwords": ("password", "passwd", "login data", "signons"),
    "autofill or payment": ("autofill", "payment", "wallet", "creditcard", "credit card", "credit_card"),
    "session store": ("sessionstore", "session storage", "session_storage"),
    "keychain": ("keychain", "keyring", "keystore"),
}


def denied(name: str) -> str:
    """The deny list's kind for one name (a folder's or a file's), "" when it is none: typed path structure, never a
    judgment of what a file says."""
    low = name.casefold()
    for kind, names in DENY_NAMES.items():
        if low in names:
            return kind
    for kind, parts in DENY_PARTS.items():
        if any(part in low for part in parts):
            return kind
    return ""


# Every place an item may come from: (source id, route, kind, root below the home, how deep its items sit below the
# root, the names an item may have: suffixes, or exact names). A source with "status" is only said, never walked.
SOURCES = (
    {"id": "claude-code", "route": CLAUDE, "kind": "conversation", "app": "Claude Code",
     "roots": [".claude/projects"], "depth": (2, 2), "suffixes": (".jsonl",)},
    {"id": "claude-app", "route": CLAUDE, "kind": "index", "app": "Claude (its list of Code sessions)",
     "roots": ["Library/Application Support/Claude/claude-code-sessions"], "depth": (3, 3), "suffixes": (".json",)},
    {"id": "codex", "route": CODEX, "kind": "conversation", "app": "Codex",
     "roots": [".codex/sessions", ".codex/archived_sessions"], "depth": (1, 5), "suffixes": (".jsonl",)},
    {"id": "codex-db", "route": CODEX, "kind": "database", "app": "Codex (its thread databases, opened read-only)",
     "roots": [".codex"], "depth": (1, 1), "suffixes": (".sqlite", ".sqlite3", ".db")},
    {"id": "chatgpt", "route": CODEX, "kind": "app", "app": "ChatGPT",
     "roots": ["Library/Application Support/com.openai.chat"],
     "status": "unavailable: its history is kept online and its copy on this Mac is not readable; only its own data "
               "export would hold it"},
    {"id": "grok", "route": MAC, "kind": "app", "app": "Grok", "roots": [".grok"],
     "status": "unknown, not read: where Grok keeps its conversations on this Mac is not known, and its folder also "
               "holds its sign-in"},
    {"id": "browser-history", "route": MAC, "kind": "history", "app": "browsers", "permission": "browser",
     "roots": ["Library/Application Support/Google/Chrome", "Library/Application Support/BraveSoftware/Brave-Browser",
               "Library/Application Support/Microsoft Edge", "Library/Application Support/Arc/User Data",
               "Library/Application Support/Chromium", "Library/Application Support/Firefox/Profiles"],
     "depth": (2, 2), "names": ("History", "places.sqlite")},
    {"id": "safari-history", "route": MAC, "kind": "history", "app": "Safari", "permission": "browser",
     "state_root": "core/acquaint/safari", "depth": (1, 1), "names": ("History.db",)},
)


def home() -> Path:
    """The home it lists: the person's, or a test's made-up one (ACQUAINT_HOME). A test never lists a real home: with
    the test sandbox on, a home outside the test's own folder is refused."""
    given = os.environ.get(HOME_ENV)
    place = Path(given) if given else Path.home()
    sandbox = os.environ.get("VX_TEST_TMP")
    if sandbox and not os.path.realpath(place).startswith(os.path.realpath(sandbox) + os.sep):
        raise PermissionError("a test lists only a made-up home inside its own folder (ACQUAINT_HOME)")
    return place


def folder() -> Path:
    return private_dir(STATE_ROOT / "core" / "acquaint")


def _read(path: Path) -> dict:
    try:
        found = json.loads(path.read_text())
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    with private_file(tmp, "w") as f:
        f.write(json.dumps(data, indent=1))
    tmp.replace(path)


def permissions() -> dict:
    """What the person said after the first conversation (the menu bar's one moment): {"asked_at", "calendar":
    "granted" | "denied" | "not now" | "", "browser": True | False, "safari": "granted" | ""}; {} before it was asked."""
    return _read(STATE_ROOT / "core" / "acquaint" / "permissions.json")


def _allowed(source: dict, given: dict) -> str:
    """Why a source is not listed now ("" when it is): a yes it needs and was not given."""
    need = source.get("permission")
    if need == "browser" and given.get("browser") is not True:
        return "not asked yet" if not given.get("asked_at") else "not allowed"
    return ""


def _walk(root: Path, source: dict, found: list, skipped: dict) -> None:
    """The items of one allowed root: names and lstat only, never a link, never a denied name, never deeper or
    shallower than its source's items sit."""
    least, most = source["depth"]
    try:
        top = os.path.realpath(root)
    except OSError:
        return

    def note(kind: str) -> None:
        skipped[kind] = skipped.get(kind, 0) + 1

    def walk(path: str, depth: int) -> None:
        try:
            with os.scandir(path) as listed:
                entries = sorted(listed, key=lambda e: e.name)
        except OSError:
            note("unreadable folder")
            return
        for entry in entries:
            if len(found) >= MOST:
                note("more than the most listed")
                return
            if entry.is_symlink():
                note("link, not followed")
                continue
            folder_here = entry.is_dir(follow_symlinks=False)
            if folder_here and depth >= most:
                continue  # (deeper than its items sit: never looked into)
            if why := denied(entry.name):
                note(why)
                continue
            if folder_here:
                walk(entry.path, depth + 1)
                continue
            if not entry.is_file(follow_symlinks=False) or depth < least or entry.name.startswith("."):
                continue
            named = source.get("names")
            if named and entry.name not in named or not named and not entry.name.endswith(source["suffixes"]):
                continue
            real = os.path.realpath(entry.path)
            if not real.startswith(top + os.sep):
                note("outside its place")
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                note("unreadable file")
                continue
            found.append({"path": entry.path, "size": st.st_size, "mtime": st.st_mtime, "name": entry.name})
    walk(str(root), 1)


def _native(source: dict, item: dict) -> str:
    """An item's own identity: its source and the name its app gave it (a session's id), so a copy of the same session
    in another root of that source is one item, not two."""
    name = item["name"]
    stem = name.rsplit(".", 1)[0]
    if source["kind"] in ("history", "database"):
        return os.path.relpath(item["path"], item["root"])  # (a profile's file: its profile names it)
    return stem


def inventory(place: Path | None = None, given: dict | None = None) -> list[dict]:
    """Every source, with what is listed of it: {"id", "route", "kind", "app", "status" (listed, empty, absent, not
    asked yet, not allowed, unavailable…, unknown…), "items": [{"id", "source", "route", "kind", "path", "size",
    "mtime"}], "skipped": {deny or skip kind: count}}. Newest first. Opens nothing."""
    place = place or home()
    given = permissions() if given is None else given
    out = []
    for source in SOURCES:
        entry = {k: source[k] for k in ("id", "route", "kind", "app")}
        roots = ([STATE_ROOT / source["state_root"]] if source.get("state_root")
                 else [place / r for r in source["roots"]])
        present = [r for r in roots if r.is_dir() and not r.is_symlink()]
        if source.get("status"):
            entry.update(status=source["status"] if present else "absent", items=[], skipped={})
            out.append(entry)
            continue
        if why := _allowed(source, given):
            entry.update(status=why, items=[], skipped={})
            out.append(entry)
            continue
        found, skipped = [], {}
        for root in present:
            got: list = []
            _walk(root, source, got, skipped)
            found += [{**g, "root": str(root)} for g in got]
        items: dict[str, dict] = {}
        for got in found:
            native = _native(source, got)
            kind = "tombstone" if source["kind"] == "index" and got["name"].startswith("deleted_") else source["kind"]
            item = {"id": f"{source['id']}:{native}", "source": source["id"], "route": source["route"], "kind": kind,
                    "path": got["path"], "size": got["size"], "mtime": got["mtime"]}
            held = items.get(item["id"])
            if held is None or item["mtime"] > held["mtime"]:  # (the same session twice: the newer copy, counted once)
                if held is not None:
                    skipped["copy of the same item"] = skipped.get("copy of the same item", 0) + 1
                items[item["id"]] = item
            else:
                skipped["copy of the same item"] = skipped.get("copy of the same item", 0) + 1
        listed = sorted(items.values(), key=lambda i: -i["mtime"])
        entry.update(status="listed" if listed else "empty" if present else "absent", items=listed, skipped=skipped)
        out.append(entry)
    return out


# -- what has been read --

def cursor() -> dict:
    """Each item's size and time when a pass last read it, and the summary written for it: {item id: {...}}."""
    return _read(folder() / "cursor.json").get("items", {})


def keep_read(read: dict) -> None:
    """Items a pass read, with what it wrote for each (brain/acquaint.py, once its Worker's work was checked)."""
    held = cursor()
    held.update(read)
    _write(folder() / "cursor.json", {"items": held, "at": time.time()})


def due(sources: list[dict], now: float | None = None, read: dict | None = None) -> list[dict]:
    """The items not read yet as they are now (new, or grown since: its size or time moved), newest month first, then
    older ones newest first. Tombstones and indexes are never due by themselves: they go with a pass as its context."""
    now = now or time.time()
    read = cursor() if read is None else read
    out = []
    for source in sources:
        for item in source["items"]:
            if item["kind"] in ("tombstone", "index"):
                continue
            was = read.get(item["id"]) or {}
            if was.get("size") == item["size"] and was.get("mtime") == item["mtime"]:
                continue
            out.append(item)
    return sorted(out, key=lambda i: (now - i["mtime"] > RECENT, -i["mtime"]))


def in_use(sources: list[dict], route: str, now: float | None = None) -> bool:
    """Whether that provider's history changed in the last IN_USE seconds (the person is using that account now): its
    pass waits. File times only."""
    now = now or time.time()
    return any(now - item["mtime"] < IN_USE for s in sources if s["route"] == route for item in s["items"])


def counts(sources: list[dict], read: dict | None = None) -> list[dict]:
    """Per source: its status, how many items, how many are due, their bytes, and what was skipped by kind. No paths,
    no names (a project folder's name is private)."""
    read = cursor() if read is None else read
    out = []
    for s in sources:
        waiting = due([s], read=read)
        out.append({"id": s["id"], "route": s["route"], "status": s["status"], "items": len(s["items"]),
                    "due": len(waiting), "bytes": sum(i["size"] for i in s["items"]), "skipped": s["skipped"]})
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["plan"]:
        print(json.dumps(counts(inventory()), indent=1))
    else:
        sys.exit("python -m core.acquaint plan")
