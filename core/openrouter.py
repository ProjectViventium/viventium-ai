"""OpenRouter: Grok's voices and hearing with one sign-in, billed to the person's own account there.

One press in Settings opens OpenRouter's own page for apps in their browser (its PKCE sign-in:
https://openrouter.ai/docs/guides/overview/auth/oauth). They approve there, and the page comes back to a door on this Mac
that is open for that alone. The code it brings is changed for a key of this app's own, which goes where every other key
goes, this Mac's Keychain (settings/runtime.add_key): never in a file, a log, an address or a list of processes. The row
they pressed in is chosen then, so one press and one approval is all.

Nothing goes through OpenRouter unless they chose it: a voice line with TTS_THROUGH=openrouter, a hearing line with
STT=openrouter_plan. Credit is theirs to buy, there; nothing here buys any. When there is none, the voice or the hearing
behind it does the work and Settings says so (call/voice_key.py).

(core/openrouter_voice.py is the voice, core/openrouter_hearing.py the hearing; this file needs no LiveKit, Settings reads it too)
"""
import base64
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from core import grok_sign_in
from core.paths import ROOT as CODE, data

ROOT = Path(os.environ.get("VX_SETTINGS_ROOT") or CODE)
ID, KEY = "openrouter", "OPENROUTER_API_KEY"
MAKER, EVE = "x-ai/", "eve"
VOICE, HEARING = "x-ai/grok-voice-tts-1.0", "x-ai/grok-stt-2.0"  # (until OpenRouter has told its own lists: model())
WAIT = 900.0  # s they have to approve it (time to make an account there)
ASK = 20.0  # s for one request
FRESH, AGAIN = 12 * 3600, 600  # s: a list of voices this new is not asked for again, nor one that could not be had
LOOK = 20  # s between two looks for credit


def stand_in() -> str:
    """A test's OpenRouter on this Mac (loopback only), or ""."""
    return grok_sign_in._override("OPENROUTER_URL")


def site() -> str:
    return stand_in() or "https://openrouter.ai"


def api() -> str:
    return site() + "/api/v1"


# -- The key --

def key() -> str:
    """This Mac's key for it now; "" when there is none or it is turned off."""
    from settings import runtime, store
    lines = store.values(runtime.profile_now(), ["KEYS_OFF", f"{KEY}_ITEM"])
    if KEY in lines["KEYS_OFF"].split():
        return ""
    return subprocess.run(["security", "find-generic-password", "-s", runtime.key_item(KEY, lines), "-w"],
                          capture_output=True, text=True).stdout.strip()


class NotConnected(Exception):
    """There is no key for it, or it is turned off."""


def grant() -> str:
    if not (mine := key()):
        raise NotConnected
    return mine


def connected() -> str:
    """A mark that changes each time they connect it (core/plans.py)."""
    return str(_read(_voices()).get("connected", ""))


def ask(path: str, body: dict | None = None, by: str = "") -> tuple[int, bytes]:
    """(status, what it answered) for one request, with this key if one is given; 0 when it could not be asked."""
    request = urllib.request.Request(api() + path, data=json.dumps(body).encode() if body else None, headers={
        "User-Agent": "Viventium AI", **({"Authorization": f"Bearer {by}"} if by else {}),
        **({"Content-Type": "application/json"} if body else {})})
    try:
        with urllib.request.build_opener(_Stay).open(request, timeout=ASK) as answer:
            return answer.status, answer.read(1 << 24)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, OSError, ValueError):
        return 0, b""


def refusal(status: int, answer: bytes) -> int:
    """Its no, as this app reads one. A 402 is no credit, and a 403 is about the words asked with (400) and says nothing of
    the account, unless either names a limit: the key's own, that its person gave it, and then Connect makes the next one
    (401: credit would not help); too much asked at once, which only waits (429); or their organisation's (402)."""
    if status not in (402, 403):
        return status
    try:
        limit = json.loads(answer)["error"]["metadata"]["limit_source"]
    except (ValueError, KeyError, TypeError):
        return 400 if status == 403 else 402
    return {"openrouter_key_limit": 401, "openrouter_in_flight_budget": 429}.get(limit, 402)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # (what carries a key or a code is never sent on)


def _said(status: int, answer: bytes) -> dict:
    try:
        said = json.loads(answer) if status == 200 else {}
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


# -- Grok's voices there: its own list, asked once it is connected and kept --

def _voices() -> Path:
    return data("state", ROOT) / "openrouter-voices.json"


def _read(path: Path) -> dict:
    try:
        said = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def voices() -> list[str]:
    return [str(v) for v in _read(_voices()).get("voices") or ()] or [EVE]


def model(first: str = VOICE) -> str:
    """Grok's newest voice there, by OpenRouter's own list; model(HEARING): its newest hearing."""
    return str(_read(_voices()).get("hearing" if first == HEARING else "model") or first)


def takes_names() -> bool:
    """Whether its hearing takes the names it should know."""
    return _read(_voices()).get("names") is not False


def ask_voices(gone: str = "") -> None:
    """A fresh list, when the kept one is old, or a model it named is gone. What does not answer changes nothing.
    (public there: no key goes with it)"""
    from settings.store import write
    kept, now = _read(_voices()), time.time()
    if not _old({**kept, "asked": 0} if gone in (model(), model(HEARING)) else kept):
        return
    write(_voices(), json.dumps({**kept, "tried": now}))  # (one asks, not every look at the page)
    new = _newest("speech", lambda takes: EVE in _names(takes, "voice") and "mp3" in _names(takes, "response_format"))
    hears = _newest("transcriptions", lambda takes: True)
    write(_voices(), json.dumps({**_read(_voices()), **({"hearing": hears[0], "names": "keyterms" in hears[1]} if hears else {}),
                                 **({"asked": now, "model": new[0], "voices": _names(new[1], "voice")} if new else {})}))


def _old(kept: dict) -> bool:
    now = time.time()
    return not (0 <= now - kept.get("asked", 0) < FRESH or 0 <= now - kept.get("tried", 0) < AGAIN)


def refresh_soon() -> None:
    """A fresh list behind what Settings shows now, once it was connected here and the kept one is old; and whether there is
    credit by now, for a person who had none. A process of its own, at low priority, and nothing waits for it."""
    kept = _read(_voices())
    looks = kept.get("free") and not 0 <= time.time() - kept.get("looked", 0) < LOOK
    if (looks or kept and _old(kept)) and (stand_in() or not os.environ.get("VX_SETTINGS_OFFLINE")):
        subprocess.Popen(["/usr/bin/nice", "-n", "15", sys.executable, "-m", "core.openrouter"], cwd=CODE, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def look() -> None:
    """They had never bought credit when they connected: once they have, Settings no longer says there is none."""
    from core import accounts
    from settings.store import write
    kept = _read(_voices())
    if not kept.get("free"):
        return
    write(_voices(), json.dumps({**kept, "looked": time.time()}))
    if (mine := key()) and _free(mine) is False:
        accounts.up(KEY)
        write(_voices(), json.dumps({**_read(_voices()), "free": False}))


def _free(value: str) -> bool | None:
    """Whether this key's person never bought credit, by OpenRouter's word; None when it does not say."""
    return (_said(*ask("/key", by=value)).get("data") or {}).get("is_free_tier")


def _names(takes: dict, which: str) -> list[str]:
    return [str(v).lower() for v in takes[which]["values"]]


def _newest(what: str, fits) -> tuple[str, dict] | None:
    """The newest of Grok's own models for this there that fits, and what it takes (/audio/speech, /audio/transcriptions)."""
    rows, found = _said(*ask(f"/audio/{what}/models")).get("data"), []
    for row in rows if isinstance(rows, list) else ():
        try:
            takes = row["output_modalities"][0]["supported_parameters"]
            if row["id"].startswith(MAKER) and fits(takes):
                found.append((float(row["created"]), row["id"], takes))
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            continue
    return max(found, key=lambda one: one[0])[1:] if found else None


def record(line: str, voice: str, to: Path) -> bool:
    """One line in one voice as a recording, from their credit. (it sends mp3; macOS's own converter makes the WAV)"""
    if not (mine := key()):
        return False
    status, sound = ask("/audio/speech", {"model": model(), "input": line, "voice": voice, "response_format": "mp3"}, by=mine)
    if status != 200 or not sound:
        return False
    came = to.with_suffix(".mp3")
    came.write_bytes(sound)
    try:
        return subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@24000", "-c", "1", str(came), str(to)],
                              capture_output=True, timeout=ASK).returncode == 0
    finally:
        came.unlink(missing_ok=True)


# -- The sign-in --

def _file() -> Path:
    return data("state", ROOT) / "openrouter-sign-in.json"


def under_way() -> dict:
    """The sign-in that waits for them ({"url"}: its page, for when the browser did not open it), {"failed": True} when
    the last one could not be finished, else {}."""
    kept = _read(_file())
    if kept.get("failed"):
        return {"failed": True} if 0 <= time.time() - kept.get("at", 0) < AGAIN else {}
    waits = kept.get("url") and time.time() < kept.get("until", 0) and _alive(kept.get("pid", 0))
    return {"url": kept["url"]} if waits else {}


def _alive(pid: int) -> bool:
    if os.environ.get("VX_SETTINGS_OFFLINE") == "1" and not stand_in():
        return True
    try:
        os.kill(pid, 0)
        return pid > 1
    except (OSError, TypeError):
        return False


def _keep(said: dict) -> None:
    from settings.store import private_write
    private_write(_file(), json.dumps(said))


def start(row: str = "") -> str:
    """The browser opens OpenRouter's page and a quiet helper waits for it. row: the one they pressed in, chosen once it
    is there. Returns "" or why not."""
    if under_way().get("url"):  # (one waits already: its page stands, never a second)
        return ""
    if os.environ.get("VX_SETTINGS_OFFLINE") == "1" and not stand_in():  # (tests of the page: nothing opens, nothing is asked)
        _keep({"url": "https://openrouter.ai/auth?test", "until": time.time() + WAIT})
        return ""
    from settings.store import clean_env
    _file().unlink(missing_ok=True)
    env = {**clean_env(), **{k: os.environ[k] for k in ("VX_SETTINGS_ROOT", "VX_SETTINGS_OFFLINE", "OPENROUTER_URL") if os.environ.get(k)}}
    helper = subprocess.Popen([sys.executable, "-m", "core.openrouter", "connect", row], cwd=CODE, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(200):
        if under_way().get("url"):
            return ""
        if helper.poll() is not None:
            break
        time.sleep(0.05)
    return "" if helper.poll() in (0, None) else "OpenRouter could not be opened. Try again in a moment."


def cancel() -> None:
    """Nothing is kept from it: the helper sees its note gone and ends."""
    _file().unlink(missing_ok=True)


def connect(row: str = "") -> bool:
    """That helper, from start to end. Whether a key is there."""
    verifier = secrets.token_urlsafe(48)
    # (the way back is a path nobody else knows. It does what OAuth's `state` does, and a no comes back to it too: there
    # OpenRouter leaves `state` out)
    back = _Back("/" + secrets.token_urlsafe(24), verifier)
    doors = _doors(back)
    url = site() + "/auth?" + urllib.parse.urlencode({
        "callback_url": f"http://localhost:{doors[0].server_port}{back.path}", "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
        "key_label": "Viventium AI"})
    until = time.time() + WAIT
    _keep({"url": url, "pid": os.getpid(), "until": until})
    for door in doors:
        threading.Thread(target=door.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
    try:
        if not stand_in():
            subprocess.run(["/usr/bin/open", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while time.time() < until and not back.ended.wait(0.25):
            if not _file().exists() and not back.how:  # (they cancelled it)
                return False
    finally:
        for door in doors:
            door.shutdown()  # (after its answer to the browser is out)
            door.server_close()
        if back.how != "connected":
            _file().unlink(missing_ok=True)
        if back.how == "failed":
            _keep({"failed": True, "at": time.time()})
    if back.how == "connected":
        try:
            settle(row)
        finally:
            _file().unlink(missing_ok=True)  # (Settings looks often until here, and then shows the row chosen)
    return back.how == "connected"


class _Back:
    """The one way back from OpenRouter's page: a code is changed for a key once, whatever asks here again."""

    def __init__(self, path: str, verifier: str):
        self.path, self.verifier = path, verifier
        self.lock, self.ended, self.how, self.credit = threading.Lock(), threading.Event(), "", True

    def came(self, code: str) -> str:
        with self.lock:
            if not self.how:
                self.how = self._key(code) if code else "denied"
        return self.how

    def _key(self, code: str) -> str:
        said = _said(*ask("/auth/keys", {"code": code, "code_verifier": self.verifier, "code_challenge_method": "S256"}))
        if not _file().exists():  # (cancelled in Settings while OpenRouter answered)
            return "denied"
        try:
            self.credit = keep(str(said.get("key") or ""))
        except (OSError, ValueError, subprocess.SubprocessError):
            return "failed"
        return "connected"


def keep(value: str) -> bool:
    """This key into the Keychain. Whether there is credit behind it: OpenRouter says of a key whether its person ever
    bought any. ValueError when it was not kept."""
    from core import accounts
    from settings import runtime, store
    if why := runtime.add_key(KEY, value, store.values(runtime.profile_now(), [f"{KEY}_ITEM"])):
        raise ValueError(why)
    credit = _free(value) is not True
    store.write(_voices(), json.dumps({**_read(_voices()), "connected": time.time(), "free": not credit}))
    if credit:
        accounts.up(KEY)
    else:
        accounts.down(KEY, "provider_quota_exhausted", by="voice")
    return credit


def settle(row: str) -> None:
    """Connected: it is on, its voices are known, and the row they pressed in is chosen."""
    from settings import catalog, runtime, service, store
    if KEY in store.values(runtime.profile_now(), ["KEYS_OFF"])["KEYS_OFF"].split():
        service.apply({"account": {"id": ID, "line": "key", "use": True}})
    ask_voices()
    for part in ("talk", "listen"):
        if catalog.option(part, row):
            service.apply({part: {"id": row}})


SAYS = {"connected": ("OpenRouter is connected.", "You can close this page and go back to Viventium AI."),
        "denied": ("OpenRouter was not connected.", "Nothing changed. You can close this page."),
        "failed": ("That did not work.", "Go back to Viventium AI and press Connect once more.")}


class _Answer(BaseHTTPRequestHandler):
    timeout = 10
    protocol_version = "HTTP/1.0"

    def log_message(self, *_):
        pass  # (the address holds the code)

    def do_GET(self):
        asked, back = urllib.parse.urlsplit(self.path), self.server.back
        if not secrets.compare_digest(asked.path.encode(), back.path.encode()):
            return self._page(404, "", "")
        how = back.came(dict(urllib.parse.parse_qsl(asked.query)).get("code", ""))
        first, then = SAYS[how]
        if how == "connected" and not back.credit:
            then = ('It has no credit yet. <a href="https://openrouter.ai/settings/credits">Add credit</a>, '
                    "then go back to Viventium AI.")
        self._page(200, first, then)
        back.ended.set()

    def _page(self, status: int, first: str, then: str):
        page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Viventium AI</title>"
                "<style>:root{color-scheme:light dark}body{font:17px/1.5 -apple-system,sans-serif;display:grid;place-content:center;"
                "min-height:90vh;margin:0 24px;text-align:center}h1{font-size:22px;font-weight:600;margin:0 0 6px}p{margin:0;opacity:.75}"
                f"</style><h1>{first}</h1><p>{then}</p>").encode()
        self.send_response(status)
        for name, value in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(page))), ("Cache-Control", "no-store"),
                            ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(page)


class _Door(HTTPServer):
    allow_reuse_address = False

    def __init__(self, address: str, port: int, back: _Back):
        self.address_family = socket.AF_INET6 if ":" in address else socket.AF_INET
        self.back = back
        super().__init__((address, port), _Answer)

    def server_bind(self):
        socket.socket.bind(self.socket, self.server_address)  # (HTTPServer's own asks for this Mac's name on the network)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = "localhost", self.server_address[1]

    def handle_error(self, *_):
        pass  # (never what was asked, in a log)


def _doors(back: _Back) -> list[_Door]:
    """This Mac's own door, by both addresses a browser may take "localhost" for."""
    for _ in range(20):
        first = _Door("127.0.0.1", 0, back)
        try:
            return [first, _Door("::1", first.server_port, back)]
        except OSError:
            if not socket.has_ipv6 or not _six():
                return [first]
            first.server_close()
    raise OSError("No free door on this Mac")


def _six() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as one:
            one.bind(("::1", 0))
        return True
    except OSError:
        return False


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["connect"]:
        sys.exit(0 if connect(*sys.argv[2:3]) else 1)
    look()
    ask_voices()
