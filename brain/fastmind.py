"""Her fast mind on your Claude subscription: one warm Claude Code process per conversation (QUEEN=claude_plan).

It runs on the CLI's own sign-in (Claude Code's, the one her Workers use: settings/catalog SIGN_INS "claude"), never a
key of Light's: what it is started with is a clean environment (settings/store.clean_env). Headless stream-json input
and output, with no tools, no MCP servers, no settings, no slash commands and no session saved; never a permission
bypass. LiveKit's LLM interface, streaming; her backup stands behind it as behind every online mind (brain/queen._chain).

How a warm process holds her conversation without doubling it:
- Its system prompt is fixed for its life: her instructions as they stand, then the conversation so far when it was
  warmed (read when it starts, so no model call), in a private file (0600, in a 0700 folder), never in its arguments.
- Each request sends only what the process has not seen, by LiveKit's item ids: this turn's notes and his words, a reply
  another mind or path gave (cut off: marked so), a hand-off made in her place and its result. Her own reply is already
  in it, as it streamed.
- What it saw and has since changed or gone (a forget, a correction, a message of the record shown anew) starts a new
  process, seeded as it stands now: nothing forgotten stays in a process. So do new instructions (a call after typing,
  her voice changed): the Queen warms the new one at once (Queen.update_instructions), before his next words.
- A turn's notes are new each turn (prepare's, never in her lasting context): they stay in the process's history as
  they were said then, in order, never sent twice.
- A request that is not her conversation's next step (a side question with its own system prompt, the setup check, a
  request repeated whole) is asked of a process of its own, stopped after it; the warm one never hears it.

What it cannot do: call her tools (the CLI runs with none). The words are hers; the hand-off check decides her work as
for any mind that does not decide its own tools (brain/queen.mind_decides), and a tool call written as text is dropped
(brain/queen.written_call). Pictures are not sent: words only.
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
import tempfile
import threading
import time
import uuid
import weakref
from pathlib import Path

from livekit.agents import APIConnectionError, APIStatusError, APITimeoutError
from livekit.agents import llm as lk_llm
from livekit.agents.llm import ChatChunk, ChoiceDelta, CompletionUsage
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN

log = logging.getLogger("fastmind")

PROVIDER = "claude_plan"
NEEDS = "claude-code"  # the account it runs on: the Claude plan her Workers use (core/accounts.route: "plan:claude")
INSTRUCTIONS_ID = "lk.agent_task.instructions"  # LiveKit's own id for her instructions (voice/generation.py)
START_WAIT = 20.0  # s a new process may take to start and acknowledge (its initialize) before it counts as failed
DRAIN_WAIT = 5.0  # s a turn cut off (a barge-in, a stop, its time out) may take to end before its process is stopped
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


def environment() -> dict:
    """What the process is started with: a fresh terminal's environment, no key or token of Light's (clean_env), and the
    CLI's own calls beside the answer off."""
    from settings.store import clean_env
    env = clean_env()
    env.update(DISABLE_NONESSENTIAL_MODEL_CALLS="1", CLAUDE_CODE_DISABLE_TERMINAL_TITLE="1")
    return env


def command(path: str, model: str, effort: str, system: Path) -> list[str]:
    """Headless, streaming in and out, no tools, no MCP servers, no settings, no slash commands, no session saved, and
    never a permission bypass (dontAsk: anything not allowed is refused, and nothing is allowed)."""
    return [path, "--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--model", model, "--effort", effort, "--system-prompt-file", str(system),
            "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
            "--no-session-persistence", "--safe-mode", "--no-chrome", "--permission-mode", "dontAsk"]


def signed_out() -> bool:
    """Whether the Claude Code sign-in was found missing a moment ago (core/helpers' own check, its cache only: never a
    process here, so a call's start is never held by it)."""
    from core import helpers
    seen = helpers._signed_in
    return bool(seen["tool"]) and not seen["ok"] and time.monotonic() - seen["at"] < helpers.SIGNED_OUT_FOR


def usable() -> bool:
    """Whether this mind can be asked now: the CLI is here and its sign-in was not just found missing."""
    return bool(tool()) and not signed_out()


class NotSignedIn(APIStatusError):
    def __init__(self, what: str = "her Claude Code sign-in is needed") -> None:
        super().__init__(what, status_code=401, retryable=False)


# -- Her context, as a process is told it ------------------------------------------------------------------------

def _message_text(item) -> str:
    return "\n".join(c for c in item.content if isinstance(c, str))


def _text(item) -> str:
    if item.type == "message":
        return _message_text(item)
    if item.type == "function_call":
        return item.arguments
    if item.type == "function_call_output":
        return item.output
    return ""


def _digest(item) -> str:
    """What an item says, apart from what each reply's own copy may leave out as it ages (its files' texts and pictures:
    core/attachments.settle): a change here is a change of what was said."""
    if item.type == "message":
        fold = set((getattr(item, "extra", None) or {}).get("fold") or [])
        said = [c for c in item.content if isinstance(c, str) and c not in fold]
        body = json.dumps([item.role, said])
    else:
        body = json.dumps([item.type, getattr(item, "name", ""), _text(item)])
    return hashlib.sha256(body.encode()).hexdigest()


def _render(items, *, last_plain: bool = True) -> str:
    """Items as one user message: each in a tag of its role or kind; his words last, as they are."""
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


def _turn(items) -> str:
    """Which of his turns a request is a step of: his last words' id (a hand-off's step after it keeps them)."""
    return next((i.id for i in reversed(items) if i.type == "message" and i.role == "user"), "")


def _frame(text: str) -> dict:
    return {"type": "user", "session_id": "", "parent_tool_use_id": None, "uuid": str(uuid.uuid4()),
            "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


# -- One Claude Code process ---------------------------------------------------------------------------------------

class _Claude:
    """One process and what it has seen. `instructions` is what its system prompt began with; `known` each item id it
    saw, by digest; `lasting` those that must stay as they are (his words, her replies, calls; a note seen in a later
    turn of his, never only in a later step of the same turn)."""

    def __init__(self, instructions: str, model: str, effort: str, seed=(), *, alone: bool = False) -> None:
        self.instructions, self.model, self.effort, self.alone = instructions, model, effort, alone
        self.seed = _said(seed)
        self.known = {item.id: _digest(item) for item in self.seed}
        self.lasting = set(self.known)
        self.when: dict[str, str] = {}  # each item id it was sent: the turn (his words' id) it was first sent in
        self.said = ""  # its last reply's words, as they streamed
        self.turn = asyncio.Lock()
        self.events: asyncio.Queue = asyncio.Queue()
        self.loop = asyncio.get_running_loop()
        self.proc: subprocess.Popen | None = None
        self.folder = ""
        self.failure: Exception | None = None
        self.dead = self.retired = False
        self.pending: dict[str, asyncio.Future] = {}
        self.draining: asyncio.Task | None = None
        self.idle: asyncio.TimerHandle | None = None
        self.started = asyncio.ensure_future(self._start())
        self.started.add_done_callback(lambda t: t.cancelled() or t.exception())
        _LIVE.add(self)

    # (its start, ahead of the turn that needs it)
    async def _start(self) -> None:
        from core import helpers
        path = tool()
        if not path:
            self.failure = NotSignedIn("Claude Code is not on this Mac")
            self.dead = True
            return
        env = environment()
        self.folder = await asyncio.to_thread(tempfile.mkdtemp, prefix="vx-mind-")  # (0700: mkdtemp's own)
        if not await helpers._claude_signed_in(path, env, self.folder):
            self.failure = NotSignedIn()
            self.stop()
            return
        if self.dead or self.retired:  # (stopped or replaced while it was checked)
            self.stop()
            return
        system = Path(self.folder) / "system.txt"
        text = self.instructions
        if self.seed:
            text += "\n\n<conversation_so_far>\n" + _render(self.seed, last_plain=False) + "\n</conversation_so_far>"
        await asyncio.to_thread(_private_write, system, text)
        # (started in a thread: asyncio's own subprocess start holds a call's loop, core/helpers._claude_process)
        self.proc = await asyncio.to_thread(
            subprocess.Popen, command(path, self.model, self.effort, system), cwd=self.folder, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        if self.retired:  # (replaced while it started)
            self.stop()
            return
        threading.Thread(target=self._read, name="claude-mind", daemon=True).start()
        await self.control({"subtype": "initialize", "hooks": {}}, START_WAIT)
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

    def _got(self, event: dict) -> None:
        if event.get("type") == "control_response":
            response = event.get("response") or {}
            future = self.pending.pop(str(response.get("request_id") or ""), None)
            if future is not None and not future.done():
                future.set_result(response)
            return
        self.events.put_nowait(event)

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
        return all(now.get(ident) == self.known[ident] for ident in self.lasting) and \
            all(now[ident] == digest for ident, digest in self.known.items() if ident in now)

    def new(self, items) -> list:
        """What it has not seen yet, in order; her own last reply, as it said it, is already its own."""
        fresh = [item for item in items if item.id not in self.known]
        for item in fresh:
            if item.type == "message" and item.role == "assistant":
                if self.said and not getattr(item, "interrupted", False) and _message_text(item).strip() == self.said.strip():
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
                if not (item.type == "message" and item.role in ("system", "developer")):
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
        if self.retired or self.alone:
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
            except Exception:  # noqa: BLE001 (it did not end the answer: no use for the next turn)
                self.stop()
            finally:
                self.done()
        self.draining = asyncio.ensure_future(drain())

    def retire(self) -> None:
        """Replaced (or idle): stopped now if no turn is running, else when it ends."""
        self.retired = True
        if not self.turn.locked():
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

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return PROVIDER

    def warm(self, instructions: str, chat_ctx=None) -> None:
        """Her conversation's process, started now with these instructions and the conversation so far (no model call):
        nothing when the one there already holds exactly that. Called as a conversation opens and as her instructions
        change (Queen), so his first words find it ready."""
        items = [i for i in (chat_ctx.items if chat_ctx is not None else []) if i.id != INSTRUCTIONS_ID]
        held = self._claude
        if held is not None and not held.dead and not held.retired and held.instructions == instructions \
                and held.holds(_said(items)):
            return
        self._claude = _Claude(instructions, self._model, self._effort, items)
        if held is not None:
            held.retire()

    def _for(self, chat_ctx) -> tuple[_Claude, list, bool]:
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
            return self._alone(system), _said(items[lead:]), True
        instructions, rest = _message_text(head), _said(items[1:])
        held = self._claude
        if held is None or held.dead or held.retired or held.instructions != instructions or not held.holds(rest):
            if held is not None:
                held.retire()
            held = self._claude = _Claude(instructions, self._model, self._effort)
        return held, rest, False

    def _alone(self, system: str) -> _Claude:
        return _Claude(system, self._model, self._effort, alone=True)

    def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, parallel_tool_calls=NOT_GIVEN,
             tool_choice=NOT_GIVEN, extra_kwargs=NOT_GIVEN) -> "_Turn":
        return _Turn(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)

    async def aclose(self) -> None:
        held, self._claude = self._claude, None
        if held is not None:
            held.retire()
        await super().aclose()


class _Turn(lk_llm.LLMStream):
    async def _run(self) -> None:
        from brain import queen
        mind: ClaudePlan = self._llm
        claude, items, alone = mind._for(self._chat_ctx)
        own = self._conn_options.timeout
        until = time.monotonic() + (own if mind._backed else max(own, queen.QUEEN_ALONE_WAIT))
        request = "claude_" + uuid.uuid4().hex[:16]
        await self._take(claude, until, alone)
        turn = _turn(items)
        if not alone:
            rest, items = items, claude.new(items)
            if items:
                claude.again(rest, turn)  # (what is new is marked seen once it is sent)
            else:  # (asked whole again: a repeat, never her next step; the warm process never hears it)
                claude.done()
                claude, items, alone = mind._alone(claude.instructions), rest, True
                await self._take(claude, until, alone)
        finished = self._ended = False
        claude.busy()
        try:
            if claude.dead:
                raise APIConnectionError("her Claude process ended", retryable=False)
            while not claude.events.empty():  # (nothing of an earlier turn is this one's)
                if claude.events.get_nowait() is None:
                    raise APIConnectionError("her Claude process ended", retryable=False)
            claude.said = ""
            await claude.send(_frame(_render(items, last_plain=True)))
            if not alone:
                claude.saw(items, turn)
            finished = await self._stream(claude, request, until)
        finally:
            if finished or self._ended:  # (its result came, refused or not: the turn is over, nothing to interrupt)
                claude.done()
            else:
                claude.abandon()

    @staticmethod
    async def _take(claude: _Claude, until: float, alone: bool) -> None:
        """The process ready and its turn taken, within the attempt's time; stopped if it was the request's own."""
        try:
            await claude.ready(until)
            try:
                await asyncio.wait_for(claude.turn.acquire(), max(0.05, until - time.monotonic()))
            except asyncio.TimeoutError:  # (still ending a turn cut off: no use now, the next turn starts anew)
                claude.stop()
                raise APITimeoutError("her Claude process was still busy", retryable=False) from None
        except BaseException:
            if alone:
                claude.stop()
            raise

    async def _stream(self, claude: _Claude, request: str, until: float) -> bool:
        """Her words as the process gives them, until its turn's result. True when it ended on its own."""
        from brain import queen
        worded = streamed = False
        error = None
        while True:
            wait = queen.QUEEN_IDLE_WAIT if worded else until - time.monotonic()
            try:
                event = await asyncio.wait_for(claude.events.get(), max(0.0, wait))
            except asyncio.TimeoutError:
                raise APITimeoutError("her Claude mind gave no word in time" if not worded else
                                      "her Claude mind stopped mid-answer", retryable=False) from None
            if event is None:
                claude.dead = True
                raise APIConnectionError("her Claude process ended", retryable=False)
            kind = event.get("type")
            if kind == "stream_event":
                inner = event.get("event") or {}
                delta = inner.get("delta") or {}
                if inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta" and delta.get("text"):
                    streamed = worded = True
                    self._word(claude, request, delta["text"])
                elif inner.get("type") == "message_start":
                    streamed = False
            elif kind == "assistant":
                if event.get("error"):
                    error = event["error"]
                    continue
                if not streamed:  # (its words came whole, not as they were made)
                    for block in (event.get("message") or {}).get("content") or []:
                        if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                            worded = True
                            self._word(claude, request, block["text"])
            elif kind == "result":
                self._ended = True
                self._usage(request, event.get("usage") or {})
                if event.get("is_error") or error:
                    status = event.get("api_error_status")
                    status = status if isinstance(status, int) else ERRORS.get(str(error or ""))
                    if status in (401, 403):
                        from core import helpers
                        helpers._signed_in["at"] = -1e9  # (refused for its sign-in: checked again at the next start)
                        claude.retire()
                    if isinstance(status, int):
                        raise APIStatusError("her Claude mind was refused", status_code=status, retryable=False)
                    raise APIConnectionError("her Claude mind ended its answer with an error", retryable=False)
                return True

    def _word(self, claude: _Claude, request: str, text: str) -> None:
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


# -- Her chain and her conversation ----------------------------------------------------------------------------------

def own_recovery(chain) -> None:
    """Her chain with this mind in it: each new request may find it answering again (it is asked first, as chosen), and
    LiveKit's background probe of a mind set aside is never run for it (the probe repeats a whole request, on his plan,
    and its answer is thrown away). It is said back the moment it gives a word again. As the ChatGPT plan's chain does."""
    from livekit.agents.llm.fallback_adapter import AvailabilityChangedEvent
    ours = [m for m in chain._llm_instances if isinstance(m, ClaudePlan)]
    if not ours:
        return
    chat = chain.chat

    def asked(**kwargs):
        aside = {m for m in ours if not chain._status[chain._llm_instances.index(m)].available}
        for m in aside:
            chain._status[chain._llm_instances.index(m)].available = True
        stream = chat(**kwargs)
        recover, generate = stream._try_recovery, stream._try_generate

        def try_recovery(llm) -> None:
            if llm not in ours:
                recover(llm)
        stream._try_recovery = try_recovery

        async def try_generate(*, llm, check_recovery=False):
            back = llm in aside
            async for chunk in generate(llm=llm, check_recovery=check_recovery):
                if back and chunk.has_response():
                    back = False
                    aside.discard(llm)
                    chain.emit("llm_availability_changed", AvailabilityChangedEvent(llm=llm, available=True))
                yield chunk
        stream._try_generate = try_generate
        return stream
    chain.chat = asked


def warm(queen) -> None:
    """Her fast mind's process for this conversation, warmed with her instructions as they stand (ClaudePlan.warm), when
    the mind answering her words here is this one: a call's own mind on a call (brain/queen.queen_llm), else her chosen
    mind. Nothing for any other mind; never in her way."""
    try:
        mind = queen.session.llm
        call = getattr(mind, "_call_mind", None)
        if call is not None and getattr(queen, "channel", "") == "call":
            mind = call
        first = (getattr(mind, "_llm_instances", None) or [mind])[0]
        if isinstance(first, ClaudePlan):
            from brain.queen import for_model
            first.warm(queen.instructions, for_model(queen.chat_ctx))
    except Exception:  # noqa: BLE001 (no session yet, or another LiveKit: her next turn starts it)
        log.debug("her fast mind was not warmed", exc_info=True)
