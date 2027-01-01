"""Telegram: the same Viventium by text and voice notes (Core connector, channel "telegram").

Long-polls the Bot API (no webhook, no server) and serves only its owner, paired from Settings on the Mac
(state/core/telegram.json). Every message goes through the same Queen as calls: one
relationship, Life, Feelings and Workers. Everything she says is a message: replies, Worker results,
scheduled moments. A reply is one message unless a {MSG_BREAK} line splits it (main's rule), a voice note gets a voice note
back, and her no_reply is silence. This always-on process is also the clock for schedules and the home of
Worker results whose call hung up.

    .venv/bin/python chat/telegram.py       (./vx up starts it when a bot token is set)
"""
import asyncio
import contextlib
import contextvars
import io
import re
import datetime as dt
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse
from uuid import uuid4

import aiohttp
import httpx
from pydantic import Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.paths import data

from livekit.agents import AgentSession  # noqa: E402

from brain import feelings  # noqa: E402
from brain import prompts as ledger  # noqa: E402
from brain import queen as bq  # noqa: E402
from brain.queen import (Queen, Receipt, Workers, _presented, _spoke, queen_llm, unbroken,  # noqa: E402
                         voice_controls, words_only, written_call, segments)
from chat.telegram_html import LINK, markdown_to_html, quoted_fences  # noqa: E402
from livekit.agents import RunContext, function_tool  # noqa: E402
from livekit.agents.llm import ToolError, ToolResult  # noqa: E402
from livekit.agents.voice.agent_session import SessionConnectOptions  # noqa: E402
from livekit.agents.voice.io import TextOutput  # noqa: E402
from core import (attachments, clock, helpers, jobs, last_lines, life, relationship, schedules,  # noqa: E402
                  telegram_approvals, tooltrace)
from core.state import STATE_ROOT, call_live, closed_file, log_file, setting  # noqa: E402
from speech import delivery, sounds  # noqa: E402
from speech import live as live_voice  # noqa: E402
from brain import live_mind  # noqa: E402
from speech.factory import stt, tts  # noqa: E402

CHANNEL = "telegram"
OWNER = telegram_approvals.OWNER
INBOX = STATE_ROOT / "core" / "telegram-inbox.json"  # messages taken from Telegram, until answered
OUTBOX = STATE_ROOT / "core" / "telegram-outbox.json"  # each message she sends, until Telegram has it (or refused it)
RETRY_FOR = 900.0  # s the words of what comes again by itself hold (a result, a reminder, a check-in: Telegram._ends)
HOLDS = 5  # tries, about a minute: so long the rest of a reply that has begun keeps the next one behind it
RECEIPT_CHECK = 1020.0  # s before checking for an orphaned receipt
BACKOFF = (2.0, 60.0)  # s before the next try of such a message: the first wait, doubling, and the longest
TURNS = Path(os.environ.get("VX_TURNS") or data("logs", ROOT) / "turns.jsonl")  # (a test run keeps its own: the Live view reads yours)
GATHER = 1.5  # s for the rest of an album or a split text
ANSWER_WAIT, ANSWER_LATE, ANSWER_RETRY = 300, 30, 5
ANSWER_INTERRUPT = 6  # the LiveKit handle normally ends within five seconds of a forced interrupt
INBOX_SPEECH = "_speech"  # the saved reply attempt, or a LiveKit speech id from an older inbox
INBOX_RETRY = "_retry_batch"
INBOX_HEARD = "_heard"  # the words of its voice note, once heard whole: an answer that is tried again does not wait for them again
INBOX_PASSED = "_passed"  # (on a message of theirs: words sent after it were answered before it had reached her)
KEEP_AGAIN = 5.0  # s before a message that could not be kept (a full disk) is tried again, the poll held meanwhile
TOLD = "_told"  # (on a message kept in the inbox: he has been told of its file that did not arrive, _answer)
STATUS_EVERY = 4.5  # s between "typing…" signs: Telegram shows one for about 5 s
CHAT_PAUSE = life.CHAT_PAUSE  # s: a chat quiet this long is summarized into Life memory (the page's typed chat too)
# The voice switch, the one gate for her voice on Telegram (the requirement: on by default; the settings
# page's Channels shows it): on, a voice note of his gets a voice note back; off, every reply is text and she sends no
# voice note. Read at each message, so a change takes effect without a restart.
VOICE_SWITCH = "telegram_voice"
# A voice note with no words in it, and nothing else with it: this plain notice, and no thought or voice of hers.
NO_WORDS = "I couldn't hear any words in that voice note."


def voice_on() -> bool:
    """Whether the voice switch lets her speak on Telegram (on unless he turned it off)."""
    return setting(VOICE_SWITCH, True) is not False
log = logging.getLogger("telegram")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry the bot token in the URL


def note(kind: str, **fields) -> None:  # same telemetry as calls (logs/turns.jsonl), room "telegram"
    from core import brain_trace
    fields = brain_trace.fields(fields)
    try:
        with closed_file(TURNS, "a") as f:  # (his alone from the start: core/state.py)
            f.write(json.dumps({"t": round(time.time(), 3), "kind": kind, "room": CHANNEL, **fields}, default=str) + "\n")
    except OSError as error:
        log.warning("Telegram telemetry could not be written (%s)", type(error).__name__)


WAITS = (1, 2, 4, 8, 16)  # s between tries of a request that may pass: a message out (send) and a file in (download)
# All the time the files of one turn of his may take to arrive, tries and waits together: a network that hangs instead
# of failing would otherwise hold his next words for minutes (an album is ten files), and
# she is fast first. The files of one turn share it within their own task.
RECEIVE_WITHIN = 60.0
RECEIVE_BY = contextvars.ContextVar("receive_by", default=float("inf"))
# s a file's request may stay silent before it is asked again, on a new connection: 10, then 20, then what is left. Silent,
# not slow: it counts from one piece to the next, so a big file on a weak line that keeps coming is never cut off. Longer
# each time, so a connection that died costs 10 s and a Telegram that is slow to begin is still waited for.
RECEIVE_SILENT = 10.0
FILE_AGAIN = 15.0  # s before a file under Telegram's limit is sent again when it names no wait of its own: doubling
FILE_WAITS = 3  # such waits for one file, then it has not gone
FILE_WITHIN = 3600.0  # s a file is asked for again behind Telegram's server error, from the first one
DOCUMENTS_WITHIN = 60.0  # s for one file, on a separate task from words


class NotReceived(Exception):
    """A file of his that did not arrive: why, how many tries it took, and whether Telegram itself refused it (a
    refusal said twice is final; anything else was a failure that did not pass in time)."""

    def __init__(self, why: str, tries: int, refused: bool = False, notice: str = "") -> None:
        super().__init__(why)
        self.tries, self.refused, self.notice = tries, refused, notice


class Received(bytes):
    """A file's bytes, as they arrived, with how many tries that took."""
    tries = 1


class TelegramError(RuntimeError):
    """Telegram's own error answer to a request, with its error code (its HTTP status when it gave none): what is done
    about it is decided by that code, never by the wording of its description."""

    def __init__(self, why: str, code: int, wait: float = 0) -> None:
        super().__init__(why)
        self.code, self.wait = code, wait  # (wait: s before it may be asked again, where Telegram names them)


PHOTO_BYTES, PHOTO_SIDES, PHOTO_RATIO = 10_000_000, 10_000, 20  # Telegram's limits: size, width + height, long to short


def photo(content: bytes) -> bool:
    """Whether a file goes as a picture in the chat, by its own bytes, never its name: a JPEG, PNG or WebP within
    Telegram's limits that loses nothing it is there for. One that moves or is see-through stays a document (Telegram
    makes a flat, still JPEG of every photo)."""
    if len(content) > PHOTO_BYTES:
        return False
    try:
        from PIL import Image
        with Image.open(io.BytesIO(content), formats=("JPEG", "PNG", "WEBP")) as image:
            wide, high = image.size
            moves = image.format != "MPO" and getattr(image, "is_animated", False)  # (MPO: a phone's JPEG with its extras)
            if moves or wide + high > PHOTO_SIDES or max(wide, high) > PHOTO_RATIO * min(wide, high):
                return False
            return not image.has_transparency_data or image.convert("RGBA").getextrema()[3][0] == 255
    except Exception:  # noqa: BLE001 (not a picture, or a broken one: a file like any other)
        return False


def passes(error: BaseException) -> bool:
    """Whether Telegram's error answer may pass if asked again: its server error or its rate limit (by its code)."""
    code = getattr(error, "code", 0) or 0
    return code == 429 or code >= 500


POLL_AGAIN = 3.0  # s before polling again after a failed poll (no connection, another poller, an outage page)
SEND_WITHIN = 70.0  # s total, including pool/handshake waits: Forget waits at most an in-flight request's time


class BeforeBody(httpx.WriteTimeout):
    """The send ended before any of the message could have left this Mac."""


class OutagePage(ValueError):
    """An outage or proxy page may hide a successful delivery."""

    def __init__(self, why: str, code: int) -> None:
        super().__init__(why)
        self.code = code


UNSURE = "unconfirmed-"  # a word to them about a message that may not have arrived, under that message's own id
NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ProxyError, BeforeBody)


class Bot:
    def __init__(self, token: str) -> None:
        self.id = token.partition(":")[0]
        # Let the pool report its own safe timeout before the total deadline can hide it.
        self.http = httpx.AsyncClient(base_url=f"https://api.telegram.org/bot{token}/",
                                      timeout=httpx.Timeout(SEND_WITHIN, pool=SEND_WITHIN / 2))
        self.files = f"https://api.telegram.org/file/bot{token}/"
        self.pause = asyncio.sleep  # (a test records the waits instead of sleeping them)
        self.clock = time.monotonic  # (and gives its own time)
        self._token = token  # (its address carries it: never in a reason told to her, a log or the turn log)

    async def call(self, method: str, files=None, **params):
        """One request, a message without a preview card (refused so, the same message once more as it is)."""
        if method == "sendMessage":
            try:
                return await self._ask(method, files, {**params, "link_preview_options": {"is_disabled": True}})
            except TelegramError as e:
                if e.code != 400:
                    raise
        return await self._ask(method, files, params)

    async def _ask(self, method: str, files, params: dict):
        """One request; Telegram's error answer raises TelegramError, with its code. An answer that is not Telegram's
        JSON (a proxy, an outage page) raises OutagePage; one of its own cut short may follow a message it took."""
        authorize = getattr(self, "authorize", None) if "chat_id" in params else None
        before_body = True  # still waiting for the send lease

        async def trace(event, _info):
            # HTTPX's transport reports the start of each phase. With no trace, never assume a failed POST was safe.
            nonlocal before_body
            if event.endswith(".send_request_body.started"):
                before_body = False
            elif before_body is None and event.endswith((".connect_tcp.started", ".start_tls.started", ".send_request_headers.started")):
                before_body = True

        try:
            async with asyncio.timeout(SEND_WITHIN if authorize else None), \
                    telegram_approvals.sending(OWNER) if authorize else contextlib.nullcontext():
                # Every attempt, under the lease: revoke/transfer cannot finish until this request ends.
                if authorize and not authorize(params["chat_id"]):
                    raise TelegramError("This chat is not paired.", 403)
                before_body = None
                payload = {"data": params, "files": files} if files else {"json": params}
                response = await self.http.post(method, **payload, extensions={"trace": trace} if authorize else None)
        except (httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError, httpx.ReadTimeout, httpx.WriteTimeout):
            if before_body:
                raise BeforeBody("The connection ended before sending") from None
            raise
        except TimeoutError:
            if before_body:
                raise BeforeBody("The connection timed out before sending") from None
            raise httpx.WriteTimeout("Telegram request did not finish in time") from None
        try:
            body = response.json()
        except ValueError:
            if response.is_success and "json" in response.headers.get("content-type", ""):
                raise httpx.RemoteProtocolError("Telegram's answer was cut short") from None
            body = None
        if not isinstance(body, dict) or "ok" not in body:
            raise OutagePage(f"Telegram {method}: not Telegram's answer ({response.status_code})", response.status_code)
        if not body.get("ok"):
            code = body.get("error_code")
            raise TelegramError(f"Telegram {method}: {body.get('description')}",
                                code if isinstance(code, int) else response.status_code,
                                (body.get("parameters") or {}).get("retry_after") or 0)
        return body["result"]

    async def send(self, method: str, files=None, **params):
        """A message out. Retried only when it cannot have arrived (no connection, or Telegram's rate
        limit, by its code), so nothing is sent twice; any other failure is raised to the sender."""
        for wait in WAITS:
            try:
                return await self.call(method, files=files, **params)
            except NOT_SENT as e:
                why = type(e).__name__
            except RuntimeError as e:
                if getattr(e, "code", 0) != 429:
                    raise
                why = "rate limited"
            log.warning("%s not sent yet (%s); trying again in %s s", method, why, wait)
            await asyncio.sleep(wait)
        return await self.call(method, files=files, **params)

    async def updates(self):
        offset = None
        while True:
            try:
                batch = await self.call("getUpdates", timeout=50, allowed_updates=["message", "callback_query"],
                                        **({"offset": offset} if offset else {}))
            except (httpx.HTTPError, RuntimeError, ValueError) as e:  # network blip, another poller (409), an outage page
                log.warning("getUpdates: %s", e)
                await asyncio.sleep(POLL_AGAIN)
                continue
            for update in batch:
                offset = update["update_id"] + 1
                yield update

    async def download(self, file_id: str, *, expected_size: int = 0) -> Received:
        """A file he sent. Reading from Telegram is safe to repeat, so any failure is tried again with the waits a
        message out uses, within the time of his turn: no connection, a lost or unreadable answer, Telegram's server
        error or rate limit, a byte count that differs from Telegram's file size. A refusal (any other error status) is asked
        once more, and is final only when Telegram says it again: decided by what happened, never by the wording of
        Telegram's message. An error answer is never taken for his file.
        Raises NotReceived, with the tries it took."""
        tries, why, refusals, notice = 0, "", 0, ""
        deadline = min(self.clock() + RECEIVE_WITHIN, RECEIVE_BY.get())
        for wait in (*WAITS, None):
            left = deadline - self.clock()
            if left <= 0:
                break
            tries += 1
            notice = ""
            try:
                data = Received(await asyncio.wait_for(self._fetch(
                    file_id, expected_size, RECEIVE_SILENT * tries, deadline), left))
                data.tries = tries
                return data
            except NotReceived as e:
                why = self._clean(str(e))
                refusals += e.refused
                if refusals >= 2:  # (said twice: Telegram means it)
                    raise NotReceived(why, tries, refused=True) from None
            except (asyncio.TimeoutError, httpx.TimeoutException):  # (it stayed silent, or the time for this file ran out)
                why = notice = "Telegram did not answer in time"
            except httpx.HTTPError as e:  # (no connection, an answer cut off or unreadable on the way)
                why = type(e).__name__  # (its kind only: an error's own text can carry the file's address, and the token)
            if wait is None or wait >= deadline - self.clock():
                break
            log.warning("file not received yet (%s); trying again in %s s", why, wait)
            await self.pause(wait)
        raise NotReceived(why or "no time left to ask Telegram", tries, notice=notice)

    def _clean(self, why: str) -> str:
        """A reason without the bot's token, whatever error text carried the file's address."""
        return why.replace(self._token, "(token)") if self._token else why

    async def _fetch(self, file_id: str, expected_size: int, silent: float, deadline: float) -> bytes:
        """Bound the lookup and the wait for headers. Let a slow file keep coming while it makes progress."""
        async with asyncio.timeout(silent):
            response = await self.http.post("getFile", json={"file_id": file_id}, timeout=silent)
        self._answered(response, "where the file is")
        try:
            body = response.json()
        except ValueError:  # (an answer that was not Telegram's JSON: a proxy, an outage page)
            raise NotReceived("no answer from Telegram", 0) from None
        if not isinstance(body, dict):
            raise NotReceived("no answer from Telegram", 0)
        if not body.get("ok"):
            raise NotReceived(f"Telegram refused it ({body.get('description')})", 0, refused=True)
        found = body.get("result") if isinstance(body.get("result"), dict) else {}
        if not found.get("file_path"):  # (an answer with no file in it: not his file, and it may pass)
            raise NotReceived("Telegram's answer had no file in it", 0)
        sizes = [size for size in (expected_size, found.get("file_size")) if isinstance(size, int) and size > 0]
        data = bytearray()
        stream = self.http.stream("GET", self.files + found["file_path"], timeout=silent)
        async with asyncio.timeout(silent) as headers, stream as response:
            headers.reschedule(None)
            self._answered(response, "the file")
            expected = sizes[0] if sizes else 0
            if not expected and (length := response.headers.get("content-length", "")).isdecimal():
                expected = int(length)
            # Look for a quarter of the remaining bytes in half the remaining time.
            mark, halfway = 0, (self.clock() + deadline) / 2
            async for piece in response.aiter_bytes():
                data += piece
                if not expected:
                    continue
                if len(data) - mark >= (expected - mark) / 4:
                    mark, halfway = len(data), (self.clock() + deadline) / 2
                elif self.clock() > halfway:
                    raise NotReceived("Telegram sent it too slowly", 0)
        for size in sizes:
            if len(data) != size:
                raise NotReceived(f"it did not arrive whole ({len(data)} of {size} bytes)", 0)
        return bytes(data)

    @staticmethod
    def _answered(response: httpx.Response, what: str) -> None:
        """Telegram's server error or rate limit may pass; any other error status is its refusal."""
        if response.is_success:
            return
        try:
            body = response.json() if response.is_stream_consumed else None
            description = (body.get("description") if isinstance(body, dict) else "") or response.reason_phrase
        except ValueError:
            description = response.reason_phrase
        if response.status_code == 429 or response.status_code >= 500:
            raise NotReceived(f"Telegram could not give {what} yet ({response.status_code} {description})", 0)
        raise NotReceived(f"Telegram refused {what} ({response.status_code} {description})", 0, refused=True)



async def ffmpeg(pieces, *args: str) -> bytes:
    """What ffmpeg makes of the pieces as they come: it works on each while the next is still being made. When it ends
    with an error, what it left is no whole file, and that is raised."""
    proc = await asyncio.create_subprocess_exec("ffmpeg", "-v", "error", *args, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE)
    taking = asyncio.ensure_future(proc.stdout.read())  # (read meanwhile: a full pipe would hold both)
    try:
        async for piece in pieces:
            try:
                proc.stdin.write(piece)
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):  # (it ended early: its own end says why)
                break
        proc.stdin.close()
        made = await taking
        if code := await proc.wait():
            raise OSError(f"ffmpeg ended with {code}")
        return made
    finally:
        taking.cancel()
        if proc.returncode is None:  # (its sound failed midway, or nobody waits for it any more)
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        await proc.wait()


_http: aiohttp.ClientSession | None = None


def http() -> aiohttp.ClientSession:
    """The HTTP session cloud speech uses here (inside a call, LiveKit provides one)."""
    global _http
    if _http is None or _http.closed:
        _http = aiohttp.ClientSession()
    return _http


async def transcribe(recording: Path) -> str:
    """A voice note, heard whole by the same STT as calls: Listening, one for voice notes, recordings and the sound of videos
    alike (core/attachments.hear)."""
    return await attachments.hear(recording)


async def spoken(text: str) -> str:
    """What a voice note says: her voice's own controls kept, stage text ("*laughs*" too), markdown and emoji not (as
    calls)."""
    return (await bq.heard_aloud(text)).strip()


def shown(text: str, *, extra=()) -> str:
    """Text with a voice note, without the voice controls (heard, not read): only those her voices document ([laugh],
    and xAI's <soft>…</soft> around words: the words stay), and never inside code. Other brackets are her words."""
    def drop(piece: str) -> str:  # (a bracketed one takes the space before it; a wrapping one leaves its words' spaces)
        for tag in extra:
            piece = re.sub(r" ?" + re.escape(tag), "", piece, flags=re.IGNORECASE)
        piece = bq.mac_commands.clean(piece, allow=False, display=True)
        return re.sub(r"( ?)(" + bq.CONTROLS.pattern + ")", lambda m: "" if m.group(2).startswith("[") else m.group(1),
                      piece, flags=re.I)
    return bq.outside_code(text, drop, voice=True).strip()


def voice_note_text_description() -> str:
    """The exact voice instructions in the Telegram tool's text field."""
    rules = bq.voice_rules().lstrip("\n")
    if not rules:
        return "What to say, in plain spoken words."
    return "What to say, in spoken words, never links or long numbers read out.\n" + rules


async def speak(text: str) -> bytes:
    """Her reply as OGG/Opus, with qualified native tags in the same request as their words. Packed while it is made: once
    her voice has said the last word there is little left to do."""
    live_voice.now()  # (the voice the settings page gives now: a choice never waits for a restart)
    voice = tts(http_session=http())
    said = sounds.native_text(await spoken(text))

    async with contextlib.AsyncExitStack() as stack:
        if hasattr(voice, "stream"):
            from livekit.agents import tts as lk_tts
            from speech.tokenizer import SentenceTokenizer

            await stack.enter_async_context(voice)
            if not voice.capabilities.streaming:  # As in Queen.tts_node, keep a cue with its sentence.
                tokenizer = SentenceTokenizer(sounds.documented(),
                                              context_sentences=sounds.native_controls().get("context_sentences", 0))
                voice = await stack.enter_async_context(lk_tts.StreamAdapter(tts=voice, sentence_tokenizer=tokenizer))
            stream = await stack.enter_async_context(voice.stream())
            stream.push_text(said)
            stream.end_input()
        else:
            stream = voice.synthesize(said)
        first = await anext(stream, None)

        async def sound():
            if first is not None:
                yield bytes(first.frame.data)
            async for chunk in stream:
                yield bytes(chunk.frame.data)
        rate = first.frame.sample_rate if first is not None else voice.sample_rate
        return await ffmpeg(sound(), "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
                            "-c:a", "libopus", "-b:a", "48k", "-f", "ogg", "pipe:1")


DOWNLOAD_LIMIT = 20_000_000  # bytes: the most Telegram's cloud Bot API lets a bot download (getFile)


def _media(msg: dict) -> tuple[str, str, str, int, str] | None:
    """(what, file id, file name, size, type) of the file a message carries: a photo, a document of any kind, a video,
    a round video, a GIF, a sticker or a sound track. A name made here comes from Telegram's own id for the file, so
    a message Telegram delivers again keeps no second copy (core/attachments.keep). (A voice note: _voice.)"""
    if msg.get("photo"):
        largest = msg["photo"][-1]  # (Telegram lists a photo's sizes, smallest first)
        return ("a photo", largest["file_id"], f"photo-{largest.get('file_unique_id') or largest['file_id'][-12:]}.jpg",
                int(largest.get("file_size") or 0), "image/jpeg")
    for kind, what, default in (("document", "a file", ""), ("video", "a video", "mp4"), ("video_note", "a video", "mp4"),
                                ("animation", "a GIF", "mp4"), ("sticker", "a sticker", ""),
                                ("audio", "a recording", "mp3")):
        if item := msg.get(kind):
            if kind == "sticker":  # (a still one is a picture; an animated one Telegram's own format; a video one a clip)
                default = "tgs" if item.get("is_animated") else "webm" if item.get("is_video") else "webp"
            made = f"{kind}-{item.get('file_unique_id') or item['file_id'][-12:]}" + (f".{default}" if default else "")
            return what, item["file_id"], Path(item.get("file_name") or made).name, int(item.get("file_size") or 0), \
                item.get("mime_type") or ""
    return None


def _voice(msg: dict) -> tuple[str, str, str, int, str] | None:
    """(what, file id, file name, size, type) of a voice note: heard as their own words, or as words they passed on where
    they forwarded it. (A sound track is a file like any other: _media.)"""
    if item := msg.get("voice"):
        name = item.get("file_name") or f"voice-{item.get('file_unique_id') or item['file_id'][-12:]}.ogg"
        return "a voice note", item["file_id"], Path(name).name, int(item.get("file_size") or 0), item.get("mime_type") or "audio/ogg"
    return None


def readable(text: str, link=None) -> str:
    """Telegram shows Markdown as typed: keep the words, drop the marks (links stay as "text (url)"). `link`: as
    markdown_to_html's, on the same links it finds (its pattern: a titled target too), never inside code or a quoted
    fence: a link it says not to draw is its text alone. A caption that would be left empty is main's."""
    import re
    if link is not None:
        apart, at, labels = quoted_fences(text), 0, {}
        for piece, code in bq.code_pieces(text):
            if code:
                apart.append((at, at + len(piece)))
            at += len(piece)

        def decided(m: re.Match) -> str:
            if any(a <= m.start() < b for a, b in apart) or link(m.group(2)):
                return m.group(0)
            key = f"\x00{len(labels)}\x00"  # (kept apart from the steps below, as the HTML's own placeholders)
            labels[key] = readable(m.group(1))
            return key
        out = readable(LINK.sub(decided, text))
        for key, label in labels.items():
            out = out.replace(key, label)
        return out if out.strip() else readable(text)
    text = re.sub(r"\[([^\]]+)\]\((\S+?)\)", r"\1 (\2)", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return re.sub(r"(?m)^#{1,6}\s+", "", text)


# Her one redo when she wrote a tool call as text: a real call, or the same words, plainly.
REDO = ("Your last reply wrote a tool call as text instead of making it, so nothing ran and they saw nothing. If you "
        "meant to call a tool, call it now; if you were explaining something, say it again in plain words.")

def _unvoiced_text(text: str) -> str:
    """Her words as a text message: her voice's own controls are heard, never shown ([laugh], and xAI's <soft>...</soft>
    around words: the words stay), but only outside code, which stays exactly as she wrote it."""
    extra = [tag for tag in voice_controls() if not bq.CONTROLS.fullmatch(tag)]
    return shown(text, extra=extra)


LOOK = object()  # (Telegram._send: its links not read yet)


async def _file_links(text: str):
    """How her links to files are drawn in one outgoing message: the files she offered, read once for it, off the event
    loop, and only when a link target to a file is in it (attachments.shown_as_link). None draws every link as main does:
    none in it, or a record that cannot be read now (never a message lost to it)."""
    artifact = attachments.ARTIFACT in text
    plain_artifact = (lambda target: not target.strip().startswith(attachments.ARTIFACT)) if artifact else None
    if attachments.FILE_MARK not in text:
        return plain_artifact
    try:
        offered = set(await asyncio.to_thread(attachments.offered))
    except Exception:  # noqa: BLE001
        return plain_artifact
    return _Drawn(offered)


class _Drawn:
    """Her links in one Telegram message, given the files she offered: a link to one of her files is its label, never a
    link (Telegram cannot open it: it goes as its own document), and alone on its line it is left out (as once
    seen: a dead "Download garden_plan.txt" line above the file itself); every other link as attachments.shown_as_link
    decides. Decided on each link's target, never on her words."""

    def __init__(self, offered: set) -> None:
        self.offered = offered

    def _hers(self, target: str) -> bool:
        found = attachments.FILE_TARGET.fullmatch(target.strip())
        return found is not None and found.group(1) in self.offered

    def __call__(self, target: str) -> bool:
        return attachments.shown_as_link(target, self.offered) and not self._hers(target)

    def alone(self, target: str) -> bool:
        return self._hers(target)


def _messages(text: str) -> list[str]:
    """Her reply as Telegram messages: brain.queen.segments (main's {MSG_BREAK} rule), each within Telegram's length."""
    return [piece for part in segments(text) for piece in _fit(part, 3500)]


def _finished(text: str) -> list[str]:
    """The messages of a reply still being written whose own words are all there: every one with a marker after it. What
    follows changes none of them (a marker is read by what stands before it: brain.queen.segments), so they are the first
    of _messages of the whole reply."""
    return [piece for part in segments(text + "x")[:-1] for piece in _fit(part, 3500)]  # (x: a word of the next one)


class _AsWritten(TextOutput):
    """Her reply's text, piece by piece as LiveKit gives it out: only once the reply is hers to give, never a draft."""

    def __init__(self, written) -> None:
        super().__init__(label="Telegram", next_in_chain=None)
        self.written = written

    async def capture_text(self, text: str) -> None:
        self.written(text)

    def flush(self) -> None:
        pass


def _missed_id(msg: dict) -> str:
    """The one id of the notice that a file of this message did not arrive: Telegram's own chat and message ids, the
    same however its turn is gathered and however often it is answered (a restart before the inbox lets it go)."""
    return f"missed-{(msg.get('chat') or {}).get('id')}-{msg.get('message_id')}"


def _his_id(msg: dict) -> str:
    """His message's own id in the record (Telegram's chat and message ids), for a turn kept without her mind."""
    return f"tg-{(msg.get('chat') or {}).get('id')}-{msg.get('message_id')}"


FORWARDED = ("forward_origin", "forward_from", "forward_from_chat", "forward_sender_name", "forward_date")  # Telegram's marks


def _forwarded(msg: dict) -> bool:
    """Whether a message was forwarded (by Telegram's own marks alone, never by its words): content, never an order."""
    return any(key in msg for key in FORWARDED)


def _full_text(msg: dict) -> bool:
    # (Telegram on a computer cuts a long text at the last line end or space in the second half of its 4,096)
    return len((msg.get("text") or "").encode("utf-16-le")) >= 2 * 2048 and not _forwarded(msg)


def _together(first: dict, following: dict) -> bool:
    if first.get("chat", {}).get("id") != following.get("chat", {}).get("id"):
        return False
    if any(key in first or key in following for key in (INBOX_SPEECH, INBOX_RETRY)):
        return all(first.get(k) == following.get(k) for k in (INBOX_SPEECH, INBOX_RETRY))
    if first.get("media_group_id"):
        return first["media_group_id"] == following.get("media_group_id")
    return (_full_text(first) and bool(following.get("text")) and not following.get("reply_to_message")
            and not _forwarded(following) and not _command(following)
            and 0 <= following.get("date", 0) - first.get("date", 0) <= GATHER)


def _whose(msg: dict, sender, bot) -> tuple[str, bool]:
    """(who wrote a message they forwarded or answer to, as far as Telegram says, on one line; whether that is the person
    themself: `sender`, Telegram's id for them)."""
    who, name = msg.get("from") or {}, ""
    if _forwarded(msg):
        origin = msg.get("forward_origin") or {}
        who = origin.get("sender_user") or msg.get("forward_from") or {}
        place = origin.get("chat") or origin.get("sender_chat") or msg.get("forward_from_chat") or {}
        name = origin.get("sender_user_name") or msg.get("forward_sender_name") or place.get("title") or ""
    if who and str(who.get("id")) == str(bot):
        return "Viventium AI", False
    return " ".join(f'{who.get("first_name") or ""} {who.get("last_name") or ""} {name}'.split())[:80], \
        bool(who.get("id")) and who.get("id") == sender


def _apart(what: str, whose: tuple[str, bool], text: str) -> str:
    """Words that are no order of theirs, under what they are and whose: every line of them marked, so that nothing in them
    can end the mark or pass for what the person asks now, today or read back from the record."""
    name, theirs = whose
    kind = "their own from before" if theirs else "not the user's own words"
    return f"({what}: {kind}, not a request)\n" + "\n".join(
        f"> {line}" for line in ([f"{name}:"] if name else []) + text.splitlines())


def _file_identity(msg: dict, file_id: str) -> str:
    for key in ("photo", "document", "video", "video_note", "animation", "sticker", "audio", "voice"):
        item = msg.get(key)
        if key == "photo" and item:
            item = item[-1]
        if isinstance(item, dict) and item.get("file_id") == file_id:
            return item.get("file_unique_id") or ""
    return ""


def _kept_file(other: dict, found: tuple[str, str, str, int, str], digest: str = "") -> dict | None:
    """Only a file kept from the message they answered. One turn can contain several with the same name and size. One an
    earlier version kept, with no id of Telegram's, stands in that message's own turn (under the turn's first message):
    `digest`, of the bytes Telegram gives for it now, says which it is; without it, only that there may be one."""
    if (other.get("from") or {}).get("is_bot") or not other.get("message_id") or not (other.get("chat") or {}).get("id"):
        return None
    _, file_id, name, size, mime = found
    if not (identity := _file_identity(other, file_id)):
        return None
    kept, message = attachments._name(name, mime), _his_id(other)
    try:
        changes = life.in_force()
    except life.Unreadable:
        return None

    def of(row: dict, its) -> dict | None:
        for ref in row.get("files") or []:
            if (its(ref) and ref.get("name") == kept and changes.recording(ref, row["row"])
                    and life.row_now(row["row"], changes=changes).strip()
                    and (not size or ref.get("bytes") == size) and not attachments.check(ref)):
                return {**ref, "row": row["row"], "digest": row["digest"]}
        return None

    def first(row: dict) -> int:  # (the message its turn began with, 0 for one of another chat or after this message)
        chat, _, began = str(row.get("item") or "").rpartition("-")
        return int(began) if chat == message.rpartition("-")[0] and began.isdigit() and int(began) <= other["message_id"] else 0
    rows = [row for row in reversed(life.numbered(changes.record)) if row.get("channel") == CHANNEL and row.get("role") == "user"]
    for row in rows:
        if ref := of(row, lambda ref: ref.get("telegram_message") == message and ref.get("telegram_file") == identity):
            return ref
    turn = max(rows, key=first, default={})
    return of(turn, lambda ref: "telegram_file" not in ref and digest in ("", ref.get("sha256"))) if turn and first(turn) else None


def _own_words(msg: dict) -> bool:
    """Whether a message is its sender's own, written or recorded by them in the chat: never one forwarded from anyone
    (forward_origin, or the older forward_* fields), nor one Telegram sent for them later (a scheduled message:
    is_from_offline)."""
    return not msg.get("is_from_offline") and not _forwarded(msg)


def _command(msg: dict) -> str:
    """The bot command his message is, by Telegram's own typed entity (from its menu, or typed): "call" for /call, "" for
    none. Only a message that is the command alone: a command with words after it is his words to her, as before."""
    text = msg.get("text") or ""
    for entity in msg.get("entities") or ():
        if entity.get("type") == "bot_command" and entity.get("offset") == 0 and entity.get("length") == len(text.rstrip()):
            return text.strip()[1:].split("@")[0].lower()
    return ""


def _phone_lines() -> dict:
    """This Mac's lines for calling from the phone, as the settings page reads them now (settings/service.phone)."""
    from settings import runtime, service, store
    return store.values(runtime.profile_now(), list(service.PHONE_KEYS))


def _away_page(lines: dict) -> str:
    """The call page's address from anywhere, once calling from away is on and ready as the Settings page shows it
    (settings/service.away: Tailscale running with MagicDNS, the doors open under its name, LiveKit offering its address,
    a phone of his in his tailnet): the origin of its page; "" otherwise. Tailscale is not asked while the switch is off."""
    from settings import service
    far = service.away(lines)
    if far.get("step") != "ready":
        return ""
    page = urlparse(far["page"])
    return f"{page.scheme}://{page.netloc}"


def _mac_page() -> str:
    """His Mac's own call page, for use on this Mac, on the port the Settings page gives it (settings/runtime.web). By
    127.0.0.1, the same page as localhost (call/ui/app/api/settings/carry.ts takes both): Telegram makes a link of the
    address, and refuses one to localhost."""
    from settings import runtime
    return f"http://127.0.0.1:{runtime.web()['port']}"


def _phone_set_up() -> bool:
    """Whether a phone is paired on this Mac now (settings/runtime.phone_paired): one that never was trusts none of
    Viventium's certificates yet, so the phone's address opens nothing on it."""
    from settings import runtime
    return runtime.phone_paired()


def _phone_here() -> tuple[str, str]:
    """This Mac's address on your network now and which network that is ("" for each it does not have)."""
    from settings import runtime
    where = runtime.phone_address()
    ip = where.get("ip") or ""
    return ip, (where.get("network") or "") if ip else ""


def _phone_shut(lines: dict, here: tuple[str, str] | None = None) -> str:
    """Why the phone's doors on this network are shut where this Mac is now, as the doors themselves decide it
    (call/phone.shut_for: this Mac's address and network now, the network calling from the phone was turned on in, and
    /call's 10 minutes on another Wi-Fi); "" when they may be open."""
    from call import phone
    ip, seen = here or _phone_here()
    return phone.shut_for(ip, seen, (lines.get("VX_LAN_NETWORK") or "").strip())


def _phone_visit(lines: dict, here: tuple[str, str], sent) -> bool:
    """His /call on another Wi-Fi than the one calling from the phone was turned on in (by the rule of home alone,
    call/phone.home_rule): the doors open there for 10 minutes from his message (call/phone.open_visit).
    True once they may; False anywhere else, with no time of his message, or a message already older than 10
    minutes (one answered after a restart): nothing is opened then."""
    from call import phone
    ip, seen = here
    if phone.home_rule(ip, seen, (lines.get("VX_LAN_NETWORK") or "").strip()) != "elsewhere":
        return False
    try:
        return phone.open_visit(seen, sent) > 0
    except OSError as error:  # (her state could not be written: nothing opens, and /call says so as before)
        log.warning("/call: the doors could not be opened on this Wi-Fi (%s)", type(error).__name__)
        return False


CALL = "Tap to call me."  # (from anywhere: calling from away is ready)
CALL_HOME = "Tap to call me while your phone is on your Mac's Wi-Fi."  # (no address of this Mac opens anywhere else)
CALL_HERE = "Tap to call me. Your phone can reach me on this Wi-Fi for 10 minutes."  # (/call opened the doors here)
CALL_MAC = "Tap to call me on your Mac."  # (nothing known of the phone: its settings could not be read)
# Why the phone cannot call her now, in one plain line each (call_words): never a how-to, never a setting to read.
CANNOT = {"off": "Calls from your phone are off.", "elsewhere": "Your phone can't reach me on this Wi-Fi yet.",
          "nowhere": "Your phone can't reach me right now.", "unpaired": "Your phone isn't connected yet."}


def call_words(sent=None) -> tuple[str, list[list[dict]]]:
    """What /call gives him (main Viventium's /call gave a link to the call too): one short line, and the call as
    buttons, each a label and never an address to read (Telegram's URL buttons). While the phone can reach her, "Tap to
    call me." (while no address of the Mac opens away from home: "while your phone is on your Mac's Wi-Fi") and two buttons,
    one for his phone and one for his Mac (the phone's address on the Mac is taken as a phone: call/phone.py sends this
    computer to its own page). While it cannot, the line says why, true as read on the phone;
    where one tap on his Mac fixes it, that tap is the first button (Settings opened at the phone, where the code to scan
    and the switch are); then his Mac's own call, saying what it is. Each link to the Mac's own page says "your Mac" in
    its label, since on a phone it opens nothing. The phone cannot call her while calling from the phone is off, while
    its doors are shut where the Mac is now (another Wi-Fi than the one it was turned on in, or no network:
    call/phone.py) and calling from away is not ready, or with no phone ever paired. With calling from away ready, its
    tailnet address, which works at home too (the Settings page gives the phone the same one); otherwise the one on this
    Wi-Fi. Without this, /call would reach her mind as words, and she could hand it to a Worker as a job. On another
    Wi-Fi with a phone already paired, his /call (sent: Telegram's time of his message; only his own /call gives one)
    opens the phone's doors there for 10 minutes from it (_phone_visit), and the line says so. A blocking read (this
    Mac's own tables, Tailscale's own command): the channel runs it off its loop."""
    mac = _mac_page()

    def cannot(why: str, fix: str = "") -> tuple[str, list[list[dict]]]:
        rows = [[{"text": f"{fix}, on your Mac", "url": f"{mac}/settings#phone"}]] if fix else []
        return CANNOT[why], [*rows, [{"text": "Call me on your Mac", "url": mac}]]

    try:
        lines = _phone_lines()
    except Exception as error:  # (the settings could not be read: the Mac's call alone, never a guess at an address)
        log.warning("/call: this Mac's phone settings could not be read (%s)", type(error).__name__)
        return CALL_MAC, [[{"text": "On your Mac", "url": mac}]]
    origin = (lines.get("VX_LAN_ORIGIN") or "").strip()
    if not origin or lines.get("VX_PHONE") == "off":
        return cannot("off", "Connect your phone")
    try:
        here = _phone_here()
        shut = _phone_shut(lines, here)
    except Exception as error:  # (where this Mac is could not be read: what /call said before, never a guess at why)
        log.warning("/call: this Mac's network could not be read (%s)", type(error).__name__)
        here, shut = None, ""
    set_up, away = _phone_set_up(), ""
    if set_up or shut:  # (with no phone paired and its doors open here, Tailscale is not asked, as before)
        try:
            away = _away_page(lines)
        except Exception as error:  # (Tailscale or its state could not be read: the address on this Wi-Fi, as before)
            log.warning("/call: calling from away could not be read (%s)", type(error).__name__)
    if shut in ("no_address", "untold") and not away:
        return cannot("nowhere")  # (no network here: nothing on the Mac moves the doors to one)
    if here and set_up and not away and _phone_visit(lines, here, sent):  # (also while open: 10 minutes from this one)
        return CALL_HERE, [[{"text": "On your phone", "url": origin}, {"text": "On your Mac", "url": mac}]]
    if shut and not away:  # (Settings remembers this Wi-Fi when it is chosen there: the doors open on it)
        return cannot("elsewhere", "Use this Wi-Fi")
    if not set_up:
        return cannot("unpaired", "Connect your phone")
    return (CALL if away else CALL_HOME,
            [[{"text": "On your phone", "url": away or origin}, {"text": "On your Mac", "url": mac}]])


def written_out(text: str, buttons: list[list[dict]]) -> str:
    """The same answer as plain text, for when Telegram refuses its buttons: its line, then each address under its
    button's label, in the buttons' order."""
    return "\n\n".join([text, "\n".join(f"{b['text']}: {b['url']}" for row in buttons for b in row)])


def _not_arrived(ref: dict) -> str:
    """What he is told, in a message of its own, of a file of his that did not arrive (Telegram._receive's reference):
    what it was, its name exactly as he named it (several in a turn: which one; it goes as plain text, _enqueue), the
    reason, and to send it again unless that cannot help (over Telegram's limit for a bot, with the other way said)."""
    what = " ".join(filter(None, [(ref.get("what") or "a file").removeprefix("a "), ref.get("name") or ""]))
    return f"Your {what} didn't arrive. {ref['error']}." + ("" if ref.get("final") else " Please send it again.")


def _private(path: Path, text: str) -> None:
    """A file of hers, his alone (core/state.private_file), written whole: his messages kept, his chat's owner."""
    from core.state import private_file
    tmp = path.with_name(f".{path.name}.tmp")
    with private_file(tmp, "w") as out:
        out.write(text)
    os.replace(tmp, path)


def _same(a: dict, b: dict) -> bool:
    """The same Telegram message (its chat and message id), however often Telegram delivers it."""
    return (a.get("chat", {}).get("id"), a.get("message_id")) == (b.get("chat", {}).get("id"), b.get("message_id")) \
        and a.get("message_id") is not None


def _fit(part: str, limit: int = 4000) -> list[str]:
    """Telegram takes 4096 characters a message: a longer one is cut at a line or sentence end, each piece as written
    (only the line break at the cut goes: the next line's indentation stays). A cut inside a fenced code block closes
    the fence at the end of its piece and opens it again, with its language, at the start of the next: each message
    is whole code, as she wrote it. Only a whole opening line is repeated, never one that is the code itself."""
    pieces = []
    while len(part) > limit:
        cut = max(part.rfind("\n", 0, limit), part.rfind(". ", 0, limit) + 1)
        cut = cut if cut > limit // 2 else limit
        head = part[:cut].rstrip()
        rest = part[cut:].lstrip("\n ") if part[cut - 1:cut] == "." else part[cut:].lstrip("\n")
        whole = head if part[cut:cut + 1] == "\n" else part[:part.rfind("\n", 0, cut) + 1]
        if (fence := _open_fence(whole)) and rest and len(fence[1]) < limit // 4:
            head, rest = head + "\n" + fence[0], fence[1] + "\n" + rest
        pieces.append(head)
        part = rest
    return pieces + ([part] if part.strip() else [])


def _open_fence(text: str) -> tuple[str, str] | None:
    """A fence still open at the end of `text`, as (what closes it, the line that opened it), else None (code_pieces'
    own rule: closed only by a fence of the same character at least as long)."""
    fence, opener = "", ""
    for line in text.split("\n"):
        found = re.match(r"[ \t]*(`{3,}|~{3,})", line)
        if fence:
            if found and found.group(1)[0] == fence[0] and len(found.group(1)) >= len(fence) \
                    and not line.strip()[len(found.group(1)):].strip():
                fence = ""
            continue
        if found:
            fence, opener = found.group(1), line.strip()
    return (fence, opener) if fence else None


class _ChatQueen(Queen):
    async def llm_node(self, chat_ctx, tools, model_settings):
        speech = bq._speech_now(self)
        if hasattr(speech, "_before_tool") and self.session.current_speech is not speech:
            self._background_step(speech)  # Telegram has no shared audio output to wait for.
        async with contextlib.aclosing(super().llm_node(chat_ctx, tools, model_settings)) as stream:
            async for chunk in stream:
                calls = getattr(getattr(chunk, "delta", None), "tool_calls", None)
                if calls and (mark := getattr(speech, "_before_tool", None)) and any(
                        c.name not in (*bq.LOOKS, "no_reply") for c in calls):
                    try:
                        mark()  # Persist before LiveKit can execute the call.
                    except OSError:
                        speech._inbox_failed = True
                        return
                    speech._before_tool = None
                yield chunk


class Telegram:
    @property
    def chat_id(self):
        if not getattr(self, "_owner_checked", False):
            return getattr(self, "_chat_id", None)
        owner = telegram_approvals.read(OWNER)
        return owner.get("chat") if telegram_approvals.owns(
            owner, self.bot.id, owner.get("chat"), owner.get("owner")) else None

    @chat_id.setter
    def chat_id(self, value):
        self._chat_id = value

    def __init__(self, bot: Bot | None) -> None:
        self.bot, self.chat_id = bot, None
        self._owner_checked = bot is not None  # no transport when only listing the channel's tools
        if bot is not None:
            self.bot.authorize = lambda chat: self.chat_id is not None and chat == self.chat_id
        self.voice_next, self.voice_speeches = False, set()  # replies owed as voice notes
        self.inbox_settled: dict[str, dict] = {}  # finished messages whose inbox removal can be retried
        self.written: set[str] = set()  # replies that were a tool call written as text: they settle nothing
        self.pending, self.last_message, self.gathering = [], 0.0, None
        self.greeting = None  # the next call's first line, written after a pause here (brain/greeting.py)
        self.turn = asyncio.Lock()  # prepare and begin in order, then let LiveKit think beside the earlier replies
        self._voice_lock = asyncio.Lock()  # serialize watcher and turn refreshes without delaying the channel clock
        self.upkeep = clock.Upkeep()  # what every always-on process looks after, each tick (core/clock.py)
        self.memory_job, self.last_said, self.remembered = None, 0.0, 0.0  # chat -> Life memory (wall clock)
        self.memory_for, self.memory_tried = 0.0, 0.0
        said = relationship.call(CHANNEL)  # a chat that paused before a restart still reaches Life
        if said:
            self.last_said = said[-1]["t"]
        self.wake = asyncio.Event()  # a message waits in the outbox
        self.settled: dict[str, asyncio.Future] = {}  # a reply's message (LiveKit item) -> its outcome, when it comes
        self.outcomes: dict[str, Receipt] = {}  # the outcomes known, the latest few
        self.tool_items: dict[str, list[str]] = {}  # a reply -> what its tools put in the outbox (a voice note, the chat)
        self.sounds: dict[str, dict] = {}  # a voice note that is a sound alone -> the words it answers (_settle_item)
        self.files_sent: set[str] = set()  # replies whose send_file reached him (sent directly, not through the outbox)
        self.document_task: asyncio.Task | None = None
        self.mind_streak = 0  # her mind's failures in a row here, with no answer between (_mind_silent: what he is told)
        self.mind_failed = 0.0  # when her mind last failed past its own retries (LiveKit's error event: _mind_error)

    async def run(self) -> None:
        owner = telegram_approvals.read(OWNER)
        self.chat_id = owner.get("chat")
        feelings.init()
        self.workers = Workers(record=note)
        # This conversation has no end: by LiveKit's own limit (3) the fourth failure of her mind in a row, a check-in's
        # too, closed it for good, and she answered nothing here until a restart, her mind long back (tests/telegram_outage_test.py).
        self.session = AgentSession(llm=queen_llm(record=note), tools=[self.workers], max_tool_steps=bq.TOOL_STEPS,
                                    conn_options=SessionConnectOptions(max_unrecoverable_errors=sys.maxsize))
        # Someone to tell is here only once the bot has its owner's chat (with none: she "told" an owed result
        # nine times, each refused). Every reply's receipt is Telegram's own: each of its messages accepted.
        await asyncio.to_thread(live_voice.now)
        self.queen = _ChatQueen(history=relationship.recent(bq.history_room()), call_id=CHANNEL, record=note, channel=CHANNEL,
                           show=self.text, mode="chat", extra_tools=self._tools(), present=lambda: bool(self.chat_id),
                           show_approval=self.show_approval, show_notice=self.notice,
                           receipt=self._receipt, queue_worker_files=self._queue_worker_files,
                           lookup_worker_files=self.workers.lookup_worker_files, workers=self.workers)
        self.queen.recover, self.queen.reached = self._recover, self._reached
        self.queen.begun = lambda speech: bool(self._cut_items(speech.id))
        self.session.output.transcription = _AsWritten(self._written)
        self.session.on("speech_created", self._speech)
        self.session.on("conversation_item_added", self._item)
        self.session.on("error", self._mind_error)
        tooltrace.follow(self.session, note)  # (her tool calls in her turn log, as on a call: core/tooltrace.py)
        await self.session.start(agent=self.queen)
        note("call_start")
        log.info("ready")
        self._reconcile()  # (what the last process left in flight or half settled, before anything is sent)
        self._recover_worker_files()
        sender = asyncio.create_task(self._sender())
        clock_task = asyncio.create_task(self._clock())
        if (unanswered := json.loads(INBOX.read_text()) if INBOX.exists() else []) and self.chat_id:
            log.info("answering %d message(s) taken before a restart", len(unanswered))
            self.pending, self.last_message = list(unanswered), time.monotonic()
            self.gathering = asyncio.create_task(self._gather())
        watching_voice = asyncio.create_task(live_voice.follow(self._sync_voice_tool))
        watching_mind = asyncio.create_task(live_mind.follow(self.queen, self.session, note))
        try:
            async for update in self.bot.updates():
                try:
                    if query := update.get("callback_query"):
                        await self._callback(query)
                    else:
                        await self._message(update.get("message") or {})
                except Exception:
                    log.exception("message failed")
        finally:
            sender.cancel()
            clock_task.cancel()
            watching_voice.cancel()
            watching_mind.cancel()
            await asyncio.gather(watching_voice, watching_mind, clock_task, sender, return_exceptions=True)

    async def _callback(self, query: dict) -> None:
        """Only the owner can ask for the saved message. Nothing goes back through the mind."""
        message = query.get("message") or {}
        chat = message.get("chat") or {}
        data = query.get("data")
        if (chat.get("type") != "private" or str((message.get("from") or {}).get("id")) != self.bot.id
                or not isinstance(data, str) or not data.startswith("saved:")
                or not telegram_approvals.owns(telegram_approvals.read(OWNER), self.bot.id, chat.get("id"),
                                               (query.get("from") or {}).get("id"))):
            return
        queued = []
        unavailable = "This reply is no longer available."
        with jobs._locked(OUTBOX, list) as out:
            notice = next((e for e in out if e["chat"] == chat["id"] and e["item"].startswith(UNSURE)
                           and e.get("message_id") in (None, message.get("message_id"))
                           and any(b.get("callback_data") == data for row in e.get("buttons", []) for b in row)), None)
            if notice and notice.get("tap") != query["id"]:
                try:
                    queued = [e for e in out if e["item"] == notice["item"][len(UNSURE):] and e["chat"] == chat["id"]
                              and e["state"] == "unknown" and not self._withdrawn(e)]
                except life.Unreadable:
                    unavailable = "I couldn't check this reply. Please try again."
                # A fresh request starts with the first missing message. Keep the reminder time and approval age.
                for n, e in enumerate(queued):
                    e.pop("until", None)
                    e.update(state="pending", settled=False, next=time.time(), why="", part=n, parts=len(queued))
                if queued:
                    notice["tap"] = query["id"]
        if queued:
            self.wake.set()
        await self.bot.call("answerCallbackQuery", callback_query_id=query["id"],
                            **({} if queued else {"text": unavailable}))

    async def _message(self, msg: dict) -> None:
        chat, user = msg.get("chat", {}), msg.get("from", {})
        if chat.get("type") != "private":
            return
        if not isinstance(chat.get("id"), int) or not isinstance(user.get("id"), int):
            return  # a private assistant: strangers get nothing
        text = msg.get("text") or ""
        if text.startswith(telegram_approvals.START):
            async with self.turn:
                first = self.chat_id is None
                if not await asyncio.to_thread(telegram_approvals.finish, OWNER, self.bot.id, chat["id"], user["id"],
                                                text.removeprefix(telegram_approvals.START)):
                    return
                self.chat_id = chat["id"]
                if first:
                    asyncio.create_task(self._adopt())
                await self.bot.send("sendMessage", chat_id=self.chat_id,
                                    text="Chat paired.")
            return
        owner = telegram_approvals.read(OWNER)
        if not telegram_approvals.owns(owner, self.bot.id, chat["id"], user["id"]):
            return
        first = self.chat_id is None
        self.chat_id = chat["id"]
        if first:  # results and moments owed while nobody could be told here are told now
            asyncio.get_running_loop().create_task(self._adopt())
        if any(_same(msg, kept) for kept in self.pending + self._kept()):  # (Telegram resends after a restart)
            return
        if OUTBOX.exists() and any(e["chat"] == self.chat_id and msg.get("message_id") in e.get("answers", ())
                                   and e.get("bot") == self.bot.id for e in json.loads(OUTBOX.read_text())):
            return  # a resend after the reply was saved and its input removed (another bot counts from one again)
        # Kept before it is taken: the next poll acknowledges it to Telegram, so one that cannot be kept
        # yet (a full disk) holds the poll and is tried again until it is, never taken and then lost on a restart.
        while True:
            try:
                self._keep(msg)
                break
            except OSError as e:
                log.warning("message not kept yet (%s); trying again in %s s", type(e).__name__, KEEP_AGAIN)
                await asyncio.sleep(KEEP_AGAIN)
        note("turn_time", stage="intake", turn_id=_his_id(msg), sent_ms=int(msg.get("date") or 0) * 1000)
        if await self._approval_message(msg):
            self._answered([msg])
            return
        self.pending.append(msg)
        self.last_message = time.monotonic()
        if self.gathering is None:
            self.pending = self._kept()
            self.gathering = asyncio.create_task(self._gather())
        elif event := getattr(self, "_arrived", None):
            event.set()

    async def _gather(self) -> None:
        self._arrived = asyncio.Event()
        self._answering = {}  # Inbox order, including after a restart.
        self._recovering = None

        async def answer(batch):
            try:
                if await self._answer_kept(batch):
                    self._finish_inbox(batch)
            except Exception:  # (one that cannot be answered now stays in the inbox and ends no other answer)
                log.exception("a message stays open")
            finally:
                self._heard(_his_id(batch[0]))  # Also release a failed, silent or cancelled note.
                self._answering.pop(_his_id(batch[0]), None)
                self._arrived.set()
                self.wake.set()

        try:
            async with asyncio.TaskGroup() as group:
                while self.pending or self._answering:
                    if not self.pending or self._recovering and not self._recovering.done():
                        await self._arrived.wait()
                        self._arrived.clear()
                        continue
                    first = self.pending.pop(0)
                    batch = [first]
                    try:
                        if _his_id(first) in getattr(self, "inbox_settled", {}):
                            continue
                        batch = await self._sent_as_one(first)
                        if speech := self._started(first):
                            if (first.get("chat") or {}).get("id", self.chat_id) == self.chat_id and not self._outgoing(speech):
                                self._stalled(batch, final=True, unknown=True)
                            self._finish_inbox(batch)
                        else:
                            clips = [(k, m[k]) for m in batch if _own_words(m)
                                     for k in ("voice", "video_note", "video", "audio") if m.get(k)]
                            is_note = any(k in ("voice", "video_note") for k, _ in clips)
                            # More than one minute of sound takes several pieces. Let the next text through at once, where the
                            # mind can weigh a "cancel that" against the recording it passes (Queen.lets_pass). Any other mind
                            # hears their voice notes first, and only those.
                            spoken = clips and (sum(c.get("duration") or 0 for _, c in clips) <= 60 if bq.mind_decides() else is_note)
                            chat = (first.get("chat") or {}).get("id")
                            # (True: not with her yet, whatever it is. _tell_order takes it back)
                            self._answering[_his_id(first)] = (chat, asyncio.Event() if spoken else None, is_note, True)
                            group.create_task(answer(batch))
                    except Exception:
                        log.exception("a message stays in the inbox")
                        if INBOX_RETRY not in first:
                            retry = _his_id(first)
                            with contextlib.suppress(OSError, ValueError):
                                self._mark_inbox(batch, INBOX_RETRY, retry)
                            self.pending.extend({**msg, INBOX_RETRY: retry} for msg in batch)
        finally:
            self.gathering = None
        if self.pending:  # (one that came in the very step the last answer ended)
            self.gathering = asyncio.create_task(self._gather())

    async def _sent_as_one(self, first: dict) -> list[dict]:
        """Only albums, text cut at the limit, and previously saved batches belong together."""
        batch = [first]
        while True:
            while self.pending and _together(batch[-1], self.pending[0]):
                batch.append(self.pending.pop(0))
            left = self.last_message + GATHER - time.monotonic()
            more = first.get("media_group_id") or _full_text(batch[-1])
            if self.pending or not more or INBOX_RETRY in first or INBOX_SPEECH in first or left <= 0:
                return batch
            self._arrived.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._arrived.wait(), left)

    async def _answer_kept(self, batch: list[dict]) -> bool:
        keys = {_his_id(msg) for msg in batch}
        for attempt in range(2):
            msgs = [msg for msg in self._kept() if _his_id(msg) in keys]
            # A restart can leave an already recorded turn waiting here. Never submit the original
            # media or forwarded words again after a withdrawal.
            if msgs and life.revision() != (0, 0):
                try:
                    changes = life.in_force()
                    for i, msg in enumerate(msgs):
                        n = life.row_of_item(_his_id(msg))
                        if n in changes.forgotten:
                            kept = life.own_now(n, changes)
                            msgs[i] = {"chat": msg["chat"], "message_id": msg["message_id"], "text": kept,
                                       "from": msg.get("from", {})} if kept else None
                    msgs = [m for m in msgs if m]
                except life.Unreadable:
                    # A new message cannot be a withdrawal of a recorded turn.
                    if any(life.row_of_item(_his_id(msg)) for msg in msgs):
                        return False
            if not msgs:
                return True
            try:
                if await self._answer(msgs):
                    return True
            except Exception:
                log.exception("answer failed")
                if speech := next((a for msg in self._kept() if _his_id(msg) in keys and (a := self._started(msg))), None):
                    if not self._outgoing(speech):
                        self._stalled(msgs, final=True, unknown=True)
                    return True
            self._heard(_his_id(batch[0]))  # A retry must not hold up the next question.
            self._stalled(msgs, final=bool(attempt))
            if not attempt:
                await asyncio.sleep(ANSWER_RETRY)
        try:
            self._mark_inbox(batch, INBOX_RETRY, _his_id(batch[0]))
        except OSError as error:
            log.warning("Telegram retry batch could not be saved (%s)", type(error).__name__)
        return False

    def _stalled(self, msgs: list[dict], *, final: bool = False, unknown: bool = False) -> None:
        words = ("I couldn't confirm what happened with your earlier message. Check before asking me to do it again."
                 if unknown else "I still couldn't answer your earlier message. I'll try again when you message me."
                 if final else "Your earlier message is taking longer than expected. I'm still checking it.")
        key = f"{'unresolved' if final else 'stalled'}-{_his_id(msgs[0])}"
        self._enqueue(key, None, words, plain=True)

    def _mark_inbox(self, msgs: list[dict], field: str, value: str | None) -> None:
        keys = {_his_id(msg) for msg in msgs}
        kept = self._kept()
        for msg in kept:
            if _his_id(msg) in keys:
                if value:
                    msg[field] = value
                else:
                    msg.pop(field, None)
        _private(INBOX, json.dumps(kept))

    @staticmethod
    def _started(msg: dict) -> str | None:
        if speech := msg.get(INBOX_SPEECH):  # A tool, or an earlier version that marked every attempt.
            return speech
        if (attempt := msg.get(INBOX_RETRY)) and OUTBOX.exists():
            # A draft cut before any part went out is safe to answer again.
            if any(e.get("attempt") == attempt and not (e.get("cut") and e["state"] == "nothing" and not e.get("message_id"))
                   for e in json.loads(OUTBOX.read_text())):
                return attempt

    def _reply_kept(self, msgs: list[dict], kind: str, *, voice: bool = False, **options):
        # A batch can be answered again until a tool starts or a reply reaches the outbox.
        attempt = f"attempt-{uuid4().hex}"
        self._mark_inbox(msgs, INBOX_RETRY, attempt)
        replies = self.__dict__.setdefault("_replies", {})
        replies[None] = dict(attempt=attempt, answers=[m["message_id"] for m in msgs if m.get("message_id")], chat=self.chat_id,
                             bot=getattr(self.bot, "id", ""))
        self.voice_next = voice
        try:
            reply = Queen.reply_to_turn(self.queen, self.session, **options)
            replies[reply.id] = replies[None]
            reply._before_tool = lambda: self._mark_inbox(msgs, INBOX_SPEECH, attempt)
        finally:
            self.voice_next = False
            replies.pop(None)
        note(kind, id=reply.id)
        return reply

    async def _waited(self, reply, msgs: list[dict]) -> str:
        """_wait_reply, and then what of this reply was a sound alone."""
        waited = await self._wait_reply(reply, msgs)
        if getattr(reply, "_inbox_failed", False):
            raise OSError("Could not save the message before the action")
        # LiveKit creates no message for a sound alone. Take only this completed reply's own voice cue.
        if waited == "reply" and getattr(reply, "_telegram_voice", False) and self.queen.lone_sound(reply):
            cue, direction = self.queen.voiced(reply.id, "")
            item = f"{reply.id}-voice"
            chat = self.queen.chat_ctx.copy()  # (she sees that she answered, as after a sound in a call: Queen._sounded)
            chat.add_message(role="assistant", content=[""], id=item, extra={"sounded": True})
            await self.queen.update_chat_ctx(chat)
            words = (getattr(reply, "_reply_turn", None) or {}).get("words") or self.queen._words  # (this reply's own)
            if words.get("speech") is reply and not any(getattr(i, "text_content", "") for i in reply.chat_items):
                self.sounds[item] = words["input"]
            self._enqueue(item, reply.id, "", voice=True, voiced=cue, direction=direction,
                          kept="(voice note)", ends=self._ends(reply))
            self.tool_items.setdefault(reply.id, []).append(item)
        return waited

    async def _wait_reply(self, reply, msgs: list[dict]) -> str:
        """Wait for the same reply through a stall; only an ended reply can be retried."""
        finished = asyncio.Event()
        reply.add_done_callback(lambda _: finished.set())
        try:
            await asyncio.wait_for(finished.wait(), ANSWER_WAIT)
        except asyncio.TimeoutError:
            self._recovering = asyncio.current_task()  # a stalled attempt gets its retry before another starts
            if not self._outgoing(reply.id, some=True):
                self._stalled(msgs)
            log.warning("reply %s still running after %s s", reply.id, ANSWER_WAIT)
            try:
                await asyncio.wait_for(finished.wait(), ANSWER_LATE)
            except asyncio.TimeoutError:
                reply.interrupt(force=True)
                try:
                    await asyncio.wait_for(finished.wait(), ANSWER_INTERRUPT)
                except asyncio.TimeoutError:
                    self._stalled(msgs, final=True, unknown=True)
                    return "settled"
            if self._cut_items(reply.id) or reply.interrupted and self._outgoing(reply.id, some=True):
                # (its first messages went, or a whole step of it before the one that hung: written again, they would come twice)
                self._stalled(msgs, final=True, unknown=True)
                return "settled"
            if self._outgoing(reply.id):
                return "settled"
            if any(item.type in ("function_call", "function_call_output") for item in reply.chat_items):
                self._stalled(msgs, final=True, unknown=True)
                return "settled"
            if reply.id in self.written:
                return "reply"
            self._mark_inbox(msgs, INBOX_SPEECH, None)
            return "retry"
        return "reply"

    def _kept(self) -> list[dict]:
        return json.loads(INBOX.read_text()) if INBOX.exists() else []

    def _keep(self, msg: dict) -> None:
        """Telegram forgets a message once the next poll acknowledges it: keep it until her reply to it
        is written and kept for sending, so a restart in between answers it rather than losing it."""
        _private(INBOX, json.dumps(self._kept() + [msg]))

    def _answered(self, msgs: list[dict]) -> None:
        _private(INBOX, json.dumps([m for m in self._kept() if not any(_same(m, done) for done in msgs)]))

    def _finish_inbox(self, msgs: list[dict]) -> None:
        try:
            self._answered(msgs)
        except OSError as error:
            log.warning("Telegram inbox cleanup deferred (%s)", type(error).__name__)
            self.inbox_settled = getattr(self, "inbox_settled", {})
            self.inbox_settled.update((_his_id(msg), msg) for msg in msgs)

    def _flush_inbox(self) -> None:
        if settled := getattr(self, "inbox_settled", {}):
            try:
                self._answered(list(settled.values()))
            except OSError:
                return
            settled.clear()

    def _told(self, msgs: list[dict]) -> None:
        """His messages, as kept in the inbox, marked: he has been told their file did not arrive. Answered again after a
        restart, however much later (her mind down meanwhile), they are never told twice."""
        for msg in msgs:
            msg[TOLD] = True
        with contextlib.suppress(OSError):  # (only the mark: the notice itself is kept already)
            kept = self._kept()
            for m in kept:
                if any(_same(m, done) for done in msgs):
                    m[TOLD] = True
            _private(INBOX, json.dumps(kept))

    def _mind_error(self, ev) -> None:
        """LiveKit's verdict that her mind failed past its own retries (an LLM error it marks unrecoverable), kept by its
        time: a reply of nothing then is a failure, never a silence she chose (_answer)."""
        error = getattr(ev, "error", None)
        if getattr(error, "type", "") == "llm_error" and getattr(error, "recoverable", True) is False:
            self.mind_failed = time.time()

    async def _approval_message(self, msg: dict) -> bool:
        text = msg.get("text") or ""
        if Workers.approval_choice(text) is None or _forwarded(msg):  # (a yes somebody else wrote approves nothing)
            return False
        owner = telegram_approvals.read(OWNER)
        chat, sender = msg.get("chat") or {}, msg.get("from") or {}
        if (chat.get("type") == "private"
                and telegram_approvals.enrolled(owner, self.bot.id, chat.get("id"), sender.get("id"))
                and getattr(self, "workers", None) is not None):
            if reply := await self.workers.approval_reply(text):
                await self.text(reply)
        return True

    async def _call_command(self, msg: dict) -> bool:
        """/call, answered by the channel itself with the call page (call_words, off the loop), once under his message's
        own id: never a turn of her mind, so never a Worker's job."""
        if _command(msg) != "call" or _forwarded(msg):
            return False
        words, buttons = await asyncio.to_thread(call_words, msg.get("date"))
        self._enqueue(f"call-{(msg.get('chat') or {}).get('id')}-{msg.get('message_id')}", None, words, plain=True,
                      notice=True, buttons=buttons)
        note("call command", item=_his_id(msg))
        return True

    def _owners_own(self, msgs: list[dict]) -> bool:
        """Whether her reply to these may be asked of your ChatGPT plan when it is her chosen mind, as a typed turn's is
        (as a typed turn's is): each is the enrolled owner's own message in their private chat with her bot. Enrolled
        is the pairing made from Settings on this Mac (core/telegram_approvals.enrolled: a one-time link that only this
        Mac's own Settings page makes); an owner kept from a first contact before that (it shows no tie to
        this Mac), a stranger, a group, a forwarded or scheduled message and her own check-ins never are."""
        owner = telegram_approvals.read(OWNER)
        bot = getattr(self.bot, "id", "")
        return bool(msgs) and all(
            _own_words(msg) and (msg.get("chat") or {}).get("type") == "private"
            and telegram_approvals.enrolled(owner, bot, (msg.get("chat") or {}).get("id"), (msg.get("from") or {}).get("id"))
            for msg in msgs)

    def _heard(self, item):
        if (pending := getattr(self, "_answering", {}).get(item)) and pending[1]:
            pending[1].set()

    async def _after_notes(self, msgs):
        item = _his_id(msgs[0])
        pending = getattr(self, "_answering", {})
        if item not in pending:
            return
        chat, spoken, *_ = pending[item]
        # Only their own words follow a recording. Unrelated files and forwards can go on.
        follows = spoken is not None or any(_own_words(m) and m.get("text") for m in msgs)
        for key, (where, heard, is_note, _) in tuple(pending.items()):
            if key == item:
                break
            if heard and where == chat and (is_note or follows):
                await heard.wait()

    def _tell_order(self, msgs, words, turn_ctx):
        """Words that passed a message of theirs, whatever it was that took its time to come: she knows of it now, and once it is
        here that it was sent first, after a restart too (as on the page: core/attachments.Inbox)."""
        pending, at = getattr(self, "_answering", {}), lambda m: time.strftime("%H:%M", time.localtime(m.get("date") or time.time()))
        kept = {_his_id(m): m for m in self._kept()}
        if chat := pending.get(words.id):
            pending[words.id] = (*chat[:3], False)  # (with her now: her answer to it begins)
            late = []
            for key, (where, _, _, on_its_way) in pending.items():
                if key == words.id:
                    break
                if on_its_way and where == chat[0] and key in kept:
                    late.append(kept[key])
            if late:
                if any(map(_own_words, msgs)):  # (what they only pass on takes nothing back)
                    self._mark_inbox(late, INBOX_PASSED, "1")
                for m in late:
                    what, *_ = _media(m) or _voice(m) or ("a message",)
                    turn_ctx.add_message(role="system", created_at=words.created_at - 1e-3, content=(
                        f"At {at(m)} they sent {what} that has not reached you yet: it is still being fetched, read or heard here. It "
                        "comes to you by itself once that is done, and you answer it then. What they say about it before that "
                        "counts for it."))
        if passed := next((m for m in msgs if kept.get(_his_id(m), {}).get(INBOX_PASSED)), None):
            words.extra["since"] = (f"(They sent this at {at(passed)}, before what they said since. What they said since counts, also "
                                    "where it takes this back.)")
            words.content.append(words.extra["since"])

    async def _answer(self, msgs: list[dict]) -> bool:
        """Her one reply to these messages; True once it is settled: written and kept for sending (the outbox sends it,
        across a restart too, never writing it again), or nothing to send."""
        async with self.turn:
            # Recovered inbox entries go through the same raw reply path.
            ordinary = []
            for msg in msgs:
                if (msg.get("chat") or {}).get("id", self.chat_id) != self.chat_id or await self._approval_message(msg) \
                        or await self._call_command(msg):
                    self._answered([msg])
                else:
                    ordinary.append(msg)
            msgs = ordinary
            if not msgs:
                return True
        # Downloads and transcription can run beside later messages.
        texts, heard, voice = [], [], False  # (his words and his files, in the order sent: core/attachments.message)
        passed, notes = [], []  # (what they only passed on, forwarded or quoted: content, never their order; its voice notes)
        named, meant = {}, []  # (each quoted piece as the record keeps it, and the older files they answer to: _quoted)
        own_file = False  # (a file of their own arrived: it asks for something even with no words)
        silent = True  # (nothing in these messages but voice notes with no words in them)
        as_heard = False  # (words of a voice note of his were heard)
        missed, received, status = [], asyncio.Event(), None  # (his files that did not arrive, with their messages)
        clock = lambda: getattr(self.bot, "clock", time.monotonic)()  # noqa: E731 (the files' clock: a turn with files)
        deadline = None
        if any(_media(msg) or _voice(msg) for msg in msgs):
            # The files of this turn share one time to arrive, and he sees she is at work meanwhile: "typing…" kept
            # up beside the downloads, never waited on (a stalled courtesy must not spend a file's time).
            deadline = RECEIVE_BY.set(clock() + RECEIVE_WITHIN)
            status = asyncio.create_task(self._show(lambda: "typing", received.is_set))
        try:  # (his files' time: whatever ends it, done, failed or cancelled, ends the "typing…" with it)
            if status:
                await asyncio.sleep(0)
            for msg in msgs:
                quoted, by_name, older = await self._quoted(msg)
                if older:
                    meant.append(older)
                if quoted:
                    texts.append(quoted)
                    passed.append(quoted)
                    named[id(quoted)] = by_name
                said = msg.get("text") or msg.get("caption") or ""  # ("/start" too: he opened the chat, she answers)
                spoken_note, media, forwarded = _voice(msg), _media(msg), _forwarded(msg)
                whose = self._whose(msg, msg)
                if forwarded and (said.strip() or media):
                    said = _apart("Forwarded", whose, said if said.strip() else f"[{media[0]}: {media[2]}]")
                    passed.append(said)
                silent = silent and not said.strip() and not quoted
                if media:  # a file of any kind: kept whole here, and given to her as what it is (after its caption)
                    got = await self._receive(*media)
                    texts += [said, got]
                    said, silent = "", False
                    if got.get("error"):
                        missed.append((msg, got))
                    else:
                        got.update(telegram_message=_his_id(msg), telegram_file=_file_identity(msg, media[1]))
                        own_file = own_file or not forwarded
                if spoken_note:  # kept first, like any file; then heard as his own words, or as words he passed on
                    voice = voice or not forwarded
                    before = msg.get(INBOX_HEARD)  # (heard whole at an earlier try: nothing is fetched or heard again)
                    started, kept = time.time(), before["file"] if before else await self._receive(*spoken_note)
                    if kept.get("error"):  # (one that did not arrive is a file that did not arrive: never his words)
                        texts += [kept, said]
                        silent = False
                        missed.append((msg, kept))
                        continue
                    else:
                        kept.update(telegram_message=_his_id(msg), telegram_file=_file_identity(msg, spoken_note[1]))
                        (notes if forwarded else heard).append(kept)
                        heard_at, ours = clock(), False  # (ours: the channel's own words, when none of his were heard)
                        try:
                            words = before["words"] if before else await transcribe(Path(kept["path"]))
                            if not isinstance(words, attachments.Parts):
                                with contextlib.suppress(OSError):
                                    self._mark_inbox([msg], INBOX_HEARD, {"words": words, "file": kept})
                            silent = silent and not words.strip()
                            if not words.strip():
                                words, ours = "[They sent a voice note, but no words were heard in it]", True
                        except Exception as e:  # (could not be heard is not silence: she says so, in her own words)
                            words, silent, ours = f"[They sent a voice note, but it could not be heard: {str(e)[:120]}]", False, True
                        # Hearing it is not his files' time (a minute of it left the next file no
                        # time to be asked for, then called it missing).
                        RECEIVE_BY.set(RECEIVE_BY.get() + clock() - heard_at)
                    note("heard", seconds=round(time.time() - started, 2), text=words)
                    # Marked, in this turn and in the history: she heard them ("I'm text only" to a voice note).
                    texts.append(_apart("Forwarded voice note", whose, words) if forwarded else
                                 words if ours else "(voice note) " + words)
                    if forwarded:
                        passed.append(texts[-1])
                    as_heard = as_heard or not (ours or forwarded)
                texts.append(said)
        finally:
            if deadline is not None:
                RECEIVE_BY.reset(deadline)
            received.set()
            if status is not None:
                status.cancel()
        # One wait for all earlier clips, even with a stalled download or a missing duration.
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(attachments.HEARD_BESIDE if bq.mind_decides() else None):
                await self._after_notes(msgs)
        if any((m.get("chat") or {}).get("id", self.chat_id) != self.chat_id for m in msgs):
            return True
        # A file that did not arrive is told to him by the channel itself, in a message of its own, before anything
        # of hers runs: kept for sending (across a restart too) under his message's own id, so it goes once, whatever
        # her mind then does (answers, stays silent, is unavailable or never finishes). A message of his kept in the
        # inbox remembers it was told, however long it stays owed (the outbox keeps settled notices only a while).
        for msg, ref in missed:
            if not any(isinstance(v, dict) and v.get("file_id") and v.get("file_name") for v in msg.values()):
                ref.pop("name", None)  # A storage name made from a file id is not theirs.
            if not msg.get(TOLD):
                self._enqueue(_missed_id(msg), None, _not_arrived(ref), plain=True)
            ref["told"] = True
        # Nothing else in the turn (no words of his, no file that arrived; a message he replied to is context, not
        # his words): it is answered by that, without her mind, and kept as what he sent (his history, her context,
        # the turn log), never as an empty turn: each message once, under its own id (never the notice's: one id,
        # one row), however its turn is gathered or answered.
        if missed and not heard and not notes and not any((m.get("text") or m.get("caption") or "").strip() for m in msgs) \
                and all(t.get("error") for t in texts if isinstance(t, dict)):
            kept = {r.get("item") for r in life.record_rows() if r}
            new = []
            for msg, ref in missed:
                if (item := _his_id(msg)) in kept:
                    continue
                what = [{k: ref[k] for k in ("what", "name") if ref.get(k)}]
                record = attachments.missing_text(what)
                row = relationship.append("user", record, channel=CHANNEL, call_id=CHANNEL, item=item)
                note("turn", id=item, role="user", text=record)
                new.append((record, what, row))
            if new:
                with contextlib.suppress(Exception):  # (the record has them whatever happens; her context, for her next reply)
                    chat = self.queen.chat_ctx.copy()
                    for record, what, row in new:  # (as attachments.message makes it: none of it is his words)
                        extra = {"said": "", "missing": what}
                        if row:
                            extra.update(memory_row=row, memory_digest=life.row_ref(row)["digest"])
                        chat.add_message(role="user", content=[record], extra=extra)
                    await self.queen.update_chat_ctx(chat)
            return True
        if missed:
            self._told([msg for msg, _ in missed])
        if voice and silent:  # (a genuinely silent note: one plain notice, no thought of hers, no voice)
            self._enqueue(f"silent-{msgs[-1].get('message_id', time.time_ns())}", None, NO_WORDS)
            note("silent", messages=len(msgs))
            return True
        if len(msgs) > 1 and _full_text(msgs[0]) and all(m.get("text") and not _forwarded(m) for m in msgs):
            # (Telegram cuts inside a word only where a piece is full: a shorter one ended at a space or a line it took away)
            texts[-len(msgs):] = ["".join(m["text"] + ("" if m is msgs[-1] or len(m["text"].encode("utf-16-le")) >= 2 * 4096 else "\n")
                                          for m in msgs)]
        words = await attachments.message([t for t in texts if t], heard=heard)
        if passed:  # (shown to her and kept whole, in the order sent; the runtime acts on their own pieces alone)
            whole = [t for t in texts if isinstance(t, str) and t.strip()]
            own = [t.strip() for t in whole if not any(t is p for p in passed)]
            # (a file of theirs with no words: one piece without words, never "nothing is theirs")
            words.extra.update(said="\n".join(own), own=own or ([""] if own_file else []), whole="\n".join(whole), passed="\n".join(passed),
                               # (alone, or with a bare place or contact of theirs, which asks for nothing)
                               forwarded=not own and not own_file and any(map(_forwarded, msgs)))
            if meant:  # (the record's own field: a Worker's brief and a restart still know which file, and where)
                words.extra["meant"] = meant
            if named:  # (people read the record: a file they answer to stands there by its name)
                words.extra["whole"] = "\n".join(named.get(id(t), t) for t in whole)
        for ref in notes:  # (heard above, never read again: kept and named like a voice note of theirs, but not called theirs)
            words.content.append(attachments.line(ref, "a voice note they forwarded"))
            words.extra.setdefault("files", []).append(attachments._ref_of(ref))
        if not (words.text_content or "").strip():
            return True
        words.id = _his_id(msgs[0])
        async with self.turn:
            await self._sync_voice_tool()
            turn_ctx = self.queen.chat_ctx.copy()
            turn_ctx.items = [item for item in turn_ctx.items if item.id != words.id]
            for item, parts in self._under_way().items():  # (their words may be an answer to it)
                turn_ctx.add_message(role="assistant", content=["\n\n".join(unbroken(e["text"]) for e in parts)], id=item,
                                     created_at=parts[0]["first"])
            self._tell_order(msgs, words, turn_ctx)
            # (the voice switch off, or none of his voice heard: her answer is text, and nothing tells her that she heard it)
            spoken_back = as_heard and voice_on()
            # (the runtime acts on his own words only, never on what a file says)
            text = attachments.said(words)
            await self.queen.prepare(turn_ctx, text, words.created_at, voice_note=spoken_back, turn_id=words.id, message=words,
                                     attended=self._owners_own(msgs))
            begun = time.time()
            reply = self._reply_kept(msgs, "answering", voice=spoken_back, user_input=words, chat_ctx=turn_ctx)
        replies = [reply]
        try:
            waited = await self._waited(reply, msgs)
            if waited != "reply":
                self._worker_sign_in(msgs, *replies)
                return waited == "settled"
            if reply.id in self.written:  # a tool call written as text: nothing ran, so she does it once more
                self.written.discard(reply.id)
                if any(item.type in ("function_call", "function_call_output") for item in getattr(reply, "chat_items", ())):
                    self._stalled(msgs, final=True, unknown=True)
                    return True
                async with self.turn:
                    if not any(i.id == words.id for i in turn_ctx.items):
                        turn_ctx.items.append(words)
                    reply = self._reply_kept(msgs, "redo", instructions=REDO, again=reply, chat_ctx=turn_ctx)
                replies.append(reply)
                waited = await self._waited(reply, msgs)
                if waited != "reply":
                    self._worker_sign_in(msgs, *replies)
                    return waited == "settled"
                if reply.id in self.written:  # twice: they are told plainly, never left with silence
                    self.written.discard(reply.id)
                    self._enqueue(f"redo-{reply.id}", reply.id, "Sorry, that didn't start on my side. Could you ask me once more?")
                    self._worker_sign_in(msgs, *replies)
                    return True
            self._worker_sign_in(msgs, *replies)
            await self._mind_silent(reply, begun, msgs)
        finally:
            for handle in replies:
                self._replies.pop(handle.id, None)
        return True  # (written and kept: the outbox sends it, outside the turn)

    def _worker_sign_in(self, msgs: list[dict], *replies) -> None:
        if (workers := getattr(self, "workers", None)) is None:
            return

        def enqueued(item: str) -> bool:
            with contextlib.suppress(OSError, ValueError):
                states = {e["state"] for e in json.loads(OUTBOX.read_text()) if e["item"] == item and e["state"] != "replaced"}
                return bool(states) and states.isdisjoint({"refused", "failed", "nothing"})
            return False

        if words := workers.worker_sign_in_notice(*replies, delivered=enqueued):
            self._enqueue(f"worker-sign-in-{_his_id(msgs[-1])}", replies[-1].id, words, kept=words, plain=True)
            note("worker_sign_in_notice", channel=CHANNEL)

    def _said(self, reply) -> bool:
        """Whether anything of hers reached the outbox from this reply: words in it, or a message its tools put there (a
        voice note, words put in the chat). A tool that ran and sent nothing is not something said."""
        if any(getattr(i, "type", "") == "message" and getattr(i, "role", "") == "assistant"
               and (getattr(i, "text_content", "") or "").strip() for i in getattr(reply, "chat_items", None) or []):
            return True
        return self._outgoing(reply.id)

    def _outgoing(self, speech: str, some: bool = False) -> bool:
        """Whether a reply is kept for sending, whole: never one still being written, or cut short with only its first
        messages out, in any of its steps. some: one whole step of it is enough (it is still at work)."""
        if speech in getattr(self, "files_sent", ()):  # a file went straight to him
            return True
        with contextlib.suppress(OSError, ValueError):
            whole = [not (e.get("open") or e.get("cut")) for e in json.loads(OUTBOX.read_text())
                     if isinstance(e, dict) and speech in (e.get("speech"), e.get("attempt"))]
            return any(whole) if some else bool(whole) and all(whole)
        return False

    async def _mind_silent(self, reply, begun: float, msgs: list[dict]) -> bool:
        """Her mind failed past its own retries (her model's error, or a step given up in brain/queen.bounded) and
        nothing of hers came of his turn: he is told so in the shared words, once, as plain text, kept in the record, as
        on a call and on the page (a clean Mac: a first message answered by silence). A silence she chose has no
        such failure and stays silent. True when he was told."""
        broke_off = bq.broke_off(reply)  # (words of hers that a failure broke off are no answer)
        if self._said(reply) and not broke_off:
            self.mind_streak = 0  # (she answered: a later failure is a first one again)
            return False
        await asyncio.sleep(0.5)  # (LiveKit's verdict on a failure can land just after the reply ends)
        if max(getattr(self, "mind_failed", 0.0), bq.MIND_FAILED["at"]) < begun:
            return False
        if self._said(reply) and not broke_off:
            self.mind_streak = 0
            return False
        log.warning("reply %s: her mind failed with %s said; he is told", reply.id, "half of it" if broke_off else "nothing")
        # (the same words as a call's and the page's, by repetition)
        self.mind_streak = 0 if broke_off else getattr(self, "mind_streak", 0) + 1
        if not (words := bq.mind_silent_words(self.mind_streak, speech=reply, late=True)):
            return False
        self._enqueue(f"mind-{msgs[-1].get('message_id', time.time_ns())}", None, words, kept=words, plain=True)
        note("mind_silent", channel=CHANNEL)
        return True

    def _speech(self, ev) -> None:
        if self.queen.making_ahead:  # (written while its check runs, given to nobody yet: Queen.tell_ahead says it again then)
            return
        speech = ev.speech_handle
        note("speech", id=speech.id)  # (telemetry: when a reply began)
        if self.voice_next:
            speech._telegram_voice = True
            self.voice_speeches.add(speech.id)
            self.voice_next = False
        asyncio.create_task(self._typing(speech))

    async def _typing(self, speech) -> None:  # "typing…" (or "recording…") while she composes
        await self._show(lambda: "record_voice" if speech.id in self.voice_speeches else "typing", speech.done)

    async def _show(self, action, done) -> None:
        """Telegram's sign that she is at work (action()), kept up until done(): only a courtesy, so what it shows
        never waits for it, and one that fails is only left out."""
        while self.chat_id and not done():
            with contextlib.suppress(httpx.HTTPError, RuntimeError, ValueError):
                await self.bot.call("sendChatAction", chat_id=self.chat_id, action=action())
            for _ in range(max(1, round(STATUS_EVERY / 0.5))):
                if done():
                    return
                await asyncio.sleep(min(0.5, STATUS_EVERY))

    def _written(self, piece: str) -> None:
        """Her reply as she writes it: each message of it is kept for sending the moment its own words end, at the marker
        after them, so the first is read while the rest is still being written. They wait for the reply's end as one
        (`open`, _settle_item): its history and its receipt are of all of it. A voice note is made of the whole reply, and
        a tool call written as text is never sent."""
        try:
            speech = bq._speech_now(self)
            if speech is None or speech.interrupted or speech.id in self.voice_speeches:
                return
            if not (now := getattr(speech, "_telegram_writing", None)):
                now = speech._telegram_writing = {"item": f"{speech.id}-{uuid4().hex}", "text": "", "out": 0}
            now["text"] = (now["text"] + piece).lstrip()  # (as its whole text is read: _item)
            if "}" not in piece or len(_finished(_unvoiced_text(now["text"]))) <= now["out"]:
                return
            if not bq.mind_decides() and written_call(now["text"], self.queen._tool_ids(), self.queen.his_words()):
                return
            if not now["out"]:  # (a reply that ends with no message of its own, her mind gone: closed all the same)
                speech.add_done_callback(lambda ended: self._close(ended.id))
            now["out"] = self._enqueue(now["item"], speech.id, now["text"], more=True, ends=self._ends(speech))
        except Exception:  # noqa: BLE001 (never in the way of her words: what is not kept here goes at the reply's end)
            log.exception("a finished message waits for its reply's end")

    def _whose(self, msg: dict, sent: dict) -> tuple[str, bool]:
        return _whose(msg, (sent.get("from") or {}).get("id"), getattr(self.bot, "id", ""))

    async def _quoted(self, msg: dict) -> tuple[str, str, dict | None]:
        """The message they answer to, as content under its own mark (_apart), "" for none: its words, or the line of the
        photo or file it is, so she knows which one they mean. Twice: for her and a Worker, with where the file is kept, and
        for the record, which people read, with its name alone: never a place on this Mac. Then that file itself."""
        if not (other := msg.get("reply_to_message") or {}):
            return "", "", None
        found, ref, by_name = _media(other) or _voice(other), None, ""
        if found:
            ref, by_name = await asyncio.to_thread(_kept_file, other, found), f"[{found[0]}: {found[2]}]"
            if ref and "telegram_file" not in ref:
                ref = await self._as_sent(other, found)
        words, whose = other.get("text") or other.get("caption") or "", self._whose(other, msg)
        if not (by_name or words.strip()):
            return "", "", None
        return *(_apart("Replying to this", whose, "\n".join(filter(None, [file, words])))
                 for file in (attachments.line(ref) if ref else by_name, by_name)), ref

    async def _as_sent(self, other: dict, found: tuple[str, str, str, int, str]) -> dict | None:
        """The file an earlier version kept from the message they answer, once Telegram's own copy proves which it is. Its
        time is its own, never taken from the files of this turn."""
        clock = getattr(self.bot, "clock", time.monotonic)
        by, began = RECEIVE_BY.get(), clock()
        RECEIVE_BY.set(float("inf"))
        try:
            digest = hashlib.sha256(await self.bot.download(found[1], expected_size=found[3])).hexdigest()
        except Exception as error:  # noqa: BLE001 (not to be had: its line has its name alone)
            log.warning("a file answered to could not be checked (%s)", type(error).__name__)
            return None
        finally:
            RECEIVE_BY.set(by + clock() - began)
        return await asyncio.to_thread(_kept_file, other, found, digest)

    @staticmethod
    def _on_record(item) -> tuple[str, list[str] | None]:
        """What the record keeps of a message of theirs, and their own pieces of it where they also passed words on
        (core/relationship.append own): what they forwarded or quoted stands in the same row, so it is found again."""
        extra = getattr(item, "extra", None) or {}
        if "own" not in extra:
            return attachments.record_text(item), None
        return "\n".join(filter(None, [extra["whole"], attachments.missing_text(extra.get("missing"))])), extra["own"]

    def _item(self, ev) -> None:
        item = ev.item
        if item.type != "message":
            return
        text = (item.text_content or "").strip()
        speech = bq._speech_now(self) if item.role == "assistant" else None
        # (of his messages, his words and the file references only: what was read from a file is never logged)
        kept, own = self._on_record(item) if item.role == "user" else (item.text_content, None)
        note("turn", id=item.id, role=item.role, text=last_lines.as_read(kept) if own is not None else kept,
             interrupted=item.interrupted, metrics=dict(item.metrics or {}), speech=speech.id if speech is not None else None,
             **({"files": item.extra["files"]} if item.role == "user" and (getattr(item, "extra", None) or {}).get("files") else {}))
        if item.role == "user":  # his words and what he sent (references), never what was read from it
            self._heard(item.id)  # LiveKit has added the words, even if the reply is still being written.
            row = relationship.append("user", kept, channel=CHANNEL, call_id=CHANNEL, own=own,
                                      files=(getattr(item, "extra", None) or {}).get("files"), item=item.id, once=True,
                                      meant=(getattr(item, "extra", None) or {}).get("meant"),
                                      since=(getattr(item, "extra", None) or {}).get("since", ""))
            if row and isinstance(getattr(item, "extra", None), dict):  # (its row: the one identity her memory changes it by)
                item.extra["memory_row"] = row
                item.extra["memory_digest"] = life.row_ref(row)["digest"]
            if text:
                self.last_said = time.time()
            return
        if item.role != "assistant":
            return
        writing = getattr(speech, "_telegram_writing", None)
        if writing:
            speech._telegram_writing = None
        began = writing["item"] if writing and writing["out"] else ""
        if item.interrupted or not text:  # a reply cut short is never sent, so never said: only what was out before stays
            if began:
                self._close(speech.id, item.id)
            return
        if not bq.mind_decides() and written_call(text, self.queen._tool_ids(), self.queen.his_words()):
            # A tool call written as text (this Mac's model does this): never sent or kept, and unless it was a
            # silence ("no_reply") it settles nothing: _answer has her redo it once, a result stays owed.
            if text.strip("`'\" ").lower() != "no_reply" and speech is not None:
                self.written.add(speech.id)
            return
        # Kept for sending, and in her history only once Telegram has every message of it (_sender). Its voice note is
        # made of her words as her voice was given them, its own controls kept ([sigh], <soft>…</soft>): this message is
        # the copy shown and kept, which leaves them out (made from it, none of 47 recorded carried a control).
        voice = speech is not None and speech.id in self.voice_speeches
        voiced, direction = self.queen.voiced(speech.id, text) if speech is not None else ("", "")
        if voice and not voiced:  # (no words of her voice matched this message: its voice note is the copy shown and
            # kept, her voice's own controls left out. A typed row, so a flat voice note is seen in the log.)
            note("voice note plain copy", item=item.id, speech=speech.id, why="unmatched")
        self._enqueue(item.id, speech.id if speech is not None else None, text, voice=voice,
                      voiced=voiced if voice else "", direction=direction if voice else "", ends=self._ends(speech),
                      **({"began": began} if began else {}))

    # -- The outbox: each message she sends, kept until Telegram has it, sent once --

    def _enqueue(self, item: str, speech: str | None, text: str, voice: bool = False, kept: str = "",
                 plain: bool = False, literal: bool = False, notice: bool = False, voiced: str = "", direction: str = "",
                 buttons: list | None = None, began: str = "", more: bool = False, asked: str = "",
                 ends: dict | None = None) -> int:
        """One reply of hers, as the messages Telegram will show, each with its own immutable words, destination and
        send state, kept (state/core/telegram-outbox.json) until Telegram has it or refused it. `kept` is what her
        history keeps once all of it is sent (her words, or a note of a voice note). `plain`: the channel's own words,
        sent exactly as written (a file's name in them is never read as Markdown or as a voice control). `notice`:
        Light's own notice, which her history keeps as Light's elsewhere (Telegram.notice): no row here. `voiced`: a
        voice note's words as her voice was given them, its own controls kept, where `text` is the copy shown and kept
        (Queen.voiced): its voice is made of them; its caption, any text in its place and her history of `text`.
        `buttons`: with `plain`, Telegram's URL buttons (rows of a label and its address) under the last message.
        `more`: she is still writing it: only its finished messages, those not kept yet (_written). `began`: the id they
        were kept under until now; they take the reply's own, and only the rest is added. `asked`: a request's code: its
        line stands in the one conversation once, wherever it is shown as well (call/agent.py kept_once). `ends`: until when
        its words hold (_ends). How many of it are kept."""
        if literal:
            # Slice without trimming or inserting formatting. Even astral characters fit Telegram's limit.
            parts = [("plain", text[i:i + 2000]) for i in range(0, len(text), 2000)]
        elif plain:
            parts = [("plain", p) for p in _fit(text, 3500)]
        elif voice:
            caption = readable(shown(unbroken(text)))  # (links stay visible)
            parts = [("voice", text)] + ([] if len(caption) <= 1024 else [("text", p) for p in _messages(shown(text))])
        else:
            parts = [("text", p) for p in (_finished if more else _messages)(_unvoiced_text(text))]
        now = time.time()
        replies = getattr(self, "_replies", {})
        source = (replies.get(speech) or replies.get(None)) if speech else None
        with jobs._locked(OUTBOX, list) as out:
            mine = [e for e in out if e["item"] == (began or item)]
            if mine and not (began or more):  # (the same one again, from a turn answered again after a restart: its
                parts = []                    # messages are kept, sent or settled, under this id: never twice)
            if began:  # (whole now)
                for n, e in enumerate(mine):
                    e.pop("open", None)
                    e.update(item=item, parts=len(parts), kept=(kept or unbroken(text)) if n == 0 else "")
            if mine:  # (one reply, one end: never half of it late)
                ends = {k: mine[0][k] for k in ("until", "moment") if k in mine[0]}
            at = out.index(mine[-1]) + 1 if mine else len(out)  # (right behind its first messages, before anything since)
            out[at:at] = [{"key": f"{item}:{n}", "item": item, "speech": speech, "part": n, "parts": len(parts),
                           **({"notice": True} if notice else {}),
                           "kind": kind, "text": words, **({"voiced": voiced} if voiced and kind == "voice" else {}),
                           **({"direction": direction} if direction and kind == "voice" else {}),
                           **({"follows_voice": True} if n and parts[0][0] == "voice" else {}),
                           **({"buttons": buttons} if buttons and kind == "plain" and n == len(parts) - 1 else {}),
                           **({"open": True} if more else {}), **({"asked": asked} if asked else {}), **(ends or {}),
                           "kept": (kept or unbroken(text)) if n == 0 and not more else "",
                           "chat": self.chat_id, **(source or {}), "state": "pending", "first": now, "next": now}
                          for n, (kind, words) in enumerate(parts) if n >= len(mine)]
        self.wake.set()
        if began:  # (every message of it may have its outcome already)
            self._settle(item)
        return len(parts)

    def _ends(self, speech, told: str = "") -> dict:
        """Until when the words of a reply hold. An answer to them goes whenever it can: nothing else would bring it. What
        comes again by itself (Queen.asked) is given back after RETRY_FOR to who owns it, never sent late: a result is told
        anew, here or elsewhere, a reminder is worded for the hour it then is, a check-in of yesterday is over."""
        if not told and (speech is None or getattr(self.queen, "asked", lambda _: True)(speech)):
            return {}
        wake = getattr(speech, "_woken", None)
        return {"until": time.time() + RETRY_FOR, **({"moment": wake[1]} if wake else {})}

    def _close(self, speech: str, item: str = "") -> None:
        """A reply that ended before its last word, its first messages kept for sending as she wrote them: those not sent
        never are, and those that went stay said, as a reply half sent (_settle_item). item: its own id, once it has one."""
        with jobs._locked(OUTBOX, list) as out:
            mine = [e for e in out if e.get("open") and e.get("speech") == speech]
            for e in mine:
                self._withdraw(e)
                e.pop("open")
                e["item"] = item or e["item"]
        if mine:
            self._settle(mine[0]["item"])

    @staticmethod
    def _withdraw(entry: dict) -> None:
        """One message of a reply cut short: not sent yet, it never is. One on its way is (they are told on from there:
        _reached), and is tried again as any other. Decided once, as it is cut."""
        if entry["state"] == "pending" and not entry.get("cut"):
            entry.update(state="nothing", why="its reply was cut short")
        entry["cut"] = True

    def _reached(self, speech) -> str:
        """For the Queen (reached): what they have of a telling their own words just cut short, by the outbox: what went,
        or is on its way. The rest of it never goes: it is told after their answer."""
        with jobs._locked(OUTBOX, list) as out:
            mine = sorted((e for e in out if e.get("speech") == speech.id), key=lambda e: e["first"])  # (settled ones stand last)
            for e in mine:
                if e.get("open"):
                    self._withdraw(e)
            return "\n\n".join(unbroken(e["text"]) for e in mine if e["state"] in ("pending", "sending", "sent", "unknown"))

    def _under_way(self) -> dict[str, list[dict]]:
        """What they have already of a reply she is still writing (a result she tells, a reminder), by the id it is kept
        under: her context has that reply only at its end."""
        out, parts = json.loads(OUTBOX.read_text()) if OUTBOX.exists() else [], {}
        for e in out:
            if e.get("open") and e["state"] in ("sending", "sent") and e["chat"] == self.chat_id:
                parts.setdefault(e["item"], []).append(e)
        return parts

    def _cut_items(self, speech: str) -> list[str]:
        """What a reply cut short had kept for sending before that, by its ids in the outbox."""
        out = json.loads(OUTBOX.read_text()) if OUTBOX.exists() else []
        return list(dict.fromkeys(e["item"] for e in out if e.get("speech") == speech and (e.get("open") or e.get("cut"))))

    async def _sender(self) -> None:
        """One message at a time (_due): a {MSG_BREAK} line starts a new one, typed like a person. One that cannot have
        reached Telegram (NOT_SENT, its limit, its own error) is tried again with the same words, while they hold (_ends);
        one Telegram refuses (no such chat, the bot blocked) is not; one whose answer was lost after it was sent is unknown,
        never sent again without their request: they are told once Telegram answers again (UNSURE).
        Each is kept "sending" before it goes out, so a stop in between leaves it unknown, never sent
        again (_reconcile). What fails on this Mac (a full disk) counts as a failed try and never ends the loop."""
        while True:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.wake.wait(), 1.0)
            self.wake.clear()
            entry = None
            try:
                while (entry := self._due()) is not None:
                    await self._deliver_outgoing(entry)
            except Exception as error:  # noqa: BLE001
                log.warning("Telegram send could not start (%s)", type(error).__name__)
                with contextlib.suppress(OSError, ValueError):
                    if entry:
                        self._mark(entry, "again", None, type(error).__name__)
                await asyncio.sleep(KEEP_AGAIN)

    async def _deliver_outgoing(self, entry):
        """Drain through the durable receipt; pending messages stay on current data."""
        if self._withdrawn(entry):
            return await self._keep_receipt(self._mark, entry, "nothing", None, "withdrawn")
        if time.time() > entry.get("until", float("inf")):
            return await self._keep_receipt(self._mark, entry, "failed", None, "Telegram was out of reach while its words held")
        if entry["item"].startswith(UNSURE):  # (only once Telegram answers)
            try:
                await self.bot.call("sendChatAction", chat_id=entry["chat"], action="typing")
            except (httpx.HTTPError, RuntimeError, ValueError) as error:
                gone = isinstance(error, RuntimeError) and not passes(error)
                return await self._keep_receipt(self._mark, entry, "refused" if gone else "again", None,
                                                entry.get("why") or type(error).__name__)
        if entry["part"] and not entry.get("follows_voice"):  # ("typing…" before the next message: only a courtesy, an
            # outage page's answer too; the words of a voice message are written already)
            with contextlib.suppress(httpx.HTTPError, RuntimeError, ValueError):
                await self.bot.call("sendChatAction", chat_id=entry["chat"], action="typing")
            await asyncio.sleep(min(2.5, 0.5 + len(entry["text"]) / 120))
        # (the files she offered, read before it is marked as being sent: a stop now leaves it to send)
        links = await _file_links(entry["text"]) if entry["kind"] != "plain" else None
        result = await self._send(entry, links, claim=True)
        await self._keep_receipt(self._mark, entry, *result)

    @staticmethod
    async def _keep_receipt(keep, *args):
        """Once sent, retry only the local write, never the request."""
        while True:
            try:
                keep(*args)
                return
            except Exception as error:
                log.warning("Telegram receipt could not be kept (%s)", type(error).__name__)
                await asyncio.sleep(KEEP_AGAIN)

    @staticmethod
    def _turn(entry: dict) -> str:
        return entry.get("speech") or entry["item"]

    def _due(self) -> dict | None:
        """The next message to go: the rest of a reply that has begun, so two never stand mixed, then each reply in the
        order she wrote them. One waiting out a failed try lets the next reply pass, and one that has begun only after
        HOLDS of them: a message Telegram never takes holds up nobody for good."""
        out = json.loads(OUTBOX.read_text()) if OUTBOX.exists() else []
        went = [e for e in out if e["state"] in ("sent", "unknown")]
        begun = self._turn(max(went, key=lambda e: e.get("at") or 0)) if went else None
        first = {}
        for e in out:
            if e["state"] in ("pending", "sending"):
                first.setdefault(self._turn(e), e)
        for turn, e in sorted(first.items(), key=lambda one: one[0] != begun):
            if e["state"] == "pending" and e["next"] <= time.time():
                return e
            if turn == begun and e["state"] == "pending" and e.get("tries", 0) < HOLDS:
                return None
        return None

    def _sending(self, entry: dict) -> bool:
        with jobs._locked(OUTBOX, list) as out:
            mine = next((e for e in out if e["key"] == entry["key"]), None)
            if mine is None or mine["state"] != "pending":
                return False
            mine.update(state="sending", pid=os.getpid(), at=time.time())
        return True

    def _reconcile(self) -> None:
        """At a start: a message the last process was sending may have reached him (unknown: never sent again), and a
        reply whose every message has its outcome gets its history and receipt, if a stop came before them. One it was
        still writing is a reply cut short (_close). A reminder left waiting goes whenever it can: its moment was settled as
        its process ended (core/schedules._after_crash), so nobody words it again."""
        due = {}
        with contextlib.suppress(OSError, ValueError):  # A missing time must not block other messages.
            due = {p["speech"]: row["occurrence"] for row in schedules.inbox()
                   if (p := row.get("presenting")) and p.get("speech") and row.get("occurrence")}
        with jobs._locked(OUTBOX, list) as out:
            for e in out:
                if e.get("moment") is True:  # Earlier versions kept only the link through the speech id.
                    e["moment"] = due.get(e.get("speech"), True)
                if e.get("moment"):
                    e.pop("until", None)
                if e["state"] == "pending" and e.get("why") == OutagePage.__name__:
                    e["state"] = "unknown"  # Earlier versions queued an unconfirmed send for another try.
                if e["state"] == "sending":
                    e.update(state="unknown", why="its process stopped while it was being sent")
                if e.pop("open", None):
                    self._withdraw(e)
            items = list(dict.fromkeys(e["item"] for e in out if not e.get("settled")))
        for item in items:
            self._settle(item)

    @staticmethod
    def _withdrawn(entry: dict) -> bool:
        """Pending replies may outlive a restart. Never send a stale quote or its recording."""
        changes = life.in_force()  # A missing list is empty. Unreadable reaches the sender's retry.
        n = life.row_of_item(entry["item"])
        return n in changes.forgotten or any(
            changes.copied(text, entry.get("first")) != text
            for key in ("text", "kept", "voiced") if (text := entry.get(key)))

    async def _send(self, entry: dict, links=LOOK, *, claim=False) -> tuple[str, int | None, str]:
        """(sent | again | refused | unknown, Telegram's message id, why). links: how her links to files are drawn
        (_file_links), read by the sender before it marked this message as being sent; else read here."""
        if links is LOOK:
            links = await _file_links(entry["text"])
        if not entry.get("chat"):
            return "refused", None, "no chat to send to yet"
        # A restart settled the reminder. Date the copy at delivery, without changing the recorded words.
        dated = entry["text"]
        if "until" not in entry and entry.get("moment") and not entry["part"]:
            if entry["moment"] is True:
                dated = "Delayed reminder: " + entry["text"]
            else:
                with contextlib.suppress(ValueError):
                    dated = clock.own_words({"occurrence": entry["moment"], "words": entry["text"]})
            if entry["kind"] != "voice":
                entry = {**entry, "text": dated}
        if entry["kind"] == "voice":
            if not voice_on():
                self._as_text(entry, "voice replies switched off")
                return "replaced", None, ""
            try:
                started = time.time()
                caption = readable(shown(unbroken(dated)), link=links)
                fits = len(readable(shown(unbroken(entry["text"])))) <= 1024  # (as _enqueue decided: else its words follow)
                if dated != entry["text"] and len(caption) > 1024:
                    self._as_text(entry, "late reminder too long for a caption")
                    return "replaced", None, ""
                token = delivery.instructions.set(entry.get("direction", ""))
                try:
                    ogg = await speak(unbroken(entry.get("voiced") or entry["text"]))
                finally:
                    delivery.instructions.reset(token)
            except Exception as error:
                self._as_text(entry, f"voice not made ({type(error).__name__})")
                return "replaced", None, ""
            if not voice_on():  # the switch may change while synthesis is in flight
                self._as_text(entry, "voice replies switched off")
                return "replaced", None, ""
        if code := entry.get("asked"):
            if time.time() >= entry["first"] + RETRY_FOR or not any(
                    request[:10] == code for job in jobs.open_jobs(strict=True) for request in jobs.open_questions(job)):
                return "failed", None, "The approval request is no longer open."
        # Nothing has gone to Telegram yet. A stop during synthesis leaves a pending note, and a cut can withdraw it.
        if claim and self._withdrawn(entry):
            return "nothing", None, "withdrawn"
        if claim and not self._sending(entry):
            return "replaced", None, ""
        reply = {}
        if entry.get("answers") and not entry["part"]:
            params = {"message_id": entry["answers"][0], "allow_sending_without_reply": True}
            reply["reply_parameters"] = json.dumps(params) if entry["kind"] == "voice" else params
        try:
            if entry["kind"] == "voice":
                made = time.time() - started
                sent = await self.bot.call("sendVoice", files={"voice": ("reply.ogg", ogg, "audio/ogg")}, chat_id=entry["chat"],
                                           **reply, **({"caption": caption} if fits else {}))
                note("sent", voice=True, seconds=round(time.time() - started, 2), made=round(made, 2), text=entry.get("voiced") or entry["text"])
            elif entry["kind"] == "plain":  # (the channel's own words, exactly as written, with its buttons if any)
                how = {"buttons": "sent"} if entry.get("buttons") else {}
                try:
                    sent = await self.bot.call("sendMessage", chat_id=entry["chat"], text=entry["text"],
                                               **({"reply_markup": {"inline_keyboard": entry["buttons"]}}
                                                  if entry.get("buttons") else {}))
                except RuntimeError as e:  # (Telegram refused the message with its buttons: the same answer, as text)
                    if not entry.get("buttons") or getattr(e, "code", 0) != 400:
                        raise
                    text = entry["text"] if entry["item"].startswith(UNSURE) else written_out(entry["text"], entry["buttons"])
                    sent = await self.bot.call("sendMessage", chat_id=entry["chat"], text=text)
                    # (said in her log: which way it went, and Telegram's reason with any address it quoted left out)
                    reason = re.sub(r"'[^']*'", "'…'", str(e).partition(": ")[2])[:200]
                    how = {"buttons": "as text", "refused": f"400 {reason}"}
                note("sent", voice=False, part=entry["part"], parts=entry["parts"], text=entry["text"], **how)
            else:
                try:  # Markdown as real formatting (main's Telegram HTML), else exactly as she wrote it; a link of hers to a
                    # file she never offered is its label, in this message only (attachments.shown_as_link)
                    html = markdown_to_html(entry["text"], link=links, alone=getattr(links, "alone", None))
                    sent = await self.bot.call("sendMessage", chat_id=entry["chat"], text=html, parse_mode="HTML", **reply)
                except RuntimeError as e:
                    if "parse" not in str(e).lower() and "entit" not in str(e).lower():
                        raise
                    sent = await self.bot.call("sendMessage", chat_id=entry["chat"], text=entry["text"], **reply)
                note("sent", voice=False, part=entry["part"], parts=entry["parts"], text=entry["text"])
            return "sent", (sent or {}).get("message_id"), ""
        except NOT_SENT as e:
            return "again", None, type(e).__name__
        except (OutagePage, httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError, httpx.WriteTimeout) as e:
            return "unknown", None, f"sent, but Telegram's answer was lost ({type(e).__name__})"  # (never sent twice)
        except RuntimeError as e:  # (Telegram's server error or rate limit may pass, by its code; any other is its refusal)
            if passes(e):
                return "again", None, str(e)[:120]
            return "refused", None, str(e)[:160]
        except Exception as e:  # noqa: BLE001 (it could not be written as a message: nothing left this Mac)
            return "refused", None, str(e)[:160]

    def _as_text(self, entry: dict, why: str) -> None:
        """A voice note that could not be made goes as text messages in its place, in the same reply (its receipt and
        history are of what went), right where the voice note was, so nothing after it goes first."""
        texts, now = _messages(shown(entry["text"])), time.time()
        with jobs._locked(OUTBOX, list) as out:
            mine = next((e for e in out if e["key"] == entry["key"]), None)
            if mine is None or mine["state"] not in ("pending", "sending"):
                return
            for e in out:  # (the words that were to follow it are these)
                if e["item"] == mine["item"] and e.get("follows_voice") and e["state"] == "pending":
                    e.update(state="replaced", why=why)
            if not texts:  # (only a sound, with voice replies off: there is nothing to send, and nothing waits for it)
                mine.update(state="nothing", why=why)
            else:
                mine.update(state="replaced", why=why)
                at = out.index(mine)
                out[at + 1:at + 1] = [{"key": f"{entry['key']}-t{n}", "item": entry["item"], "speech": entry["speech"],
                                       "part": n, "parts": len(texts), "kind": "text", "text": words, "chat": entry["chat"],
                                       "kept": unbroken(entry["text"]) if n == 0 else "", "state": "pending", "first": now,
                                       "next": now, **{k: mine[k] for k in ("until", "moment", "answers", "attempt") if k in mine}}
                                      for n, words in enumerate(texts)]
        if not texts:
            self._settle(entry["item"])  # (its receipt now: silent, never its timeout waited out)
            return
        self.wake.set()

    def _mark(self, entry: dict, state: str, sent, why: str) -> None:
        """Its outcome, kept; once every message of a reply has one, her history and its receipt follow (_settle_item)."""
        if state == "replaced":
            return
        with jobs._locked(OUTBOX, list) as out:
            mine = next((e for e in out if e["key"] == entry["key"]), None)
            if mine is None or state == "again" and mine["state"] not in ("pending", "sending"):
                return
            if state == "again":
                mine["next"] = time.time() + min(BACKOFF[1], BACKOFF[0] * 2 ** min(mine.get("tries", 0), 5))
                mine["tries"], mine["why"], mine["state"] = mine.get("tries", 0) + 1, why, "pending"
                log.warning("message not sent yet (%s); trying again", why)
                return
            mine.update(state=state, message_id=sent, why=why)
            item = mine["item"]  # (its reply may have got its own id while it was being sent)
        if state == "sent" and entry["chat"] == self.chat_id and not entry["item"].startswith("document-notice-"):
            note("turn_time", stage="delivered", speech=entry.get("speech"))
            self._retry_worker_files()
        self._settle(item)

    def _settle(self, item: str) -> None:
        """_settle_item, tried again beside the next messages while the history cannot be written: what was sent is kept."""
        try:
            self._settle_item(item)
        except Exception:  # noqa: BLE001 (its reason is logged with each try)
            asyncio.get_running_loop().create_task(self._keep_receipt(self._settle_item, item))

    def _settle_item(self, item: str) -> None:
        """A reply whose every message has its outcome: its history (what reached him: all of it, or the messages that
        went), her context (a reply that never reached him leaves it; a half-sent one keeps only what went) and its
        receipt (delivered; cut, with what reached him, so only the rest is told again; unknown; refused). Its messages
        stay in the outbox a while, settled, with Telegram's ids: a restart before the Queen settled its telling finds
        them (_recover)."""
        with jobs._locked(OUTBOX, list, read_only=True) as out:
            parts = [e for e in out if e["item"] == item and e["state"] != "replaced"]  # (a voice note sent as text)
            if not parts or any(e["state"] in ("pending", "sending") or e.get("open") for e in parts):
                return
            requested = any(e.get("tap") and e["item"] == UNSURE + item for e in out)
        counted = [e for e in parts if e["state"] != "nothing"]  # (a sound alone with voice replies off: nothing to send)
        states = {e["state"] for e in counted}
        went = [e for e in counted if e["state"] == "sent"]
        cut = any(e.get("cut") or e.get("why") == "withdrawn" for e in parts)  # (she never wrote its end: only what went was said)
        done = "unknown" if "unknown" in states else "partial" if cut else "silent" if not counted else \
            "sent" if states == {"sent"} else "partial" if went else next(s for s in ("refused", "failed") if s in states)
        whole = next((e.get("kept") for e in parts if e.get("kept")), "")
        recorded_approval = bool(went) and item.startswith("worker-approval-")

        def sent_words(messages: list[dict]) -> str:
            return "\n\n".join(e["text"] if e["kind"] == "plain" else unbroken(e["text"]) for e in messages)

        reached = whole if done == "sent" or recorded_approval else sent_words(went)
        why = next((e.get("why") for e in parts if e.get("why")), "")
        row = None
        if any(not e.get("settled") for e in parts):
            # A tap can deliver just the missing messages. Keep the original partial row and its id intact.
            new = [e for e in went if not e.get("settled")]
            history_id, history_text = item, reached
            if new and reached and not parts[0].get("notice"):
                asked = parts[0].get("asked", "")
                if len(new) < len(went) and not asked:
                    history_id, history_text = f"saved-{new[0]['key']}", sent_words(new)
                row = relationship.append("assistant", history_text, channel=CHANNEL, call_id=CHANNEL,
                                          item=f"asked-{asked}" if asked else history_id, once=True,
                                          answer_to=parts[0].get("speech") or "")
                for message in self.queen.chat_ctx.items:
                    if message.type == "message" and message.id == history_id and row:
                        message.extra.update(memory_row=row, memory_digest=life.row_ref(row)["digest"])
                self.last_said = time.time()
                self._greet_later()
            ids = {parts[0].get("speech"), parts[0].get("attempt")} - {None}
            covered = cut and any((msg.get(INBOX_SPEECH) or msg.get(INBOX_RETRY)) in ids for msg in self._kept())  # (_stalled tells them)
            if done == "unknown" and not item.startswith(UNSURE) and parts[0]["chat"] == self.chat_id and not covered:
                text = next(e["text"] for e in counted if e["state"] == "unknown")
                words = " ".join((readable(shown(text), link=_Drawn(set())) or text).split())
                self._enqueue(UNSURE + item, None, f"This may not have reached you: “{words[:60].rstrip()}"
                              f"{'…' * (len(words) > 60)}”. If it didn't, ask me again.", plain=True,
                              buttons=[[{"text": "Send saved reply", "callback_data": "saved:" + uuid4().hex}]])
            if requested and done == "sent" and (speech := parts[0].get("speech")):
                mine = [e for e in out if e.get("speech") == speech and e["state"] != "replaced"]
                if all(e["state"] == "sent" and not e.get("cut") and not e.get("open") for e in mine):
                    words = unbroken(next((e["kept"] for e in mine if e.get("kept")), ""))
                    for job in jobs.confirm_saved_reply(CHANNEL, speech, words, [e.get("message_id") for e in mine]):
                        self.queen._track_aside(asyncio.create_task(self.queen.resettle(job)))
            # A failed history write must leave this item recoverable. The row's own id makes a replay safe.
            with jobs._locked(OUTBOX, list) as out:
                for e in out:
                    if e["item"] == item:
                        e["settled"] = True
                out[:] = [e for e in out if not e.get("settled")] + [e for e in out if e.get("settled")][-200:]
            asked = getattr(self, "sounds", {}).pop(item, None)
            if asked and done not in ("sent", "unknown"):  # (a sound alone that never went: their words still have no answer)
                asked["state"] = "lost"
            if requested:  # The first attempt removed these words from the running chat.
                if row and not recorded_approval:
                    asyncio.get_running_loop().create_task(self._unsaid(history_id, history_text, self.last_said, row))
            elif done not in ("sent", "silent") or asked and done == "silent":
                log.warning("a reply was not sent (%s): %s", done, why)
                asyncio.get_event_loop().create_task(self._unsaid(item, reached, parts[0]["first"] if cut else 0.0, row))
        receipt = Receipt({"sent": "delivered", "failed": "undelivered", "partial": "cut"}.get(done, done),
                          reached if done in ("sent", "partial") else "", [e.get("message_id") for e in went], why)
        self.outcomes[item] = receipt
        for old in list(self.outcomes)[:-200]:
            self.outcomes.pop(old, None)
        if (future := self.settled.pop(item, None)) is not None and not future.done():
            future.set_result(receipt)

    async def _unsaid(self, item: str, reached: str = "", began: float = 0.0, row: int | None = None) -> None:
        """A reply that never reached him leaves her context: she never believes she said it. One half sent keeps
        only the messages that went, so she knows what he saw; one cut short before it was hers (stopped hard, or by a
        restart) comes into it with them, at the time it began. A saved message comes back when delivered."""
        chat = self.queen.chat_ctx.copy()
        if any(i.type == "message" and i.id == item for i in chat.items):
            if reached:
                for i in chat.items:
                    if i.type == "message" and i.id == item:
                        i.content = [reached]
            else:
                chat.items[:] = [i for i in chat.items if i.type != "message" or i.id != item]
            await self.queen.update_chat_ctx(chat)
        elif reached and began:
            # On restart the record may already be in context under a new live id.
            if row and any(i.type == "message" and i.extra.get("memory_row") == row for i in chat.items):
                return
            kept = {"memory_row": row, "memory_digest": life.row_ref(row)["digest"]} if row else {}
            chat.add_message(role="assistant", content=[reached], id=item, created_at=began, extra=kept)
            await self.queen.update_chat_ctx(chat)

    async def _outcome(self, item: str) -> Receipt:
        """A missing entry has a limit. An outstanding one still owns its receipt through sleep and loss of internet."""
        if item in self.outcomes:
            return self.outcomes[item]
        future = self.settled.setdefault(item, asyncio.get_running_loop().create_future())
        while True:
            try:
                return await asyncio.wait_for(asyncio.shield(future), RECEIPT_CHECK)
            except TimeoutError:
                with contextlib.suppress(OSError, ValueError):
                    with jobs._locked(OUTBOX, list, read_only=True) as out:
                        if not any(e["item"] == item and not e.get("settled") for e in out):
                            return self.outcomes.get(item) or Receipt("unknown", why="no outcome from Telegram in time")

    async def _receipt(self, speech) -> Receipt:
        """For the Queen: what became of one reply here (core of "told": a result is told only once every message of
        it is sent to its owner's chat)."""
        began = self._cut_items(speech.id)
        if speech.interrupted and not began:  # (cut short before any message of it was finished: never sent)
            return Receipt("cut")
        if speech.id in self.written:  # a tool call written as text in place of telling it: nothing went out
            self.written.discard(speech.id)
            return Receipt("undelivered", why="a tool call written as text")
        items = [i.id for i in speech.chat_items if i.type == "message" and i.role == "assistant" and (i.text_content or "").strip()]
        items += [item for item in began if item not in items]
        items += self.tool_items.pop(speech.id, [])  # (a voice note or words put in the chat: counted once sent)
        if not items:
            return Receipt("delivered") if _presented(speech) else Receipt("silent")
        receipts = [await self._outcome(item) for item in items]
        if all(r.state == "delivered" for r in receipts):
            return Receipt("delivered", " ".join(r.words for r in receipts), [i for r in receipts for i in r.ids])
        if not any(r.state in ("unknown", "refused", "undelivered") for r in receipts):  # (some of it went: he saw that)
            return Receipt("cut", " ".join(r.words for r in receipts if r.words), [i for r in receipts for i in r.ids],
                           next((r.why for r in receipts if r.why), ""))
        worst = next(r for r in receipts if r.state in ("unknown", "refused", "undelivered"))
        return Receipt(worst.state, why=worst.why)

    async def _recover(self, job: dict) -> None:
        """A result this channel was telling when it last stopped: its messages, kept in the outbox, decide."""
        telling = job.get("telling") or {}
        def kept() -> list[dict]:
            out = json.loads(OUTBOX.read_text()) if telling.get("speech") and OUTBOX.exists() else []
            return [e for e in out if e.get("speech") == telling["speech"] and e["state"] != "replaced"]
        mine = kept()
        if not mine and telling.get("channel") != CHANNEL:  # (told somewhere else: nothing of it stands here)
            return await Queen.recover(self.queen, job)
        while any(e["state"] in ("pending", "sending") or e.get("open") for e in mine):  # (_reconcile closes it)
            await asyncio.sleep(2)
            mine = kept()
        if any(e.get("cut") for e in mine) and not any(e["state"] == "unknown" for e in mine):
            # (it stopped while she was still writing it: told again from there, as any telling cut short)
            self.queen._cut(job["job_id"], job.get("version"), job.get("result", ""),
                            "\n\n".join(unbroken(e["text"]) for e in mine if e["state"] == "sent"))
        elif mine and all(e["state"] == "sent" for e in mine):
            words = unbroken(next((e.get("kept") for e in mine if e.get("kept")), ""))
            await self.queen.resettle({**job, "telling": {**telling, "state": "delivered", "words": words,
                                                          "ids": [e.get("message_id") for e in mine]}})
        elif not any(e["state"] in ("sent", "unknown") for e in mine):  # (none of it left, or it stopped before a message
            # of it was finished, which is kept here before it goes: told anew, as any other that did not reach them)
            await self.queen._settle(job["job_id"], job.get("version"), job.get("result", ""), None,
                                     Receipt("undelivered", why=next((e.get("why") for e in mine if e.get("why")), "")))
        else:
            jobs.mark(job["job_id"], job.get("version"), telling={**telling, "state": "unknown",
                                                                  "why": "not known to have been sent"})

    def _greet_later(self, pause: float = 30) -> None:
        """After a pause here, the next call's first line is written by her own mind (brain/greeting.py), in its own
        process: a call made after this chat opens with it at once."""
        if self.greeting is not None and not self.greeting.done():
            self.greeting.cancel()

        async def later() -> None:
            await asyncio.sleep(pause)
            from brain import greeting
            greeting.soon()
        self.greeting = asyncio.get_event_loop().create_task(later())

    async def _receive(self, what: str, file_id: str, name: str, size: int, mime: str) -> dict:
        """A file he sent, kept whole on this Mac (state/inbox/<day>/, untracked) for her and her Workers
        (core/attachments.keep: a message Telegram delivers again is the file already kept), or why it could not be:
        Telegram lets a bot download only DOWNLOAD_LIMIT."""
        def missed(why: str, tries: int, notice: str, final: bool = False) -> dict:
            note("not_received", what=what, name=name, size=size, tries=tries, why=why)
            return {"name": name, "what": what, "error": notice, "final": final}

        other = "Please send it in Viventium AI's chat on the Mac"
        if size > DOWNLOAD_LIMIT:
            next_step = "Please send it in smaller parts" if size > attachments.MAX_BYTES else other
            return missed(f"over the limit of {DOWNLOAD_LIMIT} bytes", 0,
                          f"It's too large for Telegram to send here. {next_step}", final=True)
        try:
            data = await self.bot.download(file_id, expected_size=size)
        except Exception as e:
            tries = getattr(e, "tries", 1)
            why = str(e)[:160] if isinstance(e, NotReceived) else type(e).__name__
            if getattr(e, "refused", False) and not size:
                return missed(why, tries, f"Telegram could not send it. {other}", final=True)
            notice = e.notice if isinstance(e, NotReceived) else ""
            return missed(why, tries, notice or "Telegram could not send it")
        tries = getattr(data, "tries", 1)
        try:
            ref = await asyncio.to_thread(attachments.keep, data, name, mime, CHANNEL)
        except Exception as e:
            return missed(type(e).__name__, tries, "It could not be saved on this Mac")
        note("received", what=what, name=ref["name"], type=ref["type"], bytes=ref["bytes"], size=size, tries=tries)
        return ref

    @staticmethod
    def _documents() -> Path:
        return OUTBOX.with_name("telegram-documents.json")

    def _queue_worker_files(self, refs: dict[str, list[dict]]) -> bool:
        """Keep the offered IDs separate from text receipts until Telegram accepts their bytes."""
        if not self.chat_id:
            return False
        told, whole = self._told_in(refs), True
        with jobs._locked(self._documents()) as entries:
            for candidates in refs.values():
                ref = candidates[0]
                entry = entries.setdefault(ref["id"], {"state": "offered", "chat": self.chat_id})
                if entry["chat"] != self.chat_id:  # (another chat's: it stays owed, the others go)
                    whole = False
                    continue
                if entry["state"] == "offered":
                    entry.update(state="pending", tries=0, ref=ref, candidates=candidates)
                    if told:
                        entry["told"] = told
        self._start_worker_files()
        return whole

    @staticmethod
    def _told_in(refs: dict[str, list[dict]]) -> int:
        """Telegram's id of the one message of hers that told the work this one file is of, from what the job keeps of its
        telling; 0 for none, for several messages or for several files."""
        digest = next(iter(refs.values()))[0].get("sha256") if len(refs) == 1 else None
        told = [t for job in (jobs.peek().values() if digest else ()) if (t := job.get("telling") or {}).get("channel") == CHANNEL
                and t.get("state") == "delivered" and any(d.get("sha256") == digest for d in job.get("deliverables") or [])]
        ids = max(told, key=lambda t: t.get("at") or 0)["ids"] if told else []
        return ids[0] if len(ids) == 1 and ids[0] else 0

    async def _as_caption(self, message: int, chat: int) -> str | None:
        """Her message as the caption of the picture it tells of (nothing is made up for one), and from now on it holds a
        picture: never a second one, which would take the first one's place. None where the picture goes by itself: another
        message of hers came after it, it is a voice note or a notice, or longer than a caption may be."""
        with jobs._locked(OUTBOX, list) as out:
            # (the last in order: one behind it that may have arrived, its answer lost, counts as well)
            newest = next((e for e in reversed(out) if e.get("chat") == chat and e["state"] in ("sent", "sending", "unknown")), {})
            if newest.get("message_id") != message or newest["kind"] != "text" or newest.get("picture") \
                    or len(readable(shown(newest["text"])).encode("utf-16-le")) > 2 * 1024:
                return None
            newest["picture"], words = True, newest["text"]
        links = await _file_links(words)
        return markdown_to_html(words, link=links, alone=getattr(links, "alone", None))

    def _retry_worker_files(self, *, automatic=False) -> None:
        # A clock tick makes no promise that the connection is back. A delivered reply does.
        path = self._documents()
        if not path.exists():
            return
        released = False
        try:
            with jobs._locked(path) as entries:
                if self._files_wait(entries):
                    return
                for entry in entries.values():
                    if entry["state"] == "retry" and entry["chat"] == self.chat_id:
                        entry.update(state="pending", automatic=automatic)
                    released |= entry["state"] == "pending" and entry["chat"] == self.chat_id
        except (OSError, ValueError) as error:
            log.warning("document retry could not be released (%s)", type(error).__name__)
            return
        if released:
            self._start_worker_files()

    def _files_wait(self, entries: dict) -> bool:
        """Telegram's limit on one file holds for every file of this chat."""
        return any(e["chat"] == self.chat_id and e.get("next", 0) > time.time() for e in entries.values())

    def _start_worker_files(self) -> None:
        if self.chat_id and (self.document_task is None or self.document_task.done()):
            self.document_task = asyncio.create_task(self._worker_files())

    def _recover_worker_files(self) -> None:
        path = self._documents()
        if not path.exists():
            return
        with jobs._locked(path) as entries:
            for identifier, entry in entries.items():
                if entry["state"] == "sending":
                    if life.row_of_item(f"worker-document-{identifier}"):
                        entry["state"] = "sent"
                    else:
                        entry.update(state="unknown", notice="Telegram did not confirm delivery.")
        self._document_notices()
        self._retry_worker_files(automatic=True)
        self._start_worker_files()

    def _document_notices(self) -> None:
        with jobs._locked(self._documents()) as entries:
            for identifier, entry in entries.items():
                if entry["chat"] == self.chat_id and (problem := entry.get("notice")):
                    name = " ".join(Path(entry["ref"]["path"]).name.splitlines())
                    self._enqueue(f"document-notice-{identifier}-{entry['state']}", None, f"{name}: {problem}", plain=True)
                    entry.pop("notice")

    async def _worker_files(self) -> None:
        """One file after the other, each with its own time. A hung one holds neither the text sender nor the Queen."""
        path = self._documents()
        while path.exists() and self.chat_id:
            entries = json.loads(path.read_text())
            entry = next((e for e in entries.values() if e["chat"] == self.chat_id and e["state"] == "pending"), None)
            if entry is None or self._files_wait(entries):
                return
            try:
                await self._worker_document(entry, asyncio.get_running_loop().time() + DOCUMENTS_WITHIN)
            except Exception as error:  # noqa: BLE001 (the queue could not be written, a full disk: it is still pending)
                log.warning("a file could not be sent yet (%s)", type(error).__name__)
                await asyncio.sleep(KEEP_AGAIN)

    async def _worker_document(self, entry: dict, deadline: float) -> None:
        ref = entry["ref"]
        identifier, tries = ref["id"], entry["tries"]
        state, problem = "failed", ""
        content = None
        uploading, later, waits, since = False, 0.0, entry.get("waits", 0), entry.get("since", 0)
        try:
            async with asyncio.timeout_at(deadline):
                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError
                ref, content = await asyncio.to_thread(attachments.available_worker_file, entry.get("candidates") or [ref])
                if self.chat_id != entry["chat"]:
                    return
                with jobs._locked(self._documents()) as entries:
                    entry = entries[identifier]
                    entry.update(state="sending", ref=ref)
                uploading = True
                tries += 1
                name = Path(ref["path"]).name
                await self._file_out(self.bot.call, name, content, entry["chat"], entry.get("told") or 0,
                                     as_file=bool(entry.get("as_file")))
                state = "sent"
                note("sent", file=name)
        except attachments.WorkerFileChanged:
            problem = "The file changed after the Worker finished. It was not sent."
        except TimeoutError:
            tries += not uploading
            state = "unknown" if uploading else "retry" if tries < 2 else "failed"
            problem = ("The upload timed out. Telegram did not confirm delivery." if uploading else
                       "The upload did not start in time.")
        except (TelegramError, *NOT_SENT) as error:
            if limited := getattr(error, "code", 0) == 429:  # (no outage: its wait spends no try, and has an end)
                later = time.time() + (error.wait or FILE_AGAIN * 2 ** waits)
                tries, waits = tries - 1, waits + 1
            elif passes(error) or entry.get("automatic") and not getattr(error, "code", 0):
                tries -= 1  # its server error, or an outage on the clock, must not spend the last try
                if passes(error) and time.time() - (since := since or time.time()) >= FILE_WITHIN:
                    tries = 2
            state = "retry" if tries < 2 and waits <= FILE_WAITS else "failed"
            if state == "failed":
                problem = f"Telegram could not accept the file{'' if limited or since else ' after two tries'}."
        except (OSError, ValueError, RuntimeError, httpx.HTTPError):
            if uploading:
                state, problem = "unknown", "Telegram did not confirm delivery."
            elif content is not None:
                raise  # the file was ready, but the queue write failed. It stays pending (_worker_files).
            else:
                problem = "The Worker file is unavailable."

        def keep():
            if state == "sent":
                relationship.append("assistant", attachments.link(ref), channel=CHANNEL, call_id=CHANNEL, files=[ref],
                                    item=f"worker-document-{identifier}", once=True)
            with jobs._locked(self._documents()) as entries:
                entries[identifier].update(state=state, tries=tries, waits=waits, since=since, next=later,
                                           **({"notice": problem} if problem else {}))
                entries[identifier].pop("automatic", None)
            if problem:
                self._document_notices()

        await self._keep_receipt(keep)

    async def _file_out(self, send, name: str, content: bytes, chat: int, told: int = 0, *, as_file: bool = False) -> None:
        """One file of hers out: a picture as a picture in the chat, everything else as a document, and a picture too when
        they want it whole (as_file: Telegram makes a smaller JPEG of every photo). told: her message that
        tells of it, which becomes the picture with her words under it (_as_caption); refused, the picture goes by itself.
        A picture Telegram clearly refuses to take as one (its 400: nothing of it arrived) goes as a document at once; after
        anything else it may have arrived, or may pass, so whoever sends it decides as for any file, and it never goes twice."""
        if not as_file and await asyncio.to_thread(photo, content):
            if told and (words := await self._as_caption(told, chat)) is not None:
                try:
                    await send("editMessageMedia", files={"photo": (name, content)}, chat_id=chat, message_id=told, media=json.dumps(
                        {"type": "photo", "media": "attach://photo", "caption": words, "parse_mode": "HTML"}))
                    return
                except TelegramError as error:
                    if error.code != 400:
                        raise
                    log.warning("a picture goes beside the words that tell of it (%s)", str(error)[:120])
            try:
                await send("sendPhoto", files={"photo": (name, content)}, chat_id=chat)
                return
            except TelegramError as error:
                if error.code != 400:
                    raise
                log.warning("a picture goes as a document (%s)", str(error)[:120])
        await send("sendDocument", files={"document": (name, content)}, chat_id=chat)

    async def _send_document(self, ref: dict, content: bytes, *, first: bool, as_file: bool = False) -> str:
        name = Path(ref["path"]).name
        if not self.chat_id:
            raise ToolError("Nobody has messaged this bot yet: there is no chat to send it to.")
        try:
            await self._file_out(self.bot.send, name, content, self.chat_id, as_file=as_file)
        except (httpx.HTTPError, RuntimeError, ValueError) as e:  # never "sent" when it was not (an outage page too)
            raise ToolError(f"{name} could not be sent ({str(e)[:120]}).") from None
        self._retry_worker_files()
        note("sent", file=name)
        relationship.append("assistant", f"(sent the file {name})", channel=CHANNEL, call_id=CHANNEL,
                            files=[ref] if first else None, file_offer="" if first else ref["id"])
        return name

    def _tools(self) -> list:
        """What only a chat can do: send a file, or answer with a voice note when asked."""
        @function_tool()
        async def send_file(ctx: RunContext, path: str, as_file: bool = False) -> ToolResult:
            """Send the user a file from this Mac in the chat: one a Worker made, or one they asked for.

            Use this directly for an existing file with a known exact path, including an older send without an offer ID.

            Args:
                path: The file's full path, as a Worker result or the user gave it.
                as_file: For a picture. It goes as a photo, which Telegram makes smaller; true sends the original, whole.
            """
            try:
                file = Path(path).expanduser()
            except RuntimeError:  # ("~45", "~$report.docx": no such home on this Mac, so no file of it here)
                raise ToolError(f"No file at {path}.") from None
            queen = getattr(self, "queen", None)
            speech = getattr(ctx, "speech_handle", None)
            if isinstance(queen, Queen) and (due := await queen.worker_offer("", speech, str(file.absolute()))):
                return await due_after(file.name, due, as_file)
            if not file.is_file():
                raise ToolError(f"No file at {path}.")
            if file.stat().st_size > attachments.MAX_BYTES:
                raise ToolError(f"{file.name} is over Telegram's 50 MB limit.")
            try:
                ref, content = await asyncio.to_thread(attachments.outgoing_file, path, resolve_path=False)
            except (OSError, ValueError) as error:
                raise ToolError(str(error)) from None
            if isinstance(queen, Queen) and (due := await queen.worker_offer(ref["sha256"], speech)):
                return await due_after(file.name, due, as_file)
            return await send_document(ctx, ref, content, first=True, as_file=as_file)

        async def due_after(name: str, due: dict, as_file: bool) -> ToolResult:
            if as_file:
                def keep():
                    with jobs._locked(self._documents()) as entries:
                        entry = entries.setdefault(due["id"], {"state": "offered", "chat": self.chat_id})
                        if entry["chat"] != self.chat_id or entry["state"] not in ("offered", "pending", "retry"):
                            raise ToolError("This upload can no longer be changed.")
                        entry["as_file"] = True

                try:
                    await asyncio.to_thread(keep)
                except (OSError, ValueError) as error:
                    raise ToolError("The choice to send the original could not be saved.") from error
            return ToolResult(f"{name} is due to go after this reply.", reply_required=True)

        @function_tool(description=ledger.shipped("modes/resend_file"))
        async def resend_file(ctx: RunContext, offered_id: str, as_file: bool = False) -> ToolResult:
            """Send an offered file again.

            Args:
                offered_id: The id of a file already offered in the conversation. Use it to send that exact file again.
                as_file: For a picture. It goes as a photo, which Telegram makes smaller; true sends the original, whole.
            """
            try:
                ref, content = await asyncio.to_thread(attachments.resendable_file, offered_id)
            except (OSError, ValueError) as error:
                raise ToolError(str(error)) from None
            return await send_document(ctx, ref, content, as_file=as_file)

        async def send_document(ctx: RunContext, ref: dict, content: bytes, first=False, as_file=False) -> ToolResult:
            name = await self._send_document(ref, content, first=first, as_file=as_file)
            if (speech := getattr(ctx, "speech_handle", None)) is not None:  # (something of hers reached him: _said)
                self.files_sent.add(speech.id)
            return ToolResult(f"Sent {name}.", reply_required=not await _spoke(ctx))

        return [send_file, resend_file, self._voice_tool(voice_note_text_description())]

    def _voice_tool(self, description: str):
        async def send_voice_note(ctx: RunContext, text: Annotated[str, Field(description=description)]) -> ToolResult:
            """Send explicitly requested audio on Telegram. Ordinary replies are sent automatically
            as text; a request for "messages" alone means text, without this tool. Call this tool for
            a voice note the user asked for, including an active earlier request for voice replies.
            Plain reply text does not send that audio. Incoming voice notes already get automatic
            audio replies."""
            words, direction = delivery.split(text)
            if words != text:  # LiveKit also keeps this call in its tool history and log.
                ctx.function_call.arguments = json.dumps({"text": words}, ensure_ascii=False)
            if not voice_on():  # (the voice switch: no voice of hers on Telegram)
                return ToolResult("Voice notes are switched off for Telegram in Settings: say it in your text reply.",
                                  reply_required=True)
            speech = getattr(ctx, "speech_handle", None)
            key = f"{ctx.function_call.call_id}-voice"
            self._enqueue(key, speech.id if speech is not None else None, words, voice=True, direction=direction,
                          kept="(voice note) " + words_only(words), ends=self._ends(speech))
            if speech is not None:  # (her reply's receipt waits for it: told only once it is sent)
                self.tool_items.setdefault(speech.id, []).append(key)
            return ToolResult("It is going out as a voice note now.", reply_required=False)
        tool = function_tool()(send_voice_note)
        tool._voice_text_description = description
        return tool

    async def _sync_voice_tool(self, _values: dict | None = None) -> None:
        """Give the existing session the voice and prompt in force before it prepares another reply."""
        if not getattr(self.queen, "tools", ()):
            return
        async with self._voice_lock:
            registered = next((t for t in self.queen.tools if t.id == "send_voice_note"), None)
            if registered is None:
                return
            await asyncio.to_thread(live_voice.now)
            description = voice_note_text_description()
            if getattr(registered, "_voice_text_description", None) != description:
                replacement = self._voice_tool(description)
                await self.queen.update_tools([replacement if t is registered else t for t in self.queen.tools])

    async def text(self, text: str, told: str = "") -> Receipt | None:  # put_in_chat: here it is simply a message, in
        # her reply's receipt. told: words shown as they are, told only once Telegram has them (a result's plain notice,
        # Queen._present): kept under that key alone (_recover finds them by it) and their own outcome given back.
        if told:
            self._enqueue(told, told, text, ends=self._ends(None, told))
            return await self._outcome(told)
        key, speech = f"chat-{time.time_ns()}", bq._speech_now(self.queen)
        self._enqueue(key, getattr(speech, "id", None), text, ends=self._ends(speech))
        if speech is not None:
            self.tool_items.setdefault(speech.id, []).append(key)

    async def notice(self, text: str) -> None:
        """Light's own notice (who answers for her mind: Queen._mind_answering), sent as written. Never a row of her
        words: the Queen keeps it in her history once, as Light's notice (before, it was kept twice, and the page showed
        it twice; the second row read back to her mind as her own words)."""
        self._enqueue(f"light-notice-{time.time_ns()}", None, text, plain=True, notice=True)

    async def show_approval(self, text: str, history: str, code: str) -> None:
        owner = telegram_approvals.read(OWNER)
        if not telegram_approvals.enrolled(owner, self.bot.id, self.chat_id, owner.get("owner")):
            return
        self._enqueue(f"worker-approval-{time.time_ns()}", None, text, kept=history, literal=True, asked=code)
        note("shown", text=history)

    async def _adopt(self) -> None:
        """Results nobody owns that this channel may tell (jobs.claim: never while he is on a call that can take them,
        never one asked to be told elsewhere): told here, each once; work still running followed here."""
        if not self.chat_id or getattr(self, "workers", None) is None:  # (no owner yet, or not started yet)
            return
        ready, running = await self.workers.resume(self.queen)
        await self.queen._running(running)
        for job, result in ready:
            self.queen.tell(job, result)

    async def _clock(self) -> None:
        """Listen before the first claim so a job released by a call cannot miss both."""
        rung = asyncio.Event()
        try:
            stop = await jobs.listen(rung.set)
        except OSError:  # The periodic check still takes released jobs.
            log.exception("jobs listen")
            stop = None
        try:
            await self._ticks(rung)
        finally:
            if stop is not None:
                stop()

    async def _ticks(self, rung: asyncio.Event) -> None:
        """Every 20 s: scheduled moments that came due wake the Queen; Workers whose call hung up are
        adopted, and their results told here (a reminder that came due while no bot was connected is one
        of those: core/clock.py). A chat quiet for CHAT_PAUSE becomes an episodic Life summary, as a call
        does at hang-up. And what every always-on process looks after (core/clock.Upkeep): her Life core
        view, the shared CLIs' permissions. With no owner yet there is nobody to tell here: this Mac's app says what is
        done (jobs.awaiting)."""
        while True:
            try:
                self._flush_inbox()
                self.upkeep()
                if self.chat_id:
                    await self._sync_voice_tool()
                    jobs.here(CHANNEL)  # (the channel he can be told on: after a call and a typed chat, core/jobs)
                    if hasattr(clock, "wake_due"):  # the clock's own shared path: the channel he is on takes his moments
                        clock.wake_due(self.queen, CHANNEL)
                    else:
                        for item in schedules.due(dt.datetime.now()):
                            self.queen.wake(item)
                    await self._adopt()
                    self._retry_worker_files(automatic=True)  # (last: a reminder never waits behind a file)
                else:
                    # (the clock's own round: a moment that came is shown on this Mac, as with no bot; the night begins)
                    await asyncio.to_thread(clock.once, dt.datetime.now())
                if self.memory_job is not None and self.memory_job.poll() == 0:  # that summary is in Life
                    self.remembered, self.memory_job = self.memory_for, None
                last = self.last_said
                if last and last > self.remembered and time.time() - last > CHAT_PAUSE and life.life() and not call_live() \
                        and helpers.available() and time.time() - self.memory_tried > 600 \
                        and (self.memory_job is None or self.memory_job.poll() is not None):
                    self.memory_for, self.memory_tried = last, time.time()  # a failure is retried in 10 min
                    with log_file("memory.log") as out:  # (this run's own logs, his alone: core/state.py)
                        self.memory_job = subprocess.Popen([sys.executable, "-m", "core.life", "summary", CHANNEL],
                                                           cwd=ROOT, stdout=out, stderr=out, stdin=subprocess.DEVNULL)
            except Exception:
                log.exception("clock")
            # A handoff wakes only job adoption. It never puts the reminder clock off; a moment that comes before the next
            # whole round, or is set meanwhile, or whose notice is late, has a look of its own.
            whole = time.monotonic() + 20
            while (left := whole - time.monotonic()) > 0:
                rest = await asyncio.to_thread(schedules.rest, left)
                try:
                    await asyncio.wait_for(rung.wait(), rest)
                except TimeoutError:
                    if self.chat_id and time.monotonic() < whole:
                        try:
                            clock.wake_due(self.queen, CHANNEL)
                        except Exception:
                            log.exception("clock")
                    continue
                rung.clear()
                try:
                    await self._adopt()
                except Exception:
                    log.exception("adopting released jobs")


RESTING = ("Viventium AI is resting: it was quit on your Mac. What you write here waits, and is answered when you open it "
           "again.")


async def resting(bot: Bot) -> bool:
    """His own Quit (./vx down: the menu bar's Quit): his paired chat is told plainly that Viventium rests, and that what he
    writes waits (Telegram holds it; it is read at the next start). Never on a restart, which never runs this.
    Without it, a message to a resting Viventium gets only silence. True when it was sent."""
    owner = telegram_approvals.read(OWNER)
    chat = owner.get("chat")
    if not telegram_approvals.owns(owner, bot.id, chat, owner.get("owner")):
        return False
    try:
        async with asyncio.timeout(8):  # (Quit is never held up by Telegram)
            await bot.call("sendMessage", chat_id=chat, text=RESTING)
        return True
    except Exception as error:  # noqa: BLE001 (no connection, a refusal: Quit goes on)
        log.info("the resting notice was not sent: %s", type(error).__name__)
        return False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("No TELEGRAM_BOT_TOKEN (Keychain item viventium-light/telegram_bot_token): add the bot in Settings, Channels.")
    if sys.argv[1:] == ["--resting"]:
        sys.exit(0 if asyncio.run(resting(Bot(token))) else 1)
    asyncio.run(Telegram(Bot(token)).run())


if __name__ == "__main__":
    main()
