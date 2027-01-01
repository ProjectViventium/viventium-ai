"""Her fast mind on your Claude subscription: one warm Claude Code process per conversation (QUEEN=claude_plan).

It runs on the CLI's own sign-in (Claude Code's, the one her Workers use: settings/catalog SIGN_INS "claude"), never a
key of Light's: what it is started with is a clean environment (settings/store.clean_env). Headless stream-json input
and output, with none of its own tools, no MCP server but hers, no settings, no slash commands and no session saved;
never a permission bypass. LiveKit's LLM interface, streaming; her backup stands behind it as behind every online mind
(brain/queen._chain).

How a warm process holds her conversation without doubling it:
- Its system prompt is fixed for its life: her instructions as they stand, then the conversation so far when it was
  warmed (read when it starts, so no model call), in a private file (0600, in a 0700 folder), never in its arguments.
- Each request sends only what the process has not seen, by LiveKit's item ids: this turn's notes and their words, a reply
  another mind or path gave (cut off: marked so), a hand-off made in her place and its result. Her own reply is already
  in it, as it streamed.
- What it saw and has since changed or gone (a forget, a correction, a message of the record shown anew) starts a new
  process, seeded as it stands now: nothing forgotten stays in a process. So do new instructions (a call after typing,
  her voice changed): the Queen warms the new one at once (Queen.update_instructions), before their next words. A question
  that already waits for the old one, still starting or ending a turn, is answered there first (_Claude.retire).
- A draft of a call that was thrown away (they went on speaking: LiveKit's preemptive generation, never scheduled) is no
  change of the conversation: the process stays, is told that nobody heard that answer, and gets all of their words. (A
  call of an hour began 479 drafts and kept 129: each thrown away started a new process, the whole conversation unread.)
- A turn's notes are new each turn (prepare's, never in her lasting context): they stay in the process's history as
  they were said then, in order, never sent twice.
- A request that is not her conversation's next step (a side question with its own system prompt, the setup check, a
  request repeated whole) is asked of a process of its own, stopped after it; the warm one never hears it.

Her tools (recorded: on Opus she wrote her calls out as text): the ones the session hands each request, given to
the process as the Agent SDK gives a host's tools to Claude Code, an in-process MCP server ("her") over the same
stream-json control messages (--mcp-config names it, the initialize request lists it; --tools "" keeps its own off,
dontAsk allows hers only). Its tools are the ones of the request that started it (warm: the session's whole list); a
later request with a tool it was not given starts a new one, and one this request leaves out is refused if called.
A call runs where every call of hers runs, in the session, by its own rules: the process asks for it (tools/call), the
request ends there with LiveKit's own tool call, and its request stays open; the session's next request brings the
call's output, which answers it, and the same answer of the process goes on. A next request without that output (it
was interrupted, or needed no reply) answers it as not run and ends that answer before its own: never left waiting,
never run twice.

A picture goes in the message it came with, right behind that message's words, as the Agent SDK sends one (an image block
in the same user frame): once, like everything else, for the process keeps it. A system prompt is text alone, so what a
process is warmed with ends before the first picture she still has before her (core/attachments.settle); from there on
the conversation goes with its first request.
"""
from __future__ import annotations

import asyncio
import atexit
import contextlib
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import weakref
from pathlib import Path

from livekit.agents import APIConnectionError, APIStatusError, APITimeoutError
from livekit.agents import llm as lk_llm, tokenize
from livekit.agents.llm import ChatChunk, ChoiceDelta, CompletionUsage
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN

from call import soul
from core import attachments, offered

log = logging.getLogger("fastmind")

PROVIDER = "claude_plan"
NEEDS = "claude-code"  # the account it runs on: the Claude plan her Workers use (core/accounts.route: "plan:claude")
INSTRUCTIONS_ID = "lk.agent_task.instructions"  # LiveKit's own id for her instructions (voice/generation.py)
SERVER = "her"  # her tools' in-process MCP server, as the process names it (mcp__her__<tool>)
START_WAIT = 20.0  # s a new process may take to start and acknowledge (its initialize) before it counts as failed
DRAIN_WAIT = 5.0  # s a turn cut off (a barge-in, a stop, its time out) may take to end before its process is stopped
ENDING_WAIT = 1.0  # s their next words wait for that end (0.03 at most, measured); still ending then, a new process, 0.3 to 2 s to
# its first word, answers them
IDLE = float(os.environ.get("CLAUDE_MIND_IDLE") or 600)  # s a warm process is kept with no turn; then the next starts anew
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The CLI's own typed error on an answer it could not give, as the HTTP status her chain reads (core/accounts.failure_of).
ERRORS = {"authentication_failed": 401, "billing_error": 402, "rate_limit": 429, "invalid_request": 400,
          "server_error": 500}
_LIVE: "weakref.WeakSet[_Claude]" = weakref.WeakSet()


def tool() -> str:
    """The Claude Code CLI on this Mac (settings/install.tool_path), "" when there is none. One seam: tests name a stand-in."""
    from settings.install import tool_path
    return tool_path("claude")


def account(tried: frozenset[str] = frozenset()) -> tuple[str, str]:
    """The Claude sign-in a new process runs on, and its home: the first of their in their order on the Accounts page, one
    resting after the others (core/helpers.first_sign_in); ("", "") for this Mac's own."""
    from core import helpers
    return helpers.first_sign_in(tried)


def environment(home: str = "") -> dict:
    """What the process is started with: a fresh terminal's environment, no key or token of Light's (clean_env), and the
    CLI's own calls beside the answer off. home: an account they added, selected as her helpers select it (account_env)."""
    from core import helpers
    from settings.store import clean_env
    env = helpers.account_env(home) if home else clean_env()
    env.update(DISABLE_NONESSENTIAL_MODEL_CALLS="1", CLAUDE_CODE_DISABLE_TERMINAL_TITLE="1")
    return env


def command(path: str, model: str, effort: str, system: Path, fast: bool = False) -> list[str]:
    """Headless, streaming in and out, none of its own tools, no MCP server but hers (strict), no settings, no slash
    commands, no session saved, and never a permission bypass (dontAsk: anything not allowed is refused; her tools only
    are allowed). fast: its own fast mode, as you chose it (it goes on at normal speed where it cannot)."""
    return [path, "--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--model", model, "--effort", effort, "--system-prompt-file", str(system),
            "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
            "--no-session-persistence", "--safe-mode", "--no-chrome", "--permission-mode", "dontAsk",
            "--mcp-config", json.dumps({"mcpServers": {SERVER: {"type": "sdk", "name": SERVER}}}),
            "--allowedTools", f"mcp__{SERVER}__*", *(["--settings", json.dumps({"fastMode": True})] if fast else [])]


def schemas(tools) -> dict[str, dict]:
    """The session's tools as an MCP server lists them, by name (LiveKit's own schema of each)."""
    try:
        made = lk_llm.ToolContext(list(tools or [])).parse_function_tools("anthropic", strict=False)
    except Exception:  # noqa: BLE001 (a tool LiveKit cannot describe: none rather than a failed turn)
        log.warning("her tools could not be described for her Claude mind", exc_info=True)
        return {}
    return {t["name"]: {"name": t["name"], "description": t.get("description") or "",
                        "inputSchema": t.get("input_schema") or {"type": "object", "properties": {}}} for t in made}


def signed_out() -> bool:
    """Whether the sign-in a new process would run on was found missing a moment ago (core/helpers' own check, its cache
    only: never a process here, so a call's start is never held by it)."""
    from core import helpers
    which = account()[0]
    seen = helpers._signed_in_added.get(which, {}) if which else helpers._signed_in
    missing = bool(seen.get("tool")) and not seen.get("ok") and time.monotonic() - seen.get("at", -1e9) < helpers.SIGNED_OUT_FOR
    return missing and not any(route != _route(which) for route in _options(False))


def nobodys() -> bool:
    """Whether no look found anybody signed in to it here, neither this process's own nor setup's or Settings', and no
    account was added: its program alone came with Viventium AI. It is no plan of theirs then, and no sentence names it,
    however its last look ended (slow, or nothing readable: signed_out() knows neither). It decides words, and how long the
    mind before it may think quietly (queen _waited_while_quiet): it is still asked, so a sign-in made meanwhile counts at once."""
    from core import helpers
    from settings import runtime
    return not (helpers._signed_in["ok"] or helpers._sign_ins() != [""] or runtime.seen_in("claude"))


async def signed_in() -> bool:
    """Whether the sign-in a new process would run on is there, asked of the CLI itself when nothing fresh is known
    (core/helpers' check and its cache). It counts as there when that cannot be told."""
    from core import helpers
    try:
        which, home = await asyncio.to_thread(account)
        if await asyncio.to_thread(_off, _route(which)):
            return False
        with tempfile.TemporaryDirectory() as folder:
            if await asyncio.wait_for(helpers._claude_signed_in(tool(), environment(home), folder, which), 8.0):
                return True
        return any(route != _route(which) for route in await asyncio.to_thread(_options, False))
    except Exception:  # noqa: BLE001 (not to be told: asked as before)
        return True


def usable() -> bool:
    """Whether this mind can be asked now: the CLI is here and its sign-in was not just found missing."""
    return bool(tool()) and not signed_out()


class NotSignedIn(APIStatusError):
    def __init__(self, what: str = "her Claude Code sign-in is needed") -> None:
        super().__init__(what, status_code=401, retryable=False)


class _Refused(Exception):
    """Its provider refused the sign-in a turn ran on (its typed 401, 403 or limit), the account already marked, or they
    turned that sign-in off: the same turn may go on with their next Claude account (_Turn._run)."""

    def __init__(self, status: int, route: str, worded: bool, detail=None) -> None:
        self.detail = detail
        super().__init__(status)
        self.status, self.route, self.worded = status, route, worded


class _Empty(_Refused):
    """A successful result with no word or tool. The caller can retry an empty finish."""


class _Slow(_Refused):
    """Another sign-in gets this turn. A slow start is no refusal."""


def _answered(route: str) -> None:
    """The account her Claude mind just answered on answers again: a refusal kept for it is cleared, as her ChatGPT plan
    clears its own (core/chatgpt_responses._health); an account never marked is not written at each answer."""
    from core import accounts
    with contextlib.suppress(OSError):
        if accounts.states().get(accounts.route(route), {}).get("state"):
            accounts.up(route, seen=time.time())


def _route(which: str) -> str:
    return f"{NEEDS}@{which}" if which else NEEDS


def _off(route: str) -> bool:
    """Whether they turned this Claude sign-in off on the Accounts page."""
    from core import helpers
    return route in helpers._turned_off()


def next_route() -> str:
    """The sign-in a new process would start on now (account), as core/accounts names it."""
    return _route(account()[0])


LIMIT_ASKED = 120.0  # s between two asks of a sign-in at its limit, while another mind stands behind this one
_limit_asked: dict[str, float] = {}  # by its route: when this process last asked it, its limit known


def _options(backed: bool, positions=None):
    """Choose as a new process would, including after a retry or a new sign-in."""
    from core import accounts, helpers
    if backed and _all_at_limit():
        return None
    if not accounts.added("claude", positions):
        return []
    return [route for which in helpers._sign_ins() if not accounts.resting(route := _route(which))]


def handoff_wait(wait: float, routes: list[str] | None = None) -> float:
    """Time for a second available sign-in after the first accepted the request but never answered."""
    from brain import queen
    if routes is None:
        routes = _options(False)
    return min(wait, queen.SILENT_WAIT / 2) if len(routes) > 1 else 0


def _all_at_limit() -> bool:
    """Whether every Claude sign-in of theirs rests at its limit (next_route gives one that is not, while there is one) and
    was asked not long ago: starting a process only to be refused again held each reply about two seconds. Asked again
    every LIMIT_ASKED, since a limit may lift, or its sign-in change, before the time its provider gave."""
    from core import accounts
    which = next_route()
    if not accounts.at_limit(which):
        return False
    now = time.monotonic()
    if now - _limit_asked.get(which, -1e9) < LIMIT_ASKED:
        return True
    _limit_asked[which] = now
    return False


# -- Her context, as a process is told it ------------------------------------------------------------------------

def _message_text(item) -> str:
    return "\n".join(c for c in item.content if isinstance(c, str))


def _pictures(item) -> list[dict]:
    """A message's pictures as Claude Code takes them beside words: the Messages API's image blocks."""
    urls = [part.image for part in item.content if isinstance(part, lk_llm.ImageContent) and isinstance(part.image, str)
            and part.image.startswith("data:")] if item.type == "message" else []
    return [{"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}}
            for kind, _, data in (url[5:].partition(";base64,") for url in urls)]


def _text(item) -> str:
    if item.type == "message":
        # (one this process cannot be given, such as a live video frame: never told of it as if it had it)
        unseen = "" if len(_pictures(item)) == sum(not isinstance(part, str) for part in item.content) else "\n(Your model cannot see pictures; a Worker can look at it.)"
        return _message_text(item) + unseen
    if item.type == "function_call":
        return item.arguments
    if item.type == "function_call_output":
        return item.output
    return ""


def _digest(item) -> str:
    """What an item says, apart from what each reply's own copy may leave out as it ages (its files' texts and pictures:
    core/attachments.settle): a change here is a change of what was said."""
    if item.type == "message":
        extra = getattr(item, "extra", None) or {}
        fold, plain = set(extra.get("fold") or []), extra.get("plain") or {}
        said = [plain.get(c, c) for c in item.content if isinstance(c, str) and c not in fold]
        body = json.dumps([item.role, said])
    else:
        body = json.dumps([item.type, getattr(item, "name", ""), _text(item)])
    return hashlib.sha256(body.encode()).hexdigest()


def _render(items, *, last_plain: bool = True) -> str:
    """Items as one user message: each in a tag of its role or kind; their words last, as they are."""
    out = []
    for n, item in enumerate(items):
        body = _text(item)
        if item.type == "message":
            if last_plain and n == len(items) - 1 and item.role == "user":
                out.append(body)
                continue
            role = {"developer": "system"}.get(item.role, item.role)
            mark = ' interrupted="true"' if item.role == "assistant" and getattr(item, "interrupted", False) else ""
            out.append(f"<{role}{mark}>\n{body}\n</{role}>")
        elif item.type == "function_call":
            out.append(f'<tool_call name="{item.name}">\n{body}\n</tool_call>')
        elif item.type == "function_call_output":
            out.append(f'<tool_result name="{item.name}">\n{body}\n</tool_result>')
    return "\n\n".join(out)


def _said(items) -> list:
    """What a model is told of a context: messages with words, calls and their results (never an empty place)."""
    return [i for i in items if i.type in ("function_call", "function_call_output")
            or (i.type == "message" and _message_text(i).strip())]


def _note(item) -> bool:
    return item.type == "message" and item.role in ("system", "developer")


def _shown(item) -> bool:
    """A picture a call shows her for one step (extra: that call's id): never part of the conversation."""
    return item.type == "message" and bool(item.extra.get("call_id"))


def _turn(items) -> str:
    """Which of their turns a request is a step of: their last words' id (a hand-off's step after it keeps them, and
    what a call shows her for one step is not their words)."""
    return next((i.id for i in reversed(items) if i.type == "message" and i.role == "user" and not _shown(i)), "")


def _content(items, told: str | None = None) -> list[dict]:
    """One message's blocks in order. Keep a run of pictures together, but never move later words ahead of them."""
    blocks, words, run = [], [told], []
    for item in items:
        if not (pictures := _pictures(item)):
            run.append(item)
            continue
        parts = item.content
        cuts = [i for i in range(1, len(parts)) if isinstance(parts[i - 1], lk_llm.ImageContent) and isinstance(parts[i], str)]
        start = 0
        for end in [*cuts, len(parts)]:
            if cuts:
                group = item.model_copy(update={"content": parts[start:end]})
                pictures = _pictures(group)
            else:
                group = item
            start = end
            run.append(group)
            if pictures:
                words.append(_render(run, last_plain=item is items[-1]))
                if text := "\n\n".join(filter(None, words)):
                    blocks.append({"type": "text", "text": text})
                blocks.extend(pictures)
                words, run = [], []
    if run or not blocks:
        words.append(_render(run))
        text = "\n\n".join(filter(None, words))
        if text or not blocks:
            blocks.append({"type": "text", "text": text})
    return blocks


def _frame(content: list[dict]) -> dict:
    return {"type": "user", "session_id": "", "parent_tool_use_id": None, "uuid": str(uuid.uuid4()),
            "message": {"role": "user", "content": content}}


# What a process is told before their whole words, when what it began to answer was a draft (they were still speaking).
UNHEARD = ("<system>\nThey were still speaking when you began that answer: nobody heard it, and nothing in it was done. The "
           "notes you had for it still hold, but for what is new here. All they said follows; answer that.\n</system>")


# -- One Claude Code process ---------------------------------------------------------------------------------------

class _Claude:
    """One process and what it has seen. `instructions` is what its system prompt began with; `known` each item id it
    saw, by digest; `lasting` those that must stay as they are (their words, her replies, calls; a note seen in a later
    turn of their, never only in a later step of the same turn)."""

    def __init__(self, instructions: str, model: str, effort: str, seed=(), *, alone: bool = False,
                 tools: dict | None = None, retry: tuple[str, str] | None = None) -> None:
        self.instructions, self.model, self.effort, self.alone = instructions, model, effort, alone
        self.tools = dict(tools or {})  # (what its server lists: by name, as schemas() makes them)
        self.open: dict | None = None  # (a call it asked for, its request still open: call_id, request_id, rpc id)
        self.seed = _said(seed)
        self.fast, self.noted = bool(offered.fast_tier(PROVIDER, model)), ""  # (its last notice, while a fast reply is asked)
        self.known = {item.id: _digest(item) for item in self.seed}
        self.lasting = set(self.known)
        self.when: dict[str, str] = {}  # each item id it was sent: the turn (their words' id) it was first sent in
        self.said = ""  # its last reply's words, as they streamed
        self.asked: tuple = (None, "", frozenset())  # (its last request: its reply's speech, their words' id, its notes)
        self.writer = None
        self.turn = asyncio.Lock()
        self.waited = 0  # (turns that wait for it now: for its start, or behind the turn on it)
        self.events: asyncio.Queue = asyncio.Queue()
        self.loop = asyncio.get_running_loop()
        self.proc: subprocess.Popen | None = None
        self.folder = ""
        self.failure: Exception | None = None
        self.dead = self.retired = self.stood = False  # (stood: it was ready once)
        self.route = NEEDS  # (the sign-in it runs on, as core/accounts names it: "claude-code", or "claude-code@<id>")
        self.pending: dict[str, asyncio.Future] = {}
        self.draining: asyncio.Task | None = None
        self.idle: asyncio.TimerHandle | None = None
        self.started = asyncio.ensure_future(self._start(retry))
        self.started.add_done_callback(lambda t: t.cancelled() or t.exception())
        _LIVE.add(self)

    # (its start, ahead of the turn that needs it)
    async def _start(self, retry: tuple[str, str] | None) -> None:
        from core import helpers
        path = tool()
        if not path:
            self.failure = NotSignedIn("Claude Code is not on this Mac")
            self.dead = True
            return
        which, home = retry or await asyncio.to_thread(account)
        self.route = _route(which)
        if await asyncio.to_thread(_off, self.route):
            from brain import queen
            self.failure = queen._TurnedOff("her Claude subscription")
            self.dead = True
            return
        from core import facts
        self.source = facts.program(path)
        env = environment(home)
        self.folder = await asyncio.to_thread(tempfile.mkdtemp, prefix="vx-mind-")  # (0700: mkdtemp's own)
        try:
            signed = await helpers._claude_signed_in(path, env, self.folder, which)
        except helpers.Unavailable:
            self.failure = APIConnectionError("Claude sign-in could not be checked", retryable=False)
            self.stop()
            return
        if not signed:
            from core import accounts
            await accounts.during_question_async(accounts.down, self.route, "provider_auth_missing")
            self.failure = NotSignedIn()
            self.stop()
            return
        if self.dead:  # (stopped while it was checked; one that is replaced and waited for goes on: retire)
            self.stop()
            return
        self.plan = (helpers._signed_in_added.get(which, {}) if which else helpers._signed_in).get("plan")
        system = Path(self.folder) / "system.txt"
        text = self.instructions
        if self.seed:
            text += "\n\n<conversation_so_far>\n" + _render(self.seed, last_plain=False) + "\n</conversation_so_far>"
        await asyncio.to_thread(_private_write, system, text)
        # (started in a thread: asyncio's own subprocess start holds a call's loop, core/helpers._claude_process)
        self.proc = await asyncio.to_thread(
            subprocess.Popen, command(path, self.model, self.effort, system, self.fast), cwd=self.folder, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        if self.dead:  # (stopped while it started)
            self.stop()
            return
        threading.Thread(target=self._read, name="claude-mind", daemon=True).start()
        told = await self.control({"subtype": "initialize", "hooks": {}, "sdkMcpServers": [SERVER]}, START_WAIT)
        response = told.get("response") or {}
        server = response.get("serverInfo") if isinstance(response, dict) else None
        if isinstance(server, dict):
            self.version = server.get("version")
        offered.keep(NEEDS, told.get("response"))  # (its models, as it names them: the list Settings offers)
        self.stood = True
        self._rest()

    def _read(self) -> None:
        proc = self.proc
        try:
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                self._post(self._got, event)
        finally:
            self._post(self._ended)

    def _post(self, handler, *args) -> None:
        with contextlib.suppress(RuntimeError):  # (its loop closed: nobody is waiting)
            self.loop.call_soon_threadsafe(handler, *args)

    version = ""
    plan = ""

    def _got(self, event: dict) -> None:
        if event.get("type") == "system" and event.get("subtype") == "init":
            self.version = event.get("claude_code_version") or self.version
            from core import facts
            self.plan = facts.plan_of(event) or self.plan
            self.actual = facts.model(event.get("model"))
            self.thinking = facts.choice(event.get("effort"), facts.EFFORT)
        if event.get("type") == "control_response":
            response = event.get("response") or {}
            future = self.pending.pop(str(response.get("request_id") or ""), None)
            if future is not None and not future.done():
                future.set_result(response)
            return
        if event.get("type") == "control_request":
            self._asked(event)
            return
        if self.fast:
            self._speed(event)
        self.events.put_nowait(event)

    def _speed(self, event: dict) -> None:
        """Fast replies asked for: whether this one came fast, by the program's own count, and what it said when not."""
        if event.get("type") == "system" and event.get("subtype") == "notification" and "fast" in str(event.get("key") or ""):
            # (a notice of its fast replies, by the program's own key for it: it says other things the same way)
            self.noted = str(event.get("text") or "").rpartition(" · ")[2].strip()
        elif event.get("type") == "result" and (speed := (event.get("usage") or {}).get("speed")):
            if speed == "fast" or self.noted:
                threading.Thread(target=offered.fast_said, args=(NEEDS, "" if speed == "fast" else self.noted), daemon=True).start()

    def _asked(self, event: dict) -> None:
        """A request of the process: her server's own answers at once (its start and its list of her tools); a call of
        one of them goes to the turn, which hands it to the session; anything else is refused."""
        request, ident = event.get("request") or {}, str(event.get("request_id") or "")
        message = request.get("message") or {}
        method = message.get("method", "")
        if request.get("subtype") != "mcp_message" or request.get("server_name") != SERVER:
            self.reply(ident, error=f"not offered: {request.get('subtype')}")
        elif method == "tools/call":
            params = message.get("params") or {}
            self.events.put_nowait({"type": "tool_call", "request_id": ident, "rpc": message.get("id"),
                                    "name": str(params.get("name") or ""), "arguments": params.get("arguments") or {}})
        elif method == "initialize":
            self.reply(ident, message.get("id"), {
                "protocolVersion": (message.get("params") or {}).get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER, "version": "1"}})
        elif method == "tools/list":
            self.reply(ident, message.get("id"), {"tools": list(self.tools.values())})
        else:  # (notifications/initialized and the like: nothing to say)
            self.reply(ident, message.get("id"), {})

    @staticmethod
    def _response(ident: str, rpc=None, result: dict | None = None, error: str = "") -> dict:
        return {"type": "control_response", "response": (
            {"subtype": "error", "request_id": ident, "error": error} if error else
            {"subtype": "success", "request_id": ident,
             "response": {"mcp_response": {"jsonrpc": "2.0", "id": rpc, "result": result or {}}}})}

    def reply(self, ident: str, rpc=None, result: dict | None = None, *, error: str = "") -> None:
        """Answers one of its requests of her server's own (its start, its list) as soon as it can be sent."""
        task = asyncio.ensure_future(self.send(self._response(ident, rpc, result, error)))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())

    async def answer(self, call: dict, output: str, failed: bool = False, pictures=()) -> None:
        """A call it asked for, answered with what the session's tool gave (or that it was not run) and its pictures,
        before anything sent to it after."""
        shown = [{"type": "image", "data": p["source"]["data"], "mimeType": p["source"]["media_type"]} for p in pictures]
        await self.send(self._response(call["request_id"], call["rpc"],
                                       {"content": [{"type": "text", "text": output}, *shown], "isError": failed}))

    def fits(self, tools: dict) -> bool:
        """Whether a request's tools are all ones it was given, as they were: else it would not know them."""
        return all(self.tools.get(name) == schema for name, schema in tools.items())

    def _ended(self) -> None:
        self.dead = True
        for future in self.pending.values():
            if not future.done():
                future.set_exception(APIConnectionError("her Claude process ended", retryable=False))
        self.pending.clear()
        self.events.put_nowait(None)
        self.stop()

    async def send(self, value: dict) -> None:
        proc = self.proc
        if proc is None or self.dead:
            raise APIConnectionError("her Claude process ended", retryable=False)
        line = (json.dumps(value, separators=(",", ":")) + "\n").encode()

        def write() -> None:
            proc.stdin.write(line)
            proc.stdin.flush()
        try:
            await asyncio.to_thread(write)
        except (OSError, ValueError):
            self.dead = True
            raise APIConnectionError("her Claude process ended", retryable=False) from None

    async def control(self, request: dict, wait: float) -> dict:
        ident = str(uuid.uuid4())
        future = self.loop.create_future()
        self.pending[ident] = future
        await self.send({"type": "control_request", "request_id": ident, "request": request})
        try:
            response = await asyncio.wait_for(future, wait)
        except asyncio.TimeoutError:
            self.pending.pop(ident, None)
            raise APITimeoutError(f"her Claude process did not acknowledge {request.get('subtype')}",
                                  retryable=False) from None
        if response.get("subtype") != "success":
            raise APIConnectionError(f"her Claude process refused {request.get('subtype')}", retryable=False)
        return response

    async def ready(self, until: float) -> None:
        """Started and acknowledged, within the attempt's time; its own failure, typed, else."""
        try:
            await asyncio.wait_for(asyncio.shield(self.started), max(0.0, until - time.monotonic()))
        except asyncio.TimeoutError:
            raise APITimeoutError("her Claude process was not ready in time", retryable=False) from None
        except Exception as error:  # noqa: BLE001 (its handshake failed: the process is no use)
            self.stop()
            raise error if isinstance(error, (APIStatusError, APIConnectionError)) else \
                APIConnectionError(f"her Claude process did not start ({type(error).__name__})", retryable=False) from None
        if self.failure is not None:
            raise self.failure
        if self.dead:
            raise APIConnectionError("her Claude process ended", retryable=False)

    # (what it has seen)
    def holds(self, items) -> bool:
        """Whether everything it saw that must last is still there, as it was: else it would answer from what is no longer
        so (a message forgotten or corrected), and a new process starts."""
        now = {item.id: _digest(item) for item in items}
        draft = self.asked[1] if self.unheard(now) else ""
        return all(now.get(ident) == self.known[ident] for ident in self.lasting if ident != draft) and \
            all(now[ident] == digest for ident, digest in self.known.items() if ident in now)

    def unheard(self, now) -> bool:
        """Whether its last answer was a draft thrown away: cut off before it was ever put in line to be spoken, its words
        and theirs then never part of the conversation (`now`: the ids there)."""
        speech, words, _ = self.asked
        return speech is not None and not speech.scheduled and (speech.interrupted or speech.done()) and words not in now

    def drop_draft(self, items) -> tuple[list, frozenset]:
        """That draft is no part of what must last; its notes, still in front of it (the second), are not sent again."""
        _, words, notes = self.asked
        self.lasting.discard(words)
        self.asked, self.said = (None, "", frozenset()), ""
        return [i for i in items if not (_note(i) and _message_text(i) in notes)], notes

    def new(self, items) -> list:
        """What it has not seen yet, in order; her own last reply, as it said it, is already its own."""
        fresh = [item for item in items if item.id not in self.known]
        for item in fresh:
            if item.type == "message" and item.role == "assistant":
                if self.said and not getattr(item, "interrupted", False) \
                        and _message_text(item).strip() == soul.unmarked(self.said).strip():
                    self.saw([item])
                    fresh = [i for i in fresh if i is not item]
                break  # (only the first reply after its own can be its own)
        return fresh

    def again(self, items, turn: str) -> None:
        """Seen again in a later turn: it lasts from now (a note made for one turn is never seen in another; the steps of
        one turn, a hand-off and the step after it, all carry that turn's notes)."""
        self.lasting |= {item.id for item in items if item.id in self.known and self.when.get(item.id) != turn}

    def saw(self, items, turn: str = "") -> None:
        for item in items:
            if item.id not in self.known:
                self.known[item.id] = _digest(item)
                self.when[item.id] = turn
                # (words asked about while a reply is only paused come again in the talk itself, or never)
                if not _note(item) and not _shown(item) and not (getattr(item, "extra", None) or {}).get("paused"):
                    self.lasting.add(item.id)

    # (its turns)
    def _rest(self) -> None:
        if self.idle is not None:
            self.idle.cancel()
        if not self.alone and not self.dead:
            self.idle = self.loop.call_later(IDLE, self._idle)

    def _idle(self) -> None:
        if not self.turn.locked():
            self.retire()

    def busy(self) -> None:
        if self.idle is not None:
            self.idle.cancel()
            self.idle = None

    def done(self) -> None:
        self.turn.release()
        if self.alone or self.retired and not self.waited:
            self.stop()
        else:
            self._rest()

    def abandon(self) -> None:
        """A turn cut off before its end (a barge-in, a stop, its time out): the process is asked to stop the answer
        (interrupt) and kept for the next turn once it has ended it; one that does not end it in DRAIN_WAIT is stopped."""
        async def drain() -> None:
            try:
                if not self.dead:
                    with contextlib.suppress(Exception):
                        await self.send({"type": "control_request", "request_id": str(uuid.uuid4()),
                                         "request": {"subtype": "interrupt"}})
                    until = time.monotonic() + DRAIN_WAIT
                    while True:
                        event = await asyncio.wait_for(self.events.get(), max(0.0, until - time.monotonic()))
                        if event is None or event.get("type") == "result":
                            break
                        if event.get("type") == "tool_call":  # (never left waiting: not run)
                            await self.answer(event, "Not run: the answer was stopped.", failed=True)
            except Exception:  # noqa: BLE001 (it did not end the answer: no use for the next turn)
                self.stop()
            finally:
                self.done()
        self.draining = asyncio.ensure_future(drain())

    def retire(self) -> None:
        """Replaced (or idle): stopped now if no turn runs on it or waits for it, else behind that turn. (They typed as the app
        opened, Talk came on while this still started, and it was ended under their question: no answer.)"""
        self.retired = True
        if not self.turn.locked() and not self.waited:
            self.stop()

    def stop(self) -> None:
        self.dead = True
        if self.idle is not None:
            self.idle.cancel()
            self.idle = None
        proc, folder = self.proc, self.folder
        self.folder = ""
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.stdin.close()
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            threading.Thread(target=proc.wait, name="claude-mind-reap", daemon=True).start()
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _private_write(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(text)


@atexit.register
def _stop_all() -> None:
    for claude in list(_LIVE):
        with contextlib.suppress(Exception):
            claude.stop()


# -- The mind ------------------------------------------------------------------------------------------------------

class ClaudePlan(lk_llm.LLM):
    """Her mind on your Claude subscription, through the Claude Code CLI: one warm process for her conversation (warm),
    each request answered as a stream (LiveKit's interface). backed: her backup waits behind it, so a first word is
    waited for in the attempt's own time; standing alone, up to QUEEN_ALONE_WAIT."""

    def __init__(self, *, model: str, effort: str | None = None, backed: bool = False) -> None:
        super().__init__()
        from core.helpers import nearest
        self._model, self._backed = model, backed
        self._effort = effort if effort in EFFORTS else nearest("claude", effort or "low")
        if self._effort not in EFFORTS:
            self._effort = "low"
        self._claude: _Claude | None = None
        # Ten simultaneous written turns used 2.2 GiB including the bridge. Never exceed that burst on 8 GB.
        self._writing = asyncio.Semaphore(10) if os.environ.get("SMALL_MAC_TIER") == "8" else contextlib.nullcontext()
        self.whole = list  # (her conversation's own list of tools, named by warm(); none until then)
        self.record = None  # (her conversation's own record, named by warm(): each reply's times go there, _Turn._keep)

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return PROVIDER

    def warm(self, instructions: str, chat_ctx=None, tools=None) -> None:
        """Her conversation's process, started now with these instructions, the conversation so far (no model call) and
        the session's tools: nothing when the one there already holds exactly that. Called as a conversation opens and
        as her instructions change (Queen), so their first words find it ready."""
        items = [i for i in (chat_ctx.items if chat_ctx is not None else []) if i.id != INSTRUCTIONS_ID]
        given = schemas(tools)
        held = self._claude
        if held is not None and not held.dead and not held.retired and held.instructions == instructions \
                and held.holds(_said(items)) and held.fits(given):
            return
        settled = lk_llm.ChatContext(list(items))
        attachments.settle(settled)  # (as a reply's own copy: only the pictures she still has before her)
        seed = [now if _pictures(was) else was for was, now in zip(items, settled.items)]
        first = next((n for n, item in enumerate(seed) if _pictures(item)), len(seed))
        self._claude = _Claude(instructions, self._model, self._effort, seed[:first], tools=given)
        if held is not None:
            held.retire()

    def ended(self) -> bool:
        """Whether her conversation's process stood ready and has ended since (idle, or cut off). One that did not come to that is
        their next turn's to try: here it would be started again at every sound."""
        held = self._claude
        return held is not None and held.stood and (held.dead or held.retired)

    def stand_ready(self, instructions: str) -> None:
        """Another process in place of the one that ended, started as their next words would start it (_for), and told the
        conversation with them."""
        self._claude.retire()
        self._claude = _Claude(instructions, self._model, self._effort, tools=schemas(self.whole()))

    def _for(self, chat_ctx, tools: dict, retry: tuple[str, str] | None = None, writer=None) -> tuple[_Claude, list, bool]:
        """The process a request goes to, its context, and whether that process is the request's own (stopped after it):
        her conversation's next step goes to the warm one (what it is sent is decided once its turn is taken: _Turn);
        anything else to one of its own."""
        items = list(chat_ctx.items)
        head = items[0] if items else None
        if head is None or head.type != "message" or head.id != INSTRUCTIONS_ID:
            lead = 0
            while lead < len(items) and items[lead].type == "message" and items[lead].role in ("system", "developer"):
                lead += 1
            system = "\n\n".join(_message_text(i) for i in items[:lead])
            return self._alone(system, tools, retry), _said(items[lead:]), True
        instructions, rest = _message_text(head), _said(items[1:])
        held = self._claude
        # Reserve the kept process through startup and any outstanding tool call.
        # The next request on it picks up the other exchange by item id in new().
        if writer is not None and held and held.writer is not None and held.writer is not writer and (
                held.waited or held.turn.locked() or held.open and not held.writer.done()):
            return self._alone(instructions, tools, retry), rest, True
        if (retry or held is None or held.dead or held.retired or held.instructions != instructions
                or not held.holds(rest) or not held.fits(tools)):
            if held is not None:
                held.retire()
            # (a reply leaves out tools that are not for it: started with those alone, it was started anew for the next one)
            held = self._claude = _Claude(instructions, self._model, self._effort,
                                          tools={**schemas(self.whole()), **tools}, retry=retry)
        if not held.waited and not held.turn.locked() and not held.open:
            held.writer = writer
        return held, rest, False

    def _alone(self, system: str, tools: dict | None = None, retry: tuple[str, str] | None = None) -> _Claude:
        return _Claude(system, self._model, self._effort, alone=True, tools=tools, retry=retry)

    def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, parallel_tool_calls=NOT_GIVEN,
             tool_choice=NOT_GIVEN, extra_kwargs=NOT_GIVEN) -> "_Turn":
        stream = _Turn(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)
        stream.sent = asyncio.Event()
        return stream

    async def aclose(self) -> None:
        held, self._claude = self._claude, None
        if held is not None:
            held.retire()
        await super().aclose()


class _Turn(lk_llm.LLMStream):
    async def _run(self) -> None:
        """The turn, on the sign-in its process runs on. Refused there by its provider before a word of hers was shown
        (the account marked as a Worker's refusal marks it: _stream), the same turn goes on at once with their next Claude
        account not resting; none left, it fails as before and her backup answers."""
        from brain import queen
        speech = queen._speech_now()
        written = getattr(speech, "_typed_line", None) or (
            hasattr(speech, "_reply_turn") and not getattr(speech, "_telegram_voice", False))
        writer = speech if written and self._chat_ctx.items and self._chat_ctx.items[0].id == INSTRUCTIONS_ID else None
        async with self._llm._writing if writer is not None else contextlib.nullcontext():
            await self._request(writer)

    async def _request(self, writer) -> None:
        from brain import queen
        from core import accounts
        mind: ClaudePlan = self._llm
        own = self._conn_options.timeout
        began = time.monotonic()
        tried: set[str] = set()
        retry = None
        self._positions = {NEEDS: 1}
        routes = await asyncio.to_thread(_options, mind._backed, self._positions)
        if routes is None:
            raise APIStatusError("her Claude mind is at its limit", status_code=429, retryable=False)
        # The startup check already allows for the handoff. Chat extends its idle timer here.
        handoff = handoff_wait(own, routes)
        until = began + (own if mind._backed else max(own, queen.QUEEN_ALONE_WAIT))
        if handoff and not mind._backed:
            if queen._STEP.get() is None:
                until = began + own
            else:
                queen._step_waits_past(until - time.monotonic() + handoff)
        held = mind._claude
        if routes and held and held.stood and not held.open and held.route != routes[0]:
            retry = await asyncio.to_thread(account)
        while True:
            try:
                await self._once(until, retry, writer, len(routes) > len(tried) + 1)
                return
            except _Refused as refused:
                if not refused.status and not refused.detail and not isinstance(refused, (_Slow, _Empty)):
                    await accounts.during_question_async(accounts.down, refused.route, ask=_turn(self._chat_ctx.items))
                tried.add(refused.route)
                # Do not rely on the account file having recorded this turn's refusal. Start on the sign-in we choose.
                retry = await asyncio.to_thread(account, frozenset(tried))
                nxt = _route(retry[0])
                if refused.status == 429:  # (asked just now: not again before LIMIT_ASKED, _all_at_limit)
                    _limit_asked[refused.route] = time.monotonic()
                if refused.worded or nxt in tried or await asyncio.to_thread(accounts.resting, nxt):
                    if isinstance(refused, _Empty):
                        return  # The observer sees the original empty finish and retries once.
                    if (step := queen._STEP.get()) is not None:
                        step["refused_route"] = refused.route  # This reply only, never the attempt log.
                    if not refused.status:
                        raise APIConnectionError("her Claude mind gave no answer", retryable=False) from None
                    error = APIStatusError("her Claude mind was refused", status_code=refused.status, retryable=False)
                    error.refusal = refused.detail
                    raise error from None
                if not refused.status and time.monotonic() >= until:
                    # Accepted but never answered. Give the next sign-in one short attempt.
                    until = time.monotonic() + handoff
                log.warning("her Claude mind: its account was refused (%s); the same turn goes on with the next one",
                            refused.status)

    async def _once(self, until: float, retry: tuple[str, str] | None, writer, another: bool) -> None:
        from brain import queen
        attempt = queen._MIND_ATTEMPT.get()
        if attempt is not None:
            attempt.pop("_sent_route", None)
        mind: ClaudePlan = self._llm
        self._offered = schemas(self._tools)
        claude, items, alone = mind._for(self._chat_ctx, self._offered, retry, writer)
        if not alone and (ending := claude.draining) is not None and not ending.done():  # (a turn cut off just now)
            await asyncio.wait([ending], timeout=min(ENDING_WAIT, max(0.0, until - time.monotonic())))
            if not ending.done():
                claude.retire()  # (stopped once it ends, at the latest after DRAIN_WAIT)
            claude, items, alone = mind._for(self._chat_ctx, self._offered, retry, writer)
        request = "claude_" + uuid.uuid4().hex[:16]
        another = another and not claude.open
        await self._take(claude, until, alone, writer, another)
        while (writer is not None or claude.writer is not None) and claude.open and (owner := claude.asked[0]) \
                and owner is not queen._speech_now() and not owner.done() and not owner.interrupted:
            # A tool may have opened while we waited. Only the reply that called it can answer it.
            claude.done()
            try:
                await asyncio.wait_for(asyncio.shield(owner), max(0, until - time.monotonic()))
            except asyncio.TimeoutError:
                raise APITimeoutError("her tool was still busy", retryable=False) from None
            await self._take(claude, until, alone, writer)
        claude.writer = writer
        turn = _turn(items)
        output = told = None
        noted: frozenset = frozenset()
        if not alone:
            draft = claude.unheard({i.id for i in items})
            rest, items = items, claude.new(items)
            if draft:
                (items, noted), told = claude.drop_draft(items), UNHEARD
            if claude.open is not None:  # (the call it asked for: its output, if this request brings it, answers it)
                call_id = claude.open["call_id"]
                mine = [i for i in items if i.type in ("function_call", "function_call_output")
                        and getattr(i, "call_id", "") == call_id]
                shown = [i for i in items if _shown(i) and i.extra["call_id"] == call_id]  # (this step's only)
                output = next((i for i in mine if i.type == "function_call_output"), None)
                claude.saw(mine, turn)  # (never told again as words: it made the call, and hears its output now)
                items = [i for i in items if i not in mine and i not in shown]
            if items or output is not None:
                claude.again(rest, turn)  # (what is new is marked seen once it is sent)
            else:  # (asked whole again: a repeat, never her next step; the warm process never hears it)
                claude.done()
                claude, items, alone = mind._alone(claude.instructions, self._offered, retry), rest, True
                await self._take(claude, until, alone)
        finished = self._ended = False
        claude.busy()
        try:
            if claude.dead:
                raise APIConnectionError("her Claude process ended", retryable=False)
            if claude.open is not None and not alone:
                call, claude.open = claude.open, None
                if output is not None:
                    await self._still_on(claude)
                    await claude.answer(call, output.output, bool(getattr(output, "is_error", False)),
                                        [p for i in shown for p in _pictures(i)])
                else:  # (interrupted before it ran, or the session went on without it: never left waiting)
                    await claude.answer(call, "Not run.", failed=True)
                claude.said = ""
                if output is not None and not items:  # (the same answer goes on, with the call's output)
                    finished = await self._stream(claude, request, until)
                    return
                await self._end_answer(claude, until)  # (their new words come first: the old answer ends here)
            while not claude.events.empty():  # (nothing of an earlier turn is this one's)
                event = claude.events.get_nowait()
                if event is None:
                    raise APIConnectionError("her Claude process ended", retryable=False)
                if event.get("type") == "tool_call":
                    await claude.answer(event, "Not run.", failed=True)
            claude.said = ""
            await self._still_on(claude)
            await claude.send(_frame(_content(items, told)))
            self.sent.set()
            if attempt is not None:
                attempt["_sent_route"] = claude.route
            if not alone:
                claude.asked = queen._speech_now(), turn, noted | {_message_text(i) for i in items if _note(i)}
                claude.saw(items, turn)
            try:
                finished = await self._stream(claude, request, until, another)
            except APITimeoutError:
                if not another or claude.said:
                    raise
                claude.retire()
                raise _Slow(0, claude.route, False) from None
        finally:
            if finished or self._ended:  # (its result came, refused or not: the turn is over, nothing to interrupt)
                claude.done()
            else:
                claude.abandon()

    @staticmethod
    async def _end_answer(claude: _Claude, until: float) -> None:
        """Ends the answer the process is still giving (after a call answered as not run, or before their newer words):
        interrupted, its rest never shown, every call it still asks for answered as not run."""
        await claude.send({"type": "control_request", "request_id": str(uuid.uuid4()),
                           "request": {"subtype": "interrupt"}})
        while True:
            try:
                event = await asyncio.wait_for(claude.events.get(), max(0.05, min(DRAIN_WAIT, until - time.monotonic())))
            except asyncio.TimeoutError:
                claude.stop()
                raise APITimeoutError("her Claude process did not end its last answer", retryable=False) from None
            if event is None:
                claude.dead = True
                raise APIConnectionError("her Claude process ended", retryable=False)
            if event.get("type") == "tool_call":
                await claude.answer(event, "Not run.", failed=True)
            elif event.get("type") == "result":
                return

    @staticmethod
    async def _still_on(claude: _Claude) -> None:
        """Right before anything of theirs goes out: the account can be turned off while this turn waited for the process."""
        if await asyncio.to_thread(_off, claude.route):
            claude.stop()
            raise _Refused(401, claude.route, False)

    @staticmethod
    def _silent_until(until: float, share: float = .5) -> float:
        from brain import queen
        now = time.monotonic()
        return now + min(queen.SILENT_WAIT * share, (until - now) / 2)

    @staticmethod
    async def _take(claude: _Claude, until: float, alone: bool, writer=None, another=False) -> None:
        """The process ready and its turn taken, within the attempt's time; stopped if it was the request's own. One that is
        replaced meanwhile (_Claude.retire) still answers this turn, under the instructions it was asked with. Two that wait
        for its start take their turns as they were asked: nothing stands between its being ready and the turn."""
        claude.waited += 1
        taken = False
        try:
            try:
                await claude.ready(_Turn._silent_until(until) if another else until)
            except APITimeoutError:
                if not another:
                    raise
                claude.retire()
                raise _Slow(0, claude.route, False) from None
            except (NotSignedIn, APIConnectionError) as error:
                if claude.failure is not error:
                    raise
                raise _Refused(401 if isinstance(error, NotSignedIn) else 0, claude.route, False) from None
            try:
                taken = await asyncio.wait_for(claude.turn.acquire(), max(0.05, until - time.monotonic()))
            except asyncio.TimeoutError:
                if (writer is None and claude.writer is None) or (claude.draining is not None and not claude.draining.done()):
                    claude.stop()
                raise APITimeoutError("her Claude process was still busy", retryable=False) from None
            if await asyncio.to_thread(_off, claude.route):  # (turned off since this process started)
                claude.retire()
                raise _Refused(401, claude.route, False)
        except BaseException:
            if taken:
                claude.done()
            if alone:
                claude.stop()
            raise
        finally:
            claude.waited -= 1
            if claude.retired:  # (called off or failed: ended with the last that waited; one whose turn was taken stays)
                claude.retire()

    async def _stream(self, claude: _Claude, request: str, until: float, another=False) -> bool:
        """Her words as the process gives them, until its turn's result. True when it ended on its own."""
        from brain import queen
        worded = streamed = False
        from core import facts
        error = reset = None
        assistant = {}
        account = "added" if "@" in claude.route else "own"
        position = self._positions.get(claude.route)
        block = False
        self._split = {"sent_at": time.time()}
        # Allow a four-second first word after send. A header never restarts this clock.
        deadline = self._silent_until(until, share=.7) if another else until
        while True:
            wait = queen.QUEEN_IDLE_WAIT if worded else deadline - time.monotonic()
            try:
                event = await asyncio.wait_for(claude.events.get(), max(0.0, wait))
            except asyncio.TimeoutError:
                raise APITimeoutError("her Claude mind gave no word in time" if not worded else
                                      "her Claude mind stopped mid-answer", retryable=False) from None
            if event is None:
                claude.dead = True
                raise APIConnectionError("her Claude process ended", retryable=False)
            kind = event.get("type")
            if kind == "tool_call":
                if event["name"] not in self._offered:  # (one this request leaves out: refused, the answer goes on)
                    await claude.answer(event, f"{event['name']} is not available for this reply.", failed=True)
                    continue
                if claude.alone:  # (a request of its own ends with its answer: the call is the session's to run)
                    await claude.answer(event, "Not run here.", failed=True)
                call_id = "claude_call_" + uuid.uuid4().hex[:16]
                claude.open = None if claude.alone else {**event, "call_id": call_id}
                self._event_ch.send_nowait(ChatChunk(id=request, delta=ChoiceDelta(role="assistant", tool_calls=[
                    lk_llm.FunctionToolCall(name=event["name"], arguments=json.dumps(event["arguments"]),
                                            call_id=call_id)])))
                self._ended = True  # (its answer waits on the session's tool: nothing to interrupt)
                self._keep(claude, request, event)
                return True
            if kind == "stream_event":
                inner = event.get("event") or {}
                delta = inner.get("delta") or {}
                if inner.get("type") == "content_block_start":
                    content = inner.get("content_block") or {}
                    block = content.get("type") == "text"  # Keep the boundary for spacing even before the first delta.
                    if not block or content.get("text"):
                        deadline = until
                        self._split.setdefault("ttft_ms", None)
                elif inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and delta.get("text"):
                    streamed = worded = True
                    self._word(claude, request, delta["text"], apart=block)
                    block = False
                elif inner.get("type") == "message_start":
                    streamed = False
                    if not worded and event.get("ttft_ms") is not None:
                        deadline = until
                        self._split["ttft_ms"] = event["ttft_ms"]
                elif inner.get("type") == "message_delta":
                    self._split["message_delta_at"] = time.time()
            elif kind == "rate_limit_event":  # (its provider's own reset, when it refuses for a limit)
                info = event.get("rate_limit_info") or {}
                if not isinstance(info, dict):
                    continue
                facts.window(PROVIDER, info, account, position=position)
                if info.get("status") == "rejected" and isinstance(info.get("resetsAt"), (int, float)):
                    reset = info["resetsAt"]
            elif kind == "assistant":
                if event.get("error"):
                    assistant = event
                    error = event["error"]
                    continue
                if not streamed:  # (its words came whole, not as they were made)
                    for whole in (event.get("message") or {}).get("content") or []:
                        if isinstance(whole, dict) and whole.get("type") == "text" and whole.get("text"):
                            worded = True
                            self._word(claude, request, whole["text"], apart=True)
            elif kind == "result":
                self._ended = True
                self._usage(request, event.get("usage") or {})
                self._split["result_at"] = time.time()
                self._keep(claude, request, event)
                from core import accounts, helpers
                details = accounts.refusal(version=claude.version, plan=claude.plan)
                route = dict(who=PROVIDER, account=account, position=position, model=facts.model(claude.model),
                             effort=facts.choice(claude.effort, facts.EFFORT), actual=getattr(claude, "actual", None),
                             thinking=getattr(claude, "thinking", None), source=getattr(claude, "source", None))
                facts.changed("program", (PROVIDER, position), **route, program_version=details["program_version"], plan_kind=details["plan_kind"])
                if event.get("is_error") or error:
                    body, native = facts.response(assistant, event)
                    # Preserve the original retry decision. Only a supplied number is a provider status.
                    status = event.get("api_error_status")
                    status = status if isinstance(status, int) else ERRORS.get(str(error or ""))
                    if status in (401, 403):
                        which = claude.route.partition("@")[2]  # (refused for its sign-in: checked again at the next start)
                        (helpers._signed_in_added.get(which, {}) if which else helpers._signed_in)["at"] = -1e9
                    failure = accounts.failure_of(status, subscription=True)
                    if failure:
                        claude.retire()
                    from settings import runtime
                    plan = claude.plan or (await accounts.during_question_async(runtime.plan_of, "claude") if "@" not in claude.route else "")
                    detail = accounts.refusal(body, code=error, version=claude.version, plan=plan)
                    reason = accounts.advice_reason(detail, native)
                    await accounts.during_question_async(accounts.down, claude.route, failure, until=reset,
                                                         ask=_turn(self._chat_ctx.items), reason=reason,
                                                         status=status, quote=native.get("quote"))
                    row = queen._MIND_ATTEMPT.get()
                    await accounts.during_question_async(facts.fact, "refusal", **route, **detail, **native,
                                                         step=facts.step.get(), app=status if status != native["http"] else None,
                                                         ms=round(1000 * (time.time() - self._split["sent_at"])),
                                                         link=row.get("link") if row else None)
                    raise _Refused(status or 0, claude.route, worded or bool(claude.said), detail)
                if not worded and not claude.said and not any(i.type == "function_call_output" for i in self._chat_ctx.items[-1:]) \
                        and not (queen._WAITING.get() or {}).get("paused"):  # (silence they asked for is an answer, not a failed account)
                    raise _Empty(0, claude.route, False)
                from core import accounts
                await accounts.during_question_async(_answered, claude.route)
                return True

    def _word(self, claude: _Claude, request: str, text: str, *, apart: bool = False) -> None:
        if apart and claude.said and not claude.said[-1].isspace() and not text[0].isspace():
            text = " " + text  # (it thought again in between: "on the list.So, rope or wood?" is two sentences)
        self._split.setdefault("first_text_at", time.time())
        self._split["last_text_at"] = time.time()
        claude.said += text
        self._event_ch.send_nowait(ChatChunk(id=request, delta=ChoiceDelta(role="assistant", content=text)))

    def _usage(self, request: str, usage: dict) -> None:
        number = lambda name: int(usage.get(name) or 0)  # noqa: E731
        given, read, wrote, out = (number("input_tokens"), number("cache_read_input_tokens"),
                                   number("cache_creation_input_tokens"), number("output_tokens"))
        if not (given or read or wrote or out):
            return
        prompt = given + read + wrote
        self._event_ch.send_nowait(ChatChunk(id=request, usage=CompletionUsage(
            completion_tokens=out, prompt_tokens=prompt, prompt_cached_tokens=read, cache_creation_tokens=wrote,
            cache_read_tokens=read, total_tokens=prompt + out)))

    def _keep(self, claude: _Claude, request: str, event: dict) -> None:
        """Where a reply's time went, one row beside its other numbers (Queen.record), found by its request and its reply:
        our own clock (_at, s since 1970), the program's (_ms, from the start of its turn; a request that brings a tool's
        output goes on in the turn that called it), and how much she said. Numbers alone, never a word; one the program does
        not give is left out."""
        if self._llm.record is None:
            return
        with contextlib.suppress(Exception):  # (never in the way of her reply)
            spent = (event.get("usage") or {}).get("output_tokens_details") or {}
            # (each by itself, however short: her voice is given one under 20 characters with the next, speech/tokenizer.py)
            said = tokenize.blingfire.SentenceTokenizer(min_sentence_len=1).tokenize(soul.unmarked(claude.said))
            numbers = {**self._split, "time_to_request_ms": event.get("time_to_request_ms"),
                       "ttft_stream_ms": event.get("ttft_stream_ms"), "thinking_tokens": spent.get("thinking_tokens"),
                       "first_sentence_chars": len(said[0]) if said else None, "sentences": len(said)}
            self._llm.record("mind_split", request=request, **{name: round(number, 3) for name, number in numbers.items()
                                                               if isinstance(number, (int, float))})


# -- Her chain and her conversation ----------------------------------------------------------------------------------

def _for_good(llm, error: APIStatusError) -> bool:
    """Whether its provider's refusal stands for this answer, by its status alone: the sign-in or key not taken, or a plan
    that ran out or is at its limit. (A key's 429 is how fast it is asked, and passes by itself: asked again as before.)"""
    from brain import queen
    from core import accounts
    plan = isinstance(llm, (ClaudePlan, queen._ChatGPTPlan, queen._GrokPlan))
    if plan and error.status_code == 400:  # Retrying this same request cannot correct it.
        return True
    failure = accounts.failure_of(error.status_code, subscription=plan)
    return bool(failure) and (plan or accounts.kind(failure) != "limited")


def _handed_on() -> bool:
    """Whether this attempt was ended early because it showed nothing and another mind was ready (queen._until_taken)."""
    from brain.queen import _MIND_ATTEMPT
    return bool((_MIND_ATTEMPT.get() or {}).get("silent"))


def own_recovery(chain, attended=lambda: True, answer=lambda: None) -> None:
    """Her chain: an online mind set aside by a failure is asked first again by the next request someone waits on
    (attended(), read where the request is made), and is said back the moment it gives a word again. LiveKit's
    background probe is never run for these minds (it repeats a whole request on their account and throws the answer away).
    - Availability is read and set where LiveKit reads it, at the start of the request's own run, so a request opened
      while another one's attempt is failing still asks the mind.
    - When every mind of the chain is set aside, LiveKit already asks each in order: nothing is changed then, so a
      backup set aside is never skipped behind an online mind that fails again.
    - A request nobody waits on (a check-in) is answered by the chain as it stands: it neither asks a mind set aside
      nor spends its recovery.
    - A mind asked as this request's recovery attempt is asked once in it, as any request to that mind is asked (its
      own transport rules included); LiveKit's retry of the whole request does not ask it again.
    - A mind its provider refused for good (_for_good) is not asked again for the same answer (answer(): the reply being
      made, its later steps too), and a request each of them refused so ends at once. (A plan that ran out was asked round
      after round, and the person waited 34 s to read that there was no reply.)"""
    from livekit.agents.llm.fallback_adapter import AvailabilityChangedEvent
    from livekit.plugins import openai
    keyed = sys.modules.get("livekit.plugins.anthropic")  # (loaded only where a mind may be asked through it: brain/queen.py)

    # (the local mind uses Chat Completions; the Responses type includes the xAI and ChatGPT plan transports)
    online = {mind: status for mind, status in zip(chain._llm_instances, chain._status)
              if isinstance(mind, (ClaudePlan, openai.responses.LLM, *((keyed.LLM,) if keyed else ())))}
    if not online:
        return
    chat = chain.chat
    awaiting: set = set()  # (asked again after being set aside, and not yet heard: said back on its first word)
    latest: dict = {}  # (the replies made last: what each mind's provider said of it for good)

    def asked(**kwargs):
        recovers = attended()
        refused: dict = {}
        if (making := answer()) is not None:  # (a request of no reply, beside one, has its own)
            refused = latest.setdefault(making, refused)
            while len(latest) > 8:
                latest.pop(next(iter(latest)))
        stream = chat(**kwargs)
        recover, generate, run = stream._try_recovery, stream._try_generate, stream._run
        recovering: set = set()  # (the minds this request asks as their recovery attempt)
        tried: set = set()  # (and those it has asked once)
        started = False

        async def run_once() -> None:
            nonlocal started
            if not started:  # (nothing awaited before LiveKit's own run reads the same availability)
                started = True
                aside = {mind for mind, status in online.items() if not status.available and mind not in refused}
                if recovers and aside:
                    recovering.update(aside)
                    awaiting.update(aside)
                    if any(status.available for status in chain._status):
                        for mind in aside:
                            online[mind].available = True
            try:
                await run()
            except APIConnectionError as error:  # (LiveKit's own word that every mind of the chain failed)
                if all(mind in refused for mind in chain._llm_instances):
                    error.retryable = False
                raise
        stream._run = run_once

        def try_recovery(llm) -> None:
            if llm not in online:
                recover(llm)
        stream._try_recovery = try_recovery

        async def try_generate(*, llm, check_recovery=False):
            if llm in refused:
                raise refused[llm]
            if llm in tried:
                raise APIConnectionError("Asked once already as this request's recovery attempt.", retryable=False)
            if llm in recovering:
                tried.add(llm)
            handed = _handed_on()
            try:
                async for chunk in generate(llm=llm, check_recovery=check_recovery):
                    if llm in awaiting and chunk.has_response():
                        awaiting.discard(llm)
                        online[llm].available = True
                        chain.emit("llm_availability_changed", AvailabilityChangedEvent(llm=llm, available=True))
                    yield chunk
            except APIStatusError as error:
                if llm in online and _for_good(llm, error):
                    refused[llm] = error
                raise
            finally:
                if _handed_on() and not handed:  # (ended early for the next one, not heard out: asked again if that one fails)
                    tried.discard(llm)
        stream._try_generate = try_generate
        return stream
    chain.chat = asked


def _answers_first(minds: list):
    """The mind of her chain that will answer: her chosen one, or, while its subscription is known to be at its limit or
    refused, the next of theirs (brain/queen._next_subscriptions)."""
    from brain import queen
    for mind in minds[:-1]:
        name = (PROVIDER if isinstance(mind, ClaudePlan) else
                "chatgpt_plan" if isinstance(mind, queen._ChatGPTPlan) else
                "xai_plan" if isinstance(mind, queen._GrokPlan) else "")
        if not name or not queen._rests(name):
            return mind
    return minds[-1]


def _minds(queen) -> list:
    """The minds that answer her words here, in their order: a call's own on a call (brain/queen.queen_llm), else her chosen ones."""
    mind = queen.session.llm
    call = getattr(mind, "_call_mind", None)
    if call is not None and getattr(queen, "channel", "") == "call":
        mind = call
    return getattr(mind, "_llm_instances", None) or [mind]


def same_words(mind, items) -> None:
    """The answer begun while a reply was paused is this turn's: its process read these words already, so it goes on with them."""
    if (held := getattr(mind, "_claude", None)) is not None:
        items = _said([item for item in items if item.id != INSTRUCTIONS_ID])
        held.saw(items, _turn(items))


def stand_ready(queen) -> None:
    """They begin to speak (call/agent.py answers_ready): the process of the mind that will answer them stands ready
    again where it has ended, so that no answer waits for its start. The talk itself is never looked at here."""
    from brain.queen import MIND, _rests
    minds = _minds(queen)
    ended = [each for each in minds if isinstance(each, ClaudePlan) and each.ended()]
    if not ended or MIND["aside"]:  # (aside: her backup answers now)
        return
    first, by = _answers_first(minds), MIND["by"]
    if first in ended and (by is None or by[0] == PROVIDER) and not _rests(PROVIDER):
        first.stand_ready(queen.instructions)


def first_sentence(queen):
    """What her session tells of its voice, read for one number: when a reply's first sentence was given to it, as LiveKit
    counts each request to a voice (from its start to its end). A voice that takes her words as they come has its first
    ones then (streamed). Kept beside the reply's other numbers; _Turn._keep has the rest of its time."""
    last = ""

    def given(ev) -> None:
        nonlocal last
        m = ev.metrics
        if getattr(m, "type", "") == "tts_metrics" and m.speech_id and m.speech_id != last:
            last = m.speech_id
            queen.record("first_sentence", speech=last, at=round(m.timestamp - m.duration, 3), streamed=m.streamed)
    return given


def warm(queen) -> None:
    """Her fast mind's process for this conversation, warmed with her instructions as they stand (ClaudePlan.warm), when
    the mind answering her words here is this one (_minds), or the next one while that is out (_answers_first). Nothing for any
    other mind; never in her way."""
    try:
        minds = _minds(queen)
        first = _answers_first(minds)

        def whole() -> list:
            """The session's tools, as it hands them to each request (LiveKit's own list)."""
            try:
                return lk_llm.ToolContext(queen._get_activity_or_raise().tools).flatten()
            except Exception:  # noqa: BLE001 (not running yet: its first request starts it with its own)
                return []
        for each in minds:
            if isinstance(each, ClaudePlan):
                each.whole, each.record = whole, getattr(queen, "record", None)
        if isinstance(first, ClaudePlan):
            from brain.queen import for_model
            first.warm(queen.instructions, for_model(queen.chat_ctx, call=getattr(queen, "channel", "") == "call"),
                       whole() or None)
    except Exception:  # noqa: BLE001 (no session yet, or another LiveKit: her next turn starts it)
        log.debug("her fast mind was not warmed", exc_info=True)
