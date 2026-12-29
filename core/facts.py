"""What went wrong, as a few dated words and numbers a person can choose to send (the app's "Save a report", tools/menubar/main.swift).

One line each in logs/facts.log: when, what kind, and name=value. Nothing of the person ever: no words of theirs, no name, address,
file or key, and no error's own text. A value that is no number and no single small word is not written. The file stays small, and
a line that cannot be written stops nothing and says nothing. vx (fact) and the app (fact) write the same file."""
from __future__ import annotations  # (a first setup runs downloads on macOS's own Python)

import errno
import math
import os
import re
import time

FILE_MOST = 262_144  # bytes, and one older copy beside it (vx fact, tools/menubar/main.swift factsMost)
WORD = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def _logs():
    try:
        from core.state import logs
    except Exception:  # noqa: BLE001 (macOS's own Python cannot read that module)
        from pathlib import Path

        from core.paths import data
        return data("logs", Path(__file__).resolve().parents[1])
    return logs()


def fact(kind: str, **values) -> None:
    """One line more. A value of None is left out."""
    try:
        said = [f"{time.time():.1f}", kind]
        for name, value in values.items():
            if value is None:
                continue
            if isinstance(value, bool):
                value = "yes" if value else "no"
            elif isinstance(value, (int, float)):
                value = f"{value:g}" if math.isfinite(value) else "other"
            said.append(f"{name}={value if WORD.fullmatch(str(value)) else 'other'}")
        file = _logs() / "facts.log"
        out = os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(out, (" ".join(said) + "\n").encode())
            size = os.fstat(out).st_size
        finally:
            os.close(out)
        if size > FILE_MOST:
            os.replace(file, file.with_name("facts.log.1"))
    except Exception:  # noqa: BLE001 (what it notes goes on without it)
        pass


def why(error) -> tuple[str, int | None]:
    """Why a server gave no answer, in one word (the sign-in's own words, core/chatgpt_sign_in Unopened, and a few it does not need),
    with the number that came along, if one did. Never the request, a name or the error's text."""
    import socket
    import ssl
    word, number, seen = "other", None, 0
    while error is not None and seen < 12:  # (a library keeps the socket's own error behind its own)
        seen += 1
        kind, code = type(error).__name__, getattr(error, "code", None)
        if isinstance(error, ssl.SSLCertVerificationError):
            code = getattr(error, "verify_code", None)
            return "certificate_failed", code if isinstance(code, int) else None
        if kind == "HTTPError" and isinstance(code, int):
            return "http", code
        if kind == "ProxyError" or isinstance(error, OSError) and str(error).startswith("Tunnel connection failed"):
            code = re.match(r"(?:Tunnel connection failed: )?([1-5]\d\d)\b", str(error))  # (what the proxy itself answered: 407 wants a name and a password)
            return "proxy_failed", int(code[1]) if code else None
        found = ("dns_failed" if isinstance(error, socket.gaierror) else
                 "timed_out" if isinstance(error, TimeoutError) or "Timeout" in kind else
                 "cut" if isinstance(error, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)) or kind in (
                     "IncompleteRead", "RemoteProtocolError", "RemoteDisconnected", "ReadError") else
                 "unreachable" if isinstance(error, ConnectionRefusedError) or kind == "ConnectError" or getattr(error, "errno", None) in (
                     errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, errno.EHOSTDOWN, errno.EADDRNOTAVAIL) else None)
        if found and word in ("other", "unreachable"):
            word = found
            number = getattr(error, "errno", None) if found == "unreachable" else None  # (61: nothing listens there; 51: no way there)
        behind = getattr(error, "reason", None)  # (urllib's)
        error = behind if isinstance(behind, BaseException) else error.__cause__ or error.__context__
    return word, number if isinstance(number, int) else None


def _ways(error) -> list:
    """The ways out a request tried (whether by the proxy macOS names, why it gave nothing, its number): core/chatgpt_sign_in _ask and
    core/chatgpt_responses _Ways leave them on their error."""
    while error is not None and not getattr(error, "ways", None):
        error = error.__cause__ or error.__context__
    return error.ways if error is not None else []


def causes(error) -> str:
    """For a log line, where both ways out were down: why each was, in the report's words."""
    ways = _ways(error)
    return ", ".join(f"{'by the proxy' if proxy else 'without it'}: {word}{'' if number is None else f' {number}'}"
                     for proxy, word, number in ways) if len(ways) > 1 else ""


def missed(url: str, error) -> None:
    """A server that gave nothing: which one (the report knows a few by name), and why, a line for each way it was tried by."""
    try:
        from urllib.parse import urlsplit
        for proxy, word, number in _ways(error) or [(None, *why(error))]:
            fact("way", at=urlsplit(url).hostname, proxy=proxy, why=word, n=number)
    except Exception:  # noqa: BLE001
        pass
