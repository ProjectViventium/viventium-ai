"""The few downloads outside package locks. Check bytes before publishing or executing them."""
import argparse
import contextlib
import email.utils
import errno
import fcntl
import hashlib
import http.client
import json
import math
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import signal
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.paths import data
MANIFEST = json.loads((ROOT / "core/downloads.json").read_text())


FIRST_VOICE = ("first-voice", "first-voice-speaker")  # what core/speaking.py speaks with
# GB a download leaves free; ROOM_NEEDED for what a talk cannot do without, as Whisper's file does (vx): setup lets a Mac in with
# 14 free and uses about 3 itself, and with 10 kept for these too such a Mac never heard anybody, and did not say why.
ROOM, ROOM_NEEDED = 10, 2
NEEDED = ("ears", "hearing", "turn-en", "turn-multilingual", *FIRST_VOICE)


def home():
    return data("state", ROOT) / "downloads"


def digest(path, kind="sha256"):
    made = hashlib.sha1(b"blob %d\0" % path.stat().st_size) if kind == "git" else hashlib.new(kind)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 << 20), b""):
            made.update(chunk)
    return made.hexdigest()


def matches(path, spec):
    try:
        return (any(k in spec for k in ("sha256", "sha512", "git")) and path.is_file() and not path.is_symlink()
                and ("size" not in spec or path.stat().st_size == spec["size"])
                and all(digest(path, k) == spec[k] for k in ("sha256", "sha512", "git") if k in spec))
    except OSError:
        return False


def shared_caches():
    """Read existing HF caches only. Keep the old location before vx sets its private cache."""
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    hf = Path(os.environ.get("HF_HOME") or base / "huggingface")
    paths = [os.environ.get(key) for key in ("VX_SHARED_HF_CACHE", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE",
                                             "TRANSFORMERS_CACHE")]
    paths.extend((hf / "hub", base / "huggingface/hub"))
    private = (home() / "hub").resolve()
    return list(dict.fromkeys(Path(p).expanduser().resolve() for p in paths if p and Path(p).resolve() != private))


def shared_file(spec, name, proof):
    """A name or revision is only a search hint; size and every digest are the verdict."""
    seen = set()
    for root in shared_caches():
        cache = root / ("models--" + spec["repo"].replace("/", "--"))
        candidates = [cache / "snapshots" / spec["revision"] / name]
        with contextlib.suppress(OSError):  # (a sudo once can have closed ~/.cache to the person, to look into as well: nothing is shared then)
            candidates.extend(sorted((cache / "snapshots").glob("*/" + name)))
            candidates.extend(cache / "blobs" / proof[k] for k in ("sha256", "git") if k in proof)
            candidates.extend(sorted((cache / "blobs").glob("*")))
        for candidate in candidates:
            try:
                source = candidate.resolve(strict=True)
                if source in seen or not source.is_relative_to(root):
                    continue
                seen.add(source)
                if matches(source, proof):
                    return source
            except OSError:
                continue
    return None


def seed(path, source, proof):
    """Publish independent verified bytes, with a hard link if cloning is unavailable. Never edit the source."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".seed-", dir=path.parent) as temp:
        pending = Path(temp) / "file"
        cloned = False
        if sys.platform == "darwin":
            cloned = subprocess.run(["/bin/cp", "-c", str(source), str(pending)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
        if not cloned:
            pending.unlink(missing_ok=True)
            try:
                os.link(source, pending)
            except OSError:
                shutil.copyfile(source, pending)
        if not matches(pending, proof):
            return False  # The shared file changed during the transfer; fetch a verified replacement instead.
        os.replace(pending, path)
    return True


def upgrade_report():
    """Read-only, network-free plan for an empty private cache. No refs, locks or receipts are written."""
    report = []
    for key, spec in MANIFEST["hf"].items():
        for name, proof in spec["files"].items():
            source = shared_file(spec, name, proof)
            report.append({"part": key, "file": name, "size": proof["size"],
                           "action": "seed" if source else "download"})
    return {"files": report, "download_bytes": sum(f["size"] for f in report if f["action"] == "download"),
            "seed_bytes": sum(f["size"] for f in report if f["action"] == "seed")}


def voice_status(value=None):
    path = home() / "voice.json"
    if value is None:
        try:
            return json.loads(path.read_text())["status"]
        except (OSError, ValueError, KeyError):
            return ""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".part")
    temporary.write_text(json.dumps({"status": value}))
    os.replace(temporary, path)


def one_writer(name):
    """Whoever fetches these files, one at a time: a second one waits here, then finds them. Held while this process lives."""
    path = home() / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(handle, fcntl.LOCK_EX)
    return handle


def first_voice(*, lock=False, again=False):
    """Whether her words wait for the voice every Mac has: it is being fetched now, and no try before this one failed. The
    process that fetches it takes the lock and holds it while it lives, so an answer is never left over from one that ended."""
    path = home() / "first-voice.lock"
    if lock:
        handle = one_writer("first-voice")
        os.ftruncate(handle, 0)
        os.write(handle, b"again" if again else b"")
        return handle
    try:
        with path.open("rb") as handle:
            if not handle.read():
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as error:
        return isinstance(error, BlockingIOError)
    return False


def first_voice_files(*, again=False):
    """Fetch them. Her first word waits for them, not for long (core/speaking.py's WAIT). After half a minute with less than
    1 KB a second (receive's measure too), whatever the connection is doing, nobody waits any more, in this talk or the next: the
    next voice speaks and this goes on beside it.
    again: such a try has ended already, and nobody waits for this one."""
    lock, over = first_voice(lock=True, again=again), threading.Event()

    def arrived():
        try:
            return sum(path.lstat().st_size for key in FIRST_VOICE for path in named(key).parents[1].rglob("*"))
        except OSError:  # (a whole file got its name just then)
            return 0

    def clock():
        had, since = arrived(), time.monotonic()
        while time.monotonic() - since < 30:
            time.sleep(1)
            if (have := arrived()) >= had + 30 * 1024:
                had, since = have, time.monotonic()
            had = min(had, have)  # (less than before: a file that did not match is fetched anew)
        over.set()
        os.write(lock, b"again")
    threading.Thread(target=clock, daemon=True).start()
    while True:
        try:
            for key in FIRST_VOICE:
                snapshot(key, report=True)
            return
        except (RetryDownload, DownloadStalled, urllib.error.URLError, ConnectionError, TimeoutError, http.client.HTTPException) as error:
            if over.is_set() or (isinstance(error, urllib.error.HTTPError) and refusal(error, report=False) != 1):
                raise
            time.sleep(5)


def to_come(*parts):
    """How many bytes of these files are not here yet: one that has begun counts as far as it is."""
    missing = 0
    for part in parts:
        for name, proof in MANIFEST["hf"][part]["files"].items():
            path = folder_of(part) / name
            if not path.is_file():
                begun = path.with_name(path.name + ".part")
                missing += proof["size"] - (begun.stat().st_size if begun.is_file() else 0)
    return missing


def no_room(*parts):
    """What a person can do where the rest of these files has no room; "" while it has, or once every file is here. (A transfer
    stops before it touches what stays free, so a disk that filled up on the way still has a little more than that.)"""
    try:
        missing = to_come(*parts)
        need = room(parts[0]) * 2**30 + missing
        return (f"The local voice needs {math.ceil(need / 1e9)} GB free on this Mac."  # (as Finder counts them)
                if missing > 0 and shutil.disk_usage(home()).free < need else "")
    except OSError:
        return ""


def _asked_again():
    """Whether her first voice is fetched again by itself: vx's loop for it is at work, or a server named a time (the keeper's)."""
    try:
        os.kill(int(data("logs/first-voice.pid", ROOT).read_text()), 0)
        return True
    except (OSError, ValueError):
        return data("logs/blocked-first-voice", ROOT).is_file()


def voice_notice():
    """What a person can use about her voice on this Mac: too little room, or a download that stopped. One on its way says
    nothing: she speaks meanwhile, or her words stand on the page until it is here."""
    from core import which_hearing
    if moved := which_hearing.told():
        return moved
    if os.environ.get("TTS") == "phonon":
        from core import speaking
        if speaking.here() or first_voice():
            return ""
        if full := no_room(*FIRST_VOICE):
            return full + " The backup voice is available."
        return ("The local voice download paused and will continue by itself. The backup voice is available." if _asked_again() else
                "The local voice download paused. The backup voice is available. Restart Viventium AI to retry.")
    if "mlx_local" not in (os.environ.get("TTS", ""), os.environ.get("TTS_FALLBACK", "")):
        return ""
    if voice_status() == "failed":
        if full := no_room("voice", "speech-tokenizer"):  # (a restart alone would stop at the same place)
            return full + " The backup voice is available."
        return "The local voice download paused. The backup voice is available. Restart Viventium AI to retry."
    return ""


class ToolUnavailable(ValueError):
    """A supported tool must start successfully before setup can use it."""


class Unverified(ValueError):
    """These bytes do not match the release."""


class DownloadSpace(OSError):
    """The current transfer reached its reserved space."""


class DownloadStalled(OSError):
    """A new transfer and a resume both stopped at the same point."""


class RetryDownload(OSError):
    """Another verified transfer can make progress without repeating setup."""


class TransferCut(RetryDownload):
    """A response began but did not deliver the rest of the file."""


# Why this Mac's own hearing could not come at the last try (main: logs/blocked-whisper). Her page says it, until bytes come.
HELD_UP = None

# Temporary failures permit a fresh connection. Other client errors need a change or a server delay.
RETRY_HTTP = (408, 421, 425, 500, 502, 503, 504)


def room(part):
    return ROOM_NEEDED if part in NEEDED else ROOM


ASKED = ""  # the server asked last: what a refusal's line in the log names


def note(part, error):
    """Why this part did not come, for "Save a report" (core/facts): one word, a number, and the server asked last."""
    try:
        from core import facts
    except ImportError:  # (it notes only: a download goes on without it)
        return
    word, number = facts.why(error)
    if isinstance(error, DownloadStalled):
        word = "stalled"
    elif isinstance(error, DownloadSpace) or getattr(error, "errno", None) == errno.ENOSPC:
        word = "space"
    elif isinstance(error, (ToolUnavailable, Unverified)):
        word = "program" if isinstance(error, ToolUnavailable) else "unverified"
    elif word == "other" and isinstance(error, OSError) and not isinstance(error, urllib.error.URLError):
        word, number = "file", error.errno
    facts.fact("download", part=part, why=word, n=number, at=ASKED or None,
               proxy=bool(ASKED and urllib.request.getproxies().get("https") and not urllib.request.proxy_bypass(ASKED)))


def receive(partial, url, spec, *, resume=True, keep=ROOM):
    global ASKED
    ASKED = urllib.parse.urlsplit(url).hostname
    offset = partial.stat().st_size if resume and partial.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={offset}-"} if offset else {})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            with contextlib.suppress(ImportError):
                from core import facts
                facts.reached(url, started, headers=getattr(response, "headers", None))
            if response.status == 206:
                if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                    raise Unverified("The server returned the wrong download range")
            else:
                offset = 0  # A server may ignore Range. Never append its full response.
            # A complete answer with the wrong size is not an interrupted connection.
            size, length = spec.get("size"), getattr(response, "length", None)
            if size is not None and length is not None and (
                    offset + length > size or (response.status == 200 and length != size)):
                raise Unverified(f"{partial.name} has the wrong size")
            with partial.open("ab" if offset else "wb") as handle:
                # A sized read can lose everything since the last full block on a timeout.
                since, received = time.monotonic(), 0
                while True:
                    try:
                        chunk = response.read1(1 << 20)
                    except (TimeoutError, ConnectionError, http.client.IncompleteRead) as error:
                        raise TransferCut("Download interrupted") from error
                    if not chunk:
                        break
                    if size is not None and handle.tell() + len(chunk) > size:
                        raise Unverified(f"{partial.name} is larger than expected")
                    handle.flush()  # Count short writes and other activity during a slow read.
                    if shutil.disk_usage(partial.parent).free < keep * 2**30 + len(chunk):
                        raise DownloadSpace(f"Keep at least {keep} GB free to download")
                    handle.write(chunk)
                    if HELD_UP:
                        HELD_UP.unlink(missing_ok=True)
                    # Match the bootstrap transfer. A trickle can keep a socket open indefinitely.
                    received += len(chunk)
                    now = time.monotonic()
                    if now - since >= 30:
                        if received < 1024 * (now - since):
                            raise TransferCut("Download stalled")
                        since, received = now, 0
            if getattr(response, "length", None):  # An early EOF can look like success on a sized read.
                raise TransferCut("Download interrupted")
    except urllib.error.HTTPError as error:
        with contextlib.suppress(ImportError):
            from core import facts
            facts.reached(url, started, headers=error.headers, error=error)
        if offset and error.code in (400, 412, 416):
            partial.unlink(missing_ok=True)
        elif error.code not in RETRY_HTTP or (error.headers and error.headers.get("Retry-After")):
            raise
        raise RetryDownload(f"Download interrupted (HTTP {error.code})") from error
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        with contextlib.suppress(ImportError):
            from core import facts
            facts.reached(url, started, error=error)
        raise
    finally:
        # urllib records the next request before connecting, even when that connection never answers.
        if redirects := getattr(request, "redirect_dict", None):
            ASKED = urllib.parse.urlsplit(next(reversed(redirects))).hostname
    if not matches(partial, spec):
        if size is not None and partial.stat().st_size < size:
            if response.status == 200 and response.chunked:
                raise Unverified(f"{partial.name} has the wrong size")
            raise TransferCut(f"{partial.name} was interrupted")
        raise Unverified(f"{partial.name} did not verify")


def fetch(path, url, spec, *, keep=ROOM):
    """Only publish verified bytes. Retry this file first, before restarting all of setup."""
    if matches(path, spec):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    if partial.is_symlink() or (partial.is_file() and partial.stat().st_nlink > 1):
        partial.unlink()
    retried_clean, resume, stopped_at = False, True, None
    for attempt in range(3):
        if matches(partial, spec):  # Interrupted between the final write and publication.
            break
        if "size" in spec and partial.exists() and partial.stat().st_size >= spec["size"]:
            partial.unlink()
        try:
            receive(partial, url, spec, resume=resume, keep=keep)
            break
        except Unverified:
            partial.unlink(missing_ok=True)
            if retried_clean or attempt == 2:
                raise
            retried_clean = True  # One immediate clean request. Never loop on a wrong file.
        except urllib.error.HTTPError:
            raise  # A permanent refusal or an explicit wait belongs to the caller.
        except (RetryDownload, urllib.error.URLError, ConnectionError, TimeoutError, http.client.HTTPException) as error:
            if isinstance(error, urllib.error.URLError) and isinstance(error.reason, ssl.SSLCertVerificationError):
                raise error.reason from error  # Keep certificate checks on. A different network can help.
            if matches(partial, spec):  # The connection closed after the last byte.
                break
            resume = True
            if isinstance(error, TransferCut) and partial.is_file():
                saved = partial.stat().st_size
                if stopped_at is not None and saved <= stopped_at:
                    if attempt == 2:
                        raise DownloadStalled("The download kept stopping at the same point") from error
                    # A server can ignore Range and truncate every reply. Give a fresh connection
                    # one full request. Keep the prefix until that connection actually answers.
                    resume = False
                    continue
                stopped_at = saved
            if attempt == 2:
                raise
            if attempt:
                time.sleep(1)
    os.replace(partial, path)


def folder_of(key):
    """Where this release's files of a model stand, once snapshot() has checked every one."""
    spec = MANIFEST["hf"][key]
    return home() / "hub" / ("models--" + spec["repo"].replace("/", "--")) / "snapshots" / spec["revision"]


def named(key):
    """The file that names the revision of these files that is here whole."""
    spec = MANIFEST["hf"][key]
    return folder_of(key).parents[1] / "refs" / spec["alias"]


def snapshot(key, *, check=False, report=False):
    spec = MANIFEST["hf"][key]
    folder = folder_of(key)
    alias = named(key)
    bad = [name for name, proof in spec["files"].items() if not matches(folder / name, proof)]
    # Never leave a default/tag reference pointing at a partial or changed snapshot.
    if bad:
        if not check:
            alias.unlink(missing_ok=True)
        else:
            raise ValueError(f"{key} did not verify")
    if check:
        if alias.read_text() != spec["revision"]:
            raise ValueError(f"{key} has the wrong revision")
        return folder
    bad = [name for name in bad if not ((source := shared_file(spec, name, spec["files"][name]))
                                      and seed(folder / name, source, spec["files"][name]))]
    if bad:
        print(f"  download: {key}", flush=True)
        if report and key in ("voice", "speech-tokenizer"):
            voice_status("downloading")
    for name in bad:
        url = f"{spec.get('origin', 'https://huggingface.co')}/{spec['repo']}/resolve/{spec['revision']}/{name}"
        fetch(folder / name, url, spec["files"][name], keep=room(key))
    # Check every file, including a previous cache hit, before the library can resolve its alias.
    if any(not matches(folder / name, proof) for name, proof in spec["files"].items()):
        raise ValueError(f"{key} did not verify")
    alias.parent.mkdir(parents=True, exist_ok=True)
    temporary = alias.with_name(alias.name + ".part")
    temporary.write_text(spec["revision"])
    os.replace(temporary, alias)
    return folder


TURN_MODELS = "VX_TURN_MODELS"  # (the answer of the process that checked, for the processes started from it)


def turn_models():
    """Whether both turn models are whole, checked once in a start of her voice. macOS starts LiveKit's inference process
    and her conversation processes by spawn, and each runs call/agent.py again from the top: each of them would hash
    the same 480 MB again on the way to 'registered'. The first process checks and leaves its answer in its environment;
    the processes started from it take that answer, so all of them agree."""
    if (known := os.environ.get(TURN_MODELS)) in ("0", "1"):
        return known == "1"
    try:
        snapshot("turn-en", check=True)
        snapshot("turn-multilingual", check=True)
    except (OSError, ValueError):
        os.environ[TURN_MODELS] = "0"
        return False
    os.environ[TURN_MODELS] = "1"
    return True


def unpack(archive, destination):
    with tarfile.open(archive) as package:
        # Works with Apple's bootstrap Python too. No links, devices, parent paths or special permission bits.
        for member in package.getmembers():
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts or not (member.isfile() or member.isdir()):
                raise ValueError("Unexpected archive path or file type")
        for member in package.getmembers():
            target = destination / member.name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with package.extractfile(member) as source, target.open("wb") as handle:
                    shutil.copyfileobj(source, handle)
                target.chmod(member.mode & 0o777)


def files(folder, *, hashes=True):
    found = {}
    for base, directories, names in os.walk(folder):
        directories[:] = sorted(d for d in directories if d not in {".git", ".venv", "__pycache__", "node_modules"})
        for name in directories[:]:
            p = Path(base) / name
            if p.is_symlink():
                found[p.relative_to(folder).as_posix()] = {"symlink": os.readlink(p)}
                directories.remove(name)
        for name in sorted(names):
            p = Path(base) / name
            if name in {".git", ".verified.json"}:
                continue
            if p.is_symlink():
                found[p.relative_to(folder).as_posix()] = {"symlink": os.readlink(p)}
            elif p.is_file():
                found[p.relative_to(folder).as_posix()] = (
                    {"sha256": digest(p), "executable": bool(p.stat().st_mode & 0o111)} if hashes else
                    {"size": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns, "executable": bool(p.stat().st_mode & 0o111)})
    return found


def harness_ready(name, *, full=False):
    folder = ROOT / "tools/harnesses" / name
    try:
        proof = json.loads((folder / ".verified.json").read_text())
        pin = MANIFEST["harnesses"][name]
        return (proof["pin"] == pin["platforms"][platform.machine()] and proof["stat"] == files(folder, hashes=False)
                and (not (full or data("logs/.programs-missing", ROOT).exists()) or proof["files"] == files(folder))
                and (folder / proof["binary"]).is_file()
                and (ROOT / "tools/harnesses/bin" / name).resolve() == (folder / proof["binary"]).resolve())
    except (OSError, ValueError, KeyError):
        return False


def shared_tool(name, *, checking=False):
    found = shutil.which(name)
    if found and not Path(found).resolve().is_relative_to((ROOT / "tools").resolve()):
        if not checking and data("logs/.programs-missing", ROOT).exists():
            tried = home() / f"shared-{name}.json"
            try:
                proof = json.loads(tried.read_text())
                if proof["path"] != found or not proof["version"] or Path(found).stat().st_mtime_ns > tried.stat().st_mtime_ns:
                    return ""
            except (OSError, ValueError, KeyError, TypeError):
                return ""
        return found
    return ""


def tool_version(program):
    """What a command says its version is, "" when it fails. One that gave no answer in time is asked once more with a
    longer wait before it counts as broken: these are programs of hundreds of MB, and the first start on a small, busy
    Mac loads all of it."""
    for wait in (15, 60):
        try:
            result = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=wait,
                                    stdin=subprocess.DEVNULL)
            return result.stdout.strip() if not result.returncode else ""
        except subprocess.TimeoutExpired:
            continue
        except (OSError, subprocess.SubprocessError, UnicodeError):
            break
    return ""


def older_codex(version):
    """Earlier clients lack isolated dynamic tools. They still work for their own Worker tasks."""
    fields = version.split()
    if len(fields) != 2 or fields[0] != "codex-cli":
        return False
    try:
        parts = tuple(map(int, fields[1].split(".")[:2]))
    except ValueError:
        return False
    return len(parts) == 2 and parts < (0, 179)


def version_for_her(name, program):
    """tool_version, "" too for a Claude Code from before --safe-mode, the youngest option she gives it: ours goes beside it."""
    version = tool_version(program)
    parts = version.split(" ")[0].split(".")
    old = name == "claude" and len(parts) == 3 and all(p.isdigit() for p in parts) and tuple(map(int, parts)) < (2, 1, 169)
    return "" if old else version


def preferred_names():
    """The only allowed overrides point to this release's own verified worker commands."""
    directory = ROOT / "tools/harnesses/preferred"
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ToolUnavailable("Invalid private command folder")
    entries = list(directory.iterdir()) if directory.exists() else []
    if any(entry.name not in {"claude", "codex"} or not entry.is_symlink()
           or entry.readlink() != Path("..") / "bin" / entry.name for entry in entries):
        raise ToolUnavailable("The private command folder contains an unexpected entry")
    return [entry.name for entry in entries]


def harness(name):
    shared = shared_tool(name, checking=True)
    private = ROOT / "tools/harnesses"
    # Only the broken tool may take precedence over a shared one. A healthy sibling keeps its own path.
    preferred = private / "preferred" / name
    target = Path("..") / "bin" / name
    preferred_names()
    if shared:
        version = version_for_her(name, shared)
        if version:
            if preferred.is_symlink() and preferred.readlink() == target:
                preferred.unlink()
            home().mkdir(parents=True, exist_ok=True)
            (home() / f"shared-{name}.json").write_text(json.dumps({"path": shared, "version": version}))
            if name == "codex" and older_codex(version):
                # Optional chat compatibility. Leave the user's command and the Workers' PATH alone.
                try:
                    install_harness(name)
                except (OSError, ValueError, KeyError, tarfile.TarError, http.client.HTTPException):
                    print("The Codex chat helper is unavailable. Other chat connections still work.", file=sys.stderr)
            return
        (home() / f"shared-{name}.json").unlink(missing_ok=True)
    install_harness(name)
    if shared or preferred.is_symlink():
        if not tool_version(private / "bin" / name):
            (private / name / ".verified.json").unlink(missing_ok=True)
            raise ToolUnavailable(f"{name} could not report its version")
        if shared and not preferred.is_symlink():
            preferred.parent.mkdir(exist_ok=True)
            preferred.symlink_to(target)


def install_harness(name):
    if harness_ready(name, full=True):
        return
    # One writer of a program's files at a time: a start, a press on Connect, Settings and what comes later can all want
    # it at once. The next one waits, then finds it whole or goes on from what is there. A lock ends with its process.
    home().mkdir(parents=True, exist_ok=True)
    with (home() / (name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        fetch_harness(name)


def fetch_harness(name):
    if harness_ready(name, full=True):
        return
    try:
        pin = MANIFEST["harnesses"][name]["platforms"][platform.machine()]
    except KeyError as error:
        raise ToolUnavailable(f"No verified {name} for this Mac") from error
    archive = home() / (name + ".tgz")
    print(f"  download: {name}", flush=True)
    fetch(archive, pin["url"], pin)
    parent = ROOT / "tools/harnesses"
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".install-", dir=parent) as temp:
        stage = Path(temp) / name
        stage.mkdir()
        unpack(archive, stage)
        candidates = [p for p in stage.rglob("*") if p.name in (name, name + ".exe")
                      and p.is_file() and p.stat().st_mode & 0o111]
        if len(candidates) != 1:
            raise ToolUnavailable(f"{name} has no unique executable")
        binary = candidates[0].relative_to(stage).as_posix()
        proof = {"pin": pin, "binary": binary, "files": files(stage), "stat": files(stage, hashes=False)}
        (stage / ".verified.json").write_text(json.dumps(proof))
        # No entry point becomes visible before the whole verified archive is in place.
        into = parent / name
        if into.exists():
            shutil.rmtree(into)
        os.replace(stage, into)
        link = parent / "bin" / name
        link.parent.mkdir(exist_ok=True)
        pending = link.with_name(name + ".part")
        pending.unlink(missing_ok=True)
        pending.symlink_to(Path("..") / name / binary)
        os.replace(pending, link)
    if not harness_ready(name, full=True):
        raise Unverified(f"{name} did not verify")
    # macOS looks at a program the first time it runs, and at one of this size that takes a while: run once for its version
    # beside everything (as her call server is, in vx), so that it is over before somebody presses Connect.
    subprocess.Popen(["/usr/bin/nice", "-n", "10", "/usr/bin/perl", "-e", "alarm shift; exec @ARGV", "120", link, "--version"], cwd="/",
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def xperfect_proof(root=ROOT, pin=None):
    proof = json.loads((root / "brain/xperfect.files.json").read_text())
    kept = (root / "brain/xperfect.pin").read_text().strip() if (root / "brain/xperfect.pin").exists() else None
    pin = pin or kept or subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD:brain/xperfect"], text=True).strip()
    patches = {p.name: {"sha256": digest(p)} for p in sorted((root / "brain/patches").glob("xperfect-*.patch"))}
    if pin != proof["pin"] or (kept is not None and kept != pin) or patches != proof["patches"]:
        raise ValueError("The Workers' file list does not match their pin and patches")
    return proof


def git_here():
    """Whether git is really on this Mac: without Apple's developer tools, theirs only opens the window that installs them."""
    found = shutil.which("git")
    return bool(found) and (found != "/usr/bin/git" or
                            not subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode)


def xperfect_check(root=ROOT, pin=None):
    proof = xperfect_proof(root, pin)
    xp = root / "brain/xperfect"
    for name, spec in proof["files"].items():
        path = xp / name
        if not matches(path, spec) or bool(path.stat().st_mode & 0o111) != spec["executable"]:
            raise ValueError(f"The Workers' files did not verify: {name}")
    # The source check also rejects unexpected code. Runtime outputs are excluded by the upstream ignore rules.
    unexpected = set(files(xp)) - set(proof["files"])
    # (its own build leaves *.egg-info, and Finder .DS_Store: those rules name both, and no git is asked about them)
    unexpected = {p for p in unexpected if not any(part in {".git", ".venv", "__pycache__", ".DS_Store"} or part.endswith(".egg-info")
                                                   for part in Path(p).parts)}
    if unexpected and git_here():
        with tempfile.TemporaryDirectory(prefix="vx-ignore-") as temp:
            subprocess.run(["git", "init", "-q", temp], check=True, capture_output=True)
            ignored = subprocess.run(["git", "--git-dir=" + temp + "/.git", "--work-tree=" + str(xp),
                                      "-c", "core.excludesFile=/dev/null", "check-ignore", "--no-index", "--stdin"],
                                     cwd=xp, input="\n".join(sorted(unexpected)) + "\n", capture_output=True, text=True)
        unexpected -= set(ignored.stdout.splitlines())
    if unexpected:
        raise ValueError("Unexpected Workers' files: " + ", ".join(sorted(unexpected)[:3]))
    if (xp / ".git").exists():
        def git(*args):
            return subprocess.run(["git", "--no-optional-locks", "-C", str(xp), *args], capture_output=True)
        head = git("rev-parse", "--verify", "HEAD")
        if head.returncode or head.stdout.decode().strip() != proof["pin"]:
            raise ValueError("The Workers' Git HEAD is not their pin")
        # The index can be the pristine pin or the complete checked working tree. Partial/staged drift is refused.
        if git("diff", "--cached", "--quiet", proof["pin"], "--").returncode:
            tracked = git("ls-files", "-z")
            names = {os.fsdecode(p) for p in tracked.stdout.split(b"\0") if p}
            if tracked.returncode or names != set(proof["files"]) or git("diff", "--quiet", "--").returncode:
                raise ValueError("The Workers' Git index does not match their pin or checked files")


def retry_delay(value):
    """Retry-After is a number of seconds or an HTTP date. Never display the header itself."""
    value = (value or "").strip()
    if value.isascii() and value.isdecimal():
        return max(1, int(value)) if len(value) <= 9 else 3601
    try:
        return max(1, math.ceil(email.utils.parsedate_to_datetime(value).timestamp() - time.time()))
    except (ValueError, OSError, TypeError, OverflowError):
        return 60


def refusal(error, *, report, background=None):
    status = error.code
    wait = error.headers.get("Retry-After") if error.headers else None
    if status == 429 or (wait and status in RETRY_HTTP + (409, 413, 423)):
        seconds = retry_delay(wait)
        if seconds > 3600:
            return 76
        if report and (background or os.environ.get("VX_FROM_APP")):
            marker = background or data("logs/blocked", ROOT)
            marker.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=marker.parent, delete=False) as pending:
                pending.write(f"download {seconds}\n".encode())
            os.replace(pending.name, marker)
        return 75
    if status in (401, 403, 407, 451):
        return 77
    if (300 <= status < 500 and status not in RETRY_HTTP) or status in (501, 505):
        return 69
    return 1


def main():
    global HELD_UP, ASKED
    ASKED = ""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("part", choices=("voice", "first-voice", "hearing", "ears", "harnesses", "preferred", "claude", "codex", "xperfect", "upgrade-report"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--prepare", action="store_true", help="prepare hearing, ears or voice in the background for the running conversation")
    parser.add_argument("--pending", action="store_true", help="mark voice preparation before starting its background process")
    parser.add_argument("--again", action="store_true", help="first-voice: a try failed before, so nobody waits for this one")
    parser.add_argument("--pin", help="the xPerfect gitlink already read by status")
    args = parser.parse_args()
    # Foreground setup may stop the app. Optional speech downloads only defer their own retry.
    background = None
    if args.prepare and not args.check and args.part in ("hearing", "ears", "voice", "first-voice"):
        # (this Mac's own hearing waits as one part, whichever model it is: vx prepare_hearing)
        background = data(f"logs/blocked-{'whisper' if args.part == 'ears' else args.part}", ROOT)
    try:
        if args.part == "upgrade-report":
            print(json.dumps(upgrade_report(), indent=2))
        elif args.part == "voice" and args.pending:
            voice_status("preparing")
        elif args.part == "xperfect":
            xperfect_check(pin=args.pin)
        elif args.part == "preferred":
            # Status checks use local file metadata. A new login checks every byte before running.
            for name in preferred_names():
                if not harness_ready(name, full=args.check):
                    raise ToolUnavailable(f"{name} did not verify")
        elif args.part in ("harnesses", "claude", "codex"):
            for name in (("claude", "codex") if args.part == "harnesses" else (args.part,)):
                if args.check:
                    shared = shared_tool(name)
                    if shared and not version_for_her(name, shared):
                        (home() / f"shared-{name}.json").unlink(missing_ok=True)
                        raise ToolUnavailable(f"{name} could not report its version")
                    if not shared:
                        found = shutil.which(name)
                        if not harness_ready(name, full=True) or (found and not (ROOT / "tools/harnesses/bin" / name).samefile(found)):
                            raise ValueError(f"{name} did not verify")
                else:
                    harness(name)
        else:
            if args.part == "voice" and args.prepare:
                voice_status("preparing")
            if args.part == "first-voice" and not args.check:
                first_voice_files(again=args.again)
            if args.part == "ears" and not args.check:
                one_writer("ears")
                HELD_UP = background
            for key in {"voice": ("voice", "speech-tokenizer"), "first-voice": FIRST_VOICE, "ears": ("ears",)}.get(args.part, ("turn-en", "turn-multilingual")):
                snapshot(key, check=args.check, report=args.prepare)
            if background:
                background.unlink(missing_ok=True)
            if args.part == "voice" and args.prepare:
                # Managed speech still has to bind its server. Until then keep the configured backup.
                voice_status("preparing" if os.environ.get("VX_MANAGED_VOICE") == "1" else "ready")
    except (OSError, ValueError, KeyError, tarfile.TarError, http.client.HTTPException, subprocess.SubprocessError) as error:
        if args.part == "voice" and args.prepare:
            voice_status("failed")
        if not args.check:
            with contextlib.suppress(Exception):  # (what it notes never takes the place of the plain line on why)
                note(args.part, error)
        server = ASKED or "the download service"
        if isinstance(error, DownloadStalled):
            print(f"  The download kept stopping at the same point ({server}).", file=sys.stderr)
            return 79
        if isinstance(error, ssl.SSLCertVerificationError):
            code = getattr(error, "verify_code", None)
            print(f"  Could not verify {server}" + (f" (certificate {code})" if isinstance(code, int) else ""), file=sys.stderr)
            return 80
        if isinstance(error, DownloadSpace) or (isinstance(error, OSError) and error.errno == errno.ENOSPC):
            print(f"  Keep at least {room(args.part)} GB free to download.", file=sys.stderr)
            return 28  # vx asks for space and resumes the same transfer.
        if isinstance(error, OSError) and (
                error.errno in (errno.EROFS, errno.EDQUOT, errno.EFBIG, errno.EISDIR, errno.ENOTDIR)
                or (isinstance(error, PermissionError) and error.filename is not None)):
            print("  Could not save a setup file.", file=sys.stderr)
            return 74
        if isinstance(error, RetryDownload) and isinstance(error.__cause__, urllib.error.HTTPError):
            error = error.__cause__
        if isinstance(error, urllib.error.HTTPError):
            server = urllib.parse.urlsplit(error.url).hostname or server
            print(f"  Download stopped at {server} (HTTP {error.code}).", file=sys.stderr)
            return refusal(error, report=not args.check, background=background)
        if isinstance(error, (ToolUnavailable, Unverified)):
            print(f"  {args.part} did not verify" + (f" ({ASKED})" if ASKED else ""), file=sys.stderr)
            return 78 if isinstance(error, ToolUnavailable) else 65
        repair = ("Keep this copy and install a fresh copy of Viventium AI." if args.part == "xperfect" else
                  "Run ./vx up again to repair it.")
        print(f"  {args.part} is not ready. {repair}", file=sys.stderr)
        cause = error.reason if isinstance(error, urllib.error.URLError) else error
        number = getattr(cause, "errno", None)
        print(f"  {type(cause).__name__}" + (f" at {ASKED}" if ASKED else "")
              + (f" ({number})" if isinstance(number, int) else ""), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # (ended in the middle: a half-unpacked folder goes with it)
    sys.exit(main())
