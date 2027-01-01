"""Tiny client for this project's own xPerfect instance (its documented runtime HTTP API).

Each hand-off is one conversation with xPerfect's native coordinator, that job's background Queen (it
never speaks to the user). xPerfect saves the job before any model runs (~0.3 s); then the coordinator's
own model does the work or starts Workers, and separate jobs run at the same time within the Mac's real
capacity (main Viventium's Fast Queen pattern).

Your work first, by xPerfect's own admission rules. A job's Worker is prepared without starting anything, so
xPerfect accepts it whatever runs at that moment (brain/patches/xperfect-0007), and its run, owned by the job's
coordinator goal, needs only a free slot: it runs beside a night routine at once where there is room (Hybrid: four),
and waits in xPerfect's own queue for its turn where there is not (Local: one GPU, one slot; the night routine gives
its place up, brain/night.make_room). A run of Light's own (a cortex, a night routine: think) asks for room within its
own time, at xPerfect's pace, and never waits in line ahead of your work.
Why: a night's routines were once refused a Worker thousands of times in a row, every 2 s, because Light retried
instead of letting xPerfect queue the work. xPerfect itself was idle all that time (no run, reservation, event or
Worker in its database), so nothing held its one-at-a-time fence or a slot: what refuses with nothing running is its
resource guard (memory or disk below its headroom). Its own class was never logged, so the cause is likely, not
proven: every refusal and every wait now carries xPerfect's class, dimension and shortage, said once per wait, and a
job that waits says why (reason)."""
import logging
import asyncio
import contextlib
import errno
import functools
import hashlib
import ipaddress
import hmac
import json
import os
import re
import socket
import stat
import subprocess
import textwrap
import time
import unicodedata
import weakref
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from core.update_http import AsyncClient as MaintenanceClient

from brain import help as help_skill
from core import attachments
from core.accounts import PROGRAM

log = logging.getLogger("xperfect")
DONE = {"completed", "failed", "cancelled", "interrupted", "needs_input", "blocked"}
TERMINAL_RUN = {"completed", "failed", "cancelled", "interrupted"}
PROJECT_TITLE = "Viventium voice"
_PROJECT_LOCKS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # (per event loop, then per xPerfect
# and title: one project lookup at a time; a closed loop's go with it)
THINKING_TITLE = "Viventium subconscious"  # the cortices' own project: never mixed with your jobs (brain/rounds.py)
GOAL = "job"  # each job conversation's one goal, run on the job's own Worker
SEP = "#"  # a job on her one coordinator (brain/coordinator.py) is "<conversation>#<its goal>": split() reads it
_HANDLE = re.compile(r"(/v1/coordinator/conversations/[^/#?]+)#[^/?]*")


def split(conversation: str) -> tuple[str, str]:
    """A job's conversation and its own goal: a job on her one coordinator names both in its handle; a job with a
    conversation of its own (made before then, a backup run, this Mac's Worker) has GOAL."""
    real, _, goal = conversation.partition(SEP)
    return real, goal or GOAL


def coordinator_nowhere() -> str:
    from brain import coordinator
    return coordinator.NOWHERE
REPORT_WAIT = 60.0  # s: after a job's Workers finish, how long its coordinator has to report them
START_READS, START_READ_EVERY = 3, 2.0  # a refused first dispatch: its goal read this often, s apart, before the start fails (_refused)
CLOSE_KEY = "light-unstarted"  # the key of Light's own stop of a goal its coordinator only recorded (XPerfect._close)
CLOSE_RETRY = 30.0  # s: a stop xPerfect did not take is asked again no sooner
# How many of xPerfect's own recovery cycles (5 s each by default: five minutes) a goal must have been seen as only
# recorded before Light stops it. xPerfect's recovery visits 100 conversations a cycle, in turn, so this is about one
# whole pass over 6,000 of them (less each cycle's own run time); a dispatch it was interrupted in is completed when
# its conversation is visited.
CLOSE_CYCLES = 60
PUBLICATION_WAIT = 3.0  # s: looking up files must not hold a telling
# xPerfect's own limits for what one request carries (coordinator.py: a goal's text; a dispatch's instruction and a
# turn's message): within them a job's words go whole; past them, as an exact reference to the whole text on disk.
GOAL_LIMIT, MESSAGE_LIMIT = 262_144, 524_288
# The coordinator's own turn of a job, in UTF-8 bytes. xPerfect admits a turn only within its coordinator model's native
# input budget, in bytes (conversation_provider): 512 KiB for Sol (475k window) and Opus 5.5 (1M) on the cloud
# profiles, 400,000 for Opus (200k) on Local, 64 KiB only on a 32k window, which Light's coordinators do not use. It
# refused a 524,287-character turn (http_413, recorded) that MESSAGE_LIMIT allows. Past it, the turn refers to its whole
# text on disk (exact); the Worker's own instruction is not this turn and stays whole. (The longest first brief yet:
# 30,897 characters.)
TURN_BYTES = 128 * 1024
RESULT_PAGE = 64_000  # the most of a result xPerfect gives at once (read_result); a longer one is read page by page
# xPerfect's typed marks of a run that waits for room (its queue of host capacity waiters, store.py)
CAPACITY_WAIT = {"host_capacity", "host_worker_busy"}
# xPerfect's typed classes for a turn start refused for room (its coordinator.py _RETRYABLE_ADMISSION_CODES): not a
# refusal of the message. xPerfect keeps the turn and tries it again by itself; after its 7th refusal it tries no more,
# and Light puts the same turn to it again (brain/coordinator.py start_again). It starts when there is room.
ROOM = frozenset({"host_capacity", "provider_account_busy", "shared_capacity_busy",
                  "shared_resource_authority_unavailable"})
PREPARE_WAIT = 300.0  # s: how long a job's Worker may be refused for room (xPerfect without patch 0007 refuses it)
ROOM_WAIT = 120.0  # s: the most a run of Light's own waits for room (never more than its own time), then PlaceBusy
# Their live xPerfect (vx xp_ports): the Workers online, the Workers on this Mac. A process with a state of its own (a
# test, a probe, an eval, the bench) never makes Workers there: they would run on their real accounts and records.
LIVE_APIS = {8866, 8876}
LIVE_STATES = {"state-cloud", "state-local"}
GROK_APPROVAL_EXPIRED = "The job stopped because its request ran out before it was answered."
APPROVAL_PREVIEW_VERSION = 4
GROK_START_STOPS = {
    "provider_auth_timeout": "Grok authentication did not answer in time. Try the job again.",
    "provider_auth_refreshing": "The Grok Worker is waiting for Viventium AI to refresh its sign-in. Try again shortly.",
    "provider_auth_disabled": "Grok is off in Viventium AI.",
}
GROK_STOPS = {"native_input_expired": GROK_APPROVAL_EXPIRED, **GROK_START_STOPS}
DECLINED = "native_input_declined"  # a Grok Worker that stopped because its request was refused (by whom, xPerfect cannot say)


class PlaceBusy(RuntimeError):
    """No room for a run of Light's own on this place now (xPerfect's typed host capacity answer): it is tried again
    later (a night routine comes again; a cortex has no thought this round). Never raised for your work.
    capacity_class: xPerfect's own word for what is full (mutation_scope, family_lane, …)."""

    def __init__(self, message: str, capacity_class: str = "", facts: dict | None = None) -> None:
        super().__init__(message)
        self.facts = facts or {"class": capacity_class}
        self.capacity_class = capacity_class or self.facts.get("class", "")
        self.reason = reason(self.facts)


class Unreachable(RuntimeError):
    """xPerfect did not answer for a minute while a job was followed: its work may still be running and its result may
    still come (a restarting xPerfect is not a failed job). The caller decides what to say; the job is not failed here."""


def hers() -> bool:
    """Whether this is a part of their live Light, which vx started (VX_RUNTIME=live): tests, probes and the bench never are."""
    return os.environ.get("VX_RUNTIME") == "live"


_back: subprocess.Popen | None = None  # (this process's own ./vx keep workers, while it is at work)


def bring_back() -> subprocess.Popen:
    """Her Workers started again at once, for a job that waits: ./vx keep workers, the keeper's own way with its gates and
    the one lock of every start, so beside an update, a restart or a start at work it waits, looks again and starts
    nothing twice. One at a time here: jobs asked for together wait for the same one. A session of its own, its words in
    a file: it ends what it began also when the call that asked is over."""
    global _back
    if _back is None or _back.poll() is not None:
        from core.state import log_file
        from settings.store import ROOT, clean_env
        with log_file("workers-asked.log") as said:
            _back = subprocess.Popen(["/bin/bash", str(ROOT / "vx"), "keep", "workers"], cwd=ROOT, env=clean_env(),
                                     stdin=subprocess.DEVNULL, stdout=said, stderr=said, start_new_session=True)
    return _back


class SteerRefused(RuntimeError):
    """xPerfect refused a change for a job's running work, and the goal it was for is still running (steer_goal, STEERED):
    the change cannot reach it. The caller decides what becomes of that job (brain/queen.py update_worker stops a
    running one). Never raised for a job whose work ended in between, a run that moved on (xPerfect's 409), a goal in
    any other state (paused, held, not started: xPerfect steers none of those, and that says nothing of the change),
    a goal that ended while another of the job runs, or an xPerfect that did not answer."""


def refusal(status: int, text: str = "", typed: bool = False) -> RuntimeError:
    """xPerfect's own error answer to a request, as _call raises it: the RuntimeError it always was (the same words), its
    HTTP status kept with it for a caller that decides by the status (status_of), never by the words. typed (a Worker's
    creation, _worker: nothing was made): its typed class too, when its answer gives one at its top ({"status":
    "blocked", "failure_class": ...}: its provider's sign-in missing), read from its whole answer, not the words kept:
    failure_class_of. Never for a request after a Worker exists, so a class never moves a job that already ran. Any
    refusal keeps the typed code xPerfect gives beside its words ({"detail": {"code": ...}}): code_of."""
    error = RuntimeError(f"xPerfect {status}: {text[:300]}")
    error.status = status
    try:
        answer = json.loads(text) if text else {}
    except ValueError:
        answer = {}
    detail = answer.get("detail") if isinstance(answer, dict) else None
    if isinstance(detail, dict) and isinstance(detail.get("code"), str):
        error.code = detail["code"]
    if typed and isinstance(answer, dict) and isinstance(answer.get("failure_class"), str):
        error.failure_class = answer["failure_class"]
    return error


async def stop_turn(xp, conversation: str, turn: str) -> None:
    """Have a coordinator's own turn that has nothing to do stopped. A 409 says it had moved on: nothing left to stop. A
    turn that ends by itself in the same moment has xPerfect answer 500 ("Run stop ownership changed before
    finalization", 1 of 10 recorded); its stop is made to be asked again (its provider's cancel: "Repeated Stop must
    finish that interrupted handoff"), so it is, STOP_TRIES times at most. Raises what it was last refused with."""
    for left in reversed(range(STOP_TRIES)):
        try:
            await xp._call("POST", f"/v1/coordinator/conversations/{conversation}/turns/{turn}/stop", {})
            return
        except RuntimeError as e:
            if "409" in str(e):
                return
            if status_of(e) < 500 or not left:
                raise
        await asyncio.sleep(STOP_PAUSE)


async def stop_turn_of(xp, conversation: str, turn: str) -> None:
    """stop_turn for a job already given to its Worker: a refused stop is never the job's own ("could not start" had
    been told of a job that ran); its goal says how it goes. xPerfect away is raised as it is: the admission is taken up
    again (Workers._admit)."""
    try:
        await stop_turn(xp, conversation, turn)
    except Unreachable:
        raise
    except RuntimeError as e:
        log.warning("%s: its coordinator's own turn was not stopped (%s); the job is with its Worker", conversation, e)


def code_of(error: BaseException) -> str:
    """xPerfect's typed code of its own refusal (goal_budget_exceeded: her conversation is full), or "" for any other
    error or a refusal without one. A caller decides by it, never by the words."""
    found = getattr(error, "code", "")
    return found if isinstance(found, str) else ""


def status_of(error: BaseException) -> int:
    """The HTTP status of xPerfect's own error answer (refusal), or 0 for any other error."""
    status = getattr(error, "status", 0)
    return status if isinstance(status, int) else 0


def failure_class_of(error: BaseException) -> str:
    """xPerfect's typed class of its own error answer (refusal), or "" for any other error or an answer without one."""
    found = getattr(error, "failure_class", "")
    return found if isinstance(found, str) else ""


REJECTED = "provider_request_rejected"


def rejected(run: dict) -> bool:
    """Only a typed refusal permits a handoff. It need not be a permanent account problem."""
    status = run.get("failure_status_code") if isinstance(run, dict) else None
    return type(status) is int and 400 <= status < 500 and run.get("failure_class") == REJECTED


def forbidden(run: dict) -> bool:
    return rejected(run) and run["failure_status_code"] == 403


def _before_work(run: dict) -> bool:
    return (rejected(run) and "work=none" in (run.get("failure_diagnostic_summary") or "").split("; ")
            and not run.get("output_tokens") and not run.get("output_text"))


def _report_blocked(run: dict) -> None:
    """Keep the run's diagnosis separate from the class that decides a retry."""
    from core import facts
    failure = run.get("run_failure_class") or run.get("failure_class")
    facts.fact("job_blocked", failure_class=failure or None,
               reason=run.get("failure_code") or run.get("blocked") or run.get("blocker") or failure or "failed")


def _report_refusal(run: dict, route: str, spent: bool, conversation: str = "") -> dict:
    from core import accounts, facts
    harness, account = parts(route)
    harness = harness or run.get("provider_route_profile")
    who = PROVIDER.get(harness, "worker")
    position = facts.position(harness, account) if route else None
    owner = ("added" if account else "own") if route else None
    event = run.get("refusal") or {}
    body, native = facts.response({}, event or {"api_error_status": run["failure_status_code"]})
    native["kind"] = native["kind"] or facts.choice(event.get("api_error_type"), accounts.KINDS)
    if words := native.get("quote"):
        native["quote"] = words.removeprefix(f"API Error: {native['http']}").strip()
    detail = accounts.refusal(body, code=event.get("error"), version=event.get("claude_code_version"),
                              plan=facts.plan_of(event))
    reason = detail["refusal_reason"] = "spent" if spent else accounts.advice_reason(detail, native)
    with contextlib.suppress(Exception):  # A missing report must never change the job.
        from core.jobs import report_key
        facts.fact("refusal", who=who, step="jobs", job=report_key(conversation), account=owner, position=position,
                   model=run.get("provider_route_model"), _sent=[{"content": run.get("instruction")}], **detail, **native)
    return {"reason": reason, "quote": native["quote"]}


# A run's entries that stand for no work: its wait, its start, the program naming its session, its end.
NO_WORK = ("run.queued", "run.waiting_on_capacity", "run.provider_route_probe", "run.provider_route_skipped",
           "run.started", "provider.session.started", "run.failed")


def safe_to_retry(receipts: dict, run_id: str) -> bool:
    """Check the stopped run again. A pending handoff saved by an older build had no such check."""
    runs = receipts.get("runs") or []
    return any(r.get("run_id") == run_id and r.get("before_work") for r in runs) and not any(
        r.get("output_text") or r.get("result_files") or r.get("published_files") or r.get("result_lookup")
        or r.get("tool_calls") or r.get("incomplete")
        or r.get("worker_id") and (r.get("events") is None or not r.get("before_work"))
        # (started twice, as after a restart of the engine: the mark knows the last start alone)
        or sum(e.get("event_type") == "run.started" for e in r.get("events") or []) > 1
        or any(e.get("event_type") not in NO_WORK for e in r.get("events") or []) for r in runs)


FORBIDDEN = "provider_forbidden"  # (Light's class for a forbidden run: core/accounts REFUSED; xPerfect gives it only as
# her coordinator's turn blocker, by this same rule: brain/patches/xperfect-0038)


STEER_PAUSES = (1.0, 2.0)  # s before a steer xPerfect answered with a 5xx is tried again (it may be passing): then refused
STEER_BYTES = 96_000  # a change as one steer carries it (xPerfect takes one of at most 100 KiB): a longer one by exact()
STEERED = ("queued", "running", "settling")  # the states of a run xPerfect takes a steer for (its own steer's test)


# A Worker's own thinking effort, as xPerfect's host runtimes read it from that Worker's settings (a run dispatched by a
# coordinator goal carries none of its own: think(owned=True) gives its Worker the effort it was asked for).
EFFORT_ENV = {"claude-code": "WPR_CLAUDE_CODE_EFFORT", "codex-cli": "WPR_CODEX_CLI_REASONING_EFFORT",
              "grok-build": "WPR_GROK_REASONING_EFFORT"}
# A job uses the selected subscription's own setup. The runtime keeps a named account's folder.
# No such request for conversations or background routines.
OWNER_SETUP = {"WPR_CLAUDE_CODE_OWNER_SETUP": "1"}
# The other Workers' search of a whole home folder stays out of other apps' data, where macOS would stop the job to ask.
SEARCH = {"RIPGREP_CONFIG_PATH": str(Path(__file__).resolve().parent / "worker-search.txt")}
STOP_TRIES, STOP_PAUSE = 4, 0.5  # a coordinator's own turn: how often its stop is asked, s between (stop_turn)
THINK_GOAL = "think"  # an owned run's one goal (think(owned=True))
# The held Grok grant path remains available to stand-in tests. The proof
# binds the Worker, expiry and deny list to xPerfect's private grant key.
WORKER_ACCESS_GRANTS_ENABLED = False  # Off: production never asks for a grant.
WORKER_ACCESS_HOURS = 12.0  # a Worker, its wait for a slot and the follow-ups it is asked: a run admitted later is refused
WORKER_ACCESS_PROFILES = {"grok-build"}  # (the harness that asks per action without it)
GRANT_KEY = Path("data") / "worker-access-grant.key"  # (in xPerfect's own state: owner_worker_access.GRANT_KEY_FILE)


def _grant_proof(key: bytes, worker: str, expires_at: float, rules: list[str]) -> str:
    """The proof xPerfect checks (owner_worker_access.grant_proof): the Worker, its expiry and the deny list."""
    digest = hashlib.sha256(json.dumps(list(rules), separators=(",", ":")).encode()).hexdigest()
    message = json.dumps({"v": 1, "worker_id": worker, "expires_at": round(float(expires_at), 3), "deny_sha256": digest},
                         sort_keys=True, separators=(",", ":"))
    return hmac.new(key, message.encode(), hashlib.sha256).hexdigest()


# What a run used, as xPerfect reports it (RunResponse)
USAGE = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "total_tokens")
CORTEX_ROLE = "One of Viventium's background cortices: it thinks about one turn of conversation and changes nothing"
COORDINATING = ("codex-cli", "claude-code")  # (the AIs a conversation can be named on, patch 0030's own list less Grok)


# Its program was ended from outside, by the Mac or by a person (typed by xPerfect from how it ended): no fault of the task,
# and none of the account. The job goes on once by itself on the same Worker (brain/queen._fall_back).
ENDED_OUTSIDE = "runtime_terminated"
# The answer of its AI broke off in the middle. With no other AI ready for the job, it goes on once in the same way.
BROKE_OFF = "provider_response_failed"

# xPerfect's own failure classes (typed, never read from text) that mean the route failed, not the task: a
# sign-in, a limit, the provider or its model out of reach. A rejected request also needs its run's typed 4xx.
ROUTE_DOWN = {"provider_rate_limited", "provider_quota_exhausted", "provider_auth_missing", "provider_unauthorized",
              "provider_account", "provider_connected_account_reconnect_required", "provider_auth_projection_unavailable",
              "provider_unavailable", "provider_unavailable_before_adapter_call", "provider_upstream_unavailable",
              "provider_temporarily_unavailable", "provider_response_failed", "provider_response_deadline_exceeded",
              "provider_progress_stalled", "provider_model", "provider_readiness", "provider_native",
              "model_configuration_required",  # (the chosen model is not there for this account: another route may have it)
              *PROGRAM,  # (its program is not there, or gave no answer at its start: another AI's may, core/accounts)
              "provider_forbidden",  # (a run its provider refused with its typed 403: forbidden(); a turn: patch 0038)
              *GROK_START_STOPS}  # xPerfect emits these auth codes only before prompting Grok.


def _approval_literal(value: str | bool | None) -> str:
    # Use the same quoted encoding for paths, commands, and file bytes. ASCII also
    # makes invisible or direction-changing Unicode visible as escapes.
    return json.dumps(value, ensure_ascii=True)


def _render_approval(effect: list[dict]) -> str:
    return "\n\n".join("\n".join(f"{label}: {_approval_literal(value)}" for label, value in section.items())
                       for section in effect)


def _parse_approval(preview: str) -> list[dict]:
    """Read the text rendered on the Mac as ordered sections of labeled JSON literals."""
    sections = []
    for block in preview.split("\n\n"):
        section = {}
        for line in block.split("\n"):
            label, separator, literal = line.partition(": ")
            if not separator or not label or label in section:
                raise ValueError("Invalid approval preview")
            value = json.loads(literal)
            if value is not None and type(value) not in (str, bool):
                raise ValueError("Invalid approval preview value")
            section[label] = value
        sections.append(section)
    return sections


def _approval_edits(operation: str, targets: list[str], diffs: dict, args: dict) -> list[dict]:
    """Bind each known edit operation to its full arguments and its own target."""
    if diffs and diffs.keys() != set(targets):
        return []

    path = args.get("path")
    if args.keys() <= {"path"} and operation in ("edit", "apply_patch"):
        if not diffs:
            return []
        changes = [{"Target": target, "Change": "File diff"} for target in diffs]
    elif targets != [path]:
        return []
    elif (operation in ("edit", "write") and args.keys() <= {"path", "variant", "content"}
          and args.get("variant", "Write") == "Write" and isinstance(args.get("content"), str)):
        if diffs and diffs[path]["After"] != args["content"]:
            return []
        changes = [{"Target": path, "Change": "Write file", "New text": args["content"]}]
    elif (operation in ("edit", "search_replace") and args.keys() <= {
              "path", "variant", "old_string", "new_string", "replace_all"}
          and args.get("variant", "SearchReplace") == "SearchReplace"
          and isinstance(args.get("old_string"), str) and isinstance(args.get("new_string"), str)
          and isinstance(args.get("replace_all", False), bool)):
        before, after = args["old_string"], args["new_string"]
        replace_all = args.get("replace_all", False)
        if not before and replace_all:
            return []
        if diffs and (diffs[path]["Before"] or "", diffs[path]["After"]) != (before, after):
            return []
        changes = [{"Target": path, "Change": "Search and replace" if before else "Create or fill an empty file",
                    "Old text": before, "New text": after, "Replace all": replace_all}]
    else:
        return []
    for change in changes:
        change.update(diffs.get(change["Target"], {}))
    return changes


def _web_site(address: object) -> str:
    """The site a web address opens, with its port, when every program reads the same one from it; else ""."""
    if not isinstance(address, str) or not address.isprintable() or re.search(r"[\s\\]", address):
        return ""
    try:
        parts = urlsplit(address)
        port = parts.port
    except ValueError:
        return ""
    # A sign-in in front of the site (one site's name, an at sign, another site) and look-alike letters are never shown as a site.
    host = parts.hostname or ""
    if (parts.scheme not in ("http", "https") or "@" in parts.netloc or len(host) > 253
            or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*", host)):
        return ""
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", host.rsplit(".", 1)[-1]):  # (a number: "2130706433" opens 127.0.0.1)
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            return ""
    return host + (f":{port}" if port else "")


# Names no public site has: this Mac's own, and those a home or an office gives its own machines.
_HERE = frozenset(("local", "localhost", "lan", "home", "internal", "intranet", "corp", "private", "arpa", "test", "invalid"))


def _public_site(address: object) -> bool:
    """Whether an address names a site on the public web: what "web requests for this job" covers. A bare number, this
    Mac and the machines around it are asked about each time."""
    host = _web_site(address).split(":")[0]
    last = host.rpartition(".")[2]
    return "." in host and not last.isdigit() and last not in _HERE


async def reaches_public(address: object) -> bool:
    """Whether the site of an address is on the public web as this Mac finds it now ("fritz.box" is the box at home).
    Asked only once web requests are allowed for the job: looking a name up already tells it to others."""
    host = _web_site(address).split(":")[0]
    try:
        found = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, None), 5)
        places = [ipaddress.ip_address(place[4][0].partition("%")[0]) for place in found] if host else []
    except (OSError, ValueError, TimeoutError):  # (not found is not known to be public)
        return False
    return bool(places) and all((getattr(place, "ipv4_mapped", None) or place).is_global for place in places)


def _approval_preview(call: dict, workspace: str) -> tuple[str, str, bool]:
    """Only offer what a known request schema can express and the Mac text can reproduce."""
    call = call if isinstance(call, dict) else {}
    metadata = call.get("_meta")
    native = metadata.get("x.ai/tool") if isinstance(metadata, dict) else None
    meta = native if isinstance(native, dict) else {}
    kind = call.get("kind") if call.get("kind") is not None else meta.get("kind")
    operation = meta.get("name") or call.get("name") or kind
    known_name = isinstance(operation, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{0,79}", operation) is not None
    if not known_name:
        operation = "unknown tool"
    if kind in (None, "other") and operation == "run_terminal_command":
        kind = "execute"
    if kind == "write":
        kind = "edit"
    read_only = kind in ("read", "fetch")
    namespace = meta.get("namespace")
    consistent = (
        known_name and call.keys() <= {"toolCallId", "kind", "name", "title", "status",
                                       "rawInput", "rawOutput", "locations", "content", "_meta"}
        and (metadata is None or (isinstance(metadata, dict) and metadata.keys() <= {"x.ai/tool"}
                                 and ("x.ai/tool" not in metadata or isinstance(native, dict))))
        and meta.keys() <= {"version", "name", "kind", "namespace", "label", "read_only", "input"}
        and ("version" not in meta or type(meta["version"]) is int and meta["version"] == 1)
        and (namespace in (None, "grok_build") or (namespace == "opencode" and operation == "write"))
        and (meta.get("kind") in (None, kind) or (meta.get("kind"), kind) in (("write", "edit"), ("web_fetch", "fetch")))
        and all(value is None or value == operation for value in (call.get("name"), meta.get("name")))
        and call.get("status") in (None, "pending") and call.get("rawOutput") is None
        and meta.get("read_only", False) is read_only
    )

    paths, args, diffs, notes = [], {}, {}, []
    for source in (call.get("rawInput"), meta.get("input")):
        if source is None:
            continue
        if not isinstance(source, dict):
            consistent = False
            continue
        for key, value in source.items():
            if key in ("path", "file_path"):
                paths.append(value)
                key = "path"
            if key in args and (type(args[key]) is not type(value) or args[key] != value):
                consistent = False
            args[key] = value

    locations, content = call.get("locations"), call.get("content")
    if locations is not None:
        if isinstance(locations, list) and all(isinstance(entry, dict) for entry in locations):
            for entry in locations:
                paths.append(entry.get("path"))
                line = entry.get("line")
                consistent &= entry.keys() <= {"path", "line"} and (line is None or type(line) is int and line >= 0)
        else:
            consistent = False
    if content is not None:
        if not isinstance(content, list):
            consistent = False
        else:
            for block in content:
                if not isinstance(block, dict):
                    consistent = False
                    continue
                if block.get("type") == "diff":
                    path, before, after = block.get("path"), block.get("oldText"), block.get("newText")
                    paths.append(path)
                    if (block.keys() <= {"type", "path", "oldText", "newText"}
                            and isinstance(path, str) and path not in diffs
                            and isinstance(after, str) and (before is None or isinstance(before, str))):
                        diffs[path] = {"Before": before, "After": after}
                    else:
                        consistent = False
                else:
                    item = block.get("content")
                    if (block.keys() == {"type", "content"} and block["type"] == "content"
                            and isinstance(item, dict) and item.keys() == {"type", "text"}
                            and item["type"] == "text" and isinstance(item["text"], str)):
                        notes.append({"Tool message": item["text"]})
                    else:
                        consistent = False
    targets = list(dict.fromkeys(path for path in paths if isinstance(path, str) and path.strip() and "\x00" not in path))
    consistent &= all(isinstance(path, str) and path in targets for path in paths)
    summary = "\n".join([f"Operation: {operation}", *(f"Target: {_approval_literal(path)}" for path in targets)])
    if not consistent:
        return summary, "The effect can't be shown.", False

    header = {"Operation": operation, "Kind": kind, "Read only": read_only}
    if namespace is not None:
        header["Tool namespace"] = namespace
    if kind == "edit":
        if diffs and "path" in args and list(diffs) != [args["path"]]:
            return summary, "The request names one file and changes another.", False
        changes = _approval_edits(operation, targets, diffs, args)
        if not changes:
            return summary, "The change can't be shown." if targets else "The request names no file.", False
    elif kind == "execute":
        command = args.get("command")
        if not isinstance(command, str) or not command.strip():
            return summary, "The request holds no command.", False
        # block_until_ms (grok-build): how long the tool waits for the command, shown as given.
        wait = args.get("block_until_ms")
        if (operation not in ("execute", "run_terminal_command") or diffs or targets
                or args.keys() - {"command", "variant", "description", "is_background", "block_until_ms"}
                or args.get("variant", "Bash") != "Bash" or not isinstance(args.get("description", ""), str)
                or not isinstance(args.get("is_background", False), bool) or "\x00" in command
                or "block_until_ms" in args and not (type(wait) is int and wait >= 0)):
            return summary, "The effect can't be shown.", False
        changes = [{"Command": command, "Command type": "Bash", "Runs in background": args.get("is_background", False),
                    **({"Block until (ms)": str(wait)} if "block_until_ms" in args else {})}]
    elif (kind == "read" and operation in ("read", "read_file") and not diffs
          and targets == [args.get("path")] and args.keys() <= {"path", "variant"}
          and args.get("variant", "Read") == "Read"):
        changes = [{"Target": targets[0]}]
    elif (kind == "fetch" and operation == "web_fetch" and not diffs and not targets
          and args.keys() <= {"url", "variant"} and args.get("variant", "WebFetch") == "WebFetch"
          and _web_site(args.get("url"))):
        changes = [{"Address": args["url"]}]
    else:
        # Locations and tool categories are presentation metadata. Unknown input schemas cannot be approved.
        return summary, "The effect can't be shown.", False

    if kind == "execute" or any(not Path(path).is_absolute() for path in targets):
        if not Path(workspace).is_absolute() or "\x00" in workspace:
            return summary, "The working folder can't be shown.", False
        header["Working folder"] = workspace
    effect = [header, *changes, *notes]
    details = _render_approval(effect)
    try:
        recovered = _parse_approval(details)
        # ACP text must have an exact UTF-8 representation, including on the browser's wire.
        for section in recovered:
            for value in section.values():
                if isinstance(value, str):
                    value.encode("utf-8")
        if recovered == effect:
            return summary, details, True
    except ValueError:
        pass
    return summary, "The effect can't be shown exactly.", False


# What of an exact preview a person reads under Details, by its name there ("": it needs none), in the order it stands.
_READING = {"Command": "", "Address": "", "Target": "File", "Change": "", "Before": "Before", "Old text": "Before",
            "After": "After", "New text": "After", "Tool message": "Said by the program, not checked", "Working folder": "Folder"}
_READING_ON = {"Runs in background": "It goes on in the background.", "Replace all": "Everywhere in this file."}


def _in_folder(path: str, folder: str) -> str:
    """A file's name inside a folder, when its whole path surely lies there as it is written and the short name reads
    like no other place (~, a space before a slash); else its path as it came."""
    inside = path[len(folder) + 1:] if folder.strip("/") and path.startswith(folder + "/") else ""
    elsewhere = inside.startswith("~") or inside != inside.lstrip() or {"", ".", ".."} & set(inside.split("/"))
    return path if elsewhere else inside


def _in_codes(text: str, name: bool) -> str:
    """The same with each sign written out that may only look like another one (a letter of another alphabet, a slash
    that is none); "" if there is none. In a command and an address that is every sign that is not plain. In a file's
    name a western letter that is plain to see stays (é, ø, ß), also as macOS writes it: the letter, then its accent."""
    unusual = _UNUSUAL if name else _NOT_PLAIN
    def whole(pair: re.Match) -> str:
        one = unicodedata.normalize("NFC", pair[0])
        return one if len(one) == 1 and not unusual.match(one) else pair[0]
    if name:
        text = re.sub("[A-Za-z][\u0300-\u036f]", whole, text)
    return unusual.sub(lambda sign: f"\\u{{{ord(sign[0]):x}}}", text) if unusual.search(text) else ""


_NOT_PLAIN = re.compile("[^\x00-\x7f]")
_UNUSUAL = re.compile("[^\x00-\x7f\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]")
_ODD_SPACE = re.compile("[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")


def approval_reading(details: str, complete: bool, request: str, own_folder: str = "") -> list[list[str]]:
    """What stands under Details of a request, for a person: [its name, its text] of all it would do (a sentence is a
    name without a text), from its exact preview. Left out is only what changes nothing here: the tool's own name and
    kind, what the program calls the request (its title; its description stands in the question, approval_ask) and its
    answers, how long it waits, and the folder made for this job (own_folder), also where a file in it is named by its
    whole path. What the eye cannot tell of a command, an address or a name stands there once more in codes; of a file's
    text its odd spaces are told, and the page writes out what hides or turns it and a letter of another alphabet in a
    Latin word. One that cannot be shown says why, and stands below as it came."""
    if not complete:
        return [[details, ""], *([["", request]] if request else [])]
    header, *parts = _parse_approval(details)
    rows = []
    # The job's own folder too, when a name starts from it and leaves it.
    leaves = any(isinstance(name := part.get("Target"), str) and name[:1] != "/" and ".." in name.split("/") for part in parts)
    for part in (*parts, {} if own_folder and not leaves else {"Working folder": header.get("Working folder")}):
        shown = {}
        for label, name in _READING.items():
            text = part.get(label)
            if not isinstance(text, str) or not text and name != "After":
                continue
            if name == "File":
                text = _in_folder(text, own_folder)
            if name in ("File", "Folder"):  # (a name stays one line, in the way the page writes a sign out)
                text = text.replace("\\", "\\\\").replace("\n", "\\u{a}").replace("\t", "\\u{9}")
            row = [{"File diff": "Change in the file"}.get(text, text), ""] if label == "Change" else [name, text] if text else [f"{name} (empty)", ""]
            shown[name or label] = row  # (the same text under two labels, checked to be the same: once)
        for name, row in shown.items():
            rows.append(row)
            if name in ("Command", "Address", "File", "Folder"):
                if codes := _in_codes(row[1], name in ("File", "Folder")):
                    rows.append(["The same, with its unusual signs as codes", codes])
            elif name in ("Before", "After") and _ODD_SPACE.search(row[1]):
                rows.append(["Some spaces in this text are not ordinary ones.", ""])
        rows += [[words, ""] for label, words in _READING_ON.items() if part.get(label) is True]
    return rows


def _asked_address(call: dict) -> str:
    """The web address a request that can be allowed opens, wherever the request carries it; "" for any other."""
    meta = (call.get("_meta") or {}).get("x.ai/tool") or {}
    if (meta.get("name") or call.get("name") or call.get("kind")) != "web_fetch":
        return ""
    return str({**(call.get("rawInput") or {}), **(meta.get("input") or {})}.get("url") or "")


def approval_sentence(call: dict, complete: bool, workspace: str = "") -> str:
    """A request in one sentence, as the job's own notes keep it for her mind."""
    return f"The Worker wants to {_approval_wish(call, complete, workspace)}."


def approval_ask(call: dict, complete: bool, workspace: str = "") -> str:
    """The same as the person reads it, on this Mac or on a phone: she asks, for they asked her and have never met a Worker.
    A command names nothing a person knows, so what its Worker said it is for stands behind it."""
    wish = _approval_wish(call, complete, workspace, asked=True)
    why = _command_reason(call) if complete else ""
    return f"I'd like to {_ASKED.get(wish, wish)}{f': {why}' if why else ''}{'' if why.endswith(('.', '!', '?', '…')) else '.'}"


THEIR_FOLDERS = ("Documents", "Desktop", "Downloads")
_TO_SAVE: dict[str, dict[str, str]] = {}  # Worker -> {a file a card asked to save whole: the SHA-256 of its text}


def _asked_to_save(worker: str, call: dict) -> None:
    """Keep what a request that can be allowed saves: its file, and the bytes it is to hold (the last 100 Workers)."""
    meta = (call.get("_meta") or {}).get("x.ai/tool") or {}
    args = {**(call.get("rawInput") or {}), **(meta.get("input") or {})}
    path, text = args.get("file_path") or args.get("path"), args.get("content")
    if (meta.get("name") or call.get("name") or call.get("kind")) in ("write", "edit") and isinstance(text, str):
        _TO_SAVE.setdefault(worker, {})[path] = hashlib.sha256(text.encode()).hexdigest()
        while len(_TO_SAVE) > 100:
            _TO_SAVE.pop(next(iter(_TO_SAVE)))


def _with_places(worker: str, names: list[str]) -> list[str]:
    """Files xPerfect did not take, by name: a file a card asked to save, and that stands there now byte for byte, by its
    whole path, so she can say where it is. Nothing is copied or offered."""
    places: dict[str, list[str]] = {}
    for path, digest in list(_TO_SAVE.get(worker, {}).items()):
        if path.isprintable() and Path(path).name in names:
            with contextlib.suppress(OSError, ValueError):
                attachments.worker_file({"path": path, "sha256": digest})
                places.setdefault(Path(path).name, []).append(path)
    return [told for name in names for told in places.get(name) or [name]]


def _their_folders() -> tuple[list[Path], bool]:
    """Their Documents, Desktop and Downloads and the folders right in them, and whether these are all of them. One macOS has
    not let this app into is never listed (macOS would ask them), nor one that lies only in their cloud: it would be fetched, and
    nothing was just saved there, for that fetches it too."""
    from core import acquaint
    allowed = acquaint._first_grants(None)
    folders, whole = [Path.home() / name for name in THEIR_FOLDERS], allowed.issuperset(THEIR_FOLDERS)
    for folder in [one for one in folders if one.name in allowed]:
        try:
            with os.scandir(folder) as entries:
                for one in entries:
                    if one.is_symlink():  # (to a folder of theirs elsewhere, it may be)
                        whole = False
                    elif not one.name.startswith(".") and one.is_dir(follow_symlinks=False):
                        if not _only_in_cloud(one.stat(follow_symlinks=False)):
                            folders.append(Path(one.path))
        except OSError:
            whole = False
    return folders, whole


def _only_in_cloud(stat_) -> bool:
    return bool(getattr(stat_, "st_flags", 0) & 0x40000000)  # (SF_DATALESS: to read it is to fetch it)


def _in_their_folder(file: Path, digest: str, theirs: tuple[list[Path], bool] | None = None) -> str | None:
    """Where a file a Worker made in its workspace lies in a folder of theirs too (_their_folders), under its own name and
    byte for byte: she names that place, and never doubts what is there. "" where it surely lies in none of these, so she
    never swears to a place only claimed; None where that is not known, or another file lies there under that name."""
    folders, sure = theirs or _their_folders()
    for folder in folders:
        path = folder / file.name
        try:
            there = path.lstat()
        except OSError as error:
            sure = sure and isinstance(error, FileNotFoundError)
            continue
        sure = False
        with contextlib.suppress(OSError, ValueError):
            if path != file and there.st_size == file.lstat().st_size and not _only_in_cloud(there):
                attachments.worker_file({"path": str(path), "sha256": digest})
                return str(path)
    return "" if sure else None


def place_of(ref: dict) -> str:
    """Where an offered file lies for them, to be opened by a press. The place its run's record names comes first, as the file
    is there now: they may have worked on it since. Then the offered file itself, and then the same bytes under its name in a
    folder of theirs. The first two count under the name they pressed alone, and in a folder they see in the Finder: a change
    of theirs in a Worker's own copy would be lost. "" where none does: it is downloaded."""
    path = Path(ref["path"])
    with contextlib.suppress(OSError, ValueError):
        for place in (Path(ref.get("source") or path), path):
            if place.name == path.name and _in_sight(place) and place.is_file():
                return str(place)
    return _in_their_folder(path, ref["sha256"]) or ""


def _in_sight(path: Path) -> bool:
    """In their home, in a folder the Finder shows: not in the Library or a hidden folder, where a change of theirs would be lost.
    What a link leads to is judged as well: such a place too, or one in their cloud's own folder or on a disk of theirs."""
    def shown(place: Path, home: Path, led: bool = False) -> bool:
        parts = place.relative_to(home).parts if place.is_relative_to(home) else ()
        if led and not parts and place.parts[1:2] == ("Volumes",):
            parts = place.parts[2:]
        if led and parts[:2] in (("Library", "CloudStorage"), ("Library", "Mobile Documents")):
            parts = parts[2:]
        return bool(parts) and parts[0] != "Library" and not any(part.startswith(".") for part in parts)
    return shown(path, Path.home()) and shown(path.resolve(), Path.home().resolve(), led=True)


def _command_reason(call: dict) -> str:
    """What a command is for, as its Worker wrote it into the request: one line, never a whole text; "" for none, and for
    one with signs that hide or turn it. It is the Worker's word: what the command does stands exactly under Details."""
    meta = (call.get("_meta") or {}).get("x.ai/tool") or {}
    if (meta.get("name") or call.get("name") or call.get("kind")) not in ("execute", "run_terminal_command"):
        return ""
    said = {**(call.get("rawInput") or {}), **(meta.get("input") or {})}.get("description")
    said = " ".join(said.split()) if isinstance(said, str) else ""
    return textwrap.shorten(said, 140, placeholder=" …") if said.isprintable() and any(map(str.isalnum, said)) else ""


_ASKED = {"run a command on this Mac": "run a command on your Mac", "use a tool whose effect cannot be shown":
          "use a tool, but I can't show you what it would do, so the only answer is No"}


def _stands_there(paths: list, workspace: str) -> str:
    """How much is in the one file these name, as it stands on this Mac now; "" for none, an empty one, or a place unknown."""
    if len(places := {Path(workspace, path) for path in paths if isinstance(path, str)}) == 1 and (place := places.pop()).is_absolute():
        with contextlib.suppress(OSError, ValueError):
            there = place.stat()
            return attachments._size(there.st_size) if stat.S_ISREG(there.st_mode) and there.st_size else ""
    return ""


def _said_name(path: str, workspace: str) -> str:
    """A document by its name as a person says it ("Lake weekend packing list"), without its ending and the signs between
    its words: only where two words or more are all there is to it. One word can be a file a program obeys (CLAUDE.md,
    requirements.txt), one with a dot or a quote mark within could pass for another file (setup.command.pdf), and one in a
    hidden folder is a program's: each is said by its whole name. Details have every name and place whole."""
    place = Path(path)
    with contextlib.suppress(ValueError):  # (the Worker's own folder may lie in a hidden one)
        place = place.relative_to(workspace)
    words = place.stem.replace("_", " ").split()
    plain = len(words) > 1 and re.fullmatch(r"[\w '’-]+", place.stem) and not any(part.startswith(".") for part in place.parts)
    return f"“{' '.join(words)}”" if plain and place.suffix.lower() in _DOCUMENTS else place.name


# (never .key: a slide show's, and a secret key's)
_DOCUMENTS = (".md", ".markdown", ".txt", ".rtf", ".pdf", ".doc", ".docx", ".pages", ".csv", ".xls", ".xlsx", ".numbers",
              ".ppt", ".pptx")


def _approval_wish(call: dict, complete: bool, workspace: str = "", asked: bool = False) -> str:
    """What a request would do, from typed fields only; private contents stay in Details. A file that is there already is
    replaced, and how much goes is said: the request itself does not tell. asked: as the person reads it (_said_name)."""
    if not complete:
        return "use a tool whose effect cannot be shown"
    meta = (call.get("_meta") or {}).get("x.ai/tool") or {}
    operation = meta.get("name") or call.get("name") or call.get("kind")
    args = {**(call.get("rawInput") or {}), **(meta.get("input") or {})}
    if operation in ("execute", "run_terminal_command"):
        return "run a command on this Mac"
    if operation == "web_fetch":
        return f"open a web page on {_web_site(_asked_address(call))}"
    paths = [args.get("path") or args.get("file_path")]
    paths += [block.get("path") for block in call.get("content") or [] if block.get("type") == "diff"]
    names = list(dict.fromkeys(Path(path).name for path in paths if isinstance(path, str)))
    # A long or control-bearing native filename is still available whole in Details.
    target = names[0] if len(names) == 1 and 0 < len(names[0]) <= 60 and names[0].isprintable() else "a file"
    if asked and target != "a file":
        said = {_said_name(path, workspace) for path in paths if isinstance(path, str)}
        target = said.pop() if len(said) == 1 else target
    if len(names) > 1:
        target = f"{len(names)} files"
    content = args.get("content")
    if operation in ("write", "edit") and isinstance(content, str):
        there = _stands_there(paths, workspace)
        return f"replace {target} ({there}) with a new version ({attachments._size(len(content.encode('utf-8', 'surrogatepass')))})" if there else f"save {target}"
    action = "read" if operation in ("read", "read_file") else "change"
    return f"{action} {target}"


def _approval_request(pending: dict, workspace: str) -> tuple[str, str, bool, str]:
    """The full native request uses xPerfect's control digest encoding without a field projection."""
    native = pending.get("request")
    call = native.get("toolCall") if isinstance(native, dict) else None
    summary, details, can_allow = _approval_preview(call, workspace)
    try:
        full_request = json.dumps(pending, sort_keys=True, separators=(",", ":"), allow_nan=False)
        # Lone surrogates are not Unicode scalar values. A surrogate pair in a
        # Python string must also stay distinct from a single non-BMP character.
        if json.loads(full_request) != pending:
            raise ValueError("Invalid request text")
        json.dumps(pending, ensure_ascii=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        return summary, "The full request can't be shown exactly.", False, ""
    if (not isinstance(native, dict) or native.keys() - {"sessionId", "toolCall", "options"}
            or "sessionId" in native and not isinstance(native["sessionId"], str)):
        return summary, "The request has unknown fields.", False, full_request
    return summary, details, can_allow, full_request


# An answer that may not be one (Dreaming on this Mac's model, 30k of its 65k context, nothing cut): its model
# began a tool call without its call token, wrote its own markup as text and drifted into a chat reply; its harness took
# that turn for the answer, and xPerfect for a completed run. The tokens a model's vocabulary reserves for its own framing
# (typed control or user-defined: <|im_end|>, <think>, <tool_call>) are consumed by the server that frames its turns, so
# one in an answer is a sign its turn broke off. A real answer can quote one (docs, code, logs, notes), so text alone
# never fails or drops an answer: the outcome keeps it and says which (its "unframed": the marks), and each caller
# decides by its own outputs. Only for places on this Mac by their declared kind (XPerfect.here); the tokens are read
# from the model's own vocabulary through the server that runs it (Ollama), never from a list of words.
FRAMING_BYTES = 32 * 1024 * 1024  # the most of a vocabulary read (qwen3.6's, with its merges and scores: about 12 MB)
FRAMING_WAIT = 10.0  # s: the most a lookup takes of its caller's time (all of it a job's outcome has, which has none)
FRAMING_FETCH = 30.0  # s: one fetch of a vocabulary, in all, whoever waits for it
FRAMING_BACKOFF = (60.0, 3600.0)  # s: after a fetch fails, the next one waits this long, doubling up to the most
_FRAMING: dict[tuple[str, str], tuple[str, frozenset]] = {}  # (server, model) -> (its digest, its framing tokens)
_PENDING: dict[tuple[str, str], tuple] = {}  # (server, model) -> (event loop, the one fetch under way)
_RETRY: dict[tuple[str, str], tuple[float, float]] = {}  # (server, model) -> (no fetch before, the wait after the next)


def _markup(token) -> bool:
    """A reserved token shaped as markup (<...> or [...], no space in it): never a digit, a run of spaces or a word that
    a vocabulary marks as its own."""
    return (isinstance(token, str) and len(token) >= 3 and token[0] + token[-1] in ("<>", "[]")
            and not any(c.isspace() for c in token))


def _capped(method: str, url: str, body: dict | None, cap: int, seconds: float) -> bytes:
    """A response read whole within `cap` bytes and `seconds` in all (a server that drips is cut off too)."""
    end, got = time.monotonic() + seconds, bytearray()
    with httpx.Client(timeout=httpx.Timeout(min(seconds, 10.0))) as client:
        with client.stream(method, url, json=body) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                got += chunk
                if len(got) > cap or time.monotonic() > end:
                    raise ValueError(f"over {cap} bytes or {seconds:.0f} s")
    return bytes(got)


def _digest(base: str, model: str, seconds: float) -> str:
    """Which model the server has under this name now (its digest, Ollama's /api/tags): "" when unknown."""
    try:
        listed = json.loads(_capped("GET", f"{base}/api/tags", None, 1024 * 1024, seconds)).get("models") or []
    except (httpx.HTTPError, ValueError, OSError, AttributeError):
        return ""
    names = {model, model if ":" in model else f"{model}:latest"}
    return next((str(m.get("digest") or "") for m in listed if isinstance(m, dict)
                 and (m.get("name") in names or m.get("model") in names)), "")


def _array(text: str, key: str) -> list:
    """One array of a large JSON object, decoded alone (a vocabulary's merges and scores are never built)."""
    decoder, at = json.JSONDecoder(), 0
    while (at := text.find(f'"{key}":', at)) >= 0:  # (a key inside a string is escaped, \"key\" there: never found)
        at += len(key) + 3
        while at < len(text) and text[at] in " \t\r\n":
            at += 1
        try:
            found, _ = decoder.raw_decode(text, at)
        except ValueError:
            continue
        if isinstance(found, list):
            return found
    return []


def _read_framing(base: str, model: str) -> frozenset:
    try:
        text = _capped("POST", f"{base}/api/show", {"model": model, "verbose": True}, FRAMING_BYTES, FRAMING_FETCH).decode()
    except (httpx.HTTPError, ValueError, OSError, UnicodeDecodeError):
        return frozenset()
    tokens, kinds = _array(text, "tokenizer.ggml.tokens"), _array(text, "tokenizer.ggml.token_type")
    return frozenset(t for t, k in zip(tokens, kinds) if k in (3, 4) and _markup(t))  # (3 control, 4 user-defined)


async def _fetch(key: tuple[str, str], digest: str) -> frozenset:
    found = await asyncio.to_thread(_read_framing, *key)
    if found:
        _FRAMING[key] = (digest, found)
        _RETRY.pop(key, None)
        return found
    wait = min(FRAMING_BACKOFF[1], _RETRY[key][1] * 2) if key in _RETRY else FRAMING_BACKOFF[0]
    if key not in _RETRY:  # (said once a streak: an unchecked answer is never taken for a checked one)
        log.warning("%s at %s: its framing tokens could not be read; its answers are not checked (next try in %.0f s)",
                    key[1], key[0], wait)
    _RETRY[key] = (time.monotonic() + wait, wait)
    return found


async def framing(base: str, model: str, deadline: float) -> frozenset:
    """A model's own framing tokens (see above), as the server that runs it types them, within its caller's own time
    (deadline, on time.monotonic()). Read once for the model the server has under that name now (its digest: another
    model behind the same name is read again), by one fetch whoever asks at once; after a fetch fails, not again until
    its backoff. None when not read in time: nothing is checked then (the fetch goes on, for the next one)."""
    key, end = (base.rstrip("/"), model), min(deadline, time.monotonic() + FRAMING_WAIT)  # (one time for all of it)
    left = lambda: max(0.0, end - time.monotonic())  # noqa: E731
    if left() <= 0:
        return frozenset()
    try:
        digest = await asyncio.wait_for(asyncio.to_thread(_digest, *key, left()), left())
    except asyncio.TimeoutError:
        digest = ""
    kept = _FRAMING.get(key)
    if kept and (kept[0] == digest or not digest):  # (the same model, or the server could not say: the one known)
        return kept[1]
    if not digest or time.monotonic() < _RETRY.get(key, (0.0, 0.0))[0]:
        return frozenset()
    loop = asyncio.get_running_loop()
    pending = _PENDING.get(key)
    if pending is None or pending[0] is not loop or pending[1].done():
        pending = (loop, loop.create_task(_fetch(key, digest)))
        _PENDING[key] = pending
    try:
        return await asyncio.wait_for(asyncio.shield(pending[1]), left())
    except asyncio.TimeoutError:
        return frozenset()


def unframed(text: str, marks) -> list[str]:
    """The framing tokens in an answer, sorted (see above): a sign, never a verdict, that its turn broke off."""
    return sorted(m for m in marks if m in (text or ""))


def markup_line(marks: list[str]) -> str:
    """The one plain line a job's answer carries when its model's own markup appeared in it."""
    return f"(Its model's own markup ({' '.join(marks)}) appeared in this answer: it may have broken off before it was done.)"


# Workers on this Mac beside online ones (the settings page: both ticked under Workers; WORKERS_LOCAL=also,
# or =first when the one on this Mac is preferred). xPerfect runs a harness one way per instance (its endpoint,
# its model, how many jobs at once, and the one coordinator are the deployment's own settings), so the Workers on
# this Mac keep their own xPerfect on its own ports (brain/state-local, XPERFECT_LOCAL_STATE and _API, set by vx)
# and each job is sent to the place its Worker lives on, and stays there: it is remembered with the job.
LOCAL = "local"  # the Worker on this Mac, as a job names it beside xPerfect's own harness names


def mixed() -> bool:
    """Whether Workers on this Mac run beside online ones (two places)."""
    return (os.environ.get("WORKERS") == "signed-in" and os.environ.get("WORKERS_LOCAL") in ("also", "first")
            and bool(os.environ.get("XPERFECT_LOCAL_STATE")) and bool(os.environ.get("XPERFECT_LOCAL_API")))


def fallbacks() -> list[str]:
    """The harnesses a job runs on again, in order, when its own route is down: the others you chose (WORKER_FALLBACK,
    commas), for signed-in Workers only. The local profile declares none: nothing local ever moves online by itself."""
    if os.environ.get("WORKERS") != "signed-in":
        return []
    first = os.environ.get("WORKER_PROFILE", "")
    return [h for h in dict.fromkeys(os.environ.get("WORKER_FALLBACK", "").split(",")) if h and h != first]


def harnesses() -> list[str]:
    """Every Worker a job may go to: the one you prefer first, then the others you chose. With Workers on this
    Mac beside online ones, the one on this Mac is named LOCAL."""
    first = os.environ.get("WORKER_PROFILE", "codex-cli")
    online = ([first] if first else []) + fallbacks()
    marks = None
    if os.environ.get("WORKERS") == "signed-in":
        from core.state import setting
        # A tick or a confirmed connection can add a program while the old profile is still running.
        marks = setting("workers")
        if isinstance(marks, dict):
            for key in ("on", "joined"):
                if isinstance(names := marks.get(key), list):
                    online.extend(h for h in names if isinstance(h, str) and h in PROVIDER and h not in online)
    if not mixed() or isinstance(marks, dict) and LOCAL in (marks.get("out") or []):
        return online
    return [LOCAL, *online] if os.environ["WORKERS_LOCAL"] == "first" else [*online, LOCAL]


def goes_local(harness: str = "") -> bool:
    """Whether a job runs on this Mac's own place of a mix: the Worker named for it, or unnamed, the one you prefer."""
    return mixed() and (harness or harnesses()[0]) == LOCAL


def on_this_mac(job: dict) -> bool:
    """Whether a saved job lives on the mix's place on this Mac. (All Workers on this Mac: that place is the
    only one, and the main one.)"""
    return job.get("place") == LOCAL and mixed()


# A Worker's harness, as xPerfect's provider of its accounts (Connections: "Connect another account")
PROVIDER = {"claude-code": "claude", "codex-cli": "codex", "grok-build": "grok"}


def route(harness: str, account: str = "") -> str:
    """One way a job can run: a harness on this Mac's own sign-in ("codex-cli"), or on an account you connected
    in xPerfect ("codex-cli@<account id>")."""
    return f"{harness}@{account}" if account else harness


def parts(token: str) -> tuple[str, str]:
    """A route as (harness, account id), the account "" for this Mac's own sign-in."""
    harness, _, account = (token or "").partition("@")
    return harness, account


def route_state(token: str, failure_class: str, cooldown_until: str = "") -> dict:
    """One route a job or a routine tried and found down, typed, as her note and the record carry it: the route, its
    harness, the account it ran on ("this_mac": this Mac's own sign-in), xPerfect's failure class, what that class
    means for the account (core/accounts.kind: limited, sign_in, refused, down), and when xPerfect said its route's
    cooldown ends (its run's provider_route_cooldown_until), only when it said so."""
    from core import accounts as found
    harness, account = parts(token)
    return {"route": token, "harness": harness, "account": account or "this_mac", "failure_class": failure_class,
            "state": found.kind(failure_class), **({"cooldown_until": str(cooldown_until)} if cooldown_until else {})}


def _cooldown(run: dict) -> dict:
    """When xPerfect's record of a run says its route's cooldown ends ({"cooldown_until"}), else nothing."""
    until = run.get("provider_route_cooldown_until") if isinstance(run, dict) else None
    return {"cooldown_until": str(until)} if until else {}


def turned_off() -> set[str]:
    """The routes you turned off on the settings page (Accounts): never used, never logged out or deleted."""
    from core.state import setting
    off = setting("accounts_off", []) or []
    return {str(t) for t in off} if isinstance(off, list) else set()


def sits_out(profile: str, blocker) -> bool:
    """A backup run's Worker on an AI that cannot manage: its conversation is on the configured manager, which sits
    out, so that account's own typed refusal says nothing about this Worker, and its goal is dispatched all the
    same (xPerfect keeps the turn and its goal, and a dispatch needs no manager)."""
    return bool(profile) and profile not in COORDINATING and str(blocker or "") in ROUTE_DOWN


CHATS_OWN = "grok_mind"  # (the chat's own Grok sign-in, as core/accounts names it)


def account_off(token: str, off) -> bool:
    """Earlier versions saved the shared sign-in's switch only on the chat side."""
    if token in off:
        return True
    if token != "grok-build":
        return False
    from core.provider_switch import turned_off as switched
    from settings import runtime
    if runtime.own_is_off(CHATS_OWN):
        return not runtime.setup_off(CHATS_OWN)
    return CHATS_OWN in os.environ.get("KEYS_OFF", "").split() and bool(switched(CHATS_OWN))


def _on_chats(token: str) -> bool:
    """Whether a job the person asks for runs on the chat's own sign-in on this route (WORKER_GROK_SIGN_IN)."""
    return token == "grok-build" and os.environ.get("WORKER_GROK_SIGN_IN") == "1"


def _chats_out(token: str) -> bool:
    """Whether that sign-in, which such a job would run on, was last found missing, and not made again since."""
    from core import accounts as found
    return (_on_chats(token) and found.resting(CHATS_OWN, work=True)
            and (found.states().get(found.route(CHATS_OWN)) or {}).get("state") == "sign_in")


def found_down(token: str, failure_class: str, until=None, status=None, refusal=None) -> None:
    """A job the person asked for found this route down (core/accounts.down). Refused for its sign-in on the chat's own,
    it is that one that is marked: signing in again on its row ends it at once (before, the whole of Grok was marked, so
    after they had signed in again it still went last for a day). A limit or a refusal is the plan's, as before."""
    from core import accounts as found
    if failure_class == REJECTED:
        refusal = refusal or {}  # (Accounts says what the job itself said: the same way out, in the provider's words)
        reason = refusal.get("reason") if refusal.get("reason") in KNOWN else "request"
        found.down(token, failure_class, ask=failure_class, status=status, reason=reason, quote=refusal.get("quote"), by="job")
    elif _on_chats(token) and found.kind(failure_class) == "sign_in":
        found.down(CHATS_OWN, failure_class, by="job")
    else:
        found.down(token, failure_class, until=until)


def still_open(routes: list[str], token: str, failure_class: str) -> list[str]:
    """The routes left to try after this one failed so: a program that cannot run serves none of its accounts."""
    return [t for t in routes if failure_class not in PROGRAM or parts(t)[0] != parts(token)[0]]


def found_up(token: str, *, job_began: float | None = None) -> None:
    """Such a job was done on this route: that account answers. On the chat's own sign-in it ends a miss that a job
    found, never one her own mind found (her next turn on it says that)."""
    from core import accounts as found
    found.up(token, job_began=job_began)
    if _on_chats(token) and (found.states().get(found.route(CHATS_OWN)) or {}).get("by") == "job":
        found.up(CHATS_OWN)


KNOWN = ("spent", "third_party_usage", "request")  # (refusals of the account itself, by chat or by a job)


def resting(token: str) -> bool:
    """Share chat's refusal pause. Ordinary chat delays do not hold up a Worker."""
    from core import accounts
    last = accounts.states().get(accounts.route(token)) or {}
    return time.time() < accounts.rest_end(last, work=last.get("reason") not in KNOWN)


def ready(token: str) -> bool:
    """Whether a job the person asks for may be tried on this route now, as it was last found (core/accounts). A
    Worker given the chat's own sign-in (WORKER_GROK_SIGN_IN) runs such a job on that one: a "sign_in" mark left on it
    by a routine, which runs with nobody there and never has the chat's, says nothing about this job; the chat's own
    mark does."""
    from core import accounts as found
    access = os.environ.get("WORKER_GROK_SIGN_IN")
    if token == "grok-build" and access == "0":  # (turned off for Workers: _worker refuses it)
        return False
    if _chats_out(token):
        return False
    if token != LOCAL and found.program_out(token):
        return False
    if token == LOCAL or not resting(token):
        return True
    return (token == "grok-build" and access == "1"
            and (found.states().get(found.route(token)) or {}).get("state") == "sign_in"
            and not found.resting("grok_mind", work=True))


class PartialTools(list[str]):
    """The program gave these names before the rest of its list timed out."""


async def connection_lists(xp, routes, settings):
    """Share an in-flight scan. A late list can serve the next job once, for at most 30 seconds."""
    from brain import coordinator

    async def refresh(route):
        try:
            names = await asyncio.to_thread(lambda: native_tools(route) if coordinator.enabled(route) and ready(route) else None)
            if xp._tool_reads is reads and coordinator.enabled(route):
                xp.last_tools[route] = names
        finally:
            reads[route] = time.monotonic()

    if getattr(xp, "_tool_settings", None) != settings:
        # Keep previous names for the coordinator's switched-off notice only, never across a sign-in change.
        _, sign_ins, _, removed, *_, added = settings
        accounts = (sign_ins, added)
        known = getattr(xp, "last_tools", {}) if getattr(xp, "_tool_accounts", None) == accounts else {}
        xp.last_tools = {r: v for r, v in known.items() if r not in routes and r not in removed}
        xp._tool_accounts = accounts
        xp._tool_settings, xp._tool_reads = settings, {}
    reads = xp._tool_reads
    for route in routes:
        if route not in reads or isinstance(reads[route], float) and time.monotonic() - reads[route] >= 30:
            reads[route] = asyncio.create_task(refresh(route))
    pending = [reads[r] for r in routes if isinstance(reads[r], asyncio.Task)]
    if pending:
        await asyncio.wait(pending, timeout=1.25)  # Background admission only. A slow program leaves its tools unknown.
    if xp._tool_reads is not reads:
        return {}
    for route in routes:
        if isinstance(reads.get(route), float):
            reads.pop(route)
    return {r: xp.last_tools[r] for r in routes if r not in reads and r in xp.last_tools}


def native_tools(token: str) -> list[str] | None:
    """Ask just the selected account for names, never for a turn. No server config or descriptions in the brief."""
    from core import accounts, native_models
    program, account = parts(token)
    if (os.environ.get("VX_RUNTIME") != "live" or program not in COORDINATING
            or not (binary := native_models.installed().get(program))):
        return None
    command = [binary]
    if account:
        provider = PROVIDER[program]
        home = next((a["home"] for a in accounts.added(provider) if a["id"] == account), "")
        if not home:
            return None
        folder = Path(home) / provider
        keys = ("CODEX_HOME",) if provider == "codex" else ("CLAUDE_CONFIG_DIR", "CLAUDE_SECURESTORAGE_CONFIG_DIR")
        command = ["/usr/bin/env", *(f"{k}={folder}" for k in keys), binary]
    names, own, complete = set(), set(), True  # own: connected at the account itself, not set up on this Mac

    def add(name, account=False):
        if isinstance(name, str) and re.fullmatch(r"[\w@.:+ -]{1,80}", name):
            names.add(name)
            if account:
                own.add(name.removeprefix("claude.ai "))

    try:
        if program == "claude-code":
            with native_models._Talk([*command, "-p", "--input-format", "stream-json", "--output-format",
                                      "stream-json", "--verbose", "--no-session-persistence"], 3) as talk:
                key = "initialize"
                while time.monotonic() < talk.until:
                    talk.say({"type": "control_request", "request_id": key, "request": {"subtype": key}})
                    reply = talk.hear(lambda m: m.get("type") == "control_response" and
                                      m["response"].get("request_id") == key)["response"].get("response") or {}
                    if key == "mcp_status" and not isinstance(reply.get("mcpServers"), list):
                        complete = False
                    for item in reply.get("commands") or []:
                        if ":" in (item.get("name") or ""):
                            add(item["name"].partition(":")[0])
                    for item in reply.get("mcpServers") or []:
                        if item.get("status") == "connected":
                            add(item.get("name"), item.get("scope") == "claudeai")
                    if key == "mcp_status":
                        if not any(item.get("status") == "pending" for item in reply.get("mcpServers") or []):
                            break
                        time.sleep(.05)
                    key = "mcp_status"
                else:
                    complete = False
        else:
            with native_models._Talk([*command, "app-server"], 3) as talk:
                talk.say({"id": 0, "method": "initialize", "params": {"clientInfo": {"name": "jobs", "version": "1"}}})
                talk.hear(lambda m: m.get("id") == 0)
                talk.say({"method": "initialized"})
                pending = {"app/list", "mcpServerStatus/list", "plugin/list"}
                for method in pending:
                    talk.say({"method": method, "id": method, "params": {}})
                while pending and time.monotonic() < talk.until:
                    page = talk.hear(lambda m: m.get("id") in pending and "method" not in m)
                    method = page["id"]
                    result = page.get("result") or {}
                    if not isinstance(result.get("marketplaces" if method == "plugin/list" else "data"), list):
                        complete = False
                    for item in result.get("data") or []:
                        if item.get("isAccessible") is True or item.get("tools"):
                            add(item.get("name"), item.get("isAccessible") is True and item.get("isEnabled") is not False)
                    for market in result.get("marketplaces") or []:
                        for plugin in market.get("plugins") or []:
                            if plugin.get("installed") and plugin.get("enabled"):
                                add(plugin.get("name"))
                    if cursor := result.get("nextCursor"):
                        talk.say({"method": method, "id": method, "params": {"cursor": cursor}})
                    else:
                        pending.remove(method)
                complete = complete and not pending
    except (native_models.NoAnswer, OSError, ValueError, TypeError, KeyError, AttributeError):
        complete = False
    if own or complete:  # (for the Accounts page, beside the job: it never waits for this)
        import threading
        from settings import runtime
        threading.Thread(target=runtime.keep_brought, args=(PROVIDER[program], account, own, complete), daemon=True).start()
    if complete:
        return sorted(names)
    return PartialTools(sorted(names)) if names else None


def backups(first: str) -> list[str]:
    """Where a job runs again when its route is down: the other online Workers you chose, in order, and last the
    Worker on this Mac when it is ticked beside them. It stands by like the others: better done here than not at
    all (with every subscription at its limit, every job failed in seconds). A job on this Mac has
    none: nothing on this Mac moves online by itself."""
    if first == LOCAL:
        return []
    choices = harnesses()
    return [h for h in choices if h not in (first, LOCAL)] + ([LOCAL] if LOCAL in choices else [])


def _config(local: bool = False) -> dict:
    return json.loads((Path(os.environ["XPERFECT_LOCAL_STATE" if local else "XPERFECT_STATE"]) / "config.json").read_text())


def job_text(job: str, part: str) -> Path:
    from core.state import STATE_ROOT
    return STATE_ROOT / "core" / "job-texts" / f"{job}-{part}.txt"


def keep_text(job: str, part: str, text: str) -> Path:
    """A job's own words kept for it, owner-only (0600), until it is told (forget_texts)."""
    if part == "brief":  # The first prepared Worker's brief is also used on a later answer.
        text = help_skill.brief_for(job, text)
    path = job_text(job, part)
    from core.state import closed_dir
    closed_dir(path.parent)  # (0700 from the start)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # (a new file, 0600 before any byte is written)
    with os.fdopen(fd, "w") as out:
        out.write(text)
    os.replace(tmp, path)  # (whole, and never in a file anyone else could read)
    return path


def close_unpicked(job: str) -> None:
    """As a job leaves (core/jobs.LEAVING, before forget_texts): the Workers prepared for it and not picked are closed
    (records only, kept until the job closes). In the background: a job's leaving never waits on xPerfect."""
    try:
        kept = json.loads(job_text(job, "unpicked").read_text())
        workers = [str(w) for w in kept.get("workers") or [] if w]
    except (OSError, ValueError, AttributeError):
        return
    if not workers:
        return

    async def close() -> None:
        xp = XPerfect(local=bool(kept.get("local")))
        try:
            for worker in workers:
                if not await xp.close(worker):
                    log.warning("job %s: its unpicked Worker %s could not be closed", job, worker)
        finally:
            await xp.http.aclose()
    import threading
    threading.Thread(target=lambda: asyncio.run(close()), name=f"unpicked-{job}", daemon=True).start()


NAMES = {"claude-code": "Anthropic's Claude Code on the user's Claude plan",
         "codex-cli": "OpenAI's Codex on the user's ChatGPT plan",
         "grok-build": "xAI's Grok Build on the user's Grok plan"}
BRIEF_NOTE = ("Your brief for this job is this file, whole and exact ({n:,} characters). Read it all first, in sections "
              "small enough to see every line, then carry out its request.\n{path}")


def brief_line(job: str, worker: str, brief: str) -> str:
    """The one line a prepared Worker's start carries: its own brief, kept whole in this job's file (its {worker}, its
    own tools), so the coordinator never retypes the conversation or their words: the file is them, byte for byte."""
    brief = help_skill.brief_for(job, brief)
    return BRIEF_NOTE.format(n=len(brief), path=keep_text(job, f"brief-{worker}", brief))


def forget_texts(job: str) -> int:
    """Remove what was kept for a job once it is told (its brief, a long request, each answer's record and texts): how
    many files went."""
    gone = 0
    folder = job_text(job, "x").parent
    for path in [*folder.glob(f"{job}-*"), *folder.glob(f".{job}-*")]:  # (and a temp file a crash left)
        try:
            path.unlink()
            gone += 1
        except OSError:
            pass
    return gone


def pictures_note(pictures: str) -> str:
    """A steer's or an answer's word on what makes pictures and videos now (brain/queen.py pictures_now), after their own
    words and apart from them: it replaces that part of the job's brief. "" when there is none to give."""
    return (f"\n\nPictures and videos, as their Settings stand now (this replaces what your brief says about them):\n"
            f"{pictures}") if pictures else ""


EXACT_NOTE = ("[The whole text is {n:,} characters, more than one request to a Worker holds. Read this file first "
              "and work from it, it is the exact text; what follows is only its beginning:\n{path}\n]\n\n")
# (a message of the conversation is what was said, never the work to do: its file is named, not put before the request)
MESSAGE_NOTE = ("[This one message is {n:,} characters, more than this brief holds. Its exact text is in this file, for "
                "when what it says matters; what follows is only its beginning:\n{path}\n]\n\n")


def exact(text: str, limit: int, job: str, part: str, max_bytes: int = 0, note: str = EXACT_NOTE) -> str:
    """A job's words as one request to xPerfect carries them: whole when they fit its limit (always, but for a very
    long dictation with a very long conversation); else saved whole in this job's own file and referred to by its full
    path, with as much of the beginning as fits. Never cut without saying where the rest is (a Worker's goal was
    cut at 4,000 characters, and their words after that never reached it). max_bytes: a limit in UTF-8 bytes as well
    (a coordinator's turn: TURN_BYTES). note: the line that names the file ({n} characters, {path}), as its reader
    should take it (EXACT_NOTE: the work itself; MESSAGE_NOTE: one message of a conversation)."""
    if len(text) <= limit and (not max_bytes or len(text.encode("utf-8")) <= max_bytes):
        return text
    path = keep_text(job, part, text)
    note = note.format(n=len(text), path=path)
    head = text[:max(0, limit - len(note) - 1)]
    if max_bytes:  # (whole characters only: a cut inside one is dropped)
        head = head.encode("utf-8")[:max(0, max_bytes - len(note.encode("utf-8")) - 1)].decode("utf-8", "ignore")
    return note + head


def turn_message(worker: str, brief: str, job: str) -> str:
    """A job's coordinator turn, as its admission and a completed one after a restart both send it (the same body for
    the same key): its goal runs on its Worker already, and its brief, within TURN_BYTES (exact)."""
    return exact(f"Goal {GOAL} of this job already runs on Worker {worker}, which has full use of this Mac; its brief "
                 "is below. Do not redo it yourself.\n\n" + brief, MESSAGE_LIMIT, job, "turn", max_bytes=TURN_BYTES)


_kept_private: set[Path] = set()  # (folders made owner-only by this process already)


def _owner_only(path: Path, files: tuple[str, ...] = (), tree: bool = False) -> None:
    """Owner-only (as core.state.private): this folder 0700 and the named files in it 0600; with tree,
    every folder and file under it too. A symbolic link is never followed or changed, and nothing else is touched (an
    xPerfect state's programs keep their own modes: the folder alone closes them to anyone else)."""
    import stat as st

    def close(target: Path, mode: int) -> None:
        try:
            if st.S_ISLNK(os.lstat(target).st_mode):
                return
            os.chmod(target, mode, **({"follow_symlinks": False} if os.chmod in os.supports_follow_symlinks else {}))
        except OSError:
            pass
    if path in _kept_private or not path.is_dir() or path.is_symlink():
        return
    _kept_private.add(path)
    close(path, 0o700)
    for name in files:
        close(path / name, 0o600)
    if tree:
        for folder, dirs, names in os.walk(path, followlinks=False):
            for name in dirs:
                close(Path(folder) / name, 0o700)
            for name in names:
                close(Path(folder) / name, 0o600)


def _private_states(state: Path) -> None:
    """Their Workers' records and xPerfect's secrets stay their: this xPerfect's state, and the Codex home the Workers on
    this Mac use (its sessions are their conversations)."""
    _owner_only(state, files=("secrets.json", "unlock-password", "config.json"))
    from core.paths import data
    codex = data("brain/codex-home-local")
    _owner_only(codex, files=("config.toml",))
    _owner_only(codex / "sessions", tree=True)


def _refusal(response: httpx.Response) -> dict | None:
    """xPerfect's typed "no room now" (HTTP 503, code host_capacity), every fact it gives: {"class", "dimension",
    "shortage", "available", "required", "retry_after"} (seconds, from Retry-After), else None."""
    if response.status_code != 503:
        return None
    try:
        detail = response.json().get("detail") or {}
    except ValueError:
        detail = {}
    if not isinstance(detail, dict) or detail.get("code") != "host_capacity":
        return {"class": "host", "retry_after": 2.0} if "host_capacity" in response.text else None
    try:
        wait = float(response.headers.get("Retry-After") or detail.get("retryAfter") or 2)
    except ValueError:
        wait = 2.0
    return {"class": str(detail.get("capacityClass") or "host"), "dimension": str(detail.get("dimension") or ""),
            "shortage": detail.get("shortage") or {}, "available": detail.get("available") or {},
            "required": detail.get("required") or {}, "retry_after": max(0.5, wait)}


def _facts(run: dict) -> dict:
    """The same facts for a run xPerfect holds to wait for room (its run record)."""
    def parsed(key: str) -> dict:
        try:
            value = json.loads(run.get(key) or "{}")
        except (TypeError, ValueError):
            value = {}
        return value if isinstance(value, dict) else {}
    return {"class": run.get("capacity_class") or run.get("failure_class") or "", "dimension": "",
            "shortage": parsed("capacity_shortage_json"), "available": parsed("capacity_available_json"),
            "required": parsed("capacity_required_json"), "retry_after": 0.0}


ROOM_WHY = {"family_lane": "every Worker place here is in use", "mutation_scope": "another project is running on this "
            "computer, and projects here run one at a time", "account": "this account's runs are all in use",
            "provider_account_busy": "this account's runs are all in use",
            "tenant": "every run allowed here is in use", "resource_pressure": "this Mac is short of memory or disk",
            "host_capacity": "this Mac is busy", "host_worker_busy": "this Worker is busy"}  # by xPerfect's class


def reason(facts: dict) -> str:
    """Why there is no room, in plain words, from xPerfect's own facts: "this Mac is low on disk: 3.1 GB free, xPerfect
    needs 4.0 GB" (its resource guard), "every Worker place here is in use", "another project is running"."""
    kind, gb = facts.get("class", ""), lambda b: f"{int(b) / 1024 ** 3:.1f} GB"
    short, have, need = facts.get("shortage") or {}, facts.get("available") or {}, facts.get("required") or {}
    for key, what in (("diskBytes", "disk"), ("memoryBytes", "memory")):
        if short.get(key):
            free, wanted = have.get(key), need.get(key)
            return f"this Mac is low on {what}: " + (f"{gb(free)} free, xPerfect needs {gb(wanted)}" if free is not None
                                                     and wanted is not None else f"{gb(short[key])} short")
    for key, what in (("childProcesses", "programs running"), ("threads", "threads")):
        if short.get(key):
            return f"this Mac has too many {what} for xPerfect to start another"
    return ROOM_WHY.get(kind, f"no room ({kind or 'busy'})")


def _refuse_live_for_tests(api: str, state: Path) -> None:
    """Workers of a test (any process with its own state folder: a test, a probe, an eval, the bench) are made only on
    an xPerfect of its own, never on their live one (its ports, or the live state folders vx sets up). Their live Light is
    named, never inferred from folders: VX_RUNTIME=live, which vx exports to the processes it starts for their live
    Light; tests, probes, benches and clones never carry it. (Combined with core.state.live_reason where it is
    there.) Checked before anything else is done."""
    if os.environ.get("VX_RUNTIME") == "live":
        return  # (their live Light)
    where = urlsplit(api)
    if (where.hostname in ("127.0.0.1", "localhost", "::1") and where.port in LIVE_APIS) \
            or (state.name in LIVE_STATES and state.parent.name == "brain"):
        raise RuntimeError(f"a test's Workers never run on the live xPerfect ({api}); give it its own (tools/bench)")


def slots(local: bool = False) -> int:
    """Use the same mission limit as the Worker program."""
    default = 1 if local or os.environ.get("WORKERS") == "local" else 3
    try:
        return max(1, int(_config(local)["env"].get("WPR_HOST_MISSION_SLOTS_PER_CLI", default)))
    except (OSError, ValueError, KeyError):
        return default


def _pending(turn: dict) -> bool:  # not answered yet: queued, running, blocked for a retry, or held for room
    if turn.get("blocker") in ROUTE_DOWN:  # its route is down: its Workers' own results stand, no waiting on it
        return False
    if turn.get("blocker") == "cancelled":  # stopped: over, even with the retry time xPerfect leaves on a turn it had
        return False  # put back for room (it never starts one again; its Worker's finished answer was never told)
    return not turn.get("response_json") and (not turn.get("blocker") or bool(turn.get("retry_after_at"))
                                              or (turn.get("blocker") in ROOM and not turn.get("request_id")))


def reports(local: bool = False) -> bool:
    """Whether a place's coordinator is woken to report its Workers' results (it is not on the local model)."""
    try:
        return bool(json.loads(_config(local)["env"].get("GLASSHIVE_COORDINATOR_CONFIG_JSON", "{}")).get("wake_on_results", True))
    except (OSError, ValueError, KeyError):
        return True


def recovery_every(local: bool = False) -> float:
    """How often a place's xPerfect runs its own recovery (its scheduler's cycle: an interrupted dispatch or action is
    completed there, and the goal then shows a Worker, a run or a blocker). Its default 5 s unless the place sets it."""
    try:
        return min(3600.0, max(1.0, float(_config(local)["env"].get("GLASSHIVE_SCHEDULER_INTERVAL_S", 5))))
    except (OSError, ValueError, KeyError, TypeError):
        return 5.0


def _never_ran(goal: dict) -> bool:
    """A goal stopped before any Worker had it: cancelled, no Worker, no run. It is over, and has no result."""
    return goal.get("state") == "cancelled" and not goal.get("worker_id") and not goal.get("run_id")


def recorded_only(goal: dict) -> bool:
    """A goal xPerfect holds as recorded and not given to a Worker: its state "accepted", no Worker, no run. In
    xPerfect's own words an accepted goal is not a running job: nothing works on it until a dispatch gives it a run."""
    return goal.get("state") == "accepted" and not goal.get("worker_id") and not goal.get("run_id")


def kept_for_room(goal: dict) -> bool:
    """A goal whose dispatch xPerfect refused for room (a ROOM class), with no run yet: not refused for good. xPerfect
    keeps it and gives it its run by itself at one of its next looks (its recover_dispatches), so its job waits. (A job
    refused so for a moment was told as failed; its Worker did the work seconds later, and nobody was told.)"""
    return goal.get("state") == "blocked" and not goal.get("run_id") and goal.get("blocker") in ROOM


def over(goal: dict) -> bool:
    """Whether nothing of a goal runs any more or will by itself."""
    return goal.get("state") in DONE and not kept_for_room(goal)


def _reported(turns: list[dict], *, answered: bool = True, of: set[str] | None = None) -> set[str] | None:
    """The runs named in answered results turns, or in all results turns when checking for a pending review. of: only
    those of these goals (a notice can name other jobs too). None when one of those notices cannot be read."""
    runs: set[str] = set()
    for turn in turns:
        if turn.get("origin") != "worker_results" or (answered and not turn.get("response_json")):
            continue
        try:
            runs |= {str(item["run_id"]) for item in json.loads(turn.get("message") or "")["items"]
                     if of is None or item.get("goal_id") is None or item["goal_id"] in of}
        except (ValueError, KeyError, TypeError):
            return None
    return runs


def unstarted(snap: dict, own: tuple[str, ...] = ()) -> list[dict]:
    """The goals of a job that its coordinator recorded and never gave to a Worker, once the job is otherwise over: the
    ones Light closes (XPerfect._close), so the job can end and nothing starts after it is told. (Without it, a second
    goal the coordinator records for the same request would hold a finished, reported job open.)
    Only in the plainest shape, and anything else holds the job as before:
    - every turn of the coordinator is answered or was stopped (one that failed, or waits for room, a limit or its
      route, may run again and dispatch what it recorded);
    - every other goal has a run of its own that has ended (none asking them something, blocked, held, waiting or
      still starting: Light's own goal with no run yet is one of these), but for one stopped before any Worker had it
      (closed a moment ago, when two were recorded);
    - the coordinator answered a results turn that names each of those runs (it may record a goal first and dispatch it
      when the results come), and each of those notices can be read.
    Never a goal Light made itself (own: the job; and any goal named as their answer to its Worker is, GOAL-key: one
    whose dispatch did not land is sent again by answer, never closed)."""
    turns, goals = snap.get("turns") or [], snap.get("goals") or []
    base = snap.get("own_goal") or GOAL  # (a job on her one coordinator: its own goal, brain/coordinator.py view)
    own = own or (base,)

    def stray(goal: dict) -> bool:
        name = str(goal.get("goal_id") or "")
        return recorded_only(goal) and name not in own and not name.startswith(base + "-")
    left = [g for g in goals if stray(g)]
    rest = [g for g in goals if not stray(g) and not _never_ran(g)]
    if not left or not rest or not turns:
        return []
    if not all(t.get("response_json") or t.get("blocker") == "cancelled" for t in turns):
        return []
    if not all(g.get("run_id") and g.get("state") in TERMINAL_RUN for g in rest):
        return []
    told = _reported(turns)
    if told is None or not {str(run) for g in rest for run in (g.get("run_id"), g.get("control_run_id")) if run} <= told:
        return []
    return left


def never_run(goals: list[dict], own: tuple[str, ...] = (GOAL,)) -> list[str]:
    """The goals of a job that were recorded and stopped before any Worker had them (by Light, _close; by the
    coordinator itself; by a stop of the whole job): named in the job's outcome, so its row in the log keeps them."""
    return [str(g.get("goal_id")) for g in goals if _never_ran(g) and g.get("goal_id") not in own]


def result_source(goal: dict) -> dict:
    """The goal and run that supplied a result, including a new attempt on the same run."""
    return {key: goal.get(key) for key in ("goal_id", "worker_id", "run_id", "active_attempt_id", "control_run_id")}


def result_version(snap: dict) -> dict:
    """The job's goals and last turn while its results are read. A follow-up can add a goal or replace a run."""
    last = (snap.get("turns") or [{}])[-1]
    return {"goals": {g["goal_id"]: [g.get(k) or "" for k in (
                "worker_id", "run_id", "active_attempt_id", "control_run_id", "state")] for g in snap.get("goals") or []},
            "last": [last.get("turn_id"), last.get("request_id"), bool(last.get("response_json"))]}


def current_result(source: dict, goals: list[dict]) -> bool:
    # Older pending lookups kept only the Worker, run and attempt.
    return any(g.get("state") == "completed" and (not source.get("goal_id") or source["goal_id"] == g.get("goal_id"))
               and g.get("worker_id") == source["worker_id"] and g.get("run_id") == source["run_id"]
               and (g.get("active_attempt_id") or "") == (source.get("active_attempt_id") or "")
               and (g.get("control_run_id") or g.get("run_id")) == (source.get("control_run_id") or source["run_id"])
               for g in goals)


# What xPerfect's masks leave where they hide a place on this Mac.
HIDDEN_PLACE = re.compile(r"(`?)(?:file://)?\[(?:REDACTED_(?:LOCAL_)?PATH|local path)\]\1")
# Where her coordinator's answer names a Worker's report instead of telling it over again (brain/manager.md). It copied most
# reports nearly word for word, and the person waited while it wrote: 1 to 5 s of each job. The Worker's own words
# stand there now (XPerfect._placed): one text, as before. Only an element that names a goal is one: every xPerfect tool
# calls it goal_id, so that is read too, and any quotes. Words it put inside the element are its own (inner).
_QUOTE = "[\"'\u201c\u201d\u2018\u2019]?"
NAMED = re.compile(rf"(?P<code>`?)<report\s+goal(?:_id)?\s*=\s*{_QUOTE}\s*(?P<name>[^\"'\u201c\u201d\u2018\u2019\s<>]+?)\s*{_QUOTE}"
                   r"(?:\s[^<>]*?)?\s*(?:/>|>(?:(?P<inner>(?:(?!<report\s).)*?)</report\s*>)?)(?P=code)", re.I | re.S)
# (a name her coordinator has no goal of: never another report in its place, which it may have held back)
UNPLACED = "(One report of this work was named wrongly, so it is not given here.)"
NO_REASON = "(One part of this work failed and gave no reason.)"
NO_WORDS = "(One part of this work ended without a report.)"
READ_WAIT = 60.0  # seconds a named report is asked for again while xPerfect does not give it, before a plain line stands


def _only_names(text: str) -> bool:
    """An answer that is nothing but named reports: no word of its own beside or inside one."""
    return bool(NAMED.search(text)) and not NAMED.sub(lambda found: found["inner"] or "", text).strip()


def _passing(error: BaseException) -> bool:
    """An error a wait may end: xPerfect not reached, its own 5xx, or 429. Any other answer of its is a refusal."""
    return isinstance(error, (httpx.TransportError, Unreachable)) or status_of(error) >= 500 or status_of(error) == 429


def settled(snap: dict, quiet_since: float | None = None, now: float | None = None, wait: float | None = None) -> dict | None:
    """A job's outcome once its background Queen has answered every turn and none of its Workers is still
    working, else None. A Worker's result wakes the coordinator to report it (a "worker_results" turn);
    if no report comes within REPORT_WAIT of the Workers finishing, or the report itself fails, the Workers'
    own results stand.
    A goal the coordinator did in its own turn needs no such report: that turn's answer is it, and is told at once.
    A Worker that needs the user's input is told at once (that never wakes the coordinator)."""
    turns, goals = snap.get("turns") or [], snap.get("goals") or []
    if not turns:
        return None
    asking = [g for g in goals if g.get("state") == "needs_input"]
    if asking:
        return {"state": "needs_input", "goals": asking}
    if any(_pending(t) for t in turns) or not all(over(g) for g in goals):
        return None
    last = turns[-1]
    # (with no report of the coordinator's, the Workers' own results stand: a job none of whose goals completed, one of
    # them failed, ended failed, never "completed" with no result)
    failed = [g for g in goals if g.get("state") in ("failed", "blocked")]
    ended = failed[-1].get("failure_class") if failed else ""
    declined = {"failure_class": DECLINED} if ended == DECLINED else {}
    # (its program ended from outside: known by its class and its run, so the job can go on once, Workers._follow_loop.
    # Never where the coordinator sent it on already: two runs of it reported, the second one was its own)
    outside = {}
    if ended == ENDED_OUTSIDE:
        ran = _reported(turns, of={g["goal_id"] for g in goals if g.get("goal_id")})
        if ran is not None and len(ran) < 2:
            outside = {"failure_class": ENDED_OUTSIDE, "run_id": failed[-1].get("control_run_id") or failed[-1].get("run_id") or ""}
    if goals and failed and not any(g.get("state") == "completed" for g in goals):
        # (its reason in a person's words when its Worker's run gave one, xPerfect's failure_user_message; else its class)
        why = failed[-1].get("failure_user_message") or (ended != ENDED_OUTSIDE and ended) or "failed"
        stands = {"state": "failed", "error_text": f"its background work ended: {why}", **declined, **outside}
    else:
        stands = {"state": "completed", "goals": goals, "output_text": ""}
    # (a goal the coordinator did in its own turn, coordinator_handle, carries that turn's run: the turn's answer is its
    # report, and xPerfect makes no results turn for it, so none is waited for; patch 0059 serves each turn's run)
    own = {t["run_id"] for t in turns if t.get("run_id") and t.get("response_json")}
    reported = last.get("origin") == "worker_results" or all(g.get("run_id") in own for g in goals)
    if last.get("origin") == "worker_results" and last.get("response_json"):
        # A direct conversation can retain the answer that sent an earlier run back.
        runs = {g["run_id"] for g in goals if g.get("run_id")}
        if runs:
            latest = (_reported([last]) or set()) | {last.get("run_id")}
            read = {run for turn in turns for run in (_reported([turn]) or ())}
            reported = bool(runs & latest) and runs <= own | read
    if goals and not reported:
        if quiet_since is None or (now or time.time()) - quiet_since < (REPORT_WAIT if wait is None else wait):
            return None  # the coordinator has not reported its Workers' results yet
        # (its report is still out: it can wake later and send the work on itself, so nothing goes on beside it)
        return stands if wait == 0 else {key: value for key, value in stands.items() if key not in outside}
    if goals and not last.get("response_json"):
        # Its Workers finished, and the coordinator's report of them failed (its own route down: a file
        # made on the backup was told as "failed"): the Workers' own results stand.
        return stands
    if last.get("response_json"):
        reply = json.loads(last["response_json"])["choices"][0]["message"].get("content") or ""
        reply = reply.replace("<nobody/>", "")  # (its own mark, nobody_left: never a word of the answer)
        if snap.get("shared_report") and last.get("origin") == "worker_results" and stands["state"] == "failed":
            # The shared reply also names other jobs. Keep only this job's failure and check its run before telling.
            return {**stands, "result_version": result_version(snap)}
        # (its report of Workers none of which completed and one failed: completed, its report its words, and marked,
        # so her telling may give that it failed: told_what. Ended from outside, it can still go on once by itself)
        return {"state": "completed", "output_text": reply,
                **({"workers_failed": True, **declined, **outside} if stands["state"] == "failed" else {})}
    # (a turn that ended failed: its reason in a person's words when its run gave one, xPerfect's failure_user_message
    # beside its blocker, else the blocker; the class is the blocker's alone, never read from those words)
    stopped = last.get("blocker") == "cancelled"
    why = (not stopped and last.get("failure_user_message")) or last.get("blocker")
    return {"state": "cancelled" if stopped else "failed", "error_text": f"its background work ended: {why}",
            **({"failure_class": last["blocker"]} if last.get("blocker") in ROUTE_DOWN else {})}


def nobody_left(snap: dict, run_id: str) -> str:
    """What her coordinator said to the notice of this refused run when none of the other Workers can do the work (its
    own mark, <nobody/>, brain/manager.md). "" when it said anything else, has not answered it, or answered other jobs too."""
    for turn in snap.get("turns") or []:
        if _reported([turn]) == {run_id}:
            said = json.loads(turn["response_json"])["choices"][0]["message"].get("content") or ""
            return said.partition("<nobody/>")[2].strip()
    return ""


def checked_now(snap: dict) -> frozenset:
    """The runs of a job whose coordinator is checking them now: every Worker of it completed, each run's report in a
    notice it was given, the last one not answered yet. None of them where any of that is not so."""
    goals, turns = snap.get("goals") or [], snap.get("turns") or []
    if not goals or snap.get("shared_report") or not turns or turns[-1].get("origin") != "worker_results" or not _pending(turns[-1]) \
            or any(goal.get("state") != "completed" or not goal.get("run_id") for goal in goals):
        return frozenset()
    runs = frozenset(goal["run_id"] for goal in goals)
    return runs if runs == {run for turn in turns for run in (_reported([turn], answered=False) or ()) if run in runs} else frozenset()


async def found_verified(found, account_id: str, at) -> None:
    """core/accounts verified: remembered at once (her routes no longer rest it on an older "sign in" mark), its file
    written within a question's own short time; when that time passes, the next look writes it."""
    found.verified(account_id, at, write=False)
    await found.during_question_async(found.verified, account_id, at)


class XPerfect:
    def __init__(self, local: bool = False, title: str = PROJECT_TITLE) -> None:
        """local: the xPerfect of the Workers on this Mac, when they run beside online ones (see LOCAL). title: the
        project its Workers go in (THINKING_TITLE for the Subconscious' cortices)."""
        state = Path(os.environ["XPERFECT_LOCAL_STATE" if local else "XPERFECT_STATE"])
        api = os.environ["XPERFECT_LOCAL_API" if local else "XPERFECT_API"]
        _refuse_live_for_tests(api, state)  # (before any permission change, secret read or request)
        _private_states(state)
        token = json.loads((state / "secrets.json").read_text())["api_token"]
        self.http = MaintenanceClient(base_url=api, timeout=30, headers={"Authorization": f"Bearer {token}"})
        self.owner = ""
        self.project = ""
        self._accounts: tuple[float, list[dict] | None] | None = None
        self.local = local
        self.title = title
        self.state = state
        # The harness a Worker runs on here when none is named: this place's own (WORKERS_LOCAL_PROFILE: the one
        # brain/state-local is set up for), or the one you prefer.
        self.profile = os.environ.get("WORKERS_LOCAL_PROFILE", "claude-code") if local else os.environ.get("WORKER_PROFILE", "codex-cli")
        self.reporting = reports(local)
        self.recovery_every = recovery_every(local)  # (a goal only recorded is closed after CLOSE_CYCLES of these)

    def gone(self) -> bool:
        """Nothing runs here: this place's own port on this Mac refuses at once. A place that is slow, busy or answers with
        an error is there."""
        with socket.socket() as asked:
            asked.settimeout(0.5)
            return asked.connect_ex((self.http.base_url.host, self.http.base_url.port or 80)) == errno.ECONNREFUSED

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        real = _HANDLE.sub(r"\1", path)  # (a job's handle on her one coordinator: its conversation's own address)
        if real != path and re.fullmatch(r"/v1/coordinator/conversations/[^/?]+/stop", real):
            raise RuntimeError("A job on her one coordinator is stopped by its own goals, never the conversation (its "
                               "stop would cancel every later turn): XPerfect.stop")
        path = real
        response = await self.http.request(method, path, json=body)
        if response.is_error:
            raise refusal(response.status_code, response.text)
        return response.json()

    async def _project(self) -> str:
        """This place's one project for these Workers, by its title: the same for every caller, so every Worker
        prepared for her coordinator is in the project its conversation names (a Worker in another is outside its
        scope). Looked up one at a time in this process (Workers prepared at one
        moment on a fresh xPerfect made one project each); where several carry the title (two processes at one moment,
        or such a moment before), the oldest, every time."""
        if self.project:
            return self.project
        lock = _PROJECT_LOCKS.setdefault(asyncio.get_running_loop(), {}).setdefault(
            (str(self.http.base_url), self.title), asyncio.Lock())
        async with lock:
            if not self.project:
                self.owner = (await self._call("GET", "/v1/me"))["user_id"]
                found = await self._oldest()
                if found is None:
                    made = await self._call("POST", "/v1/projects", {
                        "owner_id": self.owner, "title": self.title,
                        "goal": "Work the Conscious Mind hands off during voice calls" if self.title == PROJECT_TITLE
                        else "Viventium's background cortices: each run thinks about one turn and changes nothing"})
                    found = await self._oldest() or made  # (one made elsewhere at the same moment: the older, for both)
                self.project = found["project_id"]
        return self.project

    async def _oldest(self) -> dict | None:
        items = [p for p in (await self._call("GET", "/v1/projects"))["items"] if p.get("title") == self.title]
        return min(items, key=lambda p: (str(p.get("created_at") or ""), str(p.get("project_id") or "")), default=None)

    slots = staticmethod(slots)  # (of the main place, or with True the mix's place on this Mac)

    async def accounts(self, *, require_known: bool = False) -> list[dict]:
        """The accounts connected in this xPerfect that are ready (Connections), oldest first; remembered 30 s. One a
        run marked to sign in again is asked its own status check (xPerfect's, as after a sign-in) at most every
        core/accounts RECHECK, one clock with the settings page: still signed in, it is ready again by itself, its own
        "sign in again" cleared (recorded: an added Claude account answered and was marked minutes later by a Worker
        that could not reach its sign-in)."""
        now = time.monotonic()
        if self._accounts is None or now - self._accounts[0] > 30:
            try:
                items = (await self._call("GET", "/v1/provider-accounts")).get("items") or []
                from core import accounts as found
                for item in items:
                    account_id = str(item.get("account_id") or "")
                    if str(item.get("status") or "").lower() == "ready":
                        await found_verified(found, account_id, item.get("last_verified_at"))
                    if (str(item.get("status") or "").lower() != "action_required"
                            or str(item.get("auth_method") or "subscription") != "subscription"
                            or not await found.during_question_async(found.recheck_due, account_id, default=False)):
                        continue
                    with contextlib.suppress(httpx.HTTPError, RuntimeError, TimeoutError, OSError):
                        began = time.time()
                        checked = await self._call("GET", f"/v1/provider-accounts/{account_id}/setup")
                        item["status"] = str(checked.get("status") or item["status"])
                        if item["status"].lower() == "ready":  # (its own check, begun then, found it signed in)
                            await found_verified(found, account_id, began)
            except (httpx.HTTPError, RuntimeError) as e:
                # A read that failed or ran out of time says nothing about the accounts: the ones last read keep their
                # place in the user's order (never a job moved off them for it), and the next call asks again. With none
                # read yet, only a read that costs time rests: a closed door answers at once, and may open at any moment
                # (rested too, an added account would count as not there for 30 s after her Workers come back).
                known = self._accounts[1] if self._accounts else None
                self._accounts = (now if known is None and not isinstance(e, httpx.ConnectError) else now - 31, known)
            else:
                ready = [a for a in items if str(a.get("status") or "").lower() == "ready"]
                self._accounts = (now, sorted(ready, key=lambda a: str(a.get("created_at") or "")))
        if require_known and self._accounts[1] is None:
            raise Unreachable("could not check connected Worker accounts")
        return self._accounts[1] or []

    async def routes(self, order: list[str]) -> list[str]:
        """Every way a job can run, in order: for each harness, its sign-ins in their order on the Accounts page
        (core/accounts.ordered: this Mac's own, then each account you connected, until they move one); none you turned off. LOCAL (the Worker on this Mac) stays as it is. A route Light
        last found needing a log-in or at its limit, and still resting (core/accounts.resting), or whose program could not
        be used (core/accounts.program_out), goes after all the others, in the same order: tried only when they are not
        there or fail."""
        from core import accounts as found
        off, accounts, out = turned_off(), await self.accounts(), []
        for harness in order:
            if not harness or (harness == "grok-build" and os.environ.get("WORKER_GROK_SIGN_IN") == "0"):
                continue
            if harness == LOCAL or harness not in PROVIDER:
                out.append(harness)
                continue
            mine = [route(harness, str(a["account_id"])) for a in accounts if a.get("provider") == PROVIDER[harness]]
            out += [t for t in found.ordered([harness, *mine]) if not account_off(t, off)]
        later = {t for t in out if t != LOCAL and (resting(t) or _chats_out(t) or found.program_out(t))}
        return [t for t in out if t not in later] + [t for t in out if t in later]

    async def submit(self, job: str, request: str, brief: str, profile: str = "", again: bool = False,
                     account: str = "", created=None) -> tuple[str, str]:
        """Admit a hand-off: a Worker with full use of this Mac, then a coordinator conversation whose first
        turn holds the job as its goal (saved before any model runs), and that goal dispatched to the Worker.
        The coordinator's own session only reaches its workspace (xPerfect's design) and, on the local model,
        did the work there instead of dispatching it: so the work always starts on the Worker, and the
        coordinator manages it. Its runs lift xPerfect's one-at-a-time fence: jobs run at the same time.
        The Worker is prepared, not started (xPerfect accepts it whatever runs now), and its run waits in xPerfect's
        own queue for a free slot when there is none. The goal, the brief and the turn carry the whole request
        and conversation (or an exact reference to the whole text: exact).
        With profile, the Worker runs on that harness (the one she picked for this job, or a backup). again: a
        backup run of the same job, after its route was down: the coordinator, whose own route is the one that
        is down, sits out as it does on the local model, and the Worker's own words are told.
        created(conversation id, Worker id): told as soon as the job's conversation exists, before its turn is
        admitted, so the caller keeps its routing even if this process ends in between (as think's started).
        Returns (conversation id, Worker id)."""
        project = await self._project()
        worker = await self._worker(f"Job {job}", profile, account, prepare=True, access=True, attended=True)
        turn = f"{job}-{route(profile, account)}" if again else job  # (a second admission of the same job needs its own key)
        brief = help_skill.brief_for(job, brief.replace("{worker}", worker))
        keep_text(job, "brief", brief)  # (a follow-up run reads it: answer)
        # (a backup's conversation is on the backup's own AI and account, named (patch 0030): its coordinator sits out,
        # and the configured one, whose account may be the refused one, never holds it back. Grok is named only when
        # the configured one is switched off)
        from brain import coordinator
        manager = os.environ.get("MANAGER_PROFILE") or os.environ.get("WORKER_PROFILE", "")
        off = not coordinator.enabled(manager) and manager not in coordinator.signed_out.get()
        named = profile in COORDINATING or profile in PROVIDER and off
        on = {**({"account_id": account} if account else {}), **({"profile": profile} if named else {})}
        conversation = (await self._call("POST", "/v1/coordinator/conversations",
                                         {"scope": {"project_id": project}, "owned_worker_ids": [worker],
                                          **(on if again else {})}))["conversation_id"]
        if created is not None:
            created(conversation, worker)
        admitted = await self._call("POST", f"/v1/coordinator/conversations/{conversation}/turns", {
            "idempotency_key": turn, "goals": [{"id": GOAL, "text": exact(request, GOAL_LIMIT, job, "request")}],
            "message": turn_message(worker, brief, job)})
        if (admitted.get("state") == "blocked" and not (again and sits_out(profile, admitted.get("blocker")))
                and not await self.held(conversation, turn, admitted.get("blocker"))):
            refused = RuntimeError(f"xPerfect did not accept it ({admitted.get('blocker')})")  # (its typed class with
            refused.failure_class = str(admitted.get("blocker") or "")  # it: a refused account moves on)
            raise refused
        try:
            await self._call("POST", f"/v1/coordinator/conversations/{conversation}/dispatch",
                             {"goal_id": GOAL, "worker_id": worker, "instruction": exact(brief, MESSAGE_LIMIT, job, "brief")})
        except RuntimeError as e:  # (the coordinator dispatched it first: the work runs either way)
            if "already" not in str(e).lower() and "409" not in str(e):
                raise
            await self._refused(conversation, str(e))
        if not self.reporting or again:  # local: one GPU; the coordinator's runtime owns the job, its model sits out
            # (it redid the work in its sandbox, held the one session slot, and its results came after the
            # call)
            await stop_turn_of(self, conversation, turn)
        return conversation, worker

    async def _refused(self, conversation: str, refusal: str) -> None:
        """xPerfect refused the job's own dispatch (a 409). When its coordinator dispatched the goal first, the goal has
        a Worker or a run and the work runs either way: nothing to do. When it has neither (the refusal came before
        anything of the hand-over was saved: a Worker closed or held back, say), nobody will ever start it, and before
        every such refusal was taken for the first case: the job's own goal stayed only recorded and its job open for
        good. Read a few times first (a hand-over of its coordinator's to a new Worker is saved before its Worker is
        attached); still only recorded, what was made for the job is stopped (best effort: nothing of it runs later) and
        the start fails with xPerfect's own reason, as Workers._complete says it for an admission taken up again.
        A read xPerfect answers with an error decides nothing: the dispatch counts as before (the work may well run:
        never "could not start" on a guess). xPerfect away (Unreachable, a connection that fails) is raised as it is:
        Workers._admit takes the same admission up again on this conversation, and _complete reads the goal itself."""
        for attempt in range(START_READS):
            if attempt:
                await asyncio.sleep(START_READ_EVERY)
            try:
                snap = await self.job(conversation)
            except Unreachable:
                raise
            except RuntimeError as e:
                log.warning("job conversation %s: its dispatch was refused and its goal could not be read (%s): taken as "
                            "dispatched, as before", conversation, str(e)[:120])
                return
            goal = next((g for g in snap.get("goals") or [] if g.get("goal_id") == GOAL), None)
            if goal is None or not recorded_only(goal):  # (it has a Worker or a run, it ended, or it is not shown: as before)
                return
        try:
            await self.stop(conversation)
        except Exception as e:  # noqa: BLE001 (the start fails either way; what could not be stopped is said in the log)
            log.warning("job conversation %s: its start was refused and it could not be stopped (%s)", conversation, str(e)[:120])
        raise RuntimeError(f"xPerfect did not start it ({refusal[:160]})")

    class WorkEnded(RuntimeError):
        """There was no longer a run to steer."""

    async def steer_goal(self, conversation: str, key: str, message: str, job: str = "") -> None:
        """A change for a job's running work: steered on its Worker itself (a native run steer), the job
        and its Worker unchanged. Its latest goal still at work is the one steered (a goal answered later, answer,
        is its own), never one its coordinator only recorded, which has no Worker and no run (recorded_only: before,
        the change was refused that way). xPerfect's 409 (its run moved on: a steer replaces the run) is read again and
        tried once more. Any other error status to the steer itself is xPerfect refusing the change (a 500, for
        one, for a brief too large to steer): a 5xx is tried again after a pause (STEER_PAUSES; the same key, so never taken
        twice), and a change still refused is read once more: SteerRefused only when the goal it was for was running
        as the refused steer was sent and still is (STEERED: a run xPerfect steers, so it refused this change itself);
        its work ended in between is said as that, and a goal in any other state then or now (paused, held, not
        started yet, just started) raises xPerfect's own answer as it was.
        A change longer than one steer holds (STEER_BYTES) is never a refusal: it is kept whole in the job's own file
        and named by its path, with its beginning (exact; `job`: whose file)."""
        message = exact(message, len(message), job or conversation, f"change-{key}", max_bytes=STEER_BYTES)
        refused, conflicts, pauses, goal = None, 0, list(STEER_PAUSES), {}
        while True:
            goals = [g for g in (await self.job(conversation)).get("goals") or []
                     if not over(g) and not recorded_only(g)]
            if not goals:
                raise self.WorkEnded("its work is not running any more")
            if refused is not None:  # (read again: was the goal the change was for a run xPerfect steers, and is it still?)
                same = next((g for g in goals if g.get("goal_id") == goal.get("goal_id")), {})
                raise SteerRefused(str(refused)) if {goal.get("state"), same.get("state")} <= set(STEERED) else refused
            goal = goals[-1]
            try:  # (a goal with no run yet names none, "": xPerfect answers that with its 409, never a missing field)
                await self._call("POST", f"/v1/coordinator/conversations/{conversation}/goals/{goal['goal_id']}/control",
                                 {"action": "steer", "run_id": goal.get("control_run_id") or goal.get("run_id") or "",
                                  "idempotency_key": key, "message": message})
                return
            except RuntimeError as e:
                status = status_of(e)
                if status == 409:  # (its run moved on: read again, once)
                    conflicts += 1
                    if conflicts == 2:
                        raise
                elif status >= 500 and pauses:  # (it may be passing: once more after a pause, with the same key)
                    await asyncio.sleep(pauses.pop(0))
                elif status:
                    refused = e
                else:
                    raise

    async def answer(self, conversation: str, key: str, words: str, question: str = "", job: str = "",
                     request: str = "", pictures: str = "", approval: dict | None = None, *, review: bool = False,
                     changing: str = "") -> str:
        """Their answer to a job's Worker that asked them something: a follow-up goal of the same job, dispatched to the
        same Worker (its workspace, its sign-in, what it did so far), with their words exactly. Its run is the job's
        coordinator's like the first (it runs beside other work), and settle(goal_id=…) reads its outcome. A goal still
        at work takes the answer as a steer; one waiting (xPerfect's needs_input) is stopped first (one run at a time).
        Its instruction stands on its own (a harness may not keep its session across runs): the job's request, the path
        of its whole brief (kept at submit), the question and their answer. Sent again with the same key (and the same
        words), it is recovered by its exact goal id: a dispatch that never reached xPerfect is replayed, identical,
        to the original Worker. (xPerfect's goal control "message" is not offered for a goal dispatched to an existing
        Worker, as Light's are: it needs a delegation record.) pictures: what makes pictures and videos now, when the
        brief says otherwise (pictures_note), after their words either way. Returns the follow-up goal's id.
        A native approval is answered on its existing run and returns the current goal's id.
        An edit (changing) returns an empty id if the Worker has just asked a question. Keep it for after their answer."""
        if approval is not None:
            choice = {"Allow once": "allow_once", "Deny": "reject_once"}.get(words)
            if approval["conversation"] != conversation or choice not in approval["choices"]:
                raise RuntimeError("That answer does not belong to this request.")
            fingerprint = approval.get("request_hash")
            if choice == "allow_once" and (approval.get("preview_complete") is not True
                                           or approval.get("preview_version") != APPROVAL_PREVIEW_VERSION
                                           or not isinstance(fingerprint, str)
                                           or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)):
                raise RuntimeError("The effect can't be shown.")
            if approval["expires_at"] <= time.time():
                raise RuntimeError(GROK_APPROVAL_EXPIRED)
            body = {key: approval[key] for key in ("run_id", "attempt_id", "request_id")}
            if choice == "allow_once":
                body["request_fingerprint"] = fingerprint
            response = await self.http.post(f"/v1/workers/{approval['worker_id']}/native-control",
                                            json={**body, "action": "permission", "option_id": approval["choices"][choice]})
            if response.status_code in (404, 409):
                raise RuntimeError("That approval request is no longer open.")
            response.raise_for_status()
            if response.json().get("status") != "permission_submitted":
                raise RuntimeError("That approval request is no longer open.")
            return approval["goal_id"]
        snap = await self.job(conversation)
        goals, turns = snap.get("goals") or [], snap.get("turns") or []
        # A change is not an answer to a question they have not heard yet.
        if changing and any(g.get("goal_id") == changing and g.get("state") == "needs_input" for g in goals):
            return ""
        goal = f"{split(conversation)[1]}-{key}"[:160]
        mine = next((g for g in goals if g.get("goal_id") == goal), None)
        if mine and mine.get("run_id"):
            return goal  # (sent and dispatched already)
        record = job_text(job or goal, f"answer-{key}").with_suffix(".json")  # (this answer's exact binding, kept with the job)
        try:
            kept = json.loads(record.read_text())
        except (OSError, ValueError):
            kept = None
        if kept is None:
            bound = [g for g in goals if g.get("worker_id") and g.get("goal_id") != goal]
            if not bound or not turns:
                raise RuntimeError("this job has no Worker to answer")
            asked = help_skill.asked(job, bound, review) or bound[-1]
            said = words if review else f"Their answer, in their own words:\n\n{words}"
            if mine is None and asked.get("state") not in DONE:  # (still at work: the answer goes into it, nothing stopped)
                await self.steer_goal(conversation, key, said + pictures_note(pictures), job)
                return asked["goal_id"]
            if not review:
                help_skill.answered(job)
            brief = job_text(job, "brief") if job else None
            if job:
                from core import jobs
                saved = jobs.get(job)
                if saved.get("_forgotten"):
                    request, brief = saved.get("request") or jobs.UNNAMED, None
            instruction = ("This is one job of Viventium's background work, going on after its Worker asked them something."
                           + (f"\n\nThe job, as she put it: {request}" if request else "")
                           + (f"\nIts whole brief (the conversation and their own words) is in this file; read it first:\n{brief}"
                              if brief and brief.exists() else "")
                           + f"\n\nIts Worker asked them{': ' + question if question else ' something'}.\n\n{said}"
                           + pictures_note(pictures) + "\n\nGo on with the job: the workspace and what was done so far "
                           "are as they were left.")
            if review:
                instruction = words  # An independent check is never a reply or permission from the person.
            kept = {"worker_id": asked["worker_id"], "asked_goal": asked["goal_id"], "asked_state": asked.get("state"),
                    "asked_run": asked.get("control_run_id") or asked.get("run_id"), "question": question, "said": said,
                    "instruction": exact(instruction, MESSAGE_LIMIT, job or goal, f"answer-{key}-instruction"),
                    "turn": turns[0]["turn_id"]}
            keep_text(job or goal, f"answer-{key}", json.dumps(kept)).rename(record)
        if mine is None and kept.get("asked_state") == "needs_input":  # (waiting: stopped, the answer starts the next run)
            await self._call("POST", f"/v1/coordinator/conversations/{conversation}/goals/{kept['asked_goal']}/control",
                             {"action": "stop", "run_id": kept["asked_run"], "idempotency_key": f"stop-for-{key}"[:160]})
        if mine is None:
            await self._call("POST", f"/v1/coordinator/conversations/{conversation}/goals",
                             {"turn_id": kept["turn"], "goals": [{"id": goal, "text": exact(kept["said"], GOAL_LIMIT, job or goal,
                                                                                          f"answer-{key}-goal")}]})
        got = await self._call("POST", f"/v1/coordinator/conversations/{conversation}/dispatch",
                               {"goal_id": goal, "worker_id": kept["worker_id"], "instruction": kept["instruction"]})
        if not got.get("run_id") and not kept_for_room(got):  # (accepted but not started: not done; kept for room: it waits)
            raise RuntimeError(f"xPerfect did not start the answer ({got.get('blocker') or got.get('state') or 'no run'})")
        return goal

    async def think(self, name: str, instruction: str, profile: str, effort: str = "", account: str = "",
                    wait: float = 900.0, started=None, owned: bool = False, role: str = "", dispatched=None,
                    attended: bool = False) -> dict:
        """One short run of its own: a new Worker on this harness (and account) at this thinking effort, given one
        instruction, its answer read back, and the Worker closed again. For the Subconscious (brain/rounds.py): a
        cortex, or its coordinator; and the night routines (brain/night.py). {"state", "output_text",
        "failure_class", "error_text", "effort", "usage"}: the effort the run was accepted at and the tokens it used, as
        xPerfect reports them; "timeout" when it took longer than `wait` (it is stopped then). "unframed": the model's own
        markup found in its answer on this Mac (a sign its turn broke off; the answer is kept, its caller decides).
        started(worker id): told as soon as the Worker exists.
        attended: an explicit job check during setup, on this account's own tools. Never an owned run.
        It waits for room only within its own time (at most ROOM_WAIT, at xPerfect's pace), and never waits in line ahead
        of your work: PlaceBusy when there is still no room, or when xPerfect queues its run to wait (it is stopped then). Its route down (xPerfect holds the
        run behind that route's cooldown, typed): it ends at once with that class, so the caller can use the next.
        owned (a routine or parallel cortex): a goal of its own keeps it clear of xPerfect's one-at-a-time fence
        for runs no goal owns. Only a free slot is needed. Its Worker carries the effort
        (a goal's run takes its Worker's) and is prepared (accepted whatever runs). This caller reads its result
        directly, so neither admission nor completion needs a coordinator reply.
        role: what this Worker is and what it may change, said truthfully by the caller (a night routine writes the
        Life folder by design); unset, a cortex's (it thinks about one turn and changes nothing). "run_state": its run's
        own state in xPerfect when this returned ("none": no run was dispatched): a "failed" outcome whose run still
        waits there (its route cooling down) is no run over.
        instruction may be a callable: it is made once the Worker exists, right before its run is dispatched (a cortex's
        words as they stand by their change list then, after any wait for room). started() returning False (its place was
        taken back for your work meanwhile: brain/rounds.Lane.started) dispatches nothing: "cancelled", gave_way.
        dispatched(worker), asked right after the dispatch returns: False (its place was taken back, or what it read was
        forgotten, meanwhile) stops the run there, and its stop is waited for like any end."""
        role = role or CORTEX_ROLE
        if owned:
            worker = await self._worker(name, profile, account, role=role, prepare=True, patient=False, access=True,
                                        env={EFFORT_ENV[profile]: effort} if effort and profile in EFFORT_ENV else None)
        else:  # (cortices of one round take turns at xPerfect's one-at-a-time fence, within their own time)
            worker = await self._worker(name, profile, account, role=role, room=min(wait, ROOM_WAIT),
                                        **({"attended": True} if attended else {}))
        outcome: dict = {}
        try:
            if started is not None and started(worker) is False:  # (its place went to your work: nothing is dispatched)
                outcome = {"state": "cancelled", "output_text": "", "failure_class": "gave_way",
                           "error_text": "its place went to your work before it started", "run_state": "none"}
                return outcome
            if callable(instruction):
                instruction = instruction()
            if owned:
                run = {"run_id": await self._own(worker, instruction)}
            else:
                run = await self._call("POST", f"/v1/workers/{worker}/assign",
                                       {"instruction": instruction, **({"effort": effort} if effort else {})})
            if dispatched is not None and dispatched(worker, run.get("run_id", "")) is False:  # (taken back meanwhile:
                # it stops here)
                await self.interrupt(worker)
            deadline = time.monotonic() + wait
            while True:
                got = await self._call("GET", f"/v1/runs/{run['run_id']}")
                if got.get("state") in ("completed", "failed", "cancelled", "interrupted"):
                    outcome = {"state": got["state"], "run_state": got["state"], "output_text": got.get("output_text") or "",
                               # (refused by its provider for this account, its typed 403: its route down, FORBIDDEN)
                               "failure_class": FORBIDDEN if forbidden(got) else got.get("failure_class") or "",
                               "error_text": got.get("error_text") or "",
                               "effort": got.get("effort") or "", "usage": {k: got.get(k) or 0 for k in USAGE},
                               **_cooldown(got)}
                    if outcome["state"] == "completed" and (marks := unframed(outcome["output_text"],
                                                                               await self._framing(deadline))):
                        log.warning("%s: run %s: its model's own markup (%s) is in its answer: kept, said (unframed)", name,
                                    run["run_id"], " ".join(marks))
                        outcome["unframed"] = marks
                    return outcome
                if got.get("state") == "queued" and (got.get("failure_class") in CAPACITY_WAIT or got.get("capacity_class")):
                    facts = _facts(got)  # (xPerfect's own record of why it waits)
                    log.warning("%s: xPerfect queued it to wait for room (%s; shortage %s): %s; it gives its place back",
                                name, facts["class"], facts["shortage"], reason(facts))
                    await self.interrupt(worker)  # (an unstarted run: xPerfect cancels it exactly)
                    raise PlaceBusy(f"no room for it now: {reason(facts)} ({facts['class']})", facts["class"], facts)
                if got.get("state") == "queued" and got.get("failure_class") in ROUTE_DOWN:
                    await self.interrupt(worker)
                    outcome = {"state": "failed", "output_text": "", "failure_class": got["failure_class"],
                               "error_text": f"its route is down ({got['failure_class']})",
                               "run_state": "queued", **_cooldown(got)}  # (its run still waits, behind the cooldown)
                    return outcome
                if time.monotonic() > deadline:
                    await self.interrupt(worker)
                    outcome = {"state": "timeout", "output_text": "", "failure_class": "", "error_text": "",
                               "run_state": got.get("state") or ""}
                    return outcome
                await asyncio.sleep(1.0)
        finally:
            closed = await self.close(worker)
            outcome["closed"] = closed
            if not closed:
                log.warning("%s: its Worker %s could not be closed; it stays in xPerfect's list", name, worker)

    async def _own(self, worker: str, instruction: str) -> str:
        """Give this Worker its own goal without starting a coordinator turn. Return the run id."""
        project = await self._project()
        goal = {"id": THINK_GOAL, "text": exact(instruction, GOAL_LIMIT, worker, "goal")}
        conversation = (await self._call("POST", "/v1/coordinator/conversations",
                                         {"scope": {"project_id": project}, "worker_goal": goal}))["conversation_id"]
        got = await self._call("POST", f"/v1/coordinator/conversations/{conversation}/dispatch",
                               {"goal_id": THINK_GOAL, "worker_id": worker,
                                "instruction": exact(instruction, MESSAGE_LIMIT, worker, "instruction")})
        if not got.get("run_id"):
            raise RuntimeError(f"xPerfect did not start it ({got.get('blocker') or got.get('state')})")
        return got["run_id"]

    async def interrupt(self, worker: str) -> None:
        """Stop what a Worker is doing now (the Subconscious making room for your work)."""
        try:
            await self._call("POST", f"/v1/workers/{worker}/interrupt", {})
        except (httpx.HTTPError, RuntimeError):
            pass

    async def close(self, worker: str) -> bool:
        """Close a Worker that is done (its saved results stay): one cortex run leaves no Worker standing. Whether it
        was closed (a failure is the caller's to say, never taken as done)."""
        try:
            revision = int((await self._call("GET", f"/v1/workers/{worker}")).get("catalog_revision") or 1)
            await self._call("DELETE", f"/v1/workers/{worker}", {"confirm": True, "expected_catalog_revision": revision})
            return True
        except (httpx.HTTPError, RuntimeError, ValueError):
            return False

    async def _worker(self, name: str, profile: str = "", account: str = "",
                      role: str = "Worker for one of Viventium's background jobs", prepare: bool = False,
                      env: dict | None = None, patient: bool | None = None, room: float = 0.0,
                      access: bool = False, attended: bool = False) -> str:
        """A new idle host Worker in this project, on this profile's harness (or the one named), with full use
        of this Mac. account: an account connected in xPerfect, which this Worker then runs on (its own sign-in
        home), instead of this Mac's own sign-in.
        prepare (your work): the Worker is prepared without starting anything, and xPerfect accepts it whatever runs
        now (its slots full, or a night routine's run holding its one-at-a-time fence: patch 0007); its run then waits
        in xPerfect's queue for its turn. Without (a run of Light's own): it asks for room now, at xPerfect's own
        pace, and says there is none (PlaceBusy) after `room` seconds, instead of asking every 2 s for five minutes.
        env: this Worker's own settings (its thinking effort, EFFORT_ENV). patient: whether a refusal is waited out
        (your work, PREPARE_WAIT) or said after `room` seconds (Light's own runs); unset, as prepare.
        attended (a job's own Worker: submit, and its backups): the local Grok sign-in is eligible only on a followed
        host job, and Claude Code uses the selected account’s own setup (OWNER_SETUP).
        access (submit, think owned): the held grant path, when enabled in a test.
        Claude Code on this Mac starts only once its count holds (brain/keychain_count.py: it leaves his own Claude
        sign-in alone); else this raises its plain words (keychain_count.Refused, typed), and nothing is made."""
        harness = profile or self.profile
        if not harness or (harness == "grok-build" and os.environ.get("WORKER_GROK_SIGN_IN") == "0"):
            raise RuntimeError("No Worker is available for this route.")
        if harness == "claude-code" and self.here():
            from brain import keychain_count
            await asyncio.to_thread(keychain_count.ready, getattr(self, "state", None))
        project = await self._project()
        if attended and harness == "claude-code":
            env = {**(env or {}), **OWNER_SETUP}
        if attended and harness == "codex-cli":
            env = {**(env or {}), "WPR_CODEX_CLI_OWNER_SETUP": "1"}
        if harness != "claude-code":
            env = {**(env or {}), **SEARCH}
        bundle = {**({"provider_account": {"policy": "personal_required", "account_id": account}} if account else {}),
                  **({"env": dict(env)} if env else {}),
                  **({"attended_external_auth": True}
                     if attended and not account and harness == "grok-build" else {})}
        body = {"owner_id": self.owner, "name": name[:60], "role": role,
                "profile": harness, "execution_mode": "host",
                **({"start_synchronously": False} if prepare else {}), **({"bootstrap_bundle": bundle} if bundle else {})}
        patient = prepare if patient is None else patient
        deadline, said = time.monotonic() + (PREPARE_WAIT if patient else room), False
        while True:
            response = await self.http.post(f"/v1/projects/{project}/workers", json=body)
            refused = _refusal(response)
            if refused is None:
                if response.is_error:  # (the same words, its status and its typed class kept: status_of, failure_class_of)
                    raise refusal(response.status_code, response.text, typed=True)
                worker = response.json()["worker_id"]
                if (WORKER_ACCESS_GRANTS_ENABLED and access and harness in WORKER_ACCESS_PROFILES
                        and os.environ.get("WORKER_GROK_SIGN_IN") != "1"):
                    try:
                        await self._grant(worker, name)
                    except BaseException:
                        await self.close(worker)  # (never left standing without the use it was made for)
                        raise
                return worker
            if not said:  # (once per wait, never per try)
                said = True
                log.warning("%s: xPerfect has no room (%s%s; shortage %s): %s", name, refused["class"],
                            f", {refused['dimension']}" if refused.get("dimension") else "", refused.get("shortage") or {},
                            reason(refused))
            left = deadline - time.monotonic()
            if refused["retry_after"] > left:  # (never asked again before xPerfect's own time; none left: said now)
                if patient:  # (only an xPerfect without patch 0007, or a lasting refusal: said plainly)
                    raise RuntimeError(f"no Worker could be created: {reason(refused)} ({refused['class']})")
                raise PlaceBusy(f"no Worker could be made: {reason(refused)} ({refused['class']})", refused["class"], refused)
            await asyncio.sleep(refused["retry_after"])

    async def _grant(self, worker: str, name: str) -> bool:
        """This Worker's owner grant, minted by xPerfect from Light's proof (WORKER_ACCESS_HOURS, the deny list in this
        place's xPerfect settings). Whether it was granted: no key or deny list here, or an xPerfect without the endpoint
        (no owner grant support), and the Worker runs ungranted, as before; any other refusal is raised."""
        path = self.state / GRANT_KEY
        try:
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise ValueError("not this owner's private file")
            key = bytes.fromhex(path.read_text().strip())
            rules = json.loads(json.loads((self.state / "config.json").read_text())["env"].get("WPR_GROK_DENY") or "[]")
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("%s: no owner grant for its Grok Worker (%s): it runs as Grok asks", name, type(e).__name__)
            return False
        if not key or not rules:
            log.warning("%s: no owner grant for its Grok Worker (no key or no deny list): it runs as Grok asks", name)
            return False
        expires = round(time.time() + WORKER_ACCESS_HOURS * 3600, 3)
        response = await self.http.post(f"/v1/workers/{worker}/worker-access-grant", json={
            "expires_at": expires, "deny_rules": rules, "proof": _grant_proof(key, worker, expires, rules)})
        if response.status_code == 404:
            log.warning("%s: this xPerfect has no owner grant support. Its Grok Worker runs as Grok asks.", name)
            return False
        if response.is_error:
            raise RuntimeError(f"xPerfect refused the Grok Worker's owner grant ({response.status_code}): {response.text[:300]}")
        return True

    async def placed(self, worker: str) -> dict:
        """A Worker as xPerfect holds it: "workspace_dir" is the folder it runs in, "workspace_root" the one it was given
        (none: xPerfect made one for its job). {} when it does not answer."""
        try:
            return await self._call("GET", f"/v1/workers/{worker}")
        except (httpx.HTTPError, RuntimeError):
            return {}

    async def workspace(self, worker: str) -> str:
        return (await self.placed(worker)).get("workspace_dir") or ""

    async def deliverables(self, goal: dict, refused: list[str] | None = None) -> list[dict] | None:
        """File identities from the run's publication record, as xPerfect lists them for the run's attempt
        (GET /v1/workers/{worker}/runs/{run}/output-files). None means the lookup failed. The names of files its answer
        named and xPerfect could not take go into `refused`, with their place where it is sure (_with_places)."""
        worker, run = goal.get("worker_id") or "", goal.get("run_id") or ""
        if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,160}", identifier) for identifier in (worker, run)):
            return []
        files = None
        try:
            async with asyncio.timeout(PUBLICATION_WAIT):
                record = await self._call("GET", f"/v1/workers/{worker}")
                if not isinstance(record, dict) or record.get("worker_id") != worker or not record.get("owner_id"):
                    return None
                attempt = quote(goal.get("active_attempt_id") or "", safe="")
                published = await self._call("GET", f"/v1/workers/{worker}/runs/{run}/output-files?attempt_id={attempt}")
                files = await asyncio.to_thread(self._deliverables, record, published)
                if refused is not None and isinstance(published, dict):
                    came = {Path(file["relative"]).name for file in files}
                    names = [item.get("name") for item in published.get("rejected") or [] if isinstance(item, dict)]
                    names = [n for n in names if isinstance(n, str) and n.isprintable() and n not in came]
                    refused.extend(await asyncio.to_thread(_with_places, worker, names))
                return await asyncio.to_thread(self._locations, files) if files else files
        except TimeoutError:
            # A second copy is optional. A slow lookup does not invalidate a verified file.
            if files:
                for file in files:
                    file.pop("own", None)
            return files
        except FileNotFoundError:
            return []
        except (httpx.HTTPError, OSError, ValueError, RuntimeError) as error:
            log.info("publication lookup failed for run %s (%s)", run, type(error).__name__)
            return None

    async def publications(self, goals: list[dict], *, recheck: str | None = None, expected: dict | None = None) -> dict:
        from core.help_copy import outside_copy

        deadline = time.monotonic() + PUBLICATION_WAIT
        superseded = False
        refused = [[] for _ in goals]
        results = await asyncio.gather(*(self.deliverables(goal, names) for goal, names in zip(goals, refused)))
        # Listings have their full timeout. Even a stalled one still needs a final status read.
        remaining = max(PUBLICATION_WAIT / 3, deadline - time.monotonic())
        if recheck is not None:
            # Verify again after the last file. Never attach a superseded file.
            current = []
            try:
                async with asyncio.timeout(remaining):
                    snapshot = await self.job(recheck)
                    current = snapshot.get("goals") or []
                    superseded = result_version(snapshot) != expected if expected else not all(
                        current_result(goal, current) for goal in goals)
            except (httpx.HTTPError, OSError, RuntimeError, ValueError) as error:
                log.info("publication status unavailable (%s)", type(error).__name__)
            results = [found if current_result(goal, current) else None for goal, found in zip(goals, results)]
        runs, files, pending = [], [], []
        for goal, found in zip(goals, results):
            if found is None:
                pending.append(result_source(goal))
            else:
                runs.append(goal["run_id"])
                files.extend(filter(outside_copy, found))  # Also on a delayed lookup after a Help turn.
        missed = list(dict.fromkeys(n for found, names in zip(results, refused) if found is not None for n in names))
        return {"published_runs": runs, "deliverables": files, "pending_publications": pending,
                **({"refused_files": missed} if missed else {}),
                **({"status_wait": remaining} if recheck is None else {}),
                **({"superseded": True} if superseded else {})}

    @staticmethod
    def _deliverables(worker: dict, published: dict) -> list[dict]:
        """The files xPerfect lists as the run's, on the Worker's own workspace. Light never reads xPerfect's run
        folder : xPerfect checks its own manifest for this Worker, owner, run and attempt."""
        workspace = Path(worker.get("workspace_dir") or "")
        if (not workspace.is_absolute() or not isinstance(published, dict)
                or Path(published.get("workspace_dir") or "") != workspace
                or not isinstance(items := published.get("files"), list)):
            return []
        with attachments.worker_directory(workspace) as directory:
            identity = attachments.worker_directory_identity(directory)
        files = []
        # (what the record also names in another place, or could not take from there)
        named = [item.get("source_path") for item in items if isinstance(item, dict)] \
            + [item.get("name") for item in published.get("rejected") or [] if isinstance(item, dict)]
        elsewhere = {Path(name).name for name in named if isinstance(name, str)}
        for item in items:
            name = item.get("path") if isinstance(item, dict) else None
            if not isinstance(name, str) or "\x00" in name:
                continue
            relative = Path(name)
            digest = item.get("sha256")
            if relative.parts and not relative.is_absolute() and ".." not in relative.parts \
                    and isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest):
                # (where the file itself lies, when that entry is xPerfect's own copy of it, or the Worker saved it there too:
                # told to her, never read. "sought": made in the Worker's own folder, and looked for in theirs in vain)
                source = item.get("source_path")
                own = source is None and relative.parts[0] != ".selected-output" and relative.name not in elsewhere \
                    and not worker.get("workspace_root") and not _in_sight(workspace / relative)
                source = source if isinstance(source, str) and source.isprintable() and Path(source).is_absolute() \
                    else None
                files.append({"workspace": str(workspace), "workspace_identity": identity,
                              "relative": relative.as_posix(), "sha256": digest,
                              **({"source": source} if source else {"own": own})})
        return files

    @staticmethod
    def _locations(files: list[dict]) -> list[dict]:
        found, theirs = [], None
        for entry in files:
            file = entry.copy()
            if "source" not in file:
                own = file.pop("own", False)
                where = _in_their_folder(Path(file["workspace"]) / file["relative"], file["sha256"],
                                         theirs := theirs or _their_folders())
                if where:
                    file["source"] = where
                elif own and where == "":
                    file["sought"] = True
            found.append(file)
        return found

    async def held(self, conversation: str, turn: str, blocker) -> bool:
        """Whether a turn xPerfect answered "blocked" was only refused at its start for room (a ROOM class; its record
        with no request and no answer, as brain/coordinator.py _held reads it): xPerfect keeps the turn and its goal and
        starts the turn by itself when there is room, so the job was taken, and its goal goes to its Worker, whose run
        waits in xPerfect's queue. (recorded, a burst on this Mac's model: a job refused host_capacity at its start was
        told as failed while xPerfect kept it.) Anything else is a refusal."""
        if str(blocker or "") not in ROOM:
            return False
        record = await self._call("GET", f"/v1/coordinator/conversations/{conversation}")
        mine = next((t for t in record.get("turns") or [] if t.get("turn_id") == turn), {})
        return not mine.get("response_json") and not mine.get("request_id") and mine.get("blocker") in ROOM

    async def say(self, conversation: str, key: str, message: str) -> None:
        """One more turn for a job's background Queen (a change, or the next request), saved at once."""
        admitted = await self._call("POST", f"/v1/coordinator/conversations/{conversation}/turns",
                                    {"idempotency_key": key, "message": message})
        if admitted.get("state") == "blocked":
            raise RuntimeError(f"xPerfect did not accept it ({admitted.get('blocker')})")

    async def job(self, conversation: str) -> dict:
        """A job's conversation as xPerfect holds it; for a job on her one coordinator, its own part of it, and the net
        once (brain/coordinator.py One.net: a message placed nowhere is put to the coordinator once more)."""
        snap = await self._call("GET", f"/v1/coordinator/conversations/{conversation}")
        if SEP not in conversation:
            return snap
        from brain import coordinator
        real, goal = split(conversation)
        return await coordinator.One(self).net(real, goal, snap)

    async def working(self, conversation: str) -> bool:
        snap = await self.job(conversation)
        return any(_pending(t) for t in snap.get("turns") or []) or not all(over(g) for g in snap.get("goals") or [])

    async def _goal_wait(self, goal: dict) -> dict | None:
        """Whether this goal's own run waits for room, and why (its run record): {"state": "waiting", "reason", "facts",
        "goal_id"}, else None. A goal kept for room has no run yet: its class says why."""
        if kept_for_room(goal):
            facts = {"class": goal["blocker"]}
            return {"state": "waiting", "reason": reason(facts), "facts": facts, "goal_id": goal.get("goal_id")}
        if goal.get("state") != "queued" or not goal.get("run_id"):
            return None
        try:
            run = await self._call("GET", f"/v1/runs/{goal['run_id']}")
        except (httpx.HTTPError, RuntimeError):
            return None
        if run.get("state") == "queued" and (run.get("failure_class") in CAPACITY_WAIT or run.get("capacity_class")):
            facts = _facts(run)
            return {"state": "waiting", "reason": reason(facts), "facts": facts, "goal_id": goal["goal_id"]}
        return None

    async def wait_reason(self, conversation: str) -> dict | None:
        """Whether a job's work waits for room now, and why, from xPerfect's own record of its latest waiting run:
        {"state": "waiting", "reason": "this Mac is low on disk: …", "facts": {…}, "goal_id"}, else None."""
        snap = await self.job(conversation)
        if held := snap.get("held"):  # (her coordinator's turn for it held for room: its message not read yet)
            return {"state": "waiting", "reason": reason(held), "facts": {"class": held["class"]},
                    "goal_id": snap.get("own_goal") or GOAL}
        for goal in reversed(snap.get("goals") or []):
            if (info := await self._goal_wait(goal)) is not None:
                return info
        return None

    async def _grok_approval(self, conversation: str, goal: dict, seen: tuple[str, ...], held=None) -> dict | None:
        """Read the exact native permission request for this goal's current run. held(ids): every request xPerfect
        holds open for it now."""
        worker, run = goal["worker_id"], goal.get("control_run_id") or goal.get("run_id")
        if not run:
            return None
        response = await self.http.get(f"/v1/workers/{worker}/native-control")
        if response.status_code in (404, 409):  # between runs, or xPerfect predates native controls
            return None
        response.raise_for_status()
        state = response.json()
        attempt = state.get("attempt_id")
        if state.get("run_id") != run or not attempt or goal.get("active_attempt_id") not in (None, "", attempt):
            return None
        pending = state.get("pending_requests") or []
        if held is not None:
            held({item.get("request_id") for item in pending})
        for item in pending:
            request_id, expires = item.get("request_id"), item.get("expires_at")
            if (request_id in seen or item.get("method") != "session/request_permission" or not isinstance(request_id, str)
                    or not re.fullmatch(r"[a-f0-9]{16,64}", request_id)
                    or not isinstance(expires, (int, float)) or not expires > time.time()):
                continue
            native = item.get("request")
            native = native if isinstance(native, dict) else {}
            options = native.get("options")
            options = [option for option in options if isinstance(option, dict)] if isinstance(options, list) else []
            choices = {"reject_once": None}  # ACP cancels if there is no unambiguous one-time reject.
            ids = [option.get("optionId") for option in options]
            for kind in ("allow_once", "reject_once"):
                matching = [option.get("optionId") for option in options if option.get("kind") == kind]
                if (len(matching) == 1 and isinstance(matching[0], str) and matching[0]
                        and ids.count(matching[0]) == 1):
                    choices[kind] = matching[0]
            place = await self.placed(worker)
            workspace = where if isinstance(where := place.get("workspace_dir"), str) else ""
            own_folder = workspace if "workspace_root" in place and not place["workspace_root"] else ""
            summary, details, can_allow, full_request = _approval_request(item, workspace)
            if not can_allow:
                choices.pop("allow_once", None)
            if can_allow:
                _asked_to_save(worker, native["toolCall"])
            digest = hashlib.sha256(full_request.encode("ascii")).hexdigest() if full_request else None
            address = _asked_address(native["toolCall"]) if can_allow else ""
            return {"state": "needs_input", "output_text": summary, "approval_details": details,
                    "approval_request": full_request,
                    "approval_reading": approval_reading(details, can_allow, full_request, own_folder),
                    "approval_sentence": approval_sentence(native.get("toolCall") or {}, can_allow, workspace),
                    "approval_ask": approval_ask(native.get("toolCall") or {}, can_allow, workspace),
                    "approval_address": address,
                    "approval": {"conversation": conversation, "worker_id": worker, "run_id": run,
                                 "attempt_id": attempt, "request_id": request_id, "goal_id": goal["goal_id"],
                                 "expires_at": expires, "choices": choices, "request_hash": digest,
                                 "preview_complete": can_allow, "preview_version": APPROVAL_PREVIEW_VERSION,
                                 **({"each_time": True} if address and not _public_site(address) else {}),
                                 "kind": kind if isinstance(kind := (native.get("toolCall") or {}).get("kind"), str)
                                 else ""}}
        return None

    async def settle(self, conversation: str, own_words: bool = False, goal_id: str = "", waiting=None,
                     prior_runs: list[str] = (), grok_worker: str = "", seen_approval: tuple[str, ...] = (), activity=None,
                     held_open=None, checking=None, began=None, worker_route=None) -> dict:
        """Wait for a job's outcome (see settled): {"state", "output_text" or "error_text"}. A job whose work
        failed because its route is down ends at once with its failure class and run id, so it can
        run on the declared fallback instead of waiting on a provider. own_words: its coordinator sits out.
        goal_id: only that goal's outcome (a follow-up, answer), in its Worker's own words (the coordinator's reports
        of earlier goals are not its outcome). xPerfect not answering for a minute: Unreachable (typed). An answer with
        its model's own markup in it is kept, with one plain line that says so ("unframed": the marks).
        waiting(info): told once each time its work starts waiting for room, with the reason (wait_reason), so the job
        is said to be waiting, never "underway"; the wait is logged once, never per poll. An `approval` outcome carries
        a live native request. The caller shows it and resumes settlement with its request id. held_open(ids): at each
        look, every request xPerfect holds open for its Worker (one it no longer has is not theirs to answer).
        checking(made): told as its coordinator begins to check the finished work, with what gives the outcome this job has
        if the check changes nothing (unchecked), and None when that no longer holds (sent back, another run). An outcome
        whose reports the check itself named carries "named"."""
        def observed(snapshot: dict) -> None:
            if activity is not None:
                with contextlib.suppress(Exception):
                    foreground = {run.get("run_id") for run in snapshot.get("foreground_native_runs") or []}
                    running = frozenset(g["worker_id"] for g in snapshot.get("goals") or []
                                        if g.get("state") in ("running", "settling") and g.get("run_id")
                                        and g["run_id"] not in foreground and isinstance(g.get("worker_id"), str)
                                        and g["worker_id"].strip())
                    # A started turn places or checks the work even when no child is running.
                    if not running and any(t.get("request_id") and not t.get("blocker") and _pending(t)
                                           for t in snapshot.get("turns") or []):
                        running = frozenset({conversation})
                    activity(running)

        failures, unread_since, quiet_since, waiting_now = 0, None, None, set()
        unasked = None  # (since when its Worker's question could not be looked for)
        finished, moved = set(), set()  # (moved: what was seen of its runs between two looks, _until_look)
        closing: dict = {}  # (goals its coordinator only recorded: seen since when, asked to stop when: _close)
        under_check: frozenset = frozenset()  # (the runs its coordinator is checking now)
        while True:
            try:
                snap = await self.job(conversation)
                failures = 0
            except (httpx.HTTPError, RuntimeError) as e:  # a restarting xPerfect is not a failed job
                observed({})  # no current evidence of running work
                failures += 1
                closing.pop("seen", None)  # (xPerfect may have restarted: what is to close is counted from its return)
                if failures > 60:
                    raise Unreachable(f"xPerfect did not answer for a minute ({type(e).__name__})") from e
                await asyncio.sleep(1.0)
                continue
            whole = snap  # (every goal and turn of the job, as xPerfect holds them)
            if snap.get("joined"):  # (its words went to work already running: its result is told with that work's)
                return {"state": "joined", "joined": snap["joined"]}
            if snap.get("nowhere"):  # (put to her coordinator twice, placed with no Worker: said so)
                return {"state": "failed", "failure_class": "placed_nowhere", "error_text": coordinator_nowhere(),
                        "no_replay": True}
            if snap.get("moved"):  # (her coordinator's own account refused it: put again on the next account)
                return {"state": "moved", "handle": snap["moved"]}
            if snap.get("accounts_out"):  # (refused there, and every account her coordinator can run on is out)
                return {"state": "accounts_out", "failure_class": snap["accounts_out"]}
            held = snap.get("held") or {}  # (her coordinator's turn for it refused at its start for room: it waits)
            if not held and SEP not in conversation:  # (a job's own conversation: its turn given up for room, the same)
                from brain import coordinator
                held = coordinator.given_up(snap)
            if held.get("given_up"):  # (xPerfect tried it 7 times and tries no more: the same turn again, never lost)
                from brain import coordinator
                await coordinator.start_again(self, split(conversation)[0], held)
                return {"state": "room_out", "failure_class": held["class"], "error_text": reason(held)}
            if snap.get("blocked"):  # (her coordinator's turn ended on its own blocker before placing it: that class)
                _report_blocked(snap)
                return {"state": "failed", "failure_class": snap["blocked"],
                        "error_text": snap.get("failure_user_message") or NO_REASON}
            if goal_id:
                snap = {**snap, "goals": [g for g in snap.get("goals") or [] if g.get("goal_id") == goal_id]}
            goals = snap.get("goals") or []
            observed(snap)
            if began and began(goals):
                began = None
            queued = [g for g in goals if kept_for_room(g)
                      or (g.get("state") == "queued" and g.get("failure_class") in CAPACITY_WAIT)]
            now_held = {(g.get("goal_id"), g.get("run_id")) for g in queued} | (
                {("turn", held["turn_id"])} if held else set())
            if held and ("turn", held["turn_id"]) not in waiting_now:  # (its message not read yet: it waits for room)
                info = {"state": "waiting", "goal_id": snap.get("own_goal") or GOAL, "facts": {"class": held["class"]},
                        "reason": reason(held)}
                log.warning("job %s waits for room: %s (%s)", conversation, info["reason"], held["class"])
                if waiting is not None:
                    waiting(info)
            for goal in queued:
                if (goal.get("goal_id"), goal.get("run_id")) not in waiting_now:  # (each wait said once, its own reason)
                    info = await self._goal_wait(goal) or {"state": "waiting", "goal_id": goal.get("goal_id"),
                                                           "facts": {"class": goal["failure_class"]},
                                                           "reason": reason({"class": goal["failure_class"]})}
                    log.warning("job %s waits for room: %s (%s)", conversation, info["reason"], info["facts"].get("class"))
                    if waiting is not None:
                        waiting(info)
            waiting_now = now_held
            for goal in goals:
                # While a route cools down xPerfect holds its Worker's run queued, with the class that put it there
                # (a job sat 3 minutes behind Claude's limit, then failed): that is the route down too.
                if goal.get("failure_class") in ROUTE_DOWN and goal.get("state") in ("queued", "claimed"):
                    return await self._route_down(goal["failure_class"], goal)
                if goal.get("state") in ("failed", "blocked") and over(goal):
                    if not (failure := goal.get("failure_class")):
                        got = await self._call(
                            "GET", f"/v1/coordinator/conversations/{conversation}/goals/{goal['goal_id']}/result?max_chars=200")
                        if (failure := got.get("failure_class")) == ENDED_OUTSIDE:  # (settled reads it from its goal)
                            goal.update(failure_class=failure, failure_user_message=goal.get("failure_user_message")
                                        or got.get("failure_user_message"))
                    if failure in ROUTE_DOWN or failure == REJECTED:
                        if down := await self._route_down(failure, goal, worker_route, conversation):
                            # A fallback restarts the whole job, even when only one Worker was refused before starting.
                            if len(goals) > 1 and failure == REJECTED and down["failure_class"] in (REJECTED, FORBIDDEN):
                                if any(not over(g) or g.get("state") == "needs_input" for g in goals):
                                    continue
                                completed = [g for g in goals if g.get("state") == "completed"]
                                if not completed and not down.get("no_replay"):
                                    return down  # safe_to_retry checks every run before the job moves.
                                down.update(state="failed", no_replay=True, goals=completed)
                                down = await self._whole(conversation, down, snap, whole, goal_id, prior_runs)
                                if words := down.get("output_text"):
                                    down["error_text"] += "\n\n" + words
                            return down
                    if failure == "native_input_expired":
                        return {"state": "failed", "failure_class": failure, "error_text": GROK_APPROVAL_EXPIRED}
                if grok_worker and goal.get("worker_id") == grok_worker and goal.get("state") == "running":
                    try:
                        offer, unasked = await self._grok_approval(conversation, goal, seen_approval, held_open), None
                    except (httpx.HTTPError, RuntimeError) as e:  # (one look not answered: the next asks again, as for a job)
                        if isinstance(e, httpx.HTTPStatusError) and e.response.status_code < 500 and e.response.status_code != 429:
                            raise  # (refused, and it will be the next time too)
                        offer, unasked = None, unasked or time.monotonic()
                        if time.monotonic() - unasked > 60:
                            raise Unreachable(f"xPerfect did not answer for a minute ({type(e).__name__})") from e
                    if offer:
                        return offer
            ended = {(g.get("goal_id"), g.get("run_id"), g.get("active_attempt_id")) for g in goals} if all(
                over(g) for g in goals) else set()
            if ended != finished:
                finished, quiet_since = ended, time.time() if ended else None
            wait_for_report = self.reporting and not own_words
            if goal_id:
                # A follow-up still gets its own review. A report on an earlier run cannot release its words or files.
                run = next((g.get("run_id") for g in goals if g.get("state") == "completed"), None)
                wait_for_report = wait_for_report and bool(run)
                snap["turns"] = [
                    t for t in snap.get("turns") or [] if t.get("origin") != "worker_results"
                    or (wait_for_report and run in (_reported([t], answered=False) or ()))]
            if (outcome := settled(snap, quiet_since, wait=None if wait_for_report else 0)) is not None:
                if (goal_id or snap.get("shared_report")) and outcome["state"] == "completed" and "goals" not in outcome:
                    # A follow-up or a report shared with other jobs uses only the selected Workers' own words.
                    outcome = {"state": "completed", "output_text": "",
                               "goals": [g for g in goals if g.get("state") == "completed" and g.get("run_id")],
                               **({"workers_failed": True} if outcome.get("workers_failed") else {})}
                if goal_id and self.reporting and not own_words and outcome.get("failure_class") == ENDED_OUTSIDE:
                    # (a follow-up's report is not waited for: her coordinator can still send it on, never two at once)
                    outcome = {key: value for key, value in outcome.items() if key not in ("failure_class", "run_id")}
                if outcome["state"] == "completed" and NAMED.search(outcome.get("output_text") or ""):
                    try:
                        placed = await self._placed(conversation, outcome["output_text"], snap, wait=(
                            unread_since is None or time.monotonic() - unread_since < READ_WAIT))
                    except (httpx.HTTPError, RuntimeError) as e:  # (not given for the moment: looked at again, as a job is)
                        if unread_since is None:
                            unread_since = time.monotonic()
                            log.warning("job %s: a report it names is not given yet (%s)", conversation, type(e).__name__)
                        await asyncio.sleep(1.0)
                        continue
                    if placed:
                        outcome.update(output_text=placed, named=True)
                    else:  # (nothing it named has words: as a check that failed, its Worker's own outcome stands)
                        nothing = {**snap["turns"][-1], "response_json": "", "blocker": "nothing_said"}
                        outcome = settled({**snap, "turns": [*snap["turns"][:-1], nothing]}, quiet_since, wait=0)
                if outcome["state"] == "completed" and (follow := await help_skill.review(self, conversation)):
                    goal_id = follow
                    continue
                if outcome["state"] == "failed" or outcome.get("workers_failed"):
                    failed = next((g for g in reversed(goals) if g.get("state") in ("failed", "blocked")), None)
                    _report_blocked(failed or snap["turns"][-1])
                return await self._whole(conversation, outcome, snap, whole, goal_id, prior_runs)
            if checking is not None:
                now_checked = checked_now(snap) if wait_for_report and not goal_id else frozenset()
                if now_checked != under_check:
                    under_check = now_checked
                    checking(functools.partial(self._unchecked, conversation, snap, whole, prior_runs) if now_checked else None)
            if not goal_id:  # (their answer's goal is read alone: the job's other goals are not its outcome)
                await self._close(conversation, snap, closing)
            # (every Worker done and only her coordinator's report missing: looked at every 0.3 s, so it is told sooner)
            await (asyncio.sleep(0.3) if quiet_since is not None else self._until_look(goals, moved))

    async def _until_look(self, goals: list[dict], moved: set[tuple[str, str]]) -> None:
        """The wait to the next look at a job at work: 1.5 s, or less once a run of its Workers has ended, or asks something,
        so that is taken up as it comes. A look reads her coordinator's whole conversation; in between only each run's own
        record is read. moved: each (run, state) that ended a wait: it ends one, whatever its goal says after it."""
        until = time.monotonic() + 1.5
        runs = {g["run_id"]: g["state"] for g in goals if g.get("state") in ("running", "settling") and g.get("run_id")}
        for _ in range(5):
            await asyncio.sleep(0.3)
            try:
                for run, state in runs.items():
                    now = (await asyncio.wait_for(self._call("GET", f"/v1/runs/{run}"), 1.0)).get("state")
                    if now and now != state and (run, now) not in moved:
                        moved.add((run, now))
                        return
            except (httpx.HTTPError, RuntimeError, TimeoutError, ValueError):  # (not given now: the next look says it)
                runs = {}
            if time.monotonic() >= until:  # (reading them took the time)
                return

    async def include_earlier(self, conversation: str, outcome: dict, job: dict, moved: bool = False) -> None:
        """A change overtook a finished run before its check came back. The latest run still decides the outcome."""
        snap = await self.job(conversation)
        goals = snap.get("goals") or []
        ids = [g.get("goal_id") for g in goals]
        if job["earlier_goal"] not in ids or job.get("goal_id") not in ids:
            return
        previous = goals[ids.index(job["earlier_goal"]):ids.index(job["goal_id"])]
        finished = [g for g in previous if g.get("state") == "completed" and g.get("run_id")]
        if not finished:
            return
        words = [await self.goal_result(conversation, g["goal_id"], strict=True) for g in finished]
        outcome["earlier"] = HIDDEN_PLACE.sub("a place on your Mac", "\n".join(words))
        files = await self.publications(finished)
        if moved:  # (files not listed in time cannot be looked up from the other account's conversation: the words are told now)
            files.pop("pending_publications", None)
        for key in ("deliverables", "published_runs", "pending_publications", "refused_files"):
            if files.get(key):
                outcome[key] = files[key] + (outcome.get(key) or [])
        if not moved:  # (the change went to another account: this conversation is no measure of its outcome)
            outcome.setdefault("result_version", result_version(snap))

    async def include_last_run(self, conversation: str, outcome: dict, job: dict, done: bool = False) -> None:
        """The same where the change was the next run of the same goal and failed: what that goal's last finished run said
        still stands, with the files its runs made. Never a run this job settled before, nor work another job told.
        done: that next run ended well. Then only a run that a request of theirs, queued behind it, overtook untold: never
        one her coordinator sent back itself, nor one whose every file the next run made again."""
        goal, known = job.get("goal_id") or split(conversation)[1], job.get("published_runs") or []
        if job.get("follows"):
            return
        with contextlib.suppress(httpx.HTTPError, RuntimeError, ValueError, KeyError, TypeError):  # (not read: told as before)
            # (the whole conversation: a job's own part of it, coordinator.view, names only the run its goal has now)
            snap = await self._call("GET", f"/v1/coordinator/conversations/{conversation}")
            ran = {item["run_id"]: item.get("state") for turn in snap["turns"] if turn.get("origin") == "worker_results"
                   for item in json.loads(turn["message"])["items"] if item.get("goal_id") == goal}
            theirs = {asked.get("run_id") for other in snap["goals"] if done for asked in other.get("joined") or []
                      if asked.get("taken") and asked.get("goal_id") == goal and asked.get("action") == "queue"}
            ended = [run for run, after in zip(ran, [*ran][1:] + [None]) if ran[run] == "completed" and run not in known
                     and (after in theirs or not done)]
            runs = [await self._call("GET", f"/v1/runs/{run}") for run in ended]
            if words := next((run["output_text"] for run in reversed(runs) if run["output_text"].strip()), ""):
                files = await self.publications(runs)
                made = {Path(file["relative"]).name: file for file in files["deliverables"]}  # (the newest of each name)
                outcome["published_runs"] = [*files["published_runs"], *(outcome.get("published_runs") or [])]
                again = {Path(file["relative"]).name for file in outcome.get("deliverables") or []} if done else set()
                if made and not made.keys() - again:
                    return
                outcome.update(earlier=HIDDEN_PLACE.sub("a place on your Mac", words), earlier_goal=goal,
                               deliverables=[*(made[name] for name in made if name not in again),
                                             *(outcome.get("deliverables") or [])])

    async def _whole(self, conversation: str, outcome: dict, snap: dict, whole: dict, goal_id: str, prior_runs) -> dict:
        """An outcome as it is told: Help's own Worker with its one line, everything else as _told gives it. A place xPerfect
        hides is said in plain words, here for all who read it: the chat, her voice, the record and her mind."""
        parts = conversation, outcome, snap, whole, goal_id, prior_runs
        line = help_skill.reply(conversation, outcome)
        told = await (help_skill.beside(self, line, *parts) if line else self._told(*parts))
        return {**told, **{key: HIDDEN_PLACE.sub("a place on your Mac", told[key])
                           for key in ("output_text", "error_text") if told.get(key)}}

    async def _told(self, conversation: str, outcome: dict, snap: dict, whole: dict, goal_id: str, prior_runs) -> dict:
        """An outcome with everything that is told with it: its Workers' own words, its files, and what never ran."""
        goals = snap.get("goals") or []
        said = [await self.goal_result(conversation, goal["goal_id"])  # a Worker's own words: its question,
                for goal in outcome.pop("goals", [])]                   # or an unreported result
        if outcome["state"] == "completed" or outcome.get("no_replay"):
            runs = [goal for goal in goals if goal.get("state") == "completed" and goal.get("run_id")
                    and goal.get("worker_id") and goal["run_id"] not in prior_runs]
            if runs:
                outcome.update(await self.publications(runs))
                outcome["result_version"] = result_version(whole)
        base = whole.get("own_goal") or GOAL
        if named := never_run(whole.get("goals") or [], (base, goal_id) if goal_id else (base,)):
            outcome["unstarted"] = named  # (recorded, stopped before any Worker had them: kept in its row)
        if whole.get("unplaced"):  # (a later message of it placed with no Worker after the net: said so)
            outcome["unplaced"] = whole["unplaced"]
        return await self._framed(conversation, outcome, said)

    async def _unchecked(self, conversation: str, snap: dict, whole: dict, prior_runs) -> dict | None:
        """The outcome this job has if its check only names its reports: made as that one is, never told itself. None: they
        have no words."""
        words = await self._placed(conversation, "\n".join(f'<report goal="{goal["goal_id"]}"/>' for goal in snap["goals"]), snap, wait=True)
        return await self._whole(conversation, {"state": "completed", "output_text": words}, snap, whole, "", prior_runs) \
            if words else None

    def close_after(self) -> float:
        """How long a goal must have been seen as only recorded before it is stopped: CLOSE_CYCLES of this place's
        recovery cycles, never less than REPORT_WAIT."""
        return max(REPORT_WAIT, CLOSE_CYCLES * self.recovery_every)

    async def _close(self, conversation: str, snap: dict, closing: dict) -> None:
        """Stop each goal of this job that its coordinator recorded and never gave to a Worker, once the job is
        otherwise over (unstarted), with xPerfect's own control: the one it allows for a goal with no run, the one its
        coordinator uses for a goal it recorded twice. Stopped, the goal reads "cancelled" and the job ends by
        settled() as it always did; nothing can give it a Worker afterwards (xPerfect refuses a dispatch of a stopped
        goal, and its recovery starts no work for one).
        Only once the same goals have been seen that way, look after look without a break, for close_after (five
        minutes): a dispatch xPerfect was interrupted in (its process ended between saving the dispatch and giving the
        goal its Worker: the one way a goal with a dispatch reads as only recorded, as every other failure leaves a
        blocker) is completed when its recovery next visits the conversation, and the goal then shows a Worker, a run
        or a blocker, which is never closed. A look that fails starts the count again (settle). The stop itself cannot
        ask xPerfect whether a dispatch is saved: that check belongs in xPerfect's own stop.
        A stop xPerfect refuses (the goal has a run after all: 409) or cannot take changes nothing: the job waits on,
        and it is asked again no sooner than CLOSE_RETRY."""
        names = tuple(str(goal.get("goal_id") or "") for goal in unstarted(snap))
        if names != closing.get("seen"):  # (seen anew, or not the same goals: counted from now)
            closing.update(seen=names, since=time.monotonic())
        if time.monotonic() - closing["since"] < self.close_after():
            return
        asked = closing.setdefault("asked", {})
        for name in names:
            if not name or time.monotonic() - asked.get(name, -CLOSE_RETRY) < CLOSE_RETRY:
                continue
            again, asked[name] = name in asked, time.monotonic()
            try:
                await self._call("POST", f"/v1/coordinator/conversations/{conversation}/goals/{quote(name, safe='')}/control",
                                 {"action": "stop", "run_id": "", "idempotency_key": f"{CLOSE_KEY}-{name}"[:160]})
                log.warning("job %s: goal %s was recorded and never given to a Worker: closed, not waited for",
                            conversation, name)
            except (httpx.HTTPError, RuntimeError, ValueError) as e:  # (refused, away, or an answer that cannot be read)
                if not again:  # (said once: it is asked again quietly)
                    log.warning("job %s: goal %s was recorded and never given to a Worker; it could not be closed "
                                "(%s): the job waits on", conversation, name, str(e)[:120])

    async def _route_down(self, failure: str, goal: dict, worker_route=None, conversation: str = "") -> dict | None:
        """A goal's route down (settle), with when its route's cooldown ends when xPerfect's record of its run says so
        (provider_route_cooldown_until); a record that cannot be read says nothing, and no time is made up."""
        run_id = goal.get("control_run_id") or goal.get("run_id")
        try:
            detail = "?refusal=true" if failure == REJECTED else ""
            run = await self._call("GET", f"/v1/runs/{run_id}{detail}") if run_id else {}
        except (httpx.HTTPError, RuntimeError):
            run = {}
        mine = isinstance(run, dict) and run.get("run_id") == run_id
        # (and its run's own words for why, when its record has them: a job whose backup then cannot start keeps them,
        # Workers._fall_back)
        why = run.get("error_text") if mine else ""
        if goal.get("failure_code"):
            _report_blocked(goal)
            why = goal.get("failure_user_message") or why
        if failure == REJECTED:
            if not mine or not rejected(run):
                return None
            from core import accounts
            evidence = (run.get("failure_diagnostic_summary") or "").split("; ")
            spent = "reason=spent" in evidence
            route = worker_route(run.get("worker_id") or goal.get("worker_id")) if worker_route else ""
            refusal = await asyncio.to_thread(_report_refusal, run, route, spent, conversation)
            if spent:
                failure, why = "provider_quota_exhausted", accounts.ADVICE["spent"]
            elif forbidden(run):
                failure, why = FORBIDDEN, "The plan refused access. Check the account in Settings."
            else:
                why = accounts.advice(refusal) or accounts.ADVICE["request"]
            result = {"state": "route_down", "failure_class": failure, "run_id": run_id, **_cooldown(run),
                      "status": run["failure_status_code"], "error_text": why, "advice": why, "refusal": refusal}
            if not spent and (not _before_work(run) or goal.get("output_text") or goal.get("current_workspace_files")):
                prior = ("An earlier action returned a result." if "work=receipt" in evidence else
                         "An action was requested." if "work=action" in evidence else
                         "I can't confirm how much was done.")
                result.update(state="failed", no_replay=True,
                              error_text=f"{why} {prior} I stopped without retrying. Check the result before trying again.")
            return result
        return {"state": "route_down", "failure_class": failure, "run_id": run_id, **(_cooldown(run) if mine else {}),
                **({"error_text": str(why)[:300]} if why else {})}

    def here(self) -> bool:
        """Whether this place's Workers run on this Mac's own model, by its declared kind: the place on this Mac beside
        online ones (local: brain/state-local, also every job's last backup), or the only place when all Workers are on
        this Mac (WORKERS=local). Never because an endpoint is set (a test's fault sets an online one)."""
        return self.local or os.environ.get("WORKERS") == "local"

    async def _framing(self, deadline: float) -> frozenset:
        """This place's Workers' model framing (see framing), on this Mac only: its models (both harnesses' one) on the
        server vx serves them from (its endpoint, WPR_CLAUDE_CODE_BASE_URL), within the caller's time."""
        if not self.here():
            return frozenset()
        try:
            config = json.loads((self.state / "config.json").read_text())
        except (OSError, ValueError):
            return frozenset()
        base = (config.get("env") or {}).get("WPR_CLAUDE_CODE_BASE_URL", "")
        found = frozenset()
        for model in sorted({m for m in (config.get("models") or {}).values() if m}) if base else ():
            found |= await framing(base, model, deadline)
        return found

    async def _framed(self, conversation: str, outcome: dict, said: list[str]) -> dict:
        """A job's outcome with its Workers' own words (settle), every one kept. When its model's own markup appeared in
        any of it (its coordinator's reply, or a Worker's), one plain line says so, and "unframed" names the marks."""
        for text in said:
            outcome["output_text"] = (outcome.get("output_text", "") + "\n" + text).strip()
        if not (outcome.get("output_text") or "").strip():
            return outcome
        marks = unframed(outcome["output_text"], await self._framing(time.monotonic() + FRAMING_WAIT))
        if marks:
            log.warning("job %s: its model's own markup (%s) is in its answer: kept, said in one line", conversation,
                        " ".join(marks))
            outcome.update(output_text=f"{outcome['output_text']}\n{markup_line(marks)}", unframed=marks)
        return outcome

    async def _placed(self, conversation: str, text: str, snap: dict, wait: bool = False) -> str:
        """Her coordinator's answer with each report it names in its place, the Worker's own words, whole (NAMED): each once,
        by its goal's name or its run's, of this job, or of an earlier one in the same conversation by its goal's name. A
        name it has no goal of puts no report there. "" only where the job's own outcome may stand instead, as nothing the
        coordinator held back is in it: a check of one report, or of Workers none of which completed.
        wait: a report not given for the moment is raised, so it is asked for again; else its plain line stands."""
        goals, turns, answer = snap.get("goals") or [], snap.get("turns") or [], text.strip()
        if _only_names(text):  # (a report an earlier check of this job named, not done over since, and no word said after
            before = []        # it, which could take it back: the last answer often names only the one that came last)
            for n, turn in enumerate(turns[:-1]):
                if not turn.get("response_json"):
                    continue
                said = json.loads(turn["response_json"])["choices"][0]["message"].get("content") or ""
                if not _only_names(said):
                    before = []
                elif turn.get("origin") == "worker_results":
                    runs = _reported(turns[:n + 1]) or ()
                    before += [found[0] for found in NAMED.finditer(said) for goal in goals
                               if goal.get("run_id") in runs and found["name"].casefold() in (
                                   str(goal["run_id"]).casefold(), str(goal["goal_id"]).casefold())]
            text = "\n".join([*before, text])
        named = {str(goal.get(key)).casefold(): goal for key in ("run_id", "goal_id") for goal in goals}
        parts, at, done, silent, elsewhere = [], 0, set(), [], False
        for found in NAMED.finditer(text):
            parts.append(text[at:found.start()])
            at, words = found.end(), ""
            goal = named.get(found["name"].casefold())
            name = goal["goal_id"] if goal else found["name"]
            if name not in done:
                done.add(name)
                try:
                    if not goal and not re.fullmatch(r"\w[\w.:-]*", name):  # (no goal is called that)
                        raise refusal(404)
                    words = await self.goal_result(conversation, name, strict=True)
                    elsewhere = elsewhere or not goal
                except (httpx.HTTPError, RuntimeError) as e:
                    if wait and _passing(e):
                        raise
                    words = await self.goal_result(conversation, name) if goal else UNPLACED
                if words.strip() == answer:  # (its own answer is this goal's result: no report of a Worker)
                    words = ""
                state = goal.get("state") if goal else "completed"
                if not words.strip() and state not in ("completed", "cancelled"):
                    words = goal.get("failure_user_message") or NO_REASON
                words = words.strip("\n") if words.strip() else NO_WORDS
                (silent if words in (UNPLACED, NO_REASON, NO_WORDS) else parts).append(words)
            inner = " ".join((found["inner"] or "").split())
            if inner and not " ".join(words.split()).startswith(inner):
                parts.append(found["inner"])
        parts = [part.strip("\n") for part in [*parts, text[at:]] if part.strip()]
        if not parts and not elsewhere and turns[-1].get("origin") == "worker_results" and (
                len(goals) == 1 or not any(goal.get("state") == "completed" for goal in goals)):
            return ""
        return "\n\n".join([*parts, *dict.fromkeys(silent)])

    async def goal_result(self, conversation: str, goal: str, strict: bool = False) -> str:
        """A Worker's own words, whole: read page by page as xPerfect gives them (it was cut at 6,000 characters). strict:
        an error is raised, never a line in their place."""
        text, offset = "", 0
        try:
            while True:
                got = await self._call("GET", f"/v1/coordinator/conversations/{conversation}/goals/{goal}/result"
                                              f"?offset={offset}&max_chars={RESULT_PAGE}")
                text += got.get("output_text") or ""
                after = got.get("next_offset")
                if not isinstance(after, int) or after <= offset:
                    return text
                offset = after
        except (httpx.HTTPError, RuntimeError) as e:
            if strict:
                raise
            log.info("a result could not be read: %s", str(e)[:200])  # (why is no word to a person)
            return text + "\n(the rest of its result could not be read)" if text else "(its result could not be read)"

    async def stop(self, conversation: str, *, run_id: str = "") -> dict | None:
        """Request stop and return the snapshot only once the coordinator and its Workers cannot act. A job on her one
        coordinator stops its own goals only, never the conversation (its stop would cancel every later turn: every
        other job and her next message go on)."""
        if SEP in conversation:
            final = await self._stop_goals(conversation)
        else:
            # The runtime closes only workers whose native ownership records prove
            # exclusivity. Existing/shared workers keep exact conversation/run scope.
            final = await self._call("POST", f"/v1/coordinator/conversations/{conversation}/stop",
                                     {"close_workers": True})
        if final.get("state") != "stopped" or final.get("confirmation_pending") is not False:
            return None
        if run_id and not any(g.get("run_id") == run_id for g in final.get("goals") or []):
            # A replacement can change the snapshot's run. It cannot prove that the original ended.
            prior = await self._call("GET", f"/v1/runs/{run_id}")
            if prior.get("run_id") != run_id or prior.get("state") not in TERMINAL_RUN:
                return None
            final["prior_run"] = prior
        return final

    async def _stop_goals(self, conversation: str) -> dict:
        """Stop only this job's goals. A results turn can still give a finished run a follow-up until its goal stops."""
        everyone = (await self._call("GET", f"/v1/coordinator/conversations/{conversation}")).get("goals") or []
        runs = [g.get("run_id") for g in everyone]

        def can_act(goal: dict) -> bool:  # (one reply that answered several goals: xPerfect takes no action on its run)
            actions = () if runs.count(goal.get("run_id")) > 1 else goal.get("actions") or ()
            return goal.get("state") not in TERMINAL_RUN or bool({"queue", "message", "retry"}.intersection(actions))

        for goal in (await self.job(conversation)).get("goals") or []:
            if not can_act(goal):
                continue
            target = goal.get("control_run_id") or goal.get("run_id") or ""
            try:
                await self._call("POST", f"/v1/coordinator/conversations/{conversation}/goals/"
                                 f"{quote(str(goal['goal_id']), safe='')}/control",
                                 {"action": "stop", "run_id": target,
                                  "idempotency_key": f"stop-{goal['goal_id']}-{target}"[:160]})
            except RuntimeError as e:
                if status_of(e) != 409:  # (it ended or moved on meanwhile: read again below)
                    raise
        part = await self.job(conversation)
        still = any(can_act(g) for g in part.get("goals") or [])
        return {**part, "state": "stopping" if still else "stopped", "confirmation_pending": still}

    async def continuation(self, conversation: str, stopped: dict) -> dict:
        """The prior runs' own results and run-scoped receipts, for a replacement Worker. Each event is kept, but not
        a message that is the instruction Light gave that run (_event_receipt)."""
        receipts = []
        goals = list(stopped.get("goals") or [])
        if prior := stopped.get("prior_run"):
            if not any(g.get("control_run_id") == prior["run_id"] for g in goals):
                goals.append({"goal_id": split(conversation)[1], **prior})
        for goal in goals:
            worker = goal.get("worker_id")
            for run in dict.fromkeys(filter(None, (goal.get("run_id"), goal.get("control_run_id")))):
                record = {"run_id": run, "worker_id": worker, "state": goal["state"]}
                given = ""  # (the instruction this run was given: xPerfect's own record of it)
                try:
                    native = await self._call("GET", f"/v1/runs/{run}")
                    if native.get("run_id") == run and native.get("worker_id") == worker:
                        if _before_work(native):
                            record["before_work"] = True
                        given = str(native.get("instruction") or "")
                        record.update({key: native[key] for key in (
                            "state", "started_at", "runtime_invoked_at", "ended_at", "failure_class",
                            "output_text", "active_attempt_id") if key in native})
                    result = await self._call("GET", f"/v1/coordinator/conversations/{conversation}/goals/"
                                              f"{goal['goal_id']}/result?run_id={run}&max_chars=200&include_tool_evidence=true")
                    if result.get("run_id") == run:
                        if result.get("current_workspace_files"):
                            record["result_files"] = result["current_workspace_files"]
                        if result.get("attempt_id") and result["attempt_id"] == record.get("active_attempt_id"):
                            record.update({k: result[k] for k in ("tool_calls", "incomplete") if result.get(k)})
                except (RuntimeError, httpx.HTTPError):
                    record["result_lookup"] = "unavailable"
                if worker:
                    files = await self.deliverables({**goal, **record})
                    record["published_files"] = files
                    if workspace := await self.workspace(worker):
                        record["workspace"] = workspace
                        record["native_evidence_path"] = str(Path(workspace) / "glasshive-run" / "runs" / run / "evidence.json")
                    try:
                        events = await self._call("GET", f"/v1/workers/{worker}/events")
                        record["events"] = [_event_receipt(e, given) for e in events.get("items") or []
                                            if e.get("run_id") == run]
                    except (RuntimeError, httpx.HTTPError):
                        record["events"] = None
                receipts.append(record)
        return {"conversation_id": conversation, "runs": receipts}


def _event_receipt(event: dict, given: str) -> dict:
    """One of a run's events for a replacement Worker: all of it, but a message that is the very instruction Light gave
    that run (xPerfect's queued and started events carry it whole), which the replacement's own brief already holds.
    Carried again, every backup's brief held all the earlier ones: a recorded job's briefs went 19.5k, 60.8k, 185.5k,
    then 524k characters, which xPerfect refused (http_413), and the job never ran."""
    out = {key: event.get(key) for key in ("event_id", "event_type", "message", "created_at")}
    if given and out.get("message") == given:
        del out["message"]
        out["message_is_the_run_instruction"] = True
    return out
