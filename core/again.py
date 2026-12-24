"""Restart her hearing after a crash, or after macOS ended it to free memory (a kill with no stop before it).
A stop or an ordinary exit is final. The local voice server never restarts here. For either managed service, only its own child listening on the configured loopback port
can finish preparation, and the voice she speaks with once it has made a sound. A later startup or shutdown must never inherit a delayed answer from this one.

usage: python3 core/again.py [--service=whisper|--service=voice] COMMAND...
"""
import contextlib
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PAUSE, TIMES, MINUTE = 0.5, 5, 60.0
CRASHES = {signal.SIGSEGV, signal.SIGBUS, signal.SIGABRT, signal.SIGILL, signal.SIGFPE, signal.SIGTRAP, signal.SIGKILL}
PART = {"whisper": "stt", "voice": "tts"}
FIRST_WORDS, TRIES = 120.0, 3  # how long her large voice may take for its first sound (it loads then), and how often it is asked


def local_worker_owner(model: str) -> str:
    """A passive receipt for a local model and its exact live listener. Pin before reading, recheck before sending."""
    import hashlib
    import re
    import stat
    from core import processes, state
    from settings.install import MODELS

    port = state.LIVE_PORTS["worker-model"]
    if (os.environ.get("MEMORY_URL", "").rstrip("/") != f"http://127.0.0.1:{port}/v1"
            or not model or model != os.environ.get("MEMORY_MODEL") or model not in MODELS):
        return ""

    def small(path, limit):
        flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
        with open(path, "rb", opener=lambda name, _: os.open(name, flags)) as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
                raise ValueError
            data = f.read(limit + 1)
            if len(data) != info.st_size:
                raise ValueError
            return data

    try:
        logs = state.logs()
        marker = logs / "worker-model.pid"
        pid = int(small(marker, 20))
        if pid <= 1:
            return ""
        file = logs / "processes" / f"{pid}.json"
        record = json.loads(small(file, 1024))
        if record.get("name") != "worker-model" or record.get("pid") != pid:
            return ""

        # A local URL can still name a remote alias. Require this installation's local model layer.
        store = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama/models")
        name, tag = model.split(":")
        raw = small(store / "manifests/registry.ollama.ai/library" / name / tag, 65536)
        manifest = json.loads(raw)

        def blob(item):
            digest, size = item["digest"], item["size"]
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or not isinstance(size, int) or size <= 0:
                raise ValueError
            path = store / "blobs" / digest.replace(":", "-")
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                raise ValueError
            return path

        info = small(blob(manifest["config"]), 65536)
        if manifest["config"]["digest"] != "sha256:" + hashlib.sha256(info).hexdigest():
            return ""
        config = json.loads(info)
        if any(obj.get(k) for obj in (manifest, config) for k in ("remote_host", "remote_model")):
            return ""
        if not any(blob(layer) for layer in manifest["layers"]
                   if layer.get("mediaType") == "application/vnd.ollama.image.model"):
            return ""

        # processes.launch execs this Ollama directly in its recorded session leader.
        group, status, birth = processes.table()[pid]
        if (group == pid and not status.startswith("Z") and birth and processes.same(record, pid, birth, file)
                and listening(pid, port) and int(small(marker, 20)) == pid):
            return f"{pid}:{birth}/{model}/{hashlib.sha256(raw).hexdigest()}"
    except (AttributeError, ImportError, KeyError, OSError, RecursionError, TypeError, ValueError):
        pass
    return ""


def current(service):
    """vx records the process group leader. Inside setup-hearing it is this process (core/processes.py
    execs this helper). For voice it is the outer core/processes.py session leader."""
    from core.paths import data

    marker = data(f"logs/{PART[service]}.pid")
    expected = os.getpid() if service == "whisper" else os.getpgrp()
    try:
        return not marker.is_symlink() and marker.read_text().strip() == str(expected)
    except (OSError, UnicodeError):
        return False


def listening(pid, port, *, owner=None):
    import psutil

    try:
        process = psutil.Process(pid)
        if owner is not None and process.ppid() != owner:
            return False
        sockets = process.net_connections(kind="tcp")
    except (psutil.Error, OSError):
        return False
    return any(c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.ip == "127.0.0.1" and c.laddr.port == port
               for c in sockets)


def speaks_first() -> bool:
    """Whether the large voice is the one she speaks with. Behind another one it is not loaded before it is needed."""
    try:
        from speech.selection import resolve
        return resolve(dict(os.environ)).get("TTS") == "mlx_local"
    except Exception:  # (not to be told: the voice is ready as soon as its server listens)
        return False


def spoken(port, asking) -> bool:
    """One short sentence asked of the large voice, its sound thrown away. Its server listens before it has loaded anything, and
    the first sentence waits for that. asking: the open line, for a stop meanwhile."""
    line = http.client.HTTPConnection("127.0.0.1", port, timeout=FIRST_WORDS)
    try:
        line.connect()
        asking.append(line.sock)
        line.request("POST", "/v1/audio/speech", headers={"Content-Type": "application/json"}, body=json.dumps({
            "model": os.environ.get("TTS_MODEL", "mlx-community/chatterbox-turbo-8bit"), "voice": "default", "input": "Hi there.",
            "response_format": "pcm", "stream": True}))
        answer = line.getresponse()
        return answer.status == 200 and len(answer.read()) > 0
    except (OSError, http.client.HTTPException):
        return False
    finally:
        asking.clear()
        line.close()


def _watch(service, pid, port, finished, publish):
    """Withdraw a stale receipt on a lost listener. A rebind by this child restores it."""
    ready = True
    while not finished.wait(1) and current(service):
        bound = listening(pid, port)
        if bound != ready and publish("ready" if bound else "preparing"):
            ready = bound


def run(command: list[str], service: str = "") -> int:
    stopping = False
    child = None
    asking = []
    if service:
        from core import downloads, state

    def stop(signum, _frame):
        nonlocal stopping
        stopping = True
        if child is not None and child.poll() is None:
            child.send_signal(signum)
        for line in asking:  # (its server ends once nobody waits for a sentence)
            with contextlib.suppress(OSError):
                line.shutdown(socket.SHUT_RDWR)

    def publish(status, *, report=True) -> bool:
        """False only on a write failure. A stop or a change of owner is final."""
        def allowed():
            return current(service) and (status != "ready" or child.poll() is None) and not stopping

        if not service or not allowed():
            return True
        try:
            if service == "voice":
                # The child owns download progress until it execs the server. Never reset it while waiting.
                if downloads.voice_status() != status and allowed():
                    downloads.voice_status(status)
                return True
            path = downloads.home() / "hearing.json"
            if path.parent.is_symlink():
                raise OSError("The downloads folder is a link")
            with tempfile.NamedTemporaryFile("w", dir=state.closed_dir(path.parent), prefix="hearing.", suffix=".part",
                                             delete_on_close=False) as out:
                json.dump({"status": status, "owner": os.getpid(), "pid": child.pid if child else 0}, out)
                out.close()
                if allowed():
                    os.replace(out.name, path)
        except OSError as error:
            if report:
                print(f"Could not save {service} status ({type(error).__name__})", file=sys.stderr, flush=True)
            return False
        return True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    crashes: list[float] = []
    while True:
        if service == "voice":
            publish("preparing")
            if stopping:
                return 128 + signal.SIGTERM
        try:
            child = subprocess.Popen(command)
        except OSError:
            child = None
            publish("failed")
            raise
        watcher = None
        if service:
            if stopping:
                child.terminate()
            if service == "whisper":
                publish("preparing")
            retry, unsaid = PAUSE, TRIES if service == "voice" else 0
            while not stopping and child.poll() is None:
                if retry > PAUSE and not current(service):
                    break
                if not listening(child.pid, state.LIVE_PORTS[PART[service]]):
                    time.sleep(.25)
                    continue
                if unsaid and speaks_first():  # Until she has spoken once, the voice every Mac has speaks at once (speech/factory.py).
                    if spoken(state.LIVE_PORTS["tts"], asking):
                        unsaid = 0
                    elif not (unsaid := unsaid - 1):
                        publish("failed")
                        break
                    else:
                        time.sleep(PAUSE)
                    continue
                if publish("ready", report=retry == PAUSE):
                    if not stopping and current(service):
                        # Keep the blocking wait below. A timeout on Popen.wait polls even when idle.
                        finished = threading.Event()
                        watcher = threading.Thread(target=_watch, args=(
                            service, child.pid, state.LIVE_PORTS[PART[service]], finished, publish), daemon=True)
                        watcher.start()
                    break
                if stopping or not current(service):
                    break
                # The server is healthy but the page still sees "preparing". Retry just the
                # record, rechecking the socket and owner. A child exit ends the wait early.
                try:
                    child.wait(timeout=retry)
                    break
                except subprocess.TimeoutExpired:
                    retry = min(retry * 2, MINUTE)
        try:
            code = child.wait()
        finally:
            if watcher:
                finished.set()
                watcher.join()  # no late write after an exit, replacement or respawn
        if stopping or service == "voice" or code >= 0 or -code not in CRASHES:
            publish("failed")
            return code if code >= 0 else 128 - code
        now = time.monotonic()
        crashes = [t for t in crashes if now - t < MINUTE] + [now]
        said = f"{time.strftime('%F %T')} {command[0].rsplit('/', 1)[-1]} ended by signal {-code}"
        if len(crashes) > TIMES:
            publish("failed")
            print(f"{said}, its {len(crashes)}th time in a minute: left down for the keeper", flush=True)
            return 128 - code
        publish("preparing")
        print(f"{said}: started again", flush=True)
        time.sleep(PAUSE)
        if stopping or (service and not current(service)):
            return 128 - code


if __name__ == "__main__":
    args = sys.argv[1:]
    selected = ""
    if args and args[0].startswith("--service="):
        selected = args.pop(0).split("=", 1)[1]
        if selected not in PART:
            sys.exit("unknown service")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if not args:
        sys.exit("usage: python3 core/again.py [--service=whisper|--service=voice] COMMAND...")
    sys.exit(run(args, selected))
