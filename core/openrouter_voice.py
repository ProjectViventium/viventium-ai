"""Grok's voice through OpenRouter, one sentence at a time, with the key OpenRouter gave this app (core/openrouter.py).

A call, the iPhone and Telegram speak with it as with Eve by a key. The words go as they are, so her laughs and her soft
halves (xAI's own marks: [laugh], <soft>...</soft>) reach the same voice. mp3, since OpenRouter does not say at which rate
its bare sound comes.
"""
import asyncio

import aiohttp
from livekit.agents import APIConnectionError, APIStatusError, tts, utils
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

from core import grok_voices, openrouter


class Voice(tts.TTS):
    def __init__(self, voice: str | None, http_session=None):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=False), sample_rate=24000, num_channels=1)
        self.voice, self.http_session = voice or "eve", http_session

    @property
    def model(self) -> str:
        return openrouter.model()

    @property
    def provider(self) -> str:
        return "OpenRouter"

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        if "[[" in text:
            from speech.mac_commands import clean
            text = clean(text, allow=False)
        return _Sentence(tts=self, input_text=text, conn_options=conn_options)


class _Sentence(tts.ChunkedStream):
    async def _run(self, output_emitter):
        request, wait = utils.shortuuid(), self._conn_options.timeout
        output_emitter.initialize(request_id=request, sample_rate=24000, num_channels=1, mime_type="audio/mpeg")
        try:
            async with asyncio.timeout(wait) as first:  # (all of it up to the first sound: 10 s a try, two tries, then the
                key = await asyncio.to_thread(openrouter.key)  # voice behind it)
                if not key:
                    raise APIStatusError("OpenRouter is not connected", status_code=401, request_id=request)
                name = await asyncio.to_thread(openrouter.model)
                voice = await asyncio.to_thread(grok_voices.spoken, self._tts.voice, openrouter.ID)
                session = self._tts.http_session or utils.http_context.http_session()
                async with session.post(
                    openrouter.api() + "/audio/speech", headers={"Authorization": f"Bearer {key}"},
                    json={"model": name, "input": self.input_text, "voice": voice, "response_format": "mp3"},
                    allow_redirects=False, timeout=aiohttp.ClientTimeout(total=30, sock_read=wait),
                ) as answer:
                    if answer.status == 404:  # (that model is gone there: the next sentence asks for the one that is)
                        await asyncio.to_thread(openrouter.ask_voices, name)
                    if answer.status != 200:
                        no = openrouter.refusal(answer.status, await answer.content.read(1 << 16))
                        raise APIStatusError("OpenRouter did not speak", status_code=no, request_id=request)
                    async for chunk in answer.content.iter_chunked(8192):
                        first.reschedule(None)
                        output_emitter.push(chunk)
        except (aiohttp.ClientError, TimeoutError):
            raise APIConnectionError("OpenRouter is not answering") from None
