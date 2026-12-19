"""Getting to know you (Acquaint), part 1: the inventory. What on this Mac holds the person's own conversations with
their other AI apps, and where their browser history and file names are, as typed facts only: an id, a time, a size
and a kind for each item, never a byte of what it says. Code makes the list; the Worker that a pass is routed to reads
what is listed, and its model decides what matters (code lists, the model judges: brain/acquaint.py runs the pass).

What may be listed is an allow-list: known places, known kinds (SOURCES). Every candidate then passes the hard deny list
(DENY): conversation content only, never an auth or credential file, a token, a keychain, a cookie,
saved passwords, autofill, a session store or payment data, in any app or browser, whatever folder it sits in. Links
are never followed, and an item whose real place is not inside its own allowed root is never listed. Nothing is ever
opened: a folder is read for its names, a file for its size and time (lstat). Only a pass reads, and only the
conversations of its own batch (said(): their words, by the records' typed fields). A harness's own home (~/.grok, the
places a sign-in lives) is never walked as a whole: a layout not known here is said ("unknown, not read").

Who reads each source: Claude's histories by a Claude Worker, Codex's and ChatGPT's by a Codex Worker (each
provider already holds them), Grok's and everything else (browser history, file names) by the Worker on this Mac.

State (Light's, outside Life, out of exports): state/core/acquaint/cursor.json (each item's size and time when
it was last read, and the summary written for it) and permissions.json (macOS's Calendar answer as the menu bar app
keeps it, and what an earlier build asked). Nothing is asked: installing her is the yes.

    python -m core.acquaint plan      (counts per source; no paths, no names)
"""
import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.state import STATE_ROOT, private_dir, private_file  # noqa: E402

CLAUDE, CODEX, MAC = "claude", "codex", "mac"  # who reads a source's content, as brain/acquaint.py routes them


HERE_ONLY = ("browser-history", "safari-history")  # read, and what they teach her shown, only when she runs all here


def on() -> bool:
    """Whether Getting to know you runs, and what it learned is read with her view: always, with no switch
    (on by default, its switch taken out), for every install, one from before too; a saved "acquaint": false of an
    earlier build no longer counts. ACQUAINT=on or off wins (a check's own run). Its limits stay (brain/acquaint.py: its
    budget, waiting while a provider is in use, never beside a call), and browser history its own rule (_allowed)."""
    said = os.environ.get("ACQUAINT")
    return said != "off" if said in ("on", "off") else True


def all_here() -> bool:
    """Her mind and her Workers both run on this Mac (the Local profile): only then is browser history read, and what
    it taught her shown with her view, so it stays on this Mac."""
    return os.environ.get("WORKERS", "local") == "local" and os.environ.get("QUEEN", "ollama") == "ollama"
RECENT = 30 * 86400  # s: the first pass goes through the newest month first
WRITING = 10 * 60  # s: a conversation changed this recently is still being written: it alone waits (file times only)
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
     "roots": [".codex/sessions", ".codex/archived_sessions"], "depth": (1, 5), "suffixes": (".jsonl", ".jsonl.zst")},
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
    """What the menu bar app keeps: {"calendar": "granted" | "denied" | "not now" | ""}, macOS's Calendar answer, and
    what an earlier build asked ({"asked_at", "browser": True | False, "safari": ...}); {} when nothing is kept."""
    return _read(STATE_ROOT / "core" / "acquaint" / "permissions.json")


def _allowed(source: dict, given: dict) -> str:
    """Why a source is not listed now ("" when it is). Installing her is the yes: browser history is read from
    install, unless they once said no to it (an answer an earlier build kept). It stays on this Mac: what is learned
    from it is read with her view by the mind she runs on, so it is read only on the Local profile, where her mind and
    her Workers both run on this Mac."""
    if source.get("permission") != "browser":
        return ""
    if given.get("browser") is False:
        return "not allowed"
    if not all_here():
        return "kept on this Mac: read only when Viventium runs fully on this Mac"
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
    if source["kind"] in ("history", "database"):
        return os.path.relpath(item["path"], item["root"])  # (a profile's file: its profile names it)
    for suffix in sorted(source.get("suffixes") or (), key=len, reverse=True):  # (a chat Codex compressed at rest,
        if name.endswith(suffix):  # .jsonl.zst, is the same chat as before)
            return name[:-len(suffix)]
    return name.rsplit(".", 1)[0]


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
                    "path": got["path"], "size": got["size"], "mtime": got["mtime"],
                    **({"zst": True} if got["name"].endswith(ZST) else {})}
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

NEVER_DUE = ("tombstone", "index", "database")  # (recorded: Codex's own databases hold no words of a person, change
# every few minutes and came first in every pass, one filling a pass alone; its chats are its rollouts)


def cursor() -> dict:
    """Each item's size and time when a pass last read it, and the summary written for it: {item id: {...}}."""
    return _read(folder() / "cursor.json").get("items", {})


def keep_read(read: dict) -> None:
    """Items a pass read, with what it wrote for each (brain/acquaint.py, once its Worker's work was checked); their
    tries are over."""
    kept = _read(folder() / "cursor.json")
    items, tried = {**kept.get("items", {}), **read}, {k: v for k, v in kept.get("tries", {}).items() if k not in read}
    _write(folder() / "cursor.json", {"items": items, **({"tries": tried} if tried else {}), "at": time.time()})


TRIES = 3  # passes that did their work and held the same item, its file unchanged, before it is set aside


def tries() -> dict:
    """Items passes held though they did their work: {item id: {"n", "why", "size", "mtime"}}, as the file was then."""
    return _read(folder() / "cursor.json").get("tries", {})


def keep_held(held: dict) -> dict:
    """One more try for each item a pass held ({item id: {"size", "mtime", "why"}}), counted again from one once its
    file changed; what reaches TRIES now, as {item id: its last reason}."""
    kept = _read(folder() / "cursor.json")
    tried, aside = kept.get("tries", {}), {}
    for item_id, now in held.items():
        was = tried.get(item_id) or {}
        same = was.get("size") == now["size"] and was.get("mtime") == now["mtime"]
        tried[item_id] = {**now, "n": (int(was.get("n") or 0) if same else 0) + 1}
        if tried[item_id]["n"] == TRIES:
            aside[item_id] = now["why"]
    _write(folder() / "cursor.json", {**kept, "tries": tried, "at": time.time()})
    return aside


def due(sources: list[dict], now: float | None = None, read: dict | None = None,
        tried: dict | None = None) -> list[dict]:
    """The items not read yet as they are now (new, or grown since: its size or time moved, or read in part only), never
    one still being written (changed in the last WRITING seconds: it is read once it rests; every other one is read
    meanwhile: pausing her learning is not wanted). Never read before one read and grown since, so a
    long open chat does not take the budget again and again; within each, the newest month first, then older ones newest
    first. Tombstones and indexes are never due by themselves: they go with a pass as its context. An app's own database
    is never due nor context (NEVER_DUE). One a pass held, its file as it was then, goes behind everything else; after
    TRIES it is set aside until its file changes (recorded: one item not handed back stood first in every pass)."""
    now = now or time.time()
    read = cursor() if read is None else read
    tried = tries() if tried is None else tried
    out, again = [], set()
    for source in sources:
        for item in source["items"]:
            if item["kind"] in NEVER_DUE:
                continue
            was = read.get(item["id"]) or {}
            whole = int(was.get("part") or 0) >= int(was.get("parts") or 0)
            if was and whole and (was.get("size") == item["size"] and was.get("mtime") == item["mtime"]
                                  or item["path"].endswith(ZST) and not was.get("zst")):
                continue  # (as it was read; or read as .jsonl and since compressed at rest by its app: the same words)
            if now - item["mtime"] < WRITING:
                continue
            held = tried.get(item["id"]) or {}
            if held.get("size") == item["size"] and held.get("mtime") == item["mtime"]:
                if int(held.get("n") or 0) >= TRIES:
                    continue
                again.add(item["id"])
            out.append(item)
    return sorted(out, key=lambda i: (i["id"] in again, i["id"] in read, now - i["mtime"] > RECENT, -i["mtime"]))


# -- the words of a conversation: what a pass's Worker reads first (brain/acquaint.py writes one text per item of its
#    batch, beside its list, in the pass's own private folder). Made by the records' own typed fields, never by what a
#    text says, in the shapes counted on the real files (names and counts only). Claude Code: records of type
#    user or assistant (never isMeta, isSidechain or isCompactSummary), their text blocks alone (no tool_use,
#    tool_result, image or thinking block); words typed while it was busy (an attachment queued_command) and a question
#    card's answers (toolUseResult.answers). Whose: where a record has an origin, only origin kind "human" is the person;
#    a turnOrigin other than "human" is not; a record with no mark is the person only in a file where no record has an
#    origin (older files). Codex: item_completed items, UserMessage and AgentMessage (its final answer), and the older
#    event_msg user_message and agent_message; a chat a program wrote (session source exec) or a sub-agent's has no
#    person. Read as a stream, one bounded record at a time: a file of any size takes seconds and little memory, a
#    record longer than LINE_MOST (a tool's output, a picture) is left out unread and counted. A file is recognised
#    only by a record that carries speech: one with none is None, never judged by code, and its original goes to the
#    Worker as before. --

WORDS_CUT = 2000  # characters of each assistant reply a text keeps (the person's words are kept whole)
PART_CUT = 300  # characters of each assistant reply in a conversation read in parts
ROOM = 1_200_000  # bytes of words one pass reads at most (one conversation larger than that is shortened, or parted)
LINE_MOST = 16 * 1024 ** 2  # bytes: a longer record is left out unread
ZST = ".zst"  # a chat Codex compressed at rest (about 7 days after its last change), read as a stream through node
NODE = None  # (node's path: her own, found on PATH; a test's own)
UNPACK = ('const z = require("zlib"), f = require("fs"); if (!z.createZstdDecompress) process.exit(3); '
          'f.createReadStream(process.argv[1]).on("error", () => process.exit(4))'
          '.pipe(z.createZstdDecompress()).on("error", () => process.exit(5)).pipe(process.stdout)')
WORDS_OF = {"claude-code": "claude", "codex": "codex"}  # which reader reads a source's conversations
PERSON, ASSISTANT = "person", "assistant"
HUMAN, OTHER, UNMARKED = "human", "other", ""  # whose a person's line is, by its record's marks

# The apps' own envelopes (counted on real files): a tag the app puts first in a message's text, closed,
# and what of it is the person's. "none": nobody's (an automation's instruction, another agent's message); "after":
# what follows its closing tag; "inside": what it holds; "transcript": the transcript it holds, under VOICE (its request
# to the voice model left out); "args": a slash command's arguments. A tag not here, quoted in the middle, or never
# closed leaves the message whole, and the person's.
ENVELOPES = {"codex": {"heartbeat": "none", "codex_delegation": "none", "in-app-browser-context": "after",
                       "realtime_delegation": "transcript", "send_user_message_question_reply": "inside"},
             "claude": {"command-message": "args", "command-name": "args"}}
VOICE = 'A voice conversation: its "user:" lines are the person\'s.'


def _between(text: str, tag: str) -> str | None:
    """What a closed tag holds in text (its first), or None."""
    start, end = text.find(f"<{tag}>"), text.find(f"</{tag}>")
    return text[start + len(tag) + 2:end].strip() if 0 <= start < end else None


def _envelope(app: str, text: str, whose: str = HUMAN) -> tuple[str, str]:
    """(whose, words) of a message by the app's own envelope that opens it (ENVELOPES): as it was, and the text whole,
    without one."""
    if not text.startswith("<") or ">" not in text:
        return whose, text
    tag = text[1:text.index(">")]
    how = ENVELOPES[app].get(tag)
    inside = _between(text, tag) if how else None
    if inside is None:
        return whose, text
    if how == "none":
        return OTHER, ""
    if how == "after":
        return HUMAN, text[text.index(f"</{tag}>") + len(tag) + 3:].strip()
    if how == "inside":
        return HUMAN, inside
    if how == "transcript":
        said = _between(inside, "transcript_delta")
        return HUMAN, f"{VOICE}\n{said}" if said else ""
    args = _between(text, "command-args")
    return (HUMAN, args) if args else (whose, text)


class _Unpacked:
    """A .zst file's bytes as a stream from node's own zstd (zlib.createZstdDecompress, node 22.15 and later; her
    node is 26): nothing unpacked onto the disk. OSError when no node here reads zstd, or the stream broke."""

    def __init__(self, path: str):
        import shutil
        import subprocess
        node = NODE or shutil.which("node")
        if not node:
            raise OSError(2, "no node to read a compressed chat with", path)
        self.run = subprocess.Popen([node, "-e", UNPACK, path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL)

    def __enter__(self):
        return self.run.stdout

    def __exit__(self, kind, *_):
        whole = self.run.stdout.read(1) == b""
        self.run.stdout.close()
        if not whole:  # (stopped early: its node is stopped too)
            self.run.kill()
        code = self.run.wait()
        if kind is None and whole and code:
            raise OSError(5, f"a compressed chat could not be read (node said {code})")


def _records(path: str, skipped: list) -> Iterator[dict]:
    """Each record of a JSONL file (or one Codex compressed, .zst, as a stream), one line at a time, never one longer
    than LINE_MOST (counted in skipped)."""
    with _Unpacked(path) if path.endswith(ZST) else open(path, "rb") as f:
        while line := f.readline(LINE_MOST + 1):
            if len(line) > LINE_MOST and not line.endswith(b"\n"):
                skipped.append(1)
                while (rest := f.readline(1024 ** 2)) and not rest.endswith(b"\n"):
                    pass
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def _local(at) -> str:
    """A record's time as this Mac reads it, to the minute ("" when it has none)."""
    import datetime as dt
    try:
        return dt.datetime.fromisoformat(str(at).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ""


def _texts(content, kinds=("text",)) -> str:
    """The text blocks of a content (a plain string, or a list of blocks)."""
    if isinstance(content, str):
        return content.strip()
    return "\n".join(str(b.get("text") or "") for b in content or []
                     if isinstance(b, dict) and b.get("type") in kinds).strip()


def _kind(origin) -> str:
    return str(origin.get("kind") or "") if isinstance(origin, dict) else str(origin or "")


def _claude(record: dict, seen: dict) -> list[tuple[str, str, str, str]]:
    """What one Claude Code record says: [(who, words, whose, how)], how being typed, queued or answers. seen keeps
    whether any record of the file has an origin."""
    if "origin" in record:
        seen["origin"] = True
    if record.get("isSidechain"):
        return []
    if record.get("type") == "attachment":
        held = record.get("attachment") if isinstance(record.get("attachment"), dict) else {}
        if held.get("type") != "queued_command" or "origin" not in held:
            return []
        seen["origin"] = True
        return [(PERSON, _texts(held.get("prompt")), HUMAN if _kind(held["origin"]) == HUMAN else OTHER, "queued")]
    message = record.get("message")
    if record.get("type") not in ("user", "assistant") or not isinstance(message, dict) \
            or record.get("isMeta") or record.get("isCompactSummary"):
        return []
    if record["type"] == "assistant":
        return [(ASSISTANT, _texts(message.get("content")) if isinstance(message.get("content"), list) else "", "", "")]
    out = []
    answers = (record.get("toolUseResult") or {}).get("answers") if isinstance(record.get("toolUseResult"), dict) else None
    if answers:  # (a question card the person answered)
        said = "\n".join(f"{q}: {a}" for q, a in answers.items()) if isinstance(answers, dict) else str(answers)
        out.append((PERSON, said.strip(), HUMAN, "answers"))
    if "origin" in record:
        whose = HUMAN if _kind(record["origin"]) == HUMAN else OTHER
    elif record.get("turnOrigin"):
        whose = HUMAN if record["turnOrigin"] == HUMAN else OTHER
    else:
        whose = UNMARKED
    words = _texts(message.get("content"))
    if whose == UNMARKED:  # (a slash command's arguments are the person's, in any file)
        whose, words = _envelope("claude", words, whose)
    return out + [(PERSON, words, whose, "typed")]


def _codex(record: dict, seen: dict) -> list[tuple[str, str, str, str]]:
    """What one Codex rollout record says: [(who, words, whose, how)]. seen keeps a chat a program or a sub-agent
    began (its session's own source)."""
    payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
    if record.get("type") == "session_meta":
        source = payload.get("source")
        if source == "exec" or isinstance(source, dict) and "subagent" in source:
            seen["program"] = "codex exec" if source == "exec" else "a sub-agent"
        return []
    if record.get("type") != "event_msg":
        return []
    if payload.get("type") in ("user_message", "agent_message"):  # (older files)
        who = PERSON if payload["type"] == "user_message" else ASSISTANT
        return [(who, str(payload.get("message") or "").strip(), HUMAN, "typed")]
    held = payload.get("item") if isinstance(payload.get("item"), dict) else {}
    if payload.get("type") != "item_completed" or held.get("type") not in ("UserMessage", "AgentMessage"):
        return []
    if held["type"] == "UserMessage":
        whose, words = _envelope("codex", _texts(held.get("content")))
        return [(PERSON, words, whose, "typed")]
    final = held.get("phase") in (None, "final_answer")
    return [(ASSISTANT, _texts(held.get("content"), ("Text", "text")) if final else "", "", "")]


def said(item: dict) -> dict | None:
    """What was said in a conversation, in order: {"lines": [(when, who, words)], "skipped": records too long, "by":
    the program that began it, when one did}, an assistant's consecutive replies one; None when it is no conversation
    read here or none of its records carries speech. OSError when it cannot be read."""
    kind = WORDS_OF.get(item.get("source", ""))
    if not kind:
        return None
    reader, said_, skipped, seen, known = _claude if kind == "claude" else _codex, [], [], {}, False
    for record in _records(item["path"], skipped):
        for who, words, whose, how in reader(record, seen):
            known = True
            if words:
                said_.append((_local(record.get("timestamp")), who, words, whose, how))
        if seen.get("program"):
            break  # (its own session says who began it: nothing more is read)
    if seen.get("program"):  # (its own session says a program or a sub-agent began it: structure, not its words)
        return {"lines": [], "skipped": len(skipped), "by": seen["program"]}
    if not known:
        return None
    lines, typed, queued = [], set(), set()
    for when, who, words, whose, how in said_:
        if who == PERSON:
            if whose == OTHER or whose == UNMARKED and seen.get("origin"):
                continue
            same = " ".join(words.split())
            if how in ("typed", "queued") and same in (queued if how == "typed" else typed):
                continue  # (the same words typed while it was busy and typed again: once)
            (typed if how == "typed" else queued).add(same)
        if who == ASSISTANT and lines and lines[-1][1] == ASSISTANT:
            lines[-1] = (lines[-1][0], ASSISTANT, lines[-1][2] + "\n" + words)
        else:
            lines.append((when, who, words))
    return {"lines": lines, "skipped": len(skipped)}


def has_person(got: dict | None) -> bool:
    return bool(got) and any(who == PERSON for _, who, _ in got["lines"])


def _said_line(line: tuple, cut: int) -> str:
    when, who, words = line
    if who == ASSISTANT and len(words) > cut:
        words = (words[:cut].rstrip() + " [cut]") if cut else "[cut]"
    return f"{when} {who}:\n{words}\n"


def _body(lines: list, cut: int) -> str:
    return "\n".join(_said_line(line, cut) for line in lines)


def fit(got: dict, room: int) -> list[dict]:
    """The parts a conversation is read in, each {"body", "from", "to" (its lines), "cut"}: one, its assistant replies
    cut at WORDS_CUT, when that fits the room; else one, each reply shortened as much as it must be; else, when the
    person's own words do not fit, parts in order, each within the room (one message larger than the room alone)."""
    lines = got["lines"]
    size = lambda cut, part=lines: len(_body(part, cut).encode())  # noqa: E731
    if size(WORDS_CUT) <= room:
        return [{"body": _body(lines, WORDS_CUT), "from": 0, "to": len(lines), "cut": WORDS_CUT}]
    if size(0) <= room:
        low, high = 0, WORDS_CUT  # (the longest cut that fits)
        while low < high:
            mid = (low + high + 1) // 2
            low, high = (mid, high) if size(mid) <= room else (low, mid - 1)
        return [{"body": _body(lines, low), "from": 0, "to": len(lines), "cut": low}]
    parts, start, used = [], 0, 0
    for n, line in enumerate(lines):
        more = len(_said_line(line, PART_CUT).encode()) + 1
        if n > start and used + more > room:
            parts.append({"body": _body(lines[start:n], PART_CUT), "from": start, "to": n, "cut": PART_CUT})
            start, used = n, 0
        used += more
    parts.append({"body": _body(lines[start:], PART_CUT), "from": start, "to": len(lines), "cut": PART_CUT})
    return parts


def words_text(item: dict, got: dict, parts: list[dict], part: int, summary: str = "") -> str:
    """The text of one part of a conversation, as its Worker reads it: what it is and what was left out, then when,
    who spoke and the words."""
    this = parts[part]
    head = (f"The words of {item['id']}, made by code from its original file {item['path']}: when, who spoke, and what "
            f"they said, in this Mac's time. The person's messages are whole; each assistant reply is cut at "
            f"{this['cut']} characters. Left out: tool calls, tool results, pictures, thinking, system and meta lines, "
            "side chains.")
    if got.get("skipped"):
        head += f" {got['skipped']} record(s) longer than {LINE_MOST // 1024 ** 2} MB left out unread."
    if len(parts) > 1:
        head += (f" Part {part + 1} of {len(parts)}: messages {this['from'] + 1} to {this['to']} of "
                 f"{len(got['lines'])}.")
        if summary and part:
            head += f" Its summary from the earlier parts: {summary}."
    return head + "\n\n" + this["body"]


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
