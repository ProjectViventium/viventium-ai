"""Before a Claude Code Worker starts on this Mac: a count that shows the installed Claude Code leaves his own Claude
sign-in alone there.

Workers on this Mac run in an xPerfect place of their own, on an explicit endpoint with its own token: they never use a
Claude sign-in. ./vx gives that place two locks. A credential folder of its own (CLAUDE_SECURESTORAGE_CONFIG_DIR):
Claude Code then names each keychain item it asks for after that folder ("Claude Code-credentials-" and 8 characters of
the folder's hash), never his ("Claude Code-credentials", "Claude Code"). And Light's `security` first in its PATH
(brain/keychain-guard), which answers any Claude Code item as not there. Both rest on how Claude Code reaches the
keychain, and Claude Code updates itself. So the program that place runs is counted once for each build of it (its
file's path, size and time), before the first Claude Code Worker there: started as xPerfect's own check starts it (the
place's folder) and as a Worker starts (its own home's .claude: xPerfect gives a Worker no other folder), with a
`security` in the guard's place that writes down each call (never an item's data) and refuses it, a made-up home and
token, and a loopback port nobody answers on. No model, no account, never the keychain; about 2 s. It holds only on the
pattern measured from Claude Code: every call is a form Claude Code was measured to use (its item read by
`find-generic-password -a <user> -w -s <item>`, written by `add-generic-password -U -a <user> -s <item> -X <data>` on
the input of `security -i`), naming an item of one of the place's own folders (the one its checks use, or the Worker's
own .claude): "Claude Code-credentials-" or "Claude Code-" and the 8 characters Claude Code adds for that folder, the
SHA-256 of its path, as given or with its links resolved; and the Worker's own item is asked at least once (the
folder a call names tells its start, never when it comes: a check's calls may come late). Anything else does not hold:
one of his items, a plain, renamed or other folder's item, a form or command not measured, a dump, or no call. A
Worker's start that asked none no longer reaches the keychain through its PATH, where the guard stands, and the folder
would be its only lock. Either way no Claude Code Worker starts on this Mac, the job says why in plain words, and the
next start counts again; a count that holds is kept until the program changes.
Its limit: a call to a `security` by its full path is not seen (a program that made only such calls asks none, and is
caught; one that mixes them with calls by name is not).
A place ./vx did not give the guard (the online one, which uses his sign-ins as it must) is never counted.

This guards Claude Code's own handling of its sign-in. It is not a wall against a Worker that sets out to read a
keychain: that is the access any program he runs has.

    python -m brain.keychain_count STATE     count the program STATE's place runs now; prints what it found
"""
import hashlib
import json
import logging
import os
import pwd
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

GUARD = os.path.join("brain", "keychain-guard")  # (the folder ./vx puts first in the place's PATH)
CHECKED = "claude-checked.json"  # the last count that held, in the place's own folder
FIRST = 8.0  # s: the most a count waits for the program's first call
AFTER = 1.5  # s: how long it still listens after that call
# Its typed reasons: the program asked for none at all (the guard cannot see it), for one of the user's items, or in a way
# not measured (a form, a command or an item that is not the measured pattern)
UNSEEN, HIS, UNMATCHED = "claude_keychain_unseen", "claude_keychain_his", "claude_keychain_unmatched"
WORDS = {UNSEEN: "Claude Code {} on this Mac no longer lets Viventium AI check that it leaves your own Claude sign-in "
                 "alone, so Workers on this Mac stay off",
         HIS: "Claude Code {} on this Mac asked for your own Claude sign-in in its check, so Workers on this Mac stay "
              "off",
         UNMATCHED: "Claude Code {} on this Mac asked the keychain in a way Viventium AI has not checked, so Workers on "
                    "this Mac stay off"}
_SUFFIX = re.compile(r"-[0-9a-f]{8}$")
_OWN = re.compile(r"Claude Code(?:-credentials)?-([0-9a-f]{8})")  # (a folder's own item, as measured)
_ONE = threading.Lock()  # (one count at a time in this process)

# The `security` the count puts in the guard's place: each call written down as its words (an item's data hidden),
# each command on its standard input too, where `security -i` or -p reads them; then refused as an item not there.
STAND_IN = r'''
import json, shlex, sys
LOG, WORDS = sys.argv[1], sys.argv[2:]
def skip(word):  # (-p takes a value: the rest of its word, or the next word when it ends the word, as getopt reads)
    return 2 if len(word) > 1 and word[-1] == "p" else 1
def hidden(words):
    out, data = [], False
    at = 0
    while at < len(words) and words[at].startswith("-"):
        at += skip(words[at])
    if not words[at:] or not words[at].startswith("add-"):
        return list(words)  # (only a write carries an item's data: -w or -X)
    for word in words:
        if data:
            out.append("<data>"); data = False; continue
        if word in ("-X", "-w"):
            data = True
        elif word[:2] in ("-X", "-w") and len(word) > 2:
            word = word[:2] + "<data>"
        out.append(word)
    return out
calls, at, interactive = [{"argv": hidden(WORDS)}], 0, False
while at < len(WORDS) and WORDS[at].startswith("-"):
    word = WORDS[at]
    interactive = interactive or "p" in word[1:] or "i" in word[1:]
    at += skip(word)
if interactive:
    for line in sys.stdin.buffer.read(65537).decode("ascii", "replace").splitlines():
        try:
            words = shlex.split(line)
        except ValueError:
            words = line.split()
        if words:
            calls.append({"stdin": hidden(words)})
with open(LOG, "a") as f:
    for call in calls:
        f.write(json.dumps(call) + "\n")
sys.stderr.write("security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain.\n")
sys.exit(44)
'''


class Refused(RuntimeError):
    """No Claude Code Worker starts on this Mac: the program's count did not hold (failure_class: UNSEEN or HIS)."""

    def __init__(self, words: str, failure_class: str) -> None:
        super().__init__(words)
        self.failure_class = failure_class


def _normal(text: str) -> str:
    return text.translate({ord(c): None for c in "\"'\\"}).lower()


def _command(words: list[str]) -> tuple[str, list[str]]:
    """One command's verb and the words after it (past `security`'s own options; -p takes the rest of its word, or the
    word after it when it ends its word, as getopt reads)."""
    at = 0
    while at < len(words) and words[at].startswith("-"):
        at += 2 if len(words[at]) > 1 and words[at][-1] == "p" else 1
    return (words[at], words[at + 1:]) if at < len(words) else ("", [])


def _own(words: list[str], user: str, stdin: bool) -> str | None:
    """The suffix of the place's own item that one call names in a form Claude Code was measured to use; "" for the
    `security -i` call itself (its commands are on its input, each a call of its own); None for any other call."""
    if not stdin and words == ["-i"]:
        return ""
    if stdin and len(words) == 8 and words[:3] == ["add-generic-password", "-U", "-a"] and words[3] == user \
            and words[4] == "-s" and words[6:] == ["-X", "<data>"]:
        item = words[5]
    elif not stdin and len(words) == 6 and words[:2] == ["find-generic-password", "-a"] and words[2] == user \
            and words[3:5] == ["-w", "-s"]:
        item = words[5]
    else:
        return None
    match = _OWN.fullmatch(item)
    return match.group(1) if match else None


def suffixes(folder: str) -> set[str]:
    """The 8 characters Claude Code adds to its items' names for a credential folder: the SHA-256 of the folder's
    path, as given or with its links resolved. None for no folder (its items are then his own)."""
    return {hashlib.sha256(p.encode()).hexdigest()[:8] for p in {folder, os.path.realpath(folder)}} if folder else set()


def matched(calls: list[dict], user: str, own: set[str]) -> tuple[list[str], list[str]]:
    """The calls that are not the measured pattern for the place's own folders (own: their suffixes), each as its
    words (an item's data hidden); and the suffix each other call names ("" for `security -i` itself)."""
    found, named = [], []
    for call in calls:
        stdin = "stdin" in call
        words = (call.get("stdin") if stdin else call.get("argv")) or []
        suffix = _own(words, user, stdin)
        if suffix is None or (suffix and suffix not in own):
            found.append(" ".join(words) or "(no words)")
        else:
            named.append(suffix)
    return found, named


def _names(rest: list[str]) -> list[str]:
    """Each item a command names by service or label (-s, -l; alone or joined to the name)."""
    found = []
    for at, word in enumerate(rest):
        if word in ("-s", "-l") and at + 1 < len(rest):
            found.append(rest[at + 1])
        elif word[:2] in ("-s", "-l") and len(word) > 2:
            found.append(word[2:])
    return [_normal(name) for name in found if name]


def his(words: list[str]) -> bool:
    """Whether one call (its words, or one command of its standard input) could reach his own sign-in: a dump of the
    keychain, a generic item named by neither service nor label, or a Claude Code item with no folder's suffix."""
    verb, rest = _command(words)
    named = _names(rest)
    if verb == "dump-keychain" or ("generic-password" in verb and not named):
        return True
    if "claude code" not in _normal(" ".join(words)):
        return False
    claude = [name for name in named if "claude code" in name]
    return not claude or any(not _SUFFIX.search(name) for name in claude)


def place(state: Path) -> dict | None:
    """The settings of the place in STATE for its Workers (its config's env), when ./vx gave it the guard; else None."""
    try:
        env = json.loads((Path(state) / "config.json").read_text()).get("env") or {}
    except (OSError, ValueError, AttributeError):
        return None
    first = str(env.get("PATH", "")).split(os.pathsep)[0]
    return env if first.endswith(os.sep + GUARD) else None


def program(env: dict) -> str:
    """The Claude Code that place's Workers run (WPR_CLAUDE_CODE_BIN, or `claude` on its PATH past the guard)."""
    binary = env.get("WPR_CLAUDE_CODE_BIN") or os.environ.get("WPR_CLAUDE_CODE_BIN") or "claude"
    path = os.pathsep.join(p for p in str(env.get("PATH", "")).split(os.pathsep)[1:] if p)
    return shutil.which(binary, path=path or None) or ""


def build(found: str, env: dict) -> dict:
    """Which build of the program this is: its file (where it leads), size and time, and the place's own folder."""
    info = os.stat(found)
    return {"program": os.path.realpath(found), "size": info.st_size, "mtime_ns": info.st_mtime_ns,
            "store": str(env.get("CLAUDE_SECURESTORAGE_CONFIG_DIR", ""))}


def _calls(asked: Path) -> list[dict]:
    try:
        return [json.loads(line) for line in asked.read_text().splitlines() if line.strip()]
    except (OSError, ValueError):
        return []


def _run(command: list[str], env: dict, work: Path, asked: Path, wait: float, said: bool = False) -> str:
    """Start the program; stop it once it has asked and AFTER passed, when it ends, or after WAIT with no call.
    said: what it printed is kept (its version), else let go."""
    child = subprocess.Popen(command, env=env, cwd=str(work), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE if said else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    end, heard, before = time.monotonic() + wait, None, len(_calls(asked))
    while child.poll() is None and time.monotonic() < end:
        if heard is None and len(_calls(asked)) > before:
            heard = time.monotonic()
            end = min(end, heard + AFTER)
        time.sleep(0.1)
    if child.poll() is None:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
    out = child.communicate(timeout=10)[0] if child.stdout else b""
    return out.decode("utf-8", "replace")


def count(found: str, env: dict, wait: float | None = None) -> dict:
    """Count one program's keychain calls (env: the place's settings), started as xPerfect's own capability check
    starts it (the place's own folder, no home of a Worker's) and as a Worker starts (its own home's .claude: xPerfect
    gives a Worker no other folder). Only the Worker's start must ask, its own item: a check may come to ask
    nothing."""
    wait = FIRST if wait is None else wait
    with tempfile.TemporaryDirectory(prefix="claude-count-") as folder:
        work = Path(folder)
        asked, stand = work / "asked.jsonl", work / "stand-in"
        home = work / "home"
        (home / ".claude").mkdir(parents=True)
        stand.mkdir()
        (work / "stand_in.py").write_text(STAND_IN)
        tool = stand / "security"
        tool.write_text("#!/bin/sh\nexec " + " ".join(shlex.quote(str(p)) for p in (
            sys.executable, "-I", work / "stand_in.py", asked)) + ' "$@"\n')
        tool.chmod(0o700)
        with socket.socket() as probe:  # (a loopback port nobody answers on: the Worker's endpoint)
            probe.bind(("127.0.0.1", 0))
            closed = probe.getsockname()[1]
        user = pwd.getpwuid(os.getuid()).pw_name
        rest = [p for p in str(env.get("PATH", "")).split(os.pathsep) if p and not p.endswith(os.sep + GUARD)]
        store = str(env.get("CLAUDE_SECURESTORAGE_CONFIG_DIR", ""))
        base = {"HOME": str(home), "USER": user, "LOGNAME": user, "LANG": "en_US.UTF-8", "TMPDIR": str(work),
                "PATH": os.pathsep.join([str(stand), *rest]), "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{closed}",
                "ANTHROPIC_AUTH_TOKEN": "made-up", "DISABLE_AUTOUPDATER": "1",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        checked = {**base, **({"CLAUDE_SECURESTORAGE_CONFIG_DIR": store} if store else {})}
        worker = {**base, "CLAUDE_CONFIG_DIR": str(home / ".claude")}
        own = {"checks": suffixes(store), "worker": suffixes(worker["CLAUDE_CONFIG_DIR"])}  # (each start's folder)
        version = _run([found, "--version"], checked, work, asked, 5.0, said=True).strip().splitlines()
        by_version = len(_calls(asked))
        _run([found, "--help"], checked, work, asked, min(5.0, wait))
        by_check = len(_calls(asked))
        _run([found, "-p", "ok", "--output-format", "stream-json", "--verbose"], worker, work, asked, wait)
        calls = _calls(asked)
    words = [call.get("argv") or call.get("stdin") or [] for call in calls]
    mine = [w for w in words if not his(w)]
    found_his = [" ".join(w) for w in words if his(w)]
    others, named = matched(calls, user, own["checks"] | own["worker"])
    by_worker = [suffix for suffix in named if suffix in own["worker"]]  # (the Worker's start, by the folder it names)
    writes = [" ".join(w) for w in mine if _command(w)[0] in ("add-generic-password", "delete-generic-password")]
    # (a `security -i` call's own words name no item: its commands are on the lines after it)
    asks = [w for w in words if _command(w)[0]]
    held = bool(by_worker) and not found_his and not others
    return {"version": version[0] if version else "", "asked": len(asks), "by_version": by_version,
            "by_check": len([w for w in words[by_version:by_check] if _command(w)[0]]), "by_worker": len(by_worker),
            "his": found_his, "unmatched": others, "own": {k: sorted(v) for k, v in own.items()},
            "own_writes": writes, "held": held,
            "reason": "" if held else HIS if found_his else UNSEEN if not by_worker else UNMATCHED}


def ready(state) -> None:
    """Raises Refused when the program the place in STATE runs has not held its count (counted now if it changed)."""
    if state is None or (env := place(Path(state))) is None:
        return
    found = program(env)
    if not found:
        return  # (no Claude Code there: xPerfect says so itself)
    this = build(found, env)
    kept = Path(state) / CHECKED
    with _ONE:
        try:
            if json.loads(kept.read_text()).get("build") == this:
                return
        except (OSError, ValueError, AttributeError):
            pass
        result = count(found, env)
        log.info("Claude Code %s on this Mac, counted: %s asks, %s of his, %s not measured, %s own writes",
                 result["version"], result["asked"], len(result["his"]), len(result["unmatched"]),
                 len(result["own_writes"]))
        if result["held"]:
            partial = kept.with_name(kept.name + ".tmp")
            partial.write_text(json.dumps({"build": this, **result}))
            partial.chmod(0o600)
            os.replace(partial, kept)
            return
    version = re.sub(r"\s*\(Claude Code\)$", "", result["version"]) or "(its version unknown)"
    raise Refused(WORDS[result["reason"]].format(version), result["reason"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    settings = place(Path(sys.argv[1])) if len(sys.argv) > 1 else None
    if settings is None or not (claude := program(settings)):
        print("no place with Viventium AI's guard, or no Claude Code there")
        sys.exit(2)
    print(json.dumps({"build": build(claude, settings), **count(claude, settings)}))
