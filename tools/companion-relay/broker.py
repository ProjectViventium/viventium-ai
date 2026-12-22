"""Single-worker relay. With MAC_PUBS=any, Macs register themselves by proving their key; else only listed Macs.
This broker has no dial operation."""
import argparse
import asyncio
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import ipaddress
import logging
import os
from pathlib import Path
import re
import resource
import secrets
import ssl
import time

from aiohttp import web, WSMsgType

from quota import Quota, SHARES, STORE, budget
from wire import (HOST, SERVICES, FRAME, RECEIVE, MAX_LINKS, VERSION, HEARTBEAT, Lease,
                  bounded, lower_hex, phone_proof, raw_key, text_frame, valid_proof)

MAX_ROUTES = 16
MAX_OPEN_ROUTES = 1024  # self-registered Macs held at once; a route lives only while its Mac is connected
# Every one of those Macs waiting (one connection each), and about 170 phones in use at once (three streams, two
# connections a stream). Measured: 3,248 connections, 200 of them calls' sound, in 112 MB of memory.
MAX_SOCKETS = 2048
# What everyone behind one address has together: many homes can share one, so each is far above a home's own use, and
# below what everyone has (an eighth of the connections, a quarter of the waiting Macs' places and of the month, an
# eighth of the proven homes' handshakes). Many addresses together can still fill the relay.
# One home whose phone and Mac do not find each other there opens up to 48 streams at once, two handshakes each.
ADDRESS_SOCKETS = 256
ADDRESS_BURST, ADDRESS_RATE = 128, 16
ADDRESS_SHARES = 5
# Handshakes for all, in addresses' worth (burst, rate). Any random key may knock, so homes that have proven theirs
# since this start have an allowance of their own that such knocks cannot use up. The knocks' own is smaller, because
# each can hold a route for 5.5 s (text_frame's 5, then the close): 256 + 5.5 * 64 = 608 of the 1,024 at the most.
PROVEN_SHARE, UNPROVEN_SHARE = (8, 8), (2, 4)


class TokenBucket:
    """Fixed memory. Failed attempts cannot permanently exhaust a route."""
    def __init__(self, burst=48, rate=6):
        self.tokens = self.burst = burst
        self.rate = rate
        self.when = time.monotonic()

    def consume(self):
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + self.rate * (now - self.when))
        self.when = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


def source(req):
    """The caller's address, as the host's front end says it in Client-IP (it writes that header itself, over whatever a
    caller sent); an IPv6 home is its /56. None without the header: nothing is then counted by address. Two of them, or
    one that is no address, is no front end's word: refused, or a caller could step out of the count that way."""
    said = req.headers.getall("Client-IP", [])
    if not said:
        return None
    text = said[0].strip()
    port = re.fullmatch(r"\[(.+)\](?::\d+)?|([^:]+):\d+", text)  # ("[IPv6]", "[IPv6]:port", "IPv4:port")
    try:
        address = ipaddress.ip_address((port[1] or port[2]) if port else text)
    except ValueError:
        raise web.HTTPForbidden() from None
    if len(said) > 1:
        raise web.HTTPForbidden()
    address = getattr(address, "ipv4_mapped", None) or address
    return str(address if address.version == 4 else ipaddress.IPv6Network((int(address), 56), strict=False))


def allowlist(value):
    """"any": every Mac may register by signing with its own key (None). Otherwise only the listed Macs. A missing or
    empty value is refused, so a deploy that loses the setting never opens the relay by accident."""
    if value == "any":
        return None
    entries = value.split(",")
    if (len(entries) > MAX_ROUTES or len(entries) != len(set(entries))
            or not all(lower_hex(item, 64) for item in entries)):
        raise ValueError("invalid MAC_PUBS")
    return {item: raw_key(bytes.fromhex(item)) for item in entries}


# Each request owns its websocket reader. Both peers must receive "ok" before data forwarding starts.
@dataclass
class Link:
    service: str
    phone: web.WebSocketResponse
    mac: web.WebSocketResponse | None = None
    paired: asyncio.Event = field(default_factory=asyncio.Event)
    sending: asyncio.Event = field(default_factory=asyncio.Event)
    joined: int = 0
    ended: bool = False


class Rendezvous:
    def __init__(self, mac, owner):
        self.owner = owner
        self.marks = self.own = ((owner.quota.mark(mac.public_bytes_raw().hex()), 1),)
        self.mac, self.lease = mac, owner.lease
        self.phone = self.control = self.prefix = None
        self.links = {}
        self.active = set()
        self.phone_rate = TokenBucket()
        self.mac_rate = TokenBucket()

    async def shutdown(self, app):
        self.lease.revoke()
        await self._drop_links()
        await asyncio.gather(*(ws.close() for ws in tuple(self.active) if ws.prepared))

    async def _drop_links(self):
        await asyncio.gather(*(self._end(slot) for slot in tuple(self.links)))

    async def _end(self, slot):
        link = self.links.pop(slot, None)
        if link:
            link.ended = True
            link.paired.set()
            link.sending.set()
            await asyncio.gather(*(ws.close() for ws in (link.mac, link.phone) if ws is not None))

    async def entry(self, req, phone, address=None):
        rate = self.phone_rate if phone else self.mac_rate
        shared = self.owner.rate if self.own[0][0] in self.owner.proven else self.owner.unproven_rate
        if (len(self.active) >= 2 * MAX_LINKS + 32 or not rate.consume()
                or not shared.consume()):
            raise web.HTTPTooManyRequests()
        if phone and (self.control is None or self.control.closed or self.phone is None
                      or len(self.links) >= MAX_LINKS or not self.owner.quota.available(self.marks)):
            raise web.HTTPServiceUnavailable()

        ws = web.WebSocketResponse(timeout=0.5, compress=False, heartbeat=HEARTBEAT,
                                   max_msg_size=RECEIVE + 1)
        self.active.add(ws)
        try:
            await ws.prepare(req)
            if not self.lease.active():
                return ws
            if phone:
                await self._phone_entry(ws)
            else:
                await self._mac_entry(ws, address)
        except (ConnectionError, TimeoutError):
            pass
        finally:
            self.active.discard(ws)
            if ws.prepared:
                await ws.close()
        return ws

    async def _phone_entry(self, ws):
        control = self.control
        phone = self.phone
        if control is None or control.closed or phone is None:
            return
        # The Mac chooses the registration-specific first half, the broker
        # chooses a new random second half on every single-use challenge.
        nonce = self.prefix + secrets.token_hex(16)
        await ws.send_str(nonce)
        fields = (await text_frame(ws, 139)).split(" ")
        if len(fields) != 3 or fields[0] != "open":
            return
        _, service, signature = fields
        if (not phone_proof(phone, nonce, service, signature)
                or not self.lease.active() or control is not self.control or control.closed
                or len(self.links) >= MAX_LINKS or not self.owner.quota.available(self.marks)):
            return
        slot = secrets.token_hex(16)
        link = self.links[slot] = Link(service, ws)
        self.lease.opens += 1
        self.lease.peak = max(self.lease.peak, sum(len(route.links) for route in self.owner.routes.values()))
        try:
            async with asyncio.timeout(8):
                await control.send_str(f"{service} {slot} {nonce} {signature}")
                await link.paired.wait()
            await self._forward(link, ws, phone=True)
        finally:
            await self._end(slot)

    async def _mac_entry(self, ws, address):
        nonce = secrets.token_hex(32)
        await ws.send_str(nonce)
        command, _, signature = (await text_frame(ws)).rpartition(" ")
        if (not self.lease.active()
                or not valid_proof(self.mac, f"viv-mac-v1 {nonce} {command}", signature)):
            return
        self.owner.proven.add(self.own[0][0])
        fields = command.split(" ")
        if (len(fields) == 3 and fields[0] == "register" and lower_hex(fields[1], 32)
                and lower_hex(fields[2], 64) and self.control is None
                and fields[2] not in self.owner.routes):
            try:
                self.phone = raw_key(bytes.fromhex(fields[2]))
            except ValueError:
                return
            self.control = ws
            self.marks = self.own + (((address, ADDRESS_SHARES),) if address is not None else ())
            self.prefix = fields[1]
            try:
                await ws.send_str("ok")
                await ws.receive()
            finally:
                self.control = self.prefix = self.phone = None
                await self._drop_links()
            return
        if len(fields) != 3 or fields[0] != "join" or fields[1] not in SERVICES:
            return
        slot = fields[2]
        link = self.links.get(slot)
        if not link or link.service != fields[1] or link.mac is not None:
            return
        link.mac = ws
        link.paired.set()
        try:
            await self._forward(link, ws, phone=False)
        finally:
            await self._end(slot)

    async def _forward(self, link, ws, phone):
        if link.ended or not self.lease.active():
            return
        async with asyncio.timeout(5):
            await ws.send_str("ok")
            link.joined += 1
            if link.joined == 2:
                link.sending.set()
            await link.sending.wait()
        peer = link.mac if phone else link.phone
        limit = RECEIVE if phone else FRAME
        direction = "up" if phone else "down"
        if link.ended or not self.lease.active():
            return
        async for packet in ws:
            if link.ended or packet.type != WSMsgType.BINARY or not 0 < len(packet.data) <= limit:
                break
            if not await self.owner.quota.debit(len(packet.data), self.marks):
                if self.owner.quota.failed:
                    self.lease.revoke("storage")
                break
            if link.ended or not self.lease.account(link.service, direction, len(packet.data)):
                break
            await peer.send_bytes(packet.data)



class Server:
    def __init__(self, macs, quota, lease):
        self.quota, self.lease = quota, lease
        self.rate, self.unproven_rate = (TokenBucket(burst * ADDRESS_BURST, rate * ADDRESS_RATE)
                                         for burst, rate in (PROVEN_SHARE, UNPROVEN_SHARE))
        # By address, under the month's own marks (65,536 at most, made new at every start): never the address itself.
        self.here = Counter()
        self.rates = defaultdict(lambda: TokenBucket(ADDRESS_BURST, ADDRESS_RATE))
        self.open = macs is None
        self.routes = {name: Rendezvous(mac, self) for name, mac in (macs or {}).items()}
        self.proven = {route.own[0][0] for route in self.routes.values()}  # (marks too; a listed Mac needs no proof)

    def route(self, key, phone):
        route = self.routes.get(key)
        if route is None and self.open and not phone and len(self.routes) < MAX_OPEN_ROUTES:
            # The route is only a place to wait: the Mac's signed registration still proves the key.
            try:
                route = self.routes[key] = Rendezvous(raw_key(bytes.fromhex(key)), self)
            except ValueError:
                return None
        return route

    def release(self, key, route):
        if (self.open and self.routes.get(key) is route and route.control is None
                and not route.active and not route.links):
            del self.routes[key]

    async def health(self, req):
        if req.raw_path != "/health" or not self.lease.active() or self.quota.failed:
            raise web.HTTPServiceUnavailable()
        return web.Response(text="ok", headers={"Cache-Control": "no-store"})

    async def entry(self, req):
        key, role = req.match_info["key"], req.match_info["role"]
        phone = role == "phone"
        if req.raw_path != f"/{key}/{role}":
            raise web.HTTPNotFound()
        hosts = req.headers.getall("Host", [])
        origins = req.headers.getall("Origin", [])
        if ((not req.secure and req.headers.getall("X-Forwarded-Proto", []) != ["https"])
                or len(hosts) != 1 or not hosts[0]
                or origins and (not phone or origins != ["https://" + hosts[0]])):
            raise web.HTTPForbidden() if key in self.routes or self.open else web.HTTPNotFound()
        if (not self.lease.active() or self.quota.failed or
                sum(len(r.active) for r in self.routes.values()) >= MAX_SOCKETS):
            raise web.HTTPServiceUnavailable() if key in self.routes or self.open else web.HTTPNotFound()
        address = source(req)
        if address is not None:
            address = self.quota.mark("address " + address)
            if self.here[address] >= ADDRESS_SOCKETS or not self.rates[address].consume():
                raise web.HTTPTooManyRequests()
        route = self.route(key, phone)
        if route is None:
            raise web.HTTPNotFound()
        self.here[address] += 1
        try:
            return await route.entry(req, phone, address)
        finally:
            self.here[address] -= 1
            self.release(key, route)

    async def shutdown(self, app):
        self.lease.revoke()
        await asyncio.gather(*(route.shutdown(app) for route in self.routes.values()))

    def app(self):
        async def headers(req, response):
            response.headers.pop("Server", None)
            response.headers["Cache-Control"] = "no-store"

        app = web.Application(client_max_size=RECEIVE + 1)
        app.router.add_get("/health", self.health, allow_head=False)
        app.router.add_get("/{key:[0-9a-f]{64}}/{role:phone|mac}", self.entry, allow_head=False)
        app.on_shutdown.append(self.shutdown)
        app.on_response_prepare.append(headers)
        return app


def tls_context(cert, key):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_3
    tls.set_alpn_protocols(["http/1.1"])
    tls.num_tickets = 0
    tls.load_cert_chain(cert, key)
    return tls


def room_for_all():
    """The system's own limit of open files raised as far as MAX_SOCKETS needs, where this process may."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    want = MAX_SOCKETS + 64
    if 0 <= soft < want:
        resource.setrlimit(resource.RLIMIT_NOFILE, (want if hard < 0 else min(want, hard), hard))


async def serve(args):
    room_for_all()
    lease = Lease()
    lease.signals()
    macs = allowlist(os.getenv("MAC_PUBS", ""))
    tls = tls_context(args.cert, args.key) if args.cert else None
    limit = budget()
    quota = Quota(args.local_quota or STORE, limit=limit, share=limit if macs else limit // SHARES)
    try:
        broker = Server(macs, quota, lease)
        runner = web.AppRunner(broker.app(), access_log=None, shutdown_timeout=2,
                               keepalive_timeout=5, max_line_size=4096, max_field_size=4096,
                               max_headers=48)
        await runner.setup()
        try:
            site = web.TCPSite(runner, args.bind, args.port, ssl_context=tls, backlog=48)
            await site.start()
            lease.report("listening")
            await lease.wait()
        finally:
            await runner.cleanup()
    finally:
        await quota.close()
        lease.report("stopped")
    if quota.failed:
        raise OSError("storage unavailable")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--bind", choices=(HOST, "0.0.0.0"), default="0.0.0.0")
    parser.add_argument("--port", type=bounded(1, 65535), default=os.getenv("PORT", "8000"))
    parser.add_argument("--cert", type=Path, help="PEM certificate chain for direct TLS 1.3")
    parser.add_argument("--key", type=Path, help="PEM TLS private key for direct TLS only")
    parser.add_argument("--local-quota", type=Path, help="quota parent directory for loopback tests")
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error("--cert and --key must be supplied together")
    if args.local_quota is not None and args.bind != HOST:
        parser.error("test storage requires loopback")
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(serve(args))
    except (ValueError, OSError) as exc:
        parser.error("broker unavailable (" + type(exc).__name__ + ")")


if __name__ == "__main__":
    main()
