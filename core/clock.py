"""The clock: every channel wakes the same mind with what came due, through one path.

    .venv/bin/python -m core.clock        (./vx up starts it when Telegram is not connected)

wake_due(queen, taker) is what every channel runs every 20 s: Telegram's clock (chat/telegram.py), a call or the typed
chat while the person is in it (call/agent.py; also as a notice comes, core/doorbell.py). core/schedules.due decides
who takes what: the person's moments go to the channel they are on (a call with them in it, the typed chat around
their turns, else Telegram, else her page open in use), or to the one a moment names; her beat is the always-on
channel's; the night any always-on process starts (brain/night.py).
The same Queen decides what a moment needs (woken): she tells it, starts the work it asks for, or says nothing.

Execution apart from delivery (work started for a moment ran again when her "started" was not sent):
work her reply hands off for a moment settles that moment, as work, once a Worker has its job, whatever
happens to the message that says so; a job that could not start, a hand-off that started nothing, or a mind that did not answer where something was
to be done, is tried again, at most three times; only a message that was not sent is tried again, at the next pause when
she was talked over. A telling is marked as under way
before anything is sent: after a crash it is settled from what is known (its job), woken once more when nothing of it
was out yet, else "unknown", and a message whose delivery is unknown is never sent again by itself. During a call the
call takes a moment exactly when the
channel rule (core/jobs.present) names it: in Talk and in Quiet (what they asked to be told is their own wish; her
own beats and thoughts stay silent there). In Listen it is the channel he is on otherwise.

With no bot this process is the clock (main below). With no call and no page in use nobody can be told at that minute,
so this Mac shows the moment's own words at once, and the moment waits, within its window, for the next call, chat or
page in use, which wakes her with it (before, it became an owed "result" whose words said "start nothing": scheduled
work never started without a bot). A reminder never hangs on a mind: one she was woken with and could not word goes out in
the words kept with it, where she would have told it (woken); one that asks for work does once its tries are over. The
same words are shown on this Mac, once, when that could not be sent either (core/schedules.unsaid). If both clocks ever
ran together nothing would fire twice: a moment is taken under a file lock, once.

Never during a test run (./vx test swaps her agent onto a synthetic state; yours stays as it is).
What every always-on process also looks after is here too (Upkeep), for Telegram's clock and this one.
"""
import asyncio
import contextlib
import datetime as dt
import functools
import logging
import os
import subprocess
import sys
import threading
import time
import zoneinfo
from pathlib import Path

from core.paths import data

from core import jobs, life, schedules, shared
from core.state import call_live

ROOT = Path(__file__).resolve().parents[1]

TICK = 20  # s (as Telegram's clock)
LOCK = data("logs", ROOT) / "tests.lock"  # held by a live ./vx test run (vx: tests_running)
log = logging.getLogger("clock")


def _held_back() -> bool:
    """Whether My days ahead is held back now after a change of theirs (core/life.days_held_back), and can be written
    now: while work of theirs runs on this Mac its writing would only give way to it the whole wait, so it does not
    take the one slot from the five sections then (brain/rounds.yours_here)."""
    from brain import rounds
    try:
        return bool(life.days_held_back(life.in_force())) and not rounds.yours_here()
    except life.Unreadable:
        return False


class Upkeep:
    """What an always-on process looks after every tick, whatever the channel: the Codex and Claude CLIs main
    Viventium shares keep their permissions (core/shared.py), and her Life core view is rebuilt when it is
    stale, its days ahead when a note of them changed or a new day began. Heavy model work waits while a call is on
    (one GPU on local: it slowed her voice), except My days ahead after a correction or a forget of theirs: written
    again at once, during a call too, on this Mac's model behind any turn of theirs."""

    def __init__(self) -> None:
        self.core_job = None  # the Life core rebuild, when one is running

    def __call__(self) -> None:
        try:  # (never in the way of what the clock is for: a reminder still comes due if this fails)
            shared.check()
            from core import attachments
            attachments.upkeep(background=True)  # (what the user sent more than 30 days ago goes, at most once an hour)
            # (one at a time: the five sections first, then My days ahead, each in a process of its own; the
            # conversation reads whatever is written already and never waits for either. My days ahead held back after
            # a change of theirs goes first, during a call too: it is written on this Mac's model behind any turn of
            # theirs, and gives way to one, core/life.refresh_days)
            if self.core_job is None or self.core_job.poll() is not None:
                days = life.days_ahead_is_stale()
                held = days and _held_back()
                from brain import first_context
                # Late grants and an interrupted local pass reuse this one low-priority slot.
                if job := ("days" if held else "" if call_live() else
                           "core" if life.core_is_stale() or first_context.due() else "days" if days else ""):
                    self.core_job = subprocess.Popen([sys.executable, "-m", "core.life", job], cwd=ROOT,
                                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            from brain import acquaint  # (Getting to know you: on unless switched off; a pass in its own process,
            if acquaint.due():           # its first as setup starts on Hybrid, after the first conversation on Local)
                acquaint.start()
            acquaint.unask()             # (nothing is asked: a moment an earlier build left is taken back)
        except Exception:
            log.exception("upkeep")


@functools.cache
def _boot() -> float:
    """When this Mac last started (a lock or pid from before it is stale)."""
    try:
        said = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
        return float(said.split("sec = ")[1].split(",")[0])
    except (OSError, IndexError, ValueError, subprocess.TimeoutExpired):
        return 0.0


def tests_running() -> bool:
    """A live test run holds the lock (vx's own rule: not a lock from before the last restart, not a dead pid)."""
    try:
        made = LOCK.stat().st_mtime
    except OSError:
        return False
    if made < _boot():
        return False
    try:
        os.kill(int((LOCK / "pid").read_text()), 0)
        return True
    except (OSError, ValueError):
        return not (LOCK / "pid").exists() and time.time() - made < 60  # (a run that is just starting)


def app_shows() -> bool:
    """The app runs and shows what comes due: the process that said so lives."""
    try:
        return schedules.alive({"pid": (LOCK.parent / ".reminders-shown-by").read_text()})
    except OSError:
        return False


def show(text: str) -> bool:
    """The app shows it itself while it runs (tools/menubar/main.swift remindersWaiting). Without it, macOS's own
    notification, with the reminder's own words and nothing else: a Mac that never allowed its script tool shows none.
    The words travel as an argument, never inside the script, so nothing in them can be run."""
    if app_shows():
        return False  # (queued for the panel. Its own record says which ones were seen.)
    try:
        return subprocess.run(["osascript", "-e", "on run argv", "-e",
                        'display notification (item 1 of argv) with title "Viventium AI" subtitle "Reminder"',
                        "-e", "end run", text[:240]], stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _notify(item: dict, notify) -> None:
    if notify(item["what"] if item.get("work") else item.get("words") or item["what"]) is not False:
        schedules.shown(item)


def wake(queen, item: dict):
    """A moment has come, in this channel's Queen (Queen.wake is this): a night routine starts in a process of its own
    (brain/night.py), her beat looks up (core/routines.beat), a moment of theirs wakes her (woken)."""
    if item.get("routine") in schedules.NIGHT:
        from brain import night
        night.start(item)
        return None
    if item.get("routine"):
        from core import routines
        return routines.beat(queen, item)
    return woken(queen, item)


def _nights() -> None:
    """A night run whose process ended before its run or its finishing was over is taken up again (brain/night.resume):
    on every look, never only when its own moment comes (a settled Sleep held Dreaming until the next night)."""
    try:
        from brain import night
        night.resume()
    except Exception:  # noqa: BLE001 (never in the way of what the clock is for)
        log.exception("night resume")


def wake_due(queen, taker: str, now: dt.datetime | None = None) -> list[dict]:
    """What came due for this channel, each woken in this channel's Queen (Queen.wake: a night routine starts, a beat
    looks up, a moment of theirs is woken). Run every 20 s by every channel."""
    _nights()
    fired = schedules.due(now or dt.datetime.now(), taker)
    for item in fired:
        if item.get("notify_only"):  # (off the channel's own loop: macOS may take seconds over it)
            threading.Thread(target=_notify, args=(item, show), daemon=True).start()
        else:
            queen.wake(item)
    return fired


async def wake_due_async(queen, taker: str, now: dt.datetime | None = None) -> list[dict]:
    """The call's clock: file work off its audio loop; Queen.wake still runs on that loop."""
    def due():
        _nights()
        return schedules.due(now or dt.datetime.now(), taker)

    fired = await asyncio.to_thread(due)
    for item in fired:
        if not item.get("notify_only"):
            queen.wake(item)
    return fired


def _now_text() -> str:
    """The time now, as every note that tells a model the time says it (her turns, a moment that came, a check-in's
    facts, the greeting's notes: brain/queen._now). This Mac's clock, as before; when her standing view says where they
    are now in a zone that is not this Mac's (core/life.zone_now, core/xclock.zone), their time first, then this Mac's,
    which is still the local time her tools take unless she gives them their zone (schedule's zone, tell_at's offset);
    on a day both clocks read the same it says so, as a time set for another season can still differ."""
    from core import xclock
    here = dt.datetime.now().astimezone()
    mac = here.strftime("%A %Y-%m-%d %H:%M:%S %Z")
    try:
        zone = life.zone_now()
        there = here.astimezone(zoneinfo.ZoneInfo(zone)) if zone and zone != xclock.zone() else None
    except Exception:  # noqa: BLE001 (a view that cannot be read says no zone: this Mac's time, as before)
        return mac
    if there is None:  # (no zone, or this Mac's own)
        return mac
    if there.utcoffset() == here.utcoffset():
        return (f"{mac}; where they are ({zone}) the clock reads the same today, but a time you give your tools for "
                "them takes their zone")
    return (f"{there.strftime('%A %Y-%m-%d %H:%M:%S %Z')} where they are ({zone}); this Mac's clock reads {mac}, the "
            "local time your tools take unless you give them their zone")


def as_shown(at: dt.datetime, now: dt.datetime, region: str = "") -> str:
    """A time as this Mac writes it (macOS's own: twelve or twenty-four hours, the order of a date), with its day where that is
    not today's, as the Scheduling page shows it. region: another than this Mac's own (de_DE)."""
    import ctypes as ct
    ref, made = ct.c_void_p, []
    try:
        cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

        def make(name: str, *args):
            (call := getattr(cf, name)).restype = ref
            if not (got := call(*args)):
                raise OSError(name)
            made.append(ref(got))
            return made[-1]

        def text(words: str):
            return make("CFStringCreateWithCString", None, words.encode(), ct.c_uint32(0x08000100))  # (UTF-8)
        place = make("CFLocaleCreate", None, text(region)) if region else make("CFLocaleCopyCurrent")
        zone = make("CFTimeZoneCreateWithTimeIntervalFromGMT", None, ct.c_double(at.astimezone().utcoffset().total_seconds()))

        def written(shape: str = "") -> str:
            form = make("CFDateFormatterCreate", None, place, ct.c_long(0), ct.c_long(0 if shape else 1))  # (1: its short time)
            cf.CFDateFormatterSetProperty(form, ref.in_dll(cf, "kCFDateFormatterTimeZone"), zone)
            if shape:
                cf.CFDateFormatterSetFormat(form, make("CFDateFormatterCreateDateFormatFromTemplate", None, text(shape), ct.c_ulong(0), place))
            words, out = ct.create_string_buffer(400), make(
                "CFDateFormatterCreateStringWithAbsoluteTime", None, form, ct.c_double(at.timestamp() - 978307200))  # (from 2001 on)
            cf.CFStringGetCString.restype = ct.c_bool
            if not cf.CFStringGetCString(out, words, ct.c_long(400), ct.c_uint32(0x08000100)):
                raise OSError("CFStringGetCString")
            return words.value.decode().replace("\u202f", " ").replace("\xa0", " ")
        days = (now.date() - at.date()).days
        return ("" if not days else "yesterday, " if days == 1 else written("EEEdMMM") + ", ") + written()
    except (OSError, AttributeError, ValueError):
        return at.strftime("%H:%M" if at.date() == now.date() else "%Y-%m-%d %H:%M")
    finally:
        for one in made:
            cf.CFRelease(one)


def own_words(item: dict, now: dt.datetime | None = None) -> str:
    """A reminder no mind words, as it goes out: the line kept with it, else its own text. One that comes late says the time
    it was for (the line was written for that time)."""
    at, here = schedules.local(schedules.instant(item["occurrence"])), schedules.local(schedules.instant(now or dt.datetime.now()))
    text = item.get("words") or item["what"]
    if (here - at).total_seconds() > 120:
        return f"Reminder for {as_shown(at, here)}: {text}"
    return text if item.get("words") else f"Reminder: {text}"


def _work_refused(reason: str, repeat: str) -> str:
    if reason in ("changed", "account_changed", "stale_session"):
        return "Your sign-in has changed. Save the schedule again on the Scheduling page with the account you want."
    if reason in ("signed_out", "revoked", "revocation_unconfirmed", "session_expired", "scope_missing"):
        return "You are signed out. Sign in and save the schedule again."
    again = "Viventium AI will try again at the next scheduled time." if repeat else ""
    if reason == "limited":
        return "The plan has reached its limit. " + (again or "Save the schedule again when the limit resets.")
    if reason == "off":
        return "The plan is turned off. " + (again or "Turn it on and save the schedule again.")
    return "Your sign-in could not be checked. " + (again or "Save the schedule again when it is available.")


def woken(queen, item: dict) -> asyncio.Task:
    """A moment they asked her to keep has come: the same Queen, with her full context, decides (tell them, start the
    work it asks for, or say nothing). Its telling is marked as under way before anything is sent, and as out once
    something is (a crash after that is never a second telling, one before it is no lost one: core/schedules). Work
    settles it only once a Worker has its job, or may have it: until then the moment stays open under that job, and a start that
    failed is one try (core/schedules.starting). So is a hand-off that made no job (core/schedules.retry): once
    she told them, or may have, only the work comes again, never another message about it; a message settles it once delivered; a
    message cut short is tried again at the next pause; one whose delivery is unknown (a reply that raised after it
    began too) is never sent again by itself. Where her mind gave no telling of it, whichever mind and whatever the
    reason (none at all, half of one, or only a look), the words kept with it go out in its place the way hers would have
    (own_words), and their receipt settles it like hers. Work is tried again first. Where nobody said whether there
    is work and the admitted plan fails, there is no model or a limit is reached, only the work waits, even if the
    line's receipt is uncertain. A permanent refusal sends the line at once. If the call switches to Listen, the
    reminder goes back to their current channel."""
    from brain.queen import LOOKS, _read_file, _REPLY, _words, words_only

    from core import chatgpt_authorization as auth

    async def goes_out(speech) -> None:
        """Marked as it happens (schedules.out_now): her words on their way, or something done for it (a look is not, and work
        is known by its saved job). Where
        the channel keeps its own record of what it sent (Telegram), that says it: she counts as speaking there while she writes."""
        with contextlib.suppress(RuntimeError):  # (its call is gone: it goes back by itself)
            while not (any(i.type == "message" or i.type == "function_call" and i.name not in (*LOOKS, "hand_off_to") for i in speech.chat_items)
                       or queen.begun(speech) or queen._receipt is None and queen.session.current_speech is speech
                       and queen.session.agent_state == "speaking"):
                await asyncio.sleep(0.5)
            await asyncio.to_thread(schedules.out_now, item["id"], item["occurrence"])

    @auth.unattended
    async def run() -> None:
        from core import accounts, jobs
        from core.routines import _calls, _delivery, _id, _job, _spoken, accepted
        occurrence = item["occurrence"]
        path = item.get("path") if not item.get("said") else None
        work = schedules.asks_work(item) or any(item.get(k) for k in ("tries", "told", "notified"))
        tries = int(item.get("tries") or 0) + 1

        def begun(starting: bool = False) -> bool:
            return any(j.get("schedule") == item["id"] and schedules.same(str(j.get("occurrence", "")), occurrence)
                       for j in jobs.open_jobs() if not j.get("start_failed") and (starting or not jobs.unstarted(j)))
        if begun():  # (its work was accepted before a restart: settled as work, never run twice)
            await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "work")
            return

        def listens() -> bool:
            return getattr(queen, "mode", "") == "call" and getattr(queen, "call_mode", "talk") == "listen"

        async def display(text: str) -> bool:
            try:
                await queen.show(text)
                return True
            except Exception:  # A closing call cannot confirm a notice.
                log.exception("reminder notice")
                return False

        only_written = queen.only_written or (lambda: False)

        def back() -> None:
            schedules.presenting(item["id"], occurrence, on=False)
            schedules.again(item["id"], occurrence)

        async def line(make) -> tuple:
            """One line of hers from its making to its end (None: none was made), and what became of one that raised, by its
            receipt: it may have gone out ("" for one that ended by itself)."""
            speech, unheard = None, only_written()  # (a talk that goes on while she writes it does not read it to them)
            try:
                # speech_created runs inside make(). Give the wake its own turn before it can claim a pending question.
                current = _REPLY.set((queen, {"turn": queen.turn, "words": {}, "hands_next": ""}))
                try:
                    speech = queen._own(make())
                finally:
                    _REPLY.reset(current)
                speech._unheard = unheard
                # (its hand-off keeps the moment with the job, never run twice, and takes its words. It is this reply's own, not
                # hers: two may be under way at once, and what they ask for meanwhile belongs to none)
                speech._woken = (item["id"], occurrence, str(item.get("what") or ""))
                speech._asked_under = asked or ""  # (its work's result is told under their own request too, Workers.start)
                # Reserve the silent gap at due time, before the longer answer can take the voice.
                if path:
                    if busy and (page := getattr(queen, "played", None)):
                        speech._write_ahead = getattr(page, "ahead", None)
                    prior = getattr(queen.session, "current_speech", None)
                    if (getattr(prior, "_before_sound_start", False) and not getattr(prior, "_due_first", None)
                            and queen._background_step(speech)):
                        prior._due_first = speech
                speech._plain_reminder = not work and _words(words_only(item.get("words") or ""))
                if queen._receipt is not None:  # (before yielding to the sender, even for a line said as written)
                    schedules.telegram_reply(item["id"], occurrence, speech.id)
                going = asyncio.create_task(goes_out(speech))
                try:
                    await speech  # (a failed model reply also ends here: it produced nothing)
                finally:
                    going.cancel()
            except Exception:  # noqa: BLE001
                log.exception("woken")
                return speech, await _delivery(queen, speech) if speech is not None else ""
            return speech, ""

        def called(speech) -> set:
            return {getattr(i, "name", "") for i in speech.chat_items if i.type == "function_call"}

        def worded(speech) -> bool:
            return "send_voice_note" in called(speech) or \
                any(i.type == "message" and _words(i.text_content) for i in speech.chat_items)

        async def final_failure(reason: str = "") -> None:
            if reason:
                text = why = reason
                if not (item.get("notified") or item.get("told")):
                    if queen.mode == "call" and _words(words_only(item.get("words") or "")):
                        await line(lambda: queen.session.say(item["words"]))
                    else:
                        text = f"{own_words(item)}\n{why}"
            else:
                text = "I could not check the file." if path else f'I could not start the work for "{item["what"]}".'
                why = "the file check failed" if path else "the work could not start"
                count = "1 try" if tries == 1 else f"{tries} tries"
                why = f"{why} ({count})"
            if queen.mode == "call":
                written = await display(text)
                missed = bool(reason) or not written  # The reason was never spoken.
            else:
                notice, broke = await line(lambda: queen.session.say(text))
                missed = (broke or (await _delivery(queen, notice) if notice is not None else "refused")) == "refused"
                if missed and not (item.get("notified") or item.get("told")):
                    await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)
                    return
            await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "failed",
                                    why=why, unheard=missed or None)

        def cannot(speech) -> bool:
            """Whether her mind gave no telling of it: none was made, it failed (half a reminder is none), or it only looked.
            Not where she chose to say nothing, work of hers was asked for, or she was interrupted."""
            if speech is None:
                return True
            calls = called(speech)
            if speech.interrupted or calls & {"no_reply", "hand_off_to"} or getattr(speech, "_silent", False) is True or accepted(speech):
                return False
            return broke == "refused" if broke else getattr(speech, "_broke_off", False) is True \
                or calls <= set(LOOKS) and not worded(speech)
        # LiveKit queues the sound behind the current reply. Start the requested check at its own time.
        current = getattr(getattr(queen, "session", None), "current_speech", None)
        asked = item.get("asked_under") if not item.get("said") else None
        busy = queen._receipt is None and current is not None and not (item.get("told") or item.get("notified"))
        if not path and not busy:
            await queen._quiet()
        if schedules._settled(item["id"], occurrence):
            return
        if listens():
            schedules.again(item["id"], occurrence)  # (Listen: the user's current channel takes it, core/schedules.where)
            return
        # Only this plan needs the original sign-in. Another AI can still take the request.
        plan, refusal = await asyncio.to_thread(auth.check_job, asked) if asked else (None, "")
        if path:
            try:
                result = await _read_file(queen, path)
            except (OSError, ValueError):
                result = "The file could not be read."
        # Claim before displaying anything, including a notice while another answer plays.
        if not await asyncio.to_thread(schedules.presenting, item["id"], occurrence):
            return  # (another process is telling it, or it was settled meanwhile)
        if listens():  # (it went to Listen meanwhile)
            back()
            return
        shown = False
        if busy:
            shown = not path and not item.get("work") and await display(own_words(item))
            if not path:
                try:
                    await queen._quiet()
                except (RuntimeError, asyncio.CancelledError):
                    back()
                    raise
                if not any(schedules.same(e["occurrence"], occurrence) for e in await asyncio.to_thread(schedules.inbox, item["id"])):
                    return  # Cancelled or paused while waiting for the voice.
                if listens():
                    back()
                    return
                if shown and not work and only_written():
                    await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "told")
                    return
        queen.record("woken", schedule={k: item.get(k) for k in ("id", "what", "when", "repeat", "occurrence")})
        at = schedules.instant(occurrence)
        behind = (schedules.instant(dt.datetime.now()) - at).total_seconds()
        late = (f" It came due at {schedules.local(at).strftime('%H:%M')}" + (f" ({item['late']})" if item.get("late") else "")
                + ".") if behind > 120 else ""
        # ("put it up" names nothing once other work lies between; the line she wrote then does. Where work was asked for, that
        # line only says she could not look.)
        kept = "" if item.get("work") or path or item.get("notified") or not item.get("words") else (
            f" What you wrote for it then: \"{item['words']}\".")
        act = "Act on it now: tell the user, start a Worker if it needs work, or call no_reply."
        if item.get("said"):  # (core/schedules.hand_on: whatever else it asked for was done there)
            act = "You said it on a call they may have left: only tell them here too."
        if item.get("notified"):
            act = "Do not repeat the reminder. Do only the work it asks for. If there is none, call no_reply."
        last_try = item.get("told") and tries >= schedules.TRIES
        options = {"plan": plan} if plan else {}
        if path:
            import json
            from livekit.agents.llm import FunctionCall, FunctionCallOutput
            chat = options["chat_ctx"] = queen.chat_ctx.copy()
            # The live question has its own answer in flight. It is not another request for this check.
            if active := getattr(getattr(queen.session, "current_speech", None), "_typed_line", None):
                chat.items[:] = [i for i in chat.items if i.id != active]
            call = FunctionCall(name="read_file", call_id="call_" + item["id"], arguments=json.dumps({"path": path}))
            chat.items.extend([call, FunctionCallOutput(name=call.name, call_id=call.call_id, output=result, is_error=False)])
        while True:
            given_up = notify = False
            speech, broke = await line(lambda: queen._reply(**options, instructions=(
                f"It is {_now_text()}. A moment you scheduled has come: \"{item['what']}\" (set for {item['when']}).{kept}{late} {act}")))
            if not cannot(speech):
                break
            if listens() or queen.taking_up():  # (or words of theirs came meanwhile: their answer is first)
                back()
                return
            # (what is to be done at it may begin yet, unless something of it was done already)
            if not item.get("said") and work and (speech is None or called(speech) <= set(LOOKS)):
                if last_try and speech is not None:
                    return await final_failure()
                if item.get("notified") or item.get("told"):
                    if speech is None:
                        back()
                    else:
                        await asyncio.to_thread(schedules.retry, item["id"], occurrence, "the reply broke off")
                    return
                given_up = speech is not None and (tries >= schedules.TRIES or getattr(speech, "_standing_no", False) is True)
                if given_up and item.get("work") and refusal and plan is None:
                    plan = await asyncio.to_thread(auth.own_job, asked)
                    if plan is not None:  # The original sign-in recovered while another AI had its chance.
                        options["plan"] = plan
                        continue
                    reason = _work_refused(refusal, item.get("repeat", ""))
                    return await final_failure(f"The work could not start. {reason}")
                status = getattr(speech, "_mind_status", None)
                notify = speech is not None and not given_up and item.get("work") is None and (
                    plan is not None or status == 404 or accounts.failure_of(status, subscription=True) in accounts.LIMITED)
                if not given_up and not notify:
                    await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)
                    if speech is not None:  # (nobody said there is work in it: only what is known)
                        await asyncio.to_thread(schedules.retry, item["id"], occurrence,
                                                "the work could not start" if item.get("work") else "the reply broke off")
                    return
            if path and given_up and not item.get("words"):
                return await final_failure()
            text = own_words(item)
            if queen.mode == "call":
                words = item.get("words") or ""
                if not _words(words_only(words)):
                    if not shown and not await display(text):
                        await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)
                    elif notify:
                        await asyncio.to_thread(schedules.retry, item["id"], occurrence, "the reply broke off", notified="told")
                    elif given_up and item.get("work"):
                        await final_failure()
                    else:
                        await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "told")
                    return
                if not shown and text != words:
                    await display(text)
                text = words
            speech, broke = await line(lambda: queen.session.say(text))
            if speech is None:  # (no way out: nothing was sent, woken again)
                await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)
                return
            break
        said = worded(speech)
        stopped = said and getattr(speech, "_person_stopped", False)
        # Its work has a job: the moment stays open under it until a Worker has it, whatever becomes of the message.
        held = await asyncio.to_thread(schedules.starting, item["id"], occurrence)
        started = accepted(speech)
        refused = any(_job(_id(call)).get("start_failed") for call in _calls(speech)) or any(  # (counted already: Workers._failed)
            (e.get("tries") or 0) > (item.get("tries") or 0) for e in schedules.inbox(item["id"]) if schedules.same(e["occurrence"], occurrence))
        if not stopped and (held or refused):
            if said:  # (only the work may come again, also while her words are still on their way)
                await asyncio.to_thread(schedules.waiting, item["id"], occurrence, notified="unknown")
                got = await _delivery(queen, speech)
                await asyncio.to_thread(schedules.waiting, item["id"], occurrence,
                                        notified={"delivered": "told", "refused": ""}.get(got, "unknown"))
            return
        if started:
            await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "work", jobs=started)
            return
        if broke == "refused":  # (it raised, and nothing of it went out)
            await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)
            return
        if broke and not notify:  # (it raised after it began: it may have gone out, never resent)
            await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "told" if item.get("said") else "unknown",
                                    why="the reply broke after it began")
            return
        calls = called(speech)
        if stopped:  # (they pressed Stop on it: told, never begun again; its job goes on, also one still being started)
            await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "work" if begun(starting=True) else "told",
                                    why="you pressed Stop on it")
            return
        if speech.interrupted:  # talked over, or stopped before a word of it: tried again at the next pause, on this path
            back()
            return
        if given_up and item.get("work") or "hand_off_to" in calls:  # (no receipt: the work could not start)
            got = await _delivery(queen, speech) if said else ""
            if given_up and got in ("delivered", "unknown"):  # (its line says nothing of that: she says so when they next speak)
                await asyncio.to_thread(schedules.done, item["id"], occurrence, None, "failed", unheard=True,
                                        why="the work could not start, only its line went out")
                return
            if got in ("delivered", "unknown"):  # (she told them, or may have: only the work comes again)
                await asyncio.to_thread(schedules.retry, item["id"], occurrence, "the work could not start", told=True,
                                        notified="told" if got == "delivered" else "unknown")
                return
            if last_try:
                return await final_failure()
            if not item.get("told"):  # (nothing was said)
                await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)
            await asyncio.to_thread(schedules.retry, item["id"], occurrence, "the work could not start")
            return
        if said or broke:
            await asyncio.to_thread(schedules.out_now, item["id"], occurrence)
            got = broke or await _delivery(queen, speech)
            if got == "refused":
                await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)
                return  # (stays: woken again; nothing was sent)
            if got == "delivered" and not item.get("to") and queen.away is not None and queen.away() \
                    and await asyncio.to_thread(schedules.hand_on, item["id"], occurrence, pending=notify):
                return  # (played whole into a room they may have left: Telegram tells it too, as with a result)
            how = "told" if got == "delivered" or item.get("said") else "unknown"
            if notify:
                await asyncio.to_thread(schedules.retry, item["id"], occurrence, "the reply broke off", notified=how)
            else:
                # A pending check showed the request. Its answer is new even if they dismissed that request.
                key = f"{item['id']} {occurrence}"
                words = ""
                if how == "told" and (getattr(speech, "_unheard", False) or only_written()):
                    if item.get("work"):
                        key += " answer"
                        words = _spoken(speech)
                    elif not any("shown" in e for e in schedules.inbox(item["id"]) if schedules.same(e["occurrence"], occurrence)):
                        words = item.get("words") or item["what"]
                await asyncio.to_thread(schedules.done, item["id"], occurrence, None, how)
                if words:
                    await asyncio.to_thread(jobs.beside, key, words)
            return
        if calls or getattr(speech, "_silent", False) is True:  # (no_reply, called or written, or another tool: nothing to tell)
            how = "failed" if item.get("told") else item.get("notified") or ("told" if item.get("said") else "quiet")
            await asyncio.to_thread(schedules.done, item["id"], occurrence, None, how, why=item.get("told") and "the work could not start")
            return
        await asyncio.to_thread(schedules.unsaid, item["id"], occurrence)  # (nothing came out: woken again)
    return asyncio.create_task(run())


def tick(now: dt.datetime, notify=None) -> list[dict]:
    """The clock with no bot: every moment that has come for it. A night routine starts (it needs no channel); her
    beat has no conscious mind awake to look up, and says so; a moment of yours is shown on this Mac, once, and waits
    for the next call or chat (notify: what shows it; this Mac's own notification unless a test says otherwise)."""
    notify = notify or show
    _nights()
    fired = schedules.due(now, "clock")
    for item in fired:
        if item.get("routine") in schedules.NIGHT:  # the night needs no channel: a Worker does it (brain/night.py)
            from brain import night
            night.start(item)
            continue
        if item.get("routine"):  # her own beat: with no bot there is no conscious mind awake to look up, and no channel
            schedules.done(item["id"], item["occurrence"], now, "nochannel")
            continue
        if item.get("notify_only"):
            _notify(item, notify)
    return fired


def once(now: dt.datetime, upkeep=None, notify=None) -> list[dict]:
    """One round of the clock; nothing at all while a test run holds the lock."""
    if tests_running():
        return []
    try:
        jobs.awaiting()  # (for this Mac's app: what is done with nobody there to say so)
    except Exception:  # (never in the way of what comes due)
        log.exception("awaiting")
    if upkeep:
        upkeep()
    return tick(now, notify)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    upkeep = Upkeep()
    log.info("ready (no Telegram bot: what comes due is shown on this Mac and waits for the next call or chat)")
    whole = 0.0  # (when the upkeep is next: a look that comes before, for a moment, is for the moment alone)
    while True:
        try:
            now = time.monotonic()
            full = now >= whole
            if full:
                whole = now + TICK
            for item in once(dt.datetime.now(), upkeep if full else None):
                log.info("due: %s (%s)", item["id"], item["repeat"] or "once")  # (never its words)
        except Exception:
            log.exception("clock")
        time.sleep(schedules.rest(min(TICK, max(whole - time.monotonic(), 0.05))))


if __name__ == "__main__":
    main()
