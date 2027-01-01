"""The first words her page kept, opened with the one library file that takes: Opus's own.

PyAV opens them at any other start (call/ears.py). On a new Mac macOS looks at each library file the first time, one behind the
other, and PyAV brings 64: in the app's first setup it stands back until her hello is over (core/later.py), which is the very
moment somebody answers her. Those words must not wait for it. PyAV carries Opus's own library as one file beside its own, and
what the page sends is the browser's plain WebM: one track, one packet in each block."""
import ctypes
import importlib.util
import subprocess
import sys
from pathlib import Path

RATES = (48000, 24000, 16000, 12000, 8000)  # (what Opus itself gives)
HOLDS = (0x18538067, 0x1F43B675, 0xA0)  # (what blocks lie in: the segment, a cluster, a group)
BLOCKS = (0xA3, 0xA1)


def packets(parcel: bytes):
    """Each packet in it, in order, as far as it came whole."""
    def number(at: int, name: bool) -> tuple[int, int, bool]:
        size = 9 - parcel[at].bit_length()
        if size > 8:
            raise ValueError("this is no WebM")
        bits = 7 * size
        value = int.from_bytes(parcel[at:at + size])
        plain = value & ((1 << bits) - 1)
        return value if name else plain, at + size, not name and plain == (1 << bits) - 1

    at = 0
    try:
        while at < len(parcel):
            kind, at, _ = number(at, True)
            size, at, open_end = number(at, False)
            if kind in HOLDS:
                continue
            if open_end:
                raise ValueError("this is no WebM as a browser writes it")
            if kind in BLOCKS:
                _, begins, _ = number(at, False)
                if parcel[begins + 2] & 0x06:
                    raise ValueError("several packets in one block")
                if at + size > len(parcel):
                    return
                yield parcel[begins + 3:at + size]
            at += size
    except IndexError:  # (cut in the middle: what came before it counts)
        return


def library() -> ctypes.CDLL:
    """Opus's own file, loaded. On a new Mac macOS can hold its first load back for many seconds, and a program that loads one
    itself does nothing else meanwhile, nor can it start another: so a small program of its own loads it first, and waits."""
    found = importlib.util.find_spec("av")
    file = next(iter(sorted((Path(found.origin).parent / ".dylibs").glob("libopus*.dylib"))), None) if found and found.origin else None
    if file is None:
        raise ValueError("Opus's library is not here")
    subprocess.run([sys.executable, "-ISc", "import ctypes, sys; ctypes.CDLL(sys.argv[1])", str(file)], stdin=subprocess.DEVNULL)
    return ctypes.CDLL(str(file))


def plain(parcel: bytes, rate: int, channels: int) -> list[bytes]:
    """Its sound at that rate, in pieces of a tenth of a second. ValueError where it cannot be opened this way."""
    opus = library()
    opus.opus_decoder_create.restype = ctypes.c_void_p
    opus.opus_decoder_destroy.argtypes = [ctypes.c_void_p]
    opus.opus_decode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int32, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    own, failed = rate if rate in RATES else RATES[0], ctypes.c_int()
    hers = opus.opus_decoder_create(own, channels, ctypes.byref(failed))
    if not hers or failed.value:
        raise ValueError("Opus does not start")
    most, sound = own * 120 // 1000, bytearray()  # (samples: the longest packet there is)
    room = ctypes.create_string_buffer(most * channels * 2)
    try:
        for packet in packets(parcel):
            given = opus.opus_decode(hers, packet, len(packet), room, most, 0)
            if given > 0:  # (a packet that is damaged is left out)
                sound += ctypes.string_at(room, given * channels * 2)
    finally:
        opus.opus_decoder_destroy(hers)
    if not sound:
        raise ValueError("nothing in it opens")
    if own != rate:  # (a microphone at 44.1 kHz, say: LiveKit's own, which her line has loaded)
        from livekit import rtc
        change = rtc.AudioResampler(own, rate, num_channels=channels)
        sound = b"".join(bytes(frame.data) for frame in [*change.push(sound), *change.flush()])
    step = rate // 10 * channels * 2
    return [bytes(sound[at:at + step]) for at in range(0, len(sound), step)]
