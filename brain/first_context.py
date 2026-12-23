"""One local pass beside setup. The existing Life job verifies its own model at each use.
Only an attributed, grounded topic can enter Life. Source text and file names stay out of logs.
"""
import asyncio
import contextlib
import datetime as dt
import fcntl
import json
import os
import time
import unicodedata

from brain import prompts
from core import acquaint, again, life, state

PROMPT = "prompts/light/first_context"
VERIFY = "prompts/light/first_topic"
REVIEW = {"type": "object", "properties": {"ordinary": {"type": "boolean"}, "restricted": {"type": "boolean"}},
          "required": ["ordinary", "restricted"], "additionalProperties": False}
FORMATS = {"markdown", "text", "message-export", "rich-text"}
PASS_BYTES = 8192
FOLDERS = ("Documents", "Desktop", "Downloads")
SOURCES = {"document": "local-note", "message-export": "local-export"}
FILE = life.FIRST_CONTEXT_FILE
WINDOW = 16.0
SETUP_WINDOW = 55.0  # s: beside setup its model can take 0.7 s a token (16 s cut one answer off six times); a note's ticket lasts 60
KEEPING = 1.0  # s: beside setup, the end of that time is for keeping what it read: her page opens right after it
EARLIER_SCAN_MS = 250
ANSWER_WAIT = 5.0  # s: setup starts this job a moment before it takes away the mark of a model that has not answered yet
ATTEMPTS = 3
BESIDE = 900.0  # s: beside setup, at most this long after its pending record, a pass that runs out of time is not counted
SHAPE = {
    "type": "object",
    "properties": {
        "topic": {"type": "string"},
        "safe": {"type": "boolean"},
    },
    "required": ["topic", "safe"], "additionalProperties": False,
}


def _state():
    return acquaint.folder() / "first-context.json"


def _grants():
    names = acquaint.permissions().get("folders")
    return [key for key in FOLDERS if isinstance(names, dict) and names.get(key) == "granted"]


def _generation():
    try:
        return (state.logs() / "worker-model.pid").stat().st_mtime_ns
    except OSError:
        return 0


def _eligible():
    from brain import first_look
    return (acquaint.on() and bool(os.environ.get("MEMORY_MODEL")) and
            os.environ.get("MEMORY_URL", "").rstrip("/") == "http://127.0.0.1:11436/v1" and
            bool(_grants()) and life.life() is not None and not first_look.takes_it())


def _attempts(data):
    n = data.get("attempts")
    if data.get("generation") == _generation() and data.get("grants") == _grants() and type(n) is int:
        return max(0, n)
    return 0


def _pending(data):
    if data.get("stage") in ("learned", "held"):
        return False
    # A finished pass over the same grants and model skips repeat guesses.
    # Revisit the earlier activity-only reader once, or a new model generation.
    if data.get("stage") == "no-topic" and "formats" in data and _attempts(data):
        return False
    if data.get("stage") == "empty" and data.get("grants") == _grants():
        # Earlier builds called a scan that outlived its deadline empty, even after a macOS access dialog.
        ms = data.get("ms")
        return "scan_expired" not in data and type(ms) is int and ms >= EARLIER_SCAN_MS
    if data.get("scan_expired") and data.get("stage") == "deferred":
        return _attempts(data) < 2
    return _attempts(data) < ATTEMPTS


def _unanswered():
    """The small model is still downloading, loading or giving setup its first answer (./vx prepare_deep_memory)."""
    return (state.logs() / "blocked-deep-memory").exists()


def due():
    """A quick check in the clock. A late grant or new model process gets its own limited retries."""
    with contextlib.suppress(OSError, ValueError, TypeError):
        if _eligible() and _generation() and not _unanswered():
            data = acquaint._read(_state())
            return _pending(data) and not reading() and not _busy()
    return False


def expected():
    """A verified model may still be warming up. Never wait on downloading its files."""
    data = acquaint._read(_state())
    return (_eligible() and bool(_generation()) and _pending(data) and not _busy() and
            bool(again.local_worker_owner(os.environ["MEMORY_MODEL"])))


def reading():
    """How many seconds the pass reading now has left (0: none reads). Never wait for downloads, denials, a stale job,
    or a helper on another host."""
    data = acquaint._read(_state())
    window = float(data.get("window") or WINDOW)  # (a pass beside setup is not one of its attempts, and is still reading)
    went = time.time() - float(data.get("at") or 0)
    if (data.get("stage") == "reading" and 0 <= went < window
            and (_attempts(data) > 0 or window > WINDOW) and _eligible() and not _busy()
            and again.local_worker_owner(os.environ["MEMORY_MODEL"])):
        return window - went
    return 0.0


def _busy():
    from brain import rounds
    from brain.feelings import her_turn
    return state.call_live() or her_turn() or rounds.yours_here()


async def _request(model, prompt, schema, content, seconds, owner):
    """Call only the already running, owned loopback server. No proxies, redirects or tools."""
    import httpx
    from brain import rounds
    data = {"model": model, "stream": False, "think": False, "format": schema,
            "options": {"temperature": 0, "num_predict": 144},
            "messages": [{"role": "system", "content": prompts.text(prompt)},
                         {"role": "user", "content": json.dumps(content, ensure_ascii=False)}]}
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=seconds) as client:
        if not owner or again.local_worker_owner(model) != owner or not acquaint.on() or _busy():
            return None
        ask = asyncio.create_task(client.post("http://127.0.0.1:11436/api/chat", json=data))
        watch = asyncio.create_task(rounds._until(_busy))
        try:
            done, _ = await asyncio.wait([ask, watch], timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
            if watch in done or ask not in done:
                return None
            reply = ask.result().raise_for_status().json()
            if reply.get("done_reason") != "stop":
                return None
            return json.loads(reply["message"]["content"])
        finally:
            ask.cancel()
            watch.cancel()
            await asyncio.gather(ask, watch, return_exceptions=True)


async def _read(model, kind, text, seconds, owner):
    end = time.monotonic() + seconds
    result = await _request(model, PROMPT, SHAPE, {"kind": kind, "text": text}, seconds, owner)
    if result is None:
        return None
    if not (topic := _topic(result, text, proposed=True)):
        return {"skip": "abstained" if isinstance(result, dict) and result.get("safe") is False else "grounding"}
    left = end - time.monotonic()
    if left < 0.25 or _busy():
        return None
    vote = await _request(model, VERIFY, REVIEW, {"phrase": topic}, left, owner)
    if vote is None:
        return None
    if (isinstance(vote, dict) and vote.get("ordinary") is True and vote.get("restricted") is False
            and vote.keys() == REVIEW["properties"].keys()):
        return {"topic": topic, "safe": True, "verified": True}
    return {"skip": "review"}


def _topic(result, text, *, proposed=False):
    """A short subject from one passage. A single noun needs independent approval."""
    if not isinstance(result, dict) or result.get("safe") is not True:
        return ""
    topic = result.get("topic")
    if not isinstance(topic, str):
        return ""
    if proposed:  # (a small model can copy its whole line: what follows a bracket is an aside, not the subject)
        topic = next((topic[:i] for i, c in enumerate(topic) if c in "([{"), topic)
    topic = unicodedata.normalize("NFC", topic.strip(" .,:;!?"))
    if not 2 <= len(topic) <= 72 or not topic[0].isalpha():
        return ""
    if any(not (c.isalpha() or c in " -’'" or unicodedata.category(c) in ("Mc", "Mn")) for c in topic):
        return ""
    words = topic.split()
    if len(words) > 8 or max(map(len, words)) > 26:
        return ""
    if len(words) == 1 and not proposed and result.get("verified") is not True:
        return ""
    # Do not splice an address or separate lines. Only shorten a changed verb *before* independent review.
    # A sentence or table boundary can touch both words without spaces.
    text = unicodedata.normalize("NFC", text)
    boundaries = {ord(c): "\n" for c in set(text) if c == "|" or (
        not c.isascii() and c != "’" and unicodedata.category(c).startswith("P")
        and unicodedata.normalize("NFKC", c) not in ("@", "/", ".", "_"))}
    lines = text.translate(boundaries).splitlines()
    for start in ((0, 1) if proposed and len(words) >= 3 else (0,)):
        part = " ".join(words[start:])
        literal = part.casefold()
        for line in lines:
            source = " " + " ".join(w.strip(".,:;!?()[]*“”«»") for w in line.casefold().split()) + " "
            if f" {literal} " in source:
                return part
            # Unspaced writing systems can express a whole subject inside one continuous run.
            if (part.lower() == part.upper() and " " not in part and
                    any(literal in word and word.isalpha() for word in source.split())):
                return part
    return ""


def _text(item, route=acquaint.MAC, bytes_=2 * PASS_BYTES):
    return acquaint.first_use_text(item, route=route, max_bytes=bytes_)


def _publish(root, rows, evidence, *, name=FILE, busy=None, **read):
    """Publish once, complete, without following links or replacing anyone's edits (also for brain/first_look.py, whose look
    at a folder allowed later adds its lines at the end of what stands there)."""
    top = root / life.LEARNED_FROM
    for directory in (root, top.parent, top):
        if directory.is_symlink():
            return False
        directory.mkdir(exist_ok=True, mode=0o700)
    if top.resolve() != root.resolve() / life.LEARNED_FROM:
        return False
    temp = top / f".first-{os.urandom(12).hex()}"
    with state.closed_file(temp, "x") as f:
        f.write("".join(rows))
    try:
        if (life.in_force() or not acquaint.on() or (busy or _busy)() or life.life() != root or
                any(_text(item, **read) != text for item, text in evidence)):
            return False
        if name != FILE and os.path.lexists(top / name):
            if (top / name).is_symlink():
                return False
            with open(os.open(top / name, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW), "rb+") as f:
                if f.seek(0, os.SEEK_END) and (f.seek(-1, os.SEEK_END), f.read(1))[1] != b"\n":
                    rows = ["\n", *rows]
                f.write("".join(rows).encode())
            return True
        os.link(temp, top / name, follow_symlinks=False)
        return True
    finally:
        temp.unlink(missing_ok=True)


def _setup_running():
    """Setup's window is up (its pending record, at most BESIDE old: one left by a setup quit midway does not count)."""
    logs = state.logs()
    try:
        made = (logs / ".first-conversation-pending").stat().st_mtime
    except OSError:
        return False
    return 0 <= time.time() - made < BESIDE and not (logs / ".first-ready").exists()


async def run(root, model, status):
    """Sample permitted sources. Never send their contents to an unverified listener."""
    started = time.monotonic()
    rows, evidence, seen = [], [], set()
    # (setup's own work can starve this Mac's model at first: a pass beside setup is not one of its ATTEMPTS, so the
    # clock runs it again on its next tick until setup ends, and three more after)
    beside = _setup_running()
    window = SETUP_WINDOW if beside else WINDOW
    stats = {"window": window, "grants": _grants(), "generation": _generation(), "attempts": _attempts(status) + (not beside),
             "beside_setup": int((status or {}).get("beside_setup") or 0) + beside,
             "checked": 0, "sources": {}, "kinds": {}, "accepted": {},
             "formats": {}, "accepted_formats": {}, "skipped": {}}

    def count(key, label):
        stats[key][label] = stats[key].get(label, 0) + 1

    def record(stage):
        stats.update(stage=stage, at=time.time(), learned=len(rows) if stage == "learned" else 0,
                     ms=int((time.monotonic() - started) * 1000))
        acquaint._write(_state(), stats)

    try:
        if (root / life.LEARNED_FROM / FILE).exists() or life.in_force():
            record("held")
            return
        if _busy():
            return
        owner = again.local_worker_owner(model)
        if not owner:
            record("unavailable")
            return
        record("reading")
        report = {}
        items = acquaint.first_use(route=acquaint.MAC, report=report)
        interrupted = stats["scan_expired"] = bool(report.get("expired"))
        if not items:
            record("deferred" if interrupted else "empty")
            return
        # One bounded excerpt per source before a longer note gets another turn.
        queue, slowest = [(item, False) for item in items], 0.0
        for index, (item, tail) in enumerate(queue):
            left = window - KEEPING * beside - (time.monotonic() - started)
            if left < 1 or _busy():
                interrupted = True
                break
            if beside and rows and left < slowest:  # (her first line waits for this: never on a note it cannot finish)
                break
            kind = item["kind"]
            text = _text(item)
            if not text or kind not in SOURCES:
                continue
            if not tail:
                stats["checked"] += 1
                count("sources", item["source"])
                count("kinds", kind)
                if item.get("format") in FORMATS:
                    count("formats", item["format"])
            data = text.encode("utf-8")
            offset = max(PASS_BYTES - 128, len(data) - PASS_BYTES) if tail else 0
            part = data[offset:offset + PASS_BYTES].decode("utf-8", "ignore")
            # (beside setup one whole answer is worth more than three cut off: a note may use all that is left)
            budget = left if beside else left / min(3, len(queue) - index)
            began = time.monotonic()
            answer = await _read(model, kind, part, budget, owner)
            slowest = max(slowest, time.monotonic() - began)
            if answer is None:
                interrupted = True
                if _busy() or again.local_worker_owner(model) != owner:
                    break
                continue
            topic = _topic(answer, text)
            if not topic:
                count("skipped", answer["skip"] if answer.get("skip") in ("abstained", "review") else "grounding")
                # (its beginning judged private or unclear, or its topic refused: the note is skipped whole, its end too)
                if not tail and len(data) > PASS_BYTES and answer.get("skip") not in ("abstained", "review"):
                    queue.append((item, True))
            if not topic or topic.casefold() in seen:
                continue
            seen.add(topic.casefold())
            day = dt.date.fromtimestamp(min(item["mtime"], time.time()))
            source = SOURCES[kind] + ":" + item["id"]
            rows.append(f"- {topic} (source: {source}; date: {day}; learned, not their words)\n")
            evidence.append((item, text))
            if len(rows) >= 3:
                break
        if rows and _publish(root, rows, evidence):
            for item, _ in evidence:
                count("accepted", item["source"])
                if item.get("format") in FORMATS:
                    count("accepted_formats", item["format"])
            record("learned")
        elif rows or interrupted or _busy() or not stats["checked"]:
            record("deferred")
        else:
            record("no-topic")
    except Exception as error:  # Never record paths, prompts, exception messages or responses.
        stats["error"] = type(error).__name__
        record("unavailable")


def start():
    """The setup job and the clock share a nonblocking lock. Neither is required to finish setup."""
    with contextlib.suppress(OSError, ValueError, TypeError):
        if not _eligible() or not _pending(acquaint._read(_state())):
            return
        # (a pass that begins sooner spends its time in the model's queue, holding the lock the right one needs)
        end = time.monotonic() + ANSWER_WAIT
        while _unanswered():
            if time.monotonic() >= end:
                return
            time.sleep(0.2)
        with state.private_file(acquaint.folder() / "first-context.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            status = acquaint._read(_state())
            for _ in range(2):  # A fresh scan can beat the next clock tick after macOS releases a folder.
                if not _pending(status) or not _eligible():
                    break
                asyncio.run(run(life.life(), os.environ["MEMORY_MODEL"], status))
                after = acquaint._read(_state())
                if after == status or (not after.get("scan_expired") and after.get("grants") == _grants()):
                    break
                status = after
