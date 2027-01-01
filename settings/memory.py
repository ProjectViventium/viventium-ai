"""The Memory page's two calls: show() what Viventium keeps about you, and apply() one look or one change.

What it shows: what is kept in mind in every conversation (the standing view, as it stands by your changes), the
latest conversations it remembers (their summaries), what you changed (with an undo), and how memory runs right now,
each part with its own state. A look searches everything it keeps (core/memory.inspect); a change is the same change
her voice tools make (brain/memory_tools.py): correct, forget, undo, listed once, naming exactly the line you acted on.
Reading never changes anything, and a change never edits your own notes.

    python -m settings.memory show | apply < JSON
"""
import datetime as dt
import json
import os
import re
import sys

from core import attachments, life, memory

CONVERSATIONS = 12  # the latest conversation summaries shown
# Where a fact of a conversation was that you asked not to bring up: said in its place (never as if never said).
LEFT_OUT = "Something you asked Viventium AI not to bring up."
PART_LEFT_OUT = "(Part of this is something you asked Viventium AI not to bring up.)"
# A title as the page shows it, where that is not how it is stored (core/life.CORE_SECTIONS, a key in every Life).
SHOWN = {"Who you are (Viventium)": "Who you are (Viventium AI)"}


def _standing(live: list[dict] | None = None) -> list[dict]:
    """The standing view, line by line under its sections, as she reads it (the page showed the whole
    line after one sentence of it was forgotten): a line you forgot is not shown (it is in the changes, with its undo),
    a part you forgot is not shown, a line you corrected shows your words; `mark` stands for the line as the file has
    it (core/life.line_mark), which a change from the page sends (a line changed since is refused, never acted on)."""
    root = life.life()
    path = root / "Views" / life.CORE_NAME if root else None
    if not path or not path.exists():
        return []
    rel = f"Views/{life.CORE_NAME}"
    live = life.in_force() if live is None else live
    held = life.days_held_back(live)  # (My days ahead after a change of theirs: held back until written again, as she reads it)
    out, section = [], ""
    lines = life._file_lines(rel)
    if lines is None:
        raise life.Unreadable("the notes kept in mind cannot be read")
    by_line = life.line_changes(rel, lines, live, whole=True)
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if not text or text.startswith("<!--"):
            continue
        if title := life.core_title(line):  # (its titles are the runtime's: always a heading, never a line to change,
            section = title                 # with or without the marks a model wrote)
            continue
        if section == life.DAYS_TITLE and (held or not life.days_on()):  # (off: not shown, as before it existed)
            continue
        left, fix = life.changed_line(line, by_line.get(number, []))
        if re.match(r"#{1,6}\s+(.*)", text):
            section = fix["said"] if fix else (left or "").lstrip("# ").strip().strip("*")
            continue
        if not left or not left.strip():
            continue  # (forgotten)
        out.append({"id": f"{rel}:{number}", "section": SHOWN.get(section, section), "text": left.strip().lstrip("-*• ").strip(),
                    "mark": life.line_mark(line),
                    **({"now": fix["said"], "corrected": fix["at"], "change": fix["id"]} if fix else {})})
    return out


# A line you put right carries what is true now before its own words, in a note that is for her (core/life.tagged).
_FIXED = re.compile(r'\[the user corrected this on ([^\]"]*): "([^"]*)"\]')


def _put_right(text: str) -> tuple[str, str]:
    """(a line as it was written, how you corrected it, said to you) of a line as she reads it; "" with no correction."""
    m = life.ANNOTATION.match(text)
    fix = _FIXED.search(m.group(2)) if m else None
    return (m.group(1) + text[m.end():], f"corrected by you on {fix[1]}: “{fix[2]}”") if fix else (text, "")


def _facts(text: str) -> list[str]:
    """A summary's "Facts the user stated" lines (Light's own summary format), from every part of a long one (before,
    only the first part's were read, so a fact said in its second part never showed)."""
    lines, theirs = [], False
    for l in life.units(text):  # (a correction of several lines stays one, also where one of them begins like a title)
        if re.match(r"#{1,5}\s", l):
            theirs = re.match(r"#{1,5}\s*Facts the user stated", l) is not None
        elif theirs:
            lines.append(l.strip().lstrip("-*• ").strip())
    facts = [_put_right(l) for l in lines if l and l.lower() not in ("none", "none.")][:6]
    return [f"{fact} ({fixed[0].upper()}{fixed[1:]})" if fixed else fact for fact, fixed in facts]


def _conversations(live: list[dict] | None = None) -> list[dict]:
    """The latest conversation summaries, newest first: title, where and when, what the user said in it, a fact you
    asked not to bring up said so in its place (one you forgot whole is not shown: it is in the changes, with its
    undo)."""
    root = life.life()
    folder = root / "Memory" / "Conversations" if root else None
    if not folder or not folder.exists():
        return []
    live = life.in_force() if live is None else live
    gone = life.skipped(live)
    out = []
    # Testing membership may read and hash a summary to recognize a renamed copy. Only do it until the page is full.
    for path in sorted(life._summaries(), key=lambda p: p.name, reverse=True):
        if len(out) == CONVERSATIONS:
            break
        rel = life._below(path, root)
        if rel in gone:
            continue
        source = life.source(rel, root)
        # (each by its name, its date and a short id, never its file's name, which came from its title)
        plain = source["label"].removeprefix("summary of a ").capitalize()
        if issue := source.get("unreadable"):
            out.append({"id": life.name_of(rel, root), "title": plain, "source": source["label"], "date": source["date"],
                        "facts": [], "unreadable": issue})
            continue
        lines = life._file_lines(rel)
        if lines is None:
            raise life.Unreadable("a conversation summary cannot be read")
        text = life.marked(lines, rel, live, gone=LEFT_OUT, part=PART_LEFT_OUT)
        title = next((_put_right(l)[0].lstrip("# ").strip() for l in life.units(text) if l.startswith("# ")), plain)
        out.append({"id": life.name_of(rel, root), "title": title, "source": source["label"], "date": source["date"],
                    "facts": _facts(text)})
    return out


def _status() -> dict:
    """How memory runs right now (core/memory.status), and whether this Mac's setup has no search by meaning at all
    (MEMORY_EMBED=off, as a Mac with 8 GB has it; core/memory.py reads the same switch): it finds things by their words
    there, which is how it runs, never a fault."""
    return {**memory.status(page=True), "meaning_off": os.environ.get("MEMORY_EMBED") == "off"}


def show() -> dict:
    """The page's state. When the change list cannot be read nothing of memory is shown, only why (anything shown
    could be what you asked to forget)."""
    try:
        for _ in range(2):
            with life.one_pass():
                rows = life.ledger()
                live = life.in_force(rows)
                page = {"life": bool(life.life()), "status": _status(), "standing": _standing(live),
                        "conversations": _conversations(live), "changes": _changes()}
                if life.ledger() is rows:  # a concurrent forget invalidates the entire answer
                    return page
        raise life.Unreadable("your changes are still being saved")
    except life.Unreadable as e:
        return {"life": bool(life.life()), "status": _status(), "standing": [], "conversations": [],
                "changes": [], "unreadable": str(e)}


def no(why: str) -> dict:
    return {"ok": False, "why": why}


def _shown(change: dict) -> dict:
    """What the page showed for each place it acts on ({place id: the mark of the line it showed}): a place that holds
    something else now is refused (core/memory._passages)."""
    shown = change.get("shown") or {}
    return {str(k): str(v) for k, v in shown.items()} if isinstance(shown, dict) else {}


def _receipt(answer: dict) -> dict:
    """What the page says after a change: what was kept, what still holds the same words, and, for a line of a summary,
    the messages it may have come from (the page's per-line Forget never named the message, so it came
    back when that conversation was summarized again): one more click each."""
    if not answer.get("ok"):
        return {}
    return {"id": answer.get("id", ""),
            "places": len(answer.get("passages", [])) + len(answer.get("messages", [])),
            "still": _for_page(answer.get("still", answer.get("also", []) if answer.get("kind") == "correct" else [])),
            "from": _for_page(answer.get("from", []))}


def _for_page(items: list[dict]) -> list[dict]:
    """Places as the page gets them: a summary by its name alone (its id: its date and a short id), never by its file's
    place in Life, which came from its title (the page showed it when the pointer rested on a line). A line she learned
    from another app: its words, and where it was learned in words (_learned). A line you put right: as it was written,
    and beside it how you corrected it (`fixed`). A message: how it was said (_said_how). `whole` is a line as it stands,
    which a change names. No `date`: `source` ends with the day (core/life.cite), and the page wrote it a second time."""
    out = []
    for item in items:
        text = item.get("text", "")
        words, fixed = _put_right(text)
        if life.kind_of(item.get("path", "")) == "summary":
            item = {**item, "path": ""}
        elif item.get("kind") == "conversation":
            item = {**item, "source": _said_how(item)}
        elif learned := _learned(words):
            words = learned[0]
            item = {**item, "source": learned[1] or item.get("source", "")}
        if words != text:
            item = {**item, "text": words, "whole": text, **({"fixed": fixed} if fixed else {})}
        out.append({**item, "date": ""})
    return out


def _said_how(item: dict) -> str:
    """Who said a message, how and when, as a person would say it. The page's own conversation is one room for typed words,
    recordings and a call, and she is told "on a call" for all of it (core/memory._said)."""
    rows, n = life.record_rows(), int(item["id"].split(":")[1])
    row = (rows[n - 1] if 0 < n <= len(rows) else None) or {}
    if row.get("channel") not in ("call", "typed") or row.get("notice") or row.get("heard"):
        return item["source"]
    recorded = {"voice": " in a voice note", "video": " in a video note"}.get((row.get("note") or {}).get("kind"))
    who, how = "a result of background work", " in the chat" if row["channel"] == "typed" else ""
    if row["role"] == "assistant":  # (nothing says of a line of hers without `reply` whether it was heard or read)
        who, how = "Viventium AI said", recorded or (" in the chat" if row.get("reply") or row["channel"] == "typed" else "")
    elif row["role"] == "user":
        typed = row["channel"] == "typed" or bool(attachments.line_key(row.get("item", "")))
        who, how = ("you typed" if typed and not recorded else "you said"), recorded or (" in the chat" if typed else " on a call")
    return f"{who}{how}, {item['source'].rsplit(', ', 1)[1]}"


def _learned(text: str) -> tuple[str, str] | None:
    """(its words, where it was learned) of a line Getting to know you wrote (core/life.LEARNED_LINE): its end names the
    item by its number and its date, for her. "" where the place has no name here. None for any other line."""
    m = life.LEARNED_LINE.match(f"- {text}")
    if not m:
        return None
    from core import acquaint
    app = next((s for s in acquaint.SOURCES if s["id"] == m.group(3)), None)
    place = life.LOCAL_LEARNED.get(m.group(3), "").replace("their ", "your ")
    if app:
        name = app["app"].split(" (")[0]
        place = "your browser history" if app["kind"] == "history" else f"your {name} conversations, not your words"
    try:
        day = dt.date.fromisoformat(m.group(4))
    except ValueError:
        place = ""
    return f"{m.group(1)}{m.group(2)}", f"learned from {place}, {day.day} {day:%b %Y}" if place else ""


def _changes() -> list[dict]:
    """The latest changes as the page lists them: a learned line in its words, and one put right as it was written, as
    they are shown everywhere here."""
    def words(text: str) -> str:
        text = _put_right(text)[0]
        return (_learned(text) or [text])[0]
    return [{**c, **{k: words(c[k] or "") for k in ("said", "words")}} for c in memory.changes(20)]


def _still(what: str, passages: tuple, issues: set[str]) -> list[dict]:
    """What still holds it in other words, the messages a new conversation picks up included: one click each."""
    try:
        return memory.reminders(what) + memory.still_kept(what, passages, issues=issues)
    except life.Unreadable as e:
        issues.add(str(e))
        return []


def apply(want: dict) -> dict:
    if "cancelReminder" in want:
        from core import schedules
        from settings import runtime
        if runtime.tests_running():
            return no("Viventium AI is being tested right now. Try again when it ends.")
        item = want["cancelReminder"]
        if not isinstance(item, dict):
            return no("That reminder changed.")
        for alarm in schedules.upcoming():
            if (item.get("id") == "reminder:" + alarm["id"]
                    and item.get("mark") == life.line_mark(alarm.get("set", "") + alarm["what"])):
                if schedules.cancel(alarm["id"]):
                    return {"ok": True, "state": show()}
                break
        return no("That reminder changed.")
    if "look" in want:
        about = str(want["look"] or "").strip()[:300]
        issues: set[str] = set()
        try:
            found = memory.inspect(about, issues=issues) if about else []
        except life.Unreadable as e:
            return no(f"Nothing can be shown: {e}.")
        warning = life.search_notice(issues, bool(found))
        return {"ok": True, "looked": about, "found": _for_page(found), "state": show(),
                **({"warning": warning} if warning else {})}
    if "older" in want:  # (an older conversation's own messages, before its forget: a look, nothing is changed)
        try:
            found = memory.older_look(str(want["older"] or ""))
        except life.Unreadable as e:
            return no(f"Nothing can be shown: {e}.")
        return {"ok": True, **({**found, "look": _for_page(found["look"])} if found else {"look": None})}
    if "still" in want:  # (a look of its own, after the forget: her helper reads every place found, and that takes seconds)
        change, issues = dict(want["still"] or {}), set()
        what = str(change.get("what", "")).strip()
        found = _still(what, tuple(change.get("passages") or ()), issues) if what else []
        warning = life.search_notice(issues, bool(found))
        return {"ok": True, "still": _for_page(found), **({"warning": warning} if warning else {})}
    if "correct" in want:
        change = dict(want["correct"] or {})
        new = str(change.get("new", "")).strip()
        if not new:
            return no("Write what it should say instead, or use Forget.")
        answer = memory.correct(str(change.get("old", "")), new, tuple(change.get("passages") or ()), by="page",
                                shown=_shown(change), later=change.get("later", ""), after=change.get("after"))
    elif "forget" in want:
        change = dict(want["forget"] or {})
        what, passages = str(change.get("what", "")), tuple(change.get("passages") or ())
        answer = memory.forget(what, passages, by="page", shown=_shown(change))
        # ("still": false, as the page asks: the forget is answered at once, what still holds it is a look of its own;
        # "reminders": a line of a look, whose other places stand in that look: only these are named, and at once)
        if answer.get("ok") and answer.get("file"):
            answer["still"] = memory.reminders("\n".join(
                str(life.record_rows()[r["row"] - 1].get("text") or "") for r in answer["rows"] if life.matches(r)))
        if answer.get("ok") and not answer.get("file") and change.get("still", True) is not False:
            issues: set[str] = set()
            answer["still"] = (memory.reminders(what) if change.get("still") == "reminders" else
                               _still(what, passages, issues))
            if warning := life.search_notice(issues, bool(answer["still"])):
                answer["warning"] = warning
    elif "undo" in want:
        answer = memory.undo(str(want["undo"] or ""), by="page")
    else:
        return no("Nothing to do.")
    if answer.get("maybe"):  # (written, not confirmed by the disk: the list shows whether it is there)
        return {**no(answer["why"]), "state": show()}
    if answer.get("conversation"):  # (an older conversation's look: its messages, then one click forgets them all)
        changed = "changed since" in answer.get("why", "")
        return {**no("That conversation changed since it was shown: here are its messages now." if changed else
                     "This older summary does not say which messages it was written from, so nothing is forgotten "
                     "yet: here they are."), "look": _for_page(answer["look"]), "all": answer["all"]}
    notice = {"warning": answer["warning"]} if answer.get("warning") else {}
    if not answer.get("ok"):
        return {**no(answer.get("why", "That could not be changed.")), **notice,
                **({"look": _for_page(answer["look"])} if "look" in answer else {})}
    return {"ok": True, "receipt": _receipt(answer), "state": show(), **notice}


if __name__ == "__main__":  # python -m settings.memory show | apply < JSON
    print(json.dumps(apply(json.load(sys.stdin)) if sys.argv[1:2] == ["apply"] else show(), ensure_ascii=False))
