"""Admission for one attended ChatGPT plan turn."""
from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from functools import wraps

from core import chatgpt_sign_in as sign_in


class Purpose(StrEnum):
    TURN = "turn"
    FIRST_GREETING = "first_greeting"
    LIVE_GREETING = "live_greeting"
    CHECK_IN = "check_in"
    OWN_JOB = "own_job"
    FIRST_LOOK = "first_look"
    GREETING = "greeting"
    ROUNDS = "rounds"
    HELPERS = "helpers"
    COORDINATOR = "coordinator"
    WORKERS = "workers"


# (and the heartbeat's check-in: her own turn at a moment nobody asked for, which the person allowed the plan to take as
# it takes their own turns, core/routines.beat; and her telling of a job they asked for in their own attended turn,
# own_job; and the first look at a few of their notes, while they sit at setup's window: brain/first_look. Every other
# unattended purpose stays refused.)
ATTENDED = (Purpose.TURN, Purpose.FIRST_GREETING, Purpose.LIVE_GREETING, Purpose.CHECK_IN, Purpose.OWN_JOB, Purpose.FIRST_LOOK)


@dataclass(frozen=True)
class Admission:
    purpose: Purpose
    account: str = ""
    session: str = ""
    revision: str = ""
    denied: str = ""
    transport: str = "direct"
    plan: str = ""  # (the plan type the account was named with: codex_plan._account)


def capture(purpose, *, attended=False):
    """Only the attended entry points (and the check-in the person allowed, and her telling of their own job: own_job)
    can admit work. Helpers borrow the turn."""
    if not attended or purpose not in ATTENDED:
        return Admission(purpose, denied="authorization_required")
    try:
        if plan := sign_in.connection.codex():
            if plan.get("state", "connected") != "connected":
                sign_in.connection.codex_again()  # (signed in again, on a higher plan or another account by now?)
                return Admission(purpose, denied=plan["state"])
            return Admission(purpose, plan["identity"], plan["session"], transport="codex", plan=plan.get("plan", ""))
    except sign_in.SignInError as error:
        return Admission(purpose, denied=sign_in.stop_state(error))
    except (OSError, ValueError):
        return Admission(purpose, denied="unavailable")
    # (the person switched this Mac's Codex to another ChatGPT account she already holds a sign-in for: her chat follows,
    # here, before this admission binds; only a change moves it: chatgpt_sign_in Connection.follow)
    try:
        sign_in.connection.follow(sign_in.mac_identity())
    except (sign_in.SignInError, OSError, ValueError):
        pass
    try:
        account, kept = sign_in.connection._selected(sign_in.connection._read())
        return Admission(purpose, account, kept["session"], kept.get("revision", ""))
    except sign_in.SignInError as error:
        return Admission(purpose, denied=sign_in.stop_state(error))
    except (OSError, ValueError):
        return Admission(purpose, denied="unavailable")


def same_sign_in(account, session, revision) -> bool:
    """Whether the sign-in kept now is this one, on or off: for words it wrote before, which ask nothing more of it."""
    try:
        if plan := sign_in.connection.codex(off_too=True):
            return (plan["identity"], plan["session"]) == (account, session)
        now, kept = sign_in.connection._selected(sign_in.connection._read(), off_too=True)
        return (now, kept["session"], kept.get("revision", "")) == (account, session, revision)
    except (sign_in.SignInError, OSError, ValueError, KeyError):
        return False


def standing(error) -> bool:
    """Whether a mind refused for good what nobody sits at (require: no attended turn), not just this time: a later request goes
    no better. One that a stand-in was asked after may."""
    return getattr(error, "plan_state", "") == "authorization_required" and not getattr(error, "backup_outcome", "")


def require(approval, purposes):
    if (not isinstance(approval, Admission) or not isinstance(approval.purpose, Purpose)
            or approval.purpose not in ATTENDED or approval.purpose not in purposes):
        raise sign_in.NotSignedIn("authorization_required")
    if approval.denied:
        raise sign_in.NotSignedIn(approval.denied)
    try:
        if approval.transport == "codex":
            plan = sign_in.connection.codex()
            if not plan or plan["session"] != approval.session:  # (another person's or a new sign-in is another session)
                raise sign_in.NotSignedIn("stale_session")
            if plan.get("state", "connected") != "connected":
                raise sign_in.NotSignedIn(plan["state"])
            return approval
        account, kept = sign_in.connection._selected(sign_in.connection._read())
    except (OSError, ValueError):
        raise sign_in.NotSignedIn("unavailable") from None
    if (account, kept["session"], kept.get("revision", "")) != (approval.account, approval.session, approval.revision):
        raise sign_in.NotSignedIn("stale_session")
    return approval


def _signed(approval) -> str:
    return hashlib.sha256(json.dumps([approval.account, approval.session, approval.revision]).encode()).hexdigest()[:32]


def asked_under(approval) -> str:
    """What a job raised in a reply to the person's own attended turn keeps of that turn's admission: which sign-in and
    consent it arose under, as a digest, never the ids. "" for any other reply: one with no admission, a refused one, or
    another purpose's (a check-in's, a greeting's)."""
    ok = isinstance(approval, Admission) and approval.purpose == Purpose.TURN and not approval.denied
    return _signed(approval) if ok else ""


def own_job(asked: str):
    """Her telling of a job the person asked for in their own attended turn (asked_under): admitted as their turn is,
    since it arises from their own activity, and only under the sign-in and consent it was asked
    under. Else None: her backup answers it, as any reply without the plan's authority."""
    if not asked:
        return None
    approval = capture(Purpose.OWN_JOB, attended=True)
    return None if approval.denied or _signed(approval) != asked else approval


current = ContextVar("chatgpt_plan_admission", default=None)


@contextmanager
def use(approval):
    mark = current.set(approval)
    try:
        yield
    finally:
        try:
            current.reset(mark)
        except ValueError:
            # (a coroutine closed from another context, after its loop ended: the mark was set in its own context,
            # which goes with it, and the closer's context never had it; nothing there to put back)
            pass


def unattended(run):
    """Background tasks can inherit the caller's context. Clear its admission."""
    @wraps(run)
    async def work(*args, **kwargs):
        with use(None):
            return await run(*args, **kwargs)
    return work
