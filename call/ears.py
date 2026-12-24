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
Not yet measured on real use, so each short line is noted in her turns log: how long its sound was, avg_logprob (or the two
numbers of the hearing without a graphics chip, core/hearing.py), whether it was a filler and was kept, and whether her ears
were on their page or on a call leg. Never the words.

The plugin's own request and language stay as they are: only the answer its client gets is judged (heard()).

And a sentence is not lost because her hearing is slow, still starting or away for a moment: it is asked for again, up to
GIVEN, and after LATE the page says that it waits, or at the end that it did not come through (class Waiting).
"""
from __future__ import annotations

import asyncio
import collections
import contextlib
import io
import os
import re
import time
import wave
from types import SimpleNamespace

from httpx2 import ConnectError
from livekit.agents.utils.audio import silence_frame
from livekit.agents.voice.room_io._input import _ParticipantAudioInputStream
from openai import APIError

HERE = ("whisper_local", "mac_local")  # (STT: a hearing on this Mac, both at one address)
FILLERS = frozenset(("thank you", "thank you so much", "thank you very much", "thanks", "thanks for watching",
                     "thank you for watching", "you", "bye", "bye bye"))
SURE = -0.25  # (avg_logprob: below it, a lone filler was not speech)
NOTHING = 2  # (of 32768: an open line that carries no sound yet hands out 1; a microphone in a quiet room more than this)
FIRST_WORDS = 5.0  # (seconds: how long words said before she was there wait for her ears to open)
SHORT = 2.0  # (seconds of sound: a line this short, or one dropped, is noted)
LATE = 3.5  # (seconds a sentence waits for its words before the page says so: Whisper on a graphics chip takes 1 to 2)
GIVEN = 90.0  # (seconds a sentence may wait for its words. LiveKit hung up on a slow Whisper at 30, which then began anew)
AGAIN = 2.0  # (seconds before a hearing that is not there is asked again)
BROKEN = 3  # (times her hearing may break off over one sentence: a sound that ends it must not end it for good)
STANDS = 10.0  # (seconds the page says that a sentence did not come through)
BEGUN = 1.0  # (a sentence that ends this many seconds after a switch was begun before it)
ENDS = 3.0  # (seconds of quiet that end a sentence: the voice filter takes 0.55, Grok's line up to 2.5: last_words)
APART = 0.3  # (seconds: no two sentences end this close together, the voice detection waits longer than that for an end)


def said(text: str) -> str:
    """The answer as FILLERS are written: lower case, no punctuation, one space between words."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def words(text: str, sure: float | None) -> bool:
    """Whether Whisper's answer is words (see above): not when it is nothing but punctuation, or wholly a filler Whisper
    was not sure of. An answer without a score is words."""
    plain = said(text)
    return bool(plain) and not (plain in FILLERS and sure is not None and sure < SURE)


async def nobody(_said: str) -> None:
    """(no page to tell)"""


def ears(made, note, where, late=nobody):
    """Her ears as speech/factory.stt() made them; on this Mac's Whisper, with heard() on each answer. note(kind,
    **fields) writes her turns log; where() says whom her ears follow now ("page" or "leg"); late(said) tells the page of a
    sentence that waits for its words (Waiting)."""
    if (own := on_this_mac(made)) is not made:
        if own is not None:  # (behind a connected plan's hearing)
            made.waiting = _sure(own, note, where, late, made).waiting
        return without_its_request(made)
    return _sure(made, note, where, late)


def on_this_mac(made):
    """This Mac's own hearing in these ears: they themselves, or the one behind a connected plan's or a key's
    (core/plan_hearing.py here). None without one."""
    own = made if os.environ.get("STT", "whisper_local") in HERE else getattr(made, "here", None)
    return own if getattr(own, "_client", None) is not None else None


def _sure(made, note, where, late, asks=None):
    """This Mac's own hearing with heard() on each answer. asks: the ears that count it, where it stands behind others."""
    client, asks = made._client, asks or made
    transcriptions, waiting = client.audio.transcriptions, Waiting(note, late)

    async def create(*, file, **asked):
        async def ask():
            asks.asked = getattr(asks, "asked", 0) + 1  # (a sound is out for its words: FirstWords' hold waits for them)
            try:
                return await transcriptions.create(file=file, **{**asked, "timeout": GIVEN})
            finally:
                asks.asked -= 1

        answer = await waiting.answer(ask)
        if answer is None:
            return SimpleNamespace(text="")
        try:
            return heard(answer, file, note, where)
        except Exception:  # noqa: BLE001 (keep the user's words if this filter fails)
            return answer

    made._client, made.waiting = _As(client, audio=_As(client.audio, transcriptions=_As(transcriptions, create=create))), waiting
    return made


class Waiting:
    """Sentences that wait for their words, one at a time (LiveKit asks for the next only once this one is over). A
    hearing that is not there yet, or was started again, is asked again with the same sound, for GIVEN since it was said:
    nobody is answered to words of minutes ago."""

    def __init__(self, note, late) -> None:
        self.note, self.late = note, late
        self.since = self.over = 0.0  # (when the one that is asked for now was said, and when the last answer came)
        self.said = collections.deque(maxlen=300)  # (when somebody stopped speaking, each time)
        self.limit: asyncio.Timeout | None = None  # (how long that one is asked for)
        self.gone = -BEGUN  # (when they were last let go of)
        self.telling: asyncio.Task | None = None  # (what tells the page: one word after the other)
        self.lost = self.stands = False  # (whether a "lost" is still to be told, and whether a line stands there)
        self.until = 0.0  # ("lost" stands at least until then)

    def ended(self) -> None:
        """Somebody stopped speaking now (her session's own voice detection: call/agent.py _on_user_state)."""
        self.said.append(asyncio.get_running_loop().time())

    async def answer(self, ask):
        """One sentence's answer, or None: it did not come through, and the page says so."""
        clock = asyncio.get_running_loop().time
        behind, last = clock() - self.over < 0.25, self.since
        self.since = clock()
        if behind:  # (it may have stood behind another: said when somebody stopped speaking next after that one)
            self.since = next((at for at in self.said if at > last + APART), self.since)
        broken, why, lost = 0, "", True
        self._tell(self._waits(self.since + LATE))
        try:
            async with asyncio.timeout_at(self.since + (LATE if self.since - self.gone < BEGUN else GIVEN)) as self.limit:
                await asyncio.sleep(0)  # (its time was up before its turn came: not asked for at all)
                while broken < BROKEN:
                    try:
                        answer = await ask()
                        lost = False
                        return answer
                    except (APIError, ValueError) as e:  # (ValueError: an answer that cannot be read)
                        why, status = type(e).__name__, getattr(e, "status_code", 0)
                        if 400 <= status < 500:  # (the sound itself is refused)
                            broken = BROKEN
                        elif status != 503 and not isinstance(e.__cause__, ConnectError):  # (those two: not there yet)
                            broken += 1
                    if broken < BROKEN:
                        await asyncio.sleep(AGAIN)
        except TimeoutError:
            why = why or "TimeoutError"
        except asyncio.CancelledError:  # (the call, or this hearing, is over)
            lost = False
            raise
        finally:
            self.over, self.limit = clock(), None
            waited = self.over - self.since
            if lost or waited >= LATE:
                with contextlib.suppress(Exception):
                    self.note("hearing_late", seconds=round(waited, 1), broken=broken, why=why, lost=lost)
            self.lost = self.lost or lost
            self._tell(self._over())
        return None

    def let_go(self) -> None:
        """What was said until now is waited for no longer than LATE."""
        self.gone = asyncio.get_running_loop().time()
        if self.limit is not None:
            with contextlib.suppress(RuntimeError):  # (its limit is over in this very moment)
                self.limit.reschedule(max(self.gone, self.since + LATE))

    def did_not_come(self) -> None:
        """Words of theirs were lost on their way here (FirstWords): the page says so, for STANDS, as of a sentence."""
        self.lost = True
        self._tell(self._over() if self.limit is None else self._waits(self.since + LATE))

    def _tell(self, words) -> None:
        if self.telling is not None:
            self.telling.cancel()
        self.telling = asyncio.create_task(words)

    async def _waits(self, at: float) -> None:
        await self._owed()
        await self._rest(at)
        while True:  # (again and again: a page drops the line of a part that ended)
            self.stands = True
            await self.late("late")
            await asyncio.sleep(LATE)

    async def _over(self) -> None:
        await self._owed()
        if self.stands:
            await self._rest(0.0)
            await self.late("")
            self.stands = False

    async def _owed(self) -> None:
        if self.lost:  # (told also when the next sentence began before it could be)
            self.stands = True
            await self.late("lost")
            self.until, self.lost = asyncio.get_running_loop().time() + STANDS, False

    async def _rest(self, at: float) -> None:
        await asyncio.sleep(max(at, self.until) - asyncio.get_running_loop().time())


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
    if (own := on_this_mac(made)) is None:
        return
    client = getattr(own._client, "_real", own._client)  # (not through heard(): nothing was said)
    began = time.monotonic()
    with contextlib.suppress(Exception):  # (his words wake it then, as before)
        await client.audio.transcriptions.create(file=("wake.wav", _silence(), "audio/wav"), model="whisper-1",
                                                 language=os.environ.get("STT_LANGUAGE", "en"),
                                                 extra_body={"vad": "false"}, timeout=60)
        note("hearing_ready", seconds=round(time.monotonic() - began, 2))


async def last_words(session) -> None:
    """Their microphone went off, perhaps right behind their last word. A sentence ends by the quiet behind it, for the voice
    filter as for a line that is open, and no more sound comes: the quiet is given to them here, so that it is heard."""
    await asyncio.sleep(0.05)  # (what is on its way to her goes first)
    activity = getattr(session, "_activity", None)
    if rate := getattr(getattr(activity, "_audio_recognition", None), "_sample_rate", None):  # (none: she heard no sound yet)
        with contextlib.suppress(Exception):  # (whatever comes of it, the microphone is off)
            for _ in range(round(ENDS / 0.1)):
                activity.push_audio(silence_frame(0.1, rate))


class FirstWords:
    """Their first words, said while she was on her way or their microphone was, come with it (LiveKit's own pre-connect
    buffer: call/ui/lib/first-words.ts, ios/Light/Sources/Call.swift), some tenths of a second before her ears open: a
    place to talk is asked for first. LiveKit drops whatever reaches closed ears, so the words wait for hers. Their
    microphone off again meanwhile, or her ears still closed after FIRST_WORDS (every place taken): the words go. Words that
    began to come and did not come whole are lost too: the page is told so (lost), once, and it is taken back: a page of
    the phone that opens again later reads what stands there."""

    def __init__(self) -> None:
        self.given, self.seconds = asyncio.Event(), 0.0  # (handed to her ears, and how long they are)
        self.heard = False  # (words of theirs were heard in this room: the greeting's hold, call/agent.py they_speak_first)

    def keep(self, session, room, late: bool, lost=nobody) -> None:  # (late: their microphone was on before this, its buffer is past)
        early = session.room_io._pre_connect_audio_handler
        early._max_delta_s = early._timeout  # (a busy Mac takes the microphone late: LiveKit threw away what was over 1 s old, unsaid)
        take = early.wait_for_data
        if late:
            self.given.set()

        def on(track_id: str) -> bool:
            return any(t.sid == track_id and not t.muted for p in room.remote_participants.values()
                       for t in p.track_publications.values())

        async def wait_for_data(track_id: str):
            begun, frames, failed = bool(early._tasks), [], None  # (LiveKit is reading them already)
            try:
                try:
                    frames = await take(track_id)
                except Exception as e:  # (LiveKit notes why)
                    if on(track_id) and (begun or early._tasks or not isinstance(e, TimeoutError)):
                        self.waiting = getattr(getattr(session, "stt", None), "waiting", None) or Waiting(None, lost)
                        self.waiting.did_not_come()
                    failed = e
                end = time.monotonic() + FIRST_WORDS
                while not session.input.audio_enabled:  # (with nothing in it too: what comes on the open line waits behind this)
                    if time.monotonic() > end or not on(track_id):
                        frames = []
                        break
                    await asyncio.sleep(0.02)
                if failed:
                    raise failed
                if frames:
                    _no_gap(getattr(session.room_io, "audio_input", None))
                self.seconds = sum(frame.duration for frame in frames)
                return frames
            finally:
                self.given.set()

        early.wait_for_data = wait_for_data


# The page keeps their sound until her end of the open line is made, and is told in that very moment: what is said between the
# end of the one and the start of the other would be in neither, and told later it would be in both. (Set before any room is
# open: a microphone may reach her while her session is still starting.)
_makes = _ParticipantAudioInputStream._create_stream


def _made(self, track, participant):
    line = _makes(self, track, participant)

    async def tell() -> None:
        with contextlib.suppress(Exception):  # (not told: the page ends its kept sound by its own clock)
            await self._room.local_participant.publish_data(track.sid, reliable=True, topic="viv.line")
    self._told = asyncio.create_task(tell())
    return line


_ParticipantAudioInputStream._create_stream = _made


def _no_gap(line) -> None:
    """The open line behind kept words begins with its first sound. It runs from the moment she takes the microphone, silent
    until the first packet; the kept words reach up to that packet, so this silence would tear what is said across it. Only
    what already waits here, and only silence (a line that is open and carries nothing hands out 1 of 32768, never quite 0);
    the last one stays (LiveKit's queue, emptied by another hand than its own, never waits again and holds her whole program)."""
    waits = getattr(getattr(getattr(line, "_stream", None), "_queue", None), "_queue", None) or ()
    while len(waits) > 1 and waits[0] is not None and max(map(abs, waits[0].frame.data), default=0) <= NOTHING:
        waits.popleft()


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
    own = {name: number for name in ("sure_words", "sure_voice") if isinstance(number := getattr(answer, name, None), (int, float))}
    if not kept or seconds is None or seconds <= SHORT:
        note("heard", seconds=None if seconds is None else round(seconds, 2),
             avg_logprob=None if sure is None else round(sure, 3), filler=said(text) in FILLERS, kept=kept, ears=where(), **own)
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
