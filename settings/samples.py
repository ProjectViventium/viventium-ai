"""A short recording of each voice, so a person can hear one before choosing it.

Each voice says its own line (the real engine, the way a call uses it), once; the recordings are kept
with the page (call/ui/public/samples/<voice>.wav) and played from there, so listening costs nothing and
needs no key. A new voice in settings/catalog.py gets its recording with:

    ./vx samples            every voice that has none yet (keys from the Keychain, the local voice server up)
    ./vx samples eve        one voice again
"""
import asyncio
import os
import sys
import wave
from pathlib import Path

from settings import catalog
from core import grok_voices, phonon_voices
from core.paths import data

FOLDER = data("speech/tts/samples") if os.environ.get("VX_HOME") else Path(__file__).resolve().parents[1] / "call" / "ui" / "public" / "samples"


def path(sample: str) -> Path:
    return FOLDER / f"{sample}.wav"


def seconds(file: Path) -> float:
    with wave.open(str(file)) as w:
        return w.getnframes() / w.getframerate()


async def render(option: dict, sample: str, voice: str) -> Path:
    import aiohttp
    from speech import factory
    from speech.sounds import _render
    os.environ.update({k: v for k, v in option["env"].items() if k.startswith("TTS_") and v})
    if option["id"] == "phonon":
        if not phonon_voices.ready(voice):
            phonon_voices.fetch(voice)
        text = phonon_voices.VOICES[voice]["line"]
    elif sample == "eve":
        text = grok_voices.line(voice)
    else:
        text = catalog.SAMPLE_LINES[sample]
    FOLDER.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession() as http:
        engine = factory._voice(option["env"]["TTS"], http, voice)
        await _render(engine, text, path(sample))
    return path(sample)


async def record(names: list[str]) -> None:
    for option in catalog.PARTS["talk"]["options"]:
        if not option.get("sample") or option["id"] == "eve-openrouter":
            continue
        local = option["id"] == "phonon"
        for voice in (phonon_voices.VOICES if local else [option["env"]["TTS_VOICE"]]):
            sample = phonon_voices.sample(voice) if local else option["sample"]
            if names and option["id"] not in names and voice not in names or not names and path(sample).exists():
                continue
            try:
                made = await render(option, sample, voice)
                print(f"  {voice}: {seconds(made):.1f} s, {made.stat().st_size // 1024} KB")
            except Exception as e:
                print(f"  {voice}: not recorded ({type(e).__name__}: {str(e)[:120]})", file=sys.stderr)


def main(names: list[str]) -> None:
    asyncio.run(record(names))


if __name__ == "__main__":
    main(sys.argv[1:])
