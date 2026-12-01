"""Calling her from your phone away from home, through Tailscale: what Light reads of Tailscale on this Mac, and the
switch. Light never signs in, never changes a setting of Tailscale's, and never runs anything of it but these two
read-only questions to its own command (`tailscale status --json`, `tailscale whois --json <address>`):

    status()      this Mac in its tailnet: missing, off, signed out, stopped, starting or running; its tailnet addresses,
                  its MagicDNS name (none while MagicDNS is off), its Tailscale user, and whether a phone of that user
                  has joined
    whois(ip)     who a device that comes to a door is, by its tailnet address: its user, and whether it was shared in
                  or is tagged (a device of no one person)

Every answer is parsed here, and only here: a field that is missing or not what Tailscale's own types say refuses
(a door stays shut), it never admits. Tests replace status and whois with stand-ins (the `ask` parameter); under a
test (tests/sandbox.py) the real command is refused outright.

The switch (Settings, Channels, Phone) is one file in her state, his alone (core/phone/away): there, it is on. The
tailnet name the doors were first opened under is kept beside it (core/phone/tailnet-name): Viventium's root names it
from then on (call/phone.py certificate), and the page takes it as the phone's second address
(call/ui/app/api/settings/carry.ts), so Tailscale going down and up again never makes a new root."""
import ipaddress
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

from core.state import STATE_ROOT, private_dir, private_file

HOME = STATE_ROOT / "core" / "phone"
SWITCH = HOME / "away"  # (there: on)
NAME = HOME / "tailnet-name"  # (the tailnet name the doors first opened under: the root names it)
# Tailscale's addresses: IPv4 from the CGNAT range (sources/tailscale/ip-addresses.html: "100.64.0.0/10 subnet
# (100.64.0.0 through 100.127.255.255)"), IPv6 from its own range (not in the saved sources: confirm, see the report).
RANGES = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
QUAD100 = ipaddress.ip_address("100.100.100.100")  # (Tailscale's own service address on every device: never a peer)
PHONES = {"ios", "android"}  # (Tailscale's own OS names, lowercased: a phone of his has joined)
# Where Tailscale's command is on a Mac: the app's own (Mac App Store and standalone builds), then the open-source one
COMMANDS = ("/Applications/Tailscale.app/Contents/MacOS/Tailscale", "/opt/homebrew/bin/tailscale", "/usr/local/bin/tailscale")
APP = Path("/Applications/Tailscale.app")
MAGICDNS_NAME = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")

State = Literal["missing", "off", "signed_out", "stopped", "starting", "running"]


@dataclass(frozen=True)
class Me:
    """This Mac in its tailnet. `ips` are only addresses inside Tailscale's ranges; `name` only a MagicDNS name, "" while
    MagicDNS is off; `user` "" when it cannot be told (then nobody is let in)."""
    state: State
    ips: tuple[str, ...] = ()
    name: str = ""
    user: str = ""
    phone: bool = False


@dataclass(frozen=True)
class Peer:
    """A device at a door, as Tailscale says who it is."""
    user: str
    shared: bool = True
    tagged: bool = True


@dataclass
class Ask:
    """The two questions, as functions: the real command by default, a test's stand-in otherwise. Each returns the
    command's JSON as a dict, or None when it could not be asked (not installed, not running, an error)."""
    status: Callable[[], dict | None] = field(default=lambda: _command("status", "--json"))
    whois: Callable[[str], dict | None] = field(default=lambda ip: _command("whois", "--json", ip))
    installed: Callable[[], bool] = field(default=lambda: _found() != "")


def _found() -> str:
    for place in COMMANDS:
        if os.access(place, os.X_OK):
            return place
    return shutil.which("tailscale") or ""


def _command(*args: str) -> dict | None:
    if os.environ.get("VX_SETTINGS_OFFLINE") == "1":  # (a test never asks the real Tailscale: its own stand-in does)
        return None
    program = _found()
    if not program:
        return None
    try:
        done = subprocess.run([program, *args], capture_output=True, text=True, timeout=5)
        said = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    return said if isinstance(said, dict) else None


REAL = Ask()


def inside(ip: str) -> bool:
    """An address Tailscale gives a device (its IPv4 or IPv6 range), never its own service address."""
    try:
        seen = ipaddress.ip_address(str(ip).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(seen, ipaddress.IPv6Address) and seen.ipv4_mapped:
        seen = seen.ipv4_mapped
    return seen != QUAD100 and any(seen.version == net.version and seen in net for net in RANGES)


def _user(value) -> str:
    """A Tailscale user id (a number in its JSON; a string in some builds): "" when it is neither, or zero."""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value) if value else ""
    return value if isinstance(value, str) and value.strip("0") and value.isalnum() else ""


def status(ask: Ask = REAL) -> Me:
    """This Mac in its tailnet now (BackendState: Running, Stopped, NeedsLogin, NeedsMachineAuth, NoState, Starting)."""
    said = ask.status()
    if said is None:
        return Me("off" if ask.installed() else "missing")
    state = said.get("BackendState")
    if state in ("NeedsLogin", "NeedsMachineAuth"):
        return Me("signed_out")
    if state == "Stopped":
        return Me("stopped")
    if state != "Running":
        return Me("starting")
    me = said.get("Self") if isinstance(said.get("Self"), dict) else {}
    user = _user(me.get("UserID"))
    ips = tuple(ip for ip in (me.get("TailscaleIPs") or []) if isinstance(ip, str) and inside(ip))
    tailnet = said.get("CurrentTailnet") if isinstance(said.get("CurrentTailnet"), dict) else {}
    name = str(me.get("DNSName") or "").rstrip(".").lower()
    magic = tailnet.get("MagicDNSEnabled", bool(name)) is True  # (an older build says nothing: its name decides)
    peers = said.get("Peer") if isinstance(said.get("Peer"), dict) else {}
    phone = bool(user) and any(isinstance(p, dict) and _user(p.get("UserID")) == user
                               and str(p.get("OS", "")).lower() in PHONES for p in peers.values())
    named = magic and MAGICDNS_NAME.match(name) and not name.endswith(".local")  # (never this Mac's name on the network)
    return Me("running", ips, name if named else "", user, phone)


def whois(ip: str, ask: Ask = REAL) -> Peer | None:
    """Who the device at this tailnet address is, None when Tailscale cannot say."""
    said = ask.whois(ip)
    if not isinstance(said, dict) or not isinstance(said.get("Node"), dict) or not isinstance(said.get("UserProfile"), dict):
        return None
    node, profile = said["Node"], said["UserProfile"]
    user = _user(profile.get("ID"))
    if not user or _user(node.get("User")) != user:
        return None
    return Peer(user, shared=bool(node.get("Sharer")), tagged=bool(node.get("Tags")))


def his(ip: str, me: Me, ask: Ask = REAL) -> bool:
    """A device of the same Tailscale user as this Mac, at a tailnet address, while the switch is on and this Mac is in
    its tailnet: never one shared in by someone else, a tagged one, or one Tailscale cannot name."""
    if not (on() and me.state == "running" and me.user and inside(ip)):
        return False
    peer = whois(str(ip).split("%", 1)[0], ask)
    return peer is not None and peer.user == me.user and not peer.shared and not peer.tagged


# -- The switch, and the name kept --

def on() -> bool:
    return SWITCH.is_file()


def turn(on: bool) -> None:
    """The switch, saved: on, a file in her state; off, none (the doors shut within seconds: call/phone.py)."""
    if on:
        private_dir(HOME)
        with private_file(SWITCH) as out:
            out.write("on\n")
    else:
        SWITCH.unlink(missing_ok=True)


def kept_name() -> str:
    """The tailnet name the doors first opened under ("" before), as the root names it."""
    try:
        name = NAME.read_text().strip().lower()
    except OSError:
        return ""
    return name if MAGICDNS_NAME.match(name) and not name.endswith(".local") else ""


def keep_name(name: str) -> None:
    private_dir(HOME)
    with private_file(NAME) as out:
        out.write(name + "\n")
