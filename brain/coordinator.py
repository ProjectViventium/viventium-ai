"""Her one coordinator: one xPerfect coordinator
conversation for her, the same for calls, Telegram and typing. It is kept beside the jobs file and reused after a
restart, and a new one opens only when nothing is in flight and the old one nears its goal limit.

Each message she hands off is a goal of its own (its id is the job's; a later message about a job is "<job>-<key>"),
its words byte for byte. put() is her one steering function:
- the coordinator at rest: the goal is its next turn;
- the coordinator running: the goal is recorded on its running turn, and the message goes into that turn by native
  input (xPerfect's native-control, action interject, on its exact run and attempt);
- not taken there (refused, not offered, the turn just ended, an xPerfect without patch 0027, longer than the program
  takes in one message): it is the next turn. One message id on both ways, and only one of them is ever used.
A turn that has started is not ended: while its run is being claimed and its program opens its session, a message waits
for it (at most START_WAIT) and goes in as pending, read as soon as the session is open (patch 0029); only a turn that
really ended sends a message the second way. Messages go through put() one at a time, in this process and across
processes (LOCK), so a burst never makes a turn per message. A turn made while other messages already wait behind it
(several at one moment) carries them too, each a goal of its own with its words, so her coordinator places every one in
its first step; their own put() then finds where they went.
Light learns where a message went from xPerfect's records alone, never from the coordinator's text: a goal given to a
Worker (a dispatch, a run), handled by the coordinator itself, or joined to work already running (patch 0028). A goal
whose turn ended with it placed nowhere is put to the coordinator once more as the next turn; still nowhere after
that, it is said so, honestly.
A job keeps a handle on this conversation, "<conversation>#<goal>" (brain/xperfect.py split): its own part of it
(view) is what every per-job reading and stop works on, so stopping a job stops its goals, never the conversation.
Her coordinator is never one point of failure (a turn of hers
refused for its own account (core/accounts: its sign-in, its limit, its provider's refusal, by xPerfect's typed class)
rests that account, named once, and her conversation moves to a new one on the next account of the same AI, then the
next AI (xPerfect patch 0030: an assistant chosen by name), in the order on the Accounts page. Every message of hers the
refusal left unplaced is put there again, the same words, never lost; the work already given to Workers runs on where it
is. With every account out, each job is said once to wait (brain/queen.py ACCOUNTS_OUT) and moves by itself when one is
back."""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import fcntl
import hashlib
import json
import logging
import os
import time
from urllib.parse import quote

import httpx

from brain import manager, xperfect
from core import accounts, facts, jobs
from core.state import STATE_ROOT

log = logging.getLogger("coordinator")

FILE = STATE_ROOT / "core" / "coordinator.json"  # beside the jobs file: her one coordinator, for every channel
MAX_GOALS = 1000  # what one conversation holds (brain/manager.py configuration: xPerfect's own limit)
ROLL_AT = 900  # a new conversation only when nothing is in flight and the old one holds this many goals
NATIVE_UNITS, NATIVE_LINES = 8000, 200  # what Claude Code takes in one message into a running turn (patch 0027)
SEP = xperfect.SEP
LOCK = STATE_ROOT / "core" / "coordinator-put.lock"  # one message at a time through put(), in every process (its own
# file: coordinator.lock is the record's, taken inside put)
START_WAIT = 10.0  # a started turn's run, then its session, is waited for this long before a message goes as a turn
POLL = 0.15
CHOOSE = "Choose a Worker in Settings."
NOWHERE = "This work could not start, so nothing has been done. Send it again to retry."
UNANSWERED = {"provider_request_rejected", "provider_response_failed", "provider_auth_projection_unavailable"}
REFUSALS = UNANSWERED | accounts.LIMITED | accounts.SIGN_IN | accounts.REFUSED | accounts.PROGRAM  # (her coordinator's own account
# refused, or its program cannot run)
AIS = xperfect.COORDINATING  # the AIs her coordinator runs on (Grok's coordinating is not proven: never moved to)
OUT_LOOK = 15.0  # s between looks for an account back while every one is out


# Only the task admitting this job knows which native sign-ins its check ruled out.
signed_out: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar("signed_out", default=frozenset())


class SwitchedOff(RuntimeError):
    """No send took place."""


_switches = {}


def setting_all() -> dict:
    """An unreadable file cannot turn a Worker back on."""
    path = STATE_ROOT / "settings.json"
    try:
        saved = json.loads(path.read_text())
        if isinstance(saved, dict):
            _switches[path] = saved
    except FileNotFoundError:
        return _switches.get(path, {})
    except (ValueError, OSError):
        pass
    if path not in _switches:
        _switches[path] = {}
        facts.fact("settings_unreadable", step="jobs")
    return _switches[path]


def enabled(route: str, saved: dict | None = None) -> bool:
    """A Worker unticked excludes all its accounts. An account switch excludes just that address."""
    s = setting_all() if saved is None else saved
    workers = s.get("workers")
    out = (workers.get("out") or []) if isinstance(workers, dict) else []
    if route == xperfect.LOCAL or os.environ.get("WORKERS") == "local":
        return xperfect.LOCAL not in out
    return (route not in signed_out.get() and not xperfect.account_off(route, s.get("accounts_off") or [])
            and route not in (s.get("accounts_removed") or []) and route.partition("@")[0] not in out)


def refusal_step(job: dict) -> tuple[str, str] | None:
    """An unsent job describes the accounts that actually refused it."""
    if job.get("state") != jobs.ACCOUNTS_OUT or job.get("conversation_id") or job.get("requirement"):
        return None
    reasons = []
    for route in job.get("routes_down") or []:
        if not enabled(route["route"]):
            continue
        name = {"codex-cli": "ChatGPT", "claude-code": "Claude", "grok-build": "Grok"}.get(route["harness"], "This AI")
        reason = {"sign_in": f"Sign in again to {name} in Accounts.",
                  "limited": f"{name} reached its limit.",
                  "refused": f"{name} refused access. Check your account."}.get(route["state"], f"{name} is unavailable.")
        if reason not in reasons:
            reasons.append(reason)
    if reasons:
        message = " ".join([*reasons, "The job will start automatically when an AI is available."])
        return message, "accounts" if job.get("channel", "typed") == "typed" else ""
    return None


def require(route: str) -> None:
    if not enabled(route):
        raise SwitchedOff(CHOOSE)


def preferred(routes: list[str]) -> list[str]:
    """While another Worker can answer, omit the account that just refused the manager."""
    retry = saved().get("retry", {})
    if not retry:
        return routes
    return [r for r in routes if time.time() >= retry.get(r, 0) and xperfect.ready(r)] or routes


def offers(goal: str, offered: str) -> str:
    """Remove only lines we prepared ourselves. Never interpret a person's message."""
    if jobs.get(goal).get("state") in (*jobs.STOPPING, "stopped"):
        raise SwitchedOff(CHOOSE)
    if not offered:
        return offered
    try:
        lines = json.loads(xperfect.job_text(goal, "unpicked").read_text()).get("offers", {})
    except (OSError, ValueError):
        return offered
    saved = setting_all()
    available = preferred([r for r in lines if enabled(r, saved)])
    for route, line in lines.items():
        if route not in available:
            offered = offered.replace("\n" + line, "")
    if lines and not any(line in offered for line in lines.values()):
        raise SwitchedOff(CHOOSE)
    return offered


def rests(route: str) -> bool:
    """Whether her coordinator is not put on this route now: its account rests, or its program did not start."""
    return xperfect.resting(route) or accounts.program_out(route)


def handle(conversation: str, goal: str) -> str:
    return f"{conversation}{SEP}{goal}"


def brief() -> str:
    """Which brief is hers now (brain/manager.md), as her record names it."""
    return hashlib.sha256(manager.BRIEF.read_bytes()).hexdigest()[:16]


def message_id(goal: str) -> str:
    """One id for a message on both ways (native input, next turn): the same goal, the same id."""
    return hashlib.sha256(f"light-message-v1\0{goal}".encode()).hexdigest()[:32]


def fits(text: str) -> bool:
    return len(text.encode("utf-16-le")) // 2 <= NATIVE_UNITS and text.count("\n") < NATIVE_LINES


def _ended(turn: dict) -> bool:  # (a turn held for room is not: xPerfect tries it again, and after it Light: _held)
    return bool(turn.get("response_json")) or (bool(turn.get("blocker")) and not turn.get("retry_after_at")
                                               and not _held(turn))


def _held(turn: dict) -> str:
    """The class a turn waits on, refused at its start for room (xperfect.ROOM: it has no request and no answer yet;
    xPerfect tries it again by itself, and after its 7th refusal Light does, start_again), else ""."""
    if turn.get("response_json") or turn.get("request_id") or turn.get("blocker") not in xperfect.ROOM:
        return ""
    return str(turn["blocker"])


def _blocked(turn: dict) -> str:
    """The blocker a turn ended on without an answer (its coordinator refused, out of budget...), never a stop."""
    if turn.get("response_json") or not turn.get("blocker") or turn.get("retry_after_at") \
            or turn.get("blocker") == "cancelled":
        return ""
    return str(turn["blocker"])


def kept_message(goal: str) -> dict:
    """The message as it was put ({"conversation", "text"}): the same bytes for the same key on the same conversation."""
    try:
        got = json.loads(xperfect.job_text(goal, "message").read_text())
        return got if isinstance(got, dict) and isinstance(got.get("text"), str) else {}
    except (OSError, ValueError):
        return {}


def placed(goal: dict) -> str:
    """Where a message went, from xPerfect's records: "worker" (given to a Worker, or handled by the coordinator in its
    own run: either has a Worker), "joined" (passed on to work already running), "stopped", or "" (nowhere yet)."""
    if any(j.get("taken") for j in goal.get("joined") or []):  # (a control still in flight, or refused: not yet)
        return "joined"
    if goal.get("worker_id") or goal.get("run_id") or goal.get("work_ref"):
        return "worker"
    if goal.get("state") == "cancelled":
        return "stopped"
    return ""


def route_of(snap: dict) -> str:
    """The route a coordinator conversation runs on, from xPerfect's record of it: its model's AI ("codex-cli"), on the
    account it was made on ("codex-cli@<account id>"), else this Mac's own sign-in."""
    harness = str(snap.get("model") or "").split(":", 1)[0]
    account = str((snap.get("scope") or {}).get("connection_id") or "")
    return xperfect.route(harness, account) if harness else ""


def refused(snap: dict) -> tuple[list[dict], str]:
    """Her messages in this conversation that a refusal of its own account left unplaced (each carrying turn ended,
    the last on an account class: REFUSALS), in the order they came, and that class."""
    out, why = [], ""
    for g in snap.get("goals") or []:
        gid = str(g.get("goal_id") or "")
        if not xperfect.job_text(gid, "message").exists() or placed(g) or g.get("state") not in (None, "accepted"):
            continue
        mid = message_id(gid)
        carrying = [t for t in snap.get("turns") or [] if t.get("turn_id") in {g.get("source_turn_id"), f"msg-{mid}",
                                                                              f"net-{mid}"}]
        if not carrying or not all(_ended(t) for t in carrying):
            continue
        cls = _blocked(carrying[-1])
        if cls in REFUSALS:
            out.append(g)
            why = cls
    return out, why


def saved() -> dict:
    try:
        return json.loads(FILE.read_text()) if FILE.exists() else {}
    except (OSError, ValueError):
        return {}


def view(snap: dict, goal: str) -> dict:
    """A job's own part of her conversation: its goals (its message, and its later messages "<goal>-*"), the turns that
    carried them and the results turns that name their runs. A later message joined to other work is not waited for
    here (its result comes with that work); one placed nowhere is named in `unplaced` once the net is spent."""
    mid = message_id(goal)
    goals = [g for g in snap.get("goals") or [] if g.get("goal_id") == goal or str(g.get("goal_id")).startswith(goal + "-")]
    own = next((g for g in goals if g.get("goal_id") == goal), None)
    runs = {str(r) for g in goals for r in (g.get("run_id"), g.get("control_run_id")) if r}
    keys = {f"msg-{message_id(g['goal_id'])}" for g in goals} | {f"net-{message_id(g['goal_id'])}" for g in goals} | {
        str(g.get("source_turn_id")) for g in goals}

    def carries(turn: dict) -> bool:
        if turn.get("turn_id") in keys:
            return True
        if turn.get("origin") != "worker_results":
            return False
        try:
            return bool(runs & {str(item["run_id"]) for item in json.loads(turn.get("message") or "")["items"]})
        except (ValueError, KeyError, TypeError):
            return False
    turns = [t for t in snap.get("turns") or [] if carries(t)]
    result = {**snap, "own_goal": goal, "turns": turns,
              "goals": [g for g in goals if g is own or placed(g) != "joined"]}
    if turns and turns[-1].get("origin") == "worker_results":  # (its report also names other jobs' runs)
        with contextlib.suppress(ValueError, KeyError, TypeError):
            if {str(i["run_id"]) for i in json.loads(turns[-1].get("message") or "")["items"]} - runs:
                result["shared_report"] = True
    if own is not None and placed(own) == "joined":
        result["joined"] = own["joined"]
    if own is not None and not placed(own) and own.get("state") in (None, "accepted"):
        mine = [t for t in turns if t.get("turn_id") in {f"msg-{mid}", f"net-{mid}", own.get("source_turn_id")}]
        if mine and (cls := _held(mine[-1])):  # (refused at its start for room: it waits, and starts when there is)
            result["held"] = {"class": cls, "turn_id": mine[-1]["turn_id"], "route": route_of(snap),
                              "given_up": not mine[-1].get("retry_after_at"),  # (xPerfect tries it no more)
                              "message": mine[-1].get("message") or ""}
        elif mine and all(_ended(t) for t in mine) and (why := _blocked(mine[-1])):
            result["blocked"] = (mine[-1].get("failure_class") or why) if why == "failed" else why
            result["failure_user_message"] = mine[-1].get("failure_user_message")
            result["run_failure_class"] = mine[-1].get("run_failure_class")
            result["failure_code"] = mine[-1].get("failure_code")
    result["message_id"] = mid
    return result


def given_up(snap: dict) -> dict:
    """A job's own conversation (on this Mac, a backup run: not her one coordinator's, One.net): its last turn refused
    at its start for room that xPerfect tries no more (its 7th refusal: no request, no retry time), as One.net holds
    it (held, given_up), else {}. Its pending turn had no end: settle waited on it for ever, the job "running"."""
    own = [t for t in snap.get("turns") or [] if t.get("origin") != "worker_results"]
    if not own or own[-1].get("retry_after_at") or not (cls := _held(own[-1])):
        return {}
    return {"class": cls, "turn_id": own[-1]["turn_id"], "route": route_of(snap), "given_up": True, "message": own[-1].get("message") or ""}


async def start_again(xp, conversation: str, held: dict) -> None:
    """A turn of hers xPerfect gave up after its 7th refusal for room (view: held, given_up; it tries it no more): put
    to it again, the same turn, its key and its words as xPerfect holds them, so xPerfect tries it again and starts it
    when there is room. Never a new turn, never other words: the message is the same, and never lost."""
    if not enabled(One._route(conversation) or held.get("route", "")):
        return
    try:
        await xp._call("POST", f"/v1/coordinator/conversations/{conversation}/turns",
                       {"idempotency_key": held["turn_id"], "message": held["message"]})
    except RuntimeError as e:
        if xperfect.status_of(e) != 409:  # (away: the follow tries again; its conversation stopped or held: nothing)
            raise
        log.warning("her coordinator: turn %s, held for room, was not taken again: %s", held["turn_id"], str(e)[:160])
        return
    log.warning("her coordinator: turn %s, given up for room (%s), put to it again", held["turn_id"], held["class"])


_LOCKS: dict = {}  # (one process: one at a time, per event loop; every process: the file lock, made once)
_PUTS: dict = {}
_WAITS: dict = {}  # (a turn's or a run's start is waited for once: every message after it shares that deadline)
_OUT: dict = {}  # (a refused conversation with every account out: when to look for one back)
_AGAIN: dict = {}  # (a refused conversation: where its messages were put again, and which)
_PUT_AGAIN: dict = {}  # (a later message given up for room: when its turn was last put again)
_WAITING: dict = {}  # (per event loop: the messages in put() now, by goal, in the order they came)


def _until(what: tuple) -> float:
    if len(_WAITS) > 200:
        _WAITS.clear()
    return _WAITS.setdefault(what, time.monotonic() + START_WAIT)


def _made() -> asyncio.Lock:
    return _LOCKS.setdefault(id(asyncio.get_running_loop()), asyncio.Lock())


@contextlib.asynccontextmanager
async def _one_at_a_time():
    """One message at a time through put(): this loop's lock, then the file lock across processes (asked without
    blocking the loop; closing the file lets it go, also when a process dies)."""
    async with _PUTS.setdefault(id(asyncio.get_running_loop()), asyncio.Lock()):
        LOCK.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(LOCK, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    await asyncio.sleep(0.05)
            yield
        finally:
            os.close(fd)


class One:
    """Her one coordinator, on one xPerfect (the online one: this Mac's Worker keeps its own, its model sitting out)."""

    def __init__(self, xp) -> None:
        self.xp = xp

    async def conversation(self, route: str = "") -> str:
        """Her conversation: the one kept, else made once. Two channels making one at the same moment keep the first
        saved, and the other is stopped unused (xPerfect's create takes no key: the file decides). route: made on that
        account, its AI named only when it is not the configured one (patch 0030); none: the configured AI on
        this Mac's own sign-in, as always."""
        async with _made():
            if kept := saved().get("conversation_id"):
                return kept
            program = self._program()
            if not enabled(route or program):
                if not (options := await self._next(route or program)):
                    raise SwitchedOff(CHOOSE)
                route = options[0]
            made = (await self.xp._call("POST", "/v1/coordinator/conversations", await self._body(route)))[
                "conversation_id"]
            with jobs._locked(FILE) as record:
                kept = record.get("conversation_id")
                if not kept:
                    record.update(conversation_id=made, made_at=round(time.time(), 1), told_open=[], brief=brief())
                    if program:
                        record["chosen"] = program  # (the AI chosen to manage as it was made: _other_model)
                    if route:
                        record["routes"] = {**(record.get("routes") or {}), made: route}
            if kept:
                with contextlib.suppress(Exception):
                    await self.xp._call("POST", f"/v1/coordinator/conversations/{made}/stop", {"close_workers": True})
                return kept
            log.warning("her coordinator: conversation %s made", made)
            return made

    async def _body(self, route: str) -> dict:
        """What a new conversation of hers is made with: her project; on a route, its account (xPerfect: the same AI as
        configured), and its AI by name when it is another (patch 0030)."""
        body: dict = {"scope": {"project_id": await self.xp._project()}}
        if route:
            harness, account = xperfect.parts(route)
            body.update({"account_id": account} if account else {})
            if harness != (self._program() or saved().get("configured")):
                body["profile"] = harness
        return body

    def _set_to(self) -> str:
        """The model this xPerfect is set to manage on ("codex-cli:<model>"), as vx coordinator wrote it; "" when it
        cannot be read."""
        try:
            env = json.loads((self.xp.state / "config.json").read_text())["env"]
            return str(json.loads(env["GLASSHIVE_COORDINATOR_CONFIG_JSON"])["model"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return ""

    def _program(self) -> str:
        return self._set_to().partition(":")[0]

    async def _swap(self, old: str, route: str, why: str) -> str:
        """A new conversation of hers on this route in place of `old`, kept only once it is made (a refusal of the
        route leaves `old` kept). Another made in between (another process moved it): that one, this one stopped
        unused."""
        made = (await self.xp._call("POST", "/v1/coordinator/conversations", await self._body(route)))["conversation_id"]
        with jobs._locked(FILE) as record:
            now = record.get("conversation_id", "")
            if now in (old, ""):
                record.update(conversation_id=made, made_at=round(time.time(), 1), told_open=[], brief=brief(),
                              before=[*record.get("before", []), *([old] if old else [])][-20:],
                              routes={**(record.get("routes") or {}), made: route})
        if now not in (old, ""):
            with contextlib.suppress(Exception):
                await self.xp._call("POST", f"/v1/coordinator/conversations/{made}/stop", {"close_workers": True})
            return now
        log.warning("her coordinator: conversation %s made on %s after %s (%s)", made, route, old, why)
        return made

    async def _fresh(self, why: str, route: str = "") -> str:
        """A new conversation in place of the kept one (never stopping it: its Workers run on and report as they
        are). Its first turn carries her record, with the open jobs' Workers as existing ones (background). route: on
        that account (a move); none: on the kept one's own route (a full one's)."""
        record = saved()
        old = record.get("conversation_id", "")
        route = route or (record.get("routes") or {}).get(old, "")
        with jobs._locked(FILE) as record:
            if record.get("conversation_id") == old:
                record.update(conversation_id="", before=[*record.get("before", []), *([old] if old else [])][-20:],
                              told_open=[])
        log.warning("her coordinator: a new conversation after %s (%s)", old, why)
        return await self.conversation(route)

    @staticmethod
    def _route(conversation: str, snap: dict | None = None) -> str:
        """The route one of her conversations runs on: as it was made (kept), else xPerfect's record of it, else (made
        with no route) the configured AI on this Mac's own sign-in."""
        record = saved()
        return ((record.get("routes") or {}).get(conversation) or (route_of(snap) if snap else "")
                or record.get("configured", ""))

    async def _next(self, after: str) -> list[str]:
        """The routes her coordinator can move to after this one, in order: the other accounts of its AI, then the
        other AIs you chose, each with its accounts, in the order on the Accounts page (XPerfect.routes); none resting,
        none turned off, never this Mac's Worker. (The refused one rests: down; once back, it is the first again.)"""
        lead = xperfect.parts(after)[0]
        order = [h for h in dict.fromkeys([lead, *xperfect.harnesses()]) if h in AIS]
        retry = saved().get("retry", {})
        return [t for t in await self.xp.routes(order) if xperfect.parts(t)[0] in AIS and enabled(t)
                and not rests(t) and time.time() >= retry.get(t, 0)]

    async def all_out(self) -> bool:
        """Whether a message put to her coordinator now would only be refused: the account her conversation runs on
        rests, and she has no other to move to. (Once it is back, its rest over, the next message goes to it again.)"""
        record = saved()
        kept = record.get("conversation_id", "")
        route = self._route(kept) if kept else record.get("configured", "")
        return bool(route) and rests(route) and not await self._next(route)

    async def move(self, conversation: str, why: str, snap: dict) -> str:
        """Her conversation's own account refused (why: its typed class; snap: that conversation). Called with
        _one_at_a_time held. The account rests and is named once (core/accounts.down, as a Worker's route), once per
        conversation; then the conversation to put her refused messages in: one made for it already (by another job's
        reading, or another process), the kept one when it runs elsewhere, else a new one on the next route. "" while
        every account is out (looked at again, at most every OUT_LOOK, until one is back)."""
        route = self._route(conversation, snap)
        with jobs._locked(FILE) as record:
            if not record.get("configured") and conversation not in (record.get("routes") or {}) and route:
                record["configured"] = xperfect.parts(route)[0]  # (made with no route: the configured AI)
            moved, refusals = dict(record.get("moved") or {}), dict(record.get("refused") or {})
            first = conversation not in refusals
            if first:
                record["refused"] = {**refusals, conversation: why}
                if route and why in UNANSWERED:
                    # One unanswered turn says nothing about sign-in or the Worker's ability to run.
                    record["retry"] = {**record.get("retry", {}), route: time.time() + 60}
        if first and route and why not in UNANSWERED:
            accounts.down(route, why)
            log.warning("her coordinator's account %s was refused (%s): it rests", route, why)
        if first:
            for turn in reversed(snap.get("turns") or []):
                if turn.get("blocker") == why and turn.get("failure_code"):
                    xperfect._report_blocked(turn)
                    break
        target = moved.get(conversation, "")
        while target in moved:  # (moved on again since)
            target = moved[target]
        if target and target not in refusals and enabled(self._route(target)):
            return target
        kept = saved().get("conversation_id", "")
        on = self._route(kept) if kept else ""
        if kept and kept != conversation and kept not in refusals and enabled(on) and not (on and rests(on)):
            target = kept  # (her conversation now runs on another account: that is where they go)
        else:
            if time.monotonic() < _OUT.get(conversation, 0.0):
                return ""
            target = ""
            for to in await self._next(route):
                try:
                    target = await self._swap(kept, to, f"its account {route} refused ({why})")
                    break
                except RuntimeError as e:  # (this xPerfect cannot make it there, e.g. without patch 0030: the next)
                    if isinstance(e, xperfect.Unreachable):
                        raise
                    log.warning("her coordinator could not move to %s: %s", to, str(e)[:160])
            if not target:
                _OUT[conversation] = time.monotonic() + OUT_LOOK
                log.warning("her coordinator: every account is out (%s); it moves when one is back", why)
                return ""
        with jobs._locked(FILE) as record:
            record["moved"] = {**(record.get("moved") or {}), conversation: target}
        _OUT.pop(conversation, None)
        return target

    async def again(self, goal: dict, to: str, moving=()) -> None:
        """One of her messages a refusal left unplaced, put into the conversation it moved to: the same goal, the same
        words, with what it was given beside them (kept_message); never twice there. Called with _one_at_a_time held.
        moving: the goals moving with it (a first turn's record of open work never names their jobs)."""
        gid = str(goal["goal_id"])
        there = await self.xp._call("GET", f"/v1/coordinator/conversations/{to}")
        if any(g.get("goal_id") == gid for g in there.get("goals") or []):
            return
        kept = kept_message(gid)
        words = kept.get("words") if isinstance(kept.get("words"), str) else str(goal.get("text") or "")
        open_jobs = [j for j in jobs.open_jobs() if jobs.working(j) and not any(
            j["job_id"] == g or g.startswith(f"{j['job_id']}-") for g in (gid, *moving))]
        await self._put(gid, words, offered=str(kept.get("offered") or ""), about=str(kept.get("about") or ""),
                        open_jobs=open_jobs, conversation=to,
                        given="" if isinstance(kept.get("words"), str) else str(kept.get("text") or ""))
        log.warning("her coordinator: goal %s put again in %s", gid, to)

    def _other_model(self, conversation: str, snap: dict) -> bool:
        """Whether another model was chosen since this conversation was made: xPerfect keeps a conversation on the model it
        began with, so the Settings page would name one and another manage. Read from what this xPerfect is set to, never
        from the choice itself (a model it has no row for is not set: vx coordinator). On another AI than the one set, it
        was chosen since only when that is not the one chosen as it was made: an account's refusal moves her too (move),
        and that is never undone here. (A record from before that was kept: the AI its moves were made from, else a
        conversation no move made.)"""
        chosen, kept, record = self._set_to(), str(snap.get("model") or ""), saved()
        program = chosen.partition(":")[0]
        if not chosen or kept.partition(":")[0] == program:
            if chosen and record.get("chosen") != program:  # (on it already, by a move or by the choice before)
                with jobs._locked(FILE) as now:
                    now["chosen"] = program
            return bool(chosen) and kept != chosen
        if was := record.get("chosen") or record.get("configured"):
            return was != program
        return conversation not in (record.get("moved") or {}).values()

    async def ready(self) -> str:
        """Her conversation for a new message, chosen before its handle is kept: a new one first when hers is of another
        project, full, or on a model no longer chosen (_renewed), so a try again goes to the same one, never to two.
        xPerfect away: the one she has, so the job has its handle and is put there once it is back."""
        async with _one_at_a_time():
            conversation = await self.conversation()
            try:
                snap = await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")
                return (await self._renewed(conversation, snap))[0]
            except (xperfect.Unreachable, httpx.TransportError):
                if kept := saved().get("conversation_id"):
                    return kept
                raise

    async def _renewed(self, conversation: str, snap: dict) -> tuple[str, dict]:
        if (project := (snap.get("scope") or {}).get("project_id")) and project != await self.xp._project():
            # (its Workers are prepared in her project now: kept in another, from before, it could start none)
            conversation = await self._fresh(f"its project {project} is not the one her Workers are made in")
            snap = await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")
        return await self._roll_if_full(conversation, snap)

    async def _roll_if_full(self, conversation: str, snap: dict) -> tuple[str, dict]:
        goals = snap.get("goals") or []
        busy = any(not _ended(t) for t in snap.get("turns") or []) or any(
            not xperfect.over(g) and placed(g) not in ("", "joined") for g in goals)
        other = self._other_model(conversation, snap) and enabled(self._program())
        if busy or (len(goals) < ROLL_AT and not other):
            return conversation, snap
        had, program = saved(), self._program()
        # (another AI chosen: on this Mac's own sign-in of that one, never on the account the conversation before had)
        route = program if other and program != str(snap.get("model") or "").partition(":")[0] else ""
        try:
            conversation = await self._fresh(f"{len(goals)} goals, nothing in flight" + (", another model chosen" if other else ""), route)
        except (RuntimeError, httpx.TransportError) as e:  # (not made: hers still works, on the model it began with)
            log.warning("her coordinator: no new conversation (%s): %s stays", str(e)[:160], conversation)
            with jobs._locked(FILE) as record:
                if not record.get("conversation_id"):
                    record.update(conversation_id=conversation, before=had.get("before", []), told_open=had.get("told_open", []))
            return conversation, snap
        return conversation, await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")

    @staticmethod
    def background(open_jobs: list[dict]) -> str:
        """Her record, given once at a conversation's start: the work open now, each on its Worker (an existing Worker:
        a message for it is passed on, or dispatched to it by its worker_id), each with their ask."""
        lines = []
        for job in open_jobs:
            worker = job.get("worker_id") or ""
            ask = " ".join(str(job.get("request", "")).split())[:400]
            lines.append(f'- job {job["job_id"]}' + (f" (its Worker {worker})" if worker else "") + f': "{ask}"')
        return ("Their work open now, from her record:\n" + "\n".join(lines)) if lines else ""

    @staticmethod
    def new_brief(conversation: str) -> str:
        """Her brief, for the one conversation she goes on in when it was made with another: xPerfect keeps a
        conversation's instructions as made, and would open a new native session for changed ones, so they come once,
        with the next message (put)."""
        record = saved()
        if record.get("conversation_id") != conversation or record.get("brief") == brief():
            return ""
        return "Your brief as it is now, in place of the one you began with:\n\n" + manager.BRIEF.read_text().strip()

    @staticmethod
    def message(goal: str, words: str, offered: str = "", about: str = "", known=None) -> str:
        """What the coordinator is told of one message: the goal it is, their words exactly, which work it names
        (about: a later message of a job), and the Workers prepared for it. Nothing else: the long background is given
        once."""
        head = f"A new message, goal {goal}, recorded in this conversation"
        if about:
            text = (f"{head}, about the work of goal {about}. The change and its context:\n{words}\n\n"
                    "Have the Worker deliver now and apply later changes as they come unless the user explicitly "
                    "asked to wait in their own words.")
        else:
            text = f"{head}. Their words, exactly:\n{words}"
        if offered and known:
            saved = setting_all()
            unavailable = {}
            for route, names in known.items():
                if not names or route in (saved.get("accounts_removed") or []):
                    continue
                if not enabled(route, saved) and route not in signed_out.get():
                    reason = "switched off"
                elif route in signed_out.get() or not xperfect.ready(route):
                    reason = "unavailable"
                else:
                    continue
                unavailable.setdefault(reason, {})[route] = names
            if unavailable:
                text += "\n\nPrevious connection lists by account status: " + json.dumps(unavailable, ensure_ascii=False)
        return text + (f"\n\n{offered.strip()}" if offered.strip() else "")

    async def put(self, goal: str, words: str, *, offered: str = "", about: str = "", open_jobs=(),
                  conversation: str = "") -> dict:
        """Her one steering function (see the module): the message `words` as goal `goal`, into her coordinator's
        running turn when it takes words, else as its next turn. Returns where it went: {"way": "into_running_turn" or
        "turn", "conversation", "goal", "message_id", "turn_id", "handle", ...}. Raises what xPerfect raises when it
        could go neither way (away: the caller tries again; the same goal is never put twice). conversation: the one a
        job's handle names (a retry goes there, never to a newer one); else her conversation now. One at a time; a
        message that waited while another was made a turn may already be in that turn (_together): it says so."""
        waiting = _WAITING.setdefault(id(asyncio.get_running_loop()), {})
        waiting[goal] = {"words": words, "offered": offered, "about": about, "conversation": conversation}
        try:
            await asyncio.sleep(0)  # (messages handed off at the same moment are all waiting before the first goes)
            async with _one_at_a_time():
                got = await self._put(goal, words, offered=offered, about=about, open_jobs=open_jobs,
                                      conversation=conversation)
                due = self.new_brief(got["conversation"])
                if due and not got.get("accounts_out") and kept_message(goal).get("text", "").startswith(due):
                    with jobs._locked(FILE) as record:  # (it arrived: told once)
                        record["brief"] = brief()
                return got
        finally:
            waiting.pop(goal, None)

    def _together(self, goal: str, conversation: str, text: str) -> tuple[str, list[tuple[str, dict, str]]]:
        """The turn's text with every message waiting behind this one now (in this process, for this conversation, put
        nowhere yet), each as the coordinator is told one (message), in the order they came, as far as one turn holds
        them; and those messages."""
        together = []
        for other, w in list(_WAITING.get(id(asyncio.get_running_loop()), {}).items()):
            if other == goal or w["conversation"] not in ("", conversation) \
                    or xperfect.job_text(other, "message").exists() or xperfect.job_text(other, "way").exists():
                continue
            try:
                w["offered"] = offers(other, w["offered"])
            except SwitchedOff:
                continue
            block = self.message(other, w["words"], w["offered"], w["about"], getattr(self.xp, "last_tools", None))
            if len(f"{text}\n\n{block}".encode()) > xperfect.TURN_BYTES or len(text) + len(block) + 2 > xperfect.MESSAGE_LIMIT:
                break
            text += f"\n\n{block}"
            together.append((other, w, block))
        return text, together

    async def _until_running(self, conversation: str, snap: dict) -> dict:
        """Her coordinator's next turn is on its way: taken (xPerfect's request, given as the turn is put) and its run
        not running yet (being claimed and launched), or, for a moment, not yet taken. Wait for its run, at most
        START_WAIT shared by every message waiting on it, so a message that comes now goes into it, never a turn of its
        own. Nothing open, a run running, a turn waiting behind a started one (their order kept), or a turn held
        (a blocker, a retry later: it may wait long) ends the wait at once."""
        while True:
            open_turns = [t for t in snap.get("turns") or [] if not _ended(t)]
            started = [t for t in open_turns if t.get("request_id")]
            if (not open_turns or snap.get("foreground_native_runs")
                    or (started and len(open_turns) > len(started))
                    or any(t.get("blocker") or t.get("retry_after_at") for t in open_turns)
                    or time.monotonic() >= _until((conversation, open_turns[0].get("turn_id")))):
                break
            await asyncio.sleep(POLL)
            snap = await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")
        return snap

    async def _taken_before(self, goal: str, mid: str, snap: dict) -> dict | None:
        """Before a message goes the second way: was it already taken the first way, by an earlier try whose answer
        was lost? Its goal placed, or the outcome door (run_id, message_id) saying queued or pending, is taken. The
        door away raises: never both ways."""
        own = next((g for g in snap.get("goals") or [] if g.get("goal_id") == goal), None)
        try:
            tried = json.loads(xperfect.job_text(goal, "trying").read_text())
        except (OSError, ValueError):
            tried = None
        if tried and tried.get("conversation", snap.get("conversation_id")) != snap.get("conversation_id"):
            tried = None  # (tried in a conversation it has moved from)
        if own is not None and placed(own):
            return {"way": "into_running_turn", "status": "placed", **(tried or {})}
        if not tried:
            return None
        try:
            door = await self.xp._call("GET", f"/v1/workers/{quote(tried['worker_id'], safe='')}/native-control"
                                              f"?run_id={quote(tried['run_id'], safe='')}&message_id={mid}")
        except RuntimeError as e:
            if xperfect.status_of(e) in (404, 409, 422):  # (no door, or no such message there: it was not taken)
                return None
            raise
        return {"way": "into_running_turn", **tried, "status": door["status"]} \
            if door.get("status") in ("queued", "pending") else None

    async def _put(self, goal: str, words: str, *, offered: str = "", about: str = "", open_jobs=(),
                   conversation: str = "", given: str = "") -> dict:
        forced, conversation = bool(conversation), conversation or await self.conversation()
        mid, key = message_id(goal), f"msg-{message_id(goal)}"
        went = xperfect.job_text(goal, "way")
        if went.exists():  # (put before: into a running turn, or in the turn of a message before it; never twice)
            with contextlib.suppress(OSError, ValueError):
                if (way := json.loads(went.read_text())).get("conversation", conversation) == conversation:
                    return {"conversation": conversation, "goal": goal, "message_id": mid,
                            "handle": handle(conversation, goal), **way}
        snap = await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")
        kept = kept_message(goal)
        if (kept.get("with") and kept.get("conversation") == conversation  # (in the turn of a message before it, whose
                and any(t.get("turn_id") == kept["with"] for t in snap.get("turns") or [])  # answer was lost)
                and any(g.get("goal_id") == goal for g in snap.get("goals") or [])):
            way = {"way": "turn", "turn_id": kept["with"], "conversation": conversation,
                   "handle": handle(conversation, goal)}
            xperfect.keep_text(goal, "way", json.dumps(way))
            return {"conversation": conversation, "goal": goal, "message_id": mid, **way}
        if not forced and not any(g.get("goal_id") == goal for g in snap.get("goals") or []):
            conversation, snap = await self._renewed(conversation, snap)
        snap = await self._until_running(conversation, snap)
        receipt = {"conversation": conversation, "goal": goal, "message_id": mid, "handle": handle(conversation, goal)}
        turns = snap.get("turns") or []
        route = self._route(conversation, snap)
        sent = any(t.get("turn_id") == key for t in turns)
        if not sent and kept and (taken := await self._taken_before(goal, mid, snap)):
            return {**receipt, **taken}
        if not enabled(route) or (not sent and rests(route)):
            if sent:
                return {**receipt, "way": "turn", "turn_id": key}
            if options := await self._next(route):
                to = await self._swap(conversation, options[0], "account unavailable")
                return await self._put(goal, words, offered=offered or kept.get("offered", ""), about=about,
                                       open_jobs=open_jobs, conversation=to, given=given)
            if not enabled(route):
                raise SwitchedOff(CHOOSE)
        if not sent:
            offered = offers(goal, offered or kept.get("offered", ""))
        first = not turns
        told = self.background(list(open_jobs)) if first else self.new_brief(conversation)
        same = kept.get("conversation") == conversation and (sent or offered == kept.get("offered", ""))
        text = kept["text"] if same else (f"{told}\n\n" if told else "") + (
            given or self.message(goal, words, offered, about, getattr(self.xp, "last_tools", None)))
        # (its parts beside it: put again elsewhere after a refusal of her coordinator's account, it is the same)
        xperfect.keep_text(goal, "message", json.dumps({"conversation": conversation, "text": text, **(
            {"words": words, "offered": offered, "about": about} if not given else {})}))
        record = {"id": goal, "text": xperfect.exact(words, xperfect.GOAL_LIMIT, goal, "request")}
        recorded = any(g.get("goal_id") == goal for g in snap.get("goals") or [])
        started = [t for t in turns if not _ended(t) and t.get("request_id")]
        queued = [t for t in turns if not _ended(t) and not t.get("request_id")]
        running = started[-1] if len(started) == 1 and not queued else None  # (a turn queued behind it: in order)
        runs = snap.get("foreground_native_runs") or []
        why = ("a turn waits before it" if queued else "at rest" if not runs
               else "longer than one message" if not fits(text) else "")
        if runs and running and not why and not sent:
            try:
                if not recorded:
                    await self.xp._call("POST", f"/v1/coordinator/conversations/{conversation}/goals",
                                        {"turn_id": running["turn_id"], "goals": [record]})
                    recorded = True
                taken = await self._interject(runs[-1], text, mid, goal, conversation)
                if taken:
                    way = {"way": "into_running_turn", "turn_id": running["turn_id"], "conversation": conversation,
                           "handle": handle(conversation, goal), **taken}
                    xperfect.keep_text(goal, "way", json.dumps(way))
                    return {**receipt, **way}
                why = "not offered"
            except RuntimeError as e:  # (409: it ended or moved on; 422: an xPerfect without 0027; refused)
                why = str(e)[:160]
        if (not sent and (recorded or xperfect.job_text(goal, "trying").exists())
                and (taken := await self._taken_before(
                    goal, mid, await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")))):
            way = {"conversation": conversation, "handle": handle(conversation, goal), **taken}
            xperfect.keep_text(goal, "way", json.dumps(way))
            return {**receipt, **way}
        # (the messages waiting behind it now go in this same turn, each its own goal, so one step places them all. Its
        # answer lost after xPerfect made it: the same turn again, as kept. A request xPerfect never had is made afresh:
        # any of them that went on its own since is not in it, and one left behind goes by its own put)
        whole, together = text, []
        if sent:
            if same and isinstance(kept.get("turn"), str):
                whole, together = kept["turn"], [(g, kept_message(g), "") for g in kept.get("together") or []]
        elif not given:
            whole, together = self._together(goal, conversation, text)
        if together:  # (kept before it is sent: a lost answer finds the same turn, and each of them where it rides)
            xperfect.keep_text(goal, "message", json.dumps({
                "conversation": conversation, "text": text, "words": words, "offered": offered, "about": about,
                "turn": whole, "together": [other for other, _, _ in together]}))
            for other, w, block in together:
                if block:
                    xperfect.keep_text(other, "message", json.dumps({
                        "conversation": conversation, "text": block, "words": w["words"], "offered": w["offered"],
                        "about": w["about"], "with": key}))
        present = {g.get("goal_id") for g in snap.get("goals") or []}
        body = {"idempotency_key": key, "message": xperfect.exact(whole, xperfect.MESSAGE_LIMIT, goal, "turn",
                                                                   max_bytes=xperfect.TURN_BYTES)}
        goals = ([] if recorded else [record]) + [
            {"id": other, "text": xperfect.exact(str(w.get("words") or ""), xperfect.GOAL_LIMIT, other, "request")}
            for other, w, _ in together if other not in present]
        if goals:
            body["goals"] = goals
        if not enabled(route) or not sent and offers(goal, offered) != offered:
            raise SwitchedOff(CHOOSE)
        try:
            admitted = await self.xp._call("POST", f"/v1/coordinator/conversations/{conversation}/turns", body)
        except RuntimeError as e:
            if xperfect.status_of(e) != 409 or xperfect.code_of(e) != "goal_budget_exceeded":
                raise
            # (her conversation is full, by xPerfect's typed code: a new one, its first turn her record; nothing is
            # stopped. A message put again keeps the text it was given, as a move does)
            await self._fresh("its goal budget")
            return await self._put(goal, words, offered=offered, about=about, open_jobs=open_jobs, given=given)
        held = ""
        if admitted.get("state") == "blocked":
            if (refusal := str(admitted.get("blocker") or "")) in REFUSALS and not admitted.get("retry_after_at"):
                # (her coordinator's own account refused it: the next account; recorded here, it moves with the
                # others when every account is out and one comes back)
                if to := await self.move(conversation, refusal, snap):
                    return await self._put(goal, words, offered=offered, about=about, open_jobs=open_jobs,
                                           conversation=to, given=given)
                return {**receipt, "way": "turn", "turn_id": key, "accounts_out": refusal}
            # (refused at its start for room, xPerfect's turn record says: it keeps the turn and starts it when there is
            # room, so the message went, as a turn; the job is followed, and said to wait. Anything else: refused)
            after = await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")
            if not (held := _held(next((t for t in after.get("turns") or [] if t.get("turn_id") == key), {}))):
                raise RuntimeError(f"xPerfect did not accept it ({admitted.get('blocker')})")
        for other, _, _ in together:  # (each where it went, for its own put(): never a second way)
            xperfect.keep_text(other, "way", json.dumps({"way": "turn", "turn_id": key, "conversation": conversation,
                                                         "handle": handle(conversation, other), "with": goal}))
        return {**receipt, "way": "turn", "turn_id": key, **({"not_taken": why} if why else {}),
                **({"together": [other for other, _, _ in together]} if together else {}),
                **({"held": held} if held else {})}

    async def _interject(self, run: dict, text: str, mid: str, goal: str, conversation: str = "") -> dict | None:
        """The message into the coordinator's running turn, on its exact run and attempt, when that run offers it. A
        run whose program is still launching (xPerfect's typed run_attempt_not_open: no reason known) is asked again,
        at most START_WAIT; one with a reason (native_input_unavailable: its session ended, native input not offered)
        or with no typed code is not."""
        worker = run["worker_id"]
        deadline = _until((worker, run.get("run_id")))
        while True:
            try:
                state = await self.xp._call("GET", f"/v1/workers/{quote(worker, safe='')}/native-control")
                break
            except RuntimeError as e:
                if (xperfect.status_of(e) != 409 or xperfect.code_of(e) != "run_attempt_not_open"
                        or time.monotonic() >= deadline):
                    raise
                await asyncio.sleep(POLL)
        if state.get("run_id") != run.get("run_id") or not (state.get("capabilities") or {}).get("interject"):
            return None
        if conversation:
            sent = kept_message(goal).get("offered", "")
            if not enabled(self._route(conversation) or self._program()) or offers(goal, sent) != sent:
                return None
        # (its mark before it is sent: if the answer is lost, the next try asks the door before any second way)
        xperfect.keep_text(goal, "trying", json.dumps({"worker_id": worker, "run_id": state["run_id"],
                                                       **({"conversation": conversation} if conversation else {})}))
        fingerprint = hashlib.sha256(json.dumps(["light-message-v1", worker, state["run_id"], state["attempt_id"], mid,
                                                 text]).encode()).hexdigest()
        got = await self.xp._call("POST", f"/v1/workers/{quote(worker, safe='')}/native-control", {
            "run_id": state["run_id"], "attempt_id": state["attempt_id"], "action": "interject", "text": text,
            "message_id": mid, "request_fingerprint": fingerprint})
        if got.get("status") not in ("queued", "pending"):
            return None
        return {"worker_id": worker, "run_id": state["run_id"], "attempt_id": state["attempt_id"], "status": got["status"]}

    async def net(self, conversation: str, goal: str, snap: dict) -> dict:
        """A job's view, and the net once: a message of it whose carrying turns all ended with it placed nowhere is put
        to the coordinator once more as the next turn, by its goal id (key net-<id>: never twice); still nowhere after
        that turn, it is named (own goal: `nowhere`; a later message: `unplaced`), never silent, never sent twice.
        Every message of hers in the conversation is looked at, whichever job reads first, so those placed nowhere go
        again in the order they came.
        Her messages a refusal of this conversation's own account left unplaced are put again where it moved (on a
        move, again), all of them, whichever job reads first; this job's own message moved: `moved`, its new handle;
        every account out: `accounts_out`, the class (it is looked at again as the job is followed)."""
        left, why = refused(snap)
        if left:
            done = _AGAIN.get(conversation)  # (all put again already, by this process: nothing to wait for)
            if done and {g["goal_id"] for g in left} <= done[1] and done[0] == (saved().get("moved") or {}).get(
                    conversation):
                to = done[0]
            else:
                async with _one_at_a_time():
                    if to := await self.move(conversation, why, snap):
                        for g in left:
                            await self.again(g, to, [x["goal_id"] for x in left])
                        _AGAIN[conversation] = (to, {g["goal_id"] for g in left})
            if any(g["goal_id"] == goal for g in left):
                part = view(snap, goal)
                part.pop("blocked", None)
                return {**part, **({"moved": handle(to, goal)} if to else {"accounts_out": why})}
        unplaced = []
        # (while its own turn is held for room, given up or waiting its next try, a change to it waits behind it: put again
        # first, it would start first)
        waits = view(snap, goal).get("held")
        for g in [g for g in snap.get("goals") or [] if xperfect.job_text(str(g.get("goal_id")), "message").exists()]:
            if g in left or placed(g) or g.get("state") not in (None, "accepted"):
                continue
            mid = message_id(g["goal_id"])
            carrying = [t for t in snap.get("turns") or []
                        if t.get("turn_id") in {g.get("source_turn_id"), f"msg-{mid}", f"net-{mid}"}]
            if (carrying and not waits and g["goal_id"].startswith(goal + "-") and (cls := _held(carrying[-1]))
                    and not carrying[-1].get("retry_after_at")
                    and time.monotonic() - _PUT_AGAIN.get(carrying[-1]["turn_id"], -OUT_LOOK) >= OUT_LOOK):
                # (a later message of this job that xPerfect gave up for room: the same turn again, as the job's own)
                _PUT_AGAIN[carrying[-1]["turn_id"]] = time.monotonic()
                await start_again(self.xp, conversation, {"class": cls, "turn_id": carrying[-1]["turn_id"], "route": route_of(snap),
                                                          "message": carrying[-1].get("message") or ""})
                continue
            if not carrying or not all(_ended(t) for t in carrying):
                continue
            tried = any(t.get("turn_id") == f"net-{mid}" for t in carrying)
            if why := _blocked(carrying[-1]):
                if tried or (carrying[-1].get("failure_class") or why) != "service_startup_fenced":
                    continue
                facts.fact("job_retry", reason="service_startup_fenced")
            if tried:
                unplaced.append(g["goal_id"])
                continue
            kept = kept_message(str(g["goal_id"]))
            try:
                require(self._route(conversation, snap))
                given = kept.get("text", "")
                if offered := kept.get("offered"):
                    given = given.removesuffix(offered) + offers(g["goal_id"], offered)
            except SwitchedOff:
                unplaced.append(g["goal_id"])
                continue
            given = given or f"Their words, exactly:\n{g.get('text') or ''}"
            await self.xp._call("POST", f"/v1/coordinator/conversations/{conversation}/turns", {
                "idempotency_key": f"net-{mid}",
                "message": xperfect.exact(
                    f"Goal {g['goal_id']} is still placed nowhere: no Worker has it, you did not handle it, and its "
                    f"words joined no work. Place it now. It was given to you as this:\n\n{given}",
                    xperfect.MESSAGE_LIMIT, goal, f"net-{g['goal_id']}", max_bytes=xperfect.TURN_BYTES)})
            log.warning("her coordinator: goal %s was placed nowhere; put to it once more", g["goal_id"])
            snap = await self.xp._call("GET", f"/v1/coordinator/conversations/{conversation}")
        part = view(snap, goal)
        unplaced = [u for u in unplaced if u == goal or u.startswith(goal + "-")]
        if goal in unplaced:
            part["nowhere"] = True
        part["goals"] = [g for g in part["goals"] if g.get("goal_id") == goal or g.get("goal_id") not in unplaced]
        if later := [g for g in unplaced if g != goal]:
            part["unplaced"] = later
        return part


async def steer(xp, run: dict, words: str, key: str) -> dict | None:
    """Her subconscious coordinator (new words while a part of hers runs on a
    harness go into that run by the same native input as her messages to her one coordinator (One._interject), on its
    exact run and attempt, byte for byte; no second mechanism. run: {"worker_id", "run_id"} of that part's run on
    xPerfect. key: one per words, never one of her coordinator's goals (the same key gives the same message id and
    request: xPerfect answers it again, never a second message).
    Returns {"worker_id", "run_id", "attempt_id", "status"}: "queued" (in its running turn) or "pending" (read as soon
    as its session is open). None when the run running now is another, or does not offer native input; xPerfect's
    refusal is raised when none runs. Either way the caller gives the words to its next part.
    brain/rounds.py is Memory's: it calls this."""
    return await One(xp)._interject(run, words, message_id(key), key)
