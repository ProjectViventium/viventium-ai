"""Revisions of typed messages in the one conversation. Saving one never repeats a request."""
import os
import secrets
import time

from core import attachments, life, relationship


def version(row, changes):
    # An older memory reader treats every correction as a standing instruction.
    # During a rolling upgrade, suppress both the pencil and writes from an already open editor.
    if os.environ.get("VX_CHAT_EDITS") == "off":
        return None
    if (row.get("role") == "user" and row.get("channel") in ("typed", "call")
            and attachments.line_key(row.get("item")) and not row.get("files") and not row.get("note")
            and "own" not in row and row.get("row") and row["row"] not in changes.by_row):
        return changes.edits.get(row["row"], {}).get("id", "0")


def save(turn: str, revision: str, text: str) -> str:
    """Check the exact version the editor saw, including changes made on another paired screen."""
    if (not isinstance(text, str) or not text.strip() or not isinstance(turn, str)
            or not isinstance(revision, str) or len(text.encode()) > 12_000):
        raise ValueError
    with life.change_lock(), life.one_pass():
        changes = life.in_force()
        [row] = [one for one in relationship.said_last() if one.get("item") == "item_" + turn]
        current = version(row, changes)
        if not current:
            raise ValueError
        if row["text"] == text.strip():
            return current  # the response to the first save may have been lost
        if current != revision:
            raise ValueError
        stamp = secrets.token_hex(12)
        life.record_change({"id": stamp, "at": time.time(), "kind": "correct", "edit": True,
                            "messages": [life.row_ref(row["row"])], "said": text.strip(), "by": "chat"})
        return stamp
