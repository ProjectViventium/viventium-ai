"""Local Codex app-server transport for an explicitly admitted Viventium conversation.

The CLI owns its sign-in. Only a new, ephemeral, dynamic-tool-only thread may
receive an application's history. A returned tool call belongs to the caller.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import fcntl
import hashlib
import json
import os
import socket
import tempfile
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import Context
from dataclasses import dataclass
from pathlib import Path
from weakref import WeakKeyDictionary

from core import facts, offered


class CodexPlanError(Exception):
    def __init__(self, state: str, reset: int = 0):
        self.state = state
        self.reset = reset
        super().__init__(state)


@dataclass(frozen=True)
class Text:
    delta: str
    item_id: str = ""


@dataclass(frozen=True)
class Draft:
    fields: dict[str, str]


@dataclass(frozen=True)
class Tool:
    call_id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cached_tokens: int


_BUNDLED = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex")
_OFF = ("shell_tool", "view_image", "computer_use", "multi_agent", "plugins", "apps", "hooks", "shell_snapshot")
_CONFIG = ('model_provider="openai"', 'approval_policy="never"', 'sandbox_mode="read-only"', 'web_search="disabled"',
           "mcp_servers={}", "analytics.enabled=false", "project_doc_max_bytes=0", 'history.persistence="none"',
           'chatgpt_base_url="https://chatgpt.com/backend-api/"')
_BOUND = 16 << 20


def _require(ok, state="unavailable"):
    if not ok:
        raise CodexPlanError(state)


def _environment(folder: str) -> dict:
    # No API key, endpoint, extra CLI flags or worker credentials. CODEX_HOME, where the person keeps the program's own
    # sign-in when they set it, passes: the program reads it there, as the sign-in check does (chatgpt_sign_in.codex_home),
    # so the account shown is the account that answers.
    allowed = ("HOME", "CODEX_HOME", "USER", "LOGNAME", "LANG", "PATH", "SHELL", "TMPDIR",
               "CODEX_CA_CERTIFICATE", "SSL_CERT_FILE")
    return {**{k: os.environ[k] for k in allowed if k in os.environ}, "CODEX_SQLITE_HOME": folder, "NO_COLOR": "1"}


async def _stop(child):
    if child.stdin:
        child.stdin.close()
    if child.returncode is None:
        try:
            await asyncio.wait_for(child.wait(), .25)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                child.terminate()
            try:
                await asyncio.wait_for(child.wait(), .4)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    child.kill()
                while await child.stdout.read(65536):
                    pass
                await child.wait()


async def _tool(path: str, folder: str) -> str:
    """0.179 introduced the isolation receipt. Check it again on the actual thread."""
    timed_out = False
    # The ChatGPT app's own copy, where it is installed for everyone or for this user alone (~/Applications).
    inside = (_BUNDLED, Path.home() / "Applications" / _BUNDLED.relative_to("/Applications")) \
        if _BUNDLED and _BUNDLED.is_relative_to("/Applications") else (_BUNDLED,)
    copies = {}
    for binary in (Path(path) if path else None, *inside):
        if binary and binary.is_absolute() and binary.is_file():
            copies.setdefault(binary.resolve(), binary)
    _require(copies, "not_installed")

    async def check(binary):
        nonlocal timed_out
        try:
            child = await asyncio.create_subprocess_exec(str(binary), "--version", cwd=folder, env=_environment(folder),
                                                         stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                         stderr=asyncio.subprocess.DEVNULL)
            try:
                version = (await asyncio.wait_for(child.stdout.readline(), 4)).decode().split()
                if len(version) == 2 and version[0] == "codex-cli" and await asyncio.wait_for(child.wait(), .5) == 0:
                    if tuple(map(int, version[1].split(".")[:2])) >= (0, 179):
                        return str(binary)
            finally:
                await _stop(child)
        except TimeoutError:
            timed_out = True
        except (OSError, ValueError):
            pass

    # An inspection may delay a good copy. Start the alternatives without ending its check.
    # _open bounds them all by the same deadline.
    choices = iter(copies.values())
    if len(copies) == 1:
        found = await check(next(choices))
        _require(found, "timeout" if timed_out else "incompatible")
        return found
    first = asyncio.create_task(check(next(choices)))
    tasks = [first]
    try:
        await asyncio.wait(tasks, timeout=2.8)
        if first.done() and first.result():
            return first.result()
        tasks.extend(asyncio.create_task(check(binary)) for binary in choices)
        for result in asyncio.as_completed(tasks):
            if found := await result:
                return found
        raise CodexPlanError("timeout" if timed_out else "incompatible")
    finally:
        for task in tasks:
            if not task.done() and not task.cancelling():  # A second cancellation interrupts _stop during shutdown.
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def _account(result, kept=None):
    """The name of who is signed in, their plan, and whether that is still whom kept (a name and its plan) was made of."""
    data = result.get("account")
    _require("account" in result)
    _require(data is not None, "workspace_unknown" if result.get("userId") or result.get("workspaceRouting") else "signed_out")
    _require(data.get("type") == "chatgpt" and result.get("requiresOpenaiAuth") is True, "not_subscription")
    # Never expose the CLI's address, user ID or workspace in logs, errors or status.
    who = result.get("userId") or data.get("email")
    scope = result.get("workspaceRouting") or {}
    workspace = scope.get("chatgptAccountId") or data.get("workspaceName")
    _require(not scope or scope.get("chatgptAccountId"), "workspace_unknown")
    _require(isinstance(who, str) and who.strip(), "identity_unavailable")
    plan = data.get("planType")
    _require(plan and plan != "unknown", "workspace_unknown")
    _require(isinstance(plan, str) and plan.isascii() and plan.replace("_", "").isalnum())

    def named(of):
        return hashlib.sha256(json.dumps([who, workspace, of], separators=(",", ":")).encode()).hexdigest()

    # A plan they changed is still theirs: named with the plan it was kept with, they are the one kept. With no workspace
    # known only the plan tells their own from a company's, so there it counts.
    same = bool(kept) and kept.get("identity") in (named(plan), named(kept.get("plan") if workspace else plan))
    return named(plan), plan, same


class _Client:
    def __init__(self, child, deadline):
        self.child = child
        self.empty = None
        self.committed = False
        self.threads = {}  # (a program made ready: each tool list it holds, and the thread opened with it)
        self.announced = set()
        self.deadline = deadline
        self.serial = 0
        self.pending = deque()
        self.thread = self.turn = ""
        self.version = ""  # (the program's own, as it names itself)
        self.home = None  # (where it keeps its own files, as it names it)
        self.keeping = None  # (its list being kept: offered.keep)
        self.listed = []  # (all it lists, once it was read to its end)
        self.signed_in = None  # (its answer about who is signed in, as offered.had compares it)
        self.identity = ""
        self.same = False
        self.allowance_read = False  # (it named how much of the plan is used: a limit not read looks like none)

    async def send(self, method, params, *, request=True):
        self.serial += 1
        data = {"method": method, "params": params}
        if request:
            data["id"] = self.serial
        packet = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        _require(len(packet) < _BOUND, "input_too_large")
        if self.empty and method in ("thread/inject_items", "turn/start"):
            _require(self.empty.valid())  # Last check after serialization, immediately before writing.
        self.child.stdin.write(packet + b"\n")
        if method == "turn/start":  # Once written, even a broken pipe during drain cannot justify a replay.
            self.empty, self.committed = None, True
        async with asyncio.timeout_at(self.deadline):
            await self.child.stdin.drain()
        return self.serial

    async def read(self):
        async with asyncio.timeout_at(self.deadline):
            line = await self.child.stdout.readline()
        _require(line)
        item = json.loads(line)
        _require(isinstance(item, dict))
        method = item.get("method")
        if self.empty and method:
            # Each thread/start receipt can precede its matching notification.
            if method == "thread/started" and (opened := item["params"]["thread"]["id"]) in self.threads.values() \
                    and opened not in self.announced:
                self.announced.add(opened)
                return await self.read()
            raise CodexPlanError("unavailable")
        if method == "account/updated" and self.identity:
            # The provider announces initial routing even for an unchanged owner.
            _require((item.get("params") or {}).get("reason") == "workspaceRoutingReady", "account_changed")
        if method in ("model/rerouted", "thread/compacted"):
            raise CodexPlanError("model_unavailable" if method == "model/rerouted" else "context_changed")
        if method and "id" in item and method != "item/tool/call":
            raise CodexPlanError("permission_denied")
        return item

    async def call(self, method, params, state="unavailable"):
        return await self.result(await self.send(method, params), state)

    async def result(self, seq, state="unavailable"):
        while True:
            packet = await self.read()
            if "method" not in packet:
                _require(packet.get("id") == seq and isinstance(packet.get("result"), dict), state)
                return packet["result"]
            if packet["method"] == "thread/started":
                self.announced.add(packet["params"]["thread"]["id"])
            if packet["method"] == "turn/started":
                value = packet.get("params", {})
                if value.get("threadId") == self.thread:
                    self.turn = value["turn"]["id"]
            if packet["method"].startswith(("item/", "turn/", "thread/tokenUsage/")) or packet["method"] == "error":
                _require(len(self.pending) < 1024)
                self.pending.append(packet)

    async def require_file(self):
        config = await self.call("config/read", {"includeLayers": False})
        _require(config["config"].get("cli_auth_credentials_store") == "file")

    async def account(self, kept=None, *, other=False):
        """Who is signed in now: the one kept, or refused (other: only told, as self.same)."""
        result = await self.call("account/read", {"refreshToken": False}, "workspace_unknown")
        self.identity, plan, self.same = _account(result, kept)
        self.signed_in = result["account"]
        from core import accounts
        safe = accounts.refusal(version=self.version, plan=plan)
        facts.changed("program", "codex", who="codex", account="own", source=getattr(self, "source", None),
                      program_version=safe["program_version"], plan_kind=safe["plan_kind"])
        _require(self.same or other, "account_changed")
        return plan

    async def limit(self):
        """Only read the selected provider's allowance. Never spend credits or consume a reset."""
        try:
            async with asyncio.timeout(1.5):
                result = await self.call("account/rateLimits/read", {"threadId": self.thread}, "no_usage")
        except TimeoutError:
            return None
        except CodexPlanError as error:
            if error.state == "no_usage":
                return None
            raise
        limits = result.get("rateLimits")
        groups = result.get("rateLimitsByLimitId")
        if isinstance(groups, dict):
            # The map keys can be private. Number the additional groups, and leave admission to the selected limit.
            for position, group in enumerate(groups.values(), 2):
                if not isinstance(group, dict) or group == limits:
                    continue
                for name in ("primary", "secondary"):
                    facts.window("chatgpt_plan", group.get(name), name=name, position=position)
        if not isinstance(limits, dict):
            return None
        now = time.time()
        exhausted = []
        for key in ("primary", "secondary"):
            window = limits.get(key)
            if not isinstance(window, dict):
                continue
            facts.window("chatgpt_plan", window, name=key)
            used, reset = window.get("usedPercent"), window.get("resetsAt")
            self.allowance_read |= type(used) in (int, float)
            if type(used) in (int, float) and used >= 100:
                if type(reset) is int and 0 < reset <= now:
                    continue
                exhausted.append(reset if type(reset) is int and now < reset < 253402300800 else 0)
        if exhausted or limits.get("rateLimitReachedType"):
            return max(exhausted, default=0)
        return None

    async def models(self, model, effort):
        """This model, where the program offers it at this effort; asked for none ("": may this plan carry a chat at all?),
        every one it does, first the one it puts first for this person."""
        cursor, listed = None, []
        for _ in range(16):
            page = await self.call("model/list", {"modelProvider": "openai", "includeHidden": True, "limit": 100,
                                                 **({"cursor": cursor} if cursor else {})})
            listed += page["data"]
            if not page.get("nextCursor"):  # (its whole list, asked for anyway: it is the one Settings offers)
                self.keeping, self.listed = offered.keep("codex-cli", listed, self.version, self.home), listed
            for item in page["data"]:
                if item.get("hidden") or not isinstance(item.get("model"), str):
                    continue
                if item["model"] == model:
                    _require(any(e.get("reasoningEffort") == effort for e in item["supportedReasoningEfforts"]),
                             "effort_unavailable")
                    _require("text" in item.get("inputModalities", ["text"]), "model_unavailable")
                    return [model]
            cursor = page.get("nextCursor")
            if not cursor:
                break
        fit = [] if model else [item for item in listed if not item.get("hidden") and isinstance(item.get("model"), str)
                                and any(e.get("reasoningEffort") == effort for e in item.get("supportedReasoningEfforts") or ())
                                and "text" in item.get("inputModalities", ["text"])]
        _require(fit, "model_unavailable")
        return [item["model"] for item in sorted(fit, key=lambda item: item.get("isDefault") is not True)]

    async def answering(self, model, effort):
        """The model and level this turn is asked of: the chosen one. Where the program took it back (this sign-in's whole
        list, read now, lacks it, and it named it here before), the one it puts first; the choice stays where it is written."""
        try:
            await self.models(model, effort)
            return model, effort
        except CodexPlanError as error:
            if error.state != "model_unavailable" or not self.listed or any(item.get("model") == model for item in self.listed) \
                    or not offered.had("codex-cli", model, self.version, self.signed_in, self.listed, self.home):
                raise
        first = next((item for item in self.listed if item.get("isDefault") is True and not item.get("hidden")), {})
        levels = [e.get("reasoningEffort") for e in first.get("supportedReasoningEfforts") or ()]
        effort = effort if effort in levels else first.get("defaultReasoningEffort")
        _require(effort in levels and "text" in first.get("inputModalities", ["text"]), "model_unavailable")
        return first["model"], effort

    async def start(self, folder, model, effort, tools):
        result = await self.call("thread/start", {
            "model": model, "modelProvider": "openai", "allowProviderModelFallback": False,
            "ephemeral": True, "isolatedDynamicTools": True, "dynamicTools": tools,
            "baseInstructions": "", "developerInstructions": "", "cwd": folder,
            "environments": [], "approvalPolicy": "never", "sandbox": "read-only",
            "config": {"model_reasoning_effort": effort},
        }, "incompatible")
        thread = result["thread"]
        sandbox = result["sandbox"]
        _require(result.get("isolatedDynamicTools") is True and thread.get("ephemeral") is True
                 and result.get("instructionSources") == [] and result.get("approvalPolicy") == "never"
                 and sandbox.get("type") == "readOnly" and sandbox.get("networkAccess") is False, "incompatible")
        _require(result["model"] == model and result["modelProvider"] == "openai"
                 and result.get("reasoningEffort") == effort, "model_unavailable")
        facts.changed("choice", "codex", who="codex", step=facts.step.get(), model=facts.model(model),
                      actual=facts.model(result["model"]), effort=facts.choice(effort, facts.EFFORT),
                      thinking=facts.choice(result.get("reasoningEffort"), facts.EFFORT))
        self.thread = thread["id"]
        _require(isinstance(self.thread, str) and self.thread)
        self.model = model

    async def interrupt(self):
        if self.turn and self.child.returncode is None:
            with contextlib.suppress(OSError, TimeoutError):
                await asyncio.wait_for(self.send("turn/interrupt", {"threadId": self.thread, "turnId": self.turn}), .2)
            self.turn = ""


@asynccontextmanager
async def _open(tool, timeout, empty=None):
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        with tempfile.TemporaryDirectory(prefix="viv-codex-") as folder:
            async with asyncio.timeout_at(deadline):
                binary = await _tool(tool, folder)
                if empty:
                    empty.binary = Path(binary)
                    empty.file = empty.binary.stat()
                flags = [arg for item in _CONFIG + ("sqlite_home=" + json.dumps(folder),) for arg in ("-c", item)]
                flags += [arg for key in _OFF for arg in ("--disable", key)]
                child = await asyncio.create_subprocess_exec(
                    binary, "app-server", "--listen", "stdio://", "--strict-config", "--log-dir", folder, *flags,
                    env=_environment(folder), cwd=folder, stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=_BOUND)
            client = _Client(child, deadline)
            try:
                told = await client.call("initialize", {
                    "clientInfo": {"name": "viventium", "title": "Viventium AI", "version": "0.5.3"},
                    "capabilities": {"experimentalApi": True},
                }, "incompatible")
                client.source = facts.program(binary)
                client.home = told.get("codexHome")
                client.version = str(told.get("userAgent") or "").partition("/")[2].partition(" ")[0]
                await client.send("initialized", {}, request=False)
                yield client, folder
            finally:
                try:
                    await client.interrupt()
                finally:
                    await _stop(child)
    except TimeoutError:
        raise CodexPlanError("timeout") from None
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        raise CodexPlanError("unavailable") from None


async def probe(tool: str, model: str = "", effort: str = "low", *, timeout: float = 4.0, kept: dict | None = None) -> dict:
    """No turn, token refresh request, previous thread, key or sign-in action. model: none is asked with what the program
    itself puts first (no name of ours can keep a plan out). kept: the choice it is compared with; its
    name comes back as "was" when this is still the same person and workspace, also on another plan."""
    try:
        async with _open(tool, timeout) as (client, folder):
            plan = await client.account(kept, other=True)
            who = {"identity": client.identity, **({"was": kept["identity"]} if client.same else {})}
            names = await client.models(model, effort)
            await client.start(folder, names[0], effort, [])
            await client.account({"identity": client.identity, "plan": plan})
            reset = await client.limit()
            if client.keeping:
                await asyncio.to_thread(client.keeping.join, 1)  # (its list is on file before anyone reads it for this answer)
            if reset is not None:
                return dict(on=True, state="limited", checking=False, carriesMind=False, plan=plan,
                            models=names, reset=reset, **who)
            return dict(on=True, state="connected", checking=False, carriesMind=True, plan=plan, models=names,
                        allowance_read=client.allowance_read, **who)
    except CodexPlanError as error:
        return dict(on=False, state=error.state, checking=error.state in ("timeout", "unavailable", "workspace_unknown"),
                    carriesMind=False,
                    plan="", models=[], identity="")


def discover(tool: str, model: str = "", effort: str = "low", *, timeout: float = 4.0, kept: dict | None = None) -> dict:
    return asyncio.run(probe(tool, model, effort, timeout=timeout, kept=kept))



def _tools(items):
    # Isolated threads allow only standalone functions. Unwrap the Responses
    # transport namespace, rejecting ambiguous names before account admission.
    allowed, tools = set(), []
    for item in items or ():
        group = item.get("tools") if item.get("type") == "namespace" else [item]
        _require(isinstance(group, list), "unsupported_tool")
        for function in group:
            name = function.get("name")
            schema = function.get("parameters", function.get("inputSchema"))
            _require(function.get("type") == "function" and isinstance(name, str) and name and name not in allowed
                     and isinstance(schema, dict), "unsupported_tool")
            allowed.add(name)
            tools.append({"type": "function", "name": name, "description": function.get("description") or "",
                          "inputSchema": schema, "deferLoading": False})
    return tools, allowed


def _history(instructions, messages):
    """Keep the caller's ordered Responses history, including tool results."""
    _require(isinstance(messages, (list, tuple)) and messages, "unsupported_input")
    items = []
    if instructions:
        _require(isinstance(instructions, str), "unsupported_input")
        items.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": instructions}]})
    for item in messages:
        kind = item.get("type", "message")
        if kind in ("function_call", "function_call_output"):
            items.append({k: v for k, v in item.items() if k != "namespace"})
            continue
        role = item.get("role")
        _require(kind == "message" and role in ("system", "developer", "assistant", "user"), "unsupported_input")
        role = "developer" if role == "system" else role
        content = item.get("content")
        if isinstance(content, str):
            content = [{"type": "output_text" if role == "assistant" else "input_text", "text": content}]
        _require(isinstance(content, list), "unsupported_input")
        for part in content:
            if part.get("type") == "input_image":
                url = part.get("image_url")
                _require(isinstance(url, str) and url.startswith(("data:image/", "https://")), "unsupported_input")
            else:
                _require(part.get("type") in ("input_text", "output_text") and isinstance(part.get("text"), str),
                         "unsupported_input")
        items.append({**item, "type": "message", "role": role, "content": content})
    return items


async def _failure(client, error, session):
    info = (error or {}).get("codexErrorInfo")
    state = {"rateLimitExceeded": "limited", "usageLimitExceeded": "limited", "sessionBudgetExceeded": "limited",
             "organizationSpendLimitExceeded": "limited", "projectSpendLimitExceeded": "limited",
             "apiKeySpendLimitExceeded": "limited", "gatewaySpendLimitExceeded": "limited",
             "inferenceHookDenied": "refused",
             "unauthorized": "signed_out", "modelNotFound": "model_unavailable",
             "contextWindowExceeded": "input_too_large", "badRequest": "rejected"}
    reason = state.get(info, "unavailable") if isinstance(info, str) else "unavailable"
    if reason in ("limited", "signed_out"):
        pool = _pools.get(asyncio.get_running_loop())
        if pool and pool.session == session:
            discard()
    reset = 0
    if reason == "limited":
        with contextlib.suppress(CodexPlanError, OSError, ValueError, TimeoutError):
            reset = await client.limit() or 0
    failure = CodexPlanError(reason, reset)
    failure.code = info if reason != "unavailable" else ""
    failure.version = getattr(client, "version", "")
    return failure


def _draft_schema(specs):
    """Only the greeting's closed form of named strings. It cannot select or invoke an action."""
    _require(len(specs) == 1, "unsupported_tool")
    schema = specs[0]["inputSchema"]
    fields = schema.get("properties")
    _require(isinstance(fields, dict) and fields and all(value == {"type": "string"} for value in fields.values())
             and schema == {"type": "object", "required": list(fields), "properties": fields,
                            "additionalProperties": False}, "unsupported_tool")
    return schema


def _draft(text, schema):
    def unique(pairs):
        obj = dict(pairs)
        _require(len(obj) == len(pairs), "empty")
        return obj

    try:
        result = json.loads(text, object_pairs_hook=unique)
    except (ValueError, TypeError, RecursionError):
        raise CodexPlanError("empty") from None
    _require(isinstance(result, dict) and result.keys() == schema["properties"].keys()
             and all(isinstance(value, str) and value.strip() for value in result.values()), "empty")
    return Draft(result)


_LIFE = 120
_pools = WeakKeyDictionary()
_SWEEP = 5


@atexit.register
def _exit():
    for pool in list(_pools.values()):
        for start in tuple(pool.starts):
            if start.client and start.client.child.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    start.client.child.kill()


def _way():
    """This Mac's address on its way out (no packet is sent). Changed, a line opened ahead can be dead without a sign."""
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        line.connect(("192.0.2.1", 9))
        return line.getsockname()[0]


def _stamp():
    from core.chatgpt_sign_in import codex_home
    try:
        path = codex_home() / "auth.json"
        stat = path.stat()
        return path, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size
    except OSError:
        return None


def _selected(session, tool):
    from core import chatgpt_sign_in
    from settings.install import tool_path
    selected = chatgpt_sign_in.connection.codex()
    _require(selected and selected["session"] == session and selected.get("state", "connected") == "connected"
             and tool_path("codex", for_chat=True) == tool, "stale_session")
    return selected


@contextlib.contextmanager
def _slot(limit):
    """Count empty starts across the page and messaging processes. Never wait for a slot."""
    from core.state import closed_dir, logs
    folder = closed_dir(logs())
    for i in range(limit):
        path = folder / f"chat-ready-{i}.lock"
        with os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            yield
            return
    raise CodexPlanError("unavailable")


class _Empty:
    """One program, owned by its task until the caller takes its cleanup stack. It holds a thread for each tool list."""
    client = binary = None
    awaited = False  # (one request waits for it: _Pool.opening)

    def __init__(self, pool, key):
        self.pool, self.key, self.born = pool, key[:2], time.time()
        self.settled = asyncio.Event()  # (ready, or never to be)
        self.lists = tuple(dict.fromkeys((key[2], *pool.lists)))
        self.used = self.born
        self.way, self.woke = _way(), time.time() - time.monotonic()
        self.stack = contextlib.AsyncExitStack()
        self.task = asyncio.create_task(self.prepare(), context=Context())

    def valid(self):
        if self.binary:
            try:
                now = self.binary.stat()
            except OSError:
                return False
            if (now.st_ino, now.st_mtime_ns) != (self.file.st_ino, self.file.st_mtime_ns):
                return False
        return (0 <= time.time() - self.used < _LIFE and self.pool.stamp == _stamp()
                and self.way == _way() and abs(time.time() - time.monotonic() - self.woke) < 5
                and (self.client is None or self.client.child.returncode is None))

    async def prepare(self):
        model, effort = self.key
        tool = self.pool.tool
        try:
            async with self.stack:
                with _slot(len(self.pool.recent)):
                    kept = await asyncio.to_thread(_selected, self.pool.session, tool)
                    _require(self.valid())
                    client, folder = await self.stack.enter_async_context(_open(tool, 10, self))
                    self.stack.callback(self.pool.starts.discard, self)
                    await client.require_file()
                    await client.account(kept)
                    del kept
                    client.signed_in = None
                    await client.models(model, effort)
                    for specs in self.lists:
                        await client.start(folder, model, effort, json.loads(specs))
                        client.threads[specs] = client.thread
                    _require(not client.pending and self.valid())
                    client.identity = ""
                    client.listed = []
                    client.home = client.keeping = client.deadline = None
                    client.empty = self
                    self.client = client
                    self.settled.set()
                    # Keep a single reader until handoff. Any unexpected packet or EOF retires this program.
                    await client.read()
        except Exception:  # A failed preparation cannot fail a conversation.
            pass
        finally:
            self.pool.starts.discard(self)
            self.settled.set()

class _Pool:
    """Bound the empty programs by actual simultaneous turns in the last two minutes."""
    def __init__(self, session, stamp, tool, limit):
        self.session, self.stamp, self.tool = session, stamp, tool
        self.starts = set()
        self.lists = ()  # (the tool lists the next request may carry: prepare)
        self.recent = [0.] * min(3, limit)
        self.active = 0
        self.watcher = None

    def drop(self, start):
        self.starts.discard(start)
        start.task.cancel()

    def prune(self, revoked=False):
        count = 0 if revoked else sum(0 <= time.time() - t < _LIFE for t in self.recent)
        for start in sorted(self.starts, key=lambda s: s.used):
            if not start.valid() or len(self.starts) > count:
                self.drop(start)
        return count

    async def watch(self):
        try:
            while self.starts:
                await asyncio.sleep(_SWEEP)
                self.prune()
                if self.starts:
                    try:
                        await asyncio.to_thread(_selected, self.session, self.tool)
                    except Exception:
                        self.prune(revoked=True)
        finally:
            self.watcher = None

    def fill(self, key):
        count = self.prune()
        if len(self.starts) >= count or self.stamp != _stamp():
            return
        self.starts.add(_Empty(self, key))
        if not self.watcher:
            self.watcher = asyncio.create_task(self.watch(), context=Context())

    async def opening(self, key, longest):
        """A line sent as her page opens finds the program made for it half open. Another one begun beside it would only be
        there later, and both would load at once: this one is waited for, by one request."""
        fits = [s for s in self.starts if s.key == key[:2] and key[2] in s.lists and s.valid()]
        start = next((s for s in fits if not s.awaited), None)
        if start and not any(s.client for s in fits):
            start.awaited = True
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(start.settled.wait(), longest)

    def take(self, key):
        self.prune()
        self.active += 1
        for i in range(min(self.active, len(self.recent))):
            self.recent[i] = time.time()
        for start in tuple(self.starts):
            if start.key != key[:2]:
                self.drop(start)
        for start in self.starts:
            if key[2] in start.lists and start.client:
                self.drop(start)
                start.client.thread = start.client.threads[key[2]]
                return start
        for start in tuple(self.starts):
            if key[2] not in start.lists:
                self.drop(start)
                break
        return None


def discard():
    pool = _pools.pop(asyncio.get_running_loop(), None)
    if pool:
        pool.prune(revoked=True)


def _pool(tool, session, limit):
    loop = asyncio.get_running_loop()
    pool = _pools.get(loop)
    stamp = _stamp() if session else None
    if pool and (pool.session != session or pool.stamp != stamp or pool.tool != tool):
        discard()
        pool = None
    if stamp and not pool:
        pool = _pools[loop] = _Pool(session, stamp, tool, limit)
    return pool


def prepare(tool, session, limit, key, also=None):
    """One program ready for the next request. Also: the other tool lists it may carry instead, a typed one last (none
    named: as before). A start that holds the typed one stays although another list changed: it may be next."""
    if pool := _pool(tool, session, limit):
        pool.recent[0] = time.time()
        if also is not None:
            pool.lists = (key[2], *also)  # (every later start holds them all, whichever was used last)
        for start in pool.starts:
            held = {key[2], *pool.lists} <= set(start.lists) or also and also[-1] in start.lists
            if start.key == key[:2] and held and start.valid():  # Still opening counts too.
                start.used = pool.recent[0]
                return
        pool.prune(revoked=True)
        pool.fill(key)


@asynccontextmanager
async def _begin(tool, model, effort, specs, kept, session, limit, timeout, history, before_send, tier, schema):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    pool = _pool(tool, session, limit)
    key = (model, effort, json.dumps(specs)) if pool else None
    if pool:
        await pool.opening(key, timeout / 3)  # (until it is ready or dead: it gives itself 10 s)
    ready = pool.take(key) if pool else None
    answered = False
    began = time.monotonic()
    report = dict(accepted=False, retries=0)
    try:
        while True:
            async with contextlib.AsyncExitStack() as stack:
                if ready:
                    stack.push_async_exit(ready.stack.pop_all())
                    await asyncio.gather(ready.task, return_exceptions=True)
                    client = ready.client
                    # A silent spare must leave the original request time to start fresh.
                    client.deadline = min(deadline, loop.time() + min(1.0, timeout / 3))
                    age = time.time() - ready.born
                else:
                    client, folder = await stack.enter_async_context(_open(tool, deadline - loop.time()))
                    await client.account(kept)
                    asked = await client.answering(model, effort)
                    if asked[0] != model:
                        tier = ""  # A faster tier is chosen for one model. It can cost money.
                    model, effort = asked
                    await client.start(folder, model, effort, specs)
                    age = None
                try:
                    if ready:
                        await client.require_file()
                    await client.account(kept)
                    await before_send()
                    await client.call("thread/inject_items", {"threadId": client.thread, "items": history}, "unsupported_input")
                    await client.account(kept)
                    await before_send()
                    client.deadline = deadline
                    seq = await client.send("turn/start", {"threadId": client.thread, "input": [], "model": model,
                                                            "effort": effort, "environments": [],
                                                            **({"serviceTier": tier} if tier else {}),
                                                            **({"outputSchema": schema} if schema else {})})
                    if pool and _pools.get(loop) is pool:
                        pool.fill(key)
                    reply = await client.result(seq)
                except (CodexPlanError, OSError, TimeoutError, ValueError, TypeError, KeyError, IndexError, AttributeError):
                    if not ready or client.committed:
                        raise
                    ready = None
                    continue
                yield client, reply, age, report
                answered = True
                return
    finally:
        if not answered and report:
            facts.fact("plan_no_reply", start="ready" if ready else "fresh",
                       seconds=round(time.monotonic() - began, 3), **report)
        if pool:
            pool.active -= 1
            if answered and _pools.get(loop) is pool:
                pool.fill(key)


async def stream(tool: str, model: str, effort: str, *, identity: str, instructions: str,
                 messages: list, tools: list, before_send: Callable[[], Awaitable[None]],
                 draft: bool = False, timeout: float = 60.0, plan: str = "",
                 session: str = "", limit: int = 1, tier: str = "",
                 selected: Callable[[str], None] | None = None,
                 started: Callable[[], None] | None = None,
                 progress_wait: float = 0, accepted_wait: float | None = None) -> AsyncIterator[Text | Draft | Tool | Usage | None]:
    """One admitted turn (identity and plan: the choice it was admitted under; tier: the faster one you chose, or "").
    The application alone executes a tool and appends its result."""
    _require(isinstance(identity, str) and identity, "account_changed")
    kept = {"identity": identity, "plan": plan}
    usage = request = None
    began = time.monotonic()
    try:
        specs, allowed = _tools(tools)
        schema = _draft_schema(specs) if draft else None
        if draft:
            specs, allowed = [], set()
        history = _history(instructions, messages)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        raise CodexPlanError("unavailable") from None
    opening = _begin(tool, model, effort, specs, kept, session, limit, timeout, history, before_send, tier, schema)
    async with opening as (client, reply, age, report):
        if selected:
            selected(client.model)
        def first_word():
            if not sent:
                report.clear()
                facts.fact("plan_reply", start="ready" if age is not None else "fresh", age=round(age or 0, 3),
                           first=round(time.monotonic() - began, 3))

        turn = reply["turn"]["id"]
        _require(isinstance(turn, str) and turn and (not client.turn or turn == client.turn))
        client.turn = turn
        report["accepted"] = True
        if started:
            started()
        if accepted_wait is not None:
            if accepted_wait:
                accepted = asyncio.get_running_loop().time()
                client.deadline = accepted + accepted_wait
            yield None  # The validated turn/start receipt, before any answer.
        sent, shown = set(), False
        while True:
            if sent:  # (once she speaks, silence ends an answer, never its length; her first word has the one limit)
                client.deadline = asyncio.get_running_loop().time() + timeout
            event = client.pending.popleft() if client.pending else await client.read()
            kind = event.get("method")
            params = event.get("params") or {}
            current = params.get("threadId") == client.thread and \
                (params.get("turnId") or (params.get("turn") or {}).get("id")) == turn
            if kind == "item/tool/call":
                name = params.get("tool")
                call_id = params.get("callId")
                arguments = params.get("arguments")
                _require(current and event.get("id") is not None and params.get("namespace") is None
                         and name in allowed
                         and isinstance(call_id, str) and call_id and isinstance(arguments, dict), "permission_denied")
                await client.account(kept)
                request = Tool(call_id, name, arguments)
                break
            if not current:
                continue
            if (not sent and accepted_wait and kind and kind.startswith("item/")
                    and (params.get("item") or {}).get("type") != "userMessage"):
                if not shown:
                    shown = True
                    client.deadline = accepted + (progress_wait or accepted_wait)
                yield None  # (once more at each sign of its answer)
            if kind == "item/agentMessage/delta":
                delta = params["delta"]
                _require(isinstance(delta, str))
                if delta and not draft:
                    first_word()
                    sent.add(params["itemId"])
                    yield Text(delta, params["itemId"])
            elif kind == "item/completed":
                item = params["item"]
                if draft and item["type"] == "agentMessage":
                    if item.get("phase") in (None, "final_answer"):
                        _require(request is None and not item.get("delivery") and isinstance(item.get("text"), str)
                                 and not (item.get("moderation") or {}).get("moderated"), "empty")
                        request = _draft(item["text"], schema)
                    continue
                if item["type"] == "agentMessage" and item["id"] not in sent and item.get("text"):
                    _require(isinstance(item["text"], str))
                    first_word()
                    sent.add(item["id"])
                    yield Text(item["text"], item["id"])
            elif kind == "thread/tokenUsage/updated":
                stats = params["tokenUsage"]["last"]
                usage = Usage(stats["inputTokens"], stats["outputTokens"], stats["cachedInputTokens"])
            elif kind == "error":
                if not params.get("willRetry"):
                    raise await _failure(client, params.get("error"), session)
                if report:
                    report["retries"] += 1
            elif kind == "turn/completed":
                client.turn = ""
                done = params["turn"]
                if done["status"] != "completed":
                    raise await _failure(client, done.get("error"), session)
                # (after a tool's result she may have no more to say, when this turn already has words of hers)
                last = next((m for m in reversed(messages) if m.get("role") not in ("system", "developer")), {})
                spoke = last.get("type") == "function_call_output" and next(
                    (m["role"] for m in reversed(messages) if m.get("role") in ("user", "assistant")), "") == "assistant"
                _require(request if draft else sent or spoke, "empty")
                if draft:
                    await client.account(kept)
                break
    if request:
        yield request
    if usage:
        yield usage
