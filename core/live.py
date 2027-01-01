"""The menu bar reads and changes open conversations here.

Typed state only, never words of his:
- each room's own status (state/core/conversations/<room>.json), written by her agent in that room: its ears (his
  microphone on), whether that microphone is on this Mac (here: his page on this Mac, or her voice in the menu bar,
  call/mac_voice.py; not his phone) and whose it is (whose: "page", "voice" or "phone", typed by the token route; none
  while nobody is followed yet), whether she is talking in it (call: her hearing and voice on; at most a few rooms
  at once, take_call) and how she is on it (Talk, Quiet, Listen), refreshed every 20 s while the room is open and
  removed when that room ends. A page closed removes only its own; a stale one (an agent gone without a word) reads as
  no conversation. A status without `here` (written before it existed) reads as here: a dot when unsure.
- the call mode and how she is shown are her settings (state/settings.json): every open room follows them, and a call
  mode chosen there is the next call's too.
- an ask for her ears is not a setting but one ask (state/core/asks/ears.json, with an id), for one page: on, the open
  conversation the person last acted in (opened, or their microphone turned on or off there), or, with none open, the
  first page to open after it (the menu bar opened it); off, the latest one whose microphone is on here; or one room
  named (her voice in the menu bar, asking the page it joins to turn its own microphone off first). Exactly one room's agent claims it (under a lock), and then it is gone: never acted on twice,
  never replayed on a reconnect or a page opened later, and dropped once it is too old.

Her agent tells the page on the room's own text stream (topic "viv.live"): the page turns its microphone on or off (her
agent then follows the microphone, as always), shows the mode, or looks again at how she is shown, or at what the line
under the message box says of the mind chosen (an account met its limit or was refused, or answers again).
"""
import asyncio
import contextlib
import fcntl
import hashlib
import json
import os
import time
import uuid
from typing import Literal, get_args

from core import accounts, state

ROOMS = state.STATE_ROOT / "core" / "conversations"
ASKS = state.STATE_ROOT / "core" / "asks"
EARS = ASKS / "ears.json"
CONTROL = ASKS / "control.json"
Control = Literal["ears", "wing", "listen", "place:local", "place:hybrid", "place:cloud",
                  "place:small-8", "place:small-16", "place:small-24", "page", "telegram", "life", "settings", "quit"]
FRESH = 60  # s: a conversation not refreshed for this long is gone (her agent refreshes it every 20 s)
VOICE_WAIT = 4.0  # s: a call waits this long at most for her voice in the menu bar to let go of its place (take_call)
EARS_WAIT = 300  # s: an ask for her ears is claimed this soon or never (a start from rest included: the menu bar's Ears
# starts her when she rests, and her page opens once she is ready)


def _room_file(room: str):
    return ROOMS / (hashlib.sha256(room.encode()).hexdigest()[:16] + ".json")  # (a room's name never becomes a path)


_ENDED: set[str] = set()  # (the rooms whose agents, in this process, have ended: nothing of theirs is written again)


def this_mac(said: dict) -> bool:
    """Whether a status's microphone is on this Mac: absent (written before `here` existed) reads as yes."""
    return said.get("here", True) is not False


def _kept(room: str) -> dict:  # (under _locked: this room's own status as written, or {})
    try:
        said = json.loads(_room_file(room).read_text())
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) and said.get("room") == room else {}


def _apart_file(room: str):  # (never *.json: no reader takes it for an open conversation)
    return _room_file(room).with_suffix(".apart")


def _coming_file(room: str):
    return _room_file(room).with_suffix(".coming")


COMING = "coming"  # (what the mark of a room she is on her way to says; it goes along when the page route renames it: never_opened)


def _put(file, says: str) -> None:
    """A room's file, whole or not at all: written beside it, then put in its place, so nobody who looks at any moment finds
    it empty or half written."""
    fresh = file.with_name(f"{file.name}.{os.getpid()}.tmp")  # (never *.json: no reader takes it for a room)
    with state.closed_file(fresh) as f:
        f.write(says)
    os.replace(fresh, file)


def _write(room: str, ears: bool, mode: str, call: bool, here: bool = True,
           whose: str | None = None, speaking: bool = False) -> None:  # (under _locked, by write and take_call)
    """Its own room's status, with its agent's process, so a room whose agent died frees its place at once (_alive)."""
    if room in _ENDED:
        return
    state.closed_dir(ROOMS)
    now, kept = round(time.time(), 3), _kept(room)
    # When the person last acted here: the room opening, or their microphone turned on or off in it. A refresh, or a
    # mode every open room follows from her settings, rewrites the status but is no act (the menu bar's Ears: ask_ears).
    acted = kept.get("acted", kept.get("t", now)) if kept and bool(kept.get("ears")) == bool(ears) else now
    _put(_room_file(room), json.dumps({"room": room, "ears": bool(ears), "call": bool(call), "here": bool(here), "whose": whose,
                                       "mode": mode, "speaking": bool(speaking),
                                       "pid": os.getpid(), "t": now, "acted": acted}))
    _apart_file(room).unlink(missing_ok=True)
    _coming_file(room).unlink(missing_ok=True)


def write(room: str, ears: bool, mode: str, call: bool | None = None, here: bool | None = None,
          whose: str | None = None, speaking: bool = False) -> None:
    """Her agent: its own room's conversation as it is now (never again once its room ended: gone). Whether it holds a
    call's place changes only when `call` says so (her agent's decision, or take_call's grant); a status written
    without it keeps the place as it is, so it never gives back a place just given nor claims one never given. `here`
    and `whose` the same: kept as written when not said. `speaking`: she speaks at this moment (an update of ours waits)."""
    with _locked():
        kept = _kept(room) if call is None or here is None or whose is None else {}
        if call is None:
            call = bool(kept.get("call"))
        if here is None:
            here = this_mac(kept)
        if whose is None:
            whose = kept.get("whose")
        _write(room, ears, mode, call, here, whose, speaking)


def take_call(room: str, mode: str, most: int, here: bool | None = None, whose: str | None = None) -> bool:
    """Her agent, as his microphone turns a call on in `room`: whether she may talk there now, with at most `most` rooms
    talking at once on this Mac (call/agent.py MOST_CALLS); yes marks it so, under the same lock as every room's status
    and the menu bar's asks, so two microphones turned on at the same moment never both make the one too many. A room
    that stopped talking, or ended, frees its place (write, gone); one whose agent died, at once (_alive); one whose
    status cannot be read while it is fresh counts as talking (never a place taken from a call that is on). Her voice
    in the menu bar holding a place in another room (`whose`: voice) lets go first: it ends once his microphone is on
    in another conversation (call/mac_voice.py), and this waits for its place, so the two do not hear him at once. Up
    to VOICE_WAIT, then as before: her agent's job there may keep the place a while after its microphone has gone, and
    a program stuck in that room is ended whole by the menu bar app well before then (tools/menubar/main.swift
    lookAtVoice); only with that app itself gone can a stuck one still be heard beside this call. Her voice in the
    menu bar itself is given no place while another room holds one: that call began while it joined, his newer choice,
    and it ends at its own look (call/mac_voice.py newer_elsewhere). It waits with the lock let go: her voice's own room
    writes its place back."""
    until = time.monotonic() + VOICE_WAIT
    while True:
        with _locked():
            if room in _ENDED:
                return False
            talking, voice = _talking(room)
            if whose == "voice" and talking:  # (her voice in the menu bar is never given a place beside another call:
                return False  # begun while it joined, that call is the latest user choice, and it ends at its own look)
            if not voice or time.monotonic() >= until:
                if talking >= most:
                    return False
                kept = _kept(room)
                _write(room, True, mode, call=True, here=this_mac(kept) if here is None else here,
                       whose=kept.get("whose") if whose is None else whose)
                return True
        time.sleep(0.1)


def _talking(room: str) -> tuple[int, bool]:  # (under _locked, by take_call)
    """The other rooms holding a call's place now, and whether her voice in the menu bar is one of them."""
    mine = _room_file(room)
    talking, voice = 0, False
    for file in ROOMS.glob("*.json") if ROOMS.is_dir() else []:
        if file == mine:
            continue
        try:
            if time.time() - file.stat().st_mtime > FRESH:
                continue
        except OSError:
            continue  # (gone meanwhile)
        try:
            said = json.loads(file.read_text())
            on = bool(said.get("call")) and _alive(said)
            talking += on
            voice = voice or (on and said.get("whose") == "voice")
        except (OSError, ValueError, AttributeError):
            talking += 1
    return talking, voice


def _alive(said: dict) -> bool:
    """Whether the agent that wrote this room's status is still running (an older status names none)."""
    pid = said.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # (another user's, or not ours to ask: still there)
    return True


def touch(room: str) -> None:
    """Her agent, every 20 s while its room is open: still open."""
    with contextlib.suppress(OSError):
        if room not in _ENDED and (file := _room_file(room)).exists():
            file.touch()


def gone(room: str) -> None:
    """Her agent, when its room ends: its own status only, and none written for it again (a microphone change still on
    its way then would make it again, holding a call's place)."""
    with _locked():
        _ENDED.add(room)
        _set_apart(room)


def coming(room: str | None) -> None:
    """Her worker: she said yes to that room and is on her way there, which on a busy Mac has taken half a minute. Its page
    then waits for her instead of asking for another room (call/ui/app/api/token/ready.ts hers). None: her worker has just
    started, and nobody is on the way."""
    with contextlib.suppress(OSError):
        if room is not None:
            _apart_file(room).unlink(missing_ok=True)  # (that room, made again by its page's own line: she starts anew)
            return _put(_coming_file(room), COMING)
        for old in ROOMS.glob("*.coming"):
            old.unlink(missing_ok=True)


def not_coming(room: str) -> None:
    """Her worker: her start in that room has failed. Its page need not wait for it."""
    with contextlib.suppress(OSError):
        _coming_file(room).unlink(missing_ok=True)


def apart(room: str) -> None:
    """Her agent, when his page dropped off and she waits in the room for a return: no conversation is open meanwhile
    (the menu bar, a call's place, her load: left_alone). Written again when he is back (write)."""
    with contextlib.suppress(OSError), _locked():
        if room not in _ENDED:
            _set_apart(room)


def _set_apart(room: str) -> None:  # (under _locked, by apart and gone)
    _room_file(room).unlink(missing_ok=True)
    _coming_file(room).unlink(missing_ok=True)
    with contextlib.suppress(OSError):  # (only her count: the place is hers again once her process there has ended)
        for old in ROOMS.glob("*.apart"):
            if time.time() - old.stat().st_mtime > 3600:
                old.unlink(missing_ok=True)
        if not _apart_file(room).exists():  # (its time is since when)
            _put(_apart_file(room), "{}")


def left_alone(room: str) -> float | None:
    """Since when nobody of his is in that room (she waits there for a return, or is closing it), or None."""
    try:
        return _apart_file(room).stat().st_mtime
    except OSError:
        return None


def never_opened(room: str) -> bool:
    """Whether his page left that room while she was still on her way to it: the page route gave its place back, by renaming
    her mark (coming; call/ui/app/api/token/ready.ts free), which still says so. An empty one says nothing."""
    try:
        return _apart_file(room).read_text() == COMING
    except OSError:
        return False


def conversations() -> list[dict]:
    """The open conversations, latest change first ({"room", "ears", "mode", "t"})."""
    found = []
    for file in ROOMS.glob("*.json") if ROOMS.is_dir() else []:
        try:
            if time.time() - file.stat().st_mtime > FRESH:
                continue
            said = json.loads(file.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(said, dict) and said.get("room") and _alive(said):
            found.append(said)
    return sorted(found, key=lambda c: c.get("t", 0), reverse=True)


def conversation() -> dict:
    """The open conversations as one, for the menu bar: {} when none is open; else whether a microphone of this Mac is
    on in any of them (here: his phone's is not this Mac's), and the mode of the latest of those (never a newer quiet
    one's, or his phone's); with none on, the latest one's."""
    talks = conversations()
    if not talks:
        return {}
    here = [c for c in talks if c.get("ears") and this_mac(c)]
    return {"ears": bool(here), "mode": (here or talks)[0].get("mode", "talk"), "rooms": len(talks)}


@contextlib.contextmanager
def _locked():
    state.closed_dir(ASKS)
    with state.closed_file(ASKS / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def first_conversation(*, claim: bool = True) -> dict | None:
    """Claim the native setup's first conversation once, across rooms and app restarts. claim=False only looks: her
    first hello may wait for the page's sound (call/agent.py), and a page closed while it waits has taken nothing, so
    the next room still gets her whole first greeting."""
    from core import relationship

    activation = state.logs() / ".first-ready"
    claimed = ASKS / "first-conversation"
    if not activation.is_file() or claimed.exists():
        return None
    with _locked():
        try:
            setup = json.loads(activation.read_text())
            if not isinstance(setup, dict) or setup.get("first_conversation") is not True:
                return None  # older installs used an empty file
            if claim:
                with state.closed_file(claimed, "x"):
                    pass
            if relationship.LOG.is_file() and relationship.LOG.stat().st_size:
                return None
        except (OSError, ValueError):
            return None
    return setup


def show_control(name: Control, tour: str = "") -> None:
    """Ask the native panel to point to a control. The ask cannot change its value. tour: which showing it belongs to; a
    panel the person has closed is not opened again for the same one."""
    if name not in get_args(Control):
        raise ValueError("Unknown menu-bar control")
    draft = CONTROL.with_suffix(".tmp")
    with _locked():
        with state.closed_file(draft) as file:
            json.dump({"id": uuid.uuid4().hex, "control": name, "tour": tour, "at": time.time()}, file)
        os.replace(draft, CONTROL)


def clear_control() -> None:
    with _locked():
        CONTROL.unlink(missing_ok=True)


def ask_ears(on: bool, room: str | None = None) -> str:
    """The menu bar asks for her ears, on or off: one ask, for one page (the module's docstring). Its id, or "" when there
    is nothing to ask (off, with no microphone of this Mac on; a room named that is not open). A newer ask replaces one
    no page has claimed."""
    talks = conversations()
    if room is not None:
        if not any(c["room"] == room for c in talks):
            return ""
    elif on:  # (the conversation the person last acted in, not the one whose status was written last)
        room = max(talks, key=lambda c: c.get("acted", c.get("t", 0)))["room"] if talks else ""
    else:
        room = next((c["room"] for c in talks if c.get("ears") and this_mac(c)), "")
        if not room:
            return ""
    ask = {"id": uuid.uuid4().hex, "on": bool(on), "at": round(time.time(), 3), "room": room}
    with _locked():
        with state.closed_file(EARS.with_suffix(".tmp")) as f:
            f.write(json.dumps(ask))
        os.replace(EARS.with_suffix(".tmp"), EARS)
    return ask["id"]


def withdraw(asked: str) -> bool:
    """An ask for her ears taken back by whoever made it, while no page has claimed it (call/mac_voice.py: his page's
    microphone asked off before it joins; never claimed later, once it is in that room itself)."""
    with _locked():
        try:
            ask = json.loads(EARS.read_text())
        except (OSError, ValueError):
            return False
        if not isinstance(ask, dict) or ask.get("id") != asked:
            return False
        EARS.unlink(missing_ok=True)
        return True


def claim(room: str, opened: float) -> dict | None:
    """Her agent in `room` (opened at `opened`): the ask for her ears, if it is this room's, taken so no other room and no
    later look ever has it. Its own room's, or, asked for the next page to open, a room opened after it. Too old: dropped."""
    if not EARS.exists():  # (the common case, once a second: no lock, no read)
        return None
    with _locked():
        try:
            ask = json.loads(EARS.read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(ask, dict) or time.time() - float(ask.get("at") or 0) > EARS_WAIT:
            EARS.unlink(missing_ok=True)  # (too old: nobody's)
            return None
        mine = ask.get("room") == room if ask.get("room") else opened >= float(ask["at"]) - 1
        if not mine:
            return None
        EARS.unlink(missing_ok=True)
        return ask


def asks(saved: dict) -> dict:
    """What every open room follows of her settings: the call mode, and how she is shown."""
    return {"call_mode": saved.get("call_mode", "talk"), "mode_at": saved.get("call_mode_at", 0),
            "presence": "dots" if saved.get("presence") == "dots" else "soulface", "face": str(saved.get("face") or ""),
            "art": str(saved.get("art") or ""), "palette": saved.get("palette", "sand")}


def changes(before: dict, now: dict) -> dict:
    """What to tell the page when her settings move (only what changed): a room opens the way the
    page and Settings already say, so nothing is told at its first look."""
    told: dict = {}
    if now["palette"] != before["palette"]:
        told["palette"] = True  # (read the current choice through the same door as the face)
    if now["call_mode"] != before["call_mode"] or now["mode_at"] != before["mode_at"]:  # (chosen again counts: a call
        told["mode"] = now["call_mode"]                                                 # may have switched on its page)
        told["mode_at"] = now["mode_at"]  # (when it was chosen: a page never shows one older than its own last choice)
    return told | {name: now[name] for name in ("presence", "face", "art") if now[name] != before[name]}


def _stamp(name: str):
    try:
        st = (state.STATE_ROOT / name).stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


async def follow(tell, room: str, opened: float, every: float = 1.0, presence=None) -> None:
    """Her agent, while its room is open: `await tell(changes)` whenever the menu bar (or Settings) changed what an open
    conversation follows, and when an ask for her ears is this room's. While Soulface is on, notice atomic Feelings
    writes in this same check. The call sends the current levels directly, without a Settings read. An account that did
    not answer, or answers again, is told too ({"accounts": True}): the page's own look, each minute, came too late."""
    def stamps():
        return (_stamp("settings.json"), _stamp(accounts.FILE),
                _stamp("feelings/feelings.json") if watching else None)

    def found():
        known = accounts.states()
        ill = {key: (row["state"], row.get("seen")) for key, row in known.items()
               if isinstance(row, dict) and row.get("state")}
        # A different plan can answer without changing the refusal. Another reply from it moves nothing.
        last = known.get("mind_last") or {}
        who = last.get("provider") if isinstance(last, dict) else None
        return ill, who if f"{who} plan" in accounts.PLAN_NAMES.values() else None

    before = asks(await asyncio.to_thread(state.setting_all))
    watching = presence is not None and before["presence"] == "soulface"
    if presence:
        presence(watching)
    last, kept, felt = await asyncio.to_thread(stamps)
    ill, plan = await asyncio.to_thread(found)
    fades = time.monotonic() + 60  # (her levels come back to rest by themselves, with no write: told each minute too)
    while True:
        if ask := await asyncio.to_thread(claim, room, opened):
            await tell({"ears": bool(ask["on"])})
        stamp, account, current = await asyncio.to_thread(stamps)
        told = {}
        if account != kept:
            kept, was, previous = account, ill, plan
            ill, plan = await asyncio.to_thread(found)
            if plan != previous:
                told["answered"] = True
            if ill != was or plan != previous:
                told["accounts"] = True
        if stamp != last:
            last = stamp
            now = asks(await asyncio.to_thread(state.setting_all))
            told |= changes(before, now)
            before = now
            if presence and "presence" in told:
                watching = now["presence"] == "soulface"
                presence(watching)
        if watching and "presence" in told:
            current = await asyncio.to_thread(_stamp, "feelings/feelings.json")
        elif watching and (current != felt or time.monotonic() >= fades):
            told["feelings"] = True
            fades = time.monotonic() + 60
        felt = current
        if told:
            await tell(told)
        await asyncio.sleep(min(every, 0.4) if watching else every)
