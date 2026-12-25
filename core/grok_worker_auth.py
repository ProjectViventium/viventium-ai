"""Light's credential source for a trusted attended Worker supervisor."""
import json
from pathlib import Path

from core import grok_sign_in, provider_switch


def credential(off: Path, *, cached_for: int | None) -> tuple[bytes, bytes]:
    """Prepare or issue access under Light's existing per-user refresh lock."""
    # (in the middle of a job the program asking gives up after 2 s, tools/grok-worker-auth. A busy Mac needed over two for
    # one look, and a job ended there with "Grok access is off": what is not read in time is said as "not now")
    timeout = 0.8 if cached_for is not None else 7.5
    if (is_off := provider_switch.turned_off("grok_mind", marker=off, timeout=timeout, late=None)) is not False:
        return b'R' if is_off is None else b'O', b''
    try:
        # Background requests never wait for rotation or for a prompt.
        access = grok_sign_in.token(cached_for=cached_for)
        expires_in = grok_sign_in.remaining_lifetime(access)
        if expires_in < 5:
            return b'R', b''
    except grok_sign_in.NotSignedIn:
        return b'S', b''
    except (grok_sign_in.Unavailable, OSError, ValueError):
        return b'R', b''
    if (is_off := provider_switch.turned_off("grok_mind", marker=off, timeout=timeout, late=None)) is not False:
        return b'R' if is_off is None else b'O', b''
    return b'K', json.dumps({"access_token": access, "expires_in": expires_in}).encode()
