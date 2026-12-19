"""Record the phone media settings of a new LiveKit process. Never refresh this on a reused process."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path


def publish(config: Path, pid: int, sha256: str) -> None:
    if config.name != "livekit.yaml" or type(pid) is not int or pid <= 0:
        raise ValueError("Invalid phone media launch")
    receipt = config.with_suffix(".active")
    if hashlib.sha256(config.read_bytes()).hexdigest() != sha256:
        raise ValueError("Phone media settings changed during startup")
    with tempfile.NamedTemporaryFile(dir=config.parent, mode="w", delete=False) as out:
        pending = Path(out.name)
        try:
            json.dump({"pid": pid, "sha256": sha256}, out)
            out.flush()
            os.replace(pending, receipt)
        finally:
            pending.unlink(missing_ok=True)


def active(folder: Path, settings: bytes) -> int | None:
    """A matching launch record. Callers also check the running process or the socket it owns."""
    try:
        record = json.loads((folder / "livekit.active").read_text())
        pid = record["pid"]
        if type(pid) is int and pid > 0 and record["sha256"] == hashlib.sha256(settings).hexdigest():
            return pid
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def listener(pid: int, port: int, *, ice: int | None = None, published: float | None = None) -> tuple[int, float] | None:
    """The recorded process or vx's single supervised child must own both sockets.
    Inspect only those descriptors. A system-wide lsof timeout used to end active calls.
    Import LiveKit's psutil here so vx can still publish with the system Python."""
    import psutil

    def owns(process: psutil.Process) -> bool:
        sockets = {item.laddr for item in process.net_connections(kind="tcp") if item.status == psutil.CONN_LISTEN}
        # LiveKit may bind ICE on all interfaces. Signaling must stay on loopback.
        return ("127.0.0.1", port) in sockets and (
            ice is None or any((address, ice) in sockets for address in ("127.0.0.1", "0.0.0.0", "::")))

    try:
        leader = owner = psutil.Process(pid)
        if published is not None and leader.create_time() > published:
            return None  # A reused PID cannot inherit an earlier launch.
        if not owns(leader):
            if sys.platform != "darwin" or os.getsid(pid) != pid:
                return None
            # core.processes.launch starts exactly one direct child in this session.
            # Process.children() would enumerate the whole machine.
            children = (ctypes.c_int * 2)()
            proc = ctypes.CDLL("/usr/lib/libproc.dylib")
            if proc.proc_listchildpids(pid, children, ctypes.sizeof(children)) != 1:
                return None
            owner = psutil.Process(children[0])
            if owner.ppid() != pid or os.getsid(owner.pid) != pid or not owns(owner):
                return None
        if owner.is_running() and (owner is leader or leader.is_running()):
            return owner.pid, owner.create_time()
    except (OSError, ValueError, OverflowError, psutil.Error):
        pass
    return None


def listening(pid: int, port: int, *, ice: int | None = None) -> bool:
    return listener(pid, port, ice=ice) is not None


def matches(config: Path, pid_file: Path) -> bool:
    try:
        return active(config.parent, config.read_bytes()) == int(pid_file.read_text())
    except (OSError, ValueError):
        return False


if __name__ == "__main__":
    if sys.argv[1] == "matches":
        sys.exit(0 if matches(Path(sys.argv[2]), Path(sys.argv[3])) else 1)
    publish(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
