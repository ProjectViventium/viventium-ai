"""Keep a call's loopback sockets across a one-way LAN to relay handoff.

Both carriers have the Mac's pinned TLS. Only the home call door can create a
flow. The relay call door can join it, never open a destination. All mutable
state is owned by the doors' event loop. No broker changes or durable tickets.
"""
import asyncio
from contextlib import suppress
import secrets
import struct

ALPN = "viv-handoff/1"
DOMAIN = ALPN.encode("ascii") + b"\0"
HEADER = struct.Struct("!QI")
ACK, PROMOTE, END = 0, 0xfffffffe, 0xffffffff
FRAME = 16 * 1024
WINDOW = 512 * 1024
MAX_FLOWS = 24
HELLO_TIMEOUT = 4
ATTACH_GRACE = 1
REATTACH_GRACE = 3
STALL = 0.250
WRITE_TIMEOUT = 5


class Hub:
    """One verified LiveKit generation and one enrollment epoch."""
    def __init__(self, public_key, signal, media, registered, current):
        if signal == media or any(type(p) is not int or not 0 < p <= 65535 for p in (signal, media)):
            raise ValueError("invalid call ports")
        self.public_key = public_key
        self.ports = {1: signal, 2: media}
        self.registered, self.current = registered, current
        self.flows = {}
        self.creating = set()
        self.pending = set()
        self.closed = False

    def active(self):
        return not self.closed and self.registered.is_set()

    async def accept(self, reader, writer, remote):
        from cryptography.exceptions import InvalidSignature
        if not self.active() or len(self.pending) >= MAX_FLOWS:
            writer.close()
            return
        self.pending.add(writer)
        flow = None
        try:
            async with asyncio.timeout(HELLO_TIMEOUT):
                nonce = secrets.token_bytes(32)
                writer.write(nonce)
                request = await reader.readexactly(34)
                service, path = request[:2]
                name = request[2:]
                if service not in self.ports or path not in ((1, 2) if remote else (0,)):
                    return
                if path == 2:
                    request += await reader.readexactly(32)
                self.public_key.verify(await reader.readexactly(64), DOMAIN + nonce + request)
                existing = self.flows.get(name)
                if not await asyncio.to_thread(self.current) or not self.active():
                    return
                if remote:
                    if (not existing or existing is not self.flows.get(name)
                            or existing.service != service or existing.expired()):
                        return
                    # Check and rotate on the same event-loop turn, after the
                    # enrollment check. Only one racing replacement can win.
                    if path == 2:
                        if existing.remote_nonce is None or not secrets.compare_digest(
                                existing.remote_nonce, request[34:]):
                            return
                    elif existing.backup is not None:
                        return
                    flow = existing
                else:
                    if (name in self.flows or name in self.creating
                            or len(self.flows) + len(self.creating) >= MAX_FLOWS):
                        return
                    self.creating.add(name)
                    try:
                        source, dest = await asyncio.open_connection("127.0.0.1", self.ports[service])
                        if not self.active():
                            dest.close()
                            return
                        flow = self.flows[name] = _Flow(self, name, service, dest)
                        flow.pump = asyncio.create_task(flow.forward(source))
                    finally:
                        self.creating.discard(name)
                self.pending.discard(writer)
                try:
                    writer.write(b"\x01")
                except OSError:
                    if not remote:
                        flow.finish()
                    return
                flow.attach(writer, nonce if remote else None)
            await flow.receive(reader, writer)
        except (InvalidSignature, asyncio.IncompleteReadError, OSError, TimeoutError, ValueError):
            pass
        finally:
            self.pending.discard(writer)
            if flow:
                flow.detach(writer)
            with suppress(OSError):
                writer.close()

    def close(self):
        self.closed = True
        for writer in tuple(self.pending):
            writer.close()
        for flow in tuple(self.flows.values()):
            flow.finish()


class _Flow:
    def __init__(self, hub, name, service, dest):
        self.hub, self.name, self.service, self.dest = hub, name, service, dest
        self.lan = self.backup = self.active = None
        self.remote_nonce = None
        self.pump = self.grace = self.timer = None
        self.writable = asyncio.Event()
        self.acked = self.received = 0
        self.backup_through = 0
        self.standby_lost = None
        self.progress = 0.0
        self.unacked = bytearray()
        self.ahead = []
        self.lock = asyncio.Lock()
        self.closed = False

    def attach(self, writer, remote_nonce):
        if remote_nonce is not None:
            retired = self.backup
            self.remote_nonce = remote_nonce
            self.backup = writer
            self.backup_through = 0
            self.standby_lost = None
            if self.lan is None:
                self.promote()
            elif self.unacked:
                self.watch(progress=False)
            if retired:
                # Retire only the old carrier. Its EOF cannot close this flow.
                with suppress(OSError):
                    retired.transport.abort()
        else:
            self.lan = self.active = writer
            self.writable.set()

    def expired(self):
        # A signature arriving at the deadline cannot beat a queued timer.
        if self.grace and self.grace.when() <= asyncio.get_running_loop().time():
            self.finish()
        return self.closed

    def wait_for_carrier(self, seconds):
        self.active = None
        self.grace = asyncio.get_running_loop().call_later(seconds, self.finish)

    def detach(self, writer):
        if self.closed:
            return
        if writer is self.lan:
            self.lan = self.active = None
            if self.backup:
                self.promote()
            else:
                # The two reset callbacks can arrive in either order. Extend
                # only for a recently lost, already authenticated standby.
                recent = (self.standby_lost is not None and
                          asyncio.get_running_loop().time() - self.standby_lost < REATTACH_GRACE)
                self.wait_for_carrier(REATTACH_GRACE if recent else ATTACH_GRACE)
        elif writer is self.backup:
            self.backup = None
            self.backup_through = 0
            if writer is self.active:
                # A transport reset loses this carrier's queued bytes. The next
                # signed attach replays from the last cumulative ACK. Neither
                # direction's stream position nor the upstream socket changes.
                self.wait_for_carrier(REATTACH_GRACE)
            else:
                self.standby_lost = asyncio.get_running_loop().time()
                if self.unacked:
                    self.watch(progress=False)
        with suppress(OSError):
            writer.close()

    def promote(self):
        if not self.backup or self.active is self.backup:
            return
        retired = self.lan
        reattaching = self.lan is None and (self.grace is not None or self.active is not None)
        if self.grace:
            self.grace.cancel()
            self.grace = None
        self.lan, self.active = None, self.backup
        if retired:
            # A stalled TLS write must not block reads on the surviving leg.
            with suppress(OSError):
                retired.transport.abort()
        if not self.replay():
            return
        # Repeated retries cannot extend an existing unacknowledged window.
        self.watch(progress=not reattaching)
        self.writable.set()

    def replay(self):
        # A probe already queued a prefix on this same ordered TLS connection.
        # Append only the unconfirmed suffix that it hasn't carried yet.
        start = max(0, self.backup_through - self.acked)
        try:
            for pos in range(start, len(self.unacked), FRAME):
                part = self.unacked[pos:pos + FRAME]
                self.backup.write(HEADER.pack(self.acked + pos, len(part)) + part)
        except OSError:
            self.detach(self.backup)
            return False
        self.backup_through = self.acked + len(self.unacked)
        return True

    def probe(self):
        # A delayed LAN ACK is not evidence that the other carrier works.
        # Try the outstanding bytes once. Keep LAN active and the original
        # deadline intact until there is actual progress on either path.
        loop = asyncio.get_running_loop()
        if self.closed:
            return
        if loop.time() >= self.progress + WRITE_TIMEOUT:
            self.finish()
            return
        self.timer = loop.call_at(self.progress + WRITE_TIMEOUT, self.finish)
        if self.lan and self.backup and not self.backup.is_closing():
            if self.backup.transport.get_write_buffer_size() == 0:
                self.replay()

    def watch(self, progress=True):
        if self.timer:
            self.timer.cancel()
        if self.unacked:
            loop = asyncio.get_running_loop()
            if progress:
                self.progress = loop.time()
            if self.lan and self.backup and self.backup_through < self.acked + len(self.unacked):
                self.timer = loop.call_at(self.progress + STALL, self.probe)
            else:
                self.timer = loop.call_at(self.progress + WRITE_TIMEOUT, self.finish)

    def finish(self):
        if self.closed:
            return
        self.closed = True
        self.hub.flows.pop(self.name, None)
        for timer in (self.timer, self.grace):
            if timer:
                timer.cancel()
        if self.pump is not asyncio.current_task():
            self.pump.cancel()
        with suppress(OSError):
            self.dest.close()
        for writer in (self.lan, self.backup):
            if writer and not writer.is_closing():
                with suppress(OSError):
                    writer.write(HEADER.pack(self.acked + len(self.unacked), END))
                with suppress(OSError):
                    writer.close()

    async def forward(self, source):
        """Read once, only when there is space in the retransmission window."""
        try:
            while not self.closed:
                # While detached, keep detecting upstream EOF and buffer only
                # up to the same fixed window for the replacement carrier.
                if len(self.unacked) == WINDOW:
                    self.writable.clear()
                    await self.writable.wait()
                    continue
                async with asyncio.timeout(90):
                    data = await source.read(min(FRAME, WINDOW - len(self.unacked)))
                if not data:
                    return
                pos = self.acked + len(self.unacked)
                self.unacked.extend(data)
                if pos == self.acked:
                    self.watch()
                writer = self.active
                if writer:
                    try:
                        writer.write(HEADER.pack(pos, len(data)) + data)
                        async with asyncio.timeout(WRITE_TIMEOUT):
                            await writer.drain()
                    except TimeoutError:
                        if writer is self.active and writer is self.backup:
                            self.finish()
                            return
                        self.detach(writer)
                    except OSError:
                        self.detach(writer)
        except (OSError, TimeoutError):
            pass
        finally:
            self.finish()

    async def deliver(self, writer, offset, payload):
        # Overlapping retransmissions may have different frame boundaries.
        # Do not write a byte twice, even if the first carrier dies before its ACK.
        async with self.lock:
            if self.closed or writer not in (self.lan, self.backup):
                return
            if offset + len(payload) > self.received + WINDOW:
                raise ValueError("receive window exceeded")
            if offset + len(payload) <= self.received:
                return
            if offset > self.received:
                if (len(self.ahead) >= 128 or
                        sum(len(data) for _, data in self.ahead) + len(payload) > WINDOW):
                    raise ValueError("too many outstanding frames")
                self.ahead.append((offset, payload))
                self.ahead.sort(reverse=True)
                return
            while True:
                tail = payload[self.received - offset:]
                if tail:
                    self.dest.write(tail)
                    self.received += len(tail)
                if not self.ahead or self.ahead[-1][0] > self.received:
                    break
                offset, payload = self.ahead.pop()
            async with asyncio.timeout(WRITE_TIMEOUT):
                await self.dest.drain()

    async def receive(self, reader, writer):
        try:
            while not self.closed and writer in (self.lan, self.backup):
                offset, size = HEADER.unpack(await reader.readexactly(HEADER.size))
                if self.closed or writer not in (self.lan, self.backup):
                    return
                if size == ACK:
                    if offset > self.acked + len(self.unacked):
                        raise ValueError("acknowledged unsent data")
                    if offset > self.acked:
                        proven = writer is self.backup and self.lan and self.backup_through > self.acked
                        if writer is not self.active and not proven:
                            continue
                        del self.unacked[:offset - self.acked]
                        self.acked = offset
                        if proven:
                            self.promote()
                        else:
                            self.watch()
                        self.writable.set()
                elif size == END:
                    self.finish()
                    return
                elif size == PROMOTE:
                    if offset or not self.backup:
                        raise ValueError("invalid promotion")
                    self.promote()
                elif size <= FRAME:
                    payload = await reader.readexactly(size)
                    if self.closed or writer not in (self.lan, self.backup):
                        return
                    try:
                        await self.deliver(writer, offset, payload)
                    except (OSError, TimeoutError):
                        # Upstream failure cannot be repaired by changing carriers.
                        self.finish()
                        return
                    if writer in (self.lan, self.backup) and not self.closed:
                        writer.write(HEADER.pack(self.received, ACK))
                        async with asyncio.timeout(WRITE_TIMEOUT):
                            await writer.drain()
                else:
                    raise ValueError("invalid frame size")
        except TimeoutError:
            if writer is self.active and writer is self.backup:
                self.finish()
        except ValueError:
            self.finish()
