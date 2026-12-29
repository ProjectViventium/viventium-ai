"""The English speakers in Gradium's pinned voice catalogue. Only Marlowe is needed at setup."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys

from core import downloads

VOICES = json.loads(Path(__file__).with_suffix(".json").read_text())
KEY = downloads.FIRST_VOICE[1]
DEFAULT = Path(next(iter(downloads.MANIFEST["hf"][KEY]["files"]))).stem
FIRST = tuple(VOICES)[:6]


def picked(voice=None) -> str:
    if not voice:
        from settings import store
        voice = store.remembered().get("phonon_voice")
    return voice if isinstance(voice, str) and voice in VOICES else DEFAULT


def sample(voice: str) -> str:
    return "phonon" if voice == DEFAULT else f"phonon-{voice}"


def choices(selected: str) -> list[dict]:
    failed = selected != DEFAULT and selected in VOICES and _failure(selected).is_file() and not ready(selected)
    return [{"id": i, "name": v["name"], "says": v["says"], "sample": sample(i), "failed": i == selected and failed,
             "more": i not in FIRST and i != selected, "character": v.get("character", False)}
            for i, v in VOICES.items()]


def file(voice: str) -> Path:
    return downloads.folder_of(KEY) / "voices" / f"{voice}.safetensors"


def ready(voice: str) -> bool:
    return voice in VOICES and downloads.matches(file(voice), VOICES[voice])


def _failure(voice: str) -> Path:
    return downloads.home() / f"speaker-{voice}.failed"


def _failed(voice: str) -> None:
    with contextlib.suppress(OSError):
        downloads.home().mkdir(parents=True, exist_ok=True)
        _failure(voice).touch()


def fetch(voice: str) -> None:
    spec = downloads.MANIFEST["hf"][KEY]
    link = f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/voices/{voice}.safetensors"
    try:
        with os.fdopen(downloads.one_writer(f"speaker-{voice}"), "rb"):
            downloads.fetch(file(voice), link, VOICES[voice], keep=downloads.room(KEY))
            with contextlib.suppress(OSError):
                _failure(voice).unlink(missing_ok=True)
    except (OSError, ValueError):
        _failed(voice)
        raise


def prepare(voice: str) -> None:
    """The settings process can end as soon as it saves."""
    if voice != DEFAULT and voice in VOICES and not os.environ.get("VX_SETTINGS_OFFLINE") and not ready(voice):
        try:
            subprocess.Popen([sys.executable, "-B", "-m", "core.phonon_voices", voice], cwd=downloads.ROOT,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError:
            _failed(voice)


if __name__ == "__main__" and sys.argv[1] in VOICES:
    fetch(sys.argv[1])
