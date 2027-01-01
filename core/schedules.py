"""Moments she set for later: reminders, check-ins, recurring work, and her own routines (the beat, the night).

Light keeps the list of what was asked (state/core/schedules.json). xPerfect keeps the time: each moment is one of
its recurring schedules (core/xclock.py), and when one comes due xPerfect sends a signed notice to Light's
doorbell (core/doorbell.py), which puts it in a small inbox here. due() hands out what arrived, once; done() says
how it ended, and that is the history the Scheduling page shows.

A notice comes within a tenth of a second, or some seconds late on a busy Mac. An open conversation hears it ring; Telegram
and the clock with no bot look again every second until a moment that has come was handed out (rest).

The backup, declared: if no notice has come RING_AFTER seconds past a moment's time (xPerfect stopped, its notice
refused), Light rings it itself. A notice that comes later for the same occurrence is ignored.

Time. A one-off is an instant: it keeps the offset it was set with, so "in two hours" is still two hours later after a
flight. A repeating moment is a time on the wall clock: "every day at 8" is 8 where this Mac is, through travel and
daylight saving, or 8 in the zone it names. Every occurrence is known by its instant (an ISO time with its offset), so a
notice that comes after this Mac changed zone is still the same occurrence. A wall time that does not exist (the hour
skipped in spring) comes the same length of time later; one that happens twice (autumn) is the first.

Windows. Past its window a moment is not rung: it is recorded as missed and leaves the inbox, also one that was
waiting there. A one-off is still worth telling for 7 days, a daily or weekday one for 12 hours, a weekly one for 3
days; a beat for 5 minutes (a beat that was missed is never made up, and never comes at night); a night routine until
the start of the person's day (its `until`: the beat's first hour), with why it did not run. A night skipped while this
Mac slept has its own line, and so has each moment taken long after its time ("late": this Mac was asleep).

Who takes it. due(now, taker): the channel the person is on takes their moments (core/jobs' one rule for where they
are, once it has one; until then, a live call), or the channel a moment names; else the always-on channel (Telegram);
with no bot and no call, her page that stands open in use, though nobody types there; with none of these, a moment is
shown once on this Mac and waits for the next call, chat or page in use, which wakes her with it; so is one that names a
call or the typed chat while nobody is there, with a bot too. One she tried to tell
and could not (unsaid) is shown on this Mac too, and waits for the next typed words or call. The beat is the always-on
channel's (on a call it passes); a night routine any always-on process starts (brain/night.py). No scheduler runs here:
every channel asks due() every 20 s, and as a moment comes (until_next).

Settling is one write: the history line first, then the list, then the inbox, so a crash in between never wakes an
occurrence again.
"""

import datetime as dt
import fcntl
import json
import os
import subprocess
import uuid
from contextlib import contextmanager
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core import processes
from core.paths import data
from core.state import STATE_ROOT, call_live, closed_file

FILE = STATE_ROOT / "core" / "schedules.json"
SEEN = data("logs/.reminders-seen")
REPEATS = {"daily": 1, "weekly": 7}  # plus "weekdays"; and "every" (a built-in routine's beat: see set_routine)
WINDOW = {"": 7 * 24 * 3600, "daily": 12 * 3600, "weekdays": 12 * 3600, "weekly": 3 * 24 * 3600,  # s a late moment is still told
          "every": 300}  # (a beat that was missed is never made up: the next one comes soon)
RING_AFTER = 90  # s without xPerfect's notice before Light rings a moment itself
FIRING_RETRY = dt.timedelta(minutes=10)  # an occurrence she never finished acting on is woken again
KEPT_RUNS = 300
NIGHT = ("sleep", "dreaming")  # her night routines (brain/night.py): their window ends when the person's day begins
TAKERS = ("call", "typed", "telegram", "clock")  # who asks due(): a call, the typed chat, Telegram, the clock with no bot
ASLEEP = 300  # s between two looks at the clock (every 20 s while it runs) past which this Mac was asleep or off
_looked: float | None = None  # this process's last look (due)


def _process_started(pid) -> int | None:
    """When a process started (with its pid, it names that process and no later one). The same in every time zone: a Mac that
    travels does not take a living process for another."""
    try:
        return processes.began(int(pid))
    except (OSError, ValueError, TypeError):
        return None


def me() -> dict:
    """This process, as a claim or a telling names it."""
    return {"pid": os.getpid(), "started": _process_started(os.getpid())}


def alive(who: dict) -> bool:
    """Whether that process lives: its pid, and the same start (a pid taken again after a restart is not it)."""
    try:
        os.kill(int(who["pid"]), 0)
        if processes.ended(int(who["pid"])):  # (a night's process is asked for by nobody: ended, it keeps its number a while)
            return False
    except (OSError, KeyError, TypeError, ValueError):
        return False
    began = who.get("started") and _process_started(who["pid"])
    return not began or began == who["started"]  # (no answer: it lives)


def _file(kind: str) -> Path:
    """The list itself, the inbox of what came due ("due"), or what happened to each ("runs")."""
    return FILE if kind == "list" else FILE.with_name(f"{FILE.stem}-{kind}.json")


@contextmanager
def _locked(*kinds: str):
    """Read-modify-write under one file lock: a call, Telegram and the doorbell may all touch these at once.
    One kind yields its list; several yield one list each, changed and saved together, in the order given."""
    kinds = kinds or ("list",)
    with closed_file(FILE.with_suffix(".lock"), "w") as lock:  # (accessible only to the user from the start: core/state.py)
        fcntl.flock(lock, fcntl.LOCK_EX)
        held = [_load(kind) for kind in kinds]
        before = [json.dumps(items) for items in held]
        yield held[0] if len(held) == 1 else held
        for kind, items, was in zip(kinds, held, before):
            if json.dumps(items) != was:
                tmp = _file(kind).with_suffix(".tmp")
                with closed_file(tmp, "w") as out:
                    out.write(json.dumps(items, indent=1))
                tmp.replace(_file(kind))


@contextmanager
def exclusive():
    """The schedules' own lock, held for a decision that must not race (brain/night.py: whose turn the night is)."""
    with closed_file(FILE.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _load(kind: str = "list") -> list[dict]:
    path = _file(kind)
    return json.loads(path.read_text()) if path.exists() else []


# -- time --

def _zone(name: str):
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def instant(when, zone: str = "") -> dt.datetime:
    """A moment as its exact instant (aware, UTC). A time with an offset is that instant; a wall time is read in its
    zone, or in this Mac's zone now (a missing hour moves forward by the gap; a repeated one is its first)."""
    if isinstance(when, str):
        when = dt.datetime.fromisoformat(when)
    if when.tzinfo is None:
        place = _zone(zone)
        when = when.replace(tzinfo=place) if place else when.astimezone()
    return when.astimezone(dt.timezone.utc)


def stamp(at: dt.datetime, zone: str = "") -> str:
    """An instant as the person reads it (in its zone, else this Mac's), with its offset: how an occurrence is known."""
    place = _zone(zone)
    return (at.astimezone(place) if place else at.astimezone()).isoformat(timespec="seconds")


def same(a: str, b: str, zone: str = "") -> bool:
    """Whether two occurrences are one instant (an old record without an offset reads as this Mac's time)."""
    try:
        return abs((instant(a, zone) - instant(b, zone)).total_seconds()) < 1
    except (TypeError, ValueError):
        return a == b


def local(when: dt.datetime) -> dt.datetime:
    """This Mac's local time, naive (a time given with an offset is converted, never compared raw)."""
    return when.astimezone().replace(tzinfo=None) if when.tzinfo else when


def _wall(item: dict, when: str | None = None) -> dt.datetime:
    """A moment's time as the wall clock reads it where it is kept (its zone, else this Mac's), naive."""
    w = dt.datetime.fromisoformat(when or item["when"])
    if w.tzinfo is not None:
        place = _zone(item.get("zone", ""))
        w = (w.astimezone(place) if place else w.astimezone()).replace(tzinfo=None)
    return w


def _at(item: dict, wall: dt.datetime | None = None) -> dt.datetime:
    """When a moment (or one of its turns, as a wall time) comes, as an instant."""
    return instant(wall if wall is not None else item["when"], item.get("zone", ""))


def night_of(occurrence: str, zone: str = "") -> str:
    """Which night an occurrence of a night routine belongs to: the date of its evening (noon to noon), whatever its
    time on the clock, so Sleep at 23:30 and Dreaming at 00:30 are one night, and Dreaming set before Sleep still
    comes after the Sleep of its own night."""
    at = instant(occurrence, zone)
    place = _zone(zone)
    wall = (at.astimezone(place) if place else at.astimezone()).replace(tzinfo=None)
    return (wall - dt.timedelta(hours=12)).date().isoformat()


def _until(item: dict, at: dt.datetime) -> dt.datetime:
    """The end of an occurrence's window: a night routine's is the start of the person's day after it."""
    if item.get("routine") in NIGHT and item.get("until"):
        place = _zone(item.get("zone", ""))
        wall = (at.astimezone(place) if place else at.astimezone()).replace(tzinfo=None)
        end = dt.datetime.combine(wall.date(), _clock_time(item["until"]))
        if end <= wall:
            end += dt.timedelta(days=1)
        return _at(item, end)
    return at + dt.timedelta(seconds=WINDOW[item["repeat"]])


def _booted() -> float:
    """When this Mac last started (seconds since the epoch; 0 when it cannot say)."""
    try:
        said = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
        return float(said.split("sec = ")[1].split(",")[0])
    except (OSError, IndexError, ValueError, subprocess.TimeoutExpired):
        return 0.0


def _asleep(gap: float | None) -> str:
    """Why a look comes long after the one before it (no look for over ASLEEP seconds): the Mac slept, or restarted."""
    if gap is None or gap <= ASLEEP:
        return ""
    import time
    booted = _booted()
    return "this Mac was restarted" if booted and time.time() - booted < gap else "this Mac was asleep"


_rested: dt.datetime | None = None  # (when this process last asked how long it may rest)


def until_next(most: float) -> float:
    """How long whoever looks for moments may rest, in seconds: `most`, or only until one comes before that. A look every 20 s
    alone tells "in one minute" up to 20 s late. One that came since the last rest, perhaps just behind the look, gets one
    more look at once, and no second one."""
    global _rested
    now = instant(dt.datetime.now())
    since, _rested = (_rested or now) - now, now
    try:
        left = [(_at(item) - now).total_seconds() for item in _load() if not item.get("paused")]
    except Exception:  # noqa: BLE001 (a list that cannot be read now: the look still comes)
        return most
    return min([most, *(max(seconds, 0) + 0.05 for seconds in left if seconds > min(since.total_seconds(), 0))])


def rest(most: float) -> float:
    """until_next, for a channel that hears no notice ring (Telegram, the clock with no bot): a second at most while a moment
    of theirs has come and was handed to nobody yet, for its notice is late or came just behind the look. No longer than
    until this Mac rings it itself (RING_AFTER); one somebody had is never hurried by it."""
    soon = until_next(most)
    try:
        now = instant(dt.datetime.now())
        come = [(i["id"], stamp(_at(i))) for i in _load() if not (i.get("paused") or i.get("routine"))
                and 0 <= (now - _at(i)).total_seconds() < RING_AFTER + 2]
        had = [e for e in _load("due") if "taker" in e or "shown" in e] if come else []
        waits = any(not any(e["id"] == name and same(e["occurrence"], at) for e in had) for name, at in come)
    except Exception:  # noqa: BLE001 (as in until_next)
        return soon
    return min(soon, 1) if waits else soon


# -- the list --

def _clock():
    """xPerfect's side (core/xclock.py), or None where it is off: a test's own state, or no xPerfect at all."""
    from core import xclock
    return xclock if xclock.on() else None


def _tell_clock(action: str, *args) -> None:
    """Best effort, never in the way: what xPerfect did not hear now, the doorbell's next look puts right."""
    clock = _clock()
    if clock is None:
        return
    try:
        getattr(clock, action)(*args)
    except Exception:
        pass


def _repeat(repeat: str) -> str:
    """How a moment repeats, as it is kept: "" for a one-off ("once", empty, or a way of repeating that is not kept)."""
    repeat = (repeat or "").strip().lower()
    return repeat if repeat in (*REPEATS, "weekdays") else ""


def known(repeat: str) -> bool:
    """Whether a moment can be kept so: once, or one of the ways it repeats. Any other ("monthly") would be kept as a one-off,
    so her schedule tool and the settings page refuse it before add."""
    return bool(_repeat(repeat)) or (repeat or "").strip().lower() in ("", "once")


def gone(when: dt.datetime, repeat: str = "", zone: str = "", now: dt.datetime | None = None) -> dt.datetime | None:
    """For a one-off (as add keeps one) whose instant is not after now: now, read where `when` is read (in `zone`, else
    on this Mac's clock), so whoever set it can set it again. None when it is still to come, and for a repeating one
    (its next turn is found from any start). The doors that take a time from a person or her mind ask this before
    add: her schedule tool and the settings page. add itself keeps any moment it is given."""
    if _repeat(repeat):
        return None
    zone = zone if _zone(zone) else ""
    at = instant(dt.datetime.now(dt.timezone.utc) if now is None else now)
    if instant(when, zone) > at:
        return None
    place = _zone(zone)
    return at.astimezone(place) if place else at.astimezone()


def ahead(when: dt.datetime, repeat: str = "", zone: str = "", now: dt.datetime | None = None) -> dt.datetime:
    """Where a repeating moment starts: `when`, or its next turn after now when that is gone ("every day at 9", set at ten,
    comes tomorrow and never at once, late), and no weekend for one of the weekdays. A one-off is given back as it is.
    Asked where gone() is, before add."""
    item = {"when": when.isoformat(), "repeat": _repeat(repeat), "zone": zone if _zone(zone) else ""}
    at = instant(dt.datetime.now(dt.timezone.utc) if now is None else now)
    if not item["repeat"]:
        return when
    wall = first = _wall(item)
    while _at(item, wall) <= at or item["repeat"] == "weekdays" and wall.weekday() >= 5:
        wall = _next(wall, item)
    return when if wall == first else wall.replace(microsecond=0)


def add(when: dt.datetime, what: str, repeat: str = "", zone: str = "", to: str = "", words: str = "",
        work: bool | None = None, asked_under: str = "", path: str = "") -> dict:
    """A moment to keep. A one-off keeps its instant (the offset it was set with); a repeating one is a wall-clock
    time, where this Mac is or in `zone`. to: the channel it was asked for (one of TAKERS), when it names one.
    words: what the person is told when no mind can word it then (`what` may be a note to herself). work: whether
    something is to be done then, beyond telling them (None: not said, asks_work)."""
    repeat = _repeat(repeat)
    zone = zone if _zone(zone) else ""
    if repeat:
        wall = (when.astimezone(_zone(zone)).replace(tzinfo=None) if zone else local(when)) if when.tzinfo else when
        kept = wall.isoformat(timespec="seconds")
    else:
        kept = stamp(instant(when, zone), zone)
    item = {"id": uuid.uuid4().hex[:6], "when": kept, "what": what, "repeat": repeat,
            "set": dt.datetime.now().isoformat(timespec="seconds"),
            **({"zone": zone} if zone else {}), **({"to": to} if to in TAKERS else {}),
            **({"words": words.strip()} if words.strip() else {}), **({} if work is None else {"work": work})}
    if path:
        item["path"] = path
        if path not in what:  # Earlier builds read only the instruction.
            item["what"] = f"{what}\n{path}"
    if asked_under and asks_work(item):
        item["asked_under"] = asked_under
    with _locked() as items:
        items.append(item)
    _tell_clock("push", item)
    return item


def renew(schedule_id: str, asked_under: str) -> None:
    """Saving a repeat again keeps its next time, words and history under the same id."""
    with _locked() as items:
        for item in items:
            if item["id"] == schedule_id and item["repeat"] and asks_work(item):
                item["asked_under"] = asked_under
                return


def cancel(schedule_id: str) -> bool:
    """A moment she was asked to keep, removed. (A built-in routine is not one of those: set_routine switches it.)"""
    with _locked("list", "due") as (items, inbox):
        kept = [i for i in items if i["id"] != schedule_id or i.get("routine")]
        found = len(kept) < len(items)
        items[:] = kept
        if found:
            inbox[:] = [e for e in inbox if e["id"] != schedule_id]
    if found:
        _tell_clock("retire", schedule_id)
    return found


def pause(schedule_id: str, paused: bool = True) -> bool:
    """A paused moment stays, and does not come due (nor does one already waiting in the inbox). Resumed, a repeating
    one takes up at its next time (never a burst of the ones it slept through)."""
    changed = None
    with _locked("list", "due") as (items, inbox):
        for item in items:
            if item["id"] != schedule_id:
                continue
            if paused:
                item["paused"] = True
                inbox[:] = [e for e in inbox if e["id"] != schedule_id]
            else:
                item.pop("paused", None)
                if item["repeat"]:
                    wall, now = _wall(item), _wall(item, stamp(instant(dt.datetime.now())))
                    while wall <= now:
                        wall = _next(wall, item)
                    item["when"] = wall.isoformat(timespec="seconds")
            changed = dict(item)
    if changed is not None:
        _tell_clock("push", changed)
    return changed is not None


def upcoming(routines: bool = False) -> list[dict]:
    """The moments she was asked to keep, soonest first (routines: her own built-in ones too). A one-off's `when` is
    read as this Mac's local time now (its instant is `at`); a repeating one's is its wall time."""
    out = []
    for item in _load():
        if not routines and item.get("routine"):
            continue
        at = _at(item)
        shown = dict(item, at=stamp(at, item.get("zone", "")))
        shown.pop("asked_under", None)
        if not item["repeat"]:
            shown["when"] = local(at).isoformat(timespec="seconds")
        out.append(shown)
    return sorted(out, key=lambda i: instant(i["at"]))


def _clock_time(text: str) -> dt.time:
    return dt.time(*map(int, text.split(":")))


def _next(when: dt.datetime, item: dict) -> dt.datetime:
    """A repeating moment's turn after `when` (wall times). A beat ("every") comes every so many minutes from the
    start of the awake hours to their end, past midnight where they run past it (awake), and then waits for the next
    start."""
    if item["repeat"] == "every":
        when += dt.timedelta(minutes=item["every"])
        if not awake(item, when):
            start = _clock_time(item["from"])
            when = dt.datetime.combine(when.date() + dt.timedelta(days=when.time() > start), start)
        return when
    step = dt.timedelta(days=REPEATS.get(item["repeat"], 1))
    when += step
    while item["repeat"] == "weekdays" and when.weekday() >= 5:
        when += step
    return when


def set_routine(name: str, on: bool, every: int = 30, awake_from: str = "08:00", awake_to: str = "22:00",
                at: str = "", until: str = "") -> dict | None:
    """One of her own built-in routines, kept as set, or gone when it is switched off: one that comes round while you
    are awake (the heartbeat: its pace and hours; its next beat the next one on its grid, never one that has passed),
    or, with `at`, one that comes every night at that time (sleep, dreaming: brain/night.py), whose window ends at
    `until` (the start of your day)."""
    made = None
    with _locked("list", "due") as (items, inbox):
        have = next((i for i in items if i["id"] == name), None)
        if not on:
            if have is None:
                return None
            items.remove(have)
            inbox[:] = [e for e in inbox if e["id"] != name]
        else:
            want = ({"repeat": "daily", "at": at, **({"until": until} if until else {})} if at else
                    {"repeat": "every", "every": int(every), "from": awake_from, "to": awake_to})
            if have is not None and all(have.get(k) == v for k, v in want.items()) and (not at or have.get("until", "") == until):
                return have
            now = dt.datetime.now()
            item = {"id": name, "routine": name, "what": name, "set": now.isoformat(timespec="seconds"), **want}
            if at:  # tonight at that time, or tomorrow night once it has passed
                beat = dt.datetime.combine(now.date(), _clock_time(at))
                if beat <= now:
                    beat += dt.timedelta(days=1)
                if have is not None and have.get("at") == at:  # (only its end changed: its turn stays)
                    beat = _wall(have)
            else:  # (from yesterday's first beat, as a day that runs past midnight may still be going: its next turn after now)
                beat = dt.datetime.combine(now.date() - dt.timedelta(days=1), _clock_time(awake_from))
                while beat <= now:
                    beat = _next(beat, item)
            item["when"] = beat.isoformat(timespec="seconds")
            if have is not None:
                items.remove(have)
            items.append(item)
            made = item
    if made is None:
        _tell_clock("retire", name)
    else:
        _tell_clock("push", made)
    return made


def _settled(item_id: str, occurrence: str, runs: list[dict] | None = None) -> bool:
    return any(r["id"] == item_id and same(r.get("due_at") or r["due"], occurrence) for r in (runs if runs is not None else _load("runs")))


def awake(item: dict, at: dt.datetime) -> bool:
    """Whether `at` is inside a beat's awake hours, its last beat (at `to`) included, read on its own wall clock (a beat
    drained after its hour, the Mac asleep at 22:00 and awake at 22:04, is never run at night)."""
    if item.get("repeat") != "every" or not item.get("from") or not item.get("to"):
        return True
    place = _zone(item.get("zone", ""))
    wall = (at.astimezone(place) if place else local(at)) if at.tzinfo else at
    minute = wall.hour * 60 + wall.minute + wall.second / 60
    first, last = _clock_time(item["from"]), _clock_time(item["to"])
    start, end = first.hour * 60 + first.minute, last.hour * 60 + last.minute + 1  # (its last beat, within its minute)
    return start <= minute < end if start < end else minute >= start or minute < end  # (or awake across midnight)


def _turn_near(item: dict, at: dt.datetime) -> dt.datetime | None:
    """The turn of a moment that a notice for `at` is: its own current turn, or a later one it has not reached yet,
    within 90 s of `at`; None when the notice is for no turn of it (before its time, or another time)."""
    if not item["repeat"]:
        mine = _at(item)
        return mine if abs((mine - at).total_seconds()) <= 90 else None
    wall = _wall(item)
    if (_at(item, wall) - at).total_seconds() > 90:  # never before its own time (xPerfect keeps a time of day)
        return None
    while (_at(item, nxt := _next(wall, item)) - at).total_seconds() <= 90:
        wall = nxt
    mine = _at(item, wall)
    return mine if abs((mine - at).total_seconds()) <= 90 else None


def arrived(schedule_id: str, scheduled_at: dt.datetime, occurrence_id: str = "") -> bool:
    """xPerfect's notice that a moment has come (the doorbell calls this, after checking who sent it). Kept
    before the doorbell answers, so a notice is never lost; the same occurrence is kept once. False when it is
    not ours to keep (removed, paused, already acted on, or for another time: xPerfect keeps a repeating moment by
    its time of day, so it can ring before the first one; and after this Mac changed zone it rings the old
    zone's time until it is made again, core/xclock.py)."""
    at = instant(scheduled_at)
    item = next((i for i in _load() if i["id"] == schedule_id), None)
    if item is None or item.get("paused"):
        return False
    mine = _turn_near(item, at)
    if mine is None:
        return False
    occurrence = stamp(mine, item.get("zone", ""))
    if _settled(schedule_id, occurrence):
        return False
    with _locked("due") as inbox:
        if any(e["id"] == schedule_id and same(e["occurrence"], occurrence) for e in inbox):
            return False
        inbox.append({"id": schedule_id, "occurrence": occurrence, "occurrence_id": occurrence_id, "by": "xperfect",
                      "received": dt.datetime.now().astimezone().isoformat(timespec="seconds")})
    return True


def _note(run: dict) -> None:
    with _locked("runs") as runs:
        runs.append(run)
        del runs[:-KEPT_RUNS]


def where(page: bool = True) -> str | None:
    """The channel the person is on now: core/jobs' one rule for it (a call with them in it, else a typed
    chat around their turns, else Telegram, else, with page, her page open in use, though nobody types there), and until
    it has one, a live call. None: the always-on channel."""
    from core import jobs
    rule = getattr(jobs, "present", None)
    if callable(rule):
        try:
            return rule() or ("typed" if page and jobs.page_open() else None)
        except Exception:  # noqa: BLE001 (never a lost reminder because the rule failed)
            pass
    return "call" if call_live() else None


def _takes(item: dict, taker: str | None, here: str | None) -> bool:
    """Whether this taker wakes her with this moment now. A moment that names a channel goes there; else the
    channel the person is on; else the always-on one. Her own routines are the always-on process's."""
    if taker is None:
        return True  # (a caller from before: everything, as before)
    if item.get("routine"):
        return taker in ("telegram", "clock")
    if named := item.get("to"):
        return taker == named or (taker == "clock" and (named == "telegram" or here != named))  # (nobody there: this Mac shows it, and it waits)
    if here in ("call", "typed"):  # (without core/jobs' rule a live call is all that is known: either live chat takes it)
        from core import jobs
        return taker == here or (taker in ("call", "typed") and not callable(getattr(jobs, "present", None)))
    return taker in ("telegram", "clock")


def _off_why(at: dt.datetime) -> str:
    """Why a moment found no look at its time when this process had made none before it: this Mac started after it."""
    if not (seconds := _booted()):
        return ""
    booted = dt.datetime.fromtimestamp(seconds, dt.timezone.utc)
    return f"this Mac was off until {local(booted).strftime('%H:%M')}" if booted > at else ""


def _line(item: dict, occurrence: str, how: str, now: dt.datetime, why: str = "", by: str = "") -> dict:
    """One line of history. `due` reads as this Mac's time when it was written (as the page shows it); `due_at` is the
    occurrence's instant, with its offset (how it is known: core/schedules' top)."""
    at = instant(occurrence, item.get("zone", ""))
    return {"id": item["id"], "what": item["what"], "repeat": item["repeat"], "due": local(at).isoformat(timespec="seconds"),
            "due_at": stamp(at, item.get("zone", "")), "at": now.isoformat(timespec="seconds"), "how": how, "by": by,
            **({"routine": item["routine"]} if item.get("routine") else {}),
            **({"night": night_of(occurrence, item.get("zone", ""))} if item.get("routine") in NIGHT else {}),
            **({"why": why} if why else {})}


def shown(item: dict) -> None:
    """The system accepted this occurrence's notification."""
    with _locked("due") as inbox:
        for entry in inbox:
            if entry["id"] == item["id"] and entry["occurrence"] == item["occurrence"]:
                entry["shown"] = dt.datetime.now().isoformat(timespec="seconds")


def _panel_seen(inbox: list[dict], now: dt.datetime) -> None:
    if any(e.get("shown") == "" for e in inbox):  # (only the panel's opened or dismissed notices)
        try:
            seen_keys = set(SEEN.read_text().splitlines())
        except (OSError, UnicodeError):
            seen_keys = set()
        for e in inbox:
            if e.get("shown") == "" and f"{e['id']} {e['occurrence']}" in seen_keys:
                e["shown"] = now.isoformat(timespec="seconds")


def due(now: dt.datetime, taker: str | None = None) -> list[dict]:
    """Moments that have come, each with its `occurrence`: what xPerfect's notice brought, and what Light rings
    itself because no notice came (see the top). They stay in the inbox, marked firing, until done() (her wake-up
    reply finished, even a no_reply): a restart or a busy moment never loses one, and an occurrence never finished
    is woken again after FIRING_RETRY, if it is still inside its window. Taken under the lock: once per moment.
    taker: who asks (TAKERS; see the top). The clock with no bot gets a moment of the person's once, to show it on
    this Mac (`notify_only`); it waits for a call or chat. So does Telegram's, for one kept for a place nobody is at."""
    global _looked
    for entry in _load("due"):
        if entry.get("job"):  # (settled as of the look that took it: a turn that has come since is still to be rung)
            starting(entry["id"], entry["occurrence"], instant(entry["firing_at"]) if entry.get("firing_at") else now)
    now_at = instant(now)
    import time as _time
    seen = _time.time()
    first = _looked is None
    late_why = _asleep(seen - _looked if _looked is not None else None)
    _looked = seen
    now_local = local(now_at)
    wait = dt.timedelta(seconds=RING_AFTER if _clock() is not None else 0)
    here = where() if taker is not None else None
    quiet = taker in ("call", "typed") and where(page=False) is None  # (her page stands open, nobody types there)
    fired, missed = [], []
    with _locked("runs", "list", "due") as (runs, items, inbox):
        by_id = {i["id"]: i for i in items}
        for item in list(items):
            if item.get("paused"):
                continue
            zone = item.get("zone", "")
            if item["repeat"]:
                wall = _wall(item)
                if item["repeat"] == "weekdays" and wall.weekday() >= 5:  # (a start on a weekend, kept before it was refused)
                    wall = _next(wall, item)
                    item["when"] = wall.isoformat(timespec="seconds")
                if _at(item, wall) > now_at:
                    continue
                while _at(item, nxt := _next(wall, item)) <= now_at:  # only its latest turn counts (as xPerfect: coalesce)
                    skipped = stamp(_at(item, wall), zone)
                    if item.get("routine") in NIGHT and not _settled(item["id"], skipped, runs) \
                            and not any(e["id"] == item["id"] and same(e["occurrence"], skipped) for e in inbox):
                        missed.append(_line(item, skipped, "missed", now_local, late_why or (first and _off_why(_at(item, wall)))
                                            or "it was not run that night"))
                    wall = nxt
                item["when"] = wall.isoformat(timespec="seconds")
                at = _at(item, wall)
            else:
                at = _at(item)
                if at > now_at:
                    continue
            occurrence = stamp(at, zone)
            if any(e["id"] == item["id"] and same(e["occurrence"], occurrence) for e in inbox):
                continue
            if _settled(item["id"], occurrence, runs):  # (its line was written, the list not yet put right: a crash between)
                _past(item, items, now_at)
                continue
            if now_at > _until(item, at):  # too late to be worth telling: missed
                if item["repeat"] != "every":  # (a beat that was missed leaves no line: only what it did is its history)
                    missed.append(_line(item, occurrence, "missed", now_local,
                                        late_why or (first and _off_why(at)) or
                                        ("it found no moment before your day began" if item.get("routine") in NIGHT else "")))
                if item["repeat"]:
                    wall = _wall(item)
                    while _at(item, wall) <= now_at:
                        wall = _next(wall, item)
                    item["when"] = wall.isoformat(timespec="seconds")
                else:
                    items.remove(item)
            elif now_at - at >= wait:  # no notice came: Light rings it itself
                inbox.append({"id": item["id"], "occurrence": occurrence, "occurrence_id": "", "by": "light",
                              "received": now_local.astimezone().isoformat(timespec="seconds"),
                              **({"late": late_why} if late_why and (now_at - at).total_seconds() > ASLEEP else {})})
        _panel_seen(inbox, now_local)
        for entry in list(inbox):
            item = by_id.get(entry["id"])
            if item is None or item not in items or item.get("paused"):
                inbox.remove(entry)
                continue
            if _settled(entry["id"], entry["occurrence"], runs):  # (settled already: its line was written before a crash)
                inbox.remove(entry)
                if not any(e["id"] == item["id"] for e in inbox):
                    _past(item, items, now_at)
                continue
            if entry.get("job"):  # (its work is being started: never woken for it again, nor missed, meanwhile)
                continue
            if by := entry.get("presenting"):  # (a telling under way: never sent twice, never missed under it)
                if alive(by):
                    continue
                how, why = _after_crash(item, entry)
                if how == "waiting":
                    continue
                if how:
                    missed.append(_line(item, entry["occurrence"], how, now_local, why, entry.get("by", ""))
                                  | ({"unheard": True} if how == "failed" and not entry.get("shown") else {}))
                    inbox.remove(entry)
                    if not any(e["id"] == item["id"] for e in inbox):
                        _past(item, items, now_at)
                    continue
                for key in ("presenting", "firing_at"):  # (woken once more, now)
                    entry.pop(key, None)
                entry["stopped"] = True
            at = instant(entry["occurrence"], item.get("zone", ""))
            if late_why and "late" not in entry and (now_at - at).total_seconds() > ASLEEP and not entry.get("firing_at"):
                entry["late"] = late_why
            if now_at > _until(item, at) and not entry.get("running"):  # its window ended while it waited
                if item["repeat"] != "every":
                    how = entry.get("notified") or ("told" if entry.get("said") else "missed")
                    missed.append(_line(item, entry["occurrence"], how, now_local,
                                        entry.get("waiting") or entry.get("late") or
                                        ("no call or chat was open" if entry.get("shown") else "") or
                                        ("it found no moment before your day began" if item.get("routine") in NIGHT else ""),
                                        entry.get("by", "")) | {"shown": entry.get("shown", "")})
                inbox.remove(entry)
                if not item["repeat"]:
                    items.remove(item)
                continue
            if item["repeat"] == "every" and not awake(item, now_at):  # (a beat drained after its hour: never at night)
                inbox.remove(entry)
                _past(item, items, now_at)
                continue
            relay = entry.get("said") or entry.get("relay")
            takes = _takes({**item, "to": "telegram"} if relay else item, taker, here)  # (hand_on)
            if entry.get("unsaid"):  # (this Mac shows it, wherever they are; she tries again only where they type or talk)
                takes = taker == "clock" or takes and not quiet
            # (kept for a call or the typed chat, and nobody is there: with a bot too this Mac shows it, never Telegram)
            empty = taker == "telegram" and not item.get("routine") and item.get("to") in ("call", "typed") and here != item["to"]
            if not (takes or empty):
                continue
            if (taker == "clock" or empty) and not item.get("routine"):  # no channel: shown once on this Mac, it waits for one
                if "shown" not in entry and not entry.get("notified") and (entry.get("unsaid") or not entry.get("firing_at")):
                    entry["shown"] = ""  # (a string puts it on the panel's list. Only a timestamp confirms it.)
                    fired.append({**item, "occurrence": entry["occurrence"], "notify_only": True})
                continue
            started = entry.get("firing_at")
            if started and now_local - local(dt.datetime.fromisoformat(started)) < FIRING_RETRY \
                    and (item.get("routine") or entry.get("told") and not entry.get("taker") or alive(entry)):
                continue
            entry.update(firing_at=now_local.isoformat(timespec="seconds"), taker=taker or "", **me())
            fired.append({**item, "occurrence": entry["occurrence"], **{k: entry[k] for k in ("late", "said", "tries", "notified", "told", "what") if entry.get(k)}})
        runs.extend(missed)
        del runs[:-KEPT_RUNS]
    for run in missed:
        if not run["repeat"]:
            _tell_clock("retire", run["id"])
    return fired


def _after_crash(item: dict, entry: dict) -> tuple[str, str]:
    """A moment whose telling was under way when its process ended: work accepted for it (the hand-off keeps the moment
    with its job) settles it as work. Nothing of it was out yet (out_now): woken once more ("", ""). Else whether it reached
    them is not known, and it is never sent again by itself."""
    from core import jobs
    if job := next((j for j in jobs.open_jobs() if j.get("schedule") == item["id"] and not j.get("start_failed")
                    and same(str(j.get("occurrence", "")), entry["occurrence"], item.get("zone", ""))), None):
        if jobs.unstarted(job):  # (no Worker has it yet: starting)
            entry["job"] = job["job_id"]
            return "waiting", ""
        return "work", ""
    if speech := entry["presenting"].get("speech"):
        with jobs._locked(FILE.with_name("telegram-outbox.json"), list, read_only=True) as out:
            parts = [e for e in out if e.get("speech") == speech and e["state"] != "replaced"]
        if parts and all(e["state"] == "sent" and not (e.get("open") or e.get("cut")) for e in parts):
            return "told", ""
        # The sender resumes pending messages itself, except unfinished drafts withdrawn on restart.
        if any(e["state"] in ("sent", "sending", "unknown") or
               e["state"] == "pending" and (not e.get("open") or e.get("cut")) for e in parts):
            entry["presenting"]["out"] = True
    if entry["presenting"].get("out") is False and not entry.get("stopped"):
        return "", ""
    if entry.get("said"):  # (heard on the call it was said on: hand_on)
        return "told", ""
    if entry["presenting"].get("out") is False:
        return "failed", "Viventium AI stopped twice as this was about to be told"
    return "unknown", "its telling was under way when Viventium AI stopped: whether it reached you is not known"


def presenting(schedule_id: str, occurrence: str, on: bool = True) -> bool:
    """A moment's telling is about to go out (on: written before anything is sent, with the process sending it), or
    went nowhere (off). After a crash in between it is settled from what is known (_after_crash).
    False when it is not this one's to present: settled, gone, its work being started, or being presented already."""
    with _locked("runs", "due") as (runs, inbox):
        entry = next((e for e in inbox if e["id"] == schedule_id and same(e["occurrence"], occurrence)), None)
        if entry is None or entry.get("job") or _settled(schedule_id, occurrence, runs):
            return False
        if not on:
            entry.pop("presenting", None)
            return True
        if (by := entry.get("presenting")) and alive(by):  # (this process's other round too: both waited for one pause)
            return False
        entry["presenting"] = {**me(), "at": dt.datetime.now().isoformat(timespec="seconds"), "out": False}
    return True


def telegram_reply(schedule_id: str, occurrence: str, speech: str) -> None:
    """Link this occurrence to its outbox messages before the first one can leave."""
    with _locked("due") as inbox:
        for e in inbox:
            if e["id"] == schedule_id and same(e["occurrence"], occurrence) and e.get("presenting"):
                e["presenting"]["speech"] = speech


def out_now(schedule_id: str, occurrence: str) -> None:
    """Her words for this moment, or what she did for it, are on their way: after a crash it is never told again."""
    with _locked("due") as inbox:
        for e in inbox:
            if e["id"] == schedule_id and same(e["occurrence"], occurrence) and e.get("presenting"):
                e["presenting"]["out"] = True


def hand_on(schedule_id: str, occurrence: str, *, pending: bool = False) -> bool:
    """Said on a call they may have left (Queen.away): Telegram tells it too, at its next look, and only that settles it, as
    with a result (core/jobs.spoken). If only the saved line played, the work is still pending. False without Telegram."""
    from core import jobs
    if "telegram" not in jobs._live(others=True):
        return False
    with _locked("due") as inbox:
        entry = next((e for e in inbox if e["id"] == schedule_id and same(e["occurrence"], occurrence)), None)
        if entry is None:
            return False
        for key in ("presenting", "firing_at"):
            entry.pop(key, None)
        entry["relay" if pending else "said"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return True


def unsaid(schedule_id: str, occurrence: str) -> None:
    """She was woken with this moment and nothing whole reached the person (nobody was there, its work could not start):
    the clock shows its own words on this Mac, once (due). She tries again after FIRING_RETRY where the person types or
    talks, or as soon as they do; never by herself on a page nobody types on."""
    nobody = where(page=False) is None
    with _locked("due") as inbox:
        for e in inbox:
            if e["id"] == schedule_id and same(e["occurrence"], occurrence):
                e.pop("presenting", None)
                e["unsaid"] = True
                if nobody:
                    e.pop("firing_at", None)


def asks_work(item: dict) -> bool:
    """Whether something may be to be done at this moment, beyond telling the person: it was set so, or nobody said (one
    written on the Scheduling page, or set before that was kept with it)."""
    return item.get("work") is not False


def handed(schedule_id: str, occurrence: str, job_id: str) -> None:
    """Its work was handed to this job: the moment stays open under it until it is known what became of its start (starting)."""
    with _locked("due") as inbox:
        for e in inbox:
            if e["id"] == schedule_id and same(e["occurrence"], occurrence):
                e["job"] = job_id


def starting(schedule_id: str, occurrence: str, now: dt.datetime | None = None) -> bool:
    """Whether a moment is still open for the job it was handed to. Once a Worker has that job, or may have it, the moment is
    settled as work and never begun twice; a job that surely never started was one failed try (retry), also after a restart."""
    from core import jobs
    job_id = next((e.get("job") for e in inbox(schedule_id) if same(e["occurrence"], occurrence)), None)
    if not job_id:
        return False
    try:
        job = jobs.peek(strict=True).get(job_id) or {}
    except (OSError, ValueError):  # (not known now: asked again at the next look)
        return True
    if job.get("start_failed"):
        return retry(schedule_id, occurrence, "the work could not start", now, told=True, job=job_id)
    if jobs.unstarted(job):
        return True
    done(schedule_id, occurrence, now, "work", jobs=[job_id])
    return False


TRIES = 3  # a moment whose work could not start is tried this many times, then failed with why


def again_after(moment: dict) -> bool:
    """Whether a moment whose work could not start now is tried again after that: a try is left, and its window still open then."""
    item = next((i for i in _load() if i["id"] == moment.get("id")), None)
    return item is not None and int(moment.get("tries") or 0) + 1 < TRIES and instant(
        moment.get("firing_at") or dt.datetime.now()) + FIRING_RETRY < _until(item, instant(moment["occurrence"], item.get("zone", "")))


def retry(schedule_id: str, occurrence: str, why: str, now: dt.datetime | None = None, told: bool = False,
          *, notified: str = "", job: str = "") -> bool:
    """A moment whose work could not start (no accepted job, or her mind did not answer): tried again after FIRING_RETRY, at
    most TRIES times in all. told: they know that it could not start (a Worker reports its own failure), each job's once (job: the one the moment was handed
    to). A reminder line has its own receipt (notified).
    What they changed of that job's work while it was being started is this turn's work from then on.
    Whether to try again."""
    from core import jobs
    of = jobs.peek().get(job) or {}
    with _locked("due") as inbox:
        entry = next((e for e in inbox if e["id"] == schedule_id and same(e["occurrence"], occurrence)), None)
        if entry is None or job and entry.get("job") != job:
            return False
        entry.pop("job", None)
        entry.pop("presenting", None)
        entry["tries"] = int(entry.get("tries") or 0) + 1
        entry["waiting"] = why
        if told:
            entry["told"] = True
        if entry.get("told"):
            entry["taker"] = ""  # The promised wait belongs to the schedule, even after the call ends.
        if of.get("early"):
            entry["what"] = of["request"]
        if notified:
            entry["notified"] = notified
            entry.pop("relay", None)
        said = entry.get("notified") or ("told" if entry.get("said") else "")
        again_, shown, told = entry["tries"] < TRIES, entry.get("shown"), entry.get("told")
    if not again_:
        done(schedule_id, occurrence, now, "failed" if told else said or "failed", why=f"{why} ({TRIES} tries)",
             unheard=not (said or shown or told) or None)
    return again_


def _past(item: dict, items: list[dict], now_at: dt.datetime) -> None:
    """A moment whose turn is settled: a one-off leaves the list, a repeating one moves to its next turn after now."""
    if not item["repeat"]:
        if item in items:
            items.remove(item)
        return
    wall = _wall(item)
    while _at(item, wall) <= now_at:
        wall = _next(wall, item)
    item["when"] = wall.isoformat(timespec="seconds")


def again(schedule_id: str, occurrence: str = "") -> None:
    """Wake this occurrence again at the next look, not after FIRING_RETRY: talked over, a call that hung up before
    she said it, or a night routine whose turn has come (Sleep ended)."""
    with _locked("due") as inbox:
        for e in inbox:
            if e["id"] == schedule_id and (not occurrence or same(e["occurrence"], occurrence)):
                e.pop("firing_at", None)


def release(taker: str, pid: int | None = None) -> int:
    """A channel that took moments is gone (a call hung up): what it had not finished is woken again at once by
    whoever is there (not one whose work is being started: starting). How many were released."""
    count = 0
    with _locked("due") as inbox:
        for e in inbox:
            if e.get("firing_at") and not e.get("job") and e.get("taker") == taker and (pid is None or e.get("pid") == pid):
                e.pop("firing_at", None)
                count += 1
    return count


def waiting(schedule_id: str, occurrence: str, why: str = "", running: bool | None = None, notified: str | None = None) -> None:
    """Why an occurrence waits (its missed line says so if its window ends), whether its run is going now (a run going is
    never declared missed under it), and what became of its message when only its work may come again (notified)."""
    with _locked("due") as inbox:
        for e in inbox:
            if e["id"] == schedule_id and same(e["occurrence"], occurrence):
                if why:
                    e["waiting"] = why
                if running is not None:
                    e["running"] = running
                if notified is not None:
                    e["notified"] = notified


def passed(schedule_id: str, occurrence: str, now: dt.datetime | None = None) -> None:
    """A beat's ring that came before her own next look (core/routines.NEXT): taken from the inbox and the beat moved
    to its next turn, with no line kept and nothing asked of her mind (her short tick through the day would otherwise
    fill KEPT_RUNS with rings she let pass)."""
    now = local(instant(now or dt.datetime.now()))
    with _locked("list", "due") as (items, inbox):
        inbox[:] = [e for e in inbox if not (e["id"] == schedule_id and same(e["occurrence"], occurrence))]
        item = next((i for i in items if i["id"] == schedule_id), None)
        if item is None or not item["repeat"]:
            return
        wall = _wall(item)
        past = max(instant(now), instant(occurrence, item.get("zone", "")))
        while _at(item, wall) <= past:
            wall = _next(wall, item)
        item["when"] = wall.isoformat(timespec="seconds")


def done(schedule_id: str, occurrence: str, now: dt.datetime | None = None, how: str = "", result: str = "",
         kept: dict | None = None, **extra) -> None:
    """This occurrence was acted on, and how it ended (told, quiet, work, owed, failed, ...): a one-off leaves, a
    repeat moves to its next time after now (so a Mac that was off for three days is reminded once, not three
    times). result: what a night routine handed back, for its history line; extra: more of its line (why, night).
    kept: the moment as it was when its run began (a night routine): its line is written even if it was switched off
    or moved meanwhile. Once per occurrence; one write (the line first)."""
    now = local(instant(now or dt.datetime.now()))
    retire = False
    with _locked("runs", "list", "due") as (runs, items, inbox):
        entry = next((e for e in inbox if e["id"] == schedule_id and same(e["occurrence"], occurrence)), None)
        if entry is not None:
            if extra.get("unheard"):
                _panel_seen([entry], now)
                if entry.get("shown"):
                    extra.pop("unheard")
                    extra["shown"] = entry["shown"]
            inbox.remove(entry)
        item = next((i for i in items if i["id"] == schedule_id), None)
        if _settled(schedule_id, occurrence, runs) or (item is None and not kept):
            return
        zone = (item or kept).get("zone", "")
        if item is None or entry is None and not same(stamp(_at(item), zone), occurrence, zone):
            if not kept:
                return  # (not one of its turns that came: nothing to settle)
            line = _line({**kept, "id": schedule_id}, occurrence, how, now, by=(entry or {}).get("by", ""))
            line.update({k: v for k, v in extra.items() if v not in (None, "")})
            if result:
                line["result"] = result[:1200]
            runs.append(line)
            del runs[:-KEPT_RUNS]
            return
        if not item["repeat"]:
            items.remove(item)
            retire = True
        else:
            wall = _wall(item)
            past = max(instant(now), instant(occurrence, zone))  # (this turn is over, whatever the clocks say)
            while _at(item, wall) <= past:
                wall = _next(wall, item)
            item["when"] = wall.isoformat(timespec="seconds")
        line = _line(item, occurrence, how, now, by=(entry or {}).get("by", ""))
        line.update({k: v for k, v in extra.items() if v not in (None, "")})
        if result:
            line["result"] = result[:1200]
        if (entry or {}).get("late"):
            line.setdefault("late", entry["late"])
        runs.append(line)
        del runs[:-KEPT_RUNS]
    if retire:
        _tell_clock("retire", schedule_id)


def annotate(schedule_id: str, occurrence: str, **fields) -> bool:
    """More on one occurrence's history line, later (Dreaming's note: told, kept, or still waiting in the morning)."""
    with _locked("runs") as runs:
        for run in reversed(runs):
            if run["id"] == schedule_id and same(run.get("due_at") or run["due"], occurrence):
                run.update(fields)
                return True
    return False


def inbox(schedule_id: str | None = None) -> list[dict]:
    """What is waiting in the inbox now (one moment's, or all)."""
    return [e for e in _load("due") if schedule_id is None or e["id"] == schedule_id]


def runs(schedule_id: str | None = None, limit: int = 20) -> list[dict]:
    """What happened to each moment that came, newest first: one moment's, or (None) those of moments that are gone
    (a one-off leaves when it has come; its line stays here)."""
    live = {i["id"] for i in _load()}
    kept = [r for r in _load("runs") if (r["id"] == schedule_id if schedule_id else r["id"] not in live and not r.get("routine"))]
    return list(reversed(kept))[:limit]


NOTED = 600.0  # s: as long her turns are given what could not ring, from the first one that was (an answer may be cut off)


def missed(peek: bool = False) -> list[dict]:
    """The person's own moments that never reached them (not in time, or each try failed) and were shown nowhere, for her
    to say when they next speak: for a week, until a turn of theirs was given them (NOTED). peek: a look that is no turn yet."""
    now = dt.datetime.now().astimezone().timestamp()

    def owed(r: dict) -> bool:  # (an older version kept no word of whether one that had waited here was shown: it may have been)
        return (r["how"] == "missed" and ("shown" in r or not r.get("by")) or r.get("unheard")) and not r.get("shown") \
            and not r.get("routine") and r["repeat"] != "every" and now - instant(r["at"]).timestamp() < 7 * 86400 and now - r.get("noted", now) < NOTED
    found = [r for r in _load("runs") if owed(r)][-8:]
    if not peek and any("noted" not in r for r in found):
        with _locked("runs") as runs:
            for r in runs:
                if any((r["id"], r["due"]) == (f["id"], f["due"]) for f in found):
                    r.setdefault("noted", now)
    return found


if __name__ == "__main__":  # python -m core.schedules: what is set, and what xPerfect has for it
    print(json.dumps({"set": upcoming(True), "clock": "xperfect" if _clock() else "light"}, indent=1))
    if os.environ.get("XPERFECT_API") and _clock():
        from core import xclock
        print(json.dumps(xclock.sync(upcoming(True)), indent=1))
