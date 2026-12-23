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
FIRST = CODE / "core/offered.json"
ROOT = Path(os.environ.get("VX_SETTINGS_ROOT") or CODE)
FRESH = 300  # seconds: a list this new is not asked for again when Settings opens
# Whose list a chat provider's models come from, by the QUEEN line's own name for it.
PROGRAM = {"claude_plan": "claude-code", "anthropic": "claude-code", "chatgpt_plan": "codex-cli", "openai": "codex-cli",
           "xai_plan": "grok-build", "xai": "grok-build", "ollama": "local"}
_seen: dict = {"key": None, "programs": {}}
_asker = None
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
        new = [{k: v for k, v in m.items() if k not in ("default", "tiers") or not had} for m in came["models"] if m["id"] not in known]
        out += [(name, came, new)] if new else []
    return out


def model(program: str, model_id: str) -> dict:
    """What this program says of this model; {} when it does not name it."""
    return next((m for m in (programs().get(program) or {}).get("models") or () if m.get("id") == model_id), {})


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
    """xPerfect's own module that asks the programs; None where it is not installed."""
    global _asker
    if _asker is None and ASKER.is_file():
        spec = importlib.util.spec_from_file_location("vx_native_models", ASKER)
        _asker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_asker)
    return _asker


def begin(kept: Path) -> None:
    """The kept list begins as the one this version came with, and learns what a newer version came with: so a program
    older than it takes nothing away, and what the program then says is what counts."""
    if ask := asker():
        for name, came, _ in _news(ask.read(kept)):
            ask.keep(kept, name, {**came, "whole": name != "claude-code"}, came["version"])


def keep(program: str, said: object, version: str = "") -> threading.Thread:
    """An answer her chat already has joins the list, off the conversation's own thread; whatever is wrong with it, the
    conversation goes on and the list stays."""
    kept = file()  # (named here: what starts now is written where it belongs, whatever changes meanwhile)

    def work() -> None:
        try:
            if ask := asker():
                answer = ask.claude_answer(said) if program == "claude-code" else ask.codex_answer(said)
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
    if 0 <= time.time() - found.asked_at(file()) < older_than:
        return False
    _started = time.monotonic()
    subprocess.Popen(["/usr/bin/nice", "-n", "15", sys.executable, "-m", "core.offered"], cwd=CODE, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def ask(older_than: float = 0.0) -> dict:
    """Every program here asked for its models, and the list kept: {program: "" or why it gave no list}."""
    begin(file())
    return found.refresh(file(), local=_local(), older_than=older_than) if (found := asker()) else {}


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
    print(time.strftime("%F %T"), "models", ask(FRESH))
