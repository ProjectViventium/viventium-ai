"""OpenAI's speech to text with the person's own key (core/plan_hearing.py ENGINES), where nobody picked a hearing: this
Mac's own stands behind it. The key asks as the row somebody picks does, its model, that one's follower and the one before it
(speech/factory.py, core/key_models.py): whole sentences, cut by this Mac's voice filter.
"""
from __future__ import annotations

import asyncio
import io
import wave
import weakref

from livekit import rtc
from livekit.agents import APIConnectOptions, APIStatusError
from livekit.agents import stt as lk

from core import accounts, key_models
from core.plan_hearing import Engine

WAIT = 10.0  # s, and as long as the recording is; then this Mac hears the same words
_ears: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()  # (one for each running loop: its line stays open between sentences)


async def recording(key: str, sound: bytes, language: str, words: list[str]) -> lk.SpeechEvent:
    from speech.factory import _KeySTT
    with wave.open(io.BytesIO(sound)) as file:
        frame = rtc.AudioFrame(file.readframes(file.getnframes()), file.getframerate(), file.getnchannels(), file.getnframes())
    loop = asyncio.get_running_loop()
    if (ears := _ears.get(loop)) is None:
        ears = _ears[loop] = _KeySTT(model=key_models.now("gpt-transcribe"), language=language, api_key=key)
    try:
        async with asyncio.timeout(WAIT + frame.duration):
            return await ears.recognize(frame, conn_options=APIConnectOptions(max_retry=0, timeout=WAIT))
    except APIStatusError as e:  # (no credit comes with the status of "too often", and says so in its code alone)
        empty = "insufficient_quota" in accounts.codes(e.body)
        from core import facts
        facts.http_error(e)
        error = APIStatusError("OpenAI did not take this recording", status_code=402 if empty else e.status_code)
        error.native_report = e.native_report
        raise error from None


BY_KEY = Engine(recording=recording)
