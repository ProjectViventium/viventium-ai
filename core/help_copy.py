"""A private working copy made from shipped source. It never contains the installed app's state."""

import difflib
import hashlib
import re
import shutil
import stat
import subprocess
from pathlib import Path

from core import help as cards, jobs, state
from core.paths import ROOT

SOURCE = {"brain", "core", "call", "settings", "speech", "tools"}
SUFFIXES = {".py", ".ts", ".tsx", ".js", ".css", ".md", ".swift", ".html", ".mjs", ".json"}
VIEW = {"theme": ("light", "dark", "system"), "face": ("small", "medium", "large", "auto")}


def copies():
    return state.STATE_ROOT.resolve() / "core" / "help-copies"


def folder(key):
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise cards.Refused("I couldn’t identify the copy.")
    path = copies() / key
    if path.resolve() != path:
        raise cards.Refused("I couldn’t verify the copy’s folder.")
    return path


def outside_copy(file):
    """A published file can also be a staged copy of a private source."""
    for path in (Path(file["workspace"]) / file["relative"], Path(file.get("source") or "")):
        if "help-copies" in path.parts:
            relative = path.resolve().relative_to(copies(), walk_up=True)
            if relative.parts and re.fullmatch("[0-9a-f]{32}", relative.parts[0]):
                return False
    return True


def source_files():
    listing = ROOT / ".vx-owned-files"
    if listing.is_file() and not listing.is_symlink():
        names = listing.read_text().splitlines()
    elif (ROOT / ".git").exists() and not (ROOT / ".vx-release").exists():
        names = subprocess.check_output(["git", "ls-files", "-z", "--", *sorted(SOURCE)], cwd=ROOT).decode().split("\0")
    else:
        raise cards.Refused("This copy has no list of source files.")
    for name in names:
        path = Path(name)
        if (path.suffix not in SUFFIXES or path.parts[0] not in SOURCE or ".." in path.parts
                or any(part.startswith(".") or part in {"node_modules", "state", "logs", "xperfect"} for part in path.parts)):
            continue
        original = ROOT / path
        if original.resolve() == original and original.is_file():
            yield path


def copy_source(key):
    dest = state.private_dir(folder(key) / "source")
    for rel in source_files():
        path = dest / rel
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, path)
        path.chmod(0o600)
    if not (dest / "core/help.py").is_file():
        raise cards.Refused("I couldn’t make a clean copy.")
    return dest


def changes(key):
    """Compare product source only. A link, binary or unreviewably large edit cannot become a trial."""
    dest = folder(key) / "source"
    if not dest.is_dir() or dest.resolve() != dest:
        raise cards.Refused("I couldn’t find the copy.")
    original = set(source_files())
    files = set()
    for path in dest.rglob("*"):
        # (a new .json is what a try wrote down, never source: only the program's own come along)
        if (path.is_symlink() or not path.is_dir() and (not path.is_file() or path.suffix not in SUFFIXES
                or path.suffix == ".json" and path.relative_to(dest) not in original)):
            raise cards.Refused("Only reviewable source belongs in the copy.")
        if path.is_file():
            files.add(path.relative_to(dest))
    diff = []
    for rel in sorted(original | files):
        path = dest / rel
        if (path.resolve() != path or (path.exists() and (not stat.S_ISREG(path.stat().st_mode)
                or path.stat().st_nlink != 1 or path.stat().st_size > 2_000_000))):
            raise cards.Refused("I couldn’t verify this copy.")
        old = (ROOT / rel).read_bytes() if rel in original else b""
        new = path.read_bytes() if rel in files else b""
        if old != new:
            diff.extend(difflib.unified_diff(old.decode().splitlines(keepends=True), new.decode().splitlines(keepends=True),
                                             str(rel), str(rel), lineterm="", n=1))
            if sum(map(len, diff)) > 12000:
                raise cards.Refused("This change is too large to check here.")
    return "\n".join(diff)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def public_edit(patch):
    """Omit file headers, context and any edit that fails the report check."""
    lines = patch.splitlines()
    changes_only = [s for s in lines if s.startswith(("+", "-")) and not s.startswith(("+++", "---"))]
    if not changes_only or len(changes_only) > 24:
        return ""
    try:
        for line in changes_only:
            cards.plain(line[1:], edit=True)
    except cards.Refused:
        return ""
    return "\n".join(changes_only)


def for_job(cases, job):
    return next((c for c in cases.values() if c.get("job") == job["job_id"] and c.get("copy")), None)


def begin(job, data, *, revise=False):
    summary = cards.shareable(data.get("summary"))
    with jobs._locked(cards.FILE) as cases:
        card = next((c for c in cases.values() if c.get("job") == job["job_id"]), None)
        omitted = cards.omissions(card or {}, data.get("omit", ()))
        if revise:
            if (not card or not card.get("copy") or card["phase"] not in ("ready", "trying", "filed")
                    or card.get("undo")):
                raise cards.Refused("I need the current copy before I can revise it.")
            patch = checked(card)
            copy = card["copy"]
            copy.update(stage="cause", summary=summary, baseline=digest(patch), round=copy.get("round", 1) + 1)
            for name in ("cause", "plan", "change", "tested", "fix"):
                copy.pop(name, None)
            for name in ("example", "change", "trial", "before"):
                card.pop(name, None)
            cards.save(card, "working")
            return folder(card["id"]) / "source"
        if card and card.get("copy"):
            if card["copy"]["stage"] == "stopped":
                raise cards.Refused("I stopped because the independent check didn’t pass.")
            return folder(card["id"]) / "source"
        if card and card["phase"] in ("waiting", "sending"):
            raise cards.Refused("The report is still going through.")
        key = card["id"] if card else cards.request_id()
        try:
            dest = copy_source(key)
        except Exception:
            shutil.rmtree(folder(key), ignore_errors=True)
            raise
        if not card:
            card = cases[key] = {"id": key, "job": job["job_id"], "idea": data.get("idea") is True, "omit": omitted}
        card["copy"] = {"stage": "cause", "summary": summary, "version": cards.release(), "reviews": []}
        if not card.get("report"):
            cards.save(card, "working")
    return dest


def remove(card):
    if card.get("copy"):
        path = folder(card["id"])
        if path.exists() and path.resolve() == path:
            shutil.rmtree(path)
        card.pop("copy")
    for name in ("change", "trial", "example", "before", "pending_trial", "asked_update"):
        card.pop(name, None)

def prepare(job, data):
    """The Worker submits evidence, never its own verdict. It finishes this turn before another Worker starts."""
    with jobs._locked(cards.FILE) as cases:
        card = for_job(cases, job)
        if not card:
            raise cards.Refused("Make the copy first.")
        trial = card["copy"]
        stage = trial["stage"]
        evidence = data.get("evidence")
        if (stage not in ("cause", "plan", "result") or stage != data.get("stage")
                or trial.get("waiting") or cards.release() != trial["version"]):
            raise cards.Refused("That check is no longer current.")
        if not isinstance(evidence, str) or not 10 <= len(evidence) <= 1800:
            raise cards.Refused("Give the reader a short explanation with evidence.")
        diff = changes(card["id"])
        if stage != "result" and digest(diff) != trial.get("baseline", digest("")):
            raise cards.Refused("The copy changed before the cause and the plan were checked.")
        if stage == "result":
            change = data.get("change")
            if diff:
                if change:
                    raise cards.Refused("Code can only be kept with a signed update.")
            elif (not isinstance(change, dict) or set(change) != {"setting", "value"}
                  or change.get("value") not in VIEW.get(change.get("setting"), ())):
                raise cards.Refused("There is no change here I can try safely.")
            trial.update(change=change, tested=cards.plain(data.get("tested")), fingerprint=digest(diff))
            if diff:
                trial["fix"] = cards.plain(data.get("fix"))
        trial.update(waiting=cards.request_id(), evidence=evidence)
        return card["id"], trial["waiting"]


def stopped(key, ticket):
    with jobs._locked(cards.FILE) as cases:
        card = cases.get(key)
        trial = card.get("copy") if card else None
        if trial and trial.get("waiting") == ticket and trial["stage"] in ("cause", "plan", "result"):
            trial.pop("waiting", None)
            trial["stage"] = "stopped"
            if card["phase"] == "working":
                cards.save(card, "filed")
            return True
        return False


def packet(key, ticket):
    with jobs._locked(cards.FILE, read_only=True) as cases:
        trial = cases[key]["copy"]
    if trial.get("waiting") != ticket or trial["version"] != cards.release():
        raise cards.Refused("The copy changed.")
    patch = changes(key)
    if digest(patch) != trial.get("fingerprint", digest("")):
        raise cards.Refused("The copy changed during review.")
    return {"request": trial["summary"], "stage": trial["stage"], "cause": trial.get("cause"),
            "plan": trial.get("plan"), "evidence": trial["evidence"], "tests": trial.get("tested"),
            "change": trial.get("change") or patch}


def decide(key, ticket, verdict):
    """Two tens refer to exactly one version of the change. Repetition without evidence is a stop."""
    check = packet(key, ticket)
    with jobs._locked(cards.FILE) as cases:
        card = cases[key]
        trial = card["copy"]
        if (trial.get("waiting") != ticket or not isinstance(verdict, dict)
                or any(type(verdict.get(k)) is not int or not 1 <= verdict[k] <= 10 for k in ("request", "principles"))
                or not all(isinstance(verdict.get(k), str) for k in ("reason", "gap"))
                or not verdict["reason"].strip()):
            raise cards.Refused("I couldn’t verify an independent review.")
        verdict = dict(verdict, reason=verdict["reason"][:900], gap=verdict["gap"][:900])
        gap = " ".join(verdict["gap"].lower().split())
        if (min(verdict["request"], verdict["principles"]) == 10) != (not gap):
            raise cards.Refused("The scores don’t match the review.")
        stage = trial["stage"]
        turn = trial.get("round", 1)
        previous = [v for v in trial["reviews"] if v["stage"] == stage and v["round"] == turn]
        trial["reviews"].append(dict(stage=stage, gap=gap, round=turn, evidence=trial["evidence"], request=verdict["request"],
                                     principles=verdict["principles"], reason=verdict["reason"]))
        trial.pop("waiting")
        if gap:
            if (previous and previous[-1]["gap"] == gap and previous[-1]["evidence"] == trial["evidence"]) or len(previous) >= 3:
                trial["stage"] = "stopped"
                if card["phase"] == "working":
                    cards.save(card, "filed")
                return "stopped"
            return "revise"
        if stage != "result":
            trial[stage] = check["evidence"]
            trial["stage"] = "plan" if stage == "cause" else "result"
            return trial["stage"]
        trial["stage"] = "ready"
        card["trial"] = trial["summary"]
        if trial.get("change"):
            card["change"] = trial["change"]
        if card["phase"] in ("preview", "sending", "waiting", "sent"):
            card["pending_trial"] = True
            return "after_report"
        cards.save(card, "ready")
        return "ready"

def checked(card):
    trial = card["copy"]
    if trial.get("stage") != "ready" or cards.release() != trial["version"]:
        raise cards.Refused("This change needs another check.")
    patch = changes(card["id"])
    if digest(patch) != trial["fingerprint"]:
        raise cards.Refused("The change is different from the one that passed review.")
    return patch


def example(job, data):
    """Only a result from the reviewed copy, after the person chooses to try it."""
    with jobs._locked(cards.FILE) as cases:
        card = for_job(cases, job)
        if not card or card["phase"] != "trying" or card.get("change") or not checked(card):
            raise cards.Refused("That copy is not being tried.")
        card["example"] = cards.plain(data.get("result"))
        cards.save(card, "trying")


def choose(cases, data):
    action = data.get("action")
    if action == "delete":
        card = cards.exact(cases, data, "ready", "updated", "filed", "sent", "trying")
        remove(card)
        cards.save(card, "filed")
        return
    if action == "again":
        card = cards.exact(cases, data, "filed")
        if card.get("undo") or not card.get("copy"):
            raise cards.Refused("That copy isn’t available for another trial.")
        checked(card)
        cards.save(card, "ready")
        return
    if action == "try":
        card = cards.exact(cases, data, "ready")
        checked(card)
        if any(c.get("phase") == "trying" for c in cases.values()):
            raise cards.Refused("Finish your current trial first.")
        card.pop("example", None)
        if change := card.get("change"):
            if change["value"] == data.get("before"):
                raise cards.Refused("You’re already using this setting.")
            if data.get("before") not in VIEW[change["setting"]]:
                raise cards.Refused("I couldn’t check your current setting.")
            card["before"] = data["before"]
        cards.save(card, "trying")
        return
    if action == "leave":
        cards.save(cards.exact(cases, data, "trying"), "ready")
        return
    if action == "back":
        card = cards.exact(cases, data, "preview", "filed", "sent", "fixed", "waiting", "updated")
        if not card.get("undo") or data.get("restored") != card["undo"]["before"]:
            raise cards.Refused("I couldn’t confirm the old setting.")
        card.pop("undo")
        if card["phase"] == "preview":
            card.pop("report", None)
            cards.save(card, "filed")
        elif card["phase"] != "waiting":
            cards.save(card, card["phase"])
        return
    if action not in ("kept", "share"):
        raise cards.Refused("That action isn’t available.")
    card = cards.exact(cases, data, "trying")
    patch = checked(card)
    trial = card["copy"]
    if change := card.get("change"):
        if action != "kept" or data.get("kept") != change["value"]:
            raise cards.Refused("I couldn’t confirm that setting.")
        card["undo"] = dict(change, before=card.pop("before"))
        fix = {"Change": f'{change["setting"]} = {change["value"]}', "Status": "Tried and kept"}
    elif action == "share" and patch and card.get("example"):
        fix = {"Change": trial["fix"], "Status": "Tried in a copy. Needs a signed update."}
        if edit := public_edit(patch):
            fix["Edit"] = edit
    else:
        raise cards.Refused("Only an existing setting can be kept here.")
    cards.preview(card, trial["summary"], cards.help_health(), fix={**fix, "Tests": trial["tested"]})
