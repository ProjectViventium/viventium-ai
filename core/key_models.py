"""The follower of an OpenAI model that has ended, for a person's own key.

Her voice and her hearing with that key each name one model (core/realtime_voice.py, speech/factory.py), and OpenAI ends
models. The day one is gone, OpenAI's own list for the key (GET /v1/models; it is closed to a plan's sign-in) is asked, and
the next version of the same model is used from then on: this Mac remembers it. Without a list, or without a next version in
it, the refusal stands and is said as any other.

Behind both stands the model asked before them, as long as OpenAI offers it (BEFORE): where the newer one is not to be had
with this key, or does not answer as it should, the earlier one does the same sentence at once and stays until this program
starts again. The person is told nothing: they hear her, or are heard, as before. An answer about the key itself (KEYS_OWN) is
never tried again with another model.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

from livekit.agents import APIError, APIStatusError, APITimeoutError

from core.state import STATE_ROOT

KEPT = STATE_ROOT / "core" / "key-models.json"  # {the model that ended: its follower}
LIST = 6.0  # s their list may take
AGAIN = 600.0  # s until a list that gave nothing is asked for again
BEFORE = {"gpt-realtime-2.1-mini": "gpt-4o-mini-tts",  # {the model named now: the one before it, whose end OpenAI has set}
          "gpt-transcribe": "gpt-4o-mini-transcribe"}
KEYS_OWN = (401, 402, 429)  # refused, empty, at its limit. (A 403 may be about the model alone: the earlier one is asked.)
WAIT = 8.0  # s, and as long as the recording is, until the earlier model hears it
log = logging.getLogger("viventium.key_models")
_asked: dict[str, float] = {}
_earlier: set[str] = set()  # the models named now whose earlier one does the work since this program started


def now(model: str) -> str:
    """The model to ask in place of this one, itself as long as it has not ended here."""
    try:
        kept = json.loads(KEPT.read_text())
        seen = {model}
        while (after := kept.get(model)) and after not in seen:
            model = after
            seen.add(after)
    except (OSError, ValueError, AttributeError):
        pass
    return model


def parts(model: str) -> tuple[str, tuple[int, ...], bool]:
    """A model's kind (its name without version and date), its version, and whether it has a date: gpt-realtime-2.1-mini and
    gpt-realtime-3-mini are one kind; gpt-live-transcribe is another one than gpt-transcribe."""
    plain = re.sub(r"-\d{4}-\d\d-\d\d$", "", model)
    version = re.search(r"-(\d+(?:\.\d+)*)(?=-|$)", plain)
    return (plain.replace(version[0], "", 1) if version else plain,
            tuple(int(n) for n in version[1].split(".")) if version else (), plain != model)


def newest(gone: str, listed: list[str]) -> str:
    """Of the names OpenAI lists, the highest version of this kind above the one that ended (never an older one), a name
    without a date before a dated one; "" without one. A follower of another kind is for a new version of the app."""
    kind, version, _ = parts(gone)
    above = [name for name in listed if parts(name)[0] == kind and parts(name)[1] > version]
    return max(above, key=lambda name: (parts(name)[1], not parts(name)[2]), default="")


def ended(e: Exception) -> bool:
    """Whether OpenAI's answer says that the model named is not there."""
    body = getattr(e, "body", None)
    return getattr(e, "status_code", 0) == 404 or isinstance(body, dict) and body.get("code") == "model_not_found"


async def follower(gone: str) -> str:
    """The model that takes the place of one that has ended, kept for the next start; "" without one."""
    import openai
    if time.monotonic() - _asked.get(gone, -AGAIN) < AGAIN:
        return ""
    try:
        async with openai.AsyncOpenAI(max_retries=0, timeout=LIST) as client:
            found = newest(gone, [m.id async for m in client.models.list()])
    except openai.OpenAIError as e:
        log.warning("OpenAI's list of models did not come: %s", type(e).__name__)
        _asked[gone] = time.monotonic()
        return ""
    log.warning("%s has ended: %s", gone, f"{found} takes its place" if found else "no next version is offered")
    if not found:
        _asked[gone] = time.monotonic()
    else:
        try:
            kept = json.loads(KEPT.read_text()) if KEPT.is_file() else {}
            KEPT.parent.mkdir(parents=True, exist_ok=True)
            fresh = KEPT.with_name(f"{KEPT.name}.{os.getpid()}")
            fresh.write_text(json.dumps({**kept, gone: found}))
            os.replace(fresh, KEPT)
        except (OSError, ValueError, TypeError) as e:
            log.warning("the follower could not be kept: %s", type(e).__name__)
    return found


def of_the_key(e: Exception) -> bool:
    return getattr(e, "status_code", 0) in KEYS_OWN


def earlier(name: str) -> str:
    """The model before `name`, where it does its work since this program started; else ""."""
    return BEFORE[name] if name in _earlier else ""


def stay(name: str, e: Exception) -> None:
    """The earlier model did what `name` did not: it goes on until this program starts again."""
    _earlier.add(name)
    log.warning("%s does not answer with this key (%s %s): %s does its work", name, type(e).__name__,
                getattr(e, "status_code", ""), BEFORE[name])


def let_go(name: str) -> None:
    _earlier.discard(name)


async def heard(name: str, by, seconds: float):
    """A recording of so many seconds, heard by(model, limit) with the model that stands for `name`, or the one before it."""
    if name in _earlier:
        try:
            return await by(BEFORE[name], None)
        except APIError as e:
            if of_the_key(e):
                raise
            let_go(name)
            if not ended(e):
                raise
    model = now(name)
    try:
        try:
            return await by(model, WAIT + seconds)
        except APIStatusError as e:
            if not ended(e) or not (after := await follower(model)):
                raise
            return await by(after, WAIT + seconds)
    except APIError as e:
        if of_the_key(e) or not isinstance(e, (APIStatusError, APITimeoutError)):  # (or OpenAI is not there at all)
            raise
        try:
            words = await by(BEFORE[name], None)
        except APIError as no:
            raise (no if of_the_key(no) or getattr(no, "status_code", 0) == 403 else e) from None
        stay(name, e)
        return words
