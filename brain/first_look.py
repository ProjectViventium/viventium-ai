"""Getting to know you: a small first look by her chat, without a Worker. During setup her Claude and her ChatGPT
can do it before their Workers. Where Grok is the only AI connected it can also come later, by the clock.

A Grok Worker asks before most commands and nobody is there to answer, so Grok gets none. Here code picks and reads: at most MOST recent
notes and message exports of the folders macOS was answered yes for, by the same rules as the look on this Mac's own model
(core/acquaint.first_use and first_use_text: its deny list, no link followed, no file with a password in it, each file
checked again before its words count). Her chat is sent that text, as a question of her helpers is (on Grok, up to three of the
plan's models at once): no tool, no command, no name of a file or a folder's path. It answers in fixed fields: which note, the
day it is about, one short sentence. Code keeps only those of that form, writes the day itself, takes out links and markup, and
writes them into Insights/Learned/, never into Self/. Mail, messages and other apps stay unread, and are said so.

Each folder is looked at once: its first answer ends it for good, one allowed later is looked at by itself. A look that fails
comes again, each time later (WAITS), at most TRIES times in all for the same folders. Her draft of her first line starts it, in setup's first minutes
(brain/greeting.write_first), beside her first words. A Worker can still look further as before.

Setup starts it sooner still (vx look_at_signin), beside its other parts, in a process of its own that needs her Python alone:
the moment her account is on and the folders are answered, so what it learned is there for her first turns.
    python -m brain.first_look wait     (until both are there; 1: none is to come)
    python -m brain.first_look          (the look)
"""
import asyncio
import contextlib
import datetime as dt
import fcntl
import hashlib
import importlib.util
import json
import logging
import os
import re
import sys
import time

from brain import prompts
from core import acquaint, helpers, life
from core.state import call_live, private_file

PROMPT = "prompts/light/first_look"
FILE = life.FIRST_LOOK_FILE
MOST, NOTE = 12, 8192  # notes at most, and bytes of each
WAIT = 180.0  # s for Grok's answer, all asks of a look together: its newest model took 69 and 82 s over one full note, and
# nobody waits for it. What code picked holds longer (core/acquaint.FIRST_HOLDS).
ASKS = 12  # asks of one look at most (one, unless its server refuses the notes: _through)
LINES, LINE = 12, 200  # lines at most (her view shows as many: life.LEARNED_LINES), and characters of one
TRIES, WAITS, SLOW = 6, 60.0, 3600.0  # looks at the same folders, whatever became of them; s before the second, four times
# longer each time, and at most
OTHERS = 3  # once as many have begun, this Mac's own model may look meanwhile
FIRST_DAY = 86400.0  # s after setup began in which an account out of usage counts as not there (_out)
LOOK_AGAIN = 600.0  # s before folders with nothing to read are looked at again
ANSWERS = 10.0  # s: setup asks for the folders one after the other: after an answer, at most this long for the next one
LINK, MARKUP = re.compile(r"(?i)\S*(?:://|\bwww\.)\S*"), str.maketrans("", "", "[]<>`*#|_~")
SOURCES = {"document": "local-note", "message-export": "local-export"}
READERS = {"xai_plan": "Grok", "chatgpt_plan": "ChatGPT", "claude_plan": "Claude"}
log = logging.getLogger("acquaint")


def _state():
    return acquaint.folder() / "first-look.json"


def _grants() -> list[str]:
    return sorted(acquaint._first_grants(None))


def _out(route: str) -> bool:
    """Whether that AI's sign-in is at its usage limit until a reset still to come, with no other account of it: it is set
    up, and can read nothing now (without a known reset it may answer any minute). Its own look comes once it is back. Only
    in the first 24 hours after setup began: later, a plan out of usage never starts this look."""
    from brain import acquaint as routine
    from core import accounts
    from brain.xperfect import PROVIDER
    harness = routine.HARNESS.get(route)
    return (bool(harness) and time.time() - float(acquaint._read(_state()).get("setup") or 0) < FIRST_DAY
            and accounts.at_limit(harness) and not (accounts.states().get("added") or {}).get(PROVIDER[harness]))


def setup_plan() -> bool:
    """Whether this setup has a reader on its own plan. Only the writer can see ChatGPT's open pipe."""
    from brain import acquaint as routine
    from core import chatgpt_sign_in
    from core.provider_switch import turned_off
    if _mind() not in ("chatgpt_plan", "claude_plan") or not isinstance(routine.place(acquaint.MAC), str):
        return False
    if _mind() == "claude_plan":
        return isinstance(routine.place(acquaint.CLAUDE), tuple)
    codex = os.environ.get("WORKER_PROFILE") == routine.HARNESS[acquaint.CODEX] and isinstance(routine.place(acquaint.CODEX), tuple)
    return (codex or os.environ.get("WORKER_SIGN_IN_REQUIRED") == "1") and not turned_off(chatgpt_sign_in.NEEDS)


def alone() -> bool:
    """Her own plan at setup, or Grok alone later. Asks no keychain: her greeting looks often."""
    from brain import acquaint as routine
    from core import grok_sign_in
    from core.provider_switch import turned_off
    if _mind() != "xai_plan":
        return setup_plan() and (_there() or _sent)
    if not all(isinstance(routine.place(r), str) or _out(r) for r in routine.ROUTES):
        return False
    return os.environ.get("WORKER_GROK_SIGN_IN") in ("0", "1") and not turned_off(grok_sign_in.NEEDS)


def _mind() -> str:
    return mind if (mind := os.environ.get("QUEEN", "")) in READERS else ""


_sent = False  # this look's notes went to her chat with the person there: what comes back is kept, though setup's window closed since


def _there() -> bool:
    """A ChatGPT plan is asked only with the person there. Of the three that start a look only the writer of her first line
    holds the setup window's open pipe (vx draft_first_greeting): to the clock and to vx first-look none is due, and no
    try is spent."""
    if _mind() == "claude_plan":
        from brain import first_context
        return first_context._setup_running()
    from settings.probe import live_setup
    return live_setup()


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
        acquaint._write(_state(), {**held, "setup": time.time()})


def _wanted() -> bool:
    """Whether what a look finds may be kept: in a setup that said so (setup_began), a folder not read yet, nothing
    corrected or forgotten so far (what they took back could else come again). Lines of a look nothing is known of here (a
    Life that was there before) are an earlier one's: none comes."""
    root, held, new = life.life(), acquaint._read(_state()), _new()
    if not held.get("setup") or not new or root is None or not held.get("looked") and (root / life.LEARNED_FROM / FILE).exists():
        return False
    try:
        return not life.in_force()
    except life.Unreadable:
        return False


def _tried() -> int:
    """How many looks at the folders that are new now have begun."""
    held = acquaint._read(_state())
    return int(held.get("tries") or 0) if held.get("folders") == _new() else 0


def _open() -> bool:
    """Whether a look is still to begin: what it finds would be kept, and these folders have one left."""
    return _wanted() and _tried() < TRIES


def _asking() -> bool:
    """Whether setup is still asking for the folders: the next one's question stands (they come one after the other, on
    every Mac: tools/menubar/main.swift contextFolders)."""
    given = acquaint.permissions().get("folders")
    if not isinstance(given, dict) or all(name in given for name in acquaint._FIRST_ROOTS):
        return False
    with contextlib.suppress(OSError):
        return 0 <= time.time() - (acquaint.folder() / "permissions.json").stat().st_mtime < ANSWERS
    return False


def ahead() -> bool:
    """Folder answers come one by one. Stay beside setup for those plans that cannot look later."""
    given = acquaint.permissions().get("folders")
    return acquaint.on() and alone() and (_mind() != "xai_plan" or _open() or not given and bool(acquaint._read(_state()).get("setup")))


def reading() -> float:
    """The seconds a look going on now has left at most, 0 when none does."""
    held = acquaint._read(_state())
    went = time.time() - float(held.get("at") or 0)
    return WAIT - went if held.get("how") == "reading" and 0 <= went < WAIT and alone() else 0.0


def takes_it() -> bool:
    """Whether her chat does the first look here, or has done it (the one on this Mac's own model then stays out)."""
    root = life.life()
    return bool(root and (root / life.LEARNED_FROM / FILE).exists()) or (
        acquaint.on() and _open() and _tried() < OTHERS and alone())


def due(now: float | None = None) -> bool:
    """Whether it may start now: folders just allowed at once, else some time after the last one (WAITS, LOOK_AGAIN)."""
    held = acquaint._read(_state())
    if not acquaint.on() or call_live() or not _open() or now is None and (_asking() or reading()):
        return False
    wait = LOOK_AGAIN if held.get("empty") else min(SLOW, WAITS * 4 ** max(0, _tried() - 1))
    return (held.get("folders") != _new() or (now or time.time()) - float(held.get("at") or 0) >= wait) and alone()


def _models() -> list[str]:
    """Her quick helper's model on this plan, then the others the plan offers for her chat, three in all (Grok's newest took
    over a minute; Claude and ChatGPT are asked one)."""
    from settings import catalog, models
    if (mind := _mind()) != "xai_plan":
        return [models.first_mind(mind)]
    mine = next((m for kind, m in helpers.routes() if kind == "xai_plan" and m), "") or models.first_mind("xai_plan")
    rows = (o["env"] for o in catalog.PARTS["mind"]["options"] if o["where"] == "plan")
    return list(dict.fromkeys([mine, *(env["QUEEN_MODEL"] for env in rows if env["QUEEN"] == "xai_plan" and env.get("QUEEN_MODEL"))]))[:3]


async def _ask(notes: list[dict], whole: bool = True) -> dict | None:
    """The plan's models side by side, and the first answer with a line that can be kept counts: over one full note the
    newest thought 69 and 82 s, the two before it 12 and 19 s, with the same facts. One that fails, or brings no such line,
    leaves it to the others: "nothing in them" is the answer only when none brought one. A refusal of the words (auth:
    _through) is what counts when none answered. whole False (a part, asked beside others): only the first and the last."""
    given = [n["note"] for n in notes]
    kept = [{"kind": "document", "id": "-", "mtime": 0}] * max(given, default=0)
    now = dt.datetime.now().astimezone()
    messages = [{"role": "system", "content": prompts.text(PROMPT)},
                {"role": "user", "content": json.dumps({"now": f"{now:%A %Y-%m-%d %H:%M}", "notes": notes}, ensure_ascii=False)}]
    asks = [asyncio.create_task(_one(model, messages))
            for model in (_models() if whole else dict.fromkeys((_models()[0], _models()[-1])))]
    why = nothing = odd = None
    try:
        for ask in asyncio.as_completed(asks):
            try:
                answer = helpers.json_object(await ask)
            except helpers.Unavailable as e:
                why = e if why is None or e.why == "auth" else why
                continue
            if not isinstance(answer, dict) or not isinstance(answer.get("lines"), list):
                odd = answer
            elif not notes or any(line.get("note") in given and _rows({"lines": [line]}, kept)  # (without a note it is only
                                  for line in answer["lines"] if isinstance(line, dict)):  # asked whether it answers: _through)
                return answer
            else:
                nothing = answer
    finally:
        for ask in asks:
            ask.cancel()
        await asyncio.gather(*asks, return_exceptions=True)
    if nothing is None and odd is None and why:
        raise why
    return nothing or odd


async def _one(model: str, messages: list[dict]) -> str:
    if _mind() == "claude_plan":
        return await helpers._claude_plan(model, messages, 1200, WAIT, True, True, "")
    if _mind() != "chatgpt_plan":
        return await helpers._grok(model, messages, 1200, WAIT, True, True, "", False)
    from core import chatgpt_authorization as auth
    look = auth.Purpose.FIRST_LOOK
    with auth.use(await asyncio.to_thread(auth.capture, look, attended=_there())):  # (looked at for each ask)
        return await helpers._chatgpt(model, messages, 1200, WAIT, True, True, "", look)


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
    given, read, who = _grants(), [i["source"] for i in items], READERS[_mind()]
    places = {name: f"read ({read.count(name.lower())})" if name.lower() in read else "empty" if name in new
              else "read before" if name in given else "not allowed by macOS" for name in acquaint._FIRST_ROOTS}
    places = {**places, **{k: v for k, v in routine._answered(root).items() if k == "Calendar"},
              "Mail, messages and other apps": "not read (only a Claude or a Codex Worker looks there)"}
    path = root / routine.RECEIPTS / f"{dt.datetime.now():%Y-%m-%dT%H%M%S}--setup--acquaint--{who.lower()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([
        f"# Getting to know you, one first look by {who}", "", f"- **when:** {routine._when(began)} to {routine._when(time.time())}",
        f"- **outcome:** {how}", f"- **notes sent to {who}:** {len(items)}", f"- **lines learned:** {learned}",
        *([f"- **notes {who} would not read:** {refused}"] if refused else []), "",
        "## Places", "", *(f"- {place}: {said}" for place, said in places.items())]) + "\n")


async def start() -> str:
    """The look, by whichever of her draft and the clock comes first: never two at once."""
    global _sent
    with contextlib.suppress(BlockingIOError), private_file(acquaint.folder() / "first-look.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            return await run() if due() else "later"
        finally:
            _sent = False
    return "later"


async def run(ask=None) -> str:
    """The look at the new folders, start to end: "work", "failed", or "later" (nothing there to read yet)."""
    from brain import first_context
    root, held, began, new = life.life(), acquaint._read(_state()), time.time(), _new()
    tries = _tried()
    looked = [name for name in held.get("looked") or [] if name not in new]
    refused = list(held.get("refused") or [])  # (the marks of notes Grok would not read: never sent again)

    numbers = held.get("numbers") or []

    def keep(how: str, done=False, **more) -> str:
        acquaint._write(_state(), {"setup": held.get("setup") or 0, "folders": new, "looked": looked + new * done,
                                   "tries": tries, "numbers": numbers,
                                   "at": time.time(), "how": how, "ms": int((time.time() - began) * 1000),
                                   **({"refused": refused} if refused else {}), **more})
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

    def check() -> None:
        if not may() or _mind() != "xai_plan" and not _there():
            raise helpers.Unavailable("it was no longer wanted")

    def current(note: dict) -> bool:
        # One more full check if the short read deadline passed. Never use the old excerpt on its own.
        for _ in range(2):
            check()
            if text := acquaint.first_use_text(items[note["note"] - 1], route=acquaint.GROK, max_bytes=NOTE):
                return text == note["text"]
        return False

    def covered(group):
        return numbers + [report["numbers"][item["id"]] for item in group]

    sent, read = [], set()

    async def asked(part: list[dict]):
        global _sent
        whole = len(part) == len(items)
        if part:
            # _through splits this same list on refusal and checks the answer against it.
            part[:] = [n for n in part if current(n)]
            if not part:
                raise helpers.Unavailable("the notes were no longer readable")
        check()
        if whole:
            sent.extend(items[n["note"] - 1] for n in part)
            keep("reading", numbers=covered(sent))
        _sent = True
        answer = await (ask(part) if ask else _ask(part, whole))
        if isinstance(answer, dict) and isinstance(answer.get("lines"), list):
            read.update(n["note"] for n in part)
        return answer
    if not may():
        return keep("later")
    tries += 1
    out: list[dict] = []
    try:
        lines = await _through([{"note": n + 1, "changed": f"{dt.date.fromtimestamp(i['mtime']):%A %Y-%m-%d}", "text": t}
                                for n, (i, t) in enumerate(zip(items, texts))], asked, out)
    except helpers.Unavailable as e:
        refused += [_mark(n["text"]) for n in out]
        log.info("the first look by %s: no answer (%s)", READERS[_mind()], e.why)
        return keep("failed", why=e.why)
    refused += [_mark(n["text"]) for n in out]
    if not alone() or not _wanted() or not set(new) <= set(_grants()):  # (Grok turned off, a folder taken back, a Worker set
        # up, something forgotten, while it read)
        return keep("failed", why="it was no longer wanted")
    read.update(n["note"] for n in out)
    if not read:
        return keep("later")
    rows = _rows({"lines": lines}, items)
    used = [(i, t) for i, t in zip(items, texts) if any(f":{i['id']};" in row for row in rows)]
    if rows and not first_context._publish(root, rows, used, name=FILE, route=acquaint.GROK, bytes_=NOTE,
                                           busy=lambda: False):
        return keep("failed", why="a note changed while it was read")
    done = [item for n, item in enumerate(items, 1) if n in read]
    keep("work", done=True, numbers=covered(done), notes=len(done), learned=len(rows))
    _receipt(root, began, new, "done" if rows else "nothing in them to learn", sent, len(rows), len(out))
    log.info("the first look by %s: %d note(s), %d not read by it, %d line(s), %.1f s", READERS[_mind()], len(sent), len(out),
             len(rows), time.time() - began)
    return "work"


PARTS = "openai", "httpx2"  # what core/helpers._grok asks with: a first start may still be fetching them


def _setup():
    """The record its app left while the first setup runs, None once it is over."""
    from core.state import logs
    with contextlib.suppress(OSError, ValueError):
        if not (logs() / ".first-ready").exists():
            said = json.loads((logs() / ".first-conversation-pending").read_text())
            return said if isinstance(said, dict) else None
    return None


def _answered() -> bool:
    """Whether nothing is left to wait for: every folder macOS allowed was looked at, or all were a no."""
    given, looked = acquaint.permissions().get("folders"), acquaint._read(_state()).get("looked")
    return (isinstance(given, dict) and not _new() and not _asking()
            and (bool(looked) or all(name in given for name in acquaint._FIRST_ROOTS)))


def _resume() -> None:
    """A look that was ended while it read (its lock is free) comes again at once; it was one of TRIES."""
    with contextlib.suppress(BlockingIOError), private_file(acquaint.folder() / "first-look.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held = acquaint._read(_state())
        if held.get("how") == "reading":
            acquaint._write(_state(), {**held, "how": "ended", "at": 0})


def main(wait: bool) -> int:
    from core import grok_sign_in
    while wait and _setup() and not _answered():
        if _new() and not _asking() and all(map(importlib.util.find_spec, PARTS)) and grok_sign_in.presence():
            return 0
        time.sleep(1)
    if wait or not (said := _setup()):
        return 1
    setup_began(said)
    _resume()
    while _setup() and ahead():
        if due():
            asyncio.run(start())
        time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] == ["wait"]))
