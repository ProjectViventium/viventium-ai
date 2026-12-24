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
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import unicodedata

import numpy as np
import onnxruntime

RATE = 16000  # (samples a second, what both models were made for)
LONGEST = 25 * RATE  # a longer recording is heard piece by piece, cut where it is quiet: the memory one piece takes grows with it
MOST = 512 * 2**20  # bytes of one request
SURE, SHORTEST = 0.5, 3  # speech: this sure (Silero's own line), for this many of its windows (32 ms each)
SILENCE = np.zeros(RATE // 2, np.float32)
# A sound shorter than this gets that silence after it: a word said alone is then heard as itself far more often (of 240,
# "What?", "Wait." and their like, 10 came out as another word, where it was 31).
ALONE = 2 * RATE
# How sure the voice filter was where it heard speech, and the model of its words (the mean of their logarithms), below which
# both have to be for the words to count as made up. Of 620 sounds with no word in them 33 came out as one (32 hums), now 3; of 504
# short words and thanks 2 go, both heard wrong anyway, and with hiss or a household's sounds behind them no right one more.
# Only a sound with a second of speech in it at most: the longest of the 52 this takes held 0.67 s, and a sentence never goes.
# (One word alone, said very quietly or from far away, can: 10 of 114 heard right at a thirtieth of the strength.)
VOICE, WORDS, BRIEF = 0.8, -0.3, 31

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


def written_otherwise(piece: str, script: str) -> bool:
    """Whether this piece of a word has a letter of another script than the language told."""
    return any(c.isalpha() and unicodedata.name(c, script).split()[0] != script for c in piece)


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
        """The pieces never written: the model picks the language by itself, and then spells English in Cyrillic now and
        then. It cannot be told the language, so letters of another script than the told one's are not offered to it."""
        language = language.lower().replace("_", "-").split("-")[0]
        if language not in KNOWN:
            return None
        script = SCRIPT.get(language, "LATIN")
        if script not in barred:
            barred[script] = np.array([not p.startswith("<") and written_otherwise(p, script) for p in pieces])
        return barred[script]

    def words(sound, language: str) -> tuple[str, float]:
        made, length = features.run(["features", "features_lens"],
                                    {"waveforms": sound[None], "waveforms_lens": np.array([len(sound)], np.int64)})
        heard, length = encoder.run(["outputs", "encoded_lengths"], {"audio_signal": made, "length": length})
        never, said, sure, now, since = left_out(language), [], [], 0, 0
        state = [np.zeros((shape[f"input_states_{n}"][0], 1, shape[f"input_states_{n}"][2]), np.float32) for n in (1, 2)]
        end = min(int(length[0]), heard.shape[2])
        while now < end:  # (the model's own way of reading: its likeliest piece, then as many steps on as it says)
            scores, *after = decoder.run(["outputs", "output_states_1", "output_states_2"], {
                "encoder_outputs": heard[:, :, now:now + 1], "targets": np.array([[said[-1] if said else blank]], np.int32),
                "target_length": np.array([1], np.int32), "input_states_1": state[0], "input_states_2": state[1]})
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


def decoded(body: bytes):
    """Any sound file as 16 kHz, one channel."""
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

    async def hear(self, sound, language: str, filtered: bool = True, measured: list | None = None) -> str:
        """The words in this sound. measured: gets how sure the model was of each piece's words and the voice filter of its
        speech, whatever is then made of them."""
        sure = await asyncio.to_thread(self.speech, sound) if filtered or len(sound) > LONGEST else []
        said = []
        for piece, voice in pieces_of(sound, sure):
            if filtered and sum(s >= SURE for s in voice) < SHORTEST:
                continue
            if filtered and len(piece) < ALONE:
                piece = np.concatenate((piece, SILENCE))
            async with self.turn:
                words, certain = await asyncio.to_thread(self.engine, piece, language)
                if filtered and not words:
                    words, certain = await asyncio.to_thread(self.engine, np.concatenate((SILENCE, piece, SILENCE)), language)
            spoken = [s for s in voice if s >= SURE]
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
        language = asked.get("language") or os.environ.get("STT_LANGUAGE", "en")
        measured = []
        text = await hearing.hear(sound, language, asked.get("vad", "") not in ("false", "0"), measured)
        if asked.get("response_format", "json") == "text":
            return web.Response(text=text)
        answer = {"text": text}
        if asked.get("response_format") == "verbose_json":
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
