"""Local Codex app-server transport for an explicitly admitted Viventium conversation.

The CLI owns its sign-in. Only a new, ephemeral, dynamic-tool-only thread may
receive an application's history. A returned tool call belongs to the caller.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import tempfile
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from core import offered


class CodexPlanError(Exception):
    def __init__(self, state: str, reset: int = 0):
        self.state = state
        self.reset = reset
        super().__init__(state)


@dataclass(frozen=True)
class Text:
    delta: str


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
    allowed = ("HOME", "CODEX_HOME", "USER", "LOGNAME", "LANG", "PATH", "SHELL", "TMPDIR")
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
    seen = set()
    timed_out = False
    # The ChatGPT app's own copy, where it is installed for everyone or for this user alone (~/Applications).
    inside = (_BUNDLED, Path.home() / "Applications" / _BUNDLED.relative_to("/Applications")) \
        if _BUNDLED and _BUNDLED.is_relative_to("/Applications") else (_BUNDLED,)
    for binary in (Path(path) if path else None, *inside):
        if not binary or not binary.is_absolute() or not binary.is_file() or binary.resolve() in seen:
            continue
        seen.add(binary.resolve())
        try:
            child = await asyncio.create_subprocess_exec(str(binary), "--version", cwd=folder, env=_environment(folder),
                                                         stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                         stderr=asyncio.subprocess.DEVNULL)
            try:
                version = (await asyncio.wait_for(child.stdout.readline(), 2.8)).decode().split()
                if len(version) == 2 and version[0] == "codex-cli" and await asyncio.wait_for(child.wait(), .5) == 0:
                    if tuple(map(int, version[1].split(".")[:2])) >= (0, 179):
                        return str(binary)
            finally:
                await _stop(child)
        except TimeoutError:
            timed_out = True
        except (OSError, ValueError):
            continue
    raise CodexPlanError("timeout" if timed_out else "incompatible" if seen else "not_installed")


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
        self.child.stdin.write(packet + b"\n")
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
        if method == "account/updated" and self.identity:
            # The provider announces initial routing even for an unchanged owner.
            _require((item.get("params") or {}).get("reason") == "workspaceRoutingReady", "account_changed")
        if method in ("model/rerouted", "thread/compacted"):
            raise CodexPlanError("model_unavailable" if method == "model/rerouted" else "context_changed")
        if method and "id" in item and method != "item/tool/call":
            raise CodexPlanError("permission_denied")
        return item

    async def call(self, method, params, state="unavailable"):
        seq = await self.send(method, params)
        while True:
            packet = await self.read()
            if "method" not in packet:
                _require(packet.get("id") == seq and isinstance(packet.get("result"), dict), state)
                return packet["result"]
            if packet["method"] == "turn/started":
                value = packet.get("params", {})
                if value.get("threadId") == self.thread:
                    self.turn = value["turn"]["id"]
            if packet["method"].startswith(("item/", "turn/", "thread/tokenUsage/")) or packet["method"] == "error":
                _require(len(self.pending) < 1024)
                self.pending.append(packet)

    async def account(self, kept=None, *, other=False):
        """Who is signed in now: the one kept, or refused (other: only told, as self.same)."""
        result = await self.call("account/read", {"refreshToken": False}, "workspace_unknown")
        self.identity, plan, self.same = _account(result, kept)
        self.signed_in = result["account"]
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
        if not isinstance(limits, dict):
            return None
        now = time.time()
        exhausted = []
        for key in ("primary", "secondary"):
            window = limits.get(key)
            if not isinstance(window, dict):
                continue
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
        self.thread = thread["id"]
        _require(isinstance(self.thread, str) and self.thread)

    async def interrupt(self):
        if self.turn and self.child.returncode is None:
            with contextlib.suppress(OSError, TimeoutError):
                await asyncio.wait_for(self.send("turn/interrupt", {"threadId": self.thread, "turnId": self.turn}), .2)
            self.turn = ""


@asynccontextmanager
async def _open(tool, timeout):
    try:
        deadline = asyncio.get_running_loop().time() + timeout
        with tempfile.TemporaryDirectory(prefix="viv-codex-") as folder:
            async with asyncio.timeout_at(deadline):
                binary = await _tool(tool, folder)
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


async def _failure(client, error):
    info = (error or {}).get("codexErrorInfo")
    state = {"rateLimitExceeded": "limited", "usageLimitExceeded": "limited", "sessionBudgetExceeded": "limited",
             "unauthorized": "signed_out", "modelNotFound": "model_unavailable",
             "contextWindowExceeded": "input_too_large", "badRequest": "rejected"}
    reason = state.get(info, "unavailable") if isinstance(info, str) else "unavailable"
    reset = 0
    if reason == "limited":
        with contextlib.suppress(CodexPlanError, OSError, ValueError, TimeoutError):
            reset = await client.limit() or 0
    return CodexPlanError(reason, reset)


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


async def stream(tool: str, model: str, effort: str, *, identity: str, instructions: str,
                 messages: list, tools: list, before_send: Callable[[], Awaitable[None]],
                 draft: bool = False, timeout: float = 60.0, plan: str = "",
                 tier: str = "") -> AsyncIterator[Text | Draft | Tool | Usage]:
    """One admitted turn (identity and plan: the choice it was admitted under; tier: the faster one you chose, or "").
    The application alone executes a tool and appends its result."""
    _require(isinstance(identity, str) and identity, "account_changed")
    kept = {"identity": identity, "plan": plan}
    usage = request = None
    async with _open(tool, timeout) as (client, folder):
        specs, allowed = _tools(tools)
        schema = _draft_schema(specs) if draft else None
        if draft:
            specs, allowed = [], set()
        history = _history(instructions, messages)
        await client.account(kept)
        asked = await client.answering(model, effort)
        if asked[0] != model:
            tier = ""  # (a faster tier is chosen for one model: it can cost money)
        model, effort = asked
        await client.start(folder, model, effort, specs)
        await client.account(kept)
        # The provider can stay signed in after the owner turns this app off or disconnects it.
        await before_send()
        await client.call("thread/inject_items", {"threadId": client.thread, "items": history}, "unsupported_input")
        await client.account(kept)
        await before_send()
        reply = await client.call("turn/start", {"threadId": client.thread, "input": [], "model": model,
                                                  "effort": effort, "environments": [], **({"serviceTier": tier} if tier else {}),
                                                  **({"outputSchema": schema} if draft else {})})
        turn = reply["turn"]["id"]
        _require(isinstance(turn, str) and turn and (not client.turn or turn == client.turn))
        client.turn = turn
        sent = set()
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
            if kind == "item/agentMessage/delta":
                delta = params["delta"]
                _require(isinstance(delta, str))
                if delta and not draft:
                    sent.add(params["itemId"])
                    yield Text(delta)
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
                    sent.add(item["id"])
                    yield Text(item["text"])
            elif kind == "thread/tokenUsage/updated":
                stats = params["tokenUsage"]["last"]
                usage = Usage(stats["inputTokens"], stats["outputTokens"], stats["cachedInputTokens"])
            elif kind == "error" and not params.get("willRetry"):
                raise await _failure(client, params.get("error"))
            elif kind == "turn/completed":
                client.turn = ""
                done = params["turn"]
                if done["status"] != "completed":
                    raise await _failure(client, done.get("error"))
                _require(request if draft else sent, "empty")
                if draft:
                    await client.account(kept)
                break
    if request:
        yield request
    if usage:
        yield usage
