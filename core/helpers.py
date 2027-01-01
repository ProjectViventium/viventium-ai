"""Her quick helpers: the small questions asked beside the conversation (a one-word check, Deep Memory's judgement,
Feelings' appraisal, a summary of your Life). Not the one you talk to: these never speak.

Where they are asked is the profile's HELPERS, first to last, for every question, a quick check during a call too; the
first that answers is used, and a helper that fails is passed over for a while (a missing deployment or key for ten
minutes, a timeout for one). The requirement for Hybrid, which had kept them on this Mac: every model that is not the
one you talk to runs online, Claude first with OpenAI as its fallback (without that, Hybrid could not go live):

    HELPERS=claude:claude-opus-5-5,openai:gpt-6.1-sol,mac       Hybrid and Cloud: Claude, then OpenAI, then this Mac
    HELPERS=xai_plan:grok-4.7,openai:gpt-6.1-sol                 a Mac under 32 GB, with nothing on this Mac to ask: the
                                                                 subscription her chat runs on goes first (listed)
    (unset)                                                      Local: this Mac (MEMORY_URL, MEMORY_MODEL)

A question's time (`wait`) is shared in that order: each helper gets what is left, less a moment kept for this Mac when
it is the backup still to come, so a slow online helper never leaves the last backup no time at all. Nothing is moved
ahead of his order to be faster: a quick check put this Mac before OpenAI (HELPERS_FAST);
that setting is no longer read. Each answer says which one gave it (`Answer.route`), what failed before it and why
(`tried`), how long each one took (`took`) and the time it had (`budget`).

claude: your Claude sign-ins first, then your Anthropic key, or the model on your Microsoft Foundry resource where there
    is no key. Each Claude sign-in of yours is asked in turn: this Mac's own, then each Claude account you added on the
    Accounts page that is ready and on, in the page's order (none when your Claude plan is off there). One found at its
    limit or needing a log-in rests (core/accounts, across her processes, a Worker's finding of it too): passed over at
    no cost until its rest is over, then asked again. Your key only after them (no paid key while a plan has room), and
    only when you chose it for her mind (chosen), with part of the wait kept for it (KEY_RESERVE) so a sign-in that
    hangs never leaves it no time.
openai: the OpenAI mind's Responses endpoint and key, when you chose that key for her mind or its backup, or your
    explicit helper endpoint; a key saved and chosen for nothing is never asked ("not_chosen").
chatgpt_plan: Light's selected ChatGPT grant, inside an attended turn. With ChatGPT alone nothing else is asked of anyone:
    her feelings after a turn and the summary of a talk wait for another subscription (available() is False).
xai_plan: Light's own Grok sign-in. A quick check asks there the model her chat runs on, so it is no slower than her words.
mac: this Mac's helper server.
"""
import asyncio
import functools
import subprocess
import json
import logging
import os
import re
import tempfile
import threading
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from core import offered
from core.paths import ROOT

log = logging.getLogger("helpers")

SLOW, DOWN = 60.0, 600.0  # seconds a helper is passed over: after a timeout or outage; after a missing key or model
# What is kept for this Mac when it is the backup still to come: warm, it answers a quick check in 0.05 to 0.2 s.
MAC_RESERVE = 0.5
# This Mac's model when it thinks: its maker's card says thinking at temperature 0.6 and top_p 0.95, never greedy, which
# can repeat without end (recorded: Deep Memory's judge at 0 reworded its answer to the end of its room in 4 of 17
# thoughts; at these, 16 of 16 right, none cut, as recorded). Without thinking it stays at 0.
MAC_THINKING = {"temperature": 0.6, "top_p": 0.95}
# Their Anthropic key, asked as its own step after each of their Claude sign-ins (no paid key while a plan has room),
# and the part of a question's wait kept for it while it is still to come: a sign-in that hangs (it starts the Claude
# CLI) never leaves it no time, so a question the key answered before still gets an answer.
KEY = ":key"
KEY_RESERVE = 3.0
_down: dict[str, float] = {}
_refused: dict[str, float] = {}
UNSET = ("no_key", "not_here", "not_chosen")  # nothing to ask there yet: never passed over, only skipped
# A sign-in check (its program's own status) that ran out of time: it says nothing about the sign-in. Never read as no
# key or a sign-out: the account is not passed over or rested, keeps its place in the user's order, and is asked again next.
CHECK_TIMED_OUT = "sign_in_check_timed_out"
# Its program could not be started for that check (missing, not runnable): nothing is known of the sign-in either.
CHECK_NOT_STARTED = "sign_in_program_did_not_start"
# It started and answered, but with no readable sign-in status: nothing is known of the sign-in.
CHECK_UNREADABLE = "sign_in_status_unreadable"
# A single rejected request is no reason to pass over the helper.
REQUEST_REFUSED = ("status_422", "refused")
NOT_ITS_FAULT = (*REQUEST_REFUSED, CHECK_TIMED_OUT, CHECK_NOT_STARTED, CHECK_UNREADABLE)  # (never passed over for these)
_said_fast = False  # (HELPERS_FAST set somewhere: said once in the log that it is not read)
# A helper is passed over only for a real failure: unreachable, a 5xx, a limit, a sign-in or deployment missing, or a
# timeout at its own full time (FULL). A timeout inside any shorter time a caller gave is that caller's, never the helper's.
FULL = 20.0
# Thinking effort, low to high, and the levels each helper takes (a card may ask for one its model has not: it gets the
# nearest, as a Worker does, brain/rounds._effort_on)
LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
EFFORTS = {"claude": ("low", "medium", "high", "xhigh", "max"), "openai": ("none", "low", "medium", "high", "xhigh"),
           "mac": ("none", "low", "medium", "high")}


def nearest(kind: str, effort: str, *, model: str = "") -> str:
    """The level of `effort` this helper takes, or the nearest it has (the lower one on a tie)."""
    from settings import models
    have = kind in ("openai", "chatgpt_plan") and models.mind_levels(kind, model) or EFFORTS.get(kind) or LEVELS
    if effort in have or effort not in LEVELS:
        return effort
    at = LEVELS.index(effort)
    return min(have, key=lambda level: (abs(LEVELS.index(level) - at), LEVELS.index(level)))


@dataclass
class Answer:
    text: str = ""
    route: str = ""  # claude | openai | mac, "" when none answered
    model: str = ""
    account: str = ""  # the Claude account you added that answered (its id); "" for this Mac's own sign-in or a key
    # (route, why it was passed over), in order; a Claude account you added is "claude@<its id>"
    tried: list[tuple[str, str]] = field(default_factory=list)
    took: list[tuple[str, float]] = field(default_factory=list)  # (route, seconds), each one asked, in order
    budget: float = 0.0  # the time the question had, in seconds
    cut: bool = False  # it stopped at its token limit, by the model's own finish reason (its text may end mid-way)
    told: bool = False  # the route that answered gave a finish reason (cut is its word); False: none came


class Said(str):
    """A helper's text with the model's own finish reason: cut, it stopped at its token limit; told, its route gave a
    finish reason at all (a route without one: told False, and its text is the only sign)."""
    cut: bool = False
    told: bool = False


def _said(text: str, cut: bool | None) -> str:
    """cut None: the route gave no finish reason."""
    said = Said(text or "")
    said.cut, said.told = bool(cut), cut is not None
    return said


def _openai_cut(reply) -> bool:
    details = getattr(reply, "incomplete_details", None)
    return getattr(reply, "status", "") == "incomplete" and getattr(details, "reason", "") == "max_output_tokens"


HER_CHATS = {"claude_plan": "claude", "anthropic": "claude", "xai_plan": "xai_plan", "chatgpt_plan": "chatgpt_plan"}  # (QUEEN: its helper)


@functools.lru_cache(maxsize=1)
def _profile_lists() -> frozenset:
    """The HELPERS lines the profiles come with: one that is none of these was written by hand."""
    lines = (line for file in (ROOT / "profiles").glob("*.env") if ".local." not in file.name
             for line in file.read_text().splitlines() if line.startswith("HELPERS="))
    return frozenset(line.partition("=")[2].partition("#")[0].strip().strip("'\"") for line in lines)


def listed(env=None) -> list[tuple[str, str]]:
    """His order (HELPERS) as [(kind, model)], "" for a model it does not name. A profile's own list that names nothing on
    this Mac (one under 32 GB) and not what her chat runs on has that too: her chat's subscription first, a key after the
    subscriptions. Beside ChatGPT, which answers only in the person's own turn, Claude as well, for where it is connected.
    Before, such a Mac with Claude alone had nobody to ask: her feelings stood still and no talk was summed up. A list
    written by hand stays as it is."""
    env = os.environ if env is None else env
    named = [(kind.strip(), model.strip()) for kind, _, model in
             (part.partition(":") for part in (env.get("HELPERS") or "mac").split(",")) if kind.strip()]
    kinds, chat = [kind for kind, _ in named], env.get("QUEEN", "")
    lead = HER_CHATS.get(chat, "")
    if not kinds or not lead or lead in kinds or "mac" in kinds or env["HELPERS"].strip() not in _profile_lists():
        return named
    after_plans = kinds.index("openai") if "openai" in kinds else len(kinds)
    if chat in ("chatgpt_plan", "anthropic") and "claude" not in kinds:
        named.insert(after_plans, ("claude", ""))
    return named if chat == "anthropic" else [(lead, ""), *named]


def routes(fast: bool = False, *, answering: tuple[str, str] | None = None) -> list[tuple[str, str]]:
    """The helpers to ask, in his order (HELPERS): [(kind, model)]. The same for a quick check (fast)."""
    global _said_fast
    if os.environ.get("HELPERS_FAST") and os.environ.get("HELPERS_FAST") != os.environ.get("HELPERS") and not _said_fast:
        _said_fast = True
        log.info("HELPERS_FAST is not read: a quick check follows HELPERS, his order")
    from core import chatgpt_authorization as auth
    from settings import models

    approval = auth.current.get()
    attended = approval is not None and approval.purpose == auth.Purpose.TURN and not approval.denied
    plan = models.first_mind("chatgpt_plan")
    out = []
    for kind, model in listed():
        if kind == "chatgpt_plan" and not attended:
            continue
        default = (os.environ.get("MEMORY_MODEL", "qwen3.6:latest") if kind == "mac" else plan if kind == "chatgpt_plan"
                   else models.first_mind("claude_plan") if kind == "claude" else "")
        out.append((kind, model or default))
    if attended and os.environ.get("QUEEN") == "chatgpt_plan" and all(kind != "chatgpt_plan" for kind, _ in out):
        out.insert(0, ("chatgpt_plan", plan))
    if attended and answering and (helper := HER_CHATS.get(answering[0])):
        # The answering subscription leads a shipped list, but follows a hand-written one.
        if os.environ.get("HELPERS", "").strip() in _profile_lists():
            chosen = HER_CHATS.get(os.environ.get("QUEEN"))
            out = [(helper, answering[1]), *(route for route in out if route[0] not in (helper, chosen))]
        elif all(kind != helper for kind, _ in out):
            out.append((helper, answering[1]))
    return out


def available() -> bool:
    """Whether any helper can be asked here (an online one that is connected, or this Mac's helper server)."""
    return any(_there(kind) for kind, _ in routes())


_looks: dict[str, tuple[float, object]] = {}  # (what a look that starts a program said, and when)


def _once_a_minute(name: str, look):
    """What this look said, asked again after a minute: her clock comes by here at every tick (core/life.core_is_stale)."""
    at, said = _looks.get(name, (None, None))
    if at is None or time.monotonic() - at >= 60:
        at, said = _looks[name] = (time.monotonic(), look())
    return said


def _there(kind: str) -> bool:
    """Whether this helper is connected here, told without asking it: what cannot be told counts as there."""
    if kind == "mac":
        return bool(os.environ.get("MEMORY_URL")) and not mac_coming()
    if kind == "openai":
        return bool(_openai_access()[1]) and chosen("OPENAI_API_KEY")
    if kind == "xai_plan":
        from core import grok_sign_in
        from core.provider_switch import turned_off
        return not turned_off(grok_sign_in.NEEDS) and _once_a_minute(kind, grok_sign_in.presence) is not False
    if kind == "claude" and os.environ.get("QUEEN") != "claude_plan" and _sign_ins() == [""] and not (
            os.environ.get("ANTHROPIC_API_KEY") and chosen("ANTHROPIC_API_KEY")):  # (her chat runs on it: it is there)
        from settings import runtime
        return not runtime.known_out("claude")  # (what setup or Settings last found; a sign-in made there counts at once)
    return True


def mac_coming() -> bool:
    """Whether this Mac's model is still being downloaded beside her (vx model_beside): asked now, it could only refuse."""
    from settings import install
    return install.coming(os.environ.get("MEMORY_MODEL") or "qwen3.6:latest")


def online() -> bool:
    """Whether the first helper is online (the settings page and the docs say where they run)."""
    first = routes()[0][0] if routes() else "mac"
    return first != "mac"


QUICK = ("", "none", "minimal")  # efforts at which a helper answers without thinking first


def _online_wait(kind: str, left: float, later: list[tuple]) -> float:
    if kind in ("claude", "xai_plan", "chatgpt_plan") and _openai_access()[1] and chosen("OPENAI_API_KEY") and any(
            name == "openai" and _down.get(f"{name}:{model}", 0) <= time.monotonic() for name, model, *_ in later):
        return left / 2
    return left


PLAN = "claude-code"  # (their Claude plan on the Accounts page: the route its switch turns off, settings/service.py)


def _turned_off() -> set[str]:
    """The routes he turned off on the Accounts page (accounts_off: "claude-code", "claude-code@<id>"), read at each
    question, as each Worker job reads them (brain/xperfect.turned_off)."""
    from core.state import setting
    off = setting("accounts_off", []) or []
    return {str(t) for t in off} if isinstance(off, list) else set()


def _sign_ins() -> list[str]:
    """His Claude sign-ins a helper asks, in his order: this Mac's own ("") and each account he added (its id), none he
    turned off or removed. With none on, this Mac's own step stays, and says no_key, as before."""
    from core import accounts
    off = _turned_off()
    routes = [t for t in accounts.sign_ins(PLAN) if t not in off]
    return [t.partition("@")[2] for t in routes] or [""]


def first_sign_in(tried: frozenset[str] = frozenset()) -> tuple[str, str]:
    """The Claude sign-in her chat mind on the Claude subscription starts on (brain/fastmind): the first in his order
    that is on (_sign_ins), one resting (core/accounts.resting) only after the others; (id, home) of an account he added,
    ("", "") for this Mac's own."""
    from core import accounts
    sign_ins = _sign_ins()
    awake = [a for a in sign_ins if (route := f"{PLAN}@{a}" if a else PLAN) not in tried and not accounts.resting(route)]
    first = (awake or sign_ins)[0]
    home = next((a["home"] for a in accounts.added("claude") if a["id"] == first), "") if first else ""
    return (first, home) if home else ("", "")


def _uses_sign_ins(kind: str) -> bool:
    return kind == "claude"


OWN_SIGN_IN = ("xai_plan", "chatgpt_plan")  # (helpers on the sign-in her chat has)


def _plan_step(kind: str, account: str | None) -> bool:
    """A step on one of his Claude sign-ins: this Mac's own ("") or an added account (its id); not his key, not Foundry."""
    return _uses_sign_ins(kind) and account is not None and account != KEY


def _steps(order: list[tuple[str, str]], sign_ins: list[str]) -> list[tuple[str, str, str | None]]:
    """Each helper of his order as the steps asked: Claude as his sign-ins first (in his order: _sign_ins), his key after
    them, and Foundry, which has no sign-in of its own, only where there is no key (as before)."""
    steps = []
    for kind, model in order:
        if not _uses_sign_ins(kind):
            steps.append((kind, model, ""))
            continue
        steps.extend((kind, model, account) for account in sign_ins)
        if os.environ.get("ANTHROPIC_API_KEY") and chosen("ANTHROPIC_API_KEY"):
            steps.append((kind, model, KEY))
        elif _foundry_resource() and os.environ.get("OPENAI_API_KEY"):
            steps.append((kind, model, None))
    return steps


def _timed_steps(order, deadline, reserve_mac=False):
    for at, (kind, model, account) in enumerate(order):
        if at == 0 or order[at - 1][:2] != (kind, model):  # (a helper's first step: its own sign-in may not be first)
            now = time.monotonic()
            left = deadline - now
            later = order[at + 1:]
            keep = MAC_RESERVE if reserve_mac and kind != "mac" and os.environ.get("MEMORY_URL") and any(
                name == "mac" and _down.get(f"{name}:{m}", 0) <= now for name, m, _ in later) else 0
            end = now + _online_wait(kind, max(left - keep, min(left, 0.2)), later)
            key = next((f"{n}:{m}{KEY}" for n, m, a in later if n == kind and a == KEY), "")
            signed_end = end - min(KEY_RESERVE, (end - now) / 2) if key and _down.get(key, 0) <= now else end
        yield kind, model, account, signed_end if _plan_step(kind, account) else end


def _step_names(kind, model, account):
    if account is None:
        return f"foundry:{model}", "foundry"
    if account == KEY:
        return f"{kind}:{model}{KEY}", f"{kind}_key"
    if account:
        return f"{kind}:{model}@{account}", f"{kind}@{account}"
    return f"{kind}:{model}", kind


def account_label(account: str) -> str:
    """A Claude account he added, as the Accounts page names it ("Claude 2"), for the record of what answered."""
    from core import accounts
    return next((a.get("label") or "" for a in accounts.added("claude") if a["id"] == account), "") or "an added account"


def _failure(name, kind, error, given):
    short = error.why == "timeout" and given < FULL
    now = time.monotonic()
    previous = _refused.pop(name, 0)
    if not error.shared_rest and kind != "chatgpt_plan" and error.why not in UNSET and not short:
        if error.why == "status_400":
            if previous > now:
                _down[name] = now + SLOW
            else:
                _refused[name] = now + SLOW
        elif error.why not in NOT_ITS_FAULT:
            _down[name] = now + (DOWN if error.lasting else SLOW)
    return "timeout_short_budget" if short else error.why


def ask(messages: list[dict], *, max_tokens: int, wait: float, json_out: bool = False, fast: bool = False,
        think: bool = False, effort: str = "", only: list[tuple[str, str]] | None = None,
        answering: tuple[str, str] | None = None) -> Answer:
    """One answer from the first helper that gives one, asked in his order. messages: OpenAI-style [{role, content}],
    system first. think: it thinks before it answers (a summary of your Life must be true; a one-word check must be
    quick). fast: a quick check during a call.
    effort: the exact thinking effort a card chose (low … max, or none), given to every helper as its own setting
    (Claude's effort, OpenAI's reasoning effort, this Mac's reasoning effort); unset, each helper's usual level.
    only: these of his helpers, in his order (unset: all of them). The Subconscious asks the online ones here and this
    Mac's itself, where its part waits for her and stops when she speaks (brain/rounds.py)."""
    if effort:
        think = effort not in QUICK
    answer = Answer(budget=wait)
    deadline = time.monotonic() + wait
    from core import accounts
    chain = routes(fast, answering=answering) if answering else routes(fast)
    if only is not None:
        chain = [route for route in chain if route in only]
    if fast and not think and not effort and os.environ.get("QUEEN") == "xai_plan" and (hers := os.environ.get("QUEEN_MODEL")):
        chain = [(kind, hers if kind == "xai_plan" else model) for kind, model in chain]
    sign_ins = accounts.during_question(_sign_ins, default=[""]) if any(_uses_sign_ins(k) for k, _ in chain) else [""]
    order = _steps(chain, sign_ins)
    for kind, model, account, end in _timed_steps(order, deadline, reserve_mac=True):
        name, said = _step_names(kind, model, account)
        left = deadline - time.monotonic()
        if left <= 0.05:
            answer.tried.append((said, "out_of_time"))
            break
        if time.monotonic() >= end:
            answer.tried.append((said, "out_of_time"))
            continue
        if _down.get(name, 0) > time.monotonic() or (_plan_step(kind, account) and accounts.during_question(
                accounts.resting, f"{PLAN}@{account}" if account else PLAN, default=False)):
            answer.tried.append((said, "passed_over"))
            continue
        given = end - time.monotonic()
        if given <= 0:
            answer.tried.append((said, "out_of_time"))
            continue
        began = time.monotonic()
        try:
            ask_one = {"claude": _claude, "openai": _openai, "mac": _mac, "xai_plan": _grok_sync,
                       "chatgpt_plan": _chatgpt_sync}[kind]
            text = ask_one(model, messages, max_tokens, given, json_out, think, fast,
                           **({"effort": nearest(kind, effort)} if effort else {}),
                           **({"account": account} if account != "" else {}))
        except KeyError:
            answer.tried.append((said, "unknown_helper"))
            continue
        except Unavailable as e:
            if e.why not in UNSET:
                answer.took.append((said, round(time.monotonic() - began, 3)))
            answer.tried.append((said, _failure(name, kind, e, given)))
            log.debug("helper %s passed over: %s", name, e.why)
            continue
        _refused.pop(name, None)
        answer.took.append((said, round(time.monotonic() - began, 3)))
        if text.strip():
            answer.text, answer.route, answer.model, answer.account = text.strip(), kind, model, (account if account != KEY else "") or ""
            answer.cut, answer.told = bool(getattr(text, "cut", False)), bool(getattr(text, "told", False))
            return answer
        answer.tried.append((said, "empty"))
    return answer


def json_object(text: str):
    """The first JSON object in a helper's answer (a model may wrap it in a code fence), or None."""
    found = re.search(r"\{.*\}", text or "", re.S)
    if not found:
        return None
    try:
        return json.loads(found.group(0))
    except ValueError:
        return None


async def ask_async(messages: list[dict], *, max_tokens: int, wait: float, json_out: bool = False,
                    think: bool = False, effort: str = "", only: list[tuple[str, str]] | None = None,
                    plans: bool = False) -> Answer:
    """Cancellable online helpers for background parts. The same order, health and receipts as ask(). plans: only those on
    a sign-in, never a key they pay for nor an endpoint of their own (a thought moved here from a Worker's plan)."""
    answer = Answer(budget=wait)
    deadline = time.monotonic() + wait
    if effort:
        think = effort not in QUICK
    from core import accounts
    chain = [r for r in routes() if r[0] != "mac" and (only is None or r in only)]
    sign_ins = (await accounts.during_question_async(_sign_ins, default=[""])
                if any(_uses_sign_ins(k) for k, _ in chain) else [""])
    order = _steps(chain, sign_ins)
    if plans:
        order = [step for step in order if step[0] in OWN_SIGN_IN or _plan_step(step[0], step[2])]
    for kind, model, account, end in _timed_steps(order, deadline):
        name, said = _step_names(kind, model, account)
        left = deadline - time.monotonic()
        if left <= 0.05:
            answer.tried.append((said, "out_of_time"))
            break
        if time.monotonic() >= end:
            answer.tried.append((said, "out_of_time"))
            continue
        if _down.get(name, 0) > time.monotonic() or (_plan_step(kind, account) and await accounts.during_question_async(
                accounts.resting, f"{PLAN}@{account}" if account else PLAN, default=False)):
            answer.tried.append((said, "passed_over"))
            continue
        began = time.monotonic()
        given = end - began
        if given <= 0:
            answer.tried.append((said, "out_of_time"))
            continue
        try:
            found_effort = nearest(kind, effort) if effort else ""
            if kind == "chatgpt_plan":
                text = await _chatgpt(model, messages, max_tokens, given, json_out, think, found_effort)
            else:
                text = await _online_async(kind, model, messages, max_tokens, given, json_out, think, found_effort,
                                           **({"account": account} if account != "" else {}))
        except Unavailable as e:
            if e.why not in UNSET:
                answer.took.append((said, round(time.monotonic() - began, 3)))
            answer.tried.append((said, _failure(name, kind, e, given)))
            continue
        _refused.pop(name, None)
        answer.took.append((said, round(time.monotonic() - began, 3)))
        if text.strip():
            answer.text, answer.route, answer.model, answer.account = text.strip(), kind, model, (account if account != KEY else "") or ""
            answer.cut, answer.told = bool(getattr(text, "cut", False)), bool(getattr(text, "told", False))
            return answer
        answer.tried.append((said, "empty"))
    return answer


async def _online_async(kind, model, messages, max_tokens, wait, json_out, think, effort, account=""):
    """Native SDK async clients: cancellation closes the in-flight request and its client."""
    if kind == "xai_plan":
        return await _grok(model, messages, max_tokens, wait, json_out, think, effort)
    if kind == "claude":
        if account is None:
            resource, wait = await _foundry_without_login(wait)
            import anthropic
            client = anthropic.AsyncAnthropicFoundry(resource=resource, api_key=os.environ["OPENAI_API_KEY"],
                                                     max_retries=0, timeout=wait)
        elif account == KEY:
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise Unavailable("no_key")
            import anthropic
            client = anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"], max_retries=0, timeout=wait)
        else:
            return await _claude_plan(model, messages, max_tokens, wait, json_out, think, effort, account)
        try:
            async with client:
                reply = await client.messages.create(**_claude_request(model, messages, max_tokens, json_out, think, effort))
        except anthropic.APIError as e:
            raise _unavailable(e) from None
        if reply.stop_reason == "refusal":
            raise Unavailable("refused")
        return _said("".join(block.text for block in reply.content if block.type == "text"), reply.stop_reason == "max_tokens")
    if kind != "openai":
        raise Unavailable("unknown_helper")
    url, key = _openai_access()
    if not key:
        raise Unavailable("no_key", lasting=True)
    if not chosen("OPENAI_API_KEY"):
        raise Unavailable("not_chosen")
    if os.environ.get("SMALL_MAC_TIER"):
        from brain.queen import _off_now
        if await _off_now("OPENAI_API_KEY"):
            raise Unavailable("no_key")
    import openai
    try:
        async with openai.AsyncOpenAI(base_url=url, api_key=key, max_retries=0, timeout=wait) as client:
            reply = await client.responses.create(**_openai_request(model, messages, max_tokens, json_out, think, effort))
    except openai.APIError as e:
        raise _unavailable(e) from None
    return _said(reply.output_text, _openai_cut(reply))


def _chatgpt_sync(model, messages, max_tokens, wait, json_out, think, _fast, effort=""):
    return asyncio.run(_chatgpt(model, messages, max_tokens, wait, json_out, think, effort))


async def _chatgpt(model, messages, max_tokens, wait, json_out, think, effort, purpose="helpers"):
    """purpose: whose admission this ask goes under: their turn's (a helper), or one of its own (brain/first_look)."""
    from core import chatgpt_authorization as auth, chatgpt_responses
    from livekit.agents import APIError

    values = _openai_request(model, messages, max_tokens, json_out, think, effort)
    try:
        async with asyncio.timeout(wait), chatgpt_responses.client(purpose=auth.Purpose(purpose)) as client:
            stream = await client.responses.create(**values, timeout=wait)
            async with stream:
                parts = [event.delta async for event in stream if event.type == "response.output_text.delta"]
        text = "".join(parts)
        if json_out:
            try:
                valid = isinstance(json.loads(text), dict)
            except ValueError:
                valid = False
            if not valid:
                raise Unavailable("invalid_json")
        return text
    except (APIError, TimeoutError) as error:
        if state := getattr(error, "plan_state", None):
            raise Unavailable("rate_limited" if state == "limited" else state) from None
        raise _unavailable(error) from None


def _grok_sync(model, messages, max_tokens, wait, json_out, think, _fast, effort="") -> str:
    return asyncio.run(_grok(model, messages, max_tokens, wait, json_out, think, effort))


async def _grok(model, messages, max_tokens, wait, json_out, think, effort="", tells=True) -> str:
    """Her Grok subscription as a helper: the provider's own SDK, never her whole mind (brain/queen). Her Feelings react in
    a program of their own, a new one for each message, and what is loaded there she waits for: all of her mind took
    seconds, and on a small, busy Mac most of the question's whole wait, so a slow answer was given up and asked again.
    As her mind on it (brain/queen._GrokPlan): the sign-in's current token for each request, never sent on to another
    address; a refused one asked once more with a fresh one; turned off, nothing is sent; how it was found is kept on
    her account; and nothing said of a failure but its class. Its server answers 403 for words it will not read too: with
    tells False no refusal of a request is kept on her account here (brain/first_look, which asks older models too; her
    mind's own next request finds it)."""
    import httpx2
    import openai
    from core import accounts, grok_sign_in as sign_in
    from core.provider_switch import turned_off
    sign_in.redacting()  # (no log record of this process carries her tokens)
    messages = [*messages, *([{"role": "system", "content": "Reply with one JSON object and nothing else."}] if json_out else [])]
    values = {"model": model, "input": [{"role": m["role"], "content": m["content"]} for m in messages], "store": False,
              "max_output_tokens": max_tokens + (8000 if think else 1000), "stream": True,
              "reasoning": {"effort": "low" if effort in QUICK else effort or "low"}}

    async def nothing_if_off() -> None:
        off = await asyncio.to_thread(turned_off, sign_in.NEEDS, timeout=wait, late=None)
        if off is None:  # (nothing is sent, and it is late: never a sign-in that is gone)
            raise Unavailable("timeout")
        if off:
            raise Unavailable("auth", lasting=True)

    async def current() -> str:
        await nothing_if_off()
        try:
            token = await asyncio.to_thread(sign_in.token)
        except sign_in.NotSignedIn:
            _grok_found(401)
            raise Unavailable("auth", lasting=True) from None
        except sign_in.Unavailable:
            _grok_found(-1)
            raise Unavailable("unreachable") from None
        await nothing_if_off()  # (turned off while it waited for its token)
        return token

    async def ask(token: str) -> str:
        words, cut = [], None  # (None: no finish came, so whether it is whole is not known)
        async with openai.AsyncOpenAI(
                api_key=token, base_url=sign_in.api_url(), max_retries=0, default_headers={"User-Agent": sign_in.UA},
                http_client=httpx2.AsyncClient(timeout=wait, follow_redirects=False)) as client, \
                await client.responses.create(**values) as stream:
            async for event in stream:
                if event.type == "response.output_text.delta":
                    words.append(event.delta)
                elif event.type in ("response.completed", "response.incomplete"):
                    cut = _openai_cut(event.response)  # (cut at its allowance: an answer, never her account's outage)
                elif event.type in ("response.failed", "error"):
                    code = str(getattr(event, "code", None) or "")
                    raise openai.APIStatusError("stream", response=httpx2.Response(int(code), request=httpx2.Request(
                        "POST", sign_in.api_url())), body=None) if code.isdigit() and 400 <= int(code) < 600 \
                        else ValueError("its answer failed")
        return _said("".join(words), cut)

    try:
        async with asyncio.timeout(wait):
            token = await current()
            try:
                text = await ask(token)
            except openai.APIStatusError as error:
                if accounts.status_meant(error.status_code, error) not in (401, 403):
                    raise
                try:
                    fresh = await asyncio.to_thread(sign_in.refused, token)
                except sign_in.NotSignedIn:  # (it ended for good: a sign-in is needed, never "refused")
                    _grok_found(401)
                    raise Unavailable("auth", lasting=True) from None
                except sign_in.Unavailable:
                    fresh = None
                if fresh is None:
                    raise
                await nothing_if_off()
                text = await ask(fresh)
    except Unavailable:
        raise
    except (openai.APITimeoutError, TimeoutError) as error:
        raise _unavailable(error) from None
    except openai.APIStatusError as error:
        status = accounts.status_meant(error.status_code, error)
        if tells:
            _grok_found(status)
        raise _unavailable(error, status_code=status) from None
    except Exception:  # noqa: BLE001 (it broke off, could not be read, or this Mac failed: the next helper is asked)
        if tells:
            _grok_found(-1)
        raise Unavailable("unreachable") from None
    _grok_found(None)
    return text


def _grok_found(status: int | None) -> None:
    """How her Grok account was found (None: it answered), kept behind the answer, as her mind keeps it."""
    from core import accounts, grok_sign_in as sign_in
    if sign_in._checking["on"]:
        return
    seen = time.time()

    def keep() -> None:
        try:
            if status is not None:
                accounts.down(sign_in.NEEDS, accounts.failure_of(status, subscription=True), seen=seen)
            elif accounts.states().get(accounts.route(sign_in.NEEDS), {}).get("state"):
                accounts.up(sign_in.NEEDS, seen=seen)
        except Exception:  # noqa: BLE001 (the page's; never an answer's)
            log.debug("her Grok account's state was not kept", exc_info=True)
    threading.Thread(target=keep, name="grok-found", daemon=True).start()


def _unavailable(error=None, *, status_code=None) -> "Unavailable":
    status, name = status_code or getattr(error, "status_code", None), type(error).__name__
    why = ("not_deployed" if status == 404 else "auth" if status in (401, 403) else "rate_limited" if status == 429 else
           "timeout" if "Timeout" in name else "unreachable" if "Connection" in name else f"status_{status}")
    return Unavailable(why, lasting=status in (400, 401, 402, 403, 404))


class Unavailable(Exception):
    def __init__(self, why: str, lasting: bool = False):
        super().__init__(why)
        self.why, self.lasting = why, lasting
        self.shared_rest = False


def _split(messages: list[dict], json_out: bool) -> tuple[str, list[dict]]:
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    if json_out:
        system += "\n\nReply with one JSON object and nothing else."
    rest = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] in ("user", "assistant")]
    if not rest or rest[0]["role"] != "user":
        rest.insert(0, {"role": "user", "content": "(begin)"})
    return system, rest


def claude_effort(think: bool, effort: str) -> str:
    return (effort or "medium") if think else "low"


def _claude_budget(model, max_tokens, think) -> int:
    return max(8, max_tokens) + (16000 if think else 400 if offered.always_thinks(model) else 0)


def _claude_request(model, messages, max_tokens, json_out, think, effort) -> dict:
    system, rest = _split(messages, json_out)
    request = {"model": model, "max_tokens": _claude_budget(model, max_tokens, think), "system": system, "messages": rest}
    if offered.always_thinks(model):  # Use low effort and leave room for its reply.
        request["output_config"] = {"effort": claude_effort(think, effort)}
    elif not think:
        request["thinking"] = {"type": "disabled"}
    elif effort not in QUICK:
        request["output_config"] = {"effort": effort}
    return request


async def _claude_process(args: list[str], env: dict, folder: str, prompt: str = "") -> tuple[int, dict]:
    """The Claude CLI started and read in a thread: asyncio's own subprocess transport starts a process on the event
    loop, and on a busy Mac one start of this CLI held a call's loop for 166 ms. Cancelled (its wait ran out), it is
    killed and reaped, as before."""
    proc = await asyncio.to_thread(subprocess.Popen, args, env=env, cwd=folder, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        raw, _ = await asyncio.to_thread(proc.communicate, prompt.encode())
    finally:
        if proc.poll() is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await asyncio.to_thread(proc.wait)
    try:
        result = json.loads(raw)
    except ValueError:
        result = {}
    return proc.returncode, result if isinstance(result, dict) else {}


SIGNED_IN_FOR, SIGNED_OUT_FOR = 600.0, 60.0  # (how long a Claude Code sign-in check holds: found in; found out)
_signed_in: dict = {"tool": "", "ok": False, "at": -1e9}  # (this Mac's own sign-in)
PLAN_ALONE = ["--setting-sources", ""]  # (the CLI without their own settings, as her chat runs it: brain/fastmind.command)
_signed_in_added: dict[str, dict] = {}  # (each added Claude account, by its id: the same check, its own)


async def _claude_signed_in(tool: str, env: dict, folder: str, account: str = "") -> bool:
    """Whether the Claude Code sign-in is there, checked once for a while in this process (SIGNED_IN_FOR), never before
    each question: each check was a cold process of its own beside the question's. Found signed out, it is checked
    again sooner (SIGNED_OUT_FOR), so a sign-in made meanwhile is used within a minute; a question it refuses for its
    sign-in (401, 403) checks again at the next."""
    now = time.monotonic()
    known = _signed_in_added.setdefault(account, {"tool": "", "ok": False, "at": -1e9}) if account else _signed_in
    fresh_for = SIGNED_IN_FOR if known["ok"] else 0 if account else SIGNED_OUT_FOR
    if known["tool"] == tool and now - known["at"] < fresh_for:
        return known["ok"]
    code, auth = await _claude_process([tool, "auth", "status", "--json"], env, folder)
    alone = not account and auth.get("loggedIn") is True and auth.get("authMethod") != "claude.ai"
    if alone:  # (settings of theirs name a key or another provider for their own use of it: her chat reads none of them)
        _, auth = await _claude_process([tool, *PLAN_ALONE, "auth", "status", "--json"], env, folder)
    if type(auth.get("loggedIn")) is not bool:  # (nothing readable: not a sign-out, and not kept as one)
        raise Unavailable(CHECK_UNREADABLE)
    if account and (code or (auth["loggedIn"] and auth.get("authMethod") != "claude.ai")):
        raise Unavailable("no_key")
    ok = bool(auth.get("loggedIn")) and auth.get("authMethod") == "claude.ai"
    from core import facts
    known.update(tool=tool, ok=ok, at=now, alone=alone, plan=facts.plan_of(auth))
    return ok


# A Claude sign-in that cannot answer, as core/accounts keeps it for a Worker's route (its rest: accounts.RESTS)
FOUND = {"rate_limited": "provider_rate_limited", "unauthorized": "provider_unauthorized", "forbidden": "provider_forbidden"}


def account_env(home: str) -> dict:
    """What a fresh terminal would have (this Mac's own HOME, so macOS finds his login keychain), with the Claude account
    he added selected as xPerfect selects it for a Worker on this host: its config folder and its own Keychain item's
    folder (provider_accounts.runtime_environment; a host Worker's binding, mission_provider_accounts)."""
    from settings.store import clean_env
    folder = str(Path(home) / "claude")
    return {**clean_env(), "CLAUDE_CONFIG_DIR": folder, "CLAUDE_SECURESTORAGE_CONFIG_DIR": folder}


async def _claude_plan(model, messages, max_tokens, wait, json_out, think, effort, account: str = "") -> str:
    """One of his Claude Code sign-ins through its own CLI, with no tools or saved session: this Mac's own (account ""),
    or a Claude account he added. What it was found (at its limit, needing a log-in, answering) is kept as a Worker's
    route is (core/accounts), so her next process passes it over, or takes it back, without asking it."""
    from core import accounts
    route = f"{PLAN}@{account}" if account else PLAN
    started = time.time()
    try:
        text = await _claude_signed(model, messages, max_tokens, wait, json_out, think, effort, account)
    except Unavailable as error:
        if failure := FOUND.get(error.why) or ("provider_auth_missing" if error.why == "signed_out" else ""):
            await accounts.during_question_async(accounts.down, route, failure, seen=started)
            error.shared_rest = True
        if error.why == "signed_out":
            error.why = "no_key"
        elif error.why in ("unauthorized", "forbidden"):
            error.why = "auth"
        raise
    if text.strip():
        await accounts.during_question_async(accounts.up, route, seen=time.time())
    return text


async def _claude_check(model, effort, account, home, prompt, allowed, end):
    """Use chat's own process and handshake. Its single turn cannot fall back to another sign-in."""
    from brain import fastmind
    mind = fastmind.ClaudePlan(model=model, effort=effort)
    chat = mind._alone("", retry=(account, home))
    result = {"_windows": []}
    try:
        async with asyncio.timeout_at(end):
            await chat.ready(end)
            if not allowed():
                raise Unavailable("no_key")
            await chat.send(fastmind._frame([{"type": "text", "text": prompt}]))
            while (event := await chat.events.get()) is not None:
                kind = event.get("type")
                if kind == "system" and event.get("subtype") == "init":
                    result["_init"] = event
                elif kind == "rate_limit_event":
                    result["_windows"].append(event.get("rate_limit_info"))
                elif kind == "assistant" and (event.get("error") or event.get("api_error_status")):
                    result["_assistant"] = event
                elif kind == "result":
                    return 0, {**result, **event}
            return 1, result
    finally:
        chat.stop()
        await mind.aclose()


async def _claude_print(tool, env, end, model, messages, max_tokens, json_out, think, effort, account):
    env.update(DISABLE_NONESSENTIAL_MODEL_CALLS="1", CLAUDE_CODE_DISABLE_TERMINAL_TITLE="1",
               CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(_claude_budget(model, max_tokens, think)))
    if not think and not offered.always_thinks(model):
        env["MAX_THINKING_TOKENS"] = "0"
    system, rest = _split(messages, json_out)
    prompt = rest[0]["content"] if len(rest) == 1 else json.dumps(rest, ensure_ascii=False)
    checking_status = True
    try:
        async with asyncio.timeout_at(end):
            with tempfile.TemporaryDirectory(prefix="vx-claude-") as folder:
                if not await _claude_signed_in(tool, env, folder, account):
                    # (an added account that is signed out rests; this Mac's own, as before, is looked at again soon)
                    raise Unavailable("signed_out" if account else "no_key")
                checking_status = False
                args = [tool, *(PLAN_ALONE if not account and _signed_in.get("alone") else []),
                        "--print", "--model", model, "--effort", claude_effort(think, effort),
                        "--output-format", "json",
                        "--max-turns", "1", "--no-session-persistence", "--safe-mode",
                        "--tools", "", "--strict-mcp-config", "--no-chrome", "--permission-mode", "dontAsk"]
                if system:
                    path = Path(folder) / "system.txt"
                    path.write_text(system)
                    args.extend(["--system-prompt-file", str(path)])
                return await _claude_process(args, env, folder, prompt)
    except TimeoutError:
        raise Unavailable(CHECK_TIMED_OUT if checking_status else "timeout") from None
    except OSError:
        raise Unavailable(CHECK_NOT_STARTED if checking_status else "unreachable") from None


async def _claude_signed(model, messages, max_tokens, wait, json_out, think, effort, account, *, allowed=None) -> str:
    from settings.install import tool_path
    from settings.store import clean_env
    from core import accounts, facts

    setup = allowed is not None
    if not (tool := tool_path("claude")):
        raise Unavailable("no_key")
    if setup:  # Load these before the time starts: on a slow new Mac the first load alone can take longer.
        from brain import fastmind  # noqa: F401
    end = asyncio.get_running_loop().time() + wait
    try:
        off = await asyncio.wait_for(asyncio.to_thread(_turned_off), wait)
    except TimeoutError:
        raise Unavailable("timeout") from None
    if (f"{PLAN}@{account}" if account else PLAN) in off:  # (each sign-in its own: this Mac's own off or removed,
        raise Unavailable("no_key")  # an added account is still checked, as on the Worker routes)
    home = ""
    if account:
        added = await accounts.during_question_async(accounts.added, "claude", default=[])
        home = next((a["home"] for a in added if a["id"] == account), "")
        if not home:
            raise Unavailable("no_key")
    if setup:
        if not allowed():
            return ""
        code, result = await _claude_check(model, effort, account, home, messages[0]["content"], allowed, end)
    else:
        env = account_env(home) if home else clean_env()
        code, result = await _claude_print(tool, env, end, model, messages, max_tokens, json_out, think, effort, account)
    owner = "added" if account else "own"
    windows = result.get("_windows") or ()
    failed = code or result.get("is_error") or result.get("_assistant")
    # A late refusal is still history. Only a sign-in still in use can update its current limits.
    position = facts.position(PLAN, account) if windows or failed else None
    current = position is not None and (allowed is None or allowed())
    if current:
        for window in windows:
            facts.window("claude_plan", window, owner, position=position)
    if failed:
        assistant = result.get("_assistant") or {}
        init = result.get("_init") or {}
        body, native = facts.response(assistant, result)
        auth = _signed_in_added.get(account, {}) if account else _signed_in
        version = init.get("claude_code_version") or result.get("claude_code_version")
        elapsed = round((asyncio.get_running_loop().time() - end + wait) * 1000)
        if setup and not version and current:
            from core import native_models
            with suppress(OSError, ValueError):
                version = await asyncio.to_thread(native_models.version, tool, 1)
        plan = facts.plan_of(init) or auth.get("plan")
        detail = accounts.refusal(body, code=assistant.get("error") or result.get("error"), version=version, plan=plan)
        facts.fact("refusal", _sent=messages, who="claude_plan", account=owner, position=position,
                   step="setup" if setup else "job", actual=facts.model(init.get("model")), thinking=facts.choice(init.get("effort"), facts.EFFORT),
                   model=facts.model(model), effort=facts.choice(effort if setup else claude_effort(think, effort), facts.EFFORT),
                   source=facts.program(tool), ms=elapsed, **detail, **native)
        status = native["http"]
        if status in (401, 403):  # (refused for its sign-in: checked again at the next question)
            (_signed_in_added.get(account, {}) if account else _signed_in)["at"] = -1e9
        if status == 401:
            error = Unavailable("unauthorized", lasting=True)
        elif status == 403:
            error = Unavailable("forbidden", lasting=True)
        else:
            error = _unavailable(status_code=status) if status is not None else Unavailable("unreachable")
        error.report_reason = accounts.advice_reason(detail, native)
        raise error
    if result.get("stop_reason") == "refusal":
        raise Unavailable("refused")
    text = result.get("result")
    if setup and "modelUsage" not in result and isinstance(text, str) and text.strip():
        raise Unavailable("unconfirmed")  # The program answered but did not identify the model.
    if set(result.get("modelUsage") or {}) != {model}:
        raise Unavailable("not_deployed", lasting=True)
    return _said(text if isinstance(text, str) else "", result.get("stop_reason") == "max_tokens")


def _claude(model: str, messages: list[dict], max_tokens: int, wait: float, json_out: bool, think: bool,
            fast: bool = False, effort: str = "", account: str | None = "") -> str:
    """Claude through one of your Claude Code sign-ins (account "": this Mac's own; an id: one you added), your own key
    (account KEY), or your Microsoft Foundry resource (account None)."""
    if account is None:
        resource, wait = asyncio.run(_foundry_without_login(wait))
        import anthropic
        client = anthropic.AnthropicFoundry(resource=resource, api_key=os.environ["OPENAI_API_KEY"], max_retries=0,
                                            timeout=wait)
    elif account == KEY:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise Unavailable("no_key")
        import anthropic
        client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"], max_retries=0, timeout=wait)
    else:
        return asyncio.run(_claude_plan(model, messages, max_tokens, wait, json_out, think, effort, account))
    try:
        reply = client.messages.create(**_claude_request(model, messages, max_tokens, json_out, think, effort))
    except anthropic.NotFoundError:
        raise Unavailable("not_deployed", lasting=True) from None
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise Unavailable("auth", lasting=True) from None
    except anthropic.RateLimitError:
        raise Unavailable("rate_limited") from None
    except anthropic.APITimeoutError:
        raise Unavailable("timeout") from None
    except anthropic.APIConnectionError:
        raise Unavailable("unreachable") from None
    except anthropic.APIStatusError as e:
        raise Unavailable(f"status_{e.status_code}", lasting=e.status_code == 400) from None
    if reply.stop_reason == "refusal":
        raise Unavailable("refused")
    return _said("".join(block.text for block in reply.content if block.type == "text"), reply.stop_reason == "max_tokens")


async def _foundry_without_login(wait: float) -> tuple[str, float]:
    from settings.install import tool_path
    from settings.store import clean_env

    end = time.monotonic() + wait
    if tool := tool_path("claude"):
        try:
            async with asyncio.timeout(wait):
                with tempfile.TemporaryDirectory(prefix="vx-claude-") as folder:
                    if await _claude_signed_in(tool, clean_env(), folder):
                        raise Unavailable("no_key")
        except Unavailable as error:  # (an unreadable status is no sign-in found here, as before)
            if error.why != CHECK_UNREADABLE:
                raise
        except TimeoutError:
            raise Unavailable("timeout") from None
        except OSError:
            raise Unavailable("unreachable") from None
    left = end - time.monotonic()
    if left <= 0:
        raise Unavailable("timeout")
    return _foundry_resource(), left


def _foundry_resource() -> str:
    """The Microsoft Foundry resource her online mind uses (QUEEN_URL on an Azure host), "" when there is none."""
    host = urlsplit(os.environ.get("QUEEN_URL", "")).hostname or ""
    if os.environ.get("QUEEN") == "openai" and host.endswith((".azure.com", ".azure.us")):
        return host.split(".")[0]
    return ""


CHOSEN = {"ANTHROPIC_API_KEY": "anthropic", "OPENAI_API_KEY": "openai"}  # (a key, and her mind that runs on it)


def chosen(key: str) -> bool:
    """Whether he chose this paid key for her, so a helper may ask it: her mind runs on it (QUEEN), or, for OpenAI, her
    mind's declared backup does (QUEEN_FALLBACK=openai) or her helpers' own endpoint or key item names it. A key saved
    and chosen for nothing is never asked by a helper: his plans' quota first, then this Mac, and no call he did not
    choose is paid for ("not_chosen", never passed over)."""
    own = os.environ.get("HELPERS_OPENAI_URL") or os.environ.get("HELPERS_OPENAI_API_KEY_ITEM")
    if key == "OPENAI_API_KEY" and (own or os.environ.get("QUEEN_FALLBACK") == "openai"):
        return True
    return bool(CHOSEN.get(key)) and os.environ.get("QUEEN") == CHOSEN[key]


def _openai_access() -> tuple[str | None, str]:
    url = os.environ.get("HELPERS_OPENAI_URL")
    if not url and os.environ.get("QUEEN") == "openai":
        url = os.environ.get("QUEEN_URL")
    elif not url and os.environ.get("QUEEN_FALLBACK") == "openai":
        url = os.environ.get("QUEEN_FALLBACK_URL")
    key_name = "HELPERS_OPENAI_API_KEY" if os.environ.get("HELPERS_OPENAI_API_KEY_ITEM") else "OPENAI_API_KEY"
    return url or None, os.environ.get(key_name, "")


def openai_effort(model: str, think: bool, effort: str) -> str:
    requested = effort or ("medium" if think else os.environ.get("HELPERS_OPENAI_EFFORT", "low"))
    return nearest("openai", requested, model=model)


def _openai_request(model, messages, max_tokens, json_out, think, effort) -> dict:
    return {"model": model, "input": messages, "store": False,
            "max_output_tokens": max_tokens + (8000 if think else 400),
            "reasoning": {"effort": openai_effort(model, think, effort)},
            **({"text": {"format": {"type": "json_object"}}} if json_out else {})}


def _openai(model: str, messages: list[dict], max_tokens: int, wait: float, json_out: bool, think: bool,
            fast: bool = False, effort: str = "") -> str:
    """The OpenAI mind's Responses route, with the card's reasoning effort."""
    url, key = _openai_access()
    if not key:
        raise Unavailable("no_key", lasting=True)
    if not chosen("OPENAI_API_KEY"):
        raise Unavailable("not_chosen")
    if os.environ.get("SMALL_MAC_TIER"):
        from brain.queen import _turned_off
        if _turned_off("OPENAI_API_KEY"):
            raise Unavailable("no_key")
    import openai
    try:
        with openai.OpenAI(base_url=url, api_key=key, max_retries=0, timeout=wait) as client:
            reply = client.responses.create(**_openai_request(model, messages, max_tokens, json_out, think, effort))
    except openai.APIError as e:
        raise _unavailable(e) from None
    return _said(reply.output_text, _openai_cut(reply))


def _mac(model: str, messages: list[dict], max_tokens: int, wait: float, json_out: bool, think: bool,
         fast: bool = False, effort: str = "") -> str:
    """This Mac's helper server (MEMORY_URL), as before: no thinking, the same model the questions were measured on.
    How long the model then stays loaded is that server's own rule (vx, ten idle minutes), so the next quick check of a
    call finds it warm, and its memory (about 22 GB) comes back to this Mac afterwards. No request says otherwise: one
    "for good" would outlive its call."""
    if not os.environ.get("MEMORY_URL"):
        raise Unavailable("not_here", lasting=True)
    import openai
    try:
        with openai.OpenAI(base_url=os.environ["MEMORY_URL"], api_key="local", max_retries=0, timeout=wait) as client:
            thinking = think or (effort or "none") != "none"
            reply = client.chat.completions.create(
                model=model, messages=messages, max_tokens=max_tokens + (8000 if think else 0),
                **(MAC_THINKING if thinking else {"temperature": 0}),
                extra_body={"reasoning_effort": effort or ("high" if think else "none")},
                **({"response_format": {"type": "json_object"}} if json_out else {}))
    except openai.APITimeoutError:
        raise Unavailable("timeout") from None
    except openai.APIConnectionError:
        raise Unavailable("unreachable") from None
    except openai.APIStatusError as e:
        raise Unavailable(f"status_{e.status_code}") from None
    finish = reply.choices[0].finish_reason if reply.choices else None
    return _said(reply.choices[0].message.content or "", None if finish is None else finish == "length") if reply.choices else ""
