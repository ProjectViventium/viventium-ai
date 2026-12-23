"""The person's own picture for her face, kept once on this Mac for its windows and its paired phones (settings.json names
it, service.py set_art). What a page sends is the small PNG it drew of the picture (call/ui/lib/soul-art.ts: 384 points, or
a 768 point sheet of nine poses), never the file, its name or where it lay; only its pixels are kept."""
import base64
import hashlib
import os
import struct
import tempfile
import zlib
from pathlib import Path

from settings import store

HEAD, SIGN, LONGEST = "data:image/png;base64,", b"\x89PNG\r\n\x1a\n", 3_300_000


def folder() -> Path:
    return store.state_file().with_name("soul-art")


def pixels(said) -> bytes:
    """The PNG in what a page sent, read to its last line, with only the parts that draw it; b"" when it is not one."""
    if not isinstance(said, str) or not said.startswith(HEAD) or len(said) > LONGEST:
        return b""
    try:
        data = base64.b64decode(said[len(HEAD):], validate=True)
        parts, at = [], len(SIGN)
        while at < len(data):
            size, kind = struct.unpack(">I4s", data[at:at + 8])
            part = data[at:at + 12 + size]
            if len(part) != 12 + size or zlib.crc32(part[4:-4]) != int.from_bytes(part[-4:], "big"):
                return b""
            if not kind[0] & 32:  # (a small first letter: said about the picture, not needed to draw it)
                parts.append((kind, part))
            at += len(part)
        kinds = [kind for kind, _ in parts]
        if data[:8] != SIGN or kinds != [b"IHDR", *[b"IDAT"] * (len(kinds) - 2), b"IEND"] or len(parts[-1][1]) != 12:
            return b""
        side, high, depth, colour, *rest = struct.unpack(">IIBBBBB", parts[0][1][8:-4])
        if side != high or side not in (384, 768) or depth != 8 or colour not in (2, 6) or any(rest):
            return b""
        line = 1 + side * (4 if colour == 6 else 3)
        read = zlib.decompressobj()
        drawn = read.decompress(b"".join(part[8:-4] for _, part in parts[1:-1]), line * side + 1)
        if len(drawn) != line * side or not read.eof or read.unused_data or max(drawn[::line]) > 4:
            return b""
        return SIGN + b"".join(part for _, part in parts)
    except (ValueError, struct.error, zlib.error):
        return b""


def keep(said) -> str:
    """The name it is kept under, or "" when it is not such a picture."""
    data = pixels(said)
    if not data:
        return ""
    name, place = hashlib.sha256(data).hexdigest()[:32], folder()
    place.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, made = tempfile.mkstemp(dir=place)  # (0600; whole or not at all)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(made, place / f"{name}.png")
    return name


def only(name: str) -> None:
    """One picture at a time: every other one goes."""
    for file in folder().glob("*"):
        if file.name != f"{name}.png":
            file.unlink(missing_ok=True)
