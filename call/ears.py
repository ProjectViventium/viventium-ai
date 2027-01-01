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
import contextvars
import copy
import dataclasses
import io
import itertools
import os
import plistlib
import re
import time
import wave
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import av
from httpx2 import ConnectError
from livekit import rtc
from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, LanguageCode, stt
from livekit.agents.utils.audio import calculate_audio_duration, silence_frame
from livekit.agents.voice.room_io._input import _ParticipantAudioInputStream
from livekit.agents.voice.agent_activity import AgentActivity
from livekit.agents.voice.room_io._pre_connect_audio import PreConnectAudioHandler
from livekit.plugins.silero import vad as silero_vad
from openai import APIError

from call import opus
from core import later
from core.paths import ROOT, data

HERE = ("whisper_local", "mac_local")  # (STT: a hearing on this Mac, both at one address)
FILLERS = frozenset(("thank you", "thank you so much", "thank you very much", "thanks", "thanks for watching",
                     "thank you for watching", "you", "bye", "bye bye"))
SWITCH = -0.1  # mean log probability: retry only a weak change of language (see _sure)
SURE = -0.25  # (avg_logprob: below it, a lone filler was not speech)
NOTHING = 2  # (of 32768: an open line that carries no sound yet hands out 1; a microphone in a quiet room more than this)
FIRST_WORDS = 5.0  # (seconds: how long words said before she was there wait for her ears to open)
SHORT = 2.0  # (seconds of sound: a line this short, or one dropped, is noted)
LATE = 3.5  # (seconds a sentence waits for its words before the page says so: Whisper on a graphics chip takes 1 to 2)
WHOLE = 0.4  # (of its own length: how long a piece is waited for where that is more than LATE. 50 s took 15.6 on a busy small Mac)
BEFORE = 18  # (bits of 32 ms: the sound kept from before somebody begins, so that their first word is whole. A piece has 0.5 s of it)
# (seconds a paused reply waits for the first word of the mind. The slowest of 299 first sounds took 4.9, a second one behind it
# 5 and more: its program starts afresh. Giving up asks the same again from the start and cuts the reply.)
DECIDES = 8.0
ENDING = 1.5  # (seconds left of a reply: a word said over these answers it)
GOES_OUT = 0.1  # (seconds a piece may take from its end until it is out for its words)
ALONG = 3.0  # (seconds somebody speaks on before what they said so far stands on the page, and from then on the least between two looks)
SETTLED = 10.0  # (seconds of sound: what somebody says without a pause is heard in parts of at least this while they go on)
QUIET = 0.2  # (seconds: a quiet between two words, too short to end what they say, where such a part may end)
WINDOW = 30.0  # (seconds: Whisper takes as long for a word as for this much sound)
MOST = 300.0  # (seconds of sound kept of one piece, as LiveKit's own voice detection does: call/agent.py)
WIDER = 3.0  # (seconds they speak on behind such a quiet, in which a longer one takes its place)
APART_AT_MOST = 0.2  # (seconds between the beginnings of one piece in the two voice filters: some bits of 32 ms)
GIVEN = 90.0  # (seconds a sentence may wait for its words. LiveKit hung up on a slow Whisper at 30, which then began anew)
AGAIN = 2.0  # (seconds before a hearing that is not there is asked again)
BROKEN = 3  # (times her hearing may break off over one sentence: a sound that ends it must not end it for good)
STANDS = 10.0  # (seconds the page says that a sentence did not come through)
CAME = 0.85  # (of the time their first words have to come: then she hears what came of them)
OPENS = 8.0  # (seconds she has waited for their first words, and they are here but not open yet: his page calls them lost at 12, lib/said.ts)
BEGUN = 1.0  # (a sentence that ends this many seconds after a switch was begun before it)
ENDS = 3.0  # (seconds of quiet that end a sentence: the voice filter takes 0.55, Grok's line up to 2.5: last_words)
IN_A_ROW = 0.01  # (seconds of work here, the voice detection's or on kept words, before everything else has its turn again)
APART = 0.3  # (seconds: no two sentences end this close together, the voice detection waits longer than that for an end)


class Turns:
    """LiveKit asks supports_language before each prediction, using the last substantial transcript."""
    provider = "livekit"

    def __init__(self, english, multilingual):
        self.english = self.current = english
        self.multilingual = multilingual
        self.other = None

    @property
    def model(self):
        return self.current.model

    async def supports_language(self, language):
        if not language or language.language == "en":
            self.current = self.english
            return True
        if self.other is None:
            self.other = self.multilingual()
        self.current = self.other
        return await self.other.supports_language(language)

    async def unlikely_threshold(self, language):
        return await self.current.unlikely_threshold(language or LanguageCode("en"))

    async def predict_end_of_turn(self, chat_ctx, **kwargs):
        return await self.current.predict_end_of_turn(chat_ctx, **kwargs)


def in_one(parts) -> str:
    """What is heard in parts, as one text. Each part is heard for itself, so its last word gets a full stop even where the
    sentence goes on: where the next one begins with a small letter that stop is none (a short form, 'p.m.', keeps its own)."""
    text = ""
    for part in ((part or "").strip() for part in parts):
        last = text.rpartition(" ")[2]
        if part[:1].islower() and last.endswith(".") and "." not in last[:-1]:
            text = text[:-1]
        text = f"{text} {part}".strip()
    return text


def said(text: str) -> str:
    """The answer as FILLERS are written: lower case, no punctuation, one space between words; the letters of every language."""
    return " ".join(re.sub(r"[\W_]+", " ", (text or "").lower()).split())


def words(text: str, sure: float | None) -> bool:
    """Whether Whisper's answer is words (see above): not when it is nothing but punctuation, or wholly a filler Whisper
    was not sure of. An answer without a score is words."""
    plain = said(text)
    return bool(plain) and not (plain in FILLERS and sure is not None and sure < SURE)


async def nobody(_said: str) -> None:
    """(no page to tell)"""


def ears(made, note, where, late=nobody, *, preview=None):
    """Her ears as speech/factory.stt() made them; on this Mac's Whisper, with heard() on each answer. note(kind,
    **fields) writes her turns log; where() says whom her ears follow now ("page" or "leg"); late(said) tells the page of a
    sentence that waits for its words (Waiting)."""
    from core.speaking import _language
    try:
        made.last_language = LanguageCode(_language(None)[0].partition("-")[0] or "en")
    except Exception:  # macOS may not have a preferred language available.
        made.last_language = LanguageCode("en")
    if (own := on_this_mac(made)) is not made:
        if own is not None:  # (behind a connected plan's hearing)
            made.waiting = _sure(own, note, where, late, made).waiting
            if not made.capabilities.streaming:
                # A recording service gets the whole sentence. Its local backup can show a preview.
                made.along = own.along
                made.along.preview_only = True
        made = without_its_request(made)
    else:
        made = _sure(made, note, where, late)
    line = getattr(getattr(made, "capabilities", None), "streaming", False)
    made.wordless = 0.0  # (seconds of the longest voice since their last words that none were heard in: _their_pause, call/agent.py _on_no_words)
    if hasattr(by_piece := getattr(made, "here", None) if line else made, "recognize"):
        made.pieces = Pieces(by_piece)
        if by_piece is made and (along := getattr(made, "along", None)):
            along.here = preview or where
            along.pieces, made.pieces.along = made.pieces, along
    return made


def open_line(made) -> bool:
    """Whether these ears hear by one line that is open all the time, and not piece by piece now."""
    return bool(getattr(getattr(made, "capabilities", None), "streaming", False)) and not getattr(made, "resting", bool)()


def on_this_mac(made):
    """This Mac's own hearing in these ears: they themselves, or the one behind a connected plan's or a key's
    (core/plan_hearing.py here). None without one."""
    own = made if os.environ.get("STT", "whisper_local") in HERE else getattr(made, "here", None)
    return own if getattr(own, "_client", None) is not None else None


# The plugin passes on only text and language. Keep this piece's unconfirmed hearing separate from both.
_recovery = contextvars.ContextVar("recovery", default=None)


def _sure(made, note, where, late, asks=None):
    """This Mac's own hearing with heard() on each answer. asks: the ears that count it, where it stands behind others."""
    client, asks = made._client, asks or made
    transcriptions, waiting = client.audio.transcriptions, Waiting(note, late)
    made.along = Along(transcriptions, made)

    async def create(*, file, **asked):
        async def ask():
            asks.asked = getattr(asks, "asked", 0) + 1  # (a sound is out for its words: FirstWords' hold waits for them)
            try:
                request = {**asked, "file": file, "timeout": GIVEN}
                recovery = _recovery.get()
                if recovery is not None:
                    request["extra_body"] = {"recover": "1"}
                answer = await transcriptions.create(**request)
                if recovery is not None:
                    recovery["candidate"] = getattr(answer, "candidate", "")
                # -nlp keeps the server safe on silence. Whisper still scores the words.
                # Only a weak switch gets a second reading. Keep the winning language.
                language = LanguageCode(getattr(answer, "language", "") or "")
                if language and language != "auto" and (answer.text or "").strip():
                    score = confidence(answer)
                    if score is None or score >= SWITCH:
                        if words(answer.text, score):  # (a cough has no language)
                            asks.last_language = language
                    elif asked.get("language") == "auto" and asks.last_language and language != asks.last_language:
                        with contextlib.suppress(Exception):  # keep the first transcript if the retry fails
                            async with asyncio.timeout(2):
                                retry = await transcriptions.create(**{**request, "language": asks.last_language})
                            if (other := confidence(retry)) is not None and other > score and words(retry.text, other):
                                return retry
                        if words(answer.text, score):
                            asks.last_language = language
                return answer
            finally:
                asks.asked -= 1

        if asyncio.current_task() is made.along.settling:  # (a part of what they still say: nothing waits for it yet)
            return heard(await ask(), file, note, where)
        answer = await waiting.answer(ask)
        if answer is None:
            return SimpleNamespace(text="")
        with contextlib.suppress(Exception):  # (keep the user's words if this filter fails)
            answer = heard(answer, file, note, where)
        if not (getattr(answer, "text", "") or "").strip():
            waiting.no_words()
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
        self.hers = False  # (whether the page leaves words that are being opened to her: opens)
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

    def opens(self, at: float) -> None:
        """Words of theirs are here and are still being opened (FirstWords): from then on they are hers to tell of, and the page,
        which heard them itself and would call them lost by its own clock, waits for nothing. No line for it: mostly nobody spoke."""
        self.hers = False
        if self.limit is None:
            self._tell(self._takes(at))

    def opened(self, handed: bool) -> None:
        """They are open, and handed to her ears or not."""
        if self.limit is None and self.telling is not None:
            if self.hers and not handed:
                self.did_not_come()
            elif self.lost or self.stands:  # (of a sentence before them)
                self._tell(self._over())
            elif not self.hers:
                self.telling.cancel()

    async def _takes(self, at: float) -> None:
        await self._owed()
        await self._rest(at)
        self.hers = True
        await self.late("")

    def no_words(self) -> None:
        """The answer that came in this moment has no word in it. Where the page had said that a sentence waits for its words, it
        says that it did not come through; a sound that was answered at once (a door, a cough) leaves no line."""
        if self.over - self.since >= LATE:
            self.did_not_come()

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
        self.stands = False
        await self.late("")  # (of every sentence: their page may have seen before her agent did that one waits)

    async def _owed(self) -> None:
        if self.lost:  # (told also when the next sentence began before it could be)
            self.stands = True
            await self.late("lost")
            self.until, self.lost = asyncio.get_running_loop().time() + STANDS, False

    async def _rest(self, at: float) -> None:
        await asyncio.sleep(max(at, self.until) - asyncio.get_running_loop().time())


def patience(sound) -> float:
    """Seconds this sound is waited for before their turn goes on without its words."""
    return max(LATE, WHOLE * calculate_audio_duration(sound))


class Pieces:
    """What they say reaches a hearing without an open line in pieces, cut at their pauses, and the words of the last one came
    after their turn was over: she answered what stood before it, and then once more. So while a piece is out for its words
    their turn is not over, for LATE, or for WHOLE of its length where that is more; one that comes back without a word ends
    that. The wait stands where LiveKit's own decision on their turn stands: their next word, spoken or heard, ends it."""

    def __init__(self, hearing) -> None:
        self.until, self.nothing = 0.0, asyncio.Event()  # (how long the one that is out is waited for; no word was in it)
        self.last = self.once = 0.0  # (when one went out last; the pause that was given its moment)
        self.pause = 0.0  # (their last word before a pause, by her turn's own voice filter: one click behind it is no word)
        self.none = False  # (whether the one that went out last was heard, and no word was in it)
        self.along: Along | None = None
        self.out = self.empty = 0  # (how many wait for their words; how many came back without one)
        self.retry = None
        ask = hearing.recognize

        async def recognize(buffer, **asked):
            if self.along is not None:
                self.along.stop()  # (the piece itself is over and comes first)
            self.last, self.out, self.none = time.time(), self.out + 1, False
            waits, words, before = patience(buffer), False, ""  # (a long one's, also where only its rest is left to hear)
            self.until = mine = time.monotonic() + waits
            try:
                if self.along is not None:
                    before, buffer = await self.along.settled(buffer)
                    self.until = mine = time.monotonic() + waits
                if self.retry and not before and calculate_audio_duration(buffer) < SHORT:
                    answer = await self.retry(ask, buffer, asked)
                else:
                    answer = await ask(buffer, **asked)
                if before and answer.alternatives:
                    last = answer.alternatives[0]
                    answer.alternatives[0] = dataclasses.replace(last, text=in_one((before, last.text)))
                words = any(heard.text for heard in answer.alternatives[:1])
                if words and not (line := answer.alternatives[0]).language:
                    # Some recording services return only the text. The turn detector needs its language.
                    from core.speaking import language_of
                    line.language = LanguageCode(language_of(line.text))
                    if line.language:
                        hearing.last_language = line.language
                self.none = not words
                return answer
            finally:
                self.out -= 1
                if self.until == mine:
                    self.until = 0.0
                if not words:
                    self.empty += 1
                    self.nothing.set()
                if self.along is not None:
                    await self.along.over(words)

        hearing.recognize = recognize

    def hold(self, activity) -> bool:
        """Whether their turn waits for a piece. Then it is decided again once that is over."""
        turn, left = activity._audio_recognition, self.until - time.monotonic()
        if left <= 0 and 0 < self.last < self.pause != self.once:
            self.once, left = self.pause, GOES_OUT  # (her turn's voice filter was there first, by less than a thousandth of a second)
        if left <= 0 or activity._scheduling_paused or activity._new_turns_blocked:  # (those two: the talk ends)
            return False
        self.nothing.clear()
        turn._end_of_turn_task = asyncio.create_task(self._again(activity, turn, left))
        return True

    def still(self, activity) -> None:
        """Their voice stopped her, and nothing of it is heard yet: LiveKit let her go on two seconds later, and stopped her
        again at its words. It waits for a turn that is still being decided, so here it is one until the piece is heard. Where no
        word was in it (a cough, a door) it was no interruption, and she goes on then, not two seconds behind it."""
        turn = activity._audio_recognition
        if activity._paused_speech is not None and (turn._end_of_turn_task is None or turn._end_of_turn_task.done()):
            turn._end_of_turn_task = asyncio.create_task(self._heard(activity, turn))

    async def _heard(self, activity, turn) -> None:
        since = time.time() - GOES_OUT
        await asyncio.sleep(GOES_OUT)  # (her turn's voice filter is there first: the piece is on its way out)
        while (left := self.until - time.monotonic()) > 0 and not turn._closing.is_set():
            self.nothing.clear()
            await self._over(turn, left)
            await asyncio.sleep(GOES_OUT)  # (what a second voice said meanwhile goes out only now: one piece is heard at a time)
        if self.none and self.last > since and activity._paused_speech is not None:  # (this sound's own piece, not one before it)
            activity._start_false_interruption_timer(0)  # (what LiveKit does at the end of its own two seconds)

    async def _again(self, activity, turn, left: float) -> None:
        await self._over(turn, left)
        turn._end_of_turn_task = None  # (this one is done, not called off)
        turn._run_eou_detection(activity.retrieve_chat_ctx(), trigger="stt")

    async def _over(self, turn, left: float) -> None:
        over = [asyncio.create_task(event.wait()) for event in (self.nothing, turn._closing)]
        try:
            await asyncio.wait(over, timeout=left, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waits in over:
                waits.cancel()


_ends, _pauses = AgentActivity.on_end_of_turn, AgentActivity.on_end_of_speech


def _whole_turn(self, turn) -> bool:
    pieces = getattr(self.stt, "pieces", None)
    return False if pieces and pieces.hold(self) else _ends(self, turn)


def _sounds(activity) -> list:
    """The reply that is paused now, how many sounds of theirs ended over it, and how many of them were heard: they came as
    words, or as a piece without one (counted from the pieces before it)."""
    paused, kept = activity._paused_speech, vars(activity).get("_sounds")
    if kept is None or kept[0] is not paused:
        kept = activity._sounds = [paused, 0, -_empty(activity)]
    return kept


def _empty(activity) -> int:
    return getattr(getattr(getattr(activity, "stt", None), "pieces", None), "empty", 0)


def _their_pause(self, event) -> None:
    if event and (pieces := getattr(self.stt, "pieces", None)):
        pieces.pause = time.time() - event.silence_duration - event.inference_duration
    _pauses(self, event)
    if event and pieces:
        pieces.still(self)
    if event and self._paused_speech is not None:
        _sounds(self)[1] += 1
    if event and hasattr(self.stt, "wordless") and not self._audio_recognition._turn_transcript_received:
        self.stt.wordless = max(self.stt.wordless, event.speech_duration)


AgentActivity.on_end_of_turn = _whole_turn  # (not over yet: LiveKit keeps what was heard, and asks again)
AgentActivity.on_end_of_speech = _their_pause


LASTED = 0.5  # (seconds: a voice that has lasted so long, the quiet behind it counted along, stops her in any case: LiveKit's own rule)
_voice = AgentActivity.on_vad_inference_done


def left_to_play(output) -> float:
    """Seconds of her reply that are still to sound, once the last of it is here; endless while more may come."""
    while output is not None and output.next_in_chain is not None:
        output = output.next_in_chain
    ends = getattr(output, "_flush_task", None)  # (LiveKit's own room output, waiting for its last sound)
    if ends is None or ends.done():
        return float("inf")
    return output._pushed_duration - output._source_pushed_duration + output._audio_source.queued_duration


def _voice_over_hers(self, event) -> None:
    """A voice over hers stops her once it has lasted BARGE_IN_MIN (0.15 s by default), the quiet behind it left out, or once it has
    lasted LASTED with that quiet: a very short word, a cough. Over the last LASTED of her reply only the second does: held up
    there sooner it would count as cut off, and she would tell it again."""
    lasted = event.speech_duration
    if lasted < LASTED:
        lasted = 0.0 if left_to_play(self._session.output.audio) < LASTED else lasted - event.raw_accumulated_silence
    _voice(self, dataclasses.replace(event, speech_duration=lasted))


AgentActivity.on_vad_inference_done = _voice_over_hers


def _listener_path():
    """The same app identity check as the phone doors in vx."""
    release = ROOT / ".vx-release"
    if release.is_file():
        app = Path(data(".vx-app").read_text().strip())
        key, expected = "ViventiumSource", release.read_text().strip()
    else:
        app = Path(os.environ.get("VX_APP") or Path.home() / "Applications/Viventium AI.app")
        key, expected = "ViventiumRoot", str(ROOT)
    contents = app / "Contents"
    if app.is_absolute() and plistlib.loads((contents / "Info.plist").read_bytes()).get(key) == expected:
        return contents / "Helpers/ViventiumNearby"


async def warm_listener(queen, phone_audio: Callable[[], bool]):
    """Warm off the audio path. Older Macs keep ordinary interruptions."""
    if not phone_audio() or getattr(queen, "_listener", None) is not None:
        return
    with contextlib.suppress(Exception):
        if path := await asyncio.to_thread(_listener_path):
            pipe = asyncio.subprocess.PIPE
            child = await asyncio.create_subprocess_exec(path, "--listener", env={}, stdin=pipe, stdout=pipe,
                                                         stderr=asyncio.subprocess.DEVNULL)
            if not phone_audio() or queen.mode != "call" or getattr(queen, "_listener", None) is not None:
                child.stdin.close()
                return
            queen._listener = child
            queen.session.on("close", lambda _: child.stdin.close())


async def _listening(queen, before, text, paused=False, near=False, *, verify=False) -> bool | None | asyncio.Task[bytes]:
    child = getattr(queen, "_listener", None)
    if child is None or child.returncode is not None:
        return None
    # Drain a late verdict against its own request, never the next person's words.
    previous = getattr(child, "_verdict", None)
    if previous is not None and not previous.done():
        return None
    prompt = f"Assistant: {' '.join(before.split())}\tHuman: {' '.join(text.split())}\tLabel:\n"
    # One tab asks for verification after a question, two for the ending. Neither changes the prompt.
    child.stdin.write((("\t\t" if near else "\t" if verify else "") + prompt).encode())

    verdict = child._verdict = asyncio.create_task(child.stdout.readline())
    done, _ = await asyncio.wait({verdict}, timeout=0.55 if paused else 0.35)
    if done:
        return {b"resume\n": True, b"turn\n": False}.get(verdict.result())
    if paused:
        return verdict  # This read alone can still help while the mind decides.
    raise TimeoutError


def _before(queen):
    sync = queen.played.synchronizer()
    before = sync._impl.synchronized_transcript if sync and sync.enabled else ""
    if not before:  # Still thinking. Only use a previous reply from this call.
        before = next((m.text_content for m in reversed(queen.session.history.items)
                       if m.type == "message" and m.role == "assistant" and m.text_content), "")
    return before


async def _reaction(queen, line, phone_audio) -> str:
    phone = phone_audio()
    decide = getattr(queen, "paused_reply", None)
    if queen.mode != "call" or queen.call_mode != "talk" or not (phone or decide):
        return "off"
    speech = queen.session.current_speech
    if speech is None:
        return "idle"  # the answer to a finished question can be just a sound
    stopped_before = getattr(speech, "_person_stopped", False) is True
    activity = queen._activity
    turn, pause = activity._audio_recognition, activity._paused_speech
    sounds = _sounds(activity)
    sounds[2] += 1
    if (line.metadata or {}).get("confirmed_interruption"):
        return "turn"
    if (turn._audio_transcript or turn._speech_start_time is None
            or turn._last_speaking_time is None or turn._last_speaking_time - turn._speech_start_time > 1.2):
        return "speech"
    # Local recognition can finish one frame before LiveKit's own end-of-speech event.
    if turn._speaking:
        if not (pause and decide and turn._vad is not None and turn._turn_detection_mode != "stt"):
            return "speech"
        try:
            async with asyncio.timeout(0.15):  # (that one frame)
                await turn._wait_for_user_silence()
        except TimeoutError:
            pass
    # (Still speaking: that is one more sound, begun while the words of this one were on their way.)
    ended = turn._speech_start_time - 0.001 if turn._speaking and turn._speech_start_time else turn._last_speaking_time
    language = line.language or getattr(queen.session.stt, "last_language", None)
    local = phone and language and language.language in ("en", "es", "de")
    if not local and not (pause and decide):
        return "language"
    before = _before(queen)
    if pause is not None:
        activity._cancel_false_interruption_timer()  # no automatic resume during the decision
    context = before[-320:] or "No words have been spoken yet."
    resume = late = None
    if local:
        near = left_to_play(queen.session.output.audio) <= ENDING
        try:
            resume = await _listening(queen, f"[Replying to the person’s last request] {context}", line.text, pause is not None, near)
        except TimeoutError:
            if not (pause and decide):
                raise
        if isinstance(resume, asyncio.Task):
            if not decide:
                raise TimeoutError
            late, resume = resume, None

    def same():
        return (activity._paused_speech is pause
                and queen.session.current_speech is speech and not getattr(speech, "interrupted", False)
                and queen.mode == "call" and queen.call_mode == "talk" and phone_audio() == phone)

    def current():
        return not turn._speaking and turn._last_speaking_time == ended and same()

    def another():
        # (they made one more sound since, or one is over whose words are still due)
        return turn._speaking or (turn._speech_start_time or ended) > ended or pause is not None and sounds[1] > sounds[2] + _empty(activity)

    def sentence():
        return another() and turn._last_speaking_time - (turn._speech_start_time or 0) > 1.2

    # (Over her last words nothing is left to go on with: what they say there answers her.)
    if (resume is None and decide and pause and pause.handle is speech and pause.agent_state == "speaking" and same()
            and left_to_play(queen.session.output.audio) > ENDING):
        # A sentence of theirs, Stop, or a mind without a word end this wait at once: then all goes on as without it.
        # (People say mhm twice: another small sound waits, still paused, for a look of its own.)
        asked, until = asyncio.ensure_future(decide(line.text, before)), time.monotonic() + DECIDES
        try:
            while same() and not sentence() and time.monotonic() < until:
                if late and late.done():
                    if not late.cancelled() and not late.exception():
                        # Both can finish in one wakeup. A confirmed interruption wins that tie.
                        if late.result() == b"turn\n" or (not asked.done() and late.result() == b"resume\n"):
                            resume = late.result() == b"resume\n"
                            break
                    late = None  # an uncertain or dead listener still leaves the mind its say
                if asked.done():
                    resume = asked.result()
                    break
                await asyncio.wait({asked, late} if late else {asked}, timeout=0.05, return_when=asyncio.FIRST_COMPLETED)
                if another():
                    activity._cancel_false_interruption_timer()  # (the end of that sound starts it)
            else:
                resume = asked.done() and asked.result()
        finally:
            if not asked.done():
                asked.cancel()
                await asyncio.wait({asked}, timeout=0.5)
    # (Stop pressed during this look closed the reply and the sound over it. Words said after a Stop are a turn as ever.)
    stopped = getattr(speech, "_person_stopped", False) is True and not stopped_before
    if resume is None and not stopped:
        child = getattr(queen, "_listener", None)
        return "busy" if child and child.returncode is None else "no_helper"
    if not resume and not stopped:
        return "turn"
    again = pause is not None and another()  # (its words are still due)
    if not stopped and not (same() if pause else current()):
        return "changed"
    interim, turn._audio_interim_transcript = turn._audio_interim_transcript, ""
    if not again:
        turn._reset_transcription_timeout()
    if pause is not None:
        # The recording has returned. Do not wait for its words again. (One more sound: the wait is for that one.)
        if not again and (waiting := turn._end_of_turn_task):
            waiting.cancel()
            turn._end_of_turn_task = None
        if not stopped and not again:
            activity._start_false_interruption_timer(0)
        elif not stopped and not turn._speaking:  # (no words in it: LiveKit goes on by itself, as after any noise)
            activity._start_false_interruption_timer(pause.timeout)
    if interim or stopped:
        with contextlib.suppress(Exception):
            page = queen.session._room_io._user_tr_output
            await page.capture_text(line.text if stopped else " ")  # close the preview, as in Along.over
            page.flush()
    if stopped:
        with contextlib.suppress(Exception):
            await queen.heard(line.text)  # (kept in the talk, and not answered)
        return "stopped"
    return "resume"


def listen_for_turns(queen, phone_audio: Callable[[], bool]):
    """LiveKit cancels the paused reply on a final transcript, before on_user_turn_completed."""
    original = queen.stt_node

    async def retry(ask, buffer, asked):
        pause = queen._activity._paused_speech

        def paused():
            return (pause and queen.mode == "call" and queen.call_mode == "talk" and phone_audio()
                    and queen._activity._paused_speech is pause and queen.session.current_speech is pause.handle
                    and not pause.handle.interrupted)

        if not paused() or getattr(queen, "_listener", None) is None:
            return await ask(buffer, **asked)
        recovery = {}
        scope = _recovery.set(recovery)
        try:
            answer = await ask(buffer, **asked)
        finally:
            _recovery.reset(scope)
        # Two blank hearings stay blank unless this very pause gets a confirmed interruption.
        if (text := recovery.get("candidate")) and answer.alternatives and not (line := answer.alternatives[0]).text:
            # The plugin keeps its "auto" hint on an empty transcript.
            language = line.language if line.language and line.language != "auto" else queen.session.stt.last_language
            if language and language.language in ("en", "es", "de") and paused():
                with contextlib.suppress(Exception):
                    context = _before(queen)[-320:] or "No words have been spoken yet."
                    decision = await _listening(queen, f"[Replying to the person’s last request] {context}", text, True, verify=True)
                    if decision is False and paused():
                        line.text, line.language = text, language
                        line.metadata = {**(line.metadata or {}), "confirmed_interruption": True}
        return answer

    async def stream(audio, model_settings):
        if (pieces := getattr(queen.session.stt, "pieces", None)) and os.environ.get("STT") == "mac_local":
            pieces.retry = retry
        async for event in original(audio, model_settings):
            if event.type == stt.SpeechEventType.START_OF_SPEECH:
                with contextlib.suppress(Exception):
                    if queen.mode == "call" and queen.call_mode == "talk" and phone_audio() and queen.session.current_speech:
                        queen._listener.stdin.write(b"\n")  # warm during speech, no words yet
            elif event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
                began = time.monotonic()
                try:
                    line = event.alternatives[0] if event.alternatives else None
                    why = await _reaction(queen, line, phone_audio) if line and line.text else "empty"
                except TimeoutError:
                    why = "late"
                except Exception as error:  # in doubt give them the floor
                    why = type(error).__name__
                # (how much was heard beside the verdict, never the words: Forget does not reach this log)
                queen.record("listener", letters=len(line.text) if line else 0, why=why, resume=why == "resume",
                             ms=round((time.monotonic() - began) * 1000))
                if why in ("resume", "stopped"):
                    continue
            yield event

    queen.stt_node = stream


class Spoken:
    """One piece while it is said: its sound behind the parts of it that are heard already, and those parts."""

    def __init__(self, sound=()) -> None:
        self.sound, self.parts, self.heard = list(sound), [], 0  # (parts: each its sound and its words; heard: their bits)
        self.cut, self.widest = 0, QUIET  # (where the next part may end: in the longest quiet since SETTLED)
        self.quiet = self.began = 0.0  # (the one now; when they began to speak, or when a part may be heard again)

    def goes_on(self, quiet: float) -> None:
        """quiet: how long there was no voice, up to the bit before this one. (It is over with the first bit that has one.)"""
        if quiet < self.quiet and self.quiet >= self.widest:
            bit = calculate_audio_duration(self.sound[-1])
            if (at := len(self.sound) - 2 - round(self.quiet / 2 / bit)) * bit >= SETTLED:
                self.cut, self.widest = at, self.quiet
        self.quiet = quiet

    def ends_a_part(self) -> bool:
        """(by the clock too: kept words come in one go, and are heard as a whole at once)"""
        # This Mac's recognizer needs context on both sides. A short ending alone
        # can sound like different words over a fan. The page still gets previews.
        rest = SETTLED if os.environ.get("STT") == "mac_local" else WIDER
        return bool(self.cut) and time.monotonic() - self.began >= ALONG and calculate_audio_duration(self.sound[self.cut:]) >= rest


class Along:
    """What somebody says without a pause stands on the page while they still say it: this Mac's hearing brings a piece's words
    only when it is over. Every few seconds its sound so far is heard beside it, and the words go to the page's line alone, never
    into their turn, which they could end; the piece's own words take their place there. The piece comes first: a look is
    called off when it is over, and none begins while one waits for its words. A short sentence is never looked at.
    A long one is heard in parts on the way, each as a piece is heard and cut in a quiet between two words, so that behind their
    last word only the rest is left to hear, not two minutes of it. A look has the words of these parts in front of its own."""

    def __init__(self, transcriptions, made) -> None:
        self.transcriptions, self.made, self.pieces = transcriptions, made, None
        self.preview_only = False
        self.here = lambda: "page"
        self.piece = Spoken()
        self.ended = collections.deque(maxlen=4)  # (pieces that are over, whose words may still be asked for)
        self.next = 0.0  # (when the page is told next; 0: nobody speaks)
        self.look: asyncio.Task | None = None
        self.settling: asyncio.Task | None = None  # (a part that is being heard: its words are the piece's own)
        self.settles = 0.0  # (seconds that one is waited for)
        self.page = None  # (whose line shows words that a look found, and not yet the piece's own)

    def hear(self, activity, event) -> None:
        """One more bit of sound, from her turns' own voice detection."""
        now, piece = time.monotonic(), self.piece
        piece.sound.extend(event.frames)
        if not event.speaking:
            self.stop()
            if self.next:
                self.next, self.piece = 0.0, Spoken(piece.sound[-BEFORE:])
                self.ended.append(piece)
                piece.sound.clear()
            del self.piece.sound[:-BEFORE]
            return
        piece.goes_on(event.raw_accumulated_silence)
        if not self.next:
            self.next, piece.began = now + ALONG, now
        elif (piece.heard + len(piece.sound)) * calculate_audio_duration(piece.sound[-1]) > MOST:  # (a song, a machine. Nor is more kept)
            self.stop()  # an outstanding preview must not schedule another after this limit
            self.next, piece.cut = float("inf"), 0
            piece.sound.clear()
        elif (self.look is None and self.settling is None and not self.pieces.out  # (this Mac's hearing does one thing at a time)
              and not event.raw_accumulated_silence and not self._unheard(activity)):  # (a quiet may be their end)
            if not self.preview_only and piece.ends_a_part():
                part = piece.sound[:piece.cut]
                self.settling, self.settles = asyncio.create_task(self._part(piece, part)), patience(part)
            elif now >= self.next and self.here() == "page":
                self.look = asyncio.create_task(self._look(activity, piece, list(piece.sound)))

    def stop(self) -> None:
        if self.look is not None:
            self.look.cancel()  # (Whisper's server drops a request whose line is closed)
            self.look = None

    @staticmethod
    def _unheard(activity) -> bool:
        """Whether LiveKit gives her hearing silence now in place of their sound (AgentActivity.push_audio): while her loudspeaker
        is still being learned, and under a line of hers that nobody may stop. No piece would take the look's words back."""
        hers = activity._current_speech
        return getattr(activity._session, "_aec_warmup_timer", True) is not None or bool(
            hers and not hers.done() and not hers.interrupted and not hers.allow_interruptions)

    async def settled(self, buffer):
        """The words of this piece that are there already, and the rest of its sound. The two voice filters each keep their own
        copy of it: where that is not the same sound to the last bit, from its beginning on, the piece is heard whole."""
        waits = self.settles if calculate_audio_duration(buffer) > WINDOW else 0  # (a shorter one is heard whole as soon as its rest)
        if (part := self.settling) is not None and not (await asyncio.wait((part,), timeout=waits))[0]:
            part.cancel()  # (or it hangs: its sound is heard with the rest)
            self.settling = None
        whole = rtc.combine_audio_frames(buffer)
        second = 2 * whole.sample_rate * whole.num_channels
        sound, edge = bytes(whole.data), int(second * APART_AT_MOST)
        for piece in (*self.ended, self.piece):
            if not piece.parts:
                continue
            inside = piece.parts[0][0][second:]  # (their beginnings differ by some bits)
            if (at := sound.find(inside, second - edge, second + edge + len(inside))) < 0:
                continue
            end, words = at - second, []
            for part, text in piece.parts:
                if sound[max(end, 0):end + len(part)] != part[max(-end, 0):]:
                    break
                end += len(part)
                words.append(text)
            piece.parts = []
            if words:
                return in_one(words), rtc.AudioFrame(
                    sound[end:], whole.sample_rate, whole.num_channels, (len(sound) - end) // (2 * whole.num_channels))
        return "", buffer

    async def over(self, words: bool) -> None:
        """The piece's own answer is here. Without a word in it, what a look found leaves the page at once."""
        page, self.page = self.page, None
        if page is not None and not words:
            with contextlib.suppress(Exception):
                await page.capture_text(" ")  # (LiveKit sends no empty line; the page draws none for this: lib/one-bubble.ts)
                page.flush()

    async def _part(self, piece, sound) -> None:
        began, words = time.monotonic(), ""
        with contextlib.suppress(Exception):  # (nothing is lost: what is no part is heard with the rest)
            answer = await self.made._recognize_impl(sound, conn_options=DEFAULT_API_CONNECT_OPTIONS)  # (_sure's create)
            if words := (answer.alternatives[0].text or "").strip():
                piece.parts.append((b"".join(bytes(bit.data) for bit in sound), words))
                piece.heard += len(sound)
                del piece.sound[:len(sound)]
        if not words:  # (a song, a machine: not again and again, longer each time)
            piece.began = time.monotonic() + 4 * (time.monotonic() - began)
        piece.cut, piece.widest = 0, QUIET
        self.settling = None

    async def _look(self, activity, piece, sound) -> None:
        began, asked = time.monotonic(), getattr(self.made, "_opts", None)
        # (Whisper listens to half a minute whatever it is given: for the page alone as much as there is will do)
        how = {"audio_ctx": min(1500, max(512, int(calculate_audio_duration(sound) * 50) + 64))}
        if isinstance(names := getattr(asked, "prompt", None), str):
            how["prompt"] = names
        with contextlib.suppress(Exception):  # (its own words come in any case)
            answer = await self.transcriptions.create(
                file=("file.wav", rtc.combine_audio_frames(sound).to_wav_bytes(), "audio/wav"), model=asked.model,
                language=os.environ.get("STT_LANGUAGE") or "auto",
                response_format="json", timeout=GIVEN, extra_body=how)
            words = (getattr(answer, "text", "") or "").strip()
            if said(words) and said(words) not in FILLERS and self.here() == "page":
                self.page = activity.session._room_io._user_tr_output
                await self.page.capture_text(in_one((*(part for _, part in piece.parts), words)))
        self.look = None
        self.next = time.monotonic() + max(ALONG, 4 * (time.monotonic() - began))


_windows = AgentActivity.on_vad_inference_done


def _and_along(self, event) -> None:
    _windows(self, event)
    if along := getattr(self.stt, "along", None):
        with contextlib.suppress(Exception):  # (what goes wrong here must not end her turns' own voice detection)
            along.hear(self, event)


AgentActivity.on_vad_inference_done = _and_along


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
                                                 language=os.environ.get("STT_LANGUAGE") or "auto",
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
    microphone off again meanwhile, or her ears still closed after FIRST_WORDS (every place taken): the words go. Of words
    that did not come whole she hears what came (_SoFar). Where nothing of it can be heard the page is told so (lost), once,
    and it is taken back: a page of the phone that opens again later reads what stands there. Not to his page on this Mac
    in Talk: nobody here can tell whether a voice was in them, mostly nobody has spoken yet, and that page has heard it itself.
    From OPENS on it leaves words that have come to her: it called them lost, and then she answered them."""

    def __init__(self) -> None:
        self.given, self.seconds = asyncio.Event(), 0.0  # (handed to her ears, and how long they are)
        self.here = set()  # (recordings being opened or finishing a late transfer)
        self.heard = False  # (words of theirs were heard in this room: the greeting's hold, call/agent.py they_speak_first)
        self.waiting = self.opening = None  # (what tells the page, also of words that are being opened)

    def keep(self, session, room, late: bool, lost=nobody, tells=lambda: True) -> None:
        # (late: their microphone was on before this, its buffer is past; tells: whether it is said here, lost)
        early = session.room_io._pre_connect_audio_handler
        early._max_delta_s = early._timeout  # (a busy Mac takes the microphone late: LiveKit threw away what was over 1 s old, unsaid)
        take = early.wait_for_data
        early.asked = {}  # (a microphone: when she began to wait for what was said into it before, _SoFar)
        # (Half of LiveKit's time is for their coming, and that wait has its own limit; what has come is opened in the other half.)
        early.limit, self.here = None, vars(early).setdefault("here", set())
        if late:
            self.given.set()

        def on(track_id: str) -> bool:
            return any(t.sid == track_id and not t.muted for p in room.remote_participants.values()
                       for t in p.track_publications.values())

        def waiting() -> Waiting:
            self.waiting = getattr(getattr(session, "stt", None), "waiting", None) or self.waiting or Waiting(None, lost)
            return self.waiting

        def opens(track_id: str) -> None:
            if track_id in early.asked and not tells():
                self.opening = waiting()
                self.opening.opens(early.asked[track_id] + OPENS)

        async def wait_for_data(track_id: str):
            begun, frames, failed = bool(early._tasks), [], None  # (LiveKit is reading them already)
            try:
                try:
                    early.asked[track_id] = time.monotonic()
                    if track_id in self.here:
                        with contextlib.suppress(Exception):  # (whatever the page is told, the words go on)
                            opens(track_id)
                    async with asyncio.timeout(None if track_id in self.here else early._timeout / 2) as early.limit:
                        frames = await take(track_id)
                    if not frames and track_id in getattr(early, "cut", ()):
                        raise ValueError("cut short, and nothing of it opens")
                except Exception as e:  # (LiveKit notes why)
                    if on(track_id) and (begun or early._tasks or not isinstance(e, TimeoutError)) and tells():
                        waiting().did_not_come()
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
                early.asked.pop(track_id, None)
                self.here.discard(track_id)
                if self.opening:
                    self.opening.opened(bool(frames) or not on(track_id))
                    self.opening = None

        early.wait_for_data, early.opens = wait_for_data, opens

    async def come(self, within: float) -> None:
        """Until they are handed to her ears, or this time is over; as long again while what has come is being opened."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.given.wait(), within)
        if self.here and not self.given.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.given.wait(), within)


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


class _SoFar:
    """A parcel of kept words, read until its end or until its time is nearly over. On a busy Mac the words came and only the
    end was late, and LiveKit throws away every piece of a parcel without an end: now she hears the pieces that came. Its time
    runs from the earlier of its own beginning and hers, when she began to wait for it: her wait would be over before it.
    Packed sound is opened here too, in one go. LiveKit opens it in a thread that hands each bit of it to the call's loop, and the
    Mac app's window packs 2.5 ms in a bit: on a busy Mac words that had come whole took 5 to 10 s to open, their time to come was
    over meanwhile, and they were thrown away."""

    def __init__(self, reader, handler, sender: str = "") -> None:
        self.info, self._reader, self._handler = copy.copy(reader.info), reader, handler
        # The signed sender distinguishes the phone and its call leg from Mac recordings, which can also be PCM.
        self._phone = sender.startswith(("voice_assistant_user_phone_", "voice_assistant_leg_"))
        self._packed = "opus" in (reader.info.mime_type or "")
        if self._packed:
            self.info.mime_type = ""  # (what goes on from here is plain sound)

    async def __aiter__(self):
        if not self._packed:
            async for piece in self._pieces():
                yield piece
            return
        kept, given = b"".join([piece async for piece in self._pieces()]), False
        if not kept:
            return
        track = self.info.attributes.get("trackId")
        vars(self._handler).setdefault("here", set()).add(track)
        if limit := getattr(self._handler, "limit", None):
            with contextlib.suppress(RuntimeError):  # (it is over in this very moment)
                limit.reschedule(None)
        with contextlib.suppress(Exception):  # (whatever the page is told, the words go on)
            self._handler.opens(track)
        rate, channels = int(self.info.attributes["sampleRate"]), int(self.info.attributes["channels"])
        if later.stands("av"):  # (in the app's first setup it is not loaded: this parcel takes one library file, not 64)
            with contextlib.suppress(ValueError, OSError):  # (what that cannot open goes the usual way)
                for sound in await asyncio.to_thread(opus.plain, kept, rate, channels):
                    given = True
                    yield sound
                return
        try:
            with av.open(io.BytesIO(kept)) as parcel:
                plain = av.AudioResampler(format="s16", layout="stereo" if channels == 2 else "mono", rate=rate, frame_size=rate // 10)
                since = time.perf_counter()
                for bit in itertools.chain(parcel.decode(audio=0), (None,)):  # (None: what is left in it)
                    for sound in plain.resample(bit):
                        given = True
                        yield bytes(sound.planes[0])[:sound.samples * channels * 2]
                    if time.perf_counter() - since >= IN_A_ROW:  # (a minute of it is half a second of work)
                        await asyncio.sleep(0)
                        since = time.perf_counter()
        except (av.FFmpegError, IndexError):
            if not given:  # (nothing of it opens: LiveKit notes it, and the page is told)
                raise

    async def _pieces(self):
        track, came, now = (self.info.attributes or {}).get("trackId"), False, time.monotonic()
        asked = getattr(self._handler, "asked", {})
        end = min(now, asked.get(track, now)) + self._handler._timeout / 2 * CAME
        # The greeting and the reader wait for the same late transfer. Never pass just its beginning.
        limit = getattr(self._handler, "limit", None)
        extended = False
        if self._phone and track in asked and limit and (deadline := limit.when()) is not None:
            left = self._handler._timeout / 4
            if deadline - now < left and not limit.expired():
                end = now + left
                limit.reschedule(end)
                self._handler.here.add(track)
                extended = True
        cut, pieces = vars(self._handler).setdefault("cut", set()), aiter(self._reader)
        cut.discard(track)
        while True:  # (nothing of it yet: LiveKit's own clock ends that, and the page is told)
            # (never quite 0: a wait of 0 gives up before it looks, and throws away pieces that lie here already)
            try:
                piece = await asyncio.wait_for(anext(pieces), max(0.01, end - time.monotonic()) if came else None)
            except StopAsyncIteration:
                return
            except TimeoutError:
                cut.add(track)
                self._reader.close()  # (left open it would hear every event of the talk until her program ends)
                if extended:
                    raise ValueError("late recording cut short") from None
                return
            came = True
            yield piece


class _InPlace:
    """A loop that does a small piece of work here and now, instead of sending it to a thread (_KeepsUp)."""

    def __init__(self, loop) -> None:
        self._loop, self._worked = loop, 0.0

    def __getattr__(self, name):
        return getattr(self._loop, name)

    async def run_in_executor(self, _, work, *given):
        began = time.perf_counter()
        made = work(*given)
        self._worked += time.perf_counter() - began
        if self._worked >= IN_A_ROW:  # (it catches up on a minute of sound: the rest of the call goes on between)
            self._worked = 0.0
            await asyncio.sleep(0)
        return made


class _KeepsUp(silero_vad.VADStream):
    """Her voice detection, never further behind than the call itself. Each 32 ms of sound are 0.2 ms of work, and LiveKit
    gave each of them a trip to a thread and a turn at a lock (its measuring reads the same line): two turns of the call's
    loop at least. As soon as a turn took longer than 16 ms, on a busy Mac, it fell behind, and nothing made it up: in one
    talk by minutes. Now one turn takes all that lies there. (LiveKit's measuring, which nobody reads here, is left out: a
    reader of the line that stands still would keep every piece.)"""

    def __init__(self, *given, **named) -> None:
        super().__init__(*given, **named)
        self._loop = _InPlace(self._loop)

    async def _metrics_monitor_task(self, event_aiter) -> None:
        pass

    async def __anext__(self):
        try:
            return await self._event_ch.__anext__()
        except StopAsyncIteration:
            if not self._task.cancelled() and (failed := self._task.exception()):
                raise failed from None
            raise


silero_vad.VADStream = _KeepsUp  # (what VAD.stream() makes: her turns' detection, and the one her hearing cuts sentences by)

_reads = PreConnectAudioHandler._read_audio_task  # (hers and not one room's: a parcel may come before her session stands)
PreConnectAudioHandler._read_audio_task = lambda self, reader, who: _reads(self, _SoFar(reader, self, who), who)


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


def confidence(answer) -> float | None:
    segments = getattr(answer, "segments", None) or []
    scores = [s.avg_logprob for s in segments if isinstance(getattr(s, "avg_logprob", None), (int, float))]
    return sum(scores) / len(scores) if scores else None


def heard(answer, file, note, where):
    """One answer of Whisper's: no words when words() says so, else as it was; noted when short or dropped."""
    sure = confidence(answer)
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
