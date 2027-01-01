"""The adapter between her settings and what really runs on this Mac: vx, the Keychain, each Worker harness's
own sign-in, and her own state. Nothing here knows what a choice means (settings/catalog.py) or where it is
kept (settings/store.py); it only looks, checks and starts.

A saved change that needs her restarted never interrupts you: it waits until your choices have settled, until
no call is live and until no background job is running, and only then restarts her (./vx restart, which checks
first that the new setup can start).

When something does not work, the page is told in plain words what did not change and what to do, if anything; never
a path, a command or a program's own output. That technical line goes to her settings log (logs/settings.log).

vx is the one at the settings root: this checkout's, a test's stand-in, or the test bench's own entry
(tools/bench/bench.py writes it), which restarts only the bench's parts and never this Mac's own (VX_SETTINGS_BENCH).
"""
import concurrent.futures
import contextlib
import fcntl
import hashlib
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from xml.parsers.expat import ExpatError

from core import facts
from core.paths import data

from core.harness_status import Connection, connection
from settings import catalog, install, store
from settings.store import ROOT, clean_env, private_open, private_write, read, write

OFFLINE = os.environ.get("VX_SETTINGS_OFFLINE") == "1"  # tests: no Keychain, no network, no harness CLIs
# The test bench's page (tools/bench/bench.py): the menu bar, starting with this Mac and the app are this Mac's own and
# the installed app's; the bench never changes them, and says so.
BENCH = os.environ.get("VX_SETTINGS_BENCH") == "1"
LOGS = data("logs", ROOT)
CODE = Path(__file__).resolve().parents[1]  # (this checkout's code: her state is read from here, whatever the settings root)
CALL_ON = 75  # vx restart's exit while a call is live: nothing was stopped (vx restart, call_on)
SETTLE = float(os.environ.get("VX_SETTINGS_SETTLE", "4"))  # s: choices made in a row are applied together
PROGRAM_WAIT = 180  # s: the longest her restart waits for the program a sign-in here brings (own_sign_in_done)


def vx(*args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    """One call to the vx at the settings root. Never raises: a vx that cannot be run, or that does not finish in time,
    comes back as a failed run whose own words say why (for her settings log, never for the page)."""
    env = clean_env()
    try:
        return subprocess.run(["/bin/bash", str(ROOT / "vx"), *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        said = "\n".join(x.decode(errors="replace") if isinstance(x, bytes) else x for x in (e.stdout, e.stderr) if x)
        return subprocess.CompletedProcess(e.cmd, 124, said, f"no answer in {timeout} s")
    except OSError as e:
        return subprocess.CompletedProcess(["vx", *args], 127, "", str(e))


def logged(what: str, detail: str) -> None:
    """The technical side of something that did not work (a program's own words, an exit code, a path), kept in her
    settings log for whoever looks into it. The page is told only, in plain words, what did not change."""
    lines = " | ".join(line.strip() for line in str(detail).splitlines() if line.strip())
    try:
        with private_open(LOGS / "settings.log", "a") as log:
            log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {what}: {lines[-4000:] or 'no words'}\n")
    except OSError:
        pass


def ran(what: str, done: subprocess.CompletedProcess) -> bool:
    """Whether a vx call worked; when it did not, its own words go to her settings log."""
    if done.returncode == 0:
        return True
    logged(what, f"exit {done.returncode}\n{done.stdout or ''}\n{done.stderr or ''}")
    return False


def alive(pid_file: Path) -> bool:
    try:
        os.kill(int(pid_file.read_text().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


def profile_now() -> str:
    return read(LOGS / "profile").strip() or "local"


# -- One look: what the page shows, asked once (service.show) --
# Each slow question (a Keychain item, a sign-in, a vx line) is asked once per look, side by side in a few threads, and
# its answer used wherever the page needs it. Outside a look (a check before a change, the menu bar, first run) every
# question is asked afresh, as before. A look also keeps which of her files it read (watched()): the page's server
# answers from its last look until one of them changes (call/ui/app/api/settings/route.ts).

_look: dict | None = None
_look_lock = threading.Lock()
_read: dict[str, tuple[bool, os.stat_result | None]] | None = None  # (read or only asked about, first observation)
_stat = os.stat  # (the original, before look() starts tracking stat calls)
_hooked = False


def _asked_of(path, read: bool, seen: os.stat_result | None = None) -> None:
    if _read is None or path is None or isinstance(path, int):
        return
    try:
        where = os.path.abspath(os.fsdecode(path))
    except (TypeError, ValueError):
        return
    # Keep the version at first access. A later stat could pair old contents with a newer file's timestamp.
    if read and where not in _read:
        try:
            seen = _stat(where)
        except OSError:
            pass
    was_read, first = _read.setdefault(where, (read, seen))
    if read and not was_read:  # (a directory first checked for existence, then listed)
        _read[where] = (True, first)


def _opened(event: str, args: tuple) -> None:
    if _look is None or not args:
        return
    if event in ("os.listdir", "os.scandir"):  # (a folder whose files it went through: one appearing there is seen)
        _asked_of(args[0], True)
        return
    if event != "open":
        return
    mode, flags = (args[1] if len(args) > 1 else None), (args[2] if len(args) > 2 else 0)
    if (mode and any(c in str(mode) for c in "wax+")) or (mode is None and flags & (os.O_WRONLY | os.O_RDWR)):
        return  # (written, not read)
    _asked_of(args[0], True)


@contextlib.contextmanager
def look():
    """One look: slow answers asked once; the files it reads, the ones it only asks about (there or not: os.stat, as
    exists() does) and the folders it goes through, kept (watched())."""
    global _look, _read, _hooked
    if not _hooked:  # (an audit hook stays for the process: it does nothing outside a look)
        sys.addaudithook(_opened)
        _hooked = True
    _look, _read = {}, {}
    real = os.stat

    def asked_about(path, *args, **kwargs):
        try:
            seen = real(path, *args, **kwargs)
        except OSError:
            _asked_of(path, False)
            raise
        _asked_of(path, False, seen)
        return seen

    os.stat = asked_about  # (Python's own imports use posix.stat, never this)
    try:
        yield
    finally:
        os.stat = real
        _look = None


def asked(key, question):
    """question()'s answer, once per look (two parts asking the same thing at once wait for the one answer); outside a
    look, asked now."""
    with _look_lock:  # (never waited on while held: an answer being asked may ask another)
        mine = _look is not None and key not in _look
        future = None if _look is None else _look.setdefault(key, concurrent.futures.Future())
    if future is None:
        return question()
    if not mine:
        return future.result()
    try:
        future.set_result(question())
    except BaseException as e:
        future.set_exception(e)
    return future.result()


def side_by_side(*questions):
    """Each question's answer, asked at the same time (a few threads); in order."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(questions))) as pool:
        return [f.result() for f in [pool.submit(q) for q in questions]]


def watched() -> dict:
    """What the last look read, asked about, or went through, each with its change time then (ns, as text; "-1": not
    there; "dir": a folder it only asked is there, whatever is written inside it, which her running parts do all the
    time). When none of them has changed, nothing it showed from them has. Her code and Python's own are left out. What
    no file tells (the Keychain, a sign-in, an xPerfect account, a process ending) is looked at again by time and, while
    something is under way, every two seconds (the page)."""
    code = (Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), Path("/System"), Path("/usr"), Path("/dev"))
    temp = (Path(tempfile.gettempdir()), Path(tempfile.gettempdir()).resolve())
    from core.updates import notice_path
    # The updater keeps its notice beside the installation so it survives a switch of releases.
    roots = [ROOT, data("logs", ROOT), data("state", ROOT), data("profiles", ROOT), notice_path(ROOT)]
    out = {}
    for name, (read, seen) in sorted((_read or {}).items()):
        path = Path(name)
        if path.suffix in (".py", ".pyc", ".so", ".pth", ".dylib") or any(path.is_relative_to(c) for c in code):
            continue
        if not any(path.is_relative_to(r) for r in roots) and any(path.is_relative_to(t) for t in temp):
            continue  # (a passing folder of a look's own, cleared once read; her own root may be in there, as a test's)
        if seen is None:
            out[name] = "-1"
            continue
        out[name] = "dir" if not read and stat.S_ISDIR(seen.st_mode) else str(seen.st_mtime_ns)
    return out


# -- What this Mac has: keys (by name only), sign-ins, local models --

def key_item(name: str, env: dict) -> str:
    """The Keychain item a key lives in, as vx names it (NAME_ITEM in a private profile file overrides)."""
    provider = name.removesuffix("_API_KEY").lower()
    return env.get(f"{name}_ITEM") or f"viventium/{'x_ai' if provider == 'xai' else provider}_api_key"


XP_API = "http://127.0.0.1:8866"  # the xPerfect her online Workers run on (brain/state-cloud; vx xp_ports)


# An added account's sign-in that Light started ends by itself if it is not finished in this time: it never runs on
# without end, holding its own sign-in open for a browser nobody is at. Then the page offers to sign in again.
SIGN_IN_WAIT = float(os.environ.get("VX_SIGN_IN_WAIT") or 600)


@contextlib.contextmanager
def locked(name: str, *, wait: float = True):
    """One at a time across every process of hers that changes this (each page click is a process of its own). A
    caller that must not wait (wait=False), or only so many seconds, gets None when another holds it, and checks for it."""
    with private_open(LOGS / f"{name}.lock", "a") as handle:
        until = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | (0 if wait is True else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    yield None
                    return
                time.sleep(0.05)
        try:
            yield handle
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def saving():
    """One Settings save at a time, from its look to its answer (a second quick click reads
    what the first one kept, so two changes never cross. The quiet time before a switch-over counts from the end of the
    last save (the lock file's time)."""
    with locked("settings-save") as handle:
        try:
            yield
        finally:
            os.utime(handle.fileno(), None)


def _sign_in_stamp(account_id: str) -> Path:
    return LOGS / "sign-ins" / f"{account_id}.json"


def bound_sign_in(account_id: str) -> None:
    """The sign-in of an added account, just started here, ends by itself: a small helper of its own (python -m
    settings end-sign-in) waits SIGN_IN_WAIT, then asks xPerfect whether that sign-in still runs and, if it does, ends
    it through xPerfect's own route. A newer start of the same account's sign-in replaces this one's stamp, so this
    helper never ends that newer one."""
    started = f"{time.time():.3f}"
    private_write(_sign_in_stamp(account_id), json.dumps({"started": started}))
    names = ("VX_STATE", "VX_LOGS", "VX_SETTINGS_ROOT", "VX_SETTINGS_OFFLINE", "VX_SETTINGS_BENCH", "XPERFECT_STATE",
             "XPERFECT_API", "PYTHONPATH")
    env = {**clean_env(), **{k: os.environ[k] for k in names if os.environ.get(k)}}
    subprocess.Popen([sys.executable, "-m", "settings", "end-sign-in", account_id, started, f"{SIGN_IN_WAIT:g}"], cwd=CODE,
                     env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def end_sign_in(account_id: str, started: str, wait: float) -> None:
    """The helper bound_sign_in starts: after `wait`, the sign-in it was started for, if it still runs, is ended."""
    time.sleep(max(0.0, wait))
    try:
        if json.loads(_sign_in_stamp(account_id).read_text()).get("started") != started:
            return  # (a newer start of it since: that one has its own helper)
    except (OSError, ValueError):
        return
    try:
        if xperfect("GET", f"/v1/provider-accounts/{account_id}/setup").get("status") == "connecting":
            xperfect("POST", f"/v1/provider-accounts/{account_id}/setup/cancel")
            logged("ending an unfinished sign-in", f"{account_id}: not finished in {wait:g} s; ended, to be signed in again")
    except RuntimeError as e:
        logged("ending an unfinished sign-in", f"{account_id}: {type(e).__name__}: {e}")
    with contextlib.suppress(OSError):
        _sign_in_stamp(account_id).unlink()


class XPerfectError(RuntimeError):
    """Keep the HTTP status separate from the service's own description."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


def xperfect(method: str, path: str, body: dict | None = None, timeout: float = 15) -> dict:
    """One call to the xPerfect her online Workers run on, whose Connections keep the accounts you add on this
    page: each its own sign-in, in its own home, apart from this Mac's own (which nothing here changes). Raises
    RuntimeError in xPerfect's own words when it refuses, or when it is not answering."""
    if OFFLINE:
        return _xperfect_stand_in(method, path, body)
    import urllib.error
    try:
        state = Path(os.environ["XPERFECT_STATE"]) if BENCH else data("brain/state-cloud", ROOT)
        api = os.environ["XPERFECT_API"] if BENCH else XP_API
        token = json.loads((state / "secrets.json").read_text())["api_token"]
        request = urllib.request.Request(api + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                         headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        try:
            detail = str(json.loads(detail).get("detail", detail))
        except (ValueError, AttributeError):
            pass
        raise XPerfectError(e.code, detail) from None
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        raise RuntimeError("Her Workers' xPerfect is not answering.") from None


def _xperfect_stand_in(method: str, path: str, body: dict | None) -> dict:
    """Tests: xPerfect's Connections as a file (logs/xp-accounts.json); a test marks an account ready itself."""
    kept = LOGS / "xp-accounts.json"
    items = json.loads(kept.read_text()) if kept.exists() else []
    parts = path.strip("/").split("/")  # v1 provider-accounts [id [setup [input]]]
    out: dict = {}
    if parts[:2] != ["v1", "provider-accounts"]:
        raise RuntimeError("not in the stand-in")
    if len(parts) == 2 and method == "GET":
        return {"items": items}
    if parts[2:] == ["reported-limits"] and method == "GET":  # (tests: logs/xp-reported.json)
        said = LOGS / "xp-reported.json"
        reports = json.loads(said.read_text()) if said.exists() else {"this_mac": {}, "accounts": {}}
        if isinstance(reports, dict) and isinstance(reports.get("http_status"), int):
            raise XPerfectError(reports["http_status"], "Usage reports unavailable")
        return reports
    if len(parts) == 2 and method == "POST":
        out = {"account_id": f"acct_{len(items) + 1}", "provider": body["provider"], "label": body["label"],
               "auth_method": body["auth_method"], "status": "disconnected", "created_at": f"2026-11-13T00:00:{len(items):02d}"}
        items.append(out)
    else:
        found = next((a for a in items if a["account_id"] == parts[2]), None)
        if found is None:
            raise RuntimeError("Provider account not found for this user")
        if len(parts) == 3 and method == "DELETE":
            if found["status"] not in ("disconnected",):
                raise RuntimeError("Disconnect the provider account before forgetting it")
            items.remove(found)
        elif parts[3:] == ["disconnect"]:
            found["status"] = "disconnected"
        elif parts[3:] == ["setup", "cancel"]:
            if found["status"] != "connecting":
                raise RuntimeError("Provider account setup is not running")
            found["status"] = "action_required"  # (as xPerfect: a cancelled sign-in needs one again)
        elif parts[3:] == ["setup"] and method == "POST":
            found["status"] = "connecting"
            found.pop("ended", None)
            out = {"status": "connecting", "setup_url": "https://example.test/sign-in", "setup_code": "", "input_required": False}
        elif parts[3:] == ["setup"] and method == "GET":
            # As xPerfect: while a sign-in runs, where to finish it; once none runs (a test marks it "ended"), a
            # check of that home, which says "complete" whether or not it signed in.
            if found["status"] == "connecting" and not found.get("ended"):
                out = {"status": "connecting", "complete": False, "setup_url": "https://example.test/sign-in",
                       "setup_code": "", "input_required": False}
            else:
                # (a test marks one a run marked to sign in again as still signed in at home: "signed")
                found["status"] = "ready" if found["status"] == "ready" or found.pop("signed", False) else "action_required"
                found.pop("ended", None)
                out = {"status": found["status"], "complete": True}
        elif parts[3:] == ["setup", "input"]:
            found["input"] = "given"
    private_write(kept, json.dumps(items))
    return out


def has_key(name: str, env: dict) -> bool:
    """Whether Light has this key to use: in the Keychain (or the environment), and not one you turned off."""
    if name in env.get("KEYS_OFF", "").split() or (name == "OPENAI_API_KEY" and own_is_off(name)):
        return False
    return key_kept(name, env)


def key_kept(name: str, env: dict) -> bool:
    """Whether the key is in this Mac's Keychain (or the environment), whether or not Light uses it."""
    if OFFLINE or BENCH:
        return name in os.environ.get("VX_SETTINGS_KEYS", "").split()
    item = key_item(name, env)
    return bool(os.environ.get(name)) or asked(("keychain", item), lambda: subprocess.run(
        ["security", "find-generic-password", "-s", item], capture_output=True).returncode == 0)


def add_key(name: str, value: str, env: dict) -> str:
    """Keep a key in this Mac's Keychain. It is never written to a file, a log or a process list, and never
    comes back out through the page. Returns "" or why not, in plain words."""
    if name not in catalog.KEY_NAMES:
        return "That key is not one Viventium AI uses."
    if not re.fullmatch(r"[A-Za-z0-9._\-]{16,300}", value or ""):
        return "That does not look like a key."
    if OFFLINE:
        return ""
    command = f'add-generic-password -U -s "{key_item(name, env)}" -a viventium-light -w "{value}"\n'
    done = subprocess.run(["security", "-i"], input=command, capture_output=True, text=True, timeout=20)
    return "" if done.returncode == 0 and not done.stderr.strip() and key_kept(name, env) else "The Keychain did not take it."


def first_run_key(value: str, env: dict, name: str = "OPENAI_API_KEY", plan: str = "") -> str:
    """Save and turn on the key the person chose in the first-run window. plan: the subscription that is on there already and
    can answer: the key is added beside it (setup_mind's note, the plan first, the typed key under it)."""
    try:
        if why := add_key(name, value, env):
            return why
    except (OSError, subprocess.TimeoutExpired):
        return "The Keychain did not take it."
    try:
        profile = env.get("PROFILE") or "local"
        base, machine, own = store.files(profile)
        for path, sources in ((machine, (base, machine)), (own, (base, machine, own))):
            off = store.shell_values([store.read(f) for f in sources], ["KEYS_OFF"]).get("KEYS_OFF", "").split()
            if name in off:
                block = store.split(store.read(path))[1]
                block["KEYS_OFF"] = " ".join(key for key in off if key != name)
                store.save_block(path, block)
        own_off(name, False)
        # (its name: setup takes no other saved key in its place, setup_mind)
        store.write(LOGS / ".first-key", f"{plan}\n{name}" if plan in catalog.SIGN_INS or plan in catalog.OWN_SIGN_INS else name)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "The key was saved. Viventium AI could not turn it on. Try again."
    return ""


def _sign_ins() -> Path:
    return LOGS / "settings-signins.json"


def _signing() -> Path:
    return LOGS / "settings-signing-in.json"  # (a harness's own sign-in started here: {name: when})


LOGIN_FOR = 900.0  # s a harness's own login may wait for the person in their browser (worker_sign_in_done)
SIGNING_FOR = 300.0  # s such a sign-in is looked at afresh at every look, until it is signed in
PATIENT = 20  # s a sign-in's own program, or the Keychain, may take where nobody waits at a page for its answer
_cache_lock = threading.Lock()  # (one look asks two sign-ins at once; each keeps its answer in the same file)


def _kept(path: Path) -> dict:
    try:
        known = json.loads(path.read_text())
        return known if isinstance(known, dict) else {}
    except (OSError, ValueError):
        return {}


def signing_in(name: str) -> bool:
    """Whether a harness's own sign-in was started from the page in the last SIGNING_FOR seconds and is not signed in yet
    (the page looks every two seconds meanwhile, and asks the harness itself each time)."""
    if OFFLINE or BENCH:
        return False
    return time.time() - float(_kept(_signing()).get(name) or 0) < SIGNING_FOR


def recheck(plan: str) -> None:
    """A sign-in, sign-out or account change of this subscription made here: what was last found of it (signed in, who)
    is asked again at the next look, never kept for the rest of its minute. (That their own settings name a key is no
    sign-in: it stays known, so the next look asks once, not twice.)"""
    with _cache_lock:
        for path, mine in ((_sign_ins(), lambda k: k == plan), (_identities(), lambda k: k.startswith(f"{plan}:"))):
            known = _kept(path)
            if any(mine(k) for k in known):
                with contextlib.suppress(OSError):
                    private_write(path, json.dumps({k: {**v, "t": 0} if mine(k) else v for k, v in known.items()
                                                    if not mine(k) or v.get("chat") is False}))


def signed_in(name: str, *, setup: bool = False, patient: bool = False) -> bool:
    """Whether a Worker harness is signed in, asked of its own CLI (remembered for a minute: the page asks often; asked
    afresh while a sign-in started here is under way). A harness whose CLI has no sign-in status to tell (Grok Build:
    core/harness_status) is never asked: its answer could only be no (before, `grok models` went to xAI at every look).
    `patient`: a look that gave no answer in time is taken again, with PATIENT seconds."""
    if OFFLINE or BENCH:
        return name in os.environ.get("VX_SETTINGS_SIGNED_IN", "").split()
    if connection(name, 0) != Connection.CONNECTED:
        return False
    return asked(("signed_in", name, setup, patient), lambda: _signed_in(name, setup=setup, patient=patient))


def known_out(name: str) -> bool:
    """Whether a look at this Worker program's sign-in in the last hour found it signed out, read without asking it again.
    One never looked at, that gave no answer, or looked at longer ago is not known to be out: it may have been signed in
    since, in the Terminal, and only Settings and setup look."""
    with _cache_lock:
        last = _kept(_sign_ins()).get(name)
    return (isinstance(last, dict) and last.get("ok") is False and not last.get("unavailable")
            and 0 <= time.time() - last.get("t", 0) < 3600)


def seen_in(name: str) -> bool:
    """Whether the last look at this Worker program that gave an answer found it signed in, however long ago (_signed_in
    keeps it over one that gave none), read without asking it again."""
    with _cache_lock:
        last = _kept(_sign_ins()).get(name)
    return isinstance(last, dict) and last.get("ok") is True


def _tool_says(tool: str, args: list, env: dict, *, timeout: int = 20) -> subprocess.CompletedProcess:
    """A harness CLI's own answer, run once per look for the same question (`claude auth status` tells both whether it is
    signed in and who: asked once). Raises as subprocess.run does. (Per sign-in: an added Claude account has this Mac's own
    HOME and is told apart by its folder.)"""
    def ran() -> subprocess.CompletedProcess:
        began = time.time()
        done = subprocess.run([tool, *args], capture_output=True, text=True, timeout=timeout, env=env, cwd=ROOT)
        done.began = began  # (when its answer was asked: the newest finding wins, core/accounts found_in)
        return done
    return asked(("tool", tool, *args, env.get("HOME", ""), env.get("CLAUDE_CONFIG_DIR", "")), ran)


def _signed_in(name: str, *, setup: bool = False, patient: bool = False) -> bool:
    spec = catalog.SIGN_INS[name]
    with _cache_lock:
        pressed = _kept(_signing()).get(name)
        waiting = not (OFFLINE or BENCH) and time.time() - float(pressed or 0) < SIGNING_FOR
        known = _kept(_sign_ins())
    # The setup window looks every two seconds: a sign-in made in another app must not wait a minute, and a slow tool
    # must not hold up finding another account (its rows are asked side by side: service.setup_accounts). Nor must a
    # "signed out" its program said itself: she could answer on it again while the line under her reply still said "Needs
    # setup". One that gave no answer (slow), or is not installed, keeps its minute.
    last = known.get(name) or {}
    said_out = last and not last.get("ok") and not last.get("unavailable") and install.tool_path(name)
    max_age = 4 if setup or said_out else 60
    # A working Claude Code command can use a key. First chat requires the
    # same subscription as core.helpers._claude_signed_in, even on a cache hit.
    chat = setup and name == "claude"
    again = patient and last.get("unavailable") or last.get("absent") and said_out  # (its program came since: nobody was asked)
    if not waiting and not again and name in known and 0 <= time.time() - known[name]["t"] < max_age:
        row = known[name]
        if chat and row["ok"] and "chat" in row:
            return row["chat"] is True
        if not chat or not row["ok"] or row.get("unavailable"):
            return row["ok"]
    # (her chat's part of the last answer stands until this look has one; None: never told. For a minute after its program
    # named a key of theirs, a look asks only whether a plan is there beside it: one start, not two, every four seconds)
    eligible, key = last.get("chat"), last.get("key", 0)
    keyed = chat and 0 <= time.time() - key < 60
    ok, plan, unavailable, began = False, "", False, None
    if tool := install.tool_path(name):
        try:
            # (one that gave setup no answer in 4 s, on a slow or busy Mac, is waited for the next time as in every other look;
            # what an earlier day's look found of it says nothing about now)
            slow = last.get("unavailable") and 0 <= time.time() - last.get("t", 0) < 300
            wait = 4 if setup and not slow and not patient else PATIENT
            if keyed:
                ok, plan = True, last.get("plan", "")
            else:
                done = _tool_says(tool, spec["check"][1:], clean_env(), timeout=wait)
                status = connection(name, done.returncode)
                ok, unavailable = status == Connection.CONNECTED, status == Connection.UNAVAILABLE
                plan = _plan_said(name, done.stdout) if ok else ""
                began = getattr(done, "began", None)
                if chat and ok:
                    keyed = not _on_claude_plan(done.stdout)
                    eligible, key = not keyed or eligible is True, time.time()
            if keyed:  # (settings of theirs name a key or another provider for their own use of it: her chat reads none,
                alone = _tool_says(tool, ["--setting-sources", "", *spec["check"][1:]], clean_env(), timeout=wait)  # brain/fastmind)
                status = connection(name, alone.returncode)
                on_plan = _on_claude_plan(alone.stdout)
                if status == Connection.UNAVAILABLE or on_plan is None:
                    unavailable = True
                elif eligible := status == Connection.CONNECTED and on_plan:
                    plan, began = _plan_said(name, alone.stdout), getattr(alone, "began", None)
        except (OSError, subprocess.TimeoutExpired):
            unavailable = True
    if ok and not unavailable:  # (its program said signed in: an older "sign in" mark on this Mac's own no longer holds,
        from core import accounts as found  # so a job waiting for it starts, as signing in again on its row promises)
        with contextlib.suppress(OSError, ValueError):
            found.found_in(f"plan:{name}", began)
            if waiting:  # (a sign-in started on its row and now signed in: a new sign-in, so its refusal or limit no
                found.up(f"plan:{name}", seen=began)  # longer holds; tried among the first again, as an added account's)
                found.program_again(next((h for h, plan in found.PLANS.items() if plan == name), ""))
    if unavailable and name in known:  # (no answer this time: the last one stands, only not fresh; readers that trust a
        ok, plan = known[name]["ok"], known[name].get("plan", "")  # minute never read a slow tool as signed out)
    with _cache_lock, locked("settings-signing-in"):
        known = _kept(_sign_ins())
        known[name] = {"ok": ok, "t": time.time(), **({"plan": plan} if plan else {})}
        if unavailable:
            known[name]["unavailable"] = True
        elif not tool:
            known[name]["absent"] = True
        if chat and ok and eligible is not None:
            known[name].update({"chat": True} if eligible else {"chat": False, "key": key})
        private_write(_sign_ins(), json.dumps(known))
        stamps = _kept(_signing())  # (as it is now: one pressed while this look ran is under way, and this look says nothing of it)
        begun = float(stamps.get(name) or 0)
        if begun > 0 and stamps[name] == pressed and (ok and waiting or not unavailable and time.time() - begun >= SIGNING_FOR):  # (signed in, or its time is over)
            if name == "claude":  # (its login may still be open in the browser: signed in already, or approved late. Only
                stamps[name] = -begun  # Cancel, a newer press or its own time ends it: claude_sign_in)
            else:
                del stamps[name]
            private_write(_signing(), json.dumps(stamps))
            if ok and waiting and not unavailable and os.environ.get("VX_RUNTIME") == "live":
                from core import doctor
                with contextlib.suppress(OSError):
                    doctor.retry_check({"claude": "claude-code", "codex": "codex-cli", "grok": "grok_mind"}.get(name, ""), new=True)
            if not unavailable:
                facts.fact("signin", who=name, by="settings", how="connected" if ok else "not_connected", s=round(time.time() - begun, 1))
    return ok and (not chat or eligible is not False)


def _on_claude_plan(said: str) -> bool | None:
    """Whether Claude Code's own answer names a plan's sign-in. None when it gave no readable status."""
    try:
        auth = json.loads(said)
    except (TypeError, ValueError):
        return None
    if not isinstance(auth, dict) or not isinstance(auth.get("loggedIn"), bool):
        return None
    return auth["loggedIn"] and auth.get("authMethod") == "claude.ai"


def sign_in_unavailable(name: str) -> bool:
    """The last check could not tell whether this tool is signed in (it did not answer in time, or cannot say)."""
    with _cache_lock:  # A concurrent worker check writes the same cache.
        return not (OFFLINE or BENCH) and _kept(_sign_ins()).get(name, {}).get("unavailable") is True


def _plan_said(name: str, said: str) -> str:
    """The plan in a sign-in check's own answer, in the tool's own word ("max"): Claude Code's `claude auth status` says
    it (`subscriptionType`). Codex's `codex login status` does not, so its row keeps saying Subscription."""
    if name != "claude":
        return ""
    try:
        plan = json.loads(said or "").get("subscriptionType")
    except (ValueError, AttributeError):
        return ""
    return plan.strip().lower() if isinstance(plan, str) else ""


def plan_of(name: str) -> str:
    """The plan of this Mac's own sign-in ("max"), as its sign-in check last said it (kept beside whether it is signed
    in); "" when not known. Read only: it never runs a tool or starts a process."""
    if OFFLINE or BENCH:  # (tests say what the check answered, in a file of theirs)
        return _plan_said(name, json.dumps(_kept(LOGS / "tool-answers.json").get(name, {}).get("auth_status") or {}))
    return str(_kept(_sign_ins()).get(name, {}).get("plan") or "")


# -- How much is left: only what each harness itself reported while it ran a Worker job, kept by xPerfect from that
# job's own records (settings/limits.py). Nothing is asked of any tool and nothing runs for it, so no sign-in is read
# or renewed, the default or an added one.

def reported_limits() -> dict:
    """{"this_mac": {harness: ...}, "accounts": {account_id: ...}, "status": ...}: what each harness last reported while
    it ran a job, on this Mac's own sign-in and on each account you added, read once per look. Its status tells an empty
    report ("available") from an older xPerfect without the route ("unsupported"), one that did not answer
    ("unavailable") and a broken part ("partial"), so the page never shows no report as zero left. Only
    for the Settings page: never on her reply path."""
    return asked("reported-limits", _read_reported_limits)


def _read_reported_limits() -> dict:
    reports = {"this_mac": {}, "accounts": {}, "status": "unavailable"}
    try:
        found = xperfect("GET", "/v1/provider-accounts/reported-limits", timeout=1.0)
    except XPerfectError as exc:
        return {**reports, "status": "unsupported"} if exc.status in (404, 405) else reports
    except (RuntimeError, ValueError, OSError):
        return reports
    if not isinstance(found, dict):
        return reports
    partial = False
    for part in ("this_mac", "accounts"):
        group = found.get(part)
        if not isinstance(group, dict):
            partial = True
            continue
        reports[part] = {str(k): v for k, v in group.items() if isinstance(v, dict)}
        partial |= len(reports[part]) != len(group)
    if not partial:
        reports["status"] = "available"
    elif reports["this_mac"] or reports["accounts"]:
        reports["status"] = "partial"
    return reports


def signed_in_as(name: str, account_id: str = "") -> str:
    """Who a subscription sign-in is, as a short hash of the person and their workspace: this Mac's own sign-in, or an
    account you added in xPerfect (its own home). Two sign-ins with the same hash are one account, so the second is no
    backup: one limit stops both. Read from each tool's own record of who signed in (Codex: its sign-in's identity token;
    Claude Code: `claude auth status`, which changes nothing); "" when it cannot be told (Grok, or not signed in).
    Remembered for a minute: the page asks often."""
    return identity(name, account_id)["who"]


def email_of(name: str, account_id: str = "") -> str:
    """The address a subscription sign-in is signed in with, for the Accounts page to name it by ("" when it cannot be told:
    Grok, or not signed in). The same answer signed_in_as reads, and for an added Claude account its own config file
    (<its folder>/.claude.json): no process, no Keychain. Shown on the page only: never in a log, a receipt or a message."""
    return identity(name, account_id)["email"]


def identity(name: str, account_id: str = "") -> dict:
    """{"who", "email"} of a sign-in, asked once per look and kept for a minute in her state (0600; never in her logs)."""
    key = f"{name}:{account_id or 'own'}"
    if OFFLINE or BENCH:  # (tests say who each sign-in is, in a file; its address in one of her state, or its own config)
        try:
            who = str(json.loads((LOGS / "xp-identities.json").read_text()).get(key, ""))
        except (OSError, ValueError):
            who = ""
        home = account_home(account_id) if account_id else None
        email = _claude_email(home) if name == "claude" and home else str(_kept(_emails_said()).get(key, ""))
        return {"who": who, "email": email}
    return asked(("who", key), lambda: _identity(name, account_id, key))


def _identities() -> Path:
    return store.state_file().with_name("settings-identities.json")


def _emails_said() -> Path:  # (tests: the address each sign-in's own tool would say)
    return store.state_file().with_name("xp-emails.json")


def _identity(name: str, account_id: str, key: str) -> dict:
    cache = _identities()
    known = _kept(cache)
    # The window reads the opening sign-in before the active setup check.
    if not account_id and key in known:
        opened = float(os.environ.get("VX_SETUP_OPENED") or 0)
        for marker in ("mind-answer", ".first-conversation-pending"):
            with contextlib.suppress(FileNotFoundError):
                if known[key]["t"] <= max(opened, (LOGS / marker).stat().st_mtime):
                    del known[key]
                    break
    if key in known and time.time() - known[key]["t"] < 60 and (known[key].get("who") or key != "codex:own"):
        # (Codex's own is a file read at no cost: one signed in this minute is named at once)
        return {"who": str(known[key].get("who") or ""), "email": str(known[key].get("email") or "")}
    home = account_home(account_id) if account_id else None
    who, email = ("", "") if account_id and home is None else _who(name, home)
    with _cache_lock:
        known = _kept(cache)
        known[key] = {"who": who, "email": email, "t": time.time()}
        private_write(cache, json.dumps(known))
    return {"who": who, "email": email}


def keep_brought(name: str, account_id: str, found: set, complete: bool) -> None:
    """What an account itself brings to jobs (its connections, by name), as its program just told a job, and whose it is."""
    who, names = signed_in_as(name, account_id), found if complete else found | set(brought(name, account_id))
    file = store.state_file().with_name("settings-brought.json")
    with _cache_lock:
        private_write(file, json.dumps({**_kept(file), f"{name}:{account_id}": {"who": who, "names": sorted(names, key=str.casefold)}}))


def brought(name: str, account_id: str) -> list[str]:
    """Those names, for the page: none until a job has asked, nor once another person is signed in there."""
    row = _kept(store.state_file().with_name("settings-brought.json")).get(f"{name}:{account_id}")
    return row["names"] if row and row["who"] and row["who"] == signed_in_as(name, account_id) else []


def account_home(account_id: str) -> Path | None:
    """The home xPerfect keeps for an account you added, under its own state (data/provider_accounts/<tenant>/<owner>/
    <id>); None when there is none."""
    if not account_id:
        return None
    found = next(iter(sorted((data("brain/state-cloud", ROOT) / "data" / "provider_accounts").glob(f"*/*/{account_id}"))), None)
    return found.resolve() if found else None  # (xPerfect names it resolved: its Keychain item is named by this exact path)


def _claude_email(home: Path) -> str:
    """The address an added Claude account signed in with, as Claude Code keeps it in its own config (oauthAccount)."""
    try:
        said = (json.loads((home / "claude" / ".claude.json").read_text()).get("oauthAccount") or {}).get("emailAddress")
    except (OSError, ValueError, AttributeError):
        return ""
    return said.strip() if isinstance(said, str) else ""


def _who(name: str, home: Path | None) -> tuple[str, str]:
    """(who, email) of a sign-in: who as a short hash of the person and their workspace, and the address it says."""
    def short(*parts: str) -> str:  # ("" unless every part is known: a guess would call two accounts one)
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:12] if all(parts) else ""
    if name == "codex":
        from core import chatgpt_sign_in
        auth = home / "codex" / "auth.json" if home else chatgpt_sign_in.codex_home() / "auth.json"
        try:
            token = (json.loads(auth.read_text()).get("tokens") or {}).get("id_token") or ""
        except (OSError, ValueError, AttributeError):
            return "", ""
        claims = chatgpt_sign_in._claims(token)
        email = str(claims.get("email") or "").strip()
        return short(email.lower(), chatgpt_sign_in._account_id(claims)), email
    if name == "claude":
        email = _claude_email(home) if home else ""
        if not (tool := install.tool_path("claude")):
            return "", email
        from core.helpers import account_env
        # (an added account as a Worker runs it: this Mac's own HOME and user, so macOS finds the login keychain and
        # never asks for a missing one, and only its two folders to select it)
        env = account_env(str(home)) if home else clean_env()
        try:
            said = json.loads(_tool_says(tool, ["auth", "status"], env).stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return "", email
        if not said.get("loggedIn"):
            return "", email
        address = str(said.get("email") or "").strip()
        return short(address.lower(), str(said.get("orgId") or "")), email or address
    return "", ""


def codex_on_a_plan() -> bool:
    """Whether the sign-in Codex holds on this Mac is a ChatGPT account's, never a key's (its own "signed in" says both)."""
    return bool(_who("codex", None)[0])


def installed(name: str) -> bool:
    """Whether a provider's own sign-in tool is on this Mac at all (if not, it is one click: settings/install.py)."""
    return install.tool_ready(name)


OWN_FRESH = 10.0  # s what the Keychain said of a sign-in of Light's own is used for before it is asked again
OWN_WAIT = 1.0  # s the page lets the Keychain take to say it (never longer: it shows what it last knew, or "checking")
_own_now: dict = {}  # (asked once per page render: this process's answer)


def own_presence(name: str) -> tuple[bool, bool]:
    """Whether a sign-in Light makes itself (catalog.OWN_SIGN_INS: her mind's Grok) is kept in its Keychain item, and
    whether that is still being checked: asked once per render, at most OWN_WAIT seconds, remembered OWN_FRESH seconds
    (logs/settings-own-sign-in.json: never what it holds, only whether it is there). The Keychain that does not answer in
    time: what it last said, or not signed in yet with "checking". Settings never waits on it."""
    if name in _own_now:
        return _own_now[name]
    return asked(("own", name), lambda: _own_presence(name))


def _own_presence(name: str, wait: float = OWN_WAIT) -> tuple[bool, bool]:
    cache = LOGS / "settings-own-sign-in.json"
    try:
        known = json.loads(cache.read_text())
    except (OSError, ValueError):
        known = {}
    last = known.get(name) or {}
    from core import grok_sign_in
    # (a sign-in kept after what the Keychain last said: that answer is old, and the page
    # would offer Connect again from it)
    kept = grok_sign_in.kept_since(float(last.get("t") or 0))
    if last and not kept and time.time() - float(last.get("t") or 0) < OWN_FRESH:
        _own_now[name] = (bool(last.get("on")), False)
        return _own_now[name]
    said = grok_sign_in.presence(wait)
    if said is None:  # (no answer in time: what it last said, still being checked; just kept: kept, by its own record)
        _own_now[name] = (True, False) if kept else (bool(last.get("on")), True)
        return _own_now[name]
    known[name] = {"on": said, "t": time.time()}
    with contextlib.suppress(OSError):
        private_write(cache, json.dumps(known))
    _own_now[name] = (said, False)
    return _own_now[name]


def own_known(name: str) -> None:
    """A sign-in of Light's own just changed here (made, cancelled, turned off or on): asked again at the next render."""
    _own_now.pop(name, None)
    with contextlib.suppress(OSError, ValueError):
        known = json.loads((LOGS / "settings-own-sign-in.json").read_text())
        known.pop(name, None)
        private_write(LOGS / "settings-own-sign-in.json", json.dumps(known))


def own_signed_in(name: str) -> bool:
    """Whether a sign-in Light makes itself (catalog.OWN_SIGN_INS: her mind's Grok) is kept in its Keychain item, as
    own_presence() last learned it (never a wait of more than OWN_WAIT)."""
    if name == "chatgpt_mind" and not OFFLINE:
        return chatgpt_status()["on"]
    if OFFLINE:
        return name in os.environ.get("VX_SETTINGS_SIGNED_IN", "").split()
    return own_presence(name)[0]


def setup_off(name: str) -> bool:
    """Only setup's own switch may undo a decision made there. Preserve earlier Settings changes."""
    flag = LOGS / f"{name}.off"
    try:
        return not flag.is_symlink() and read(flag) == "setup\n"
    except (OSError, UnicodeError):
        return False


def own_off(name: str, off: bool, *, setup: bool = False) -> None:
    """The page's own switch for a sign-in of Light's own (logs/<name>.off, beside the profile marker): a call and
    Telegram read it before each request (brain/queen._turned_off), and no profile line can undo it. Off wins."""
    flag = LOGS / f"{name}.off"
    if off:
        if setup:
            write(flag, "setup\n")
        else:
            private_write(flag, "off\n")
    else:
        flag.unlink(missing_ok=True)


def own_is_off(name: str) -> bool:
    return (LOGS / f"{name}.off").exists()


def own_sign_in(name: str, *, patient: bool = False) -> dict:
    """Such a sign-in, as the page shows it: {"on"}, with "checking" while the Keychain has not said yet, "setup" ({"url",
    "code"}: where to approve it, and your one-time code) while one waits for you, or "last" (how the last one ended
    when it did not: "denied", "expired", "failed", "ended"). Never a token, and never more than OWN_WAIT of waiting
    (`patient`: PATIENT, the Keychain asked anew)."""
    if name == "chatgpt_mind":
        return chatgpt_status()
    if OFFLINE:  # (tests: a sign-in under way, and whether one is kept, are a file of theirs)
        try:
            said = json.loads((LOGS / "own-sign-in.json").read_text())
        except (OSError, ValueError):
            said = {}
        return {"on": own_signed_in(name) or bool(said.get("on")),
                **{k: said[k] for k in ("setup", "last", "checking", "name", "email") if k in said}}
    on, checking = _own_presence(name, PATIENT) if patient else own_presence(name)
    from core import grok_sign_in
    status = dict(grok_sign_in.status(on=on))
    if on and (state := _plan_state(name)):
        status["state"] = state
    return {**status, **({"checking": True} if checking else {})}


def _plan_state(name: str) -> str:
    """Use the same failure lifetime in setup and Settings. A past outage cannot block a new start."""
    from core import accounts
    from settings.service import standing

    return standing(accounts.states().get(accounts.route(name)), None, time.time())


def check_existing_plan() -> bool:
    """Ask the local CLI in a detached helper once per launch. The Settings request never waits for it."""
    flag = LOGS / "settings-chat-check"
    try:
        with locked("settings-chat-check", wait=False) as gate:
            if gate is None:
                return True
            if flag.is_symlink():
                return False
            if flag.is_file():
                stamp = flag.stat().st_mtime_ns
                age = (time.time_ns() - stamp) / 1e9
                result = read(flag)
                if result == "checking" and 0 <= age < 12:
                    return True
                # A temporary problem may be checked again. An unsupported account waits for a new start.
                latest = max((p.stat().st_mtime_ns for p in (LOGS / "agent.pid", LOGS / ".first-ready") if p.is_file()), default=0)
                if stamp >= latest and (result == "done" or 0 <= age < 60):
                    return False
            write(flag, "checking")
            try:
                env = clean_env()
                if "VX_SETTINGS_ROOT" in os.environ:
                    env["VX_SETTINGS_ROOT"] = os.environ["VX_SETTINGS_ROOT"]
                subprocess.Popen([sys.executable, "-m", "settings", "check-chat-plan"], cwd=CODE, env=env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            except OSError:
                write(flag, "retry")
                return False
            return True
    except (OSError, ValueError):
        return False


def join_soon(wanted: list[str]) -> None:
    """Have a detached helper look whether these join her Workers (service.workers_later), at most every ten minutes for the same
    ones, whatever it found: Settings never waits for it."""
    flag, said = LOGS / "settings-join", " ".join(sorted(wanted))
    with contextlib.suppress(OSError):
        with locked("settings-join", wait=False) as gate:
            if gate is None or flag.is_file() and 0 <= time.time() - flag.stat().st_mtime < 600 and read(flag) == said:
                return
            write(flag, said)
            env = {**clean_env(), **{k: os.environ[k] for k in ("VX_SETTINGS_ROOT", "VX_STATE", "XPERFECT_STATE", "XPERFECT_LOCAL_STATE") if k in os.environ}}
            subprocess.Popen([sys.executable, "-m", "settings", "workers-later"], cwd=CODE, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def chatgpt_status() -> dict:
    """ChatGPT's sign-in as the page shows it (asked once per look: the page names it in several places)."""
    return dict(asked(("chatgpt",), _chatgpt_status))


def chatgpt_instead(model: str) -> dict:
    """What ChatGPT answers with where it took this model back from the sign-in chat uses ({}: nothing, or not known)."""
    from core import chatgpt_sign_in as sign_in

    try:
        return {} if OFFLINE else sign_in.connection.instead_of(model)
    except (OSError, ValueError, sign_in.SignInError):
        return {}


def _chatgpt_status() -> dict:
    from core import chatgpt_sign_in as sign_in

    try:
        status = ({"state": "connected" if own_signed_in(sign_in.NEEDS) else "signed_out"} if OFFLINE
                  else sign_in.connection.status())
        registrations = [] if OFFLINE else sign_in.connection.registrations()
    except sign_in.KeychainShut as error:
        status, registrations = {"state": "keychain_locked", "code": error.status}, []
    except (OSError, ValueError, sign_in.SignInError):
        status, registrations = {"state": "unavailable"}, []
    health = status["state"]
    if health == "connected":
        found = _plan_state(f"signin:{sign_in.NEEDS}@{account}" if (account := status.get("account")) else sign_in.NEEDS)
        status["state"] = {"down": "unavailable", "sign_in": "sign_in", "refused": "refused"}.get(found, health)
    # Reconnect starts from the registration in use, or from a new one ("Use another account") once that one was revoked
    # or its sign-in refused: its old registration can be refused for good (sent again after a revocation,
    # the old one is refused as not a member of its workspace)
    ended = status["state"] in ("revoked", "revocation_unconfirmed", "refused") or status.get("last") in ("denied", "failed")
    return {**status, "on": health in ("connected", "limited", "refresh_unavailable", "unauthorized")
            or health == "unavailable" and bool(status.get("account")),
            "reconnect": "" if ended else status.get("account") or "",
            "privacy": "" if status.get("transport") == "codex" else catalog.CHATGPT_PRIVACY,
            "registrations": registrations}


def chatgpt_check(turning_on: bool = False) -> str:
    """Before her mind moves onto the ChatGPT plan (chosen, or its use turned on again: turning_on): its sign-in, asked by
    a refresh alone, never a model turn (core/chatgpt_sign_in Connection.check). "" when it signs in; else why nothing
    changed, in plain words. A sign-in found dead is kept as a log-in needed, as a plan turn keeps it
    (core/chatgpt_responses _auth_error), so the page asks for it; one that could not be asked (OpenAI not reached)
    changes nothing either."""
    from core import accounts, chatgpt_sign_in as sign_in

    if OFFLINE:
        return ""
    try:
        sign_in.connection.check(off_too=turning_on)
    except sign_in.Limited:
        return "ChatGPT plan limit reached. Your current chat model is unchanged."
    except sign_in.NotSignedIn as error:
        if error.state != "off":
            with contextlib.suppress(OSError):
                accounts.down(sign_in.NEEDS, accounts.failure_of(401), seen=time.time())
        return (f"{sign_in.STOP_WORDS.get(error.state, sign_in.STOP_WORDS['signed_out'])} "
                "Nothing changed: connect ChatGPT again first.")
    except (OSError, ValueError, sign_in.SignInError):
        return "ChatGPT could not be reached right now, so nothing changed. Try again in a moment."
    return ""


def connect_chatgpt(account: str | None, *, jobs: bool = False) -> str:
    from core import chatgpt_sign_in

    if OFFLINE:
        return ""
    if chatgpt_status().get("pending"):
        return "Finish signing in in your browser."
    names = ("VX_STATE", "VX_LOGS", "VX_SETTINGS_ROOT", "VX_SETTINGS_BENCH", "PYTHONPATH")
    env = {**clean_env(), **{k: os.environ[k] for k in names if os.environ.get(k)}}
    if BENCH and (path := os.environ.get("VX_SIWC_CONSENT_FILE")):
        env["VX_SIWC_CONSENT_FILE"] = path
    failed = "ChatGPT sign-in could not start."
    try:
        with contextlib.suppress(OSError):
            (LOGS / ".jobs-ready").unlink(missing_ok=True)
        command = [sys.executable, "-m", "settings", "chatgpt-connect", account or ""]
        helper = subprocess.Popen(command + (["jobs"] if jobs else []),
                                  cwd=CODE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
        for _ in range(30):
            code = helper.poll()
            if code is not None:
                return "" if code == 0 else failed
            if chatgpt_sign_in.connection.pending(opened=True):
                return ""
            time.sleep(0.05)
        if helper.poll() == 0 or chatgpt_sign_in.connection.pending():
            return ""
    except (OSError, ValueError):
        pass
    return failed


def finish_chatgpt(account: str, *, jobs: bool = False) -> bool:
    from core import accounts, chatgpt_sign_in as sign_in
    from settings import service

    ready = LOGS / ".jobs-ready"
    def approved():  # (at the approval itself: the page may be back, and ask for the next one, before the models are read)
        with contextlib.suppress(OSError):
            private_write(ready, json.dumps({"wall": time.time(), "up": time.monotonic()}))
    made = []
    if service.settings_connect(sign_in.NEEDS, lambda: made.append(sign_in.browser_login(
            account or None, consent_file=os.environ.get("VX_SIWC_CONSENT_FILE") if BENCH else None,
            **({"then": approved} if jobs else {})))) != "connected":
        if jobs:
            with contextlib.suppress(OSError):
                ready.unlink(missing_ok=True)
        return False
    accounts.up(sign_in.NEEDS)
    with contextlib.suppress(OSError, sign_in.SignInError):  # (it cannot be told whose it is: out, as it was)
        service.signed_in_again("codex", lambda: sign_in.connection.is_the_macs(made[0]))
    return True


def sign_out(name: str) -> None:
    """End a kept sign-in of Light's own (Grok's, from its row's Remove): its item goes and the page asks anew. Another
    tool's sign-in on this Mac is never touched."""
    if OFFLINE:  # (tests: the file that says whether one is kept)
        with contextlib.suppress(OSError, ValueError):
            said = json.loads((LOGS / "own-sign-in.json").read_text())
            said = {**{k: v for k, v in said.items() if k not in ("name", "email", "setup")}, "on": False}
            private_write(LOGS / "own-sign-in.json", json.dumps(said))
        return
    from core import grok_sign_in
    grok_sign_in.sign_out()
    own_known(name)


def cancel_sign_in(name: str) -> None:
    """End a sign-in of Light's own that waits for you: nothing is kept from it."""
    if name == "claude":
        with _cache_lock, locked("settings-signing-in"):
            stamps = _kept(_signing())
            if stamps.pop(name, None) is not None:
                private_write(_signing(), json.dumps(stamps))
        recheck(name)
        return
    if name not in catalog.OWN_SIGN_INS:
        return
    if name == "chatgpt_mind":
        if not OFFLINE:
            from core.chatgpt_sign_in import connection
            connection.cancel()
        return
    if OFFLINE:
        with contextlib.suppress(OSError, ValueError):
            said = json.loads((LOGS / "own-sign-in.json").read_text())
            said.pop("setup", None)
            private_write(LOGS / "own-sign-in.json", json.dumps(said))
        return
    from core import grok_sign_in
    grok_sign_in.cancel()
    own_known(name)


def own_sign_in_done(name: str) -> bool:
    """A quiet helper of the page's (python -m settings own-sign-in NAME): xAI's device flow, its page opened in your
    browser, until you approve it, refuse it or it expires. Signed in: how her mind was last found is cleared, and a mind
    whose backup stood in for it comes back online at her next calm moment (as when a key is added), once the program begun
    at the press (sign_in) is here or has failed: a restart before that is away for as long as it still loads."""
    from core import accounts, grok_sign_in
    from settings import service, store
    if service.settings_connect(name, grok_sign_in.login) != "connected":
        return False
    own_known(name)  # (a running call or Telegram drops its old token at its next request: grok_sign_in's stamp)
    accounts.up(name)
    for _ in range(PROGRAM_WAIT):  # (with no save held up meanwhile)
        if (install.status("grok") or {}).get("state") != "running":
            break
        time.sleep(1)
    if quit_by_you():  # (you turned her off meanwhile: her next start reads what was kept)
        return True
    with saving():
        now = service.show()
        env = store.values(now["profile"], service.KEYS)
        from core import which_hearing
        if env.get("WORKERS") == "signed-in" or service.stood_in(name, now, env) or which_hearing.follows(name, env):
            backed = env.get("QUEEN") == "xai_plan" and env.get("QUEEN_FALLBACK")  # (a talk begun without it has only that)
            apply_when_idle(now["profile"], f"{name} sign-in" + (", backup" if backed else ""))  # (the last: this plan is in the order that hears where nobody chose)
    return True


def sign_in(name: str) -> str:
    """Start a harness's own sign-in (it opens your browser), or one Light makes itself (catalog.OWN_SIGN_INS: a quiet
    helper, its code on the page while it waits). Returns "" or why not."""
    if name == "chatgpt_mind":
        return "Connect ChatGPT in Accounts."
    if name in catalog.OWN_SIGN_INS:
        with contextlib.suppress(OSError):  # (its program comes beside it, as at setup; one that cannot come keeps its button)
            install.start("grok")
        if OFFLINE:
            said = {}
            with contextlib.suppress(OSError, ValueError):
                said = json.loads((LOGS / "own-sign-in.json").read_text())
            private_write(LOGS / "own-sign-in.json", json.dumps({**({"on": True} if said.get("on") else {}),
                                                                 "setup": {"url": "https://accounts.x.ai/oauth2/device?user_code=TEST-CODE",
                                                                           "code": "TEST-CODE"}}))
            return ""
        from core import grok_sign_in
        if grok_sign_in.under_way():  # (one under way, from here, another tab or a terminal: its code stands; never a second)
            return ""
        began = time.time()
        # (a test's stand-ins of xAI, loopback only, go with it: core/grok_sign_in never sends anything else there)
        env = {**clean_env(), **{k: os.environ[k] for k in ("VX_STATE", "GROK_AUTH_ISSUER", "GROK_PLAN_URL") if os.environ.get(k)}}
        failed = "Grok's sign-in could not start. Try again in a moment."
        try:
            helper = subprocess.Popen([sys.executable, "-m", "settings", "own-sign-in", name],
                                      cwd=CODE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
            for _ in range(60):
                code = helper.poll()
                if code is not None:
                    return "" if code == 0 else failed
                if grok_sign_in.under_way().get("state") == "waiting" or grok_sign_in.kept_since(began):
                    return ""
                time.sleep(0.25)
            return "" if helper.poll() == 0 or grok_sign_in.under_way() or grok_sign_in.kept_since(began) else failed
        except (OSError, ValueError):
            return failed
        finally:
            own_known(name)
    spec = catalog.SIGN_INS.get(name)
    if spec is None:
        return "That sign-in does not exist."
    if not install.tool_ready(name):
        return f"Install {install.name(name)} first."
    if not OFFLINE:
        # Its own login lives beyond this request. Only its parent can stop it, and only for this press.
        began = time.time()
        with _cache_lock, locked("settings-signing-in"):
            private_write(_signing(), json.dumps({**_kept(_signing()), name: began}))
        if name == "claude":
            login = [sys.executable, "-m", "settings", "claude-sign-in", str(began)]
        elif name in _untold():
            login = [sys.executable, "-m", "settings", "worker-sign-in", name]
        else:
            login = [install.tool_path(name), *spec["login"][1:]]
        try:
            subprocess.Popen(login, cwd=CODE if login[0] == sys.executable else ROOT, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, env=clean_env(), stderr=subprocess.DEVNULL)
        except OSError:
            with _cache_lock, locked("settings-signing-in"):
                stamps = _kept(_signing())
                if stamps.get(name) == began:
                    del stamps[name]
                    private_write(_signing(), json.dumps(stamps))
            raise
        recheck(name)
        facts.fact("signin", who=name, by="settings", how="begun")
    return ""


def claude_sign_in(began: float) -> bool:
    """Cancel or a new press withdraws this stamp; a look that has its answer only turns it (_signed_in). Never signal a
    process by a number saved on disk."""
    def current():
        return _kept(_signing()).get("claude") in (began, -began) and time.time() - began < LOGIN_FOR

    if not current():
        return False
    with subprocess.Popen([install.tool_path("claude"), *catalog.SIGN_INS["claude"]["login"][1:]], cwd=ROOT,
                          env=clean_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as login:
        while current():
            try:
                return login.wait(timeout=0.25) == 0
            except subprocess.TimeoutExpired:
                pass
        login.terminate()
        try:
            login.wait(timeout=2)
        except subprocess.TimeoutExpired:
            login.kill()
        return False


def _untold() -> dict[str, str]:
    """The harnesses whose own program cannot say whether it is signed in, by their sign-in here (core/accounts.ALONE)."""
    from core import accounts
    return {accounts.PLANS[harness]: harness for harness in accounts.ALONE}


def worker_sign_in_done(name: str) -> bool:
    """A quiet helper of the page's (python -m settings worker-sign-in NAME): a harness's own login, from start to end,
    where only its end says whether it is signed in now (_untold). Signed in: a miss its Workers found is cleared."""
    from core import accounts
    ok = False
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        ok = subprocess.run([install.tool_path(name), *catalog.SIGN_INS[name]["login"][1:]], cwd=ROOT, env=clean_env(),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=LOGIN_FOR).returncode == 0
    facts.fact("signin", who=name, by="settings", how="connected" if ok else "not_connected")
    if ok:
        accounts.up(_untold()[name], alone=True)
    with _cache_lock, locked("settings-signing-in"):  # (nothing is under way any more)
        private_write(_signing(), json.dumps({k: v for k, v in _kept(_signing()).items() if k != name}))
    return ok


def local_models() -> set[str]:
    """The models in Ollama's store on this Mac, as name:tag."""
    return install.local_models()


def media_weights(model: str) -> bool:
    """Whether a local photo or video model can run here: its weights whole, and the program that runs it."""
    return install.media_ready(model)


# -- This Mac: start at login, the menu bar --

KEEPER_NOTE = Path.home() / "Library" / "Application Support" / "Viventium Light" / "keep.json"  # (tools/menubar/main.swift)


COUNT_EXCLUDED = Path("/Library/Preferences/ai.viventium.no-update-count")


def update_count() -> dict:
    day = data("state/update-count", ROOT)
    if BENCH or not day.is_file() or COUNT_EXCLUDED.exists():
        return {}
    try:  # (whether the installed app is a build that counts, by its own word: main.swift UpdateCount)
        app = plistlib.loads((Path(read(data(".vx-app", ROOT)).strip()) / "Contents/Info.plist").read_bytes())
    except (OSError, ValueError, ExpatError):
        return {}
    if app.get("ViventiumCountUpdates") is not True:
        return {}
    return {"update_count": not day.with_suffix(".off").exists()}


def system() -> dict:
    """The menu bar and starting with this Mac; and whether macOS is letting the keeper read this folder (it asks
    once when the folder is in Documents, Desktop or Downloads; until you allow it, nothing starts by itself)."""
    if BENCH:  # (the installed app's, never the bench's: shown off, and a change says why: set_system)
        return {"login": False, "menubar": False, "blocked": False, "refused": []}
    autostart, menubar = side_by_side(lambda: vx("autostart"), lambda: vx("menubar"))
    login = "autostart: on" in autostart.stdout
    if OFFLINE:
        blocked = os.environ.get("VX_SETTINGS_KEEP_BLOCKED") == "1"
    else:
        try:
            blocked = bool(json.loads(KEEPER_NOTE.read_text()).get("blocked"))
        except (OSError, ValueError):
            blocked = False
    from core.updates import status
    return {"login": login, "menubar": "menubar: on" in menubar.stdout, "blocked": login and blocked,
            "refused": refused(), "update": status(ROOT), **update_count()}


# What macOS asks for this app at setup (tools/menubar/main.swift): the folders, then your calendar.
ASKED = ("Documents", "Desktop", "Downloads", "Calendar")


def refused() -> list[dict]:
    """What macOS was told no to, as the menu bar app keeps each answer, and whether macOS is asking for one of them again
    now: it asks one thing at a time, so every Allow rests meanwhile."""
    from core import acquaint, life
    kept = acquaint.permissions()
    folders = kept.get("folders") if isinstance(kept.get("folders"), dict) else {}
    said = {**folders, "Calendar": kept.get("calendar") if life.days_on() else ""}
    press = acquaint._read(acquaint.folder() / "allow.json")
    at = press.get("at")  # (its first seconds, then for as long as the app says that it took it: main.swift allowAgain)
    asking = press.get("what") if isinstance(at, (int, float)) and 0 <= time.time() - at < (300 if press.get("taken") else 10) else ""
    return [{"id": name, "asking": bool(asking)} for name in ASKED if said.get(name) == "denied"]


def allow_again(name: str) -> str:
    """Allow, pressed for something macOS was told no to. Kept for the menu bar app, which takes back this app's own answer
    for that one thing and touches it once, so macOS asks again (main.swift allowAgain). Nothing but this press writes it, and
    the app takes it in its first seconds or never."""
    from core import acquaint
    if name not in ASKED:
        return "That choice does not exist."
    if any(one["id"] == name and not one["asking"] for one in refused()):  # (allowed meanwhile, or macOS asks now: no press)
        acquaint._write(acquaint.folder() / "allow.json", {"what": name, "at": time.time()})
    return ""


def show_privacy() -> None:
    """Open the page of System Settings where macOS lists what may read your folders (you tick it; nothing is changed here)."""
    if OFFLINE:
        with private_open(LOGS / "opened", "a") as log:
            log.write("privacy\n")
        return
    subprocess.run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders"], check=False)


SYSTEM_FAILED = {("menubar", True): "Viventium AI could not put its mark in the menu bar",
                 ("menubar", False): "Viventium AI could not take its mark out of the menu bar",
                 ("login", True): "Viventium AI could not set itself to start with this Mac",
                 ("login", False): "Viventium AI could not stop itself starting with this Mac"}


def set_system(name: str, on: bool) -> str:
    """The menu bar or starting with this Mac, on or off. Returns "" or what did not change, in plain words."""
    if BENCH:
        return ("This is the test bench. It never changes this Mac's menu bar, what starts with this Mac or the app, "
                "so nothing changed.")
    if name == "update_count":
        if type(on) is not bool or not update_count():
            return "Daily update counts are unavailable."
        try:
            write(data("state/update-count.off", ROOT), "" if on else "off\n")
        except OSError:
            return "Viventium AI could not change daily update counts."
        return ""
    command = {"login": "autostart", "menubar": "menubar"}[name]
    if ran(f"{command} {'on' if on else 'off'}", vx(command, "on" if on else "off", timeout=120)):
        return ""
    return f"{SYSTEM_FAILED[(name, on)]}. Try again in a moment."


# -- Channels --

def telegram_on(env) -> bool:
    return env.get("TELEGRAM") != "off"


def phone_on(env) -> bool:
    return bool(env.get("VX_LAN_ORIGIN")) and env.get("VX_PHONE") != "off"


def channel_states() -> dict[str, dict]:
    """The local facts behind Settings > Channels. No network, sign-in check or address lookup on a turn."""
    from core import telegram_approvals

    # Settings removes a switch's line when it returns to its default. Until the restart, read that
    # switch from the saved block in place of the running process's old value.
    asked = _kept(LOGS / "settings-pending.json").get("asked")
    changed = {name for change in (asked if isinstance(asked, list) else [])
               if isinstance(change, str) for name in change.split(", ")}
    chat_changed, phone_changed = "telegram" in changed, bool(changed & {"phone", "phone off"})
    saved = store.machine_block() if chat_changed or phone_changed else {}
    on = telegram_on(saved if chat_changed else os.environ)
    phone = phone_on(saved if phone_changed else os.environ)
    bot = _kept(LOGS / "telegram-bot.json").get("id")
    if not bot and on:  # a chat paired before Settings learned the bot's name
        bot = telegram_approvals.read().get("approval_bot")
    return {"Telegram": {"on": on, "connected": bool(bot), "paired": bool(bot) and telegram_approvals.paired(bot)},
            "Web": {"on": web()["on"]},
            "Phone (iPhone)": {"on": phone, "paired": phone and phone_paired()}}


def connect_telegram(value: str, env: dict) -> str:
    """Validate the bot before keeping its token in Keychain. No token in argv or returned errors."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{16,300}", value):
        return "Paste the bot token from BotFather."
    if OFFLINE:
        return "Telegram is unavailable while offline."
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{value}/getMe", timeout=6) as reply:
            body = json.load(reply)
        me = body.get("result", {})
        if (body.get("ok") is not True or me.get("is_bot") is not True or type(me.get("id")) is not int
                or str(me["id"]) != value.partition(":")[0]
                or not re.fullmatch(r"[A-Za-z0-9_]+", me.get("username", ""))):
            return "Telegram did not accept that bot token."
    except Exception:
        return "Telegram could not check that token. Try again."
    item = env.get("TELEGRAM_TOKEN_ITEM") or "viventium-light/telegram_bot_token"
    # Keychain's interactive command grammar; keep values out of the process list.
    item = item.replace("\\", "\\\\").replace('"', '\\"')
    if any(c in item for c in "\r\n"):
        return "The Keychain item name is invalid."
    command = f'add-generic-password -U -s "{item}" -a viventium-light -w "{value}"\n'
    try:
        done = subprocess.run(["security", "-i"], input=command, capture_output=True, text=True, timeout=20)
        if done.returncode or done.stderr.strip():
            return "The Keychain did not take it."
        private_write(LOGS / "telegram-bot.json", json.dumps({"bot": "@" + me["username"], "id": str(me["id"])}))
    except (OSError, subprocess.TimeoutExpired):
        return "The bot token could not be saved. Try again."
    return ""


def disconnect_telegram(env: dict) -> str:
    """Let her bot go: its token leaves the Keychain and its name leaves this Mac (logs/telegram-bot.json), so another bot
    can be connected (connect_telegram). "" or why not. Before, once a bot was connected Settings had no way to let it go,
    and turning Viventium off left its token in the Keychain."""
    if OFFLINE:
        return "Telegram is unavailable while offline."
    item = env.get("TELEGRAM_TOKEN_ITEM") or "viventium-light/telegram_bot_token"
    try:
        for _ in range(5):  # (each item of that name, however it was made: until the Keychain has none)
            done = subprocess.run(["security", "delete-generic-password", "-s", item], capture_output=True, timeout=20)
            if done.returncode == 44:  # (no such item: gone)
                break
            if done.returncode:
                return "The Keychain did not let the bot's token go."
        else:
            return "The Keychain did not let the bot's token go."
    except (OSError, subprocess.TimeoutExpired):
        return "The Keychain could not be reached. Try again."
    with contextlib.suppress(OSError):
        (LOGS / "telegram-bot.json").unlink(missing_ok=True)
    return ""


def telegram(env: dict) -> dict:
    """Whether a bot is connected, and which. The token stays in the Keychain; only its name and id come back. Off, nothing
    is asked of Telegram (offline stays offline): the name it last had, if any."""
    info = {"on": telegram_on(env), "connected": False, "bot": "", "id": ""}
    if OFFLINE:
        return info
    item = env.get("TELEGRAM_TOKEN_ITEM") or "viventium-light/telegram_bot_token"
    if subprocess.run(["security", "find-generic-password", "-s", item], capture_output=True).returncode != 0:
        return info
    info["connected"] = True
    cache = LOGS / "telegram-bot.json"
    try:
        known = json.loads(cache.read_text())
        fresh = time.time() - cache.stat().st_mtime < 7 * 86400
    except (OSError, ValueError):
        known, fresh = {}, False
    if isinstance(known, dict) and known and (fresh or not info["on"]):
        return {**info, **known}
    if not info["on"]:
        return info
    try:
        token = subprocess.run(["security", "find-generic-password", "-s", item, "-w"], capture_output=True, text=True).stdout.strip()
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=6) as reply:
            me = json.load(reply).get("result", {})
        found = {"bot": "@" + me["username"], "id": str(me["id"])}
        private_write(cache, json.dumps(found))
        return {**info, **found}
    except Exception:  # (offline, or Telegram slow: she is still connected; the name comes next time)
        return info


def web() -> dict:
    port = os.environ.get("UI_PORT") or "3400"
    return {"on": True, "address": f"localhost:{port}", "port": port}


def phone_address() -> dict:
    """This Mac's name, address and network on your network, and the phone's two doors on them (call/phone.py)."""
    if OFFLINE:  # (tests say what the network is, in the environment)
        name = os.environ.get("VX_SETTINGS_LAN_NAME", "Test-Mac")
        host = f"{name.lower()}.local"
        ip = os.environ.get("VX_SETTINGS_LAN_IP", "")
        page, call = (os.environ.get(f"VX_SETTINGS_LAN_{d}_PORT") or str(p) for d, p in (("PAGE", 3443), ("CALL", 7443)))
        return {"name": name, "host": host, "ip": ip, "network": os.environ.get("VX_SETTINGS_LAN_NETWORK", "a1b2c3d4e5f60718" if ip else ""),
                "page": f"https://{host}:{page}", "call": f"wss://{host}:{call}"}  # (the bench's own doors: its press_env)
    from call import phone
    return phone.address()


def tailnet_now():
    """This Mac in its tailnet now (call/tailnet.py status); a test says what Tailscale says, in the environment
    (VX_SETTINGS_TAILNET: the state, its addresses, name and user, and whether a phone of that user joined)."""
    from call import tailnet
    if OFFLINE:
        try:
            said = json.loads(os.environ.get("VX_SETTINGS_TAILNET") or "{}")
        except ValueError:
            said = {}
        return tailnet.Me(said.get("state", "missing"), tuple(said.get("ips", ())), said.get("name", ""),
                          said.get("user", ""), bool(said.get("phone")))
    return tailnet.status()


def away_open(me) -> bool:
    """Whether calling from away is open for this tailnet state: the doors opened under its name (call/phone.py Doors
    keeps it) and LiveKit's settings for the phone offer its tailnet IPv4 (call/phone.py livekit, which vx's keeper
    makes again when that address changes, and LiveKit starts again with it)."""
    from call import tailnet
    import yaml
    ipv4 = next((ip for ip in me.ips if ":" not in ip), "")
    try:
        offered = yaml.safe_load((phone_state() / "livekit.yaml").read_text())["rtc"]["ips"]["includes"]
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        return False
    return bool(ipv4) and tailnet.kept_name() == me.name and f"{ipv4}/32" in (offered or [])


TAILSCALE_STORE = "macappstore://apps.apple.com/app/id1475387142"  # (Tailscale in the Mac App Store)


def open_tailscale(what: str) -> None:
    """Tailscale for calling from away: its page in the App Store (get), or the app itself (open: its sign-in and its
    VPN's Allow are its own). Nothing in Tailscale is changed here."""
    if OFFLINE:
        with private_open(LOGS / "opened", "a") as log:
            log.write(f"tailscale-{what}\n")
        return
    subprocess.run(["open", TAILSCALE_STORE] if what == "get" else ["open", "-a", "Tailscale"], check=False,
                   capture_output=True, timeout=20)


def phone_state() -> Path:
    """Her folder for the phone (call/phone.py's HOME): the doors' certificate, the round of pairings."""
    return data("state", ROOT) / "core" / "phone"


def phone_fingerprint() -> str:
    """The fingerprint of the certificate his phone trusts, as the phone shows it (call/phone.py), "" before there is one."""
    from call import phone
    return phone.fingerprint(phone_state())


def doors_off() -> None:
    """Calling from the phone turned off: its doors close now, whatever else waits for a restart. Their pass goes first
    (the page then takes nothing as the phone's), then ./vx stops the doors by their recorded process and ports."""
    (phone_state() / "door-pass").unlink(missing_ok=True)
    ran("doors-off", vx("doors-off", timeout=60))


def phone_renewed() -> bool:
    """Whether a phone paired on this Mac trusts a root of Viventium's other than the one now (the page keeps which root each
    paired phone trusts: call/ui/app/api/token/pairing.ts): that phone can load nothing over the new certificate until it
    trusts the new root, so this Mac says so."""
    now = phone_fingerprint().replace(" ", "")[:16]
    try:
        kept = json.loads((phone_state() / "trusted.json").read_text())
    except (OSError, ValueError):
        return False
    return bool(now) and isinstance(kept, dict) and any(str(mark) != now for mark in kept.values())


def phone_paired() -> bool:
    """Whether a phone is paired on this Mac now, as the page would let it in (call/ui/app/api/token/pairing.ts): the
    round of pairings there is now ("paired": made with the first pairing, ended by Forget paired phones), a pairing
    kept in that round (trusted.json, written at each pairing since the round began) whose phone trusts the root this
    Mac has now. A record left from an earlier setup, round or root, or one that cannot be read: no phone is set up
    (a record left from before would otherwise open /call's 10 minutes)."""
    home = phone_state()
    try:
        if len((home / "paired").read_text().strip()) < 16:
            return False
        if (home / "trusted.json").stat().st_mtime < (home / "paired").stat().st_mtime:
            return False  # (kept before this round began: an earlier round's)
        kept = json.loads((home / "trusted.json").read_text())
    except (OSError, ValueError):
        return False
    now = phone_fingerprint().replace(" ", "")[:16]
    return bool(now) and isinstance(kept, dict) and any(str(mark) == now for mark in kept.values())


def forget_phones() -> str:
    """Unpair every phone at once: the round of pairings ends (the next pairing makes a new one), so the page refuses each
    phone from its next request on (call/ui/app/api/token/pairing.ts, which also ends what a phone has open), the call's
    door carries nobody (call/phone.py) and no relay is contacted (call/relay/access.py), with no restart; a code
    waiting to be typed is void too. Returns "" or why not. The Keychain is not touched."""
    try:
        (phone_state() / "paired").unlink(missing_ok=True)
        (phone_state().parent / "phone-pairing.json").unlink(missing_ok=True)
        (phone_state() / "trusted.json").unlink(missing_ok=True)  # (no phone paired: none to tell of a new root)
    except OSError:
        return "Viventium AI could not keep that on this Mac."
    return ""


# -- Applying a change that needs her restarted --

def tests_running() -> bool:
    return (LOGS / "tests.lock").is_dir() and alive(LOGS / "tests.lock" / "pid")


def busy(unsure: str = "") -> str:
    """Why she cannot be restarted this second: "" (free), "call" or "work". Asked of her own state (VX_STATE: the
    bench's on the bench, so a bench call is never cut either); a test may say it in a file instead. unsure: what a look
    without an answer counts as. A change somebody saved goes on then; a restart nobody asked for does not ("work")."""
    if OFFLINE and (LOGS / "busy").exists():  # (so it can change while the helper waits)
        return read(LOGS / "busy").strip()
    env = {**clean_env(), **{name: os.environ[name] for name in ("VX_STATE", "VX_LOGS", "XPERFECT_STATE", "XPERFECT_LOCAL_STATE")
                            if os.environ.get(name)}}  # (its Workers' places too: jobs.at_work asks when each last began)
    code = ("from core import state, jobs\n"
            "print('call' if state.call_live() else 'work' if jobs.at_work() else '')")
    try:
        look = subprocess.run([sys.executable, "-c", code], cwd=CODE, env=env, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return unsure
    return unsure if look.returncode else look.stdout.strip()


RESTART_FAILED = "Your change is saved, but Viventium AI could not switch over to it."
RESTART_AGAIN = " Turn Viventium AI off and open it again to start with it."  # (the app starts her on what is saved: ./vx up)
# She did switch over, and her mind then gave no word (vx mind_answers: exit 3 or 4). What is said is always the latest
# result's: her verdict (logs/mind-answer, which only a start's own check writes) says which, and a start after this
# switch-over (its verdict newer than this record) decides it alone: heard, and nothing is said; not heard, said as it is
# now (no answer in time may pass by asking again; anything else needs another mind, chosen right here under Brain).
RESTART_MIND = "Your change is saved, but Viventium AI's mind did not answer. Choose another AI for Chat under Brain."
RESTART_OFFLINE = "Your change is saved. This Mac is not online, and Viventium AI's mind needs a connection. It answers again once this Mac is back online."
RESTART_SILENT = "Your change is saved, but Viventium AI's mind did not answer in time. Turn Viventium AI off and open it again to ask it again."


def applying() -> dict:
    """How the last saved change is doing: idle, waiting (for you to finish choosing, a call, or her work),
    restarting, or failed, said in plain words (vx's own words are in her settings log and logs/settings-restart.log)."""
    try:
        pending = json.loads((LOGS / "settings-pending.json").read_text())
    except (OSError, ValueError):
        pending = None
    if pending and alive(LOGS / "settings-apply.pid"):
        said = {"state": pending.get("state", "waiting"), "for": pending.get("for", ""), "profile": pending.get("profile", "")}
        names = [name for asked in pending.get("asked") or [] for name in asked.split(", ")]
        if last := next((name for name in reversed(names) if name in ("mind", "profile", "backup")), ""):
            from brain import live_mind
            if last == "backup" or not live_mind.goes_on(pending):
                said["mind"] = True  # (another mind answers until then: the talk says so)
            elif set(names) == {"mind"} and said["state"] == "waiting":
                said["now"] = True  # (nothing else waits: what holds the restart goes on with it from her next reply)
        return said
    record, verdict = LOGS / "settings-restart.code", LOGS / "mind-answer"
    code = read(record).split()[:1]  # (written last, so it settles the question; an older record has words after its number)
    heard, why = read(verdict).split()[:1], "".join(read(verdict).splitlines()[2:3])
    if not code or code == ["0"]:  # (switched over, and heard: what a later start finds is the app's and the menu bar's to say)
        return {"state": "idle"}
    later = bool(heard) and verdict.stat().st_mtime > record.stat().st_mtime
    if later or code in (["3"], ["4"]):  # (her mind's own latest result)
        if heard == ["answered"]:
            return {"state": "idle"}
        from core import accounts
        if why and accounts.ANSWERED.exists() and accounts.ANSWERED.stat().st_mtime >= verdict.stat().st_mtime:
            return {"state": "idle"}  # (she has answered since)
        refused = f"Your change is saved. {why}" if why else RESTART_MIND  # (her provider's no, in the start's own sentence)
        return {"state": "failed", "why": {"silent": RESTART_SILENT, "offline": RESTART_OFFLINE}.get("".join(heard), refused)}
    return {"state": "failed", "why": RESTART_FAILED + ("" if BENCH else RESTART_AGAIN)}


def quit_by_you() -> bool:
    """Whether you turned her off (./vx down) and nothing has started her since."""
    return (LOGS / "stopped").exists()


def apply_when_idle(profile: str, why: str = "", apart: bool = False) -> None:
    """Note that she must restart on this profile (none: on the one she has by then), and make sure one quiet helper is waiting
    to do it. `why` names what
    asked (the settings that changed, never their values; "backup": her mind had to do without it, and its backup
    answers until the restart): kept with every choice still waiting, and written in
    logs/restarts.log by the restart it leads to (vx's VX_ASKED_BY). apart: asked from one of her own background parts,
    which a start may end; the helper outlives it."""
    try:
        asked = json.loads((LOGS / "settings-pending.json").read_text()).get("asked", [])
    except (OSError, ValueError, AttributeError):
        asked = []
    asked = [*(other for other in asked if other != why), *([why] if why else [])]  # (asked again, it is the last: applying)
    store.write(LOGS / "settings-pending.json", json.dumps({"profile": profile, "at": time.time(), "state": "waiting",
                                                             "for": "settling", "asked": asked}))
    (LOGS / "settings-restart.code").unlink(missing_ok=True)
    if alive(LOGS / "settings-apply.pid"):
        return
    env = {**clean_env(), **{k: os.environ[k] for k in ("VX_SETTINGS_ROOT", "VX_SETTINGS_OFFLINE", "VX_SETTINGS_SETTLE",
                                                         "VX_STATE", "XPERFECT_STATE", "XPERFECT_LOCAL_STATE")  # (busy asks with them)
                                    if k in os.environ}}
    child = subprocess.Popen([sys.executable, "-m", "settings", "applier"], cwd=Path(__file__).resolve().parents[1], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=apart)
    store.write(LOGS / "settings-apply.pid", str(child.pid))


UNASKED = ["workers"]  # (what a restart nobody asked for says it is for: service.workers_later)


def applier() -> None:
    """The quiet helper: waits for a calm moment, restarts her once, and goes. A change saved meanwhile is
    picked up before it leaves. A restart nobody asked for (UNASKED) waits for no call and no work, since it would come right
    behind them: it goes at once, or not now, and never once you quit."""
    pending_file = LOGS / "settings-pending.json"

    def current():
        try:
            return json.loads(pending_file.read_text())
        except (OSError, ValueError):
            return {}

    def settling(handle, record):
        return time.time() - max(record["at"], os.fstat(handle.fileno()).st_mtime) < SETTLE

    while True:
        with locked("settings-save") as handle:
            pending = current()
            if not pending:
                return
            unasked = pending.get("asked") == UNASKED
            unsure = "work" if unasked else ""
            wait = "settling" if settling(handle, pending) else ""
        wait = wait or busy(unsure)
        if unasked and (quit_by_you() or wait not in ("", "settling")):
            with locked("settings-save"):
                if current().get("at") != pending["at"]:
                    continue
                store.write(LOGS / ".workers-wait", f"{time.time()}\n")  # (the next quiet time finds it: vx workers_later)
                pending_file.unlink(missing_ok=True)
                (LOGS / "settings-apply.pid").unlink(missing_ok=True)
                return
        if wait:
            if pending.get("for") != wait:
                with locked("settings-save"):
                    if current().get("at") != pending["at"]:
                        continue
                    store.write(pending_file, json.dumps({**pending, "state": "waiting", "for": wait}))
            time.sleep(0.5 if wait == "settling" else 3)
            continue
        if not unasked and pending.get("for"):
            # (it waits for nothing but the lock now: in the first setup that start still holds it, and goes on at once: vx hello_over)
            with locked("settings-save"):
                if current().get("at") != pending["at"]:
                    continue
                store.write(pending_file, json.dumps({**pending, "state": "waiting", "for": ""}))
        from core.update_gate import closed, descriptor
        from core.updates import GUARDIAN, SWITCH_SECONDS  # (a slow start has the same time here as in an update)
        with closed(ROOT):
            # The final quiet check and restart share one kernel boundary with call claims.
            if busy(unsure) or unasked and quit_by_you():
                continue
            # A phone save can itself need admission. Never wait for its lock while
            # holding admission, or hold the save lock during the restart.
            with locked("settings-save", wait=False) as handle:
                if handle is None or current().get("at") != pending["at"] or settling(handle, pending):
                    continue
                store.write(pending_file, json.dumps({**pending, "state": "restarting", "for": ""}))
            with private_open(LOGS / "settings-restart.log") as log:
                command = [sys.executable, '-c', GUARDIAN, str(os.getpid()), str(SWITCH_SECONDS), '1',
                           '/bin/bash', str(ROOT / 'vx'), 'restart', pending['profile'] or profile_now()]
                asked = "settings: " + (", ".join(pending.get("asked") or []) or "a saved change")
                code = subprocess.run(command, cwd=ROOT, pass_fds=(descriptor(ROOT),),
                                      env={**clean_env(), "VX_NO_OPEN": "1", "VX_KEEP_UI": "1", "VX_ASKED_BY": asked,
                                           "VX_START_ADMITTED": "1", "VX_UPDATE_ROOT": str(ROOT)},
                                      stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT).returncode
        with locked("settings-save"):
            if current().get("at") != pending["at"]:
                continue  # A newer save already owns the pending record and this helper.
            if code == CALL_ON:
                store.write(pending_file, json.dumps({**pending, "state": "waiting", "for": "call"}))
            else:
                if code != 0:  # (its own words, whole, stay in settings-restart.log; their end goes to her settings log too)
                    logged(f"switching over to {pending['profile']}", f"exit {code}\n" + "\n".join(read(LOGS / "settings-restart.log").splitlines()[-12:]))
                if not unasked:  # (it is said of a change you made: applying)
                    store.write(LOGS / "settings-restart.code", str(code))
                pending_file.unlink(missing_ok=True)
                (LOGS / "settings-apply.pid").unlink(missing_ok=True)
                return
        time.sleep(3)
