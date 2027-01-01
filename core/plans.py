"""What a connected plan gives beside her mind: hearing, or a voice, asked with the sign-in the person already made.

One entry in PLANS for each plan, under the name its settings use (STT=xai_plan, TTS=xai_plan). An entry says how to get
the sign-in's grant of now and how to send it; what is asked, and of which address, is its engine's (core/grok_hearing.py
hears; speech/factory.py speaks Eve). What every plan shares is here: a grant is taken anew for each request, renewed
once when it is refused, never used once they turned the plan off, and never in an error or a log.

An account may be refused its speech while its chat works. said() keeps
what a plan last answered, so Settings can say so and nobody is asked again and again (last()).
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import functools
import hashlib
import json
import logging
import os
import subprocess
import time
from typing import Any

from core import codex_grant, grok_sign_in, openrouter
from core.state import STATE_ROOT

OPEN = 6.0  # s a grant, or a line of theirs, may take before somebody else is asked
RESTS = 24 * 3600.0  # s a refusal stands before the plan is asked again,
EMPTY = 3600.0  # and one for a plan with nothing left (402): its week may begin anew at any time
REFUSED = (401, 402, 403)  # the account itself may not: kept. (400 or 413 is about one request)

log = logging.getLogger("viventium.plans")


@dataclass(frozen=True)
class Plan:
    name: str  # as the person knows it
    needs: str  # its sign-in, and its switch in Settings (settings/catalog.py OWN_SIGN_INS)
    grant: Callable[[], Any]  # the sign-in's grant of now (it may wait on the Keychain and on the provider)
    renewed: Callable[[Any], Any]  # a new one for a refused one; None when the refusal is real
    headers: Callable[[Any], dict]  # how a request carries it
    sign_in: Callable[[], str]  # a mark that changes with each new sign-in
    signed_out: tuple[type[Exception], ...]  # raised by grant and renewed: there is no sign-in to use
    away: tuple[type[Exception], ...]  # raised by them: none can be had just now


PLANS = {
    "xai_plan": Plan(name="Grok", needs=grok_sign_in.NEEDS, grant=lambda: grok_sign_in.token(),
                     renewed=lambda token: grok_sign_in.refused(token),
                     headers=lambda token: {"Authorization": f"Bearer {token}", "User-Agent": grok_sign_in.UA},
                     sign_in=lambda: grok_sign_in._generation(),
                     signed_out=(grok_sign_in.NotSignedIn,), away=(grok_sign_in.Unavailable,)),
    "chatgpt_plan": Plan(name="ChatGPT", needs=codex_grant.NEEDS, grant=lambda: codex_grant.token(),
                         renewed=lambda grant: codex_grant.refused(grant),
                         headers=lambda grant: codex_grant.headers(grant), sign_in=lambda: codex_grant.sign_in(),
                         signed_out=(codex_grant.NotSignedIn,), away=(codex_grant.Unavailable,)),
    # (no plan, their own credit: chosen by them and heard with as one, this Mac's hearing behind it)
    "openrouter_plan": Plan(name="OpenRouter", needs=openrouter.KEY, grant=lambda: openrouter.grant(),
                            renewed=lambda key: None, headers=lambda key: {"Authorization": f"Bearer {key}"},
                            sign_in=lambda: openrouter.connected(), signed_out=(openrouter.NotConnected,), away=()),
}


class NoKey(Exception):
    """This program was given no such key."""


def _key(name: str) -> str:
    if not (key := os.environ.get(name, "")):
        raise NoKey
    return key


def _by_key(name: str, key: str) -> Plan:
    return Plan(name=name, needs=key, grant=functools.partial(_key, key), renewed=lambda kept: None,
                headers=lambda kept: {"Authorization": f"Bearer {kept}"},  # (its mark is no part of the key)
                sign_in=lambda: hashlib.sha256(os.environ.get(key, "").encode()).hexdigest()[:16], signed_out=(NoKey,), away=())


# A key that hears where nobody picked a hearing (core/which_hearing.py KEYS): heard with as a plan, this Mac behind it. The
# same names as the hearing somebody picks with that key, which nothing stands behind (speech/factory.py).
KEYS = {"xai": _by_key("SpaceXSI", "XAI_API_KEY"), "openai": _by_key("OpenAI", "OPENAI_API_KEY")}


def of(route: str) -> Plan:
    return PLANS.get(route) or KEYS[route]


class _Off(Exception):
    """They turned this plan off."""


def _check_on(plan: Plan) -> None:
    from core.provider_switch import turned_off
    from settings.runtime import own_is_off
    if own_is_off(plan.needs) or turned_off(plan.needs):
        raise _Off


def _grant(plan: Plan, previous=None) -> Any:
    _check_on(plan)
    grant = plan.grant() if previous is None else plan.renewed(previous)
    _check_on(plan)  # The switch may have changed while the sign-in was being fetched.
    return grant


async def asked(plan: Plan, ask: Callable[[Any], Any], wait: float | None = None):
    """What `await ask(grant)` gives, in at most `wait` seconds. A refused grant (401 or 403) is renewed and asked with
    once more. Whatever fails is one of LiveKit's own errors, by its status and nothing else; without a sign-in nobody is
    asked, and that error says so (`not_connected`)."""
    import aiohttp
    from livekit.agents import APIConnectionError, APIStatusError  # (Settings reads this file too, without LiveKit)
    refused = None
    try:
        async with asyncio.timeout(OPEN):
            grant = await asyncio.to_thread(_grant, plan)
        while True:
            try:
                async with asyncio.timeout(wait):
                    return await ask(grant)
            except APIStatusError as e:
                if refused or e.status_code not in (401, 403):
                    raise
                refused = e
            try:
                async with asyncio.timeout(OPEN):
                    grant = await asyncio.to_thread(_grant, plan, grant)
            except (*plan.away, TimeoutError):
                grant = None
            if not grant:
                raise refused
    except (_Off, *plan.signed_out):
        none = APIStatusError(f"{plan.name} is not connected", status_code=401)
        none.not_connected = True
        raise none from None
    except (*plan.away, TimeoutError, aiohttp.ClientError, OSError, subprocess.SubprocessError) as e:
        raise APIConnectionError(f"{plan.name} is not answering ({type(e).__name__})") from None


# -- What a plan last answered: `part` is "listen" or "talk" --

def _record(route: str, part: str):
    return STATE_ROOT / "core" / f"plan-{route}-{part}.json"


def last(route: str, part: str) -> int:
    """200 once this sign-in was given words (or a voice), the status of a refusal for RESTS (or EMPTY) after it, else 0:
    never tried, or signed in again since."""
    try:
        kept = json.loads(_record(route, part).read_text())
        if kept["sign_in"] == of(route).sign_in() and (kept["status"] == 200 or time.time() - kept["at"] < (EMPTY if kept["status"] == 402 else RESTS)):
            return int(kept["status"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return 0


def refused(route: str, part: str) -> bool:
    return last(route, part) in REFUSED


def said(route: str, part: str, status: int) -> None:
    if status not in (200, *REFUSED) or last(route, part) == status:
        return
    path = _record(route, part)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_name(f"{path.name}.{os.getpid()}")
        fresh.write_text(json.dumps({"status": status, "at": round(time.time(), 1), "sign_in": of(route).sign_in()}))
        os.replace(fresh, path)
    except OSError as e:
        log.warning("what %s said could not be kept: %s", route, type(e).__name__)


def new_key(name: str) -> None:
    """They typed this key (again): what it was refused with before is asked anew."""
    for route, plan in KEYS.items():
        if plan.needs == name:
            _record(route, "listen").unlink(missing_ok=True)


def forget(route: str, part: str) -> None:
    """They chose it again: a refusal of before is asked again."""
    if refused(route, part):
        _record(route, part).unlink(missing_ok=True)
