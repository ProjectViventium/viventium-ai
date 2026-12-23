"""Local, synthetic checks. No device, cloud, profile, external port or stable keys."""
import asyncio
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import aiohttp
from aiohttp import web, WSMsgType
from aiohttp.test_utils import make_mocked_request
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from multidict import CIMultiDict

import broker
import connector
import quota
from quota import Quota, LIMIT
from wire import HOST, SERVICES, FRAME, RECEIVE, MAX_LINKS, Lease, lower_hex, public_key

HERE = Path(__file__).resolve().parent


def synthetic_identity(directory):
    now = datetime.now(timezone.utc)
    signing = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "loopback-test")])
    certificate = (x509.CertificateBuilder().issuer_name(name).subject_name(name)
        .public_key(signing.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(seconds=30)).not_valid_after(now + timedelta(minutes=5))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(HOST))]), False)
        .sign(signing, hashes.SHA256()))
    cert, key = directory / "server.pem", directory / "server.key"
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(signing.private_bytes(serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return cert, key, hashlib.sha256(certificate.public_bytes(serialization.Encoding.DER)).hexdigest()


def phone_command(key, nonce, service):
    proof = key.sign(f"viv-proof-v1 {nonce} {service}".encode("ascii"))
    return f"open {service} {proof.hex()}"


def mac_command(key, nonce, command):
    proof = key.sign(f"viv-mac-v1 {nonce} {command}".encode("ascii"))
    return f"{command} {proof.hex()}"


async def wait_for(predicate, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


class LocalTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.output = io.StringIO()
        self.enterContext(redirect_stdout(self.output))
        directory = self.enterContext(tempfile.TemporaryDirectory(dir=HERE))
        self.directory = Path(directory)
        self.cert, self.tls_key, self.pin = synthetic_identity(self.directory)
        self.fingerprint = aiohttp.Fingerprint(bytes.fromhex(self.pin))
        self.phone = Ed25519PrivateKey.generate()
        self.mac = Ed25519PrivateKey.generate()
        self.route = self.mac.public_key().public_bytes_raw().hex()
        self.targets, self.ports, self.writers = {}, {}, set()
        self.hits = []
        for service in SERVICES:
            async def echo(reader, writer, service=service):
                self.writers.add(writer)
                self.hits.append(service)
                try:
                    if await reader.read(1):  # (as the Mac's own doors: nothing is said before the caller speaks)
                        writer.write(service.encode()[1:])
                    while data := await reader.read(FRAME):
                        if data == b"close-test":
                            return
                        writer.write(data)
                        await writer.drain()
                except OSError:
                    pass
                finally:
                    writer.close()
                    self.writers.discard(writer)
            server = await asyncio.start_server(echo, HOST, 0)
            self.targets[service] = server
            self.ports[service] = server.sockets[0].getsockname()[1]
        self.addAsyncCleanup(self.close_targets)
        self.session = await self.enterAsyncContext(connector.session())
        self.sockets = []
        self.addAsyncCleanup(self.close_sockets)

    async def close_targets(self):
        for server in self.targets.values():
            server.close()
            await server.wait_closed()
        await wait_for(lambda: not self.writers)

    async def close_sockets(self):
        await asyncio.gather(*(ws.close() for ws in self.sockets if not ws.closed))

    async def start(self, *, mac=True, ttl=30, max_bytes=24 * 1024 * 1024, extra=(), monthly=LIMIT, ingress=False,
                    listed=True, share=None):
        self.lease = Lease(ttl, max_bytes)
        self.quota = Quota(self.directory, limit=monthly, share=share)
        self.addAsyncCleanup(self.quota.close)
        self.server = broker.Server(broker.allowlist(",".join((self.route, *extra)) if listed else "any"),
                                    self.quota, self.lease)
        self.relay = self.server.routes.get(self.route)
        self.runner = web.AppRunner(self.server.app(), access_log=None, shutdown_timeout=1)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, HOST, 0, ssl_context=None if ingress
                                else broker.tls_context(self.cert, self.tls_key))
        await self.site.start()
        self.port = self.runner.addresses[0][1]
        self.origin = f"wss://{HOST}:{self.port}"
        self.addAsyncCleanup(self.runner.cleanup)
        if ingress:
            await self.managed_ingress()
        if mac:
            self.local = connector.Connector(self.origin, self.mac, self.phone.public_key(),
                                             self.ports, Lease(30), self.pin)
            self.task = asyncio.create_task(self.local.run())
            self.addAsyncCleanup(self.stop_mac)
            await asyncio.wait_for(self.local.ready.wait(), timeout=4)
            self.relay = self.server.routes[self.route]

    async def managed_ingress(self):
        """Local WSS terminator forwarding to the private cleartext HTTP origin."""
        origin = f"ws://{HOST}:{self.port}"

        async def forward(source, target):
            async for packet in source:
                if packet.type == WSMsgType.TEXT:
                    await target.send_str(packet.data)
                elif packet.type == WSMsgType.BINARY:
                    await target.send_bytes(packet.data)
                else:
                    return

        async def upgrade(request):
            ws = web.WebSocketResponse(compress=False, timeout=0.5)
            async with self.session.ws_connect(origin + request.raw_path,
                    headers={"X-Forwarded-Proto": "https"},
                    timeout=aiohttp.ClientWSTimeout(ws_close=0.5)) as backend:
                await ws.prepare(request)
                tasks = (asyncio.create_task(forward(ws, backend)),
                         asyncio.create_task(forward(backend, ws)))
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    await ws.close()
            return ws

        app = web.Application()
        app.router.add_get("/{key}/{role}", upgrade)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, HOST, 0, ssl_context=broker.tls_context(self.cert, self.tls_key))
        await site.start()
        self.origin = f"wss://{HOST}:{runner.addresses[0][1]}"

    async def stop_mac(self):
        self.local.lease.revoke()
        await asyncio.wait_for(self.task, timeout=4)
        self.assertFalse(self.local.jobs)

    async def dial(self, path="/phone", **kwargs):
        if path.startswith(("/mac", "/phone")):
            path = "/" + self.route + path
        ws = await self.session.ws_connect(self.origin + path, ssl=self.fingerprint,
                timeout=aiohttp.ClientWSTimeout(ws_close=0.5), **kwargs)
        self.sockets.append(ws)
        return ws

    async def challenge(self, path="/phone"):
        ws = await self.dial(path)
        nonce = await ws.receive_str(timeout=3)
        self.assertTrue(lower_hex(nonce, 64))
        return ws, nonce

    async def connected(self, service):
        ws, nonce = await self.challenge()
        await ws.send_str(phone_command(self.phone, nonce, service))
        self.assertEqual(await ws.receive_str(timeout=5), "ok")
        await ws.send_bytes(service.encode()[:1])
        self.assertEqual(await ws.receive_bytes(timeout=3), service.encode()[1:])
        return ws

    async def exchange(self, ws, size):
        data = secrets.token_bytes(size)
        await ws.send_bytes(data)
        received = bytearray()
        while len(received) < size:
            packet = await ws.receive_bytes(timeout=4)
            self.assertTrue(0 < len(packet) <= FRAME)
            received += packet
        self.assertTrue(received == data)

    async def closed(self, ws):
        message = await ws.receive(timeout=4)
        self.assertIn(message.type, (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED,
                                     WSMsgType.ERROR))

    async def denied(self, path="/phone", **kwargs):
        with self.assertRaises(aiohttp.WSServerHandshakeError) as refused:
            await self.dial(path, **kwargs)
        self.assertIn(refused.exception.status, (403, 404, 429, 503))

    async def test_routes_parallel_duplex(self):
        await self.start()
        channels = [SERVICES[i % 3] for i in range(16)]
        clients = await asyncio.gather(*(self.connected(s) for s in channels))
        self.assertEqual(len(self.relay.links), len(clients))
        sizes = [RECEIVE, FRAME] + [1024 + i for i in range(len(clients)-2)]
        await asyncio.gather(*(self.exchange(ws, size) for ws, size in zip(clients, sizes)))
        expected = 2 * sum(sizes) + sum(map(len, channels))
        self.assertEqual(self.lease.bytes, expected)
        self.assertEqual(self.local.lease.bytes, expected)
        self.assertEqual(self.local.lease.counts, self.lease.counts)
        self.assertEqual(sum(self.lease.counts.values()), expected)
        self.assertEqual(sorted(self.hits), sorted(channels))
        await self.close_sockets()
        await wait_for(lambda: not self.writers and not self.relay.links)

    async def test_health_authority_and_tls(self):
        await self.start()
        base = self.origin.replace("wss:", "https:")
        async with self.session.get(base + "/health", ssl=self.fingerprint) as result:
            self.assertEqual(result.status, 200)
            self.assertEqual(await result.text(), "ok")
        # Rejecting a self-signed cert resets the server handshake. Suppress
        # only the expected test loop's debug traceback for that specific reset.
        loop = asyncio.get_running_loop()
        previous = loop.get_exception_handler()
        def on_error(loop, context):
            if (context["message"] == "Error on transport creation for incoming connection"
                    and isinstance(context.get("exception"), ConnectionResetError)):
                return
            loop.default_exception_handler(context)
        loop.set_exception_handler(on_error)
        try:
            with self.assertRaises(aiohttp.ClientConnectorCertificateError):
                await self.session.ws_connect(self.origin + "/" + self.route + "/mac")
            await asyncio.sleep(0.01)
        finally:
            loop.set_exception_handler(previous)
        with self.assertRaises(aiohttp.ServerFingerprintMismatch):
            await self.session.ws_connect(self.origin + "/" + self.route + "/mac",
                                          ssl=aiohttp.Fingerprint(secrets.token_bytes(32)))
        trust = ssl.create_default_context(cafile=self.cert)
        async with self.session.ws_connect(self.origin + "/" + self.route + "/mac", ssl=trust) as trusted:
            self.assertTrue(lower_hex(await trusted.receive_str(timeout=2), 64))
        for path in ("/phone?port=1", "/mac?target=call", "/health?detail=true", "/unknown"):
            await self.denied(path)
        await self.denied(origin="https://different.invalid")
        await self.denied("/mac", origin=base)
        self.assertFalse(self.hits)

    async def test_phone_proof_negative(self):
        await self.start()
        ws, nonce = await self.challenge()
        replay = phone_command(self.phone, nonce, "page")
        await ws.close()
        for invalid in (lambda n: replay, lambda n: phone_command(self.mac, n, "page"),
                lambda n: phone_command(self.phone, n, "page").replace("page", "call"),
                lambda n: phone_command(self.phone, n, "other"),
                lambda n: phone_command(self.phone, n, "call") + " ",
                lambda n: "register", lambda n: "open page " + "F" * 128):
            ws, fresh = await self.challenge()
            self.assertNotEqual(fresh, nonce)
            await ws.send_str(invalid(fresh))
            await self.closed(ws)
        ws, _ = await self.challenge()
        await ws.send_bytes(b"binary not accepted")
        await self.closed(ws)
        self.assertEqual(self.lease.opens, 0)
        self.assertFalse(self.hits)
        await self.connected("page")

    async def test_mac_proof_negative(self):
        await self.start(mac=False)
        await self.denied()
        reg = "register " + secrets.token_hex(16) + " " + self.phone.public_key().public_bytes_raw().hex()
        ws, nonce = await self.challenge("/mac")
        proof = mac_command(self.mac, nonce, reg)
        await ws.close()
        for invalid in (lambda n: proof, lambda n: mac_command(self.phone, n, reg),
                        lambda n: mac_command(self.mac, n, reg + " extra"),
                        lambda n: mac_command(self.mac, n, "join media " + secrets.token_hex(16)),
                        lambda n: phone_command(self.phone, n, "page")):
            ws, fresh = await self.challenge("/mac")
            await ws.send_str(invalid(fresh))
            await self.closed(ws)
            self.assertIsNone(self.relay.control)
        control, fresh = await self.challenge("/mac")
        await control.send_str(mac_command(self.mac, fresh, reg))
        self.assertEqual(await control.receive_str(timeout=2), "ok")
        duplicate, fresh = await self.challenge("/mac")
        await duplicate.send_str(mac_command(self.mac, fresh, reg))
        await self.closed(duplicate)
        self.assertFalse(self.hits)

    async def test_mac_rejects_forged_or_replayed_offer(self):
        # Each is ignored: nothing opens for it, and the running call and the registration go on.
        await self.start()
        ws, nonce = await self.challenge()
        accepted = phone_command(self.phone, nonce, "call")
        await ws.send_str(accepted)
        self.assertEqual(await ws.receive_str(timeout=3), "ok")
        await ws.send_bytes(b"c")
        self.assertEqual(await ws.receive_bytes(timeout=3), b"all")
        control, slot = self.relay.control, secrets.token_hex(16)

        def offer(key, nonce):
            return f"page {slot} {nonce} " + phone_command(key, nonce, "page").split(" ")[2]

        fresh = self.relay.prefix + secrets.token_hex(16)
        genuine = offer(self.phone, fresh)
        for bad in (offer(self.mac, fresh),  # (forged)
                    offer(self.phone, secrets.token_hex(32)),  # (genuine, but tied to another registration)
                    f"call {slot} {nonce} {accepted.split(' ')[2]}",  # (replayed)
                    "", "page", genuine + " more", genuine[:-1], genuine.replace(slot, slot[1:]),
                    genuine + " " * 100, genuine.replace("page", "p\u00e4ge")):  # (malformed)
            await control.send_str(bad)
            await self.exchange(ws, 1024)
        # The same registration takes a genuine one after them, so each of them has been read.
        await self.connected("media")
        self.assertIs(self.relay.control, control)
        self.assertEqual(self.hits, ["call", "media"])
        self.assertEqual(self.local.lease.opens, 2)
        await self.exchange(ws, 1024)

    async def test_an_offer_beyond_the_streams_opens_none_and_cuts_none(self):
        self.enterContext(patch("connector.MAX_LINKS", 1))
        await self.start()
        control, call = self.relay.control, await self.connected("call")
        surplus, nonce = await self.challenge()
        command = phone_command(self.phone, nonce, "page")
        await surplus.send_str(command)
        await wait_for(lambda: len(self.relay.links) == 2)
        slot = next(slot for slot, link in self.relay.links.items() if link.service == "page")
        await self.exchange(call, 1024)
        await call.send_bytes(b"close-test")
        await self.closed(call)
        await wait_for(lambda: not self.local.jobs)
        await control.send_str(f"page {slot} {nonce} {command.split(' ')[2]}")  # (nor later, when there is room)
        await self.connected("media")
        self.assertIs(self.relay.control, control)
        self.assertEqual(self.hits, ["call", "media"])

    async def test_a_full_set_of_used_nonces_waits_for_the_running_stream(self):
        self.enterContext(patch("connector.MAX_USED", 1))
        await self.start()
        control, call = self.relay.control, await self.connected("call")
        for _ in range(3):  # (past the mark, up to four times it)
            await (await self.connected("page")).close()
        late, nonce = await self.challenge()
        await late.send_str(phone_command(self.phone, nonce, "media"))  # (one more is ignored)
        await wait_for(lambda: any(link.service == "media" for link in self.relay.links.values()))
        await self.exchange(call, 1024)
        self.assertIs(self.relay.control, control)
        await call.send_bytes(b"close-test")
        await self.closed(call)
        await wait_for(lambda: not self.local.jobs)
        lost, nonce = await self.challenge()
        await lost.send_str(phone_command(self.phone, nonce, "media"))  # (the next offer finds no stream: it renews)
        await self.closed(lost)
        await wait_for(lambda: self.relay.control not in (None, control) and self.local.ready.is_set())
        await self.exchange(await self.connected("call"), 1024)
        self.assertEqual(self.hits, ["call", "page", "page", "page", "call"])

    async def test_control_loss_redial_and_eof(self):
        await self.start()
        ws = await self.connected("call")
        old = self.relay.control
        await old.close()
        await self.closed(ws)
        await wait_for(lambda: self.relay.control is not None and self.relay.control is not old)
        await wait_for(self.local.ready.is_set)
        fresh = await self.connected("call")
        await self.exchange(fresh, 2048)
        await fresh.send_bytes(b"close-test")
        await self.closed(fresh)
        await wait_for(lambda: not self.writers and not self.relay.links)

    async def test_bad_frames_and_bounds(self):
        await self.start()
        for invalid in (b"", b"X" * (RECEIVE + 1), "not binary"):
            ws = await self.connected("call")
            if isinstance(invalid, str):
                await ws.send_str(invalid)
            else:
                await ws.send_bytes(invalid)
            await self.closed(ws)
        self.assertEqual(self.lease.counts["call_up"], 3)  # (the letter that asked, each time)
        self.relay.phone_rate.tokens = 0
        self.relay.phone_rate.when = time.monotonic()
        await self.denied()
        await asyncio.sleep(0.25)
        await self.connected("page")

    async def test_max_links(self):
        await self.start()
        clients = await asyncio.gather(*(self.connected("page") for _ in range(MAX_LINKS)))
        await self.denied()
        self.assertEqual(len(self.relay.links), MAX_LINKS)
        await clients[0].close()
        await wait_for(lambda: len(self.local.jobs) < MAX_LINKS and len(self.relay.links) < MAX_LINKS)
        await self.connected("media")

    async def test_exact_and_over_cap(self):
        await self.start(max_bytes=12)
        ws = await self.connected("page")
        await self.exchange(ws, 3)
        self.assertEqual(self.lease.bytes, 10)
        await ws.send_bytes(b"abc")
        await self.closed(ws)
        self.assertEqual(self.lease.bytes, 10)
        self.assertEqual(self.lease.reason, "byte_limit")
        await self.denied()
        lease = Lease(max_bytes=1)
        self.assertTrue(lease.account("media", "down", 1))
        self.assertFalse(lease.account("media", "up", 1))
        self.assertEqual(lease.reason, "byte_limit")
        self.assertEqual(lease.bytes, 1)

    async def test_local_revoke(self):
        await self.start()
        s1 = await self.connected("media")
        s2 = await self.connected("page")
        await self.stop_mac()
        await asyncio.gather(self.closed(s1), self.closed(s2))
        await wait_for(lambda: not self.writers and not self.relay.links)
        await self.denied()

    async def test_configuration(self):
        private, public = self.directory / "mac.key", self.directory / "mac.pub"
        connector.keygen(private, public)
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)
        self.assertTrue(connector.load_private(private).public_key().public_bytes_raw()
                        == public.read_bytes())
        with self.assertRaises(FileExistsError):
            connector.keygen(private, public)
        private.chmod(0o644)
        with self.assertRaises(ValueError):
            connector.load_private(private)
        with patch.dict(os.environ, {"TEST_VERIFY_KEY": public.read_bytes().hex()}):
            self.assertTrue(public_key(None, "TEST_VERIFY_KEY").public_bytes_raw() == public.read_bytes())
            with self.assertRaises(ValueError):
                public_key(public, "TEST_VERIFY_KEY")
        with self.assertRaises(ValueError):
            broker.allowlist(self.route + "," + self.route)
        for invalid in ("ws://localhost", "https://localhost", "wss://localhost?test",
                        "wss://user@localhost", "wss://localhost/path", "wss://localhost#fragment"):
            with self.assertRaises(ValueError):
                connector.mac_url(invalid, self.mac.public_key())
        for invalid in ({**self.ports, "other": 1}, {**self.ports, "page": 0},
                        {**self.ports, "page": self.ports["media"]}):
            with self.assertRaises(ValueError):
                connector.Connector("wss://localhost", self.mac, self.phone.public_key(),
                                    invalid, Lease())

    async def test_mac_join_service_and_slot(self):
        await self.start(mac=False)
        reg = "register " + secrets.token_hex(16) + " " + self.phone.public_key().public_bytes_raw().hex()
        control, nonce = await self.challenge("/mac")
        await control.send_str(mac_command(self.mac, nonce, reg))
        self.assertEqual(await control.receive_str(timeout=2), "ok")
        phone, nonce = await self.challenge()
        await phone.send_str(phone_command(self.phone, nonce, "media"))
        _, slot, _, _ = (await control.receive_str(timeout=2)).split(" ")
        for command in ("join page " + slot, "join media " + secrets.token_hex(16)):
            wrong, nonce = await self.challenge("/mac")
            await wrong.send_str(mac_command(self.mac, nonce, command))
            await self.closed(wrong)
        self.assertFalse(self.relay.links[slot].paired.is_set())
        good, nonce = await self.challenge("/mac")
        await good.send_str(mac_command(self.mac, nonce, "join media " + slot))
        self.assertEqual(await good.receive_str(timeout=2), "ok")
        self.assertEqual(await phone.receive_str(timeout=2), "ok")
        duplicate, nonce = await self.challenge("/mac")
        await duplicate.send_str(mac_command(self.mac, nonce, "join media " + slot))
        await self.closed(duplicate)
        await good.send_bytes(b"x" * (FRAME + 1))
        await self.closed(phone)
        self.assertEqual(self.lease.bytes, 0)

    async def test_connector_disallows_redirect(self):
        redirected = []
        async def redirect(req):
            raise web.HTTPFound("/elsewhere")
        async def unexpected(req):
            redirected.append(True)
            return web.Response()
        app = web.Application()
        app.router.add_get("/mac", redirect)
        app.router.add_get("/elsewhere", unexpected)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, HOST, 0, ssl_context=broker.tls_context(self.cert, self.tls_key))
        await site.start()
        with self.assertRaises(ConnectionError):
            await self.session.ws_connect(f"wss://{HOST}:{runner.addresses[0][1]}/mac",
                                          ssl=self.fingerprint)
        self.assertFalse(redirected)

    async def child(self, *args, env=None):
        paths = {name: os.environ[name] for name in ("PYTHONPATH",) if name in os.environ}
        proc = await asyncio.create_subprocess_exec(sys.executable, "-B", *map(str, args),
                cwd=HERE, env={**paths, **(env or {})}, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        async def stop():
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
                    self.fail("child did not stop")
        self.addAsyncCleanup(stop)
        return proc

    async def event(self, proc, name):
        async with asyncio.timeout(5):
            while line := await proc.stdout.readline():
                report = json.loads(line)
                self.assertEqual(set(report), {"event", "reason", "opens", "peak", "bytes", "traffic"})
                if report["event"] == name:
                    return report
        self.fail("missing " + name)

    async def clean_exit(self, proc):
        self.assertEqual(await asyncio.wait_for(proc.wait(), timeout=5), 0)
        self.assertFalse(await proc.stderr.read())

    async def start_cli(self, *, ttl=30, platform=False, watch=False):
        private, public = self.directory / "mac.key", self.directory / "mac.pub"
        create = await self.child("connector.py", "keygen", "--private", private, "--public", public)
        await self.clean_exit(create)
        phone_pub = self.directory / "phone.pub"
        phone_pub.write_bytes(self.phone.public_key().public_bytes_raw())
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        self.origin = f"wss://{HOST}:{port}"
        self.route = public.read_bytes().hex()
        server = await self.child("broker.py", "--cert", self.cert, "--key", self.tls_key,
                                  "--local-quota", self.directory, "--bind", HOST,
                                  env={"PORT": str(port), "MAC_PUBS": self.route})
        await self.event(server, "listening")
        ports = [arg for name in SERVICES for arg in ("--" + name + "-port", self.ports[name])]
        opts = () if platform else ("--pin", self.pin)
        env = {"PHONE_PUB_HEX": phone_pub.read_bytes().hex()}
        if watch:
            env.pop("PHONE_PUB_HEX")
            opts = (*opts, "--phone-pub", str(phone_pub))
        if platform:
            env["SSL_CERT_FILE"] = str(self.cert)
        mac = await self.child("connector.py", "connect", "--relay", self.origin,
                               "--private", private, "--ttl", ttl, *opts, *ports, env=env)
        await self.event(mac, "registered")
        return server, mac

    async def test_cli_stats_and_revoke(self):
        server, mac = await self.start_cli()
        clients = await asyncio.gather(*(self.connected(s) for s in SERVICES))
        await asyncio.gather(*(self.exchange(ws, 1000) for ws in clients))
        for process in (server, mac):
            process.send_signal(signal.SIGUSR1)
            report = await self.event(process, "totals")
            self.assertEqual(report["bytes"], 6000 + sum(map(len, SERVICES)))
            self.assertEqual(report["opens"], 3)
        server.terminate()
        await asyncio.gather(*(self.closed(ws) for ws in clients))
        self.assertEqual((await self.event(server, "stopped"))["reason"], "revoked")
        await self.clean_exit(server)
        await self.event(mac, "reconnecting")
        mac.terminate()
        self.assertEqual((await self.event(mac, "stopped"))["reason"], "revoked")
        await self.clean_exit(mac)
        await wait_for(lambda: not self.writers)

    async def test_cli_expiry_trusted_ca(self):
        server, mac = await self.start_cli(ttl=2, platform=True)
        ws = await self.connected("call")
        await self.exchange(ws, 100)
        await self.closed(ws)
        self.assertEqual((await self.event(mac, "stopped"))["reason"], "expired")
        await self.clean_exit(mac)
        server.terminate()
        await self.clean_exit(server)

    async def test_cli_local_ingress(self):
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        env = {"PORT": str(port), "MAC_PUBS": self.route}
        server = await self.child("broker.py", "--bind", HOST, "--local-quota", self.directory, env=env)
        await self.event(server, "listening")
        async with self.session.get(f"http://{HOST}:{port}/health") as result:
            self.assertEqual(result.status, 200)
            self.assertEqual(await result.text(), "ok")
            self.assertNotIn("Server", result.headers)
        origin = f"ws://{HOST}:{port}/{self.route}/mac"
        with self.assertRaises(aiohttp.WSServerHandshakeError) as refused:
            await self.session.ws_connect(origin)
        self.assertEqual(refused.exception.status, 403)
        async with self.session.ws_connect(origin, headers={"X-Forwarded-Proto": "https"}) as ws:
            self.assertTrue(lower_hex(await ws.receive_str(timeout=2), 64))
        server.terminate()
        await self.clean_exit(server)

    async def test_cli_rotation(self):
        server, mac = await self.start_cli(watch=True)
        ws = await self.connected("call")
        await self.exchange(ws, 128)
        old_key = self.phone
        self.phone = Ed25519PrivateKey.generate()
        path = self.directory / "phone.pub"
        temp = self.directory / "new.pub"
        temp.write_bytes(self.phone.public_key().public_bytes_raw())
        temp.replace(path)
        await self.closed(ws)
        await self.event(mac, "unregistered")
        await self.event(mac, "registered")
        wrong, nonce = await self.challenge()
        await wrong.send_str(phone_command(old_key, nonce, "media"))
        await self.closed(wrong)
        new = await self.connected("page")
        await self.exchange(new, 128)
        path.unlink()
        await self.closed(new)
        await self.event(mac, "unregistered")
        await self.denied()
        path.write_bytes(b"invalid")
        await asyncio.sleep(0.6)
        await self.denied()
        path.write_bytes(self.phone.public_key().public_bytes_raw())
        await self.event(mac, "registered")
        await self.connected("media")
        mac.terminate()
        await self.clean_exit(mac)
        server.terminate()
        await self.clean_exit(server)

    async def test_allowlist_and_route_isolation(self):
        self.assertIsNone(broker.allowlist("any"))
        for invalid in ("", self.route + ",", self.route + " ", self.route.upper(), "b" * 64,
                        ",".join(secrets.token_hex(32) for _ in range(broker.MAX_ROUTES + 1))):
            with self.assertRaises(ValueError):
                broker.allowlist(invalid)
        extra_mac = Ed25519PrivateKey.generate()
        extra_phone = Ed25519PrivateKey.generate()
        other = extra_mac.public_key().public_bytes_raw().hex()
        await self.start(extra=[other])
        await self.denied("/" + secrets.token_hex(32) + "/phone")
        await self.denied("/" + self.route.upper() + "/mac")
        with self.assertRaises(aiohttp.WSServerHandshakeError):
            await self.session.ws_connect(self.origin + "/phone", ssl=self.fingerprint)
        # The first Mac cannot sign a registration under another allowlisted route.
        ws, nonce = await self.challenge("/" + other + "/mac")
        registration = "register " + secrets.token_hex(16) + " " + self.phone.public_key().public_bytes_raw().hex()
        await ws.send_str(mac_command(self.mac, nonce, registration))
        await self.closed(ws)
        self.assertIsNone(self.server.routes[other].control)
        # Neither allowlisted Mac key can be registered as a phone.
        for value in (other, self.route):
            ws, nonce = await self.challenge("/" + other + "/mac")
            registration = "register " + secrets.token_hex(16) + " " + value
            await ws.send_str(mac_command(extra_mac, nonce, registration))
            await self.closed(ws)
        # Use a different target map to prove streams stay in the correct route.
        swapped = {**self.ports, "page": self.ports["call"], "call": self.ports["page"]}
        second = connector.Connector(self.origin, extra_mac, extra_phone.public_key(), swapped,
                                     Lease(30), self.pin)
        task = asyncio.create_task(second.run())
        try:
            await asyncio.wait_for(second.ready.wait(), timeout=3)
            for path, wrong in (("/phone", extra_phone), ("/" + other + "/phone", self.phone)):
                ws, nonce = await self.challenge(path)
                await ws.send_str(phone_command(wrong, nonce, "page"))
                await self.closed(ws)
            self.assertFalse(self.hits)
            initial = await self.connected("page")
            extra, nonce = await self.challenge("/" + other + "/phone")
            await extra.send_str(phone_command(extra_phone, nonce, "page"))
            self.assertEqual(await extra.receive_str(timeout=3), "ok")
            await extra.send_bytes(b"c")
            self.assertEqual(await extra.receive_bytes(timeout=3), b"all")
            await asyncio.gather(self.exchange(initial, 1000), self.exchange(extra, 2000))
            self.assertEqual(self.lease.bytes, 6008)
            self.assertEqual(self.quota.reserved - self.quota.credit, 6008)
            second.lease.revoke()
            await self.closed(extra)
            await self.exchange(initial, 100)
        finally:
            second.lease.revoke()
            await asyncio.wait_for(task, timeout=3)

    async def test_monthly_cap_live_pair(self):
        await self.start(monthly=12)
        ws = await self.connected("page")
        await self.exchange(ws, 4)
        self.assertEqual(self.lease.bytes, 12)
        self.assertFalse(self.quota.available())
        await self.denied()
        await ws.send_bytes(b"x")
        await self.closed(ws)
        self.assertEqual(self.lease.bytes, 12)
        self.assertTrue(self.lease.active())

    async def another_mac(self):
        await self.stop_mac()
        self.mac = Ed25519PrivateKey.generate()
        self.route = self.mac.public_key().public_bytes_raw().hex()
        while self.quota.mark(self.route) in self.met:  # (two of the table's 65,536 places can be the same)
            self.quota.salt = secrets.token_bytes(16)
        self.met.add(self.quota.mark(self.route))
        self.local = connector.Connector(self.origin, self.mac, self.phone.public_key(), self.ports, Lease(30), self.pin)
        self.task = asyncio.create_task(self.local.run())
        await asyncio.wait_for(self.local.ready.wait(), timeout=4)

    async def test_a_share_for_one_mac_and_five_for_one_address(self):
        at = self.enterContext(patch("broker.source", return_value="192.0.2.1"))
        await self.start(listed=False, share=12)
        self.met = {self.quota.mark(self.route), self.quota.mark("address 192.0.2.1"), self.quota.mark("address 192.0.2.2")}
        for used in range(broker.ADDRESS_SHARES):
            if used:
                await self.another_mac()
            ws = await self.connected("page")
            await self.exchange(ws, 4)  # ("page" and 4 bytes there and back: its 12)
            await self.denied()
            await ws.send_bytes(b"x")
            await self.closed(ws)
        await self.another_mac()  # (one key more, behind the same address)
        await self.denied()
        at.return_value = "192.0.2.2"  # (someone else)
        await self.another_mac()
        await self.exchange(await self.connected("page"), 4)
        self.assertTrue(self.lease.active())

    async def test_one_home_never_meets_its_address_limit(self):
        # Phone and Mac behind one address, not finding each other at home: as many quick streams as the route allows.
        self.enterContext(patch("broker.source", return_value="192.0.2.1"))
        await self.start(listed=False)
        for _ in range(45):  # (each is a handshake of the phone's and one of the Mac's)
            await (await self.connected("page")).close()

    async def test_one_address_leaves_the_others_their_handshakes_and_places(self):
        self.enterContext(patch("broker.ADDRESS_BURST", 64))  # (this client holds 100 connections at most)
        self.enterContext(patch("broker.ADDRESS_RATE", 8))
        await self.start(mac=False, listed=False)

        async def asked(address):
            try:
                return await self.dial("/" + secrets.token_hex(32) + "/mac", headers={"Client-IP": address})
            except aiohttp.WSServerHandshakeError as refused:
                return refused.status

        one, other = "192.0.2.1:50000", "[2001:db8:1:2::9]:443"
        while self.quota.mark("address 192.0.2.1") == self.quota.mark("address 2001:db8:1::/56"):
            self.quota.salt = secrets.token_bytes(16)
        got = [await asked(one) for _ in range(200)]  # (unsigned, as fast as one caller can)
        self.assertEqual(got[-1], 429)
        self.assertLess(sum(ws != 429 for ws in got), 100)
        self.assertIsInstance(await asked(other), aiohttp.ClientWebSocketResponse)
        self.assertEqual(await asked("made up"), 403)  # (no way out of the count)
        self.assertEqual(await asked(one + ", 198.51.100.1"), 403)
        self.server.rates.clear()
        for ws in got:
            if ws != 429:
                await ws.close()
        await wait_for(lambda: not any(self.server.here.values()) or sum(self.server.here.values()) == 1)
        with patch("broker.ADDRESS_SOCKETS", 3):
            held = [await asked(one) for _ in range(3)]
            self.assertEqual(await asked(one), 429)
            self.assertIsInstance(await asked(other), aiohttp.ClientWebSocketResponse)
            await held[0].close()
            await wait_for(lambda: self.server.here[self.quota.mark("address 192.0.2.1")] == 2)
            self.assertIsInstance(await asked(one), aiohttp.ClientWebSocketResponse)

    async def test_random_keys_leave_the_proven_homes_their_handshakes(self):
        burst, rate = broker.ADDRESS_BURST, broker.ADDRESS_RATE
        self.enterContext(patch("broker.ADDRESS_BURST", 8))
        self.enterContext(patch("broker.ADDRESS_RATE", 0.01))
        await self.start(listed=False)

        async def knock(address):
            try:
                ws = await self.dial("/" + secrets.token_hex(32) + "/mac", headers={"Client-IP": address})
            except aiohttp.WSServerHandshakeError as refused:
                return refused.status
            await ws.close()

        got = [await knock(f"192.0.2.{n}") for n in range(10) for _ in range(5)]  # (each below its own limit)
        self.assertEqual(got[:10], [None] * 10)
        self.assertEqual(got[-10:], [429] * 10)
        await self.exchange(await self.connected("page"), 1024)  # (the phone's handshake, and its Mac's)
        old = self.relay.control
        await old.close()
        await wait_for(lambda: (route := self.server.routes.get(self.route)) and route.control not in (None, old))
        await self.exchange(await self.connected("call"), 1024)
        self.assertEqual(await knock("192.0.2.99"), 429)  # (the knocks' own allowance is still used up)
        # Knocks that say nothing, each held for the 5 s of text_frame and the close: never every route.
        most = broker.UNPROVEN_SHARE[0] * burst + 5.5 * broker.UNPROVEN_SHARE[1] * rate
        self.assertLess(most, 0.6 * broker.MAX_OPEN_ROUTES)

    def test_the_address_is_the_one_the_front_end_says(self):
        def said(*values, **more):
            return broker.source(make_mocked_request("GET", "/", headers=CIMultiDict(
                [("Client-IP", v) for v in values] + [(k.replace("_", "-"), v) for k, v in more.items()])))
        for value in ("192.0.2.7", "192.0.2.7:50123", " 192.0.2.7 ", "::ffff:192.0.2.7", "[::ffff:192.0.2.7]:50123"):
            self.assertEqual(said(value), "192.0.2.7", value)
        for value in ("2001:db8:1:2::9", "2001:db8:1:2:3:4:5:6", "[2001:db8:1:2::9]", "[2001:db8:1:2::9]:443"):
            self.assertEqual(said(value), "2001:db8:1::/56", value)
        self.assertEqual(said("192.0.2.7", X_Forwarded_For="198.51.100.1"), "192.0.2.7")
        self.assertEqual(said("2001:db8:1:ff::9"), "2001:db8:1::/56")
        self.assertEqual(said("2001:db8:1:100::9"), "2001:db8:1:100::/56")
        self.assertIsNone(said())
        self.assertIsNone(said(X_Forwarded_For="198.51.100.1"))  # (a caller can write that one)
        for values in (("",), ("unknown",), ("192.0.2.7", "198.51.100.1"), ("192.0.2.7", "192.0.2.7"),
                       ("192.0.2.7, 198.51.100.1",), ("192.0.2.7:50123, 198.51.100.1",),
                       ("[2001:db8::1]:443, 198.51.100.1",), ("[2001:db8::1",), ("192.0.2.7:",), ("made up",)):
            with self.assertRaises(web.HTTPForbidden, msg=values):
                said(*values)

    async def test_the_open_file_limit_fits_every_place(self):
        soft = {"now": (256, 1 << 20)}
        with patch("broker.resource.getrlimit", lambda _: soft["now"]), \
                patch("broker.resource.setrlimit", lambda _, new: soft.update(now=new)):
            broker.room_for_all()
            self.assertEqual(soft["now"], (broker.MAX_SOCKETS + 64, 1 << 20))
            for kept in ((1 << 16, 1 << 20), (-1, -1)):  # (more already, or no limit at all: left alone)
                soft["now"] = kept
                broker.room_for_all()
                self.assertEqual(soft["now"], kept)

    async def test_quota_storage_failure_stops_forwarding(self):
        await self.start()
        with patch("quota.os.fsync", side_effect=OSError("synthetic unavailable storage")):
            ws, nonce = await self.challenge()
            await ws.send_str(phone_command(self.phone, nonce, "page"))
            self.assertEqual(await ws.receive_str(timeout=2), "ok")
            await ws.send_bytes(b"p")
            await self.closed(ws)
        self.assertTrue(self.quota.failed)
        self.assertEqual(self.lease.reason, "storage")
        self.assertEqual(self.lease.bytes, 0)
        await self.denied()

    async def test_mac_registers_itself_without_a_list(self):
        # MAC_PUBS=any: a Mac that proves its own key gets a route, carries a phone, and its route goes when it leaves.
        await self.start(listed=False)
        ws = await self.connected("page")
        await self.exchange(ws, 64)
        await ws.close()
        stranger = secrets.token_hex(32)
        await self.denied("/" + stranger + "/phone")
        # A key that does not sign leaves no route behind.
        ws, nonce = await self.challenge("/" + stranger + "/mac")
        await ws.send_str("register " + secrets.token_hex(16) + " " + secrets.token_hex(32) + " " + "0" * 128)
        await self.closed(ws)
        await wait_for(lambda: stranger not in self.server.routes)
        await self.stop_mac()
        await wait_for(lambda: self.route not in self.server.routes)
        await self.denied()

    async def test_money_cap_sets_the_allowance(self):
        self.assertEqual(quota.budget({}), LIMIT)  # US$50 less the host buys more than the ceiling
        self.assertEqual(quota.affordable(50, 18, 0.087), LIMIT)
        self.assertEqual(quota.affordable(18.5, 18, 0.1), int(0.5 / 0.1 / 1.15 * 1e9))
        self.assertEqual(quota.affordable(17, 18, 0.087), 0)
        for bad in ({"RELAY_USD_PER_GB": "0"}, {"RELAY_MONTHLY_USD": "nan"}, {"RELAY_FIXED_USD": "inf"}):
            with self.assertRaises(ValueError):
                quota.budget(bad)
        # A made count at the cap: the relay refuses a new phone and stops the open one.
        await self.start(monthly=quota.affordable(24, 18, 1e9, overhead=1))  # US$1 a byte: six bytes
        ws = await self.connected("page")
        await self.exchange(ws, 1)
        self.assertFalse(self.quota.available())
        await self.denied()
        await ws.send_bytes(b"x")
        await self.closed(ws)

    async def test_worker_exclusion_and_invalid_allowlist(self):
        env = {"MAC_PUBS": self.route}
        args = ("broker.py", "--bind", HOST, "--local-quota", self.directory)
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        first = await self.child(*args, "--port", port, env=env)
        await self.event(first, "listening")
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            other = sock.getsockname()[1]
        second = await self.child(*args, "--port", other, env=env)
        self.assertNotEqual(await asyncio.wait_for(second.wait(), timeout=3), 0)
        self.assertFalse(await second.stdout.read())
        self.assertNotIn(self.route.encode(), await second.stderr.read())
        first.terminate()
        await self.clean_exit(first)
        invalid = await self.child(*args, "--port", port, env={"MAC_PUBS": self.route + ","})
        self.assertNotEqual(await asyncio.wait_for(invalid.wait(), timeout=3), 0)
        self.assertFalse(await invalid.stdout.read())
        self.assertNotIn(self.route.encode(), await invalid.stderr.read())


    async def test_tls_page_and_media_through_managed_ingress(self):
        # The inner TLS handshake reaches the test phone port, independent of
        # the other certificate terminating WSS at the simulated ingress.
        inner = self.directory / "inner"
        inner.mkdir()
        cert, key, pin = synthetic_identity(inner)
        self.assertNotEqual(pin, self.pin)
        request = b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"
        expected = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
        seen = asyncio.Event()

        async def serve(reader, writer):
            try:
                if await reader.readuntil(b"\r\n\r\n") == request:
                    seen.set()
                    writer.write(expected)
                    await writer.drain()
            except (OSError, asyncio.IncompleteReadError):
                pass
            finally:
                writer.close()

        server = await asyncio.start_server(serve, HOST, 0,
                                            ssl=broker.tls_context(cert, key))
        self.targets["page"].close()
        await self.targets["page"].wait_closed()
        self.targets["page"] = server
        self.ports["page"] = server.sockets[0].getsockname()[1]
        await self.start(ingress=True)
        ws, nonce = await self.challenge()
        await ws.send_str(phone_command(self.phone, nonce, "page"))
        self.assertEqual(await ws.receive_str(timeout=4), "ok")
        inbound, outbound = ssl.MemoryBIO(), ssl.MemoryBIO()
        context = ssl.create_default_context(cafile=cert)
        client = context.wrap_bio(inbound, outbound, server_hostname=HOST)

        async def flush():
            while outbound.pending:
                await ws.send_bytes(outbound.read(FRAME))

        async def step(action):
            while True:
                try:
                    result = action()
                except ssl.SSLWantReadError:
                    await flush()
                    inbound.write(await ws.receive_bytes(timeout=3))
                else:
                    await flush()
                    return result

        await step(client.do_handshake)
        self.assertTrue(hashlib.sha256(client.getpeercert(binary_form=True)).hexdigest() == pin)
        self.assertEqual(await step(lambda: client.write(request)), len(request))
        self.assertEqual(await step(lambda: client.read(1024)), expected)
        self.assertTrue(seen.is_set())
        await ws.close()
        media = await self.connected("media")
        await self.exchange(media, RECEIVE)
        self.assertGreater(self.lease.counts["page_up"], len(request))
        self.assertEqual(self.lease.counts["media_up"], 1 + RECEIVE)

    async def test_failed_auth_replenishes_without_restart(self):
        await self.start()
        self.relay.phone_rate = broker.TokenBucket(burst=2, rate=0.1)
        for _ in range(2):
            ws, nonce = await self.challenge()
            await ws.send_str(phone_command(self.mac, nonce, "call"))
            await self.closed(ws)
        await self.denied()
        self.assertEqual(self.quota.reserved, 0)
        self.assertEqual(self.lease.opens, 0)
        self.relay.phone_rate.when -= 11
        await self.connected("media")


class QuotaTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(dir=HERE))
        self.directory = Path(directory)
        self.month = 202612

    def new(self, limit=100, block=20):
        q = Quota(self.directory, limit=limit, block=block, month=lambda: self.month)
        self.addAsyncCleanup(q.close)
        return q

    async def test_prepaid_restart_month_rollover(self):
        self.assertEqual(LIMIT, 60_000_000_000)
        q = self.new()
        self.assertTrue(await q.debit(1))
        self.assertEqual((q.reserved, q.credit), (20, 19))
        with self.assertRaises(OSError):
            self.new()
        await q.close()
        q = self.new()
        self.assertEqual((q.reserved, q.credit), (20, 0))
        self.assertFalse(await q.debit(81))
        self.assertTrue(await q.debit(80))
        self.assertFalse(q.available())
        self.month = 202701
        self.assertTrue(await q.debit(3))
        self.assertEqual((q.month, q.reserved, q.credit), (202701, 20, 17))
        self.month = 202612
        self.assertFalse(await q.debit(1))
        self.assertTrue(q.failed)
        await q.close()
        with self.assertRaises(OSError):
            self.new()

    async def test_a_lower_allowance_starts_and_waits_for_the_next_month(self):
        q = self.new()
        self.assertTrue(await q.debit(60))
        await q.close()
        q = self.new(limit=50)
        self.assertFalse(q.available())
        self.assertFalse(await q.debit(1))
        self.month = 202701
        self.assertTrue(await q.debit(50))

    async def test_one_mac_has_a_share_and_the_others_keep_theirs(self):
        q = Quota(self.directory, limit=100, block=20, month=lambda: self.month, share=30)
        self.addAsyncCleanup(q.close)
        one, other = q.mark("a" * 64), q.mark("b" * 64)
        while one == other:  # (two of the table's 65,536 places can be the same)
            other = q.mark(secrets.token_hex(32))
        one, other = ((one, 1),), ((other, 1),)
        self.assertTrue(await q.debit(30, one))
        self.assertFalse(q.available(one))
        self.assertFalse(await q.debit(1, one))
        self.assertTrue(q.available(other))
        self.assertTrue(await q.debit(10, other))
        self.assertEqual(q.reserved - q.credit, 40)  # (a refused packet is not counted)
        self.month = 202701
        self.assertTrue(q.available(one))
        self.assertTrue(await q.debit(30, one))
        self.assertFalse(await q.debit(1, one))

    async def test_parallel_debits_are_serialized(self):
        q = self.new(limit=105, block=11)
        answers = await asyncio.gather(*(q.debit(7) for _ in range(30)))
        self.assertEqual(sum(answers), 15)
        self.assertEqual((q.reserved, q.credit), (105, 0))
        self.assertFalse(await q.debit(1))
        self.assertFalse(q.failed)

    async def test_cancellation_preserves_prepaid_accounting(self):
        q = self.new()
        task = asyncio.create_task(q.debit(13))
        await asyncio.sleep(0)
        self.assertIsNotNone(q.pending)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(await q.debit(1))
        self.assertEqual((q.reserved, q.credit), (20, 19))
        await q.close()
        recovered = self.new()
        self.assertEqual((recovered.reserved, recovered.credit), (20, 0))

    async def test_corruption_and_missing_file_fail_closed(self):
        q = self.new()
        self.assertTrue(await q.debit(20))
        state = q.path
        self.assertEqual([p for p in self.directory.rglob("*") if p.is_file()], [state])
        state.write_bytes(b"corrupt")
        self.assertFalse(await q.debit(1))
        self.assertTrue(q.failed)
        await q.close()
        with self.assertRaises(OSError):
            self.new()
        state.unlink()
        with self.assertRaises(OSError):
            self.new()

    async def test_short_write_or_storage_change_fails_closed(self):
        q = self.new()
        with patch("quota.os.pwrite", return_value=1):
            self.assertFalse(await q.debit(1))
        self.assertTrue(q.failed)
        self.assertEqual(q.credit, 0)
        await q.close()
        q = self.new()
        other = self.directory / "other"
        other.write_bytes(q.path.read_bytes())
        other.replace(q.path)
        self.assertFalse(await q.debit(1))
        self.assertTrue(q.failed)


if __name__ == "__main__":
    unittest.main()
