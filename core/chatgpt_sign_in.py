"""Light's own Sign in with ChatGPT grant, stored by account and registration.

Protocol: https://developers.openai.com/siwc/token-sharing-open-source/sign-in
Session lifecycle: https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions
"""
from __future__ import annotations

import base64
import ctypes as ct
import fcntl
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
import uuid
import webbrowser
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from functools import cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from core.state import STATE_ROOT, closed_dir, closed_file


def __getattr__(name):
    """httpx and jwt are imported where OpenAI is asked, not with this module: reading the sign-in the Settings page shows
    needs neither (their import was about 0.1 s of every look of the page). Read from here, they are imported then."""
    if name in ("httpx", "jwt"):
        import importlib
        return importlib.import_module(name)
    if name == "MODEL":  # (her chat's first row on this plan, as Settings has it: named there alone, for while Codex has not
        from settings import models  # said what it offers; whether the plan carries a chat is asked with no name of ours)
        return models.first_mind("chatgpt_plan")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

NAME = "Viventium AI"
ITEM = "viventium-light/chatgpt_sign_in"
NEEDS = "chatgpt_mind"
ISSUER = "https://auth.openai.com"
API = "https://api.openai.com/v1"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
REVOKE = ISSUER + "/api/accounts/oauth/revoke"  # OpenAI's advertised revocation_endpoint
JWKS = ISSUER + "/.well-known/jwks.json"
USAGE = "https://chatgpt.com/settings/usage"
DYNAMIC = "dynamic_agent_client"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN = frozenset(("offline_access", "resource.invoke", "chatgpt.tokens.use.direct"))
CALLBACK = "/auth/callback"
TERMINAL_REFRESH = frozenset(("invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                               "refresh_token_invalidated", "refresh_token_reused"))
WAIT = 8.0
PROXY_WAIT = 4.0  # s: how long the proxy macOS names may take, in all, to give a connection before the request goes without it (ways)
CUT = 30.0  # s: how long the steps behind the approval are asked again while OpenAI cannot be reached (_Attempt._through)
PAUSE_FIRST, PAUSE_MOST = 60, 1800  # (seconds the plan rests after its limit, with no retry time of its own: Connection.pause)
USAGE_CODE = "subscription_sharing_usage_limit_exceeded"  # (the provider's documented usage-limit code)
USAGE_LONG = 900  # s: a retry time this long or longer is a usage limit too, not a brief rate limit
AGAIN = 180  # s between two readings of her chat's kept plan beside her turns (Connection.codex_again)
USAGE_REST = 1800  # s an account at its usage limit, with no retry time of its own, is passed over (accounts.RESTS)
STOP_WORDS = {
    "limited": "The ChatGPT plan limit was reached.",
    "refused": "ChatGPT refused the plan request.",
    "unauthorized": "ChatGPT rejected the sign-in during the request.",
    "refresh_unavailable": "ChatGPT sign-in could not refresh.",
    "unavailable": "ChatGPT could not be reached.",
    "timeout": "ChatGPT did not answer in time.",
    "stale_session": "This request belongs to an earlier ChatGPT session.",
    "session_expired": "The ChatGPT session expired.",
    "grant_changed": "The ChatGPT grant changed.",
    "consent_changed": "The ChatGPT consent choice changed.",
    "account_changed": "The ChatGPT account changed.",
    "authorization_required": "Viventium AI could not authorize this ChatGPT request.",
    "signed_out": "Sign in to ChatGPT in Settings.",
    "scope_missing": "This ChatGPT connection is missing plan access.",
    "off": "ChatGPT plan use is off in Settings.",
    "revoking": "The ChatGPT connection is disconnecting.",
    "revoked": "The ChatGPT connection was revoked.",
    "revocation_unconfirmed": "Viventium AI cleared the ChatGPT connection. OpenAI did not confirm revocation.",
    "stream_ended": "The ChatGPT reply ended before it completed.",
    "model_unavailable": "This model is unavailable on the selected ChatGPT account.",
}


AUTH_CLAIMS = "https://api.openai.com/auth"  # (OpenAI's namespaced identity claims: chatgpt_account_id, the workspace)
KEPT = ("subject", "client", "email", "workspace", "account_id")  # (who a registration is: kept when its grant ends)


def _account_id(claims) -> str:
    """The ChatGPT workspace an identity token names (its chatgpt_account_id), "" when it names none."""
    auth = claims.get(AUTH_CLAIMS) if isinstance(claims, dict) else None
    value = auth.get("chatgpt_account_id") if isinstance(auth, dict) else None
    return value.strip() if isinstance(value, str) else ""


def _claims(token) -> dict:
    """An identity token's claims, its middle part, as read and never checked here: only for a token checked when it was
    kept (_Attempt.complete) or for telling who the Mac's Codex sign-in is (mac_identity)."""
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (AttributeError, IndexError, ValueError, TypeError):
        return {}
    return claims if isinstance(claims, dict) else {}


def codex_home() -> Path:
    """Where the Mac's own Codex keeps its sign-in (CODEX_HOME, else ~/.codex), as Codex itself reads it."""
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def mac_identity(home: Path | None = None) -> dict | None:
    """Who the Mac's Codex sign-in is: {"email", "account_id"} from its identity token's claims, else None (not signed
    in, not readable, or either part unknown: a guess could name the wrong workspace). Only "tokens" and its "id_token"
    are read; no other field of the file, no access or refresh token, ever."""
    try:
        saved = json.loads(((home or codex_home()) / "auth.json").read_text())
    except (OSError, ValueError):
        return None
    tokens = saved.get("tokens") if isinstance(saved, dict) else None
    claims = _claims(tokens.get("id_token") if isinstance(tokens, dict) else None)
    email = claims.get("email")
    email = email.strip() if isinstance(email, str) else ""
    account_id = _account_id(claims)
    return {"email": email, "account_id": account_id} if email and account_id else None


def _who_of(kept) -> dict:
    """What a registration keeps of who it is when its grant ends (its account_id only when it was known)."""
    return {**{k: kept.get(k) for k in KEPT[:4]}, **({"account_id": kept["account_id"]} if kept.get("account_id") else {})}


def _who(email, account_id) -> str:
    return hashlib.sha256(f"{email.strip().casefold()}\0{account_id}".encode()).hexdigest() if email and account_id else ""


class SignInError(Exception):
    """A safe, local description. Provider-supplied text stays out of this exception.
    `reason`: one fixed word of ours, for the log (settings/service.py setup_connect)."""
    reason = "other"

    def __init__(self, message="", *, status=None, reason=None):
        self.status, self.reason = status, reason or self.reason
        super().__init__(message)


class BrowserError(SignInError):
    """The native sign-in window needs the outcome without parsing the message."""

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


class NotSignedIn(SignInError):
    """The selected grant cannot authorize this use."""

    def __init__(self, state: str):
        self.state = state
        super().__init__(state)


class Unavailable(SignInError):
    """The provider or Keychain is temporarily unavailable."""
    reason = "unreachable"


class KeychainShut(Unavailable):
    """This Mac's Keychain did not give her the item."""


class KeychainSave(Unavailable):
    """The item could not be saved, even with an unlocked Keychain."""


class Busy(Unavailable):
    """Another sign-in or refresh of hers holds the connection."""


class Unopened(Unavailable):
    """No connection came about, so nothing was sent: a code that counts once may be sent again."""


class Limited(Unavailable):
    """The selected plan route is paused."""


class NotEntitled(SignInError):
    """The selected model is absent from the account's catalog."""


def stop_state(error):
    if isinstance(error, NotSignedIn):
        return error.state
    if isinstance(error, Limited):
        return "limited"
    if isinstance(error, NotEntitled):
        return "model_unavailable"
    return "refresh_unavailable" if isinstance(error, Unavailable) else "unavailable"


def _redact(*values):
    from core import grok_sign_in

    grok_sign_in.redacting(*(value for value in values if isinstance(value, str) and value))


def _why(error):
    """The word for a request that got no answer. Waiting does not cure a refused certificate, and it has its own sentence."""
    import ssl
    while error is not None and not isinstance(error, ssl.SSLCertVerificationError):
        error = error.__cause__ or error.__context__
    return "unreachable" if error is None else "certificate_failed"


_silent_script = (None, 0.0)


def system_proxy(url):
    """Ask macOS for the routes to this address. Keep the fixed proxy's existing connection fallback."""
    global _silent_script
    try:
        from urllib.request import getproxies_macosx_sysconf, proxy_bypass_macosx_sysconf
    except ImportError:  # Not macOS
        return None
    try:
        import CFNetwork as cf
    except ImportError:  # During an update the previous sign-in packages can still be in use.
        settings = {}
    else:
        settings = cf.CFNetworkCopySystemProxySettings() or {}
    if any(settings.get(key) for key in ("ProxyAutoConfigEnable", "ProxyAutoDiscoveryEnable", "SOCKSEnable")):
        target = cf.CFURLCreateWithString(None, url, None)
        routes = cf.CFNetworkCopyProxiesForURL(target, settings)
        if routes and routes[0][cf.kCFProxyTypeKey] == cf.kCFProxyTypeAutoConfigurationURL:
            # A new script or a change to the network's proxy settings gets a fresh try.
            script = routes[0][cf.kCFProxyAutoConfigurationURLKey]
            key = hash((str(script), str(settings)))
            if key == _silent_script[0] and time.monotonic() < _silent_script[1]:
                return None
            answers = []
            source = cf.CFNetworkExecuteProxyAutoConfigurationURL(
                script, target,
                lambda _, result, error: answers.extend(result or []), None)
            if source:
                cf.CFRunLoopAddSource(cf.CFRunLoopGetCurrent(), source, "ViventiumProxy")
                try:
                    cf.CFRunLoopRunInMode("ViventiumProxy", PROXY_WAIT, True)
                finally:
                    cf.CFRunLoopSourceInvalidate(source)
            if not answers:
                _silent_script = key, time.monotonic() + 180
                from core import facts
                facts.changed("proxy", "automatic", why="proxy_script_no_answer", route="direct")
                return None
            routes = answers
        import httpx
        proxies = []
        for route in routes or []:
            kind = route[cf.kCFProxyTypeKey]
            if kind == cf.kCFProxyTypeNone:
                proxies.append(None)
            elif kind in (cf.kCFProxyTypeHTTP, cf.kCFProxyTypeHTTPS, cf.kCFProxyTypeSOCKS):
                scheme = "socks5" if kind == cf.kCFProxyTypeSOCKS else "http"
                proxies.append(str(httpx.URL(scheme=scheme, host=str(route[cf.kCFProxyHostNameKey]),
                                              port=int(route[cf.kCFProxyPortNumberKey]))))
        if not proxies:
            raise Unopened("This Mac’s automatic proxy did not answer.")
        return None if proxies == [None] else tuple(proxies)
    proxy = getproxies_macosx_sysconf().get("https")
    if not proxy or proxy_bypass_macosx_sysconf(urlsplit(url).hostname):
        return None
    import httpx
    try:
        httpx.URL(proxy)
    except httpx.InvalidURL:
        return None
    return proxy


def _mark(named):
    """A proxy as it is kept: a fingerprint of its host and port. Its name is a company's, and a user name may stand before it."""
    return hashlib.sha256(urlsplit(named).netloc.rpartition("@")[2].encode()).hexdigest()


def _around(named):
    """Remember a failed proxy for one day from the failure, even while direct requests keep working."""
    with suppress(OSError, ValueError), (connection.folder / "around").open() as kept:
        return 0 <= time.time() - os.fstat(kept.fileno()).st_mtime < 86400 and kept.read() == _mark(named)
    return False


def went(named, around):
    """Which way gave a connection, for the next request: one file for the sign-in and her chat, which are two processes. It is there
    only while the way around the named proxy is the one, and counts for that proxy alone."""
    with suppress(OSError):
        if not around:
            (connection.folder / "around").unlink(missing_ok=True)
        elif not _around(named):
            with closed_file(connection.folder / "around") as out:
                out.write(_mark(named))


def both_down(url, error):
    """Neither way gave her chat a connection: the log and "Save a report" say why each did not (a sign-in's own: settings/service.py)."""
    from core import facts
    if causes := facts.causes(error):
        logging.getLogger("chatgpt").warning("no connection to ChatGPT, %s", causes)
        facts.missed(url, error)


def ways(named, wait, turn=False):
    """The ways out for one request, in turn, each with the seconds it has to give a connection: by the proxy macOS names, PROXY_WAIT
    at most, and without it, its own whole time. The one that gave none last time comes second (went), and a second is only for a
    request that got no connection. A turn ends by itself after `wait` (10, 15 or 30 s): both ways are through before that, so the second
    is asked and both causes are known, and in 12 s at most, for they wait for her first word."""
    if isinstance(named, tuple):  # Only the routes macOS returned, in its order.
        for route in named:
            yield route, min(PROXY_WAIT, wait) if len(named) > 1 else wait
        return
    if not named:  # (nothing is read, written or deleted)
        yield None, wait
        return
    began, short, around = time.monotonic(), min(PROXY_WAIT, wait / 2), _around(named)
    if not around:
        yield named, short
    yield None, min(WAIT, wait * 0.9 - (short if around else time.monotonic() - began)) if turn else wait
    if around:
        yield named, short
    went(named, False)


class Tunnel:
    """One way's try for a connection, by HTTP Core's own words (its `trace`). Reaching the proxy, its answer to CONNECT and the
    certificate have one limit together: each gets what is left. While the proxy owes that answer (`asked`) nothing of the request
    has left; once the request itself starts, this way gave a connection."""
    asked = False
    blocker = None

    def __init__(self, named, way, opens, url):
        self.url = url
        self.named, self.way, self.until = named, way, time.monotonic() + opens

    def told(self, name, info):
        left, starts = max(0.01, self.until - time.monotonic()), name == "http11.send_request_headers.started"
        if name.endswith((".connect_tcp.started", ".start_tls.started")):
            info["timeout"] = left
        elif starts and info["request"].method == b"CONNECT":
            self.asked, self.times = True, info["request"].extensions["timeout"]
            self.reads, self.times["read"] = self.times.get("read"), left
        elif self.asked and name == "http11.receive_response_headers.complete":
            self.asked, self.times["read"] = False, self.reads
            # On a refused CONNECT the client discards the proxy's headers.
            _, status, _, headers = info["return_value"]
            if status in (403, 451):
                import httpx
                from core import facts
                self.blocker = facts.denied(self.url, status, httpx.Headers(headers))
        elif starts and not isinstance(self.named, tuple):
            went(self.named, not self.way)


def _ask(url, send, turn=False):
    """What `send` gets from OpenAI with a client of its own, over the first way that gives a connection. An error that ends it says of
    each way it tried whether that was by the proxy, and why it gave nothing, in core/facts' words (`ways`: for "Save a report")."""
    import httpx

    from core import facts
    named, tried = system_proxy(url), []
    for proxy, opens in ways(named, WAIT, turn):
        started = time.perf_counter()
        tunnel = Tunnel(named, proxy, opens, url)
        hooks = {"request": [lambda request: request.extensions.update(trace=tunnel.told)]} if named else None
        try:
            with httpx.Client(timeout=httpx.Timeout(WAIT, connect=opens), follow_redirects=False, trust_env=False, proxy=proxy,
                              event_hooks=hooks) as client:
                result = send(client)
                facts.reached(url, started, headers=getattr(result, "headers", None))
                facts.denied(url, result.status_code, result.headers)
                return result
        except httpx.TransportError as error:
            facts.reached(url, started, error=error)
            tried.append((bool(proxy), *facts.why(error)))
            if not (tunnel.asked or isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError))):
                error.ways = tried
                raise
    unopened = Unopened("OpenAI sign-in could not be reached",
                        reason="proxy_sign_in" if (True, "proxy_failed", 407) in tried else
                        "certificate_failed" if any(why == "certificate_failed" for _, why, _ in tried) else "unreachable")
    unopened.ways = tried
    raise unopened


def _post(url, form):
    import httpx
    try:
        reply = _ask(url, lambda client: client.post(url, data=form), turn="code" not in form)  # (a renewal is part of a turn)
        return reply.status_code, _body(reply)
    except httpx.HTTPError:
        raise Unavailable("OpenAI sign-in could not be reached") from None


def _body(reply):
    try:
        value = reply.json()
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    return {}


def _identity(token, audience, nonce):
    import httpx
    import jwt
    try:
        try:
            reply = _ask(JWKS, lambda client: client.get(JWKS))
            reply.raise_for_status()
        except httpx.HTTPStatusError as error:
            raise Unavailable("OpenAI did not return its sign-in keys", status=error.response.status_code) from None
        except httpx.HTTPError as error:  # (nothing is wrong with the identity: its keys are asked for again)
            raise Unavailable("OpenAI sign-in could not be reached", reason=_why(error)) from None
        keys = jwt.PyJWKSet.from_dict(reply.json())
        header = jwt.get_unverified_header(token)
        key = keys[header["kid"]]
        # leeway: with none, a Mac whose clock is two seconds slow reads a new identity as "not yet valid"
        identity = jwt.decode(token, key.key, algorithms=["RS256"], issuer=ISSUER, audience=audience, leeway=120,
                              options={"require": ["exp", "iss", "aud", "sub", "nonce"]})
        if identity["nonce"] == nonce and identity["sub"] and (
            isinstance(identity["aud"], str) or identity["aud"] == [audience] or identity.get("azp") == audience
        ):
            return identity
    except (KeyError, ValueError, TypeError, jwt.PyJWTError):
        pass
    raise SignInError("OpenAI signed identity could not be verified", reason="identity_unverified")


class Keychain:
    """Generic-password items. Use Security.framework so credentials never enter argv or a shell."""

    @staticmethod
    @cache
    def _framework():
        security = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
        pointer, count = ct.c_void_p, ct.c_uint32
        security.SecKeychainFindGenericPassword.argtypes = [
            pointer, count, ct.c_char_p, count, ct.c_char_p, ct.POINTER(count), ct.POINTER(pointer), ct.POINTER(pointer)]
        security.SecKeychainAddGenericPassword.argtypes = [
            pointer, count, ct.c_char_p, count, ct.c_char_p, count, ct.c_char_p, pointer]
        security.SecKeychainItemModifyAttributesAndData.argtypes = [pointer, pointer, count, ct.c_char_p]
        security.SecKeychainItemFreeContent.argtypes = [pointer, pointer]
        security.SecKeychainItemDelete.argtypes = [pointer]
        security.SecKeychainGetStatus.argtypes = [pointer, ct.POINTER(count)]
        security.SecKeychainSetUserInteractionAllowed.argtypes = [ct.c_ubyte]
        security.SecKeychainSetUserInteractionAllowed(0)  # A locked Keychain returns an error instead of holding the UI.
        core = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        core.CFRelease.argtypes = [pointer]
        core.CFRelease.restype = None
        return security, core

    @contextmanager
    def _find(self, account):
        security, core = self._framework()
        label = ITEM.encode()
        name = account.encode()
        count, data, item = ct.c_uint32(), ct.c_void_p(), ct.c_void_p()
        status = security.SecKeychainFindGenericPassword(None, len(label), label, len(name), name,
                                                         ct.byref(count), ct.byref(data), ct.byref(item))
        if status in (-25308, -25293, -25315):  # errSecInteractionNotAllowed, errSecAuthFailed, errSecInteractionRequired
            # macOS gives an item to the program that saved it and to no other. One from before her Python changed is no sign-in
            # any more: she is signed out, and the next one takes its place. (A locked Keychain is another thing: it opens again.)
            state = ct.c_uint32()
            if security.SecKeychainGetStatus(None, ct.byref(state)) == 0 and state.value & 1:  # kSecUnlockStateStatus
                status = security.SecKeychainFindGenericPassword(None, len(label), label, len(name), name, None, None, ct.byref(item))
        try:
            if status not in (0, -25300):  # errSecItemNotFound
                raise KeychainShut("Viventium AI could not read its ChatGPT item in Keychain", status=status)
            yield security, item, ct.string_at(data, count.value) if data else None
        finally:
            if data:
                security.SecKeychainItemFreeContent(None, data)
            if item:
                core.CFRelease(item)

    def get(self, account):
        with self._find(account) as (_, _, value):
            return json.loads(value) if value else {}

    def put(self, account, value):
        content = json.dumps(value, separators=(",", ":")).encode()
        with self._find(account) as (security, item, kept):
            if item and kept is None:
                security.SecKeychainItemDelete(item)
            if item and kept is not None:
                status = security.SecKeychainItemModifyAttributesAndData(item, None, len(content), content)
            else:
                service, name = ITEM.encode(), account.encode()
                status = security.SecKeychainAddGenericPassword(None, len(service), service, len(name), name,
                                                                len(content), content, None)
            if status:
                raise KeychainSave("Viventium AI could not save its ChatGPT sign-in", status=status)


def _credentials(reply, before=None):
    _redact(*(reply.get(name) for name in ("access_token", "refresh_token", "id_token")))
    before = before or {}
    scope = reply.get("scope", " ".join(before.get("scope", ())))
    if not isinstance(scope, str):
        raise SignInError("OpenAI returned an invalid scope", reason="scope_invalid")
    scopes = scope.split()
    if not PLAN.issubset(scopes):
        renewable = reply.get("refresh_token", before.get("refresh"))
        return {"state": "scope_missing", "scope": scopes,
                **({"refresh": renewable} if isinstance(renewable, str) and renewable else {})}
    access = reply.get("access_token")
    refresh = reply.get("refresh_token", before.get("refresh"))
    expires = reply.get("expires_in")
    if not (isinstance(access, str) and access and isinstance(refresh, str) and refresh
            and type(expires) in (int, float) and 0 < expires < 86400 * 365
            and str(reply.get("token_type", "")).lower() == "bearer"):
        raise SignInError("OpenAI did not return usable plan credentials", reason="credentials_incomplete")
    return {"state": "connected", "scope": scopes, "access": access, "refresh": refresh,
            "expires": time.time() + expires}


@dataclass(frozen=True)
class Authorization:
    account: str
    session: str
    token: str = field(repr=False)
    expires: float = 0
    revision: str = ""


class Connection:
    def __init__(self, folder: Path, keys=None):
        self.folder = folder
        self.file = folder / "connection.json"
        self.keys = Keychain() if keys is None else keys
        self.reading, self.rested, self.sign_in_file = None, 0, None  # (codex_again's)

    @contextmanager
    def _locked(self):
        with closed_file(self.folder / "connection.lock", "a") as lock:
            until = time.monotonic() + WAIT
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= until:
                        raise Busy("Viventium AI's ChatGPT connection is busy") from None
                    time.sleep(0.03)
            data = self._read()
            before = json.dumps(data, sort_keys=True)
            yield data
            after = json.dumps(data, sort_keys=True)
            if before != after:
                tmp = self.file.with_suffix(".tmp")
                with closed_file(tmp) as f:
                    f.write(after)
                tmp.replace(self.file)

    def _read(self):
        try:
            return json.loads(self.file.read_text())
        except FileNotFoundError:
            return {}

    def pending(self, data=None, *, opened=False):
        """A new callback holds the browser lock until it exits, even if the browser is still opening."""
        if data is None:
            data = self._read()
        if not data.get("pending") or data.get("pending_until", 0) <= time.time():
            return False
        if "pending_launch" not in data:
            return True  # An earlier app did not hold a lock. Honor its deadline.
        if opened and data["pending_launch"] != "open":
            return False
        try:
            with (self.folder / "browser.lock").open("rb") as probe:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        except FileNotFoundError:
            pass
        return False  # The helper exited without clearing the record. A retry can replace it.

    def _get(self, account):
        kept = self.keys.get(account) if account else {}
        _redact(kept.get("access"), kept.get("refresh"), kept.get("id"))
        return kept

    @contextmanager
    def begin(self, account=None, *, wait=300, consent=False, callback_allowed=None, exclusive=False):
        """Start a new account, or reauthorize the selected registration. Browser opens after bind."""
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        try:
            server = _QuietHTTPServer(("127.0.0.1", 0), _Callback)
        except OSError:
            raise BrowserError("callback_failed", "Could not open the local sign-in listener") from None
        with server, closed_file(self.folder / "browser.lock", "a") as owner:
            server.timeout = 0.25
            redirect = f"http://127.0.0.1:{server.server_port}{CALLBACK}"
            with self._locked() as data:
                if exclusive and self.pending(data):
                    raise BrowserError("busy", "ChatGPT sign-in is already open")
                if account is not None and account not in data.get("accounts", []):
                    raise SignInError("This ChatGPT registration is unknown", reason="registration_unknown")
                known = self._get(account)
                account = account if known else None  # (its entry is gone, or another Python's: a new registration)
                host = data.setdefault("host", f"urn:uuid:{uuid.uuid4()}")
                fcntl.flock(owner, fcntl.LOCK_SH)
                data.update(pending=state, pending_until=time.time() + wait, pending_launch="starting")
                data.pop("last", None)
            query = dict(client_id=known.get("client", DYNAMIC), ext_agent_host_id=host, response_type="code",
                         redirect_uri=redirect, scope=SCOPE, resource=API, state=state, nonce=nonce,
                         code_challenge_method="S256",
                         code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="))
            if not known:
                query["agent_name_hint"] = NAME
            if consent:
                query["prompt"] = "consent"
            # The documented returning flow also works via the account selector, with no identity token in a URL.
            attempt = _Attempt(self, server, query, verifier, account, known, time.monotonic() + wait)
            attempt.callback_allowed = callback_allowed
            server.attempt = attempt
            try:
                yield attempt
            finally:
                self.cancel(state)

    def cancel(self, state=None):
        with self._locked() as data:
            if state is None or data.get("pending") == state:
                data.pop("pending", None)
                data.pop("pending_until", None)
                data.pop("pending_launch", None)

    def reopen(self):
        """The page of the sign-in that waits was closed or lost: the program that waits for it opens the same one again."""
        with self._locked() as data:
            if data.get("pending_launch") == "open" and self.pending(data):  # (else its first page is on its way, or it ended)
                data["pending_launch"] = "again"

    def login(self, account=None, *, show=webbrowser.open, wait=300, consent=False,
              callback_allowed=None, exclusive=False):
        with self.begin(account, wait=wait, consent=consent,
                        callback_allowed=callback_allowed, exclusive=exclusive) as attempt:
            while not attempt.done and time.monotonic() < attempt.until:
                record = self._read()
                if record.get("pending") != attempt.state:
                    raise BrowserError("cancelled", "ChatGPT sign-in was cancelled")
                if (launch := record.get("pending_launch")) == "open":
                    attempt.server.handle_request()
                    continue
                try:
                    opened = show(attempt.url)
                except (OSError, webbrowser.Error, subprocess.SubprocessError):
                    opened = False
                if opened is False and launch == "starting":  # A handoff that supplies its own page can return None.
                    attempt.done = True
                    attempt.error = BrowserError("browser_failed", "Could not open the browser for ChatGPT sign-in")
                elif not attempt.done:  # (one that does not open again: the page before it may still be approved)
                    with self._locked() as data:
                        if data.get("pending") == attempt.state:
                            data["pending_launch"] = "open"
            if attempt.result is None:
                with self._locked() as data:
                    if data.get("pending") == attempt.state:
                        refused = isinstance(attempt.error, BrowserError) and attempt.error.reason == "denied"
                        data["last"] = "denied" if refused else "failed" if attempt.error else "expired"
                raise attempt.error or BrowserError("expired", "ChatGPT sign-in expired")
            return attempt.result

    @staticmethod
    def _codex_status(selected):
        # An exhausted allowance is still signed in. Resume on the provider's reset, or after a short rest
        # if the provider did not supply one. Do not transfer a failure to a different selection.
        if selected.get("state") == "limited" and selected.get("until", 0) <= time.time():
            return {key: value for key, value in selected.items() if key not in ("state", "until", "reset")}
        return selected

    @staticmethod
    def _codex_disabled():
        from core.provider_switch import turned_off
        from core.state import logs
        from settings import store
        return (turned_off("codex", marker=logs() / "codex.off")
                or "codex-cli" in (store.remembered().get("accounts_off") or []))

    def codex(self, *, off_too=False):
        """The local chat choice. Codex owns the actual session and checks its identity before every turn."""
        data = self._read()
        selected = data.get("codex")
        if not selected or data.get("active"):
            return None
        from core.provider_switch import turned_off
        from core.state import logs
        if not off_too and (turned_off(NEEDS, marker=logs() / f"{NEEDS}.off") or self._codex_disabled()):
            raise NotSignedIn("off")
        if not (isinstance(selected, dict) and selected.get("session") and selected.get("identity")):
            raise NotSignedIn("stale_session")
        return self._codex_status(selected)

    def codex_failed(self, approval, state, reset=0):
        with self._locked() as data:
            selected = data.get("codex") or {}
            if selected.get("session") != approval.session:
                return
            if state == "limited":
                selected.update(state=state, reset=reset, until=reset or time.time() + USAGE_REST)
            elif state in ("signed_out", "account_changed"):
                selected.update(state=state, session=uuid.uuid4().hex)

    def retry(self):
        """Their press of Try again: the limit kept with the sign-in in use no longer holds the next question back. That
        question asks the plan itself, and a limit it still has is kept again. Nothing else kept here changes."""
        with self._locked() as data:
            if not data.get("active"):
                if (data.get("codex") or {}).get("state") == "limited":
                    for key in ("state", "until", "reset"):
                        data["codex"].pop(key, None)
            elif (kept := self._get(data["active"])).get("subject"):
                for name in ("limits", "unnamed_limits", "usage_limits"):
                    (data.get(name) or {}).pop(self._owner(kept), None)

    def codex_kept(self):
        return self._read().get("codex")

    @staticmethod
    def _same(found, selected):
        """What the program found is the person and workspace kept, also on another plan (codex_plan._account)."""
        return selected.get("identity") in (found.get("identity"), found.get("was", ""))

    def has_chat_choice(self):
        """A registration still belongs to its owner even when the Keychain cannot show its details."""
        data = self._read()
        return bool(data.get("active") or data.get("accounts") or data.get("codex") or data.get("codex_off"))

    def use_codex(self, found, *, returning=False):
        """Keep only an opaque owner binding. A browser choice or disconnect made during discovery wins."""
        reset = found.get("reset", 0)
        limited = (returning and found.get("state") == "limited" and found.get("carriesMind") is False
                   and type(reset) is int and (reset == 0 or time.time() < reset < 253402300800))
        ready = found.get("carriesMind") is True and found.get("state") == "connected"
        if not (found.get("on") is True and (ready or limited)
                and not found.get("checking") and found.get("models")
                and re.fullmatch("[a-f0-9]{64}", found.get("identity") or "")):
            return False
        with self._locked() as data:
            if (data.get("active") or data.get("accounts") or data.get("codex_off")
                    or self.pending(data) or data.get("last") == "denied" or (returning and data.get("last"))):
                return False
            if selected := data.get("codex"):
                return (self._same(found, selected)
                        and self._codex_status(selected).get("state", "connected") == "connected")
            data["codex"] = dict(identity=found["identity"], session=uuid.uuid4().hex, plan=found.get("plan", ""))
            if limited:
                data["codex"].update(state="limited", reset=reset, until=reset or time.time() + USAGE_REST)
        return True

    def codex_checked(self, found, session=None):
        """Her chat's kept plan as its own program answers again (the first look of Settings after a start): signed out
        of it (or signed in there without a plan) is signed out, another account in it is the one in use (the latest
        account the user signed in with), a limit keeps its reset, the same answer changes nothing. Any other answer (an older
        or missing program, a model it lacks) changes nothing, as at a turn (codex_failed). A browser sign-in made since
        wins. A limit stays on the same plan while how much of it is used could not be read, since that looks like none.
        session, from a reading beside a turn (codex_again): it writes only over the choice it started from, and a limit
        on the same plan stays whatever was read. Returns whether anything changed."""
        if found.get("checking") or (found.get("on") is not True
                                     and found.get("state") not in ("signed_out", "not_subscription")):
            return False
        reset = found.get("reset", 0)
        with self._locked() as data:
            selected = data.get("codex")
            if (not selected or data.get("active") or data.get("codex_off") or self.pending(data)
                    or (session and selected.get("session") != session)):
                return False
            if found.get("on") is not True:
                if selected.get("state") == "signed_out":
                    return False
                for key in ("until", "reset"):
                    selected.pop(key, None)
                selected.update(state="signed_out", session=uuid.uuid4().hex)
                return True
            identity = found.get("identity") or ""
            before = selected.copy()
            if self._same(found, selected):
                if (found.get("plan") == selected.get("plan") and self._codex_status(selected).get("state") == "limited"
                        and (session or (found.get("state") == "connected" and found.get("allowance_read") is not True))):
                    return False
                selected.update(identity=identity, plan=found.get("plan") or selected.get("plan", ""))
            else:
                if not re.fullmatch("[a-f0-9]{64}", identity) or not found.get("models"):
                    selected.update(state="account_changed", session=uuid.uuid4().hex)
                    return True
                selected = data["codex"] = dict(identity=identity, session=uuid.uuid4().hex, plan=found.get("plan", ""))
            if (found.get("state") == "limited" and type(reset) is int
                    and (reset == 0 or time.time() < reset < 253402300800)):
                selected.update(state="limited", reset=reset, until=reset or time.time() + USAGE_REST)
            elif found.get("state") == "connected" and found.get("carriesMind") is True:
                for key in ("state", "until", "reset"):
                    selected.pop(key, None)
            if selected == before:
                return False  # Rediscovering the same sign-in is not an answer.
        if found.get("carriesMind") is True:
            from core import accounts
            with suppress(OSError):
                accounts.up(NEEDS, seen=time.time())  # (she asks for no sign-in that is there)
        return True

    def codex_again(self):
        """Her chat's kept plan, found signed out, limited or on another account by a turn: its program is read again by
        itself (codex_checked), beside that turn, so the next turn has the answer with no look of Settings and no restart.
        No turn waits for it, and none is ever sent to an account it was not admitted under. One reading at a time, and
        AGAIN apart (a sign-in the provider refuses still looks signed in here) unless the person signed in or out."""
        try:
            signed = (codex_home() / "auth.json").stat().st_mtime_ns
        except OSError:
            signed = None
        if (self.reading and self.reading.is_alive()
                or signed == self.sign_in_file and time.monotonic() < self.rested):
            return
        self.sign_in_file, self.rested = signed, time.monotonic() + AGAIN

        def read():
            from core import codex_plan
            from settings.install import tool_path
            with suppress(OSError, ValueError, SignInError):
                kept = self.codex_kept() or {}
                found = codex_plan.discover(tool_path("codex", for_chat=True), kept=kept)
                self.codex_checked(found, kept.get("session"))
        self.reading = threading.Thread(target=read, name="codex-again", daemon=True)
        self.reading.start()

    @staticmethod
    def _codex_models():
        """What the program offers on this plan, by its own list (core/offered), with the first row of Settings: a choice of
        it stays one, said to be gone where it is (settings/models.said)."""
        from core import offered
        from settings import models
        return list(dict.fromkeys([models.first_mind("chatgpt_plan"), *(m["id"] for m in (offered.programs().get("codex-cli") or {}).get("models") or ())]))

    def status(self):
        data = self._read()
        if not data.get("active") and (selected := data.get("codex")):
            selected = self._codex_status(selected)
            state = "off" if self._codex_disabled() else selected.get("state", "connected")
            return dict(transport="codex", plan=selected.get("plan", ""), state=state,
                        reset=selected.get("reset", 0),
                        account=None, email=None, name=None, models=self._codex_models(), usage=USAGE,
                        last=data.get("last"), pending=self.pending(data))
        account, kept = self._choice(data)
        state = kept.get("state", "signed_out")
        if state == "connected" and kept.get("expires", 0) <= time.time() and not kept.get("refresh"):
            state = "session_expired"
        if state == "connected" and data.get("limits", {}).get(self._owner(kept), 0) > time.time():
            state = "limited"
        if state == "connected" and kept.get("refresh_after", 0) > time.time():
            state = "refresh_unavailable"
        elif state == "connected" and kept.get("access_refused"):
            state = "unauthorized"
        catalog = data.get("catalog", {})
        used_up = state == "connected" and self._used_up(data, kept)
        return {"account": account, "state": state, **({"used_up": True} if used_up else {}),
                "email": kept.get("email"), "name": kept.get("name"),
                "models": catalog.get("models") if catalog.get("session") == kept.get("session") else None,
                "usage": USAGE, "last": data.get("last"), **({"codex_off": True} if data.get("codex_off") else {}),
                "pending": self.pending(data)}

    def registrations(self):
        return [{"account": account, "email": kept.get("email"),
                 "workspace": kept.get("workspace") or f"Workspace {position}"}
                for position, account in enumerate(self._read().get("accounts", []), 1)
                if (kept := self._get(account))]

    def save_catalog(self, grant, models, named=()):
        """What this sign-in is offered now (named: with those only not shown), and beside it all it ever was, by whose it
        is: a visit of chat to another account, or signing in again, forgets nothing."""
        with self._locked() as data:
            _, kept = self._selected(data, using=grant)
            was = data.get("catalog") or {}
            if kept.get("subject"):
                ever = data.setdefault("offered", {})
                ever[self._owner(kept)] = sorted({*ever.get(self._owner(kept), ()), *models, *(
                    was.get("models") or () if was.get("session") == grant.session else ())})
            hidden = sorted(set(named) - set(models))
            data["catalog"] = {"session": grant.session, "models": list(models), **({"hidden": hidden} if hidden else {})}

    def instead_of(self, model, names=None):
        """The model ChatGPT itself puts first (its row, core/offered), where the sign-in chat uses had the chosen one and is
        not offered it now: what a turn is asked of then. {} for any doubt. The choice stays where it is written.
        names: the list a turn goes by, else the last one kept."""
        from core import offered
        data = self._read()
        kept = offered.programs().get("codex-cli") or {}
        if not data.get("active") and data.get("codex"):
            lost, names = ((kept.get("gone") or {}).get(model) or {}).get("sure") is True, None
        else:
            ever, catalog = data.get("offered") or {}, data.get("catalog") or {}
            names = catalog.get("models") or () if names is None else names
            if model in (*names, *(catalog.get("hidden") or ())) or not any(model in had for had in ever.values()):
                return {}  # (no sign-in is read for a model it has, nor for one that none of them had)
            using = self._choice(data)[1]
            lost = bool(using.get("subject")) and catalog.get("session") == using.get("session") and model in ever.get(self._owner(using), ())
        return next((m for m in kept.get("models") or () if lost and m.get("default") is True and (names is None or m["id"] in names)), {})

    def refresh_catalog(self):
        """Get account metadata without submitting an inference request."""
        if self.codex():
            self.check()
            return self._codex_models()
        import httpx
        grant = self.authorization()
        try:
            reply = _ask(API, lambda client: client.get(API + "/models", headers={"Authorization": f"Bearer {grant.token}"}))
            if not reply.is_success:
                return
            self.save_catalog(grant, model_slugs(_body(reply)), model_slugs(_body(reply), hidden=True))
        except httpx.HTTPError:
            raise Unavailable("ChatGPT model catalog could not be reached") from None

    def _selected(self, data, using=None, *, off_too=False):
        from core.provider_switch import turned_off
        from core.state import logs

        if not off_too and turned_off(NEEDS, marker=logs() / f"{NEEDS}.off"):
            raise NotSignedIn("off")
        account, kept = self._choice(data)
        if kept.get("state") != "connected":
            raise NotSignedIn(kept.get("state", "signed_out"))
        if using and (account, kept["session"]) != (using.account, using.session):
            raise NotSignedIn("account_changed")
        return account, kept

    def _used_up(self, data, kept):
        """Whether the limit this account met last still stands, for the page to say, though it may be asked again: its pause
        (pause) is over long before a plan has something left. Only where its provider named no time: it stands until the plan
        answers (answered), USAGE_REST from when it was last met at most. A named time is the pause itself (limits), and the
        limit is over with it; how long the account is passed over after it (usage_limits) is _choice's alone."""
        return (data.get("unnamed_limits") or {}).get(self._owner(kept), 0) > time.time()

    def _choice(self, data):
        """The registration her chat uses now: his choice (active: his latest act, a sign-in on the page or his switch of
        this Mac's account), unless it is at its usage limit; then the next one in his order (_order) she holds a
        connected sign-in for and that is at no limit; none: his choice, which says it is limited. Back on his choice when
        its limit ends. One selection: every admission, its checks and the page read it."""
        active = data.get("active")
        kept = self._get(active)
        now = time.time()
        usage = data.get("usage_limits") or {}
        if kept.get("state") != "connected" or not kept.get("subject") or usage.get(self._owner(kept), 0) <= now:
            return active, kept
        limits = data.get("limits") or {}
        for account in self._order(data):
            other = self._get(account) if account != active else {}
            if other.get("state") == "connected" and other.get("subject") and max(
                    usage.get(self._owner(other), 0), limits.get(self._owner(other), 0)) <= now:
                return account, other
        return active, kept

    def _order(self, data):
        """Her registrations in his order of this provider's sign-ins on the Accounts page (core/accounts.ordered over
        his Workers' Codex sign-ins: this Mac's own and each he added), each placed where the sign-in of the same account
        and workspace stands (mac_identity, its identity claims only); one not among them after those, as kept."""
        kept = list(data.get("accounts", []))
        try:
            from core import accounts
            added = {f"codex-cli@{a['id']}": Path(a["home"]) / "codex" for a in accounts.added("codex")}
            routes = accounts.ordered(["codex-cli", *added])
        except Exception:  # noqa: BLE001 (unknown order, so keep the saved order)
            return kept
        places = {}
        for at, route in enumerate(routes):
            mac = mac_identity(added[route]) if route in added else mac_identity()
            if who := _who((mac or {}).get("email", ""), (mac or {}).get("account_id", "")):
                places.setdefault(who, at)
        return sorted(kept, key=lambda account: places.get(self._identity_of(self._get(account)), len(routes)))

    def moved_from_limit(self, approval) -> bool:
        """Whether an admission is on an account her chat moved to because his choice is at its usage limit, and that
        account has met no limit itself since: her online mind, set aside for that limit, may be asked again."""
        data = self._read()
        if not approval or data.get("codex") or approval.account == data.get("active"):
            return False
        kept = self._get(approval.account)
        if not kept.get("subject"):
            return False
        owner, now = self._owner(kept), time.time()
        return (max((data.get("usage_limits") or {}).get(owner, 0), (data.get("limits") or {}).get(owner, 0)) <= now
                and owner not in (data.get("limit_again") or {})
                and any(until > now for until in (data.get("usage_limits") or {}).values()))

    def authorization(self, refused: Authorization | None = None, *, admitted=None):
        with self._locked() as data:
            account, kept = self._selected(data, using=refused)
            if admitted and (account, kept["session"], kept.get("revision", "")) != (
                    admitted.account, admitted.session, admitted.revision):
                raise NotSignedIn("stale_session")
            if data.get("limits", {}).get(self._owner(kept), 0) > time.time():
                raise Limited("ChatGPT plan use is temporarily limited")
            failed = kept.get("access_refused") or (refused is not None and kept["access"] == refused.token)
            if kept.get("refresh_after", 0) > time.time() and (failed or kept["expires"] < time.time() + 30):
                raise Unavailable("ChatGPT plan sign-in could not be refreshed")
            error = None
            if failed or kept["expires"] < time.time() + 30:
                if kept.get("refresh"):
                    kept, error = self._refresh(account, kept)
                elif failed or kept["expires"] <= time.time():
                    raise NotSignedIn("session_expired")
            if error is None:
                return Authorization(account, kept["session"], kept["access"], kept["expires"], kept.get("revision", ""))
        raise error

    def _refresh(self, account, kept):
        try:
            status, body = _post(TOKEN, {"grant_type": "refresh_token", "client_id": kept["client"],
                                         "refresh_token": kept["refresh"], "resource": API})
        except Unavailable as error:
            both_down(TOKEN, error)
            status, body = 503, {}
        if status == 200:
            updated = _credentials(body, kept)
            if updated["state"] == "connected":
                kept.update(updated, refresh_after=0, access_refused=False)
                self.keys.put(account, kept)
                return kept, None
            self.keys.put(account, {**_who_of(kept), **updated})
            return kept, NotSignedIn("scope_missing")
        if body.get("error") in TERMINAL_REFRESH:
            self._clear(account, kept, "revoked")
            return kept, NotSignedIn("revoked")
        kept["refresh_after"] = time.time() + 30
        self.keys.put(account, kept)
        return kept, Unavailable("ChatGPT plan sign-in could not be refreshed")

    def check(self, *, off_too=False):
        """Whether the selected grant still signs in, asked as a plan turn asks once its token runs out (a refresh, never a
        model turn): before her mind moves onto the plan (settings/runtime.chatgpt_check; once she was moved onto a
        sign-in already revoked), also while its use is turned off and about to be turned on (off_too). Raises as
        authorization() does: NotSignedIn with its state (revoked, scope_missing, session_expired, off), Unavailable when
        OpenAI was not reached."""
        if selected := self.codex(off_too=off_too):
            from core import codex_plan
            from settings.install import tool_path
            result = codex_plan.discover(tool_path("codex", for_chat=True), kept=selected)
            if not result["on"]:
                if result["state"] == "signed_out":
                    raise NotSignedIn("signed_out")
                raise Unavailable("Codex could not confirm the ChatGPT plan")
            if not self._same(result, selected) or self.codex(off_too=off_too) != selected:
                raise NotSignedIn("account_changed")
            limited = result["state"] == "limited"
            if (selected.get("state") == "limited" and result.get("plan") == selected.get("plan") and not limited
                    and result.get("allowance_read") is not True):  # (as codex_checked: how much is left was not read)
                raise Limited("ChatGPT plan use is temporarily limited")
            with self._locked() as data:
                current = data.get("codex") or {}
                if self._codex_status(current) != selected:
                    raise NotSignedIn("account_changed")
                current.update(identity=result["identity"], plan=result.get("plan") or selected.get("plan", ""))
                for field in ("state", "until", "reset"):
                    current.pop(field, None)
                if limited:
                    reset = result.get("reset") or 0
                    current.update(state="limited", reset=reset, until=reset or time.time() + USAGE_REST)
            if limited:
                raise Limited("ChatGPT plan use is temporarily limited")
            return
        with self._locked() as data:
            account, kept = self._selected(data, off_too=off_too)
            if not kept.get("refresh"):
                if kept["expires"] <= time.time():
                    raise NotSignedIn("session_expired")
                return
            _, error = self._refresh(account, kept)
        if error is not None:
            raise error

    def ensure_current(self, grant: Authorization):
        _, kept = self._selected(self._read(), using=grant)
        if kept.get("revision", "") != grant.revision:
            raise NotSignedIn("consent_changed")
        # A concurrent refresh can renew the same session while its first answer is streaming.
        if kept.get("access_refused"):
            raise NotSignedIn("unauthorized")
        if kept["expires"] <= time.time():
            raise NotSignedIn("session_expired")
        return kept

    def mark_refused(self, grant: Authorization):
        with self._locked() as data:
            account, kept = self._selected(data, using=grant)
            if kept["access"] == grant.token:
                self.keys.put(account, {**kept, "access_refused": True})

    @staticmethod
    def _owner(kept):
        """Whose limit: the registration's (the person AND the workspace's client it was made for), never the person's
        alone: one login with two workspaces has two plans, each with its own usage. (A pause kept under the old key,
        the person's alone, is forgotten once.)"""
        return hashlib.sha256(f"{kept['subject']}\0{kept.get('client', '')}".encode()).hexdigest()

    def pause(self, grant: Authorization, seconds=None, *, usage=False):
        """The plan's limit, met: asked again only after `seconds`, the provider's own retry time. Without one, PAUSE_FIRST,
        doubled each time the limit is met again before the plan has answered (PAUSE_MOST at most): a usage limit can last
        hours, and each ask that meets it again holds a reply for a second or two before its backup answers. With the
        provider's usage-limit code (usage), or a retry time of USAGE_LONG or more, the account is at its usage limit:
        her chat goes on on his next account meanwhile (_choice). A brief rate limit never moves it."""
        with self._locked() as data:
            kept = self._get(grant.account)  # (the grant's own account: her chat may be on another one since)
            if kept.get("session") != grant.session or not kept.get("subject"):
                raise NotSignedIn("account_changed")
            limits = data.setdefault("limits", {})
            owner = self._owner(kept)
            long = usage or (seconds is not None and seconds >= USAGE_LONG)
            if seconds is None:
                again = data.setdefault("limit_again", {})
                seconds = again[owner] = min(PAUSE_MOST, again[owner] * 2) if owner in again else PAUSE_FIRST
                data.setdefault("unnamed_limits", {})[owner] = time.time() + USAGE_REST  # (for the page: _used_up)
            else:
                data.get("unnamed_limits", {}).pop(owner, None)
            limits[owner] = max(limits.get(owner, 0), time.time() + max(1, seconds))
            if long:
                rests = data.setdefault("usage_limits", {})
                rests[owner] = max(rests.get(owner, 0), time.time() + max(seconds, USAGE_REST))

    def answered(self, grant: Authorization):
        """The plan answered: a limit met next starts from PAUSE_FIRST again, and its usage limit is over. Not by an answer
        that ends while the plan is paused: it was admitted before the limit was met (authorization), and says nothing of it."""
        with self._locked() as data:
            kept = self._get(grant.account)
            if (kept.get("session") == grant.session and kept.get("subject")
                    and (data.get("limits") or {}).get(self._owner(kept), 0) <= time.time()):
                for name in ("limit_again", "unnamed_limits", "usage_limits"):
                    if data.get(name):
                        data[name].pop(self._owner(kept), None)

    def disconnect(self):
        """Stop this registration. Return whether OpenAI confirmed remote revocation."""
        with self._locked() as data:
            data.pop("pending", None)
            data.pop("pending_until", None)
            data.pop("pending_launch", None)
            data.pop("last", None)
            if data.pop("codex", None):
                data["codex_off"] = True
                return True
            account = data.get("active")
            kept = self._get(account)
            if not kept:
                return True
            if not kept.get("refresh"):
                confirmed = kept.get("state") != "revocation_unconfirmed"
            else:
                self.keys.put(account, {**kept, "state": "revoking"})
                form = {"token": kept["refresh"], "token_type_hint": "refresh_token", "client_id": kept["client"]}
                status = 503
                for _ in range(2):
                    with suppress(Unavailable):
                        status, _ = _post(REVOKE, form)
                    if status < 500:
                        break
                    time.sleep(0.2)
                confirmed = status == 200
            self._clear(account, kept, "revoked" if confirmed else "revocation_unconfirmed")
            return confirmed

    def _clear(self, account, kept, state):
        self.keys.put(account, {**_who_of(kept), "state": state})

    def _identity_of(self, kept) -> str:
        """Who a registration is, as the Mac's Codex sign-in is told (_who): its address and its workspace's id, kept at
        its sign-in from the checked identity token; for one kept before that, from the same token it still holds, only
        when that token's subject is its own. "" when either is unknown: never matched."""
        account_id = kept.get("account_id") or ""
        if not account_id and kept.get("id"):
            claims = _claims(kept["id"])
            account_id = _account_id(claims) if claims.get("sub") == kept.get("subject") else ""
        email = kept.get("email")
        return _who(email if isinstance(email, str) else "", account_id)

    def is_the_macs(self, account) -> bool:
        """Whether this registration is the person the Mac's Codex is signed in as, in the workspace it is in where the
        approval names one (what ChatGPT gives for a chat names none). A person who cannot be told: no."""
        mac, kept = mac_identity() or {}, self._get(account)
        here, there = mac.get("email", ""), kept.get("email")
        if not here or not isinstance(there, str) or there.strip().casefold() != here.strip().casefold():
            return False
        return self._identity_of(kept) in ("", _who(here, mac.get("account_id", "")))

    def follow(self, mac: dict | None) -> str | None:
        """The Mac's Codex sign-in, CHANGED to an account her chat already holds a connected sign-in for: her chat moves to
        it (an act of the person's: the latest wins). The Mac's account last seen is remembered (a hash, never the
        address), so a choice made since on the page is not undone at the next turn; the first one seen is only kept.
        An unknown Mac account changes nothing, and is not remembered. Returns the registration moved to, else None."""
        who = _who((mac or {}).get("email", ""), (mac or {}).get("account_id", ""))
        if not who or self._read().get("mac_seen") == who:  # (unchanged: no lock taken, nothing written)
            return None
        with self._locked() as data:
            if data.get("mac_seen") == who:
                return None
            first = "mac_seen" not in data
            data["mac_seen"] = who
            if first:
                return None
            for account in data.get("accounts", []):
                kept = self._get(account)
                if kept.get("state") == "connected" and self._identity_of(kept) == who:
                    if account == data.get("active"):
                        return None
                    data["active"] = account
                    return account
        return None


class _Attempt:
    def __init__(self, connection, server, query, verifier, account, known, until):
        self.connection, self.server, self.query, self.verifier = connection, server, query, verifier
        self.account, self.known, self.until = account, known, until
        self.done, self.result, self.error = False, None, None
        self.state = query["state"]

    @property
    def url(self):
        return f"{AUTHORIZE}?{urlencode(self.query)}"

    def _through(self, ask, until, cut=Unavailable):
        """A step behind the approval, asked again while the line is cut, until then: the approval is spent by now, and a cut of
        a second threw it away (Grok's sign-in asks again, core/grok_sign_in.py). Never past a Cancel or the end. A refused
        certificate is asked for three times more: a VPN that comes up is over by then, and what stays has its own sentence."""
        refused = 0
        while True:
            try:
                return ask()
            except cut as error:
                if error.reason == "proxy_sign_in":
                    raise
                if self.connection._read().get("pending") != self.state:
                    raise BrowserError("cancelled", "ChatGPT sign-in was cancelled") from None
                refused = refused + 1 if error.reason == "certificate_failed" else 0
                if refused > 3 or time.monotonic() >= min(until, self.until):
                    raise
            time.sleep(1)

    def complete(self, query):
        values = parse_qs(query, keep_blank_values=True, max_num_fields=20)
        if any(len(v) != 1 for v in values.values()):
            raise SignInError("Invalid ChatGPT callback")
        params = {key: v[0] for key, v in values.items()}
        if not hmac.compare_digest(params.get("state", "").encode(), self.state.encode()):
            raise SignInError("ChatGPT callback state did not match")
        if self.callback_allowed is not None and not self.callback_allowed():
            raise SignInError("Waiting for bench approval")
        with self.connection._locked() as data:
            self._current(data)
        self.done = True
        if params.get("error"):
            if params["error"] == "access_denied":
                raise BrowserError("denied", "ChatGPT consent was denied")
            raise SignInError("ChatGPT sign-in failed", reason="approval_error")
        client = params.get("client_id", self.known.get("client", ""))
        code = params.get("code")
        if not code or client == DYNAMIC or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,256}", client) or (
            self.account and client != self.known["client"]
        ):
            raise SignInError("ChatGPT did not return the expected registration", reason="other_registration")
        _redact(code)
        until = time.monotonic() + CUT
        status, reply = self._through(lambda: _post(TOKEN, {
            "grant_type": "authorization_code", "client_id": client, "code": code, "code_verifier": self.verifier,
            "redirect_uri": self.query["redirect_uri"], "resource": API}), until, Unopened)  # (its code counts once)
        _redact(*(reply.get(key) for key in ("id_token", "access_token", "refresh_token")))
        if status != 200:
            raise SignInError(f"ChatGPT code exchange returned HTTP {status}", status=status)
        if not isinstance(reply.get("id_token"), str):
            raise SignInError("ChatGPT code exchange did not return an ID token", reason="identity_missing")
        identity = self._through(lambda: _identity(reply["id_token"], client, self.query["nonce"]), until)
        subject = identity["sub"]
        if self.account and subject != self.known["subject"]:
            raise SignInError("ChatGPT returned a different account", reason="other_account")
        kept = _credentials(reply)
        if not kept["scope"] or "openid" not in kept["scope"]:
            raise SignInError("ChatGPT did not grant identity scope", reason="identity_scope_missing")
        host = self.query["ext_agent_host_id"]
        account = hashlib.sha256(f"{host}\0{client}\0{subject}".encode()).hexdigest()
        with self.connection._locked() as data:
            self._current(data, exchanged=True)
            previous = self.connection._get(account)
            self.connection.keys.put(account, {**kept, "id": reply["id_token"], "client": client, "subject": subject,
                                               "email": identity.get("email"), "name": identity.get("name"),
                                               "workspace": identity.get("workspace_name") or previous.get("workspace"),
                                               "account_id": _account_id(identity) or previous.get("account_id", ""),
                                               "session": uuid.uuid4().hex})
            entries = data.setdefault("accounts", [])
            if account not in entries:
                entries.append(account)
            data["active"] = account
            data.pop("codex", None)
            data.pop("pending", None)
            data.pop("pending_until", None)
            data.pop("pending_launch", None)
        # Only the active connection with plan access can end the chat account's rest.
        if self.connection is connection and connection.status()["state"] == "connected":
            from core import accounts
            with suppress(OSError):
                accounts.up(NEEDS)
        return account

    def _current(self, data, *, exchanged=False):
        if time.monotonic() >= self.until or data.get("pending") != self.state or (self.done and not exchanged):
            raise BrowserError("expired", "ChatGPT sign-in expired")


def _told(error=None):
    """What the browser's page says of a sign-in that did not finish: what happened, and the way on. The log has the rest."""
    if isinstance(error, (KeychainShut, KeychainSave, Busy)):
        return "The sign-in could not be saved on this Mac. Go back to Viventium AI and try again."
    status = getattr(error, "status", None)
    if status == 407 or getattr(error, "reason", "") == "proxy_sign_in":
        return "Your network proxy needs you to sign in. Sign in through your browser, then try again in Viventium AI."
    if status == 429:
        return "ChatGPT had too many sign-in tries just now. Wait a few minutes, then try again in Viventium AI."
    if status and status >= 500:
        return "ChatGPT has a problem right now. Wait a few minutes, then try again in Viventium AI."
    if status:
        return "ChatGPT did not accept this sign-in. Go back to Viventium AI and try again."
    if getattr(error, "reason", "") == "certificate_failed":
        return "The secure connection failed, so check your antivirus, VPN or Mac’s date."
    if isinstance(error, Unopened):
        with suppress(OSError, subprocess.SubprocessError):
            settings = subprocess.check_output(["/usr/sbin/scutil", "--proxy"], text=True, timeout=1)
            if re.search(r"^\s*ProxyAuto(Config|Discovery)Enable\s*:\s*1\s*$", settings, re.M):
                return "ChatGPT did not answer through this Mac’s automatic proxy. Try another network."
    if isinstance(error, Unavailable):
        return "ChatGPT did not answer. Check your internet connection, then try again in Viventium AI."
    if getattr(error, "reason", "") == "denied":
        return "ChatGPT was not connected. You can try again in Viventium AI."
    if error is None or getattr(error, "reason", "") == "expired":
        return "This sign-in is no longer open. Go back to Viventium AI and try again."
    return "The sign-in did not finish. Go back to Viventium AI and try again."


class _Callback(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(2)
        super().setup()

    def do_GET(self):
        url = urlsplit(self.path)
        attempt = self.server.attempt
        status, message = 400, _told()
        if url.path == CALLBACK and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}":
            try:
                attempt.result = attempt.complete(url.query)
                status, message = 200, "Sign-in finished. Return to Viventium AI."
            except SignInError as error:
                if attempt.done:
                    attempt.error = error
                    message = _told(error)
            except (ValueError, OSError):
                if attempt.done:
                    attempt.error = SignInError("ChatGPT sign-in could not be saved", reason="not_saved")
                    message = _told(attempt.error)
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        with suppress(OSError):
            self.wfile.write(message.encode())

    def log_message(self, *_):
        pass  # Callback URLs contain one-use codes. Never log a request or its arguments.


class _QuietHTTPServer(HTTPServer):
    def handle_error(self, request, client_address):
        pass  # A failed socket or callback must not dump a traceback or request data.


connection = Connection(STATE_ROOT / "core" / "chatgpt-sign-in")


def model_slugs(body, *, hidden=False):
    """The models this answer offers. hidden: every one it names, those it does not show too."""
    rows = body.get("models")
    if not isinstance(rows, list):
        raise Unavailable("Unexpected ChatGPT model catalog")
    return tuple(row["slug"] for row in rows if isinstance(row, dict)
                 and (hidden or row.get("visibility") == "list") and isinstance(row.get("slug"), str))


def browser_login(account=None, *, consent_file=None, wait=300, consent=False, then=lambda: None):
    """Open the system browser or hand consent to whoever runs an isolated bench. then: called once it is approved and kept."""
    if consent_file is None:
        saved = connection.login(account, wait=wait, consent=consent, exclusive=True)
        then()
        with suppress(OSError, SignInError):
            connection.refresh_catalog()
        return saved
    path = Path(consent_file)

    def publish(url):
        with closed_file(path) as out:
            out.write(url + "\n")

    def approved():
        try:
            return path.with_name("approved").stat().st_mtime_ns > path.stat().st_mtime_ns
        except OSError:
            return False

    saved = connection.login(account, show=publish, wait=wait, consent=consent,
                             callback_allowed=approved, exclusive=True)
    then()
    with suppress(OSError, SignInError):
        connection.refresh_catalog()
    return saved


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Connect Viventium AI to ChatGPT")
    parser.add_argument("action", choices=("login", "status", "accounts", "cancel", "disconnect"))
    parser.add_argument("--account")
    parser.add_argument("--consent", action="store_true", help="Ask again for permission to use the selected plan")
    parser.add_argument("--consent-file", type=Path, help="Send a new browser URL to the bench consent handoff")
    parser.add_argument("--wait", type=float, default=300)
    args = parser.parse_args()

    try:
        if args.action == "login":
            account = browser_login(args.account, wait=args.wait, consent=args.consent,
                                    consent_file=args.consent_file)
            state = connection.status()["state"]
            print(json.dumps({"account": account, "state": state}))
        elif args.action == "status":
            print(json.dumps(connection.status()))
        elif args.action == "accounts":
            print(json.dumps(connection.registrations()))
        elif args.action == "cancel":
            connection.cancel()
        else:
            print(json.dumps({"revocation_confirmed": connection.disconnect()}))
    except SignInError as error:
        if args.action == "login" and os.environ.get("VX_FROM_APP") == "1":
            print(json.dumps({"state": error.reason if isinstance(error, BrowserError) else "failed"}))
        else:
            print(str(error))
        raise SystemExit(1) from None
    except OSError:
        print("ChatGPT sign-in action could not finish on this Mac.")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
