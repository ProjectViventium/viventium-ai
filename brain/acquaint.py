"""Getting to know you (Acquaint), part 2: the routine. In the background, a Worker reads the person's own stored
conversations with their other AI apps, listed for it by core/acquaint.py (ids, times, sizes, never content), and
writes into their Life folder one summary per conversation (Memory/Conversations/) and what it learned about them
(Insights/Learned/), never into Self/. Its words: brain/prompts/light/acquaint.md (the Prompts page).

Always on, with no switch (installing her is the yes, so it has no switch), for every install;
only ACQUAINT=off (a test run's own) holds it, and nothing else here changes then. On Hybrid its first pass starts during setup, at the clock's
first look once her Workers are up, and reads its route's newest few (FIRST_BATCH), so her first turns can know what it
found. Nothing waits for it: her first line needs nothing learned (brain/greeting.py).

Who reads what: each pass is one route, and a route is one provider. Claude's histories go to a Claude
Worker, Codex's and ChatGPT's to a Codex Worker (each already holds them), Grok's and everything else to the Worker on
this Mac; on the Local profile, everything runs on this Mac. A source whose Worker is not there is said "unavailable",
never sent to another provider: no route down, no fallback. Where Grok is the only AI connected there is no such Worker
at all: her own Grok then does one small first look, on notes code picked, with no tool (brain/first_look.py).

Its budget: a share of a week's plan per online route (ACQUAINT_WEEK_TOKENS, counted from the usage xPerfect
reports for each run, a re-read from the cache at a tenth: _used), at most a fifth of it a day; it stops at the first limit (the day's or the week's share, or a
rate limit or quota, which holds that route until the next day). Never during a call or a live conversation (their last
words, or the record's last change, less than QUIET ago), never beside their own work on that place, never while Sleep
or Dreaming runs. A conversation still being written (changed in the last ten minutes) waits alone; every other one
is read meanwhile, a never-read one before one that was read and has grown since. On this Mac's
model it is the lowest of all: smaller passes, and it gives this Mac back at once for a call or a live turn.

The run is the night routines' journal (brain/night.py), one routine of its own, "acquaint", in its own folder
(state/core/night/acquaint/): a claim held by its process; the attempt (route, place, its xPerfect, Worker and run id,
the items it was given) kept before the run, through think(owned=True) (xPerfect unchanged), followed again by its run
id after a restart; its outcome kept first, then each finishing step once (what it wrote, checked; the cursor; the
budget; its receipt in Life's 99_System/night-runs/; its history line), resumed after a crash, never run again.

What its Worker reads: before it starts, code writes for each conversation of its batch a plain text of its words beside
its list (core/acquaint.said: who spoke, when, and the words; no tool output, picture, system or meta line, side
chain), in the pass's own private folder, gone with it; the Worker reads that text whole and opens the original only
for something it needs. A batch is measured by these texts (BATCH); a conversation with no words of a person in it is
marked read by code with that reason and costs no pass; one too large for a pass is shortened, or read in parts.

What code checks after each run, before anything counts as read, looking only at its two places and Self/ (never the
rest of Life: a scan of all of it before and after takes long on a large Life, and threw a whole pass away for files
another program changed): what it named is only in Memory/Conversations/ and Insights/Learned/ (a Self/ file it
named is put back as it was, a new one set aside, and the run fails; one named anywhere else fails it); each summary it
names is in Light's own form (its head names the item, and its nine sections are there). A change it did not name, in
Self/ or its two places, cannot be told from somebody else's: it is one line in the receipt, left as it is, and costs
the pass nothing. Only items that pass are marked read; the rest are read again next time.

    python -m brain.acquaint run        (started by the clock's upkeep when it is on and due)
"""
import asyncio
import ctypes
import datetime as dt
import errno
import filecmp
import hashlib
import logging
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from brain import earlier, night
from core import acquaint, clock, schedules
from core.state import call_live, log_file, private_dir, private_file

ROOT = Path(__file__).resolve().parents[1]
ID = "acquaint"
NAME = "Getting to know you"
PROMPT = "prompts/light/acquaint"
FIRST_PROMPT = "prompts/light/acquaint_first"  # (the first look on a Mac, first_look)
WAIT = float(os.environ.get("ACQUAINT_WAIT") or 45 * 60)  # s one pass may take at most
QUIET = 5 * 60  # s since the conversation last moved: a live turn is never shared with it
LOOK = 10.0  # s between two looks for a call or a live turn while a pass goes on
WEEK = int(os.environ.get("ACQUAINT_WEEK_TOKENS") or 15_000_000)  # tokens a week per online route
DAY_PART = 5  # a day's share of the week: at most a fifth of it
LOCAL_PASSES = 6  # passes a day on this Mac's model
BATCH = {"online": (25, acquaint.ROOM), "local": (3, acquaint.ROOM)}  # conversations and bytes of words a pass reads
FIRST_BATCH = (3, acquaint.ROOM)  # the first pass beside setup: its route's newest few, so it learns while setup ends
PLACES = ("Memory/Conversations/", "Insights/Learned/")  # the only places it may write in Life
FLOOR = 30 * 10 ** 9  # bytes this Mac keeps free: no pass starts that could leave less (a large copy could otherwise fill the disk)
SMALL = 1024 ** 2  # bytes: a small text file of Self is known by its content, any other by its size and time
NO_PERSON = "no words of a person in it (read by code)"
SAME_READ = 64 * 1024 ** 2  # bytes: a file whose time alone moved is read against its copy up to this size
SPARE_COPY = 256 * 1024 ** 2  # bytes of small files copied in all where Self cannot be cloned (another disk)
RECEIPTS = "99_System/night-runs"
LEARNED = PLACES[1].rstrip("/")  # kept apart as it was before each pass, and what a pass changed there after it
LEFT_MOST = 40  # files changed while a pass whose Worker stopped ran, kept for the next pass (its items' first)
HARNESS = {acquaint.CLAUDE: "claude-code", acquaint.CODEX: "codex-cli"}
PROVIDER = {acquaint.CLAUDE: "Claude", acquaint.CODEX: "Codex", acquaint.MAC: "this Mac"}
ROUTES = (acquaint.CLAUDE, acquaint.CODEX, acquaint.MAC)
READ = "Read:"
LOOKED = "Looked:"  # (a place it looked in by itself, outside its list, and one of three answers)
ROLE = ("Viventium's Getting to know you: it reads the person's own stored conversations with their other AI apps, the "
        "files listed for it and nothing else, and writes conversation summaries and what it learned into their Life "
        "folder by small edits, never into Self/; it changes nothing else and sends no message to anyone")
FIRST_ROLE = ("Viventium's Getting to know you: it reads the person's own stored conversations with their other AI apps that "
              "are listed for it, looks further by itself in what this Mac lets it read (messages, mail, files, other "
              "apps), and writes conversation summaries and what it learned into their Life folder by small edits, never into "
              "Self/; it changes nothing else and sends no message to anyone")
log = logging.getLogger("acquaint")


def on() -> bool:
    """Whether it may run at all (always, but in a test run with ACQUAINT=off): core/acquaint.on, which her view reads too."""
    return acquaint.on()


def folder() -> Path:
    return night.folder(ID)


def _read(path: Path) -> dict:
    return night._read(path)


def _write(path: Path, data: dict) -> None:
    night._write(path, data)


def _today() -> str:
    return dt.date.today().isoformat()


# -- where each route runs --

def place(route: str, env=None) -> tuple[bool, str] | str:
    """Where a route's pass runs, as (on this Mac's own xPerfect of a mix, its harness), or why it cannot: never on
    another provider's Worker."""
    from brain import xperfect
    env = env if env is not None else os.environ
    if env.get("WORKERS", "local") == "local":  # (the Local profile: everything on this Mac)
        return False, env.get("WORKER_PROFILE", "claude-code")
    if route == acquaint.MAC:
        if xperfect.mixed():
            return True, env.get("WORKERS_LOCAL_PROFILE", "claude-code")
        return "no Worker runs on this Mac"
    harness = HARNESS[route]
    if harness not in xperfect.harnesses() or harness in xperfect.turned_off():
        return f"no {PROVIDER[route]} Worker is set up"
    return False, harness


# -- its budget --

def _budget() -> dict:
    return _read(acquaint.folder() / "budget.json")


def spent(route: str, days: int = 1, now: dt.date | None = None) -> int:
    """Tokens that route's passes used over the last `days` days, as xPerfect reported them."""
    now = now or dt.date.today()
    kept = _budget().get("days", {})
    return sum(int((kept.get((now - dt.timedelta(days=n)).isoformat()) or {}).get(route) or 0) for n in range(days))


def _passes(route: str) -> int:
    return int((_budget().get("passes", {}).get(_today()) or {}).get(route) or 0)


def over(route: str, local: bool) -> str:
    """Why that route's budget lets no pass now ("" when it does): a limit met today, the day's or the week's share,
    or (on this Mac's model) the day's passes."""
    kept = _budget()
    if (kept.get("limited") or {}).get(route) == _today():
        return f"{PROVIDER[route]} said its limit was reached today"
    if night.on_this_mac(local):
        return "its passes for today are done" if _passes(route) >= LOCAL_PASSES else ""
    if spent(route, 7) >= WEEK:
        return "its share of this week is used"
    if spent(route, 1) >= WEEK // DAY_PART:
        return "its share of today is used"
    return ""


CACHED = 10  # a token re-read from the cache counts as a tenth of a new one, as both providers price it


def _tokens(usage: dict) -> tuple[int, int]:
    """A run's tokens as (new, re-read from the cache), from xPerfect's four disjoint counts (its input never includes
    the cached part); (total_tokens, 0) when a harness gives nothing else."""
    usage = usage or {}
    new = sum(int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
    reread = int(usage.get("cache_read_input_tokens") or 0)
    return (new, reread) if new or reread else (int(usage.get("total_tokens") or 0), 0)


def _used(usage: dict) -> int:
    """What a run counts against its route's budget, the same on every route: what is new in full, what was re-read
    from the cache at a tenth (counting re-reads in full made a run look several times its size)."""
    new, reread = _tokens(usage)
    return new + reread // CACHED


UNREPORTED = max(1, WEEK // DAY_PART // 8)  # tokens a pass that reported none is counted at: 8 of them meet a day's cap


def _at_the_door(outcome: dict | None) -> bool:
    """Whether its provider refused a run before its model did anything, by its typed status alone: failed, with a
    class of xperfect.ROUTE_DOWN (its 403, a limit, a sign-in), and no tokens reported."""
    from brain import xperfect
    return bool(outcome) and outcome.get("state") == "failed" and outcome.get("failure_class") in xperfect.ROUTE_DOWN \
        and not _used(outcome.get("usage") or {})


def _count(route: str, usage: dict, limited: bool, refused: bool = False) -> None:
    """What a pass used, kept by day and route (a pass that reported no usage, as xPerfect gives a missing count 0, is
    counted at UNREPORTED: the caps never rest on every harness reporting; one its provider refused before its model did
    anything, _at_the_door, counts none); a limit holds that route for the rest of the day. Every pass that ran is
    counted, a stopped or failed one too."""
    kept, day = _budget(), _today()
    today = kept.setdefault("days", {}).setdefault(day, {})
    today[route] = int(today.get(route) or 0) + (0 if refused else _used(usage) or UNREPORTED)
    passes = kept.setdefault("passes", {}).setdefault(day, {})
    passes[route] = int(passes.get(route) or 0) + 1
    if limited:
        kept.setdefault("limited", {})[route] = day
    cutoff = (dt.date.today() - dt.timedelta(days=14)).isoformat()
    for part in ("days", "passes"):
        kept[part] = {d: v for d, v in kept[part].items() if d >= cutoff}
    _write(acquaint.folder() / "budget.json", kept)


# -- when it may run --

def _live_turn(now: float | None = None) -> bool:
    """A conversation is going on: the record moved less than QUIET ago (any channel), or a call is on."""
    from core import relationship
    now = now or time.time()
    if call_live():
        return True
    try:
        return now - relationship.LOG.stat().st_mtime < QUIET
    except OSError:
        return False


def setup_begun() -> bool:
    """Setup has begun her first conversation (.first-conversation-pending, kept by the menu bar app while its setup
    window runs) or marked it ready (.first-ready)."""
    from core import state
    return any((state.logs() / name).exists() for name in (".first-ready", ".first-conversation-pending"))


def first_pass() -> bool:
    """The first pass on Hybrid, started during setup once her Workers are up (what it learns
    is in her first turns once it is there) or at .first-ready: it reads in the background while setup ends and the first greeting plays, on an
    online Worker that shares nothing with her voice. Only that one pass; every later pass keeps away from a call and a
    live turn. On the Local profile there is none: its Worker would share this Mac's model with her voice."""
    return (FIRST_DURING_GREETING and os.environ.get("WORKERS", "local") != "local"
            and setup_begun() and _none_ended())


def _looked() -> bool:
    """A Worker has read something here. What code alone marked read (_gather, NO_PERSON) is no look: a program's own
    runs, the newest talks on many a new Mac, would else take the first look away before its Worker starts."""
    return any(not str(r.get("why") or "").endswith(NO_PERSON) for r in acquaint.cursor().values())


def _none_ended() -> bool:
    """No pass has ended on this Mac yet: nothing read, none in its budget (kept for good) nor in the run log (which
    rolls over)."""
    return not _looked() and not _budget().get("last") and not any(r["id"] == ID for r in schedules._load("runs"))


def _first_tries() -> int:
    """How many tries of the first look are gone, listed items or none (TRIES: over, also when it did its work). An
    earlier build counted only the ones with nothing listed ('alone'): its count goes on, so nobody is looked at twice."""
    kept = _budget()
    return int(kept.get("first" if "first" in kept else "alone") or 0)


def first_look(items: list[dict]) -> bool:
    """Whether this pass is the first look on this Mac, whose Worker also looks further by itself (FIRST_PROMPT): nothing
    was ever read here, and none has done its work yet; one cut short comes again, TRIES tries in all (_first_tries).
    Every other pass reads its list and nothing else (PROMPT)."""
    return not _looked() and (not items or _first_tries() < acquaint.TRIES)


FIRST_DURING_GREETING = True  # (False makes the first pass wait too)


def _first(local: bool) -> bool:
    """Whether a pass on that place is the first pass beside the greeting: only on an online Worker. A pass on this
    Mac's model (a Worker on this Mac on Hybrid) shares the model with her voice, so it waits for a call and a moving
    conversation, and is watched, as every later pass is."""
    return first_pass() and not night.on_this_mac(local)


def not_now() -> str:
    """Why no pass may start now, whatever the route ("" when one may)."""
    from core import life
    if not on():
        return "it is off"
    if not life.life():
        return "there is no Life folder on this Mac"
    if not first_pass():
        if night.call_active():
            return "a call is on"
        if _live_turn():
            return "a conversation is going on"
    else:
        from brain import first_context, first_look
        if (first_context._setup_running() and first_look.setup_plan() and (new := first_look._new())
                and acquaint._read(first_look._state()).get("folders") != new):
            return "setup is choosing its first notes"
    for routine in night.NIGHT:
        if night._holds(routine):
            return f"{night.NAMES[routine]} is running"
    return ""


def _busy(local: bool, harness: str, first: bool) -> str:
    """night._busy (a call is on, or their work runs or waits on that place); for the first pass on Hybrid, their work
    alone (first_pass: it reads beside the first greeting)."""
    if not first:
        return night._busy(local, harness)
    from brain import xperfect
    from core import jobs
    lead = os.environ.get("WORKER_PROFILE", "")
    if any(night._working(j) and (xperfect.on_this_mac(j) if local else (j.get("harness") or lead) == harness
                                  or not xperfect.mixed()) for j in jobs.open_jobs()):
        return "your work is running"
    return ""


def _looks_alone() -> bool:
    """No pass has done its work yet: a person with nothing stored in another AI app still gets one, with an empty list,
    whose Worker looks for itself (messages, mail, files, other apps). At most TRIES tries, then only what is
    listed starts a pass, as before. Kept with the budget, which never rolls over as the run log does (_finish)."""
    return not _looked() and _first_tries() < acquaint.TRIES


def pick(sources: list[dict], now: float | None = None) -> tuple[str, tuple, list[dict], dict]:
    """The route this pass takes and what it may read, in order: (route, (local, harness), its items due, why each
    other route waits); _gather makes the batch. Routes take turns: the one whose pass came longest ago first. With
    nothing listed to read anywhere, the first pass still goes to one of them, its list empty (_looks_alone).
    ("", (), [], whys) when none may."""
    now = now or time.time()
    due = acquaint.due(sources, now=now)
    kept = _budget()
    last, held = kept.get("last", {}), kept.get("held", {})
    whys, alone = {}, not due and _looks_alone()
    for route in sorted(ROUTES, key=lambda r: float(last.get(r) or 0)):
        items = [i for i in due if i["route"] == route]
        if not items and not alone:
            continue
        if float((held.get(route) or {}).get("until") or 0) > now:  # (its Worker could not start: its turn is over)
            whys[route] = held[route].get("why") or "its Worker could not start"
            continue
        where = place(route)
        if isinstance(where, str):
            whys[route] = where
            continue
        local, harness = where
        first = _first(local)
        why = (over(route, local) or _busy(local, harness, first)
               or ("a conversation is going on" if not first and _live_turn() else ""))
        if why:
            whys[route] = why
            continue
        return route, (local, harness), items, whys
    return "", (), [], whys


def _most(local: bool) -> tuple[int, int]:
    """How many conversations, and how many bytes of their words, one pass on that place reads at most."""
    return FIRST_BATCH if _first(local) else BATCH["local" if night.on_this_mac(local) else "online"]


def _gather(items: list[dict], occurrence: str, most: int, room: int) -> tuple[list[dict], int]:
    """What a pass reads, by words, and how many it marked read: for each conversation in turn, a plain text of its
    words in the pass's own folder (words-<occurrence>, 0600), until `most` of them or the room is full; one read in
    part goes on at its next part. A conversation with no words of a person is marked read here, with that reason, and
    costs no pass; one of no shape known here, or that cannot be read now, is given with its original alone, as before;
    a compressed one that cannot be read now (no node that reads zstd) waits, never given whole."""
    read, out, used, none = acquaint.cursor(), [], 0, {}
    place = folder() / f"words-{occurrence}"
    for item in items:
        if len(out) >= most:
            break
        try:
            got = acquaint.said(item)
        except OSError as e:
            if item.get("zst"):
                log.warning("a compressed chat cannot be read now (%s): it waits", type(e).__name__)
                continue
            got = None
        if got is not None and not acquaint.has_person(got):
            why = f"begun by {got['by']}: " + NO_PERSON if got.get("by") else NO_PERSON
            none[item["id"]] = {"size": item["size"], "mtime": item["mtime"], "summary": "", "why": why,
                                "read_at": time.time(), **({"zst": True} if item.get("zst") else {})}
            continue
        given = {**item, "text": "", "words": min(item["size"], room)}
        if got is not None:
            was = read.get(item["id"]) or {}
            parts = acquaint.fit(got, room)
            part = int(was.get("part") or 0) if int(was.get("part") or 0) < int(was.get("parts") or 0) else 0
            part = min(part, len(parts) - 1)
            text = acquaint.words_text(item, got, parts, part, summary=was.get("summary") or "")
            given["words"] = len(text.encode())
            if len(parts) > 1:
                given.update(part=part + 1, parts=len(parts))
        if out and used + given["words"] > room:
            break
        if got is not None:
            private_dir(place)
            given["text"] = str(place / f"{len(out) + 1:02d}.txt")
            with private_file(Path(given["text"]), "w") as f:
                f.write(text)
        out.append(given)
        used += given["words"]
    if none:
        acquaint.keep_read(none)
    return out, len(none)


def not_started(e: Exception) -> str:
    """Why a route's Worker could not start, in plain words, as the night says it (brain/night.py): its own words, not
    only its kind's name (xPerfect's refusal says which account to reconnect)."""
    kind = type(e).__name__
    if kind == "PlaceBusy":
        return ("no Worker free now" + (f": {e.reason}" if getattr(e, "reason", "") else "")
                + (f" ({getattr(e, 'capacity_class', '')})" if getattr(e, "capacity_class", "") else ""))
    if kind in ("Unreachable", "ConnectError", "ConnectionError", "ReadTimeout", "RemoteProtocolError"):
        return "xPerfect cannot be reached"
    return f"its Worker could not start ({str(e)[:160] or kind})"


def hold(route: str, why: str, now: float, until: float = 0.0, away: bool = False) -> None:
    """A route whose Worker could not start sits out its turn until LOOK_AGAIN has passed (or until, when every
    account it may use rests: the first one's end), its reason kept for the status and the receipt; its next finished
    pass lets it go (_finish). away: the first look found no xPerfect: it sits out only this pass (_answers)."""
    kept = _budget()
    kept.setdefault("held", {})[route] = {"until": now if away else max(now + LOOK_AGAIN, until), "why": why, "away": away}
    _write(acquaint.folder() / "budget.json", kept)


# -- what the Worker is told --

def _when(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def batch_text(route: str, items: list[dict], context: list[dict], left: dict | None = None) -> str:
    """The pass's own list, made by code: one line per item (its id, the text of its words or none, its original's full
    path, size, last change, kind), and for Claude, the Claude app's own list of sessions and its tombstones as context.
    Only this route's items. Then what changed in Life while a pass whose Worker stopped ran (_left_by_stopped)."""
    lines = [f"What to read this time: {len(items)} item(s), each read by you and nobody else.",
             "One line each, its parts split by a bar: its id, the plain text of its words made by code (none when "
             "there is none), its original file's full path, its size in bytes, when it last changed, its kind.", ""]
    lines += [f"{i['id']} | {i.get('text') or 'none'} | {i['path']} | {i['size']} | {_when(i['mtime'])} | {i['kind']}"
              for i in items]
    if context:
        lines += ["", "Context only (the app's own list of its sessions; a tombstone, deleted_…, is a session the "
                      "person deleted: never summarize one it names):"]
        lines += [f"{i['id']} | none | {i['path']} | {i['size']} | {_when(i['mtime'])} | {i['kind']}" for i in context]
    if left:
        lines += ["", "Changed in the Life folder while a pass before this one ran, whose Worker stopped before "
                      "it handed back its list (by that Worker or by anyone), as they are now: one line each, its "
                      "path in the Life folder and the item its summary head names (none when it names none)."]
        lines += [f"{rel} | {v.get('item') or 'none'}" for rel, v in sorted(left.items())]
    return "\n".join(lines) + "\n"


def _lessons() -> list[str]:
    """Fingerprints of the observations in the standing view, after corrections and forgetting."""
    from core import life
    try:
        return [life._sha(row.encode()) for row in life.learned(life.in_force()).splitlines() if row.startswith("- ")]
    except (OSError, ValueError):
        return []


def instruction(route: str, batch_file: Path, items: list[dict], now: dt.datetime | None = None, *, attempt=None) -> str:
    """The prompt in force (how to read, what to change, how to hand back: the ledger's), then only where things are on
    this Mac and the facts of this pass (the date, the paths, the counts, what they changed)."""
    from brain import prompts as ledger
    from core import life
    now = now or dt.datetime.now()
    root, first = life.life(), first_look(items)
    where = [f"- The person's Life folder: {root}.",
             f"- What to read: {batch_file} ({len(items)} item(s), about "
             f"{sum(i.get('words', i['size']) for i in items) / 1024 ** 2:.1f} MB of words in all)."]
    if first:  # (the folders macOS was answered yes for at setup: no other asks)
        from brain import first_look as setup
        numbers = [str(n) for n in acquaint._read(setup._state()).get("numbers", []) if type(n) is int]
        if numbers:
            where.append(f"- Check file numbers with ls -i before reading. Skip these covered at setup: {', '.join(numbers)}.")
        allowed = sorted(acquaint._first_grants(None))
        if attempt is not None and allowed:
            base, share = acquaint.home(), .25 / len(allowed)
            attempt["files"] = sum(1 for folder in allowed
                                   for _, _, parts, _, key in acquaint._first_candidates(base, folder, time.monotonic() + share)
                                   if str(key[1]) not in numbers and os.access(base.joinpath(*parts), os.R_OK))
            attempt["known"] = _lessons() if attempt["files"] else []
            where.append(f"- Readable files found in those folders, excluding those covered at setup: {attempt['files']}.")
        opened = ", ".join(allowed) or "none"
        where.insert(0, f"- The person's own home folder: {acquaint.home()}. Folders of theirs open to you: {opened}.")
    try:
        note = life.changes_note(forgets=True)
    except life.Unreadable as e:
        note = f"What the user corrected and asked to forget could not be read ({e})."
    if note:
        where.append("- " + note)
    return (ledger.text(FIRST_PROMPT if first else PROMPT).strip() + f"\n\nIt is {clock._now_text()}. Where things are, on this "
            "Mac:\n" + "\n".join(where))


def reads(text: str, given: set[str]) -> dict[str, tuple[str, str]]:
    """The Worker's own Read: lines, as {item id: (summary path or "", why none)}, only for items it was given. The line
    is recognised as night reads a heading; its id, path and reason are its own characters (an underscore, a space, a
    bracket kept; a bar in the reason kept)."""
    out = {}
    for line in (text or "").splitlines():
        if not night._bare(line).lower().startswith(READ.lower()):
            continue
        parts = [p.strip().strip("`*").strip() for p in night._after(line, READ).split("|", 2)]
        if len(parts) < 2 or parts[0] not in given:
            continue
        path = "" if parts[1].lower().rstrip(".") in ("", "none") else parts[1]
        out[parts[0]] = (path, parts[2] if len(parts) > 2 else "")
    return out


# -- what it wrote, checked --

def _walk(top: Path):
    """Each file under top with its stat, never through a link: a linked file or folder (a folder in Life may lead to
    another disk) is neither read, copied nor followed, nor top itself when it is one."""
    if top.is_symlink() or not top.is_dir():
        return
    folders = [top]
    while folders:
        here = folders.pop()
        try:
            with os.scandir(here) as entries:
                found = sorted(entries, key=lambda e: e.name)
        except OSError:
            continue
        for entry in found:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    folders.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    yield Path(entry.path), entry.stat(follow_symlinks=False)
            except OSError:
                continue


def _small(path: Path) -> bytes:
    """A small file's bytes, never through a link."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    with os.fdopen(fd, "rb") as f:
        return f.read(SMALL + 1)


def _print(path: Path, st: os.stat_result) -> str:
    """What a Self file is known by: its size and time; a small text file by its content's hash too. Nothing else is
    read, whatever the size of Self (hashing all of a large Self re-read it whole each pass)."""
    known = f"{st.st_size}:{st.st_mtime_ns}"
    if st.st_size <= SMALL and path.suffix.lower() in night.TEXT:
        try:
            known += ":" + hashlib.sha256(_small(path)).hexdigest()
        except OSError:
            pass
    return known


def _self_files(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): _print(path, st) for path, st in _walk(root / "Self")}


def _places(root: Path) -> dict[str, str]:
    """Its two places' files, each known by its size and time (a stat, nothing read): what changed there is said."""
    return {path.relative_to(root).as_posix(): f"{st.st_size}:{st.st_mtime_ns}"
            for place in PLACES for path, st in _walk(root / place.rstrip("/"))}


CLONE_NOFOLLOW = 0x0001
_LIBC = None


def _clone(src: Path, dst: Path) -> None:
    """dst an APFS clone of src (clonefile(2)): it shares src's blocks, so it takes no room until one of them changes,
    and nothing is read; a link would be cloned as itself, never followed. OSError where no clone can be made (another
    disk, a volume that does not clone, no room)."""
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


def _free(path: Path) -> int:
    """Bytes free on the disk that holds path (its nearest folder that is there)."""
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free


def room() -> str:
    """Why no pass may start for this Mac's disk ("" when one may): less than FLOOR free where its copy and its
    writing go (its own folder, the Life folder). A pass itself takes almost nothing (_keep_self), so FLOOR is what
    stays free."""
    from core import life
    for where in (folder(), life.life()):
        try:
            free = _free(where) if where else FLOOR
        except OSError:
            continue
        if free < FLOOR:
            return f"this Mac has {free / 10 ** 9:.0f} GB free; a pass starts only with {FLOOR // 10 ** 9} GB free or more"
    return ""


def _say(**fields) -> None:
    """Its status, where it can be written (on a full disk it cannot: start() then refuses by a stat alone)."""
    try:
        night._status(ID, **fields)
    except OSError as e:
        log.warning("its status could not be written (%s): %s", type(e).__name__, fields.get("why", ""))


def _drop(copy: Path) -> None:
    """A pass's copy of Self taken away, whole: a link in it is taken away, never followed; a file locked in Self is
    locked in its clone too, and that lock is lifted on the clone alone (recorded, a test: rmtree left it)."""
    def unlock(func, path, _error) -> None:
        try:
            for at in (os.path.dirname(path), path):
                if os.lstat(at).st_flags:
                    os.chflags(at, 0, follow_symlinks=False)
            func(path)
        except OSError:
            pass
    if copy.is_dir() and not copy.is_symlink():
        shutil.rmtree(copy, onexc=unlock)


def _keep_self(root: Path, target: Path) -> dict[str, str]:
    return _keep_copy(root, target, "Self")


def _keep_copy(root: Path, target: Path, place: str) -> dict[str, str]:
    """A private copy of a place in Life (Self/, Insights/Learned/) before the pass (it is never the Worker's), to put
    back a file the Worker touched, or keep it as it was: each file an APFS clone, which takes no room until one side
    changes and reads nothing, whatever the size of Self (recorded: a whole copy took 70 GB and filled the disk).
    Where no clone can be made (another disk), a small file is copied and a larger one is only known by its size and
    time. Never through a link. OSError (ENOSPC) as soon as the disk comes near FLOOR: what it made is taken away by its
    caller."""
    _drop(target)
    files, made, spent = {}, set(), 0
    for n, (path, st) in enumerate(_walk(root / place)):
        rel = path.relative_to(root).as_posix()
        files[rel] = _print(path, st)
        if n % 200 == 0 and _free(target.parent) < FLOOR:
            raise OSError(errno.ENOSPC, "too little free disk for its copy", str(target))
        copy = target / rel
        if copy.parent not in made:
            private_dir(copy.parent)
            made.add(copy.parent)
        try:
            _clone(path, copy)
        except OSError as e:
            if e.errno == errno.ENOSPC:
                raise
            if st.st_size > SMALL or spent + st.st_size > SPARE_COPY:
                continue  # (no copy where none can be cloned: known by its size and time only)
            if _free(target.parent) - st.st_size < FLOOR:
                raise OSError(errno.ENOSPC, "too little free disk for its copy", str(target)) from e
            with private_file(copy, "wb") as out:
                out.write(_small(path))
            spent += st.st_size
    return files


def _same(kept: Path, root: Path, rel: str, was: str, now: str) -> bool:
    """Whether a file whose size and time are not as before still holds what it held: by its hash when it is small text,
    else, when only its time moved, by its copy (up to SAME_READ: a larger one counts as changed, never read)."""
    a, b = was.split(":"), now.split(":")
    if len(a) == 1:  # (a pass begun by an earlier version knew each file by its hash alone: read once, as it was then)
        return _digest(root / rel) == was
    if a[0] != b[0]:
        return False
    if len(a) == 3 and len(b) == 3:
        return a[2] == b[2]
    copy = kept / rel
    if int(a[0]) > SAME_READ or copy.is_symlink() or not copy.is_file() or (root / rel).is_symlink():
        return False
    try:
        return filecmp.cmp(copy, root / rel, shallow=False)
    except OSError:
        return False


def _digest(path: Path) -> str:
    """A file's content hash, read in parts, never through a link ("" when it cannot be read)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
        with os.fdopen(fd, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return ""


def _put_back(copy: Path, path: Path) -> bool:
    """A Self file as it was before the pass, from its copy (cloned again: no room, nothing read; copied where it cannot
    be), put in place of what is there (a link there is replaced, never followed). False when it has no copy."""
    if copy.is_symlink() or not copy.is_file() or not _no_link(path):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    spare = path.with_name(f".{path.name}.{secrets.token_hex(4)}.put-back")
    try:
        try:
            _clone(copy, spare)
        except OSError:
            shutil.copyfile(copy, spare)
        os.replace(spare, path)
    finally:
        spare.unlink(missing_ok=True)
    return True


def _no_link(path: Path) -> bool:
    """Whether no folder on the way to path is a link (Self/ and below: one made since the pass began is never written
    through)."""
    at = path.parent
    while at.name and at.name != "Self":
        if at.is_symlink():
            return False
        at = at.parent
    return not at.is_symlink()


def _guard_self(root: Path, kept: Path, before: dict[str, str], named: set[str]) -> dict:
    """Self/ after the pass: what changed; each such file it named put back as it was (a new one set aside, never
    deleted; one with no copy, on another disk and large, said); what changed and it did not name is left, and only
    said (it cannot be told from the person's own edit, or another program's, meanwhile)."""
    now = _self_files(root)
    changed = sorted(p for p in set(before) | set(now) if before.get(p) != now.get(p)
                     and not (p in before and p in now and _same(kept, root, p, before[p], now[p])))
    put_back, aside, left, lost = [], [], [], []
    for rel in changed:
        if rel not in named:
            left.append(rel)
            continue
        if rel in before:
            (put_back if _put_back(kept / rel, root / rel) else lost).append(rel)
        elif (root / rel).exists():
            spare = folder() / "set-aside" / rel
            spare.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(root / rel), spare)
            aside.append(rel)
    return {k: v for k, v in (("put_back", put_back), ("set_aside", aside), ("left", left), ("not_put_back", lost)) if v}


def _tidy() -> None:
    """What passes that are over left (a crash before its copy went): every copy of Self and every text of words but
    those of a pass still to finish, whose Worker may yet touch Self and read them; and an earlier build's scans of the
    whole Life folder (before-*.json)."""
    held = _read(folder() / "attempt.json")
    occurrence = held.get("occurrence") if night._pending(held) else ""
    for old in [*folder().glob("self-*"), *folder().glob("words-*"), *folder().glob("learned-*")]:
        if not occurrence or old.name not in (f"self-{occurrence}", f"words-{occurrence}", f"learned-{occurrence}"):
            _drop(old)
    for old in folder().glob("before-*.json"):
        old.unlink(missing_ok=True)
    for old in (folder() / "earlier").glob("*"):  # (an earlier build's own copies: now brain/earlier.py keeps them)
        if time.time() - old.lstat().st_mtime > earlier.DAYS * 86400:
            _drop(old)


def _in_form(root: Path, rel: str, item_id: str) -> str:
    """Why a summary it names for an item is not in Light's own form ("" when it is): inside Memory/Conversations, its
    head naming that item, its nine sections there."""
    from core import life
    safe = night.life_path(root, rel)
    if not safe or not safe.startswith(PLACES[0]):
        return "not in Memory/Conversations"
    try:
        text = (root / safe).read_text(errors="replace")
    except OSError:
        return "not there"
    head = life._summary_meta_text(text)
    if head.get("source_ref", "").strip("` ") != item_id:
        return "its head does not name the item"
    titles = {title for _, title in life.summary_titles(text.split("\n"))}
    if lacks := [t for t in life.SUMMARY_SECTIONS if t not in titles]:
        return "without " + ", ".join(lacks)
    return ""


def _tokens_line(usage: dict) -> str:
    new, reread = _tokens(usage)
    return f"- **tokens used:** {_used(usage):,}" + (f" ({new:,} new, {reread:,} re-read from the cache)" if reread else "")


def looked_in(text: str) -> dict[str, str]:
    """The places its Worker says it looked in outside its list, each as read, empty or not allowed by macOS: names and
    those three answers only, whatever else it wrote on the line."""
    said = {}
    for line in (text or "").splitlines():
        place, bar, answer = night._after(line, LOOKED).partition("|") if night._bare(line).startswith(LOOKED) else ("", "", "")
        place, answer = " ".join(place.split())[:60], answer.strip(" `*.").lower()
        kind = next((k for k in ("not allowed", "empty", "read") if answer.startswith(k)), "")
        if bar and place and kind and len(said) < 40:
            said[place] = "not allowed by macOS" if kind == "not allowed" else kind
    return said


def _answered(root: Path) -> dict:
    """What the person answered macOS at setup, a no first of all: a folder they refused is never tried, so its Worker
    cannot say so. Their calendar is read by the menu bar app, into a note of Life."""
    from core import life
    given = acquaint.permissions()
    folders = given.get("folders") if isinstance(given.get("folders"), dict) else {}
    said = {name: "not allowed by macOS" for name in acquaint._FIRST_ROOTS if folders.get(name) == "denied"}
    if given.get("calendar") == "denied":
        said["Calendar"] = "not allowed by macOS"
    elif given.get("calendar") == "granted":
        try:
            events = [w for w in (root / "Calendar" / life.CALENDAR_NOTE).read_text().splitlines() if w.startswith("- ")]
            said["Calendar"] = "read" if events and "Nothing in your calendar" not in events[0] else "empty"
        except OSError:
            said["Calendar"] = "not read yet"
    return said


def _receipt(root: Path, attempt: dict, line: dict) -> str:
    """The run's own receipt in Life (99_System/night-runs/): what was given, read, refused and left, by count and
    source, and why a source was unavailable; never a byte of what was read."""
    rel = f"{RECEIPTS}/{dt.datetime.now():%Y-%m-%dT%H%M%S}--acquaint--{attempt['route']}.md"
    done, held = line.get("read", []), line.get("held", {})
    body = [f"# Getting to know you, one pass on {PROVIDER[attempt['route']]}", "",
            f"- **when:** {_when(attempt['began'])} to {_when(time.time())}",
            f"- **outcome:** {line['how']}" + (f" ({line['why']})" if line.get("why") else ""),
            f"- **given:** {len(attempt['items'])} item(s), about {sum(i['size'] for i in attempt['items']) / 1024 ** 2:.1f} MB",
            f"- **read and checked:** {len(done)}", f"- **not counted as read:** {len(held)}",
            _tokens_line(line.get("usage") or {}), "", "## Sources", ""]
    for s in attempt.get("sources", []):
        body.append(f"- {s['id']} ({PROVIDER.get(s['route'], s['route'])}): {s['status']}, {s['items']} item(s), "
                    f"{s['due']} not read yet" + (f"; refused or skipped: {s['skipped']}" if s.get("skipped") else ""))
    for route, why in (attempt.get("waits") or {}).items():
        body.append(f"- {PROVIDER[route]}: waits ({why})")
    body += [f"- {place} (this Mac): {answer}" for place, answer in _answered(root).items()]
    if line.get("looked"):
        body += ["", "## Looked in by itself, outside its list (as its Worker says)", ""]
        body += [f"- {place}: {answer}" for place, answer in line["looked"].items()]
    aside = line.get("set_aside") or {}
    if set(held) - set(aside):
        body += ["", "## Not counted as read (read again after the others)", ""]
        body += [f"- {item}: {why}" for item, why in sorted(held.items()) if item not in aside]
    if aside:
        body += ["", f"## Set aside (held {acquaint.TRIES} times; read again once its file changes)", ""]
        body += [f"- {item}: {why}" for item, why in sorted(aside.items())]
    guard = line.get("self") or {}
    # (how its Worker ended: one that ended on its own without its list did not stop)
    ended = ("ended without handing back its list" if (attempt.get("outcome") or {}).get("state") == "completed"
             else "stopped before it handed back its list")
    meanwhile = (f"Changed while its Worker ran, which {ended} (left as it is; the next pass is told)"
                 if line.get("unhanded") else "Changed meanwhile, not by this pass as far as known (left as it is)")
    for title, paths in (("Put back in Self/ as it was", guard.get("put_back")),
                         ("Set aside from Self/ (kept in Viventium AI's state)", guard.get("set_aside")),
                         (meanwhile, line.get("unnamed"))):
        if paths:
            body += ["", f"## {title}", ""] + [f"- {p}" for p in paths[:40]]
    copies = (attempt.get("finish") or {}).get("earlier") or {}  # (brain/earlier.py: file names only)
    if copies.get("kept") or copies.get("not_copied"):
        body += ["", "## Earlier copies of what this pass changed in your Life folder", ""]
        if copies.get("kept"):
            body += [f"Kept in Viventium AI's own state on this Mac for {earlier.DAYS} days, as each was before this pass:",
                     ""] + [f"- {p}" for p in copies["kept"][:40]]
        if copies.get("not_copied"):
            body += ["", "Only in the cloud, so not copied: " + ", ".join(copies["not_copied"][:10])]
    if line.get("left_said"):
        body += ["", "## Changed while a pass before this one ran, whose Worker did not hand back its list", ""]
        body += [f"- {p}: {what}" for p, what in sorted(line["left_said"].items())[:LEFT_MOST]]
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(body) + "\n")
    return rel


def _line_of(attempt: dict) -> dict:
    """What a pass's line says, worked out once from its outcome and what it left (kept in the journal), looking only
    at Self/ and its two places; a run refused before its model did anything looks at nothing of Life."""
    from core import accounts, life
    outcome = attempt["outcome"]
    root = life.life()
    text = (outcome.get("output_text") or "").strip()
    state = outcome.get("state")
    how = "work" if state == "completed" and text else "stopped" if state == "stopped" else "failed"
    limited = outcome.get("failure_class") in accounts.LIMITED
    why = outcome.get("why") or outcome.get("error_text") or outcome.get("failure_class") or ""
    if how == "failed" and attempt.get("routes_down"):  # (its first account's cause first: the one it was meant for)
        why = night.first_cause(attempt["routes_down"]) + "; then " + why
    door = _at_the_door(outcome)
    named = night.named_changes(text)[1] if how == "work" else []
    if how == "work" and night._said_after(text, night.CHANGED) is None:
        how, why = "failed", f'its Worker did not hand back its "{night.CHANGED}" list'
    looked = bool(root) and not door
    inside = {r for r in (night.life_path(root, n) for n in named) if r} if looked else set()
    elsewhere = [n for n in named if not night.life_path(root, n)] if looked else []
    outside = sorted(r for r in inside if not r.startswith(PLACES)) + elsewhere
    self_guard = (_guard_self(root, folder() / f"self-{attempt['occurrence']}", attempt["self"], inside)
                  if looked and "self" in attempt else {})  # (every pass keeps its Self/ before it starts)
    was = attempt.get("places")  # (a pass begun by an earlier build has none: nothing said of its places)
    now = _places(root) if looked and was is not None else {}
    moved = sorted(p for p in set(was or {}) | set(now) if (was or {}).get(p) != now.get(p)) if now or was else []
    # (a change it did not name, in Self/ or its places, cannot be told from somebody else's, and failing the pass
    # neither stops nor undoes it: one line in the receipt, left as it is)
    unnamed = sorted({p for p in moved if p not in inside} | set(self_guard.get("left") or []))
    if any(self_guard.get(k) for k in ("put_back", "set_aside", "not_put_back")):
        how, why = "failed", ("it named files in Self/, which is the person's alone"
                              + ("; put back as it was" if self_guard.get("put_back") or self_guard.get("set_aside")
                                 else "")
                              + ("; with no copy to put back (large, on another disk): "
                                 + ", ".join(self_guard["not_put_back"][:5]) if self_guard.get("not_put_back") else ""))
    elif outside and how == "work":
        how, why = "failed", "it named files outside Memory/Conversations/ and Insights/Learned/: " + ", ".join(outside[:5])
    read, held = {}, {}
    given = {i["id"]: i for i in attempt["items"]}
    said = reads(text, set(given)) if how == "work" else {}
    for item_id, item in given.items():
        if item_id not in said:
            held[item_id] = "not handed back" if how == "work" else "the pass did not finish its work"
            continue
        path, none_why = said[item_id]
        kept = {k: item[k] for k in ("size", "mtime", "part", "parts", "zst") if k in item}
        if not path:
            if none_why:
                read[item_id] = {**kept, "summary": "", "why": none_why[:200]}
            else:
                held[item_id] = "no summary and no reason"
            continue
        if bad := _in_form(root, path, item_id):
            held[item_id] = f"its summary is {bad}" if bad.startswith(("not", "without")) else bad
            continue
        read[item_id] = {**kept, "summary": night.life_path(root, path)}
    left, left_said, unhanded = (_left_by_stopped(root, attempt, how, named, moved, now, inside, read, held)
                                 if looked and was is not None else (None, {}, False))
    wrote = sorted(p for p in moved if p in inside)
    insight = ""
    if how == "work" and (count := attempt.get("files")):
        saved = read or (any(p.startswith(PLACES[1]) and p in now for p in wrote)
                         and set(_lessons()).difference(attempt.get("known", ())))
        result = (f"and checked {len(read)} of {len(given)} chats" if read else
                  "and saved what I learned" if saved else "but learned nothing new")
        insight = (f"On try {_first_tries() + 1} of {acquaint.TRIES}, I found {count} readable "
                   f"file{'s' if count != 1 else ''} {result}.")
        if not saved:
            how, why = "failed", insight
    return {"how": how, "why": why if how != "work" else "", "read": read, "held": held, "limited": limited,
            **({"left": left} if left is not None else {}), "left_said": left_said, "unhanded": unhanded,
            "usage": outcome.get("usage") or {}, "refused": door, "self": self_guard, "outside": outside,
            "looked": looked_in(text), "insight": insight,
            "unnamed": unnamed, "life": {k: v for k, v in (("wrote", wrote), ("not_named", unnamed),
                                                           ("named_outside", elsewhere[:20])) if v}}


def _head_names(root: Path, rel: str) -> str:
    """The item a file's summary head names ("" when none), from its first bytes, never through a link."""
    from core import life
    try:
        text = _small(root / rel)[:16384].decode(errors="replace")
    except OSError:
        return ""
    return str(life._summary_meta_text(text).get("source_ref", "")).strip("` ")


def _left_by_stopped(root: Path, attempt: dict, how: str, named: list, moved: list, now: dict, inside: set,
                     read: dict, held: dict) -> tuple[dict | None, dict, bool]:
    """What changed in its two places while a pass ran whose Worker stopped before it handed back its list (closed
    mid-write, stopped, failed), by that Worker or by anyone, is kept as it is, for the next pass, which is handed it
    (batch_text): {path: {"print", "item" its summary head names, of those it was given}}, those naming an item first.
    After a pass that did its work, each says what became of it, and is kept only while its item is still to read; an
    item whose summary from that time is still there beside a new one, or alone and unfinished, is not counted read
    (held: read again, as nothing of it is deleted). (left, what became of each, whether its Worker handed back
    nothing); left None: unchanged."""
    carried = _read(folder() / "left.json").get("files", {})
    given = {i["id"] for i in attempt["items"]}
    if how != "work":
        # (what it was handed and did not do its work on: each named in its receipt, as it is now, and kept for the
        # next pass unless more came than are kept)
        if named:
            return None, {rel: "handed to this pass, left as it is; the next pass is told" for rel in carried}, False
        new = {rel: {"print": now[rel], "item": (ref if (ref := _head_names(root, rel)) in given else "")}
               for rel in moved if rel in now and rel.startswith(PLACES)}
        ranked = sorted({**carried, **new}.items(), key=lambda kv: (bool(kv[1].get("item")), kv[0] in new))
        left = dict(ranked[-LEFT_MOST:])
        said = {rel: ("gone" if rel not in now else "changed again while this pass ran" if rel in new
                      else "handed to this pass, left as it is") + ("; the next pass is told" if rel in left else "")
                for rel in carried}
        return left, said, True
    if not carried:
        return None, {}, False
    said, kept = {}, {}
    for rel, was in carried.items():
        item = was.get("item", "")
        summary = (read.get(item) or {}).get("summary")
        if rel in inside:
            said[rel] = "written again by this pass"
        elif rel not in now:
            said[rel] = "gone"
        elif now[rel] != was.get("print"):
            said[rel] = "changed since, not by this pass (left as it is)"
        elif item in read and summary in (rel, "") and not _in_form(root, rel, item):
            said[rel] = "whole: kept as its conversation's summary"
        elif item in read:
            bad = "" if summary else _in_form(root, rel, item)
            was_then = f"{rel}, its summary changed while a stopped pass ran,"
            held[item] = f"{was_then} is " + ("still there beside the new one" if summary else f"unfinished ({bad})")
            del read[item]
            said[rel], kept[rel] = "left as it is; its conversation is read again", was
        elif item:  # (its conversation not given this time, or held: kept until it is read)
            said[rel], kept[rel] = "left as it is; the next pass given its conversation is told", was
        else:
            said[rel] = "left as it is; told to this pass"
    return kept, said, False


def _finish(attempt: dict) -> str:
    """A pass whose end xPerfect showed, finished as a journal: its outcome was kept first; then, each once and
    resumable after a crash, its line worked out, the cursor, the budget, its receipt and its history line."""
    from core import accounts, life
    path = folder() / "attempt.json"
    if "line" not in attempt:
        attempt["line"] = _line_of(attempt)
        _write(path, attempt)
    line, steps = attempt["line"], attempt.setdefault("finish", {})
    if not steps.get("cursor"):
        if line["read"]:
            acquaint.keep_read({k: {**v, "read_at": time.time()} for k, v in line["read"].items()})
        if line["held"] and line["how"] == "work":  # (a try counts only where the pass did its work)
            given = {i["id"]: i for i in attempt["items"]}
            line["set_aside"] = acquaint.keep_held({k: {"size": given[k]["size"], "mtime": given[k]["mtime"], "why": why}
                                                    for k, why in line["held"].items()})
        if line.get("left") is not None:  # (what a stopped Worker left, for the next pass: _left_by_stopped)
            _write(folder() / "left.json", {"files": line["left"]})
        steps["cursor"] = True
        _write(path, attempt)
    if not steps.get("budget"):
        _count(attempt["route"], line["usage"], line["limited"], line.get("refused", False))
        kept = _budget()
        kept.setdefault("last", {})[attempt["route"]] = time.time()
        kept.get("held", {}).pop(attempt["route"], None)
        # (of the first look: done for good, or a try less. A refusal is none where its account rests for it, RESTS: a
        # provider that is down, or a model its plan lacks, rests for nothing and would else be asked without end)
        why = (attempt.get("outcome") or {}).get("failure_class") or ""
        rests = line.get("refused") and accounts.kind(why) in accounts.RESTS
        a_try = line["how"] != "stopped" and not rests
        kept["first"] = acquaint.TRIES if line["how"] == "work" else _first_tries() + a_try
        _write(acquaint.folder() / "budget.json", kept)
        steps["budget"] = True
        _write(path, attempt)
    root = life.life()
    if "earlier" not in steps:  # (what its run changed keeps its earlier copy; every other clone goes: brain/earlier.py)
        steps["earlier"] = earlier.end(ID, attempt["occurrence"])
        _write(path, attempt)
    if not steps.get("receipt") and root:
        steps["receipt"] = _receipt(root, attempt, line)
        rel = "Insights/Getting_to_know_you.md"
        note = root / rel
        try:
            if line.get("insight") and not note.parent.is_symlink() and not note.is_symlink():
                if not note.exists() or (note.is_file() and note.stat().st_size < 1024 and life.light_wrote(root, rel)):
                    life._write_view(note, line["insight"] + "\n")
        except OSError as e:
            log.warning("Could not save the first look in Insights: %s", e)
        _write(path, attempt)
    if not steps.get("line"):
        aside = line.get("set_aside") or {}
        result = (f"{len(line['read'])} of {len(attempt['items'])} read on {PROVIDER[attempt['route']]}"
                  + (f"; {len(line['held']) - len(aside)} to read again" if len(line["held"]) > len(aside) else "")
                  + (f"; {len(aside)} set aside" if aside else ""))
        schedules.done(ID, attempt["occurrence"], how=line["how"], result=result,
                       kept={"what": NAME, "repeat": "", "routine": ID}, route=attempt["route"],
                       why=line.get("why", ""), life=line.get("life") or None,
                       usage={k: v for k, v in (line.get("usage") or {}).items() if v} or None,
                       receipt=steps.get("receipt", ""))
        steps["line"] = True
        _write(path, attempt)
    _drop(folder() / f"self-{attempt['occurrence']}")
    _drop(folder() / f"words-{attempt['occurrence']}")
    (folder() / "batch.txt").unlink(missing_ok=True)
    path.unlink(missing_ok=True)
    total = attempt.get("total") or 0
    done_now = len(acquaint.cursor())
    night._status(ID, state="done", how=line["how"], route=attempt["route"], read=done_now, of=total,
                  **({"why": line["why"]} if line.get("why") else {}))
    log.info("pass on %s: %s; %d read, %d held", attempt["route"], line["how"], len(line["read"]), len(line["held"]))
    return line["how"]


# -- the run --

async def _watch(attempt: dict, xp) -> None:
    """While a pass goes on, online too: a call that begins or a conversation that moves makes it stop at once
    (never during a call or a live turn). Its items are read again next time."""
    if xp is None or attempt.get("first"):
        return  # (the first pass on Hybrid reads beside the first greeting: first_pass)
    while True:
        await asyncio.sleep(LOOK)
        if attempt.get("worker") and _live_turn():
            _write(folder() / "stop.json", {"why": "a call or a conversation began", "t": time.time()})
            attempt["asked_stop"] = attempt.get("asked_stop") or time.time()
            _write(folder() / "attempt.json", attempt)
            await xp.interrupt(attempt["worker"])
            return


def _claim() -> bool | str:
    """This process holds the pass (one at a time, never beside Sleep or Dreaming), decided under the schedules' lock:
    "crashed" when the claim it takes over was left by a process that stopped mid-pass (killed, a crash: its let go
    never came) with no pass of it to follow."""
    with schedules.exclusive():
        claim = _read(folder() / "claim.json")
        if claim.get("process") and night._alive(claim["process"]) and claim["process"].get("pid") != os.getpid():
            return False
        if any(night._holds(r) for r in night.NIGHT):
            return False
        left = bool(claim.get("process")) and not night._alive(claim["process"]) and not pending()
        _write(folder() / "claim.json", {"routine": ID, "t": time.time(), "process": night._me()})
    return "crashed" if left else True


def _let_go() -> None:
    if night._pending(_read(folder() / "attempt.json")):
        return
    (folder() / "claim.json").unlink(missing_ok=True)


async def run(think=None, now: float | None = None) -> str:
    """One pass, start to end: "work", "failed", "stopped", "later" (not now: why is in its status) or "off". think:
    the run itself (xPerfect's, unless a test gives its own). It first takes away what passes that are over left. A
    pass that stopped mid-way (its process gone, or an error here) leaves a waiting status, so the clock looks again
    only after LOOK_AGAIN (recorded: one died on a full disk and the next began at once)."""
    try:
        claimed = _claim()
    except OSError as e:  # (its claim could not be written: a full disk)
        _say(state="waiting", why=f"its pass could not begin ({type(e).__name__}: {str(e)[:120]})")
        return "later"
    if not claimed:
        return "later"
    try:
        held = _read(folder() / "attempt.json")  # (an earlier pass still open is finished first, but one still to finish)
        night.open_nights(ID, held.get("occurrence", "") if night._pending(held) or held.get("outcome") is not None
                          else "")
        _tidy()
        if claimed == "crashed":
            _say(state="waiting", why="its last pass stopped before it finished; what it left is taken away")
            return "later"
        return await _run(think, now)
    except Exception as e:  # noqa: BLE001 (any error: said, its copy taken away, and the clock waits)
        log.exception("a pass stopped on an error")
        _tidy()
        _say(state="waiting", why=f"its pass stopped on an error ({type(e).__name__}: {str(e)[:120]})")
        return "failed"
    finally:
        _let_go()


async def _run(think, now) -> str:
    attempt_file = folder() / "attempt.json"
    held = _read(attempt_file)
    if think is not None and held.get("worker") and held.get("outcome") is None:
        held = {}  # (a test's own run: nothing at xPerfect to follow)
    if held.get("worker") and not held.get("ended") and held.get("outcome") is None:
        found = await _recover(held)
        if found is None:
            return "later"
        held = _read(attempt_file)
    if held.get("outcome") is not None:
        return _finish(held)
    if why := not_now():
        night._status(ID, state="waiting" if on() else "off", why=why)
        return "off" if not on() else "later"
    from brain import first_look
    if first_look._mind() == "xai_plan" and first_look.due(now):  # (only Grok takes this pass by the clock)
        night._status(ID, state="running", route=acquaint.GROK)
        how = await first_look.start()
        night._status(ID, state="done" if how == "work" else "waiting", route=acquaint.GROK, why="" if how == "work" else
                      "the first look by Grok did not end; it comes again" if how == "failed" else "no recent notes yet")
        return how
    if why := room():
        _say(state="waiting", why=why)
        return "later"
    sources = acquaint.inventory()
    total = sum(1 for s in sources for i in s["items"] if i["kind"] not in acquaint.NEVER_DUE)
    at, tried = now or time.time(), set()
    while True:  # (a route whose Worker could not start sits out its turn: the same pass goes on to the next)
        route, where, items, whys = pick(sources, at)
        if not route or route in tried:
            why = "; ".join(f"{PROVIDER[r]}: {w}" for r, w in whys.items()) or "nothing new to read"
            # Keep the same per-source evidence as an active pass. Empty, unsupported,
            # unavailable and recently active are different outcomes. Never store paths.
            read = acquaint.cursor()
            night._status(ID, state="waiting", why=why, read=len(read), of=total,
                          sources=acquaint.counts(sources, read), waits=whys)
            return "later"
        occurrence = schedules.stamp(schedules.instant(dt.datetime.now()))
        listed = bool(items)
        items, marked = _gather(items, occurrence, *_most(where[0]))
        if listed and not items:
            if not marked:  # (nothing it could read now: this route sits out its turn, as one that could not start)
                hold(route, "its conversations cannot be read now", time.time())
            continue  # (else each one it looked at was read by code: no words of a person in it)
        tried.add(route)
        found = await _attempt(think, sources, route, where, items, whys, total, occurrence)
        if found is not None:
            return found
        log.info("pass on %s: its Worker could not start; the next route", route)


async def _attempt(think, sources, route, where, items, whys, total, occurrence) -> str | None:
    """One route's run within a pass; None when its Worker could not start (that route is held, hold, and nothing of
    the attempt is left), else what the pass comes to."""
    from core import life
    local, harness = where
    root = life.life()
    context = [i for s in sources if s["route"] == route for i in s["items"] if i["kind"] in ("index", "tombstone")][:400]
    batch_file = folder() / "batch.txt"
    kept = folder() / f"self-{occurrence}"
    try:  # (every way out: a refusal, later, stopped, an error; a pass still to finish keeps them, they take no room)
        with private_file(batch_file, "w") as f:
            f.write(batch_text(route, items, context, _read(folder() / "left.json").get("files")))
        try:
            self_before, places = _keep_self(root, kept), _places(root)
            copies = earlier.begin(ID, occurrence, root, PLACES)  # (each file where it may write, before its Worker; Self/ has its own copy)
        except OSError as e:  # (no room left for even its clones, or Self could not be read: no pass, said)
            batch_file.unlink(missing_ok=True)
            why = (room() or "too little free disk for its copy of Self/" if e.errno == errno.ENOSPC
                   else f"Self/ could not be read ({type(e).__name__})")
            _say(state="waiting", why=why)
            return "later"
        if copies.get("failed"):  # (no Worker writes their Life without its earlier copy: no pass, said by its reason)
            batch_file.unlink(missing_ok=True)
            _say(state="waiting", why=f"no earlier copy of your Life folder could be made ({earlier.said(copies['failed'])}); "
                                      "no pass started, so nothing in your Life folder was changed", copies=copies["failed"])
            return "later"
        return await _attempt_kept(think, sources, route, local, harness, items, whys, total, occurrence, self_before,
                                   places, batch_file)
    finally:
        if not night._pending(_read(folder() / "attempt.json")):
            _drop(kept)
            _drop(folder() / f"words-{occurrence}")
            earlier.end(ID, occurrence)  # (no pass to finish: what was changed keeps its copy, the rest goes)


async def _attempt_kept(think, sources, route, local, harness, items, whys, total, occurrence, self_before, places,
                        batch_file):
    from brain.xperfect import THINKING_TITLE, XPerfect
    attempt_file = folder() / "attempt.json"
    attempt = {"occurrence": occurrence, "route": route, **night._where(local), "harness": harness,
               "items": [{k: i[k] for k in ("id", "size", "mtime", "part", "parts", "zst") if k in i} for i in items],
               "total": total, "sources": acquaint.counts(sources), "waits": whys, "self": self_before,
               "places": places, "began": time.time(),
               "first": _first(local),
               "worker": "", "run_id": "", "ended": False, "pid": os.getpid()}
    _write(attempt_file, attempt)
    (folder() / "stop.json").unlink(missing_ok=True)
    xp = XPerfect(local=local, title=THINKING_TITLE) if think is None else None
    if xp is not None:
        attempt["principal"] = await night._principal(xp)
        _write(attempt_file, attempt)

    def started(worker: str) -> None:
        attempt["worker"] = worker
        _write(attempt_file, attempt)
        night._status(ID, state="running", route=route, worker=worker, read=len(acquaint.cursor()), of=total)

    night._caffeinate()
    watch = asyncio.create_task(_watch(attempt, xp))
    outcome, why, away = None, "", False
    from brain import xperfect
    try:  # (this provider's accounts in order: its own sign-in, then the ones they added; never another provider's)
        tokens = await night.accounts_of(local, harness) or [harness]
    except Exception:  # noqa: BLE001  (its routes not known now: its own sign-in, as before)
        tokens = [harness]
    tokens, rests = night.ready(tokens, local)
    if not tokens:  # (every account it may use rests: no Worker, no run; this route sits out until the first is back)
        why = night.resting_why(rests, "account")
    try:
        for token in tokens:
            if night._waits(token, local) and not night.accounts.probe_due(token, take=True):
                why = why or "its accounts' next try is not due yet"
                continue  # (tried as its probe, its try taken as it is tried, as in night._try_routes)
            account = xperfect.parts(token)[1] if token != harness else ""
            try:
                words = instruction(route, batch_file, items, attempt=attempt)
                outcome = await (think or xp.think)(f"Routine: {NAME}", words, harness,
                                                    "", wait=WAIT, started=started, owned=True,
                                                    role=FIRST_ROLE if first_look(items) else ROLE,
                                                    **({"account": account} if account else {}))
                if await _refused_in_run(outcome, token, tokens, local, xp, attempt, attempt_file):
                    outcome = None
                    continue  # (refused by its provider for this account while it ran, nothing written: the next one)
                if outcome and outcome.get("state") == "completed" and night.online(token, local):
                    night.accounts.up(token, alone=True)  # (nobody asked for it: core/accounts.ALONE)
                break
            except Exception as e:  # noqa: BLE001 (no room now, xPerfect away, a refusal: it says why and comes again)
                # (refused at the door, nothing was asked: once one answers it asks again. Never behind a time-out,
                # whose Worker may have been made)
                why, away = not_started(e), type(e).__name__ == "ConnectError" and _none_ended()
                if attempt.get("worker") or not night.refused_at_start(token, e, local) or token == tokens[-1]:
                    break  # (refused at its creation: the next account of the same provider at once, in the same go)
                attempt["route_tried"] = [*attempt.get("route_tried", []), token]
                log.info("pass on %s: its account was refused at the start; the next account now", route)
    finally:
        watch.cancel()
    if outcome is None and not attempt.get("worker"):  # (no Worker made: this route waits, the pass goes on)
        hold(route, why, time.time(), rests, away)
        attempt_file.unlink(missing_ok=True)
        return None
    if xp is not None and attempt.get("worker"):
        shown = await night._shown_end(xp, attempt, attempt_file)
        if shown is None:
            said = attempt.get("why") or "its stop is asked, and xPerfect has not shown it ended"
            _write(attempt_file, {**attempt, "why": said})
            night._status(ID, state="waiting", why=said, worker=attempt["worker"])
            return "later"
        if outcome is None:
            outcome = shown
        elif shown.get("state") in night.ENDED:
            outcome = {**outcome, "state": shown["state"] if outcome.get("state") != "timeout" else "timeout",
                       "usage": outcome.get("usage") or shown.get("usage")}
    attempt["ended"] = True
    if outcome is None:
        _write(attempt_file, {**attempt, "why": why})
        night._status(ID, state="waiting", why=why)
        attempt_file.unlink(missing_ok=True)
        return "later"
    stop = _read(folder() / "stop.json")
    if outcome.get("state") in ("interrupted", "cancelled") and stop:
        outcome = {**outcome, "state": "stopped", "why": stop.get("why", "it was stopped")}
    _write(attempt_file, {**attempt, "outcome": outcome})  # (the journal's first step: never run again)
    return _finish(_read(attempt_file))


async def _refused_in_run(outcome, token: str, tokens: list[str], local: bool, xp, attempt: dict,
                          attempt_file: Path) -> bool:
    """A run its provider refused for this account before its model did anything (_at_the_door: its typed status, no
    tokens; nothing of Life is looked at for it), with another account of the same provider left: that account rests
    (until its provider's reset when given), its Worker's end is shown, and the pass goes on at once on the next
    account. One refused after real work, and the last account's refusal, are the pass's own outcome, as before."""
    if not _at_the_door(outcome):
        return False
    if token == tokens[-1]:  # (the pass's own outcome, as before; that account rests and is told once all the same)
        if night.online(token, local):
            night.accounts.down(token, outcome["failure_class"], until=outcome.get("cooldown_until"),
                                alone=True)
        return False
    if xp is not None and attempt.get("worker"):
        if await night._shown_end(xp, attempt, attempt_file) is None:
            return False  # (its end not shown: the pass keeps its claim, as before)
    if night.online(token, local):
        night.accounts.down(token, outcome["failure_class"], until=outcome.get("cooldown_until"),
                            alone=True)
    from brain import xperfect
    attempt.update(worker="", run_id="", route_tried=[*attempt.get("route_tried", []), token],
                   routes_down=[*attempt.get("routes_down", []),  # (typed: its first is what a failed pass says first)
                                xperfect.route_state(token, outcome["failure_class"], outcome.get("cooldown_until", ""))])
    _write(attempt_file, attempt)
    log.info("pass on %s: its account was refused while it ran; the next account now", attempt["route"])
    return True


async def _recover(held: dict) -> bool | None:
    """A pass from before, followed where it ran (its xPerfect checked to be that one), to its end: True once its
    outcome is kept; None while it cannot be shown (nothing else starts on a guess)."""
    from brain.xperfect import THINKING_TITLE, XPerfect
    attempt_file = folder() / "attempt.json"
    try:
        xp = XPerfect(local=bool(held.get("local")), title=THINKING_TITLE)
    except (KeyError, OSError, ValueError, RuntimeError) as e:
        night._status(ID, state="waiting", why=f"its pass from before cannot be followed ({type(e).__name__})")
        return None
    if why := await night._not_same(held, xp):
        night._status(ID, state="waiting", why=why, worker=held.get("worker", ""))
        return None
    found = await night._follow(xp, held, attempt_file)
    if found is None:
        night._status(ID, state="waiting", why=held.get("why") or "xPerfect does not answer", worker=held.get("worker", ""))
        return None
    held = _read(attempt_file) or held
    if found["state"] == "none":
        attempt_file.unlink(missing_ok=True)
        return True
    _write(attempt_file, {**held, "ended": True, "outcome": found})
    return True


def pending() -> bool:
    """Whether a pass from before is not over (its run, or its finishing)."""
    return night._pending(_read(folder() / "attempt.json"))


def running() -> bool:
    """Whether a pass runs now (its process holds the claim) or is not over."""
    claim = _read(folder() / "claim.json")
    return bool(claim.get("process") and night._alive(claim["process"])) or pending()


# -- the first-run start --

LOOK_AGAIN = 10 * 60  # s after a pass that found nothing it may do, before the clock starts another


def begun() -> bool:
    """Whether its first pass may come (stat only, every look of the clock): on Hybrid, once setup has begun the first
    conversation (setup_begun: the Workers read online while setup runs, so her first turns can know what they found);
    on the Local profile, only after the first conversation, once no call is on (its Worker needs this Mac's model,
    which serves her voice during a call). An install from before .first-ready counts once it has a conversation."""
    from core import relationship
    try:
        spoke = relationship.LOG.stat().st_size > 0
    except OSError:
        spoke = False
    if os.environ.get("WORKERS", "local") == "local":
        return spoke and not call_live()
    return setup_begun() or spoke


def _answers() -> bool:
    """The first look found no xPerfect (on a slow first start the clock can be up minutes before it), and one is there
    now: its port is asked, nothing else."""
    from brain.xperfect import XPerfect
    for route, held in (_budget().get("held") or {}).items():
        if held.get("away") and _none_ended() and isinstance(where := place(route), tuple):
            try:
                if not XPerfect(local=where[0]).gone():
                    return True
            except (KeyError, OSError, ValueError, RuntimeError):
                continue
    return False


def due(now: float | None = None) -> bool:
    """Whether the clock's upkeep starts a pass now: a pass from before to take up; else it is on, its first-run start
    has come, no pass is held, the last look is LOOK_AGAIN old (the first look that found no xPerfect: one is there),
    and nothing stops one now. Stat only while it is off."""
    if pending():
        return True
    if not on() or not begun():
        return False
    now = now or time.time()
    status = night.status(ID)
    try:
        since = dt.datetime.fromisoformat(str(status.get("since"))).timestamp()
    except ValueError:
        since = 0.0
    if status.get("state") in ("waiting", "done", "off") and now - since < LOOK_AGAIN:
        from brain import first_look
        if not first_look.due(now) and not _answers():  # (that one has its own pace: a folder just allowed is read at once)
            return False
    return not night._holds(ID) and not not_now()


def start() -> bool:
    """A pass started in a process of its own, when it is on and none runs (the clock's upkeep, every look), or a pass
    from before taken up again. False when none was started."""
    if not (on() or pending()):
        return False
    claim = _read(folder() / "claim.json")
    if claim.get("process") and night._alive(claim["process"]):
        return False
    if not pending() and not_now():
        return False
    from brain import first_look
    if not pending() and not first_look.due() and (why := room()):  # (a stat: nothing is started, and nothing written
        # but its status, if it can)
        if night.status(ID).get("why") != why:
            _say(state="waiting", why=why)
        return False
    try:
        out = log_file("acquaint.log")
        subprocess.Popen([sys.executable, "-m", "brain.acquaint", "run"], cwd=ROOT, stdin=subprocess.DEVNULL,
                         stdout=out, stderr=out)
    except OSError:
        return False
    return True


def line() -> str:
    """One typed line for her turn notes, beside the work she runs for them, while it is on: what it has read so far,
    and whether a pass runs now (no model; "" while it is off)."""
    if not on():
        return ""
    status = night.status(ID)
    read, of = status.get("read"), status.get("of")
    got = (f" {read} of {of} of their conversations with other AI apps on this Mac read so far."
           if isinstance(read, int) and isinstance(of, int) and of else "")
    now = "running now, by itself" if status.get("state") == "running" and night._holds(ID) else "on, in the background"
    return f"Getting to know you ({now}: no job of theirs, nothing for them to wait for).{got}"


# -- Nothing is asked: installing her is the yes. The menu bar app asks nothing of its own; macOS's own prompts
#    (Calendar, the microphone) come at setup. A moment an earlier build left for the app (state/core/acquaint/ask.json)
#    is taken back at the clock's next look. --

def ask_file() -> Path:
    return acquaint.STATE_ROOT / "core" / "acquaint" / "ask.json"


def unask() -> None:
    """A moment an earlier build left for the menu bar app is taken back: nothing is asked now."""
    ask_file().unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if sys.argv[1:] == ["run"]:
        print(asyncio.run(run()))
    else:
        sys.exit("python -m brain.acquaint run")
