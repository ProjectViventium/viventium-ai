"""Native call continuity, between the authorized speech and LiveKit's output.

Only an opted-in native microphone leg participates. The round trip is a
reachability hint, never confirmation that a person heard an answer.
"""
import asyncio
import hmac
import json
import os
import time
from collections import deque
from dataclasses import dataclass
from uuid import UUID, uuid4

from livekit import rtc
from livekit.agents.voice import io


def resumes_call(history, now):
    """A new room can still be the same conversation: their last words, typed, on Telegram or spoken, in any room, or hers
    in a call, inside Life's pause boundary. One continuous relationship across channels, so it goes on without a greeting.
    What she sends them unasked (a reminder, a result) is no talk; before they ever said a word all of hers is (her very
    first hello). Her line written on a return is the next call's hello while it stands (brain/greeting.py); one that came
    there within the pause and holds no more (its work has ended since) was that hello: no second is said behind it."""
    from core import life

    from brain import greeting

    def lately(t):
        return isinstance(t, (int, float)) and 0 <= now - t < life.CHAT_PAUSE
    met = any(row.get("role") == "user" or row.get("earlier") for row in history)  # (earlier: older ones are not carried)
    if lately(greeting.heard()) or any(
            lately(row.get("t")) and not row.get("opener")
            and (row.get("role") == "user" or row.get("role") == "assistant" and (row.get("channel") == "call" or not met))
            for row in reversed(history)):
        return True
    line = greeting.opener(history)
    return line is not None and lately(line.get("t")) and not (greeting.waits() and greeting.kept())


def visible(rows):
    from core import life

    changes = life.in_force()
    # LiveKit v1 RPC accepts 15 KiB. Reserve room for IDs and envelope.
    # Give the latest answer priority. Keep complete words whenever they fit,
    # including scripts that use several UTF-8 bytes or need JSON escaping.
    remaining = 12 * 1024
    result = []
    for item, row in reversed(rows):
        text = life.row_now(row, changes=changes)
        if not text:
            continue
        size = len(json.dumps(text, ensure_ascii=False).encode())
        if size > remaining:
            if result:
                break
            lo, hi = 0, min(len(text), remaining)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if len(json.dumps(text[:mid] + "…", ensure_ascii=False).encode()) <= remaining:
                    lo = mid
                else:
                    hi = mid - 1
            result.append({"id": item, "text": text[:lo] + "…"})
            break
        remaining -= size
        result.append({"id": item, "text": text})
    return list(reversed(result))


@dataclass(frozen=True, repr=False)
class HeldSpeech:
    binding: tuple[str, str, str]
    generation: str
    gate: asyncio.Future
    task: asyncio.Task
    sid: str


@dataclass
class RenderProgress:
    """Short-lived, generation-bound hints. Never used to authorize a receiver."""
    last: float = 0.0
    asked: float = 0.0
    delay: float = 0.0
    waiting: bool = False
    since: float = 0.0
    blocked: bool = False
    reported_ms: int = 0
    advancing: bool = False
    late: bool = False
    extended_until: float = 0.0
    revision: int = 0
    played: float = 0.0
    voiced: float | None = None
    sent: float = 0.0
    query: asyncio.Task | None = None


class PhoneWords(io.TextOutput):
    """LiveKit sends synchronized words here after publishing them. A newly
    subscribed phone cannot join a text stream that has already started."""

    def __init__(self):
        super().__init__(label="native call captions", next_in_chain=None)
        self.output = None

    async def capture_text(self, text):
        if self.output is not None:
            self.output.words(text)

    def flush(self):
        if self.output is not None:
            self.output.words(None)


class PhoneOutput(io.AudioOutput):
    # A transport can reconnect twice while media settles. Bound the
    # entire wait, including acknowledgements and retries.
    deadline = 24.0
    # Keep only the small part of a sentence at risk while a WebRTC
    # subscriber is being replaced. No history survives a speech or call.
    overlap = 0.40
    # Regular position feedback permits 800 ms of replay. A proven moving
    # receiver can borrow one overlap during a delayed RPC, in RAM only.
    receipt_window = .80
    receipt_grace = .12
    send_lead = .06
    receipt_timeout = 8.0
    speech_power = (32768 * 10 ** (-50 / 20)) ** 2  # same RMS floor as HerEars

    def __init__(self, sink, room, his, speech, note, *, agent_input, mode=lambda: None):
        super().__init__(label="native call", capabilities=io.AudioOutputCapabilities(pause=True),
                         sample_rate=sink.sample_rate, next_in_chain=sink)
        self.room, self.his, self.speech, self.note = room, his, speech, note
        self.agent_input = agent_input
        self.mode = mode
        self.person = None
        self.generation = ""
        self.version = 0
        self.rows = deque(maxlen=4)
        self.delayed = False
        self.spoken = None
        self.wait_left = 0.0
        self.probed_generation = ""
        self.segment = False
        self.skip = False
        self.update = self.probe = None
        self.awaiting = None
        self.caption_ack = None
        self.signal = False
        self.held = self.discarded = None
        self.recent, self.overlap_frames = deque(), deque()
        self.playback_epoch = 0
        self.monitor = False
        self.progress = None
        self.tail = None
        self.until = self.retained = 0.0
        self.fresh_words = False
        self.paused = self.playing = self.resumed = False
        self.partial = ""
        self.on("playback_finished", self.finished)
        room.local_participant.register_rpc_method("viv.playout.open", self.open)
        room.local_participant.register_rpc_method("viv.replies.read", self.read_replies)
        room.local_participant.register_rpc_method("viv.playout.attach", self.attach)

    def current(self, person):
        return (person is not None and self.room.remote_participants.get(person.identity) is person
                and self.his.leg(person) and self.his.ears() == person.identity)

    def listening(self, person):
        # Publication alone can precede both subscription and the session
        # enabling input. Only report the microphone the agent actually follows.
        room_io = self.his.room_io()
        source = room_io.audio_input
        mic = rtc.TrackSource.SOURCE_MICROPHONE
        return (self.agent_input.audio_enabled and room_io.linked_participant is person
                and source is not None and self.agent_input.audio is source
                and source.publication_source == mic
                and any(pub.source == mic and pub.subscribed and pub.track is not None and not pub.muted
                        for pub in person.track_publications.values()))

    @staticmethod
    def binding(person):
        # The token route signs a different identity and tag for each call,
        # even on a redial by the same phone. Neither can be set by the client.
        attrs = person.attributes or {}
        tag, page = attrs.get("viv.replies_for"), attrs.get("viv.leg_of")
        if tag and page:
            return person.identity, page, tag

    def words(self, chunk):
        if chunk is None:
            if self.resumed:
                self.resumed = False
                self.changed()
            self.partial = ""
        elif self.spoken is not None and self.spoken is self.speech() and not self.spoken.interrupted:
            self.partial = (self.partial + chunk)[-1200:]
            if self.resumed and self.current(self.person):
                self.fresh_words = True
                if self.update is None or self.update.done():
                    self.changed()

    def charge_wait(self):
        state = self.progress
        if state and state.since:
            self.wait_left = max(0, self.wait_left - (time.monotonic() - state.since))
            state.since = 0.0

    def stop_monitor(self):
        self.charge_wait()
        if self.progress and self.progress.query:
            self.progress.query.cancel()
        self.progress = None

    def reset_audio(self):
        self.stop_monitor()
        self.playback_epoch += 1
        self.recent.clear()
        self.overlap_frames.clear()
        self.until = self.retained = 0.0

    def finished(self, _):
        self.playing = False
        self.reset_audio()

    def pause(self):
        self.paused = True
        if self.held is None:
            super().pause()

    def resume(self):
        self.paused = False
        if self.held is None:
            super().resume()

    def moved(self):
        if self.held:
            # A redial or switch to another leg ends the old speech immediately,
            # before the new phone has time to send a snapshot request.
            active = self.room.remote_participants.get(self.his.ears())
            if active and self.his.leg(active) and self.binding(active) != self.held.binding:
                self.close()
                return
        if self.person is None or self.current(self.person):
            return
        owner = self.binding(self.person)
        speech = self.spoken
        self.charge_wait()
        if (self.held is not None or not owner or not self.playing or self.skip or self.probe
                or speech is None or speech is not self.speech() or speech.interrupted
                or not self.can_pause or self.wait_left <= 0):
            if owner and speech is not None and not self.held:
                self.discard()
            self.close()
            return
        # Frames may already be queued even after flush. Pause LiveKit's own
        # synchronized sink. It owns all queued playback and transcript timing.
        super().pause()
        gate = asyncio.get_running_loop().create_future()
        task = asyncio.create_task(self.rejoin(gate, speech))
        if self.progress and self.progress.query:
            self.progress.query.cancel()
        self.stream_flowing = False
        self.held = HeldSpeech(owner, self.generation, gate, task, self.person.sid)
        self.person = None
        self.reset_route()
        self.note("playout_hold")

    async def rejoin(self, gate, speech):
        start = time.monotonic()
        resumed = False
        try:
            # The receiver has been replaced. Its attachment and media
            # check share the speech's remaining deadline. A missing
            # receipt on a still-attached leg has a separate timeout.
            async with asyncio.timeout(self.wait_left):
                person = await gate
                self.wait_left = max(0, self.wait_left - (time.monotonic() - start))
                sid = person.sid
                resumed = (await self.ready(person, speech, strict=True)
                           and person.sid == sid and self.held is not None
                           and self.binding(person) == self.held.binding)
        except TimeoutError:
            pass
        finally:
            if self.held and self.held.gate is gate:
                self.release(resumed)

    def discard(self):
        # A speech can span several segments. A later flush cannot authorize
        # any part of this speech for a different receiver.
        self.skip = self.segment
        if self.spoken is not None:
            self.discarded, self.spoken = self.spoken, None
        self.partial = ""
        self.reset_audio()
        if self.playing:
            self.next_in_chain.clear_buffer()

    def release(self, resumed=False):
        if self.held is None:
            return
        task, previous_sid = self.held.task, self.held.sid
        self.held = None
        if task is not asyncio.current_task():
            task.cancel()
        self.resumed = resumed
        self.fresh_words = False
        if not resumed:
            # A row saved during the gap must never reach a later call.
            if self.person is None:
                self.rows.clear()
            self.discard()
        else:
            self.until = 0
            # A renewed mic on the very same LiveKit participant must not
            # repeat a word. Only a replaced subscriber loses queued PCM.
            if (previous_sid and self.person.sid and previous_sid != self.person.sid
                    and self.recent and self.segment):
                # New inbound packets say nothing about the preceding hole.
                # Recover from the old receiver’s last position, before its
                # transport stopped. Older phones retain the bounded fallback.
                state = self.progress
                recover = 0 if self.stream_flowing else self.overlap
                if state and state.last:
                    heard = (state.voiced or 0) + state.played if state.played else 0
                    recover = max(0, state.sent - heard)
                while self.recent and self.retained - self.recent[0].duration >= recover - 1e-6:
                    self.retained -= self.recent.popleft().duration
                if self.recent:
                    self.note("playout_overlap", duration_ms=round(1000 * self.retained))
                    self.overlap_frames.extendleft(reversed(self.recent))
                    self.recent.clear()
                self.retained = 0.0
            self.start_monitor()
        if not self.paused:
            super().resume()
        self.note("playout_resume" if resumed else "playout_discard")

    def cancel_pending(self):
        self.release()
        if self.probe is not None:
            self.skip = True
            self.probe.cancel()

    def reset_route(self):
        if self.update is not None:
            self.update.cancel()
        self.caption_ack = None
        self.generation = ""
        self.rows.clear()
        self.monitor = False
        self.signal = self.resumed = False
        self.delayed = False

    def close(self):
        if self.person is not None and self.segment:
            self.skip = True
        self.cancel_pending()
        self.reset_route()
        self.reset_audio()
        self.person = self.spoken = None
        self.partial = ""
        self.cancel_tail()

    async def read_replies(self, request):
        # Fetch a missed commit without opening a new receiver, changing the
        # active generation or releasing a paused speech.
        person = self.room.remote_participants.get(request.caller_identity)
        if (not self.current(person) or person is not self.person or not self.generation
                or request.payload != self.generation):
            raise rtc.RpcError(2000, "The call changed.")
        return await self.snapshot()

    async def attach(self, request):
        # The RPC can overtake participant replacement. The old and new legs
        # have the same identity, but only the new participant has this SID.
        generation, _, detail = request.payload.partition(":")
        sid, _, prior = detail.partition(":")
        if not sid or len(sid) > 128 or not generation:
            raise rtc.RpcError(2000, "Missing receiver.")
        deadline = time.monotonic() + .45
        while True:
            person = self.room.remote_participants.get(request.caller_identity)
            if self.current(person) and person.sid == sid:
                return await self._open(person, generation, "", monitor=True, prior=prior)
            if time.monotonic() >= deadline:
                raise rtc.RpcError(2000, "The receiver changed.")
            await asyncio.sleep(.02)

    async def open(self, request):
        person = self.room.remote_participants.get(request.caller_identity)
        if not self.current(person):
            raise rtc.RpcError(2000, "Only the active call can ask.")
        receiver, _, ack = request.payload.partition(":")
        return await self._open(person, receiver, ack)

    async def _open(self, person, receiver, ack, *, monitor=False, prior=""):
        try:
            generation = str(UUID(receiver)).upper()
        except ValueError as exc:
            raise rtc.RpcError(2000, "Missing receiver generation.") from exc
        self.moved()
        if ack:
            caption = self.caption_ack
            if (caption and ack == caption[0] and person is self.person
                    and generation == self.generation == caption[1]
                    and person is caption[3] and person.sid == caption[4]):
                caption[2].set()
                return ""
            pending = self.awaiting
            if (pending and pending[0] == ack and person is self.person and self.generation == generation == pending[2]
                    and not pending[1].done()):
                pending[1].set_result(True)
                self.note("playout_signal")
            return ""
        if self.awaiting and self.awaiting[2] != generation and not self.awaiting[1].done():
            self.awaiting[1].set_result(False)
        if self.held:
            gate = self.held.gate
            if (self.held.binding != self.binding(person) or self.held.generation == generation
                    or (gate.done() and generation != self.generation)):
                self.close()
            elif not gate.done():
                # The signed replacement may carry the last position before the
                # old receiver was removed. Accept it only on this held leg.
                old, _, ms = prior.partition(":")
                state = self.progress
                if (state and state.last and state.voiced is not None
                        and old == self.held.generation and self.held.sid != person.sid
                        and ms.isascii() and ms.isdigit() and len(ms) <= 9):
                    heard = min(int(ms) / 1000, max(0, state.sent - state.voiced))
                    if heard > state.played:
                        self.note("playout_final_position", duration_ms=round(1000 * (heard - state.played)))
                        state.played = heard
                gate.set_result(person)
        first = self.person is None
        if self.generation != generation or person is not self.person:
            self.caption_ack = None
            if self.person is not None:
                self.stop_monitor()
            self.monitor = False
        if (monitor and self.progress and self.progress.query and self.progress.waiting
                and person is self.person and self.generation == generation):
            # A reattached data channel can answer before the old RPC times out.
            self.progress.query.cancel()
            self.progress.query = None
        self.monitor |= monitor
        self.person, self.generation = person, generation
        self.note("playout_open")
        if first:
            # Only the first open waits. Further snapshots, including captions,
            # read the current state immediately.
            until = time.monotonic() + 1.0
            while not self.listening(person):
                remaining = until - time.monotonic()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(.02, remaining))
                if not self.current(person) or self.person is not person or self.generation != generation:
                    raise rtc.RpcError(2000, "The call changed.")
        return await self.snapshot()

    async def snapshot(self):
        self.version += 1
        version, generation, person = self.version, self.generation, self.person
        replies = await asyncio.to_thread(visible, list(self.rows)) if self.rows else []
        if not self.current(person) or self.person is not person or generation != self.generation:
            raise rtc.RpcError(2000, "The call changed.")
        # A full rejoin loses the original text stream. Only newly synchronized
        # words on this same call can expose its transient prefix again.
        preview = self.partial if self.resumed and self.fresh_words and self.spoken is self.speech() else ""
        if len(json.dumps(preview, ensure_ascii=False).encode()) > 1536:
            preview = preview[-250:]
        return json.dumps(dict(version=version, generation=generation, replies=replies, delayed=self.delayed, finalPosition=True,
                               preview=preview, listening=self.listening(person), mode=self.mode()), ensure_ascii=False)

    def carries(self, speech) -> bool:
        # A mute changes input. The output still owns the reply it is playing
        # until its leg departs, a later speech takes over or the call closes.
        # A held speech is still owned by the signed leg. A commit during
        # replacement is retained privately until that same leg opens again.
        return (speech is not None and speech is self.spoken
                and (self.current(self.person) or self.held is not None))

    def committed(self, speech, item, row):
        if (not self.carries(speech) or item.interrupted or item.role != "assistant" or not row
                or any(key == item.id for key, _ in self.rows)):
            return
        self.resumed = False
        self.partial = ""
        self.rows.append((item.id, row))
        self.changed()

    def changed(self):
        # Modes and captions share the same ordered, leg-scoped receipt.
        if not self.current(self.person):
            return
        if self.update is not None:
            self.update.cancel()
        self.update = asyncio.create_task(self.send_snapshot())

    async def signal_ready(self, person):
        # Reconnect can restore incoming audio and phone-to-Mac data without
        # restoring Mac-to-phone data. The LiveKit signaling channel carries
        # only an opaque nonce. No text, address, participant ID or credential.
        challenge = str(uuid4())
        received = asyncio.get_running_loop().create_future()
        self.awaiting = challenge, received, self.generation
        try:
            async with asyncio.timeout(4.0):
                await self.room.local_participant.set_attributes({"viv.playout": challenge})
                accepted = await received
                return accepted and self.current(person)
        except Exception as exc:
            self.note("playout_signal_wait", reason=type(exc).__name__)
            return False
        finally:
            if self.awaiting and self.awaiting[1] is received:
                self.awaiting = None

    async def rpc(self, person, method, payload):
        if self.signal and method == "viv.playout":
            if await self.signal_ready(person):
                return "ready"
            self.signal = False
        try:
            return await self.room.local_participant.perform_rpc(
                destination_identity=person.identity, method=method, payload=payload,
                response_timeout=2.0, max_round_trip_latency=1.0)
        except rtc.RpcError as exc:
            if exc.code == rtc.RpcError.ErrorCode.UNSUPPORTED_METHOD or not self.current(person):
                raise
            self.note("playout_rpc", code=int(exc.code))
            if method == "viv.playout":
                self.delayed = True
                if await self.signal_ready(person):
                    self.signal = True
                    return "ready"
            raise

    async def page_snapshot(self, person, generation, sid, applied):
        """Offer the same live snapshot to the paired page if downstream RPC stalls.
        The short-lived local socket carries no history and never listens on a network."""
        from core.state import STATE_ROOT, private_dir

        tag = (person.attributes or {}).get("viv.replies_for")
        if not tag or not sid:
            return
        notice = uuid4().hex
        parent = await asyncio.to_thread(private_dir, STATE_ROOT / "core")
        path = parent / (".reply-" + notice[:24])
        address = str(path)
        if len(os.fsencode(address)) > 103:
            address = os.path.relpath(address)
            if len(os.fsencode(address)) > 103:
                self.note("playout_page_unavailable", reason="path_length")
                return
        readers = set()

        def active():
            return (self.current(person) and self.person is person and self.generation == generation
                    and person.sid == sid and self.caption_ack is grant and not applied.is_set())

        async def respond(reader, writer):
            task = asyncio.current_task()
            try:
                if len(readers) >= 4 or not active():
                    return
                readers.add(task)
                async with asyncio.timeout(1.4):
                    ask = json.loads(await reader.readline())
                    if (not isinstance(ask, dict) or ask.get("notice") != notice
                            or ask.get("leg") != person.identity or ask.get("sid") != person.sid
                            or ask.get("generation") != generation or not isinstance(ask.get("tag"), str)
                            or not hmac.compare_digest(ask["tag"], tag) or not active()):
                        return
                    reply = await self.snapshot()
                    if active():
                        writer.write(reply.encode() + b"\n")
                        await writer.drain()
            except (ValueError, TypeError, OSError, rtc.RpcError):
                pass
            finally:
                readers.discard(task)
                writer.close()

        if not self.current(person) or self.person is not person or self.generation != generation:
            return
        grant = notice, generation, applied, person, sid
        server = await asyncio.start_unix_server(respond, path=address, limit=2048)
        try:
            async with server:
                if (not self.current(person) or self.person is not person or self.generation != generation
                        or sid != person.sid):
                    return
                self.caption_ack = grant
                if active():
                    await self.room.local_participant.set_attributes({"viv.replies": notice})
                    await applied.wait()
        finally:
            if self.caption_ack is grant:
                self.caption_ack = None
            for task in list(readers):
                task.cancel()
            path.unlink(missing_ok=True)

    async def send_snapshot(self):
        # Both delivery paths share the same budget. A new receiver needs its own
        # notice. Never retain an old snapshot while waiting for a response.
        person = self.person
        route = fallback = None
        applied = asyncio.Event()

        async def stop():
            if fallback is not None:
                fallback.cancel()
                await asyncio.gather(fallback, return_exceptions=True)

        try:
            async with asyncio.timeout(min(6.0, self.deadline)):
                while self.current(person) and person is self.person:
                    target = self.generation, getattr(person, "sid", None)
                    if route != target:
                        await stop()
                        route, fallback, applied = target, None, asyncio.Event()
                    if applied.is_set():
                        self.delayed = False
                        self.note("playout_via_page", count=len(self.rows))
                        return
                    try:
                        if await self.rpc(person, "viv.replies", await self.snapshot()) == "ok":
                            if (self.current(person) and person is self.person
                                    and route == (self.generation, getattr(person, "sid", None))):
                                self.delayed = False
                                self.note("playout_text", count=len(self.rows))
                                return
                    except rtc.RpcError:
                        if fallback is None and route[1] and self.current(person):
                            fallback = asyncio.create_task(self.page_snapshot(person, *route, applied))
                    self.delayed = True
                    try:
                        await asyncio.wait_for(applied.wait(), timeout=.35)
                    except TimeoutError:
                        pass
        except Exception as exc:
            self.note("playout_text_unavailable", reason=type(exc).__name__)
        finally:
            await stop()

    async def ready(self, person, speech, *, strict=False):
        start = time.monotonic()
        outcome = "expired"
        checked = None
        try:
            async with asyncio.timeout(self.wait_left):
                while (self.wait_left > 0 and self.current(person) and self.person is person
                       and self.speech() is speech and not speech.interrupted):
                    generation = self.probed_generation = self.generation
                    response = None
                    try:
                        response = await self.rpc(person, "viv.playout", generation)
                        if generation == self.generation:
                            if response in ("ready", "flowing"):
                                # A new decoder may already be rendering the end
                                # of the old queue. Replaying it repeats syllables.
                                if strict and response == "flowing":
                                    self.stream_flowing = True
                                    self.note("playout_continuous")
                                outcome = "reachable"
                                break
                            if response == "check":
                                # Silence can suppress RTP. A flat counter alone can
                                # ask for one more round trip, never a full wait.
                                if checked == generation:
                                    outcome = "uncertain"
                                    break
                                checked = generation
                    except rtc.RpcError as exc:
                        if exc.code == rtc.RpcError.ErrorCode.UNSUPPORTED_METHOD:
                            outcome = "unsupported"
                            break
                    self.delayed = True
                    # Poll promptly only during the short resubscription window.
                    # A slow receiver falls back to the ordinary bounded cadence.
                    fast = strict and response == "wait" and time.monotonic() - start < 1
                    await asyncio.sleep(.05 if fast else .18)
        except TimeoutError:
            self.delayed = True
        except Exception as exc:
            self.delayed = True
            outcome = type(exc).__name__
        finally:
            elapsed = time.monotonic() - start
            if self.spoken is speech:
                self.wait_left = max(0.0, self.wait_left - elapsed)
        active = (self.person is person and self.current(person) and self.speech() is speech
                  and not speech.interrupted and self.probed_generation == self.generation)
        self.note("playout_check", outcome=outcome if active else "cancelled",
                  elapsed_ms=round(1000 * elapsed))
        return active and (not strict or outcome == "reachable")

    async def await_receiver(self):
        if self.held:
            if self.spoken is not self.speech() or self.spoken.interrupted:
                self.close()
            else:
                try:
                    await asyncio.shield(self.held.task)
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise
        return not self.skip and (self.discarded is None or self.speech() is not self.discarded)

    def start_monitor(self):
        self.stop_monitor()
        if self.monitor and not self.signal and self.segment and self.binding(self.person):
            self.progress = RenderProgress()

    def resumed_position(self, state, revision, milliseconds):
        if revision < state.revision:
            return
        # Only an explicit receiver epoch change can rewind an unchanged
        # participant. A timeout, stale timer or duplicate receipt cannot.
        changed = revision > state.revision
        state.revision = revision
        delayed = state.waiting or state.late or bool(state.extended_until)
        state.late = False
        if state.voiced is None:
            return
        previous = state.played
        available = state.sent - state.voiced
        state.played = max(previous, min(milliseconds / 1000, available))
        # Repeated out-of-range reports can rise after clamping as sent grows.
        # Only a fresh, in-range observation counts as playback progress.
        state.advancing = (not changed and 0 < previous < state.played
                           and state.reported_ms < milliseconds <= available * 1000 + .5)
        state.reported_ms = milliseconds
        missing = state.sent - state.voiced - state.played
        # A late sample may itself be stale. Shrink only if the usual
        # window also covers the next receipt, allowed send lead and
        # whole-frame margin. Otherwise a second delay could evict speech.
        reserve = max(self.receipt_grace, state.delay) + self.send_lead + .040
        if changed or missing + reserve <= self.receipt_window + 1e-6:
            state.extended_until = 0.0
        if not changed or not delayed or missing < .08 or self.overlap_frames:
            return
        frames, duration = [], 0
        for frame in reversed(self.recent):
            if duration + frame.duration > missing + .005:
                break
            frames.append(frame)
            duration += frame.duration
        if not any(len(f.data) and sum(x*x for x in f.data) > self.speech_power * len(f.data) for f in frames):
            return
        for _ in frames:
            self.recent.pop()
        self.retained = max(0, self.retained - duration)
        state.sent -= duration
        self.overlap_frames.extend(reversed(frames))
        self.note("playout_repair", duration_ms=round(duration * 1000))

    async def position(self, state, person, generation):
        try:
            result = await self.room.local_participant.perform_rpc(
                destination_identity=person.identity, method="viv.playout.position",
                payload=generation, response_timeout=2.0, max_round_trip_latency=1.0)
        except Exception:
            return
        if self.progress is not state or state.query is not asyncio.current_task():
            return
        if (result == "wait" and self.person is person and self.current(person)
                and self.generation == generation and not self.held):
            # Even a first explicit wait establishes support. An absent or
            # unsupported RPC must still fall back without a startup delay.
            if not state.last:
                state.last = time.monotonic()
            state.blocked = True
            return
        prefix, _, result = result.rpartition(":")
        prefix = prefix or "0"
        if (self.person is person and generation == self.generation and self.current(person) and not self.held
                and all(x.isascii() and x.isdigit() and len(x) <= 9 for x in (prefix, result))
                and int(prefix) >= state.revision):
            # Account for a healthy cellular round trip. Waiting on every
            # slow acknowledgement would add silence to an intact stream.
            latency = max(0, time.monotonic() - state.asked)
            state.delay = min(0.45, max(state.delay * 0.85, latency * 1.5 + 0.03))
            self.resumed_position(state, int(prefix), int(result))
            first = state.last == 0
            state.blocked = False
            if state.waiting:
                self.charge_wait()
                self.note("playout_receipt_resumed", elapsed_ms=round(1000 * (time.monotonic() - state.last)))
                self.until = time.monotonic()
                state.waiting = False
            state.last = time.monotonic()
            if first:
                self.note("playout_receipt", elapsed_ms=round(1000 * (state.last - state.asked)))

    def awaiting_position(self):
        # One non-blocking, audio-free RPC in flight during active speech only.
        # Stop feeding the sink before a replacement subscriber can decode a
        # later word. A slow or unsupported data path must not hold a call.
        state = self.progress
        if not state:
            return False
        now = time.monotonic()
        if state.waiting and now - state.since >= self.wait_left and state.blocked:
            # The phone explicitly reports that it cannot render. Never feed
            # into a dead receiver. Keep the same leg eligible for final text.
            self.note("playout_media_timeout")
            self.skip = self.delayed = True
            self.discarded = self.spoken
            self.reset_audio()
            self.changed()
            return True
        if state.last and not state.blocked and (now - state.last >= self.receipt_timeout
                or (state.waiting and now - state.since >= self.wait_left)):
            self.note("playout_receipt_timeout")
            self.until = now
            self.stop_monitor()
            return False
        if not state.query or (state.query.done() and now - state.asked >= .05):
            if state.query and not state.last:
                self.stop_monitor()
            else:
                state.asked = now
                state.query = asyncio.create_task(self.position(state, self.person, self.generation))
        age = now - state.last
        state.late = bool(state.last and age > max(self.receipt_grace, state.delay))
        waiting = state.blocked or state.waiting or state.late
        # Late control traffic can coexist with healthy audio. Admit only
        # moving receivers whose full unconfirmed suffix is still in memory.
        # Reserve one 20 ms frame for the next write and one for eviction.
        unheard = state.sent - (state.voiced or 0) - state.played
        if (state.late and state.advancing and state.played > 0 and not state.waiting
                and not state.blocked and self.tail is None and age < self.receipt_window
                and unheard <= self.retained + 1e-6
                and (state.extended_until or unheard + .040 <= self.receipt_window)):
            state.extended_until = state.last + self.receipt_window
            waiting = False
        # A newly arrived position can itself be old. Keep the extra suffix
        # until playback catches up. A flat report during natural silence
        # cannot renew the guard or hold the stream indefinitely.
        if state.extended_until and (state.advancing or state.extended_until > now):
            if self.tail is not None or unheard + .040 > self.receipt_window + self.overlap:
                waiting = True
        if waiting and not state.waiting:
            state.waiting = True
            state.since = now
            self.note("playout_receipt_missing", duration_ms=round(1000 * (state.sent - state.played)))
        return waiting

    async def forward(self, frame):
        # RoomIO can accept a sentence immediately, then drop queued PCM on
        # pause. Bound how far audio is queued ahead without delaying the first sound. Keep the
        # last capture open during its wait so flush cannot race a rejoin.
        epoch, speech = self.playback_epoch, self.spoken
        while True:
            if (not await self.await_receiver() or epoch != self.playback_epoch
                    or self.speech() is not speech or speech.interrupted or not self.carries(speech)):
                return
            if self.awaiting_position():
                await asyncio.sleep(.015)
                continue
            if self.overlap_frames:
                current = self.overlap_frames.popleft()
            elif frame is not None:
                current, frame = frame, None
            else:
                return
            state = self.progress
            if state:
                if (state.voiced is None and len(current.data)
                        and sum(x * x for x in current.data) > self.speech_power * len(current.data)):
                    state.voiced = state.sent
                state.sent += current.duration
            retain = self.receipt_window if state and state.last else self.overlap
            if state and state.extended_until:
                retain += self.overlap
            if 0 < current.duration <= retain:
                self.recent.append(current)
                self.retained += current.duration
                while self.retained > retain + 1e-6:
                    self.retained -= self.recent.popleft().duration
            await self.next_in_chain.capture_frame(current)
            await super().capture_frame(current)
            if epoch != self.playback_epoch:
                return
            self.playing = True
            self.until = max(self.until, time.monotonic()) + current.duration
            delay = self.until - time.monotonic() - self.send_lead
            if delay > 0:
                await asyncio.sleep(delay)

    async def capture_frame(self, frame):
        if self.tail:
            await asyncio.shield(self.tail)
        if not await self.await_receiver():
            return
        if not self.segment:
            self.segment = True
            self.moved()
            speech = self.speech()
            if self.person is not None and speech is not None:
                # LiveKit can flush several segments of one reply. Charge only the
                # readiness waits to that speech, never synthesis or playback time.
                if self.spoken is not speech:
                    self.spoken = speech
                    self.reset_audio()
                    self.partial = ""
                    self.resumed = False
                    self.wait_left = self.deadline
                    self.probed_generation = self.generation
                person = self.person
                self.probe = asyncio.create_task(self.ready(person, speech))
                try:
                    active = await self.probe
                    self.skip = (self.skip or not active or not self.current(person) or self.person is not person
                                 or self.probed_generation != self.generation
                                 or self.speech() is not speech or speech.interrupted)
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise
                    self.skip = True
                finally:
                    self.probe = None
                if not self.skip:
                    self.start_monitor()
        if not self.skip and self.person and self.binding(self.person) and self.spoken:
            if self.progress and frame.duration > .020:
                # LiveKit synthesis may deliver 200 ms at once. Bound the
                # amount ahead of the receiver without delaying the first sound.
                step = max(1, frame.sample_rate // 50) * frame.num_channels
                data, epoch = frame.data, self.playback_epoch
                for start in range(0, len(data), step):
                    if epoch != self.playback_epoch:
                        return
                    chunk = data[start:start + step]
                    await self.forward(rtc.AudioFrame(chunk, frame.sample_rate, frame.num_channels,
                                                      len(chunk) // frame.num_channels, userdata=frame.userdata))
                return
            return await self.forward(frame)
        if not self.skip:
            # A cancelled first downstream capture has no playback event.
            # Count only accepted frames, as the transcript synchronizer does.
            await self.next_in_chain.capture_frame(frame)
            await super().capture_frame(frame)
            self.playing = True

    def flush(self):
        if self.tail:
            return
        state = self.progress
        unsettled = state and (state.late or state.blocked or state.waiting or state.extended_until)
        if self.segment and not self.skip and (self.overlap_frames or self.held or unsettled):
            # Keep the same LiveKit segment open until the last receipt or
            # replacement. Only forward() can drain an epoch repair in order.
            self.tail = asyncio.create_task(self.finish_tail(self.playback_epoch))
            return
        self.flush_now()

    async def finish_tail(self, epoch):
        try:
            if epoch == self.playback_epoch:
                await self.forward(None)
        finally:
            if self.tail is asyncio.current_task():
                self.tail = None
                self.flush_now()

    def flush_now(self):
        super().flush()
        self.next_in_chain.flush()
        self.skip = self.segment = False

    def cancel_tail(self):
        if self.tail and self.tail is not asyncio.current_task():
            self.tail.cancel()
            self.tail = None
            self.flush_now()

    def clear_buffer(self):
        held = self.held is not None
        self.cancel_pending()
        self.words(None)
        self.reset_audio()
        if not held:
            self.next_in_chain.clear_buffer()
        self.cancel_tail()
