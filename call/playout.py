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
    """A new phone room can still be the same conversation. Reuse Life’s pause boundary."""
    from core import life

    return any(row.get("channel") == "call" and row.get("role") in ("assistant", "user")
               and isinstance(row.get("t"), (int, float)) and 0 <= now - row["t"] < life.CHAT_PAUSE
               for row in reversed(history))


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
        self.until = self.retained = 0.0
        self.fresh_words = False
        self.paused = self.playing = self.resumed = False
        self.partial = ""
        self.on("playback_finished", self.finished)
        room.local_participant.register_rpc_method("viv.playout.open", self.open)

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

    def reset_audio(self):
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
        self.held = HeldSpeech(owner, self.generation, gate, task, self.person.sid)
        self.person = None
        self.reset_route()
        self.note("playout_hold")

    async def rejoin(self, gate, speech):
        start = time.monotonic()
        resumed = False
        try:
            async with asyncio.timeout(min(8.0, self.wait_left)):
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
            self.discard()
        else:
            self.until = 0
            # A renewed mic on the very same LiveKit participant must not
            # repeat a word. Only a replaced subscriber loses queued PCM.
            if (previous_sid and self.person.sid and previous_sid != self.person.sid
                    and self.recent and self.segment):
                self.note("playout_overlap", duration_ms=round(1000 * self.retained))
                self.overlap_frames, self.recent = self.recent, deque()
                self.retained = 0.0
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

    async def open(self, request):
        person = self.room.remote_participants.get(request.caller_identity)
        if not self.current(person):
            raise rtc.RpcError(2000, "Only the active call can ask.")
        try:
            receiver, _, ack = request.payload.partition(":")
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
                gate.set_result(person)
        first = self.person is None
        if self.generation != generation or person is not self.person:
            self.caption_ack = None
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
        return json.dumps(dict(version=version, generation=generation, replies=replies, delayed=self.delayed,
                               preview=preview, listening=self.listening(person), mode=self.mode()), ensure_ascii=False)

    def carries(self, speech) -> bool:
        # A mute changes input. The output still owns the reply it is playing
        # until its leg departs, a later speech takes over or the call closes.
        return speech is not None and speech is self.spoken and self.current(self.person)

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
                    try:
                        response = await self.rpc(person, "viv.playout", generation)
                        if generation == self.generation:
                            if response == "ready":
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
                    await asyncio.sleep(.18)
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

    async def forward(self, frame):
        # RoomIO can accept a sentence immediately, then drop queued PCM on
        # pause. Limit queued audio without delaying the first sound. Keep the
        # last capture open during its wait so flush cannot race a rejoin.
        epoch, speech = self.playback_epoch, self.spoken
        while True:
            if (not await self.await_receiver() or epoch != self.playback_epoch
                    or self.speech() is not speech or speech.interrupted or not self.carries(speech)):
                return
            if self.overlap_frames:
                current = self.overlap_frames.popleft()
            elif frame is not None:
                current, frame = frame, None
                if 0 < current.duration <= self.overlap:
                    self.recent.append(current)
                    self.retained += current.duration
                    while self.retained > self.overlap + 1e-6:
                        self.retained -= self.recent.popleft().duration
            else:
                return
            await self.next_in_chain.capture_frame(current)
            await super().capture_frame(current)
            if epoch != self.playback_epoch:
                return
            self.playing = True
            self.until = max(self.until, time.monotonic()) + current.duration
            delay = self.until - time.monotonic() - 0.06
            if delay > 0:
                await asyncio.sleep(delay)

    async def capture_frame(self, frame):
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
        if not self.skip and self.person and self.binding(self.person) and self.spoken:
            return await self.forward(frame)
        if not self.skip:
            # A cancelled first downstream capture has no playback event.
            # Count only accepted frames, as the transcript synchronizer does.
            await self.next_in_chain.capture_frame(frame)
            await super().capture_frame(frame)
            self.playing = True

    def flush(self):
        super().flush()
        self.next_in_chain.flush()
        self.skip = self.segment = False

    def clear_buffer(self):
        held = self.held is not None
        self.cancel_pending()
        self.words(None)
        self.reset_audio()
        if not held:
            self.next_in_chain.clear_buffer()
