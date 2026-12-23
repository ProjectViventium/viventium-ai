"""Calling her from your phone on the same Wi-Fi as this Mac (travel stays off). A phone's browser gives a page its
microphone only over https, and reaches LiveKit only over wss, so while calling from the phone is on this Mac opens two
secure doors under its own name on your network, with Viventium's own certificate for that name, which the phone trusts
once (call/ui/app/pair: the certificate, then a code shown on this Mac):

    the page   https://<this Mac>.local:3443  ->  the call page on this computer (127.0.0.1:3400)
    the call   wss://<this Mac>.local:7443    ->  LiveKit's signal on this computer (127.0.0.1:7880); the sound itself goes
                                                   straight to LiveKit on this Mac's address on your network, never here

The doors open on this Mac's address on your network alone, answer only devices on it (private or link-local
addresses), and only on the network calling from the phone was turned on in (its router): anywhere else they stay shut,
with one exception, his own:

On another Wi-Fi, /call from his own chat (chat/telegram.py call_words), with a phone already paired, opens the doors
on the network this Mac is on then for 10 minutes from his message, and never longer: a record of
that network and its end, his alone (VISIT), read at each look of the doors and within a second of his /call. After
minute 10 nothing new gets in (each connection and each request is let in only before the end), and a call already
going is not cut (its connections stay until they end). Nothing pairs through them: every request they carry is marked
(X-Viventium-Visit) and the pairing route refuses one (call/ui/app/api/token/pair). A record that is missing, cannot be
read, names another network, has ended or would last longer than 10 minutes: shut, across a restart too.

The page door reads each request. One for any other address than the phone's (a Host naming this computer, say) is
refused, and every one it carries has this start's door pass (X-Viventium-Door; kept in her state, his alone), by which
the page knows it came from the network: never "this computer" (call/ui/app/api/settings/carry.ts), and the call's
routes only for a phone paired with a code shown on this Mac. The call door carries bytes, for a pass of the present
round of pairings only (_shown): LiveKit checks every call's pass itself, but would take one from before Forget paired
phones too. With calling from the phone off, LiveKit offers only this computer's own address (call/livekit.yaml).

Away from home, through Tailscale (Settings, Channels, Phone, its own switch: call/tailnet.py): while that switch is
on and this Mac is in its tailnet, the same two doors also open on this Mac's tailnet addresses (never on every address,
never on the network's), whatever network it is on, under its MagicDNS name. They answer only a device of the same
Tailscale user as this Mac (Tailscale's own whois, asked for each connection): a device someone else shared in, a tagged
one, any other address, and every one once the switch is off or Tailscale is down or signed out, are refused. The doors
on your network stay as they are, as the home backup. LiveKit offers the phone's sound on the tailnet address too.

The certificate: a root of Viventium's own that may sign only for this Mac's exact name (and, once the doors opened on
the tailnet, its exact tailnet name too), no name under them and never an address (name constraints), and the doors'
certificate it signs (800 days, as Apple accepts). The root's key signs that once and is
gone: it is never kept, so nothing can sign another name with it, nor take it in a backup. The doors' key stays in her
state, his alone. His Mac shows the root's fingerprint, for the phone to check once before it trusts it.

    python -m call.phone address       this Mac's name and address on your network, and its router (JSON)
    python -m call.phone certificate   the certificate for its name, made once and again when the name changes
    python -m call.phone livekit       LiveKit's settings with the phone's sound on your network; prints the file
    python -m call.phone moved         exit 0 when this Mac's address is no longer the one LiveKit's settings name
    python -m call.phone doors         the two doors (./vx runs them while calling from the phone is on)
"""
import asyncio
import base64
import calendar
import hashlib
import http.client
import http.server
import ipaddress
import json
import logging
import math
import os
import posixpath
import re
import secrets
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from call import tailnet
from core.state import STATE_ROOT, private_dir, private_file

log = logging.getLogger("phone")
ROOT = Path(__file__).resolve().parents[1]
HOME = STATE_ROOT / "core" / "phone"
PASS = HOME / "door-pass"  # (this start's door pass: the page reads it, app/api/settings/carry.ts)
DOORS = {"page": (3443, 3400), "call": (7443, 7880)}  # door: (its port, the port on this computer it leads to)
DAYS = 800  # the doors' certificate (Apple accepts a server certificate of at most 825 days)
ROOT_DAYS = 3650
MARK = "X-Viventium-Door"
NEARBY_MARK = "X-Viventium-Nearby"
NEARBY_UDP = "X-Viventium-Nearby-UDP"
HANDOFF = "X-Viventium-Handoff"
NEARBY_HEADERS = {NEARBY_MARK.lower(), NEARBY_UDP.lower(), HANDOFF.lower()}
VISIT_MARK = "X-Viventium-Visit"  # (on every request the doors opened for /call on another Wi-Fi carry: never pairing)
VISIT = HOME / "visit"  # (/call's 10 minutes on another Wi-Fi: that network and the end; chat/telegram.py writes it)
VISIT_SECONDS = 600  # (10 minutes, never longer)
STEP = 0.5  # seconds between the doors' glances at that record while they rest
# The network calling from the phone is on for, as Settings kept it after the doors started: choosing Use this Wi-Fi
# moves it there with no restart (her call, Telegram and doorbell go on), the doors opening on it within a second. One
# kept before the doors started is the past: they start on VX_LAN_NETWORK, this Mac's line, which Settings wrote with it.
KEPT = HOME / "network"
# Never carried from the phone to the page: how one connection is held (the door holds its own), and anything that would
# say where a request came from (only the door says that, with its pass).
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer",
       "transfer-encoding", "upgrade", "expect"}
UNSAID = HOP | NEARBY_HEADERS | {MARK.lower(), VISIT_MARK.lower(), "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-forwarded-port",
                "x-real-ip"}
LONGEST = 1 << 20  # (a phone sends the page a code or a call's settings: never more than this)
PICTURE = 3_400_000  # (but for a face's own picture, on its way to Settings: app/api/token/settings/route.ts)
# Never carried through the doors /call opened on another Wi-Fi: pairing (on the home Wi-Fi only), and this Mac's own
# pages and what the page offers to hear or set up (a call going needs none of them).
NOT_ON_VISIT = ("/pair", "/api/token/pair", "/api/token/settings",
                "/api/samples", "/samples", "/api/settings", "/settings")
LOOK = 20  # seconds between looks at the network
NEAR = 5  # (while calling from away is on: seconds between looks at Tailscale)


def _openssl() -> str:
    """macOS's own (LibreSSL, on every Mac), else whichever is on the PATH."""
    return "/usr/bin/openssl" if os.access("/usr/bin/openssl", os.X_OK) else shutil.which("openssl") or "openssl"


def lan_ip() -> str:
    """This Mac's address on your network now (the one a packet out would leave from; nothing is sent), or "" when it
    has none that a phone on the same Wi-Fi could reach (no network, or only this computer's own)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 9))
            ip = probe.getsockname()[0]
    except OSError:
        return ""
    address = ipaddress.ip_address(ip)
    return ip if address.is_private and not address.is_loopback else ""


def network() -> str:
    """Which network this Mac is on now, by its router: a short hash of the router's hardware address (read from this
    Mac's own tables; nothing is sent), the same at home every day and another in a café. "" when it cannot be told."""
    def said(*command: str) -> str:
        try:
            return subprocess.run(command, capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""
    gateway = re.search(r"gateway:\s*(\S+)", said("/sbin/route", "-n", "get", "default"))
    hardware = gateway and re.search(r" at ((?:[0-9a-f]{1,2}:){5}[0-9a-f]{1,2}) ", said("/usr/sbin/arp", "-n", gateway.group(1)))
    return hashlib.sha256(hardware.group(1).encode()).hexdigest()[:16] if hardware else ""


def address(ask: tailnet.Ask = tailnet.REAL) -> dict:
    """This Mac's name on your network (its Bonjour name, as Sharing shows it), its address and network now, with the
    two doors; the tailnet name the root names ("" before calling from away first opened its doors), and, while that is
    on and Tailscale is running, this Mac's tailnet IPv4 address now (Tailscale is never asked while it is off)."""
    try:
        name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        name = ""
    name = name or socket.gethostname().split(".")[0]
    host = f"{name}.local".lower()
    return {"name": name, "host": host, "ip": lan_ip(), "network": network(), "page": f"https://{host}:{DOORS['page'][0]}",
            "call": f"wss://{host}:{DOORS['call'][0]}", "tailnet": tailnet.kept_name(), "tailnet_ip": tailnet_ip(ask)}


def tailnet_ip(ask: tailnet.Ask = tailnet.REAL) -> str:
    """This Mac's tailnet IPv4 address now, while calling from away is on and Tailscale is running; "" otherwise (and
    Tailscale is not asked while it is off)."""
    if not tailnet.on():
        return ""
    me = tailnet.status(ask)
    return next((ip for ip in me.ips if ":" not in ip), "") if me.state == "running" else ""


# -- The certificate --

def _run(*args: str, cwd: Path) -> None:
    done = subprocess.run([_openssl(), *args], cwd=cwd, capture_output=True, text=True, timeout=60, umask=0o077)
    if done.returncode:
        raise RuntimeError(f"openssl {args[0]} did not make it: {done.stderr.strip()[-300:]}")


def _expires(cert: Path) -> float:
    """When a certificate stops being valid (seconds since the epoch), 0 when it cannot be read."""
    done = subprocess.run([_openssl(), "x509", "-noout", "-enddate", "-in", str(cert)], capture_output=True, text=True, timeout=20)
    try:  # ("notAfter=<month> <day> 08:00:00 2028 GMT")
        return float(calendar.timegm(time.strptime(done.stdout.strip().split("=", 1)[1], "%b %d %H:%M:%S %Y GMT")))
    except (IndexError, ValueError):
        return 0.0


MADE = 2  # (which rule the root was made under: 2 also excludes every name under this Mac's; an older root is made again)


def root_settings(name: str, host: str, also: str = "") -> str:
    """OpenSSL's settings for Viventium's root: a CA for one level, that may sign only for this exact name (and the
    tailnet name, also, when there is one), no name under either (.<name> excluded) and never for an address of any
    kind (the phone reaches the doors by name)."""
    hosts = [host, *([also] if also else [])]
    allowed = ("".join(f"permitted;DNS:{h}," for h in hosts) + "".join(f"excluded;DNS:.{h}," for h in hosts)
               + "excluded;IP:0.0.0.0/0.0.0.0,excluded;IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0")
    return ("[req]\ndistinguished_name = dn\nprompt = no\nx509_extensions = ext\n"
            f"[dn]\nCN = {f'Viventium AI on {name}'[:64]}\nO = Viventium AI\n"  # (a common name holds 64 characters)
            "[ext]\nbasicConstraints = critical,CA:TRUE,pathlen:0\nkeyUsage = critical,keyCertSign,cRLSign\n"
            f"subjectKeyIdentifier = hash\nnameConstraints = critical,{allowed}\n")


def certificate(where: dict | None = None, force: bool = False) -> Path:
    """The folder with Viventium's root (root.crt, for the phone to trust) and the doors' certificate chain (doors.crt)
    and key, made once; made again, with a new root (the phone trusts it once more), when this Mac's name changed (or
    the tailnet name call/tailnet.py keeps: where["tailnet"]), when
    the root was made under an older rule (MADE), or within 30 days of the doors' certificate's end. The root's key is made in a temporary folder, signs the doors'
    certificate there and is deleted with it."""
    where = where or address()
    folder = private_dir(HOME)
    kept = folder / "for.json"
    try:
        made = json.loads(kept.read_text())
    except (OSError, ValueError):
        made = {}
    (folder / "root.key").unlink(missing_ok=True)  # (an earlier build kept the root's key: never again)
    fresh = (folder / "doors.crt").exists() and _expires(folder / "doors.crt") - time.time() > 30 * 86400
    host = where["host"]
    also = where.get("tailnet", "") if where.get("tailnet", "") != host else ""
    named = {"host": host, "made": MADE, **({"tailnet": also} if also else {})}  # (no tailnet name: as it always was)
    if not force and made == named and fresh and (folder / "doors.key").exists() and (folder / "root.crt").exists():
        return folder
    with tempfile.TemporaryDirectory(dir=folder, prefix=".making-") as work:
        work = Path(work)
        (work / "root.cnf").write_text(root_settings(where["name"], host, also))
        _run("req", "-x509", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", str(ROOT_DAYS), "-config", "root.cnf",
             "-keyout", "root.key", "-out", "root.crt", cwd=work)
        (work / "doors.cnf").write_text(
            "[req]\ndistinguished_name = dn\nprompt = no\n"
            f"[dn]\nCN = {host}\n"
            "[ext]\nbasicConstraints = critical,CA:FALSE\nkeyUsage = critical,digitalSignature,keyEncipherment\n"
            f"extendedKeyUsage = serverAuth\nsubjectAltName = {','.join(f'DNS:{h}' for h in (host, also) if h)}\n"
            "authorityKeyIdentifier = keyid\n")
        _run("req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256", "-config", "doors.cnf", "-keyout", "doors.key",
             "-out", "doors.csr", cwd=work)
        _run("x509", "-req", "-in", "doors.csr", "-CA", "root.crt", "-CAkey", "root.key", "-set_serial",
             str(int.from_bytes(os.urandom(8), "big")), "-sha256", "-days", str(DAYS), "-extfile", "doors.cnf", "-extensions", "ext",
             "-out", "leaf.crt", cwd=work)
        (work / "root.key").unlink()  # (it signed the doors' certificate: nothing else, ever)
        (work / "doors.crt").write_text((work / "leaf.crt").read_text() + (work / "root.crt").read_text())  # (the chain)
        for name in ("root.crt", "doors.crt", "doors.key"):
            os.chmod(work / name, 0o600)
            os.replace(work / name, folder / name)
    with private_file(kept) as out:
        json.dump(named, out)
    return folder


def fingerprint(folder: Path | None = None) -> str:
    """The root's SHA-256 fingerprint as a phone shows it before it trusts it (pairs of hex digits), "" with none."""
    try:
        der = ssl.PEM_cert_to_DER_cert(((folder or HOME) / "root.crt").read_text())
    except (OSError, ValueError):
        return ""
    digest = hashlib.sha256(der).hexdigest().upper()
    return " ".join(digest[i:i + 2] for i in range(0, len(digest), 2))


# -- LiveKit, with the phone's sound on your network --

def livekit(where: dict | None = None) -> Path:
    """LiveKit's own settings (call/livekit.yaml) with this Mac's address on your network beside its own: the phone's
    sound goes there, over UDP (TCP when UDP cannot), and to its tailnet address too while calling from away is on and
    Tailscale is running. Its signal still answers this computer only (the call doors carry the phone's). The file
    written, in her state."""
    import yaml
    where = where or address()
    config = yaml.safe_load((ROOT / "call" / "livekit.yaml").read_text())
    rtc = config.setdefault("rtc", {})
    rtc["tcp_port"] = 7881
    # The app's sound goes through one local TCP way (call/relay/handoff.py). There the server's own ICE waits a full
    # second before it takes the phone's second connection; as the "lite" side it leaves the choice to the phone.
    rtc["use_ice_lite"] = True
    rtc["ips"] = {"includes": ["127.0.0.1/32", *_offered(where.get("ip", ""), where.get("tailnet_ip", ""))]}
    path = private_dir(HOME) / "livekit.yaml"
    # A running call checks this file against the media server's launch receipt.
    # Give it a complete old or new offer, even while the same config is rendered again.
    made = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    try:
        with private_file(made, "x") as out:
            out.write("# Made by call/phone.py while calling from the phone is on: call/livekit.yaml, with the phone's sound on\n"
                      "# this Mac's address on your network.\n" + yaml.safe_dump(config, sort_keys=False))
        os.replace(made, path)
    finally:
        made.unlink(missing_ok=True)
    return path


def _offered(ip: str, away: str) -> list[str]:
    return [f"{a}/32" for a in (ip, away) if a]


def moved(ip: str | None = None, away: str | None = None) -> bool:
    """Whether this Mac's address on your network is no longer the one LiveKit's settings for the phone name (DHCP gave
    it another), or its tailnet address is not (calling from away turned on or off, Tailscale up or down): LiveKit then
    offers the phone's sound where nothing answers, until it starts again with the new one (never during a call: vx)."""
    import yaml
    try:
        offered = yaml.safe_load((HOME / "livekit.yaml").read_text())["rtc"]["ips"]["includes"]
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        return False
    now = lan_ip() if ip is None else ip
    return [x for x in offered if x != "127.0.0.1/32"] != _offered(now, tailnet_ip() if away is None else away)


# -- The two doors --

def nearby(ip: str) -> bool:
    """A device on this Mac's own network (a private or link-local address), or this computer itself."""
    try:
        seen = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(seen, ipaddress.IPv6Address) and seen.ipv4_mapped:
        seen = seen.ipv4_mapped
    return seen.is_private or seen.is_link_local or seen.is_loopback


def this_computer(ip: str, bound: str) -> bool:
    """A connection from this computer itself: from loopback, or from the very address the door is bound to (this Mac
    opening its own address on the network, or its own tailnet address). A device of the network never has either."""
    try:
        seen, at = (ipaddress.ip_address(str(a).split("%", 1)[0]) for a in (ip, bound))
    except ValueError:
        return False
    if isinstance(seen, ipaddress.IPv6Address) and seen.ipv4_mapped:
        seen = seen.ipv4_mapped
    return seen.is_loopback or seen == at


def _new_pass() -> str:
    """This start's door pass, kept for the page in her state (his alone): a request with it came through the door."""
    made = secrets.token_urlsafe(32)
    with private_file(PASS) as out:
        out.write(made)
    return made


class _PageDoor(http.server.BaseHTTPRequestHandler):
    """One connection from the phone to the page door: each request read, checked and carried to the page, with the
    door's pass; the page's answer carried back."""
    protocol_version = "HTTP/1.1"
    timeout = 60  # (a connection idle this long is closed)
    server_version, sys_version = "Viventium", ""

    def log_message(self, *args) -> None:  # (nothing of a request is logged: no address, no path)
        pass

    def _refuse(self, status: int, words: str) -> None:
        body = words.encode()
        self.close_connection = True
        self.send_response_only(status)
        for name, value in (("Content-Type", "text/plain; charset=utf-8"), ("Content-Length", str(len(body))),
                            ("Cache-Control", "no-store"), ("Connection", "close")):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _to_this_computer(self) -> None:
        """This computer itself at the phone's door (his Mac's browser at the phone's address): sent to its own page on
        this computer, the same path. Nothing is carried (no request, no door pass): the door grants it nothing."""
        self.close_connection = True
        self.send_response_only(307)
        for name, value in (("Location", f"http://localhost:{self.server.to}{self.path}"), ("Content-Length", "0"),
                            ("Cache-Control", "no-store"), ("Connection", "close")):
            self.send_header(name, value)
        self.end_headers()

    def _carry(self) -> None:
        door = self.server
        hosts = self.headers.get_all("Host") or []
        if not self.path.startswith("/") or len(hosts) != 1:
            return self._refuse(400, "Not a request this door carries.")
        if door.own(self.client_address[0]):  # (before anything is read or carried, use the address entered)
            return self._to_this_computer()
        # Peer requests arrive over loopback. Check the saved router in this request's
        # own thread, including a connection opened just before the Mac roamed.
        if door.peer_current is not None and not door.peer_current():
            return self._refuse(403, "Not open now.")
        if door.visit and not door.near(self.client_address[0]):  # (/call's 10 minutes ended: no new request, even on
            return self._refuse(403, "Not open now.")  # a connection made before; a call going needs none of these)
        route = self.path.split("?", 1)[0].split("#", 1)[0]
        if door.visit or door.remote:  # (as the page could read it: decoded, normalised, any case: /p%61ir, //pair/ and /PAIR are /pair)
            try:
                route = posixpath.normpath("/" + unquote(route, errors="strict").lstrip("/"))
            except UnicodeDecodeError:
                return self._refuse(400, "Not a request this door carries.")
        if door.remote and (route.lower().rstrip("/") in ("/pair", "/api/token/pair")
                            or "%" in route or "\\" in route):
            return self._refuse(403, "Pair on the saved network.")
        if door.visit and any(route.lower() == shut or route.lower().startswith(shut + "/") for shut in NOT_ON_VISIT):
            return self._refuse(403, "Only a call opens on this Wi-Fi.")
        if not door.host or hosts[0].strip().lower() != door.host:
            return self._refuse(421, "Not this address.")
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get_all("Transfer-Encoding"):
            return self._refuse(411, "Send its length.")
        try:
            length = int(lengths[0]) if lengths else 0
            if len(lengths) > 1 or length < 0:
                raise ValueError
        except ValueError:
            return self._refuse(400, "Not a request this door carries.")
        if length > (PICTURE if route == "/api/token/settings" else LONGEST):
            return self._refuse(413, "That is more than the page takes.")
        body = self.rfile.read(length) if length else b""
        if len(body) != length:
            self.close_connection = True
            return
        if door.visit and not door.near(self.client_address[0]):  # (its body came after the 10 minutes ended)
            return self._refuse(403, "Not open now.")
        named = {n.strip().lower() for n in ",".join(self.headers.get_all("Connection") or []).split(",")}
        # A paired iPhone refreshes its private route with the existing
        # same-origin signed-cookie renewal. No credentials in URLs or logs.
        enroll = None
        if self.headers.get("X-Viventium-Relay") is not None:
            from call.relay import access
            if not access.enrollment(door, self.command, self.path, self.headers, body):
                return self._refuse(403, "Use the paired local connection.")
            enroll = access.stamp(door.relay_folder)
        page = http.client.HTTPConnection("127.0.0.1", door.to, timeout=120)
        try:
            page.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
            for name, value in self.headers.items():
                if name.lower() not in UNSAID and name.lower() not in named and name.lower() != "content-length":
                    page.putheader(name, value)
            if lengths or body:  # (the length the door read, always said by the door: one request in, one carried)
                page.putheader("Content-Length", str(len(body)))
            page.putheader(MARK, door.door_pass)
            if door.visit:
                page.putheader(VISIT_MARK, "1")
            page.endheaders(body or None)
            answer = page.getresponse()
        except (OSError, ValueError, http.client.HTTPException):
            page.close()
            return self._refuse(502, "Viventium AI's page did not answer.")
        try:
            if enroll is not None and answer.status == 204 and answer.getheader("Set-Cookie"):
                payload = access.answer(door.relay_folder, enroll)
                if payload is None:
                    return self._refuse(503, "Route not available.")
                self.send_response_only(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Set-Cookie", answer.getheader("Set-Cookie"))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response_only(answer.status, answer.reason)
            gone = HOP | NEARBY_HEADERS | {n.strip().lower() for n in ",".join(answer.headers.get_all("Connection") or []).split(",")}
            for name, value in answer.headers.items():
                if name.lower() not in gone:
                    self.send_header(name, value)
            if door.nearby_ports:
                self.send_header(NEARBY_MARK, door.nearby_ports)
                if door.nearby_udp:
                    self.send_header(NEARBY_UDP, str(door.nearby_udp))
                hub = _handoff(door)
                if (hub and not door.remote and not door.visit and not door.vouch
                        and self.command == "GET" and route == "/" and answer.status == 200
                        and answer.headers.get_content_type() == "text/html"
                        and self.headers.get("Sec-Fetch-Dest", "document") == "document"
                        and hub.active() and hub.current()):
                    self.send_header(HANDOFF, "1")
            if self.command == "HEAD" or answer.status in (204, 304) or answer.status < 200:
                self.end_headers()
            elif answer.length is not None and not answer.chunked:  # (its length said: carried as it is)
                self.end_headers()
                while chunk := answer.read(1 << 16):
                    self.wfile.write(chunk)
            else:  # (streamed: carried in pieces as they come)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while chunk := answer.read1(1 << 16):
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.write(b"0\r\n\r\n")
        except (OSError, http.client.HTTPException):
            self.close_connection = True
        finally:
            page.close()

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _carry


class _Doorway(socketserver.ThreadingMixIn, http.server.HTTPServer):
    """The page door: https on one address, a thread per connection (at most 64 at once), devices nearby only (or, on
    the tailnet, tailnet addresses only, each vouched for by Tailscale in its own thread before anything is read)."""
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, where: tuple, made: ssl.SSLContext, to: int, host: str, door_pass: str, near=None, vouch=None,
                 own=None, visit: bool = False, idle: set | None = None):
        self.made, self.to, self.host, self.door_pass, self.visit = made, to, host.lower(), door_pass, visit
        self.idle = idle  # (/call's doors: every page connection, closed when their 10 minutes end; a call needs none)
        self.peer_current = None
        self.relay_folder = None
        self.remote = False
        self.handoff = None
        self.handoff_home = None
        self.nearby_ports = ""
        self.nearby_udp = None
        self.near, self.vouch = near or nearby, vouch
        # (this computer itself: sent to its own page, never carried; a test reaching the door as a phone says never)
        self.own = own or (lambda ip, at=where[0]: this_computer(ip, at))
        self.slots = threading.BoundedSemaphore(64)
        if ":" in where[0]:
            self.address_family = socket.AF_INET6
        super().__init__(where, _PageDoor)

    def server_bind(self) -> None:  # (HTTPServer's own asks the network for this address's name: never needed here)
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def verify_request(self, request, client_address) -> bool:
        return self.own(client_address[0]) or self.near(client_address[0])

    def process_request(self, request, client_address) -> None:
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:  # noqa: BLE001 (no thread for it: it is closed)
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def finish_request(self, request, client_address) -> None:
        request.settimeout(15)  # (the handshake: a phone that stops halfway is let go)
        if self.vouch is not None and not self.own(client_address[0]) and not self.vouch(client_address[0]):
            return  # (this computer is not asked about: it only ever gets the redirect to its own page)
        try:
            tls = self.made.wrap_socket(request, server_side=True)
        except (OSError, ssl.SSLError):
            return
        if self.idle is not None:
            self.idle.add(tls)
        try:
            self.RequestHandlerClass(tls, client_address, self)
        except (OSError, ssl.SSLError, ValueError):
            pass
        finally:
            if self.idle is not None:
                self.idle.discard(tls)
            try:
                tls.close()
            except OSError:
                pass


class _Threaded:
    """The page door as the doors' loop holds them: serve_forever() until close()."""
    def __init__(self, server: _Doorway):
        self.server = server

    async def serve_forever(self) -> None:
        await asyncio.to_thread(self.server.serve_forever, 0.25)

    def close(self) -> None:
        threading.Thread(target=lambda: (self.server.shutdown(), self.server.server_close()), daemon=True).start()


def _handoff(page):
    # Nearby has its own helper socket and the same pinned home identity.
    # Resolve the current hub for every stream, including after key rotation.
    if not page or page.visit or page.vouch is not None:
        return None
    home = page.handoff_home
    if home is None:
        return page.handoff
    if (page.remote or home.remote or home.visit or home.vouch is not None or not page.nearby_ports
            or page.nearby_ports != home.nearby_ports or page.door_pass != home.door_pass):
        return None
    return home.handoff


def paired_round(folder: Path) -> str:
    """The present round of pairings; "" while no phone is paired. A pairing keeps both files (call/ui/app/api/token/
    pairing.ts), Forget paired phones ends both; before 0.5.3 it left a new "paired" behind, alone: no phone either."""
    try:
        turn = (folder / "paired").read_text().strip()
    except (OSError, ValueError):
        return ""
    return turn if len(turn) >= 16 and (folder / "trusted.json").is_file() else ""


def round_mark(turn: str) -> str:
    """What a phone's pass says of its round (call/ui/app/api/token/pairing.ts roundMark), also once LiveKit renews it."""
    return hashlib.sha256(turn.encode()).hexdigest()[:32]


NOT_NOW = b"HTTP/1.1 401 Unauthorized\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


async def _shown(reader: asyncio.StreamReader, folder: Path) -> tuple[bytes, str]:
    """A phone's first request at the call's door and the round of pairings its pass says, when that is the present one
    (else two empty: it is not carried)."""
    try:
        async with asyncio.timeout(15):
            head = await reader.readuntil(b"\r\n\r\n")
        turn = paired_round(folder)  # (after the request came: one that waited through Forget is not carried either)
        for body in re.findall(rb"(?:[?&]access_token=|Bearer )[\w-]+\.([\w-]+)\.", head) if turn else ():
            said = json.loads(base64.urlsafe_b64decode(body + b"=" * (-len(body) % 4)))
            if said["attributes"]["viv.round"] == round_mark(turn):
                return head, turn
    except (OSError, ValueError, KeyError, TypeError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        pass  # (no request in time, or no pass that can be read)
    return b"", ""


async def _carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, to: int, near=None, vouch=None,
                 held: set | None = None, idle: set | None = None, page=None, folder: Path | None = None) -> None:
    """One connection, through: its bytes to this computer's port and back, as they are, until either side ends (or
    its doors shut, for the doors on the tailnet: held, so a call through them ends when they do). idle (/call's doors
    on another Wi-Fi): kept there until LiveKit takes its join (its WebSocket accepted, 101), so one that carries no
    call is closed when their 10 minutes end, and a call that began inside them runs to its own end. folder (every door
    serve opens): it begins with a pass of the present round of pairings, and nothing the phone says is carried once that round ends."""
    peer = str((writer.get_extra_info("peername") or ("",))[0])
    if not (near or nearby)(peer) or (vouch is not None and not await asyncio.to_thread(vouch, peer)):
        writer.close()
        return
    tls = writer.get_extra_info("ssl_object")
    if tls and tls.selected_alpn_protocol():
        from call.relay.handoff import ALPN
        hub = _handoff(page)
        if tls.selected_alpn_protocol() != ALPN or not hub or vouch is not None:
            writer.close()
            return
        await hub.accept(reader, writer, page.remote)
        return
    try:
        far_reader, far_writer = await asyncio.open_connection("127.0.0.1", to)
    except OSError:
        writer.close()
        return
    if held is not None:
        held.add(writer)
    if idle is not None:
        idle.add(writer)
        if not (near or nearby)(peer):  # (its 10 minutes ended while it was being let in)
            writer.close()
            far_writer.close()
            idle.discard(writer)
            return

    turn = ""

    async def one_way(source: asyncio.StreamReader, sink: asyncio.StreamWriter, answers: bool = False) -> None:
        try:
            while chunk := await source.read(1 << 16):
                if folder and (answers or sink is far_writer) and paired_round(folder) != turn:
                    if answers:  # (a join LiveKit took while that round ended: Forget could not see it yet)
                        break
                    continue  # (nothing the phone says any more; LiveKit's goodbye still reaches it, and ends it)
                if answers and idle is not None and writer in idle and chunk.startswith(b"HTTP/1.1 101 "):
                    if not (near or nearby)(peer):  # (taken only after the 10 minutes ended: no new call)
                        break
                    idle.discard(writer)  # (LiveKit took the join inside the 10 minutes: a call, kept to its end)
                answers = False  # (only LiveKit's first answer says it)
                sink.write(chunk)
                await sink.drain()
        except (ConnectionError, OSError, ssl.SSLError, asyncio.IncompleteReadError):
            pass
        finally:
            try:
                sink.close()
            except Exception:  # noqa: BLE001 (already gone)
                pass

    try:
        if folder:
            first, turn = await _shown(reader, folder)
            (far_writer if turn else writer).write(first or NOT_NOW)
            if not turn:
                writer.close()
                far_writer.close()
                return
        await asyncio.gather(one_way(reader, far_writer), one_way(far_reader, writer, answers=True))
    finally:
        if held is not None:
            held.discard(writer)
        if idle is not None:
            idle.discard(writer)


def context(folder: Path) -> ssl.SSLContext:
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    made.load_cert_chain(folder / "doors.crt", folder / "doors.key")
    return made


def _page_host() -> str:
    """The one address the page door carries requests for (VX_LAN_ORIGIN's host and port), "" when none is set."""
    try:
        origin = urlparse(os.environ.get("VX_LAN_ORIGIN", ""))
        return f"{origin.hostname}:{origin.port}" if origin.hostname and origin.port not in (None, 443) else origin.hostname or ""
    except ValueError:
        return ""


async def serve(folder: Path, doors: dict | None = None, host: str = "", page_host: str | None = None, near=None,
                vouch=None, door_pass: str = "", held: set | None = None, own=None, visit: bool = False,
                idle: set | None = None) -> list:
    """Open the doors on one address of this Mac (host: its address on your network; a test's own 127.0.0.1), the page
    door carrying only requests for page_host (VX_LAN_ORIGIN's when not given: none, so nothing, when that is unset),
    with the door pass given (a new one when none is: the doors on the tailnet share the one on your network's); who may
    come in: near (devices nearby when not given), then vouch, when given, for each connection; this computer itself
    (own: from loopback or this address, when not given) is sent to its own page at the page door, never carried.
    visit: opened for /call on another Wi-Fi (near then ends with its 10 minutes): the page door asks near again at each
    request and marks each one it carries (VISIT_MARK). Returns the servers, each with serve_forever() and close()."""
    if not host or ipaddress.ip_address(host).is_unspecified:
        raise ValueError("the doors open on one address of this Mac, never on every one")
    if vouch is not None and not tailnet.inside(host):
        raise ValueError("the doors that ask Tailscale who comes open only on this Mac's own tailnet address")
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _loop, said: log.info("a connection ended: %s", type(said.get("exception")).__name__))
    servers, door_pass = [], door_pass or _new_pass()
    page = None
    for door, (port, to) in (doors or DOORS).items():
        made = context(folder)
        if door == "page":
            servers.append(_Threaded(_Doorway((host, port), made, to, _page_host() if page_host is None else page_host,
                                              door_pass, near, vouch, own, visit, idle)))
            page = servers[-1].server
            page.relay_folder = folder
        else:
            from call.relay.handoff import ALPN
            made.set_alpn_protocols([ALPN])
            servers.append(await asyncio.start_server(lambda r, w, to=to: _carry(r, w, to, near, vouch, held, idle, page, folder),
                                                      host=host, port=port, ssl=made, ssl_handshake_timeout=15))
        log.info("%s door open on %s, to this computer's %s", door, port, to)
    return servers


def doors_from(env: dict) -> dict:
    """The two doors as this run is set: each opens on the port of the address the phone is given (VX_LAN_ORIGIN,
    VX_LAN_LIVEKIT_URL) and leads to this computer's page (UI_PORT) and LiveKit (LIVEKIT_URL), so a second Light (the
    bench) has doors of its own. Unset, the ones above."""
    def port(url: str, default: int) -> int:
        try:
            return urlparse(url).port or default
        except ValueError:
            return default
    return {"page": (port(env.get("VX_LAN_ORIGIN", ""), DOORS["page"][0]), int(env.get("UI_PORT") or DOORS["page"][1])),
            "call": (port(env.get("VX_LAN_LIVEKIT_URL", ""), DOORS["call"][0]), port(env.get("LIVEKIT_URL", ""), DOORS["call"][1]))}


def at_home(ip: str, seen: str, home: str) -> bool:
    """Whether the doors may open: this Mac has an address on a network, and that network is the one calling from the
    phone was turned on in (home, VX_LAN_NETWORK). One that cannot be told, or none remembered: shut."""
    return bool(ip) and bool(home) and seen == home


# Why the doors on your network are shut where this Mac is now, in the doors' own log's words. The first two are no
# network to open on at all (Settings refuses to turn calling from the phone on then too); the last two end when it is
# turned off and on again where this Mac is (Settings then remembers that network).
SHUT = {"no_address": "this Mac has no address a phone could reach",
        "untold": "which network this Mac is on cannot be told",
        "none_kept": "no network was remembered when calling from the phone was turned on",
        "elsewhere": "not the network calling from the phone was turned on in"}
VISIT_ENDED = "the 10 minutes /call opened them for on this Wi-Fi ended"


def home_rule(ip: str, seen: str, home: str) -> str:
    """Why the doors stay shut where this Mac is now by the rule of home alone (at_home), one of SHUT's names; "" at
    home."""
    if at_home(ip, seen, home):
        return ""
    return "no_address" if not ip else "untold" if not seen else "none_kept" if not home else "elsewhere"


def open_visit(seen: str, sent, now: float | None = None) -> float:
    """His /call on another Wi-Fi than home, with a phone already paired (chat/telegram.py call_words): the doors may
    open on the network this Mac is on now (seen) for 10 minutes from his message (sent: Telegram's time of it), never
    longer, his record of it written whole. Its end (this Mac's clock), or 0.0 with nothing written: no network that can
    be told, no time of his message, or a message already older than that (one answered after a restart)."""
    now = time.time() if now is None else now
    if not seen or isinstance(sent, bool) or not isinstance(sent, (int, float)) or not math.isfinite(sent):
        return 0.0
    until = min(float(sent) + VISIT_SECONDS, now + VISIT_SECONDS)
    if until <= now:
        return 0.0
    made = VISIT.with_name(f".{VISIT.name}.{secrets.token_hex(4)}")
    with private_file(made) as out:
        out.write(json.dumps({"network": seen, "until": until}))
    os.replace(made, VISIT)
    return until


def keep_network(seen: str) -> None:
    """Settings moved calling from the phone to this network (seen): kept whole for the doors running now (KEPT)."""
    private_dir(HOME)
    made = KEPT.with_name(f".{KEPT.name}.{secrets.token_hex(4)}")
    with private_file(made) as out:
        out.write(seen)
    os.replace(made, KEPT)


def kept_network(started: str, since: float) -> str:
    """The network the doors open on at home: the one Settings kept since they started (since: their start, this Mac's
    clock), else the one they started with (started: VX_LAN_NETWORK). One that cannot be read, or is not a network's
    short hash: the one they started with."""
    try:
        if KEPT.stat().st_mtime < since:
            return started
        with private_file(KEPT, "r") as kept:
            said = kept.read(64).strip()
    except (OSError, ValueError):
        return started
    return said if 0 < len(said) <= 32 and all(c in "0123456789abcdef" for c in said) else started


def visit_until(seen: str, now: float | None = None) -> float:
    """The end of /call's 10 minutes on this network (seen), while they last; 0.0 for none: no record, one that cannot
    be read or is not whole, another network's, one that has ended, or one that would last more than 10 minutes from
    now (never written so: refused)."""
    now = time.time() if now is None else now
    try:
        with private_file(VISIT, "r") as kept:
            text = kept.read(4097)
        if len(text) > 4096:
            return 0.0
        said = json.loads(text)
    except (OSError, ValueError, RecursionError):
        return 0.0
    network, until = (said.get("network"), said.get("until")) if isinstance(said, dict) else (None, None)
    if not isinstance(network, str) or not network or network != seen:
        return 0.0
    if isinstance(until, bool) or not isinstance(until, (int, float)):
        return 0.0
    try:
        until = float(until)
    except OverflowError:  # (a number too large to be a time)
        return 0.0
    return until if math.isfinite(until) and now < until <= now + VISIT_SECONDS else 0.0


def visiting(ip: str, seen: str, home: str, now: float | None = None) -> float:
    """The end of /call's 10 minutes where this Mac is now: only on another network than home (by the rule of home,
    "elsewhere": never at home, never with no network or none remembered); 0.0 otherwise."""
    return visit_until(seen, now) if home_rule(ip, seen, home) == "elsewhere" else 0.0


def _visit_mark():
    """How /call's record and the network Settings kept stand on disk (a new one is a new file), to see at once that
    either changed; None for one that is not there."""
    def mark(path: Path):
        try:
            st = path.stat()
        except OSError:
            return None
        return st.st_ino, st.st_mtime_ns, st.st_size
    return mark(VISIT), mark(KEPT)


def shut_for(ip: str, seen: str, home: str, now: float | None = None) -> str:
    """Why the doors stay shut where this Mac is now, one of SHUT's names; "" when they may open (at_home, or /call's
    10 minutes on another Wi-Fi: visiting; the doors' own loop and what /call says of them both ask this). A doors
    process that started on another network must say so: otherwise its log would stay empty and ./vx status would say
    the phone was on."""
    why = home_rule(ip, seen, home)
    return "" if why == "elsewhere" and visiting(ip, seen, home, now) else why


def _page_port_host(name: str, port: int) -> str:
    return name if port == 443 else f"{name}:{port}"


class _Set:
    """One set of doors (the two, on one or more addresses): open, shut, and what they were opened for."""
    def __init__(self) -> None:
        self.servers, self.tasks, self.at, self.held = [], [], None, set()
        self.idle = set()  # (/call's doors: connections that carry no call, closed when they shut)

    def shut(self) -> None:
        for server in self.servers:
            server.close()
        for writer in list(self.held):  # (the tailnet's: a call through them ends with them)
            writer.close()
        self.held.clear()
        for gone in list(self.idle):  # (/call's: what carries no call ends with their 10 minutes; a call runs on)
            try:
                if isinstance(gone, socket.socket):  # (the socket's own shutdown: its TLS stays, so nothing goes in clear)
                    socket.socket.shutdown(gone, socket.SHUT_RDWR)
                else:
                    gone.close()
            except OSError:
                pass
        self.idle.clear()
        for task in self.tasks:
            task.cancel()
        self.servers, self.tasks, self.at = [], [], None

    def opened(self, servers: list, at) -> None:
        self.servers, self.at = servers, at
        self.tasks = [asyncio.ensure_future(server.serve_forever()) for server in servers]


class Doors:
    """The doors while ./vx runs them. On your network: open on this Mac's address on the network calling from the
    phone was turned on in (VX_LAN_NETWORK), shut on any other or with none, and opened again on the new address when
    the address changes. On the tailnet: open on this Mac's tailnet addresses while calling from away is on and
    Tailscale is running with a MagicDNS name, on any network; shut when it is off, or Tailscale is signed out, stopped
    or starting, or has not answered twice in a row, and opened again when its addresses, user or name change. The
    first name they open under is kept, and the root made again once to name it (a phone trusts it once more); one door
    pass for both, made at this start."""
    def __init__(self, env: dict, ask: tailnet.Ask = tailnet.REAL) -> None:
        self.doors, self.home, self.ask = doors_from(env), env.get("VX_LAN_NETWORK", ""), ask
        self.started, self.since = self.home, time.time()  # (the network they started on, and when: KEPT after it moves it)
        self.mark = None  # (how /call's record and KEPT stood when the last look read them: rest wakes when they change)
        self.folder = certificate(address(ask))
        self.door_pass = _new_pass()
        self.lan, self.away = _Set(), _Set()
        self.env = dict(env)
        self.relay: asyncio.Task | None = None
        self.peer: asyncio.Task | None = None
        self.unanswered = 0  # (Tailscale's status reads in a row it did not answer)
        self.said = None  # (why the doors on your network are shut, as the log last said it: each reason once)
        self.visit = 0.0  # (open for /call on another Wi-Fi: the end of its 10 minutes; read at each connection)
        self.told = 0.0  # (that end, as the log last said it)

    def _in_time(self, peer: str) -> bool:
        """Who comes in through the doors opened for /call on another Wi-Fi: a device nearby, before their end."""
        return nearby(peer) and time.time() < self.visit

    def _reopen_all(self) -> None:
        self.lan.shut()
        self.away.shut()

    async def look(self) -> None:
        self.mark = _visit_mark()  # (first: a change while this look reads them wakes the next rest at once)
        ip = lan_ip()
        seen = network() if ip else ""
        previous_home = self.home
        self.home = kept_network(self.started, self.since)  # (changed in Settings without a restart)
        home = at_home(ip, seen, self.home)
        # Peer Wi-Fi can also use the router. Never offer pairing on another
        # network, even while a short /call visit permits a saved phone.
        # A second router can assign the same IP. The task also owns its saved network.
        if self.peer is not None and (not home or previous_home != self.home or
                                      self.lan.at != (ip, "home") or self.peer.done()):
            await self.stop_peer()
        self.visit = 0.0 if home else visiting(ip, seen, self.home)
        mode = "home" if home else "visit" if self.visit else ""  # (open at home, or for /call's 10 minutes, or shut)
        why = shut_for(ip, seen, self.home) if not mode else ""
        again = False  # (shut just now to open again on the same address: home and /call's time changed places)
        if self.lan.servers and (not mode or (ip, mode) != self.lan.at):
            at, was = self.lan.at
            again = bool(mode) and ip == at
            self.lan.shut()
            log.info("doors shut: %s", ("a new address" if ip != at else "the network changed") if mode
                     else VISIT_ENDED if was == "visit" and why == "elsewhere" else SHUT[why])
        elif why and why != self.said:  # (shut since this start, or for another reason now: said once, never at each look)
            log.info("doors stay shut: %s", SHUT[why])
        self.said = why
        if mode and not self.lan.servers:
            visit = {"near": self._in_time, "visit": True, "idle": self.lan.idle} if mode == "visit" else {}  # (at home: as before)
            for tries in range(8 if again else 1):  # (the ports just shut free themselves within a moment)
                try:
                    self.lan.opened(await serve(self.folder, self.doors, ip, door_pass=self.door_pass, **visit), (ip, mode))
                    break
                except OSError as e:
                    if tries == (7 if again else 0):
                        log.info("the doors did not open: %s", e)
                    else:
                        await asyncio.sleep(0.25)
        if mode == "visit" and self.lan.servers and self.visit != self.told:
            log.info("doors open for /call on this Wi-Fi until %s", time.strftime("%H:%M:%S", time.localtime(self.visit)))
        self.told = self.visit if mode == "visit" and self.lan.servers else 0.0
        if self.relay and (not home or previous_home != self.home or self.lan.at != (ip, "home")
                           or self.relay.done()):
            await self.stop_relay()
        if home and self.lan.at == (ip, "home") and not self.relay:
            from call.relay import access
            # A relay is chosen (the person's, or the release's taken now); "off" stays off.
            if await asyncio.to_thread(access.adopt, self.folder, self.env):
                active = dict(self.env, VX_LAN_NETWORK=self.home, VX_NEARBY_ADDRESS=ip)
                self.relay = asyncio.create_task(access.run(self.folder, active, self.door_pass,
                                                            self.lan.servers[0].server))
        await self.look_away()
        if (self.env.get("VX_NEARBY_HELPER") and self.lan.at == (ip, "home")
                and home and self.peer is None):
            from call import nearby as peer
            active = dict(self.env, VX_LAN_NETWORK=self.home, VX_NEARBY_ADDRESS=ip)
            self.peer = asyncio.create_task(peer.run(self.folder, active, self.door_pass,
                                                     getattr(self.lan.servers[0], "server", None)))

    async def stop_relay(self):
        if self.relay is not None:
            self.relay.cancel()
            await asyncio.gather(self.relay, return_exceptions=True)
            self.relay = None

    async def stop_peer(self) -> None:
        if self.peer is not None:
            self.peer.cancel()
            await asyncio.gather(self.peer, return_exceptions=True)
            self.peer = None

    async def look_away(self) -> None:
        switch = tailnet.on()  # (off: Tailscale is never asked; asked, it is off the loop, which carries every call)
        me = await asyncio.to_thread(tailnet.status, self.ask) if switch else tailnet.Me("off")
        unanswered = switch and me.state in ("off", "missing")  # (no answer at all: once is not enough to end a call)
        self.unanswered = self.unanswered + 1 if unanswered else 0
        if self.away.servers and self.unanswered == 1:
            log.info("Tailscale did not answer: the doors on the tailnet stay open until it does not answer again")
            return
        ready = me.state == "running" and bool(me.ips) and bool(me.name) and bool(me.user)
        at = (me.ips, me.name, me.user) if ready else None
        if self.away.servers and at != self.away.at:
            self.away.shut()
            log.info("doors on the tailnet shut: %s", "it changed" if ready else "calling from away is off, or Tailscale is not running")
        if not ready or self.away.servers:
            return
        if tailnet.kept_name() != me.name:  # (the first name, or a new one: the root names it from now on)
            await self.stop_peer()
            tailnet.keep_name(me.name)
            self.folder = await asyncio.to_thread(lambda: certificate(address(self.ask)))
            self._reopen_all()  # (every door takes the new certificate)
            log.info("Viventium AI's root made again for this Mac's tailnet name")
            return await self.look()
        servers = []
        page_host = _page_port_host(me.name, self.doors["page"][0])
        try:
            for ip in me.ips:  # (each one Tailscale's own address for this Mac: never every address, never the network's)
                servers += await serve(self.folder, self.doors, ip, page_host, near=tailnet.inside,
                                       vouch=lambda peer, me=me: tailnet.his(peer, me, self.ask), door_pass=self.door_pass,
                                       held=self.away.held)
        except (OSError, ValueError) as e:
            for server in servers:
                server.close()
            log.info("the doors on the tailnet did not open: %s", e)
            return
        self.away.opened(servers, at)

    async def run(self) -> None:
        try:
            while True:
                await self.look()
                await self.rest(NEAR if self.peer is not None or tailnet.on() else LOOK)
        finally:
            self._reopen_all()
            await self.stop_relay()
            await self.stop_peer()

    async def rest(self, seconds: float) -> None:
        """Until the next look: these seconds, or less: the moment /call's record or the network Settings kept changes
        (the doors open on this Wi-Fi within a second of his /call or his press), or the moment their 10 minutes end
        (they shut on time)."""
        mark, end = self.mark, time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            await asyncio.sleep(min(left, STEP))
            if _visit_mark() != mark or (self.lan.servers and self.lan.at[1] == "visit" and time.time() >= self.visit):
                return


async def _doors() -> None:
    env = dict(os.environ)
    if "VX_RELAY" not in env:  # the release's relay, a setting kept beside call/relay/access.py
        from call.relay import access
        env["VX_RELAY"] = access.default() or ""
    await Doors(env).run()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "address":
        print(json.dumps(address()))
    elif action == "certificate":
        print(certificate())
    elif action == "livekit":
        print(livekit())
    elif action == "moved":
        sys.exit(0 if moved() else 1)
    elif action == "doors":
        asyncio.run(_doors())
    else:
        sys.exit("python -m call.phone address | certificate | livekit | moved | doors")
