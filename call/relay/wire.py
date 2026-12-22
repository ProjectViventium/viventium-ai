"""Framing and limits that the Mac and the relay share."""
import argparse
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
import signal
import time

from aiohttp import WSMsgType
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SERVICES = ("page", "call", "media")
HOST = "127.0.0.1"
FRAME = 32 * 1024
RECEIVE = 64 * 1024
VERSION = "2.0"
MAX_LINKS = 24
MAX_USED = 65_536
HEARTBEAT = 12


def lower_hex(s, length):
    return len(s) == length and all(c in "0123456789abcdef" for c in s)


def raw_key(raw):
    if len(raw) != 32 or len(set(raw)) == 1:
        raise ValueError("invalid public key")
    return Ed25519PublicKey.from_public_bytes(raw)


def public_key(path, env):
    value = os.getenv(env)
    if path is not None:
        if value is not None:
            raise ValueError("duplicate key source")
        with Path(path).open("rb") as stream:
            raw = stream.read(33)
    elif value and lower_hex(value.lower(), 64):
        raw = bytes.fromhex(value)
    else:
        raise ValueError("missing public key")
    return raw_key(raw)


def valid_proof(key, message, signature):
    if not lower_hex(signature, 128):
        return False
    try:
        key.verify(bytes.fromhex(signature), message.encode("ascii"))
    except (InvalidSignature, UnicodeEncodeError):
        return False
    return True


def phone_proof(key, nonce, service, signature):
    return (service in SERVICES and lower_hex(nonce, 64)
            and valid_proof(key, f"viv-proof-v1 {nonce} {service}", signature))


async def text_frame(ws, maximum=256):
    async with asyncio.timeout(5):
        packet = await ws.receive()
    if (packet.type != WSMsgType.TEXT or len(packet.data) > maximum
            or not packet.data.isascii()):
        raise ConnectionError("invalid control frame")
    return packet.data


def bounded(low, high):
    def number(s):
        n = int(s)
        if not low <= n <= high:
            raise argparse.ArgumentTypeError("outside test bounds")
        return n
    return number


def options(parser):
    parser.add_argument("--phone-pub", type=Path, help="raw Ed25519 public key or use PHONE_PUB_HEX")
    parser.add_argument("--ttl", default=None,
                        type=bounded(1, 7200), help="maximum run time in seconds")
    parser.add_argument("--until", default=None, type=bounded(1, 2**63-1),
                        help="optional earlier UTC expiry in Unix seconds")
    parser.add_argument("--max-bytes", default=None,
                        type=bounded(1, 512 * 1024 * 1024), help="aggregate binary byte limit")


class Lease:
    """Local monotonic deadline, revocation switch and aggregate counters."""
    def __init__(self, ttl=None, max_bytes=None, until=None):
        self.deadline = time.monotonic() + ttl if ttl else float("inf")
        self.until = until
        self.max_bytes = max_bytes
        self.bytes = self.opens = self.peak = 0
        self.counts = Counter()
        self.reason = None
        self.stop = asyncio.Event()

    def revoke(self, reason="revoked"):
        if not self.stop.is_set():
            self.reason = reason
            self.stop.set()

    def active(self):
        if (time.monotonic() >= self.deadline
                or self.until is not None and time.time() >= self.until):
            self.revoke("expired")
        return not self.stop.is_set()

    def account(self, service, direction, size):
        if not self.active():
            return False
        if self.max_bytes is not None and self.bytes + size > self.max_bytes:
            self.revoke("byte_limit")
            return False
        self.bytes += size
        self.counts[service + "_" + direction] += size
        if self.bytes == self.max_bytes:
            self.revoke("byte_limit")
        return True

    def report(self, event="totals"):
        print(json.dumps(dict(event=event, reason=self.reason, opens=self.opens, peak=self.peak,
                              bytes=self.bytes, traffic=dict(self.counts)), sort_keys=True), flush=True)

    def signals(self):
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, self.revoke)
        loop.add_signal_handler(signal.SIGUSR1, self.report)

    async def wait(self):
        while self.active():
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=min(1, self.deadline - time.monotonic()))
            except TimeoutError:
                pass
