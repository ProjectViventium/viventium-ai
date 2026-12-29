"""The texts Viventium is given, as the settings page shows them (python -m settings prompts show): every prompt the
ledger keeps (brain/prompts/ledger.json), by category, with the one really in force: the shipped text, or the owner's
own. A text edited on a page of its own (the ledger's edited_on: Scheduling for the routines, Subconscious for the
cards) is read the way its reader reads it (core/routines.words, settings/subconscious.show) and names that page. When
a saved text of his cannot be used (unreadable, not UTF-8, or one that would break what is given), its own place on the
page says why (brain/prompts entries(): set_aside) and that the shipped text is used instead.

Unlocked on the page, a text its reader takes through the ledger is changed in place (apply): the owner's own copy is
kept in state/prompts/, beside the shipped file, which is never written; a reset takes that copy away."""
from brain import prompts as ledger

INSTEAD = "Viventium AI uses the original text instead."
ELSEWHERE = "This text was changed somewhere else meanwhile. Keep typing to use yours."
ELSEWHERE_RESET = "This text was changed somewhere else meanwhile. Press again to go back to the original."


def _editable(entry: dict) -> bool:
    """Changed on this page: its reader takes it through the ledger (the others are changed on a page of their own, or
    are answered or filled in by code that reads the shipped file)."""
    return bool(entry.get("through_ledger"))


def _mine(prompt_id: str) -> str:
    """The owner's own words that are set aside, shown in the field to mend ("" when nothing of them can be read)."""
    try:
        return ledger._yours(prompt_id).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def _routine(entry: dict) -> tuple[str, str]:
    """(in force, as shipped): what the routine is told when it wakes, read as the routine reads it."""
    from core import routines
    name = entry["id"].split("/", 1)[1]
    return routines.words(name), routines._routine(name)["prompt"]


def _cards(state: dict) -> str:
    """The Subconscious as a round reads it: the coordinator's words, what every cortex is told first, each card that
    is on (When and Then), and how a thought reaches the conversation."""
    from settings import subconscious as page
    on = [c for c in state["cortices"] if c.get("on", True) and page.in_round(c)]  # (Working Memory: its prompt is its own entry)
    parts = [("Before the cards", state["coordinator"]["before"]), ("What every cortex is told first", state["every_cortex"])]
    parts += [(f"[{c['id']}] {c['name']}", f"When: {c['when'].strip() or '(every turn)'}\nThen: {c['then'].strip()}")
              for c in on]
    parts += [("After the cards", state["coordinator"]["after"]),
              ("How a thought reaches the conversation", state.get("surfacing", ""))]
    off = [c["name"] for c in state["cortices"] if not c.get("on", True) and page.in_round(c)]
    return "\n\n".join(f"{head}:\n{words.strip()}" for head, words in parts if words.strip()) \
        + (f"\n\nSwitched off: {', '.join(off)}." if off else "")


def _subconscious(entry: dict) -> tuple[str, str]:
    from settings import subconscious as page
    return _cards(page.show()), _cards(page.defaults())


EDITED = {"the Scheduling page": ("/settings/scheduling", _routine),
          "the Subconscious page": ("/settings/subconscious", _subconscious)}


def show() -> dict:
    found = ledger._ledger()
    prompts = []
    for entry in ledger.entries():
        item = {"id": entry["id"], "title": entry["title"], "category": entry["category"], "about": entry["about"],
                "text": entry.get("text", ""), "file": entry.get("file", ""), "yours": bool(entry.get("yours")),
                "set_aside": entry.get("set_aside", ""), "edited_on": "", "edited_at": "",
                # (the revision a change was made from; the original, while theirs is in use: a reset shows it at once)
                "editable": _editable(entry), "revision": entry.get("revision", ""),
                "original": entry["shipped"] if entry.get("yours") and _editable(entry) else "",
                "mine": _mine(entry["id"]) if entry.get("set_aside") else ""}
        if (page := EDITED.get(entry.get("edited_on", ""))) is not None:  # (read as its own reader reads it)
            now, shipped = page[1](entry)
            item.update(text=now, yours=" ".join(now.split()) != " ".join(shipped.split()), set_aside="",
                        edited_on=entry["edited_on"], edited_at=page[0])
        item["instead"] = INSTEAD if item["set_aside"] else ""
        prompts.append(item)
    aside = sum(1 for p in prompts if p["set_aside"])
    yours = sum(1 for p in prompts if p["yours"])
    status = (f"{aside} of your saved texts cannot be used; the original is used for {'it' if aside == 1 else 'them'}."
              if aside else f"{yours} of your own in use; the rest are the originals." if yours else "Every text is the original.")
    return {"status": status, "categories": [c for c in found["categories"] if c["id"] != "code"], "prompts": prompts,
            "in_code": len(found["in_code"])}


def apply(change: dict) -> dict:
    """One text: {"keep": {"id", "text", "from"}} keeps the owner's words from the next turn, or {"reset": {"id", "from"}}
    brings the original back. `from` is the revision the words were made from: a text changed elsewhere since is not
    written over unseen. Refused, nothing is written, and the page keeps the words in the field with the reason."""
    want = change.get("keep") or change.get("reset")
    prompt_id = want.get("id") if isinstance(want, dict) else None
    found = next((e for e in ledger._ledger()["prompts"] if e["id"] == prompt_id), None)
    if found is None or not _editable(found) or len(change) != 1:
        return {"ok": False, "why": "This text is not changed here."}
    try:
        words, was = "", want.get("from")
        if "keep" in change:
            words = want.get("text")
            if not isinstance(words, str) or not words.strip():  # (never a reset: the ledger would take it as one)
                raise ValueError("An empty text cannot be used.")
        if was != ledger.revision(prompt_id):
            # (told of it, with how it is now: typing on, or the next press, starts from there)
            return {"ok": False, "why": ELSEWHERE if "keep" in change else ELSEWHERE_RESET, "state": show()}
        ledger.save(prompt_id, words, was)
    except ValueError as why:
        return {"ok": False, "why": str(why)}
    except OSError:
        return {"ok": False, "why": "That could not be saved."}
    return {"ok": True, "state": show()}
