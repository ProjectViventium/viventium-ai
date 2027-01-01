"""Hearing on this Mac without its graphics chip: a small server of our own, on the processor alone.

Whisper needs a real graphics chip and the memory of a bigger Mac to keep up with somebody talking. This one answers in a
fraction of a second on the processor, so every Mac can hear, with no key. It stands at Whisper's address and answers as
Whisper's server does (POST /v1/audio/transcriptions, on this Mac only), so speech/factory.py, core/again.py and vx know
one hearing on this Mac, whichever of the two it is.

The model is NVIDIA's Parakeet TDT 0.6b v3 as ONNX files (core/downloads.json has the revision and every fingerprint),
run by onnxruntime, which the voice filter already brings. parakeet() is all that knows this model: sound in, words out,
and how sure it was of them.

A sound with no speech in it is no words (the voice filter LiveKit's Silero plugin ships, asked again here, as Whisper's
server asks its own). Words that neither the voice filter nor the model is sure of are no words either: a short hum.
Speech with no words is asked once more, with a little silence around it. Neither a word nor a sound is ever written
to a log.

usage: python -m core.hearing --port PORT [FOLDER]
"""
import argparse
import asyncio
import contextvars
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import sys
import unicodedata
import wave

import numpy as np
import onnxruntime

RATE = 16000  # (samples a second, what both models were made for)
LONGEST = 25 * RATE  # a longer recording is heard piece by piece, cut where it is quiet: the memory one piece takes grows with it
MOST = 512 * 2**20  # bytes of one request
# Speech: this sure (Silero's own line), for this many of its windows (32 ms each). The shortest short word, "Stop.", held 6 of
# them at an ordinary strength; a tap or the start of a hum had 3 or 4 and came out as "Uh".
SURE, SHORTEST = 0.5, 5
SILENCE = np.zeros(RATE // 2, np.float32)
# A sound shorter than this gets that silence after it: a word said alone is then heard as itself far more often (of 240,
# "What?", "Wait." and their like, 10 came out as another word, where it was 31).
ALONE = 2 * RATE
# How sure the voice filter was where it heard speech, and the model of its words (the mean of their logarithms), below which
# both have to be for the words to count as made up. With the line above, 1 of 620 sounds with no word in them comes out as one,
# where it was 33 with neither rule. Of 500 short words and thanks 4 go, one of them heard right (a "Pause."), and no sentence.
# What stays: the same hums as loud as a page makes them (165 of 1860 are still written; 347 with 3 windows and 0.8).
# Only a sound with a second of speech in it at most is judged so.
# (One word alone, said very quietly or from far away, can go: 20 of 149 heard right at a thirtieth of the strength.)
VOICE, WORDS, BRIEF = 0.85, -0.3, 31

# The engine's own switch for the request it works on (onnxruntime.RunOptions): a line that is closed ends it. A thread cannot be
# ended, and what nobody waits for any more was computed to its end beside the next sentence.
STOP = contextvars.ContextVar("stop", default=None)

# The script a language is written in, by Unicode's own name for it. Every other language the model knows is written in Latin.
SCRIPT = {"bg": "CYRILLIC", "ru": "CYRILLIC", "uk": "CYRILLIC", "el": "GREEK"}
KNOWN = "bg cs da de el en es et fi fr hr hu it lt lv mt nl pl pt ro ru sk sl sv uk".split()


def session(path, threads):
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads, options.inter_op_num_threads = threads, 1
    options.enable_cpu_mem_arena = False  # (what one long piece needed is given back after it)
    options.log_severity_level = 3
    for name in ("intra", "inter"):  # (a thread that waits sleeps: this Mac has more to do than listen)
        options.add_session_config_entry(f"session.{name}_op.allow_spinning", "0")
    return onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def scripts_for(language: str) -> tuple[str, ...]:
    """One script when told, otherwise Latin and every preferred script the model can write."""
    language = language.lower().replace("_", "-").split("-")[0]
    if language != "auto":
        return (SCRIPT.get(language, "LATIN"),) if language in KNOWN else ()
    try:
        from Foundation import NSLocale, NSLocaleScriptCode, NSOrthography
        codes = set()
        for tag in NSLocale.preferredLanguages():
            script = NSLocale.componentsFromLocaleIdentifier_(tag).get(NSLocaleScriptCode)
            codes.add(script or NSOrthography.defaultOrthographyForLanguage_(tag).dominantScript())
    except Exception:  # No access to the Mac's languages leaves every spelling available.
        return ()
    if not codes:
        return ()
    return ("LATIN",) + tuple(name for code, name in (("Cyrl", "CYRILLIC"), ("Grek", "GREEK")) if code in codes)


def written_otherwise(piece: str, *scripts: str) -> bool:
    """Whether this piece of a word has a letter outside the allowed scripts."""
    return any(c.isalpha() and unicodedata.name(c, scripts[0]).split()[0] not in scripts for c in piece)


def parakeet(folder: Path):
    """The model in `folder` as one function: sound (16 kHz, one channel, -1 to 1) and its language in, words out, and how
    sure it was of them (the mean logarithm of each piece's likelihood: 0 is certain)."""
    threads = max(1, min(4, os.cpu_count() or 1))
    features = session(folder / "nemo128.onnx", 1)
    encoder = session(folder / "encoder-model.int8.onnx", threads)
    decoder = session(folder / "decoder_joint-model.int8.onnx", 1)
    lines = (folder / "vocab.txt").read_text(encoding="utf-8").splitlines()
    pieces = [line.rsplit(" ", 1)[0].replace("\u2581", " ") for line in lines]
    blank = pieces.index("<blk>")
    shape = {i.name: i.shape for i in decoder.get_inputs()}
    barred = {}

    def left_out(language: str):
        """The model picks the language itself and can spell English in Cyrillic. Limit its choices before it picks."""
        scripts = scripts_for(language)
        if not scripts:
            return None
        if scripts not in barred:
            barred[scripts] = np.array([not p.startswith("<") and written_otherwise(p, *scripts) for p in pieces])
        return barred[scripts]

    def words(sound, language: str) -> tuple[str, float]:
        made, length = features.run(["features", "features_lens"],
                                    {"waveforms": sound[None], "waveforms_lens": np.array([len(sound)], np.int64)}, STOP.get())
        heard, length = encoder.run(["outputs", "encoded_lengths"], {"audio_signal": made, "length": length}, STOP.get())
        never, said, sure, now, since = left_out(language), [], [], 0, 0
        state = [np.zeros((shape[f"input_states_{n}"][0], 1, shape[f"input_states_{n}"][2]), np.float32) for n in (1, 2)]
        end = min(int(length[0]), heard.shape[2])
        while now < end:  # (the model's own way of reading: its likeliest piece, then as many steps on as it says)
            scores, *after = decoder.run(["outputs", "output_states_1", "output_states_2"], {
                "encoder_outputs": heard[:, :, now:now + 1], "targets": np.array([[said[-1] if said else blank]], np.int32),
                "target_length": np.array([1], np.int32), "input_states_1": state[0], "input_states_2": state[1]}, STOP.get())
            scores = scores.reshape(-1)
            choice, on = scores[:len(pieces)], int(scores[len(pieces):].argmax())
            if never is not None:
                choice[never] = -np.inf
            piece = int(choice.argmax())
            if piece != blank:
                state, since = after, since + 1
                said.append(piece)
                sure.append(-float(np.log(np.exp(choice - choice[piece]).sum())))
            if not on and (piece == blank or since == 10):
                on = 1
            if on:
                now, since = now + on, 0
        return "".join(pieces[p] for p in said if not pieces[p].startswith("<")).strip(), sum(sure) / max(1, len(sure))

    return words


def silero():
    """How sure the voice filter is of speech, for each 32 ms of a sound. The file LiveKit's plugin ships, without the plugin."""
    package = Path(importlib.util.find_spec("livekit.plugins.silero").origin).parent
    model = session(package / "resources/silero_vad.onnx", 1)

    def speech(sound) -> list[float]:
        state, before, sure = np.zeros((2, 1, 128), np.float32), np.zeros(64, np.float32), []
        for at in range(0, len(sound), 512):
            window = np.concatenate((before, np.pad(sound[at:at + 512], (0, max(0, at + 512 - len(sound))))))
            made, state = model.run(None, {"input": window[None], "state": state, "sr": np.array(RATE, np.int64)})
            before = window[-64:]
            sure.append(float(made[0, 0]))
        return sure

    return speech


def pieces_of(sound, sure):
    """A long sound, cut where the voice filter is least sure of speech, never past LONGEST."""
    at = 0
    while len(sound) - at > LONGEST:
        first, last = (at + LONGEST // 2) // 512, (at + LONGEST) // 512
        cut = (first + int(np.argmin(sure[first:last]))) * 512 + 256
        yield sound[at:cut], sure[at // 512:cut // 512]
        at = cut
    yield sound[at:], sure[at // 512:]


def lowered(sound, rate: int):
    """From `rate` to 16 kHz as FFmpeg's own resampler does it (its default filter: 32 values, cut at 0.97, a Kaiser window of 9,
    both ends mirrored), to the last digit but one: the models get what they were measured with."""
    up = RATE // math.gcd(RATE, rate)
    down, narrow = rate * up // RATE, min(1, RATE * 0.97 / rate)
    long = math.ceil(32 / narrow)
    long += long % 2
    before = long // 2 - 1

    def part(late: int):
        at = (np.arange(long) - before - late / up) * narrow
        return np.sinc(at) * np.i0(9 * np.sqrt(np.maximum(0, 1 - (2 * at / (narrow * long)) ** 2)))

    def reached(size: int) -> int:  # (how many values that much sound gives)
        return max(0, (size - long + 1) * up - 1) // down + 1
    size = before + len(sound)
    behind = (min(long, size - reached(size) * down // up) + 1) // 2
    made = np.empty(reached(size + behind), np.float32)
    sound = np.concatenate((sound[before:0:-1], sound, sound[:-behind - 1:-1]))
    for n in range(up):
        first, late = divmod(n * down, up)
        made[n::up] = np.correlate(sound[first:], (part(late) / part(0).sum()).astype(np.float32), "valid")[::down]
    return made


def own_wav(body: bytes):
    """A plain 16-bit WAV, which is all this Mac sends itself (a call, a voice note, a start's own try), opened without the library
    decoded() needs for the rest. On a new Mac macOS looks at each of its 64 files the first time, and the start's try, seconds
    in front of her first hello, was that first time. None: another kind, or not whole."""
    if body[12:22] != b"fmt \x10\0\0\0\x01\0":
        return None
    try:
        with wave.open(io.BytesIO(body)) as file:
            rate, channels, size = file.getframerate(), file.getnchannels(), file.getnframes()
            if file.getsampwidth() != 2 or channels > 2 or rate not in (RATE, 24000, 48000) or size < RATE // 10:
                return None
            sound = np.frombuffer(file.readframes(size), "<i2").astype(np.float32) / 32768
    except (wave.Error, EOFError, ValueError):
        return None
    if len(sound) != size * channels:
        return None
    if channels == 2:
        sound = (sound[::2] + sound[1::2]) * np.float32(math.sqrt(0.5))
    return sound if rate == RATE else lowered(sound, rate)


def decoded(body: bytes):
    """Any sound file as 16 kHz, one channel."""
    if (sound := own_wav(body)) is not None:
        return sound
    import av
    with av.open(io.BytesIO(body)) as file:
        resampler, parts = av.AudioResampler(format="flt", layout="mono", rate=RATE), []
        for frame in file.decode(audio=0):
            parts.extend(resampler.resample(frame))
        parts.extend(resampler.resample(None))
    return np.concatenate([p.to_ndarray().reshape(-1) for p in parts] or [np.zeros(0, np.float32)]).astype(np.float32)


class Hearing:
    """One engine, asked by one request at a time, piece by piece: a long recording never keeps a call waiting for all of it."""

    def __init__(self, engine, speech):
        self.engine, self.speech, self.turn = engine, speech, asyncio.Lock()

    async def _asked(self, piece, language: str) -> tuple[str, float]:
        stop = onnxruntime.RunOptions()
        STOP.set(stop)  # (asyncio.to_thread takes it along)
        try:
            return await asyncio.to_thread(self.engine, piece, language)
        except asyncio.CancelledError:
            stop.terminate = True
            raise

    async def hear(self, sound, language: str, filtered: bool = True, measured: list | None = None, *,
                   recovery: dict | None = None) -> str:
        """The words in this sound. measured: gets how sure the model was of each piece's words and the voice filter of its
        speech, whatever is then made of them. Only a paused phone call asks for a possible word after two blank hearings."""
        sure = await asyncio.to_thread(self.speech, sound) if filtered or len(sound) > LONGEST else []
        said = []
        for piece, voice in pieces_of(sound, sure):
            spoken = [s for s in voice if s >= SURE]
            if filtered and len(spoken) < SHORTEST:
                continue
            short = filtered and len(piece) < ALONE
            if short:
                piece = np.concatenate((piece, SILENCE))
            elif filtered and len(sound) <= LONGEST:
                # Trim both edges of short lines. On longer speech, a cut at the
                # start changed words near the end of a sentence over a fan.
                active = np.flatnonzero(np.asarray(voice) >= SURE)
                start, end = active[0] - 4, active[-1] + 5
                if start > 0 and end < len(voice):
                    if len(piece) > 5 * RATE:
                        start = 0
                    piece = piece[start * 512:end * 512]
            async with self.turn:
                words, certain = await self._asked(piece, language)
                if filtered and not words:
                    words, certain = await self._asked(np.concatenate((SILENCE, piece, SILENCE)), language)
                if short and not words and recovery is not None:
                    # Her last sounds can hide a single word. Keep four windows before its onset.
                    start = (np.flatnonzero(np.asarray(voice) >= SURE)[0] - 4) * 512
                    if start > 0:
                        guess, score = await self._asked(piece[min(start, len(SILENCE)):], language)
                        # A laugh taken for words scores far lower than a short spoken word.
                        if guess and score >= -0.6 and np.mean(spoken) >= VOICE:
                            recovery["candidate"] = guess  # only the call's listener can confirm it
            if measured is not None and words and spoken:
                measured.append((certain, float(np.mean(spoken))))
            if filtered and len(spoken) <= BRIEF and certain < WORDS and np.mean(spoken) < VOICE:
                continue
            said.append(words)
        return " ".join(w for w in said if w)


def app(hearing: Hearing):
    from aiohttp import web

    async def transcriptions(request):
        body, asked = b"", {}
        if not request.content_type.startswith("multipart/"):
            return web.json_response({"error": {"message": "no sound was sent"}}, status=400)
        async for part in await request.multipart():
            if part.name == "file":
                body = bytes(await part.read(decode=False))
            elif part.name:
                asked[part.name] = await part.text()
        try:
            sound = await asyncio.to_thread(decoded, body)
        except Exception as error:  # noqa: BLE001 (whatever cannot be read as sound: said so, by the kind of error only)
            print(f"not a sound: {type(error).__name__}", flush=True)
            return web.json_response({"error": {"message": "this is not a sound"}}, status=400)
        language = asked.get("language") or os.environ.get("STT_LANGUAGE") or "auto"
        measured = []
        recovery = {} if asked.get("recover") == "1" and len(sound) < ALONE else None
        text = await hearing.hear(sound, language, asked.get("vad", "") not in ("false", "0"), measured, recovery=recovery)
        if asked.get("response_format", "json") == "text":
            return web.Response(text=text)
        answer = {"text": text, **(recovery or {})}
        if asked.get("response_format") == "verbose_json":
            if language == "auto":
                # This decoder produces words, not a language id. Never echo the automatic setting as a language.
                from core.speaking import language_of
                language = language_of(text or answer.get("candidate", ""))
            answer |= {"task": "transcribe", "language": language, "duration": len(sound) / RATE, "segments": []}
            if measured:  # (how sure it was, of the piece it was least sure of, for the call's log only and under names of its
                # own: it is judged here already, and Whisper's measure is another)
                answer |= {name: round(number, 3) for name, number in zip(("sure_words", "sure_voice"), min(measured))}
        return web.json_response(answer)

    made = web.Application(client_max_size=MOST)
    made.router.add_post("/v1/audio/transcriptions", transcriptions)
    return made


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("folder", type=Path, nargs="?", help="the model's files (else those core/downloads.py ears brought)")
    asked = parser.parse_args(argv)
    from aiohttp import web
    if asked.folder is None:
        from core.downloads import folder_of
        asked.folder = folder_of("ears")
    # The model first, the address after it: whoever finds the address open is heard at once.
    hearing = Hearing(parakeet(asked.folder), silero())
    web.run_app(app(hearing), host="127.0.0.1", port=asked.port, access_log=None, print=None, handler_cancellation=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
