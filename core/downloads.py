"""The few downloads outside package locks. Check bytes before publishing or executing them."""
import argparse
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
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.paths import data
MANIFEST = json.loads((ROOT / "core/downloads.json").read_text())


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


def voice_notice():
    if "mlx_local" not in (os.environ.get("TTS", ""), os.environ.get("TTS_FALLBACK", "")):
        return ""
    status = voice_status()
    if status == "failed":
        return "The local voice download paused. The backup voice is available. Restart Viventium AI to retry."
    if status == "preparing":
        return "The local voice is getting ready. The backup voice is available. You can keep talking or typing."
    if status == "downloading":
        return "The local voice is downloading. The backup voice is available. You can keep talking or typing."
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


# Temporary failures permit a fresh connection. Other client errors need a change or a server delay.
RETRY_HTTP = (408, 421, 425, 500, 502, 503, 504)


def receive(partial, url, spec, *, resume=True):
    offset = partial.stat().st_size if resume and partial.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={offset}-"} if offset else {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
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
                    if shutil.disk_usage(partial.parent).free < 10 * 2**30 + len(chunk):
                        raise DownloadSpace("Keep at least 10 GB free to download")
                    handle.write(chunk)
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
        if offset and error.code in (400, 412, 416):
            partial.unlink(missing_ok=True)
        elif error.code not in RETRY_HTTP or (error.headers and error.headers.get("Retry-After")):
            raise
        raise RetryDownload(f"Download interrupted (HTTP {error.code})") from error
    if not matches(partial, spec):
        if size is not None and partial.stat().st_size < size:
            if response.status == 200 and response.chunked:
                raise Unverified(f"{partial.name} has the wrong size")
            raise TransferCut(f"{partial.name} was interrupted")
        raise Unverified(f"{partial.name} did not verify")


def fetch(path, url, spec):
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
            receive(partial, url, spec, resume=resume)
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


def snapshot(key, *, check=False, report=False):
    spec = MANIFEST["hf"][key]
    cache = home() / "hub" / ("models--" + spec["repo"].replace("/", "--"))
    folder = cache / "snapshots" / spec["revision"]
    alias = cache / "refs" / spec["alias"]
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
        fetch(folder / name, url, spec["files"][name])
    # Check every file, including a previous cache hit, before the library can resolve its alias.
    if any(not matches(folder / name, proof) for name, proof in spec["files"].items()):
        raise ValueError(f"{key} did not verify")
    alias.parent.mkdir(parents=True, exist_ok=True)
    temporary = alias.with_name(alias.name + ".part")
    temporary.write_text(spec["revision"])
    os.replace(temporary, alias)
    return folder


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
                and (not full or proof["files"] == files(folder))
                and (folder / proof["binary"]).is_file()
                and (ROOT / "tools/harnesses/bin" / name).resolve() == (folder / proof["binary"]).resolve())
    except (OSError, ValueError, KeyError):
        return False


def shared_tool(name):
    found = shutil.which(name)
    if found and not Path(found).resolve().is_relative_to((ROOT / "tools").resolve()):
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
    shared = shared_tool(name)
    private = ROOT / "tools/harnesses"
    # Only the broken tool may take precedence over a shared one. A healthy sibling keeps its own path.
    preferred = private / "preferred" / name
    target = Path("..") / "bin" / name
    preferred_names()
    if shared:
        version = tool_version(shared)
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
    install_harness(name)
    if shared or preferred.is_symlink():
        if not tool_version(private / "bin" / name):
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


def xperfect_proof(root=ROOT, pin=None):
    proof = json.loads((root / "brain/xperfect.files.json").read_text())
    kept = (root / "brain/xperfect.pin").read_text().strip() if (root / "brain/xperfect.pin").exists() else None
    pin = pin or kept or subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD:brain/xperfect"], text=True).strip()
    patches = {p.name: {"sha256": digest(p)} for p in sorted((root / "brain/patches").glob("xperfect-*.patch"))}
    if pin != proof["pin"] or (kept is not None and kept != pin) or patches != proof["patches"]:
        raise ValueError("The Workers' file list does not match their pin and patches")
    return proof


def xperfect_check(root=ROOT, pin=None):
    proof = xperfect_proof(root, pin)
    xp = root / "brain/xperfect"
    for name, spec in proof["files"].items():
        path = xp / name
        if not matches(path, spec) or bool(path.stat().st_mode & 0o111) != spec["executable"]:
            raise ValueError(f"The Workers' files did not verify: {name}")
    # The source check also rejects unexpected code. Runtime outputs are excluded by the upstream ignore rules.
    unexpected = set(files(xp)) - set(proof["files"])
    unexpected = {p for p in unexpected if not any(part in {".git", ".venv", "__pycache__"} for part in Path(p).parts)}
    if unexpected:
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("part", choices=("voice", "hearing", "harnesses", "preferred", "claude", "codex", "xperfect", "upgrade-report"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--prepare", action="store_true", help="prepare hearing or voice in the background for the running conversation")
    parser.add_argument("--pending", action="store_true", help="mark voice preparation before starting its background process")
    parser.add_argument("--pin", help="the xPerfect gitlink already read by status")
    args = parser.parse_args()
    # Foreground setup may stop the app. Optional speech downloads only defer their own retry.
    background = None
    if args.prepare and not args.check and args.part in ("hearing", "voice"):
        background = data(f"logs/blocked-{args.part}", ROOT)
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
                    if shared and not tool_version(shared):
                        raise ToolUnavailable(f"{name} could not report its version")
                    if not shared and not harness_ready(name, full=True):
                        raise ValueError(f"{name} did not verify")
                else:
                    harness(name)
        else:
            if args.part == "voice" and args.prepare:
                voice_status("preparing")
            for key in (("voice", "speech-tokenizer") if args.part == "voice" else ("turn-en", "turn-multilingual")):
                snapshot(key, check=args.check, report=args.prepare)
            if background:
                background.unlink(missing_ok=True)
            if args.part == "voice" and args.prepare:
                # Managed speech still has to bind its server. Until then keep the configured backup.
                voice_status("preparing" if os.environ.get("VX_MANAGED_VOICE") == "1" else "ready")
    except (OSError, ValueError, KeyError, tarfile.TarError, http.client.HTTPException, subprocess.SubprocessError) as error:
        if args.part == "voice" and args.prepare:
            voice_status("failed")
        if isinstance(error, DownloadStalled):
            print(f"  {error}", file=sys.stderr)
            return 79
        if isinstance(error, ssl.SSLCertVerificationError):
            print("  Could not verify the download service.", file=sys.stderr)
            return 80
        if isinstance(error, DownloadSpace) or (isinstance(error, OSError) and error.errno == errno.ENOSPC):
            print("  Keep at least 10 GB free to download.", file=sys.stderr)
            return 28  # vx asks for space and resumes the same transfer.
        if isinstance(error, OSError) and (
                error.errno in (errno.EROFS, errno.EDQUOT, errno.EFBIG, errno.EISDIR, errno.ENOTDIR)
                or (isinstance(error, PermissionError) and error.filename is not None)):
            print("  Could not save a setup file.", file=sys.stderr)
            return 74
        if isinstance(error, urllib.error.HTTPError):
            print(f"  Download stopped (HTTP {error.code}).", file=sys.stderr)
            return refusal(error, report=not args.check, background=background)
        if isinstance(error, (ToolUnavailable, Unverified)):
            print(f"  {error}", file=sys.stderr)
            return 78 if isinstance(error, ToolUnavailable) else 65
        repair = ("Keep this copy and install a fresh copy of Viventium AI." if args.part == "xperfect" else
                  "Run ./vx up again to repair it.")
        print(f"  {args.part} is not ready. {repair}", file=sys.stderr)
        print(f"  Detail: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # (ended in the middle: a half-unpacked folder goes with it)
    sys.exit(main())
