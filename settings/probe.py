"""Can her mind be reached? One word asked of the chosen online model, the way a call asks it.

    python -m settings.probe          her mind as a call builds it, its declared backup with it. A key that exists can
                                      still be refused, belong to another endpoint, or lack the model: said in one plain
                                      line. Exit 0 when it answers.
    python -m settings.probe answer   ./vx up and ./vx ready (vx mind_answers): her chosen online mind alone, never its
                                      backup (vx asks that one itself), bounded in time (VX_MIND_WAIT seconds). Exit 0 when
                                      a word came back; else NOT_THERE (3) when its provider has no such model there (a
                                      setup that can never work: not_there), 1 for anything else, then what happened on one
                                      line, by structure ("refused STATUS": its provider's own 4xx; "silent": no answer in
                                      time, the only one that may pass by asking again; "failed [STATUS]": a server error,
                                      no connection, or an answer with no word in it) and the same in plain words on the
                                      next (no gender, no path: the app shows it). A refusal that another account ends has
                                      a third: the one sentence her page and her channels say of it (accounts.plans_out).

    python -m settings.probe next     the same for their other subscriptions, one after the other, where her chosen one and
                                      her backup do not answer: 0 when one gave a word; else 1, with "connected" on the
                                      first line when their ChatGPT plan is signed in (it is asked by her words alone), and
                                      that sentence on the next, for all that refused (VX_FIRST: what her chosen one said).

What is only for now (a key or a subscription refused, a limit, a server error, no answer in time) is her declared
backup's to answer, at a start and in ./vx ready alike; only NOT_THERE is never covered by a backup (vx mind_answers).
Either way an answer is a word: a stream that ends with none (usage only, or nothing) is not one."""
import asyncio
import contextlib
import os
import select
import stat
import sys
import time

from core import accounts
from core.accounts import codes

WORD = "Say OK."
NAMES = {"ollama": "Ollama", "openai": "OpenAI", "anthropic": "Anthropic", "xai": "SpaceXSI", "xai_plan": "Grok", "chatgpt_plan": "ChatGPT",
         "claude_plan": "Claude"}
# What a provider's refusal is, in plain words, by its own HTTP status (never its wording); another 4xx is "refused it".
REFUSED = {401: "{p} refused its key", 403: "{p} does not let its key use this model", 404: "{p} does not have this model",
           429: "{p}'s limit is reached"}
# The same for a mind on your subscription, signed in by Light itself (QUEEN=xai_plan): it has no key
SIGNED_IN = {"xai_plan", "chatgpt_plan", "claude_plan"}  # (and your Claude subscription, on Claude Code's own sign-in)
REFUSED_PLAN = {**REFUSED, 401: "{p} needs you to sign in again (Settings, Accounts)", 402: "{p}'s limit is reached",
                403: "{p} does not let your subscription be used here"}
# A setup that can never work: the provider answered that it has no such model there (not deployed on that endpoint, or
# not offered to that account). Exit code of `answer`, and of ./vx ready, so the settings page can say so.
NOT_THERE = 3
THERE_NOT = "{p} does not have the model {m}"  # (its plain words: the model as configured, never the provider's words)
# Statuses that are only for now, whatever else the answer says: a key or a subscription refused (401, 403), a payment
# or plan limit (402), no answer in time (408), a conflict (409), a limit (429). Her backup answers meanwhile.
FOR_NOW = frozenset({401, 402, 403, 408, 409, 429})
# Providers' own error codes for "no such model or deployment" (OpenAI, Azure OpenAI, Anthropic), matched whole: they
# make another client error (400, 422) a setup that can never work, as HTTP 404 is by itself.
NO_SUCH_MODEL = frozenset({"model_not_found", "DeploymentNotFound", "not_found_error"})


class Unanswered(Exception):
    """Her mind's stream ended with no word in it."""


async def ask(llm=None, wait: float | None = None) -> None:
    from brain.queen import queen_llm
    from livekit.agents import APIConnectOptions
    from livekit.agents.llm import ChatContext
    chat = ChatContext.empty()
    chat.add_message(role="user", content=WORD)
    # (one attempt, in the time it is given: its own retries would only stretch a refusal past it)
    stream = (llm or queen_llm()).chat(chat_ctx=chat, **({"conn_options": APIConnectOptions(max_retry=0, timeout=wait)} if wait else {}))
    try:
        async for chunk in stream:
            if str(getattr(getattr(chunk, "delta", None), "content", None) or "").strip():
                return
    finally:
        await stream.aclose()
    raise Unanswered


def why(error: Exception, provider: str = "") -> str:
    code = getattr(error, "status_code", None)
    words = ({401: "a sign-in is needed again", 402: "the limit is reached", 403: "the subscription may not be used here"}
             if provider in SIGNED_IN else {401: "the key was refused", 403: "the key may not use this model"})
    return {**words, 404: "the model was not found there", 429: "the limit is reached"}.get(code) or ("no answer in time" if isinstance(error, asyncio.TimeoutError) else
                                                         "no word in its answer" if isinstance(error, Unanswered) else
                                                         f"{type(error).__name__}{f' {code}' if code else ''}")


def not_there(error: Exception) -> bool:
    """Whether the provider answered that it has no such model there: a setup that can never work (NOT_THERE). Decided
    by its HTTP status (404) or its own error code (NO_SUCH_MODEL) on another client error; a status in FOR_NOW is
    never this, whatever its code says (a refused key or a limit is her backup's to answer)."""
    from livekit.agents import APIStatusError
    if not isinstance(error, APIStatusError) or getattr(error, "turned_off", False):
        return False
    code = error.status_code
    if not 400 <= code < 500 or code in FOR_NOW:
        return False
    return code == 404 or bool(codes(error.body) & NO_SUCH_MODEL)


def happened(error: Exception, provider: str) -> tuple[str, str]:
    """What happened to an online mind that gave no word, and its plain words, by the error's type and its provider's
    own HTTP status: no answer in time ("silent": it may pass by asking again), a refusal (4xx), else failed (a server
    error, no connection, or an answer with no word)."""
    from livekit.agents import APIStatusError, APITimeoutError
    name = NAMES.get(provider, provider)
    if isinstance(error, (APITimeoutError, asyncio.TimeoutError)):  # (first: a timeout is also a connection error)
        return "silent", f"{name} is not answering"
    code = error.status_code if isinstance(error, APIStatusError) else -1
    if getattr(error, "turned_off", False):  # (you turned it off, and no backup is declared: brain/queen._TurnedOff)
        return f"refused {code}", f"{name}: your subscription is turned off for Chat (Settings, Accounts)"
    if 400 <= code < 500:
        return f"refused {code}", (REFUSED_PLAN if provider in SIGNED_IN else REFUSED).get(code, "{p} refused it").format(p=name)
    if isinstance(error, Unanswered):
        return "failed", f"{name} gave no answer"
    if code >= 500:
        return f"failed {code}", f"{name} answered with an error"
    return "failed", f"{name} could not be reached"


def refused_as(provider: str, happened: str) -> str:
    """Why a plan refused, as core/accounts.out_or says it, from the line `answer` prints first ("refused 402"); "" for a key,
    or for a refusal that says nothing of the plan itself (no such model there)."""
    what, _, status = happened.partition(" ")
    failure = accounts.failure_of(int(status), subscription=True) if what == "refused" and status.isdigit() else ""
    return accounts.out_or(failure) if failure and provider in SIGNED_IN else ""


def tell(provider: str, happened: str, words: str, *, off=False) -> None:
    """What `answer` prints: what happened, its plain words, and for a refusal the whole sentence a person reads."""
    print(happened)
    print(words.removesuffix("."))  # vx finishes the sentence after any news of the backup
    if off and provider in accounts.PLAN_NAMES:
        print(accounts.plan_off(provider))
    elif why := refused_as(provider, happened):
        end = 0
        if why == "limited":
            from brain.queen import reset_end
            end = reset_end(provider)
        print(accounts.plans_out({provider: why}, end, dated=True))  # (kept in logs/mind-answer until she answers)
    elif provider in SIGNED_IN and os.environ.get("SMALL_MAC_TIER") and happened.startswith(("refused", "failed")):
        print(f"{NAMES[provider]} did not answer. Try again in Settings, Accounts.")
    elif off or happened in ("refused 401", "refused 402", "refused 403"):  # (a key's own: another one helps. No such model
        print(f"{words.rstrip('.')}: {accounts.CONNECT}")  # there, or a key asked too fast: no other account helps)


async def first_word(wait: float) -> bool:
    """One word of their ChatGPT plan while they sit at setup's window, as every other plan is asked there."""
    from brain import greeting
    from core import chatgpt_authorization as auth
    approval = greeting.first_admission()
    auth.require(approval, (auth.Purpose.FIRST_GREETING,))
    with auth.use(approval):
        await asyncio.wait_for(ask(greeting._online_mind(), wait), wait + 2)
    return True


def answer(*, attended=False) -> int:
    from core import chatgpt_sign_in, grok_sign_in, relationship
    from settings import minds
    grok_sign_in.checking()  # (a check: it never forces a refresh for a refusal, and never signs her out)
    provider, wait = os.environ.get("QUEEN", "ollama"), float(os.environ.get("VX_MIND_WAIT") or 25)
    if provider == "chatgpt_plan":
        status = chatgpt_sign_in.connection.status() if minds.on(chatgpt_sign_in.NEEDS, os.environ) else {"state": "off"}
        state = status["state"]
        if state == "connected":
            # A talk that has already begun has no first line to write: one word, in its own time, shows that it answers.
            talk = relationship.LOG.exists() and relationship.LOG.stat().st_size
            end = "" if talk else os.environ.get("VX_FIRST_DEADLINE")
            models = status.get("models")
            model = os.environ.get("QUEEN_MODEL")
            if models is not None and model not in models and not chatgpt_sign_in.connection.instead_of(model):
                state = "model_unavailable"
            elif not attended or not live_setup():
                print("connected")
                return 2
            elif end and time.time() >= float(end):
                state = "timeout"
            else:
                from brain import greeting
                try:
                    with contextlib.redirect_stdout(sys.stderr):  # (its own lines are for the log: vx reads what happened first)
                        written = asyncio.run(first_word(wait) if talk else greeting.write_first(attended=live_setup))
                    if written:
                        return 0
                    if not live_setup():
                        print("connected")
                        return 2
                    state = "timeout" if end and time.time() >= float(end) else "stream_ended"
                except Exception as error:
                    state = getattr(error, "plan_state", "unavailable")
        status_code = {"limited": 429, "refused": 403, "model_unavailable": 404, "unavailable": 503,
                       "refresh_unavailable": 503, "stream_ended": 503, "timeout": 504}.get(state, 401)
        tell(provider, f"{'failed' if status_code >= 500 else 'refused'} {status_code}",
             chatgpt_sign_in.STOP_WORDS.get(state, chatgpt_sign_in.STOP_WORDS["unavailable"]), off=state == "off")
        return 1  # (a subscription that does not offer the model is its backup's to answer, as any refusal of a plan)
    from brain import fastmind, greeting
    try:
        mind = greeting._online_mind()
        handoff = fastmind.handoff_wait(wait) if provider == fastmind.PROVIDER else 0
        from core import facts
        token = facts.step.set("setup")
        try:
            with contextlib.nullcontext() if attended else accounts.background_write():
                asyncio.run(asyncio.wait_for(ask(mind, wait), wait + handoff + 2))
        finally:
            facts.step.reset(token)
    except Exception as e:  # noqa: BLE001 (any failure is the answer: decided by its type and status, never its words)
        there = not_there(e)
        print(f"her mind did not answer: {type(e).__name__} {getattr(e, 'status_code', '')}{' (no such model there)' if there else ''}"
              .rstrip(), file=sys.stderr)
        kind, words = happened(e, provider)
        if there:
            words = THERE_NOT.format(p=NAMES.get(provider, provider), m=os.environ.get("QUEEN_MODEL", ""))
        tell(provider, kind, words, off=getattr(e, "turned_off", False))
        return NOT_THERE if there else 1
    return 0


def next_answers() -> int:
    """Whether one of their other subscriptions answers, in the order her chat goes on with them."""
    import io
    from brain import fastmind
    from brain.queen import KEY_OF, _next_subscriptions, first_reset
    from core.provider_switch import turned_off
    from core.state import logs
    connected, chosen = False, os.environ.get("QUEEN", "")
    need = KEY_OF.get(chosen, "")
    # (turned off in Settings, it refused nothing)
    found = {} if turned_off(need, marker=logs() / f"{need}.off") else {chosen: refused_as(chosen, os.environ.get("VX_FIRST", ""))}
    for name, model, effort in _next_subscriptions(chosen):
        os.environ.update(QUEEN=name, QUEEN_MODEL=model, QUEEN_EFFORT=effort or "", QUEEN_URL="")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            # Only an open setup window can ask for the first reply, even on the next plan.
            greeting = (name == "chatgpt_plan" and live_setup() and (logs() / ".first-conversation-pending").is_file()
                        and not (logs() / ".first-ready").exists())
            code = answer(attended=True) if greeting else answer()
        if code == 0:
            return 0
        connected, happened = connected or code == 2, said.getvalue().partition("\n")[0]
        why = refused_as(name, happened)
        if name == fastmind.PROVIDER and why in ("", "sign_in") and fastmind.nobodys():
            continue  # (nobody signed in to it: none of theirs)
        # (one that only failed just now may answer at the next try: the limit's end beside it is no time to wait for)
        found[name] = why or ("down" if happened.startswith(("silent", "failed")) else "")
    print("connected" if connected else "refused")
    print(accounts.plans_out(found, first_reset(found), dated=True))
    return 1


def live_setup() -> bool:
    """The AppKit setup window holds open the writing end of this start's input pipe."""
    if os.environ.get("VX_SETUP_WINDOW") != "1" or not os.environ.get("VX_FROM_APP") or os.environ.get("VX_KEEPING"):
        return False
    try:
        return stat.S_ISFIFO(os.fstat(0).st_mode) and not select.select([0], [], [], 0)[0]
    except OSError:
        return False


def connection_reason() -> str:
    """Check the current connection without asking a model or refreshing the grant."""
    from core import chatgpt_sign_in as sign_in
    from core.provider_switch import turned_off
    from core.state import logs

    try:
        state = ("off" if turned_off(sign_in.NEEDS, marker=logs() / f"{sign_in.NEEDS}.off")
                 else sign_in.connection.status()["state"])
    except (OSError, ValueError, sign_in.SignInError):
        state = "unavailable"
    return "" if state == "connected" else sign_in.STOP_WORDS.get(state, sign_in.STOP_WORDS["unavailable"])


if __name__ == "__main__":
    if sys.argv[1:] == ["connection"]:
        print(connection_reason())
        sys.exit(0)
    from core import later
    later.stands_back()  # (before LiveKit, which loads it at its top: a person waits for this answer, and it unpacks no sound)
    if sys.argv[1:] == ["next"]:
        sys.exit(next_answers())
    if sys.argv[1:] in (["answer"], ["greeting"]) or os.environ.get("QUEEN") == "chatgpt_plan":
        sys.exit(answer(attended=sys.argv[1:] == ["greeting"]))
    from core import grok_sign_in
    grok_sign_in.checking()
    provider = os.environ.get("QUEEN", "ollama")
    try:
        asyncio.run(asyncio.wait_for(ask(), 25))
    except Exception as e:  # noqa: BLE001 (any failure is the answer)
        print(f"Her mind could not be reached on {NAMES.get(provider, provider)} ({why(e, provider)}).")
        sys.exit(1)
