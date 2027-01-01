"""The voice every Mac has: a small program of our own, on the processor alone, with no key and no account.

It speaks where no better voice can yet: on a Mac without one, and while a better one downloads or cannot be reached
(speech/factory.py). The macOS voice stands behind it, for a Mac its files could not reach.

Its voice was designed, it is nobody's recording (docs/licences.md). core/downloads.json has the revision of the model and
of the voice and every fingerprint, and nothing is read that does not match.

It is spoken to over its own pipe, so it has no address and no part in the start: it is started when a talk opens (warm)
or with her first sentence, one sentence at a time goes in and its sound comes out as it is made. After QUIET seconds with
nothing to say it ends and gives its memory back. If it fails, the call goes on: say() raises, and the next voice takes
the sentence. Neither a word nor a sound is ever written to a log.
"""
import asyncio
import contextlib
import ctypes
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import time
import unicodedata
import weakref

RATE = 24000  # (samples a second, what the model makes)
VOICE = "Marlowe"
QUIET = 120  # s (it holds about 350 MB while it waits)
WAIT = 30  # s that her first words wait for its files, all together: then the next voice says them, until they are here
LOOK = 3  # s in which they come and show their pace: too slow to be here in time, and nobody waits any longer
DROP = 11  # s in which nothing comes at all, together: a line that dropped is asked again every five, twice in this time
STARTING = 20  # s for its start, the text and the first sound together (a busy Mac may still be reading its files): over
# well before her voice counts as out, so that the next voice has its turn
THREADS = 2  # (more are no faster for one sentence, and this Mac has more to do than speak)
SIZE = struct.Struct(">I")  # before each piece of sound: its length in bytes, 0 after the last one
ROOT = Path(__file__).resolve().parents[1]
GIVEN = ("HOME", "PATH", "TMPDIR", "VX_HOME", "VX_STATE")  # (what it is told of this Mac: never a key)


class Unavailable(Exception):
    """It cannot speak now. again: its program ended, and a new one may do better."""

    def __init__(self, again: bool = False):
        super().__init__()
        self.again = again


PROGRAM = [sys.executable, "-B", "-m", "core.speaking"]
waiting = 0  # sentences that wait for its files right now (say): nobody was asked to speak yet, so no voice is late or out
_until = 0.0  # when that wait ends: the first sentence begins it, and one that follows an interruption goes on with it
_mine: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()  # each event loop's own (_Mine)


def _start() -> subprocess.Popen:
    return subprocess.Popen(PROGRAM, cwd=ROOT, env={name: os.environ[name] for name in GIVEN if name in os.environ},
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


class _Mine:
    """One event loop's program, and the turn to speak: one sentence at a time."""

    def __init__(self):
        self.turn, self.start = asyncio.Lock(), None

    async def program(self) -> subprocess.Popen:
        start = self.start
        if start is None or start.done() and (start.cancelled() or start.exception() or start.result().poll() is not None):
            self.start = asyncio.ensure_future(asyncio.to_thread(_start))
        return await asyncio.shield(self.start)  # (who stops waiting leaves it to the next sentence)


def _own() -> _Mine:
    return _mine.setdefault(asyncio.get_running_loop(), _Mine())


def warm() -> None:
    """Start it before there is anything to say, so the first sound is not kept waiting by its start."""
    if here():
        own = _own()
        own.warming = asyncio.ensure_future(own.program())
        own.warming.add_done_callback(lambda task: task.cancelled() or task.exception())


def stand_ready(voice) -> None:
    """They are about to talk, or begin to: its program, which ends after QUIET with nothing to say, stands again before their answer
    needs it, where hers is the voice that speaks first."""
    if getattr((getattr(voice, "_tts_instances", None) or [voice])[0], "_provider", "") == "phonon":
        warm()


_MONTHS = "January February March April May June July August September October November December".split()
_DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_FULL = {name[:3]: name for name in _MONTHS + _DAYS} | {"Sept": "September", "Tues": "Tuesday", "Thur": "Thursday", "Thurs": "Thursday"}
_MONTH, _DAY = ("|".join(sorted((short for short in _FULL if _FULL[short] in names), key=len, reverse=True)) for names in (_MONTHS, _DAYS))
_DATE = re.compile(rf"\b(?:{_MONTH})(?= \d)|(?:(?<=\d )|(?<=\d[snrt][tdh] ))(?:{_MONTH})\b(?!\.)"
                   rf"|(?<![Tt]he )\b(?:{_DAY})(?=,? (?:at )?(?:\d|(?:{_MONTH})))")
_LAST = re.compile(rf"(?:{'|'.join(_MONTHS)}|(?:{_MONTH})\.) \d+"  # (stays, and so does what is part of a range, a price or a code)
                   r"|(?:^|(?<=[^\W\d_] )|(?<=\w[,:] )|(?<=[^\W\d_] [\"'“‘(]))(\d|[1-9]\d|[1-9][05]0)(?=[.…\"'”’)]*\s*$)")
_SMALL = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen "
          "nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def _number(number: int) -> str:
    if number < 20:
        return _SMALL[number]
    large, rest = (f"{_SMALL[number // 100]} hundred", number % 100) if number > 99 else (_TENS[number // 10 - 2], number % 10)
    return f"{large} {_number(rest)}" if rest else large


def spelled(text: str) -> str:
    """What the model does not read right, in words: a month or a day cut short beside a number ("Dec" is "deck" to it; with a
    full stop it knows it, and somebody called Jan stays Jan), and a small or round number that ends a sentence, which gets a
    piece of a word more ("See you at 6 pawn."). Others are read right ("Call 911.")."""
    text = _DATE.sub(lambda found: _FULL[found[0]], text)
    return _LAST.sub(lambda found: _number(int(found[1])) if found[1] else found[0], text)


def _ask(program: subprocess.Popen, text: str, voice: str | None) -> None:
    program.stdin.write(json.dumps([voice, spelled(text)]).encode() + b"\n")
    program.stdin.flush()


def _piece(program: subprocess.Popen) -> bytes:
    def read(count: int) -> bytes:
        got = program.stdout.read(count)
        if len(got) < count:
            raise EOFError
        return got
    return read(SIZE.unpack(read(SIZE.size))[0])


def here() -> bool:
    """Whether its files are here whole (core/downloads.py names a revision only once each file of it was checked)."""
    from core import downloads
    try:
        return all(downloads.named(key).read_text() == downloads.MANIFEST["hf"][key]["revision"] for key in downloads.FIRST_VOICE)
    except OSError:
        return False


class _Pace:
    """Whether her files will be here too late, by how they come. A short drop is waited out, and what comes behind it shows
    its pace anew; a line that is slow for good, or that stays silent, keeps nobody waiting."""
    first = None  # (when it began to come, or came again, and how much was left)
    lost = 0.0

    def late(self, now: float, left: int, until: float) -> bool:
        if self.first is None:
            self.first, self.moved, self.left = (now, left), now, left
        if left != self.left:  # (more than before: a wrong file is fetched anew)
            if left > self.left or now - self.moved >= 1:
                self.lost += now - self.moved
                self.first = now, left
            self.moved, self.left = now, left
        if now - self.moved >= 1:
            return self.lost + now - self.moved >= DROP
        looked, came = self.moved - self.first[0], self.first[1] - left
        return looked >= LOOK and left * looked > came * (until - now)


def awaited(voice) -> bool:
    """Whether a sentence given to this voice now waits for the files of hers (say): hers is the one that speaks first, and
    they still come."""
    from core import downloads
    one = (getattr(voice, "_tts_instances", None) or [voice])[0]
    return getattr(one, "_provider", "") == "phonon" and one.waits and not here() and downloads.first_voice()


async def say(text: str, *, voice: str | None = None, timeout: float = 10.0, wait: bool = True):
    """The sound of `text` as it is made: 16-bit samples, one channel, RATE a second. Raises Unavailable. wait: for its files,
    while they still come and will be here in time (WAIT at most); not where another voice had its turn already, she would be silent in a talk."""
    if not any(letter.isalnum() for letter in text):  # (nothing to pronounce: a pause, never a made-up word)
        yield bytes(RATE // 5)
        return
    from core import downloads
    global waiting, _until
    waiting, pace = waiting + 1, _Pace()
    try:
        while not here():  # (where they do not come, the next voice has it at once)
            if not wait or not downloads.first_voice():
                raise Unavailable
            _until = _until or time.monotonic() + WAIT
            if (now := time.monotonic()) >= _until:
                raise Unavailable
            with contextlib.suppress(OSError):  # (a whole file got its name just then)
                if pace.late(now, downloads.to_come(*downloads.FIRST_VOICE), _until):
                    raise Unavailable  # (what she would wait for does not come in time: the next voice speaks now)
            await asyncio.sleep(0.2)
    finally:
        waiting -= 1
    own, program, done = _own(), None, False
    async with own.turn:
        try:
            async with asyncio.timeout(max(timeout, STARTING)):
                program = await own.program()
                await asyncio.to_thread(_ask, program, text, voice)
                sound = await asyncio.to_thread(_piece, program)
            while sound:
                yield sound
                sound = await asyncio.wait_for(asyncio.to_thread(_piece, program), timeout)
            done = True
        except (TimeoutError, OSError, EOFError) as error:  # (one that hangs is not asked a second time)
            done = None
            raise Unavailable(again=not isinstance(error, TimeoutError)) from None
        finally:
            if not done and program is not None:
                program.kill()
                program.wait()
                if done is False:  # (she was interrupted: the rest is not made, and the next one stands ready)
                    warm()


_objc = None


def _send(to, name: bytes, *args, types=(), gives=ctypes.c_void_p):
    return ctypes.CFUNCTYPE(gives, ctypes.c_void_p, ctypes.c_void_p, *types)(("objc_msgSend", _objc))(to, _objc.sel_registerName(name), *args)


def _language(text: str | None) -> tuple[str, float]:
    """macOS's own recognizer: the language of this text and how sure it is (2 ms). None: the first language of this Mac."""
    global _objc
    if _objc is None:
        ctypes.CDLL("/System/Library/Frameworks/NaturalLanguage.framework/NaturalLanguage")
        objc = ctypes.CDLL("/usr/lib/libobjc.dylib")
        for name in ("objc_getClass", "sel_registerName"):
            getattr(objc, name).restype, getattr(objc, name).argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        _objc = objc
    pool = _send(_send(_objc.objc_getClass(b"NSAutoreleasePool"), b"alloc"), b"init")
    try:
        if text is None:
            first = _send(_send(_objc.objc_getClass(b"NSLocale"), b"preferredLanguages"), b"firstObject")
            return (_send(first, b"UTF8String", gives=ctypes.c_char_p).decode(), 1.0) if first else ("", 0.0)
        looks = _send(_send(_objc.objc_getClass(b"NLLanguageRecognizer"), b"alloc"), b"init")
        try:
            words = _send(_objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", text.encode(errors="ignore"), types=(ctypes.c_char_p,))
            _send(looks, b"processString:", words, types=(ctypes.c_void_p,), gives=None)
            found = _send(looks, b"languageHypothesesWithMaximum:", 1, types=(ctypes.c_ulong,))
            best = _send(_send(found, b"keyEnumerator"), b"nextObject")
            if not best:
                return "", 0.0
            sure = _send(_send(found, b"objectForKey:", best, types=(ctypes.c_void_p,)), b"doubleValue", gives=ctypes.c_double)
            return _send(best, b"UTF8String", gives=ctypes.c_char_p).decode(), sure
        finally:
            _send(looks, b"release", gives=None)
    finally:
        _send(pool, b"drain", gives=None)


def language_of(text: str) -> str:
    """The language of the actual words when the recognizer supplied none."""
    try:
        if text:
            language, sure = _language(text)
            if sure >= 0.95 or len(text.split()) >= 5 and sure >= 0.8:
                return language.partition("-")[0]
        return ""
    except (OSError, AttributeError):
        return ""


def english(text: str, before: bool | None = None) -> bool:
    """Whether this sentence is hers to speak: the model has English alone, and macOS's voice knows the person's language.

    A name says nothing of the language around it ("Hey Zoë, you made it!"), so what tells is the words that begin small, two
    at least, or letters that are not Latin. Anything else ("Oui.", "Ciao, Marco!") goes with the sentence `before` it, and
    the first one of a talk with the language of this Mac."""
    letters = [letter for letter in text if letter.isalpha()]
    try:
        if before is None:
            before = _language(None)[0].partition("-")[0] in ("en", "")
        if not letters:
            return before
        if sum("LATIN" in unicodedata.name(letter, "") for letter in letters) * 2 < len(letters):
            return False
        small = [word for word in re.findall(r"[^\W\d_][\w'’-]*", text) if word[0].islower()]
        if len(small) > 1:
            language, sure = _language(" ".join(small))
            if language not in ("", "en") and (sure >= 0.95 or len(small) >= 5 and sure >= 0.8):
                return False
        if before:
            return True
        language, sure = _language(text)
        return language == "en" and sure >= 0.5
    except (OSError, AttributeError):
        return before is not False


def main() -> None:
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # (a line some library prints is never taken for sound)
    from core import downloads, phonon_voices
    model, voice = (downloads.snapshot(key, check=True) for key in downloads.FIRST_VOICE)  # (every byte, each time)
    import numpy as np
    import ptts
    ptts.set_num_threads(THREADS)  # (before the model: it takes a thread for each core otherwise)
    speaker = ptts.TTS(str(model), device="cpu", quant="q8", lang="en")
    speaker.add_voice(VOICE, str(voice / next(iter(downloads.MANIFEST["hf"][downloads.FIRST_VOICE[1]]["files"]))))
    while select.select([0], [], [], QUIET)[0] and (line := sys.stdin.buffer.readline()):
        requested, text = json.loads(line)
        selected = VOICE
        if requested in phonon_voices.VOICES and requested != phonon_voices.DEFAULT:
            if requested not in speaker.voices and phonon_voices.ready(requested):
                speaker.add_voice(requested, str(phonon_voices.file(requested)))
            if requested in speaker.voices:
                selected = requested
        left = int(RATE * (4 + 0.4 * len(text)))  # (four times its usual pace: a sound that never ends is cut here)
        with speaker.stream(text, voice=selected) as made:
            for sound in made:
                piece = (np.clip(sound[:left], -1, 1) * 32767).astype("<i2").tobytes()
                out.write(SIZE.pack(len(piece)) + piece)
                out.flush()
                left -= len(sound)
                if left <= 0:
                    break
        out.write(SIZE.pack(0))
        out.flush()


if __name__ == "__main__":
    main()
