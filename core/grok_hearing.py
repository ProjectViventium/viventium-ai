"""xAI's speech to text, asked with the Grok sign-in Eve speaks through (core/plan_hearing.py ENGINES).

LiveKit's xAI plugin speaks its protocol and is made for a key: one address built in, no word of its own when a recording
is refused (it reads as "nothing was said"), and no end to its wait for a line that never says it is ready. Those three are
mended here, and a week that is used up is told from a refusal (_status); the protocol, and what ends a turn, stay the plugin's, as with a key.

xAI's pages: docs.grok.com/developers/model-capabilities/audio/speech-to-text and docs.grok.com/stt-streaming.ws.json.
"""
from __future__ import annotations

import asyncio
import contextlib
import functools
from types import SimpleNamespace

import aiohttp
from livekit.agents import APIConnectionError, APIStatusError, APITimeoutError, DEFAULT_API_CONNECT_OPTIONS
from livekit.plugins.xai import stt as xai

from core import accounts, facts, grok_sign_in, plans
from core.plan_hearing import Engine

ADDRESS = "https://api.grok.com/v1/stt"  # (as xAI's page writes it; its own program asks the same of api.x.ai)
FOR_A_KEY = "https://api.x.ai/v1/stt"  # (where the plugin asks with a key)
HEADERS = plans.PLANS["xai_plan"].headers


def address(by_key: bool = False) -> str:
    return grok_sign_in.api_url() + "/stt" if grok_sign_in.stand_in() else FOR_A_KEY if by_key else ADDRESS


def _known(words: list[str]) -> list[str]:
    return [word[:50] for word in words[:100]]  # (as many, and as long, as xAI takes)


async def _status(answer, by_key=False) -> int:
    """What xAI's refusal means: a plan with nothing left comes with the 403 of an account it refuses, and says so in its
    code alone (core/accounts.py CODE_STATUS)."""
    body = None
    with contextlib.suppress(aiohttp.ClientError, TimeoutError, OSError):
        async with asyncio.timeout(1):
            body = await answer.content.read(1 << 16)
    status = accounts.status_meant(answer.status, SimpleNamespace(body=body))
    code = next((c for c in accounts.codes(body) if c in accounts.KINDS), None)
    facts.fact("refusal", step="hearing", who="xai" if by_key else "xai_plan", account="key" if by_key else "own",
               http=answer.status, app=status if status != answer.status else None, code=code)
    return status


async def recording(token: str, sound: bytes, language: str, words: list[str], by_key: bool = False):
    form = aiohttp.FormData()
    if language:
        form.add_field("language", language)
        form.add_field("format", "true")
    for word in _known(words):
        form.add_field("keyterm", word)
    form.add_field("file", sound, filename="audio.wav", content_type="audio/wav")  # (last: xAI's page asks for it so)
    async with aiohttp.ClientSession() as session, session.post(address(by_key), data=form, headers=HEADERS(token),
                                                                allow_redirects=False) as answer:
        if answer.status != 200:
            raise APIStatusError("Grok did not take this recording", status_code=await _status(answer, by_key))
        return xai._prerecorded_transcription_to_speech_event(await answer.json(), enable_diarization=False)


async def _stay(*_) -> None:
    raise aiohttp.ClientError("redirected")


class _Session:
    """The plugin's session for its one line: at one address, as this sign-in, and never where a redirect points (a
    WebSocket's own request has no switch for that)."""

    def __init__(self, token: str, to: str) -> None:
        self._to = to
        trace = aiohttp.TraceConfig()
        trace.on_request_redirect.append(_stay)
        trace.on_request_end.append(self._answered)
        self._real, self._headers, self._refused = aiohttp.ClientSession(trace_configs=[trace]), HEADERS(token), 0

    async def _answered(self, _session, _context, done) -> None:
        if done.response.status >= 400:  # (aiohttp's own error for a line that is refused has the status, not the answer)
            self._refused = await _status(done.response, self._to == address(True))

    @property
    def closed(self) -> bool:
        return self._real.closed

    async def close(self) -> None:
        await self._real.close()

    async def ws_connect(self, _address, *, headers, **asked):
        # LiveKit always puts a language in its query. An omitted field lets the service detect it.
        asked["params"] = [(k, v) for k, v in asked["params"] if k != "language" or v]
        try:
            return await self._real.ws_connect(self._to, headers=self._headers, **asked)
        except aiohttp.WSServerHandshakeError as e:
            e.status = self._refused or e.status
            raise  # (aiohttp's own: the plugin makes LiveKit's error of it, by its status and without the request)


class _Line(xai.SpeechStream):
    async def _run(self) -> None:
        self._waiting = None
        try:
            await super()._run()
        finally:
            if self._waiting:
                self._waiting.cancel()
            await self._session.close()

    async def _connect_ws(self):
        socket = await super()._connect_ws()
        self._waiting = asyncio.create_task(self._until_ready(socket))
        return socket

    async def _until_ready(self, socket) -> None:
        """A line that is open and never says it is ready would be waited for without end. Closed, it is a line that
        failed, and somebody else hears."""
        await asyncio.sleep(plans.OPEN)
        if not self._server_ready.is_set():
            await socket.close()


# Somebody who thinks in the middle of a sentence is not finished. Without xAI's own judge of that ("Smart Turn") its line
# ends their turn at any pause, after 0.8 to 1 s, and her turn model here would too: the half sentence comes with a full stop.
# With it a second of thinking stays one turn, and an end comes no later than without it (0.6 to 1.1 s behind the voice). A
# half that sounds whole still ends within two seconds. Where it stays unsure, their turn ends after 2.5 s of quiet.
JUDGE = {"smart_turn": 0.7, "smart_turn_timeout": 2500}


def line(token: str, language: str, words: list[str], conn_options, by_key: bool = False) -> _Line:
    made = xai.STT(api_key=token, language=language, **JUDGE, **({"keyterm": _known(words)} if words else {}))
    return _Line(stt=made, opts=made._opts, conn_options=conn_options, api_key=token, http_session=_Session(token, address(by_key)))


class Direct(xai.STT):
    """A selected key uses the same unsteered requests, without adding a backup."""

    def stream(self, *, language=None, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return _Line(stt=self, opts=self._sanitize_options(language=language or self._opts.language),
                     conn_options=conn_options, api_key=self._api_key, http_session=_Session(self._api_key, address(True)))

    async def _recognize_impl(self, buffer, *, language, conn_options):
        from livekit import rtc
        try:
            async with asyncio.timeout(conn_options.timeout):
                return await recording(self._api_key, rtc.combine_audio_frames(buffer).to_wav_bytes(),
                                       language or self._opts.language, [], by_key=True)
        except TimeoutError:
            raise APITimeoutError() from None
        except aiohttp.ClientError:
            raise APIConnectionError("Speech recognition is unavailable") from None


ENGINE = Engine(recording=recording, line=line)
BY_KEY = Engine(recording=functools.partial(recording, by_key=True), line=functools.partial(line, by_key=True))
