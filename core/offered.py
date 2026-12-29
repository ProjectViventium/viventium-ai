"""Which models the programs on this Mac offer, by their own answer, and the one kept list of it.

xPerfect asks the programs and keeps what they say (its native_models, run here from its own folder: nothing of ours is in
it). Whoever needs the list reads it from the file: Settings shows it at once and a fresh one takes its place behind it
(python -m core.offered, a process of its own). An answer we already have, because her chat started the program itself,
joins the list too (keep).

core/offered.json is that list as the programs gave it when this version was made (tools/package/offered.py writes it, no
one by hand): what a Mac shows before its own programs have answered, and what a new version knows beside an older list.
"""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from core.paths import ROOT as CODE, data

ASKER = CODE / "brain/xperfect/runtime_phase1/src/workers_projects_runtime/native_models.py"
# (the same file, byte for byte, that this version comes with: in the app's first setup her Workers' files, and ASKER with them,
# come behind her, and what her chat starts on is chosen before that. tools/package/xperfect_files.py writes it, no one by hand)
EARLY = CODE / "core/native_models.py"
FIRST = CODE / "core/offered.json"
ROOT = Path(os.environ.get("VX_SETTINGS_ROOT") or CODE)
FRESH = 300  # seconds: a list this new is not asked for again when Settings opens
# Whose list a chat provider's models come from, by the QUEEN line's own name for it.
PROGRAM = {"claude_plan": "claude-code", "anthropic": "claude-code", "chatgpt_plan": "codex-cli", "openai": "codex-cli",
           "xai_plan": "grok-build", "xai": "grok-build", "ollama": "local"}
_seen: dict = {"key": None, "programs": {}}
_asker = None
_asking = threading.Lock()
_started = -1e9  # (when this process last asked for a fresh one)


def file() -> Path:
    return data("state", ROOT) / "native-models.json"


def changed() -> tuple:
    """What tells that the list is another one than before: the file read now, and when it was written."""
    for path in (file(), FIRST):
        try:
            return str(path), os.stat(path).st_mtime_ns
        except OSError:
            continue
    return ()


def programs() -> dict:
    """{program: {"version", "models": [{"id", "name", "efforts", "effort", "tiers", "default"?, ...}], "gone": {...}}}."""
    if (key := changed()) != _seen["key"]:
        try:
            found = {} if not key else dict(ask.read(Path(key[0]))) if (ask := asker()) else json.loads(FIRST.read_text())["programs"]
        except (OSError, ValueError, KeyError, TypeError):
            found = {}
        for name, first, new in _news(found):
            found[name] = {**(found.get(name) or first), "models": [*(found.get(name) or {}).get("models", ()), *new]}
        _seen.update(programs=found, key=key)
    return _seen["programs"]


def _news(kept: dict) -> list[tuple[str, dict, list]]:
    """What this version came with that a kept list has never heard of: [(program, its first list, the models)]. One the
    program took away since is no news."""
    try:
        first = json.loads(FIRST.read_text())["programs"]
    except (OSError, ValueError, KeyError):
        return []
    out = []
    for name, came in first.items():
        had = kept.get(name) or {}
        known = {m["id"] for m in had.get("models", ())} | set(had.get("gone") or ())
        # (beside what the program itself has said here, when it has: a choice, and never one that stands at once)
        new = [{**{k: v for k, v in m.items() if k not in ("default", "tiers") or not had}, **({"aside": True} if had else {})}
               for m in came["models"] if m["id"] not in known]
        out += [(name, came, new)] if new else []
    return out


def model(program: str, model_id: str) -> dict:
    """What this program says of this model; {} when it does not name it."""
    return next((m for m in (programs().get(program) or {}).get("models") or () if m.get("id") == model_id), {})


def had(program: str, model_id: str, version: str, account: object, listed: list, home: object = None) -> bool:
    """Whether this program named this model here before to the very sign-in it says it has now (account, its own answer): what
    it does not name now, it took back. Not where another sign-in had it, nor where the program is older than the one that
    named it, nor where it only names (listed) what is built into it, its server out of reach (home: its own, as it says)."""
    ask = asker()  # (the kept list itself: what this version came with beside it was no one's yet)
    kept = ask.read(file()).get(program) or {} if ask else {}
    if not ask or not (whose := ask._whose(account)) or whose != kept.get("whose") \
            or ask.codex_answer(listed, True, whose, home)["built_in"]:
        return False
    listed = any(m["id"] == model_id and not m.get("aside") for m in kept.get("models") or ())
    return (listed or bool((kept.get("gone", {}).get(model_id) or {}).get("sure"))) \
        and ask.numbers(version) >= ask.numbers(kept.get("version") or "")


def fast_tier(provider: str, model_id: str, env=None) -> str:
    """The faster tier her chat asks for on this subscription: the first one its program says the model has, where you
    chose fast replies for that model (QUEEN_FAST_<PROVIDER>=its id), else "". Never carried over to another model: they
    can cost money."""
    if model_id not in (os.environ if env is None else env).get(f"QUEEN_FAST_{provider.upper()}", "").split(","):
        return ""
    return next((t["id"] for t in model(PROGRAM.get(provider, ""), model_id).get("tiers") or ()), "")


def _fast_file() -> Path:
    return file().with_name("fast-replies.json")


def fast_said(program: str = "", why: str | None = None) -> dict:
    """Why a program that was asked for fast replies went on at normal speed, in its own last words ({program: words}).
    why: what it said now; "" once a reply came fast."""
    try:
        said = {k: v for k, v in json.loads(_fast_file().read_text()).items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        said = {}
    if why is not None and said.get(program, "") != why:
        from settings.store import private_write
        said = {**{k: v for k, v in said.items() if k != program}, **({program: why[:120]} if why else {})}
        private_write(_fast_file(), json.dumps(said))
    return said


def asker():
    """xPerfect's own module that asks the programs: from its own folder, else the one this version comes with."""
    global _asker
    with _asking:  # (two first questions at once: the second waits for the whole module, never takes a half loaded one)
        if _asker is None and (found := next((file for file in (ASKER, EARLY) if file.is_file()), None)):
            spec = importlib.util.spec_from_file_location("vx_native_models", found)
            made = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(made)
            _asker = made
    return _asker


def begin(kept: Path) -> None:
    """The kept list begins as the one this version came with, and learns what a newer version came with: so a program
    older than it takes nothing away, and what the program then says is what counts."""
    if ask := asker():
        for name, came, _ in _news(ask.read(kept)):
            ask.keep(kept, name, {**came, "whole": name != "claude-code"}, came["version"])


def keep(program: str, said: object, version: str = "", home: object = None) -> threading.Thread:
    """An answer her chat already has joins the list, off the conversation's own thread; whatever is wrong with it, the
    conversation goes on and the list stays."""
    kept = file()  # (named here: what starts now is written where it belongs, whatever changes meanwhile)

    def work() -> None:
        try:
            if ask := asker():
                answer = ask.claude_answer(said) if program == "claude-code" else ask.codex_answer(said, home=home)
                begin(kept)
                ask.keep(kept, program, answer, version)
        except Exception:  # noqa: BLE001
            pass
    thread = threading.Thread(target=work, name="models-offered", daemon=True)
    thread.start()
    return thread  # (for who reads the list right after: core/codex_plan.probe)


def always_thinks(model_id: str) -> bool:
    """Whether a Claude model's thinking cannot be off, by its program's own word: only its level is then ours."""
    return model("claude-code", model_id).get("always_thinks") is True


def refresh_soon(older_than: float = FRESH) -> bool:
    """A fresh list behind what is shown now, when the kept one is not new (a process of its own, at low priority). Nothing
    waits for it. Whether one was started."""
    global _started
    if os.environ.get("VX_SETTINGS_OFFLINE") or time.monotonic() - _started < 60 or not (found := asker()):
        return False
    if 0 <= time.time() - found.asked_at(file()) < how_old(older_than):
        return False
    _started = time.monotonic()
    subprocess.Popen(["/usr/bin/nice", "-n", "15", sys.executable, "-m", "core.offered"], cwd=CODE, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def hear(names, most: float) -> list[str]:
    """For who is about to choose from the list: these programs asked now, each by itself, so that none waits for another.
    Back once all have ended, after `most` seconds in any case: a slower one goes on, and its answer joins the list then: these."""
    if os.environ.get("VX_SETTINGS_OFFLINE") or not asker():
        return []
    until = time.monotonic() + most
    slow = []
    for name, asking in [(name, subprocess.Popen([sys.executable, "-m", "core.offered", name], cwd=CODE, stdin=subprocess.DEVNULL,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)) for name in names]:
        try:
            asking.wait(max(0.0, until - time.monotonic()))
        except subprocess.TimeoutExpired:
            slow.append(name)
    return slow


def ask_one(program: str) -> bool:
    """This program alone asked, and its answer kept as soon as nobody else is writing the list. Whether it is there."""
    found = asker()
    path = found and found.installed(_commands(program)).get(program)
    if not path:
        return False
    until = time.monotonic() + 2 * found.WAIT  # (who asks them all holds the list for no longer than that)
    said_by = found.version(path, found.WAIT / 2)
    answer = found.ASK[program](path)
    begin(file())
    while not found.keep(file(), program, answer, said_by) and time.monotonic() < until:
        if not answer.get("signed_in") or found.read(file()).get(program, {}).get("signed_in"):
            break  # (nothing more to say, or it is there)
        time.sleep(0.1)
    return True


def how_old(seconds: float) -> float:
    """How old the kept list may be: as old as asked, but 0.0 where Codex's sign-in was written since the programs were
    last asked. Another account can have another list."""
    from core.chatgpt_sign_in import codex_home
    try:
        return 0.0 if os.stat(codex_home() / "auth.json").st_mtime > asker().asked_at(file()) else seconds
    except (OSError, AttributeError):
        return seconds


def _commands(only: str = "") -> dict:
    """Use the commands that passed setup. Leave Grok alone until its plan or its key is connected here: it
    has no way to say whether anyone is signed in (core/harness_status), and to ask it anything is to start it on the
    person's own sign-in. Not known is not connected."""
    paths = {}
    if data("logs/.programs-missing", ROOT).exists():
        from settings.install import tool_path
        for program, name in (("claude-code", "claude"), ("codex-cli", "codex")):
            if not only or only == program:
                paths[program] = tool_path(name) or os.devnull
    if only and only != "grok-build":
        return paths
    try:
        from settings import runtime
        if runtime.own_signed_in("grok_mind") or runtime.has_key("XAI_API_KEY", dict(os.environ)):
            return paths
    except Exception:  # noqa: BLE001
        pass
    return {**paths, "grok-build": os.devnull}


def ask(older_than: float = 0.0) -> dict:
    """Every program here asked for its models, and the list kept: {program: "" or why it gave no list}."""
    begin(file())
    return found.refresh(file(), programs=_commands(), local=_local(), older_than=older_than) if (found := asker()) else {}


def _local() -> str:
    """The local model server that answers now: this Mac's own, else hers (both read the one store of models)."""
    from core.state import LIVE_PORTS
    for port in (11434, LIVE_PORTS["model"]):
        try:
            with socket.create_connection(("127.0.0.1", port), 0.3):
                return f"http://127.0.0.1:{port}"
        except OSError:
            continue
    return ""


if __name__ == "__main__":
    os.umask(0o077)
    print(time.strftime("%F %T"), "models", ask_one(sys.argv[1]) if sys.argv[1:] else ask(how_old(FRESH)))
