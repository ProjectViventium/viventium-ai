"""The last of the one conversation, as her page shows it: for a page of this Mac that opens before she is there
(call/ui/app/api/token/last/route.ts), and for what she sends it once she is (call/agent.py show_history): the same lines.

    python -m core.last_lines        prints them as JSON, oldest first; null when they cannot be read whole (then none is
                                     shown: any of them may be one they asked to forget)
    python -m core.last_lines forgotten    the messages they asked to forget, by their own ids and by their rows, for a page that
                                     reads the turn log (call/ui/app/api/brain/traces.ts); it fails when that cannot be said
"""
import json
import math
import re
import sys
import time

from core import attachments, chat_edits, chat_notes, life, relationship

OPEN_SPAN = 30 * 86400  # s: no page stays open for longer behind a forgetting
# What they passed on or answered to on Telegram stands in their row under a mark for her mind (chat/telegram._apart).
MARKED = re.compile(r"^\((Forwarded(?: voice note)?|Replying to this): [^()\n]+, not a request\)\n((?:> .*(?:\n|\Z))+)", re.M)


def as_read(text: str) -> str:
    """A message of theirs as a person reads it: whose words they passed on or answered to, then the words, and no note to
    her mind."""
    def words(mark: re.Match) -> str:
        said, name = [line[2:] for line in mark[2].splitlines()], ""
        if len(said) > 1 and said[0].endswith(":"):  # (whose they are: the first line of it)
            name = said.pop(0)[:-1]
        head = "Replying to" if mark[1].startswith("Replying") else mark[1] + (f" from {name}" if name else "")
        return "\n\n" + "\n".join([f"{head}:", *said]) + "\n\n"
    return re.sub(r"\n{3,}", "\n\n", MARKED.sub(words, text)).strip() if MARKED.search(text) else text


def shown(item: dict) -> dict:
    """One message as the typed chat shows it: every word, and the files they sent as chips: never a path, never what
    was read from them."""
    text = as_read(item["text"]) if "own" in item else item["text"]
    key = item.get("reply") if item["role"] == "assistant" else attachments.line_key(item.get("item", ""))
    spoken = item["role"] == "user" and item.get("channel") == "call" and not key
    return {"t": item["t"], "role": item["role"],
            "text": "" if item.get("files") and text == attachments.reference_text(item["files"]) else text,
            **chat_notes.shown(item),
            **({"sentAt": item["sent_ms"]} if type(item.get("sent_ms")) is int else {}),
            **({"edit": item["edit"]} if item.get("edit") else {}),
            # (said aloud, not typed beside a microphone that was on: that has the page's number)
            **({"spoken": True} if spoken else {}),
            # (a photo from their box went along with these words, as a line of the page's own that names them: viv.beside)
            **({"said": item["item"]} if spoken and item.get("files") and item.get("item") else {}),
            **({"turn": key} if key else {})}


def told(lines: list[dict], newest: int | None = None, room: str = "", asked=()) -> list[dict]:
    """These lines as an open page is told them; newest: only so many of them. Where all are told, the first says which
    lines were forgotten ("gone": when each was said and by whom, no word of it; none: every other line it holds stands,
    also one they took back), and what stands of one before it that was forgotten in part: the page may show them still, and
    could not tell them from those that are only too old to be handed over. With no line left to tell, that stands alone, in a
    line of nobody's. room: the conversation the page is in: a line from another one says so ("elsewhere"), for the room
    itself never brings it; but not the line of a request that stands on this page as its card (`asked`: those lines), nor
    the one that says how it ended, which begins with it: the card says that too.
    Raises life.Unreadable."""
    # A recording may finish after these rows were read. Never combine its new playback handle
    # with a superseded view of the words. Preserve the caller's room and time selection.
    revision = life.revision()
    if lines and lines[0].get("_revision", revision) != revision:
        selected = {(r["row"], r.get("digest")) for r in lines}
        lines = [r for r in rows() if (r["row"], r.get("digest")) in selected]

    def elsewhere(row: dict) -> bool:
        return bool(room) and row.get("call_id") != room and not row["text"].removeprefix("(in the chat) ").startswith(tuple(asked))
    said = [{**shown(row), **({"elsewhere": True} if elsewhere(row) else {})} for row in (lines[-newest:] if newest else lines)]
    if newest and said and all(isinstance(row["t"], (int, float)) for row in lines):
        # The short reply omits messages that are still editable. Give the page the full window's lower bound.
        said[0]["editSince"] = min(row["t"] for row in lines)
    if not newest:
        gone = _gone(lines[0]["row"] if lines else math.inf)
        if said or gone:
            said = [{**(said[0] if said else {"t": 0, "text": ""}), "gone": gone}, *said[1:]]
    if life.revision() != revision:
        raise life.Unreadable("the conversation changed while it was read")
    return said


def _gone(first: float) -> list[dict]:
    changes = life.in_force()
    gone = []
    for n, its in sorted(changes.by_row.items()):
        row = changes.record[n - 1]
        if row.get("role") in ("user", "assistant") and any(
                change["kind"] == "forget" and time.time() - change["at"] < OPEN_SPAN for change in its):
            # (what was put right in it may say what was forgotten: on an open page a line put right stands as it was said)
            line = shown({**row, "text": life.ANNOTATION.sub(r"\1", life.row_now(n, changes=changes)).strip()})
            if n < first or not line["text"]:
                gone.append({key: line[key] for key in ("t", "role", "turn", "text") if line.get(key)})
    return gone


def rows() -> list[dict]:
    """The rows of her record behind them, as they stand now. Raises life.Unreadable."""
    with life.one_pass():
        revision = life.revision()
        changes = life.in_force()
        rows = [row for row in relationship.said_last() if row.get("role") in ("user", "assistant")]
        for row in rows:
            row["_revision"] = revision
            if version := chat_edits.version(row, changes):
                row["edit"] = version
        return rows


def forgotten() -> dict:
    """The messages a forget in force names, whole or in part: "items", their own ids (a turn has its message's), and "rows",
    where they stand in the record (a thought has the rows it was made from: brain/rounds.py made_of). Raises life.Unreadable."""
    if life.revision() == (0, 0) and not life.ledger_file().exists():
        return {"items": [], "rows": []}  # (nothing ever was: the record is not read for it)
    changes = life.in_force()
    rows = sorted(changes.forgotten)
    return {"items": sorted({str(changes.record[n - 1].get("item") or "") for n in rows} - {""}), "rows": rows}


def quotable(words: str, made_of: list | None, gone: dict | None) -> str:
    """The words of a thought of hers as a page may still show them: none once a message it was made from was forgotten, or
    any was and it does not say what it was made from (one of before this was kept), or that cannot be said (gone: None)."""
    rows = None if gone is None else set(gone["rows"])
    return words if rows == set() or rows and made_of is not None and not rows & set(made_of) else ""


if __name__ == "__main__":
    if sys.argv[1:] == ["forgotten"]:
        print(json.dumps(forgotten()))
        sys.exit()
    try:
        said = told(rows())
    except OSError:  # (life.Unreadable, and her Life or her record closed to this process)
        said = None
    print(json.dumps(said))
