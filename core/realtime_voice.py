"""Her sentences read aloud by OpenAI's realtime models: with a connected ChatGPT plan (TTS=chatgpt_plan), or a key.

The exchange is fire17/apiplan's (MIT, cbd50276 src/providers.ts:462-528): OpenAI's public realtime address, the grant
and our own name as its only headers, the sentence inside the order of ONE response, and one fresh line for each
sentence. Inside an open
conversation the same order made the model reword, translate or answer (their src/talk.ts:3795-3802); a fresh line reads.
What is ours on top:

- the sound goes on as it arrives, and the next sentence's line is opened while this one speaks (AHEAD), so only the
  first sentence waits for a connection;
- the model also writes what it said. That text is held against her sentence: OpenAI gives no promise of an exact
  reading, so a sentence said in other words is written to the log, with how many there were. Nothing is said to the
  person about it; whether this voice may be her automatic one is decided by counting them (speech/selection.py);
- a refusal (401, 402, 403: core/plans.py), a limit (429) or no sign-in is asked once and told once, in plain words;
  the voice behind it speaks that sentence and the rest of the conversation (speech/factory.py tts(): TTS_FALLBACK).
  Any other no (a 400 is about one request) goes to the log and the voice behind, without a word to the person. A
  line that only failed is LiveKit's to ask again;
- a sentence whose sound stopped half way ends there, with a line in the log: it is not said again from its beginning;
- with a key, the voice of the model before stands behind this one (core/key_models.py BEFORE): where the new one is not
  to be had with that key, or gives no sound, the earlier one says the same sentence and goes on, without a word about it.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
from difflib import SequenceMatcher
import hashlib
import json
import logging
import os
import re
import time
from urllib.parse import quote

import aiohttp
from livekit.agents import APIConnectionError, APIError, APIStatusError, utils
from livekit.agents import tts as lk
from livekit.agents.types import APIConnectOptions, DEFAULT_API_CONNECT_OPTIONS

from core import codex_grant, facts, key_models, plans

URL = "wss://api.openai.com/v1/realtime"
MODELS = {"chatgpt_plan": "gpt-realtime-2.1", "openai": "gpt-realtime-2.1-mini"}  # the routes this engine speaks for,
# and the model each asks (TTS_REALTIME_MODEL names another). Written here and nowhere else: OpenAI's list of models is
# closed to a plan's sign-in, and the line wants a name ("missing_model"). With a key the list is open, and the follower
# of a model that has ended is found there (core/key_models.py).
GONE = 404  # the model named is no longer offered: their error "model_not_found", the first thing sent on an open line
VOICE = "alloy"  # the voice her mind is told of (brain/prompts/feelings: "OpenAI Alloy is selected"); another one comes
# with a rule of its own that names it
RATE = 24000  # the one rate their PCM comes at
SOUND = 12.0  # s a line may stay without sound between two pieces of it. (Up to her first sound a sentence has one
# try's time for everything, the line and a fresh one too: LiveKit's conn_options.timeout, 10 s. It tries twice, then
# the voice behind speaks: 20 s, before her mind gives up on her voice at 30, brain/queen.py SOUND_LATE.)
FIRST = 5.0  # s that time is with a key, where the voice of an earlier model waits behind it
QUIET = 500  # of 32,768: a piece that stays under it is silence. An answer can be seconds of
# silence alone (its loudest point about 100), and that does not count as spoken; even a whisper reaches 15,000
AHEAD = 240.0  # s a line opened ahead is still used
SAME = 0.5  # the share of letters two wordings of one sentence have in common, at least
NAMES = {"openai": "OpenAI"}  # (a plan's name is its own: core/plans.py)

log = logging.getLogger("viventium.realtime_voice")
_tell = lambda words: None  # noqa: E731 (how a conversation tells the person something: tells())


def tells(tell) -> None:
    """For a conversation: tell(words) writes the person a line when this voice steps aside."""
    global _tell
    _tell = tell


def order(text: str, direction: str | None) -> str:
    """What turns a model that converses into one that reads: apiplan's two orders (src/providers.ts:456-473), the words
    fixed, how to perform them free. Their long dashes are colons here."""
    text = text.strip()
    if not direction:
        return f"Read the following text aloud, verbatim, and say nothing else: no greeting, no comment:\n\n{text}"
    return "\n".join((
        "You are performing a line of dialogue, not chatting.", f"Direction: {direction}",
        "Perform that direction with your voice: actually laugh, whisper, shout, pause or cry as asked; never announce "
        "or describe it.",
        "Say the words below and nothing else: no greeting, no commentary, no added sentences.",
        "If the words contain bracketed stage directions, perform them instead of reading them aloud.", "", text))


def _spoken(text: str) -> str:
    return "".join(re.findall(r"\w+", re.sub(r"\[[^\]]*\]|<[^>]*>", " ", text).casefold()))


def reworded(asked: str, said: str) -> bool:
    """Whether what the model wrote it said is other words than hers: an answer, a summary, another language. Letter by
    letter and without spaces or marks, so a figure read out as a word or "p.m." for "pm" is the same sentence; less
    than SAME of the letters shared is not."""
    return SequenceMatcher(None, _spoken(asked), _spoken(said), autojunk=False).ratio() < SAME


def _refusal(error: dict) -> APIError:
    """Their error, from an `error` event or from a response that failed (`status_details.error`: OpenAI's realtime
    reference, server events), as LiveKit's error. The kind is theirs (`type` and `code`, the names their HTTP errors
    carry); what was said stays out: it may name the account. A limit is asked once: never LiveKit's second try."""
    kind, code = str(error.get("type") or ""), str(error.get("code") or "")
    status = {"authentication_error": 401, "invalid_api_key": 401, "permission_error": 403, "insufficient_quota": 402,
              "rate_limit_error": 429, "rate_limit_exceeded": 429, "server_error": 500, "model_not_found": GONE}
    status = status.get(code) or status.get(kind) or 400
    failure = APIStatusError(f"OpenAI realtime: {code or kind or 'error'}"[:120], status_code=status,
                             **({"retryable": False} if status == 429 else {}))
    failure.native_report = facts.response({}, {"error": error})[1]
    return failure


def _mark(grant) -> bytes:
    return hashlib.sha256(str(grant).encode()).digest()


def _sounds(piece: bytes) -> bool:
    samples = memoryview(piece)[:len(piece) // 2 * 2].cast("h")
    return len(samples) > 0 and max(max(samples), -min(samples)) > QUIET


class Line:
    """One connection, told its voice, for one sentence."""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse, ahead: bool = False) -> None:
        self.ws, self.ahead, self.opened = ws, ahead, time.monotonic()
        self.mark = b""  # of the plan's grant it was opened with (never the grant)
        self.said = ""  # what the model wrote it said
        self.sound = 0  # bytes of it, from her first sound on

    def usable(self) -> bool:
        return not self.ws.closed and time.monotonic() - self.opened < AHEAD

    async def speak(self, text: str, direction: str | None = None):
        """The sentence's sound, piece by piece (PCM, 16 bit, mono, RATE), until their `response.done`. Silence before
        her first sound is kept back until that sound comes: a sentence that never makes one was not spoken."""
        held = []
        try:
            await self.ws.send_json({"type": "response.create", "response": {"instructions": order(text, direction)}})
            last = asyncio.get_running_loop().time()  # (the last piece of sound: an event without sound is no sound)
            while True:
                async with asyncio.timeout_at(last + SOUND):
                    message = await self.ws.receive()
                if message.type != aiohttp.WSMsgType.TEXT:
                    raise APIConnectionError(f"OpenAI realtime closed the line ({self.ws.close_code})")
                event = json.loads(message.data)
                kind = str(event.get("type") or "")
                if kind.endswith("audio.delta") and event.get("delta"):
                    piece = base64.b64decode(event["delta"])
                    last = asyncio.get_running_loop().time()
                    if not self.sound and not _sounds(piece):
                        held.append(piece)
                        continue
                    for one in (*held, piece):
                        self.sound += len(one)
                        yield one
                    held.clear()
                elif kind.endswith("audio_transcript.done"):
                    self.said = str(event.get("transcript") or "")
                elif kind == "error":
                    raise _refusal(event.get("error") or {})
                elif kind == "response.done":
                    response = event.get("response") or {}
                    status, why = response.get("status"), (response.get("status_details") or {}).get("error")
                    if status == "failed" and isinstance(why, dict):
                        raise _refusal(why)
                    if status != "completed" or not self.sound:
                        raise APIConnectionError(f"OpenAI realtime ended the sentence as {status}, {self.sound} bytes of "
                                                 f"sound, {sum(map(len, held))} of silence")
                    return
        except (aiohttp.ClientError, TimeoutError, ValueError, OSError) as e:
            raise APIConnectionError(f"OpenAI realtime is not speaking ({type(e).__name__})") from None

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self.ws.close()


async def opened(session: aiohttp.ClientSession, headers: dict, model: str, voice: str, *, url: str = "",
                 ahead: bool = False) -> Line:
    """A line to `model`, told the voice and the sound's form (their `session.update`). A refused upgrade is LiveKit's
    error with its status."""
    ws = None
    try:
        async with asyncio.timeout(plans.OPEN):
            ws = await session.ws_connect(f"{url or codex_grant.stand_in('OPENAI_REALTIME_URL') or URL}?model={quote(model)}",
                                          headers=headers, compress=0, timeout=aiohttp.ClientWSTimeout(ws_close=2.0))
            await ws.send_json({"type": "session.update", "session": {
                "type": "realtime", "output_modalities": ["audio"],
                "audio": {"output": {"voice": voice, "format": {"type": "audio/pcm", "rate": RATE}}}}})
    except aiohttp.WSServerHandshakeError as e:  # (a limit is asked once, not again and again: LiveKit would, for a 429)
        failure = APIStatusError("OpenAI realtime refused the line", status_code=e.status,
                                 **({"retryable": False} if e.status == 429 else {}))
        failure.native_report = {"http": e.status}
        raise failure from None
    except (aiohttp.ClientError, TimeoutError, OSError) as e:
        if ws is not None:
            await ws.close()
        raise APIConnectionError(f"OpenAI realtime is not answering ({type(e).__name__})") from None
    return Line(ws, ahead)


class Voice(lk.TTS):
    """route: a connected plan (core/plans.py PLANS), or "openai" for the key (OPENAI_API_KEY). before(): makes the voice
    of the earlier model, for a key."""

    def __init__(self, route: str, name: str | None, http_session, before=None) -> None:
        if route not in MODELS:  # (a plan this engine does not speak for is nobody's key)
            raise ValueError(f"Unknown TTS provider: {route}")
        super().__init__(capabilities=lk.TTSCapabilities(streaming=False), sample_rate=RATE, num_channels=1)
        self.route, self.plan, self.voice, self.http_session = route, plans.PLANS.get(route), name or VOICE, http_session
        self._model = os.environ.get("TTS_REALTIME_MODEL") or key_models.now(MODELS[route])
        self._ahead: asyncio.Task | None = None
        self.spoken = self.other = 0  # sentences spoken in this conversation, and how many of them in other words
        self._told = self._spoke = self._stood = False
        self._before, self._older = before, None  # (made when it is first needed)

    @property
    def model(self) -> str:
        return self.earlier() or self._model

    @property
    def provider(self) -> str:
        return self.plan.name if self.plan else NAMES.get(self.route, self.route)

    async def _open(self, ahead: bool = False) -> Line:
        session = self.http_session or utils.http_context.http_session()
        if self.plan is None:
            return await opened(session, codex_grant.headers(os.environ.get("OPENAI_API_KEY", "")), self._model,
                                self.voice, ahead=ahead)
        async def ask(grant) -> Line:
            line = await opened(session, self.plan.headers(grant), self._model, self.voice, ahead=ahead)
            line.mark = _mark(grant)
            return line
        return await plans.asked(self.plan, ask, plans.OPEN)

    async def _still(self, line: Line) -> bool:
        """A line opened ahead is used only while its plan is on and the sign-in is the one it was opened with: the
        plan's grant of now is the same one (it is kept, so nobody is asked). Else a fresh line says what is so."""
        if self.plan is None:
            return True
        try:
            async with asyncio.timeout(plans.OPEN):
                return _mark(await asyncio.to_thread(plans._grant, self.plan)) == line.mark
        except Exception:  # (turned off, signed out, or nobody to ask just now)
            return False

    def ahead(self) -> None:
        """The next sentence's line, opened now. Left unused, it closes by itself once it is too old to be used: a voice
        nobody closes (each voice note makes one) leaves no line open at OpenAI."""
        if self._ahead is None and not self.aside() and not self.earlier():
            loop = asyncio.get_running_loop()
            task = self._ahead = asyncio.create_task(self._open(True))
            # (a no stays where it is and is said when it is used; a line that stands is let go once it is too old)
            task.add_done_callback(lambda task: task.cancelled() or task.exception()
                                   or loop.call_later(AHEAD, self._let_go, task))

    def _let_go(self, task: asyncio.Task) -> None:
        if self._ahead is task:  # (no sentence took it, and the conversation did not close it)
            self._ahead = None
            closing = asyncio.ensure_future(task.result().close())
            closing.add_done_callback(lambda done: done.cancelled() or done.exception())

    async def line(self) -> Line:
        task, self._ahead = self._ahead, None
        if task is not None:
            try:
                line = await task
            except APIError as e:
                if not e.retryable:
                    raise
            else:
                if line.usable() and await self._still(line):
                    return line
                await line.close()
        return await self._open()

    async def moved(self, e: APIError, asked: str) -> bool:
        """The key's model `asked` has ended and its follower is found: the lines from now on ask that one."""
        if self.plan is not None or getattr(e, "status_code", 0) != GONE:
            return False
        if self._model == asked:  # (else another sentence has moved it meanwhile)
            if not (after := await key_models.follower(asked)):
                return False
            self._model = after
            await self._drop()  # (the line opened ahead names the old one)
        return True

    def earlier(self) -> str:
        """The earlier model, where it speaks in this one's place since this program started."""
        return key_models.earlier(MODELS[self.route]) if self._before else ""

    def older(self) -> lk.TTS:
        if self._older is None:
            self._older = self._before()
        return self._older

    def another(self, e: APIError, line: Line | None) -> bool:
        """Whether the earlier model may still say this sentence: no sound of it is out, and the no is not about the key
        itself. A line that does not open is no reason against it: that model is asked in another way."""
        return self._before is not None and not key_models.of_the_key(e) and (line is None or not line.sound)

    def aside(self) -> bool:
        """This voice is not asked: it said no in this conversation, or the plan refused this account (plans.RESTS)."""
        return self._stood or (self.plan is not None and plans.refused(self.route, "talk"))

    def failed(self, e: APIError) -> None:
        """It does not speak her sentence. A no is not asked for again in this conversation. One about the account (no
        sign-in, a refusal, a limit) is kept where it is a plan's and told once; a model that is gone is told once, so
        her voice never changes without a word; any other is in LiveKit's log."""
        if e.retryable or not isinstance(e, APIStatusError):
            return
        self._stood = True
        away = getattr(e, "not_connected", False)
        if not away:
            native = facts.native_error(e)
            facts.fact("refusal", step="voice", who=self.route, model=facts.model(self._model), account="own" if self.plan else "key",
                       app=None if native.get("http") else e.status_code, **native)
        if not away and e.status_code not in (*plans.REFUSED, 429, GONE):
            return
        if self.plan is not None and not away:
            plans.said(self.route, "talk", e.status_code)
        if not self._told:
            self._told = True
            _tell(plainly(self.provider, e, key=self.plan is None))

    def heard(self, text: str, line: Line) -> None:
        if self.plan is not None and not self._spoke:
            self._spoke = True
            plans.said(self.route, "talk", 200)
        self.spoken += 1
        if line.said and reworded(text, line.said):
            self.other += 1
            log.warning("%s said a sentence in other words: %d of %d in this conversation", self._model, self.other,
                        self.spoken)

    def prewarm(self) -> None:
        with contextlib.suppress(RuntimeError):  # (no loop yet: the first sentence opens its own)
            self.ahead()

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS) -> "_Sentence":
        from speech.delivery import Header, instructions
        if "[[" in text:
            from speech.mac_commands import clean
            text = clean(text, allow=False)
        sentence = _Sentence(tts=self, input_text=text, conn_options=conn_options)
        direction = instructions.get()
        sentence.direction = (direction.direction if isinstance(direction, Header) else direction) or None
        return sentence

    async def aclose(self) -> None:
        await self._drop()
        if self._older is not None:
            await self._older.aclose()

    async def _drop(self) -> None:
        task, self._ahead = self._ahead, None
        if task is not None:
            task.cancel()
            await asyncio.wait({task})  # (an end asked for this sentence itself is not swallowed here)
            if not task.cancelled() and task.exception() is None:
                await task.result().close()


def plainly(name: str, e: APIError, key: bool = False) -> str:
    why = (f"{name} is not connected, so its voice cannot speak for me." if getattr(e, "not_connected", False) else
           f"Your {name} key has no credit left for its voice, or is at its limit." if key and getattr(e, "status_code", 0) in (402, 429) else
           f"{name} did not accept your key for its voice." if key and not e.retryable else
           f"Your {name} plan has no more voice for now." if getattr(e, "status_code", 0) in (402, 429) else
           f"{name}'s voice is not answering right now." if e.retryable else
           f"{name} did not let your account use its voice.")
    if getattr(e, "status_code", 0) == GONE:  # (nothing about the person's account or key: the same words as an outage)
        why = f"{name}'s voice is not answering right now."
    return f"{why} Another voice speaks for me meanwhile. Settings has the voices."


class _Sentence(lk.ChunkedStream):
    direction: str | None = None

    async def _run(self, output_emitter) -> None:
        voice: Voice = self._tts
        output_emitter.initialize(request_id=utils.shortuuid(), sample_rate=RATE, num_channels=1, mime_type="audio/pcm")
        if voice.aside():
            raise APIConnectionError(f"{voice.provider}'s voice stands aside")
        if voice.earlier():
            no = await self._by_the_earlier(output_emitter)
            if no is None:
                return
            if key_models.of_the_key(no):
                voice.failed(no)
                raise no
            key_models.let_go(MODELS[voice.route])  # (asked for no longer: the new one has its turn again)
            if not key_models.ended(no):
                raise no
        line, asked, wait = None, voice._model, FIRST if voice._before else self._conn_options.timeout
        try:
            try:
                async with asyncio.timeout(wait) as first:  # (all of it up to her first sound; see SOUND)
                    async def says() -> None:
                        async for piece in line.speak(self.input_text, self.direction):
                            first.reschedule(None)
                            output_emitter.push(piece)
                    try:
                        line = await voice.line()
                        voice.ahead()
                        await says()
                    except APIError as e:  # (a line opened ahead may have died quietly, or a key's model has ended: once more)
                        quiet = line is not None and line.ahead and isinstance(e, APIConnectionError)
                        if line is not None and line.sound:
                            raise
                        if not quiet:
                            first.reschedule(asyncio.get_running_loop().time() + key_models.LIST + wait)
                            if not await voice.moved(e, asked):
                                raise
                        if line is not None:
                            await line.close()
                        line = await voice._open()
                        await says()
            except TimeoutError:
                raise APIConnectionError(f"OpenAI realtime made no sound in {wait:.0f} s") from None
            finally:
                if line is not None:
                    await line.close()
            output_emitter.flush()
            voice.heard(self.input_text, line)
        except APIError as e:
            if line is not None and line.sound and e.retryable:  # (part of it is out: once more would say that twice)
                log.warning("%s: a sentence ended early, after %.1f s of sound (%s)", voice.model, line.sound / 2 / RATE,
                            e.message[:120])
                output_emitter.flush()
                return
            if voice.another(e, line):
                no = await self._by_the_earlier(output_emitter, e)
                if no is None:
                    await voice._drop()
                    return
                if key_models.of_the_key(no) or getattr(no, "status_code", 0) == 403:
                    e = no
                elif isinstance(e, APIConnectionError):  # (two ways were tried: the voice behind speaks now)
                    e.retryable = False
            voice.failed(e)
            raise e from None

    async def _by_the_earlier(self, output_emitter, e: APIError | None = None) -> APIError | None:
        """The sentence in the voice of the earlier model: None once it is said, else why not. It has FIRST until its first
        sound too, and with that sound it takes the place of the new one, which failed by `e`: the next sentence does not
        wait again, also where this one is interrupted."""
        from speech.delivery import instructions
        instructions.set(self.direction)  # (in this sentence's own task: it reads its direction there)
        sound = 0
        try:
            async with asyncio.timeout(FIRST) as first, self._tts.older().synthesize(
                    self.input_text, conn_options=APIConnectOptions(max_retry=0, timeout=FIRST)) as speaking:
                async for part in speaking:
                    if not sound:
                        first.reschedule(None)
                        if e is not None:
                            key_models.stay(MODELS[self._tts.route], e)
                    sound += len(part.frame.data)
                    output_emitter.push(bytes(part.frame.data))
        except TimeoutError:
            return APIConnectionError(f"the earlier voice made no sound in {FIRST:.0f} s")
        except APIError as no:
            if not sound:
                no.retryable = no.retryable and not key_models.of_the_key(no)  # (a limit is asked once, and said)
                return no
            log.warning("%s: a sentence ended early (%s)", self._tts.older().model, type(no).__name__)
        output_emitter.flush()
        return None
