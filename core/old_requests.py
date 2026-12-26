"""What a failed request left in her logs, taken out of the lines that were there already.

Before call/ears.py without_its_request, the line of an online hearing that was refused (logs/turns.jsonl) held the whole
request, with the person's own key; a key pasted with a space stood in the warnings of the program's log too (vx load_keys). No
new line holds one, so ./vx up looks through the old ones, in the background, once her parts are the new ones.

Each such text is written over where it stands, with as many bytes: the file keeps its name and its length, so a line
another part adds meanwhile is never lost, no second copy is ever made, and stopped anywhere, every line is whole. The line
keeps its time, what failed, how, and all else. What cannot be opened is left and said (logs/old-requests.log): by its name,
never a word of it.

    python -m core.old_requests
"""
import contextlib
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.state import logs  # noqa: E402

LOGS = ("turns.jsonl", "tests/turns.jsonl", "agent.log*", "chat.log*")
NOTE = b"(its request, taken out)"
_IN = rb'(?:[^"\\\n]|\\.)'  # (one character inside a text of JSON: a quote that ends the text is none, so what someone said is never it)
REQUEST = re.compile(rb'"error": "' + _IN + rb"*?\w\((RequestInfo\(url=URL\((?:" + _IN + rb"*? real_url=URL\('[^'\"\\\n]*'\)\)"
                     rb'|(?:[^"\\\n{]|\\.)*))')  # (the second: a line cut off inside its request, as by a power cut)
REFUSED = re.compile(rb"LocalProtocolError: Illegal header value (b'(?:[^'\\\n]|\\.)*')")
KEY = re.compile(rb"'Authorization': '([^'\"\\]{8,})'")


def without(line: bytes) -> bytes:
    """The line with no request in it, as long as it was."""
    for shape in (REQUEST, REFUSED):
        while found := shape.search(line):
            held, after = found[1], line[found.end(1):]
            for key in KEY.findall(held):  # (an answer that said the key back)
                after = after.replace(key, b" " * len(key))
            line = line[:found.start(1)] + NOTE.ljust(len(held))[:len(held)] + after
    return line


def clean(path: Path) -> int:
    """How many lines of this file held a request, now written over."""
    done = at = 0
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    with open(fd, "rb") as file:
        for line in file:
            if b"RequestInfo(" in line or b"Illegal header value" in line:
                new = without(line)
                if new != line and os.pread(fd, len(line), at) == line:  # (still there: nobody emptied the file meanwhile)
                    os.pwrite(fd, new, at)
                    done += 1
            at += len(line)
        if done:
            os.fsync(fd)
    return done


def main() -> None:
    with contextlib.suppress(OSError):  # (refused: it runs as it is, and never leaves the lines there)
        os.nice(10)
    folder = logs()
    for path in sorted({path for name in LOGS for path in folder.glob(name)}):
        try:
            if done := clean(path):
                print(f"{path.name}: the request is out of {done} old line{'s' * (done > 1)}.")
        except OSError as error:
            print(f"{path.name}: left as it is, it could not be opened ({type(error).__name__}).")


if __name__ == "__main__":
    main()
