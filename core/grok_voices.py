"""Grok's voices: which there are, which one the person picked, and a short recording of each to hear first.

Which there are is xAI's own list, asked with the connection the person has and kept for when it does not answer:
Settings shows the kept one at once and a fresh one takes its place behind it (python -m core.grok_voices). Until it has
answered once there is Eve, and the one they picked.

That list is names alone. How each one sounds is said only on xAI's page: core/grok_voices.json has that in two or three
words, and the few that stand first beside Eve, warm ones by those words. The rest wait behind More choices. It adds no
voice and leaves none out.

The picked one is the TTS_VOICE line every part of her already speaks by (speech/live.py), so a call, the iPhone and
Telegram take it from the next sentence on. It is remembered in her settings too, for when another voice spoke meanwhile.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from core import grok_sign_in, openrouter
from core.paths import ROOT as CODE, data

ROOT = Path(os.environ.get("VX_SETTINGS_ROOT") or CODE)
WORDS = CODE / "core" / "grok_voices.json"
EVE = "eve"
ROUTES = {"xai": "XAI_API_KEY", "xai_plan": grok_sign_in.NEEDS}  # how these voices are reached (the TTS line), and what it needs
FRESH, AGAIN = 12 * 3600, 600  # s: a list this new is not asked for again, nor one that could not be had
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
WAIT = 20.0  # s for one request


def file() -> Path:
    return data("state", ROOT) / "grok-voices.json"


def _json(path: Path) -> dict:
    try:
        said = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def listed() -> list[dict]:
    """xAI's own list as it was last given: [{"id", "name"}], [] before it ever answered."""
    return [v for v in _json(file()).get("voices") or () if NAME.fullmatch(str(v.get("id")))]


def picked(env: dict, saved: dict) -> str:
    """The voice they picked: what these settings speak with now (a line of their own hand too), else the one remembered.
    "" when they never picked one: Eve."""
    mine = saved.get("grok_voice", "")
    now = env.get("TTS_VOICE", "") if env.get("TTS") in ROUTES and not env.get("TTS_THROUGH") else ""
    return now if now and (mine or now != EVE) else mine


def stays(plain: dict, block: dict, running: dict, saved: dict) -> str:
    """The one a save keeps for a profile: a voice of their own hand there (plain: its settings without the page's lines),
    unless they picked over it; else the last one they picked, wherever that was. An older pick still in the page's lines
    there counts only where her memory of the last one is gone. "" for the row's own Eve."""
    hand = "" if "TTS_VOICE" in block else picked(plain, {})
    return hand or saved.get("grok_voice", "") or picked(running, {})


def gone(voice: str, saved: dict) -> bool:
    """Whether xAI's list has lost the one they picked from it, or Eve."""
    return voice in (EVE, saved.get("grok_voice")) and bool(listed()) and not there(voice)


def there(voice, through: str = "") -> bool:
    ids = openrouter.voices() if through else [v["id"] for v in listed()]
    return voice in ids or voice == EVE and (bool(through) or not ids)


def name(voice: str) -> str:
    return next((v["name"] for v in listed() if v["id"] == voice), "") or voice[:1].upper() + voice[1:]


def spoken(voice: str, through: str) -> str:
    """The voice a row speaks with when this one is picked: Eve where it is not to be had there (OpenRouter has a few)."""
    return voice if not through or voice in openrouter.voices() else EVE


def choices(voice: str, through: str = "") -> list[dict]:
    """The voices to choose from: Eve while xAI has her, the few that stand first, then xAI's order: [{"id", "name", "sample", "says"?,
    "more"?}]. more: one that waits behind More choices. through: those OpenRouter has."""
    words = _json(WORDS)
    first, says = [EVE, *words.get("first", ())], words.get("says", {})
    if through:
        names = {i: name(i) for i in openrouter.voices() if NAME.fullmatch(i)}
    else:
        names = {v["id"]: v["name"] for v in listed()} or {EVE: "Eve"}
    names.setdefault(voice, name(voice))
    return [{"id": i, "name": names[i], "sample": sample(i), **({"says": says[i]} if i in says else {}),
             **({"more": True} if i not in (*first, voice) else {})}
            for i in sorted(names, key=lambda i: first.index(i) if i in first else len(first))]


# -- Asking xAI --

class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # (what carries a sign-in or a key is never sent on)


def _reached(route: str) -> str:
    """The key or the sign-in's token this route goes with now; "" when it is off or not there."""
    from settings import runtime, store
    lines = store.values(runtime.profile_now(), ["KEYS_OFF", "XAI_API_KEY_ITEM"])
    if ROUTES[route] in lines["KEYS_OFF"].split() or runtime.own_is_off(ROUTES[route]):
        return ""
    if route == "xai_plan":
        try:
            return grok_sign_in.token()
        except (grok_sign_in.NotSignedIn, grok_sign_in.Unavailable):
            return ""
    return os.environ.get("XAI_API_KEY") or subprocess.run(
        ["security", "find-generic-password", "-s", runtime.key_item("XAI_API_KEY", lines), "-w"],
        capture_output=True, text=True).stdout.strip()


def _ask(route: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
    """(status, what xAI answered); 0 when it could not be asked."""
    if not (reached := _reached(route)):
        return 0, b""
    for _ in range(2):
        request = urllib.request.Request(grok_sign_in.api_url() + path, data=json.dumps(body).encode() if body else None, headers={
            "Authorization": f"Bearer {reached}", "User-Agent": grok_sign_in.UA, **({"Content-Type": "application/json"} if body else {})})
        try:
            with urllib.request.build_opener(_Stay).open(request, timeout=WAIT) as answer:
                return answer.status, answer.read(1 << 24)
        except urllib.error.HTTPError as e:
            status = e.code
        except (urllib.error.URLError, OSError, ValueError):
            return 0, b""
        if status != 401 or route != "xai_plan":
            break
        try:
            if not (reached := grok_sign_in.refused(reached)):
                break
        except (grok_sign_in.NotSignedIn, grok_sign_in.Unavailable):
            break
    return status, b""


def ask() -> bool:
    """A fresh list, kept. What xAI does not answer changes nothing."""
    from settings.store import write
    kept = _json(file())
    write(file(), json.dumps({**kept, "tried": time.time()}))  # (before it is asked: one asks, not every look at the page)
    for route in ("xai_plan", "xai"):
        status, said = _ask(route, "/tts/voices")
        try:
            rows = json.loads(said)["voices"] if status == 200 else ()
            found = {str(v["voice_id"]).lower(): str(v.get("name") or v["voice_id"])[:40] for v in rows if NAME.fullmatch(str(v["voice_id"]))}
        except (ValueError, KeyError, TypeError):
            found = {}
        if found:
            write(file(), json.dumps({"asked": time.time(), "tried": time.time(),
                                      "voices": [{"id": i, "name": n} for i, n in found.items()]}))
            return True
    return False


def refresh_soon() -> bool:
    """A fresh list behind what is shown now, when the kept one is old: a process of its own, at low priority, and nothing
    waits for it. Whether one was started."""
    if os.environ.get("VX_SETTINGS_OFFLINE") and not grok_sign_in.stand_in():
        return False
    kept, now = _json(file()), time.time()
    if 0 <= now - kept.get("asked", 0) < FRESH or 0 <= now - kept.get("tried", 0) < AGAIN:
        return False
    subprocess.Popen(["/usr/bin/nice", "-n", "15", sys.executable, "-m", "core.grok_voices"], cwd=CODE, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


# -- Hearing one before it is chosen --

def sample(voice: str) -> str:
    """The name of its recording. Eve's came with Viventium AI; another's is made the first time it is played."""
    return EVE if voice == EVE else f"grok-line-{voice}"


def line(voice: str) -> str:
    return _json(WORDS)["lines"].get(voice, f"If you need me, just call out for {name(voice)}.")


def recording(voice: str) -> Path:
    return data("state", ROOT) / "voices" / f"{sample(voice)}.wav"


def _whole(sound: bytes) -> bytes:
    """A WAV file with its true length. xAI sends one while it is still being said, so its head names a length of hours, and
    a player would show that."""
    at = sound.find(b"data", 12) + 8
    if sound[:4] != b"RIFF" or at < 8 or not sound[at:]:
        return b""
    return b"RIFF" + (len(sound) - 8).to_bytes(4, "little") + sound[8:at - 4] + (len(sound) - at).to_bytes(4, "little") + sound[at:]


def record(voice: str, row: str) -> bool:
    """It says her sample line itself, once, through the connection of the row it is played in. Whether it is there."""
    from settings.catalog import option
    path, env = recording(voice), (option("talk", row) or {"env": {}})["env"]
    route, through = env.get("TTS"), env.get("TTS_THROUGH", "")
    if route not in ROUTES or not there(voice, through):
        return False
    if path.exists():
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(f".{path.name}.{os.getpid()}")
    if through:
        if not openrouter.record(line(voice), voice, fresh):
            return False
    else:
        status, sound = _ask(route, "/tts", {"text": line(voice), "voice_id": voice, "language": "en",
                                             "output_format": {"codec": "wav", "sample_rate": 24000}})
        sound = _whole(sound) if status == 200 else b""
        if not sound:
            return False
        fresh.write_bytes(sound)
    os.replace(fresh, path)
    return True


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["record"]:  # (the page's own route: call/ui/app/api/samples)
        sys.exit(0 if record(*sys.argv[2:4]) else 1)
    ask()
