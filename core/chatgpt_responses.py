"""Responses events for the selected ChatGPT plan, direct or through the provider's signed-in app."""
import asyncio
import json
import re
import time
import uuid
from contextlib import aclosing, asynccontextmanager, suppress
from contextvars import Context

import httpx2 as httpx
import openai
from livekit.agents import APIConnectionError, APIStatusError

from core import accounts, chatgpt_authorization as auth, chatgpt_sign_in as sign_in, facts, offered

_catalogs: dict[tuple[str, str], tuple[float, tuple[str, ...]]] = {}
NAMESPACE = "viventium"
PRIVATE_REQUEST_FIELDS = frozenset((
    "background", "conversation", "max_output_tokens", "max_tool_calls", "max_tokens", "metadata", "moderation",
    "multi_agent", "previous_response_id", "prompt", "prompt_cache_retention", "safety_identifier", "service_tier",
    "temperature", "top_logprobs", "top_p", "truncation", "user",
))
STREAM_STATUS = {
    "subscription_sharing_usage_limit_exceeded": 429,
    "subscription_sharing_usage_unavailable": 503,
    "subscription_sharing_user_unavailable": 503,
    "subscription_sharing_user_not_eligible": 403,
    "subscription_sharing_invalid_user": 401,
    "subscription_sharing_unsupported_capability": 400,
    "subscription_sharing_route_not_supported": 403,
    "chatpass_v2_scope_not_authorized": 403,
    "chatpass_v2_invalid_authorization_context": 403,
}


def _request(values):
    """Adapt LiveKit's serialization to the documented direct-plan request shape."""
    request = {key: value for key, value in values.items() if key not in PRIVATE_REQUEST_FIELDS}
    messages = request["input"]
    if not isinstance(messages, list):
        raise ValueError("ChatGPT plan requests need explicit history")
    request["input"] = [
        ({**item, "role": "developer"} if item.get("role") == "system"
         else {**item, "namespace": NAMESPACE} if item.get("type") in ("function_call", "function_call_output")
         else item)
        for item in messages
    ]
    tools = [tool for tool in request.get("tools", ()) if tool["type"] == "function"]
    request["tools"] = [{"type": "namespace", "name": NAMESPACE, "description": "Viventium AI functions",
                         "tools": tools}] if tools else []
    if isinstance(request.get("tool_choice"), dict):
        request["tool_choice"] = {**request["tool_choice"], "namespace": NAMESPACE}
    return {**request, "store": False, "stream": True}


def _own_first(request, row, names):
    """This request, asked of the model ChatGPT itself puts first, at the level that was chosen where that model has it."""
    if row.get("id") not in names:
        raise sign_in.NotEntitled
    asked = {**request, "model": row["id"]}
    if (request.get("reasoning") or {}).get("effort") not in (None, *(row.get("efforts") or ())):
        asked["reasoning"] = {**request["reasoning"], "effort": row.get("effort") or "medium"}
    return asked


def _bearer(grant):
    return {"Authorization": f"Bearer {grant.token}"}


def _health(status, blocker=None):
    with suppress(OSError):
        if status is None:
            if accounts.states().get(accounts.route(sign_in.NEEDS), {}).get("state"):
                accounts.up(sign_in.NEEDS, seen=time.time())
        else:
            accounts.down(sign_in.NEEDS, accounts.failure_of(status, subscription=True), seen=time.time(), reason=blocker or "")


def _auth_error(error):
    state = sign_in.stop_state(error)
    status = 429 if state == "limited" else 404 if state == "model_unavailable" else (
        401 if isinstance(error, sign_in.NotSignedIn) else 503)
    # (a limit too: refused here until the provider's reset, it is still why, long after the provider itself said so)
    if state in ("signed_out", "revoked", "scope_missing", "refresh_unavailable", "limited"):
        _health(status)
    return _plan_error(state, status)


def _plan_error(state, status, **details):
    error = APIStatusError(sign_in.STOP_WORDS[state], status_code=status, retryable=False, **details)
    error.plan_state = state
    return error


async def _models(http, grant, timeout):
    key = (grant.account, grant.session)
    until, models = _catalogs.get(key, (0, ()))
    if until > time.monotonic():
        return models
    reply = await http.get(sign_in.API + "/models", headers=_bearer(grant), timeout=timeout)
    if not reply.is_success:
        raise openai.APIStatusError("ChatGPT model catalog request failed", response=reply, body=sign_in._body(reply))
    models = sign_in.model_slugs(sign_in._body(reply))
    await asyncio.to_thread(sign_in.connection.save_catalog, grant, models, sign_in.model_slugs(sign_in._body(reply), hidden=True))
    _catalogs.clear()
    _catalogs[key] = (time.monotonic() + 300, models)
    return models


async def _still(grant, admission=None):
    try:
        if admission is not None:
            await asyncio.to_thread(auth.require, admission, (admission.purpose,))
        if grant is not None:
            await asyncio.to_thread(sign_in.connection.ensure_current, grant)
    except sign_in.SignInError as error:
        raise _auth_error(error) from None


@asynccontextmanager
async def _watch(grant, close=None, *, admission=None):
    """Race stream I/O with authorization checks, including while no bytes arrive."""
    async def watch():
        try:
            while True:
                await _still(grant, admission)
                await asyncio.sleep(0.2)
        except APIStatusError:
            if close is not None:
                with suppress(httpx.HTTPError, RuntimeError):
                    await close()
            raise

    watcher = asyncio.create_task(watch())
    try:
        yield watcher
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


async def _checked(operation, watcher):
    pending = asyncio.ensure_future(operation)
    try:
        await asyncio.wait((pending, watcher), return_when=asyncio.FIRST_COMPLETED)
        if watcher.done():
            if pending.done() and not pending.cancelled():
                pending.exception()  # retrieve the losing operation's exception
            watcher.result()
        return pending.result()
    finally:
        if not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)


def _error(status, code="", identifier=None, body=None, *, http=False):
    # Retain documented codes and the live HTTP status. Provider text may echo inputs or credentials.
    structured = {"error": {"code": code}} if code in STREAM_STATUS else {"detail": "ChatGPT plan request failed"}
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        structured = {"error": structured.get("error", {})}
    identifier = identifier if identifier and identifier.isascii() and len(identifier) <= 128 else None
    state = {401: "unauthorized", 403: "refused", 429: "limited"}.get(status, "unavailable")
    failure = _plan_error(state, status, request_id=identifier, body=structured)
    failure.refusal = accounts.refusal(body, code=code)
    from core import facts
    failure.native_report = facts.response({}, {"api_error_status": status if http else None, "request_id": identifier,
                                                 "error": body.get("error", body) if isinstance(body, dict) else {"code": code}})[1]
    return failure


async def _pause(grant, headers=None, code=None):
    retry_after = (headers or {}).get("retry-after", "")
    # (the provider's own retry time; without one, the connection's own rest, longer while the limit lasts. Its usage-limit
    # code, or a long retry time, is a usage limit: her chat continues with the next account, Connection.pause)
    seconds = int(retry_after) if retry_after.isascii() and retry_after.isdecimal() and len(retry_after) < 9 else None
    with suppress(sign_in.NotSignedIn):
        await asyncio.to_thread(sign_in.connection.pause, grant, seconds, usage=code == sign_in.USAGE_CODE)


async def _stopped(admission, grant, status, headers=None, code=None, blocker=None):
    """A failure of the plan: paused while limited, and its health kept. Not for the first look at their notes: it is asked
    beside her first hello, and what is said to it is no word on her chat."""
    if admission is not None and admission.purpose == auth.Purpose.FIRST_LOOK:
        return
    if status == 429:
        await _pause(grant, headers, code)
    await asyncio.to_thread(_health, status, blocker)


class _Stream:
    def __init__(self, stream, grant, names, admission=None, *, helper=False):
        self.stream = stream
        self.grant = grant
        self.names = names
        self.admission = admission
        self.helper = helper

    async def __aenter__(self):
        await self.stream.__aenter__()
        return self

    async def __aexit__(self, *exc):
        return await self.stream.__aexit__(*exc)

    async def __aiter__(self):
        async with _watch(self.grant, getattr(self.stream, "close", None), admission=self.admission) as watcher:
            events = self.events()
            try:
                while True:
                    yield await _checked(anext(events), watcher)
            except StopAsyncIteration:
                return
            finally:
                if close := getattr(events, "aclose", None):
                    await close()

    async def _failed(self, code):
        """The plan's own failure, by its documented code: paused while limited, its health said, and the person told."""
        status = STREAM_STATUS.get(code, -1)
        await _stopped(self.admission, self.grant, status, code=code)
        if status == 401:
            # Prepare the next request. The current turn may have shown text.
            with suppress(sign_in.SignInError):
                await asyncio.to_thread(sign_in.connection.mark_refused, self.grant)
        from brain.queen import _scrubbed
        raise _scrubbed(_error(status, code, self.stream.response.headers.get("x-request-id")),
                        self.grant.token) from None

    async def events(self):
        calls = []
        previous, spaced = None, True
        stream = aiter(self.stream)
        while True:
            try:
                event = await anext(stream)
            except StopAsyncIteration:
                break
            except openai.APIError as error:
                # (an event whose data carries "error" is raised by the SDK's own stream parser before it reaches us:
                # a bare APIError with that error as its body. Its documented code goes the way the event's would.)
                if isinstance(error, (openai.APIStatusError, openai.APIConnectionError)):
                    raise
                await self._failed(error.code)
            if event.type in ("response.failed", "error", "response.incomplete"):
                info = getattr(getattr(event, "response", None), "error", None)
                await self._failed(getattr(info or event, "code", None))
            if event.type == "response.output_item.done" and event.item.type == "function_call":
                item = event.item
                if item.name not in self.names or getattr(item, "namespace", NAMESPACE) not in (None, NAMESPACE):
                    raise APIConnectionError("ChatGPT returned a function that Viventium AI did not offer", retryable=False)
                calls.append(event)
                continue
            if event.type == "response.completed":
                await _still(self.grant, self.admission)
                for call in calls:
                    yield call
                yield event
                if not calls and previous is None:
                    return
                if self.grant is not None:
                    with suppress(sign_in.SignInError):
                        await asyncio.to_thread(sign_in.connection.answered, self.grant)
                await asyncio.to_thread(_health, None)  # (last: the open conversation looks again at this one, core/live.py)
                return
            if event.type == "response.refusal.delta":
                if self.helper:
                    raise APIStatusError("ChatGPT declined the helper request", status_code=422, retryable=False)
                # The standard LiveKit Responses engine renders only output-text deltas.
                event = openai.types.responses.ResponseTextDeltaEvent(
                    type="response.output_text.delta", delta=event.delta, item_id=event.item_id,
                    output_index=event.output_index, content_index=event.content_index,
                    sequence_number=event.sequence_number, logprobs=[])
            if event.type == "response.output_text.delta" and event.delta:
                # One reply can contain several messages. Keep each message's fragments verbatim.
                part = getattr(event, "item_id", None), getattr(event, "content_index", 0)
                if previous != part and not spaced and not event.delta[0].isspace():
                    event = event.model_copy(update={"delta": " " + event.delta})
                previous, spaced = part, event.delta[-1].isspace()
            yield event
        raise _plan_error("stream_ended", 503)


def _local():
    from settings.install import memory_gb, tool_path
    tool = tool_path("codex", for_chat=True)
    with suppress(OSError, ValueError):
        return tool, 3 if memory_gb() > 8 else 1
    return tool, 1


def _request_key(mind, tools):
    from core import codex_plan
    from livekit.agents.llm import ToolContext
    schemas = ToolContext(tools).parse_function_tools("openai.responses", strict=True,
                                                      provider_tool_type=mind._provider_tool_type)
    return mind._opts.model, mind._opts.reasoning["effort"], json.dumps(codex_plan._tools(schemas)[0])


async def stand_ready(mind, tools):
    """Only the empty program for the account already admitted for this turn."""
    from brain.queen import _off_now
    from core import codex_plan
    approval = auth.current.get()
    if not approval or approval.transport != "codex" or await _off_now(sign_in.NEEDS):
        return
    await asyncio.to_thread(auth.require, approval, (auth.Purpose.TURN,))
    key = await asyncio.to_thread(_request_key, mind, tools)
    tool, limit = await asyncio.to_thread(_local)
    codex_plan.prepare(tool, approval.session, limit, key)


def warm(queen, *, used=False):
    """Prepare only the tools for the next message. Never collect instructions or conversation items."""
    from brain import fastmind
    from brain.queen import MIND, _ChatGPTPlan, _off_now, _rests
    from core import codex_plan
    from livekit.agents.llm import ToolContext

    if previous := getattr(queen, "_empty_start", None):
        if used and not previous.done():
            return
        previous.cancel()
    try:
        mind = fastmind._answers_first(fastmind._minds(queen))
    except (AttributeError, IndexError, RuntimeError):
        return
    if getattr(queen, "_empty_mind", None) != id(mind):
        queen._empty_mind, queen._empty_key = id(mind), None
        codex_plan.discard()
    if not isinstance(mind, _ChatGPTPlan) or MIND["aside"] or MIND["by"] and MIND["by"][0] != "chatgpt_plan":
        return

    async def opening():
        try:
            available = ToolContext(queen._get_activity_or_raise().tools).flatten()
            # The tools that request may carry (llm_node): a typed one, and during a call also a draft of spoken words, or
            # a reply to them without one, whichever comes first. A start without its list is thrown away.
            outs = [("no_reply", "look_into")]
            if getattr(queen, "channel", "typed") == "call":
                outs = [(), ("look_into",), *outs]
            keys = [await asyncio.to_thread(_request_key, mind, [t for t in queen._can_use(available) if t.id not in out])
                    for out in outs]
            if not used and queen._empty_key == keys:  # Only renewed use can revive an expired start with the same tools.
                return
            if await _off_now(sign_in.NEEDS) or await asyncio.to_thread(_rests, "chatgpt_plan"):
                return
            selected = await asyncio.to_thread(sign_in.connection.codex)
            if not selected or selected.get("state", "connected") != "connected":
                return
            tool, limit = await asyncio.to_thread(_local)
            if fastmind._answers_first(fastmind._minds(queen)) is mind:
                codex_plan.prepare(tool, selected["session"], limit, keys[0], tuple(k[2] for k in keys[1:]))
                queen._empty_key = keys
        except Exception:  # A first message can always start normally.
            pass

    queen._empty_start = asyncio.create_task(opening(), context=Context())


def _selected(model):
    """The program confirmed the model for this attempt. The saved choice stays where it is."""
    from brain.queen import _MIND_ATTEMPT
    attempt = _MIND_ATTEMPT.get()
    if attempt is not None and isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", model):
        attempt["model"] = model


async def _fresh_beside(ask, wait, handed, ready, on):
    """A request that shows no sign, or no further one, for `handed` seconds is ended where another AI is ready: that one
    answers. Where none is, one the program took and shows nothing of for `wait` seconds, or `handed` after its last sign,
    is asked once afresh, beside it: some never bring a word, others their whole answer after 50 s. The first with a word
    or a call answers, the other is ended."""
    from core import codex_plan
    parts, begun, live, taken, clock = asyncio.Queue(), [], set(), set(), asyncio.get_running_loop().time
    look = again = None

    async def run(request):
        me, end = asyncio.current_task(), StopAsyncIteration()
        try:
            async with aclosing(request):
                async for part in request:
                    parts.put_nowait((me, part))
        except Exception as error:  # noqa: BLE001 (raised below, once nobody else can answer)
            end = error
        parts.put_nowait((me, end))

    def begin(spent):
        nonlocal look
        look = clock() + handed
        begun.append(asyncio.create_task(run(ask(spent))))
        live.add(begun[-1])
    begin(0)
    try:
        while True:
            try:
                async with asyncio.timeout_at(min((t for t in (look, again) if t), default=None)):
                    source, part = await parts.get()
            except TimeoutError:
                if look and clock() >= look:
                    look = clock() if await ready() else None  # (a sign that came meanwhile is read first)
                    if look and parts.empty():
                        on()
                        raise codex_plan.CodexPlanError("timeout") from None
                    continue
                again = None
                begin(wait)
                continue
            if source not in live:
                continue
            if isinstance(part, StopAsyncIteration):
                return
            if isinstance(part, Exception):
                live.remove(source)
                if not live:
                    raise part
            elif part is not None:
                for other in live - {source}:
                    other.cancel()
                live, look, again = {source}, None, None
                yield part
            elif source in taken:  # (it shows a sign: its answer has its time)
                look = clock() + handed
                again = look if len(begun) == 1 else None
            else:
                taken.add(source)
                if len(begun) == 1:
                    again = clock() + wait
                    yield None
    finally:
        for task in begun:
            if not task.cancelling():  # (one ended already is still putting its program away: a second end would stop that)
                task.cancel()
        await asyncio.gather(*begun, return_exceptions=True)


class _CodexEvents:
    """Use the same LiveKit tool dispatch and admission checks as direct Responses calls."""

    def __init__(self, values, approval):
        self.values = values
        self.approval = approval

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def __aiter__(self):
        from openai.types import responses
        from core import codex_plan

        values = self.values
        choice = values.get("tool_choice", "auto")
        tools = list(values.get("tools") or []) if choice != "none" else []
        if isinstance(choice, dict):
            tools = [t for t in tools if t.get("name") == choice.get("name")]
            if len(tools) != 1:
                raise _plan_error("unavailable", 400)
        # The app server has no required tool choice. Only first-use drafts are return-only
        # forms. Decisions and actions must still arrive as provider-native function calls.
        required = isinstance(choice, dict) or choice == "required"
        draft = self.approval.purpose == auth.Purpose.FIRST_GREETING and choice == "required"
        effort = (values.get("reasoning") or {}).get("effort") or "low"
        wait = values.get("timeout")
        wait = getattr(wait, "read", wait)
        model = values["model"]
        # This program may buffer the whole answer. Only its turn/start receipt proves acceptance.
        from brain.queen import (_MIND_ATTEMPT, _STEP, _WAITING, _answers_behind, _step_waits_past, QUEEN_BACKUP_WAIT,
                                 QUEEN_IDLE_WAIT, QUEEN_STEP_WAIT, ACCEPTED_WAIT, PROGRAM_START_WAIT)
        attempt, step = _MIND_ATTEMPT.get(), _STEP.get()
        program = step and self.approval.purpose == auth.Purpose.TURN
        accepted = False

        def allow(seconds):
            # The program times its own reads. Leave room for the chain to catch its failure.
            if program and step.get("extend") and not step["worded"] and step["wait"]:
                now = asyncio.get_running_loop().time()
                step["end"] = now + max(QUEEN_STEP_WAIT, seconds + step["idle"])
                step["wait"].reschedule(now + seconds + step["idle"])

        if program:
            wait = PROGRAM_START_WAIT
            allow(wait)
        if attempt is not None:
            attempt["provider_started"] = False
            attempt["program_start"] = bool(program)

        tool, limit = await asyncio.to_thread(_local)

        def ask(spent=0):
            return codex_plan.stream(tool, model, effort, session=self.approval.session, limit=limit,
                                     selected=_selected, accepted_wait=QUEEN_STEP_WAIT - spent if step else 0,
                                     progress_wait=ACCEPTED_WAIT if program else 0,
                                     identity=self.approval.account, instructions=values.get("instructions") or "",
                                     messages=values["input"], tools=tools, draft=draft,
                                     before_send=lambda: _still(None, self.approval), plan=self.approval.plan,
                                     tier=offered.fast_tier("chatgpt_plan", model),
                                     timeout=wait if isinstance(wait, (int, float)) and wait > 0 else 60)

        async def ready():  # (one asked alone, with nobody waiting, goes to no other)
            if attempt is None or attempt.get("silent"):  # (handed on once for this message, and the next one failed: its whole wait)
                return False
            return (not (mark := _WAITING.get()) or bool(mark.get("fresh"))) and await _answers_behind("chatgpt_plan")

        def on():  # (marked as queen._until_taken marks one it hands on)
            attempt.update(silent=True, wait_seconds=QUEEN_BACKUP_WAIT)
        request = _fresh_beside(ask, QUEEN_IDLE_WAIT, QUEEN_BACKUP_WAIT, ready, on) if step else ask()
        identifier = uuid.uuid4().hex
        response = responses.Response.model_construct(id=identifier, model=model, output=[], usage=None)
        seq, called = 0, False
        try:
            async with aclosing(request):
                async for part in request:
                    if part is None:
                        accepted = True
                        if attempt is not None:
                            attempt["program_start"] = False
                            attempt["provider_started"] = True
                        if program and step.get("extend"):
                            allow(ACCEPTED_WAIT)
                        else:
                            _step_waits_past(QUEEN_STEP_WAIT)
                        yield responses.ResponseCreatedEvent(type="response.created", response=response, sequence_number=0)
                        continue
                    seq += 1
                    if isinstance(part, codex_plan.Draft):
                        if not draft or len(tools) != 1 or tools[0].get("type") != "function":
                            raise _plan_error("refused", 403)
                        part = codex_plan.Tool(identifier, tools[0]["name"], part.fields)
                    if isinstance(part, codex_plan.Text):
                        if required:
                            continue
                        yield responses.ResponseTextDeltaEvent(
                            type="response.output_text.delta", delta=part.delta, item_id=part.item_id or identifier, output_index=0,
                            content_index=0, sequence_number=seq, logprobs=[])
                    elif isinstance(part, codex_plan.Tool):
                        called = True
                        item = responses.ResponseFunctionToolCall(type="function_call", name=part.name,
                                                                  arguments=json.dumps(part.arguments),
                                                                  call_id=part.call_id)
                        yield responses.ResponseOutputItemDoneEvent(type="response.output_item.done", output_index=0,
                                                                     item=item, sequence_number=seq)
                    elif isinstance(part, codex_plan.Usage):
                        response.usage = responses.ResponseUsage(
                            input_tokens=part.input_tokens, output_tokens=part.output_tokens,
                            total_tokens=part.input_tokens + part.output_tokens,
                            input_tokens_details=dict(cached_tokens=part.cached_tokens, cache_write_tokens=0),
                            output_tokens_details=dict(reasoning_tokens=0))
            if required and not called:
                raise _plan_error("stream_ended", 422)
        except codex_plan.CodexPlanError as error:
            allow(0)
            # Only a completed turn with no output can choose silence during a pause.
            if error.state == "empty" and not required and (_WAITING.get() or {}).get("paused"):
                yield responses.ResponseCompletedEvent(type="response.completed", response=response, sequence_number=seq + 1)
                return
            if program and error.state == "timeout":
                from livekit.agents import APITimeoutError
                raise APITimeoutError(retryable=not accepted) from None
            state = {"empty": "stream_ended", "effort_unavailable": "model_unavailable",
                     "not_subscription": "signed_out", "permission_denied": "refused"}.get(error.state, error.state)
            status = {"limited": 429, "timeout": 504, "model_unavailable": 404, "signed_out": 401,
                      "account_changed": 401, "refused": 403}.get(state, 503)
            if state in ("limited", "signed_out", "account_changed"):
                await asyncio.to_thread(sign_in.connection.codex_failed, self.approval, state, error.reset)
                if state == "account_changed":  # (theirs too, if it can carry her chat: the next turn is on it)
                    sign_in.connection.codex_again()
            await asyncio.to_thread(_health, status)
            failure = _plan_error(state if state in sign_in.STOP_WORDS else "unavailable", status)
            failure.refusal = accounts.refusal(code=getattr(error, "code", "") or error.state,
                                               version=getattr(error, "version", ""), plan=self.approval.plan)
            failure.native_report = {"kind": getattr(error, "code", None)}
            raise failure from None
        yield responses.ResponseCompletedEvent(type="response.completed", response=response, sequence_number=seq + 1)


class _Ways(httpx.AsyncBaseTransport):
    """Each request goes by the proxy macOS names as it starts, and without it where it gave no connection at all: nothing was
    sent by then (sign_in.ways, sign_in.Tunnel). An open answer keeps the way it came by: each stays until this client closes."""

    def __init__(self):
        self.open = {None: httpx.AsyncHTTPTransport(trust_env=False, proxy=None)}

    async def handle_async_request(self, request):
        given, tried = request.extensions, []
        blocker = None
        named = await asyncio.to_thread(sign_in.system_proxy, str(request.url))
        times = given.get("timeout") or {}
        for proxy, opens in sign_in.ways(named, times.get("connect") or sign_in.WAIT, turn=True):
            if proxy not in self.open:
                self.open[proxy] = httpx.AsyncHTTPTransport(trust_env=False, proxy=proxy)
            tunnel = sign_in.Tunnel(named, proxy, opens, str(request.url))

            async def told(name, info, tunnel=tunnel):
                tunnel.told(name, info)
            request.extensions = {**given, "timeout": {**times, "connect": opens}, **({"trace": told} if named else {})}
            try:
                reply = await self.open[proxy].handle_async_request(request)
                if product := facts.denied(str(request.url), reply.status_code, reply.headers):
                    reply.extensions["blocker"] = product
                return reply
            except httpx.TransportError as error:
                blocker = tunnel.blocker or blocker
                tried.append((bool(proxy), *facts.why(error)))
                failed = error
                if not (tunnel.asked or isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError))):
                    raise
        # The SDK hides transport exceptions. Give this setup check only the failed route, never the request.
        if (check := facts.setup_connection.get()) is not None:
            from urllib.parse import urlsplit
            if request.url.host == urlsplit(sign_in.API).hostname:
                check.update(host=request.url.host, reason=tried[-1][1], direct=not any(proxy for proxy, _, _ in tried))
        failed.ways = tried
        failed.blocker = blocker
        raise failed

    async def aclose(self):
        for way in list(self.open.values()):
            await way.aclose()


def client(*, purpose=None):
    """Reuse LiveKit's Responses streaming and tool engine with a per-request plan credential."""
    from brain.queen import _off_now, _scrubbed

    http = httpx.AsyncClient(follow_redirects=False, trust_env=False, transport=_Ways())
    sdk = openai.AsyncOpenAI(api_key="light-auth-supplied-per-request", base_url=sign_in.API,
                            max_retries=0, http_client=http)
    create = sdk.responses.create

    async def plan_request(**values):
        # An attended helper borrows the existing turn instead of making a new admission.
        roles = auth.ATTENDED if purpose is None else (auth.Purpose.TURN if purpose == auth.Purpose.HELPERS else purpose,)
        try:
            admission = await asyncio.to_thread(auth.require, auth.current.get(), roles)
        except sign_in.SignInError as error:
            raise _auth_error(error) from None
        if admission.transport == "codex":
            if await _off_now(sign_in.NEEDS):
                raise _plan_error("off", 401)
            names = {tool["name"] for tool in values.get("tools") or () if tool.get("type") == "function"}
            return _Stream(_CodexEvents(values, admission), None, names, admission)
        request = _request(values)
        grant = None
        for attempt in range(2):
            if await _off_now(sign_in.NEEDS):
                raise _plan_error("off", 401)
            try:
                grant = await asyncio.to_thread(sign_in.connection.authorization, grant,
                                                admitted=admission)
                names = await _models(http, grant, request.get("timeout"))
                if request["model"] not in names:
                    request = _own_first(request, await asyncio.to_thread(sign_in.connection.instead_of, request["model"], names), names)
                    _selected(request["model"])
                await _still(grant, admission)
                if await _off_now(sign_in.NEEDS):
                    raise _plan_error("off", 401)
                async with _watch(grant, admission=admission) as watcher:
                    result = await _checked(create(**request, extra_headers=_bearer(grant)), watcher)
            except sign_in.SignInError as error:
                raise _auth_error(error) from None
            except openai.APIStatusError as error:
                if error.status_code == 401 and attempt == 0:
                    continue
                blocker = error.response.extensions.get("blocker")
                await _stopped(admission, grant, error.status_code, error.response.headers, error.code, blocker)
                shaped = _error(error.status_code, error.code, error.request_id, error.body, http=True)
                shaped.native_report["blocker"] = blocker
                raise _scrubbed(shaped, grant.token) from None
            except (httpx.HTTPError, openai.APIConnectionError) as error:
                sign_in.both_down(sign_in.API, error)
                late = isinstance(error, (httpx.TimeoutException, openai.APITimeoutError))
                failure = _plan_error(*(("timeout", 504) if late else ("unavailable", 503)))
                if blocker := getattr(error if isinstance(error, httpx.HTTPError) else error.__cause__, "blocker", None):
                    await _stopped(admission, grant, failure.status_code, blocker=blocker)
                    failure.native_report = {"blocker": blocker}
                raise failure from None
            else:
                functions = {tool["name"] for space in request["tools"] for tool in space["tools"]}
                return _Stream(result, grant, functions, admission, helper=purpose == auth.Purpose.HELPERS)

    sdk.responses.create = plan_request
    return sdk
