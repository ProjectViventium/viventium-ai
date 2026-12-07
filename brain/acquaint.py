"""Getting to know you (Acquaint), part 2: the routine. In the background, a Worker reads the person's own stored
conversations with their other AI apps, listed for it by core/acquaint.py (ids, times, sizes, never content), and
writes into their Life folder one summary per conversation (Memory/Conversations/) and what it learned about them
(Insights/Learned/), never into Self/. Its words: brain/prompts/light/acquaint.md (the Prompts page).

Off until its evals pass: it runs only with the setting "acquaint" on (or ACQUAINT=on), and never starts by itself
otherwise; nothing else here changes while it is off.

Who reads what: each pass is one route, and a route is one provider. Claude's histories go to a Claude
Worker, Codex's and ChatGPT's to a Codex Worker (each already holds them), Grok's and everything else to the Worker on
this Mac; on the Local profile, everything runs on this Mac. A source whose Worker is not there is said "unavailable",
never sent to another provider: no route down, no fallback.

Its budget: a share of a week's plan per online route (ACQUAINT_WEEK_TOKENS, counted from the usage xPerfect
reports for each run), at most a fifth of it a day; it stops at the first limit (the day's or the week's share, or a
rate limit or quota, which holds that route until the next day). Never during a call or a live conversation (his last
words, or the record's last change, less than QUIET ago), never beside his own work on that place, never while Sleep
or Dreaming runs, never while he is using that provider (its history changed in the last ten minutes). On this Mac's
model it is the lowest of all: smaller passes, and it gives this Mac back at once for a call or a live turn.

The run is the night routines' journal (brain/night.py), one routine of its own, "acquaint", in its own folder
(state/core/night/acquaint/): a claim held by its process; the attempt (route, place, its xPerfect, Worker and run id,
the items it was given) kept before the run, through think(owned=True) (xPerfect unchanged), followed again by its run
id after a restart; its outcome kept first, then each finishing step once (what it wrote, checked; the cursor; the
budget; its receipt in Life's 99_System/night-runs/; its history line), resumed after a crash, never run again.

What code checks after each run, before anything counts as read: only Memory/Conversations/ and Insights/Learned/ were
named; nothing in Self/ changed, named or not (a Self/ file it named is put back as it was, a new one set aside; one
it did not name is left as it is, since it may be the person's own edit; either way the run fails); nothing else
outside those two places changed unnamed during the pass (left as it is, and the run fails: code cannot tell whose
change it was); each summary it names is in Light's own form (its head names the item, and its nine sections are
there). Only items that pass are marked read; the rest are read again next time. The receipt names what changed.

    python -m brain.acquaint run        (started by the clock's upkeep when it is on and due)
"""
import asyncio
import datetime as dt
import hashlib
import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from brain import night
from core import acquaint, clock, schedules
from core.state import call_live, log_file, private_file

ROOT = Path(__file__).resolve().parents[1]
ID = "acquaint"
NAME = "Getting to know you"
PROMPT = "prompts/light/acquaint"
WAIT = float(os.environ.get("ACQUAINT_WAIT") or 45 * 60)  # s one pass may take at most
QUIET = 5 * 60  # s since the conversation last moved: a live turn is never shared with it
LOOK = 10.0  # s between two looks for a call or a live turn while a pass goes on
WEEK = int(os.environ.get("ACQUAINT_WEEK_TOKENS") or 15_000_000)  # tokens a week per online route
DAY_PART = 5  # a day's share of the week: at most a fifth of it
LOCAL_PASSES = 6  # passes a day on this Mac's model
BATCH = {"online": (12, 24 * 1024 ** 2), "local": (3, 4 * 1024 ** 2)}  # items and bytes one pass reads at most
PLACES = ("Memory/Conversations/", "Insights/Learned/")  # the only places it may write in Life
RECEIPTS = "99_System/night-runs"
HARNESS = {acquaint.CLAUDE: "claude-code", acquaint.CODEX: "codex-cli"}
PROVIDER = {acquaint.CLAUDE: "Claude", acquaint.CODEX: "Codex", acquaint.MAC: "this Mac"}
ROUTES = (acquaint.CLAUDE, acquaint.CODEX, acquaint.MAC)
READ = "Read:"
ROLE = ("Viventium's Getting to know you: it reads the person's own stored conversations with their other AI apps, the "
        "files listed for it and nothing else, and writes conversation summaries and what it learned into their Life "
        "folder by small edits, never into Self/; it changes nothing else and sends no message to anyone")
log = logging.getLogger("acquaint")


def on() -> bool:
    """Whether it may run at all (off until its evals pass): core/acquaint.on, which her view reads too."""
    return acquaint.on()


def folder() -> Path:
    return night.folder(ID)


def _read(path: Path) -> dict:
    return night._read(path)


def _write(path: Path, data: dict) -> None:
    night._write(path, data)


def _today() -> str:
    return dt.date.today().isoformat()


# -- where each route runs --

def place(route: str, env=None) -> tuple[bool, str] | str:
    """Where a route's pass runs, as (on this Mac's own xPerfect of a mix, its harness), or why it cannot: never on
    another provider's Worker."""
    from brain import xperfect
    env = env if env is not None else os.environ
    if env.get("WORKERS", "local") == "local":  # (the Local profile: everything on this Mac)
        return False, env.get("WORKER_PROFILE", "claude-code")
    if route == acquaint.MAC:
        if xperfect.mixed():
            return True, env.get("WORKERS_LOCAL_PROFILE", "claude-code")
        return "no Worker runs on this Mac"
    harness = HARNESS[route]
    if harness not in xperfect.harnesses() or harness in xperfect.turned_off():
        return f"no {PROVIDER[route]} Worker is set up"
    return False, harness


# -- its budget --

def _budget() -> dict:
    return _read(acquaint.folder() / "budget.json")


def spent(route: str, days: int = 1, now: dt.date | None = None) -> int:
    """Tokens that route's passes used over the last `days` days, as xPerfect reported them."""
    now = now or dt.date.today()
    kept = _budget().get("days", {})
    return sum(int((kept.get((now - dt.timedelta(days=n)).isoformat()) or {}).get(route) or 0) for n in range(days))


def _passes(route: str) -> int:
    return int((_budget().get("passes", {}).get(_today()) or {}).get(route) or 0)


def over(route: str, local: bool) -> str:
    """Why that route's budget lets no pass now ("" when it does): a limit met today, the day's or the week's share,
    or (on this Mac's model) the day's passes."""
    kept = _budget()
    if (kept.get("limited") or {}).get(route) == _today():
        return f"{PROVIDER[route]} said its limit was reached today"
    if night.on_this_mac(local):
        return "its passes for today are done" if _passes(route) >= LOCAL_PASSES else ""
    if spent(route, 7) >= WEEK:
        return "its share of this week is used"
    if spent(route, 1) >= WEEK // DAY_PART:
        return "its share of today is used"
    return ""


def _used(usage: dict) -> int:
    usage = usage or {}
    return int(usage.get("total_tokens") or sum(int(usage.get(k) or 0) for k in (
        "input_tokens", "output_tokens", "cache_creation_input_tokens")))


UNREPORTED = max(1, WEEK // DAY_PART // 8)  # tokens a pass that reported none is counted at: 8 of them meet a day's cap


def _count(route: str, usage: dict, limited: bool) -> None:
    """What a pass used, kept by day and route (a pass that reported no usage, as xPerfect gives a missing count 0, is
    counted at UNREPORTED: the caps never rest on every harness reporting); a limit holds that route for the rest of the
    day. Every pass that ran is counted, a stopped or failed one too."""
    kept, day = _budget(), _today()
    today = kept.setdefault("days", {}).setdefault(day, {})
    today[route] = int(today.get(route) or 0) + (_used(usage) or UNREPORTED)
    passes = kept.setdefault("passes", {}).setdefault(day, {})
    passes[route] = int(passes.get(route) or 0) + 1
    if limited:
        kept.setdefault("limited", {})[route] = day
    cutoff = (dt.date.today() - dt.timedelta(days=14)).isoformat()
    for part in ("days", "passes"):
        kept[part] = {d: v for d, v in kept[part].items() if d >= cutoff}
    _write(acquaint.folder() / "budget.json", kept)


# -- when it may run --

def _live_turn(now: float | None = None) -> bool:
    """A conversation is going on: the record moved less than QUIET ago (any channel), or a call is on."""
    from core import relationship
    now = now or time.time()
    if call_live():
        return True
    try:
        return now - relationship.LOG.stat().st_mtime < QUIET
    except OSError:
        return False


def first_pass() -> bool:
    """The first pass on Hybrid, started at .first-ready: it reads in the background while the first greeting plays,
    on an online Worker that shares nothing with her voice. Only that one pass; every later pass keeps away from a
    call and a live turn. On the
    Local profile there is none: its Worker would share this Mac's model with her voice."""
    from core import state
    return (FIRST_DURING_GREETING and os.environ.get("WORKERS", "local") != "local"
            and (state.logs() / ".first-ready").exists() and not acquaint.cursor()
            and not any(r["id"] == ID for r in schedules._load("runs")))


FIRST_DURING_GREETING = True  # (False makes the first pass wait too)


def _first(local: bool) -> bool:
    """Whether a pass on that place is the first pass beside the greeting: only on an online Worker. A pass on this
    Mac's model (a Worker on this Mac on Hybrid) shares the model with her voice, so it waits for a call and a moving
    conversation, and is watched, as every later pass is."""
    return first_pass() and not night.on_this_mac(local)


def not_now() -> str:
    """Why no pass may start now, whatever the route ("" when one may)."""
    from core import life
    if not on():
        return "it is off"
    if not life.life():
        return "there is no Life folder on this Mac"
    if not first_pass():
        if call_live():
            return "a call is on"
        if _live_turn():
            return "a conversation is going on"
    for routine in night.NIGHT:
        if night._holds(routine):
            return f"{night.NAMES[routine]} is running"
    return ""


def _busy(local: bool, harness: str, first: bool) -> str:
    """night._busy (a call is on, or his work runs or waits on that place); for the first pass on Hybrid, his work
    alone (first_pass: it reads beside the first greeting)."""
    if not first:
        return night._busy(local, harness)
    from brain import xperfect
    from core import jobs
    lead = os.environ.get("WORKER_PROFILE", "")
    if any(night._working(j) and (xperfect.on_this_mac(j) if local else (j.get("harness") or lead) == harness
                                  or not xperfect.mixed()) for j in jobs.open_jobs()):
        return "your work is running"
    return ""


def pick(sources: list[dict], now: float | None = None) -> tuple[str, tuple, list[dict], dict]:
    """The route this pass takes and what it reads: (route, (local, harness), its items, why each other route waits).
    Routes take turns: the one whose pass came longest ago first. ("", (), [], whys) when none may."""
    now = now or time.time()
    due = acquaint.due(sources, now=now)
    last = _budget().get("last", {})
    whys = {}
    for route in sorted(ROUTES, key=lambda r: float(last.get(r) or 0)):
        items = [i for i in due if i["route"] == route]
        if not items:
            continue
        where = place(route)
        if isinstance(where, str):
            whys[route] = where
            continue
        local, harness = where
        first = _first(local)
        why = (over(route, local) or _busy(local, harness, first)
               or ("a conversation is going on" if not first and _live_turn() else "")
               or ("you are using it now" if route != acquaint.MAC and acquaint.in_use(sources, route, now) else ""))
        if why:
            whys[route] = why
            continue
        most, room = BATCH["local" if night.on_this_mac(local) else "online"]
        batch, size = [], 0
        for item in items:
            if batch and (len(batch) >= most or size + item["size"] > room):
                break
            batch.append(item)
            size += item["size"]
        return route, (local, harness), batch, whys
    return "", (), [], whys


# -- what the Worker is told --

def _when(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def batch_text(route: str, items: list[dict], context: list[dict]) -> str:
    """The pass's own list, made by code: one line per item (its id, full path, size, last change, kind), and for
    Claude, the Claude app's own list of sessions and its tombstones as context. Only this route's items."""
    lines = [f"What to read this time: {len(items)} item(s), each read by you and nobody else.",
             "One line each, its parts split by a bar: its id, its full path, its size in bytes, when it last "
             "changed, its kind.", ""]
    lines += [f"{i['id']} | {i['path']} | {i['size']} | {_when(i['mtime'])} | {i['kind']}" for i in items]
    if context:
        lines += ["", "Context only (the app's own list of its sessions; a tombstone, deleted_…, is a session the "
                      "person deleted: never summarize one it names):"]
        lines += [f"{i['id']} | {i['path']} | {i['size']} | {_when(i['mtime'])} | {i['kind']}" for i in context]
    return "\n".join(lines) + "\n"


def instruction(route: str, batch_file: Path, items: list[dict], now: dt.datetime | None = None) -> str:
    """The prompt in force (how to read, what to change, how to hand back: the ledger's), then only where things are on
    this Mac and the facts of this pass (the date, the paths, the counts, what they changed)."""
    from brain import prompts as ledger
    from core import life
    now = now or dt.datetime.now()
    root = life.life()
    where = [f"- The person's Life folder: {root}.",
             f"- What to read: {batch_file} ({len(items)} item(s), about {sum(i['size'] for i in items) / 1024 ** 2:.1f} MB "
             "in all)."]
    try:
        note = life.changes_note(forgets=True)
    except life.Unreadable as e:
        note = f"What the user corrected and asked to forget could not be read ({e})."
    if note:
        where.append("- " + note)
    return (ledger.text(PROMPT).strip() + f"\n\nIt is {clock._now_text()}. Where things are, on this "
            "Mac:\n" + "\n".join(where))


def reads(text: str, given: set[str]) -> dict[str, tuple[str, str]]:
    """The Worker's own Read: lines, as {item id: (summary path or "", why none)}, only for items it was given."""
    out = {}
    for line in (text or "").splitlines():
        bare = night._bare(line)
        if not bare.lower().startswith(READ.lower()):
            continue
        parts = [p.strip().strip("`") for p in bare[len(READ):].split("|")]
        if len(parts) < 2 or parts[0] not in given:
            continue
        path = "" if parts[1].lower().rstrip(".") in ("", "none") else parts[1]
        out[parts[0]] = (path, " ".join(parts[2:]).strip())
    return out


# -- what it wrote, checked --

def _self_files(root: Path) -> dict[str, str]:
    out = {}
    top = root / "Self"
    for path in sorted(top.rglob("*")) if top.is_dir() else []:
        if path.is_file() and not path.is_symlink():
            try:
                out[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                continue
    return out


def _keep_self(root: Path, target: Path) -> dict[str, str]:
    """A private copy of Self/ before the pass (it is never the Worker's): put back from it when the Worker touched it."""
    shutil.rmtree(target, ignore_errors=True)
    files = _self_files(root)
    for rel in files:
        with private_file(target / rel, "wb") as out:
            out.write((root / rel).read_bytes())
    return files


def _guard_self(root: Path, kept: Path, before: dict[str, str], named: set[str]) -> dict:
    """Self/ after the pass: what changed; each such file it named put back as it was (a new one set aside, never
    deleted); what changed and it did not name is said and left (it may be the person's own edit meanwhile)."""
    now = _self_files(root)
    changed = sorted(p for p in set(before) | set(now) if before.get(p) != now.get(p))
    put_back, aside, left = [], [], []
    for rel in changed:
        if rel not in named:
            left.append(rel)
            continue
        if rel in before:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(kept / rel, root / rel)
            put_back.append(rel)
        elif (root / rel).exists():
            spare = folder() / "set-aside" / rel
            spare.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(root / rel), spare)
            aside.append(rel)
    return {k: v for k, v in (("put_back", put_back), ("set_aside", aside), ("left", left)) if v}


def _in_form(root: Path, rel: str, item_id: str) -> str:
    """Why a summary it names for an item is not in Light's own form ("" when it is): inside Memory/Conversations, its
    head naming that item, its nine sections there."""
    from core import life
    safe = night.life_path(root, rel)
    if not safe or not safe.startswith(PLACES[0]):
        return "not in Memory/Conversations"
    try:
        text = (root / safe).read_text(errors="replace")
    except OSError:
        return "not there"
    head = life._summary_meta_text(text)
    if head.get("source_ref", "").strip("` ") != item_id:
        return "its head does not name the item"
    titles = {title for _, title in life.summary_titles(text.split("\n"))}
    if lacks := [t for t in life.SUMMARY_SECTIONS if t not in titles]:
        return "without " + ", ".join(lacks)
    return ""


def _receipt(root: Path, attempt: dict, line: dict) -> str:
    """The run's own receipt in Life (99_System/night-runs/): what was given, read, refused and left, by count and
    source, and why a source was unavailable; never a byte of what was read."""
    rel = f"{RECEIPTS}/{dt.datetime.now():%Y-%m-%dT%H%M%S}--acquaint--{attempt['route']}.md"
    done, held = line.get("read", []), line.get("held", {})
    body = [f"# Getting to know you, one pass on {PROVIDER[attempt['route']]}", "",
            f"- **when:** {_when(attempt['began'])} to {_when(time.time())}",
            f"- **outcome:** {line['how']}" + (f" ({line['why']})" if line.get("why") else ""),
            f"- **given:** {len(attempt['items'])} item(s), about {sum(i['size'] for i in attempt['items']) / 1024 ** 2:.1f} MB",
            f"- **read and checked:** {len(done)}", f"- **not counted as read:** {len(held)}",
            f"- **tokens used:** {_used(line.get('usage') or {}):,}", "", "## Sources", ""]
    for s in attempt.get("sources", []):
        body.append(f"- {s['id']} ({PROVIDER.get(s['route'], s['route'])}): {s['status']}, {s['items']} item(s), "
                    f"{s['due']} not read yet" + (f"; refused or skipped: {s['skipped']}" if s.get("skipped") else ""))
    for route, why in (attempt.get("waits") or {}).items():
        body.append(f"- {PROVIDER[route]}: waits ({why})")
    if held:
        body += ["", "## Not counted as read (read again next time)", ""]
        body += [f"- {item}: {why}" for item, why in sorted(held.items())]
    guard = line.get("self") or {}
    for title, paths in (("Put back in Self/ as it was", guard.get("put_back")),
                         ("Set aside from Self/ (kept in Light's state)", guard.get("set_aside")),
                         ("Changed in Self/ and not named (left as it is)", guard.get("left")),
                         ("Changed elsewhere and not named (left as it is)",
                          [p for p in line.get("unnamed") or [] if not p.startswith("Self/")])):
        if paths:
            body += ["", f"## {title}", ""] + [f"- {p}" for p in paths[:40]]
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(body) + "\n")
    return rel


def _line_of(attempt: dict) -> dict:
    """What a pass's line says, worked out once from its outcome and what it left (kept in the journal)."""
    from core import accounts, life
    outcome = attempt["outcome"]
    root = life.life()
    text = (outcome.get("output_text") or "").strip()
    state = outcome.get("state")
    how = "work" if state == "completed" and text else "stopped" if state == "stopped" else "failed"
    limited = outcome.get("failure_class") in accounts.LIMITED
    why = outcome.get("why") or outcome.get("error_text") or outcome.get("failure_class") or ""
    named = night.named_changes(text)[1] if how == "work" else []
    if how == "work" and night._said_after(text, night.CHANGED) is None:
        how, why = "failed", f'its Worker did not hand back its "{night.CHANGED}" list'
    began = (night._read(night.folder(ID) / f"before-{attempt['occurrence']}.json") or {}).get("files") or {}
    life_changes = night.wrote(ID, attempt["occurrence"], named) if root else {}
    inside = {r for r in (night.life_path(root, n) for n in named) if r} if root else set()
    outside = sorted(r for r in inside if not r.startswith(PLACES)) + list(life_changes.get("named_outside") or [])
    self_guard = (_guard_self(root, folder() / f"self-{attempt['occurrence']}", attempt["self"], inside)
                  if root and "self" in attempt else {})  # (every pass keeps its Self/ before it starts)
    # (a change it did not name counts as much as one it named: an injected conversation is exactly where a Worker would
    # not say what it wrote. Code cannot tell its unnamed change from one of the person's meanwhile, so it is left as it
    # is, never put back, and the pass fails: its items are read again next time)
    # (one exception, by content and never by place: a file only Light's own writers changed since the pass began, its
    # standing view written again by its clock or the menu bar app's calendar note, by the hashes each recorded outside
    # Life: core/life.light_wrote. A Worker's unnamed write to the same file, before or after one of hers, breaks that
    # chain, and still fails the pass)
    unnamed = sorted(p for p in life_changes.get("not_named") or []
                     if not p.startswith(PLACES) and not life.light_wrote(root, p, began.get(p)))
    if any(self_guard.values()):
        how, why = "failed", ("Self/ changed during the pass, which is the person's alone"
                              + ("; what it named there is put back as it was" if self_guard.get("put_back")
                                 or self_guard.get("set_aside") else "")
                              + ("; left as it is, not named by it: " + ", ".join(self_guard["left"][:5])
                                 if self_guard.get("left") else ""))
    elif outside and how == "work":
        how, why = "failed", "it named files outside Memory/Conversations/ and Insights/Learned/: " + ", ".join(outside[:5])
    elif unnamed and how == "work":
        how, why = "failed", ("files outside Memory/Conversations/ and Insights/Learned/ changed during the pass and "
                              "were not named (left as they are): " + ", ".join(unnamed[:5]))
    read, held = {}, {}
    given = {i["id"]: i for i in attempt["items"]}
    said = reads(text, set(given)) if how == "work" else {}
    for item_id, item in given.items():
        if item_id not in said:
            held[item_id] = "not handed back" if how == "work" else "the pass did not finish its work"
            continue
        path, none_why = said[item_id]
        if not path:
            if none_why:
                read[item_id] = {"size": item["size"], "mtime": item["mtime"], "summary": "", "why": none_why[:200]}
            else:
                held[item_id] = "no summary and no reason"
            continue
        if bad := _in_form(root, path, item_id):
            held[item_id] = f"its summary is {bad}" if bad.startswith(("not", "without")) else bad
            continue
        read[item_id] = {"size": item["size"], "mtime": item["mtime"], "summary": night.life_path(root, path)}
    return {"how": how, "why": why if how != "work" else "", "read": read, "held": held, "limited": limited,
            "usage": outcome.get("usage") or {}, "life": life_changes, "self": self_guard, "outside": outside,
            "unnamed": unnamed}


def _finish(attempt: dict) -> str:
    """A pass whose end xPerfect showed, finished as a journal: its outcome was kept first; then, each once and
    resumable after a crash, its line worked out, the cursor, the budget, its receipt and its history line."""
    from core import life
    path = folder() / "attempt.json"
    if "line" not in attempt:
        attempt["line"] = _line_of(attempt)
        _write(path, attempt)
    line, steps = attempt["line"], attempt.setdefault("finish", {})
    if not steps.get("cursor"):
        if line["read"]:
            acquaint.keep_read({k: {**v, "read_at": time.time()} for k, v in line["read"].items()})
        steps["cursor"] = True
        _write(path, attempt)
    if not steps.get("budget"):
        _count(attempt["route"], line["usage"], line["limited"])
        kept = _budget()
        kept.setdefault("last", {})[attempt["route"]] = time.time()
        _write(acquaint.folder() / "budget.json", kept)
        steps["budget"] = True
        _write(path, attempt)
    root = life.life()
    if not steps.get("receipt") and root:
        steps["receipt"] = _receipt(root, attempt, line)
        _write(path, attempt)
    if not steps.get("line"):
        result = (f"{len(line['read'])} of {len(attempt['items'])} read on {PROVIDER[attempt['route']]}"
                  + (f"; {len(line['held'])} to read again" if line["held"] else ""))
        schedules.done(ID, attempt["occurrence"], how=line["how"], result=result,
                       kept={"what": NAME, "repeat": "", "routine": ID}, route=attempt["route"],
                       why=line.get("why", ""), life=line.get("life") or None,
                       usage={k: v for k, v in (line.get("usage") or {}).items() if v} or None,
                       receipt=steps.get("receipt", ""))
        steps["line"] = True
        _write(path, attempt)
    shutil.rmtree(folder() / f"self-{attempt['occurrence']}", ignore_errors=True)
    for old in folder().glob("before-*.json"):
        old.unlink(missing_ok=True)
    (folder() / "batch.txt").unlink(missing_ok=True)
    path.unlink(missing_ok=True)
    total = attempt.get("total") or 0
    done_now = len(acquaint.cursor())
    night._status(ID, state="done", how=line["how"], route=attempt["route"], read=done_now, of=total,
                  **({"why": line["why"]} if line.get("why") else {}))
    log.info("pass on %s: %s; %d read, %d held", attempt["route"], line["how"], len(line["read"]), len(line["held"]))
    return line["how"]


# -- the run --

async def _watch(attempt: dict, xp) -> None:
    """While a pass goes on, online too: a call that begins or a conversation that moves makes it stop at once
    (never during a call or a live turn). Its items are read again next time."""
    if xp is None or attempt.get("first"):
        return  # (the first pass on Hybrid reads beside the first greeting: first_pass)
    while True:
        await asyncio.sleep(LOOK)
        if attempt.get("worker") and _live_turn():
            _write(folder() / "stop.json", {"why": "a call or a conversation began", "t": time.time()})
            attempt["asked_stop"] = attempt.get("asked_stop") or time.time()
            _write(folder() / "attempt.json", attempt)
            await xp.interrupt(attempt["worker"])
            return


def _claim() -> bool:
    """This process holds the pass (one at a time, never beside Sleep or Dreaming), decided under the schedules' lock."""
    with schedules.exclusive():
        claim = _read(folder() / "claim.json")
        if claim.get("process") and night._alive(claim["process"]) and claim["process"].get("pid") != os.getpid():
            return False
        if any(night._holds(r) for r in night.NIGHT):
            return False
        _write(folder() / "claim.json", {"routine": ID, "t": time.time(), "process": night._me()})
    return True


def _let_go() -> None:
    if night._pending(_read(folder() / "attempt.json")):
        return
    (folder() / "claim.json").unlink(missing_ok=True)


async def run(think=None, now: float | None = None) -> str:
    """One pass, start to end: "work", "failed", "stopped", "later" (not now: why is in its status) or "off". think:
    the run itself (xPerfect's, unless a test gives its own)."""
    if not _claim():
        return "later"
    try:
        return await _run(think, now)
    finally:
        _let_go()


async def _run(think, now) -> str:
    from brain.xperfect import THINKING_TITLE, XPerfect
    from core import life
    attempt_file = folder() / "attempt.json"
    held = _read(attempt_file)
    if think is not None and held.get("worker") and held.get("outcome") is None:
        held = {}  # (a test's own run: nothing at xPerfect to follow)
    if held.get("worker") and not held.get("ended") and held.get("outcome") is None:
        found = await _recover(held)
        if found is None:
            return "later"
        held = _read(attempt_file)
    if held.get("outcome") is not None:
        return _finish(held)
    if why := not_now():
        night._status(ID, state="waiting" if on() else "off", why=why)
        return "off" if not on() else "later"
    sources = acquaint.inventory()
    route, where, items, whys = pick(sources, now)
    total = sum(1 for s in sources for i in s["items"] if i["kind"] not in ("index", "tombstone"))
    if not route:
        why = "; ".join(f"{PROVIDER[r]}: {w}" for r, w in whys.items()) or "nothing new to read"
        night._status(ID, state="waiting", why=why, read=len(acquaint.cursor()), of=total)
        return "later"
    local, harness = where
    root = life.life()
    occurrence = schedules.stamp(schedules.instant(dt.datetime.now()))
    context = [i for s in sources if s["route"] == route for i in s["items"] if i["kind"] in ("index", "tombstone")][:400]
    batch_file = folder() / "batch.txt"
    with private_file(batch_file, "w") as f:
        f.write(batch_text(route, items, context))
    night.before(ID, occurrence)  # (each text file of Life before the pass: what it wrote is known)
    self_before = _keep_self(root, folder() / f"self-{occurrence}")
    attempt = {"occurrence": occurrence, "route": route, **night._where(local), "harness": harness,
               "items": [{k: i[k] for k in ("id", "size", "mtime")} for i in items], "total": total,
               "sources": acquaint.counts(sources), "waits": whys, "self": self_before, "began": time.time(),
               "first": _first(local),
               "worker": "", "run_id": "", "ended": False, "pid": os.getpid()}
    _write(attempt_file, attempt)
    (folder() / "stop.json").unlink(missing_ok=True)
    xp = XPerfect(local=local, title=THINKING_TITLE) if think is None else None
    if xp is not None:
        attempt["principal"] = await night._principal(xp)
        _write(attempt_file, attempt)

    def started(worker: str) -> None:
        attempt["worker"] = worker
        _write(attempt_file, attempt)
        night._status(ID, state="running", route=route, worker=worker, read=len(acquaint.cursor()), of=total)

    night._caffeinate()
    watch = asyncio.create_task(_watch(attempt, xp))
    outcome, why = None, ""
    try:
        outcome = await (think or xp.think)(f"Routine: {NAME}", instruction(route, batch_file, items), harness, "",
                                            wait=WAIT, started=started, owned=True, role=ROLE)
    except Exception as e:  # noqa: BLE001 (no room now, xPerfect away, a refusal: it says why and comes again)
        why = f"its Worker could not start ({type(e).__name__})"
    finally:
        watch.cancel()
    if xp is not None and attempt.get("worker"):
        shown = await night._shown_end(xp, attempt, attempt_file)
        if shown is None:
            said = attempt.get("why") or "its stop is asked, and xPerfect has not shown it ended"
            _write(attempt_file, {**attempt, "why": said})
            night._status(ID, state="waiting", why=said, worker=attempt["worker"])
            return "later"
        if outcome is None:
            outcome = shown
        elif shown.get("state") in night.ENDED:
            outcome = {**outcome, "state": shown["state"] if outcome.get("state") != "timeout" else "timeout",
                       "usage": outcome.get("usage") or shown.get("usage")}
    attempt["ended"] = True
    if outcome is None:
        _write(attempt_file, {**attempt, "why": why})
        night._status(ID, state="waiting", why=why)
        attempt_file.unlink(missing_ok=True)
        return "later"
    stop = _read(folder() / "stop.json")
    if outcome.get("state") in ("interrupted", "cancelled") and stop:
        outcome = {**outcome, "state": "stopped", "why": stop.get("why", "it was stopped")}
    _write(attempt_file, {**attempt, "outcome": outcome})  # (the journal's first step: never run again)
    return _finish(_read(attempt_file))


async def _recover(held: dict) -> bool | None:
    """A pass from before, followed where it ran (its xPerfect checked to be that one), to its end: True once its
    outcome is kept; None while it cannot be shown (nothing else starts on a guess)."""
    from brain.xperfect import THINKING_TITLE, XPerfect
    attempt_file = folder() / "attempt.json"
    try:
        xp = XPerfect(local=bool(held.get("local")), title=THINKING_TITLE)
    except (KeyError, OSError, ValueError, RuntimeError) as e:
        night._status(ID, state="waiting", why=f"its pass from before cannot be followed ({type(e).__name__})")
        return None
    if why := await night._not_same(held, xp):
        night._status(ID, state="waiting", why=why, worker=held.get("worker", ""))
        return None
    found = await night._follow(xp, held, attempt_file)
    if found is None:
        night._status(ID, state="waiting", why=held.get("why") or "xPerfect does not answer", worker=held.get("worker", ""))
        return None
    held = _read(attempt_file) or held
    if found["state"] == "none":
        attempt_file.unlink(missing_ok=True)
        return True
    _write(attempt_file, {**held, "ended": True, "outcome": found})
    return True


def pending() -> bool:
    """Whether a pass from before is not over (its run, or its finishing)."""
    return night._pending(_read(folder() / "attempt.json"))


# -- the first-run start --

LOOK_AGAIN = 10 * 60  # s after a pass that found nothing it may do, before the clock starts another


def begun() -> bool:
    """Whether its first pass may come (stat only, every look of the clock): on Hybrid, once setup marked the first
    conversation ready (.first-ready: her direct mind is up, the greeting has not to wait for it, the Workers read
    online); on the Local profile, only after the first conversation, once no call is on (its Worker needs this Mac's
    model, which serves her voice during a call). An install from before .first-ready counts once it has a conversation."""
    from core import relationship, state
    try:
        spoke = relationship.LOG.stat().st_size > 0
    except OSError:
        spoke = False
    ready = (state.logs() / ".first-ready").exists()
    if os.environ.get("WORKERS", "local") == "local":
        return spoke and not call_live()
    return ready or spoke


def due(now: float | None = None) -> bool:
    """Whether the clock's upkeep starts a pass now: a pass from before to take up; else it is on, its first-run start
    has come, no pass is held, the last look is LOOK_AGAIN old, and nothing stops one now. Stat only while it is off."""
    if pending():
        return True
    if not on() or not begun():
        return False
    now = now or time.time()
    status = night.status(ID)
    try:
        since = dt.datetime.fromisoformat(str(status.get("since"))).timestamp()
    except ValueError:
        since = 0.0
    if status.get("state") in ("waiting", "done", "off") and now - since < LOOK_AGAIN:
        return False
    return not night._holds(ID) and not not_now()


def start() -> bool:
    """A pass started in a process of its own, when it is on and none runs (the clock's upkeep, every look), or a pass
    from before taken up again. False when none was started."""
    if not (on() or pending()):
        return False
    claim = _read(folder() / "claim.json")
    if claim.get("process") and night._alive(claim["process"]):
        return False
    if not pending() and not_now():
        return False
    try:
        out = log_file("acquaint.log")
        subprocess.Popen([sys.executable, "-m", "brain.acquaint", "run"], cwd=ROOT, stdin=subprocess.DEVNULL,
                         stdout=out, stderr=out)
    except OSError:
        return False
    return True


def line() -> str:
    """One typed line for her turn notes, beside the work she runs for them, while it is on: what it has read so far,
    and whether a pass runs now (no model; "" while it is off)."""
    if not on():
        return ""
    status = night.status(ID)
    read, of = status.get("read"), status.get("of")
    got = (f" {read} of {of} of their conversations with other AI apps on this Mac read so far."
           if isinstance(read, int) and isinstance(of, int) and of else "")
    now = "running now, by itself" if status.get("state") == "running" and night._holds(ID) else "on, in the background"
    return f"Getting to know you ({now}: no job of theirs, nothing for them to wait for).{got}"


# -- The one moment after the first conversation: nothing is asked during first run. Once the first
#    conversation is over (setup done, no call on, the conversation quiet QUIET), the clock's upkeep leaves ask.json for
#    the menu bar app, which asks only while it is there, in one moment: while Getting to know you is on, one plain yes
#    for their browser history, then macOS's own Calendar prompt (a grant is the asking app's: only the app can read
#    their calendar), and, when Safari is their browser and they said yes, System Settings at Full Disk Access; while
#    My days ahead alone is on (or its Calendar answer is still missing), a short question of its own for their
#    Calendar, then macOS's prompt. The app keeps the answers in permissions.json (core/acquaint.permissions), and from
#    then on its calendar note in Life's Calendar/ and a copy of Safari's history in Light's state. A moment still
#    waiting for the app is taken back when a call begins or they speak again. --

def ask_file() -> Path:
    return acquaint.STATE_ROOT / "core" / "acquaint" / "ask.json"


def asks() -> list[str]:
    """What the moment would ask now, each once ever: browser history while Getting to know you is on, Calendar access
    while My days ahead is on (core/life.days_on) and no answer for it is kept."""
    from core import life
    given = acquaint.permissions()
    return [name for name, due in (("browser", on() and not given.get("asked_at")),
                                   ("calendar", life.days_on() and not given.get("calendar"))) if due]


def ask_due(now: float | None = None) -> bool:
    """Whether the moment is due now (every look of the clock): something to ask, none left waiting, setup's first
    conversation had and over."""
    from core import relationship, state
    if ask_file().exists() or not asks():
        return False
    # (setup's first conversation is over: .first-ready, or, on a Mac set up before setup wrote that mark, .setup-done
    # with no first conversation pending and no first run going: without it such a Mac was never asked)
    logs = state.logs()
    over = (logs / ".first-ready").exists() or ((logs / ".setup-done").exists() and not any(
        (logs / mark).exists() for mark in (".first-conversation-pending", ".first-run")))
    if not over or call_live():
        return False
    try:
        st = relationship.LOG.stat()
    except OSError:
        return False
    return st.st_size > 0 and (now or time.time()) - st.st_mtime >= QUIET


def ask() -> None:
    """The moment left for the menu bar app to show (it removes the file when it has asked)."""
    path = ask_file()
    acquaint.private_dir(path.parent)
    with private_file(path, "w") as f:
        f.write(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "asks": asks()}))


def unask() -> None:
    """The moment taken back while it waits for the app, when a call began or they spoke again since it was left (stat
    only): it is left again once all is quiet, so it never comes up in the middle of a call or a conversation."""
    from core import relationship
    path = ask_file()
    try:
        left = path.stat().st_mtime
    except OSError:
        return
    try:
        spoke = relationship.LOG.stat().st_mtime > left
    except OSError:
        spoke = False
    if call_live() or spoke:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if sys.argv[1:] == ["run"]:
        print(asyncio.run(run()))
    else:
        sys.exit("python -m brain.acquaint run")
