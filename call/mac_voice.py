"""Her voice in this Mac's menu bar: her page without a screen.

The menu bar app starts it (`./vx voice`, as its own child, so macOS asks for the microphone once, for the app by name)
when a voice mode is chosen there, and ends it when chat only is chosen. It joins the conversation his page on this Mac
has open, as that page's call leg (her ears follow it, and the page plays nothing of hers while it is in:
call/ui/lib/native-call.ts legIn), or, with no page of this Mac open, opens a conversation of its own as the page does
(app/api/token: PUT, then POST), as the leg of a page that is still to come: their window opened meanwhile is that page,
and shows this conversation. Her agent is unchanged: it follows this microphone as it follows the page's
(call/agent.py His, set_voice); the mode is her settings', saved by the app before it starts this.

One voice at a time, his latest choice winning:
- it ends when her agent asks its ears off (her room's "viv.live": the menu bar's chat only, or Settings), when another
  conversation starts talking or his microphone comes on in one (core/live.py: a room status with a call's place, or
  its ears on; that call waits for this one to let go, take_call), when the page it is a leg of turns its own
  microphone on (his latest choice), when her agent leaves, or when its room ends; once in its room, one that has not
  gone a moment after his newer choice in another conversation is stuck, and the app ends it whole (SIGKILL: a program
  whose loop hung runs none of its own ends; tools/menubar/main.swift lookAtVoice), before that call starts;
- at its start, his page in a call on this Mac is asked to turn its own microphone off first (core/live.ask_ears for that
  room; asked after joining, the same words would reach this program too): his tap wins; still on after a few seconds,
  it does not start (two microphones would hear him), and says why; a conversation talking that is not this Mac's (his
  phone's call): it does not start, and says why;
- a restart is not a hand-over: what ends it is said in its exit status, so the app knows whether her voice here comes
  back by itself once Viventium is up (EXIT_BACK: her agent left, the room ended, not reachable or not answering yet)
  or stays off (EXIT_OFF: a take-over, a refusal; 0: ended as asked). Coming back by itself (VX_MAC_VOICE_BACK=1) it
  never takes a call over: any call, or a microphone of this Mac on, and it stays off. Its own voice before, stopped
  without ending (a crash: a status whose ears still follow her voice here, core/live.py `whose`), is no call: LiveKit
  lets it go within seconds, and it comes back then (EXIT_BACK). At his tap the app names the rooms it may take over
  (VX_MAC_VOICE_OVER: his page's calls here with his microphone on when he tapped, and since): his page's microphone
  on here in any other (a call begun since, or on again once taken) is his newer choice, and it stays off (EXIT_OFF).
  It looks again once in the room, before it makes its microphone's audio source or publishes it (PageLook): what it
  read before joining is older than what his page did meanwhile.

Its devices: the Mac's microphone and speakers through LiveKit's own WebRTC audio module (rtc.PlatformAudio: echo
cancelling, noise suppression and gain; her track played by the module), only as the app asks once macOS allows its
microphone (VX_MAC_VOICE=platform); two files for tests and the bench (VX_MAC_VOICE=files:IN.wav:OUT.wav: IN as his
voice once she listens, her track written to OUT); anything else refused. Never a device from a terminal: macOS would
ask for the terminal's program instead of the app.

Their first words are kept: from the press on, the microphone is heard in this program's memory (FirstWords), and what
was said reaches her once, ahead of what is said later, as LiveKit's own pre-connect buffer, the way the page's and the
iPhone's do (call/ears.py FirstWords plays it to her). Only as the app says at a press (VX_MAC_VOICE_EARLY=1: Talk or
Listen, as on the page), never before it, never at a come-back by itself, never over a call of their page here (she hears
them there); thrown away when this ends first, and never in a file.

Loaded before his tap (VX_MAC_VOICE=ready:platform, or ready:files:..: the app starts it so as its panel opens, and ends
it when the panel closes without a voice mode): everything it needs is read in, it says "ready" and waits for one line on
its input ({"back", "over", "early"}: the three words above, as they are at his tap). Until that line it asks nothing of
anyone, joins nothing and opens no device. The app sends it at his tap, beside the save of the mode, and "saved" once that is
through: only then is a page's microphone asked off or anything of this one given to her (her first microphone in a room
reads the mode).
A program from before this refuses the word "ready:" as any it does not know: beside a newer app, for the minutes of an
update, it never opens a microphone at a panel's opening.

What it says, for the app: one JSON line per change on its output ({"state": "ready" | "hearing" | "joining" | "took" |
"joined" | "live" | "ended", "why"}: why is one plain sentence, empty when it ended as asked; hearing, once the
microphone is open and their first words are kept; took, with its room, once his page's
microphone there went off at its ask (on again, the page's newer choice); joined, with its room and whether as a leg,
once in it, before it makes its microphone (the app's look starts then); live once her agent's ears are on its
microphone, never at a publish alone), and its exit status (above): the app decides by the status, never by the words.
Its input, when it is the app's pipe: closed (the app gone), it ends.
"""
import asyncio
import contextlib
import fcntl
import json
import os
import select
import signal
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from call.no_network import reach_this_mac, stays  # noqa: E402
from core import live, state  # noqa: E402

LOOK = 0.25  # s: how often it looks whether another conversation started talking (one voice at a time)
LOOK_JOINING = 0.05  # s: the same look until her ears are on this microphone (his tap waits for that)
OFF_WAIT = 4.0  # s: given to the page asked to turn its own microphone off; still on then, this does not start
AGENT_WAIT = 25.0  # s: her agent joining a room of its own (LiveKit gives a new room her agent at once)
FLOWS = 7.0  # s: the longest wait for its microphone's first sound on the line and her word that her end is made, both together
#              (what was kept has 10 s: call/agent.py WORDS_ARRIVE)
QUIET = 1.5  # s: files only: she has listened this long (her greeting said) before IN is played as the user's voice
LEG_OF = "viv.leg_of"  # (call/agent.py LEG_OF; app/api/token/route.ts)
LOCK = state.STATE_ROOT / "core" / "mac-voice.lock"

EXIT_OFF, EXIT_BACK = 3, 4  # (its exit status: stays off, or back by itself once Viventium is up; 0: ended as asked)

TALKING = "Viventium AI is talking in another conversation. End it there first."
PHONE = "The voice is on your phone call."  # (the menu bar app's own line for it: tools/menubar/main.swift onPhoneLine)
FULL = "Viventium AI has every conversation it takes at once open."
STARTING = "Viventium AI is still starting. Try again in a moment."
UNREACHABLE = "Viventium AI could not be reached. Try again in a moment."
NO_ANSWER = "Viventium AI did not answer. Try again in a moment."
ONLY_APP = "The voice in the menu bar starts from the menu bar."
ALREADY = "The voice is on already."
ENDING = "The voice here before this one has not ended yet."
PAGE_TOOK = "Your page took the call."
PAGE_ON = "Your page's microphone is still on. Turn it off there, then try again."
MOVED = "The voice moved to another conversation."
GONE = "Viventium AI restarted."
ENDED = "The conversation ended."
NO_HEARING = "Local speech could not start. You can still type."  # (the page's own words for it: mind-line.tsx)
_NETWORK = "Local speech cannot download on this network. You can still type."
# ...and why its files cannot come, by the last try's word for it (vx download_failed)
HEARING_HELD = {"disk": "Local speech needs more free disk space. You can still type.", "refused": _NETWORK, "trust": _NETWORK,
                "stalled": _NETWORK, "unverified": "The local speech download arrived damaged. You can still type.", "failed": NO_HEARING}


class Refused(Exception):
    """Why it does not start: one plain sentence for the menu bar's line, and whether her voice here comes back by itself
    once Viventium is up (back) or stays off."""

    def __init__(self, why: str, back: bool = False):
        super().__init__(why)
        self.back = back


def tell(said: str, **more) -> None:
    print(json.dumps({"state": said, **more}) + "\n", end="", flush=True)  # (one write: FirstWords says its own beside this)


def devices(said: str | None = None) -> tuple:
    """Where his voice comes from and hers goes: ("platform",) this Mac's own, only as the app asks; ("files", IN, OUT)."""
    said = os.environ.get("VX_MAC_VOICE", "") if said is None else said
    if said == "platform":
        return ("platform",)
    if said.startswith("files:"):
        named = said[len("files:"):].split(":")
        if len(named) == 2 and all(named):
            return ("files", Path(named[0]), Path(named[1]))
    raise Refused(ONLY_APP)


def coming_back() -> bool:
    """Started by the app by itself (a restart is not a hand-over), not by his tap: it never takes a call over."""
    return os.environ.get("VX_MAC_VOICE_BACK") == "1"


def tap_over() -> set[str] | None:
    """The rooms his tap may take over, as the app noted them (VX_MAC_VOICE_OVER: his page's calls here with his
    microphone on when he tapped, and since). None: no word (started from a shell): any page call here, as before."""
    said = os.environ.get("VX_MAC_VOICE_OVER")
    return None if said is None else {room for room in said.split(",") if room}


READY = "ready:"  # (before the kind in VX_MAC_VOICE: loaded, waiting for his tap)


def tap_line() -> bool:
    """Waits, loaded, for the app's one line at his tap and takes its words as if started with them. False: the app
    closed the pipe (no voice mode chosen), or an update moves in: this holds files of the release it replaces, so it
    leaves at the switch's own mark, written before she is stopped (core/updates.py)."""
    from livekit import rtc  # noqa: F401  (the slow part of a start, read in now)
    from livekit.rtc.participant import PublishTrackError  # noqa: F401
    tell("ready")
    line = b""
    switch = ROOT.with_name(ROOT.name + "-update.json")
    while not line.endswith(b"\n"):
        while not select.select([0], [], [], LOOK)[0]:
            if switch.exists():
                return False
        more = os.read(0, 1)  # (one byte at a time: "saved" may follow at once, and is heard later)
        if not more:
            return False
        line += more
    words = json.loads(line)
    for name, said in (("VX_MAC_VOICE_BACK", "1" if words.get("back") else None),
                       ("VX_MAC_VOICE_OVER", words.get("over")),
                       ("VX_MAC_VOICE_EARLY", "1" if words.get("early") else None)):
        os.environ.pop(name, None)
        if said is not None:
            os.environ[name] = said
    return True


class FirstWords:
    """What is said from the press until her ears are on this microphone. LiveKit's module (rtc.PlatformAudio) opens the
    microphone only once it is published, and gives its sound to nobody else, so until then the same microphone is read
    beside it, by the device library LiveKit's own Python uses (rtc.MediaDevices: sounddevice). It never reaches a file.
    A microphone that cannot be read so: nothing is kept, and the call goes on without it."""

    TOPIC, RATE = "lk.agent.pre-connect-audio-buffer", 24000  # (LiveKit's; and the rate her ears take)

    def __init__(self) -> None:
        self.open = False
        self._said, self._over, self._lag, self._flowed = bytearray(), threading.Event(), 0.0, 0
        self._reading = threading.Thread(target=self._read, daemon=True)
        self._reading.start()

    def _read(self) -> None:
        try:
            import sounddevice
            with sounddevice.RawInputStream(samplerate=self.RATE, channels=1, dtype="int16", latency=0.1) as microphone:
                self._lag, self.open = microphone.latency, not self._over.is_set()  # (dropped before it opened: stays so)
                if not self._over.is_set():
                    tell("hearing")
                while not self._over.is_set():
                    self._said += microphone.read(self.RATE // 50)[0]
        except Exception as error:  # noqa: BLE001 (the call itself goes on, as without this)
            print(f"first words not kept: {type(error).__name__}: {error}", file=sys.stderr, flush=True)

    def drop(self) -> None:
        """Thrown away, its microphone closed (by its own thread, within its 20 ms: never waited for here)."""
        self._over.set()
        self.open = False
        self._said.clear()

    def closed(self) -> None:
        self.drop()
        self._reading.join(1)

    def flows(self) -> None:
        """The call's own sound is on the line: what is kept from here on she may have by it already."""
        self._flowed = len(self._said) + 2 * round(self._lag * self.RATE)

    async def send(self, person, track: str, identity: str, hers: bool) -> None:
        """She takes the microphone now: what was said until this moment, once. (hers: she says that her end of the way was
        made just now; without her word only what was said before the call's own sound.)"""
        await asyncio.sleep(self._lag)  # (what the device still holds)
        self._over.set()
        await asyncio.to_thread(self._reading.join, 1)
        said = bytes(self._said if hers else self._said[:self._flowed])
        self._said.clear()
        to_her = await person.stream_bytes("first-words", topic=self.TOPIC, total_size=len(said), destination_identities=[identity],
                                           attributes={"trackId": track, "sampleRate": str(self.RATE), "channels": "1"})
        await to_her.write(said)
        await to_her.aclose()


async def sound_flows(track) -> None:
    """Until the microphone's own first packet is out. She takes it from what the room is told of it, and the way for its
    sound is still being opened then, for up to seconds on a busy Mac: what is said meanwhile is only in what is kept. (As
    the page does: call/ui/lib/first-words.ts. A way that cannot be asked: at once.)"""
    most = time.monotonic() + FLOWS
    with contextlib.suppress(Exception):
        while time.monotonic() < most and not any(one.outbound_rtp.sent.packets_sent for one in await track.get_stats()):
            await asyncio.sleep(0.02)


def rooms_to_join(talks: list[dict]) -> list[str]:
    """The open conversations it may join as a page's leg, in order: the one whose microphone of this Mac is on (his page
    in a call: this takes it over), then the latest first (core/live.conversations)."""
    calling = [c["room"] for c in talks if c.get("ears") and live.this_mac(c)]
    return calling + [c["room"] for c in talks if c["room"] not in calling]


def following(talks: list[dict], room: str) -> bool:
    """Whether her agent in `room` has her ears on this program's microphone (core/live.py `whose`: "voice"); a status
    written before `whose` existed: its ears on. Only then is it live: joined and published is not yet a call."""
    said = next((c for c in talks if c.get("room") == room), None)
    return bool(said and said.get("ears")) and said.get("whose", "voice") == "voice"


class PageLook:
    """A leg's look at his page's own microphone in the room it joined: whether his page took the call. It joins one
    only with that microphone read off (quiet, or seen off at its ask), so on at the first look (his page found in the
    room, the room's name as LiveKit gives it) it came on since: his page's newer choice. On again after a look saw it
    off, too."""

    def __init__(self):
        self.looked = self.seen_off = False

    def took_it(self, room: str, microphone_on: bool | None) -> bool:
        """One look at his page's microphone, on or off; None (his page not in the room yet): no look, so the first
        is still to come."""
        if microphone_on is None:
            return False
        first, self.looked = not self.looked, True
        if not microphone_on:
            self.seen_off = True
            return False
        return self.seen_off or first


def talking_elsewhere(talks: list[dict], mine: str | None) -> bool:
    """Another conversation where she talks now (it holds a call's place: core/live.take_call)."""
    return any(c.get("call") and c.get("room") != mine for c in talks)


def newer_elsewhere(talks: list[dict], mine: str) -> bool:
    """Another conversation where she talks now, or where his microphone is on: his newer choice, whose call waits for
    this one to let go (core/live.take_call)."""
    return any((c.get("call") or c.get("ears")) and c.get("room") != mine for c in talks)


def page() -> str:
    """His page on this Mac (the app says which: the dev copy's has its own port)."""
    return (os.environ.get("VX_PAGE") or f"http://127.0.0.1:{os.environ.get('UI_PORT', '3400')}").rstrip("/")


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # (this Mac's own page: never through a proxy)


def route(method: str, body: dict | None = None, timeout: float = 55.0) -> tuple[int, object]:
    """The token route, asked as his page on this Mac asks it (its own origin; JSON for a POST): (status, answer), the
    answer a dict when it is JSON; (0, "") when it cannot be reached."""
    where = urllib.parse.urlsplit(page())
    origin = f"{where.scheme}://{where.netloc}"
    data = None if body is None else json.dumps(body).encode()
    headers = {"Origin": origin, **({"Content-Type": "application/json"} if data is not None else {})}
    request = urllib.request.Request(f"{origin}/api/token", data=data, method=method, headers=headers)
    try:
        with _DIRECT.open(request, timeout=timeout) as reply:
            text = reply.read().decode(errors="replace")
            return reply.status, (json.loads(text) if text.lstrip().startswith("{") else text)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(errors="replace")
    except (OSError, ValueError):
        return 0, ""


async def asked_aside(ask, *args):
    """A call to the token route, made on a thread of its own that never holds this program open: ended while it waits
    (his PUT waits up to 45 s for her to be ready), the program goes at once."""
    loop = asyncio.get_running_loop()
    answered = loop.create_future()

    def work() -> None:
        try:
            result, failed = ask(*args), None
        except Exception as error:  # noqa: BLE001 (handed to the waiting side as it is)
            result, failed = None, error

        def done() -> None:
            if answered.done():
                return
            if failed is not None:
                answered.set_exception(failed)
            else:
                answered.set_result(result)
        with contextlib.suppress(RuntimeError):  # (the program ended meanwhile: nobody waits for it)
            loop.call_soon_threadsafe(done)
    threading.Thread(target=work, daemon=True).start()
    return await answered


def hold() -> int:
    """One at a time on this Mac: its lock, held while it runs (a second start is told it is on already)."""
    state.closed_dir(LOCK.parent)
    lock = os.open(LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lock)
        raise Refused(ALREADY, back=True) from None
    return lock


async def page_microphone_off(room: str) -> bool:
    """His page's own microphone in that room asked off first, and given a few seconds to go. The ask, if her agent has
    not taken it by then, is taken back: claimed once this program is in that room, its words would end this too.
    Whether his page's microphone there was seen off (its ears off, before this program is in it)."""
    asked = await asyncio.to_thread(live.ask_ears, False, room)
    if not asked:
        return False
    quiet = False
    try:
        until = time.monotonic() + OFF_WAIT
        while time.monotonic() < until:
            said = next((c for c in await asyncio.to_thread(live.conversations) if c.get("room") == room), None)
            quiet = quiet or (said is not None and not said.get("ears"))
            if said is None or not (said.get("ears") or said.get("call")):
                return quiet
            await asyncio.sleep(LOOK)
        return quiet
    finally:
        await asyncio.to_thread(live.withdraw, asked)


def hearing() -> str:
    """The active profile decides whether opening a microphone needs this Mac's speech server: "ready", "preparing", or
    "failed" when the server of this start is down (as the page reads it: call/ui/app/api/token/ready.ts)."""
    folder = state.logs()
    try:
        if (folder / ".local-hearing").read_text().strip() == "behind":  # (a connected plan hears them: nobody waits for this one)
            return "ready"
    except FileNotFoundError:
        return "ready"
    except OSError:
        return "preparing"
    from core import again

    try:
        owner = (folder / "stt.pid").read_text().strip()
        record = json.loads((state.STATE_ROOT / "downloads/hearing.json").read_text())
        if (not isinstance(record, dict) or type(record.get("owner")) is not int or record["owner"] < 2
                or str(record["owner"]) != owner):
            return "preparing"
        if record.get("status") == "failed":
            return "failed"
        pid = record.get("pid")
        ready = (record.get("status") == "ready" and type(pid) is int and pid > 1
                 and again.listening(pid, state.LIVE_PORTS["stt"], owner=record["owner"]))
        return "ready" if ready else "preparing"
    except (OSError, ValueError, OverflowError):
        return "preparing"


def held_up() -> str:
    """Why this Mac's own hearing cannot come now, as the page says it; "" while it is only on its way."""
    try:
        said = (state.logs() / "blocked-whisper").read_text().split()
    except (OSError, ValueError):
        return ""
    return HEARING_HELD.get(said[0], "") if said else ""


async def join_after_hearing(back: bool, over: set[str] | None, saved: asyncio.Event | None = None,
                             kept: FirstWords | None = None) -> tuple[dict, bool]:
    # Keep the app's cancellation pipe active. No room claim, page handoff, or microphone while waiting.
    waiting = False
    while (now := await asyncio.to_thread(hearing)) != "ready":
        if why := NO_HEARING if now == "failed" else await asyncio.to_thread(held_up):
            raise Refused(why, back=back)  # (their tap is told why; a come-back by itself tries again, as after any restart)
        if not waiting:
            if kept:  # (a first start's download can take minutes: the panel says so, and nobody listens meanwhile)
                kept.drop()
            tell("preparing")
            waiting = True
        await asyncio.sleep(.5)
    # Recheck other calls and newer microphone choices after the wait.
    return await where_to_join(back=back, over=over, saved=saved)


async def where_to_join(ask=route, back: bool = False, over: set[str] | None = None,
                        saved: asyncio.Event | None = None, *, claim: bool = True) -> tuple[dict, bool]:
    """The connection details to join with ({serverUrl, roomName, participantToken}), and whether as a page's leg. back:
    coming back by itself, never over a call (any call, or a microphone of this Mac on: it stays off); its own voice
    before, not let go yet, is no call (later), at a tap as at a come-back. over: at his tap, the rooms of his page's
    calls it may take over (tap_over); his page's microphone on here in any other is his newer choice: it stays off.
    His page's microphone asked off and still on there after OFF_WAIT: it stays off too, never a second microphone
    beside it. saved: his page's microphone is asked off only once the app has saved his mode (tap_line)."""
    talks = await asyncio.to_thread(live.conversations)
    if any(c.get("whose") == "voice" and (c.get("call") or c.get("ears")) for c in talks):
        raise Refused(ENDING, back=True)  # (it holds the lock, one copy at a time: a voice status still on is its own
        # copy before, stopped without ending, a crash; LiveKit lets it go within seconds: back then)
    if back and any(c.get("call") or (c.get("ears") and live.this_mac(c)) for c in talks):
        raise Refused(TALKING)
    if any(c.get("call") and not live.this_mac(c) for c in talks):  # (the phone's call: before the page is asked)
        raise Refused(PHONE)
    if not back and over is not None and any(c.get("ears") and live.this_mac(c) and c.get("room") not in over
                                             for c in talks):  # (the page's microphone on here since the tap, or on
        raise Refused(PAGE_TOOK)  # again once taken: the newer choice wins without asking the page)
    for room in rooms_to_join(talks):
        said = next(c for c in talks if c.get("room") == room)
        if said.get("ears") and live.this_mac(said):
            if saved:
                await saved.wait()
            if await page_microphone_off(room):
                tell("took", room=room)  # (the page's microphone there went off at this ask: on again, the page's
                # newer choice; the app no longer names this room for that tap)
            elif any(c.get("room") == room and c.get("ears") for c in await asyncio.to_thread(live.conversations)):
                raise Refused(PAGE_ON)  # (never seen off: joined now, the page and this would both hear the user)
        code, answer = await asked_aside(ask, "POST", {"leg": {"room": room}})
        if code == 0:
            raise Refused(UNREACHABLE, back=True)
        if code == 200 and isinstance(answer, dict):
            if talking_elsewhere(await asyncio.to_thread(live.conversations), room):
                raise Refused(TALKING)
            return answer, True
        # (404: no page of this Mac in it; 409: a voice of the menu bar in it already: the next one, or a room of its own)
    if talking_elsewhere(await asyncio.to_thread(live.conversations), None):
        raise Refused(TALKING)
    if not claim:
        raise Refused(FULL)
    code, answer = await asked_aside(ask, "PUT")  # (she can answer now: the page's own claim, app/api/token)
    if code == 429:
        # The page may have taken the last place while we asked. Recheck it and the latest choices once.
        return await where_to_join(ask, back, over, saved, claim=False)
    if code == 503:
        raise Refused(STARTING, back=True)
    if code not in (200, 204):
        raise Refused(UNREACHABLE if code == 0 else NO_ANSWER, back=True)
    code, answer = await asked_aside(ask, "POST", {"voice": True})
    if code != 200 or not isinstance(answer, dict):
        raise Refused(UNREACHABLE if code == 0 else NO_ANSWER, back=True)
    return answer, False


def _agent(person) -> bool:
    from livekit import rtc
    return person.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT


def _microphone_on(person) -> bool:  # (a published microphone, not muted)
    from livekit import rtc
    return any(pub.source == rtc.TrackSource.SOURCE_MICROPHONE and not pub.muted
               for pub in person.track_publications.values())


def follow_her(room, seen) -> None:
    """Her agent's state, wherever LiveKit gives it: as she joins (her first state can come with her, and then nothing
    changes until she speaks; her page reads it there too) and at each change: read only on a change, her "ready" would
    wait out her agent's 6 s, and her greeting with it. One in the room before this joined is read once joined."""
    def one(*said) -> None:  # (participant_connected: the person; participant_attributes_changed: what, the person)
        if _agent(said[-1]):
            seen(said[-1])
    room.on("participant_connected", one)
    room.on("participant_attributes_changed", one)


async def _his_voice(source, path: Path, rate: int, channels: int, listening: asyncio.Event) -> None:
    """Files only: silence, then IN as his voice once she listens, then silence again (a microphone that stays on)."""
    from livekit import rtc
    with wave.open(str(path)) as heard:
        said = heard.readframes(heard.getnframes())
    per = rate // 100  # (10 ms a frame)
    step = per * channels * 2
    silence, at = bytes(step), 0
    while True:
        chunk = silence
        if listening.is_set() and at < len(said):
            chunk = said[at:at + step].ljust(step, b"\0")
            at += step
        await source.capture_frame(rtc.AudioFrame(chunk, rate, channels, per))


async def _her_voice(track, out: Path, written: list) -> None:
    """Files only: her track, as it comes, into OUT (48 kHz, one channel, 16 bit)."""
    from livekit import rtc
    stream = rtc.AudioStream(track, sample_rate=48000, num_channels=1)
    with wave.open(str(out), "wb") as kept:
        kept.setnchannels(1)
        kept.setsampwidth(2)
        kept.setframerate(48000)
        written.append(kept)
        try:
            async for event in stream:
                kept.writeframes(bytes(event.frame.data))
        finally:
            await stream.aclose()


async def run(waits: bool = False, kept: FirstWords | None = None) -> tuple[str, int]:
    """Joins, listens and speaks until it ends; why it ended ("" when as asked), and its exit status. waits: started by
    the tap's line, his mode still being saved beside it (its microphone waits for "saved"). kept: what is said meanwhile."""
    kind = devices()
    lock = hold()
    try:
        return await _run(kind, waits, kept)
    finally:
        os.close(lock)


async def _run(kind: tuple, waits: bool = False, kept: FirstWords | None = None) -> tuple[str, int]:
    from livekit import rtc
    from livekit.rtc.participant import PublishTrackError

    began = time.monotonic()
    loop = asyncio.get_running_loop()
    ended: asyncio.Future = loop.create_future()

    def end(why: str = "", status: int = 0) -> None:
        if not ended.done():
            ended.set_result((why, status))

    saved = asyncio.Event()  # (his mode saved: before this start, or beside it, as the app says then)
    if not waits:
        saved.set()
    for name in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        loop.add_signal_handler(name, end)
    with contextlib.suppress(OSError):  # (the app's pipe on its input: closed, the app is gone, and so is this)
        if stat.S_ISFIFO(os.fstat(0).st_mode):
            def heard_from_app() -> None:
                said = os.read(0, 4096)
                if not said:
                    loop.remove_reader(0)
                    end("")
                elif b"saved" in said:
                    saved.set()
            loop.add_reader(0, heard_from_app)

    back, over = coming_back(), tap_over()
    tell("joining")
    joining = asyncio.ensure_future(join_after_hearing(back, over, saved, kept))
    await asyncio.wait({joining, ended}, return_when=asyncio.FIRST_COMPLETED)
    if not joining.done():  # (ended while it was still asking where: nothing joined, nothing to close)
        joining.cancel()
        with contextlib.suppress(BaseException):
            await joining
        return ended.result()
    details, leg = joining.result()  # (Refused, raised there, says why)
    if ended.done():
        return ended.result()

    audio = rtc.PlatformAudio() if kind[0] == "platform" else None  # (the module first: before the room's connection)
    room = rtc.Room(loop=loop)
    tasks: set[asyncio.Task] = set()
    written: list = []
    listening = asyncio.Event()  # (files: she has been listening QUIET seconds)
    heard_state = {"state": "", "since": 0.0, "ready_sent": False}
    page_look = PageLook()
    made: set[str] = set()  # (the microphones whose way is made at her end, as she says: viv.line)
    she_is_up: asyncio.Future = loop.create_future()  # (her agent, once her session runs: only then does she take their words)

    def later(coro) -> None:
        task = asyncio.ensure_future(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    def active() -> bool:
        return admitted and not ended.done()

    def hers(publication, person) -> None:  # (only her voice is played: never another microphone in the room)
        if not active():
            return
        if _agent(person) and publication.kind == rtc.TrackKind.KIND_AUDIO and not publication.subscribed:
            publication.set_subscribed(True)

    async def ready(identity: str) -> None:
        if active():  # (the page may have taken the call before this task started)
            await room.local_participant.send_text("ready", topic="viv.transcript-ready",
                                                   destination_identities=[identity])

    def agent_now(person) -> None:
        said = (person.attributes or {}).get("lk.agent.state", "")
        if said and not she_is_up.done():
            she_is_up.set_result(person.identity)
        if said == "speaking" and kept:  # (this microphone hears her from the loudspeaker: she would take her own words as theirs)
            kept.drop()
        if not active():
            return
        if said and not heard_state["ready_sent"]:  # (her session is up: the page's own signal, as the page sends it)
            heard_state["ready_sent"] = True
            later(ready(person.identity))
        if said != heard_state["state"]:
            heard_state.update(state=said, since=time.monotonic())

    def page_moved(*_args) -> None:  # (the page's own microphone on, the latest user choice: the page took the call. Also in
        # a room of its own: their window may open on it, as the page it is a leg of: app/api/token inMenuBar)
        mine = room.local_participant.attributes.get(LEG_OF)
        person = room.remote_participants.get(mine) if mine else None
        if page_look.took_it(room.name, None if person is None else _microphone_on(person)):
            end(PAGE_TOOK, EXIT_OFF)

    async def first_words() -> None:  # (her ears on this microphone: what was said before goes to her, ahead of the rest)
        await publication.wait_for_subscription()
        most = time.monotonic() + FLOWS  # (both waits together: she gives up on what was kept 3 s behind it)
        await sound_flows(track)
        kept.flows()
        her = room.remote_participants.get(she_is_up.result())  # (until she says that her end is made, as the page waits;
        tells = her is not None and (her.attributes or {}).get("viv.line") == "1"  # not for one that never said it would)
        while tells and publication.sid not in made and time.monotonic() < most:
            await asyncio.sleep(0.02)
        if active():
            await kept.send(room.local_participant, publication.sid, she_is_up.result(), publication.sid in made)

    async def look() -> list[dict]:
        # A page or another conversation can take the call while this one connects or publishes.
        if ended.done():
            return []
        talks = await asyncio.to_thread(live.conversations)
        if not ended.done():
            page_moved()
            if newer_elsewhere(talks, room.name):
                end(MOVED, EXIT_OFF)
        return talks

    @room.on("track_subscribed")
    def _subscribed(track, publication, person) -> None:
        if active() and kind[0] == "files" and _agent(person) and publication.kind == rtc.TrackKind.KIND_AUDIO:
            later(_her_voice(track, kind[2], written))

    follow_her(room, agent_now)

    @room.on("data_received")
    def _told(told) -> None:
        if told.topic == "viv.line" and told.participant and _agent(told.participant):
            made.add(told.data.decode())

    @room.on("participant_disconnected")
    def _left(person) -> None:
        if _agent(person):
            end(GONE, EXIT_BACK)
        page_moved()

    for event in ("track_published", "track_unpublished", "track_muted", "track_unmuted"):
        room.on(event, page_moved)
    room.on("disconnected", lambda *_: end(ENDED, EXIT_BACK))

    def live_told(reader, _who) -> None:  # (her agent: the menu bar's chat only, or Settings, asked her ears off)
        async def read() -> None:
            with contextlib.suppress(Exception):
                if json.loads(await reader.read_all()).get("ears") is False:
                    end("")
        later(read())
    room.register_text_stream_handler("viv.live", live_told)

    admitted = False
    publication = source = None
    try:
        room.on("reconnecting", lambda: reach_this_mac())  # (Wi-Fi off: the room on this Mac is still reached)
        reach_this_mac()
        await room.connect(details["serverUrl"], details["participantToken"], rtc.RoomOptions(auto_subscribe=False))
        later(stays(room))  # (and turned off from here on: her voice leg keeps its place too)
        in_room = time.monotonic()
        room.local_participant.register_rpc_method("viv.sound", lambda _data: "on" if active() else "off")
        saving = asyncio.ensure_future(saved.wait())  # (the mode first: her first microphone in a room reads it)
        await asyncio.wait({saving, ended}, return_when=asyncio.FIRST_COMPLETED)
        saving.cancel()
        await look()  # Recheck the latest choice before opening the microphone.
        if ended.done():
            return await ended
        tell("joined", room=room.name, leg=leg)  # (the latest user choice elsewhere ends this from here: the app looks too)
        if kind[0] == "platform":
            source = audio.create_audio_source()
        else:
            with wave.open(str(kind[1])) as heard:
                rate, channels = heard.getframerate(), heard.getnchannels()
            source = rtc.AudioSource(rate, channels)
            later(_his_voice(source, kind[1], rate, channels, listening))
        track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
        early = bool(kept and kept.open)  # (said only when it is so: she waits for what is announced)
        if kept and not early:
            kept.drop()
        for person in list(room.remote_participants.values()):
            if _agent(person):
                agent_now(person)
        while early and not she_is_up.done():  # (handed over once she is here, as the page does: her ears miss it before)
            await asyncio.wait({she_is_up, ended}, timeout=LOOK, return_when=asyncio.FIRST_COMPLETED)
            await look()
            if ended.done():
                return await ended
            if time.monotonic() - in_room > AGENT_WAIT and not any(_agent(p) for p in room.remote_participants.values()):
                return NO_ANSWER, EXIT_BACK
        early = early and kept.open  # (she speaks aloud: nothing is kept, so nothing is announced; from here on, an empty one)
        publication = await room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE, preconnect_buffer=early))
        first = await look()
        if ended.done():
            return await ended
        # Subscribe only now. Tracks published while joining are already in the room.
        admitted = True
        room.on("track_published", hers)
        for person in list(room.remote_participants.values()):
            for pub in list(person.track_publications.values()):
                hers(pub, person)
            if _agent(person):
                agent_now(person)
        if early:
            later(first_words())
        joined, followed = time.monotonic(), {"yet": False}

        async def watch() -> None:  # (one voice at a time; and her agent there, or this ends)
            talks = first
            while not ended.done():
                if not followed["yet"] and following(talks, room.name):  # (live: her ears on it, as her agent says;
                    followed["yet"] = True  # the app counts its tries by this, so never at a publish alone)
                    tell("live", room=room.name, leg=leg, seconds=round(time.monotonic() - began, 2))
                here = any(_agent(p) for p in room.remote_participants.values())  # (her session's own start, slow
                if not here and time.monotonic() - joined > AGENT_WAIT:  # after a restart, is waited for: not a try)
                    return end(NO_ANSWER, EXIT_BACK)
                if (heard_state["state"] == "listening" and time.monotonic() - heard_state["since"] >= QUIET):
                    listening.set()
                await asyncio.sleep(LOOK if followed["yet"] else LOOK_JOINING)
                talks = await look()
        later(watch())
        return await ended
    except (rtc.ConnectError, PublishTrackError):
        # A late join or publish failure cannot turn a handback into a request to retry.
        if ended.done() and not ended.cancelled() and ended.result()[1] == EXIT_OFF:
            return ended.result()
        raise
    finally:
        admitted = False
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if publication is not None:
            with contextlib.suppress(Exception):
                await room.local_participant.unpublish_track(publication.sid)
        with contextlib.suppress(Exception):
            await room.disconnect()
        for closing in (source, audio):
            with contextlib.suppress(Exception):
                if closing is not None and hasattr(closing, "close"):
                    closing.close()
        for kept in written:
            with contextlib.suppress(Exception):
                kept.close()


def main() -> int:
    given = os.environ.get("VX_MAC_VOICE", "")
    waits, kept = given.startswith(READY), None
    try:
        if waits:
            os.environ["VX_MAC_VOICE"] = given[len(READY):]
            devices()  # (refused as at any start: never from a terminal)
            if not tap_line():
                return 0
        if os.environ.get("VX_MAC_VOICE_EARLY") == "1" and devices()[0] == "platform":
            kept = FirstWords()  # (first of all: they may be speaking already)
        why, status = asyncio.run(run(waits, kept))
    except Refused as refused:
        why, status = str(refused), EXIT_BACK if refused.back else EXIT_OFF
    finally:
        if kept:
            kept.closed()
    tell("ended", why=why)
    return status


if __name__ == "__main__":
    sys.exit(main())
