"""Your accounts as Viventium last found them: each route it uses (a Worker's subscription, the mind's key), whether
it is answering, and if not, why, typed (a limit, a log-in needed, not answering) and since when. Written where it
is learned: a Worker's route found down or a job done on it (brain/queen.py, Workers), the mind set aside by its
backup or taken back (queen_llm). Read by the settings page, which shows it on the account. Typed facts only,
never a provider's words or a key.

Which accounts you turned off is not kept here: that is a choice of yours, kept with your other choices
(settings/service.py)."""
import asyncio
import fcntl
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from threading import BoundedSemaphore

from core.state import STATE_ROOT, closed_file

FILE = STATE_ROOT / "core" / "accounts.json"

# Captured when a request starts, never a process-wide readiness switch. A time limit on
# unattended writing says nothing about whether the account can answer its human.
BACKGROUND_WRITE: ContextVar[bool] = ContextVar("background_write", default=False)


@contextmanager
def background_write():
    """Scope unattended writing without hiding provider refusals or attended failures."""
    token = BACKGROUND_WRITE.set(True)
    try:
        yield
    finally:
        BACKGROUND_WRITE.reset(token)


# A Worker's harness, as the account it runs on (settings/catalog.py ACCOUNTS: plan ids)
PLANS = {"claude-code": "claude", "codex-cli": "codex", "grok-build": "grok"}
# A sign-in Light makes itself, for her mind (core/grok_sign_in): its own account, apart from the Worker's plan of the
# same provider (a Grok Build job done never clears what her mind's sign-in was last found)
OWN = {"grok_mind", "chatgpt_mind"}
# A harness with two sign-ins: a job the person asks for runs on their chat's own, and a run nobody asked for (Sleep,
# Dreaming, a cortex) reads the program's own. That second one missing is kept apart, under this name, written and read
# only for such a run (alone=True): it says nothing of the person's own jobs. Before, one night routine that found it
# missing put Grok behind an account at its limit for a day, and they were told to sign in to a Grok that answered.
ALONE = {"grok-build": "workers:grok"}
# xPerfect's typed failure classes, as one word for the page
OUT = "provider_payment_required"  # (a plan with nothing left: its credit, a full week, or no such plan at all: its provider's one no, no time with it)
LIMITED = {"provider_rate_limited", "provider_quota_exhausted", OUT}
SIGN_IN = {"provider_auth_missing", "provider_unauthorized",
           "provider_connected_account_reconnect_required"}  # (a connected account that must sign in again)
REFUSED = {"provider_forbidden"}  # (the key is known and valid, but not allowed this: its permissions, at the provider)


# A question gives local bookkeeping a short deadline, including file I/O.
_QUESTION_TIME = 0.025
_files = ThreadPoolExecutor(max_workers=2, thread_name_prefix="account-state")
_slots = BoundedSemaphore(2)
_deadline = ContextVar("account_deadline", default=None)


def _question_io(function, args, kwargs):
    deadline = time.monotonic() + _QUESTION_TIME
    if not _slots.acquire(blocking=False):
        return None, deadline

    def run():
        token = _deadline.set(deadline)
        try:
            if time.monotonic() >= deadline:
                raise TimeoutError
            return function(*args, **kwargs)
        finally:
            _deadline.reset(token)

    try:
        future = _files.submit(run)
    except RuntimeError:
        _slots.release()
        return None, deadline
    future.add_done_callback(lambda _: _slots.release())
    return future, deadline


def during_question(function, *args, default=None, **kwargs):
    future, deadline = _question_io(function, args, kwargs)
    if future is None:
        return default
    try:
        return future.result(timeout=max(0, deadline - time.monotonic()))
    except OSError:
        return default


async def during_question_async(function, *args, default=None, **kwargs):
    future, deadline = _question_io(function, args, kwargs)
    if future is None:
        return default
    try:
        return await asyncio.wait_for(asyncio.wrap_future(future), max(0, deadline - time.monotonic()))
    except OSError:
        return default


@contextmanager
def _lock(mode):
    deadline = _deadline.get()
    path = FILE.with_suffix(".lock")
    if path.exists() and not path.is_file():
        raise OSError("Invalid account lock")
    with closed_file(path, "a+") as lock:
        fcntl.flock(lock, mode | (fcntl.LOCK_NB if deadline is not None else 0))
        yield


def _read():
    known = json.loads(FILE.read_text()) if FILE.is_file() else {}
    if not isinstance(known, dict):
        return {}
    if "sign_in_answers" in known:
        answers = known["sign_in_answers"]
        known["sign_in_answers"] = {key: stamp for key, stamp in answers.items()
                                    if type(stamp) in (int, float) and 0 <= stamp <= sys.float_info.max
                                    } if isinstance(answers, dict) else {}
    for key, row in list(known.items()):
        if key.startswith(("plan:", "account:", "key:", "signin:", "program:")):
            if not isinstance(row, dict) or not all(
                type(row[field]) in (int, float) and 0 <= row[field] <= sys.float_info.max
                for field in ("seen", "since", "answered") if field in row
            ) or ("state" in row and not isinstance(row["state"], str)):
                del known[key]
    if "rechecked" in known:
        stamps = known["rechecked"]
        known["rechecked"] = {key: stamp for key, stamp in stamps.items()
                              if type(stamp) in (int, float) and 0 <= stamp <= sys.float_info.max
                              } if isinstance(stamps, dict) else {}
    if "added" in known:
        groups = known["added"]
        known["added"] = {
            provider: [row for row in rows if isinstance(row, dict)
                       and all(isinstance(row.get(k), str) and row[k] and "\x00" not in row[k] for k in ("id", "home"))
                       and os.path.isabs(row["home"]) and isinstance(row.get("label", ""), str)]
            for provider, rows in groups.items() if isinstance(rows, list)
        } if isinstance(groups, dict) else {}
    return known


@contextmanager
def _locked():
    with _lock(fcntl.LOCK_EX):
        try:
            known = _read()
        except (ValueError, RecursionError):
            if _deadline.get() is not None:
                raise OSError("Unreadable account state") from None
            known = {}
        yield known
        deadline = _deadline.get()
        if deadline is not None and time.monotonic() >= deadline:
            return
        tmp = FILE.with_suffix(".tmp")
        if tmp.exists() and not tmp.is_file():
            raise OSError("Invalid account file")
        with closed_file(tmp, "w") as out:
            out.write(json.dumps(known, indent=1))
        if deadline is None or time.monotonic() < deadline:
            tmp.replace(FILE)


def route(harness_or_name: str) -> str:
    """The account a route is: "plan:claude" for a Worker's harness on this Mac's own sign-in, "account:<id>" for an
    account connected in xPerfect ("claude-code@<id>"), "signin:grok_mind" for a sign-in Light made itself (OWN), or
    "key:OPENAI_API_KEY" for a key's name."""
    if harness_or_name in OWN:
        return f"signin:{harness_or_name}"
    harness, _, account = harness_or_name.partition("@")
    if account and harness in PLANS:
        return f"account:{account}"
    if harness_or_name in PLANS:
        return f"plan:{PLANS[harness_or_name]}"
    return harness_or_name if ":" in harness_or_name else f"key:{harness_or_name}"


# xPerfect's typed classes for a Worker's program itself, not an account of it: it is not there or too old by its own
# answer, or it gave none in time at its start. No account of that program can run a job then.
PROGRAM = frozenset({"runtime_dependency_missing", "runtime_not_answering"})
PROGRAM_REST = 600.0  # (long enough that jobs do not wait for it again one by one, short enough to notice it is back)


def kind(failure_class: str) -> str:
    return ("limited" if failure_class in LIMITED else "sign_in" if failure_class in SIGN_IN
            else "refused" if failure_class in REFUSED else "down")


def failure_of(status: int, subscription: bool = False) -> str:
    """A provider's own HTTP status, as a failure class (never its wording): 401 a log-in or key needed, 403 refused for
    this key or account, 429 its limit; for a subscription Light signs in to itself (OWN) 402 too, its plan's limit
    (reported on xAI's subscription route); anything else is not answering (a key allowed only the voice
    endpoint was shown as "not answering" while every chat turn was refused)."""
    known = {401: "provider_unauthorized", 403: "provider_forbidden", 429: "provider_rate_limited",
             **({402: OUT} if subscription else {})}
    return known.get(status, "")


# A provider's own typed code that says more than the HTTP status it came with, as the status that means it: xAI answers a
# plan that has no credits left with 403, the status of a sign-in it refuses, and names the difference in its code alone.
CODE_STATUS = {"personal-team-blocked:spending-limit": 402}


def codes(body) -> set:
    """A provider's own error codes in its answer's body, by its structure only: "code" and "type", at its top and in
    its "error" object (the OpenAI SDK keeps the inner object, Anthropic's the whole answer, a redacted one is JSON
    text). Never its message."""
    if isinstance(body, (str, bytes)):
        try:
            body = json.loads(body)
        except ValueError:
            return set()
    found, places = set(), [body]
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        places.append(body["error"])
    for place in places:
        if isinstance(place, dict):
            found |= {str(place[k]) for k in ("code", "type") if isinstance(place.get(k), (str, int))}
    return found


def status_meant(status: int, error) -> int:
    """The status of a provider's refusal, or the one its own code means (CODE_STATUS). error: the OpenAI SDK's own, or
    LiveKit's made from it. Read from the answer as it came: the SDK keeps only what stands under "error", and a code
    beside it is lost."""
    for each in (error, getattr(error, "__context__", None)):
        try:
            raw = each.response.text
        except Exception:  # noqa: BLE001 (no answer behind it, or one not read: what the SDK kept)
            raw = getattr(each, "body", None)
        for code in codes(raw):
            if code in CODE_STATUS:
                return CODE_STATUS[code]
    return status


# Why there is no reply when no mind of theirs can give one, and the one thing that helps: one sentence, the same at a start
# (settings/probe.py), on her page, on a call and in Telegram (brain/queen.plan_resting_words).
PLAN_NAMES = {"chatgpt_plan": "ChatGPT plan", "claude_plan": "Claude plan", "xai_plan": "Grok plan"}
CONNECT = "connect another account in Settings, Accounts."
PLANS_SAID = (("out", "has nothing left right now", "have nothing left right now"), ("limited", "is at its limit", "are at their limits"), ("refused", "refused this", "refused this"),
              ("sign_in", "needs you to sign in again", "need you to sign in again"), ("down", "is not answering", "are not answering"))


def out_or(failure_class: str) -> str:
    """kind(), and "out" for a plan with nothing left: another account helps at once there, and waiting only may."""
    return "out" if failure_class == OUT else kind(failure_class)


def when(end, dated=False) -> str:
    """When a limit resets, in their own hours, the day with it on another day (dated: always, for words that are kept and
    read later); "" when it is not known or over."""
    end, now = float(end or 0), time.time()
    if end <= now:
        return ""
    day = dated or time.localtime(end)[:3] != time.localtime(now)[:3]
    return time.strftime("%b %-d at %-I:%M %p" if day else "at %-I:%M %p", time.localtime(end))


def plans_out(found: dict, end: float = 0, dated=False, asked=True) -> str:
    """found: each plan that cannot answer ("xai_plan") and why (out_or()), in their order; end: the first reset among
    them, where each provider gave one (dated: when()). "" when it names none. A limit resets by itself, so nobody is sent
    to connect or buy anything for it; a sign-in beside it helps at once, and so may one that only failed just now
    ("down"): no time is said then, and alone it is no reason (""). asked: whether they asked for this reply, so that asking
    again is theirs to do."""
    if set(found.values()) <= {"", "down"}:
        return ""
    parts = []
    for state, one, more in PLANS_SAID:
        names = [f"your {PLAN_NAMES[plan]}" for plan, why in found.items() if why == state and plan in PLAN_NAMES]
        if names:
            parts.append(" and ".join(filter(None, (", ".join(names[:-1]), names[-1]))) + f" {more if names[1:] else one}")
    said = " and ".join(parts)
    if said and "down" in found.values():
        return f"{said[0].upper()}{said[1:]}: {'ask again, or ' if asked else ''}{CONNECT}"
    if said and "limited" in found.values() and "sign_in" not in found.values():
        who, whose = ("It", "its") if len(found) == 1 else ("Viventium AI", "a")
        return f"{said[0].upper()}{said[1:]}. {who} answers again {when(end, dated) or f'once {whose} limit resets'}."
    if said and set(found.values()) == {"out"}:
        again = "They may answer again when their limits reset" if len(found) > 1 else "It may answer again when its limit resets"
        return f"{said[0].upper()}{said[1:]}. {again}. To go on sooner, {CONNECT}"
    help = "open Settings, Accounts." if parts and set(found.values()) <= {"sign_in", "limited"} else CONNECT
    return f"{said[0].upper()}{said[1:]}: {help}" if said else ""


# Her mind as the last start found it (vx mind_answers keeps its verdict in logs/mind-answer: what happened on its first
# line, the profile it is of on its second), and when her mind last gave a word on any channel (kept here by
# brain/queen.py bounded, as each step of hers ends). Her page reads both by the same rule (call/ui app/api/token/mind.ts).
ANSWERED = STATE_ROOT / "core" / "mind-answered"
FIRST_FAILURE = ANSWERED.with_name("mind-first-failure")
NEEDS_CHANGE = ("sign_in", "refused")  # (kind(): a key or a sign-in needed, or refused for this key or account)


def mind_answered(answered_by: tuple[str, str] | None = None) -> None:
    """Her mind gave a word, now: the start's verdict older than this no longer stands (mind_down)."""
    try:
        closed_file(ANSWERED, "a").close()
        os.utime(ANSWERED)
        if answered_by is not None:
            provider, model = answered_by
            with _locked() as known:
                known["mind_last"] = {"profile": os.environ.get("PROFILE", ""), "provider": provider, "model": model}
    except OSError:
        pass  # (how she was last found is never her answer's concern)


def mind_first_failure(error: Exception) -> None:
    """Persist the safe reason for a definitive failure of an attended plan request."""
    from core.chatgpt_sign_in import STOP_WORDS

    state = getattr(error, "plan_state", "")
    if state not in ("refused", "unauthorized", "stale_session", "session_expired", "grant_changed",
                     "consent_changed", "account_changed", "signed_out", "scope_missing", "off",
                     "revoking", "revoked", "revocation_unconfirmed", "model_unavailable"):
        return
    try:
        with closed_file(FIRST_FAILURE) as out:
            out.write(STOP_WORDS[state] + "\n")
    except OSError:
        pass


def last_mind(profile: str) -> dict:
    last = states().get("mind_last") or {}
    return last if last.get("profile") == profile else {}


def mind_down() -> bool:
    """Whether the start's verdict, as it stands, says her mind cannot answer until something is changed: this Mac could
    not run its model ("load"), or her provider refused it or needs a key or a sign-in (its own status, as failure_of
    classes it). A server error, a limit, no connection, no word or no answer in time may pass by itself: never (before, a
    startup 503 left "choose another mind" after the provider came back). And only while it is of the
    profile running now (logs/profile: no marker, no profile in it, another profile's: it does not count), no older than
    her agent's start (logs/agent.pid, written as it starts) and newer than her last answer on any channel. Its
    structure only, never its words."""
    from speech import live
    logs = live.data("logs", live.home())  # (an installed copy's are in the home beside its code)
    try:
        said = (logs / "mind-answer").read_text().splitlines()
        written = (logs / "mind-answer").stat().st_mtime
        profile = (logs / "profile").read_text().strip()
    except OSError:
        return False
    what = said[0].split() if said else []
    if not what or not profile or len(said) < 2 or said[1].strip() != profile:
        return False
    if not (what[0] == "load" or what[0] == "refused" and len(what) > 1 and what[1].isdigit()
            and kind(failure_of(int(what[1]))) in NEEDS_CHANGE):
        return False
    for later in (logs / "agent.pid", ANSWERED):
        try:
            since = later.stat().st_mtime
        except OSError:
            continue
        if since > written if later.name == "agent.pid" else since >= written:
            return False
    return True


# How long xPerfect closes a route whose provider gave no time. It writes that as it writes a provider's reset (ISO 8601).
OWN_PAUSE = 300.0
PAUSE_READ = 30.0  # (Light reads it within this long: an earlier end is a reset its provider gave)


def _epoch(value) -> float | None:
    """A provider's reset time as xPerfect gives it (an ISO 8601 time, its run's provider_route_cooldown_until) or as a
    number of seconds since 1970, else None. Never made up from words."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        from datetime import datetime, timezone
        when = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return None


def down(name: str, failure_class: str = "", seen: float | None = None, by: str = "", until=None,
         alone: bool = False, whose: str = "") -> None:
    """This account was found not answering (a Worker's route down, the mind set aside), as of now. seen (a sign-in Light
    makes itself, OWN, whose finding is kept behind the answer): when it was found; a finding older than its last answer
    is dropped, never written over it. by: what found it, where not a turn of her mind's ("voice": her voice's own
    provider, call/voice_key.py); the page counts a key's fault only while that use is chosen.
    until: when its provider said it answers again (a limit's reset, as xPerfect kept it: resting). One that may be
    xPerfect's own pause (OWN_PAUSE) is marked so ("unnamed"), for the page alone. Found again in the
    same state, it keeps what it had: the reset already known (a finding without a time never erases a later one) and
    whether it was told (tell_once); another state starts afresh. A program's own trouble (PROGRAM) is kept for the
    program, never against an account of it. alone: found by a run nobody asked for (ALONE). whose: the person and
    workspace it was found for, where the program named them (a hash, codex_plan)."""
    if failure_class in PROGRAM:
        key = "program:" + name.partition("@")[0]
        with _locked() as known:
            same = key in known
            known[key] = {"state": "down", "seen": time.time()}
        if not same:
            _note(key, name, "down")
        return
    key = ALONE.get(name, "") if alone and kind(failure_class) == "sign_in" else ""
    key = key or route(name)
    with _locked() as known:
        last = known.get(key, {})
        answers = known.get("sign_in_answers")
        answered = answers.get(key, 0) if isinstance(answers, dict) else 0
        if type(answered) not in (int, float):
            answered = 0
        if seen is not None and max(answered, float(last.get("answered") or 0)) >= seen:
            return
        at = time.time() if seen is None else seen
        if float(last.get("seen") or 0) > at:
            return
        state = kind(failure_class)
        same = last.get("state") == state
        ends = [t for t in (_epoch(until), _epoch(last.get("until")) if same else None) if t is not None and t > at]
        left = max(ends) - at if ends else 0.0
        unnamed = left and (isinstance(until, str) and OWN_PAUSE - PAUSE_READ < left <= OWN_PAUSE
                            or same and last.get("unnamed") and max(ends) == _epoch(last["until"]))  # (that pause, met again)
        harness = name.partition("@")[0]
        known[key] = {"state": state, "since": (last.get("since") if same else None) or at, "seen": at,
                      **({"out": True} if failure_class == OUT else {}),
                      **({"by": by} if by else {}), **({"of": harness} if harness in PLANS else {}),
                      **({"until": max(ends)} if ends else {}), **({"unnamed": True} if unnamed else {}),
                      **({"whose": whose or last["whose"]} if whose or same and last.get("whose") else {}),
                      **({"told": last["told"]} if same and last.get("told") else {}),
                      **({"probed": last["probed"]} if same and last.get("probed") else {})}
    if not same:
        _note(key, name, state)


def up(name: str, seen: float | None = None, alone: bool = False) -> None:
    """This account answered again (a job done on it, the mind taken back). seen (OWN, kept behind the answer): when it
    answered, kept so a failure found earlier but written later never lands over it. alone: a run nobody asked for was
    done on it, or its program's own sign-in was just made (ALONE): that sign-in is there, and when is kept."""
    key = route(name)
    sign_in = key == "plan:claude" or key.startswith("account:")
    if sign_in:
        seen = time.time() if seen is None else seen
    with _locked() as known:
        runs = known.pop("program:" + name.partition("@")[0], None)
        if alone and name in ALONE:
            known[ALONE[name]] = {"answered": time.time()}
        last = known.get(key, {})
        if seen is None:
            known.pop(key, None)
        elif max(float(last.get("seen") or 0), float(last.get("answered") or 0)) <= seen:
            if sign_in:
                if not isinstance(known.get("sign_in_answers"), dict):
                    known["sign_in_answers"] = {}
                answers = known["sign_in_answers"]
                previous = answers.get(key)
                if type(previous) not in (int, float) or previous <= seen:
                    answers[key] = seen
                    known.pop(key, None)
            else:
                known[key] = {"answered": seen}
        back = last.get("state") and not known.get(key, {}).get("state")
    if runs:
        _note("program:" + name, name, "up")
    if back:
        _note(key, last.get("of") or name, "up")


def _note(key: str, name: str, state: str) -> None:
    """For "Save a report" (core/facts): an account's change, never each look. Its company and how it signs in, never which one."""
    from core.facts import fact
    kind_of, _, of = key.partition(":")
    who = PLANS.get(name.partition("@")[0]) if kind_of in ("account", "program") else of
    fact("account", who=who, **{"as": kind_of, "is": state})


# An account you added that a run marked to sign in again is asked its own status check (xPerfect's, as after a sign-in)
# at most this often, by whichever of her processes looks first: her Workers' routes (brain/xperfect accounts) or the
# settings page (settings/service other). One clock, kept here (a Worker that cannot reach a sign-in must not
# mark one that still answers).
RECHECK = 600.0


def recheck_due(account_id: str, now: float | None = None) -> bool:
    """Whether that check is due for this account now; when it is, it is taken now, so no other look asks it again."""
    now = time.time() if now is None else now
    with _locked() as known:
        stamps = known.setdefault("rechecked", {})
        last = stamps.get(account_id)
        if type(last) in (int, float) and 0 <= now - last < RECHECK:
            return False
        stamps[account_id] = now
        return True


# The latest time each sign-in's own check found it signed in, as this process last heard it, by its key: an account you
# added ("account:<id>", xPerfect's own check: verified) or this Mac's own ("plan:codex", its program's own: found_in).
_VERIFIED: dict[str, float] = {}


def _outdated(last, verified_at: float) -> bool:
    """A "sign in" mark found before that account's own check found it signed in. Never "refused" or "limited"."""
    return (isinstance(last, dict) and last.get("state") == "sign_in" and verified_at > 0
            and float(last.get("seen") or 0) <= verified_at)


def verified(account_id: str, at, write: bool = True) -> None:
    """xPerfect's own check found this account you added signed in at `at` (epoch seconds: its last_verified_at, or
    when a check that answered ready began): found_in, for its key."""
    if account_id:
        found_in(f"account:{account_id}", at, write)


def found_in(key: str, at, write: bool = True) -> None:
    """A sign-in's own check found it signed in at `at` (epoch seconds, when that check began): an account you added
    ("account:<id>", verified) or this Mac's own ("plan:codex": its program's own status, asked by the settings page,
    as after signing in again on its row). The newest finding wins, whoever looked and however slow the disk: a "sign
    in" mark found before it no longer holds, for this process at once (states(), so the page and the routes), and in
    the file as soon as it can be written (each later look tries again while the file still holds it). A mark found
    after it stays (a Worker that found the sign-in missing since). write=False: remember it only, no file work (a
    question's deadline may refuse the write; what is remembered still holds)."""
    if type(at) not in (int, float) or not 0 < at <= sys.float_info.max or not key.startswith(("account:", "plan:")):
        return
    _VERIFIED[key] = max(_VERIFIED.get(key, 0.0), float(at))
    try:
        if not write or not _outdated(_read().get(key), _VERIFIED[key]):
            return
    except (OSError, ValueError, RecursionError):
        return
    with _locked() as known:
        if _outdated(known.get(key), _VERIFIED[key]):
            del known[key]
            answers = known.setdefault("sign_in_answers", {})
            answers[key] = max(float(answers.get(key) or 0), _VERIFIED[key])


def heard(name: str, since: float) -> None:
    """Her voice spoke through this key (call/voice_key.py), in a conversation that began at since: a fault
    found before then, or one her voice found, is cleared; one a turn of her mind's found since then is kept. A key can be
    allowed for the voice only (failure_of), and a turn's refusal is written once, when her mind sets the key aside, so
    the voice speaking her backup's reply right after must not erase it."""
    key = route(name)
    with _locked() as known:
        last = known.get(key)
        if isinstance(last, dict) and (last.get("by") == "voice" or float(last.get("seen") or 0) < since):
            known.pop(key, None)


# How long a route last found needing a log-in, at its limit, or refused, rests before a job tries it among the first
# again (it is still tried, after every other route: Workers.routes). Before, each job lost seconds on an account found
# needing a log-in days earlier. A log-in again (settings: an account's sign-in) or an answer clears it. A limit rests
# until the reset its provider gave (down: until), never less than its 30 minutes: xPerfect's own cooldown when the
# provider gave none (5 minutes) reads the same as a provider's time. Refused (its provider's typed 403: a plan it will
# not serve, as a payment past due): an hour, then one job looks at it again (a job's first try costs 2 to 3 s), never
# every job; nothing cheaper can ask (xPerfect's readiness reads its settings only).
RESTS = {"sign_in": 24 * 3600.0, "limited": 30 * 60.0, "refused": 3600.0}


def rest_end(last: dict | None) -> float:
    """When an account as down() kept it may be tried among the first again (0: it is not resting at all)."""
    rest = RESTS.get(str((last or {}).get("state") or ""))
    if rest is None:
        return 0.0
    return max(float(last.get("seen") or 0) + rest, _epoch(last.get("until")) or 0.0)


# A route resting at its limit is still tried by a routine at most every PROBE, in case its limit lifted before the reset
# its provider gave (xPerfect's own probe, patch 0004: one run per 15 minutes through a route closed until its reset).
# One its provider refused, at most once per its own rest (an hour): a refusal (a plan it will not serve, a payment past
# due) seldom lifts by itself, each try starts a Worker, and a sign-in on the page clears it at once (up()).
PROBE = 900.0
PROBES = {"limited": PROBE, "refused": RESTS["refused"]}


def probe_at(last: dict | None) -> float:
    """When a route at its limit or refused, as down() kept it, may next be tried by a routine though it waits: its
    PROBES interval after it was last tried or found so (a limit: never after its rest ends); 0 for any other state (a
    sign-in waits for its own)."""
    state = str((last or {}).get("state") or "")
    if state not in PROBES:
        return 0.0
    at = max(float(last.get("seen") or 0), float(last.get("probed") or 0)) + PROBES[state]
    return min(at, rest_end(last)) if state == "limited" else at


def probe_due(name: str, now: float | None = None, *, take: bool = False) -> bool:
    """Whether a routine may try this route, at its limit or refused, now (probe_at). take: it is tried now, and the try
    is kept with the account, so no other look tries it again within its interval; taken only where the route is tried
    (brain/night._try_routes). Taken by a look at the routes (night.ready), a due try was used up whenever an earlier
    route answered, and a refused account stayed out a whole interval, never tried, though that route then failed.
    Its success clears the mark (up()), as its run's own completion clears xPerfect's cooldown."""
    now = time.time() if now is None else now
    if not take:
        return bool(at := probe_at(states().get(route(name)))) and now >= at
    with _locked() as known:
        last = known.get(route(name))
        if not isinstance(last, dict) or not probe_at(last) or now < probe_at(last):
            return False
        last["probed"] = now
        return True


def resting(name: str, now: float | None = None, alone: bool = False) -> bool:
    """Whether this route was last found needing a log-in (within a day), refused (within an hour), or at its limit
    (until its provider's reset, else 30 minutes): typed, as down() kept it, never a provider's words. alone: asked for
    a run nobody asked for (last_found)."""
    known = states()
    last = last_found(name, known, now) if alone else known.get(route(name))
    return (time.time() if now is None else now) < rest_end(last)


def program_out(name: str, now: float | None = None) -> bool:
    """Whether the program of this Worker's route was last found not usable (PROGRAM), within PROGRAM_REST."""
    seen = float((states().get("program:" + name.partition("@")[0]) or {}).get("seen") or 0)
    return (time.time() if now is None else now) < seen + PROGRAM_REST


def program_again(harness: str) -> None:
    """They connected or repaired an account of this program: it is tried again at once, its ten minutes are over."""
    with _locked() as known:
        known.pop("program:" + harness, None)


def at_limit(name: str) -> bool:
    """Whether this account is known to be at its usage limit now: its provider gave the reset, and it has not come."""
    last = states().get(route(name)) or {}
    return last.get("state") == "limited" and time.time() < (_epoch(last.get("until")) or 0.0)


def last_found(name: str, known: dict, now: float | None = None) -> dict | None:
    """What holds this route back for a run nobody asked for, as down() kept it: its program's own sign-in while that
    rests as missing (ALONE), else what its account was last found."""
    own = known.get(ALONE.get(name, ""))
    return own if (time.time() if now is None else now) < rest_end(own) else known.get(route(name))


# A Worker's account that cannot answer until you do something (kind(): its sign-in, or a plan its provider refused),
# said to you once per finding (tell_once), and found within its rest.
TELL = ("sign_in", "refused")


def tell_once(now: float | None = None) -> list[dict]:
    """The Workers' accounts found needing their sign-in or refused and not told yet, marked told now, so each is said
    once until it answers again (up() clears it; found again later in the same state, it stays told: down()). Each:
    {"account": "plan:claude" | "account:<id>", "state", "of": its harness when known}. Findings older than their rest
    are left: an old one may no longer be true."""
    now = time.time() if now is None else now
    told = []
    with _locked() as known:
        for key, last in known.items():
            if not (key.startswith("plan:") or key.startswith("account:")) or not isinstance(last, dict):
                continue
            if last.get("state") in TELL and not last.get("told") and now < rest_end(last):
                last["told"] = now
                told.append({"account": key, "state": last["state"], **({"of": last["of"]} if last.get("of") else {})})
    return told


def ordered(routes: list[str]) -> list[str]:
    """One provider's routes (this Mac's own sign-in "claude-code", an added one "claude-code@<id>") in the order he put
    them in on the Accounts page (settings: accounts_order); one he never placed goes after them, as given (a new account
    goes last), and one no longer there is simply not asked about. Everything that picks a sign-in uses it: her Workers'
    routes (brain/xperfect.routes), her helpers and her chat mind on the Claude subscription (core/helpers). A resting
    route still goes after the others there, as before."""
    from core.state import setting
    kept = setting("accounts_order", []) or []
    place = {str(t): at for at, t in enumerate(kept)} if isinstance(kept, list) else {}
    return sorted(routes, key=lambda t: place.get(t, len(place)))


def added(provider: str) -> list[dict]:
    """The accounts you added for a provider (xPerfect's Connections) that the settings page last found ready, in the
    page's order: [{"id", "label", "home"}]. Read from this file, so a quick check during a call never waits on a call
    to xPerfect (her quick helpers: core/helpers.py)."""
    found = (states().get("added") or {}).get(provider)
    return [a for a in found if isinstance(a, dict) and a.get("id") and a.get("home")] if isinstance(found, list) else []


def forget_added(account: str) -> None:
    with _locked() as known:
        for provider, rows in (known.get("added") or {}).items():
            known["added"][provider] = [row for row in rows if row.get("id") != account]


def keep_added(ready: dict[str, list[dict]]) -> None:
    """The accounts the settings page found ready, per provider ({"claude": [{"id", "label", "home"}]}): ids, labels
    and their home folders only. Written only when it changed (the page looks every few seconds)."""
    if (states().get("added") or {}) == ready:  # (none kept and none ready: nothing is written)
        return
    with _locked() as known:
        known["added"] = ready


def states() -> dict:
    """Each account not answering, as {"plan:claude": {"state": "limited", "since": t, "seen": t}}; the rest answer.
    (Also kept here: her mind's last answer, mind_last, and the accounts you added, added.)"""
    try:
        if _deadline.get() is not None:
            with _lock(fcntl.LOCK_SH):
                known = _read()
        else:
            known = _read()
        known.pop("sign_in_answers", None)
        known.pop("rechecked", None)
        for key in [k for k in known if _outdated(known[k], _VERIFIED.get(k, 0.0))]:
            del known[key]  # (its own check is newer: the newest finding wins, written to the file or not yet)
        return known
    except (OSError, ValueError, RecursionError):
        return {}
