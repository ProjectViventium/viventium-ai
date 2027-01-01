"""Her memory tools, the same on every channel (a call, the typed chat, Telegram): recall what she keeps, correct it,
forget it, and undo a change. The work is core/memory.py's; the memory page (settings/memory.py) makes the same
changes on screen, so a change made either way is the same change, listed once.

A change writes one line to her private change list and nothing else: his own notes are never edited by it (deleting
from them is a separate request, an ordinary hand-off to a Worker). A change is made only in a reply to a turn of his:
the tools themselves refuse in any reply she starts herself (a result, a beat, a woken reminder, a clock or a routine
reply), asked of the Queen once here (turn_words), never by a list of replies kept elsewhere (the clock's
and routines' replies, and the in-place and late replies, had no such list).
"""
import asyncio
import contextlib
import logging
import os
import re
import time

from livekit.agents import RunContext, function_tool, llm
from pydantic import ValidationError

from core import life, memory

log = logging.getLogger("viventium.memory")
# Nothing on her reply path waits unbounded (a reply hung past the lane's 240 s): a memory call
# gives way after these seconds, and she answers without it (it may still finish in its own thread).
RECALL_WAIT = float(os.environ.get("MEMORY_RECALL_WAIT", "4.5"))  # (her words and record may take all but FAR_ROOM)
FAR_ROOM = 0.5  # s of RECALL_WAIT kept past the words' far limit, for writing the result
# The deadline of her search by meaning, from the tool's start through its written result: what it found by then
# is given, and if it did not finish that is said. Her words and her record always finish (core/memory.WORDS_FAR).
RECALL_DEADLINE = float(os.environ.get("MEMORY_RECALL_DEADLINE", "0.85"))
CHANGE_WAIT = float(os.environ.get("MEMORY_CHANGE_WAIT", "12"))
RECALL_LATE = ("Their memory did not answer in time just now, so nothing from it is here: answer from this "
               "conversation, and if it matters tell them you could not look in their memory just now; never guess "
               "what it holds.")
WRITE_WAIT = float(os.environ.get("MEMORY_WRITE_WAIT", "10"))  # s more, for a change whose write has begun
NOT_MADE = ("Their memory was too slow just now, so nothing was changed: tell them you could not make the change just now "
            "and to ask again in a moment; never say it was done.")
MAYBE_MADE = ("Their memory was slow writing it, so it may have been kept: tell them it may be done, and that the Memory "
              "page shows whether it is; never say it was not done, and never make it again now.")
STILL_WRITING = ("Their memory is still writing the change before this one, so nothing was changed now: tell them to ask "
                 "again in a moment; never say it was done.")
CHANGED = "Their memory has changed since this was read. Look again if you need it."
KEPT = "Kept. It is done: never make this change again. Tell them so in a few words."
_pending: asyncio.Future | None = None  # (a change whose write was slow: the next change or undo waits for it first)
_pending_ask: tuple | None = None  # (what that slow change was asked: the tool's function and its first argument)


class ReplyGuard:
    """The page can refresh the chat in place while the answer is still in flight."""
    def __init__(self, chat_ctx, speech=None):
        self.speech = speech
        self.path = life.ledger_file()
        self.seen = self.revision()
        self.tool = self.stopped = self.overtaken = False
        self.said, self.gone = "", []
        self.read(chat_ctx)

    def read(self, chat_ctx):
        self.rows, self.text = set(), []
        for item in getattr(chat_ctx, "items", ()):
            extra = getattr(item, "extra", None) or {}
            self.rows.add(extra.get("memory_row"))
            self.rows.update(r["row"] for r in (extra.get("rows") or ()) if isinstance(r, dict) and "row" in r)
            self.text.append(getattr(item, "text_content", "") or getattr(item, "output", "") or "")

    def revision(self):
        try:
            st = self.path.stat()
            return st.st_mtime_ns, st.st_size
        except FileNotFoundError:
            return (0, 0)
        except OSError:
            return None

    def current(self, piece=""):
        if self.stopped:
            return False
        if getattr(self.speech, "_forgetting", False) and not self.tool:
            return self.finishing(piece if isinstance(piece, str) else "")
        now = self.revision()
        if now is not None and self.seen is not None:
            if now == self.seen:
                return True
            try:
                for change in life._read_ledger(self.path, self.seen[1] if now[1] > self.seen[1] else 0):
                    if change["kind"] != "forget":
                        continue
                    if any(r["row"] in self.rows for k in ("messages", "rows") for r in change.get(k, ())):
                        break
                    if (words := change.get("words")) and any(
                            life.holds(text, words) for text in (piece, *self.text) if isinstance(text, str)):
                        break
                else:
                    self.seen = now
                    return True
            except life.Unreadable:
                pass
        return self.withdraw()

    def finishing(self, piece):
        """A reply that makes a change of its own finishes it and says so. Where another change takes out what it was asked
        with, its step is asked again without that (until_forgotten), and none of those words leave it."""
        now = self.revision()
        try:
            if now is None or self.seen is None:
                raise life.Unreadable
            if now != self.seen:
                for change in life._read_ledger(self.path, self.seen[1] if now[1] > self.seen[1] else 0):
                    if change["kind"] == "forget":
                        words = change.get("words") or ""
                        self.gone.append(words)
                        if any(r["row"] in self.rows for k in ("messages", "rows") for r in change.get(k, ())) \
                                or any(life.holds(text, words) for text in self.text if isinstance(text, str)):
                            self.overtaken = True
                self.seen = now
        except life.Unreadable:
            return self.withdraw()
        self.said += "" if self.overtaken else piece  # (what came of an overtaken step from here on is never given)
        said = getattr(self.speech, "_before_sound", "") + self.said
        return not any(life.holds(said, words) for words in self.gone) or self.withdraw()

    def withdraw(self):
        self.stopped = True
        if self.speech is not None:
            self.speech._before_sound = ""
            if not self.tool:
                if not self.speech.interrupted:
                    self.speech._withdrawn = True
                self.speech.interrupt(force=True)
        return False


def reply_current(settings, speech):
    guard = getattr(settings, "_reply_guard", None) or getattr(speech, "_reply_guard", None)
    return guard is None or guard.current()


async def until_forgotten(stream, chat_ctx=None, *, guard=None, again=None):
    """A memory change requested by this tool step must finish its own calls. again: the same step asked once more, without
    what another request took out meanwhile (ReplyGuard.finishing)."""
    guard = guard or ReplyGuard(chat_ctx)
    called = False
    while stream is not None:
        async with contextlib.aclosing(stream):
            if not guard.current():
                return
            async for chunk in stream if not guard.overtaken else _nothing():
                delta = getattr(chunk, "delta", None)
                calls = getattr(delta, "tool_calls", None) or ()
                if any(call.name == "memory_forget" for call in calls):
                    guard.tool = True
                    if guard.speech is not None:
                        guard.speech._forgetting = True
                    if not guard.stopped:
                        yield chunk  # Another change never drops their own request to forget.
                        continue
                if not guard.current(chunk if isinstance(chunk, str) else getattr(delta, "content", "")):
                    return
                if guard.overtaken:
                    break
                called = called or bool(calls)
                yield chunk
        if guard.overtaken and (called or again is None):  # (what it called is begun: never a second time)
            guard.withdraw()
        stream = again() if guard.overtaken and not guard.stopped else None


async def _nothing():
    return
    yield


async def _within(wait: float, fn, *args):
    """A memory call in its own thread, given way after `wait` seconds: None when it did not answer by then."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, *args), wait)
    except asyncio.TimeoutError:
        log.warning("memory %s gave way after %.1f s: her reply goes on without it", getattr(fn, "__name__", "call"), wait)
        return None


async def _change(fn, *args) -> dict | str:
    """A change made for her: made and said so, or not made (a forget she called "not made" was kept a
    second later). Its write begins before CHANGE_WAIT runs out, or never (core/life.Turn, asked under the change list's
    lock); once it has begun she waits for its receipt, WRITE_WAIT more at most, then says it may have been kept (the
    next change or undo waits for it under that lock, never acts on another)."""
    global _pending, _pending_ask
    from core import life
    if _pending is not None:
        if not _pending.done():  # (never acts on another while that one may still be kept)
            try:
                await asyncio.wait_for(asyncio.shield(_pending), WRITE_WAIT)
            except asyncio.TimeoutError:
                return STILL_WRITING
            except Exception:  # noqa: BLE001  (it ended, whatever its end: its own receipt was said already)
                pass
        done, ask = _pending, _pending_ask
        _pending = _pending_ask = None
        # The same ask again once that slow one has ended ("put it back", said twice while it wrote): that one's
        # receipt, never a second change (before, a repeated "put it back" took the change before it).
        if ask == (fn, args[:1]) and not done.cancelled() and done.exception() is None:
            return done.result()
    turn = life.Turn(CHANGE_WAIT)
    task = asyncio.ensure_future(asyncio.to_thread(memory.within_turn, turn, fn, *args))
    try:
        return await asyncio.wait_for(asyncio.shield(task), CHANGE_WAIT)
    except asyncio.TimeoutError:
        if turn.give_up() != "writing":
            log.warning("memory %s gave way before its write: nothing was changed", getattr(fn, "__name__", "change"))
            return NOT_MADE
    try:
        return await asyncio.wait_for(asyncio.shield(task), WRITE_WAIT)
    except asyncio.TimeoutError:
        log.warning("memory %s: its write is slow; it may have been kept", getattr(fn, "__name__", "change"))
        _pending, _pending_ask = task, (fn, args[:1])
        return MAYBE_MADE

CHANGING = {"memory_correct", "memory_forget", "memory_undo"}  # (never in a reply she starts herself)
NOT_HIS_TURN = ("Nothing was changed: her memory changes only when the user asks for it in their own turn, and this "
                "reply answers none.")


def his_turn(ctx: RunContext) -> bool:
    """Whether the reply this tool runs in answers a turn of his (the Queen's turn_words of it). No conversation at all
    (a direct call, as the memory page's own changes are) is his; a Queen that cannot tell is not."""
    queen = getattr(getattr(ctx, "session", None), "current_agent", None)
    if queen is None:
        return True
    words = getattr(queen, "turn_words", None)
    if not callable(words):
        return False
    try:
        return bool(words(getattr(ctx, "speech_handle", None)))
    except Exception:  # noqa: BLE001  (unknown source, so do not attribute it to the user)
        return False


def stands(ctx: RunContext) -> None:
    """Called where a tool has really kept or changed something for them: marked on the reply it runs in, so that "Ask
    again" is never said behind it when her mind fails after it (brain/queen.mind_silent_words). A refusal or a look marks
    nothing."""
    with contextlib.suppress(AttributeError):  # (no reply it runs in: a direct call, as the memory page's own)
        ctx.speech_handle._stands = True


def _note(ctx: RunContext, action: str, receipt: dict) -> None:
    """What the turn log keeps of a change: which, and how many places (never the words themselves)."""
    if receipt.get("ok") or receipt.get("maybe"):
        stands(ctx)
    queen = getattr(getattr(ctx, "session", None), "current_agent", None)
    record = getattr(queen, "record", None)
    if callable(record):
        record("memory", action=action, ok=bool(receipt.get("ok")), id=receipt.get("id", ""),
               places=len(receipt.get("passages", [])))


def _call(ctx: RunContext) -> str:
    """The conversation a change is made in."""
    return str(getattr(getattr(getattr(ctx, "session", None), "current_agent", None), "call_id", "") or "")


def _now(ctx: RunContext) -> set[int]:
    """The rows of his own words in this turn (his messages after her last reply, as the channel kept them): a look
    offers them last, after every earlier place, never leaves them out ("My door code is 1234. Actually,
    forget that I told you my code." is held only there), and never offers them alone while an earlier message holds
    the words (GPT-6.1 Sol: "forget what I said about the swim class's new time" had found only that very
    request)."""
    chat = getattr(getattr(getattr(ctx, "session", None), "current_agent", None), "chat_ctx", None)
    rows: set[int] = set()
    for item in reversed(list(getattr(chat, "items", ()))):
        if getattr(item, "type", "") != "message":
            continue
        if item.role == "assistant":
            break
        if item.role == "user" and (row := (getattr(item, "extra", None) or {}).get("memory_row")):
            rows.add(int(row))
    return rows


def _list(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in (text or "").split(",") if part.strip())


@function_tool()
async def recall(ctx: RunContext, question: str, only: str = "", words: str = "") -> str:
    """Search what you keep of the user: their Life memory (their notes, people, plans, summaries of
    past conversations) and the conversation record (every message between you, on every channel,
    as it stands now). The messages shown now are not all of it. Before answering a question about
    their life or your past conversations, or saying you don't remember, ask here. General ideas,
    drafts or advice need no search just to be more personal.

    Args:
        question: What you want to know, as a plain question, e.g. "What did they say about Ferdinand's
            new flat, and when do they move in?". The search reads its meaning.
        only: Only when they say where to look ("only in my plans"): those Life folders, comma-separated,
            e.g. "Plans". Usually empty.
        words: Exact words to find too, when you know some (a name, a place), e.g. "Maple Street dentist".
            Usually empty.
    """
    # (each half inside the wait, so what one found is given when the other is slow: core/memory._search)
    queen = getattr(getattr(ctx, "session", None), "current_agent", None)
    now = _now(ctx)
    carried = getattr(queen, "_carried", set()) - now
    found = await _within(RECALL_WAIT, memory.search, question, _list(only), RECALL_DEADLINE, words.strip(), now | carried,
                          max(0.1, RECALL_WAIT - FAR_ROOM), carried)
    return RECALL_LATE if found is None else found


@function_tool()
async def memory_correct(ctx: RunContext, correction: str, passages: str = "", old: str = "", replaces: str = "") -> str:
    """When the user says something you remember is wrong ("no, my brother lives in Valencia now"): from
    now on you go by their correction. Their own notes are not changed. Then tell them in a few words.

    Args:
        correction: What is true now, in their words, e.g. "Robin lives in Valencia now".
        passages: Where the old version is, as recall or a look showed it: the file and line, e.g.
            "People/Robin.md:3" or "conversation-2026-10-02-3f9a2b:7" (a past conversation, by the name recall
            gives it), or the full row:<n>:<digest> from a look for a conversation message, comma-separated.
            Without them a look comes back first, for you to name them.
        old: The old words there, e.g. "lives in Seville". Optional.
        replaces: When they correct an earlier correction again: its change id. Usually empty.
    """
    if not his_turn(ctx):
        return NOT_HIS_TURN
    receipt = await _change(memory.correct, old, correction, _list(passages), "voice", _call(ctx),
                            replaces.strip(), None, _now(ctx))
    if isinstance(receipt, str):
        return receipt
    _note(ctx, "correct", receipt)
    return memory.told(receipt)


def _forget(what, refs, call, now, speech=None, request_words=""):
    """A search hit can be about a detail that only its neighbour actually says."""
    refs = [r.strip("[]()").strip() for r in refs]
    if refs and (root := life.life()) and (memory._reference(root, what) or any(
            ":" not in ref and memory._reference(root, ref) for ref in refs)):
        return memory.forget(what, refs, "voice", call)
    # The request and the answer to it can quote the very detail this tool is taking out.
    row = life.row_of_item(getattr(speech, "_drafted_for", "") or getattr(speech, "_brain_trace_turn_id", ""))
    request = life.row_ref(row) if row else None
    if request and life.holds(life.row_text(row), request_words):
        request["quote"] = request_words
    if request and getattr(speech, "id", None) and callable(getattr(speech, "done", None)):
        request["speech"] = speech.id
        life.answering[speech.id] = speech
    shown, anchors = {}, set()
    for ref in refs:
        if ref.startswith(("row:", "said:")):
            row, why = memory._message(ref)
            if not row:
                return {"ok": False, "why": f"{why} So nothing was changed."}
            shown[ref] = row["digest"]
            anchors.add(row["row"])
        else:
            lines, _, why = memory._passages([ref])
            if why:
                return {"ok": False, "why": why}
            if not lines or not life.holds(lines[0]["text"], what):
                return memory._look_first(what, what, now)
            shown[ref] = life.line_mark(lines[0]["text"])
    if anchors:
        rows = memory.searched()
        if all(n in rows and life.holds(rows[n][1], what) for n in anchors):
            return memory.forget(what, refs, "voice", call, shown, now, request=request)
        receipt = {"ok": False, "look": []}
    else:
        receipt = memory.forget(what, refs, "voice", call, shown, now, request=request)
        if refs or "look" not in receipt or receipt.get("conversation"):
            return receipt
        messages = [p for p in receipt["look"] if p["kind"] == "conversation"]
        if messages and all(life.holds(p["text"], what) for p in messages):
            return receipt
        anchors = {int(p["id"].split(":")[1]) for p in messages}
        rows = memory.searched()
    nearby = {i for n in anchors if n in rows for i in range(n - 2, n + 3)
              if i in rows and rows[i][0].get("call_id") == rows[n][0].get("call_id")}
    # Offer the original alongside a reply quoting a whole message. Only named places can change.
    def words(text):
        return tuple(re.findall(r"\w+", text.casefold()))

    quoted = {key: n for n in sorted(nearby) if rows[n][0]["role"] == "assistant"
              for line in rows[n][1].splitlines() if (key := words(line))}
    if quoted:
        originals = [i for i, (row, text) in rows.items() if row["role"] == "user" and i < quoted.get(words(text), 0)]
        nearby.update(originals[-memory.FROM_MOST:])
    places = sorted(nearby or list(rows)[-6:], key=lambda i: (i in now, i if i in now else -i))
    receipt["look"] = ([memory._said(*rows[i], 0, whole=i in anchors) for i in places]
                       + [p for p in receipt["look"] if p["kind"] != "conversation"])
    receipt["why"] = ("Nothing was changed. Find the detail itself. Call again with its exact words and only the "
                      "full ids that contain them. If unsure, ask one short question without repeating the detail.")
    return receipt


@function_tool()
async def memory_forget(ctx: RunContext, what: str, passages: str = "", request_words: str = "") -> str:
    """When asked to forget a detail, find the messages that actually say it. If unsure, ask one short
    question without repeating it. Confirm only a kept change. Their own notes stay as written (deleting
    from them is a separate request, for a Worker).
    After a clarification, also name the earlier request's row, calling separately for its own words if different.

    Args:
        what: The words of what to forget, as they are written, e.g. "the retirement dinner".
        request_words: The words of this request that go too, copied exactly, so that the rest still says what they mean.
            Does the request also tell you how it is now? Then the new fact needs its name: give only the old value
            ("Forget the gate code 7710, it is 8821 now": "7710"), or '' if no old value stands there ("Forget my
            address, it is Hill Road 2 now": ''). Otherwise copy the whole phrase that names it (e.g. "what I told
            you about my sister"), never a bare name or a pointing word, without the instruction to forget or any
            other question, or '' if they do not name it.
        passages: Where it is, as recall or a look showed it: the file and line, e.g.
            "Plans/Retirement.md:4" or "conversation-2026-10-02-3f9a2b:7" (a past conversation, by the name recall
            gives it), or the full row:<n>:<digest> recall or a look gives a message of the conversation (name
            those too: a message that said it keeps it), comma-separated;
            for a whole past conversation, its name (an older one first gives back its messages, with one
            all:<mark> that names them all). Without them nothing is kept yet: a look comes back,
            for you to name them.
    """
    if not his_turn(ctx):
        return NOT_HIS_TURN
    try:
        receipt = await _change(_forget, what.strip(), _list(passages), _call(ctx), _now(ctx),
                                getattr(ctx, "speech_handle", None), (request_words or "").strip())
    except life.Unreadable:
        return "The conversation could not be checked. Do not confirm a change."
    if isinstance(receipt, str):
        return receipt
    # A recall gives the full id. The chat carries row numbers, including neighbours
    # offered only for context, so check the words before stopping a draft on that basis.
    refs = [p for p in receipt.get("look", ()) if p.get("kind") == "conversation"]
    if refs:
        queen = getattr(getattr(ctx, "session", None), "current_agent", None)
        for speech in list(getattr(queen, "_writing", ())):
            if speech is getattr(ctx, "speech_handle", None):
                break  # Later questions already carry this request. The saved change still guards them.
            guard = getattr(speech, "_reply_guard", None)
            if guard and not guard.tool and not getattr(speech, "_forgetting", False) and not speech.done() and any(
                    (int(p["id"].split(":")[1]) in guard.rows and life.holds(p["text"], what.strip()))
                    or any(p["id"] in text for text in guard.text if isinstance(text, str)) for p in refs):
                guard.withdraw()
    _note(ctx, "forget", receipt)
    return memory.told(receipt)


@function_tool()
async def memory_undo(ctx: RunContext, change: str = "") -> str:
    """Undo a change to your memory when the user asks ("no, put that back"): the last one, or the one
    whose change id an earlier answer gave.

    Args:
        change: The change id, or empty for the last change.
    """
    if not his_turn(ctx):
        return NOT_HIS_TURN
    receipt = await _change(memory.undo, change, "voice", _call(ctx))
    if isinstance(receipt, str):
        return receipt
    _note(ctx, "undo", receipt)
    return memory.told(receipt)


def _with_quote(tool):
    """Ask for an explicit quote, even when empty. Calls made with the earlier schema still work."""
    params = llm.utils.function_arguments_to_pydantic_model(tool).model_json_schema()
    params["additionalProperties"] = False
    params["required"].append("request_words")
    quote = params["properties"]["request_words"]
    quote.pop("default")
    quote["description"] = " ".join(quote["description"].split())

    @function_tool(raw_schema={"name": tool.id, "description": tool.info.description, "parameters": params})
    async def memory_forget(ctx: RunContext, raw_arguments: dict):
        if not his_turn(ctx):
            return NOT_HIS_TURN
        try:
            args = llm.utils.validated_arguments(tool, raw_arguments)
        except (ValueError, TypeError) as e:
            why = "Supply what, passages and request_words as text."
            if isinstance(e, ValidationError):
                why = ", ".join(f"{'.'.join(err['loc'])}: {err['msg']}" for err in e.errors(include_input=False))
            raise llm.ToolError(f"Error parsing arguments for `{tool.id}`: {why}") from None
        return await tool(ctx, **args)
    return memory_forget


TOOLS = [recall, memory_correct, _with_quote(memory_forget), memory_undo]
