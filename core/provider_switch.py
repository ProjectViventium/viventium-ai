"""Current provider switches for Light's running consumers."""
import os
import subprocess
import time
from pathlib import Path

from speech import live

_off: dict[Path, tuple[tuple, frozenset[str]]] = {}


def turned_off(name: str, *, marker: Path | None = None, timeout: float = 7.5,
               late: bool | None = True, explicit: bool = False) -> bool | None:
    """A Settings marker wins over the current profile. An unreadable profile fails closed. Written to while it was read
    (a first start does, line by line), it is read again, all of it within `timeout`. late: what it counts as when it was
    not read by then. Notices can also ask for None on an unreadable file. Decisions about use stay closed."""
    unreadable = None if explicit else True
    root = marker.parent.parent if marker else live.home()
    # (an installed copy's mark is in her home, where Settings writes it; one beside the code, the only place looked at
    # before, still counts: nobody finds a plan on that they switched off)
    marks = (marker,) if marker else (live.data(f"logs/{name}.off", root), root / "logs" / f"{name}.off")
    until = time.monotonic() + timeout
    try:
        while True:
            if any(mark.exists() for mark in marks):
                return True
            stamp = live.stamp(root)[:-1]  # (the last is the voice's download: each step of it had all of this read anew)
            if not any(modified for _, modified in stamp[1:]):
                return name in os.environ.get("KEYS_OFF", "").split()
            if any(modified and not os.access(path, os.R_OK) for path, modified in stamp[1:]):
                return unreadable
            cached_stamp, names = _off.get(root, (None, frozenset()))
            if stamp != cached_stamp:
                values = live.read(("KEYS_OFF",), whole=True, root=root, timeout=max(until - time.monotonic(), 0.01))
                if values is None:
                    return unreadable
                if stamp != live.stamp(root)[:-1]:
                    if explicit:
                        return None
                    continue
                names = frozenset(values["KEYS_OFF"].split())
                _off[root] = stamp, names
            return any(mark.exists() for mark in marks) or name in names
    except subprocess.TimeoutExpired:
        return late
    except (OSError, ValueError, subprocess.SubprocessError):
        return unreadable
