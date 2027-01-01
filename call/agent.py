"""The call: one LiveKit voice session wiring speech <-> Queen.

LiveKit owns turn-taking, barge-in, echo handling and streaming. This file only picks the parts.
Every user and assistant turn, with LiveKit's own latency metrics, goes to logs/turns.jsonl.
"""
import asyncio
import contextlib
import json
import logging
import mimetypes
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Literal, get_args

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import later
later.stands_back()  # (before LiveKit, which loads it at its top)
from core.paths import data
from core.state import first_start as _first_start
if __name__ == "__mp_main__":  # (a process LiveKit spawns runs this file again: the turn models' one, then a conversation's)
    _first_start("a process of her voice begins")
if os.environ.get("STT") != "off":
    from core.downloads import turn_models  # noqa: E402
    turn_models_whole = ThreadPoolExecutor(1).submit(turn_models)  # (480 MB are read through: beside the imports, not behind them)
from call.playout import PhoneOutput, PhoneWords, resumes_call

from livekit import api, rtc  # noqa: E402
from livekit.agents import NOT_GIVEN, AgentServer, AgentSession, JobContext, JobProcess, JobRequest, RunContext, cli, function_tool, inference  # noqa: E402,E501
from livekit.agents.llm import ChatMessage, ImageContent, ToolError, ToolResult  # noqa: E402
from livekit.agents.telemetry import loop_monitor  # noqa: E402
from livekit.agents.voice import room_io  # noqa: E402
from livekit.rtc._ffi_client import FfiClient  # noqa: E402  (its list of listeners: room_library)
from livekit.rtc._proto.track_pb2 import AudioTrackFeature  # noqa: E402  (as livekit-agents' own room input reads it)

# Importing the plugin registers both inference runners, which LiveKit loads before registering the agent.
# An incomplete private cache must leave these optional runners out of this worker's startup entirely.
EnglishModel = MultilingualModel = None
if os.environ.get("STT") != "off":
    if turn_models_whole.result():  # (checked once in a start: the processes spawned from this one take its answer)
        from livekit.plugins.turn_detector.english import EnglishModel  # noqa: E402
        from livekit.plugins.turn_detector.multilingual import MultilingualModel  # noqa: E402

from core import live as conversation, state  # noqa: E402

TURNS = Path(os.environ.get("VX_TURNS") or data("logs", ROOT) / "turns.jsonl")  # (a test run keeps its own: the Live view reads yours)


def prewarm(proc: JobProcess) -> None:
    if os.environ.get("STT") != "off":
        # (LiveKit keeps 60 s of what is said without a pause and drops the rest unsaid: 222 of 476 words came of two minutes)
        proc.userdata["vad"] = silero.VAD.load(min_silence_duration=TIMING["VAD_SILENCE"], max_buffered_speech=300.0)
    feelings.init()
    rehearse()
    _first_start("a conversation process of hers ready")


async def room_library() -> None:
    """LiveKit's native library started (its threads, its network client, its media engine), by the one public way there is:
    a room asked for where none can be, a closed door of this Mac. Refused at once, before anything is sent. (Two seconds
    in all, should anything answer there: connect_timeout alone is per try, and the library tries again.) The library keeps
    a listener for the room it was asked for, and lets go of it only when it says no itself: a try that is ended by the
    two seconds, as on a slow Mac's first start, left it there, and every event of a talk was then an error in her log."""
    said = logging.getLogger("livekit")
    level = said.level
    room = rtc.Room()
    said.setLevel(logging.CRITICAL + 1)  # (its own words on that refusal: no error of anyone's)
    try:
        with contextlib.suppress(rtc.ConnectError, asyncio.TimeoutError):
            await asyncio.wait_for(room.connect("ws://127.0.0.1:9", "none", rtc.RoomOptions(connect_timeout=1.0)), 2.0)
        await asyncio.sleep(0.05)  # (its last words come a moment after)
    finally:
        if (listener := getattr(room, "_ffi_queue", None)) is not None:
            FfiClient.instance.queue.unsubscribe(listener)
        said.setLevel(level)


def rehearse() -> None:
    """The parts of a conversation made once and thrown away, while this process waits for one: the first of each reads
    code and settings a second one finds ready, and the page that was opening waited for it (0.1 s here, and 0.3 s for the
    first room LiveKit's library joins in a process: room_library). A conversation makes its own, on the settings of its
    moment. Her mind and her voice are not among them: making those reads a sign-in or a key, and what it finds (or does
    not) stays with the process, here hours before anybody comes."""
    with contextlib.suppress(Exception):
        asyncio.run(room_library())
    for part in (*((stt,) if os.environ.get("STT") != "off" else ()), turn_model, Workers,
                 lambda: relationship.recent(history_room(call=True)), lambda: Queen(channel="typed", mode="chat")):
        with contextlib.suppress(Exception):  # (what cannot be made says so in the conversation, as before)
            part()


# Two spare processes, ready for the next conversation. LiveKit's production default keeps one per CPU core (gigabytes
# held on a large Mac, and ten seconds before she could take a call after every start). On a small Mac too: with one, the
# second of two pages that open together (this Mac's and the phone's, after she restarts) waited 3 to 5 s for a new one.
# Never more than can still be used (Her.keep_ready): where two conversations are the most, two wait while none is open
# (230 MB more than one did), one while one is, and none while both are (230 MB less).
SPARE = 2
# Her health page (127.0.0.1:AGENT_PORT, "OK" once LiveKit knows her) is what the call page waits for before it
# opens a room: a room opened before she registered never gets her. A personal agent takes every call:
# LiveKit's production default refuses new calls above 0.7 CPU load, which the local models alone can reach. Its load
# is hers, never this Mac's CPU: at 0.99 of the CPU, other apps on a busy Mac still locked her out (with the
# load average above the core count, three calls in a row were refused, "no servers available").
#
# Every open page is a conversation and holds one of her processes, typed or not (one conversation, one path):
# about 0.28 GB and 2% of one core while he types or leaves it open (measured), so a page counts as one of
# MOST_CONVERSATIONS, never as a call. Her calls are bounded where his microphone turns one on (set_voice, MOST_CALLS:
# core/live.take_call). LiveKit's server gives no room to a worker whose load is at or above its target load (0.7,
# agents.target_load's default, the same in every LiveKit config here: livekit-server pkg/service/agentservice.go
# JobRequestAffinity), so her load tops out at FULL, below it: at FULL the worker itself says full (load_threshold) and
# the page says so and asks again by itself (call/ui app/api/token: worker_load at FULL). Before, each open page
# counted 0.3 as a call: three open pages reached 0.9, so a fourth page, typed or a call, never got her
# ("no servers available (received 1 responses)").
FULL = 0.65  # (call/ui/app/api/token/ready.ts FULL_LOAD is the same)
MOST_CONVERSATIONS = max(1, int(os.environ.get("VX_MOST_CONVERSATIONS", "12")))
MOST_CALLS = max(1, int(os.environ.get("VX_MOST_CALLS", "3")))  # (talking at once: a fourth waits, typing, and is said so)
# Seconds the first of her processes may take at a start: they load beside the one of the turn models (Her._inference_executor),
# and on a busy or small Mac each takes time from the other. No page waits for these, only vx (wait_agent), as long as this;
# it holds for a new process of hers until the turn models are ready too, also after she has taken her place.
TOGETHER = 360
HELLO_BEHIND = 30  # s after her first room opened at the latest, if her first hello has not ended by then (_spare_behind_hello)


def share(conversations: int) -> float:
    """Her load with this many conversations open (or said yes to): FULL once MOST_CONVERSATIONS are, else below it by at
    least one conversation's share (exactly FULL, never a rounding either side of it)."""
    return FULL if conversations >= MOST_CONVERSATIONS else FULL * conversations / MOST_CONVERSATIONS


def her_load(server: AgentServer) -> float:
    """Her own load for LiveKit: her conversations open or starting (Her.held), as a share of MOST_CONVERSATIONS, up to
    FULL. The same number goes to LiveKit's server (its affinity), her own availability check and her worker page
    (/worker, which the call page reads: ready.ts), so a page is told full exactly when she would refuse it."""
    try:
        return share(server.held())
    except AttributeError:  # (not serving yet, or not her server: nothing open)
        return 0.0


class Her(AgentServer):
    """LiveKit's AgentServer, with one count changed: her conversations, each counted once, whether running or said yes
    to and not started yet. LiveKit's own estimate (agents/worker.py _get_effective_load) counts a room it said yes to as
    a running one's share, or, with none running, as load_threshold / num_idle_processes: right after every start (when
    every open page joins again at the same moment) only two pages got her and the rest waited for the page's 20 s
    timeout. A job is running (active_jobs) a moment before its room stops being reserved (worker.py: launch_job, then
    the request task's end), so a room said yes to is known by its job (joining: her_request) and counted once."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.joining: set[str] = set()  # (the jobs whose rooms she said yes to and whose request has not ended)
        self.on_the_way: dict[str, str] = {}  # (job: room, from her yes until she has been in it, or her start failed)
        self.ending: dict[str, asyncio.Task] = {}  # (the starts nobody waits for any more, by job)
        self.making: set[asyncio.Task] = set()  # (make_room)
        self._turns = self._turns_ready = None  # (the process of LiveKit's turn models, and its getting ready)
        self._spare = None  # (how many of hers LiveKit keeps ready, while only the first loads: _connection_task)
        self._behind = None  # (_spare_behind_hello)

    @property
    def _inference_executor(self):
        return self._turns

    @_inference_executor.setter
    def _inference_executor(self, turns) -> None:
        """LiveKit makes the process of its turn models, waits until that is ready, and only then makes hers (worker.py run),
        though hers asks it nothing before somebody has spoken. Here they load beside each other, and she says she is there
        once hers are ready, the turn models still loading behind (_connection_task). tests/start_beside_test.py holds both
        to LiveKit's own start."""
        self._turns = turns
        if turns is None:
            return
        get_ready = turns.initialize

        async def beside() -> None:
            with contextlib.suppress(AttributeError):  # (another LiveKit: its own limit, and all of hers before her place)
                self._proc_pool._initialize_timeout = max(TOGETHER, self._proc_pool._initialize_timeout)
                # (one of hers before her place, not all she keeps ready side by side: the others right behind it)
                self._spare, self._proc_pool._default_num_idle_processes = self._proc_pool._default_num_idle_processes, min(
                    1, self._proc_pool._default_num_idle_processes)
            self._turns_ready = asyncio.create_task(get_ready())
            self._turns_ready.add_done_callback(lambda task: task.cancelled() or task.exception())
        turns.initialize = beside

    async def _connection_task(self) -> None:
        """Her place at LiveKit's server, taken once her own process is ready: the turn models go on loading behind it, as
        her hello asks them nothing (a turn heard before they are ready waits for them up to LiveKit's 3 s, then ends on the
        quiet alone: turn_detector predict_end_of_turn). Where they cannot get ready her start ends with that error, as
        LiveKit's own does, but never under a talk going on: then once no room is hers (vx keep brings her back whole), each
        turn till then ending on the quiet alone, as when that process ends later. A place refused for good says so at
        once. The others of hers she keeps ready begin loading behind her first hello (beside, _spare_behind_hello)."""
        if self._spare is not None:
            self._behind = asyncio.ensure_future(self._spare_behind_hello())
        there = asyncio.ensure_future(super()._connection_task())
        try:
            if self._turns_ready is not None:
                await asyncio.wait((there, self._turns_ready), return_when=asyncio.FIRST_COMPLETED)
                if self._turns_ready.done() and not self._turns_ready.cancelled() and (failed := self._turns_ready.exception()):
                    if self.held() or self.active_jobs:
                        logging.getLogger("viventium.agent").warning("her turn models failed (%s): she ends once no room is hers",
                                                                     type(failed).__name__)
                    while self.held() or self.active_jobs:  # (a room they left is one too: it waits for
                        # their return, and while it stands an error raised now would take her place and not end her)
                        await asyncio.sleep(1)
                    raise failed
                with contextlib.suppress(AttributeError):
                    self._proc_pool._initialize_timeout = self._initialize_process_timeout
            await there
        except BaseException:  # (a stop ends the turn models while they load too, as before)
            for task in (there, self._turns_ready, self._behind):
                if task is not None:
                    task.cancel()
            with contextlib.suppress(BaseException):  # (her connection closed before the error goes on)
                await there
            raise

    async def _spare_behind_hello(self) -> None:
        """The others of hers she keeps ready begin loading once her first hello has ended (the first speech_done in her
        record since she took her place), at the latest HELLO_BEHIND s after her first room opened: on a small Mac they
        would take time from it. LiveKit's own refill as her first room takes the one ready is as before."""
        done = b'"kind": "speech_done"'
        try:
            try:
                seen = TURNS.stat().st_size
            except OSError:
                seen = 0
            opened = None
            while True:
                await asyncio.sleep(0.5)
                if opened is None and self.active_jobs:
                    opened = time.monotonic()
                if opened is not None and time.monotonic() - opened > HELLO_BEHIND:
                    return
                try:  # (only what is new since the last look, with the end of what was there, where a line may be cut)
                    with open(TURNS, "rb") as f:
                        if f.seek(0, 2) < seen:
                            seen = 0  # (a new record: from its start)
                        f.seek(at := max(0, seen - len(done) + 1))
                        said = f.read()
                except OSError:
                    continue
                if done in said:
                    return
                seen = at + len(said)
        finally:  # (whatever ends it: her count back as LiveKit had it)
            if self._spare is not None:
                self._proc_pool._default_num_idle_processes, self._spare = self._spare, None

    def held(self) -> int:
        """Her conversations: a room nobody of his is in now (a phone locked in a pocket: apart, or one she is closing)
        is none, so it never keeps a page waiting."""
        running = {info.job.id: room_name(info) for info in self.active_jobs}
        starting = max(0, self._reserved_slots - len(self.joining.intersection(running)))
        return sum(conversation.left_alone(room) is None for room in running.values()) + starting

    def keep_ready(self) -> None:
        """How many spare processes to keep, told to LiveKit's pool as a room is said yes to. LiveKit counts it by itself
        only once the room has its process, after the pool has already made a new one, and it never takes one back
        (worker.py _load_task, ipc/proc_pool.py _main_task)."""
        with contextlib.suppress(AttributeError):  # (another LiveKit: its own count, a moment later)
            self._proc_pool.set_target_idle_processes(max(0, min(SPARE, MOST_CONVERSATIONS - self.held())))

    def _get_effective_load(self) -> float:
        try:
            return share(self.held())
        except AttributeError:  # (another LiveKit: its own count; tests/capacity_test.py names the one this is for)
            return super()._get_effective_load()

    async def _invoke_load_fnc(self) -> float:
        """LiveKit's own look at her load (twice a second, and before each yes), and its server told at once when a place came
        free: it hears of that every 1.5 s only (UPDATE_STATUS_INTERVAL), and a room opened in between never got her."""
        with contextlib.suppress(Exception):
            self.look_after_starts()
        load, was = await super()._invoke_load_fnc(), self._worker_load
        if load < FULL <= was:
            self._worker_load = load
            await self._update_worker_status()
        return load

    def look_after_starts(self) -> None:
        """A start that failed is told to its page, which waits for her (core/live.py coming). One whose page has gone
        meanwhile is ended: a small Mac kept a process for each time its page was loaded again."""
        running = {info.job.id: room_name(info) for info in self.active_jobs}
        for job, room in list(self.on_the_way.items()):
            if job not in running and job not in self.joining:
                del self.on_the_way[job]
                conversation.not_coming(room)
        for job, room in running.items():
            if job not in self.ending and conversation.never_opened(room):
                process = self._proc_pool.get_by_job_id(job)
                if process is not None:
                    self.ending[job] = asyncio.create_task(process.aclose())
        for job in [job for job in self.ending if job not in running]:
            del self.ending[job]


def room_name(info) -> str:
    return getattr(getattr(info.job, "room", None), "name", "") or ""


DECIDES = 20  # s: what his last seconds in a room still decide is decided by then (call's over)


async def make_room() -> None:
    """A small Mac keeps one or two of her processes at once (MOST_CONVERSATIONS): with one more open now, the room she
    has waited in longest for a return is ended, once nothing he said there is still being decided. The page that came
    does not wait for that."""
    while True:
        alone = sorted((since, name) for name in map(room_name, server.active_jobs)
                       if (since := conversation.left_alone(name)) is not None)
        if not alone or server.held() + len(alone) <= MOST_CONVERSATIONS:
            return
        since, name = alone[0]
        if (still := since + DECIDES - time.time()) > 0:
            await asyncio.sleep(min(still, 2))
            continue
        async with api.LiveKitAPI() as lk:
            with contextlib.suppress(Exception):  # (it ended meanwhile)
                await lk.room.delete_room(api.DeleteRoomRequest(room=name))
        await asyncio.sleep(2)  # (her process there ends)


async def her_request(request: JobRequest) -> None:
    """LiveKit's own answer to a room (accept), with its job known as joining until its request has ended: the same
    moment LiveKit stops reserving it (its done callback runs first, then this one, with nothing in between)."""
    server.joining.add(request.id)
    task = asyncio.current_task()
    if task is not None:
        task.add_done_callback(lambda _task: server.joining.discard(request.id))
    server.keep_ready()
    room = server.on_the_way[request.id] = request.room.name
    conversation.coming(room)
    try:
        await request.accept()
    except BaseException:
        conversation.not_coming(room)
        raise
    making = asyncio.create_task(make_room())
    server.making.add(making)
    making.add_done_callback(lambda task: (server.making.discard(task), task.cancelled() or task.exception()))


server = Her(setup_fnc=prewarm, host="127.0.0.1", port=int(os.environ.get("AGENT_PORT", "8870")),
             # A start that is ended begins again from nothing. 10 s (the SDK's), 30 and 60 each ended one that was only
             # slow, the last on an 8 GB Mac again and again, so she never came. Three minutes: one that hangs still ends.
             # Whoever waits for a start waits longer (tests/slow_start_test.py: her page, vx wait_agent).
             initialize_process_timeout=180,
             load_threshold=FULL, load_fnc=her_load, num_idle_processes=min(SPARE, MOST_CONVERSATIONS))
server.on("worker_registered", lambda *_: state.first_start("her agent registered"))


if __name__ == "__main__" and sys.argv[1:2] == ["start"]:
    # Her own process takes the calls and holds none: what a talk needs (her mind, her voice, her hearing, most of what this file
    # loads) is loaded by a conversation's process alone, which runs this file whole and begins only once this one has loaded.
    # LiveKit hands it the talk by name, so here the name is enough.
    @server.rtc_session(on_request=her_request)
    async def call(ctx: JobContext) -> None:
        raise RuntimeError("a talk is held by a conversation's own process")

    _first_start("her voice's code loaded")  # (her own start: everything above, before LiveKit's processes)
    conversation.coming(None)
    cli.run_app(server)
    sys.exit()

from livekit.plugins import silero  # noqa: E402
from brain import fastmind, feelings, greeting, memory_tools, xperfect  # noqa: E402
from brain import prompts as ledger  # noqa: E402
from brain.queen import MIND_FAILED, TOOL_STEPS, Queen, Workers, _speech_now, _spoke, broke_off, code_pieces, drafts, go_on, history_room, mind_silent_words, put_in_chat, queen_llm, speakable, unbroken, voice_only, written_call  # noqa: E402
from core import attachments, brain_trace, chat_notes, clock, jobs, last_lines, life, relationship, schedules  # noqa: E402
from core import chatgpt_responses, page_sound, tooltrace  # noqa: E402
from core.downloads import voice_notice  # noqa: E402
from core.offloop import OrderedIO  # noqa: E402
from core.plan_hearing import listens, of_a_key  # noqa: E402
from core.realtime_voice import tells  # noqa: E402
from call.mode import switch_mode  # noqa: E402
from call.no_network import reach_this_mac, stays  # noqa: E402
from call.voice_key import VoiceKey  # noqa: E402
from call import mac_voice, soul  # noqa: E402
from speech import live as live_voice  # noqa: E402
from brain import live_mind  # noqa: E402
from speech import delivery, sounds  # noqa: E402
from speech.factory import stt, tts  # noqa: E402
from call.ears import FirstWords, Turns, ears as without_fillers, last_words, open_line, wake as wake_hearing  # noqa: E402  (no made-up "thank you" from a sound: call/ears.py)
from call.ears import listen_for_turns, warm_listener  # noqa: E402

disk = OrderedIO()
FIRST_START = {"page_ready": "her page ready", "greeting": "her hello begins", "greeting_segment_start": "her hello sounds"}


def record(kind: str, **fields) -> None:
    if kind in FIRST_START and fields.get("first", kind != "greeting") and not fields.get("index"):  # (its first words alone)
        disk.submit(state.first_start, FIRST_START[kind], time.time())  # (written in the app's first start only: core/state.py)
    fields = brain_trace.fields(fields)
    # Capture the event's time, context and values now, not when a slow disk gets to it.
    line = json.dumps({"t": round(time.time(), 3), "kind": kind, **fields}, default=str) + "\n"
    disk.submit(_record, line)


def stands_still(note) -> None:
    """Into her record: each time a conversation's process stood still for a tenth of a second or more, a hole in what she says.
    LiveKit measures it, and is silent where the Mac gave the process no processor (taken): there is no code to mend then, but
    what began beside her can be read off the rows around it. A few numbers, and the library it was loading, if one."""
    watch = loop_monitor.get_monitor(asyncio.get_running_loop())
    if hasattr(watch, "_on_report"):  # (LiveKit's own place for one who watches)
        watch._on_report = lambda still: note(
            "stood_still", s=round(still.duration, 3), cpu=round(still.cpu_time, 3), watch_late=round(still.watchdog_gap, 3),
            taken=still.process_descheduled, loading=still.importing)


def _record(line: str) -> None:
    with state.closed_file(TURNS, "a") as f:  # (his alone from the start: core/state.py)
        f.write(line)


# LiveKit's own timing knobs, at their values here unless a profile line or a measurement run sets them (tests/call_test.py's
# speed, pauses, clauses and barge scenarios on the bench): the quiet after his voice before his words go to Whisper
# (VAD_SILENCE), the end-of-turn waits (TURN_MIN_DELAY, LiveKit's 0.5 s; TURN_MAX_DELAY, 1.5 s here, when the turn model is
# unsure) and how long his voice over hers must last to stop her (BARGE_IN_MIN, 0.15 s here, LiveKit's 0.5 s; what counts
# as his voice: call/ears.py _voice_over_hers). Each is chosen by the bench's numbers and his own microphone, never by guess.
TIMING = {name: float(os.environ.get(name, default)) for name, default in
          (("VAD_SILENCE", "0.55"), ("TURN_MIN_DELAY", "0.5"), ("TURN_MAX_DELAY", "1.5"), ("BARGE_IN_MIN", "0.15"))}
# His words' timing for a turn whose reply will be drafted (Queen.drafting: her mind is asked at his words' transcript):
# they go to Whisper after 0.35 s of quiet, so her mind is asked about 0.2 s sooner, while his turn ends no sooner than
# 1.0 s after his last word, later than before, so she cuts in less (bench: "pauses" kept as 2 turns where the old
# timing made 6), and free, since her draft is already on its way. Each turn he starts gets one or the other
# (drafts_his_turn, time_his_words), so a turn with no draft (Quiet, Listen, her backup answering, a result untold or being
# told, or one he starts while she speaks) keeps exactly the old timing and is never answered later than before.
# A draft thrown away at his turn's end (his last words differ, or her context changed) costs that turn the 0.17 s
# between the two waits. A profile's own VAD_SILENCE or TURN_MIN_DELAY line sets that value for every turn.
DRAFTED_TIMING = {name: float(os.environ.get(name, default)) for name, default in
                  (("VAD_SILENCE", "0.35"), ("TURN_MIN_DELAY", "1.0"))}
# LiveKit's own limits on drafts (preemptive generation), set on purpose: a turn of his up to 60 s is drafted (LiveKit's
# default 10 s left long turns without one), and up to 6 drafts in
# one turn (one each time he pauses 0.35 s or more and goes on; LiveKit's default 3; each one past the last is a paid
# request thrown away, counted on the bench: tests/timeline.drafts).
DRAFTING = {"enabled": drafts(), "max_speech_duration": 60.0, "max_retries": 6}
# How often the open conversation says it is still open (core/live.py: one not refreshed for FRESH, 60 s, is gone, and
# the menu bar's dot with it).
BEAT_EVERY = 20.0


def drafts_his_turn(queen, speech) -> bool:
    """Whether the turn he starts now will be drafted: her side would draft it (Queen.drafting), and no reply of hers is
    under way (her current speech, `speech`). LiveKit drafts nothing while her current speech is on and not interrupted
    (agent_activity.on_preemptive_generation), and when he talks over her it pauses her speech first, so a turn he starts
    over her gets no draft at his words' transcript (bench: 3 of the 30 speed turns, each one he began while she
    spoke). Such a turn keeps the old timing."""
    under_way = speech is not None and not speech.interrupted and not speech.done()
    return queen.drafting() and not under_way


def time_his_words(drafted: bool, vad, session) -> dict:
    """His words' timing for the turn he is starting, by whether its reply will be drafted: Silero's quiet before Whisper
    hears them and LiveKit's least wait before his turn is over (both LiveKit's own live options). Which it gave."""
    use = {**TIMING, **DRAFTED_TIMING} if drafted else TIMING
    vad.update_options(min_silence_duration=use["VAD_SILENCE"])
    session.update_options(endpointing_opts={"min_delay": use["TURN_MIN_DELAY"]})
    return {"drafted": drafted, "vad_silence": use["VAD_SILENCE"], "min_delay": use["TURN_MIN_DELAY"]}


async def update_voice_instructions(queen: Queen, on: bool) -> None:
    # Updating instructions warms the call's process with the session's current tools.
    # Give it the right set now so the first request can reuse that process.
    instructions = await asyncio.to_thread(queen._compose_instructions)
    await queen.update_tools(([put_in_chat, go_on] if on else [])
                             + [t for t in queen.tools if getattr(t, "id", None) not in ("put_in_chat", "go_on")])
    await queen.update_instructions(instructions)


# Seconds his microphone may stay muted, or the page out of view, with nothing from him (his words, a typed turn, the
# microphone switched, the page back in view) before he may have left the call (away): a result is then also sent on
# Telegram, and told only once Telegram confirms it. 25 minutes is the longest muted stretch measured that ended back in
# the same call, with half again as margin. No out-of-view stretch has been measured
# yet (the page's viv.seen is new), so a hidden page waits the same. Few stretches back it: change it here.
AWAY_AFTER = 25 * 60
HEARING_STAYS = 120  # s: how long her hearing, once woken, is left as it is (call/ears.py wake)
HEARING_COLD = 30 * 60  # s: with nothing heard for so long it is woken as they begin to speak (sooner, a short word would only wait behind it)
WORDS_ARRIVE = 10.0  # s: for what their page or phone kept of their first words, up to 90 s of sound (LiveKit gives it 3); as long again to open it
SPEAKS_FIRST = 0.4  # s: how long her greeting waits for somebody who speaks right at their tap (they_speak_first)
HELLO_QUIET = 60.0  # s: Talk on by itself after her very first hello, with no word of theirs: off again (hears_answer)
NO_WORDS = 3.0  # s: and, once a sound at the tap is over, for words in it
PICKS_UP = 2.0  # s: how long her written line on a return leaves room for what they typed or pressed before she was there
WRITES_FOR = 5.0  # s: and how long after that one still being written is waited for
HEARING_COMES = 90  # s: as long as their page keeps a press on Talk while her hearing loads (call/ui/lib/native-call.ts EARS_MS)
GREETING_REST = 600  # s: a greeting written while her page opens that failed is not tried again sooner (a mind at its limit)
VOICE_REST = 2.0  # s between two tries of a voice that failed, twice as long each time, up to a minute (voice_back)
DEAF_GAP = 20.0  # s between two failures of one loss of her hearing, at most: a try of 10 s and its rests
DEAF_SPOKE = 60.0  # s: the same, when somebody spoke in between and was not heard (a hearing asked only when somebody speaks)
DEAF_OVER = 600.0  # s without a failure: what was told about that loss is over with it, the next one is told again
DEAF_AFTER = 3.0  # s her hearing fails before whoever talks is told (a short break heals by itself: nobody is alarmed)
HEARING_LINES = {"late": "Still working out what you said. You can also type.",  # (the page's own: use-hearing-late.ts)
                 "lost": "That did not come through. Please type it, or say it again."}
WORDS_DUE = 6.0  # s behind their voice, at most, for a word of it from a line that is open all the time (its last one takes up to 2.5)
A_SENTENCE = 1.0  # s of one voice, by the voice detection: a cough or a door has less
TOLD_LATE = 5  # s: LiveKit tells her of a page that is back, and shows no track, up to 3 s after it is
COMES_BACK = 8  # (seconds she waits in a room she found empty: LiveKit's own full rejoin takes a page 2 to 4)


def turn_model():
    choice = os.environ.get("TURN", "")
    if choice == "stt":
        return "stt"
    if choice == "audio":
        return inference.TurnDetector(version="v1-mini")
    if EnglishModel is None or MultilingualModel is None:
        return inference.TurnDetector(version="v1-mini")
    language = os.environ.get("STT_LANGUAGE", "")
    multiple = os.environ.get("TURN_MODEL") == "multilingual" or (language and not language.startswith("en"))
    try:
        from huggingface_hub import hf_hub_download
        from livekit.plugins.turn_detector.models import HG_MODEL, MODEL_REVISIONS, ONNX_FILENAME
        if not language:
            hf_hub_download(HG_MODEL, "languages.json", revision=MODEL_REVISIONS["multilingual"], local_files_only=True)
        wanted = "multilingual" if multiple else "en"
        hf_hub_download(HG_MODEL, ONNX_FILENAME, subfolder="onnx", revision=MODEL_REVISIONS[wanted], local_files_only=True)
    except Exception:
        return inference.TurnDetector(version="v1-mini")
    threshold = os.environ.get("TURN_THRESHOLD")
    if multiple:
        return MultilingualModel(unlikely_threshold=float(threshold) if threshold else
                                 0.03 if not language or language.startswith("en") else None)
    # Keep the measured English threshold. Both runners already stand in LiveKit's inference process.
    english = EnglishModel(unlikely_threshold=float(threshold or "0.08"))
    if language:
        return english
    return Turns(english, lambda: MultilingualModel(unlikely_threshold=float(threshold) if threshold else None))


def reads_pictures(payload: str) -> bool:
    """Whether the page's ask for her files says it reads which are pictures: its payload {"pictures": true}."""
    try:
        asked = json.loads(payload or "{}")
    except ValueError:
        return False
    return isinstance(asked, dict) and asked.get("pictures") is True


class FilesTold:
    """Which files she offered in the conversation, for her page (its FileLink draws a link of hers as a file only for
    these, once it knows them: call/ui lib/offered-files.ts). The page's ask is the truth (answer: the whole set, from
    the record): it asks once it listens, after a reconnect, and whenever a link names an id it does not know, so a word
    of hers it missed heals itself. Her words are hints sent as they come: the whole set when she joins (whole), each new
    offer (tell), and before her words name a file it does not know of, the record read again and the whole set (named).
    Nothing is ever counted as delivered; the record is read again only for an id not in what it last read; a telling
    that fails is noted, never in the way of what she shows."""

    def __init__(self, send, note) -> None:
        self.send, self.note, self.known = send, note, set()

    async def _read(self) -> tuple[list[str], list[str]]:  # (her offers, and which of them are pictures)
        ids, pictures = await asyncio.to_thread(lambda: (attachments.offered(), attachments.offered_pictures()))
        self.known = set(ids)
        return ids, pictures

    async def answer(self, payload: str = "") -> str:  # (the page's ask, RPC "viv.files")
        """Her whole set, in the shape the asking page reads: {ids, pictures} for a page that says it reads pictures
        (its ask's payload {"pictures": true}: call/ui lib/offered-files.ts ASK), else the plain list of ids. A page
        opened before an update keeps its own code until it is reloaded, and a page from before pictures sends nothing
        and reads only a list (release 60: such a page asked again every half second for 4 minutes)."""
        ids, pictures = await self._read()
        self.note("files_asked", files=len(ids))
        return json.dumps({"ids": ids, "pictures": pictures} if reads_pictures(payload) else ids)

    async def whole(self) -> None:
        try:
            ids, pictures = await self._read()
        except Exception as e:  # noqa: BLE001 (the page asks for it)
            self.note("error", source="files told", error=f"{type(e).__name__}: {str(e)[:160]}")
            return
        await self.tell(ids, whole=True, pictures=pictures)

    async def tell(self, ids, whole: bool = False, pictures=()) -> None:
        try:
            await self.send(json.dumps({"ids": list(dict.fromkeys(ids)), "whole": whole,
                                        "pictures": list(dict.fromkeys(pictures))}))
        except Exception as e:  # noqa: BLE001 (the page's ask heals it)
            self.note("error", source="files told", error=f"{type(e).__name__}: {str(e)[:160]}")

    async def named(self, ident: str) -> None:  # (her words name this file: the record read again only if unknown)
        if ident not in self.known:
            await self.whole()


Reaction = Literal["heart", "laugh", "night", "party", "thanks", "thinking", "wave", "wow", "yes"]


def file_tools(room: str, channel, files: FilesTold, show, note):
    @function_tool()
    async def send_gif(context: RunContext, reaction: Reaction) -> ToolResult:
        """Send a playful animated reaction in this chat when it fits."""
        from settings import store
        if reaction not in get_args(Reaction) or store.remembered().get("gif_replies") is not True:
            raise ToolError("That GIF is not available.")
        path = ROOT / "call/ui/public/reactions" / f"{reaction}.gif"
        try:
            ref = await asyncio.to_thread(attachments.reference, str(path))
        except (OSError, ValueError):
            raise ToolError("That GIF is not available.") from None
        if ref["path"] != str(path) or store.remembered().get("gif_replies") is not True:
            raise ToolError("That GIF is not available.")
        await show_file(ref, room, channel(), files, show, note, first=True)
        return ToolResult("GIF sent.", reply_required=False)

    @function_tool()
    async def send_file(context: RunContext, path: str) -> ToolResult:
        """Give the user a file to download in this chat, on a call or while typing.

        Use this directly for an existing file with a known exact path, including an older send without an offer ID.

        Args:
            path: The full path the user or a Worker gave you. The file must already exist.
        """
        queen = getattr(getattr(context, "session", None), "current_agent", None)
        try:
            where = str(Path(path).expanduser().absolute())
        except RuntimeError:  # ("~45", "~$report.docx": no such home on this Mac, so no file of it here)
            raise ToolError("That file is not available.") from None
        if isinstance(queen, Queen) and await queen.worker_offer("", context.speech_handle, where):
            return ToolResult("The file is already available to download in this chat.", reply_required=not await _spoke(context))
        try:
            ref = await asyncio.to_thread(attachments.reference, path)
        except (OSError, ValueError) as error:
            raise ToolError(str(error)) from None
        if isinstance(queen, Queen) and await queen.worker_offer(ref["sha256"], context.speech_handle):
            return ToolResult("The file is already available to download in this chat.", reply_required=not await _spoke(context))
        return await present(context, ref, first=True)

    @function_tool(description=ledger.shipped("modes/resend_file"))
    async def resend_file(context: RunContext, offered_id: str) -> ToolResult:
        """Send an offered file again.

        Args:
            offered_id: The id of a file already offered in the conversation. Use it to send that exact file again.
        """
        try:
            ref, _ = await asyncio.to_thread(attachments.resendable_file, offered_id)
        except (OSError, ValueError) as error:
            raise ToolError(str(error)) from None
        return await present(context, ref)

    async def present(context: RunContext, ref: dict, first: bool = False) -> ToolResult:
        await show_file(ref, room, channel(), files, show, note, first=first)
        return ToolResult("The file is available to download in this chat.", reply_required=not await _spoke(context))

    from core.gifs import Replies
    return [send_file, resend_file, Replies(send_gif, Reaction, lambda ref: show_file(ref, room, channel(), files, show, note, first=True))]


async def show_file(ref: dict, room: str, channel: str, files: FilesTold, show, note, *, first: bool) -> None:
    link = attachments.link(ref)
    recorded = {}
    if first and "worker_result" in ref:
        recorded = await asyncio.to_thread(attachments.result_offers, [ref["worker_result"]])
    if recorded.get(ref["sha256"]) != ref:
        relationship.append("assistant", link, channel=channel, call_id=room, files=[ref] if first else None)
    files.known.add(ref["id"])
    await files.tell([ref["id"]], pictures=[ref["id"]] if attachments.picture(ref) else [])  # (before its link; a
    # failure is noted, and its link still goes out)
    await show(link)
    note("file_offered", id=ref["id"], name=Path(ref["path"]).name)


def mac_participant(identity: str) -> bool:
    # The local token route assigns this prefix after checking the page's origin.
    return identity.startswith("voice_assistant_user_mac_")


def his_page(person) -> bool:
    """A page of theirs that shows her face: on this Mac, or the iPhone's (typed by the token route); never a call leg."""
    return mac_participant(person.identity) or (person.identity.startswith("voice_assistant_user_phone_")
                                                and not (getattr(person, "attributes", None) or {}).get(LEG_OF))


def whose(identity: str | None) -> str | None:
    """Whose microphone this person's is, typed by the token route (call/ui/app/api/token/route.ts), never a name: "page",
    his page on this Mac; "voice", her voice in the menu bar (call/mac_voice.py); "phone", the route's only other caller.
    None: nobody followed yet."""
    if not identity:
        return None
    if identity.startswith("voice_assistant_user_mac_"):
        return "page"
    return "voice" if identity.startswith("voice_assistant_user_voice_") else "phone"


def on_this_mac(identity: str | None) -> bool:
    """Whether this person's microphone is this Mac's: his page on this Mac, or her voice in the menu bar
    (call/mac_voice.py, whose room or leg the token route signs as voice_assistant_user_voice_*); not his phone's. Typed by
    the route, never a name. Approvals still go only to a page (mac_participant): her voice in the menu bar has no screen."""
    return whose(identity) in ("page", "voice")


LEG_OF = "viv.leg_of"  # (a call leg's page, signed into its token by this Mac's token route: call/ui/app/api/token/route.ts)
INITIAL_MODE = "viv.initial_mode"


class PageLines(soul.Played):
    """Give each chat answer its LiveKit generation id before its first word. The eventual
    conversation item and the text stream have different ids, even for one answer."""

    def __init__(self, queen, show, next_in_chain=None):
        super().__init__(show, next_in_chain=next_in_chain)
        self.queen, self.stamped = queen, False

    class Written(soul.io.TextOutput):
        """A reply shown while the preceding answer finishes still goes into
        LiveKit history on its turn. Do not publish the same step twice."""

        async def capture_text(self, text):
            speech = _speech_now()
            if speech is None or getattr(speech, "_shown_step", None) != speech.num_steps:
                await (getattr(speech, "_page_stream", None) or self.next_in_chain).capture_text(text)

        def flush(self):
            if output := getattr(speech := _speech_now(), "_page_stream", None):
                speech._page_stream = None
                output.flush()
                asyncio.create_task(output.next_in_chain.aclose())
            else:
                self.next_in_chain.flush()

    def connect(self, output, room):
        self.room = room
        output.transcription = self.Written(label="page", next_in_chain=output.transcription)
        if audio := output.audio:
            @audio.on("playback_started")
            def started(event):
                if speech := self.queen.session.current_speech:
                    speech._played = event.created_at

            forward = audio.capture_frame

            async def capture(frame):
                if not getattr(_speech_now(), "_text_only", False):
                    await forward(frame)
            audio.capture_frame = capture

    @staticmethod
    def key(speech):
        key = f"{speech.id}_{speech.num_steps}"
        if parent := attachments.line_key(getattr(speech, "_typed_line", "")):
            key += ":" + parent
        return key

    def keep(self, speech, text, *, channel="typed", at=None):
        # Listen can cancel the sound after the words reached the page.
        # Give it a stable item now, before LiveKit commits the same step.
        if text.strip() and not speech.interrupted and not written_call(text, self.queen._tool_ids(), self.queen.his_words()):
            key = self.key(speech) if at is None else getattr(speech, "_page_line", "")
            item = "item_" + speech._generation_id
            row = relationship.append("assistant", unbroken(text), channel, call_id=self.queen.call_id,
                                      item=item, reply=key, once=True, at=at)
            if row:
                speech._saved_page = (speech.num_steps, item, row)
                return item

    def publisher(self, speech):
        from livekit.agents.voice.room_io._output import _ParticipantStreamTranscriptionOutput
        return _ParticipantStreamTranscriptionOutput(room=self.room, participant=self.room.local_participant.identity,
                                                      attributes={"viv.turn": self.key(speech)})

    async def ahead(self, speech, text):
        # One publisher for the entire step even if its sound starts halfway.
        output = self.publisher(speech)
        pieces = self.queen._writing.get(speech, {}).setdefault("shown", [])
        start = len(pieces)
        try:
            async for piece in text:
                if piece and not speech.interrupted:
                    pieces.append(piece)
                    await output.capture_text(piece)
            if len(pieces) > start:
                self.keep(speech, "".join(pieces[start:]))
        finally:
            output.flush()
            await output.aclose()

    def synchronizer(self):
        output = self.queen.session.output.transcription
        if isinstance(output, self.Written):
            output = output.next_in_chain
        return getattr(output, "_synchronizer", None)

    def finish_in_text(self, speech):
        """End only the sound. Interrupting the reply would also cancel its writing and tools."""
        speech._text_only = True
        if sound := getattr(speech, "_making_sound", None):
            sound.cancel()
        session = self.queen.session
        if session.current_speech is not speech or not session.output.audio_enabled or not (audio := session.output.audio):
            return
        if not getattr(speech, "_typed_line", None) and (sync := self.synchronizer()) and sync.enabled:
            segment = sync._impl
            if not segment.text_input_ended:
                segment.end_text_input()
            if not segment.audio_input_ended:
                segment.end_audio_input()
            segment.mark_playback_finished(playback_position=0, interrupted=False)
            sync.set_enabled(False)
        audio.clear_buffer()

    def line(self):
        speech = _speech_now(self.queen)
        # A spoken turn or a due reminder can take the synchronizer while this answer is still being written.
        if getattr(speech, "_typed_line", None) and not getattr(speech, "_page_only", False) and hasattr(self, "room"):
            if self.queen.session.current_speech is speech and (sync := self.synchronizer()):
                sync.set_enabled(False)
            speech._page_line = self.key(speech)
            if getattr(speech, "_shown_step", None) != speech.num_steps:
                speech._page_stream = soul.Played(self._show, next_in_chain=self.publisher(speech))
                return speech._page_stream.line()
            return super().line()
        typed = getattr(speech, "_typed_line", None) or getattr(speech, "_text_only", False)
        on_page = typed or self.queen.mode == "chat" or getattr(speech, "_page_only", False) is True
        # A typed answer is read at writing speed. Pacing it to the sound would
        # also drop its ending when the next line clears the audio buffer.
        sinks = self.queen.session.output
        if sync := self.synchronizer():
            # A result in Quiet can keep speaking across the next typed question.
            # Show it at its start so its captions cannot follow a later answer.
            telling = getattr(self.queen, "telling", None)
            result = telling and telling[0] is speech and self.queen.call_mode == "wing"
            sync.set_enabled(sinks.audio_enabled and not typed and not result)
        if on_page or self.stamped:
            key = self.key(speech) if speech and on_page else ""
            output = sinks.transcription
            while output and not hasattr(output, "set_attributes"):  # through LiveKit's synchronizer
                output = output.next_in_chain
            if output:
                # The same number reaches the live page and its saved history (one-bubble.ts).
                output.set_attributes({"viv.turn": key} if key else {})
                self.stamped = bool(key)
                if speech:
                    speech._page_line = key
        return super().line()


def room_options() -> room_io.RoomOptions:
    """Her session's room: his typed messages come through the shared intake (core/attachments.Inbox), in the order he
    sent them; and LiveKit's own close when the person it follows leaves is hers (His.closes), so a call leg hanging up
    never closes the page's conversation."""
    return room_io.RoomOptions(text_input=False, close_on_disconnect=False,
                               audio_input=room_io.AudioInputOptions(pre_connect_audio_timeout=2 * WORDS_ARRIVE))


class His:
    """One him in one room (one conversation, one path): his page, and any call leg of it, a second connection of his
    (the phone's native call) whose token this Mac's token route signed with the page's identity (LEG_OF). Typed in the
    token, never read from a name. The page keeps the typed chat, files, Stop and sound; her ears follow a leg while it
    publishes a microphone, else the page. Read from the room each time; only the page is remembered."""

    def __init__(self, room, session_room_io) -> None:
        self.room, self.room_io = room, session_room_io  # (a callable: her session's room input, once she has started)
        self._page: str | None = None
        self._ears: str | None = None
        self.started = None  # signed phone binding whose first microphone was admitted
        self.requested = set()  # older tokens can make their initial choice by RPC

    def page(self) -> str | None:
        """His page: the first person her session linked (LiveKit's own pick), remembered once; a leg linked first (she
        joined while its call was on) names it."""
        if self._page is None:
            with contextlib.suppress(Exception):
                person = self.room_io().linked_participant
                if person is not None:
                    self._page = (person.attributes or {}).get(LEG_OF) or person.identity
                    self._ears = person.identity
        return self._page

    def leg(self, person) -> bool:
        page = self.page()
        return (page is not None and person.identity != page and person.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                and (person.attributes or {}).get(LEG_OF) == page)

    def people(self) -> list:  # (his page and its legs, in the room now; before she links anyone, anyone but an agent)
        if self.page() is None:
            return [p for p in self.room.remote_participants.values() if p.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT]
        return [p for p in self.room.remote_participants.values() if p.identity == self.page() or self.leg(p)]

    def counts(self, identity: str) -> bool:  # (what he asks from the room, from his page or a leg of it: Talk, Quiet or Listen)
        return any(p.identity == identity for p in self.people())

    def sources(self) -> list:
        # A signed start that is invalid, competing or not yet checked must
        # never start audio under the saved default. Keep an existing call.
        people = self.people()
        if self.started is not None:
            for p in people:
                if PhoneOutput.binding(p) == self.started and _microphone(p):
                    return [p]
        return [p for p in people if INITIAL_MODE not in (p.attributes or {})
                and (not self.requested or PhoneOutput.binding(p) not in self.requested)]

    def microphone(self, muted: bool = False) -> bool:  # (a published microphone track of his, not muted unless muted)
        return any(_microphone(p, muted_too=muted) for p in self.sources())

    def brings_words(self) -> bool:  # (his microphone comes with what was said before it reached her: call/ears.py FirstWords)
        return any(AudioTrackFeature.TF_PRECONNECT_BUFFER in t.audio_features for p in self.sources() for t in p.track_publications.values())

    def ears(self) -> str | None:  # (whom her ears follow: a leg of his page while it publishes a microphone, else the page)
        return next((p.identity for p in self.sources() if self.leg(p) and _microphone(p)), self.page())

    def phone_audio(self) -> bool:
        if self.room.metadata == "viv.native-audio.v1":
            return True
        # The Mac menu bar is also a leg. Only the paired phone has the signed reply binding.
        person = self.room.remote_participants.get(self.ears())
        return person is not None and self.leg(person) and PhoneOutput.binding(person) is not None

    def follow(self) -> str | None:
        """Her ears (her speech-to-text, and his spoken lines' identity) to whom they follow now: LiveKit's own switch
        (RoomIO.set_participant). Back to the page when a leg stops publishing or leaves. The one moved to, or None."""
        if self.page() is None or (to := self.ears()) == self._ears:
            return None
        self._ears = to
        self.room_io().set_participant(to)
        return to

    def closes(self, person) -> bool:
        """Whether this person leaving ends the conversation: the last of his, gone for one of LiveKit's own closing
        reasons (its close_on_disconnect rule, kept here); an abrupt drop still waits for a reconnect, as before."""
        if self.page() is None or not (person.identity == self.page() or self.leg(person)):
            return False
        if person.disconnect_reason not in room_io.types.DEFAULT_CLOSE_ON_DISCONNECT_REASONS:
            return False
        return not any(p.identity != person.identity for p in self.people())


def _microphone(person, muted_too: bool = True) -> bool:
    return any(pub.source == rtc.TrackSource.SOURCE_MICROPHONE and (muted_too or not pub.muted)
               for pub in person.track_publications.values())


class PhoneStart:
    """One initial choice per signed phone leg. Only its first live microphone
    applies that choice. Later mode changes survive mute and reconnect."""

    def __init__(self, his: His, voice: dict) -> None:
        self.his, self.voice = his, voice
        self.binding = self.mode = self.switched = None
        # A replacement agent cannot recover a later live choice from an
        # already publishing leg's original token. Never replay it on startup.
        self.used = {PhoneOutput.binding(p) for p in his.people()
                     if INITIAL_MODE in (p.attributes or {}) and _microphone(p)}
        his.room.local_participant.register_rpc_method("viv.mode.begin", self.begin)

    async def advertise(self) -> None:
        if not self.voice.get("ended") and self.his.page() is not None:
            with contextlib.suppress(Exception):  # no capability seen: the phone uses the RPC
                await self.his.room.local_participant.set_attributes({"viv.initial_mode.v1": "1"})

    def available(self, person, mode) -> bool:
        return (mode in ("talk", "wing", "listen") and self.his.leg(person)
                and person.kind == rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD
                and (person.attributes or {}).get(INITIAL_MODE, mode) == mode
                and not self.voice["on"] and not self.voice.get("ended")
                and not any(p is not person and (self.his.leg(p) or _microphone(p)) for p in self.his.people()))

    def begin(self, request: rtc.RpcInvocationData) -> str:
        person = self.his.room.remote_participants.get(request.caller_identity)
        mode = request.payload
        # A data packet may reach the agent before participant_connected.
        # Only an absent roster entry is transient. No authority comes from the request.
        if person is None:
            raise rtc.RpcError(2001, "Participant not yet visible.")
        if (not self.available(person, mode) or _microphone(person)
                or not (binding := PhoneOutput.binding(person)) or binding in self.used
                or (binding == self.binding and mode != self.mode)):
            raise rtc.RpcError(2000, "This voice start is not available.")
        self.binding, self.mode = binding, mode
        self.his.requested.add(binding)
        return mode

    def live(self, person, mode) -> bool:
        """A live choice made while starting muted must win on first unmute."""
        if (self.voice.get("ended") or mode not in ("talk", "wing", "listen")
                or self.his.room.remote_participants.get(person.identity) is not person):
            return False
        if person.identity == self.his.page():
            return True
        binding = PhoneOutput.binding(person)
        if binding and binding == self.his.started:
            return True
        if not self.his.leg(person) or any(p is not person and self.his.leg(p) for p in self.his.people()):
            return False
        if INITIAL_MODE not in (person.attributes or {}) and (not binding or binding != self.binding):
            return True  # earlier phone without an initial choice
        if not binding or binding in self.used or not self.available(person, person.attributes.get(INITIAL_MODE, self.mode)):
            return False
        self.switched = binding
        self.voice["mode_read"] = True
        return True

    def apply(self, queen: Queen) -> None:
        person = next((p for p in self.his.people() if self.his.leg(p) and _microphone(p, muted_too=False)), None)
        if person is None or not (binding := PhoneOutput.binding(person)) or binding in self.used:
            return
        mode = self.mode if self.binding == binding else (person.attributes or {}).get(INITIAL_MODE)
        if not self.available(person, mode):
            return
        self.used.add(binding)
        self.his.started = binding
        if binding != self.switched:
            queen.call_mode = mode
        self.binding = self.mode = self.switched = None
        self.voice["mode_read"] = True  # even explicit Talk when Talk is already the default


async def show_worker_approval(participant, note, text: str, history: str, *, recipients: list[str],
                               native_request: str = "", details: list | None = None,
                               approval: dict | None = None) -> None:
    """Display the approval as literal text and keep only its summary in the log."""
    if not recipients:
        return  # LiveKit would broadcast to the room.
    if native_request or approval:
        text = json.dumps({"text": text, "request": native_request, **({"details": details} if details else {}),
                           **({"approval": approval} if approval else {})})
    await participant.send_text(text, topic="lk.chat",
                                attributes={"viv.approval": "3" if approval else "2" if native_request else "1"},
                                destination_identities=recipients)
    note("shown", text=history)


def _levels() -> tuple[str, dict[float, list[dict]], str | None, float]:
    """One snapshot: her levels, what each message of theirs moved (one commit time for all the bands it moved), when her
    Feelings last answered one, moved or not (None: they only gave way to her answer, and will), and how long that took."""
    now = feelings.state()
    bands = now.get("bands", {}) if now.get("enabled") is True else {}
    levels = {key: round(value) for key in feelings.kernel.BAND_IDS
              if (band := bands.get(key)) and band.get("enabled") is True
              and type(value := band.get("current")) in (int, float) and 0 <= value <= 100}
    moved: dict[float, list[dict]] = {}
    for entry in now.get("trail", []):
        if entry["sourceType"] == "user_turn" and entry["band"] in levels:
            moved.setdefault(datetime.fromisoformat(entry["timestamp"]).timestamp(), []).append(entry)
    last = now.get("reactionHealth") or {}
    answer = None if last.get("lastSkipReason") == "gave_way" else last.get("lastCompletedAt") or ""
    return json.dumps(levels), moved, answer, (last.get("lastDurationMs") or 0) / 1000


class RoomActivity:
    """Presentation only. Existing room events and xPerfect snapshots, never words, ids or extra job reads."""

    def __init__(self, room) -> None:
        self.room = room
        self.enabled = False
        self.felt_at = 0.0
        self.samples: dict[object, tuple[int, frozenset[str]]] = {}
        self.count = self.sent = 0
        self.pending: asyncio.Task | None = None
        self.cues: set[asyncio.Task] = set()
        self.record = lambda kind, **fields: None
        # Their messages so far, those her Feelings have answered, and what she showed herself in a reply to one they have
        # not: (message, kind): size.
        self.asked, self.answered, self.asked_at, self.last_answer = 0, 0, 0.0, None
        self.said: dict[int, float] = {}  # (when each message came that they have not answered)
        self.replied = 0.0  # (when an answer of hers ended)
        self.voiced: dict[tuple[int, str], int] = {}

    def enable(self, on: bool) -> None:
        if on and not self.enabled:
            self.felt_at = time.time()  # never replay an earlier reaction on opening or switching on
            self.answered, self.last_answer, self.voiced, self.said = self.asked, None, {}, {}
        was, self.enabled = self.enabled, on
        if on:
            self.cue("feelings")  # (her levels, for a page that is already here)
        elif was:
            self.samples.clear()
            self._count()  # remove the last visible count, including on another open page
            self._later(self._send(levels=""))

    def feel(self, kind: str, size: int, by: str) -> None:
        """One reaction of hers, now, on every page of theirs (call/soul.py says which). by: "voice", a mark of hers just
        played, or "felt", her Feelings, deeper and often later (never over REACTS): they add what is
        another reaction or a stronger one, never again what she has already shown herself for that message."""
        feeling = "sad" if kind == "sigh" else kind  # (a sigh of hers has already shown a small sadness)
        if by == "voice" and self.answered < self.asked:  # (they have still to answer it)
            self.voiced[self.asked, feeling] = max(size, self.voiced.get((self.asked, feeling), 0))
        shown = [had for (message, what), had in self.voiced.items() if message <= self.answered and what == feeling]
        if self.enabled and (by == "voice" or size > max(shown, default=0)):
            self.cue(f"feel:{kind}:{size}")
            self.record("face", shows=kind, size=size, by=by)

    def _asked(self) -> None:
        """A message of theirs. Her Feelings answer each once, in turn, and never say which: counted here (one they never
        answered is let go after a quiet minute)."""
        now = time.time()
        if now - self.asked_at > 60:
            self.answered = self.asked
        self.asked, self.asked_at = self.asked + 1, now
        self.said[self.asked] = now
        self._forget()

    def _forget(self) -> None:
        self.voiced = {key: size for key, size in self.voiced.items() if key[0] > self.answered}
        self.said = {message: at for message, at in self.said.items() if message > self.answered}

    @contextlib.contextmanager
    def watch(self):
        source = object()

        def observe(ids: frozenset[str]):
            if not self.enabled:
                return
            with contextlib.suppress(Exception):  # nothing the room does may affect settlement
                if ids:
                    self.samples[source] = (int(time.time() * 1000), ids)
                else:
                    self.samples.pop(source, None)
                self._count()
        try:
            yield observe
        finally:
            observe(frozenset())  # finished, cancelled, paused for a decision or no longer followed here

    def _count(self) -> None:
        now = int(time.time() * 1000)
        fresh = [(at, ids) for at, ids in self.samples.values() if 0 <= now - at < 8000]
        count = len(set().union(*(ids for _, ids in fresh)))
        if count == self.count and (not count or 0 <= now - self.sent < 3000):
            return
        self.count, self.sent = count, now
        value = json.dumps([count, min(at for at, _ in fresh)]) if count else ""
        if self.pending and not self.pending.done():
            self.pending.cancel()
        self.pending = asyncio.create_task(self._send(count=value))

    # Work and Active belong to the conversation even when the face is off.
    # In that case only a content-free invalidation can leave the room agent.
    REACTS = 12.0  # (s: what her Feelings say later than that only moves her levels, the talk has gone on)
    WORK = frozenset(("work_changed", "finished", "success", "failure", "partial", "cancelled"))

    def note(self, kind: str, fields: dict) -> None:
        event = fields.get("event")
        if kind == "turn" and fields.get("role") == "user":
            self._asked()
        elif kind == "turn":
            self.replied = time.time()
        elif kind == "remembered":
            self.cue("remembering")
        elif kind == "tool_event" and fields.get("type") == "tool_call_started" and fields.get("name") == memory_tools.recall.id:
            self.cue("searching")
        elif kind == "subconscious" and event == "round":
            self.cue("reflecting")
        elif (kind == "hands" and fields.get("started")) or (
            kind == "worker" and event in ("started", "resumed") and fields.get("job")
        ):
            # Admission can precede an active worker. Refresh an open panel without
            # changing the running count or claiming that the work finished.
            self.cue("work_changed")
        elif (kind == "worker" and event == "access") or (kind == "told" and fields.get("jobs")) or (
            kind in ("held", "released", "worker_file_pending", "unverified", "not_said") and fields.get("job")
        ):
            # Delivery and a decision to hold a result can follow completion.
            # Let the open panel read the saved receipt without replaying a gesture.
            self.cue("work_changed")
        elif kind == "worker" and event == "done":
            # A completed run proves neither that a file was offered nor that it arrived.
            self.cue("finished" if fields.get("state") == "completed" else "failure")
        elif kind == "file_sent":
            self.cue("success")
        elif kind in ("worker_file_unavailable", "worker_file_failed"):
            self.cue("partial")
        elif kind == "worker" and event in ("asks", "cancelled", "failed"):
            self.cue({"asks": "partial", "cancelled": "cancelled", "failed": "failure"}[event])

    def cue(self, name: str) -> None:
        if self.enabled or name in self.WORK:
            self._later(self._send(cue=name if self.enabled else "work_changed"))

    def _later(self, work) -> None:
        try:  # a late signal cannot delay a turn or a room that is closing
            task = asyncio.get_running_loop().create_task(work)
        except RuntimeError:
            return work.close()
        self.cues.add(task)
        task.add_done_callback(self.cues.discard)

    async def _send(self, *, count=None, cue=None, levels=None) -> None:
        with contextlib.suppress(Exception):
            if self.room.isconnected():
                async with asyncio.timeout(2):
                    peer = self.room.local_participant
                    if count is not None:
                        await peer.set_attributes({"viv.workers": count})
                    elif levels is not None:
                        await peer.set_attributes({"viv.felt": levels})
                    elif cue == "feelings" and self.enabled:
                        started = time.time()
                        levels, moved, answer, took = await asyncio.to_thread(_levels)
                        if not self.enabled or started < self.felt_at:
                            return
                        new = [(at, moves) for at, moves in sorted(moved.items()) if at > self.felt_at]
                        if answer is None:  # (one that waits, or did as this Mac went down: the next answer is a new one)
                            self.last_answer = self.last_answer or ""
                        elif answer != self.last_answer:
                            if self.last_answer is not None:  # (the first read says only where they stand)
                                self.answered = min(self.asked, self.answered + max(1, len(new)))
                            self.last_answer = answer
                        # (it is about the newest message that waited as it began. Where that was the only one, and she had
                        # answered it before, as on this Mac's own model: from the end of that answer. None: from its beginning)
                        began = started - took
                        waited = [said for said in self.said.values() if said <= began + 1]
                        about = max(waited, default=began)
                        if len(waited) == 1 and self.replied <= began + 1:
                            about = max(about, self.replied)
                        for at, moves in new:
                            if 0 <= started - at <= 6 and started - about <= self.REACTS and (shows := soul.felt(moves)):
                                self.feel(*shows, "felt")  # the time and trail stay here
                        self._forget()
                        self.felt_at = max(self.felt_at, started)
                        # (kept on her, so a page that comes later, or comes back, reads them: the iPhone's too. Whoever
                        # is in the room can read them, and that is only the person's own: every way in is this Mac's)
                        await peer.set_attributes({"viv.felt": levels})
                    elif self.enabled or cue in self.WORK:
                        # (what only refreshes a list is for this Mac's page: the iPhone's has none)
                        pages = [p.identity for p in self.room.remote_participants.values()
                                 if (mac_participant(p.identity) if cue in ("work_changed", "cancelled") else his_page(p))]
                        if pages:
                            await peer.publish_data(cue if self.enabled else "work_changed", topic="viv.soul",
                                                    destination_identities=pages,
                                                    reliable=cue in self.WORK or cue.startswith("feel:"))


@server.rtc_session(on_request=her_request)
async def call(ctx: JobContext) -> None:
    activity = RoomActivity(ctx.room)

    def note(kind: str, **fields) -> None:
        record(kind, room=ctx.room.name, **fields)
        activity.note(kind, fields)
        if kind == "heard" and not fields["kept"]:  # No final transcript reaches the listener.
            record("listener", room=ctx.room.name, why="empty", resume=False, ms=0)
    activity.record = note
    stands_still(note)

    async def said(text):  # what she actually speaks, logged per reply (telemetry)
        spoken = []
        async for piece in text:
            spoken.append(piece)
            yield piece
        speech = session.current_speech  # (which reply: the call tests match its sounds to its own audio)
        note("spoken", text="".join(spoken), speech=speech.id if speech is not None else None)

    files = FilesTold(lambda ids: ctx.room.local_participant.send_text(ids, topic="viv.files"), note)
    page_listening = asyncio.Event()

    async def show(text: str) -> None:  # put_in_chat: the call page's chat, never spoken
        for piece, code in code_pieces(text):  # (each file her words name outside code: her page knows it first)
            for found in () if code else attachments.FILE_TARGET.finditer(piece):
                await files.named(found.group(1))
        await ctx.room.local_participant.send_text(text, topic="lk.chat")
        note("shown", text=text)

    def unlisted() -> list[str]:  # (his page, back by its own word and not in LiveKit's list yet: at_page)
        page = linked()
        return [page] if page is not None and page not in ctx.room.remote_participants and at_page() else []

    def approval_recipients() -> list[str]:
        return [p.identity for p in ctx.room.remote_participants.values() if mac_participant(p.identity)
                and not put_away(p) and p.connection_quality != rtc.ConnectionQuality.QUALITY_LOST
                ] + [page for page in unlisted() if mac_participant(page)]

    asked_here: dict[str, str] = {}  # (each request shown in this room, by its code: what was asked, as her record says it)

    waits_there: dict = {}  # (each request a phone was shown, by its code: how it is shown there again, asked_again)

    async def asked_again() -> None:
        """A phone's page that came back has the last lines and none of the cards it had: each request that still waits for
        them stands there again, with its No and where it can be allowed. One that is over is let go."""
        if waits_there:
            waiting = await asyncio.to_thread(lambda: {r[:10] for job in jobs.open_jobs() for r in jobs.open_questions(job)})
            for code, shown in list(waits_there.items()):
                if code not in waiting:
                    waits_there.pop(code, None)
                elif not approval_recipients():  # (this Mac's own page has it by now: it is allowed there)
                    await shown()

    async def show_approval(remote: str, history: str, *, local_text: str, native_request: str, approval: dict,
                            details: list | None = None) -> bool:
        asked_here[approval["code"]] = history

        def kept_once() -> None:  # (shown in each open window, it stands in the one conversation once)
            relationship.append("assistant", history, channel_now(), call_id=ctx.room.name,
                                item=f"asked-{approval['code']}", once=True)
            if keeps := voice.get("page_keeps"):  # (her line of it, asked on the iPhone first, stood here before this card)
                again = asyncio.create_task(keeps("elsewhere"))
                switching.add(again)
                again.add_done_callback(switching.discard)
        if not approval_recipients():
            # A paired phone can deny, but never receives the private request or an Allow control.
            instruction = "\nTo allow it, open Viventium AI on your Mac." if "allow_once" in approval["choices"] else ""

            async def shown() -> None:
                there = [p.identity for p in ctx.room.remote_participants.values() if not put_away(p)
                         if p.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT]
                await show_worker_approval(ctx.room.local_participant, note,
                                           remote.partition("\n\n")[0] + instruction, history,  # (what she asks, without its code)
                                           recipients=there + unlisted(),
                                           approval={**approval, "choices": ["reject_once"]})
            waits_there[approval["code"]] = shown
            await shown()
            kept_once()
            return False
        # A pending approval may be picked up as soon as the page joins.
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(page_listening.wait(), 3)
        recipients = approval_recipients()
        if not recipients:
            return False
        await show_worker_approval(ctx.room.local_participant, note, local_text, history, recipients=recipients,
                                   native_request=native_request, details=details, approval=approval)
        kept_once()
        return True

    async def download_file(request: rtc.RpcInvocationData) -> str:
        person = ctx.room.remote_participants.get(request.caller_identity)
        known = person is not None and person.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
        if not known and request.caller_identity != linked():
            raise rtc.RpcError(2000, "This download belongs to the current chat.")
        try:
            payload = json.loads(request.payload)
            identifier = payload["id"]
            request_id = payload.get("request_id", request.request_id)
            if not isinstance(request_id, str) or not request_id or len(request_id) > 64:
                raise ValueError("The download request is unavailable.")
            ref, content = await asyncio.to_thread(attachments.offered_file, identifier)
            name = Path(ref["path"]).name
            await ctx.room.local_participant.send_bytes(content, name=name, mime_type=mimetypes.guess_type(name)[0],
                                                         topic=f"viv.file.{identifier}",
                                                         attributes={"request_id": request_id},
                                                         destination_identities=[request.caller_identity])
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise rtc.RpcError(2000, str(error) if isinstance(error, ValueError) else "The file is unavailable.") from None
        note("file_sent", id=identifier, name=name, request_id=request_id)
        return "complete"

    async def open_file(request: rtc.RpcInvocationData) -> str:
        """A press on a file's name on this Mac's own page: the file itself opens, where it lies in a folder of theirs, and nothing
        is downloaded or saved. "" where none lies there: the page downloads it as before. Never for a phone, which is elsewhere."""
        who = request.caller_identity
        if not mac_participant(who) or who not in ctx.room.remote_participants and who != linked():
            raise rtc.RpcError(2000, "This file opens on its own Mac.")

        def there() -> str:
            ref = attachments.offer(asked["id"])
            # (a link can name another file than the one it leads to: that one is never opened under a wrong name)
            place = xperfect.place_of(ref) if Path(ref["path"]).name == asked["name"] else ""
            return attachments.open_there(place) if place else ""
        try:
            asked = json.loads(request.payload)
            how = await asyncio.to_thread(there)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise rtc.RpcError(2000, str(error) if isinstance(error, ValueError) else "The file is unavailable.") from None
        note("file_opened", id=asked["id"], how=how)
        return how

    # One conversation, one room (the requirement: no "start call" step, no chat/call path separation). The page joins
    # with its text box open; his microphone on is a call, off is typing. LiveKit's own switch (AgentInput and
    # AgentOutput .set_audio_enabled) turns her hearing and her voice on and off inside this one session, so the
    # conversation, her context and her work carry over; her style, the channel and how she tells results follow
    # (set_voice, below). The same Queen, relationship, memory and Workers either way, each result told once.
    # on: his microphone is, so she hears, and speaks but in Listen (speaks_now). greeted: she has greeted aloud in this
    # room. opened: the room's own opening (her greeting or quiet arrival) has begun, so a microphone turned on later
    # greets by itself.
    # heard: when he last switched his microphone or brought the page back in view (away; his words: worded["his"]);
    # hidden: the page says it is out of view ("viv.seen"); used: it says that it is the window in use.
    voice = {"on": False, "greeted": False, "opened": False, "heard": time.time(), "hidden": False}

    def channel_now() -> str:
        return "call" if voice["on"] else "typed"

    def read_here() -> bool:
        """Whether what her voice cannot say is read instead: a page is here and in view, and nobody listens on a call leg of
        it (a phone at the ear, or locked). Anywhere else she is tried aloud at each reply, as ever."""
        return screen() and not voice["hidden"] and his.ears() == his.page()

    def silent() -> bool:
        """Whether her voice is out: it failed, and no try of it has answered since (voice_back). Asked anew as each reply is
        said (Queen.tts_node), so a page that goes or a phone that takes over counts at once."""
        return voice.get("out", False) and read_here()

    async def voice_back() -> None:
        """Her voice after it failed: tried by itself, unheard, so that nobody waits for a try. At once, for one failure may
        be a moment's, then after 2, 4, 8 s and so on, at last once a minute, while they are in the call, their microphone
        on or muted, and at once when they choose another voice or start to talk again (voice_changed, decide_voice). That
        it is out is told once, when the second try fails too. Once it answers she speaks again. (Her first hello is said
        before there is a microphone: its lines after the one it failed in are written too, not each tried aloud.)"""
        wait, again = VOICE_REST, voice["again"]
        while voice.get("out") and (in_the_call() or session.output.audio_enabled) and not await queen.voice_answers():
            if wait == 2 * VOICE_REST:
                with contextlib.suppress(Exception):  # (the page's link may break too: her voice is tried on)
                    await show("Viventium AI's voice does not answer right now."
                               + (" It writes here until it can speak again." if read_here() else ""))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(again.wait(), wait)
            again.clear()
            wait = min(wait * 2, 30 * VOICE_REST)
        voice["out"] = False

    def voice_failed() -> bool:
        """Her voice failed in a reply (Queen.tts_node). True where a page shows her words: the rest of them is written there,
        and until her voice answers a try of its own she writes (voice_back). Any page here is told that she cannot speak, too
        beside a call leg (the iPhone app's microphone is one) or out of view: before, silence with no word why."""
        voice["failed"] = time.time()
        if screen() and not voice.get("out"):
            voice.update(out=True, again=asyncio.Event())
            task = asyncio.create_task(voice_back())
            moving.add(task)
            task.add_done_callback(moving.discard)
        return read_here()

    def hello_heard(began: float) -> bool:
        """Whether her very first hello, begun then, was heard whole: its sound played to the end, never only its words. A
        voice that failed opens no microphone, though the page shows every line."""
        return (queen._first_audio is not None and queen.first_heard()
                and not voice.get("out") and voice.get("failed", 0.0) < began)

    def put_away(person) -> bool:
        """His page behind her app's closed window on this Mac: still in the room, so opening it again is at once there, with
        all that was said. Nobody sees it, so for her he is as gone as a phone that dropped off: nothing told there counts,
        no place is held, and she waits for its return (seen)."""
        return bool(voice.get("put")) and person.identity == linked()

    def at_page() -> bool:
        """Whether his page is in the room, not put away, and its connection holds. One that is back says so itself
        ("viv.seen"), up to 3 s before LiveKit tells of a person who shows no track: it counts from its own word."""
        person = ctx.room.remote_participants.get(linked())
        if voice.get("put"):
            return False
        if person is None:
            return time.time() - voice.get("came", 0.0) < TOLD_LATE
        return person.connection_quality != rtc.ConnectionQuality.QUALITY_LOST

    def screen() -> bool:
        """Whether this call shows a file: the page her session linked, while it is in the room and its connection
        holds (LiveKit still lists a page that is reconnecting; nobody linked yet counts as a page). Her voice in the
        menu bar has none (its "ready" opens her ears only), nor has a call leg left on after his page closed or lost
        its connection, so a Worker's file and its notice wait for a page, and this room claims no job owed only a file
        (brain/queen.py)."""
        page = linked()
        return whose(page) != "voice" and (at_page() if page else not voice.get("put"))

    def someone_to_tell() -> bool:
        """Whether a telling here reaches anyone (Queen.present): someone connected, who sees it (a page shows what she
        does not say) or hears it (her voice speaking: Talk or Quiet). Her voice in the menu bar has no screen, so in
        Listen, or before its microphone is on, a result or thought shown there unspoken would reach nobody and
        still count as told. Nobody is there for it: what this call holds waits until she speaks here or it ends, and
        it claims no other result (can_tell), so the rest goes where he is (core/jobs)."""
        if not screen() and not (queen.mode == "call" and queen.call_mode != "listen"):
            return False
        return at_page() or any(p.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                                and p.connection_quality != rtc.ConnectionQuality.QUALITY_LOST
                                for p in ctx.room.remote_participants.values() if p.identity != linked())

    async def offer_worker_file(ref: dict, _content: bytes) -> None:
        if not page_listening.is_set():
            raise ConnectionError("The page is not listening for file offers yet.")
        await show_file(ref, ctx.room.name, channel_now(), files, show, note, first=True)
        if not screen():  # (his page left while it went: nothing here shows it, so the file stays owed)
            raise ConnectionError("The page left while the file was offered.")

    workers = Workers(record=note, activity=activity.watch)

    his = His(ctx.room, lambda: session.room_io)

    def linked() -> str | None:  # his page: the person she is with, whose typed chat, files, Stop and sound count (His),
        return his.page()        # once her session knows them; her ears may follow a call leg of it meanwhile

    def linked_page(identity: str) -> bool:
        person = ctx.room.remote_participants.get(identity)
        return (person is not None and identity == linked() and his_page(person)
                and person.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT and not (person.attributes or {}).get(LEG_OF))

    def page_here() -> bool:  # (her voice in the menu bar is the leg of a page that may not be open yet: app/api/token)
        return linked() in ctx.room.remote_participants
    # The page's chat comes to the shared intake (core/attachments.Inbox): each message ordered and timed when it begins
    # to arrive, its files kept only from that person, then answered by typed(), one at a time, in that order.
    notes_at = await asyncio.to_thread(relationship.size, chat_notes.READY)
    inbox = attachments.Inbox(ctx.room, channel_now(), owner=linked, linked_page=linked_page,
                              on_message=lambda words, sender: typed(session, words, sender),
                              recorded=lambda item: bool(life.row_of_item(item)),
                              aside=lambda fact, at: queen.lets_pass(fact, at), quiet=lambda: queen.pause())

    async def left_behind() -> list[ChatMessage]:  # (typed as the app ended, still without an answer: once the page is up)
        while not voice["opened"]:
            await asyncio.sleep(0.1)
        return await queen.left_unanswered()
    if await asyncio.to_thread(jobs.left_waiting):
        inbox.late(left_behind)
    # Her ears and voice for when his microphone is on. A Mac whose voice parts are not set up still types with her: they
    # are made here, and if one cannot be, typing goes on and talking says plainly why it cannot start (set_voice).
    await asyncio.to_thread(live_voice.now)  # (the voice set now: this process may have started, prewarmed, before it was chosen)
    if await asyncio.to_thread(live_mind.now):  # (and the mind, chosen while its restart still waits)
        workers.mind_changed()
    ears = mouth = None

    async def hearing_late(said: str) -> None:
        """The page's line beside the microphone while a sentence waits for its words ("late"), or never got any ("lost"),
        and gone once they are here (""): call/ears.py Waiting, call/ui/hooks/use-hearing-late.ts. Where nobody sees that
        line (a phone at the ear, the page put away) she says it, once for each wait: before, silence with no word why."""
        if said:
            voice["unheard"] = time.time()  # (somebody may have spoken: a Talk that went on by itself stays for them, hears_answer)
        with contextlib.suppress(Exception):  # (a page that cannot be told: the sentence is asked for all the same)
            async with asyncio.timeout(2):
                await ctx.room.local_participant.set_attributes({"viv.hearing": f"{said} {int(time.time() * 1e6)}"})
        if said != "late":
            voice.pop("late_told", None)
        if said and voice["on"] and queen.call_mode == "talk" and not read_here():  # (in Quiet and Listen: maybe not said to her)
            if voice.get("said", 0.0) < voice.get("lost_told", 0.0) or said == "late" and voice.get("late_told"):
                return  # (nothing new said since she told them so: what waited behind that one ends the same way)
            voice.update({"late_told": True} if said == "late" else {"lost_told": time.time()})
            tell_unheard(HEARING_LINES[said])

    def microphone():
        return "page" if his.ears() == his.page() else "leg"

    def preview():
        # A signed phone leg can supply the microphone while its page still shows the words.
        return "page" if screen() and not voice["hidden"] else "leg"

    if os.environ.get("STT") != "off":
        try:
            ears, mouth = without_fillers(stt(), note, microphone, hearing_late, preview=preview), tts()
        except Exception as e:  # noqa: BLE001 (a missing address or key in the profile: typing must not depend on it)
            record("error", room=ctx.room.name, source="voice parts", error=f"{type(e).__name__}: {str(e)[:160]}")
    voice_key = VoiceKey(disk.submit)  # (her voice's own word on its key: call/voice_key.py)
    voice_key.watch(mouth)
    getting_ready: set[asyncio.Task] = set()
    woken = {"at": -HEARING_COLD}

    def hearing_ready(stays: float = HEARING_STAYS) -> None:
        """Her hearing on this Mac awake before his first words, asked for when he may be about to talk: her page opens, comes
        back into view, or his microphone turns on (a page can stay open for hours); and as he begins to speak, after a long rest.
        Beside everything else, never waited for; not again within `stays`."""
        if ears is None or time.monotonic() - woken["at"] < stays:
            return
        woken["at"] = time.monotonic()
        task = asyncio.create_task(wake_hearing(ears, note))
        getting_ready.add(task)
        task.add_done_callback(getting_ready.discard)

    def answers_ready() -> None:
        """He begins to speak, or his microphone turns on: the voice and the mind that answer him stand ready again before they are
        needed, where the program of one has ended by itself. In Talk alone: in Quiet most of what is said is not for her, in Listen
        nothing is. The mind not while the microphone is being decided: it is warmed there, with the call's own instructions."""
        if queen.call_mode != "talk":
            return
        with contextlib.suppress(Exception):  # (his answer starts them then, as before)
            if (speaking := sys.modules.get("core.speaking")) is not None:
                speaking.stand_ready(queen.tts or session.tts)
            if not voice.get("deciding"):
                fastmind.stand_ready(queen)
    session = AgentSession(
        stt=ears, llm=queen_llm(record=note), tts=mouth, vad=ctx.proc.userdata.get("vad"),
        # Native voice processing already cancels echo. Keep the browser's usual guard.
        aec_warmup_duration=None if ctx.job.room.metadata == "viv.native-audio.v1" else NOT_GIVEN,
        tools=[workers], max_tool_steps=TOOL_STEPS, transcription_timeout=WORDS_DUE,
        tts_text_transforms=[sounds.unstaged, attachments.link_labels, voice_only, said, "filter_markdown", speakable, "filter_emoji"],
        turn_handling={
            # Whether you have finished: LiveKit's text turn model, on this Mac's CPU, reading your words (it tells
            # "So I was thinking about" from a finished question; the audio one, v1-mini, scored both alike on
            # calls here, so most finished sentences waited the full max_delay). TURN=stt uses a
            # streaming STT's own end-of-turn (AssemblyAI); TURN=audio the former one. VAD barge-in.
            "turn_detection": turn_model() if os.environ.get("STT") != "off" else "manual",
            "interruption": {"mode": "vad", "min_duration": TIMING["BARGE_IN_MIN"]},
            # When the turn model is unsure the user is done, wait at most 1.5 s (default 3 s).
            "endpointing": {"min_delay": TIMING["TURN_MIN_DELAY"], "max_delay": TIMING["TURN_MAX_DELAY"]},
            # LiveKit's preemptive generation where her replies are drafted (drafts(): Hybrid): her mind starts at his
            # words' transcript, while the end of his turn is still judged; the draft carries the notes his turn gets and
            # is kept only when his turn asks exactly that (brain/queen.py Queen._draft, Queen._adopt), else LiveKit makes
            # the reply anew. Off for this Mac's model (a wasted request holds its one slot) and where TURN=stt.
            "preemptive_generation": DRAFTING,
        },
    )

    phone_output = None
    phone_start = None

    @session.on("conversation_item_added")
    def _on_item(ev) -> None:
        item = ev.item
        if item.type == "message":
            if item.role == "user" and any(isinstance(part, ImageContent) for part in item.content):
                activity.cue("observing")  # image parts in this actual turn, never camera permission or a file name
            speech = session.current_speech if item.role == "assistant" else None
            if item.role == "assistant" and getattr(queen, "_writing", None):
                speech = _speech_now(queen)
            # (of his messages, his words and the file references only: what was read from a file is never logged)
            # A reply already on its way to the phone finishes on that call
            # even if the listener muted their own microphone in the meantime.
            # Inbox marks a typed line by its stream even when the microphone
            # is on. A spoken turn with an attachment has no such mark.
            extra = (getattr(item, "extra", None) or {}) if item.role == "user" else {}
            media = extra.get("note")
            on_page = bool(media or extra.get("stream")) or getattr(speech, "_page_only", False) is True
            on_phone = not on_page and phone_output is not None and phone_output.carries(speech)
            channel = "typed" if on_page else "call" if on_phone else channel_now()
            saved = getattr(speech, "_saved_page", None)
            if saved and saved[0] == speech.num_steps:
                # Tool calls refer to the native message ID. The saved row
                # already identifies this turn and step independently of it.
                if not getattr(speech, "_has_calls", False):
                    item.id = saved[1]
            else:
                saved = None
            note("turn", id=item.id, role=item.role, channel=channel, text=attachments.record_text(item) if item.role == "user" else item.text_content,
                 interrupted=item.interrupted, metrics=dict(item.metrics or {}), speech=speech.id if speech is not None else None,
                 **({"files": item.extra["files"]} if item.role == "user" and (getattr(item, "extra", None) or {}).get("files") else {}))
            # Her history is LiveKit's own transcript: her words. The sounds she made are heard, never shown back
            # to her (kept there, she copied her own laughs: brain/queen.py words_only).
            if not on_phone and (on_page or queen.mode == "chat") and item.role == "assistant" and written_call(item.text_content, queen._tool_ids(), queen.his_words()):
                return  # (a tool call written as text was never shown: Queen.transcription_node; so never kept)
            # (the item's id is kept with it, and its row on the item: the one identity her memory changes a message by)
            # Persist before returning: memory tools, search and catch-up need this row immediately.
            text = unbroken(attachments.record_text(item) if item.role == "user" else item.text_content)
            opener = item.role == "assistant" and voice.pop("opener", False)  # (written on a return: no greeting of a call, picks_up)
            if getattr(speech, "_note_kind", None):
                media = chat_notes.reply(speech, item, queen, session.tts)
            beside = inbox.beside_lines.get(item.id) if item.role == "user" else None
            if item.role == "assistant" and (parent := getattr(speech, "_typed_line", None)):
                item.extra["typed_reply_to"] = parent
            # A result already on the page precedes a question typed during its playback.
            telling = getattr(queen, "telling", None)
            began = (item.metrics or {}).get("started_speaking_at") if speech and telling and telling[0] is speech else None
            row = 0
            try:
                row = saved[2] if saved else relationship.append(item.role, text, channel=channel, call_id=ctx.room.name, note=media,
                                          at=int(began * 1000) / 1000 if began is not None else None,  # same precision as sent_ms
                                          sent_ms=(getattr(item, "extra", None) or {}).get("sent_ms") if item.role == "user" and channel == "typed" else None,
                                          reply=getattr(speech, "_page_line", ""),
                                          once=bool(media and item.role == "user" or extra.get("again")),
                                          files=(getattr(item, "extra", None) or {}).get("files") if item.role == "user" else None,
                                          since=(getattr(item, "extra", None) or {}).get("since", "") if item.role == "user" else "",
                                          item=item.id, **({"beside": beside} if beside else {}), **({"opener": True} if opener else {}))
            finally:
                if beside and not row:
                    inbox.release(item.id)
            if row and item.role == "user":
                inbox.saved(item.id)
            elif row and not item.interrupted and not getattr(speech, "_steps_on", True):
                queen._not_again(speech)  # (all of it is kept: not asked again, also where the app ends right here)
            if on_phone:
                phone_output.committed(speech, item, row)
            if item.role == "assistant" and row and voice.pop("behind", False):
                late = asyncio.create_task(show_again())
                switching.add(late)
                late.add_done_callback(switching.discard)
            if row and isinstance(getattr(item, "extra", None), dict):
                item.extra.update({"memory_row": row, "memory_digest": life.row_ref(row)["digest"]})
            if item.role == "user":
                they_began()
            if keeps := voice.get("page_keeps"):
                if (due := voice.get("keeping")) is not None:
                    due.cancel()
                voice["keeping"] = asyncio.create_task(keeps(item.role))
            if (item.text_content or "").strip():
                worded["at"] = time.time()
                said_here["any"] = said_here["any"] or not opener
                if item.role == "user":
                    worded["his"] = worded["at"]  # (his own last words, said or typed: away)
            # (Her Feelings react to their words in her Subconscious' round, once her answer is out: Emotional
            # reaction, brain/rounds.py, on its card's place.)

    tooltrace.follow(session, note)  # (her tool calls in her turn log, as on every channel: core/tooltrace.py)

    @session.on("speech_created")
    def _on_speech(ev) -> None:  # every reply, with its source; the analyzer links turns to it
        if queen.making_ahead:  # (written while its check runs, given to nobody yet: Queen.tell_ahead says it again then)
            return
        speech = ev.speech_handle
        alive()
        note("speech", id=speech.id, source=ev.source, user_initiated=ev.user_initiated)
        not_by_the_room(speech)
        speech.add_done_callback(lambda s: note("speech_done", id=s.id, interrupted=s.interrupted,
                                                items=[item.id for item in s.chat_items]))
        # (a "say" carries words already given and asks no mind, so it is never a turn her mind left silent: before, the
        # notice's own say ended with no words of hers and was told again, every 10 s of a call where nobody spoke)
        if ev.source != "say" and (ev.user_initiated or ev.source == "generate_reply"):
            begun = time.time()
            channel = channel_now()
            speech.add_done_callback(lambda s: turn_notice(s, begun, channel))

    def not_by_the_room(speech) -> None:
        """Room speech never cuts writing in Listen, or a typed answer that has not sounded yet."""
        ends = speech.interrupt

        def interrupt(**why):
            task = asyncio.current_task()
            if why.get("force") or (why.get("source") not in ("audio_activity", "user_turn")
                    and (task is None or task.get_name() != "AgentActivity._user_turn_completed_task")):
                return ends(**why)
            if (getattr(speech, "_typed_line", None) and not getattr(speech, "_played", False)
                    and (page := getattr(queen, "played", None))):
                page.finish_in_text(speech)
                if speech in queen._writing:
                    queen._writing[speech]["overlap"] = True  # Keep the spoken turn out of this reply's tool follow-up.
                # The step already owns playout. End that wait and keep the same
                # handle in LiveKit's background set, as in Queen._background_step.
                if queen.call_mode != "listen" and session.current_speech is speech and speech._generations:
                    owner = queen._activity
                    background = owner._background_speeches

                    def finished(done):
                        background.discard(done)
                        # On Stop the pipeline checked for pending work before this handle was removed.
                        if done.interrupted and not background and owner._no_pending_speech and session.agent_state == "thinking":
                            session._update_agent_state("listening")

                    background.add(speech)
                    speech.add_done_callback(finished)
                    speech._mark_generation_done()
                    if voice["on"]:
                        session.output.set_audio_enabled(True)
                    session._update_agent_state("thinking")
            elif (queen.call_mode if queen.mode == "call" else queen.said_in) != "listen" or session.output.audio_enabled:
                return ends(**why)
            nothing = asyncio.get_running_loop().create_future()
            nothing.set_result(speech)
            return nothing
        speech.interrupt = interrupt

    def turn_notice(handle, begun: float, channel: str) -> None:
        if words := workers.worker_sign_in_notice(handle):
            failed_mind["streak"] = 0
            if getattr(handle, "_page_only", False) is True:
                channel = "typed"
            task = asyncio.create_task(tell_plain(words, "worker_sign_in_notice", channel))
            moving.add(task)
            task.add_done_callback(moving.discard)
        else:
            mind_silent(handle, begun)

    def mind_silent(handle, begun: float) -> None:
        """His turn got no words because her mind failed past its own retries (and her backup's): say so, once, in
        plain words on this channel, and keep it in the record. Decided by structure only: a mind error LiveKit marks
        unrecoverable during this reply, and no words of hers in it, or words that this error broke off (a reply she chose
        not to give, in Quiet or Listen only, has no such error, so it stays silent)."""
        if handle.interrupted or getattr(handle, "_answered_silently", False) is True or not broke_off(handle) and any(
                getattr(item, "type", "") == "message" and getattr(item, "role", "") == "assistant"
                and (item.text_content or "").strip() for item in handle.chat_items):
            failed_mind["streak"] = 0  # (she answered: a later failure is a first one again)
            return
        # (she is seen at it until the sentence about it has its voice: the page goes by this. Not where she chose to say nothing:
        # that is a call of hers, no_reply)
        if session.agent_state == "listening" and not any(getattr(item, "type", "") == "function_call" for item in handle.chat_items):
            failed_mind["seen"] = handle
            session._update_agent_state("thinking")

        def told(task) -> None:
            moving.discard(task)  # (behind a sentence she says LiveKit lets her rest itself; so where it was not lit here)
            lit = failed_mind.get("seen") is handle and failed_mind.pop("seen")
            if lit and (task.cancelled() or task.exception() or not task.result()) and session.agent_state == "thinking" and session.current_speech is None:
                session._update_agent_state("listening")

        task = asyncio.create_task(tell_silent(handle, begun, queen.turn))
        moving.add(task)
        task.add_done_callback(told)

    async def tell_silent(handle, begun: float, turn: int):
        await asyncio.sleep(0.5)  # (LiveKit's verdict on the failure can land just after the reply ends)
        if max(failed_mind["at"], MIND_FAILED["at"]) < begun:  # (its model's error, or a step given up: brain/queen.bounded)
            return
        # (she answered in between: reset in mind_silent above; half an answer is no mind that cannot start)
        failed_mind["streak"] = 0 if broke_off(handle) else failed_mind.get("streak", 0) + 1
        if queen.turn != turn:  # (they have asked something else already: "Ask again" under it read as if that had failed)
            return
        if words := mind_silent_words(failed_mind["streak"], speech=handle, asked=queen.asked(handle)):
            if session.agent_state == "listening":  # (behind a call of hers her mind failed as well)
                failed_mind["seen"] = handle
                session._update_agent_state("thinking")
            channel = "typed" if getattr(handle, "_page_only", False) is True else channel_now()
            return await tell_plain(words, "mind_silent", channel)

    async def tell_plain(words: str, source: str, channel: str):
        note(source, channel=channel)
        says = None
        try:
            if channel == "call" and voice["on"] and not (voice.get("out") and screen()):
                says = session.say(words, add_to_chat_ctx=False)  # (said while talking; its words show as she says them)
            else:
                await show(words)  # (written while typing, and while her voice does not answer)
            relationship.append("assistant", words, channel=channel, call_id=ctx.room.name)
        except Exception as e:  # noqa: BLE001 (the notice itself must never take the conversation down)
            note("error", source=source, error=f"{type(e).__name__}: {str(e)[:160]}")
        return says

    def not_heard(words: str, aloud: bool) -> None:
        """The plan her ears go through does not hear them: written while this Mac hears instead, said when nothing does."""
        later = asyncio.create_task(tell_plain(words, "hearing_plan", channel_now() if aloud and queen.call_mode != "listen" else "typed"))
        moving.add(later)
        later.add_done_callback(moving.discard)

    listens(ears, ctx.proc.userdata.get("vad"), not_heard)

    def not_spoken(words: str) -> None:
        """The plan her voice goes through does not speak for her: written, while the voice behind it speaks."""
        later = asyncio.create_task(tell_plain(words, "voice_plan", "typed"))
        moving.add(later)
        later.add_done_callback(moving.discard)

    tells(not_spoken)

    @session.on("eot_prediction")
    def _on_eot(ev) -> None:
        note("eot", probability=round(ev.probability, 3), threshold=round(ev.threshold, 3), delay=round(ev.delay, 3))

    # LiveKit's own states, at its own times (telemetry), only where they tell something: his voice detected while hers
    # plays, and hers stopping (paused or cut) while he speaks: a barge-in (tests/timeline.barge_ins). A pause with no
    # words after it is a false interruption, and she resumes.
    @session.on("user_input_transcribed")
    def _on_heard(ev) -> None:
        if ev.transcript.strip():
            first_words.heard = True
            woken["at"] = time.monotonic()  # (awake as it is: hearing_ready)

    @session.on("user_state_changed")
    def _on_user_state(ev) -> None:
        if ev.new_state == "speaking" and voice["on"]:
            if not session._user_turn_claims:  # (LiveKit calls a line they type speaking too)
                voice["said"] = time.time()  # (heard or not: _on_error)
            spoke.set()
            they_began()
            hearing_ready(HEARING_COLD)
            answers_ready()
            first = queen.first_speech
            # (the tour resumes behind a noise like any reply. Cancel a pending hello even before it sounds)
            if first is not None and not first.done() and not (
                    queen.first_tour and queen.first_segments is queen.first_tour and (queen._first_playing or queen._first_index)):
                first.interrupt()  # also while the mind is still writing the first words
        if ev.new_state == "speaking" and session.agent_state == "speaking":
            note("state", who="user", old=ev.old_state, new=ev.new_state, at=round(ev.created_at, 3))
        if ev.new_state == "speaking" and voice["on"]:  # (each turn he starts: its timing, by whether it will be drafted)
            timed()
        if ev.new_state == "listening" and ev.old_state == "speaking" and (waiting := getattr(ears, "waiting", None)):
            waiting.ended()  # (a sentence that waits for its words has its age from here)

    timing_now = {"drafted": None}

    def timed() -> None:
        """His words' timing for the turn he starts now (time_his_words), set only when it changes, and kept in the turn
        log. Never in the call's way."""
        try:
            drafted = drafts_his_turn(queen, session.current_speech)
            if drafted != timing_now["drafted"]:
                timing_now["drafted"] = drafted
                note("timing", **time_his_words(drafted, ctx.proc.userdata["vad"], session))
        except Exception as e:  # noqa: BLE001
            note("error", source="timing", error=str(e)[:200])

    @session.on("agent_state_changed")
    def _on_agent_state(ev, *, usual={}) -> None:  # noqa: B006 (one per call: the detector's own threshold, read once)
        # For hearing in whole pieces, let the voice detector guard against echo without muting the first word.
        if (ev.new_state == "speaking" and (warmup := getattr(session, "_aec_warmup_timer", None)) is not None
                and session.stt is not None and session.turn_detection != "stt" and (detector := session.vad) is not None
                and getattr(session, "_aec_warmup_remaining", 0)
                and callable(expire := getattr(session, "_on_aec_warmup_expired", None))):
            previous = usual.setdefault("threshold", getattr(getattr(detector, "_opts", None), "activation_threshold", 0.5))
            detector.update_options(activation_threshold=max(0.8, previous))
            # A short greeting and the next reply share LiveKit's deadline from the first sound.
            asyncio.get_running_loop().call_at(warmup.when(), lambda: detector.update_options(activation_threshold=previous))
            expire()
        if "speaking" in (ev.old_state, ev.new_state):
            told_menu()  # (she begins, or has ended: an update of ours waits for that, tools/menubar/main.swift talkedJustNow)
        if queen.first_speech is not None and session.current_speech is queen.first_speech and ev.new_state == "speaking":
            note("greeting_playout", speech=queen.first_speech.id, at=round(ev.created_at, 3))
        if ev.old_state == "speaking" and session.user_state == "speaking":
            note("state", who="agent", old=ev.old_state, new=ev.new_state, at=round(ev.created_at, 3))

    @session.on("agent_false_interruption")
    def _on_false_interruption(ev) -> None:
        note("false_interruption", resumed=ev.resumed, at=round(ev.created_at, 3))

    # Her mind's own clocks, one row per request (LiveKit's LLM plugin measures them at the provider's own stream, so a
    # hold of Light's in her reply's node never counts as the mind's): its first token, and how much of the prompt the
    # provider had cached (a stable prefix with this turn's notes last is cached). Linked to her reply by its speech.
    @session.on("metrics_collected")
    def _on_metrics(ev) -> None:
        m = ev.metrics
        if getattr(m, "type", "") == "llm_metrics":
            note("llm", speech=m.speech_id, request=m.request_id, ttft=round(m.ttft, 3) if m.ttft >= 0 else None,
                 duration=round(m.duration, 3), prompt=m.prompt_tokens, cached=m.prompt_cached_tokens,
                 completion=m.completion_tokens, cancelled=m.cancelled,
                 model=getattr(m.metadata, "model_name", None) if m.metadata is not None else None)
        elif getattr(m, "type", "") == "tts_metrics":
            voice_key.spoke(m)  # (spoken through its key: that key's old fault cleared, once, off this loop)
            speaker = getattr(m.metadata, "model_provider", None)
            if speaker != voice.get("speaker"):  # (which voice it was: the first one of a talk, and at each change)
                voice["speaker"] = speaker
                note("spoken_by", provider=speaker, speech=m.speech_id, ttfb=round(m.ttfb, 3))
            if speaker == "mac_say" and os.environ.get("TTS") == "phonon" and not voice.get("language_told"):
                voice["language_told"] = True
                asyncio.create_task(show("Your chosen voice speaks English. This Mac will read the other language."))
            if queen.first_speech is not None and m.speech_id == queen.first_speech.id:
                note("greeting_tts", speech=m.speech_id, provider=getattr(m.metadata, "model_provider", None),
                     audio=round(m.audio_duration, 3), ttfb=round(m.ttfb, 3), cancelled=m.cancelled)

    # LiveKit 1.8.11 hands this verdict only to its hosted console, so none was recorded here before.
    # Passed on as the session event above; if LiveKit's internals move, the telemetry is skipped, nothing else.
    try:
        from livekit.agents.voice.agent_activity import AgentActivity
        if not getattr(AgentActivity, "_vx_eot", False):
            hosted = AgentActivity.on_eot_prediction

            def on_eot_prediction(self, ev):
                hosted(self, ev)
                self._session.emit("eot_prediction", ev)
            AgentActivity.on_eot_prediction, AgentActivity._vx_eot = on_eot_prediction, True
    except Exception:
        pass

    @ctx.room.on("connection_quality_changed")
    def _on_quality(participant, quality) -> None:  # (telemetry: what presence is judged on)
        note("quality", who=participant.identity[-8:], quality=rtc.ConnectionQuality(quality).name)
        if quality == rtc.ConnectionQuality.QUALITY_LOST and participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
            queen.reowe()  # results told in the seconds before may have gone to a closed call: owed again

    failed_mind = {"at": 0.0}  # when her mind last failed past its own retries (LiveKit's own verdict: not recoverable)

    def tell_unheard(words: str) -> None:
        """What whoever talks is told when their words did not reach her: said in a call, written in Listen."""
        task = asyncio.create_task(tell_plain(words, "hearing_silent", channel_now() if queen.call_mode != "listen" else "typed"))
        moving.add(task)
        task.add_done_callback(moving.discard)

    @session.on("error")
    def _on_error(ev) -> None:
        note("error", source=type(ev.source).__name__, error=str(ev.error))
        deaf = type(ev.error).__name__ == "STTError" and voice["on"]
        if deaf:  # (a try LiveKit makes again by itself is part of the same loss)
            since, last = voice.get("deaf", (0.0, 0.0))
            now = time.time()
            if now - last > (DEAF_SPOKE if voice.get("said", 0.0) > last else DEAF_GAP):
                since = now  # (a cough between two short breaks an hour apart makes no loss of them)
            if now - last > DEAF_OVER:
                voice.pop("deaf_told", None)
            voice["deaf"] = (since, now)
        # Who talks while her hearing is gone waits for an answer that cannot come: told once, when it lasts, until she hears
        # them again (_on_words). By time, never by a count, which each sentence starts anew; two breaks far apart are no loss.
        # A key that is not taken stays so: told by its name at the first sentence it does not hear.
        refused = deaf and of_a_key(getattr(ev.error, "error", None))
        if deaf and (refused or now - since >= DEAF_AFTER) and not voice.get("deaf_told"):
            voice["deaf_told"] = True
            tell_unheard(refused or "Viventium AI cannot hear you right now. What you type is answered.")
        if getattr(ev.error, "recoverable", True) is not False:
            return
        if type(ev.error).__name__ == "LLMError":
            failed_mind["at"] = time.time()
        # Nothing out of reach ends the conversation: the fourth failure in a row of her mind, her voice or her hearing closed it
        # for good, and the page stayed mute, all long back (tests/page_outage_test.py). LiveKit's own way (its events page,
        # "Continue after an error"): her mind and her voice are asked anew for each reply, her hearing by Queen.stt_node.
        ev.error.recoverable = True

    @session.on("user_input_transcribed")
    def _on_words(ev) -> None:
        voice.pop("deaf", None)
        voice.pop("deaf_told", None)
        voice.pop("wordless_told", None)
        if ev.is_final and ev.language and open_line(ears):
            ears.last_language = ev.language
        ears.wordless = 0.0

    @session.on("user_transcription_timeout")
    def _on_no_words(_ev) -> None:
        """A sentence that a line open all the time heard no words in: it says nothing of it, where a hearing asked piece by piece
        does (call/ears.py Waiting). The page hears for itself that one came to nothing; where nobody sees it she says so, once
        until words of theirs are heard again: a street or a television is no sentence of theirs. Not behind the line that she
        cannot hear them at all."""
        longest, ears.wordless = ears.wordless, 0.0  # (one voice of theirs: LiveKit adds up a turn's coughs)
        if (longest >= A_SENTENCE and voice["on"] and queen.call_mode == "talk" and session.agent_state != "speaking"
                and open_line(ears) and not read_here() and not voice.get("wordless_told") and not voice.get("deaf_told")):
            voice["wordless_told"] = True
            tell_unheard(HEARING_LINES["lost"])

    def _track(publication, participant) -> None:  # (telemetry: what a caller publishes; in a typed chat, nothing)
        note("track", track=rtc.TrackKind.Name(publication.kind), who=participant.identity[-8:])
    ctx.room.on("track_published", _track)

    async def next_greeting() -> None:
        # After hang-up: the next call's first line, written now by her own mind (brain/greeting.py), in its own
        # process for the same reason as the summary below.
        greeting.soon()

    ctx.add_shutdown_callback(next_greeting)

    async def remember_call() -> None:
        # After hang-up: an episodic Life summary (Memory/Conversations), in its own process so the
        # job's shutdown timer can't cut it off.
        from core import helpers
        if helpers.available() and os.environ.get("LIFE"):
            with state.log_file("memory.log") as log:
                subprocess.Popen([sys.executable, "-m", "core.life", "summary", ctx.room.name], cwd=ROOT,
                                 stdout=log, stderr=log, stdin=subprocess.DEVNULL)

    ctx.add_shutdown_callback(remember_call)
    note("call_start", one_path=True, timing={**TIMING, "turn_model": os.environ.get("TURN_MODEL", "automatic"),
                                              "turn_threshold": os.environ.get("TURN_THRESHOLD") or None,
                                              "drafts": DRAFTING, "drafted_timing": DRAFTED_TIMING})

    def alive() -> None:  # someone is talking with her now: heavy background model work and a settings restart
        def hold() -> None:
            if not voice.get("ended"):
                state.hold_call(ctx.room.name)
                if voice.get("ended"):  # hang-up may have released while this refresh was on disk
                    state.release_call(ctx.room.name)
        if not voice.get("ended"):
            disk.submit(hold)

    worded = {"at": 0.0}  # when the conversation last had words
    rung = asyncio.Event()  # (look for results to tell now: keep_telling)

    async def beat() -> None:
        """While his microphone is on, she is live from its first second to its last. While he types, the page can stay
        open in a tab for days, so she is live only around its turns (alive, above), and like a Telegram chat a pause of
        CHAT_PAUSE reaches Life: one summary of what was said since the last one (core/life.py marks it); what is left
        is summarised when the page is closed, as a call's is. Started only once everything a pass uses exists (below,
        after her opening); a pass that fails is noted and the next one goes on (it once ended at its
        first pass, unnoticed, and the menu bar's dot went out a minute into every conversation)."""
        kept = 0.0
        while not voice.get("ended"):
            try:
                if voice["on"] or voice.get("deciding") or voice.get("result"):  # (a result spoken while muted: its place)
                    await disk.run(conversation.touch, ctx.room.name)  # (the menu bar sees this conversation open: core/live.py)
                else:  # (not talking, nothing being decided: no place held, even if a write that freed it had failed)
                    told_menu(call=False)
                if voice["on"] or session.current_speech is not None:  # (a long answer is still a turn)
                    alive()
                elif worded["at"] > kept and time.time() - worded["at"] > life.CHAT_PAUSE and not await asyncio.to_thread(state.call_live):
                    kept = worded["at"]
                    await remember_call()
            except Exception as e:  # noqa: BLE001 (one pass: the next one still keeps the conversation open)
                note("error", source="status loop", error=f"{type(e).__name__}: {str(e)[:160]}")
            await asyncio.sleep(BEAT_EVERY)
    beating: list[asyncio.Task] = []  # (beat, once started: after her opening, below)

    async def ended() -> None:
        voice["ended"] = True
        for task in beating:
            task.cancel()
        disk.close()  # stale status/telemetry is optional; it must not consume the SDK's shutdown budget
        state.release_call(ctx.room.name)  # (only its own: another page's call keeps her from a restart)
        conversation.gone(ctx.room.name)  # (this room's own status: another page's stays)
        if voice.get("over"):  # (nobody comes back to it: LiveKit would keep it as long as for a return, route.ts KEPT)
            with contextlib.suppress(Exception):
                await ctx.delete_room()
    ctx.add_shutdown_callback(ended)
    # Someone is there to hear her: an abrupt hang-up leaves the session open for a reconnect, and a
    # result said then would be lost (it stays owed until they are back, or for the next channel).
    # (Its connection quality goes LOST within seconds of a closed browser; the participant only
    # leaves the room when LiveKit's reconnect window ends, about 20 s later.)
    opened = time.time()
    earlier = await asyncio.to_thread(relationship.recent, history_room(call=True))  # (its reader's room)

    async def notice(words: str) -> None:
        """Keep the account notice off the reply's audio queue in Quiet and Listen."""
        if voice["on"] and queen.call_mode == "talk":
            session.say(words, add_to_chat_ctx=False)
        else:
            await show(words)
    queen = Queen(history=earlier, call_id=ctx.room.name, record=note, show=show, show_approval=show_approval,
                  show_notice=notice,
                  extra_tools=[*file_tools(ctx.room.name, channel_now, files, show, note),
                               switch_mode(ctx.room.name, lambda told: menu_asked(told), hears=lambda: his_microphone(),
                                          voiced=lambda: ears is not None and mouth is not None,
                                          in_front=lambda: at_page() and not voice["hidden"] and voice.get("used", True))],
                  files=files.named,
                  offer_worker_file=offer_worker_file, screen=screen,
                  lookup_worker_files=workers.lookup_worker_files, workers=workers,
                  present=someone_to_tell,
                  channel="typed", mode="chat")  # (until his microphone is on: set_voice)

    queen.voice_failed, queen.silent = voice_failed, silent
    listen_for_turns(queen, his.phone_audio)

    async def approval_settled(code: str, text: str) -> None:  # (said on that request's own card: the transcript)
        # (with what was asked, for a page that was opened again since: it has no card of it)
        await ctx.room.local_participant.send_text(text, topic="lk.chat", attributes={
            "viv.approval.code": code, "viv.approval.asked": asked_here.get(code, "")})
        note("shown", text=text)
    queen.approval_settled = approval_settled

    async def quiet_heard(mode: str, turn_id: str) -> None:  # (heard, and kept quiet by the call's mode: the page shows
        # one line saying so, with one tap to Talk: call-mode.tsx; the mode and the turn, never the words). Only to a
        # page here and in view (screen, viv.seen): nobody looking, nothing to show, and her record says so.
        if not screen() or voice["hidden"]:
            note("quiet_unseen", mode=mode)
            return
        await ctx.room.local_participant.send_text(json.dumps({"mode": mode, "turn": turn_id}), topic="viv.quiet")
        note("quiet_told", mode=mode)
    queen.quiet_heard = quiet_heard

    def they_began() -> None:  # (a greeting still being written is of no use now, and this Mac's mind has one place)
        voice["theirs"] = time.time()  # (they came with something: picks_up)
        if queen.opening is not None:
            queen.opening.cancel()
            if not voice["on"]:  # (typed, an answer to a question of hers: a microphone turned on later is still greeted)
                queen.opening = None

    async def write_greeting() -> None:
        if (await mode_now() != "talk"  # (Quiet and Listen: no greeting is said)
                or resumes_call(await asyncio.to_thread(relationship.recent), time.time())
                or conversation.first_conversation(claim=False) is not None):
            return
        if not await greeting.write(queen.opening_words) and not await asyncio.to_thread(greeting.kept):
            unwritten["at"] = time.monotonic()  # (her mind gave no words: not asked again at every glance)

    unwritten = {"at": float("-inf")}  # (when one last failed: not tried again within GREETING_REST)

    def written(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:  # (a refusal, or too late: greet writes it live)
            unwritten["at"] = time.monotonic()

    def greeting_ready() -> None:
        """Her next first words written while her page opens or comes back into view, if none written ahead still hold
        (older than greeting.FRESH, or something was said or done since), so a tap finds them there or on their way
        (Queen.greet). Only where the next microphone on would be greeted, never in place of her first hello; given up
        at his first word (they_began). Not on her ChatGPT plan: it answers only what is asked, so another mind would write
        this, slower than the plan answers the tap itself."""
        if (voice["greeted"] or said_here["any"] or voice.get("ended") or ears is None or mouth is None
                or os.environ.get("QUEEN") == "chatgpt_plan" or time.monotonic() - unwritten["at"] < GREETING_REST
                or queen.opening is not None and not queen.opening.done()):
            return
        queen.opening_words.clear()
        queen.opening = asyncio.create_task(write_greeting(), name="greeting")
        queen.opening.add_done_callback(written)

    def a_return(rows) -> bool:
        """Their last talk lies a real pause back (life.CHAT_PAUSE, on every channel), and no line of hers has picked it up yet."""
        return any(r.get("role") == "user" for r in rows) and greeting.opener(rows) is None and not resumes_call(rows, time.time())

    def owed() -> bool:  # (a Worker's result or question waits, or a moment they asked for has come or comes within the minute)
        return (any(jobs.tellable(job) or jobs.open_questions(job) for job in jobs.open_jobs())
                or any(not item.get("routine") for item in schedules._load("due"))  # (her own nights are nothing to tell)
                or any(schedules.instant(item["at"]).timestamp() < time.time() + 60 for item in schedules.upcoming() if not item.get("paused")))

    async def after_a_pause() -> list:
        """One room can stand for days, her window closed and opened again. After a real pause what comes next in it opens anew,
        as in a new room: she may pick up once more. Never while her very first hello waits. The rows, if nothing is going on."""
        def here() -> bool:
            return (voice["on"] or inbox.coming or time.time() - max(worded["at"], inbox.came, voice.get("theirs", 0.0)) < life.CHAT_PAUSE
                    or queen.first_speech is not None and not queen.first_speech.done())
        rows = [] if here() else await asyncio.to_thread(relationship.recent)
        if here() or conversation.first_conversation(claim=False) is not None:
            return []
        if any(row.get("role") == "user" for row in rows) and not resumes_call(rows, time.time()):
            voice["greeted"] = said_here["any"] = False
            queen.first_speech = None  # (over long ago: a room that heard her very first hello opens anew too)
        return rows

    async def picks_up() -> None:
        """On a return after a real pause with their microphone off, the line a call would open with (brain/greeting.py: her own
        mind's, from the last talk) stands on the page, never said aloud. Never before an answer: whatever they typed or
        pressed on the way in has its own; a result, a question or a reminder comes in its place; one still not written by then
        is left. It is her hello: a microphone turned on next, here or on the phone, has it said aloud at once (Queen.greet)."""
        if voice["greeted"]:
            return
        for waited in range(HEARING_COMES):  # (until her hearing is there their page keeps a press on Talk, and she knows nothing of it)
            if await asyncio.to_thread(lambda: mac_voice.hearing() != "preparing" or mac_voice.held_up()):
                break
            await asyncio.sleep(1)
        else:
            return
        await asyncio.sleep(PICKS_UP * 2 if waited else PICKS_UP)  # (their page looks for it once a second, then opens the microphone)
        if (draft := queen.opening) is not None and not draft.done():
            await asyncio.wait({draft}, timeout=WRITES_FOR)
        rows, waits, mode = await asyncio.to_thread(relationship.recent), await asyncio.to_thread(owed), await mode_now()
        line = await asyncio.to_thread(greeting.kept)
        if (not line or waits or mode != "talk" or not a_return(rows) or voice["greeted"] or said_here["any"]
                or voice["on"] or his_microphone() or inbox.coming or time.time() - max(inbox.came, voice.get("theirs", 0.0)) < life.CHAT_PAUSE
                or voice.get("hidden") or voice.get("ended") or linked() is None or not screen()
                or queen._result_first() or session.current_speech is not None):
            return
        if not greeting.shown(line):
            return
        voice["opener"] = True
        note("greeting", ahead=True, on_page=True)
        session.output.set_audio_enabled(False)
        try:
            with contextlib.suppress(RuntimeError):  # (the room closes at this moment)
                await delivery.say_greeting(session, soul.opened(line))
        finally:
            if voice.pop("opener", False):  # (it did not get there)
                greeting.shown(line, page=False)

    async def returned(told) -> None:
        """Once her page has said how it is seen (told: seen, below): in view, or in use again, in a room that was open already,
        they are back. Turning to another window is no return."""
        used = voice.get("used")
        if await told == "used" and used:  # Typing in the open conversation is not a return to greet.
            return
        if not voice["opened"] or voice.get("hidden") or used and not voice.get("used"):
            return
        rows = await after_a_pause()
        greeting_ready()  # (a room that opens anew greets at the next tap: written now, also where nothing goes on the page)
        if a_return(rows):
            await picks_up()

    async def typed(sess: AgentSession, words: ChatMessage, sender: str) -> None:  # typed on the page, while talking or not
        alive()                                                       # same per-turn notes as speech (LiveKit's own default, plus prepare)
        page_listening.set()
        text = attachments.said(words)  # (the runtime acts on his own words only, never on what a file says)
        media = (getattr(words, "extra", None) or {}).get("note", {})
        recorded = media.get("kind") in ("voice", "video")

        def save_note(note: dict) -> None:
            row = relationship.append("user", attachments.record_text(words), channel_now(), call_id=ctx.room.name,
                                      item=words.id, files=words.extra.get("files"), note=note, since=words.extra.get("since", ""),
                                      own=[] if note.get("error") else None, once=True)
            if not row:
                raise OSError("Recording was not saved")
            inbox.saved(words.id)

        async def keep_only(problem: dict) -> None:
            save_note(problem)
            if keeps := voice.get("page_keeps"):
                await keeps("elsewhere")

        during_call = "A call started. Send the note again after the call."
        if recorded and on_a_call():
            return await keep_only({**media, "error": during_call})
        if media.get("error") and (recorded or not text.strip()):
            return await keep_only(media)
        # A press on a card is an answer to her Worker, never words to her: her reply in progress goes on (it was cut
        # off here, and the result she was just telling had to be begun again), and so does a greeting being written.
        if not media and (press := workers.approval_choice(text)):
            reply = await workers.approval_reply(text, local_page=ctx.room.name if mac_participant(sender) else "")
            await ctx.room.local_participant.send_text(reply, topic="lk.chat", attributes={"viv.approval.code": press[1]})
            note("shown", text=reply)
            inbox.saved(words.id)
            return
        they_began()
        if phone_output is not None:
            phone_output.cancel_pending()
        async with sess._claim_user_turn():
            if recorded and on_a_call():
                return await keep_only({**media, "error": during_call})
            first = queen.first_speech
            if first is not None and not first.done():
                first.interrupt()  # the install greeting yields immediately, including its pending tour calls
            # LiveKit can think beside another typed reply. Between tool steps
            # there may be no current speech, but interrupt would cut queued replies too.
            speech = sess.current_speech
            writing = [s for s in getattr(queen, "_writing", {}) if getattr(s, "_typed_line", None)]
            sinks = getattr(sess, "output", None)
            voiced = sinks and sinks.audio_enabled and sinks.audio is not None
            quiet = voiced and queen.call_mode == "wing"
            page_lines = getattr(queen, "played", None)
            muted = voiced and page_lines is not None and not speaks_now()
            if voiced and speech is not first and speech not in writing and (
                    getattr(speech, "_person_words", False) or quiet and getattr(speech, "_audible", False)):
                writing.append(speech)
            beside = bool(writing) and (speech is None or speech in writing)
            if beside and voiced and page_lines is not None:
                for earlier in writing:
                    if not (quiet and getattr(earlier, "_audible", False)):
                        page_lines.finish_in_text(earlier)
            if not beside and speech is not None and speech is not first and not speech.done():
                # (with her voice: her mind's mark, brain/queen.py llm_node, never her voice's end; none before it began.
                # With none (her output's audio off or absent, as LiveKit reads it for a reply): LiveKit's own end of its
                # generation, when her words stand on the page; cut before it, a whole written answer lost its last words)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(speech._written.wait() if voiced else speech._wait_for_generation(), 10)
            if recorded and on_a_call():
                return await keep_only({**media, "error": during_call})
            # Talk reaches the room before its microphone. Only a line right behind that press waits,
            # at most until 750 ms after it. No microphone, no sound: the whole answer is still written.
            if (starting := voice.get("starting")) and queen.call_mode == "talk":
                left = voice["pressed"] + 0.75 - time.time()
                if left > 0:
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(starting.wait(), min(left, 0.75))
            # A call may have started during either wait. Keep the note without interrupting it.
            if recorded and on_a_call():
                return await keep_only({**media, "error": during_call})
            result_item = None
            if not beside:
                # A result already playing has a live caption. End its sound, letting LiveKit
                # finish that line before the new turn. Cutting it would also queue a repeat.
                telling = getattr(queen, "telling", None)
                if voiced and page_lines and telling and telling[0] is speech and getattr(speech, "_played", False):
                    page_lines.finish_in_text(speech)
                    if not speech.done() and (whole := getattr(speech, "_whole", "")):
                        result_item = page_lines.keep(speech, whole, channel=channel_now(), at=int(speech._played * 1000) / 1000)
                    else:
                        with contextlib.suppress(Exception):
                            await asyncio.wait_for(speech._wait_for_generation(), 2)
                else:
                    await sess.interrupt()
            if recorded and on_a_call():
                return await keep_only({**media, "error": during_call})
            turn_ctx = queen.chat_ctx.copy()
            # The next answer needs the line already on the page. LiveKit still has its sound to clear.
            if result_item and not turn_ctx.get_by_id(result_item):
                turn_ctx.add_message(role="assistant", content=whole, id=result_item, created_at=words.created_at - 1e-3)
            await queen.prepare(turn_ctx, text, words.created_at, attended=True, turn_id=words.id, message=words,
                                voice_note=recorded and bool(text.strip()),
                                page=ctx.room.name if mac_participant(sender) else "")  # (as a press on a card is told apart)
            if recorded:
                answering = False
                try:
                    if on_a_call():
                        return await keep_only({**media, "error": during_call})
                    save_note(media)
                    answering = True
                finally:
                    if not answering:
                        feelings._end_turn(queen.call_id, queen.turn)
                        queen._answering = None
            reply = Queen.reply_to_turn(queen, sess, user_input=words, chat_ctx=turn_ctx)
            reply._typed_line = words.id
            if page_lines and not recorded:
                if voiced:
                    reply._speaks_now = speaks_now
                    reply._text_only = muted
                if beside:
                    reply._write_ahead = page_lines.ahead
            if recorded:
                reply._telegram_voice = True  # (Queen's existing voice-note delivery and transcription)
                reply._page_only = True
                reply._note_kind = media["kind"] if chat_notes.VIDEO_REPLIES else "voice"
                reply._note_turn = queen._words

    # Talk, Quiet or Listen: talking starts the way the settings page says, and the page switches it live.
    # (While he types it is always a conversation: she answers what is typed to her.)

    def his_microphone(muted: bool = False) -> bool:
        """Whether he has a microphone on in this room, on his page or a call leg of it (or, before LiveKit links anyone,
        anyone but an agent): a published microphone track that is not muted (muted: or muted, its track still in the
        room). Read from the room each time (His)."""
        return his.microphone(muted)

    def in_the_call() -> bool:
        """Whether he is connected to the call here: talking, or his microphone muted with its track still in this room
        (a mute is not a mode and not a hang-up), while he is there. His results follow the call's
        mode then (result_voice); his own turns still follow his microphone (set_voice)."""
        return (voice["on"] or his_microphone(muted=True)) and queen.present()

    def on_a_call() -> bool:
        """Whether a recording they send now is only kept, for a call is on. Their page's own microphone, turned off, stays in
        the room and is no call; a phone's, muted, is one."""
        return (voice["on"] or his.ears() != his.page()) and queen.present()

    def speaks_now() -> bool:
        """Whether her next words are said: while his microphone is on, and never in Listen, whatever is typed to her there."""
        return voice["on"] and queen.call_mode != "listen"

    def sound_follows() -> None:
        """Her sound for her next replies (speaks_now), asked wherever his microphone or the mode changes. A reply in progress
        keeps its way out: one she is speaking finishes aloud when his microphone goes off (a cough is not a hang-up), and one
        she is writing finishes as text (turning her voice on mid-reply would hold the rest of its text for audio that never
        comes)."""
        speaking = session.current_speech
        if speaking is None or speaking.done():
            session.output.set_audio_enabled(speaks_now())
            return

        async def output_after(handle) -> None:
            with contextlib.suppress(Exception):
                await handle
            if not voice.get("telling"):  # (a result waited for that reply too: its way out is its own, and sets this behind it)
                session.output.set_audio_enabled(speaks_now())
        later = asyncio.create_task(output_after(speaking))
        moving.add(later)
        later.add_done_callback(moving.discard)

    def away() -> bool:
        """Connected to the call, but he may have left it: its page out of view or his
        microphone muted, and nothing from him for AWAY_AFTER. His own recent words (said or typed) or a microphone
        switch mean he is there, whatever the page shows (a covered window, a locked phone). Typed signals only. A
        result is then told here and on Telegram, and marked told only from Telegram's confirmed telling
        (Queen._spoken), never on this guess."""
        # (last there: his microphone switched, the page back in view, or his own words, said or typed)
        there = max(voice.get("heard", 0.0), worded.get("his", 0.0))
        return (in_the_call() and (voice.get("hidden", False) or not his_microphone())
                and time.time() - there > AWAY_AFTER)
    queen.away = away

    def only_written() -> bool:
        """Whether what she tells now is only a line in her window on this Mac: no talk is on, so nothing of it is heard."""
        return whose(linked()) == "page" and not on_a_call()
    queen.only_written = only_written

    def quiet_call() -> bool:
        """A call in Quiet he is connected to, muted or not: a result is written here with its link, never spoken by
        itself, and told aloud once he next speaks to her or picks Talk (brain/queen.py Queen.quiet_holds). His own
        reminders keep their ruling (core/clock.woken)."""
        return queen.call_mode == "wing" and in_the_call()
    queen.quiet_call = quiet_call

    def tells_aloud() -> bool:
        """Whether a result told now is spoken (result_voice): they are connected, muted or not, and not in Listen."""
        return queen.call_mode != "listen" and in_the_call()
    queen.tells_aloud = tells_aloud

    @contextlib.asynccontextmanager
    async def result_voice():
        """One result's telling here (Queen._present). While he is connected to the call it follows the mode he picked,
        never his microphone: in Talk it is spoken, muted or not, if this room has a place to talk (MOST_CALLS; none:
        typed, as before), and in Quiet the same once he has spoken to her or picked Talk (before that it is shown,
        Queen.quiet_holds); in Listen it is shown, never spoken. Her voice is set for this telling only; after
        it, it is as speaks_now says again, and a place taken for it is given back."""
        if not in_the_call():
            yield
            return
        # (a reply of hers already on its way keeps its own way out, as in set_voice: her voice turned on mid-reply would
        # hold the rest of its text for audio that never comes)
        while (speaking := session.current_speech) is not None and not speaking.done():
            with contextlib.suppress(Exception):
                await speaking
        if "mode_read" not in voice:  # (their microphone is here, and the mode they saved is read as she begins to hear it: decide_voice)
            saved = await asyncio.to_thread(state.setting, "call_mode", "talk")
            if "mode_read" not in voice:  # (one they picked meanwhile wins)
                queen.call_mode = saved
        def aloud() -> bool:
            return queen.call_mode != "listen" and not queen.quiet_holds()

        speak = aloud() and mouth is not None and (voice["on"] or await place_to_talk())
        voice["result"] = took = speak and not voice["on"]  # (a place held for this telling: the beat keeps it)
        speak = speak and aloud()  # (as the mode is now: another may have been picked while the place was asked for)
        voice["telling"] = True  # (its way out is this telling's own until it is over: switch_to)
        session.output.set_audio_enabled(speak)
        note("result_voice", spoken=speak, mode=queen.call_mode, microphone=voice["on"])
        try:
            yield
        finally:
            voice["result"] = voice["telling"] = False
            session.output.set_audio_enabled(speaks_now())
            if took and not voice["on"]:
                told_menu(call=False)
    queen.result_voice = result_voice

    said_here = {"any": False}  # (anything said in this room yet: a first microphone on is then a call's opening)

    def can_tell() -> bool:  # talking in Talk or Quiet with him there; typing only around his turns (core/jobs)
        if not voice["on"]:
            return time.time() - max(worded["at"], voice.get("back", 0.0)) < 60 and not voice.get("apart")
        return queen.call_mode != "listen" and queen.present()
    switching_voice = asyncio.Lock()

    async def set_voice(opening: bool = True) -> None:
        """His microphone decides, read now: on, she hears and speaks (a call: her voice style, Talk, Quiet or Listen as
        the settings page says, she is live throughout); off, she hears nothing and writes (her chat style, live only
        around turns). A reply she is speaking when it goes off finishes aloud (a microphone muted for a cough is not a
        hang-up); her next ones are written unless it is back on. The same session, context, work and room either way."""
        async with switching_voice:
            voice["deciding"] = True
            try:
                await decide_voice(opening)
                # The microphone can move between page and phone without going off.
                phone = voice["on"] and his.phone_audio()
                if phone != voice.get("phone_audio", False):
                    voice["phone_audio"] = phone
                    if phone:
                        asyncio.create_task(warm_listener(queen, his.phone_audio))
                    elif child := getattr(queen, "_listener", None):
                        queen._listener = None
                        child.stdin.close()
            finally:
                voice["deciding"] = False

    async def decide_voice(opening: bool) -> None:  # (set_voice's body, under its lock)
        on = his_microphone()
        if on != voice.get("mic", False):  # (his microphone, as it is: kept in the turn log whatever follows)
            voice["mic"], voice["heard"] = on, time.time()
            voice["theirs"] = time.time()  # (Talk on or off is something of theirs: picks_up)
            note("microphone", on=on, **({} if ears is not None and mouth is not None else {"voice_parts": False}))
            told_menu()  # (the menu bar's Ears is this microphone: core/live.py)
            if not on:
                # (a call that waited for a place: said again if he turns it on again; and Talk that went on by itself
                voice["waits"] = voice["itself"] = False  # after her first hello is over: from here only his own press)
        if on and (ears is None or mouth is None):  # (no voice parts here: typing goes on; said once per microphone)
            if not voice.get("told"):
                voice["told"] = True
                await show("Talking needs this Mac's voice parts, and they are not set up yet. Typing works.")
            return
        voice["told"] = False
        if on and (notice := await asyncio.to_thread(voice_notice)) and notice != voice.get("download_notice"):
            voice["download_notice"] = notice
            await show(notice)
        if on == voice["on"]:
            return
        # At most MOST_CALLS rooms talk at once on this Mac (core/live.take_call): one more waits, typing still works,
        # and is told so once; it starts talking by itself as soon as a place is free (wait_to_talk), while his
        # microphone stays on.
        if on and not await place_to_talk():
            if not voice.get("waiting"):  # (first: asking again never depends on the notice below arriving)
                voice["waiting"] = True
                later = asyncio.create_task(wait_to_talk())
                moving.add(later)
                later.add_done_callback(moving.discard)
            if not voice.get("waits"):
                voice["waits"] = True
                note("call_waits", most=MOST_CALLS)
                with contextlib.suppress(Exception):  # (a notice that cannot be sent now: the call still waits)
                    await show(f"Viventium AI is already talking in {MOST_CALLS} other conversations on this Mac. "
                               "Talking here starts by itself when one of them ends; typing works now.")
            return
        voice["on"] = on
        if on:
            spoke.clear()
            for last_call in ("deaf", "deaf_told", "wordless_told"):  # (that she cannot hear them is said in each call: _on_error)
                voice.pop(last_call, None)
            ears.wordless = 0.0
            first_words.heard = False
            hearing_ready()
        elif queen.call_mode == "wing" and (waiting := getattr(ears, "waiting", None)):
            waiting.let_go()  # (said beside her; what was said in Listen is kept however late it comes: queen.said_in)
        told_menu(call=on)  # (a call now, or not: its place among the calls at once is kept or freed)
        session.input.set_audio_enabled(on)
        queen.said_in = None if on else queen.call_mode
        if not on:
            await last_words(session)
        if not voice.get("telling"):  # (a result being told keeps its way out, and sets this behind it: result_voice)
            sound_follows()
        queen.mode, queen.channel = ("call", "call") if on else ("chat", "typed")
        inbox.channel = queen.channel
        if on:
            if starting := voice.pop("starting", None):
                starting.set()
            if await asyncio.to_thread(live_voice.now):  # (a voice chosen since her voice was made: the one she speaks with now)
                with contextlib.suppress(Exception):
                    queen.update_options(tts=tts())
            if "mode_read" not in voice:  # (the settings page's choice on the first microphone in this room; after
                # that, what the user switched to on the page stays, through a mute and back)
                saved = await asyncio.to_thread(state.setting, "call_mode", "talk")
                if "mode_read" not in voice:  # a live choice while the disk read ran wins
                    voice["mode_read"] = True
                    queen.call_mode = saved
                    sound_follows()  # (Listen, saved: no sound)
                    if phone_output is not None:
                        phone_output.changed()
            answers_ready()  # (she may greet him first)
        await update_voice_instructions(queen, on)
        note("voice_on" if on else "voice_off")
        if on:
            if voice.get("out"):  # (it did not answer in the call before: tried now, voice_back)
                voice["again"].set()
            note("mode", mode=queen.call_mode)
            timed()  # (his first words' timing, before he speaks)
            if can_tell():
                await disk.run(jobs.here, channel_now())  # (its file lock off the call's loop, in order: core/offloop)
            if opening and voice["opened"] and not voice["greeted"] and not said_here["any"] and queen.first_speech is None:
                voice["greeted"] = True  # nothing said yet: it opens as a call does, once
                # (beside this lock, as her replies are: a hang-up while she greets is seen at once, and the next call starts)
                opener = asyncio.create_task(opens())
                moving.add(opener)
                opener.add_done_callback(moving.discard)

    async def opens() -> None:
        """Talk pressed in a room where nothing was said yet: her hello, unless they talked with her elsewhere just now (the
        phone, Telegram: words of theirs, or a hello they heard). A line of hers still waiting on a page is that hello."""
        if goes_on := await asyncio.to_thread(lambda: resumes_call(relationship.recent(), time.time())):
            queen._read_ahead()  # (as after a hello: this Mac's mind has the talk read before their first words)
        await greet([], [], already_opened=goes_on)

    moving: set[asyncio.Task] = set()
    spoke, first_words = asyncio.Event(), FirstWords()  # (somebody spoke since her ears opened; and from before)

    async def they_speak_first() -> bool:
        """As a call opens: do they speak already, right at their tap or before she was there (their microphone then
        brings those words)? She listens to them, and greets nobody over their words. A sound without words (a cough) is
        not that: NO_WORDS after it she greets."""
        wait = SPEAKS_FIRST
        if his.brings_words():
            await first_words.come(WORDS_ARRIVE + 1)
            wait += first_words.seconds / 20  # (her voice detection goes through them many times faster than they were said)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(spoke.wait(), wait)
        still = time.monotonic()
        while spoke.is_set() and not (first_words.heard or said_here["any"]) and session.current_speech is None:
            if session.user_state == "speaking" or getattr(ears, "asked", 0):  # (her hearing may take seconds to wake)
                still = time.monotonic()
            elif time.monotonic() - still > NO_WORDS:
                if queen.opening is not None and queen.opening.cancelled():
                    queen.opening = None  # (given up for that sound by they_began: she writes it now)
                return False
            await asyncio.sleep(0.05)
        if spoke.is_set():
            note("greeting", ahead=False, said=False)
        return spoke.is_set()

    async def greet(ready: list, running: list, already_opened: bool = False) -> None:
        if not already_opened and voice["on"] and queen.call_mode == "talk":
            already_opened = await they_speak_first()
        await queen.greet(ready, running, already_opened=already_opened)
        # A sound while it was still being written has given it up (they_began): with no words in it she greets after all.
        if (not already_opened and voice["on"] and queen.call_mode == "talk" and queen.opening is not None
                and queen.opening.cancelled() and not await they_speak_first()):
            await queen.greet([], [])

    async def place_to_talk() -> bool:
        """Whether this room may talk now (core/live.take_call: at most MOST_CALLS at once). A place check that fails
        (its files cannot be read or written) lets the call on and says so in the log: the limit guards this Mac, and a
        broken check must not take her voice away from a call that has its place."""
        try:
            followed = his.ears()
            return await disk.run(conversation.take_call, ctx.room.name, await mode_now(), MOST_CALLS,
                                  on_this_mac(followed), whose(followed))
        except Exception as e:  # noqa: BLE001
            note("error", source="call place", error=f"{type(e).__name__}: {str(e)[:160]}")
            return True

    async def wait_to_talk() -> None:  # a call waiting for a place: asked again every few seconds while his microphone is on
        try:
            while voice.get("mic") and not voice["on"]:
                await asyncio.sleep(3)
                try:
                    await set_voice()
                except Exception as e:  # noqa: BLE001 (one failed look: the next one, 3 s later)
                    note("error", source="call waits", error=f"{type(e).__name__}: {str(e)[:160]}")
        finally:
            voice["waiting"] = False

    def microphone_moved(*_args) -> None:
        task = asyncio.create_task(set_voice())
        moving.add(task)
        task.add_done_callback(moving.discard)

    async def switch(reader, person) -> None:  # (person: None for his page back before LiveKit lists it)
        mode = (await reader.read_all()).strip()
        if person is None:
            if voice.get("ended"):
                return
        elif not (ctx.room.remote_participants.get(person.identity) is person
                and (phone_start is None or phone_start.live(person, mode))):
            return
        voice["pressed"] = time.time()  # (menu_asked: no save of an earlier press goes over it)
        if mode in ("talk", "wing", "listen"):  # (Talk too while she is in Talk already: their microphone can come before the
            voice["mode_read"] = True  # save of this press, and would bring back the mode saved before it: decide_voice)
        if mode == "talk" and not voice["on"]:
            voice.setdefault("starting", asyncio.Event())
        await switch_to(mode)

    async def switch_to(mode: str) -> bool:  # Talk, Quiet or Listen, now (the page's switch, or the menu bar's)
        if mode not in ("talk", "wing", "listen") or mode == queen.call_mode:
            return False
        if phone_output is not None:
            phone_output.cancel_pending()
        if (mode == "talk" or queen.call_mode == "listen") and (waiting := getattr(ears, "waiting", None)):
            waiting.let_go()  # (said to be heard: coming late, she would take them for words to her)
        queen.call_mode = mode
        voice["mode_read"] = True  # (chosen for this room now: a microphone turned on later keeps it)
        note("mode", mode=mode)
        if phone_output is not None:
            phone_output.changed()
        told_menu()
        if mode == "listen":  # she stops speaking at once
            with contextlib.suppress(Exception):
                await session.interrupt()
        if mode == "listen" or voice["on"] and not voice.get("telling"):  # (a result being told keeps its way out, but in Listen)
            sound_follows()
        return True

    async def mode_now() -> str:  # how she is on this conversation's call: chosen for this room, else what Settings says
        return queen.call_mode if "mode_read" in voice else await asyncio.to_thread(state.setting, "call_mode", "talk")

    def told_menu(call: bool | None = None) -> None:  # the menu bar sees the open conversation as it is (core/live.py): his
        # microphone, the mode. Whether it holds a call's place is written only from what was decided (call: set_voice, when
        # she starts or stops talking); any other status keeps it as it is (core/live.write), so a mode change while a
        # place is being asked for neither gives back one just given nor claims one never given.
        ears_now = voice.get("mic", False)
        mode = queen.call_mode if "mode_read" in voice else None
        followed = his.ears()
        here = on_this_mac(followed)  # (whose microphone her ears follow: this Mac's shows the menu bar's dot, a phone's not)
        of = whose(followed)  # (and which: her voice here coming back after a crash waits for its old self to go)

        waits = voice.get("apart", False)
        speaking = session.agent_state == "speaking"  # (her words are kept once she has said them all: a story takes minutes)

        def write() -> None:
            if waits:  # (nobody of his here: no conversation is open)
                return conversation.apart(ctx.room.name)
            with contextlib.suppress(OSError):
                conversation.write(ctx.room.name, ears_now, mode if mode is not None else state.setting("call_mode", "talk"),
                                   call=call, here=here, whose=of, speaking=speaking)
        disk.submit(write)

    async def menu_asked(told: dict) -> None:
        """The menu bar (or Settings) changed what the open conversation follows (core/live.py): the mode now, and the
        page told what it does itself (its microphone, the mode it shows, how she is shown) on the room's text stream."""
        if told.pop("feelings", False):
            activity.cue("feelings")
        # (Quiet pressed and then Talk: on a busy Mac the save of the first is read here seconds after the second was heard)
        if told.get("mode", queen.call_mode) != queen.call_mode and (told.get("mode_at") or time.time()) < voice.get("pressed", 0):
            told = {k: v for k, v in told.items() if k not in ("mode", "mode_at")}
        if "mode" in told:
            if told["mode"] in ("talk", "wing", "listen"):
                # (already so here, the page is still told: it can show another, e.g. Listen saved and a typed-only
                # page, then Talk from the menu bar)
                await switch_to(told["mode"])
                voice["mode_read"] = True
            else:
                told = {k: v for k, v in told.items() if k != "mode"}
        if told:
            with contextlib.suppress(Exception):
                await ctx.room.local_participant.send_text(json.dumps(told), topic="viv.live")
    switching: set[asyncio.Task] = set()

    def on_mode(reader, who) -> None:  # (from his page or a call leg of it: His.counts)
        if who != linked() and not his.counts(who):
            return
        voice["theirs"] = time.time()  # (a press on a mode is something of theirs too: picks_up)
        task = asyncio.create_task(switch(reader, ctx.room.remote_participants.get(who)))
        switching.add(task)
        task.add_done_callback(switching.discard)
    ctx.room.register_text_stream_handler("viv.mode", on_mode)

    async def seen(reader, identity: str) -> str | None:  # call-mode.tsx useSeen
        said = (await reader.read_all()).strip()
        if said in ("used", "unused"):  # (the window in use, or in view beside the app he works in: for his moments, looks)
            page = linked()
            if identity == page or page is None:
                voice["used"] = said == "used"
                if page and voice["used"] and not voice.get("hidden") and not voice.get("deciding"):
                    with contextlib.suppress(Exception):  # Typed messages get an answer even in Quiet. No voice needed.
                        fastmind.stand_ready(queen)
                        chatgpt_responses.warm(queen, used=True)
            return said
        hidden = said != "visible"
        if identity == linked() or linked() is None:
            voice["hidden"] = hidden
            if not hidden:
                voice["heard"] = time.time()  # (back in view: he is there)
                hearing_ready()
                greeting_ready()
            note("page_seen", visible=not hidden)
            was, voice["put"] = voice.get("put", 0.0), said == "away" and (voice.get("put") or time.time())
            if voice["put"]:  # (the window of her app here was closed, its page kept behind it: tools/menubar windowShouldClose)
                if identity not in ctx.room.remote_participants:  # (its line made again there: the goodbye before was none)
                    voice["came"] = time.time()
                while linked() is None and identity in ctx.room.remote_participants and not voice.get("over"):
                    await asyncio.sleep(0.2)  # (her session still starts, and knows the page then)
                if voice["put"] and not others(identity):
                    stands_by()
            elif linked() is not None and (was or not hidden):
                late = identity not in ctx.room.remote_participants
                if late:
                    voice["came"] = time.time()
                if was and not voice.get("apart"):  # (her voice in the menu bar kept her here: a card only a page can show comes with it now)
                    rung.set()
                came_back()
                if was and (keeps := voice.get("page_keeps")) and not voice.get("missed"):
                    await keeps("elsewhere")  # (one that lost its line asks by itself: files_asked)
                if late:
                    await asyncio.sleep(TOLD_LATE)
                    if not his.people():  # (a last word of a page that is gone)
                        stands_by()

    def on_seen(reader, who) -> None:
        task = asyncio.create_task(returned(seen(reader, who)))
        switching.add(task)
        task.add_done_callback(switching.discard)
    ctx.room.register_text_stream_handler("viv.seen", on_seen)

    # A photo or file in the box of their page goes along with what they say to her, as it does with the arrow. The page
    # says whether something lies there (viv.box), and sends it when a spoken turn of hers asks (call/ui: conversation-draft.tsx).
    def box_told(reader, who) -> None:
        async def told() -> None:
            revision = await reader.read_all()
            if linked() in (who, None):
                voice["box"] = (revision, time.time()) if revision not in ("", "0", "1") else None
        task = asyncio.create_task(told())
        switching.add(task)
        task.add_done_callback(switching.discard)
    ctx.room.register_text_stream_handler("viv.box", box_told)

    async def in_the_box(turn: str, ended: float | None):
        if not ended or not (box := voice.get("box")) or box[1] > ended or not page_here():
            return None
        return await inbox.beside(turn, lambda turn: ctx.room.local_participant.perform_rpc(  # (nor is one that sleeps)
            destination_identity=linked(), method="viv.box", payload=f"{turn}:{box[0]}", response_timeout=3, max_round_trip_latency=1.0))
    queen.in_the_box = in_the_box
    queen.release_box = inbox.release
    queen.resume_typed = inbox.late

    async def voice_changed(values: dict) -> None:  # chosen on the settings page meanwhile: her next spoken words
        try:
            new_voice = tts()
            voice_key.watch(new_voice)  # (her voice's own word on its key, for this voice too: call/voice_key.py)
            queen.update_options(tts=new_voice)  # (LiveKit swaps it in the live pipeline)
            if voice.get("out"):  # (the one before did not answer: this one is tried now, voice_back)
                voice["again"].set()
            await queen.update_instructions(await asyncio.to_thread(queen._compose_instructions))  # (her new voice's own tags, and its name)
            note("voice", tts=values.get("TTS", ""), voice=values.get("TTS_VOICE", ""))
            if voice["on"] and (notice := await asyncio.to_thread(voice_notice)) and notice != voice.get("download_notice"):
                voice["download_notice"] = notice
                await show(notice)
        except Exception as e:  # noqa: BLE001 (a voice that cannot be made: said in the log, the next change still applies)
            note("error", source="voice change", error=f"{type(e).__name__}: {str(e)[:160]}")
    voicing = asyncio.create_task(live_voice.follow(voice_changed))
    minding = asyncio.create_task(live_mind.follow(queen, session, note))  # (her mind chosen there: her next reply)

    async def stop_voicing() -> None:
        voicing.cancel()
        minding.cancel()
    ctx.add_shutdown_callback(stop_voicing)

    def transcript_ready(_reader, identity: str) -> None:
        if identity == linked() or not page_here() and his.counts(identity):  # (her voice in the menu bar, no page open: nobody
            page_listening.set()  # else is waited for)

    ctx.room.register_text_stream_handler("viv.transcript-ready", transcript_ready)

    # Stop, from the page's chat while she thinks or answers (agent-control-bar.tsx): her turn ends now, by LiveKit's own
    # interrupt, forced (a reply she is asked to stop is never one that may not be cut). Her Workers' jobs go on.
    stopping: set[asyncio.Task] = set()

    async def stop_now() -> None:
        queen.stopped()  # (first: what they stop is closed, never answered later by itself)
        first = queen.first_speech
        if first is not None and not first.done():
            first.interrupt(force=True)
        try:
            await session.interrupt(force=True)
        except RuntimeError as e:  # (her session is not running: nothing to stop)
            note("error", source="stop", error=f"{type(e).__name__}: {str(e)[:160]}")
            return
        note("stopped", by="page")

    def stop_asked(_reader, identity: str) -> None:
        if (who := linked()) is not None and identity != who:
            return  # (only the person she is with stops her)
        task = asyncio.create_task(stop_now())
        stopping.add(task)
        task.add_done_callback(stopping.discard)

    ctx.room.register_text_stream_handler("viv.stop", stop_asked)
    sound_on = asyncio.Event()  # (the page said her voice can be heard there now: core/page_sound.py)

    def sound_told(_reader, identity: str) -> None:
        if identity == linked():
            sound_on.set()

    ctx.room.register_text_stream_handler("viv.sound", sound_told)

    def unheard(_reader, identity: str) -> None:  # (the page heard a sentence here that nothing came of, and asks for it again)
        if identity == linked():
            voice["unheard"] = time.time()

    ctx.room.register_text_stream_handler("viv.unheard", unheard)
    session.input.set_audio_enabled(False)  # (typing until his microphone is on: set_voice, once started, below; set
    session.output.set_audio_enabled(False)  # before the room is attached, so nothing is heard or said meanwhile)

    leaving: list[asyncio.Task] = []

    async def over() -> None:  # (what his last seconds still decide, then the end: LiveKit's own departure time, 20 s)
        for _ in range(DECIDES):
            await asyncio.sleep(1)
            if queen.settled():
                break
        # Only confirmed recordings may finish beyond the normal departure window.
        if queen.writing_notes:
            await asyncio.wait(tuple(queen.writing_notes), timeout=chat_notes.REPLY_TIMEOUT - DECIDES + 1)
        ctx.shutdown("they left")

    async def somebody() -> bool:
        """Whether anybody is in the room she has come to. Her start can take half a minute on a busy Mac, and a page that was
        closed or loaded again meanwhile never comes back to it: such a room once kept the one place of a small Mac for
        five minutes, until LiveKit closed it. A page whose line is being made again is given a moment."""
        await ctx.connect()
        # (her page is told when a line is hers, and sends it again until then; and whoever keeps their first words is told
        # when her end of the microphone's way is made: call/ears.py)
        with contextlib.suppress(Exception):
            await ctx.room.local_participant.set_attributes({"viv.receipt": "1", "viv.line": "1"})
        if his.people():
            return True
        await disk.run(conversation.apart, ctx.room.name)  # (no conversation of theirs, and no place of one: core/live.py)
        try:
            await asyncio.wait_for(ctx.wait_for_participant(), COMES_BACK)
        except asyncio.TimeoutError:
            note("nobody")
            voice["over"] = True
            ctx.shutdown("nobody came")
            return False
        return True

    async def closing(person) -> None:
        """His goodbye ends the conversation. A page that makes its line again says it too, and is back within a second."""
        await asyncio.sleep(1.5)
        elsewhere = bool(workers.following) and await disk.run(jobs.elsewhere)  # (looked up first: nothing waits behind "back")
        back = his.people() or time.time() - voice.get("came", 0.0) < TOLD_LATE  # (its own word: at_page)
        if back or voice.get("over") or voice.get("dropped"):  # (back, and then really dropped off, meanwhile)
            if voice.get("apart") and not voice.get("over"):  # (back, but nobody sees it: his window is closed)
                lets_go()
            return
        # (work she follows and no other place of his to take it: it goes on here, for as long as LiveKit keeps her room, route.ts
        # KEPT. The conversation ends once it is over, or with another place of his: looks)
        if workers.following and not elsewhere:
            voice["keeps"], voice["leaves"] = True, person
            return lets_go()
        note("closing", who=person.identity[-8:])
        voice["over"] = True
        # (her process goes with her session: left alone in the room until LiveKit closed it, 20 s later, it held its
        # place, and a Mac with room for two said it had as many conversations open as it takes. While something of
        # his last seconds is still being decided, it ends as before: Queen.settled)
        session.once("close", lambda _: ctx.shutdown("they left") if queen.settled() else leaving.append(
            asyncio.create_task(over())))
        session.shutdown(drain=False)  # (LiveKit's public close: the one its own room input makes, not waiting
        # for her words to finish)

    def his_left(person) -> None:
        """The last of his gone. For one of LiveKit's own closing reasons the conversation ends, as before. Dropped off
        without a goodbye, she waits here for a return (route.ts KEPT): his page, or the call a locked phone was still on,
        whose page had dropped off before it."""
        page = person.identity == his.page()
        if not page and not his.leg(person):
            return
        closes = his.closes(person) and not (voice.get("dropped") and not page)
        if page:  # (a page that makes its line again says goodbye too, and starts with nothing of hers on it)
            voice["missed"], voice["came"] = True, 0.0
            voice["dropped"] = person.disconnect_reason not in room_io.types.DEFAULT_CLOSE_ON_DISCONNECT_REASONS
        elif session.current_speech and phone_output and person.disconnect_reason == rtc.DisconnectReason.CLIENT_INITIATED:
            # End unpublishes the microphone first. Release only this phone's reply even if its page stays.
            phone_output.moved()
            if phone_output.held and phone_output.held.sid == person.sid:
                phone_output.release()
        if others(person.identity):
            return
        # A dropped page can reconnect here while its microphone joins a new room.
        if voice.get("dropped") and (reply := session.current_speech):
            if phone_output and not page:
                phone_output.moved()  # Let the last leg reserve this reply for rejoin first.
            if not (phone_output and phone_output.held):
                queen.played.finish_in_text(reply)
        if closes:
            voice["apart"] = True
            rung.set()
            told_menu()
            leaving.append(asyncio.create_task(closing(person)))
        else:
            stands_by()

    def others(identity: str) -> list:  # (his page and its legs here beside this one, who see or hear her)
        return [p for p in his.people() if p.identity != identity and not put_away(p)]

    def stands_by() -> None:  # (no conversation any more, and no place of one: a page loaded again gets her at once)
        if not voice.get("over") and not voice.get("apart"):
            voice["apart"] = True
            rung.set()  # (no place of theirs from now on: another closed window keeps its work, Workers.let_go)
            told_menu()
            note("apart")
            lets_go()

    def lets_go() -> None:
        task = asyncio.create_task(gives_back())
        switching.add(task)
        task.add_done_callback(switching.discard)

    async def gives_back() -> None:
        """Nobody of his here for longer than a line takes to be made again, and she waits for a return: the work she follows
        and the results she owes go where he is, as at a hang-up. Back here, she takes up what nobody took (keep_telling).
        With no other place of his there, all of it stays with her until he is back or one is (Workers.let_go, looks)."""
        mine = voice["stands"] = object()

        def now() -> bool:  # (still nobody, and nothing under way that would start or tell one: that is finished first)
            return (alone() and queen.telling is None and session.current_speech is None and queen.settled()
                    and not workers.starting())

        def alone() -> bool:
            return bool(voice.get("apart")) and voice["stands"] is mine and not voice.get("over")
        if not voice.pop("keeps", False):
            await asyncio.sleep(COMES_BACK)
        while alone():
            if now():
                await disk.run(no_channel)
                if gone := now():
                    kept = await workers.let_go(queen) is False
                    voice["keeps"] = kept and alone()
                    note("kept" if kept else "gave_back")
                rung.set()  # (back meanwhile: she says at once that she is here, and takes up what is there)
                if gone:
                    return
            await asyncio.sleep(1)

    def no_channel() -> None:  # (nothing is told here now: her results and the moments this room took go elsewhere at once)
        jobs.gone()
        if hasattr(schedules, "release"):
            for kind in ("call", "typed"):  # (what it claimed while talking and while typing)
                schedules.release(kind, os.getpid())

    def his_back(person) -> None:  # the same page again: the conversation goes on, and what it missed is shown (files_asked)
        if person.identity == his.page() and not put_away(person) or his.leg(person):
            came_back()

    def came_back() -> None:
        if not voice.get("over") and voice.pop("apart", False):
            voice["heard"] = voice["back"] = time.time()
            voice["keeps"], voice["leaves"] = False, None
            note("back")
            told_menu()
            rung.set()  # (results that waited: told now)
    # (on the room before her session starts: it then runs ahead of LiveKit's own room input, which forgets its link to
    # his page when he leaves, so it reads his page while that link is there and a page that leaves at once still ends
    # the conversation; before she links anyone it closes nothing, and a close asked while she is still starting waits
    # for her start, then ends it)
    ctx.room.on("participant_disconnected", his_left)
    ctx.room.on("participant_connected", his_back)
    words = PhoneWords() if ctx.job.room.metadata == "viv.native-audio.v1" else None
    options = room_options()
    queen.played = PageLines(queen, lambda kind, size: activity.feel(kind, size, "voice"), next_in_chain=words)
    options.text_output = room_io.TextOutputOptions(next_in_chain=queen.played)

    def no_network(*_) -> None:  # (Wi-Fi off, before or in a conversation: the room on this Mac is still reached)
        if reach_this_mac():
            note("no_network")
    ctx.room.on("reconnecting", no_network)
    await asyncio.to_thread(no_network)
    if not await somebody():
        return
    staying = asyncio.create_task(stays(ctx.room, lambda: note("no_network")))  # (Wi-Fi turned off from here on)

    async def stop_staying() -> None:
        staying.cancel()
    ctx.add_shutdown_callback(stop_staying)
    greeting_ready()  # (her page is here: beside her start, never waited for)
    await session.start(room=ctx.room, agent=queen, room_options=options)
    queen.played.connect(session.output, ctx.room)
    first_words.keep(session, ctx.room, late=his.microphone(), lost=hearing_late,
                     tells=lambda: whose(his.ears()) != "page" or queen.call_mode != "talk")  # (his page hears for itself, in Talk, whether there was a voice in them)
    hearing_ready()

    # A room opened inside the conversation pause (a phone's cold return, the menu bar opened again, a call after
    # typing) continues the same conversation without another opener. First hello and owed results still follow
    # their own paths.
    resuming = resumes_call(earlier, time.time())
    if resuming:
        voice["greeted"] = resuming

    if words is not None and session.output.audio is not None:
        phone_output = PhoneOutput(session.output.audio, ctx.room, his, lambda: session.current_speech, note,
                                   agent_input=session.input, mode=lambda: queen.call_mode if "mode_read" in voice else None)
        words.output = phone_output
        session.output.audio = phone_output

        async def close_phone() -> None:
            phone_output.close()
        ctx.add_shutdown_callback(close_phone)

    def his_moved(*_args) -> None:  # her ears to his call leg while it publishes a microphone, else to his page (His)
        nonlocal phone_start
        # Until the page is known, the phone can retry a missing method.
        if words is not None and phone_start is None and not voice.get("ended") and linked() is not None:
            phone_start = PhoneStart(his, voice)
            if phone_output is not None and ears is not None and mouth is not None:
                announcing = asyncio.create_task(phone_start.advertise())
                moving.add(announcing)
                announcing.add_done_callback(moving.discard)
        if phone_start is not None:
            was = queen.call_mode
            phone_start.apply(queen)  # before following the microphone or starting the async voice switch
            if was == "listen" and queen.call_mode != "listen" and (waiting := getattr(ears, "waiting", None)):
                waiting.let_go()  # (the last words of a meeting, still being heard, are none to her in the call that begins)
                if waiting.limit is not None:  # (nor is anybody told in it that they did not come through)
                    voice["lost_told"] = time.time()
        if phone_output is not None:
            phone_output.moved()
        if (to := his.follow()) is not None:
            note("ears", who=to[-8:], leg=to != his.page())
            told_menu()  # (whose microphone she follows now: the menu bar's dot is this Mac's only)
    # His microphone, from now on: listened to only once she has started, then read as it is (a microphone turned on while
    # she was starting is found here, not lost to a switch made before her hearing and voice existed).
    for event in ("track_published", "track_unpublished", "track_muted", "track_unmuted",
                  "participant_connected", "participant_disconnected"):
        ctx.room.on(event, his_moved)
        ctx.room.on(event, microphone_moved)
    his_moved()  # (a call leg already publishing when she started)

    async def page_linked() -> None:  # (her ears' first look once LiveKit has linked his page: a leg already publishing)
        with contextlib.suppress(Exception):
            await session.room_io.wait_for_ready()
        his_moved()
        told_menu()  # (whose microphone, now that his page is known: a microphone on before it was linked counts here too)
        if linked() is not None and not page_here():
            voice["missed"] = True  # (their window, opened later, is shown what was said until then: files_asked)
    learning = asyncio.create_task(page_linked())
    moving.add(learning)
    learning.add_done_callback(moving.discard)
    await set_voice(opening=False)  # (a microphone already on: the greeting below opens it as a call)
    told_menu()
    if not voice.get("ended"):  # (her status, every BEAT_EVERY: only now does every name a pass uses exist)
        beating.append(asyncio.create_task(beat()))
    following = asyncio.create_task(conversation.follow(menu_asked, ctx.room.name, opened=time.time(), presence=activity.enable))

    async def stop_following() -> None:
        following.cancel()
    ctx.add_shutdown_callback(stop_following)
    ctx.room.local_participant.register_rpc_method("viv.file.download", download_file)
    ctx.room.local_participant.register_rpc_method("viv.file.open", open_file)

    async def download_note(request: rtc.RpcInvocationData) -> str:
        # A returning page can receive history before LiveKit lists it. Wait only for that
        # missing owner. The download still checks the current page before reading and sending.
        who = request.caller_identity
        if who not in ctx.room.remote_participants and who == linked():
            from livekit.agents.utils import wait_for_participant
            try:
                async with asyncio.timeout(TOLD_LATE):
                    await wait_for_participant(ctx.room, identity=who)
            except (TimeoutError, RuntimeError):
                raise rtc.RpcError(2000, chat_notes.UNAVAILABLE) from None
        return await chat_notes.download(request, ctx.room, linked_page)

    ctx.room.local_participant.register_rpc_method("viv.note", download_note)

    async def edit_message(request: rtc.RpcInvocationData) -> str:
        from core import chat_edits
        try:
            if not linked_page(request.caller_identity):
                raise ValueError
            data = json.loads(request.payload)
            return await asyncio.to_thread(chat_edits.save, data["turn"], data["revision"], data["text"])
        except (ValueError, TypeError, KeyError, OSError):
            raise rtc.RpcError(2000, "Could not save. Check the latest message and try again.") from None

    ctx.room.local_participant.register_rpc_method("viv.edit", edit_message)

    async def files_asked(request: rtc.RpcInvocationData) -> str:  # (the page's ask, once it listens: FilesTold)
        person = ctx.room.remote_participants.get(request.caller_identity)
        known = person is not None and person.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
        owner = request.caller_identity == linked()
        if not known and not owner:  # The page can return before participant discovery.
            raise rtc.RpcError(2000, "This belongs to the current chat.")
        # A replacement page may be listening before LiveKit reports the previous one gone.
        # The first opening has its own snapshot. Only the linked page can ask for a fresh one.
        history = False
        if owner and voice.get("history_sent"):
            with contextlib.suppress(ValueError):
                asked = json.loads(request.payload or "{}")
                history = isinstance(asked, dict) and asked.get("history") is True
        page_listening.set()
        try:
            answer = await files.answer(request.payload)
        except Exception as e:  # noqa: BLE001 (the page asks again)
            raise rtc.RpcError(2000, "The files are not known yet.") from e
        missed = owner and voice.pop("missed", False)
        if missed:
            rung.set()  # (and a card that only a page can show, asked for while no window was open: looks)
            # A page rejoining mid-answer missed the start of the stream.
            voice["behind"] = session.current_speech is not None and not session.current_speech.done()
        if missed or history:
            async def as_it_stands() -> None:
                await show_again()
                if missed:
                    await asked_again()
            task = asyncio.create_task(as_it_stands())
            switching.add(task)
            task.add_done_callback(switching.discard)
        return answer
    ctx.room.local_participant.register_rpc_method("viv.files", files_asked)
    if ctx.room.metadata == "viv.native-audio.v1":
        # A paired editor can check the same data channel it will send on.
        # No text, files, model turns, presence writes or persisted state.
        async def reachable(request: rtc.RpcInvocationData) -> str:
            who = request.caller_identity  # (his page: also before LiveKit lists it again)
            return "ok" if who == linked() or who in ctx.room.remote_participants else ""

        ctx.room.local_participant.register_rpc_method("viv.reachable", reachable)
    for person in ctx.room.remote_participants.values():  # (what was published before she joined)
        for publication in person.track_publications.values():
            _track(publication, person)
    async def show_history(rows: list[dict], topic: str = "viv.history", newest: int | None = None) -> None:
        with contextlib.suppress(Exception):  # (only a courtesy: the conversation works without it)
            try:
                said = await asyncio.to_thread(last_lines.told, rows, newest, *([ctx.room.name, set(asked_here.values())]
                                                                                if topic == "viv.kept" else []))
            except OSError:  # (life.Unreadable: then none stands on the page, for any may be one they asked to forget)
                said = []
            await ctx.room.local_participant.send_text(json.dumps(said), topic=topic)

    async def said_last() -> list[dict]:
        """The last of the conversation for the page, from her record as it stands now: the very lines the page of this Mac
        finds there by itself before she is there, also where the mind that reads on has room for fewer."""
        try:
            return await asyncio.to_thread(last_lines.rows)
        except OSError:  # (life.Unreadable: never the conversation as said, which may hold what they asked to forget)
            return []

    reading = asyncio.Lock()  # (a page is given one reading of her record behind the other: an older one never comes last)

    async def page_keeps(behind: str = "assistant") -> None:
        """What her page may keep, after each line, from her record as it stands now (components/app/earlier.ts): what they
        asked her to forget goes from the open page with her answer to it, and from what a paired phone opens on before
        she is there. The last lines; all of them once something was forgotten, for it may lie further back. And what was
        said elsewhere since the page opened: it stands there among its own (behind: "elsewhere")."""
        # (the app may be put away right after her answer; behind a line of theirs she is about to begin it: that goes first)
        await asyncio.sleep({"assistant": 0.3, "elsewhere": 0}.get(behind, 2))
        async with reading:
            as_it_is = life.revision()
            rows = await said_last()
            await show_history(rows, "viv.kept", 60 if voice.get("kept_as") == as_it_is else None)
            if rows:  # (none: it could not be read, and all of it is still owed)
                voice["kept_as"] = as_it_is
    voice["page_keeps"] = page_keeps

    async def show_again() -> None:
        """The page is back behind a lost line, with nothing of this room on it: the last of the conversation, as it is now."""
        async with reading:
            await show_history(await said_last())

    async def said_elsewhere(known: int, changes: Path | None = None) -> None:
        """One conversation, whichever window: what is said in another one (the paired phone, this Mac's own window) or on
        Telegram while this page is open stands on it too, as it is said (page_keeps). What is said in this room comes to it
        by itself. known: how far her record went as the page was given it. changes: the list of what they asked her to forget,
        followed in its place (life.ledger_file()): asked anywhere, on the Memory page of the iPhone too, it goes from this
        page as it is asked, and is back with an Undo."""
        def new(row: dict) -> bool:  # (a request that stands here by now: another window's line of it goes from the page)
            # A notice shown directly has no conversation item to refresh the phone's saved lines.
            return row.get("role") in ("user", "assistant") and (
                row.get("call_id") != ctx.room.name or row.get("notice") or row["text"] in asked_here.values())
        try:
            async with contextlib.aclosing(relationship.follow(known, changes)) as lines:
                async for rows in lines:
                    # (nobody there: it comes as they are back, seen or files_asked; a page back by its own word is there)
                    nobody = voice.get("put") or linked() is not None and not page_here() and not unlisted()
                    if not (changes or any(map(new, rows))):
                        continue
                    if nobody:
                        voice.pop("kept_as", None)  # (however much is said meanwhile: all of it is told then, not the newest)
                    else:
                        await page_keeps("elsewhere")
        except Exception as e:  # noqa: BLE001 (only a courtesy: the talk itself never waits for it)
            note("error", source="said elsewhere", error=str(e)[:200])

    # LiveKit can send before React has subscribed to chat. In particular, resettling a
    # saved text receipt can offer its file immediately and finish the durable job.
    # Give the page time to subscribe, but let the conversation start if its signal
    # never arrives. Only file offers must keep waiting (offer_worker_file).
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(page_listening.wait(), 6)
    note("page_ready", listening=page_listening.is_set())
    await files.whole()  # (which files she offered, before what the page shows: FilesTold)
    # The page opens on the last of the one conversation, from any channel (what is said in this room comes to it by itself).
    asked_away = life.ledger_file()
    known, changed = await asyncio.to_thread(lambda: (relationship.size(), relationship.size(asked_away)))
    with contextlib.suppress(Exception):
        async with reading:
            initial = [row for row in await said_last() if row["t"] < opened or row.get("call_id") != ctx.room.name]
            voice["history_sent"] = True  # Any new subscriber during the send queues its replay behind this one.
            await show_history(initial)

    elsewhere = asyncio.gather(said_elsewhere(known), said_elsewhere(changed, asked_away),
                               said_elsewhere(notes_at, chat_notes.READY))

    async def stop_elsewhere() -> None:
        elsewhere.cancel()
    ctx.add_shutdown_callback(stop_elsewhere)

    if can_tell():  # (Telegram leaves what nobody owns to this conversation from now on; off the loop, in order)
        await disk.run(jobs.here, channel_now())
    try:  # work from earlier calls: results to tell now, Workers still running
        # (a room with no screen and nobody to tell, her voice in the menu bar in Listen, takes no result:
        # each goes as with no call up; someone_to_tell)
        ready, running = await workers.resume(queen, page_approvals=bool(approval_recipients()),
                                              approvals_only=not screen() and not someone_to_tell())
    except Exception as e:  # xPerfect unreachable: the call still works, without old results
        note("error", source="resume", error=str(e))
        ready, running = [], []
    voice["opened"] = True  # (from here a microphone turned on with nothing said greets by itself: set_voice)
    async def ask_sound() -> str:  # (the page's real try at playing her track: "on" or "off", core/page_sound.py)
        page = linked() if page_here() else his.ears()  # (no page open: her voice in the menu bar plays her)
        if page is None:
            raise ConnectionError("No page has joined this room yet.")
        return await ctx.room.local_participant.perform_rpc(destination_identity=page, method="viv.sound", payload="",
                                                            response_timeout=4.0)

    def quiet() -> bool:  # (nobody has said anything here yet, and she is not speaking)
        return not said_here["any"] and session.user_state != "speaking" and session.current_speech is None

    async def hears_answer() -> None:
        """Her very first hello was said aloud to its end: the person can answer it aloud, so the microphone opens for
        them. The page on this Mac turns Talk on by itself, once, if it may
        (call/ui/lib/first-hello.ts: her window in front, macOS's microphone allowed already, nothing pressed yet). No word
        of theirs for HELLO_QUIET after her last one, and it goes off again, as it does at once when they type instead; once
        they have answered aloud, only when nothing came from them for AWAY_AFTER, as she counts them gone. Asked off once,
        never again: their own press, off or to Quiet or Listen, ends this."""
        page = linked()
        if (whose(page) != "page" or ears is None or mouth is None or voice.get("mic") or voice.get("hidden")
                or voice.get("put") or not at_page() or await mode_now() != "talk"):
            return
        if any(c["room"] != ctx.room.name and (c.get("ears") or c.get("call"))
               for c in await asyncio.to_thread(conversation.conversations)):  # (another call has the microphone)
            return
        voice["itself"] = True
        try:
            answer = await ctx.room.local_participant.perform_rpc(destination_identity=page, method="viv.hello", payload="",
                                                                  response_timeout=100.0)  # (her hearing may still load)
        except Exception as e:  # noqa: BLE001 (its answer was lost: watched all the same, if it is on)
            answer = type(e).__name__
        note("hello_unmuted", answer=answer)
        if answer not in ("on", "off") and not voice.get("mic"):
            await asyncio.sleep(2)  # (its microphone may still be on its way here)
        if answer == "off" or (answer != "on" and not voice.get("mic")):  # (it did not go on: from here only their own press)
            voice["itself"] = False
            return
        still = time.time()
        while voice.get("itself") and not voice.get("ended"):
            await asyncio.sleep(1)
            if queen.call_mode != "talk":
                voice["itself"] = False
                return
            if session.agent_state in ("thinking", "speaking"):
                still = time.time()
            still = max(still, voice.get("unheard", 0.0))  # (asked to say it again: the minute counts from there)
            answered = first_words.heard  # (from their first word on: a turn of theirs is a line only once it is over)
            most = AWAY_AFTER if answered else HELLO_QUIET
            if session.user_state == "speaking" or getattr(ears, "asked", 0):  # (heard out; a sound with no words is not that)
                most *= 2
            typed = "his" in worded and not first_words.heard  # (an answer of hers already begun is still said to its end)
            if voice.get("itself") and (typed or time.time() - (max(still, worded.get("his", 0.0)) if answered else still) > most):
                note("hello_quiet", answered=answered, typed=typed)
                await menu_asked({"ears": False})  # (the page turns it off, as the menu bar's own ask does)
                voice["itself"] = False

    async def first_hello(setup: dict) -> None:
        """Her first greeting, once its sound can be heard (core/page_sound.py): the setup is only looked at until she
        speaks, then claimed, so a page closed while she waits leaves the whole greeting for the next room."""
        from core import chatgpt_sign_in, grok_sign_in

        if not quiet():
            return
        # The bounded startup wait above also gives the first greeting time to mount.
        note("greeting_ready", transcript=page_listening.is_set())
        if not setup.get("mac_name") and ("Grok subscription" in setup.get("connected", []) or os.environ.get("QUEEN") == "xai_plan"):
            setup["profile_name"] = await asyncio.to_thread(grok_sign_in.profile_name)
        if not setup.get("mac_name") and os.environ.get("QUEEN") == "chatgpt_plan":
            setup["profile_name"] = (await asyncio.to_thread(chatgpt_sign_in.connection.status)).get("name")
        speak, heard = mouth is not None and await mode_now() == "talk", ""
        if speak:  # (a written greeting needs no sound)
            heard = await page_sound.page_sound(ask_sound, sound_on, lambda: not quiet(), note)
            note("greeting_sound", answer=heard)
            if heard == "said":
                return  # (they went first: she follows their lead, as when they address her before her hello)
            speak = mouth is not None and await mode_now() == "talk"  # (as it is now, after the wait)
        if not quiet() or await asyncio.to_thread(conversation.first_conversation) is None:  # claimed now, once
            return
        setup["voice_controls"] = ears is not None and mouth is not None
        if (speak and os.environ.get("TTS") in ("phonon", "mlx_local") and (notice := await asyncio.to_thread(voice_notice))
                and notice != voice.get("download_notice")):  # (a microphone turned on before her hello has shown it)
            voice["download_notice"] = notice  # (her voice is still on its way, or could not be fetched)
            with contextlib.suppress(Exception):  # (a notice that cannot be sent now: the hello is said all the same)
                await show(notice)
        session.output.set_audio_enabled(speak)
        began = time.time()
        opening = queen.first_greeting(setup, voice=speak, tour=not (state.logs() / "menubar.off").exists())

        def finished(speech):
            session.output.set_audio_enabled(speaks_now())
            note("greeting_finished", speech=speech.id, interrupted=speech.interrupted)
            if speak and heard == "on" and not speech.interrupted and hello_heard(began):
                task = asyncio.create_task(hears_answer())
                moving.add(task)
                task.add_done_callback(moving.discard)

        opening.add_done_callback(finished)

    setup = conversation.first_conversation(claim=False)
    first = setup is not None and quiet()
    if voice["on"] or first:  # (her first hello opens this room too, even while it waits for sound: a microphone
        voice["greeted"] = True  # turned on meanwhile does not greet over it)
    if first:
        hello = asyncio.create_task(first_hello(setup))

        async def stop_hello() -> None:
            hello.cancel()
        ctx.add_shutdown_callback(stop_hello)
    await greet(ready, running, already_opened=setup is not None or said_here["any"] or (resuming and voice["on"]))
    picking = asyncio.create_task(picks_up())  # (beside what follows: nothing waits for it)
    switching.add(picking)
    picking.add_done_callback(switching.discard)

    async def keep_telling() -> None:
        """Every 20 s while she can tell here, and at once when a job is let go elsewhere (core/jobs.ring: a result Telegram
        hands to the call he is on) or a moment of theirs comes (core/doorbell.py): this channel says so, takes the
        results nobody owns (core/jobs.claim: a talking call before a typed chat before Telegram; one asked to be told
        elsewhere goes there), and the clock's moments for the channel he is on (core/clock), the same shared path as
        Telegram's. While he is connected to the call and she cannot tell everything (his microphone muted, Listen),
        it tells his results only: the call's mode says how (result_voice), and his moments go where they went before.
        A page in use where nobody types for a while takes the results and moments that no other channel would tell
        him."""
        try:
            stop = await jobs.listen(rung.set)
        except OSError as e:  # (no ear: its 20 s look still takes them)
            note("error", source="jobs listen", error=str(e))
            stop = None
        rung.set()  # Pick up any job released between the first claim and the start of this listener.
        try:
            await looks(rung)
        finally:
            if stop is not None:
                stop()

    async def looks(rung: asyncio.Event) -> None:  # (named apart: `telling` is its task)
        while True:
            with contextlib.suppress(TimeoutError):  # (or until a moment of theirs comes: "in one minute" is one minute)
                await asyncio.wait_for(rung.wait(), await asyncio.to_thread(schedules.until_next, 20))
            rung.clear()
            try:
                tells, local_page = can_tell(), bool(approval_recipients())
                # (typed just now, but this Mac's window of her put behind another app: a moment told there is seen by nobody)
                here = tells and (voice["on"] or whose(linked()) != "page" or voice.get("used", True) and not voice["hidden"])
                results = tells or in_the_call()
                shown = (not (here or voice["on"] or voice["hidden"] or voice.get("apart")) and voice.get("used", False)
                         and screen())
                # (its file lock and disk off the call's loop, in order with every other status write: on a busy disk the
                # lock's own folder check held her loop for 552 ms in the middle of a call)
                if results or shown:
                    await disk.run(jobs.here, channel_now() if results else "", results_only=results and not here,
                                   page=shown)
                else:
                    keeps = bool(voice.get("keeps") and voice.get("apart"))  # (behind his closed window: gives_back)
                    await disk.run(jobs.gone, keeps)
                    if keeps:  # (what came is in the app's panel now, not at the clock's next tick)
                        await disk.run(jobs.awaiting)
                    if keeps and await disk.run(jobs.elsewhere):
                        lets_go()
                    elif voice.get("leaves") and voice.get("apart") and not workers.following:
                        left, voice["leaves"] = voice["leaves"], None
                        leaving.append(asyncio.create_task(closing(left)))
                # (a page nobody types on leaves results and moments to the channel he is on, another page he types on among
                # them; with none, both are told here: a result let go after its failed tellings waited for his next line)
                alone = shown and not await asyncio.to_thread(jobs.present)
                if results or alone or local_page:
                    ready, running = await workers.resume(queen, page_approvals=local_page,
                                                          approvals_only=not (results or alone))
                if results or alone:
                    await queen._running(running)
                    for job, result in ready:
                        queen.tell(job, result)
                if (here or alone) and hasattr(clock, "wake_due"):
                    await clock.wake_due_async(queen, channel_now())
            except Exception as e:  # noqa: BLE001 (never in the call's way)
                note("error", source="telling", error=str(e)[:200])
    telling = asyncio.create_task(keep_telling())

    async def stop_telling() -> None:  # hung up: what this channel took and did not finish goes elsewhere at once
        telling.cancel()
        no_channel()
    ctx.add_shutdown_callback(stop_telling)


if __name__ == "__main__":
    _first_start("her voice's code loaded")  # (her own start: everything above, before LiveKit's processes)
    conversation.coming(None)
    cli.run_app(server)
