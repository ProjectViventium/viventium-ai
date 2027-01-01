"""Private Help cards. A Worker can prepare one. Only the local conversation can approve a revision."""

import json
import os
import platform
import re
import secrets
import time
import unicodedata

from core import jobs, state
from core.paths import ROOT

FILE = state.STATE_ROOT / "core" / "help.json"
SKILLS = ROOT / "brain/skills"

# The receiver takes these same patterns from fields.py.
PRIVATE = (
    (r"\S@\S", "email address"),
    (r"://|[Ww]{3}\.|(?:^|\s)[^\s/\\]+\.[^\W\d_]{2,}/\S", "link"),
    (r"\\\S|~/|(?<![^\W\d_])(?<!\d)/[^\s/]+/\S", "file path"),  # (not on/off/auto, nor /gif)
    (r"\d(?:[\s‐‑‒–—―−-]*\d){6,}", "long number"),
    (r"(?=[A-Za-z0-9_-]*[A-Za-z])(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{20,}", "key"),
    # Last, and never asked of a line of code: a place as a Worker's answer names it, "Desktop/Photos/beach.jpg".
    (r"(?<![A-Za-z0-9_/])(?:Desktop|Documents|Downloads|Movies|Music|Pictures|Public)/\S", "file path"),
)


class Refused(ValueError):
    pass


def plain(text, *, edit=False):
    if (not isinstance(text, str) or not 1 <= len(text) <= (128 if edit else 600)
            or not edit and len(text.strip()) < 3
            or any(not c.isprintable() and unicodedata.category(c) != "Zs" for c in text)):
        raise Refused("Please use 3 to 600 characters.")
    # Check full width characters too, without changing a word on the card.
    form = unicodedata.normalize("NFKC", text)
    for pattern, item in PRIVATE[:-1] if edit else PRIVATE:
        if re.search(pattern, form):
            raise Refused(f"Please leave out the {item}.")
    return text


def shareable(text):
    """Take a person's words as they come. A private part becomes [link] and the like, which they see before Send."""
    if not isinstance(text, str):
        raise Refused("I need a short report or idea.")
    text = "".join(c for c in " ".join(text.split()) if c.isprintable())
    form = unicodedata.normalize("NFKC", text)
    for pattern, item in PRIVATE:
        while found := re.search(pattern, form):
            before = form[:found.start()] + re.match(r"\s*", found[0])[0]
            # The whole word goes. Chinese and Japanese put no space before an address.
            before = re.sub(r"[^\s\u2e80-\uffff]+$", "", before)
            word = form[len(before):found.end()] + re.match(r"[^\s。、」』】”»]*", form[found.end():])[0]
            if item == "file path":  # A name may hold spaces: up to its closing quote, its next slash or its ending.
                word += re.match(r"(?:\s+\S*[/\\]\S*)*", form[len(before) + len(word):])[0]
                rest = form[len(before) + len(word):]
                close = {'"': '"', "'": "'", "`": "`", "“": "”", "‘": "’", "«": "»"}.get(word[0])
                if close and close not in word[1:] and close in rest:
                    word += rest[:rest.index(close) + 1]
                elif not re.search(r"\.\w{1,5}$|[.!?]$", word):
                    word += re.match(r"(?:(?:\s+[^\s.]+){0,8}?\s+\S*\.(?=\w*[^\W\d_])\w{2,5}\b)?", rest)[0]
            word = word.rstrip(".,;:!?")
            text = form = before + f"[{item}]" + form[len(before) + len(word):]
    return plain(text)


def installed():
    """Use the running release, which may have been copied out of the signed bundle."""
    from core.updates import version

    if (ROOT / ".vx-release").is_file() and (ROOT / ".vx-version").is_file():
        try:
            number = version(ROOT)
            if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){1,3}", number):
                return number
        except (OSError, ValueError):
            pass
    return "Development copy"


def release():
    """Distinguish two signed builds with the same display version. Keep the stamp on this Mac."""
    display = installed()
    if display != "Development copy":
        try:
            stamp = (ROOT / ".vx-release").read_text().strip()
            if re.fullmatch("[0-9a-f]{64} packaged", stamp):
                return display + "/" + stamp[:64]
        except OSError:
            pass
    return display


def newer(current, previous):
    def parts(text):
        version = text.partition("/")[0]
        return tuple(map(int, version.split("."))) if re.fullmatch(r"\d+(?:\.\d+)+", version) else ()
    return parts(current) > parts(previous) or (parts(current) == parts(previous) and "/" in current and current != previous)


def duration(seconds):
    return ("under 2 seconds" if seconds < 2 else "2 to 5 seconds" if seconds <= 5 else
            "under a minute" if seconds < 60 else "a minute or more")


def worker_route(job):
    """The place actually running the job, including a move to a backup."""
    if job.get("place") == "local" or os.environ.get("WORKERS") == "local":
        return "local"
    return (job.get("fallback") or job.get("route") or job.get("harness") or "").split(",")[-1]


def help_health(job=None):
    """Only facts that already have typed sources. Do not run sign-in checks, scan logs or ask a model."""
    from core.doctor import errors

    facts = {"Version": installed(), "Mac": {"arm64": "Apple silicon", "x86_64": "Intel"}.get(platform.machine(), "Unknown")}
    if system := re.match(r"^\d{1,2}\.\d{1,2}\b", platform.mac_ver()[0]):
        facts["System"] = f"macOS {system[0]}"
    if job:
        if mode := {"call": "Voice", "typed": "Text"}.get(job.get("channel")):
            facts["Mode"] = mode
        names = {"codex-cli": "ChatGPT", "claude-code": "Claude", "grok-build": "Grok", "local": "On this Mac"}
        if name := names.get(worker_route(job).partition("@")[0]):
            facts["Worker"] = name
    now = time.time()
    failures = [j for j in jobs.peek().values() if j.get("state") == "failed"
                and isinstance(j.get("result_at"), (int, float)) and 0 <= now - j["result_at"] < 3600]
    if failures:
        facts["Failed jobs in the past hour"] = str(min(len(failures), 999))
        last = max(failures, key=lambda j: j["result_at"])
        if isinstance(last.get("t"), (int, float)) and last["t"] < last["result_at"]:
            facts["Last job before it failed"] = duration(last["result_at"] - last["t"])
    for kind, count in errors(state.logs()).items():
        facts[state.OPTIONAL_FAILURES[kind].capitalize() + " in the past day"] = str(min(count, 999))
    return facts


def report_fields():
    return {
        "Version": r"Development copy|\d{1,3}(?:\.\d{1,3}){1,3}",
        "Mac": "Apple silicon|Intel|Unknown",
        "System": r"macOS \d{1,2}\.\d{1,2}",
        "Mode": "Voice|Text",
        "Connection": "Connected|Not connected",
        "Call": "Talk|Quiet|Listen",
        "Microphone": "On|Off",
        "Worker": "ChatGPT|Claude|Grok|On this Mac",
        "Last job before it failed": "under 2 seconds|2 to 5 seconds|under a minute|a minute or more",
        "Failed jobs in the past hour": r"[1-9]\d{0,2}",
        "Report": r"[1-9]\d{0,8}",
        "Receipt": "[0-9a-f]{32}",
        "Earlier receipt": "[0-9a-f]{32}",
        "Status": r"Tried and kept|Tried in a copy\. Needs a signed update\.",
        **{s.capitalize() + " in the past day": r"[1-9]\d{0,2}" for s in state.OPTIONAL_FAILURES.values()},
    }


def too_large(report):
    # Count the compact UTF8 JSON sent by httpx, including escaping and field names.
    return len(json.dumps(report, ensure_ascii=False, separators=(",", ":")).encode()) > 8192


def check_report(report):
    """Fail closed at both boundaries. Unknown fields, including untyped health data, never travel."""
    from core.help_copy import public_edit

    labels = report_fields()
    valid = isinstance(report, dict) and "Receipt" in report and len({"Problem", "Idea"} & report.keys()) == 1
    if valid and ("Report" in report) == ("Earlier receipt" in report):
        for field, value in report.items():
            if not isinstance(value, str):
                break
            if field in ("Problem", "Idea", "Tests", "Change"):
                plain(value)
                continue
            elif field == "Edit":
                if value and public_edit(value) == value:
                    continue
            elif field in labels and re.fullmatch(labels[field], value, flags=re.ASCII):
                continue
            break
        else:
            if too_large(report):
                raise Refused("This report is too large. Please leave out some details.")
            return
    raise Refused("I can’t send those details. Please check the report.")


ADDRESS = "https://viventium.ai/help"
CANONICAL = "https://www.viventium.ai/help"


def endpoint():
    """Only a release may contact the inbox. A test copy can reach its own loopback receiver only."""
    port = os.environ.get("VX_HELP_TEST_PORT", "")
    if (os.environ.get("VX_SETTINGS_OFFLINE") == "1" and re.fullmatch("[1-9][0-9]{4}", port)
            and 20000 <= int(port) < 65536 and not (ROOT / ".vx-release").exists()):
        return f"http://127.0.0.1:{port}/help"
    if not port and os.environ.get("VX_SETTINGS_OFFLINE") != "1" and installed() != "Development copy":
        return ADDRESS
    return ""


def request_id():
    return secrets.token_hex(16)


def save(card, phase):
    card.update(phase=phase, revision=request_id())
    return public(card)


def _withdrawn(card):
    """A preview is an exact approval. Do not display or send an older copy after Forget."""
    from core import life
    if not card.get("report") or life.revision() == (0, 0):
        return False
    try:
        changes = life.in_force()
        return any(changes.copied(text, card.get("prepared")) != text for text in card["report"].values()
                   if isinstance(text, str))
    except life.Unreadable:
        return True


def public(card):
    visible = {k: v for k, v in card.items() if k in
               ("id", "revision", "phase", "report", "number", "idea", "trial", "example", "undo", "change", "before", "away")}
    if _withdrawn(card):
        visible.pop("report", None)
    if card["phase"] == "filed" and card.get("copy", {}).get("stage") == "stopped":
        visible["stopped"] = card["copy"]["summary"]
    if card.get("pending_trial"):
        visible["pendingTrial"] = True
    if card.get("asked_update"):
        visible["old"] = True
    return visible


def status(job):
    """Never give a Worker a press or a card revision. It can read the outcome of its own job."""
    with jobs._locked(FILE, read_only=True) as cases:
        card = next((c for c in cases.values() if c.get("job") == job), None)
        if not card:
            return {"phase": "none"}
        return {"phase": card["phase"], "number": card.get("number"), "arrived": "number" in card and "report" not in card,
                "available": bool(endpoint()) and "away" not in card,
                "stage": card.get("copy", {}).get("stage"), "kept": bool(card.get("undo"))}


def omissions(case, fields):
    if not isinstance(fields, (list, tuple)) or not all(isinstance(k, str) for k in fields):
        raise Refused("I couldn’t check which details to leave out.")
    if fields:
        allowed = report_fields().keys() | {"*", "Change", "Edit", "Tests"}
        case["omit"] = sorted(set(case.get("omit", ())) | (set(fields) & allowed))
    return case.get("omit", ())


def preview(case, summary, facts, omit=(), fix=None):
    omit = omissions(case, omit)
    report = {"Idea" if case["idea"] else "Problem": summary,
              **{k: v for k, v in facts.items() if k not in omit and "*" not in omit}}
    if fix:
        report.update({k: v for k, v in fix.items() if k not in omit})
    if case.get("number"):
        report["Report"] = str(case["number"])
        report["Earlier receipt"] = case["receipt"]
    report["Receipt"] = request_id()
    if "Edit" in report and too_large(report):
        del report["Edit"]
    check_report(report)
    case["prepared"] = time.time()
    case["report"] = report
    return save(case, "preview")


def help_send(summary, *, job=None, idea=False, omit=(), page_facts=None):
    """Save an exact preview. Even a direct request to send stops here."""
    summary = shareable(summary)
    job = job or {}
    if type(idea) is not bool:
        raise Refused("I need a short report or idea.")
    if any(summary.casefold() == bit.get("text", "").strip().casefold() for bit in job.get("asked", ())):
        raise Refused("Explain the problem in different words. Leave the conversation out.")
    facts = job.get("help_health") or help_health(job)
    if not job and page_facts:
        if type(page_facts.get("joined")) is bool:
            facts["Connection"] = "Connected" if page_facts["joined"] else "Not connected"
        if page_facts.get("joined") is True:
            if mode := {"talk": "Talk", "wing": "Quiet", "listen": "Listen"}.get(str(page_facts.get("mode"))):
                facts["Call"] = mode
            if type(page_facts.get("talking")) is bool:
                facts["Microphone"] = "On" if page_facts["talking"] else "Off"
    with jobs._locked(FILE) as cases:
        case = next((c for c in cases.values() if job and c.get("job") == job["job_id"]), None)
        if not case:
            key = request_id()
            case = cases[key] = {"id": key, "job": job.get("job_id"), "idea": idea}
        if case.get("phase") in ("waiting", "sending", "trying", "ready"):
            raise Refused("This one is still in progress.")
        if case.get("number"):
            raise Refused("This report already has a number.")
        case["idea"] = idea
        return preview(case, summary, facts, omit)


def exact(cases, data, *phases):
    card = cases.get(data.get("id"))
    if not card or card["revision"] != data.get("revision") or card["phase"] not in phases:
        raise Refused("That changed. Check the latest card.")
    return card


def deliver(card_id):
    """The preview is already durably approved. No lock held across the network. Retry the same bytes."""
    import httpx

    with jobs._locked(FILE) as cases:
        card = cases.get(card_id)
        if not card or card["phase"] not in ("waiting", "sending") or card.get("until", 0) > time.time():
            return
        if _withdrawn(card) or not endpoint() or endpoint() != card["to"]:
            return
        check_report(card["report"])
        card["until"] = time.time() + 30
        revision = save(card, "sending")["revision"]
        report = card["report"]
    number, away = None, False
    try:
        options = dict(json=report, trust_env=False, follow_redirects=False, timeout=6)
        response = httpx.post(card["to"], **options)
        if (card["to"] == ADDRESS and response.status_code in (307, 308)
                and response.headers.get("location") == CANONICAL):
            response = httpx.post(CANONICAL, **options)
        away = response.status_code in (404, 405)  # (no such place: nothing leaves again without a press)
        response.raise_for_status()
        reply = response.json()
        if (isinstance(reply, dict) and reply.get("receipt") == report["Receipt"]
                and type(reply.get("number")) is int and 0 < reply["number"] <= 999_999_999
                and reply["number"] == card.get("number", reply["number"])):
            number = reply["number"]
    except (httpx.HTTPError, ValueError, OSError):
        pass
    with jobs._locked(FILE) as cases:
        card = cases.get(card_id)
        if not card or card["revision"] != revision:
            return
        if away:
            card.pop("to")
            card.update(until=0, away=int(time.time()))
            save(card, "preview")
        elif number is None:
            save(card, "waiting")
        else:
            card.setdefault("receipt", report["Receipt"])
            card.setdefault("version", release())
            card["number"] = number
            for field in ("report", "to", "until"):
                card.pop(field, None)
            save(card, "sent")


def installed_fixes(version):
    if version == "Development copy":
        return set()
    try:
        numbers = json.loads((SKILLS / "help/fixed.json").read_text())
    except (OSError, ValueError):
        return set()
    return {n for n in numbers if type(n) is int and n > 0} if isinstance(numbers, list) else set()


def cards(*, archive=False):
    from core import help_copy

    if not FILE.exists():
        return []
    with jobs._locked(FILE) as cases:
        version = release()
        fixed = installed_fixes(version)
        for card in cases.values():
            if (card.get("number") in fixed and newer(version, card.get("version", ""))
                    and card["phase"] in ("sent", "filed", "updated", "ready", "trying")):
                help_copy.remove(card)
                save(card, "fixed")
            elif (card.get("trial") and card.get("copy") and version != card["copy"]["version"]
                  and card["phase"] in ("sent", "filed", "ready", "trying")):
                card.pop("before", None)
                card.pop("example", None)
                card.pop("pending_trial", None)
                if card.get("asked_update") != version:
                    card["asked_update"] = version
                    save(card, "updated")
                elif card["phase"] == "ready":
                    save(card, "filed")
        return [public(c) for c in cases.values()
                if c["phase"] not in ("filed", "working") or c.get("undo")
                or archive and c["phase"] == "filed" and c.get("copy", {}).get("stage") in ("ready", "stopped")]


def page(data):
    action = data.get("action")
    if action == "preview":
        help_send(data.get("summary"), idea=data.get("idea", False), page_facts=data)
    elif action == "resume":
        with jobs._locked(FILE, read_only=True) as cases:
            due = [c for c in cases.values() if c["phase"] in ("waiting", "sending") and c.get("until", 0) <= time.time()]
        if due:
            deliver(min(due, key=lambda c: c.get("until", 0))["id"])
    elif action != "list":
        with jobs._locked(FILE) as cases:
            if action == "send":
                card = exact(cases, data, "preview")
                if _withdrawn(card) or data.get("shown") != card["report"]:
                    raise Refused("That changed. Check the latest card.")
                if not endpoint():
                    raise Refused("Sending isn’t available yet. Your report is still here.")
                check_report(card["report"])
                card.pop("away", None)
                card.update(to=endpoint(), until=0)
                save(card, "waiting")
            elif action == "omit":
                card = exact(cases, data, "preview")
                key = data.get("field")
                if key in ("Problem", "Idea", "Report", "Earlier receipt", "Receipt"):
                    raise Refused("That line is needed for the report.")
                # The card stays the one they see, so a second quick press counts and a quick Send fits what is left.
                omissions(card, [key])
                card["report"].pop(key, None)
            elif action == "no":
                card = cases.get(data.get("id"))
                if not card or card["phase"] not in ("waiting", "sending"):  # (each try gives a waiting one a new revision)
                    card = exact(cases, data, "preview")
                for field in ("report", "to", "until", "away"):
                    card.pop(field, None)
                if card.get("number") or card.get("undo") or card.get("copy"):
                    save(card, "ready" if card.pop("pending_trial", False) else "filed")
                else:
                    del cases[card["id"]]
            elif action == "dismiss":
                card = exact(cases, data, "sent", "fixed", "updated", "ready")
                if card["phase"] == "fixed" and not card.get("undo"):
                    del cases[card["id"]]
                else:
                    if card["phase"] == "fixed":
                        card.pop("number")
                    save(card, "ready" if card.pop("pending_trial", False) else "filed")
            else:
                from core import help_copy
                help_copy.choose(cases, data)
        if action == "send":
            deliver(card["id"])
    rows = cards(archive=True)
    return {"cards": [c for c in rows if c["phase"] != "filed" or c.get("undo")],
            "archive": [c for c in rows if c["phase"] == "filed" and not c.get("undo")],
            "available": bool(endpoint())}
