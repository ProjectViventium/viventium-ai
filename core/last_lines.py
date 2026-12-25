"""The last of the one conversation, as her page shows it: for a page of this Mac that opens before she is there
(call/ui/app/api/token/last/route.ts), and for what she sends it once she is (call/agent.py show_history): the same lines.

    python -m core.last_lines        prints them as JSON, oldest first; null when they cannot be read whole (then none is
                                     shown: any of them may be one they asked to forget)
"""
import json
import math
import time

from core import attachments, life, relationship

OPEN_SPAN = 30 * 86400  # s: no page stays open for longer behind a forgetting


def shown(item: dict) -> dict:
    """One message as the typed chat shows it: every word, and the files they sent as chips: never a path, never what
    was read from them."""
    text = item["text"]
    key = attachments.line_key(item.get("item", ""))
    return {"t": item["t"], "role": item["role"],
            "text": "" if item.get("files") and text == attachments.reference_text(item["files"]) else text,
            **({"files": [{"name": f.get("name", ""), "type": f.get("type", ""), "bytes": f.get("bytes", 0)}
                          for f in item["files"]]} if item["role"] == "user" and item.get("files") else {}),
            # (said aloud, not typed beside a microphone that was on: that has the page's number)
            **({"spoken": True} if item["role"] == "user" and item.get("channel") == "call" and not key else {}),
            **({"turn": key} if key else {})}


def told(rows: list[dict], newest: int | None = None) -> list[dict]:
    """These lines as an open page is told them; newest: only so many of them. Where all are told, the first says which
    lines were forgotten ("gone": when each was said and by whom, no word of it; none: every other line it holds stands,
    also one they took back), and what stands of one before it that was forgotten in part: the page may show them still, and
    could not tell them from those that are only too old to be handed over. With no line left to tell, that stands alone, in a
    line of nobody's. Raises life.Unreadable."""
    said = [shown(row) for row in (rows[-newest:] if newest else rows)]
    if not newest:
        gone = _gone(rows[0]["row"] if rows else math.inf)
        if said or gone:
            said = [{**(said[0] if said else {"t": 0, "text": ""}), "gone": gone}, *said[1:]]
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
    return [row for row in relationship.said_last() if row.get("role") in ("user", "assistant")]


if __name__ == "__main__":
    try:
        said = told(rows())
    except OSError:  # (life.Unreadable, and her Life or her record closed to this process)
        said = None
    print(json.dumps(said))
