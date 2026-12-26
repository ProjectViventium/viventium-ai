"""Which models the installed agent programs offer, by their own answer.

Each program is asked the way its own clients ask it: Claude Code by its "initialize" request, Codex by "model/list" of
its app-server, Grok by its "models" command, a local Ollama server by its tags. No turn runs, no plan is used, and no
credential is read here. A list written by hand is old the day a new model comes; this one is as new as the program.

The last answers are kept in one file, so every reader has a list at once and a program that does not answer (offline,
no answer in time) never empties it. A model leaves the list only when a program at least as new as the one that gave the
list answers without it, with someone signed in if someone was: what a program offers can depend on the account. That its
maker took it away is certain ("sure") only where the very same sign-in was offered it before. Claude Code
names what its aliases stand for now and still runs earlier models by their full ids, so nothing leaves its list.
Standard library only: another product can run this file by its path.

    python native_models.py --file FILE [--older-than SECONDS] [--program claude-code=/path/to/claude] [--local URL]
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

PROGRAMS = {
    "claude-code": ("WPR_CLAUDE_CODE_BIN", "claude"),
    "codex-cli": ("WPR_CODEX_BIN", "codex"),
    "grok-build": ("WPR_GROK_BIN", "grok"),
}
LOCAL = "local"
WAIT = 20.0  # seconds one program has for everything it is asked, its version among it
FRESH = 600.0  # seconds a kept answer is new enough for a reader that asks behind its own answer
CODEX_LIST = 300.0  # seconds Codex goes on with the list its server gave it before it asks there again
MOST = 200  # models of one program that are kept
QUIET = {"DISABLE_AUTOUPDATER": "1", "GROK_DISABLE_AUTOUPDATER": "1"}  # asking for a list never updates a program


class NoAnswer(Exception):
    """The program gave no list. What is kept stays."""


# -- Asking a program --

def usable(value: object) -> bool:
    """An id that can be one argument of a command: one word of the letters model ids are made of, and no option."""
    return (isinstance(value, str) and 0 < len(value) <= 180 and value.isascii() and value[0].isalnum()
            and all(c.isalnum() or c in "._:/@+[]-" for c in value))


def words(value: object) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    return text if len(text) <= 120 and text.isprintable() else ""


def model(model_id: object, name: object = "", *, efforts=(), effort: object = "", tiers=(), **facts) -> dict | None:
    """One model as its program tells it: id, name, thinking levels and the one it starts at, the faster tiers it can run
    in, and what is true of it (default, hidden, always_thinks, the alias that stands for its line, the model its maker has
    replaced it by). What a program does not say is left empty."""
    if not usable(model_id):
        return None
    levels = list(dict.fromkeys(e for e in efforts if usable(e)))
    faster = [{"id": t["id"], "name": words(t.get("name")) or t["id"]} for t in tiers if isinstance(t, dict) and usable(t.get("id"))]
    return {"id": model_id, "name": words(name) or model_id, "efforts": levels, "effort": effort if effort in levels else "",
            "tiers": faster, **{k: v for k, v in facts.items() if v is True or (v and isinstance(v, str))}}


class _Talk:
    """One program started for one question in an empty folder, its lines read against a deadline, and ended with every
    process it started, also those that outlive it."""

    def __init__(self, command: list[str], wait: float) -> None:
        self.until = time.monotonic() + wait
        self.folder = tempfile.TemporaryDirectory(prefix="native-models-", ignore_cleanup_errors=True)
        try:
            self.process = subprocess.Popen(
                command, cwd=self.folder.name, env={**os.environ, **QUIET}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", start_new_session=True)
        except OSError as error:
            self.folder.cleanup()
            raise NoAnswer("it did not start") from error
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        try:
            for line in self.process.stdout:
                self.lines.put(line)
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def __enter__(self):
        return self

    def __exit__(self, *_) -> None:
        try:
            os.killpg(self.process.pid, signal.SIGKILL)  # (its own group's number: it began a session of its own)
        except OSError:
            pass  # (nothing of it is left)
        self.process.wait()
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass
        self.folder.cleanup()

    def say(self, message: dict) -> None:
        try:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError) as error:
            raise NoAnswer("it ended without an answer") from error

    def hear(self, wanted) -> dict:
        """The next message `wanted` takes; other lines are passed over."""
        while True:
            try:
                line = self.lines.get(timeout=max(0.01, self.until - time.monotonic()))
            except queue.Empty:
                raise NoAnswer("no answer in time") from None
            if line is None:
                raise NoAnswer("it ended without an answer")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and wanted(message):
                return message


def _output(command: list[str], wait: float) -> str:
    with _Talk(command, wait) as talk:
        out, ended = [], False
        while True:
            try:
                line = talk.lines.get(timeout=max(0.01, min(0.2, talk.until - time.monotonic())))
            except queue.Empty:
                if ended:
                    break  # (it has said all it had to say: only something it started still holds the line)
                ended = talk.process.poll() is not None
                if not ended and time.monotonic() >= talk.until:
                    raise NoAnswer("no answer in time") from None
                continue
            if line is None:
                break
            out.append(line)
        try:
            code = talk.process.wait(timeout=max(0.01, talk.until - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise NoAnswer("no answer in time") from None
    if code:
        raise NoAnswer(f"it ended with {code}")
    return "".join(out)


def version(binary: str, wait: float = WAIT) -> str:
    """The dotted number in a program's own --version line, "" when it says none."""
    try:
        said = _output([binary, "--version"], wait)
    except NoAnswer:
        return ""
    return next((w.lstrip("v") for w in said.split() if numbers(w.lstrip("v"))), "")


def numbers(value: str) -> tuple[int, ...]:
    parts = str(value).split("-")[0].split(".")
    return tuple(int(p) for p in parts) if len(parts) > 1 and all(p.isascii() and p.isdigit() for p in parts) else ()


def ask_claude(binary: str, wait: float = WAIT) -> dict:
    with _Talk([binary, "--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--safe-mode", "--strict-mcp-config", "--no-session-persistence"], wait) as talk:
        talk.say({"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}})
        reply = talk.hear(lambda m: m.get("type") == "control_response"
                          and (m.get("response") or {}).get("request_id") == "models")["response"]
    if reply.get("subtype") != "success":
        raise NoAnswer("it gave no list")
    return claude_answer(reply.get("response"))


def claude_answer(initialized: object) -> dict:
    """What Claude Code says of its models in the answer to "initialize", whoever asked."""
    listed = initialized.get("models") if isinstance(initialized, dict) else None
    if not isinstance(listed, list):
        raise NoAnswer("it gave no list")
    found: dict[str, dict] = {}
    for item in listed:
        if not isinstance(item, dict):
            continue
        # The alias moves with the program ("opus"); the model it stands for now is the choice, the alias its line's name.
        # (the entry "default" only marks which one the program puts first: its text is a sentence, not a name)
        name, _, told = words(item.get("description")).partition(" · ")
        name = "" if item.get("value") == "default" else name if told else item.get("displayName")
        row = model(item.get("resolvedModel") or item.get("value"), name,
                    efforts=item.get("supportedEffortLevels") or (), default=item.get("value") == "default",
                    tiers=[{"id": "fast", "name": "Fast"}] if item.get("supportsFastMode") is True else (),
                    always_thinks=item.get("supportsThinkingOff") is False,
                    alias=item["value"] if usable(item.get("value")) and item["value"] not in ("default", item.get("resolvedModel")) else "")
        if row:
            found[row["id"]] = {**row, **{k: v for k, v in found.get(row["id"], {}).items() if v is True or k == "alias"}}
    said_by, account = str(initialized.get("claude_code_version") or ""), initialized.get("account")
    # (its list is what its aliases stand for now, not all it runs: an earlier model still runs by its full id)
    return {"models": list(found.values()), "version": said_by if numbers(said_by) else "", "whole": False,
            "signed_in": isinstance(account, dict) and bool(account.get("subscriptionType") or account.get("organization"))}


def ask_codex(binary: str, wait: float = WAIT) -> dict:
    listed: list = []
    with _Talk([binary, "app-server"], wait) as talk:
        def call(number: int, method: str, params: dict) -> dict:
            talk.say({"id": number, "method": method, "params": params})
            result = talk.hear(lambda m: m.get("id") == number and "method" not in m).get("result")
            if not isinstance(result, dict):
                raise NoAnswer(f"it refused {method}")
            return result

        home = call(1, "initialize", {"clientInfo": {"name": "native-models", "title": None, "version": "1"}, "capabilities": None}).get("codexHome")
        talk.say({"method": "initialized"})
        account = call(2, "account/read", {"refreshToken": False}).get("account")
        cursor, turned = None, set()
        for page_number in range(20):
            page = call(3 + page_number, "model/list", {"includeHidden": True, **({"cursor": cursor} if cursor else {})})
            if not isinstance(page.get("data"), list):
                raise NoAnswer("it gave no list")
            listed += page["data"]
            cursor = page.get("nextCursor")
            if not cursor:
                break
            if cursor in turned:
                raise NoAnswer("it gave the same page again")
            turned.add(cursor)
    return codex_answer(listed, bool(account), _whose(account), home)


def _whose(account: object) -> str:
    """What tells one sign-in from another, never who it is: "" where the program does not name it."""
    if not isinstance(account, dict) or not account.get("email"):
        return ""
    return hashlib.sha256(json.dumps(account, sort_keys=True).encode()).hexdigest()[:16]


def _of_its_server(home: object, named: set) -> bool:
    """Whether the list Codex gives now is its server's. One that cannot reach it does not say so: it names the models
    built into the program, for the same sign-in. What its server gave it, it writes in its home as it gets it; the file
    an older program or another sign-in wrote stays there too. So it is its server's where it is that file's, by name."""
    home = home if isinstance(home, str) and home else os.environ.get("CODEX_HOME") or Path.home() / ".codex"
    file = Path(home) / "models_cache.json"
    try:
        if time.time() - os.stat(file).st_mtime >= CODEX_LIST + WAIT:
            return False
        kept = {m["slug"]: m.get("visibility") for m in json.loads(file.read_bytes())["models"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    return bool(kept) and {name for name, shown in kept.items() if shown == "list"} <= named <= set(kept)


def codex_answer(listed: list, signed_in: bool = True, whose: str | None = None, home: object = None) -> dict:
    """What Codex says of its models in every page of "model/list" (includeHidden), whoever asked. whose: "" where it says
    that no sign-in stands behind it (a key), None where it was not asked. home: its own, as it names it."""
    found: dict[str, dict] = {}
    for item in listed:
        if not isinstance(item, dict):
            continue
        levels = [e.get("reasoningEffort") for e in item.get("supportedReasoningEfforts") or () if isinstance(e, dict)]
        row = model(item.get("model"), item.get("displayName"), efforts=levels, effort=item.get("defaultReasoningEffort"),
                    tiers=item.get("serviceTiers") or (), default=item.get("isDefault"), hidden=item.get("hidden"),
                    replaced_by=item.get("upgrade"))
        if row:
            found.setdefault(row["id"], row)
    return {"models": list(found.values()), "signed_in": signed_in, "whose": whose,
            # (with a key, or no one signed in, it asks no server: what is built into it is all it has)
            "built_in": bool(whose) and not _of_its_server(home, {m.get("model") for m in listed if isinstance(m, dict)})}


def ask_grok(binary: str, wait: float = WAIT) -> dict:
    """Grok's own list, read here for every one who needs it (native_model_selection too)."""
    found: dict[str, dict] = {}
    listed, signed_in = False, True
    for line in _output([binary, "models"], wait).splitlines():
        line = line.strip()
        signed_in = signed_in and line != "You are not authenticated."
        if line == "Available models:":
            listed = True
        elif listed and line.startswith(("* ", "- ")):
            model_id, _, note = line[2:].partition(" (")
            if row := model(model_id, default=note.startswith("default")):
                found.setdefault(row["id"], row)
        elif listed and (line or found):
            break
    if not found:
        raise NoAnswer("it gave no list")
    return {"models": list(found.values()), "signed_in": signed_in}


def ask_local(url: str, wait: float = WAIT) -> dict:
    """The models a local Ollama server has that can hold a conversation and use tools, by its own word."""
    base, until = url.rstrip("/"), time.monotonic() + wait

    def get(path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                request, timeout=min(5.0, max(0.01, until - time.monotonic()))) as answer:
            return json.loads(answer.read(4 << 20))

    try:
        found = []
        for item in get("/api/tags")["models"][:MOST]:
            can = get("/api/show", {"model": item["name"]}).get("capabilities") or []
            if "completion" in can and "tools" in can:
                found.append(model(item["name"], item["name"].removesuffix(":latest")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise NoAnswer("the local server did not answer") from error
    return {"models": [row for row in found if row]}


ASK = {"claude-code": ask_claude, "codex-cli": ask_codex, "grok-build": ask_grok}


# -- What is kept --

def kept_file() -> Path | None:
    named = os.environ.get("WPR_NATIVE_MODELS_FILE")
    if named:
        return Path(named)
    database = os.environ.get("WPR_DB_PATH")
    return Path(database).with_name("native-models.json") if database else None


def read(file: Path | None) -> dict:
    """The last answers, by program; {} when there are none that can be read. One of another shape is as none."""
    try:
        programs = json.loads(Path(file).read_text(encoding="utf-8"))["programs"]
        return {name: kept for name, kept in programs.items() if _sound(kept)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}


def _sound(kept: object) -> bool:
    def named(m: object) -> bool:
        return (isinstance(m, dict) and usable(m.get("id")) and isinstance(m.get("name", ""), str) and isinstance(m.get("efforts", []), list)
                and all(isinstance(e, str) for e in m.get("efforts", [])) and isinstance(m.get("effort", ""), str)
                and isinstance(m.get("alias", ""), str) and isinstance(m.get("tiers", []), list)
                and all(isinstance(t, dict) and isinstance(t.get("id"), str) and isinstance(t.get("name"), str) for t in m.get("tiers", [])))

    return (isinstance(kept, dict) and isinstance(kept.get("models"), list) and all(named(m) for m in kept["models"])
            and isinstance(kept.get("version", ""), str) and isinstance(kept.get("gone", {}), dict)
            and all(isinstance(was, dict) and named({**was, "id": i}) for i, was in kept.get("gone", {}).items()))


def joined(before: dict, answer: dict, said_by: str, now: float) -> dict:
    """What is kept of a program after this answer. A program older than the one that gave the kept list, one no one is
    signed in to where someone was, an answer that does not say whose it is where that was known, or one that is only
    what is built into the program ("built_in"), knows less: what it names is added ("aside"), and nothing is taken away
    for it. A program whose list is not all it runs ("whole": False) never takes a model away: one it stopped naming is
    kept as an earlier one. A model that is gone is "sure" to be no longer offered only where the same sign-in had it in
    its own list, and only while that one is signed in."""
    named, signed_in, whole = answer["models"], bool(answer.get("signed_in", True)), answer.get("whole", True)
    models, whose = named[:MOST], answer.get("whose") or ""
    same = bool(whose) and whose == before.get("whose")
    had, gone = before.get("models") or [], before.get("gone") or {}
    lines, current = {m["id"]: m["alias"] for m in had if m.get("alias")}, {m.get("alias") for m in models}
    models = [m if m.get("alias") or m["id"] not in lines else  # (a model keeps its line's name; the name moved on: an earlier one)
              {**m, "alias": lines[m["id"]], **({"earlier": True} if lines[m["id"]] in current else {})} for m in models]
    listed = {m["id"] for m in named}  # (all of them: one past the most that are kept is not gone)
    if whose and not same:
        gone = {i: {k: v for k, v in was.items() if k != "sure"} for i, was in gone.items()}
    past = [{k: v for k, v in m.items() if k not in ("default", "tiers")} | {"earlier": True} for m in had if m["id"] not in listed]
    if had and (numbers(said_by) < numbers(before.get("version") or "") or signed_in < bool(before.get("signed_in"))
                or whole and bool(before.get("whose")) and answer.get("whose") is None or bool(answer.get("built_in"))):
        known = {m["id"] for m in had} | set(gone)
        more = [m for m in models if m["id"] not in known]
        more = [{k: v for k, v in m.items() if k not in (("default",) if whole else ("default", "tiers"))}
                | ({"aside": True} if whole else {"earlier": True}) for m in more]
        return {**before, "models": [*had, *more], **({"gone": gone} if gone else {})}
    if whole:
        gone = gone if same else {i: {k: v for k, v in was.items() if k != "sure"} for i, was in gone.items()}
        gone |= {m["id"]: {"name": m.get("name") or m["id"], "version": said_by, "at": int(now),
                           **{k: m[k] for k in ("efforts", "effort") if k in m},  # (its levels: a choice of it keeps its own)
                           **({"sure": True} if same and not m.get("aside") else {})} for m in past}
        past = []
    return {"version": said_by, "signed_in": signed_in, "models": [*models, *past][:MOST], **({"whose": whose} if whose else {}),
            "gone": {k: v for k, v in gone.items() if k not in listed}}


def installed(named: dict | None = None) -> dict[str, str]:
    out = {}
    for program, (variable, command) in PROGRAMS.items():
        path = (named or {}).get(program) or os.environ.get(variable) or command
        found = shutil.which(os.path.expanduser(path))
        if found and os.path.realpath(found) != os.devnull:
            out[program] = found
    return out


def asked_at(file: Path) -> float:
    """When the programs were last asked, 0.0 for never. (An answer that joined by itself makes the file, empty: that
    was no asking, and the programs of a new computer are asked at once.)"""
    try:
        kept = os.stat(f"{file}.asked")
        return kept.st_mtime if kept.st_size else 0.0
    except OSError:
        return 0.0


def refresh(file: Path, *, programs: dict | None = None, local: str = "", older_than: float = 0.0) -> dict:
    """Ask every program that is here, side by side, and keep what they said: {program: "" or why it gave no list}. One
    asker at a time; a second one leaves. The file is written only when an answer changes it."""
    file = Path(file)
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(f"{file}.asked", "a", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW, 0o600)) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return {}
        if older_than and 0 <= time.time() - asked_at(file) < older_than and file.exists():
            return {}
        answers, reasons = {}, {}

        def ask(program: str, question, target: str) -> None:
            until = time.monotonic() + WAIT  # (one deadline for all of it: when it is over, what was started is ended)
            try:
                said_by = version(target, WAIT / 2) if program != LOCAL else ""
                answer = question(target, max(0.01, until - time.monotonic()))
                if not answer["models"]:
                    raise NoAnswer("its list is empty")
                answers[program], reasons[program] = (answer, said_by), ""
            except NoAnswer as error:
                reasons[program] = str(error)
            except Exception as error:  # noqa: BLE001 (an answer of another shape: no list, and what is kept stays)
                reasons[program] = type(error).__name__

        asking = [threading.Thread(target=ask, args=(p, ASK[p], path), daemon=True) for p, path in installed(programs).items()]
        if local:
            asking.append(threading.Thread(target=ask, args=(LOCAL, ask_local, local), daemon=True))
        for thread in asking:
            thread.start()
        for thread in asking:
            thread.join(WAIT + 10)  # (each ends by its own deadline before this, and ends its program with it)
        _write(file, dict(answers))
        if not os.fstat(lock.fileno()).st_size:
            lock.write("asked\n")
            lock.flush()
        os.utime(f"{file}.asked")
        return reasons


def _write(file: Path, answers: dict) -> bool:
    """These answers ({program: (answer, version)}) join what is kept, whole or not at all; the same again writes nothing."""
    before, now = read(file), time.time()
    after = {**before, **{p: joined(before.get(p) or {}, answer, said_by, now) for p, (answer, said_by) in answers.items()}}
    if after == before:
        return False
    handle, temporary = tempfile.mkstemp(prefix=".native-models-", dir=file.parent)
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump({"programs": after}, out, indent=1, sort_keys=True)
        out.write("\n")
    os.replace(temporary, file)
    return True


def keep(file: Path, program: str, answer: dict, said_by: str = "") -> bool:
    """An answer someone else already has (a conversation that started the program itself) joins the kept list, so it is
    never asked for twice. Whether it changed anything; left out while a refresh is writing."""
    file, said_by = Path(file), said_by or answer.get("version") or ""
    if not answer.get("models") or not numbers(said_by):
        return False
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(f"{file}.asked", "a", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW, 0o600)) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return _write(file, {program: (answer, said_by)})


# -- For a process that stays: the list as it is now, and a fresh one behind it --

_seen: dict = {"key": None, "programs": {}}


def offered() -> dict:
    """The kept list, read again when its file changed."""
    file = kept_file()
    try:
        key = (str(file), os.stat(file).st_mtime_ns) if file else None
    except OSError:
        key = None
    if key != _seen["key"]:
        _seen.update(programs=read(file) if key else {}, key=key)
    return _seen["programs"]


def fast_tier(program: str, native_model: str) -> str:
    """The faster tier this program itself says this model has, when the owner chose fast replies for this model
    (WPR_<PROGRAM>_FAST: the ids of such models, with commas between them), else "". It can use more of a plan or cost
    money: off until it is chosen, and never carried over to another model."""
    if native_model not in os.environ.get(f"WPR_{program.replace('-', '_').upper()}_FAST", "").split(","):
        return ""
    models = (offered().get(program) or {}).get("models") or ()
    return next((m["tiers"][0]["id"] for m in models if m["id"] == native_model and m.get("tiers")), "")


def instead_of(program: str, chosen: str) -> dict:
    """The model this program itself puts first, where the chosen one is certain to be gone ("sure"): what a run on this
    computer's own sign-in is asked for then. {} for any doubt. The choice stays where it is written, and holds again when
    the program names that model again."""
    kept = offered().get(program) or {}
    if not ((kept.get("gone") or {}).get(chosen) or {}).get("sure"):
        return {}
    return next((m for m in kept["models"] if m.get("default") is True), {})


def refresh_soon() -> bool:
    """A fresh list behind the answer being given now, when the kept one is old. WPR_NATIVE_MODELS_ASK=0: this process
    only reads the list (another one asks, or none does)."""
    file = kept_file()
    if file is None or os.environ.get("WPR_NATIVE_MODELS_ASK") == "0" or 0 <= time.time() - asked_at(file) < FRESH:
        return False
    threading.Thread(target=refresh, args=(file,), kwargs={"older_than": FRESH}, name="native-models", daemon=True).start()
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the installed agent programs which models they offer.")
    parser.add_argument("--file", required=True)
    parser.add_argument("--older-than", type=float, default=0.0)
    parser.add_argument("--program", action="append", default=[], metavar="NAME=PATH")
    parser.add_argument("--local", default="", metavar="URL")
    asked = parser.parse_args()
    reasons = refresh(Path(asked.file), programs=dict(p.split("=", 1) for p in asked.program), local=asked.local,
                      older_than=asked.older_than)
    print(json.dumps({"reasons": reasons, "programs": read(Path(asked.file))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
