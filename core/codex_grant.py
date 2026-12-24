"""The ChatGPT sign-in of the Mac's own Codex, handed out by Codex itself, for what her ears and her voice ask of OpenAI.

Codex is asked by its own call, `getAuthStatus` with includeToken (openai/codex c958862a
codex-rs/app-server-protocol/src/protocol/v1.rs:192-214), down the same app-server her mind runs through
(core/codex_plan.py). The grant is never read from a file of Codex's, and Codex alone renews its sign-in. What it hands
out lives in this process's memory until shortly before it ends: never on disk, never in an error or a log. (Who is
signed in, for the mark an answer is kept under, is the product's own reading of the name on it: sign_in().)

The exchange is the one sanogueralorenzo's Voice for Mac makes (MIT, 5e23ec40 voice/mac/Sources/Codex.swift:57-102):
initialize, initialized, getAuthStatus, and only a sign-in of the kind "chatgpt" counts.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time

from core import chatgpt_sign_in, codex_plan

NEEDS = "codex"  # its sign-in, as Settings names it (settings/catalog.py SIGN_INS)
WAIT = 6.0  # s Codex may take to start and answer, each of two times (a caller may wait less: the thread goes on)
EARLY = 120.0  # s before its end a grant is asked anew

_kept = {"grant": "", "until": 0.0, "who": ""}  # (who: sign_in() as it stood when the grant was asked for)
_one = threading.Lock()


class NotSignedIn(Exception):
    """Codex is not here, is turned off, or is not signed in with ChatGPT."""


class Unavailable(Exception):
    """Codex did not answer just now."""


async def _ask(renew: bool) -> str:
    from settings.install import tool_path
    tool = await asyncio.to_thread(tool_path, "codex", for_chat=True)
    for last in (False, True):  # (a Mac under load may need a second start: the first one has read the program in)
        try:
            async with codex_plan._open(tool, WAIT) as (client, _):
                said = await client.call("getAuthStatus", {"includeToken": True, "refreshToken": renew})
            break
        except codex_plan.CodexPlanError as e:
            if e.state in ("not_installed", "incompatible"):
                raise NotSignedIn from None
            if last:
                raise Unavailable from None
    grant = said.get("authToken")
    if said.get("authMethod") != "chatgpt" or not isinstance(grant, str) or not grant:
        raise NotSignedIn
    return grant


def _asked(renew: bool) -> str:
    if chatgpt_sign_in.Connection._codex_disabled():
        raise NotSignedIn
    who = sign_in()  # (read first: a change during the ask shows at the next one, and the grant is asked for anew)
    grant = asyncio.run(_ask(renew))
    ends = chatgpt_sign_in._claims(grant).get("exp")
    _kept.update(grant=grant, who=who,
                 until=(float(ends) if isinstance(ends, (int, float)) else time.time() + 600) - EARLY)
    return grant


def token() -> str:
    """The grant of now. It may start Codex and wait for it (WAIT): call it from a thread. One kept here is handed out
    only while Codex is on and nobody else signed in to it (in a terminal, say): then Codex is asked anew."""
    with _one:
        if (_kept["grant"] and time.time() < _kept["until"] and not chatgpt_sign_in.Connection._codex_disabled()
                and _kept.get("who") == sign_in()):
            return _kept["grant"]
        _kept.update(grant="", until=0.0)
        return _asked(False)


def refused(grant: str) -> str | None:
    """A new grant for one OpenAI refused: Codex is asked to renew its sign-in first. None when it has no other one."""
    with _one:
        _kept.update(grant="", until=0.0)
        fresh = _asked(True)
        return fresh if fresh != grant else None


def stand_in(name: str) -> str:
    """A test's stand-in for one of OpenAI's addresses, named in the environment: only one on this Mac counts, so a
    grant never leaves for an address somebody else named."""
    from core.grok_sign_in import _loopback
    url = os.environ.get(name, "")
    return url if url and _loopback(url) else ""


def headers(grant: str) -> dict:
    """How a request to OpenAI carries it: the grant, and our own name (never another program's)."""
    from core.grok_sign_in import UA
    return {"Authorization": f"Bearer {grant}", "User-Agent": UA}


def account(grant: str) -> str:
    """The ChatGPT workspace the grant names, "" when it names none."""
    return chatgpt_sign_in._account_id(chatgpt_sign_in._claims(grant))


def sign_in() -> str:
    """A mark that changes when somebody else signs in to Codex (never the sign-in itself)."""
    who = chatgpt_sign_in.mac_identity() or {}
    return chatgpt_sign_in._who(who.get("email", ""), who.get("account_id", ""))
