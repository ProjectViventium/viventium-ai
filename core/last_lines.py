"""The last of the one conversation, as her page shows it: for a page of this Mac that opens before she is there
(call/ui/app/api/token/last/route.ts), and for what she sends it once she is (call/agent.py show_history): the same lines.

    python -m core.last_lines        prints them as JSON, oldest first; null when they cannot be read whole (then none is
                                     shown: any of them may be one they asked to forget)
"""
import json

from core import attachments, relationship


def shown(item: dict) -> dict:
    """One message as the typed chat shows it: every word, and the files they sent as chips: never a path, never what
    was read from them."""
    text = item["text"]
    return {"t": item["t"], "role": item["role"],
            "text": "" if item.get("files") and text == attachments.reference_text(item["files"]) else text,
            **({"files": [{"name": f.get("name", ""), "type": f.get("type", ""), "bytes": f.get("bytes", 0)}
                          for f in item["files"]]} if item["role"] == "user" and item.get("files") else {}),
            **({"turn": key} if (key := attachments.line_key(item.get("item", ""))) else {})}


def rows() -> list[dict]:
    """The rows of her record behind them, as they stand now. Raises life.Unreadable."""
    return [row for row in relationship.said_last() if row.get("role") in ("user", "assistant")]


if __name__ == "__main__":
    try:
        said = [shown(row) for row in rows()]
    except OSError:  # (life.Unreadable, and her Life or her record closed to this process)
        said = None
    print(json.dumps(said))
