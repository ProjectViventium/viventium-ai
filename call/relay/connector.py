"""Outbound Mac connector. Only fixed local TCP services are reachable."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import secrets
import stat
from urllib.parse import urlsplit

import aiohttp
from aiohttp import WSMsgType
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .wire import (HOST, SERVICES, FRAME, RECEIVE, MAX_LINKS, MAX_USED, VERSION, HEARTBEAT,
                  Lease, bounded, lower_hex, options, phone_proof, public_key, text_frame)


def keygen(private, public):
    key = Ed25519PrivateKey.generate()
    with open(private, "xb", opener=private_opener) as secret:
        secret.write(key.private_bytes_raw())
    with open(public, "xb", opener=private_opener) as verify:
        verify.write(key.public_key().public_bytes_raw())


def private_opener(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW, 0o600)


def load_private(path):
    with open(path, "rb", opener=private_opener) as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_size != 32):
            raise ValueError("expected an owner-only raw private key")
        return Ed25519PrivateKey.from_private_bytes(source.read(33))


def mac_url(origin, key):
    parts = urlsplit(origin)
    if (not origin.startswith("wss://") or not parts.hostname or parts.username is not None
            or parts.port == 0 or parts.path not in ("", "/") or parts.query or parts.fragment
            or any(c.isspace() or c in "?#\\" for c in origin)):
        raise ValueError("expected a WSS origin")
    return "wss://" + parts.netloc + "/" + key.public_bytes_raw().hex() + "/mac"


async def deny_redirect(_session, _context, _params):
    raise ConnectionError("relay redirects disabled")


def session():
    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(deny_redirect)
    return aiohttp.ClientSession(trust_env=False, cookie_jar=aiohttp.DummyCookieJar(),
                                 timeout=aiohttp.ClientTimeout(total=7, connect=4),
                                 trace_configs=[trace])


async def duplex(ws, reader, writer, lease, service, first=None):
    async def packets():
        if first is not None:
            yield first
        async for packet in ws:
            yield packet

    async def upload():
        async for packet in packets():
            if (packet.type != WSMsgType.BINARY or not 0 < len(packet.data) <= RECEIVE
                    or not lease.account(service, "up", len(packet.data))):
                return
            writer.write(packet.data)
            await writer.drain()

    async def download():
        while data := await reader.read(FRAME):
            if not lease.account(service, "down", len(data)):
                return
            await ws.send_bytes(data)

    jobs = (asyncio.create_task(upload()), asyncio.create_task(download()))
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in jobs:
            task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


class Connector:
    def __init__(self, relay, mac, phone, ports, lease, pin=None, phone_file=None):
        if (set(ports) != set(SERVICES) or len(set(ports.values())) != len(SERVICES)
                or any(type(p) is not int or not 1 <= p <= 65535 for p in ports.values())
                or phone is not None and phone.public_bytes_raw() == mac.public_key().public_bytes_raw()
                or phone is None and phone_file is None):
            raise ValueError("invalid targets or key reuse")
        self.url = mac_url(relay, mac.public_key())
        self.phone_file = phone_file
        self.tls = True
        if pin is not None:
            if not lower_hex(pin.lower(), 64):
                raise ValueError("expected SHA-256 leaf pin")
            self.tls = aiohttp.Fingerprint(bytes.fromhex(pin))
        self.mac, self.phone, self.ports = mac, phone, dict(ports)
        self.lease = lease
        self.jobs = set()
        self.ready = asyncio.Event()

    @asynccontextmanager
    async def _connect(self, client, command):
        async with client.ws_connect(self.url, ssl=self.tls, compress=0, heartbeat=HEARTBEAT,
                                     max_msg_size=RECEIVE + 1,
                                     timeout=aiohttp.ClientWSTimeout(ws_close=0.5)) as ws:
            nonce = await text_frame(ws, 64)
            if not lower_hex(nonce, 64) or not self.lease.active():
                raise ConnectionError("bad challenge")
            proof = self.mac.sign(f"viv-mac-v1 {nonce} {command}".encode("ascii"))
            await ws.send_str(command + " " + proof.hex())
            if await text_frame(ws, 2) != "ok":
                raise ConnectionError("not approved")
            yield ws

    async def _accept(self, client, service, slot):
        writer = None
        try:
            async with self._connect(client, f"join {service} {slot}") as ws:
                # The phone opens streams before anything asks for them. The door, which lets go of a caller that says
                # nothing, is called with the first words.
                first = await ws.receive()
                if first.type != WSMsgType.BINARY:
                    return
                async with asyncio.timeout(3):
                    reader, writer = await asyncio.open_connection(HOST, self.ports[service])
                await duplex(ws, reader, writer, self.lease, service, first)
        except (aiohttp.ClientError, OSError, TimeoutError):
            self.lease.report("stream_unavailable")
        finally:
            if writer is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=1)
                except (OSError, TimeoutError):
                    pass

    async def _listen(self, client):
        # Tie every signed phone challenge to this Mac registration. Even a
        # replayed offer from a previous control socket must fail locally.
        prefix = secrets.token_hex(16)
        used = set()
        command = f"register {prefix} {self.phone.public_bytes_raw().hex()}"
        async with self._connect(client, command) as control:
            self.ready.set()
            self.lease.report("registered")
            try:
                async for message in control:
                    if message.type != WSMsgType.TEXT or not self.lease.active():
                        return
                    # A new registration changes the challenge prefix, so the
                    # set of consumed nonces never grows without bound. It ends
                    # every stream, so it waits for the first offer that finds
                    # none open. That offer is lost: its phone dials again.
                    if len(used) >= MAX_USED and not self.jobs:
                        return
                    # A bad or surplus offer opens nothing and ends nothing:
                    # returning here would cut every running call and page.
                    offer = message.data
                    fields = offer.split(" ") if len(offer) <= 256 and offer.isascii() else ()
                    if len(fields) != 4 or len(used) >= 4 * MAX_USED:
                        continue
                    service, slot, nonce, signature = fields
                    if (not lower_hex(slot, 32) or not nonce.startswith(prefix) or nonce in used
                            or not phone_proof(self.phone, nonce, service, signature)):
                        continue
                    used.add(nonce)  # Also without room: it must not open a stream later.
                    if len(self.jobs) >= MAX_LINKS:
                        continue
                    self.lease.opens += 1
                    job = asyncio.create_task(self._accept(client, service, slot))
                    self.jobs.add(job)
                    self.lease.peak = max(self.lease.peak, len(self.jobs))
                    job.add_done_callback(self.jobs.discard)
            finally:
                self.ready.clear()
                jobs = tuple(self.jobs)
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)

    async def _retry(self):
        delay = 0.5
        async with session() as client:
            while self.lease.active():
                try:
                    await self._listen(client)
                    delay = 0.5
                except (aiohttp.ClientError, OSError, TimeoutError):
                    pass
                if self.lease.active():
                    if delay == 0.5:
                        self.lease.report("reconnecting")
                    await asyncio.sleep(delay)
                    delay = min(8.0, 2 * delay)

    async def _supervise(self):
        if self.phone_file is None:
            await self._retry()
            return
        active = None
        previous = None
        try:
            while self.lease.active():
                try:
                    key = await asyncio.to_thread(public_key, self.phone_file, "PHONE_PUB_HEX")
                    raw = key.public_bytes_raw()
                    if raw == self.mac.public_key().public_bytes_raw():
                        raise ValueError("key reuse")
                except (OSError, ValueError):
                    key = raw = None
                if active is not None and active.done():
                    active.result()
                    return
                if raw != previous:
                    if active is not None:
                        active.cancel()
                        await asyncio.gather(active, return_exceptions=True)
                        active = None
                        self.lease.report("unregistered")
                    self.phone = key
                    if key is not None:
                        active = asyncio.create_task(self._retry())
                    previous = raw
                await asyncio.sleep(0.5)
        finally:
            if active is not None:
                active.cancel()
                await asyncio.gather(active, return_exceptions=True)

    async def run(self):
        listener = asyncio.create_task(self._supervise())
        expiry = asyncio.create_task(self.lease.wait())
        try:
            done, _ = await asyncio.wait((listener, expiry), return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                job.result()
        finally:
            self.lease.revoke()
            listener.cancel()
            expiry.cancel()
            await asyncio.gather(listener, expiry, return_exceptions=True)
            self.lease.report("stopped")


async def connect(args):
    lease = Lease(args.ttl, args.max_bytes, args.until)
    lease.signals()
    if args.phone_pub is not None and "PHONE_PUB_HEX" in os.environ:
        raise ValueError("duplicate phone public key source")
    phone = None if args.phone_pub is not None else public_key(None, "PHONE_PUB_HEX")
    connector = Connector(args.relay, load_private(args.private), phone,
                          {s: getattr(args, s + "_port") for s in SERVICES}, lease, args.pin,
                          args.phone_pub)
    await connector.run()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(required=True, dest="action")
    key = commands.add_parser("keygen")
    key.add_argument("--private", type=Path, required=True)
    key.add_argument("--public", type=Path, required=True)
    run = commands.add_parser("connect")
    run.add_argument("--relay", required=True, help="WSS origin with no path")
    run.add_argument("--private", type=Path, required=True)
    run.add_argument("--pin", help="optional SHA-256 hex digest of DER relay leaf certificate")
    for s in SERVICES:
        run.add_argument("--" + s + "-port", required=True, type=bounded(1, 65535))
    options(run)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    try:
        if args.action == "keygen":
            keygen(args.private, args.public)
        else:
            asyncio.run(connect(args))
    except (ValueError, OSError, aiohttp.ClientError) as exc:
        parser.error("connector unavailable (" + type(exc).__name__ + ")")


if __name__ == "__main__":
    main()
