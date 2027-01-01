"""Her ears through a connected plan (STT=xai_plan, one engine for each plan: ENGINES), with this Mac's own hearing behind.

An engine only knows its provider's protocol: one line for a conversation (LiveKit's own stream, opened with a grant),
one request for a recording. What holds for every plan is here:

- the sound that has no words yet is kept (KEPT). A line that is refused, silent or cut loses nothing they said: that
  sound goes to the next line, or to this Mac's hearing (STT_URL), and what they say meanwhile after it;
- a refusal (core/plans.py) or a line that does not hold ends in this Mac's hearing for the rest of the conversation,
  told once and in plain words. Without a hearing on this Mac the same words say that typing works, never silence.
"""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
import contextlib
import dataclasses
import importlib
import os
import socket
import threading
import time
from typing import Any

from livekit import rtc
from livekit.agents import APIError, APIStatusError
from livekit.agents import stt as lk
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN, APIConnectOptions
from livekit.agents.utils import aio

from core import accounts, plans

RECORDING = 30.0  # s for the words of a recording at most (a long voice note),
ANSWER = 6.0  # and s beyond its own length for any one: a sentence in a talk is not waited for half a minute
LASTED = 30.0  # s a line must have held for a cut to be only a cut: a new one is opened at once
OFF = 2.0  # s without a frame: their microphone is off, and a line that is closed then was closed for its quiet
FAINT = 500  # of 32,768: when to wait for the microphone to return, never a reason to discard audio
KEPT = 30.0  # s of quiet kept between sentences
EARLY = 360.0  # s for a sentence still waiting for words. What was said while she was still on her way comes at once, with all the quiet
# behind it, and is kept as long as the page keeps it (call/ui/lib/native-call.ts EARS_MS, and START_MS behind a first start)


@dataclasses.dataclass(frozen=True)
class Engine:
    """How one plan hears. grant: core/plans.py Plan.grant; words: names they gave her ears to know (STT_VOCABULARY)."""
    recording: Callable[[Any, bytes, str, list[str]], Awaitable[lk.SpeechEvent]]  # (grant, a WAV file, language, words)
    line: Callable[[Any, str, list[str], APIConnectOptions], lk.RecognizeStream] | None = None  # None: recordings only,
    # and LiveKit cuts a conversation into them by its voice filter


ENGINES = {"xai_plan": "core.grok_hearing", "chatgpt_plan": "core.chatgpt_hearing",
           "openrouter_plan": "core.openrouter_hearing",
           "xai": "core.grok_hearing", "openai": "core.openai_hearing"}  # (by a key: core/plans.py KEYS)
# (each module's ENGINE, or BY_KEY, read when it is chosen)


def hearing(route: str, words: list[str]) -> "Hearing":
    return Hearing(route, getattr(importlib.import_module(ENGINES[route]), "BY_KEY" if route in plans.KEYS else "ENGINE"), words)


class Hearing(lk.STT):
    def __init__(self, route: str, engine: Engine, words: list[str]) -> None:
        line = engine.line is not None
        super().__init__(capabilities=lk.STTCapabilities(streaming=line, interim_results=line,
                                                         aligned_transcript="word" if line else False))
        self.route, self.plan, self.engine, self.words = route, plans.of(route), engine, words
        self.language = os.environ.get("STT_LANGUAGE", "")
        self.here = None  # this Mac's own hearing, where one is set up
        if os.environ.get("STT_URL"):
            from speech.factory import local_hearing
            self.here = local_hearing(words)
        self.vad = None  # a conversation's voice filter, and
        self.tell = lambda words, aloud: None  # how the person is told something in it (listens)
        self.refused = None  # the plan's refusal in this conversation
        self._moved = self._told = False

    @property
    def model(self) -> str:
        return self.route

    @property
    def provider(self) -> str:
        return self.plan.name

    def prewarm(self) -> None:
        """When a conversation begins: the plan's grant is asked for beside it, so their first sentence does not wait
        for a Keychain or for the plan's own program to start. What fails here is said when the sentence asks."""
        if not self.resting():
            threading.Thread(target=self._warm, name="plan-grant", daemon=True).start()

    def _warm(self) -> None:
        with contextlib.suppress(Exception):
            plans._grant(self.plan)

    def resting(self) -> bool:
        """This Mac hears, and the plan is not asked."""
        return self.here is not None and (self._moved or plans.refused(self.route, "listen"))

    def failed(self, e: APIError, last_try: bool = True) -> None:
        """The plan does not hear them. Told once: at once where this Mac hears instead or the plan refused, else when
        LiveKit has asked again as often as it does."""
        if self.route not in ("xai_plan", "xai") and not getattr(e, "not_connected", False):
            # The streaming adapter for Grok already records its response before translation.
            from core import facts
            native = facts.native_error(e)
            status = facts.amount(getattr(e, "status_code", None), 599)
            facts.fact("refusal", step="hearing", who=self.route, account="key" if self.route in plans.KEYS else "own",
                       app=status if status != native.get("http") else None, **native)
        if not e.retryable:
            self.refused = e
            if not getattr(e, "not_connected", False):
                plans.said(self.route, "listen", e.status_code)
        self._moved = self.here is not None
        if not self._told and (self._moved or not e.retryable or last_try):
            self._told = True
            there = self._moved and self._there()
            self.tell(plainly(self.plan.name, e, there, self.route in plans.KEYS, coming=self._moved and not there), not there)

    def again(self) -> None:
        """A recording: neither the plan nor this Mac heard this piece. Where this Mac's own hearing is not there, the next
        try asks the plan first again; one that is there is only slow, and is asked for one piece at a time (resting). (A
        conversation stays with this Mac, and was told so.)"""
        self._moved = self._moved and self._there()

    def _there(self) -> bool:
        """Whether this Mac's own hearing answers: its address opens once its model is loaded. One without an address does."""
        at = getattr(getattr(self.here, "_client", None), "base_url", None)
        if at is None:
            return True
        try:
            socket.create_connection((at.host, at.port or 80), 0.3).close()
        except OSError:
            return False
        return True

    def heard(self, event: lk.SpeechEvent) -> None:
        if event.type == lk.SpeechEventType.FINAL_TRANSCRIPT and event.alternatives and event.alternatives[0].text:
            plans.said(self.route, "listen", 200)

    def stream(self, *, language=NOT_GIVEN, conn_options=DEFAULT_API_CONNECT_OPTIONS) -> "_Stream":
        return _Stream(stt=self, conn_options=conn_options)

    async def _recognize_impl(self, buffer, *, language=NOT_GIVEN, conn_options=DEFAULT_API_CONNECT_OPTIONS) -> lk.SpeechEvent:
        if not self.resting():
            whole = rtc.combine_audio_frames(buffer)
            sound = whole.to_wav_bytes()
            try:
                event = await plans.asked(self.plan, lambda grant: self.engine.recording(
                    grant, sound, language or self.language, self.words), min(RECORDING, ANSWER + whole.duration))
                self.heard(event)
                return event
            except APIError as e:
                self.failed(e)
                if self.here is None:
                    raise
        return await self.here.recognize(buffer, language=language, conn_options=conn_options)


def listens(ears, vad, tell) -> None:
    """For a conversation: the voice filter this Mac's hearing cuts sentences with, and how the person is told something,
    tell(words, aloud). Nothing for any other hearing."""
    if isinstance(ears, Hearing):
        ears.vad, ears.tell = vad, tell


def plainly(name: str, e: APIError, here: bool, key: bool = False, coming: bool = False) -> str:
    why = (f"{name} is not connected, so it cannot hear you." if getattr(e, "not_connected", False) else
           f"{name} is not hearing you right now." if e.retryable or e.status_code not in plans.REFUSED else
           f"Your {name} key has no credit left for hearing you, or is at its limit." if key and e.status_code == 402 else
           f"{name} did not accept your key for hearing you." if key else
           f"Your {name} plan has nothing left right now, so it cannot hear you." if e.status_code == 402 else
           f"{name} did not let your account use its hearing.")
    then = ("This Mac hears you instead." if here else "Local speech on this Mac is not ready yet. You can type now." if coming else
            "What you type is answered. Settings has other ways to listen.")
    return f"{why} {then}"


def of_a_key(error) -> str:
    """What to tell whoever talks when the key they chose to be heard with is not taken, for it stays so; else ""."""
    route, status = os.environ.get("STT", ""), getattr(error, "status_code", 0)
    if status == 429 and "insufficient_quota" in accounts.codes(getattr(error, "body", None)):
        status = 402  # (no credit comes with the status of "too often", and says so in its code alone)
    if route not in plans.KEYS or status not in plans.REFUSED:
        return ""
    return plainly(plans.KEYS[route].name, APIStatusError("the key was not taken", status_code=status), False, key=True)


class _Stream(lk.RecognizeStream):
    def __init__(self, *, stt: Hearing, conn_options: APIConnectOptions) -> None:
        self._kept, self._held, self._gone = deque(), 0.0, 0.0  # (sound without words, its seconds, where on the line it begins)
        self._speaking, self._sound, self._came = False, asyncio.Event(), 0.0  # (whether sound comes, and when the last came)
        self._keeps = EARLY
        super().__init__(stt=stt, conn_options=conn_options)

    def end_input(self) -> None:
        super().end_input()
        self._sound.set()

    def push_frame(self, frame: rtc.AudioFrame) -> None:
        super().push_frame(frame)
        self._came = time.monotonic()
        self._sound.set()
        self._kept.append(frame)
        self._held += frame.duration
        while self._held > self._keeps:
            if self._held <= EARLY and any(self._kept[0].data):
                break  # A cut may still require this sentence from its first word.
            self._drop()

    @staticmethod
    def _quiet(frame) -> bool:
        return max(frame.data, default=0) < FAINT and min(frame.data, default=0) > -FAINT

    def _drop(self) -> None:
        seconds = self._kept.popleft().duration
        self._held, self._gone = self._held - seconds, self._gone + seconds

    def _nothing_lost(self) -> bool:
        """The line ended while their microphone was off, with no sentence begun, and no words can be in what it was given."""
        return (time.monotonic() - self._came > OFF and not self._input_ch.closed and not self._speaking and
                all(self._quiet(f) for f in self._kept))

    async def _run(self) -> None:
        ears: Hearing = self._stt
        while not ears.resting():
            if ears.refused:  # (once in a conversation: LiveKit may open her ears again)
                raise ears.refused
            await self._sound.wait()  # (no line is held open for a microphone that is off)
            if self._input_ch.closed and not self._kept:
                return
            began = time.monotonic()
            try:
                return await plans.asked(ears.plan, self._line)
            except APIError as e:
                if e.retryable and self._nothing_lost():
                    self._sound.clear()  # (the next line is opened for their next sound)
                    continue
                if e.retryable and time.monotonic() - began > LASTED:
                    if self._came < began and not self._speaking:  # (it had all of this sound, and heard no words in it)
                        while self._kept:
                            self._drop()
                        if not self._input_ch.closed:  # (else nothing more comes, and it ends)
                            self._sound.clear()
                    continue
                ears.failed(e, self._num_retries >= self._conn_options.max_retry)
                if ears.here is None:
                    raise
        await self._hear(lk.StreamAdapter(stt=ears.here, vad=ears.vad).stream(conn_options=self._conn_options))

    async def _line(self, grant) -> None:
        ears: Hearing = self._stt
        await self._hear(ears.engine.line(grant, ears.language, ears.words,
                                          dataclasses.replace(self._conn_options, max_retry=0, timeout=plans.OPEN)), ears.heard, ears.plan)

    async def _hear(self, hearer: lk.RecognizeStream, heard=lambda event: None, plan=None) -> None:
        """One hearer, first for the sound without words yet and then for what comes, until it ends or fails."""
        if self._speaking:  # (words of theirs are out already: what the last hearer began ends here)
            self._pass(lk.SpeechEvent(type=lk.SpeechEventType.END_OF_SPEECH))
        before, self._input_ch, self._gone = self._input_ch, self._InputChan(), 0.0
        first = list(self._kept)  # (what waited in the queue before is in it too)
        self._input_ch.input_started_at = before.input_started_at
        if before.input_started_at is not None:
            hearer.start_time_offset = time.time() - before.input_started_at
        if before.closed:
            self._input_ch.close()

        async def give() -> None:
            with contextlib.suppress(RuntimeError):  # (a hearer that failed takes no more sound: said by its events)
                if plan and first:
                    await asyncio.to_thread(plans._check_on, plan)
                for frame in first:
                    hearer.push_frame(frame)
                checked = 0
                async for sound in self._input_ch:
                    if plan:
                        if not checked:
                            # Only the sound already here is covered by this check.
                            checked = 1 + self._input_ch.qsize()
                            await asyncio.to_thread(plans._check_on, plan)
                        checked -= 1
                    if isinstance(sound, rtc.AudioFrame):
                        hearer.push_frame(sound)
                    else:
                        hearer.flush()
                hearer.end_input()

        async def receive() -> None:
            async for event in hearer:
                if event.type == lk.SpeechEventType.FINAL_TRANSCRIPT:
                    heard(event)
                    end = event.alternatives[0].end_time if event.alternatives else 0
                    while self._kept and (not end or self._gone + self._kept[0].duration / 2 < end - hearer.start_time_offset):
                        self._drop()
                    self._keeps = KEPT
                self._pass(event)

        async with hearer:
            giving, taking = asyncio.create_task(give()), asyncio.create_task(receive())
            try:
                await asyncio.wait((giving, taking), return_when=asyncio.FIRST_COMPLETED)
                if giving.done():
                    giving.result()  # A switch-off closes the remote stream and replays unconfirmed audio here.
                await taking
            finally:
                self._input_ch.input_started_at = hearer._input_ch.input_started_at  # (the next hearer's words on one clock)
                await aio.cancel_and_wait(giving, taking)

    def _pass(self, event: lk.SpeechEvent) -> None:
        if event.type in (lk.SpeechEventType.START_OF_SPEECH, lk.SpeechEventType.END_OF_SPEECH):
            self._speaking = event.type == lk.SpeechEventType.START_OF_SPEECH
        self._event_ch.send_nowait(event)
