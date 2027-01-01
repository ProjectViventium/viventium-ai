"""./vx doctor: what is wrong, in plain words, and what to do about it. "Nothing is wrong" when that is true.

vx gathers what only it knows (which parts this profile needs and which are not running, what `./vx ready`
says, whether it was stopped on purpose, whether it starts with this Mac) and hands it over; this file looks
at the rest (disk, memory, macOS holding the keeper back, reminders, backups and optional writes) and says
it all in one place.

The optional-write report reads counts for fixed failure kinds.
"""
import argparse
import datetime as dt
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from core import backup, resources, state
from core.harness_status import Connection, connection

KEEPER_NOTE = Path.home() / "Library" / "Application Support" / "Viventium Light" / "keep.json"  # (tools/menubar/main.swift)
LOW_DISK_GB, NO_WORK_DISK_GB = 20, 5   # an install always leaves 20 GB; under about 4 GB her Workers refuse new work
KEEPER_QUIET = 600                     # s without a word from the keeper (it looks every 120) before saying so

# What a part of Viventium is called in plain words (vx's own names for them on the left).
PARTS = {"agent": "the part that answers calls", "telegram": "Telegram", "clock": "the clock for reminders",
         "doors": "the doors for your phone", "phone-address": "the call server at this Mac's new address for your phone",
         "doorbell": "the doorbell for reminders",
         "livekit": "the call server", "ui": "the page", "workers": "the Workers",
         "workers-on-this-mac": "the Workers on this Mac",
         "embed-model": "memory by meaning", "model": "the model on this Mac", "worker-model": "the helper model on this Mac",
         "stt": "listening on this Mac", "tts": "the voice on this Mac"}


JOB_PROBLEMS = {
    "timeout": "The download is not moving, so Viventium AI will retry.",
    "stalled": "The download stopped, so Viventium AI will retry.",
    "offline": "Viventium AI will retry when the internet connection returns.",
    "refused": "The server refused the download, so Viventium AI will retry.",
    "certificate": "Viventium AI couldn't verify the download certificate and will retry.",
    "disk": "Check disk space so Viventium AI can save the download.",
    "start": "The job program couldn't start, so Viventium AI will retry.",
}


# Only the result of each short check survives. Never keep its answer or provider text.
PLAN_HOST = {"claude": "api.anthropic.com", "chatgpt_mind": None, "grok_mind": "api.x.ai"}
ISSUES = {
    "chat": "Chat didn't answer. Try again or save a report from Help.",
    "jobs": "Jobs didn't answer.",
    "permission_denied": "A job was denied access, so check this Mac’s permissions.",
    "runtime_dependency_missing": "A program needed for jobs is missing or out of date, so install its latest version.",
    "runtime_not_answering": "The program for jobs didn’t start in time, so try opening it again.",
    "vpn": "Try another network because your VPN blocked this connection.",
    "certificate": "Check your antivirus, VPN or Mac’s date, or try another network.",
    "connection": "Check your internet connection and try again.",
    "approval": "Approve ChatGPT to let it do jobs.",
    "disabled": "Turn on Codex for jobs.",
    "off": "Turn on jobs in Brain to use this plan.",
}


SYSTEM_EXTENSIONS = Path("/Library/SystemExtensions/db.plist")


def _network_filters() -> list[str]:
    """The owning apps, as in the Mac report. Several extensions can belong to one app."""
    import plistlib
    from xml.parsers.expat import ExpatError
    try:
        with SYSTEM_EXTENSIONS.open("rb") as file:
            rows = plistlib.load(file)["extensions"]
        return sorted({Path(path).stem for row in rows
                       if row.get("state", "").startswith("activated_enabled")
                       and "com.apple.system_extension.network_extension" in row.get("categories", ())
                       and (path := row.get("container", {}).get("bundlePath", "")).endswith(".app")})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ExpatError):
        return []


def _online(host: str) -> bool:
    """Can another program reach the same server? Any HTTP response counts."""
    try:
        return subprocess.run(["/usr/bin/curl", "-qsI", "--max-time", "2", "-o", "/dev/null", "https://" + host],
                              timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def network_issue(host: str, reason: str, *, direct=False, verify_code=None, started=None) -> str:
    """The original request and a fresh direct TLS connection can take different paths."""
    import socket
    import ssl
    from core import facts
    if reason not in {"certificate_failed", "secure_line", "cut", "unreachable", "timed_out", "dns_failed", "proxy_failed"}:
        return ""
    url = "https://" + host if host else ""
    facts.reached(url, started, phase="original", outcome=reason)
    issue = "certificate" if reason == "certificate_failed" else "connection"
    if not host or not direct:
        return issue
    try:
        import truststore
        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return issue
    began = time.perf_counter()
    line = None
    try:
        with socket.create_connection((host, 443), timeout=4) as line:
            with context.wrap_socket(line, server_hostname=host) as secure:
                issuer = {value for part in secure.getpeercert().get("issuer", ()) for field, value in part if field == "organizationName"}
                brand = next((name for name, names in (("Bitdefender", {"Bitdefender SRL", "Bitdefender"}),
                             ("ESET", {"ESET, spol. s r. o."}), ("Zscaler", {"Zscaler Inc.", "Zscaler, Inc."}),
                             ("Netskope", {"Netskope, Inc."})) if issuer & names), None)
                facts.reached(url, began, phase="recheck", issuer=brand)
    except ssl.SSLError as error:
        facts.reached(url, began, phase="recheck", error=error)
        return "certificate"
    except OSError as error:
        facts.reached(url, began, phase="recheck", error=error)
        try:
            address = socket.gethostbyname(host)
            route = subprocess.run(["/sbin/route", "-n", "get", address], capture_output=True, text=True, timeout=2)
            fields = dict(line.strip().split(": ", 1) for line in route.stdout.splitlines() if ": " in line)
            flags = fields.get("flags", "").strip("<>").split(",")
            if not route.returncode and fields.get("interface", "").startswith(("utun", "ipsec", "ppp", "tun", "tap")) \
                    and {"REJECT", "BLACKHOLE"}.intersection(flags):
                facts.reached(url, None, phase="route", outcome="reject" if "REJECT" in flags else "blackhole")
                return "vpn"
        except (OSError, subprocess.TimeoutExpired):
            pass
        failed = isinstance(error, (ConnectionRefusedError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError)) or (
            line is None and isinstance(error, TimeoutError))
        if failed and reason in {"unreachable", "cut", "timed_out"} and (names := _network_filters()) and _online(host):
            return "filter:" + " or ".join(names)
        return "connection"
    return "certificate" if reason == "certificate_failed" else ""


ACCESS = {
    "browser": "Add {app} to your browser to continue.",
    "desktop": "Install {app} to let it use this Mac.",
    "screen": "Turn on {app} in Screen Recording.",
    "accessibility": "Turn on {app} in Accessibility.",
}


def worker_access(job: str) -> str:
    """Read only the step left alongside this job's brief, and the app macOS names for it when it is not this one.
    Never a URL or a command."""
    from brain.xperfect import job_text
    try:
        fd = os.open(job_text(job, "access"), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return ""
            need, _, app = (f.read(80).decode("utf-8", "ignore").strip().splitlines() or [""])[0].partition(" ")
        if need in ("screen", "accessibility") and 0 < len(app) <= 40 and all(c.isalnum() or c in " -" for c in app):
            return f"{need} {app}"
        return need if need in ACCESS else ""
    except (OSError, UnicodeError):
        return ""


def setup_step(job: dict) -> tuple[str, str]:
    route = (job.get("fallback") or "").split(",")[-1] or job.get("harness") or ""
    app = {"claude-code": "Claude", "codex-cli": "ChatGPT"}.get(route.partition("@")[0])
    step, _, asked = (job.get("requirement") or "").partition(" ")
    if step not in ACCESS:
        return "", ""
    if step in ("screen", "accessibility"):
        # macOS gives a Worker's shell the access of the app that started it, never that of the plan's own app. A tool
        # with an app of its own (ChatGPT Computer Use) is refused under that name: the Worker passes it on.
        app = asked or "Viventium AI"
    source = "workers" if not app and step in ("browser", "desktop") else step
    return ACCESS[step].format(app=app or "the app"), source


def filter_advice(ai: str, apps: str) -> str:
    advice = f" may block {ai}, so allow Viventium AI there and try again."
    if len(apps + advice) > 90:
        advice = f" may block {ai}, so allow Viventium AI and retry."
    if len(apps + advice) > 90:
        apps = apps.partition(" or ")[0]
    if len(apps + advice) > 90:
        apps = apps[:89 - len(advice)] + "…"
    return apps + advice


def setup_result(name: str, result: dict, *, approved: bool, enabled: bool) -> dict:
    from core import accounts
    issues = {**ISSUES, **accounts.ADVICE}
    chat = result.get("chat") or ""
    if chat.startswith("filter:"):
        from settings.service import sign_in_name
        issues[chat] = filter_advice(sign_in_name(name), chat.removeprefix("filter:"))
    failure = result.get("jobs")
    if failure in accounts.SIGN_IN:
        issues[failure] = "Sign in again to let this account do jobs."
    elif failure in accounts.LIMITED:
        issues[failure] = "This account reached its limit for jobs, so check your plan’s usage."
    elif failure in accounts.REFUSED:
        issues[failure] = "This account can’t do that job, so check its permissions."
    elif failure == "provider_request_rejected":
        issues[failure] = "The AI declined the job, so save a report from Help."
    chat = result.get("chat")
    if chat in accounts.SIGN_IN | accounts.LIMITED | accounts.REFUSED:
        chat = accounts.kind(chat)
    issue = next((value for value in (chat, failure) if value in issues), "")
    if issue == "chat" and failure in issues and failure not in ("jobs", "disabled"):
        issue = failure
    if not enabled and not issue:
        issue = "off"
    elif not approved and not issue:
        issue = "approval"
    done = not issue and all(result.get(k) == "answered" for k in ("chat", "jobs"))
    return {"what": name, "done": done, "sentence": "Chat and jobs answered." if done else issues.get(issue, ""),
            "action": {"disabled": "accounts", "off": "workers", "approval": "approve", "": ""}.get(issue, "retry")}


async def ask_plan(name: str, part: str, harness: str, option: dict) -> str:
    """One direct chat turn or one background turn on the named plan. No backup."""
    import asyncio
    from core import accounts, facts, helpers
    from settings import probe, runtime, service
    job_failures = accounts.PROGRAM | accounts.SIGN_IN | accounts.LIMITED | accounts.REFUSED | {"provider_request_rejected", "permission_denied"}
    route = harness
    harness, _, account = route.partition("@")
    started = time.perf_counter()
    connection = {}
    word = probe.WORD
    engine_log = runtime.LOGS / "xperfect.log"  # vx xp_up writes it on each start.
    before = service._revision(engine_log) if part == "jobs" else None
    try:
        if part == "chat" and name == "claude":
            # The conversational client is allowed to switch accounts on refusal. This check is not.
            def allowed():
                return route not in (*helpers._turned_off(), *service.removed())

            try:
                text = await helpers._claude_signed(option["env"]["QUEEN_MODEL"], [{"role": "user", "content": word}],
                                                    8, 25, False, False, option.get("effort"), account, allowed=allowed)
            except Exception as error:
                if not allowed():
                    return ""
                if isinstance(error, helpers.Unavailable) and error.why == "unconfirmed":
                    return "connected"
                raise
            if not allowed():
                return ""
            return "answered" if text.strip() else part
        if part == "chat":
            from contextlib import nullcontext
            from brain.queen import _mind
            from core import chatgpt_authorization as auth
            row = option["env"]
            mind = _mind(row["QUEEN"], row["QUEEN_MODEL"], option.get("effort"), row.get("QUEEN_URL"))
            admission = (auth.use(auth.capture(auth.Purpose.FIRST_LOOK, attended=probe.live_setup()))
                         if name == "chatgpt_mind" else nullcontext())
            token = facts.setup_connection.set(connection)
            try:
                with admission:
                    await asyncio.wait_for(probe.ask(mind, 25), timeout=27)
            finally:
                facts.setup_connection.reset(token)
                await mind.aclose()
        else:
            from brain.xperfect import PlaceBusy, XPerfect

            try:
                engine = XPerfect()
            except FileNotFoundError:
                return ""  # The engine has not started yet.
            try:
                if engine.gone():
                    return ""
                result = await engine.think("Setup", word, harness, account=account, wait=30, attended=True,
                                            started=lambda _: probe.live_setup() and plan_on(name, route))
                if result.get("failure_class") == "gave_way":
                    return ""  # No request went out.
                if result["state"] != "completed" or not result.get("output_text", "").strip():
                    failure = result.get("failure_class")
                    if isinstance(failure, str) and failure in job_failures:
                        return failure
                    return network_issue("", failure) or part
            except PlaceBusy:
                return ""  # The service answered, but there was no room for the check.
            finally:
                await engine.http.aclose()
        return "answered"
    except Exception as error:
        if part == "jobs":
            if isinstance(error, PermissionError):
                return "permission_denied"
            if (failure := getattr(error, "failure_class", None)) and isinstance(failure, str) and failure in job_failures:
                return failure
        if part == "chat":
            native = facts.native_error(error)
            # A plan can map a lost connection to a local 503 or 504. Only the server's status counts.
            status = getattr(error, "status_code", None)
            if connection and not native and not hasattr(error, "plan_state") and isinstance(status, int) and status >= 100:
                native = {"http": status}
            detail = accounts.refusal_of(error)
            if native:
                facts.fact("refusal", step="setup", who=harness if name == "claude" or option.get("via") == "codex" else name,
                           account="added" if account else "own", position=facts.position(harness, account) if name == "claude" else None,
                           model=facts.model(option["env"]["QUEEN_MODEL"]), **detail, **native)
            reason = getattr(error, "report_reason", None) or accounts.advice_reason(detail, native)
            if reason in accounts.ADVICE:
                return reason
            # A retry can get a real answer after an earlier socket failed. The answer wins.
            if connection and native:
                return accounts.failure_of(native.get("http"), subscription=True) or part
        if connection:
            return network_issue(**connection, started=started) or part
        reason, code = facts.why(error)
        if part == "jobs" and reason != "certificate_failed":
            if reason in ("cut", "unreachable") and (service._revision(engine_log) != before or runtime.alive(runtime.LOGS / "up.lock/pid")):
                return ""  # The restart dropped the connection. A run that returned a verdict still counts.
            return part  # No provider destination on a local engine exception.
        # A separate direct connection is no evidence about a proxy or an unknown destination.
        cause = error
        for _ in range(12):
            if not cause or getattr(cause, "ways", None):
                break
            cause = cause.__cause__ or cause.__context__
        ways = getattr(cause, "ways", None)
        request = getattr(cause, "_request", None)
        host = getattr(getattr(request, "url", None), "host", "")
        direct = bool(ways and not any(proxy for proxy, _, _ in ways))
        expected = PLAN_HOST[name]
        if part == "chat" and expected:
            reply = getattr(error, "response", None)
            if getattr(reply, "status_code", None) in (403, 451):
                if product := facts.denied("https://" + expected, reply.status_code, reply.headers):
                    return product
            elif name == "claude" and getattr(error, "why", None) == "forbidden":
                facts.denied("https://" + expected, 403, {})
        if part == "chat" and (failure := helpers.FOUND.get(getattr(error, "why", None)) or accounts.failure_of(native.get("http"))):
            return failure
        if name == "chatgpt_mind":
            from urllib.parse import urlsplit
            from core.chatgpt_sign_in import API
            expected = urlsplit(API).hostname
        elif name == "claude" and reason != "certificate_failed":
            # Its own program names no destination, and its silence alone says nothing of the line. Without a proxy, look at it here.
            from urllib.request import getproxies, proxy_bypass
            host, direct = expected, not getproxies().get("https") or bool(proxy_bypass(expected))
        return network_issue(host if host == expected else "", reason, direct=direct, verify_code=code, started=started) or part


def plan_on(name, route, env=None, *, joining=False):
    """The saved list can change between drawing the row and dispatching a Worker."""
    from settings import minds, service, store
    env = os.environ if env is None else env
    harness = route.partition("@")[0]
    marks = service._worker_marks(store.remembered())
    if not minds.on(name, env) or route in (*service.turned_off(), *service.removed()):
        return False
    if any(harness in marks[key] for key in ("out", "before", "unsure")):
        return False
    if marks["chosen"]:
        return harness in (marks["on"] or service._listed(env)) or harness in marks["joined"]
    # Setup can still add a new sign-in to its own list. A job must wait until it is on the list.
    if (not joining and env.get("WORKERS_LISTED_ONLY") == "1") or env.get("PROFILE") and service._workers_by_hand(env["PROFILE"]):
        return harness in service._listed(env)
    return True


def _checked(path):
    from settings import store
    try:
        result = json.loads(store.read(path))
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def retry_check(route: str, *, new=False) -> None:
    """Keep a successful half. A retry belongs to this plan alone."""
    from settings import runtime, store
    product = {"claude-code": "anthropic", "chatgpt_mind": "openai", "codex-cli": "openai",
               "grok_mind": "xai"}.get(route)
    if not product:
        return
    stamp = runtime.LOGS / ("setup-check-" + product)
    result = {k: v for k, v in _checked(stamp).items() if isinstance(v, dict) and v.get("answer") == "answered"}
    if new:
        # A program approval does not change an independent browser sign-in.
        result = {k: v for k, v in result.items() if route == "codex-cli" and k == "chat:chatgpt_mind"}
    store.write(stamp, json.dumps(result))
    if new and product != "xai":
        (runtime.LOGS / (".setup-browser-" + product)).touch()
    (runtime.LOGS / ".setup-look").touch()


def _check_account(name, harness):
    """Only Setup skips accounts still shown refused after their rest ends."""
    from core import accounts
    from settings import service
    known = accounts.states()
    tried = frozenset(r for r in accounts.sign_ins(harness) if accounts.refusal_for_routing(r, known) in ("refused", "sign_in"))
    return service.account_of(name, tried)


def account_checks(rows: list[dict], env=None) -> None:
    """Read the same evidence in Settings, without sending requests or changing it."""
    from settings import models, minds, service
    env = os.environ if env is None else env
    for row in rows:
        name = row.get("connect")
        if name not in PLAN_HOST:
            continue
        row.pop("setupCheck", None)
        plan = row["plan"]
        chat = row.get("mind", plan)
        own = chat.get("on") and chat.get("use") and not chat.get("checking")
        if not own and name != "claude":
            continue
        harness = service.PLAN_HARNESS[plan["id"]]
        option = models.chosen_mind(minds.MIND_OF[harness], env)
        usable = chat.get("state") in (None, "", "connected", "up")
        if option and chat.get("models") is not None:
            usable &= option["env"]["QUEEN_MODEL"] in chat["models"]
        added = name == "claude" and _check_account(name, harness) != harness
        copy = dict(id=row["id"], connect=name, plan=plan["id"], signedIn=bool(own), carriesMind=usable or added,
                    via=chat.get("transport"), _registration=chat.get("account"))
        approved = plan.get("on") and not plan.get("checking")
        setup_checks([copy, dict(id="codex", signedIn=approved, disabled=not plan["use"])], env, view=True)
        check = copy.get("setupCheck")
        if not check:
            continue
        if own and not added and (not plan["use"] or plan["removed"] or plan.get("state") not in (None, "", "connected", "up")):
            check["done"] = False
            if not check["action"]:
                check["sentence"] = ""
        row["setupCheck"] = check


def setup_checks(rows: list, env: dict, *, run=False, view=False, registrations=None) -> None:
    """One receipt per route and model. A passive look never owns a check."""
    import asyncio
    from core import accounts, facts
    from settings import catalog, minds, models, probe, runtime, service, store
    by_id = {r["id"]: r for r in rows}
    live = not view and not (runtime.BENCH or runtime.OFFLINE) and os.environ.get("VX_RUNTIME") == "live"
    active = live and env.get("WORKERS") == "signed-in"
    off = {*service.turned_off(), *service.removed()}
    states = accounts.states()
    reply = states.get("mind_last") or {}
    start = runtime.LOGS / "mind-answer"
    began = service._revision(runtime.LOGS / ".first-conversation-pending")
    # A sign-out while the greeting or direct check is in flight invalidates its answer.
    asked = 0
    if began:
        asked = max(began[-1], (service._revision(runtime.LOGS / "first-greeting.how") or [0])[-1],
                    (service._revision(runtime.LOGS / ".setup-asking") or [0])[-1])
    opened = service._revision(start) if began else []
    first = store.read(start).splitlines() if opened and opened[-1] >= asked else []
    for row in rows:
        name = row.get("connect")
        if name not in PLAN_HOST:
            continue
        row.pop("setupCheck", None)
        plan = row["plan"]
        harness = service.PLAN_HARNESS[plan]
        stamp = runtime.LOGS / ("setup-check-" + row["id"])
        added = service._added_on(harness, off)
        own = row.get("signedIn") and not any(row.get(k) for k in ("disabled", "checking", "unsure", "signingIn"))
        if not own and not (name == "claude" and added):
            if row.get("checking") or row.get("unsure"):
                continue
            if live:
                # Keep the sign-out time so the next sign-in cannot reuse this start's answer.
                if _checked(stamp) or (asked and asked > (service._revision(stamp) or [0])[-1]):
                    store.write(stamp, "{}")
                if row.get("disabled"):
                    (runtime.LOGS / (".setup-browser-" + row["id"])).unlink(missing_ok=True)
            continue
        option = models.chosen_mind(minds.MIND_OF[harness], env)
        if not option or not row.get("carriesMind"):
            continue
        codex = by_id.get("codex", {})
        approved = plan != "codex" or bool(codex.get("signedIn") and not any(codex.get(k) for k in ("disabled", "signingIn", "checking", "unsure")))
        routes = ([harness] if own else []) + added
        enabled = env.get("WORKERS", "signed-in") == "signed-in" and any(plan_on(name, route, env, joining=True) for route in routes)

        revision = service._revision(stamp)
        previous = _checked(stamp)
        saved, result, pending, failed_at = {}, {}, False, 0
        model = option["env"]["QUEEN_MODEL"]
        if name == "claude":
            level = env.get("QUEEN_EFFORT")
            if env.get("QUEEN") == "claude_plan" or level in option.get("efforts", ()):
                option = {**option, "effort": level or "low"}
        worker_model = env.get("WORKER_MODEL_" + catalog.HARNESS_ENV[harness]) or models.workers().get(harness)
        selected = _check_account(name, harness) if name == "claude" else harness
        registration = (registrations or {}).get(row["id"], row.get("_registration"))
        if name == "grok_mind" and not registration and (live or view) and not (runtime.OFFLINE or runtime.BENCH):
            from core import grok_sign_in
            registration = grok_sign_in._generation()
        for route in routes:
            account = route.partition("@")[2]
            if route in off and name == "claude":
                continue
            if account and name != "claude" and not plan_on(name, route, env):
                continue
            # Reuse the same short local identity Settings uses to distinguish duplicate sign-ins.
            who = runtime.signed_in_as(plan, account) if run or view or (began and not account) else (
                runtime._kept(runtime._identities()).get(f"{plan}:{account or 'own'}") or {}).get("who", "")
            for part in ("chat", "jobs"):
                if part == "chat" and route != selected:
                    if name == "claude" and (receipt := previous.get("chat:" + route)):
                        saved["chat:" + route] = receipt
                    continue
                if part == "jobs" and (not plan_on(name, route, env) or not account and not approved):
                    continue
                target = route if part == "jobs" or name == "claude" else name
                program = account or name == "claude" or plan == "codex" and (part == "jobs" or row.get("via") == "codex")
                identity = who if program else registration
                key = part + ":" + target
                scope = [target, identity or "", model if part == "chat" else worker_model]
                if part == "chat" and name == "claude":
                    scope.append(option.get("effort"))
                last = states.get(accounts.route(target)) or {}
                seen = previous.get(key) or {}
                if seen.get("for") != scope or (last.get("seen") or 0) > seen.get("at", 0):
                    seen = {}
                answer = seen.get("answer", "")
                if not identity and answer == "answered":
                    answer = ""
                # Keep the last sign-in seen before the first check. This is not an answer.
                if began and not view and part == "chat" and not account:
                    # Keep job receipts until the active check can compare their own sign-in.
                    if not run:
                        saved.update((k, v) for k, v in previous.items() if k.startswith("jobs:"))
                    saved["opening"] = scope
                answered = 0
                if part == "jobs" and identity and answer == "jobs" and seen.get("at"):
                    at = (states.get("job_answers") or {}).get(route, 0)
                    if at > seen["at"]:
                        answered = at
                # A direct answer proves chat, never jobs or another account on the same program.
                if part == "chat" and identity and not account and not (name == "claude" and added):
                    provider = minds.MIND_OF[harness]
                    if ((run or active and seen) and first == ["answered", env.get("PROFILE"), "", provider, model]
                            and previous.get("opening") == scope
                            and revision and asked > revision[-1] and asked / 1e9 > (last.get("seen") or 0)):
                        answered = opened[-1] / 1e9
                    elif seen and answer != "answered":
                        profile = env.get("PROFILE")
                        reply_key = f"{profile}:{provider}:{model}"
                        if name == "claude":
                            reply_key += ":" + (option.get("effort") or "low")
                        at = (states.get("mind_answers") or {}).get(reply_key)
                        # Older replies named only the product. Grok's key and plan share that name.
                        if (at is None and provider != "xai_plan" and reply.get("profile") == profile
                                and reply.get("provider") == accounts.PLAN_NAMES[provider].removesuffix(" plan")
                                and reply.get("model") == model
                                and (name != "claude" or reply.get("effort") == (option.get("effort") or "low"))):
                            at = reply.get("seen")
                        if at and at > seen.get("at", 0):
                            answered = at
                if answered:
                    answer = "answered"
                elif not seen and active and run and probe.live_setup() and minds.on(name, env):
                    if part == "jobs" and not account and plan == "codex" and row.get("via") != "codex" and not runtime.codex_on_a_plan():
                        approved = False
                        continue
                    if part == "chat" or not (runtime.LOGS / "workers-down").exists() and plan_on(name, route):
                        token = facts.step.set("setup")
                        started = time.monotonic()
                        try:
                            answer = asyncio.run(ask_plan(name, part, route, {**option, "via": row.get("via")}))
                        finally:
                            facts.step.reset(token)
                        facts.fact("check", who=harness if program or part == "jobs" else name, account="added" if account else "own", step=part,
                                   position=facts.position(harness, account) if program or part == "jobs" else None,
                                   model=facts.model(scope[2]), outcome=answer.partition(":")[0], ms=round(1000 * (time.monotonic() - started)))
                        if service._revision(stamp) != revision:
                            break
                if answer and (answered or not seen):
                    seen = {"for": scope, "at": answered or time.time()}
                    # Remember the attempt and any problem. An unnamed success proves only this look.
                    if answer != "connected" and (identity or answer != "answered"):
                        seen["answer"] = answer
                if seen:
                    saved[key] = seen
                elif active:
                    pending = True
                if result.get(part) in (None, "answered"):
                    result[part] = answer
                    if answer and answer != "answered":
                        failed_at = max(failed_at, seen.get("at", 0))
            if service._revision(stamp) != revision:
                result, pending = {}, True
                break
        if plan == "codex" and (codex.get("disabled") or harness in off):
            result["jobs"] = "disabled"
        if live and (run or "opening" in saved) and saved != previous and service._revision(stamp) == revision:
            store.write(stamp, json.dumps(saved))
        if result.get("chat") == "answered":
            row.pop("chatIssue", None)
        check = setup_result(name, result, approved=approved, enabled=enabled)
        if view and check["action"] in ("workers", "approve") and not any(result.values()) and not service._in_setup():
            continue
        if view and check["action"] == "retry" and failed_at:
            check["failed_at"] = failed_at
        row["setupCheck"] = check
        if run and check["done"] and saved != previous:
            facts.fact("stage", part="Ready", who=harness)
        if active:
            offer = runtime.LOGS / (".setup-browser-" + row["id"])
            check["browser"] = own and name in ("claude", "chatgpt_mind") and harness not in off and (service._in_setup() or offer.exists())
            if pending or enabled and approved and "jobs" not in result:
                check["pending"] = True


def job_problem() -> str:
    """Only a known failure of the last start, never a download's own text."""
    logs = state.logs()
    try:
        reason = (logs / "workers-problem").read_text().strip()
        if reason in JOB_PROBLEMS:
            return reason
    except (OSError, UnicodeError):
        pass
    return "start" if (logs / "workers-down").exists() else ""


def job_inputs(sign_ins) -> tuple:
    """Changes that can open or close a route, including an added account."""
    from brain import coordinator
    from core import accounts
    saved = coordinator.setting_all()
    workers = saved.get("workers") if isinstance(saved.get("workers"), dict) else {}
    try:
        approved = (state.logs() / ".jobs-ready").stat().st_mtime_ns
    except OSError:
        approved = 0
    return (approved, tuple(sign_ins), tuple(saved.get("accounts_off") or ()), tuple(saved.get("accounts_removed") or ()),
            *(tuple(workers.get(k) or ()) for k in ("on", "joined", "out")), accounts.states().get("added"))


def job_step(job: dict) -> tuple[str, str]:
    """The current step and its page destination. Never load the conversation agent to read a card."""
    if (step := setup_step(job))[0]:
        return step
    if job.get("state") == "unreachable":
        return job_wait(job), ""
    from brain import coordinator, xperfect
    from core import accounts
    if refusal := coordinator.refusal_step(job):
        return refusal
    saved = coordinator.setting_all()
    workers = xperfect.harnesses()
    chat = (os.environ.get("QUEEN"), os.environ.get("CALL_QUEEN"), *getattr(sys.modules.get("brain.queen"), "NEXT", ()))
    off = saved.get("accounts_off") or []
    removed = saved.get("accounts_removed") or []
    choices = saved.get("workers")
    text, source = "Connect an AI in Accounts to start this job.", "connect"
    if "codex-cli" not in removed:
        if "codex-cli" in off:
            text, source = "Turn on ChatGPT in Accounts to start this job.", "accounts"
        elif isinstance(choices, dict) and "codex-cli" in (choices.get("out") or []):
            text, source = "Turn on ChatGPT for jobs in Brain.", "workers"
        elif "codex-cli" in workers and "chatgpt_plan" in chat:
            text, source = job_approval("claude-code" in workers and accounts.program_out("claude-code")), "accounts"
    if source == "connect":
        for route in off:
            name = {"claude-code": "Claude", "grok-build": "Grok", "codex-cli": "ChatGPT"}.get(route.partition("@")[0])
            if name and route not in removed:
                text, source = f"Turn on {name} in Accounts to start this job.", "accounts-" + route.partition("@")[0]
                break
    return text, source if job.get("channel", "typed") == "typed" else ""


def job_approval(silent: bool) -> str:
    if silent:
        return "Claude didn't answer, so approve ChatGPT for jobs in Accounts."
    return "Approve ChatGPT for jobs in Accounts to start this job."


def job_wait(job: dict) -> str:
    if problem := job_problem():
        return JOB_PROBLEMS[problem]
    return "It starts by itself as soon as it is ready."


def errors(logs: Path, now: float | None = None) -> Counter:
    """Counts from the last 24 hourly buckets in the optional-write record."""
    try:
        buckets = state.recent_optional_failures(logs / state.OPTIONAL_FAILURES_FILE,
                                                int((time.time() if now is None else now) // 3600))
    except OSError:
        return Counter()
    found = Counter()
    for counts in buckets.values():
        found.update(counts)
    return found


def pressure() -> int:
    """macOS's own verdict on memory this minute: 1 normal, 2 short, 4 critical. (How much has been pushed to
    disk says nothing by itself: it stays high long after a squeeze has passed. 16 GB there, level 1.)"""
    try:
        return int(subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True, text=True, timeout=5).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 1


def memory_gb() -> float:
    try:
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout) / 2**30
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0.0


def report(facts: dict) -> tuple[list[str], list[str]]:
    """The lines to say, and the things that need the owner (empty: nothing is wrong).

    facts: profile, missing [part names], stopped, ready_code, ready_text, autostart, local_models, telegram,
    free_gb, memory_gb, pressure, keeper (ok | blocked | silent), reminders, clock_running, last_backup (datetime or None),
    errors (as errors() returns)."""
    lines, wrong = [], []

    def say(ok: bool, good: str, bad: str = "", fix: str = "") -> None:
        lines.append(("  ok   " if ok else "  !!   ") + (good if ok else bad))
        if not ok:
            if fix:
                lines.append("         " + fix)
            wrong.append(bad)

    name = str(facts.get("profile") or "").capitalize() or "Viventium AI"
    missing = facts.get("missing") or []
    # (vx keep look: the parts gone, then "held:" and the ones whose port another program holds, so they cannot start)
    held = missing[missing.index("held:") + 1:] if "held:" in missing else []
    missing = missing[:missing.index("held:")] if "held:" in missing else missing
    if facts.get("stopped"):
        lines.append("  --   Viventium AI is stopped, because you stopped it. Start it: ./vx up")
    else:
        parts = ", ".join(PARTS.get(m, m) for m in missing)
        say(not missing, f"Running: everything {name} needs is up.", f"Not running: {parts}.",
            "Start it: ./vx up   (with \"Start when this Mac starts\" on, it comes back by itself within two minutes)")
        if problem := facts.get("job_problem"):
            lines.append("         " + JOB_PROBLEMS[problem])
        if held:
            say(False, "", f"Cannot start: another program holds the port of {', '.join(PARTS.get(m, m) for m in held)}.",
                "Quit that program (./vx status names the port), then ./vx up.")
    ready = (facts.get("ready_text") or "").strip()
    say(facts.get("ready_code", 0) == 0, f"Can start: {name} has what it needs on this Mac.",
        "Cannot start as it is set: " + (ready.splitlines()[-1] if ready else "it did not say why."),
        "\n         ".join(ready.splitlines()[:-1]))
    free = facts.get("free_gb", 0.0)
    say(free >= LOW_DISK_GB, f"Disk: {free:.0f} GB free.",
        f"Disk: only {free:.0f} GB free." + (" The Workers refuse new work under about 4 GB." if free < NO_WORK_DISK_GB else ""),
        "Free some space (a full disk can break things).")
    have = facts.get("memory_gb", 0.0)
    need = facts.get("resources") or resources.requirements(str(facts.get("profile") or "local"))
    say(have >= need.memory_gb, f"Memory: {have:.0f} GB; this profile needs {need.memory_gb}.",
        f"Memory: this Mac has {have:.0f} GB and this profile needs {need.memory_gb}.", resources.recovery(have))
    say(facts.get("pressure", 1) < 2, "Memory right now: not under pressure.",
        "Memory right now: macOS says this Mac is " + ("critically " if facts.get("pressure", 1) >= 4 else "") + "short. Viventium AI will be slow.",
        "Close other heavy programs.")
    if facts.get("autostart"):
        keeper = facts.get("keeper", "ok")  # what the keeper last wrote: let in, held back, or nothing for a while
        if keeper == "blocked":
            say(False, "", "Starting with this Mac: on, but macOS is holding it back, so nothing starts by itself.",
                "System Settings › Privacy & Security › Files and Folders: allow Viventium AI (macOS asks once).")
        elif keeper == "waits":  # (set by her first start; macOS reads it at login: ./vx open_at_login)
            say(True, "Starting with this Mac: on, from your next login.", "", "")
        else:
            say(keeper == "ok", "Starting with this Mac: on, and macOS lets it.",
                "Starting with this Mac: on, but its keeper has not been heard from (it looks every two minutes).",
                "Quit Viventium AI and open it again, or: ./vx autostart on")
    else:
        lines.append("  --   Starting with this Mac: off. (Settings › This Mac turns it on.)")
    count = facts.get("reminders", 0)
    if count and not facts.get("stopped"):
        who = "Telegram" if facts.get("telegram") else "this Mac's clock"
        say(bool(facts.get("clock_running")), f"Reminders: {count} set; {who} will say them when they come.",
            f"Reminders: {count} set, but nothing is watching the time.", "./vx up brings the clock back.")
    else:
        lines.append(f"  --   Reminders: {count} set." if count else "  --   Reminders: none set.")
    last = facts.get("last_backup")
    if last is None:
        lines.append("  --   Backups: none yet. Make one: ./vx backup")
    else:
        days = (dt.datetime.now() - last).days
        lines.append(f"  --   Backups: the last one is from {'today' if days == 0 else f'{days} day(s) ago'}. Another: ./vx backup")
    lines.extend((facts.get("source") or "").splitlines())
    found = facts.get("errors") or Counter()
    if found:
        lines.append(f"  --   Optional writes: {sum(found.values())} failure(s) in the last day.")
        for kind, count in found.most_common():
            lines.append(f"         {count} × {state.OPTIONAL_FAILURES[kind]}.")
    else:
        lines.append("  ok   Optional write failures in the last day: none.")
    return lines, wrong


# -- After a restore: what this Mac still lacks (keys, sign-ins, a bot, a paired phone never travel in a backup) --

KEY_NAMES = {"ASSEMBLYAI_API_KEY": "AssemblyAI", "XAI_API_KEY": "SpaceXSI", "OPENAI_API_KEY": "OpenAI", "ANTHROPIC_API_KEY": "Anthropic"}
# Each native status command is read by its exit contract. Grok models cannot prove a sign-in.
SIGN_INS = {"claude-code": ("Claude", ["claude", "auth", "status"]), "codex-cli": ("ChatGPT", ["codex", "login", "status"]),
            "grok-build": ("Grok", ["grok", "models"])}


def key_item(name: str, env: dict) -> str:
    """Where vx keeps a key in the Keychain (NAME_ITEM in a private profile file overrides): vx's key_item()."""
    provider = name.removesuffix("_API_KEY").lower()
    return env.get(f"{name}_ITEM") or f"viventium/{'x_ai' if provider == 'xai' else provider}_api_key"


def in_keychain(item: str) -> bool:
    """Whether the Keychain holds an item (its name asked; never its value)."""
    try:
        return subprocess.run(["security", "find-generic-password", "-s", item], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def signed_in(harness: str, run=subprocess.run) -> bool:
    """Whether the native status contract proves this harness is signed in. One without a sign-in status to tell (Grok) is not
    asked: its answer could only be no, and it was its list of models, thrown away (as settings/runtime.signed_in)."""
    if connection(harness, 0) != Connection.CONNECTED:
        return False
    name, command = SIGN_INS[harness]
    try:
        done = run(command, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return connection(harness, done.returncode) == Connection.CONNECTED


def reconnect(env: dict, has=in_keychain, signed=signed_in) -> list[str]:
    """What to connect again on this Mac for the profile just restored, in plain words, each with where to do it: the keys
    it uses, the sign-ins its Workers run on, its Telegram bot, a phone paired before. A backup never holds a key, a
    sign-in or a pairing; none when everything is here. has / signed: how the Keychain and a sign-in are asked."""
    keys = []
    if env.get("STT") == "assemblyai":
        keys.append("ASSEMBLYAI_API_KEY")
    if (env.get("TTS") == "xai" and not env.get("TTS_THROUGH")) or env.get("QUEEN") == "xai":
        keys.append("XAI_API_KEY")
    if env.get("QUEEN") in ("openai", "anthropic"):
        keys.append(f"{env['QUEEN'].upper()}_API_KEY")
    off = env.get("KEYS_OFF", "").split()
    lines = [f"Your {KEY_NAMES[k]} key: Settings, Accounts, Add key." for k in dict.fromkeys(keys)
             if k not in off and not env.get(k) and not has(key_item(k, env))]
    if "openrouter" in (env.get("TTS_THROUGH", ""), env.get("STT", "").removesuffix("_plan")) and not has(key_item("OPENROUTER_API_KEY", env)):
        lines.append("OpenRouter: Settings, Accounts, Connect.")
    from core.grok_sign_in import ITEM as GROK_ITEM, NEEDS as GROK
    grok_asked = env.get("QUEEN") == "xai_plan" and GROK not in off and not has(GROK_ITEM)
    if grok_asked:  # (her mind on your Grok subscription)
        lines.append("Your Grok sign-in for the conscious mind: Settings, Accounts, SpaceXSI, Sign in.")
    if env.get("WORKERS") == "signed-in":
        for harness in dict.fromkeys([env.get("WORKER_PROFILE", ""), *env.get("WORKER_FALLBACK", "").split(",")]):
            if harness == "grok-build":  # vx shares Light's sign-in with this Worker, never the CLI's model list
                if GROK not in off and not has(GROK_ITEM) and not grok_asked:
                    lines.append("Your Grok sign-in for the Workers: Settings, Accounts, SpaceXSI, Sign in.")
                    grok_asked = True
                continue
            if harness in SIGN_INS and not signed(harness):
                lines.append(f"Your {SIGN_INS[harness][0]} sign-in for the Workers: Settings, Accounts, Sign in.")
    if env.get("TELEGRAM", "on") != "off" and not has(env.get("TELEGRAM_TOKEN_ITEM") or "viventium-light/telegram_bot_token"):
        lines.append("Your Telegram bot, if you used one: ./vx telegram.")
    if env.get("VX_LAN_ORIGIN"):
        lines.append("Your phone, if you call from it: pair it again (Settings, Channels, Phone).")
    return lines


def gather(args) -> dict:
    logs = state.logs()
    try:  # (the keeper writes this each round, every two minutes: tools/menubar/main.swift)
        note = json.loads(Path(os.environ.get("VX_KEEPER_NOTE") or KEEPER_NOTE).read_text())
        keeper = "blocked" if note.get("blocked") else "ok" if time.time() - float(note.get("at", 0)) < KEEPER_QUIET else "silent"
    except (OSError, ValueError, TypeError):
        keeper = "silent"
    if getattr(args, "keeper_waits", False):
        keeper = "waits"
    try:
        from core import schedules
        reminders = len(schedules.upcoming())
    except (OSError, ValueError):
        reminders = 0
    kept = backup.backups()
    try:
        last = dt.datetime.fromisoformat(json.loads((kept[0] / backup.MANIFEST).read_text())["made"]) if kept else None
    except (OSError, ValueError, KeyError):
        last = None
    missing = args.missing.split()
    return {"profile": args.profile, "missing": missing, "stopped": args.stopped, "ready_code": args.ready_code,
            "ready_text": Path(args.ready_file).read_text() if args.ready_file and Path(args.ready_file).exists() else "",
            "resources": resources.requirements(args.profile or "local"),
            "autostart": args.autostart, "local_models": args.local_models, "telegram": args.telegram,
            "free_gb": shutil.disk_usage(Path.home()).free / 1e9, "memory_gb": memory_gb(), "pressure": pressure(),
            "keeper": keeper, "reminders": reminders,
            "clock_running": not ({"telegram", "clock"} & set(missing)), "last_backup": last,
            "errors": errors(logs), "job_problem": job_problem()}


def main(argv: list[str]) -> int:
    if argv[:1] == ["--reconnect"]:  # (./vx restore, after a restore: the profile it restored is in the environment)
        lines = reconnect(dict(os.environ))
        print("\nTo use everything again on this Mac:\n" + "\n".join(f"  - {line}" for line in lines) if lines
              else "\nNothing to connect again on this Mac.")
        return 0
    ask = argparse.ArgumentParser()
    ask.add_argument("--profile", default="")
    ask.add_argument("--missing", default="")
    ask.add_argument("--ready-code", type=int, default=0)
    ask.add_argument("--ready-file", default="")
    ask.add_argument("--source", default="")
    for flag in ("stopped", "autostart", "local-models", "telegram", "keeper-waits"):
        ask.add_argument(f"--{flag}", action="store_true")
    args = ask.parse_args(argv)
    lines, wrong = report({**gather(args), "source": args.source})
    print(f"Viventium AI, checked {dt.datetime.now():%A %H:%M}\n")
    print("\n".join(lines))
    print("\nNothing is wrong." if not wrong else f"\n{len(wrong)} thing(s) need you (marked !!).")
    return 0 if not wrong else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
