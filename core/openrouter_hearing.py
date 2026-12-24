"""Grok's hearing through OpenRouter, from the person's own credit there (core/plan_hearing.py ENGINES).

Whole sentences, cut by this Mac's voice filter: OpenRouter takes recordings, it has no open line. Its page for this:
https://openrouter.ai/docs/guides/overview/multimodal/stt (an OpenAI-style form; Grok's hearing there takes `keyterms[]`,
the names they gave her ears). The key is theirs, made with Connect OpenRouter (core/openrouter.py).
"""
from __future__ import annotations

import asyncio
import re

import aiohttp
from livekit.agents import APIConnectionError
from livekit.agents import stt as lk

from core import accounts, openrouter
from core.plan_hearing import Engine

WAIT = aiohttp.ClientTimeout(total=None, sock_connect=5, sock_read=10)  # s; then this Mac hears the same words
_well = False  # (whether it heard since its account was last found at fault, or since this program began)


async def _account(failure: str) -> None:
    """Settings says at their account what it found, as for the voice (call/voice_key.py): no credit, or a key refused;
    and that this is over, once, when it hears again."""
    global _well
    if _well and not failure:
        return
    _well = not failure
    await asyncio.to_thread(*((accounts.down, openrouter.KEY, failure, None, "voice") if failure else
                              (accounts.heard, openrouter.KEY, 0.0)))


async def recording(key: str, sound: bytes, language: str, words: list[str]) -> lk.SpeechEvent:
    """The words of one recording (a WAV file). Whatever it does not hear, this Mac hears instead, and the next
    conversation asks here again: there can be credit by then, or the next model."""
    form = aiohttp.FormData()
    form.add_field("file", sound, filename="audio.wav", content_type="audio/wav")
    model = await asyncio.to_thread(openrouter.model, openrouter.HEARING)
    form.add_field("model", model)
    if re.fullmatch(r"[a-z]{2}", language):
        form.add_field("language", language)
    for word in words if await asyncio.to_thread(openrouter.takes_names) else ():
        form.add_field("keyterms[]", word)
    async with aiohttp.ClientSession() as session, session.post(
            openrouter.api() + "/audio/transcriptions", data=form, headers={"Authorization": f"Bearer {key}"},
            allow_redirects=False, timeout=WAIT) as answer:
        if answer.status != 200:
            status = openrouter.refusal(answer.status, await answer.content.read(1 << 16))
            if status in (401, 402):
                await _account(accounts.failure_of(status, subscription=True))
            if status == 401:
                raise openrouter.NotConnected
            if status == 404:  # (that model is gone there)
                await asyncio.to_thread(openrouter.ask_voices, model)
            raise APIConnectionError(f"OpenRouter did not hear this ({status})")
        try:
            text = (await answer.json(content_type=None))["text"]
        except (ValueError, KeyError, TypeError):
            text = None
        if not isinstance(text, str):
            raise APIConnectionError("OpenRouter answered without words")
    await _account("")
    return lk.SpeechEvent(type=lk.SpeechEventType.FINAL_TRANSCRIPT,
                          alternatives=[lk.SpeechData(language=language, text=text.strip())])


ENGINE = Engine(recording=recording)
