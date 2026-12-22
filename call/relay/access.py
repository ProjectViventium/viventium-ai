"""Mac-owned relay settings. Only the locally enrolled Mac can register.
Forget phones rolls the companion key with the same epoch as the HttpOnly cookies.
"""
import argparse
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from core.state import private_file
from call import phone

# The relay this release uses unless the person picks their own or turns it off: a setting, read from VX_RELAY or the
# one-line file beside this module (the doors pass it on as VX_RELAY), never written in code. None: no default.
DEFAULT_FILE = Path(__file__).with_name("default.origin")
log = logging.getLogger("phone")
_registered = {}
REQUEST = b'{"trusted":true}'


def endpoint(value):
    parts = urlsplit(value)
    host = parts.hostname
    tld = host.split(".")[-1] if host else ""
    if (not host or "." not in host or len(host) > 253 or len(tld) < 2
            or not (tld.isalpha() or tld.startswith("xn--"))
            or tld in {"localhost", "local", "localdomain", "lan", "home", "internal", "corp",
                       "intranet", "arpa", "onion", "test", "example", "invalid", "alt"}
            or not all(1 <= len(label) <= 63 and label.isascii() and label.strip("-") == label
                       and label.replace("-", "").isalnum() for label in host.split("."))
            or value != "wss://" + host):
        raise ValueError("Expected a secure DNS relay origin")
    return value


def default(env=os.environ):
    value = env.get("VX_RELAY", "").strip()
    if not value and DEFAULT_FILE.is_file():
        value = DEFAULT_FILE.read_text(encoding="utf-8").strip()
    try:
        return endpoint(value) if value else None
    except ValueError:
        return None


def adopt(folder, env):
    """At home, with no choice of the person's yet (no relay.origin, not even "off"): take the release's relay, so a
    paired phone reaches this Mac away from home with nothing set by hand. True when a relay is now chosen."""
    if (folder / "relay.origin").is_file():
        return True
    try:
        start = endpoint(env.get("VX_RELAY", "").strip())
    except ValueError:
        start = None
    if start is None:
        return False
    configure(folder, start)
    return True


def configure(folder, value):
    if value != "off":
        value = endpoint(value)
        try:
            with private_file(folder / "relay.identity", "xb") as f:
                f.write(Ed25519PrivateKey.generate().private_bytes_raw())
        except FileExistsError:
            pass
    with private_file(folder / "relay.new") as handle:
        handle.write(value)
    os.replace(folder / "relay.new", folder / "relay.origin")


def identity(folder):
    from .connector import load_private
    return load_private(folder / "relay.identity")


def registration(folder):
    try:
        value = (folder / "relay.origin").read_text()
        if value == "off":
            return None
        server = endpoint(value)
        epoch = phone.paired_round(folder)
        if not epoch:
            return None
        mac = identity(folder)
        group = HKDF(algorithm=hashes.SHA256(), length=32, salt=epoch.encode(),
                     info=b"viventium-companion-relay-v1").derive(mac.private_bytes_raw())
        return server, mac, Ed25519PrivateKey.from_private_bytes(group)
    except (ValueError, OSError, ImportError):
        return None


def stamp(folder):
    try:
        return tuple(hashlib.sha256((folder / name).read_bytes()).digest()
                     for name in ("relay.origin", "paired", "relay.identity"))
    except OSError:
        return ()


def enrollment(door, method, path, headers, body):
    # Require a canonical same-origin trusted-cookie renewal. In particular a
    # successful one-time code exchange is never a credential request.
    return (door.relay_folder is not None and not door.visit and not door.vouch and not door.remote
            and method == "PUT" and path == "/api/token/pair" and body == REQUEST
            and headers.get_all("Origin") == ["https://" + door.host]
            and headers.get_all("X-Viventium-Relay") == ["enroll"])


def answer(folder, previous):
    # Called only after the existing application has verified its signed phone cookie.
    option = registration(folder)
    if previous != stamp(folder):
        return None
    if not option:
        try:
            return b'{"disabled":true}' if (folder / "relay.origin").read_text() == "off" else None
        except OSError:
            return None
    active = _registered.get(folder)
    if not active or previous != active[0] or not active[1].is_set():
        return None
    server, mac, group = option
    return json.dumps(dict(relay=server, mac=mac.public_key().public_bytes_raw().hex(),
                           key=group.private_bytes_raw().hex()), separators=(",", ":")).encode()


async def attached(folder, env, door_pass, route, current, setting, approved, home):
    from call import nearby
    from .connector import Connector
    from .handoff import Hub
    from .wire import Lease
    server, mac, group = approved
    doors = phone.doors_from(env)
    targets = {k: (0, dest) for k, (_, dest) in doors.items()}
    held = set()
    host = phone._page_port_host(route.name, doors["page"][0])
    page, call = await phone.serve(folder, targets, "127.0.0.1", page_host=host,
                                  near=lambda ip: ip == "127.0.0.1", own=lambda _: False,
                                  door_pass=door_pass, held=held)
    page.server.remote = True
    page.server.peer_current = lambda: stamp(folder) == setting and current()
    page.server.nearby_ports = f"{route.signal},{route.media}"
    ports = {"page": page.server.server_port, "call": call.sockets[0].getsockname()[1],
             "media": route.media}

    def same_generation():
        try:
            return nearby._route(folder, env, door_pass).generation == route.generation
        except nearby.INVALID:
            return False

    def handoff_current():
        return page.server.peer_current() and same_generation()

    jobs, hub = [], None
    try:
        link = Connector(server, mac, group.public_key(), ports, Lease())
        _registered[folder] = (setting, link.ready)
        # Only this home's direct door and its own private connector share flows.
        # The signal target is the TLS door itself, not LiveKit's cleartext port.
        hub = Hub(group.public_key(), ports["call"], route.media, link.ready, handoff_current)
        page.server.handoff = home.handoff = hub
        jobs = [asyncio.create_task(s.serve_forever()) for s in (page, call)]
        jobs.append(asyncio.create_task(link.run()))
        while setting == stamp(folder):
            done, _ = await asyncio.wait(jobs, timeout=0.5, return_when=asyncio.FIRST_COMPLETED)
            if done:
                for task in done:
                    task.result()
                break
            if hub.flows and not await asyncio.to_thread(same_generation):
                break
    finally:
        if hub:
            home.handoff = page.server.handoff = None
            hub.close()
        _registered.pop(folder, None)
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        for server in (page, call):
            server.close()
        for writer in list(held):
            writer.close()


async def run(folder, env, door_pass, page):
    from call import nearby
    address, saved = env["VX_NEARBY_ADDRESS"], env["VX_LAN_NETWORK"]

    def current():
        return phone.lan_ip() == address and phone.at_home(address, phone.network(), saved)

    # Keep the relay independent of Bonjour. Only the verified home door can
    # announce media ports. A changed ICE listener has to be verified again.
    while True:
        job = None
        approved = None
        try:
            marker = stamp(folder)
            approved = registration(folder)
            origin = (folder / "relay.origin").read_text()
            if origin != "off" and endpoint(origin) and await asyncio.to_thread(current):
                route = await asyncio.to_thread(nearby._route, folder, env, door_pass)
                if marker != stamp(folder):
                    continue
                page.nearby_ports = f"{route.signal},{route.media}"
                # A first QR redemption creates the pairing epoch. Serve the
                # verified local media header before a relay key can exist.
                while not approved or not marker:
                    await asyncio.sleep(0.4)
                    if (folder / "relay.origin").read_text() != origin:
                        break
                    marker = stamp(folder)
                    approved = registration(folder)
                if not approved or not marker or marker != stamp(folder):
                    continue
                if not await asyncio.to_thread(current):
                    return
                route = await asyncio.to_thread(nearby._route, folder, env, door_pass)
                page.nearby_ports = f"{route.signal},{route.media}"
                job = asyncio.create_task(attached(folder, env, door_pass, route, current, marker, approved, page))
                while not job.done():
                    done, _ = await asyncio.wait([job], timeout=5)
                    if done:
                        job.result()
                        break
                    if not await asyncio.to_thread(current):
                        return
                    new = await asyncio.to_thread(nearby._route, folder, env, door_pass)
                    if route.generation != new.generation:
                        break
        except Exception as error:
            log.warning("Companion unavailable (%s)", type(error).__name__)
        finally:
            page.nearby_ports = ""
            if job is not None:
                job.cancel()
                await asyncio.gather(job, return_exceptions=True)
        await asyncio.sleep(1 if approved else 5)


def main():
    parser = argparse.ArgumentParser(description="Use the managed relay, your own WSS origin, or off.")
    parser.add_argument("route", help="default, off or wss://relay.example.org")
    args = parser.parse_args()
    try:
        route = default() if args.route == "default" else args.route
        if route is None:
            raise ValueError("no default relay in this release")
        configure(phone.HOME, route)
        if args.route != "off":
            print(identity(phone.HOME).public_key().public_bytes_raw().hex())
    except (ValueError, OSError):
        parser.error("Relay configuration unavailable. Check the secure origin and local state.")


if __name__ == "__main__":
    main()
