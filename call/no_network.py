"""Her own Mac with no network at all: she still joins the conversation, which is on this very Mac.

LiveKit's library takes this Mac's addresses from macOS and passes over 127.0.0.1. With Wi-Fi off and no cable or VPN it
finds none it will use, so it never reached the room server beside it: the page said she was joining and then gave up,
typed or spoken, whichever mind she had (measured: not joined in 25 s). Given an empty list it uses any address, its own
fallback for a list it cannot read, and joins in 0.4 s. It has no setting for that, so its one import of getifaddrs is
answered with an empty list, in this process alone, and only when this Mac has no address. With a network nothing is
touched. The page needs none of this: WebKit does the same by itself."""
from __future__ import annotations

import contextlib
import ctypes
import struct
import sys

LIBRARY = "/liblivekit_ffi.dylib"
_kept: list = []  # (the answer the library calls from now on: it may never be freed)


def addresses(c) -> bool:
    """Whether this Mac has an IPv4 address beside 127.0.0.1 on something that is up, asked as the library asks."""
    head = ctypes.c_void_p()
    if c.getifaddrs(ctypes.byref(head)):
        return True  # (not known: nothing is touched)
    at, found = head.value, False
    while at and not found:  # struct ifaddrs: next, name, flags, address
        after, name, flags, address = struct.unpack("QQI4xQ", ctypes.string_at(at, 32))
        found = (bool(address) and ctypes.string_at(address, 2)[1] == 2 and flags & 0x49 == 0x41  # IPv4; up, running, not loopback
                 and not ctypes.string_at(name).startswith((b"vmnet", b"vnic", b"vboxnet")))  # (the library passes over these too)
        at = after
    c.freeifaddrs(head)
    return found


def _import_of(c, name: str, library: str) -> int:
    """Where LIBRARY, as loaded here, keeps the address of the system's NAME (0: not found)."""
    c._dyld_get_image_name.restype, c._dyld_get_image_header.restype = ctypes.c_char_p, ctypes.c_void_p
    c._dyld_get_image_vmaddr_slide.restype = ctypes.c_long
    want = ctypes.cast(getattr(c, name), ctypes.c_void_p).value
    for i in range(c._dyld_image_count()):
        if not (c._dyld_get_image_name(i) or b"").decode("utf-8", "replace").endswith(library):
            continue
        base, slide = c._dyld_get_image_header(i), c._dyld_get_image_vmaddr_slide(i)
        at = base + 32
        for _ in range(struct.unpack("I", ctypes.string_at(base + 16, 4))[0]):  # its load commands
            kind, size = struct.unpack("II", ctypes.string_at(at, 8))
            for n in range(struct.unpack("I", ctypes.string_at(at + 64, 4))[0] if kind == 0x19 else 0):  # a segment's sections
                section, segment, where, length = struct.unpack("16s16sQQ", ctypes.string_at(at + 72 + 80 * n, 48))
                if (segment.rstrip(b"\0"), section.rstrip(b"\0")) == (b"__DATA", b"__la_symbol_ptr"):  # (its imports, writable)
                    held = struct.unpack(f"{length // 8}Q", ctypes.string_at(where + slide, length // 8 * 8))
                    if want in held:
                        return where + slide + 8 * held.index(want)
            at += size
    return 0


def reach_this_mac(library: str = LIBRARY) -> bool:
    """Call it right before a room is joined, and again when it loses its way. True when it had to act."""
    with contextlib.suppress(Exception):
        c = ctypes.CDLL(None)
        if sys.platform != "darwin" or _kept or addresses(c):
            return False
        from livekit.rtc._ffi_client import FfiClient
        FfiClient.instance  # (loaded with the first room otherwise: too late for this)
        if not (place := _import_of(c, "getifaddrs", library)):
            return False
        empty = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(lambda out: out.__setitem__(0, None) or 0)
        _kept.append(empty)
        ctypes.c_uint64.from_address(place).value = ctypes.cast(empty, ctypes.c_void_p).value
        return True
    return False
