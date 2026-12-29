"""Whether Whisper keeps up on this small Mac, and which hearing it uses by that.

Whisper needs a real graphics chip. Without one it answers after many seconds or never, and that looked like an app that
does not hear. So a small Mac tries it before it relies on it: the short recording the page ships, asked for at the server
itself, once to wake it and twice for the time. What came out is kept (state/downloads/whisper.json) with the release, the
chip and the macOS it was found on: on another one Whisper is asked again. Where it is too slow, the hearing that needs no
graphics chip (core/hearing.py) has its place, and Settings says why on Whisper's own row.

usage: python -m core.which_hearing can                exit 1: this Mac has no graphics chip, so nothing is downloaded to try
       python -m core.which_hearing known              exit 0: it was tried on this very Mac, and keeps up
       python -m core.which_hearing keeps-up PORT [had]  try the Whisper on PORT; exit 1: not one to hear with (had: it was in use)
       python -m core.which_hearing works PORT         one sentence for the hearing that took its place
       python -m core.which_hearing again              exit 0: it was too slow before an update of hers or of macOS
"""
import difflib
import functools
import json
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from core.paths import cached, data

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = Path(__file__).with_name("hearing.wav")
SAMPLE_LINE = "Hi, it's me. This is how I sound when we talk."
# Seconds from the end of a sentence to its words: past this, somebody who has spoken thinks they were not heard. Written
# down before anything was measured with it. Whisper on an ordinary Mac with 16 GB takes 1 to 2 s and stays allowed; without
# a graphics chip it took 7 s and more.
LIMIT = 3.0
WAKING, GIVE_UP = 30, 10  # s: for the answer that also wakes the model, and for the two that are timed. Nobody is heard meanwhile
ADDRESS = "http://127.0.0.1:8930/v1"
# Where nobody chose a hearing (STT_AUTO: the Mac with 8 GB), ONE order: a plan of PLANS, then a key the person
# connected for it, then this Mac's own. PLANS is empty: a plan hears only where somebody picked its row, and it is put
# here only once what it hears of a new person's first sentences is right, word for word. A plan that refuses or runs out
# goes to this Mac's own (core/plan_hearing.py, STT_URL), never by itself to a key. What somebody chose always stands.
# vx small_voice is this list's twin.
PLANS = ()  # (the sign-in, STT, TURN)
KEYS = (("XAI_API_KEY", "xai", "stt"), ("OPENAI_API_KEY", "openai", ""))
NEEDS_MEMORY, NEEDS_CHIP = "Needs 16 GB of memory", "Needs a real graphics chip"


def whisper_file() -> Path:
    name = "whisper/ggml-large-v3-turbo.bin"
    return next(iter(cached(name)), Path.home() / ".cache" / name)


def record(root=ROOT) -> Path:
    return data("state", root) / "downloads/whisper.json"


def kept(root=ROOT) -> dict:
    try:
        found = json.loads(record(root).read_text())
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(found: dict, root=ROOT) -> None:
    path = record(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix="whisper.", suffix=".part", delete=False) as pending:
        json.dump(found, pending)
    os.replace(pending.name, path)


@functools.lru_cache(maxsize=1)
def this_mac() -> str:
    """What a result was found on: this release, this chip, this macOS. Another one of them, and Whisper is asked again."""
    release = ROOT / ".vx-release"
    said = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string", "kern.osversion"], capture_output=True, text=True).stdout
    return " / ".join([release.read_text().split()[0] if release.is_file() else "development", *said.split("\n")[:2]])


@functools.lru_cache(maxsize=1)
def graphics() -> bool:
    """Whether this Mac has its own graphics chip, by macOS's own list of devices. False only when macOS answered and named
    none (a Mac inside another Mac): anything unclear is left to the try."""
    if platform.machine() != "arm64":
        return True
    try:
        asked = subprocess.run(["/usr/sbin/ioreg", "-r", "-d", "1", "-c", "AGXAccelerator"], capture_output=True, timeout=10)
        return asked.returncode != 0 or bool(asked.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return True


def why_not(tier: str, root=ROOT) -> str:
    """Why Whisper is not offered on this small Mac, as its row says it; "" when it may be."""
    if tier == "8":
        return NEEDS_MEMORY
    found = kept(root)
    if found.get("keeps_up") is False and found.get("mac") == this_mac():
        return str(found.get("why") or "Too slow on this Mac")
    return "" if graphics() else NEEDS_CHIP


def plan_hears(root=ROOT) -> bool:
    """Whether a connected plan of PLANS is taken by itself here: only where a start left the mark, and while PLANS is empty
    none does."""
    mark = data("state", root) / "plan-hears"
    return mark.is_file() and mark.stat().st_size > 0


def resolve(env: dict, root=ROOT) -> dict:
    """These settings with a small Mac's hearing named: vx's hears and small_voice, in Python (tests/which_hearing_test.py
    holds the two to one answer)."""
    if not env.get("SMALL_MAC_TIER"):
        return dict(env)
    out = dict(env)
    if env.get("STT") == "off" and env.get("STT_AUTO") == "1":
        out["STT"] = "mac_local"
    else:
        out["STT_AUTO"] = ""
        if env.get("STT") == "whisper_local" and kept(root).get("keeps_up") is False:
            out["STT"] = "mac_local"
    if out["STT"] == "mac_local" and not out.get("STT_URL"):
        out["STT_URL"] = ADDRESS
    if out["STT_AUTO"] == "1":
        from settings import runtime
        off = env.get("KEYS_OFF", "").split()
        for need, hearing, turn in PLANS if plan_hears(root) else ():
            if need not in off and not runtime.own_is_off(need) and runtime.own_signed_in(need):
                return {**out, "STT": hearing, "TURN": turn}
        for key, hearing, turn in KEYS:
            if runtime.has_key(key, env):
                return {**out, "STT": hearing, "TURN": turn}
    return out


def follows(name: str, env: dict) -> bool:
    """Whether her hearing moves by itself when this plan is signed in to: nobody chose one here, and it is in the order."""
    return env.get("STT_AUTO") == "1" and any(name == need for need, _, _ in PLANS)


def forget(root=ROOT) -> None:
    """Whisper was picked again: what an earlier release, macOS or Mac found of it no longer counts, and it is tried anew."""
    record(root).unlink(missing_ok=True)


# -- The try --

def ask(port: int, wait: float) -> tuple:
    """The shipped recording, asked for as a call asks (LiveKit's OpenAI plugin): (seconds, the words)."""
    edge = uuid.uuid4().hex
    fields = {"model": "whisper-1", "language": "en", "response_format": "verbose_json"}
    body = b"".join(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
    body += (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="file.wav"\r\nContent-Type: audio/wav\r\n\r\n'
             .encode() + SAMPLE.read_bytes() + f"\r\n--{edge}--\r\n".encode())
    request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/audio/transcriptions", data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={edge}"})
    began = time.monotonic()
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=wait) as answer:
        said = json.loads(answer.read())
    return time.monotonic() - began, str(said.get("text", ""))


def heard_right(text: str) -> bool:
    """Whether these are the recording's words, give or take one: an empty answer is quick too."""
    def plain(line):
        return re.findall(r"[a-z]+", line.lower().replace("'", ""))
    return difflib.SequenceMatcher(None, plain(SAMPLE_LINE), plain(text)).ratio() >= .7


def opens(port: int, wait: float = 60) -> bool:
    """Both servers load their model before their address opens."""
    until = time.monotonic() + wait
    while time.monotonic() < until:
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(.5)
    return False


def attempt(port: int) -> dict:
    """{"keeps_up", "seconds", "why"}, or {} when it refused or broke off: not used now, and asked again at the next start."""
    if not opens(port):  # (one that cannot run, or hangs as it loads)
        return {"keeps_up": False, "seconds": None, "why": "Does not start on this Mac"}
    took, right = [], False
    try:
        ask(port, WAKING)
        for _ in range(2):
            seconds, text = ask(port, GIVE_UP)
            took.append(seconds)
            right = right or heard_right(text)
    except (socket.timeout, TimeoutError, urllib.error.URLError, OSError, ValueError) as error:
        late = isinstance(error, (socket.timeout, TimeoutError)) or isinstance(getattr(error, "reason", None), (socket.timeout, TimeoutError))
        if not late:
            return {}
        if not took:
            return {"keeps_up": False, "seconds": None, "why": "Too slow on this Mac"}
    best = min(took)  # (the better one: a Mac that has just started is at its busiest)
    if best > LIMIT:
        return {"keeps_up": False, "seconds": round(best, 2), "why": f"Too slow on this Mac: {best:.0f} s for a short sentence"}
    return {"keeps_up": right, "seconds": round(best, 2), "why": "" if right else "Does not hear right on this Mac"}


def told(root=ROOT) -> str:
    """The one line a person is told, once, after another hearing took a slow Whisper's place (core/downloads.voice_notice)."""
    found = kept(root)
    if found.get("moved") != "tell":
        return ""
    with_it = {k: v for k, v in found.items() if k != "moved"}
    try:
        keep(with_it, root)
    except OSError:
        return ""  # (never twice)
    return "Whisper is too slow on this Mac. Viventium AI now hears you with Parakeet, also on this Mac."


def main(argv=None) -> int:
    what, *more = sys.argv[1:] if argv is None else argv
    found = kept()
    here = found.get("mac") == this_mac()
    if what == "can":
        if graphics():
            return 0
        keep({"keeps_up": False, "seconds": None, "why": NEEDS_CHIP, "mac": this_mac()})
        return 1
    if what == "again":
        return 0 if found.get("keeps_up") is False and not here and whisper_file().is_file() and graphics() else 1
    if what == "known":
        return 0 if here and found.get("keeps_up") is True else 1
    if what == "keeps-up":
        now = attempt(int(more[0]))
        print("Whisper on this Mac:", said(now), flush=True)
        if now:
            keep({**now, "mac": this_mac(), **({"moved": "soon"} if more[1:] and not now["keeps_up"] else {})})
        return 0 if now and now["keeps_up"] else 1  # (only one that has answered hears anybody)
    if what == "works":
        now = attempt(int(more[0]))
        print("The hearing without a graphics chip:", said(now), flush=True)
        if now.get("seconds") is not None and found.get("moved") == "soon":  # (told only once the other one has answered)
            keep({**found, "moved": "tell"})
        return 0
    print(__doc__, file=sys.stderr)
    return 2


def said(found: dict) -> str:
    if not found:
        return "no answer"
    return ("" if found["seconds"] is None else f"{found['seconds']} s, ") + ("keeps up" if found["keeps_up"] else found["why"])


if __name__ == "__main__":
    sys.exit(main())
