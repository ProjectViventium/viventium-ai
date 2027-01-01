"""One continuous relationship: every channel appends to the same local conversation.

Roles: user, assistant, and worker (a Worker result, as the Queen received it).

Stored on this Mac only (state/core/, untracked). A new call or chat starts from the recent
conversation, so the Queen continues where you left off. Long-term memory lives in Life.

No word is cut without saying so (a person's words stay exact). recent() carries the messages of about the last two
days of conversation (by time, within a room in characters the caller gives for the mind that reads them; never a
count of messages), each at least as its excerpt: its beginning and its end, around one line that says how much is not
shown and where all of it is, word for word (whole(): a file of its own, made from the text the first time it is
needed); the room left goes to the newest, whole. What is older than that is named by one note: how many messages, and
the log that keeps every one of them; then the Life summaries of the week's conversations that ended before the first
message carried. Computed from the log alone, so a restart, a new call and a new chat start from the same window. The
log itself always keeps every message whole; the page is sent the whole text (said_last()).
"""
import asyncio
import contextlib
import fcntl
import hashlib
import json
import os
import select
import sys
import time
from pathlib import Path

from core.state import STATE_ROOT, closed_file, private_dir

STATE = STATE_ROOT / "core"
LOG = STATE / "conversation.jsonl"
RECENT_SPAN = 2 * 86400     # s: a new call or chat carries the conversation of this long before its last message
# What a new call or chat carries when its caller names no room: an eighth of the smallest window a mind of hers has
# (this Mac's model, 65,536 tokens: vx, OLLAMA_CONTEXT_LENGTH), at about four characters a token. Before, it was 4,000
# characters with every message cut at 1,000: a long message reached a new chat as its first thousand characters.
RECENT_CHARS = 65536 // 8 * 4
# The most any mind is given (room_for), however large its window: 32,768 tokens, room for a busy day of calls and
# chats and more. Every turn reads it again (cached by most providers, never free on a paid key), and a call's first
# word waits for it to be read, so a window of a million tokens gets no more.
RECENT_MOST = 32768 * 4
SUMMARY_DAYS = 7           # days back the summaries before the window are taken from
SHOWN_AT_LEAST = 2000      # what a message too long for its room still shows of itself, around the line, at least
EXCERPT_MARK = "not shown here; all of it, word for word:"  # (in every excerpt's line, before the file's path)
WHOLE_KEPT = 2 * 86400     # a whole-text file no carried message names is removed after this long (seconds)


def append(role: str, text: str, channel: str, call_id: str = "", files: list[dict] | None = None,
           heard: bool = False, item: str = "", file_offer: str = "", once: bool = False, at: float | None = None,
           notice: bool = False, opener: bool = False, own: list[str] | None = None, note: dict | None = None,
           reply: str = "", meant: list[dict] | None = None, beside: str = "", sent_ms: int | None = None, since: str = "",
           answer_to: str = "") -> int:
    """One message into the log. Her replies are kept exactly as she wrote them, their outer spaces and line breaks too
    (literal text); his words and Worker results as they came, trimmed at their ends. The log is
    only ever appended to, so the row a message lands on is its one identity for her memory (every
    reader carries it, a change names it): returned, 0 when nothing was kept. heard: words only heard (Quiet,
    Listen), maybe not said to her, maybe someone else's: a summary says so. item: the live conversation's own id
    of the message (its row is found by it). beside: the page’s id for a file sent with that speech.
    file_offer links a delivery receipt to an existing offer.
    at: the event's time when a call queues the write off its audio loop. notice: a notice of Light's shown to the
    person (who answers for her mind, and why), kept with its line and read back to her mind as a fact, not her words.
    opener: her line written on their return, the next call's hello until said or answered (brain/greeting.py shown).
    own: for a message that also holds words they passed on (forwarded, quoted): the pieces of it they said themself,
    [] for none; the rest is content, never their order (core/life.own_now). None: all of it is theirs.
    meant: the older files of theirs it answers to, each with the row it came in: not sent with it, so never in files.
    since: the line of a recording that other words of theirs passed while it was heard (they sent it before those): a
    fact beside their words, read back with them on every channel, never one of them."""
    if not text or not text.strip() or role not in ("user", "assistant", "worker"):
        return 0
    # A streamed reply already names its speech. LiveKit assigns other answers independent item ids.
    if role == "assistant" and not reply and not answer_to and (current := getattr(sys.modules.get("brain.queen"), "_speech_now", None)):
        speech = current()
        if getattr(speech, "_forgetting", False):
            answer_to = speech.id
    line = (json.dumps({"t": time.time() if at is None else at, "role": role, "text": text if role == "assistant" else text.strip(),
                        # (exact: a rounded time could fall before a channel's last look and never reach it)
                        "channel": channel, "call_id": call_id,
                        **({"files": files} if files else {}), **({"meant": meant} if meant else {}), **({"heard": True} if heard else {}),
                        **({"sent_ms": sent_ms} if type(sent_ms) is int and role == "user" and channel == "typed" else {}),
                        **({"note": note} if note else {}),  # (a recording in this row, never a file offer)
                        **({"since": since} if since else {}),
                        **({"reply": reply} if reply else {}),  # (the streamed answer, before LiveKit assigned the item)
                        **({"answer_to": answer_to} if answer_to else {}),
                        **({"item": item} if item else {}), **({"beside": beside} if beside else {}),
                        **({"file_offer": file_offer} if file_offer else {}),
                        **({"notice": True} if notice else {}), **({"opener": True} if opener else {}),
                        **({"own": own} if own is not None else {})}) + "\n").encode()
    with closed_file(LOG, "ab") as f:  # (the user's words and their folder are private from creation, core/state.py)
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # (one append at a time: each one's row counted exactly)
        if once and item:
            from core.life import row_of_item
            if row := row_of_item(item):
                return row
        lines, whole = _rows_in()
        # (a line left half-written, by a crash, is closed first: it keeps a row of its own, unreadable, and this
        # message its own; written onto it, the two would share one row and no reader could read either)
        torn = b"" if whole else b"\n"
        f.write(torn + line)
        f.flush()
        row = lines + len(torn) + 1
        _COUNTED.update(size=_COUNTED["size"] + len(torn) + len(line), count=row,
                        key=_record_key(os.fstat(f.fileno())), tail=(torn + line)[-64:])
    return row


def size(log: Path | None = None) -> int:
    """How long the log is now, in bytes (follow); 0 while there is none."""
    try:
        return (log or LOG).stat().st_size
    except FileNotFoundError:
        return 0


async def follow(at: int | None, log: Path | None = None):
    """The lines that come into the log behind `at` (size), from whichever process writes them (each open window has its
    own, Telegram another), as they come: a list of them each time. macOS says when the log grew (kqueue): nothing looks
    again and again. Of a log written anew the lines that stand there as it is seen are not told. Runs until it is closed.
    log: another file of whole lines that only grows (what they asked her to forget: life.ledger_file())."""
    log = log or LOG
    loop, came = asyncio.get_running_loop(), asyncio.Event()

    def held() -> tuple:  # (disk work, off the loop: the log, or its folder while there is none; and how far it is known)
        for path in (log, private_dir(log.parent)):
            with contextlib.suppress(FileNotFoundError):
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                return fd, path == log, os.fstat(fd)
        raise FileNotFoundError(log)

    def new(fd: int, at: int) -> tuple[list[dict], int]:
        said = os.pread(fd, max(0, os.fstat(fd).st_size - at), at)
        whole = said[:said.rfind(b"\n") + 1]  # (a line half written: once it ends)
        rows = []
        for line in whole.splitlines():
            with contextlib.suppress(ValueError):  # (a line no reader can read)
                rows.append(json.loads(line))
        return rows, at + len(whole)

    while True:
        fd, there, was = await asyncio.to_thread(held)
        queue = select.kqueue()
        try:
            queue.control([select.kevent(fd, select.KQ_FILTER_VNODE, select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                         select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND | select.KQ_NOTE_DELETE
                                         | select.KQ_NOTE_RENAME)], 0)
            loop.add_reader(queue.fileno(), lambda queue=queue: (queue.control(None, 8, 0), came.set()))
            if there and at is None:
                at = was.st_size
            while True:
                if there:
                    rows, at = await asyncio.to_thread(new, fd, at)
                    if rows:
                        yield rows
                now = await asyncio.to_thread(lambda: log.stat() if log.exists() else None)
                if now is not None and (not there or (now.st_dev, now.st_ino) != (was.st_dev, was.st_ino)):
                    if there:
                        at = None  # (written anew)
                    break
                await came.wait()
                came.clear()
        finally:
            loop.remove_reader(queue.fileno())
            queue.close()
            os.close(fd)


_COUNTED: dict = {}  # (the log's lines counted so far, up to where, and the bytes it ended with there)


def _record_key(st) -> tuple:
    return st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size


def _rows_in() -> tuple[int, bool]:
    """How many whole lines the log holds (under append's lock), and whether it ends with a whole one: counted once,
    then only what was appended since (the bytes it ended with checked first: a log written anew is counted again)."""
    st = LOG.stat()
    with LOG.open("rb") as r:
        size, tail = _COUNTED.get("size", 0), _COUNTED.get("tail", b"")
        if not (_COUNTED.get("path") == str(LOG) and _COUNTED.get("key") == _record_key(st)):
            _COUNTED.update(path=str(LOG), ino=st.st_ino, size=0, count=0, tail=b"")
        r.seek(_COUNTED["size"])
        added = sum(chunk.count(b"\n") for chunk in iter(lambda: r.read(1 << 20), b""))
        r.seek(max(st.st_size - 64, 0))
        tail = r.read(64)
    _COUNTED.update(size=st.st_size, key=_record_key(st), count=_COUNTED["count"] + added, tail=tail)
    return _COUNTED["count"], not tail or tail.endswith(b"\n")


def whole_path(text: str) -> Path:
    return STATE / "whole" / (hashlib.sha256(text.encode()).hexdigest()[:24] + ".txt")


def whole(text: str):
    """A file that holds exactly `text` (made once, his alone: core/state.private_file; its name comes from the text):
    the exact reference for words that are carried somewhere only in part."""
    from core.state import private_dir, private_file
    path = whole_path(text)
    private_dir(path.parent)
    try:
        same = path.read_text() == text
    except OSError:
        same = False
    if not same:
        tmp = path.with_suffix(f".{os.getpid()}.{time.monotonic_ns()}.tmp")
        with private_file(tmp, "x") as f:
            f.write(text)
        tmp.replace(path)
    return path


def prune(named: set[str]) -> None:
    """Whole-text files no carried message names, made more than WHOLE_KEPT ago, are removed (each is only a copy of
    words the log keeps; a run that was handed one has long finished)."""
    folder = STATE / "whole"
    if not folder.is_dir():
        return
    old = time.time() - WHOLE_KEPT
    for path in folder.glob("*.txt"):
        try:
            if str(path) not in named and path.stat().st_mtime < old:
                path.unlink()
        except OSError:
            continue


def excerpt(text: str, room: int) -> str:
    """Words that may be longer than `room`: whole when they fit; else their beginning and their end, around one line
    saying how many characters are not shown and where all of them are, word for word (whole())."""
    if len(text) <= room:
        return text
    room = max(room, SHOWN_AT_LEAST)
    head, tail = _until_space(text[: room * 2 // 3]), _from_space(text[len(text) - room // 3:])
    left = len(text) - len(head) - len(tail)
    return f"{head}\n[… {left:,} more characters, {EXCERPT_MARK} {whole(text)}]\n{tail}"


def _until_space(part: str) -> str:
    cut = part.rfind(" ", len(part) - 200)
    return part[:cut] if cut > 0 else part


def _from_space(part: str) -> str:
    cut = part.find(" ", 0, 200)
    return part[cut + 1:] if cut >= 0 else part


def fit(texts: list[str], room: int, first: list[int] = ()) -> list[str | None]:
    """Each text whole or as its excerpt, within `room` in all. Every one keeps at least SHOWN_AT_LEAST of itself (all
    of it when shorter); the room left goes to the ones named in `first`, in that order, then to the rest from the
    newest (the last) back, each whole when it fits, else as large an excerpt as is left. When even that floor does
    not fit them all, the oldest go (None), never one from the middle."""
    floors = [min(len(t), SHOWN_AT_LEAST) for t in texts]
    start, floor = len(texts), 0  # (the newest that fit, counted once from the newest back: a window holds hundreds)
    while start and floor + floors[start - 1] <= room:
        start -= 1
        floor += floors[start]
    given = {i: floors[i] for i in range(start, len(texts))}
    left = room - sum(given.values())
    order = [i for i in first if i in given] + [i for i in reversed(range(start, len(texts))) if i not in first]
    for i in order:
        more = min(len(texts[i]) - given[i], max(left, 0))
        given[i] += more
        left -= more
    return [None if i < start else (texts[i] if given[i] >= len(texts[i]) else excerpt(texts[i], given[i]))
            for i in range(len(texts))]


def room_for(context_tokens: int) -> int:
    """The room in characters for what a new conversation carries, for a mind whose window is `context_tokens` long: an
    eighth of it, at about four characters a token, at most RECENT_MOST."""
    return max(SHOWN_AT_LEAST, min(int(context_tokens) // 8 * 4, RECENT_MOST))


ANCHOR_ROWS = 16  # the newest messages whose latest time anchors the window (a late write's older time never does, nor her
                  # line written on a return: the talk it picks up may lie further back than the window is long)
UNASKED_ROWS = 64  # (their last words are carried, with the RECENT_SPAN before them, where at most this many messages came
                   # since: a reminder each morning of a week away never pushes the talk out that they come back to)


def _time(row: dict) -> float | None:
    try:
        return float(row.get("t"))
    except (TypeError, ValueError):
        return None  # (a time that cannot be read decides nothing: the message is kept in its place)


def _window(lines: list, room: int, withheld=frozenset()) -> list[dict]:
    """The record's messages a new conversation carries, oldest first, each with its row: those of the RECENT_SPAN
    before the latest time among the newest ANCHOR_ROWS messages, no more than their least size (fit's floor) can hold
    in `room` (the rest could not be carried). A withheld row (memory.withheld_rows) is never carried. A message older than the window is passed over, and the window ends at the
    second such message in a row: one late write between recent messages (a call's queued write keeps its event's
    time) never ends it early. The walk stays short: every message it carries adds at least one character to the
    floor, which stops at `room`, and it never passes more than one older message before a carried one."""
    times = [t for row in lines[-ANCHOR_ROWS:] if row and not row.get("opener") and (t := _time(row)) is not None]
    since = max(times) - RECENT_SPAN if times else None
    theirs = max((t for row in lines[-UNASKED_ROWS:] if row and row.get("role") == "user" and (t := _time(row)) is not None), default=None)
    if since is not None and theirs is not None and theirs < since:
        since = theirs - RECENT_SPAN
    picked, floor, older = [], 0, False
    for n in range(len(lines), 0, -1):
        row = lines[n - 1]
        if not row:
            continue
        if n in withheld:
            continue
        t = _time(row)
        if since is not None and t is not None and t < since:
            if older:
                break
            older = True
            continue
        older = False
        floor += max(1, min(len(str(row.get("text") or "")), SHOWN_AT_LEAST))
        if picked and floor > room:
            break
        picked.append({**row, "row": n})
    return picked[::-1]


def carried_from(room: int | None = None) -> int:
    """The first row a new conversation carries (recent, with this room), as the record stands: older rows are the ones
    her memory's search adds to a turn. 0 when nothing is carried. Raises life.Unreadable (withheld_rows)."""
    from core import life, memory
    window = _window(life.record_rows(), RECENT_CHARS if room is None else room, memory.withheld_rows())
    return window[0]["row"] if window else 0


def recent(room: int | None = None) -> list[dict]:
    """The messages of about the last two days (RECENT_SPAN), oldest first, each whole or as its excerpt (`whole` names
    the file with all of it), within `room` characters (the caller's, for the mind that reads them: room_for; None:
    RECENT_CHARS): every one at least its excerpt, the room left to the newest, whole; never a withheld one
    (memory.withheld_rows: the stretch of a summary that cannot be read). When older messages are not carried, a first
    note (role "system", "earlier": how many) says so and names the log that keeps them all, then the summaries of the
    conversations that ended before the first one carried (before)."""
    if not LOG.exists():
        return []
    room = RECENT_CHARS if room is None else room
    from core import life, memory  # (as they stand now, each with its row)
    lines = life.record_rows()
    try:  # (a message left out keeps its place and its row, so an undo brings it back in place)
        items = life.current_rows(_window(lines, room, memory.withheld_rows()), keep_gone=True)
    except life.Unreadable as e:  # (never the conversation as said, which may hold what the user asked to forget)
        return [{"t": time.time(), "role": "system", "text": f"(The conversation so far is not carried here: {e}.)",
                 "channel": "", "call_id": "", "earlier": len(lines)}]
    shown = fit([item["text"] for item in items], room)
    picked = []
    for item, text in zip(items, shown):
        if text is None:
            continue
        if text != item["text"]:
            item["whole"] = str(whole(item["text"]))
            item["text"] = text
        picked.append(item)
    earlier = len(lines) - len(picked)
    prune({item["whole"] for item in picked if "whole" in item})
    if earlier:
        at = picked[0]["t"] if picked else time.time()
        note = (f"Earlier conversation: {earlier:,} older messages are not carried here; every message is kept, word for "
                f"word, as it stands now, in {life.record_where()} (one JSON object per line).")
        picked[:0] = [{"t": at, "role": "system", "text": note, "channel": "", "call_id": "", "earlier": earlier},
                      *before(at, room // 8)]
    return picked


def said_last() -> list[dict]:
    """The messages of about the last two days as they stand now, oldest first, each whole, at most as many as the largest
    mind carries (RECENT_MOST): for a page that shows them, whichever mind reads on. One they asked to forget is not
    there, nor any word that it was. No copy, no excerpt, no note is written. Raises life.Unreadable."""
    from core import life, memory
    if not LOG.exists():
        return []
    return life.current_rows(_window(life.record_rows(), RECENT_MOST, memory.withheld_rows()))


SUMMARY_MARK = "A summary of an earlier conversation, written from it (not its words):"


def before(until: float, room: int) -> list[dict]:
    """The Life summaries of the conversations that ended before `until` (the first message carried), from the
    SUMMARY_DAYS before it, newest first, within `room`, each as it stands now (summary_now) and marked as a
    summary with what it was and its date (role "system", "summary": its name, the identity a conversation already
    open follows it by: summary_now). Nothing when Life or the change list cannot be read: the note before them still
    says where every message is."""
    from core import life
    root = life.life()
    try:
        until = float(until)
        since = until - SUMMARY_DAYS * 86400
    except (TypeError, ValueError):
        return []  # (the first message's time cannot be read: nothing to place them before)
    if not root or room <= 0:
        return []
    out, left = [], room
    try:
        with life.one_pass():  # (the change list and each summary read once)
            gone, found = life.skipped(life.in_force()), []
            for path in life._summaries():
                rel = str(path.relative_to(root))
                try:
                    written = path.stat().st_mtime
                except OSError:
                    continue
                if written < since or rel in gone or life.source(rel, root).get("unreadable"):
                    continue  # (written before the week began: it ended before it too)
                if since <= (ended := life._ended(path, written)) < until:
                    found.append((ended, rel, path))
            for ended, rel, path in sorted(found, reverse=True):
                text = summary_now(life.name_of(rel, root))
                body = life.whole_lines(text, left)
                head_end = text.find("\n") + 1
                if len(body) > left or len(body) - head_end < min(len(text) - head_end, SHOWN_AT_LEAST // 4):
                    break  # (too little of it left to say anything: the rest are named by the note's log)
                out.append({"t": until, "role": "system", "text": body, "channel": "", "call_id": "",
                            "summary": life.name_of(rel, root), "ended": ended})
                left -= len(body)
    except (life.Unreadable, OSError):
        return []
    return out


def summary_now(name: str) -> str:
    """A summary carried at a start (its `summary` name, life.name_of), as a conversation carries it now: marked, as it
    stands by the change list. "" when it no longer may be: forgotten whole, deleted, unreadable or written again
    (superseded). For a conversation already open to follow a forget, a correction or an edit of it: its note is
    replaced by this, or dropped when it is "". Raises life.Unreadable."""
    from core import life
    root = life.life()
    rel = life.file_named(name) if root else None
    if not rel or not (root / rel).is_file():
        return ""
    with life.one_pass():
        changes = life.in_force()
        held = life.source(rel, root)
        if rel in life.skipped(changes) or held.get("unreadable") or held.get("superseded"):
            return ""
        path = root / rel
        text = "\n".join(line for n, line in enumerate(life._now_text(path, root, changes).split("\n"), 1)
                         if line.strip() and not life.bookkeeping(rel, n, line))
        return f"{SUMMARY_MARK} {life.cite(rel, root, her=True)}.\n{text}" if text else ""


def call(call_id: str) -> list[dict]:
    """Every message of one call, in order (for its Life summary)."""
    from core import life
    return [row for row in life.current_rows(life.numbered()) if row.get("call_id") == call_id]


def since(row: int, exclude_channel: str | None = None, exclude_call: str | None = None) -> list[dict]:
    """Other conversations after this row (not this channel kind, or not this conversation's own room), retaining
    placeholders so an undo can restore them in place."""
    if not LOG.exists():
        return []
    from core import life  # (as they stand now, each with its row)
    rows = [item for item in life.numbered() if item["row"] > row
            and (exclude_channel is None or item.get("channel") != exclude_channel)
            and (exclude_call is None or item.get("call_id") != exclude_call)]
    try:
        return life.current_rows(rows, keep_gone=True)
    except life.Unreadable:
        return []  # (nothing carried over while the change list cannot be read)
