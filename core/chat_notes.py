"""Private chat media. The conversation row owns replay, never a file name or a model link."""
import asyncio
import contextlib
import fcntl
import hashlib
import io
import json
import re
import secrets
import tempfile
import time
from pathlib import Path

from core import attachments, life, relationship, state

REPLY_TIMEOUT = 120
VIDEO_REPLIES = False
AUDIO = "audio/mp4"
FORMATS = {"mp4": "mp4", "webm": "webm", "ogg": "ogg", "wav": "wav", "x-m4a": "mp4", "quicktime": "mov"}
UNAVAILABLE = "Could not open the file."
FAILED = "Could not play this reply."
UNHEARD = "Could not hear the recording."
READY = relationship.STATE / "notes-ready.jsonl"
GIF_TYPES = ("image/gif", "image/webp")


def _retime_mp4(data: bytes) -> tuple[bytes, float]:
    """WebKit can wrap a negative final frame duration into an unsigned 32-bit sample count.
    Stream-copy only that case. Keep the recording intact and derive the seekable replay in memory."""
    import av
    output = io.BytesIO()
    limit = attachments.LISTEN_SECONDS
    ends, remaining, fixed = {}, len(data), False
    try:
        with av.open(io.BytesIO(data), format="mov", options={"protocol_whitelist": "none", "max_streams": "2"},
                     timeout=20) as src, av.open(output, "w", format="mp4") as dst:
            if (len(src.streams) != 2 or (src.duration or 0) <= limit * av.time_base
                    or {s.type: s.name for s in src.streams} != {"audio": "aac", "video": "h264"}):
                raise ValueError
            video, audio = src.streams.video[0], src.streams.audio[0]
            if not 0 < video.width * video.height <= 4096 * 2160 or not audio.frame_size or not audio.rate:
                raise ValueError
            samples = limit * audio.rate
            streams = {s.type: dst.add_stream_from_template(s) for s in src.streams}
            for n, packet in enumerate(src.demux()):
                if not packet.size:  # decoder flush
                    continue
                kind, tick, start = packet.stream.type, float(packet.time_base), packet.dts
                remaining -= packet.size
                if (remaining < 0 or n >= limit * 128 or packet.is_corrupt or not 0 < tick <= 1 or start is None or start != packet.pts
                        or start < 0 or (start != ends[kind] if kind in ends else start * tick > 1)):
                    raise ValueError
                if kind == "audio":
                    samples -= audio.frame_size  # bound decoded audio even if its timestamps lie
                    if samples < 0:
                        raise ValueError
                else:
                    if fixed:  # only the last sample may have wrapped
                        raise ValueError
                    if kind in ends and packet.duration * tick > limit and 0 < (2**32 - packet.duration) * tick <= 1:
                        packet.duration, fixed = 1, True
                end = start + packet.duration
                if not 0 < packet.duration * tick <= 1 or end * tick > limit:
                    raise ValueError
                if kind == "video" and kind not in ends:
                    # Hold the first frame over the audio lead so WebKit can paint a poster at zero.
                    packet.pts = packet.dts = 0
                    packet.duration = end
                ends[kind] = end
                packet.stream = streams[kind]
                dst.mux(packet)
            if not fixed or len(ends) != 2:
                raise ValueError
            times = [ends[s.type] * float(s.time_base) for s in src.streams]
    except (av.FFmpegError, OverflowError, TypeError) as exc:
        raise ValueError from exc
    if max(times) - min(times) > 1 or not 0 < output.getbuffer().nbytes <= attachments.MAX_BYTES:
        raise ValueError
    return output.getvalue(), max(times)


def _check(ref: dict, kind: str) -> dict:
    """Check bytes as well as the sender's declared type. A picked file never opts itself in by name or type."""
    if ref.get("error") or not ref.get("bytes") or attachments.check(ref):
        return {}
    path = Path(ref["path"])
    if kind == "gif":
        from PIL import Image
        webp = ref["type"] == "image/webp"
        try:
            with Image.open(path, formats=("WEBP" if webp else "GIF",)) as gif:
                gif.load()
                if gif.is_animated:
                    gif.seek(1)
                    gif.load()
                elif webp:
                    return {"static": True}
        except (Image.DecompressionBombError, EOFError):
            return {}
        return {"type": "image/webp" if webp else "image/gif"}
    family, _, subtype = ref["type"].partition("/")
    if family != ("audio" if kind == "voice" else "video") or subtype not in FORMATS:
        return {}
    media = attachments._probe(path, capture=True)
    if not media and ref["type"] == "video/mp4":
        _, seconds = _retime_mp4(attachments._worker_bytes(path))
        return {"video": True, "audio": True, "seconds": seconds, "retime": True}
    if (FORMATS[subtype] not in media.get("formats", ()) or not media["audio"]
            or media["video"] != (kind == "video")):
        return {}
    return media


def _group(refs: list[dict], mask: str) -> dict:
    """One independent replay id per selected occurrence, even for identical files."""
    items: list[str | None] = [None] * len(refs)
    for i, (ref, selected) in enumerate(zip(refs, mask, strict=True)):
        if selected == "1" and ref["type"] in GIF_TYPES:
            with contextlib.suppress(OSError, ValueError, SyntaxError):
                if _check(ref, "gif").get("type") == ref["type"]:
                    items[i] = secrets.token_hex(16)
    return {"kind": "gif", "items": items}


async def receive(text: str, files: list[dict], capture: tuple):
    """A single numbered line from its linked page. Only deliberately recorded speech is the person's request."""
    from livekit.agents.llm import ChatMessage
    kind, gif, *group = capture
    if group and group[0] is not None:
        mask = group[0]
        if (kind is None and gif is None and len(mask) == len(files) > 1
                and "1" in mask and set(mask) <= {"0", "1"}):
            words = await attachments.message([text, *files])
            kept = "".join(bit for bit, ref in zip(mask, files) if attachments.kept(ref))
            words.extra["note"] = await asyncio.to_thread(_group, words.extra.get("files", []), kept)
            return words
        why = UNAVAILABLE
        return ChatMessage(role="user", content=[text or why], extra={"said": text, "note": {"error": why}})
    picked = kind is None and gif == "1"
    if picked:
        kind = "gif"
    valid = picked or (kind in ("voice", "video") and gif is None and not text.strip())
    media = {}
    if valid and len(files) == 1:
        ref = files[0]
        try:
            media = await asyncio.to_thread(_check, ref, kind)
        except TimeoutError:  # (a slow Mac has not looked at it yet: not received, so the page keeps it and sends it again)
            raise ValueError("Recording not checked") from None
        except (OSError, ValueError, SyntaxError):
            pass
    if not media:
        why = UNAVAILABLE
        caption = text.strip() if picked else ""
        return ChatMessage(role="user", content=[caption or why], extra={"said": caption, "note": {"error": why},
                           "missing": [{"name": "a GIF" if picked else "a recording"}]})

    problem = ""
    if picked:
        if media.get("static"):
            return await attachments.message([text, ref])
        ref = {**ref, "type": media["type"]}
        words = await attachments.message([text, ref])
    else:
        try:
            said = await attachments.hear(Path(ref["path"]))
        except attachments.ListenError as exc:
            said = ""
            problem = UNHEARD if exc.state == "unsupported" else "Listening is unavailable."
        words = (await attachments.message([said, ref], video_note=media) if kind == "video"
                 else await attachments.message([said], heard=[ref]))
        if not problem and not said.strip() and not words.extra.get("of"):
            problem = UNHEARD
    words.extra["note"] = {"kind": kind, "type": ref["type"], "id": secrets.token_hex(16),
                           **({"retime": True} if media.get("retime") else {}),
                           **({"error": problem} if problem else {})}
    return words


def _audio(note: dict) -> Path:
    return attachments.INBOX / note["day"] / f".reply-{note['id']}.m4a"


def _photos(row: dict) -> dict[int, str]:
    """A distinct replay key per occurrence, including pictures sent before previews were supported."""
    if not row.get("row") or row.get("role") != "user" or not row.get("files"):
        return {}
    return {i: hashlib.sha256(f"photo:{row['row']}:{i}:{ref['id']}".encode()).hexdigest()[:32]
            for i, ref in enumerate(row["files"]) if ref.get("id") and ref.get("type") in attachments.PAGE_PICTURES
            and ref["type"] != "image/gif" and attachments.picture(ref)}


def _files(row: dict, items=None) -> dict:
    refs = row.get("files")
    if row["role"] != "user" or not refs or (items is not None and len(items) != len(refs)):
        return {}
    files = [{"name": f.get("name", ""), "type": f.get("type", ""), "bytes": f.get("bytes", 0)} for f in refs]
    for f, key in zip(files, items or ()):
        if key and f["type"] in GIF_TYPES:
            f["gif"] = key
    photos = _photos(row)
    if photos and row.get("text") == life.row_text(row["row"]):
        for index, key in photos.items():
            if "gif" not in files[index]:
                files[index]["photo"] = key
    return {"files": files}


def shown(row: dict) -> dict:
    """Expose only playback metadata. A recording can repeat words removed from even part of a message."""
    note = row.get("note")
    if not note:
        return _files(row)
    if not row.get("row") or row.get("text") != life.row_text(row["row"]):
        return {}
    if note.get("kind") == "gif" and "items" in note:
        return _files(row, note["items"])
    if "id" not in note:
        return {"noteError": note["error"]} if note.get("error") else {}
    if row["role"] == "assistant":
        receipt = _audio(note).with_suffix(".sha256")
        try:
            size = receipt.stat().st_size
            if not size:
                # A writer holds this lock only while the final answer is being made. A crash releases it too.
                with state.private_file(receipt, "rb") as pending:
                    fcntl.flock(pending, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    size = len(pending.read(65))
        except BlockingIOError:
            # Only an active writer holds this lock. Never expose a playable id before completion.
            return {"preparing": note["kind"]}
        except OSError:
            return {}  # an intermediate step with no receipt
        if size != 64:
            return {} if size == 1 else {"noteError": FAILED}
    summary = {key: note[key] for key in ("id", "kind", "type")}
    if row["role"] == "user" and note["kind"] in ("voice", "video") and type(note.get("at")) is int:
        summary["at"] = note["at"]
    if note["kind"] == "gif" and row["role"] == "user" and len(row.get("files") or []) == 1:
        name = row["files"][0].get("name") or ""
        credit = re.search(r"(?:^| · )(GifSnap (?:[\w.-]{1,32} )?[\w-]{1,72}\.(?:webp|gif))\Z", name, re.ASCII)
        if credit:
            summary["credit"] = credit[1]
        if name:
            summary["title"] = name[:credit.start()] if credit and credit.start() else name
    if note.get("retime"):
        summary["retime"] = True
    return {"note": summary,
            **({"noteError": note["error"]} if note.get("error") else {})}


def replay(identifier: str) -> tuple[str, bytes]:
    """The same visible record as the page, including its withheld rows and partial or complete forgets."""
    if not isinstance(identifier, str) or not re.fullmatch("[0-9a-f]{32}", identifier):
        raise ValueError(UNAVAILABLE)
    at = life.revision()
    matches = [row for row in relationship.said_last()
               if ((note := row.get("note")) and (note.get("id") == identifier or identifier in note.get("items", ())))
               or identifier in _photos(row).values()]
    if len(matches) != 1:
        raise ValueError(UNAVAILABLE)
    row = matches[0]
    visible = shown(row)
    if "files" in visible:
        indices = [i for i, f in enumerate(visible["files"]) if identifier in (f.get("gif"), f.get("photo"))]
        if len(indices) != 1:
            raise ValueError(UNAVAILABLE)
        index = indices[0]
        if "gif" in visible["files"][index] and row["note"]["items"].count(identifier) != 1:
            raise ValueError(UNAVAILABLE)
        note = row["files"][index]
        path, digest = Path(note["path"]), note["sha256"]
    elif not (note := visible.get("note")) or note["id"] != identifier:
        raise ValueError(UNAVAILABLE)
    elif row["role"] == "assistant":
        path, digest = _audio(row["note"]), None
    elif row["role"] == "user" and len(row.get("files", [])) == 1:
        ref = row["files"][0]
        path, digest = Path(ref["path"]), ref["sha256"]
    else:
        raise ValueError(UNAVAILABLE)
    if path.parent.parent != attachments.INBOX or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.parent.name):
        raise ValueError(UNAVAILABLE)
    # The same bounded, single-link, nonblocking read as a file offer, without making this file an offer.
    if digest is None:
        digest = attachments._worker_bytes(path.with_suffix(".sha256")).decode("ascii")
    data = attachments._worker_bytes(path)
    if not data or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(UNAVAILABLE)
    if "files" in visible and visible["files"][index].get("photo") == identifier:
        # A filename and a declared content type alone cannot make arbitrary bytes a picture.
        from PIL import Image
        try:
            with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as image:
                if image.get_format_mimetype() != note["type"]:
                    raise ValueError(UNAVAILABLE)
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError(UNAVAILABLE) from error
    if (row.get("note") or {}).get("retime"):
        data, _ = _retime_mp4(data)
    if at != life.revision():
        raise ValueError(UNAVAILABLE)
    return note["type"], data


async def download(request, room, linked_page) -> str:
    """Only the linked chat page can request a replay. A native call leg is a different participant."""
    from livekit import rtc
    who = request.caller_identity
    try:
        if not linked_page(who):
            raise ValueError
        payload = json.loads(request.payload)
        identifier, request_id = payload["id"], payload["request_id"]
        if not isinstance(request_id, str) or not 0 < len(request_id) <= 64:
            raise ValueError
        mime, data = await asyncio.to_thread(replay, identifier)
        if not linked_page(who):
            raise ValueError
        await room.local_participant.send_bytes(data, mime_type=mime, topic=f"viv.note.{identifier}", compress=False,
                                                destination_identities=[who], attributes={"request_id": request_id})
    except (KeyError, OSError, TypeError, ValueError):
        raise rtc.RpcError(2000, UNAVAILABLE) from None
    return "complete"


def _encode(rate: int, channels: int, sound: bytearray) -> bytes:
    # A seekable output gives WebKit a duration and scrubbing. No temporary audio in a shared folder.
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "reply.m4a"
        ok, _ = attachments._run(["ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(rate), "-ac", str(channels),
                                  "-i", "pipe:0", "-c:a", "aac", "-b:a", "80k", "-movflags", "+faststart", str(path)], sound)
        if not ok or not 0 < path.stat().st_size <= attachments.MAX_BYTES:
            raise ValueError
        return path.read_bytes()


def _spoken_reply(text: str) -> str:
    """A short numeric utterance can lose its last syllable. Use the existing spoken
    rendering for this voice only. Leave codes, units, prose and the caption alone."""
    from speech import sounds
    if text.isascii() and text.removesuffix(".").isdecimal() and (
            sounds.native_controls().get("mode") == "chatterbox_nonverbal_markers"):
        from core.speaking import spelled
        return spelled(text)
    return text


async def synthesize(voice, words: str, direction: str) -> bytes:
    """The active voice and its own text transforms. No second session or audio track."""
    from brain.queen import heard_aloud, unbroken
    from speech import delivery, sounds
    said = await heard_aloud(unbroken(words))
    token = delivery.instructions.set(direction)
    pcm, shape = bytearray(), None
    try:
        for _, text in sounds.pieces(_spoken_reply(said)):
            async with voice.synthesize(text) as stream:
                async for chunk in stream:
                    frame = chunk.frame
                    shape = shape or (frame.sample_rate, frame.num_channels)
                    if shape != (frame.sample_rate, frame.num_channels) or len(pcm) + frame.data.nbytes > attachments.MAX_BYTES:
                        raise ValueError
                    pcm.extend(frame.data.cast("B"))
    finally:
        delivery.instructions.reset(token)
    if not pcm:
        raise ValueError
    return await asyncio.to_thread(_encode, *shape, pcm)


def _begin(note: dict):
    """Publish a locked receipt only once the speech handle identifies the final answer."""
    pending = _audio(note).with_suffix(".part")
    writer = state.private_file(pending, "x")
    try:
        fcntl.flock(writer, fcntl.LOCK_EX)
        pending.replace(pending.with_suffix(".sha256"))
        return writer
    except OSError:
        writer.close()
        raise


def _keep(note: dict, data: bytes | None) -> None:
    # Empty receipt for failed speech, one byte for a withheld reply, a digest only for a playable answer.
    path = _audio(note)
    if data:
        with state.private_file(path, "xb") as output:
            output.write(data)
    pending = path.with_suffix(".part")
    with state.private_file(pending, "x") as receipt:
        if data:
            receipt.write(hashlib.sha256(data).hexdigest())
        elif data is None:
            receipt.write("!")
    pending.replace(path.with_suffix(".sha256"))
    # Wake all open pages through the same file watcher as their history, without writing words or identifiers.
    with state.private_file(READY, "a") as signal:
        signal.write("{}\n")


def reply(speech, item, queen, default_voice) -> dict | None:
    """Link exactly the completed answer to its recording, by LiveKit's handle and message id, never by text."""
    kind = getattr(speech, "_note_kind", None)
    if not kind or item.interrupted or not (item.text_content or "").strip():
        return None
    from livekit.agents import tts
    voice = queen.tts if isinstance(queen.tts, tts.TTS) else default_voice  # session detaches when the page closes
    note = {"kind": kind, "id": secrets.token_hex(16), "type": AUDIO, "day": time.strftime("%Y-%m-%d")}
    voiced, direction = queen.voiced(speech.id, item.text_content)

    async def make():
        with contextlib.suppress(OSError), await asyncio.to_thread(_begin, note):
            data: bytes | None = b""
            try:
                async with asyncio.timeout(REPLY_TIMEOUT):
                    # Speech and the existing check run in parallel. Only publication waits for both.
                    async with asyncio.TaskGroup() as tasks:
                        audio = tasks.create_task(synthesize(voice, voiced or item.text_content, direction))
                        if not await queen.note_confirmed(speech):
                            audio.cancel()
                            data = None
                            return
                        # Keep only an approved reply through ordinary room close.
                        if writer := asyncio.current_task():
                            queen.writing_notes.add(writer)
                            writer.add_done_callback(queen.writing_notes.discard)
                    data = audio.result()
            except Exception:
                pass  # The text already stands. An empty receipt marks a failed voice.
            finally:
                await asyncio.to_thread(_keep, note, data)

    def finish(done):
        last = next((msg for msg in reversed(done.chat_items) if msg.type == "message" and msg.role == "assistant"), None)
        if not done.interrupted and last and last.id == item.id:
            queen._track_aside(asyncio.create_task(make()))

    speech.add_done_callback(finish)
    return note
