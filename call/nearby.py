"""Apple peer Wi-Fi for the phone. Reachability is optional and independent of LAN and Tailscale.

The native helper only joins fixed pairs of sockets. The ordinary HTTPS/WSS doors
keep their certificate, origin, pairing, limits and phone permissions. Media stays
on the running LiveKit's authenticated ICE routes. A confirmed UDP socket can accompany ICE/TCP.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import socket
import ssl
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlparse

import yaml

from call import media_receipt, phone
from core.state import private_file

log = logging.getLogger("phone")
RECEIPT = "nearby.active"
INVALID = (OSError, ValueError, KeyError, TypeError, OverflowError, yaml.YAMLError)


class Route(NamedTuple):
    name: str
    pin: str
    signal: int
    media: int
    generation: str
    udp: int | None = None


def _datagram_port(owner, port):
    """Advertise only the UDP multiplexer of the same verified LiveKit process."""
    if type(port) is not int or not 1024 <= port <= 65535:
        return None
    import psutil
    try:
        pid, started = owner
        proc = psutil.Process(pid)
        if proc.create_time() == started and any(
            s.laddr and s.laddr[0] in ("127.0.0.1", "0.0.0.0", "::") and s.laddr[1] == port
            for s in proc.net_connections(kind="udp")
        ):
            return port
    except (psutil.Error, OSError):
        pass
    return None


def _route(folder: Path, env: dict, door_pass: str | None = None) -> Route:
    """Only advertise a configuration that the current process really started with."""
    page, call = urlparse(env["VX_LAN_ORIGIN"]), urlparse(env["VX_LAN_LIVEKIT_URL"])
    if not (page.scheme == "https" and page.hostname and page.hostname.endswith(".local")
            and call.scheme == "wss" and call.hostname == page.hostname
            and all(url.username is None and url.password is None and url.port != 0 for url in (page, call))):
        raise ValueError("Invalid phone origin")
    raw = (folder / "livekit.yaml").read_bytes()
    pid = media_receipt.active(folder, raw)
    config = yaml.safe_load(raw)
    rtc, local = config["rtc"], config["port"]
    media = rtc["tcp_port"]
    if not (pid and all(type(n) is int and 0 < n < 65536 for n in (local, media)) and media != local
            and (not env.get("LIVEKIT_URL") or phone.doors_from(env)["call"][1] == local)
            and rtc["enable_loopback_candidate"] is True and "127.0.0.1/32" in rtc["ips"]["includes"]):
        raise ValueError("LiveKit is not serving this phone configuration")
    owner = media_receipt.listener(pid, local, ice=media, published=(folder / "livekit.active").stat().st_mtime)
    if owner is None:
        raise ValueError("LiveKit signal and ICE listeners unavailable")
    pin = phone.fingerprint(folder).replace(" ", "").lower()
    proof = (folder / "door-pass").read_text().strip()
    if not pin or len(proof) < 32 or (door_pass is not None and door_pass != proof):
        raise ValueError("Phone doors unavailable")
    binding = hashlib.sha256(json.dumps([proof, page.netloc, call.netloc, pin, pid, owner,
                                         hashlib.sha256(raw).hexdigest()]).encode()).hexdigest()
    udp = _datagram_port(owner, rtc.get("udp_port"))
    if udp in (page.port or 443, call.port or 443, local, media):
        udp = None
    return Route(page.hostname, pin, call.port or 443, media, binding, udp)


def ready(env: dict) -> bool:
    """Settings checks a live service registration and both loopback TLS listeners.
    Do not depend on Wi-Fi association or on a phone already being present."""
    try:
        folder = Path(env["VX_STATE"]) / "core" / "phone" if env.get("VX_STATE") else phone.HOME
        receipt = json.loads((folder / RECEIPT).read_text())
        pid = receipt["pid"]
        if type(pid) is not int or pid <= 0:
            return False
        os.kill(pid, 0)
        route = _route(folder, env)
        if route.generation != receipt["generation"]:
            return False
        trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        trust.load_verify_locations(cafile=str(folder / "root.crt"))
        for port in (receipt["page"], receipt["call"]):
            if type(port) is not int or not 0 < port < 65536:
                return False
            with socket.create_connection(("127.0.0.1", port), timeout=1) as connection:
                trust.wrap_socket(connection, server_hostname=route.name).close()
        return True
    except INVALID:
        return False


async def _close(process):
    if process is None:
        return
    process.stdin.close()
    try:
        await asyncio.wait_for(process.wait(), 2)
    except TimeoutError:
        process.kill()
        await process.wait()


async def _helper(path, pin, *ports, address, proof, timeout=12):
    child = await asyncio.create_subprocess_exec(
        path, pin[:32], *(str(port) for port in ports),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        env={"VX_NEARBY_ADDRESS": address, **({"BENCH_NEARBY_PROOF": "1"} if proof else {})})
    try:
        if await asyncio.wait_for(child.stdout.readline(), timeout) != b"ready\n":
            raise OSError("Nearby Wi-Fi services could not register")
        return child
    except BaseException:
        await _close(child)
        raise


async def _serve(folder: Path, env: dict, door_pass: str, home=None) -> None:
    address, saved = env["VX_NEARBY_ADDRESS"], env["VX_LAN_NETWORK"]

    def current():
        return phone.lan_ip() == address and phone.at_home(address, phone.network(), saved)

    if not await asyncio.to_thread(current):
        raise OSError("No longer on the saved network")
    route = await asyncio.to_thread(_route, folder, env, door_pass)
    doors = phone.doors_from(env)
    # The Mac's normal door redirects its own browser to localhost. Only these
    # ephemeral loopback listeners accept the helper as a phone. Keep the external Host.
    targets = {key: (0, target) for key, (_, target) in doors.items()}
    held = set()
    page_host = phone._page_port_host(route.name, urlparse(env["VX_LAN_ORIGIN"]).port or 443)
    page, call = await phone.serve(folder, targets, "127.0.0.1", page_host=page_host,
                                  near=lambda ip: ip == "127.0.0.1", own=lambda _: False,
                                  door_pass=door_pass, held=held)
    page.server.peer_current = current
    page.server.handoff_home = home
    page.server.nearby_ports = f"{route.signal},{route.media}"
    page_port, call_port = page.server.server_port, call.sockets[0].getsockname()[1]
    serving = [asyncio.create_task(server.serve_forever()) for server in (page, call)]
    process = udp = None
    receipt = folder / RECEIPT
    try:
        proof = (env.get("VX_SETTINGS_BENCH") == "1" and env.get("BENCH_PHONE") == "on"
                 and env.get("BENCH_NEARBY_PROOF") == "1")
        helper = env["VX_NEARBY_HELPER"]
        process = await _helper(helper, route.pin, page_port, call_port, route.media, address=address, proof=proof)
        with private_file(receipt) as record:
            json.dump(dict(pid=process.pid, generation=route.generation, page=page_port, call=call_port), record)
        log.info("nearby Wi-Fi: page, call and media registered")
        serving.append(asyncio.create_task(process.wait()))
        # A separate child lets a missing UDP listener or Bonjour conflict fall back
        # to ICE/TCP without closing the paired page or the signaling socket.
        while True:
            if route.udp and udp is None:
                try:
                    udp = await _helper(helper, route.pin, route.udp, address=address, proof=proof, timeout=2)
                    page.server.nearby_udp = route.udp
                except OSError as error:
                    log.info("nearby datagrams unavailable (%s)", type(error).__name__)
            done, _ = await asyncio.wait(serving, timeout=5, return_when=asyncio.FIRST_COMPLETED)
            if done:
                break
            if not await asyncio.to_thread(current):
                break
            refreshed = await asyncio.to_thread(_route, folder, env, door_pass)
            if refreshed.generation != route.generation:
                break
            if udp and (udp.returncode is not None or refreshed.udp != route.udp):
                page.server.nearby_udp = None
                await _close(udp)
                udp = None
            route = refreshed
    finally:
        page.close()
        call.close()
        for writer in list(held):
            writer.close()
        for task in serving:
            task.cancel()
        await asyncio.gather(*serving, return_exceptions=True)
        await asyncio.gather(_close(udp), _close(process))
        receipt.unlink(missing_ok=True)


async def run(folder: Path, env: dict, door_pass: str, home=None) -> None:
    """Keep Bonjour independent from the ordinary doors. Retry after a network
    change, denied permission, a name conflict, or a delayed LiveKit start."""
    while True:
        try:
            await _serve(folder, env, door_pass, home)
        except INVALID as error:
            log.info("nearby Wi-Fi unavailable (%s)", type(error).__name__)
        await asyncio.sleep(5)
