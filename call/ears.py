"""Her ears on this Mac's Whisper, without the words Whisper makes up from a sound with no speech in it.

Whisper (large-v3-turbo on whisper.cpp) answers a short hum, breath or throat sound that passed both voice filters with
a filler from the subtitles it learned on: once, 10 of 13 lines of one call were a lone "thank you" never
said, each from a sound of 0.2 to 1.6 s. The published fix, a filler with a high no_speech_prob, does nothing here:
no_speech_prob was about 1e-11 for noise and speech alike. What does separate them is how sure Whisper was of its own
words: avg_logprob, which its verbose_json answer carries for each segment and LiveKit's plugin drops.

This is a filter on the recognizer's own error, never on what the person means. An answer that is wholly one of FILLERS (lower
case, no punctuation) with avg_logprob below SURE is no words; a lone "." (nothing but punctuation) is never words; any
other answer passes untouched. Measured on made-up sounds: with her
voice filter on, as live, it dropped 9 of 9 false fillers; with it off, 194 of 210; it lost 1 of 131 spoken thank-yous.
Not yet measured on real use, so each short line is noted in her turns log: how long its sound was, avg_logprob,
whether it was a filler and was kept, and whether her ears were on their page or on a call leg. Never the words.

The plugin's own request, errors and language stay as they are: only the answer its client gets is judged (heard()).
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import os
import re
import time
import wave

FILLERS = frozenset(("thank you", "thank you so much", "thank you very much", "thanks", "thanks for watching",
                     "thank you for watching", "you", "bye", "bye bye"))
SURE = -0.25  # (avg_logprob: below it, a lone filler was not speech)
FIRST_WORDS = 5.0  # (seconds: how long words said before she was there wait for her ears to open)
SHORT = 2.0  # (seconds of sound: a line this short, or one dropped, is noted)


def said(text: str) -> str:
    """The answer as FILLERS are written: lower case, no punctuation, one space between words."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def words(text: str, sure: float | None) -> bool:
    """Whether Whisper's answer is words (see above): not when it is nothing but punctuation, or wholly a filler Whisper
    was not sure of. An answer without a score is words."""
    plain = said(text)
    return bool(plain) and not (plain in FILLERS and sure is not None and sure < SURE)


def ears(made, note, where):
    """Her ears as speech/factory.stt() made them; on this Mac's Whisper, with heard() on each answer. note(kind,
    **fields) writes her turns log; where() says whom her ears follow now ("page" or "leg")."""
    client = getattr(made, "_client", None)
    if os.environ.get("STT", "whisper_local") != "whisper_local" or client is None:
        return without_its_request(made)
    transcriptions = client.audio.transcriptions

    async def create(*, file, **asked):
        made.asked = getattr(made, "asked", 0) + 1  # (a sound is out for its words: FirstWords' hold waits for them)
        try:
            answer = await transcriptions.create(file=file, **asked)
        finally:
            made.asked -= 1
        try:
            return heard(answer, file, note, where)
        except Exception:  # noqa: BLE001 (keep the user's words if this filter fails)
            return answer

    made._client = _As(client, audio=_As(client.audio, transcriptions=_As(transcriptions, create=create)))
    return made


def without_its_request(made):
    """An online hearing whose failures say what failed, by name and status, never the request. LiveKit's own errors pass
    as they are; any other one stops this hearing as before."""
    if not getattr(getattr(made, "capabilities", None), "streaming", False):
        return made
    from livekit.agents import APIError
    opened = made.stream

    def stream(**asked):
        hearing = opened(**asked)
        run = hearing._run

        async def named():
            try:
                return await run()
            except APIError:
                raise
            except Exception as e:
                raise ConnectionError(f"{type(e).__name__} {getattr(e, 'status', '')}".strip()) from None

        hearing._run = named  # (LiveKit starts it once this has returned: stt.RecognizeStream)
        return hearing

    made.stream = stream
    return made


async def wake(made, note) -> None:
    """This Mac's Whisper made ready before his first words. Left alone for an hour or two, macOS had put its model's memory
    aside, and the first words of the next call waited for it: 6.1 s once, against 0.2 s. Half a second of silence, asked for with
    the server's own voice filter off: with it on, silence is dropped before the model is ever read. What Whisper says of
    it is thrown away. Never a provider's hearing: that one is asked only for his own words."""
    client = getattr(made, "_client", None)
    if os.environ.get("STT", "whisper_local") != "whisper_local" or client is None:
        return
    client = getattr(client, "_real", client)  # (not through heard(): nothing was said)
    began = time.monotonic()
    with contextlib.suppress(Exception):  # (his words wake it then, as before)
        await client.audio.transcriptions.create(file=("wake.wav", _silence(), "audio/wav"), model="whisper-1",
                                                 language=os.environ.get("STT_LANGUAGE", "en"),
                                                 extra_body={"vad": "false"}, timeout=60)
        note("hearing_ready", seconds=round(time.monotonic() - began, 2))


class FirstWords:
    """Their first words, said while she was on her way or their microphone was, come with it (LiveKit's own pre-connect
    buffer: call/ui/lib/first-words.ts, ios/Light/Sources/Call.swift), some tenths of a second before her ears open: a
    place to talk is asked for first. LiveKit drops whatever reaches closed ears, so the words wait for hers. Their
    microphone off again meanwhile, or her ears still closed after FIRST_WORDS (every place taken): the words go."""

    def __init__(self) -> None:
        self.given, self.seconds = asyncio.Event(), 0.0  # (handed to her ears, and how long they are)
        self.heard = False  # (words of theirs were heard in this room: the greeting's hold, call/agent.py they_speak_first)

    def keep(self, session, room, late: bool) -> None:  # (late: their microphone was on before this, its buffer is past)
        early = session.room_io._pre_connect_audio_handler
        take = early.wait_for_data
        if late:
            self.given.set()

        def on(track_id: str) -> bool:
            return any(t.sid == track_id and not t.muted for p in room.remote_participants.values()
                       for t in p.track_publications.values())

        async def wait_for_data(track_id: str):
            try:
                frames, end = await take(track_id), time.monotonic() + FIRST_WORDS
                while frames and not session.input.audio_enabled:
                    if time.monotonic() > end or not on(track_id):
                        frames = []
                    await asyncio.sleep(0.02)
                self.seconds = sum(frame.duration for frame in frames)
                return frames
            finally:
                self.given.set()

        early.wait_for_data = wait_for_data


def _silence(seconds: float = 0.5, rate: int = 16000) -> bytes:
    with io.BytesIO() as out:
        with wave.open(out, "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(rate)
            sound.writeframes(bytes(int(seconds * rate) * 2))
        return out.getvalue()


def heard(answer, file, note, where):
    """One answer of Whisper's: no words when words() says so, else as it was; noted when short or dropped."""
    segments = getattr(answer, "segments", None) or []
    scores = [s.avg_logprob for s in segments if isinstance(getattr(s, "avg_logprob", None), (int, float))]
    sure = sum(scores) / len(scores) if scores else None
    text = getattr(answer, "text", "") or ""
    kept = words(text, sure)
    seconds = _seconds(file)
    if not kept or seconds is None or seconds <= SHORT:
        note("heard", seconds=None if seconds is None else round(seconds, 2),
             avg_logprob=None if sure is None else round(sure, 3), filler=said(text) in FILLERS, kept=kept, ears=where())
    if kept or not text:
        return answer
    return answer.model_copy(update={"text": ""})


def _seconds(file) -> float | None:
    """How long the sound sent was (the plugin sends ("file.wav", bytes, "audio/wav"))."""
    try:
        with wave.open(io.BytesIO(file[1])) as sound:
            return sound.getnframes() / sound.getframerate()
    except (wave.Error, EOFError, TypeError, IndexError, ZeroDivisionError):
        return None


class _As:
    """An object as it was, but for the attributes given (the plugin's client with heard() on its transcriptions)."""

    def __init__(self, real, **own):
        self._real = real
        self.__dict__.update(own)

    def __getattr__(self, name):
        return getattr(self._real, name)
