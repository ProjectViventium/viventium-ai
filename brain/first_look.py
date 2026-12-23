"""Getting to know you, when Grok is the only AI connected: one small first look, by her own Grok, with no Worker.

The other first looks (brain/acquaint.py) are a Claude or a Codex Worker's, which reads this Mac by itself. A Grok Worker
asks before most commands and nobody is there to answer, so Grok gets none. Here code picks and reads: at most MOST recent
notes and message exports of the folders macOS was answered yes for, by the same rules as the look on this Mac's own model
(core/acquaint.first_use and first_use_text: its deny list, no link followed, no file with a password in it, each file
checked again before its words count). Her Grok is sent that text once, as a question of her helpers is
(core/helpers._grok): no tool, no command, no name of a file or a folder's path. It answers in fixed fields: which note, the
day it is about, one short sentence. Code keeps only those of that form, writes the day itself, takes out links and markup, and
writes them into Insights/Learned/, never into Self/. Mail, messages and other apps stay unread, and are said so.

Each folder is looked at once: its first answer ends it for good, one allowed later is looked at by itself. A look that fails
comes again (WAITS), at most TRIES times for the same folders. Her draft of her first line starts it, in setup's first minutes
(brain/greeting.write_first), so it is mostly over before her page opens; the clock starts it else. Once a Claude or Codex
Worker or one on this Mac is set up, this look is over and theirs comes, as before.
"""
import asyncio
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import logging
import os
import re
import time

from brain import prompts
from core import acquaint, helpers, life
from core.state import call_live, private_file

PROMPT = "prompts/light/first_look"
FILE = life.FIRST_LOOK_FILE
MOST, NOTE = 12, 8192  # notes at most, and bytes of each
WAIT = 45.0  # s for Grok's answer, all asks of a look together: what code picked holds for 60 (core/acquaint: its tickets)
ASKS = 12  # asks of one look at most (one, unless its server refuses the notes: _through)
LINES, LINE = 12, 200  # lines at most (her view shows as many: life.LEARNED_LINES), and characters of one
TRIES, WAITS = 3, 60.0  # answers that failed for the same folders, and s between them
LOOK_AGAIN = 600.0  # s before folders with nothing to read are looked at again
ANSWERS = 10.0  # s: setup asks for the folders one after the other: after an answer, at most this long for the next one
LINK, MARKUP = re.compile(r"(?i)\S*(?:://|\bwww\.)\S*"), str.maketrans("", "", "[]<>`*#|_~")
SOURCES = {"document": "local-note", "message-export": "local-export"}
log = logging.getLogger("acquaint")


def _state():
    return acquaint.folder() / "first-look.json"


def _grants() -> list[str]:
    return sorted(acquaint._first_grants(None))


def alone() -> bool:
    """Whether her chat runs on her own Grok, that is there (vx sign_in found it as she started; 0: only its Worker's program
    is not), and no Worker of any other AI, nor one on this Mac, could take the look. Asks no keychain: her greeting looks
    often."""
    from brain import acquaint as routine
    from core import grok_sign_in
    from core.provider_switch import turned_off
    return (os.environ.get("QUEEN") == "xai_plan" and all(isinstance(routine.place(r), str) for r in routine.ROUTES)
            and os.environ.get("WORKER_GROK_SIGN_IN") in ("0", "1") and not turned_off(grok_sign_in.NEEDS))


def _new() -> list[str]:
    """The folders macOS was answered yes for that no look has read yet."""
    looked = acquaint._read(_state()).get("looked")
    return [name for name in _grants() if name not in (looked if isinstance(looked, list) else [])]


def setup_began(said: dict) -> None:
    """Her first draft says so as a first setup runs, with the record its app left at the start. Only a setup whose app told
    them, where it asked for the folders, that a few notes go to the AI they connect gets a look, then and for a folder
    allowed later. A Mac set up before that and updated since has no such record: nothing is ever read there."""
    held = acquaint._read(_state())
    if said.get("first_look") is True and not held.get("setup"):
        acquaint._write(_state(), {**held, "setup": True})


def _open() -> bool:
    """Whether a look is still to be done: in a setup that said so (setup_began), a folder not read yet, nothing corrected or forgotten so far (what they took back
    could else come again), and tries left for these folders. Lines of a look nothing is known of here (a Life that was
    there before) are an earlier one's: none comes."""
    root, held, new = life.life(), acquaint._read(_state()), _new()
    if not held.get("setup") or not new or root is None or not held.get("looked") and (root / life.LEARNED_FROM / FILE).exists():
        return False
    try:
        if life.in_force():
            return False
    except life.Unreadable:
        return False
    return held.get("folders") != new or int(held.get("tries") or 0) < TRIES


def _asking() -> bool:
    """Whether setup is still asking for the folders: the next one's question stands (they come one after the other, and only
    a Mac with a memory model of its own is asked for more than Documents: tools/menubar/main.swift contextFolders)."""
    given = acquaint.permissions().get("folders")
    if not os.environ.get("MEMORY_MODEL") or not isinstance(given, dict) or all(name in given for name in acquaint._FIRST_ROOTS):
        return False
    with contextlib.suppress(OSError):
        return 0 <= time.time() - (acquaint.folder() / "permissions.json").stat().st_mtime < ANSWERS
    return False


def ahead() -> bool:
    """Whether a look may still come in this setup: her Grok would take it, and a folder is new or not answered yet."""
    given = acquaint.permissions().get("folders")
    return acquaint.on() and alone() and (_open() or not given and bool(acquaint._read(_state()).get("setup")))


def reading() -> float:
    """The seconds a look going on now has left at most, 0 when none does (her first line waits for no more than this)."""
    held = acquaint._read(_state())
    went = time.time() - float(held.get("at") or 0)
    return WAIT - went if held.get("how") == "reading" and 0 <= went < WAIT and alone() else 0.0


def takes_it() -> bool:
    """Whether her Grok does the first look here, or has done it (the one on this Mac's own model then stays out)."""
    root = life.life()
    return bool(root and (root / life.LEARNED_FROM / FILE).exists()) or acquaint.on() and _open() and alone()


def due(now: float | None = None) -> bool:
    """Whether it may start now: folders just allowed at once, else WAITS (LOOK_AGAIN) after the last try."""
    held = acquaint._read(_state())
    if not acquaint.on() or call_live() or not _open() or now is None and _asking():
        return False
    wait = LOOK_AGAIN if held.get("empty") else WAITS
    return (held.get("folders") != _new() or (now or time.time()) - float(held.get("at") or 0) >= wait) and alone()


def _model() -> str:
    from settings import models
    return next((m for kind, m in helpers.routes() if kind == "xai_plan" and m), "") or models.first_mind("xai_plan")


async def _ask(notes: list[dict]) -> dict | None:
    now = dt.datetime.now().astimezone()
    said = await helpers._grok(_model(), [
        {"role": "system", "content": prompts.text(PROMPT)},
        {"role": "user", "content": json.dumps({"now": f"{now:%A %Y-%m-%d %H:%M}", "notes": notes}, ensure_ascii=False)}],
        1200, WAIT, True, True, "", False)
    return helpers.json_object(said)


def _mark(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:24]


async def _through(notes: list[dict], ask, out: list[dict]) -> list:
    """Grok's lines for these notes; the ones it will not read go into out. Its server refuses a whole request for one such
    note (403, at once), the same answer as for a refused account: an ask without any note tells the two apart, the halves
    go by themselves, and a note refused alone stays out. ASKS asks and WAIT in all; what came by then counts."""
    lines, held, waiting, count, answered, through, why = [], [], {}, 0, False, False, None
    end = time.monotonic() + WAIT

    def send(*parts) -> None:
        nonlocal count
        for part in parts:
            count += 1
            waiting[asyncio.create_task(ask(part))] = part
    send(notes)
    try:
        while waiting:
            done, _ = await asyncio.wait(waiting, timeout=max(0.0, end - time.monotonic()), return_when=asyncio.FIRST_COMPLETED)
            if not done:
                why = helpers.Unavailable("timeout")
                break
            for part, task in [(waiting.pop(task), task) for task in done]:
                try:
                    answer = task.result()
                except helpers.Unavailable as e:
                    why = e
                    if e.why == "auth" and part:
                        held.append(part)
                    continue
                if not isinstance(answer, dict) or not isinstance(answer.get("lines"), list):
                    why = helpers.Unavailable("no list came back")
                    continue
                through, answered = True, answered or bool(part)
                lines += [line for line in answer["lines"] if isinstance(line, dict) and isinstance(line.get("note"), int)
                          and line["note"] in [n["note"] for n in part]]  # (each part speaks of its own notes alone)
            first = count == 1 and held
            if first:
                send([])
            for part in held[:] if first or through else ():  # (else her account may be what is refused: no further)
                if len(part) > 1 and count + 2 <= ASKS:
                    send(part[:len(part) // 2], part[len(part) // 2:])
                elif through:
                    out += part
                else:
                    continue
                held.remove(part)
    finally:
        for task in waiting:
            task.cancel()
        await asyncio.gather(*waiting, return_exceptions=True)
    if not answered and len(out) < len(notes):
        raise why or helpers.Unavailable("unreachable")
    return lines if count == 1 else sorted(lines, key=lambda line: (not line.get("day"), line["note"]))


def _rows(answer, items: list[dict]) -> list[str]:
    """Its sentences in the typed form her view reads, each tied to the note it came from, its day written by code; one of
    another form, or with a secret in it, is left out."""
    rows, seen = [], set()
    for line in (answer.get("lines") if isinstance(answer, dict) else None) or []:
        if not isinstance(line, dict) or not isinstance(line.get("text"), str) or type(line.get("note")) is not int:
            continue
        text = " ".join(LINK.sub("", line["text"]).translate(MARKUP).split()).lstrip("-+ ")
        try:
            on = f"{dt.date.fromisoformat(line['day']):%A %-d %B %Y}: " if line.get("day") else ""
        except (TypeError, ValueError):
            continue
        if (not 1 <= line["note"] <= len(items) or not 3 <= len(text) <= LINE or not text.isprintable()
                or "source:" in text or acquaint.holds_secret(text) or (on + text).casefold() in seen):
            continue
        seen.add((on + text).casefold())
        item = items[line["note"] - 1]
        day = dt.date.fromtimestamp(min(item["mtime"], time.time()))
        rows.append(f"- {on}{text} (source: {SOURCES[item['kind']]}:{item['id']}; date: {day}; learned, not their words)\n")
        if len(rows) == LINES:
            break
    return rows


def _receipt(root, began: float, new: list[str], how: str, items: list[dict], learned: int, refused: int) -> None:
    """Its record in Life beside the other passes': the places and counts, never a word or a name of what was read."""
    from brain import acquaint as routine
    given, read = _grants(), [i["source"] for i in items]
    places = {name: f"read ({read.count(name.lower())})" if name.lower() in read else "empty" if name in new
              else "read before" if name in given else "not allowed by macOS" for name in acquaint._FIRST_ROOTS}
    places = {**places, **{k: v for k, v in routine._answered(root).items() if k == "Calendar"},
              "Mail, messages and other apps": "not read (only a Claude or a Codex Worker looks there)"}
    path = root / routine.RECEIPTS / f"{dt.datetime.now():%Y-%m-%dT%H%M%S}--acquaint--grok.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([
        "# Getting to know you, one first look by Grok", "", f"- **when:** {routine._when(began)} to {routine._when(time.time())}",
        f"- **outcome:** {how}", f"- **notes sent to Grok:** {len(items)}", f"- **lines learned:** {learned}",
        *([f"- **notes Grok would not read:** {refused}"] if refused else []), "",
        "## Places", "", *(f"- {place}: {said}" for place, said in places.items())]) + "\n")


async def start() -> str:
    """The look, by whichever of her draft and the clock comes first: never two at once."""
    with contextlib.suppress(BlockingIOError), private_file(acquaint.folder() / "first-look.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return await run() if due() else "later"
    return "later"


async def run(ask=None) -> str:
    """The look at the new folders, start to end: "work", "failed", or "later" (nothing there to read yet)."""
    from brain import first_context
    root, held, began, new = life.life(), acquaint._read(_state()), time.time(), _new()
    tries = int(held.get("tries") or 0) if held.get("folders") == new else 0
    looked = [name for name in held.get("looked") or [] if name not in new]
    refused = list(held.get("refused") or [])  # (the marks of notes Grok would not read: never sent again)

    def keep(how: str, done=False, **more) -> str:
        acquaint._write(_state(), {"setup": bool(held.get("setup")), "folders": new, "looked": looked + new * done, "tries": tries, "at": time.time(), "how": how,
                                   "ms": int((time.time() - began) * 1000), **({"refused": refused} if refused else {}), **more})
        return how
    report: dict = {}
    items, texts = [], []
    for item in acquaint.first_use(route=acquaint.GROK, granted=new, limit=MOST + 4, report=report):  # (some may be left out)
        if len(items) < MOST and item["kind"] in SOURCES and (text := acquaint.first_use_text(item, route=acquaint.GROK, max_bytes=NOTE)) \
                and _mark(text) not in refused:
            items.append(item)
            texts.append(text)
    if not items:  # (a folder macOS still asks about can outlast the look: that is not an empty one)
        return keep("later", empty=not report.get("expired"))

    def may() -> bool:
        return not call_live() and alone() and set(new) <= set(_grants())

    async def asked(part: list[dict]):  # (looked at once more right before anything is sent, each time)
        if not may():
            raise helpers.Unavailable("it was no longer wanted")
        still = [n for n in part if acquaint.first_use_text(items[n["note"] - 1], route=acquaint.GROK, max_bytes=NOTE) == n["text"]]
        return await (ask or _ask)(still) if still or not part else {"lines": []}
    if not may():
        return keep("later")
    tries += 1
    keep("reading")
    out: list[dict] = []
    try:
        lines = await _through([{"note": n + 1, "changed": f"{dt.date.fromtimestamp(i['mtime']):%A %Y-%m-%d}", "text": t}
                                for n, (i, t) in enumerate(zip(items, texts))], asked, out)
    except helpers.Unavailable as e:
        refused += [_mark(n["text"]) for n in out]
        log.info("the first look by Grok: no answer (%s)", e.why)
        return keep("failed", why=e.why)
    refused += [_mark(n["text"]) for n in out]
    if not alone() or not _open() or not set(new) <= set(_grants()):  # (Grok turned off, a folder taken back, a Worker set
        # up, something forgotten, while it read)
        return keep("failed", why="it was no longer wanted")
    rows = _rows({"lines": lines}, items)
    used = [(i, t) for i, t in zip(items, texts) if any(f":{i['id']};" in row for row in rows)]
    if rows and not first_context._publish(root, rows, used, name=FILE, route=acquaint.GROK, bytes_=NOTE,
                                           busy=lambda: False):
        return keep("failed", why="a note changed while it was read")
    keep("work", done=True, notes=len(items), learned=len(rows))
    _receipt(root, began, new, "done" if rows else "nothing in them to learn", items, len(rows), len(out))
    log.info("the first look by Grok: %d note(s), %d not read by it, %d line(s), %.1f s", len(items), len(out), len(rows),
             time.time() - began)
    return "work"
