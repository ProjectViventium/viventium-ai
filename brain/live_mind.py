"""Her mind as the settings page last set it, also in the middle of a conversation. Before, a mind chosen during a call
was used only after the call had ended and all of her had restarted: he chose another one because each reply took 17 to 24 s,
and went on waiting as long for nine minutes. Now a call and Telegram read her mind from the profile files themselves, as they
read her voice (speech/live.py), and LiveKit swaps it in the running conversation: the next reply is the new mind's.

Only onto a subscription: its sign-in is read by each process at each request, so nothing has to be started or loaded.
A mind on a key (its key is loaded at a start) or on this Mac (its model's server is started then) waits for the
restart as before, and the settings page says so. The restart that follows the call is the same as before too: her other
processes take the choice there.
"""
import asyncio
import json
import logging
import os
import subprocess

from core import offered
from core.live import _stamp as file_stamp, first_conversation
from core.paths import data
from settings import models
from speech import live

log = logging.getLogger("queen")
LAST = tuple(line for provider in models.MINDS for line in (models.mind_line(provider), f"QUEEN_FAST_{provider.upper()}"))
# (which of its models a subscription was left on, and whether you chose its fast replies)
KEYS = ("QUEEN", "QUEEN_MODEL", "QUEEN_EFFORT", "QUEEN_URL", "QUEEN_FALLBACK", "CALL_QUEEN", *LAST)
PLANS = ("claude_plan", "chatgpt_plan", "xai_plan")
RETIRED = 250.0  # s an old mind is kept for what it is still answering, then closed: a step may take 120 s to its first word and 120 behind it


def followed(values: dict) -> bool:
    """Whether a conversation that is already running can go on with this mind. Not where a call has a mind of its own
    (CALL_QUEEN: what is chosen here is then not what answers there). A small Mac too: its size decides only what runs on it."""
    return values.get("QUEEN") in PLANS and bool(values.get("QUEEN_MODEL")) \
        and not values.get("CALL_QUEEN")


def waiting() -> bool:
    """Whether a saved choice still waits for its restart (settings/runtime.apply_when_idle)."""
    return data("logs/settings-pending.json", live.home()).exists()


def read() -> dict | None:
    """Her mind as the profile gives it now, when this conversation can go on with it and it is another than the one it
    runs on; None else, and for files that could not be read whole."""
    try:
        values = live.read(KEYS, whole=True)
    except (OSError, subprocess.SubprocessError):
        return None
    if not values or not followed(values):
        return None
    chosen = {key: values[key] for key in ("QUEEN", "QUEEN_MODEL", "QUEEN_EFFORT", "QUEEN_URL", *LAST)}
    if values["QUEEN_FALLBACK"] in ("", "local"):  # (a paid backup needs its key: left as this process has it)
        chosen["QUEEN_FALLBACK"] = values["QUEEN_FALLBACK"]
    return chosen if any(os.environ.get(key, "") != value for key, value in chosen.items()) else None


def apply(chosen: dict) -> None:
    """This process's mind is this one from now on (what it asks is read from here at each request). An empty backup is kept
    as it is: "none" (a small Mac), where no line at all means this Mac's model (brain/queen._mind_backup_available)."""
    for key, value in chosen.items():
        if value or key == "QUEEN_FALLBACK" and value is not None:
            os.environ[key] = value
        else:
            os.environ.pop(key, None)


def now() -> bool:
    """A conversation that opens while a choice still waits for its restart (another call was on, her Workers were
    busy) starts with that choice, and so does her very first one: setup moves her chat with no restart (settings
    chat_follows). Whether it changed anything."""
    if not (waiting() or first_conversation(claim=False)) or not (chosen := read()):
        return False
    apply(chosen)
    return True


async def swap(queen, session, chosen: dict | None, record, *, switched=False, connection_changed=False) -> None:
    """The conversation goes on with this mind: its next request is asked of it. What the old one is still answering
    ends on the old one."""
    from brain import queen as bq
    provider = chosen["QUEEN"] if chosen else os.environ["QUEEN"]

    def available():
        # Silence from the old model says nothing about the new one they picked.
        if chosen and provider == os.environ.get("QUEEN") and chosen["QUEEN_MODEL"] != os.environ.get("QUEEN_MODEL"):
            account = bq._account(provider)
            if bq.accounts.refusal_for_routing(account, bq.accounts.states()) == "down":
                bq.accounts.retry(account)
        nexts = bq._next_subscriptions(provider)
        if not chosen:
            return nexts
        # Keep the available plans in order, but take their models and thinking level from the incoming profile.
        env = {**os.environ, **chosen}
        effort = chosen["QUEEN_EFFORT"]
        return [(name, row["env"]["QUEEN_MODEL"], effort if effort in row.get("efforts", ()) else row.get("effort", ""))
                for name, *_ in nexts if (row := models.chosen_mind(name, env))]

    nexts = await asyncio.to_thread(available)
    if not chosen:  # A connection can arrive without a change to their chosen mind.
        # Each backup checks its switch before answering. A disconnected plan must lose its call admission.
        names = {name for name, *_ in nexts}
        disconnected = connection_changed and "chatgpt_plan" in bq.NEXT and "chatgpt_plan" not in names
        if not switched and not disconnected and names.issubset(bq.NEXT):
            return
        chosen = {key: os.environ.get(key, "") for key in ("QUEEN", "QUEEN_MODEL", "QUEEN_EFFORT")}
    before = {key: os.environ.get(key) for key in chosen}
    old = session.llm
    ready = bq._READY.set((chosen["QUEEN"], nexts))
    try:
        apply(chosen)
        mind = bq.queen_llm(record=record)
    except BaseException:
        apply(before)
        raise
    finally:
        bq._READY.reset(ready)
    queen.update_options(llm=mind)  # (LiveKit's own swap in the running conversation: the next generation reads it)
    session._llm = mind  # (and what of hers asks the session's mind directly: a hand-off's check, a thought)
    bq.RETIRED.add(old)  # (what still ends on the old one no longer says which mind answers now)
    bq._aside(False)
    bq._HUNG.pop(chosen["QUEEN"], None)  # (the one picked was never asked: what hung was the one before it)
    task = asyncio.ensure_future(_retire(old))
    _RETIRING.add(task)
    task.add_done_callback(_RETIRING.discard)
    await queen.mind_changed(session)
    await queen.update_instructions(await asyncio.to_thread(queen._compose_instructions))  # (her new mind's own lines; it
    # is made ready with them at once, before the next words: Queen.update_instructions)
    record("mind_changed", provider=chosen["QUEEN"], model=chosen["QUEEN_MODEL"], effort=chosen["QUEEN_EFFORT"])


_RETIRING: set[asyncio.Task] = set()


async def _retire(mind) -> None:
    await asyncio.sleep(RETIRED)
    for each in (mind, *(getattr(mind, "_llm_instances", None) or [])):
        try:
            await each.aclose()
        except Exception as error:  # noqa: BLE001 (closed already, or by its own end: nothing of hers waits on it)
            log.debug("an old mind's close: %s", type(error).__name__)


def _stamp(heard: tuple, poll: bool) -> tuple:
    """The same look that follows Settings also takes a first list that missed setup. No extra wait or program call."""
    if poll and data("logs/.models-first", live.home()).exists() and (now := offered.changed()) != heard:
        try:
            from settings import service
            if service.keep_arrived():
                heard = now
        except Exception as error:  # noqa: BLE001 (a bad list must not stop a choice made in Settings)
            log.warning("could not follow the first model list: %s", type(error).__name__)
            heard = now
    from brain.queen import KEY_OF
    from core import accounts, chatgpt_sign_in
    from settings.runtime import own_is_off
    # Accounts writes both the switches and the profile. Ignore voice download progress.
    switches = {plan for plan in PLANS if KEY_OF[plan] in accounts.OWN and own_is_off(KEY_OF[plan])}
    return (live.stamp()[:-1], file_stamp(chatgpt_sign_in.connection.file), file_stamp("settings.json"), switches), heard


async def follow(queen, session, record, every: float = 1.0) -> None:
    """Until cancelled: whenever her mind in the profile's files is another one, this conversation goes on with it. Read
    once at its start too: a choice is written a while before it is marked as waiting (now), while its mind is being
    checked, and a conversation that opened in between kept the old mind to its end."""
    last, heard = None, ()
    lock = asyncio.Lock()

    async def refresh(*, poll=False):
        nonlocal last, heard
        async with lock:
            # Accounts can change between polls, just before the next turn takes its permission.
            stamp, heard = await asyncio.to_thread(_stamp, heard, poll)
            if stamp == last:
                return
            try:
                chosen = await asyncio.to_thread(read)
                own = {os.environ.get("QUEEN"), os.environ.get("CALL_QUEEN")}
                if chosen:
                    await swap(queen, session, chosen, record)
                elif not own.isdisjoint(PLANS):
                    switched = last is not None and not own.isdisjoint(last[-1] ^ stamp[-1])
                    await swap(queen, session, None, record, switched=switched, connection_changed=last is not None and last[1] != stamp[1])
                last = stamp
            except Exception as error:  # noqa: BLE001 (it waits for the restart then, as every choice did before)
                log.warning("the chosen mind could not be used in this conversation: %s", type(error).__name__)
                record("error", source="mind change", error=f"{type(error).__name__}: {str(error)[:160]}")

    queen._refresh_connection = refresh
    try:
        while True:
            await refresh(poll=True)
            await asyncio.sleep(every)
    finally:
        del queen._refresh_connection


def goes_on(pending: dict) -> bool:
    """For the settings page, of a saved change that waits for its restart: whether her conversations use the chosen mind
    already (one they can follow, on the profile she runs on: none named is that one), whatever else was changed with it."""
    try:
        values = live.read(KEYS, whole=True)
        profile = data("logs/profile", live.home()).read_text().strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(values) and (pending.get("profile") or profile) == profile and followed(values)
