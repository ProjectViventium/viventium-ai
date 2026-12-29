"""The Help skill is offered at Worker admission. The duty to use it is never inferred from text."""

import asyncio
import json
import os
import re
from pathlib import Path

from core import jobs

SKILL = Path(__file__).with_name("skills") / "help"
ON_COPY = "I’m working on a copy. Your own Viventium AI stays as it is."
CHECKING = "I’m checking the copy."
ENDED = "I couldn’t continue the work on the copy. Should I prepare a report?"


def attended(job):
    return bool(job.get("asked") and job.get("input_revision") and not job.get("schedule") and not job.get("quiet"))


def brief_for(job_id, brief):
    if not attended(jobs.get(job_id)):
        return brief
    line = (SKILL / "when.md").read_text().strip().format(
        skill=SKILL / "SKILL.md", job=job_id)
    # Keep optional skills with the Worker's capabilities, before personal context and the request.
    parts = re.split(r"(\n## What [^\n]+ knows about the user\n)", brief, maxsplit=1)
    if len(parts) == 1:
        return brief if brief.startswith(line) else f"{line}\n\n{brief}"
    tools, heading, rest = parts
    if tools.endswith(line + "\n"):
        return brief
    return f"{tools}\n{line}\n{heading}{rest}"


def saying(conversation):
    """The person's job in this conversation whose Help has a line for them."""
    return next((j for j in jobs.peek().values() if j.get("conversation_id") == conversation
                 and j.get("help_line") and attended(j)), None)


def reply(conversation, outcome):
    """Full reports, trial files and health are for the Mac card alone, also during an early read."""
    if outcome.get("state") in ("completed", "needs_input") and (job := saying(conversation)):
        return {"state": "needs_input" if job.get("help_asks") else outcome["state"], "output_text": job["help_line"]}


async def beside(xp, line, conversation, outcome, snap, whole, goal_id, prior_runs):
    """Help's line stands for its own Worker's words. What the rest of the job made, said or missed is told as ever."""
    from brain import xperfect
    from core.help_copy import outside_copy

    job, goals = saying(conversation) or {}, snap.get("goals") or []
    helper = job.get("help_worker") or (goals[-1].get("worker_id") if goals and (goal_id or len(goals) == 1) else None)
    if job.get("help_owes"):  # (a review ran in between: the others' results were not told yet)
        goals = [*(g for g in whole.get("goals") or [] if g.get("worker_id") and g not in goals
                   and g.get("run_id") not in prior_runs), *goals]
        outcome = {**outcome, "goals": goals, "output_text": ""}
    mine = [g for g in goals if g.get("worker_id") == helper] if len(goals) > 1 else goals
    if len(goals) > 1 and mine and mine[-1].get("state") not in ("completed", "needs_input"):
        line = None  # (Help itself ended without it)
    if line and line["output_text"] in (ON_COPY, CHECKING) and not job.get("help_review"):
        # Its try ended with words alone: what it said at the end stands, never that it is still at work.
        line = await xp._framed(conversation, {**line, "output_text": ""},
                                [await xp.goal_result(conversation, mine[-1]["goal_id"])]) if mine else None
        if line and not line["output_text"]:
            jobs.amend(job["job_id"], help_line=ENDED, help_asks=True)
            line = {"state": "needs_input", "output_text": ENDED}
    # Keep each run with other work, including one whose files still need a second look.
    only_help = []
    for goal in mine:
        if line is None and goal.get("state") not in ("completed", "needs_input"):
            continue  # (Help ended without its line: why is told, as any other piece's)
        files = await xp.deliverables(goal) if goal.get("run_id") else []
        if files is not None and not any(map(outside_copy, files)):
            only_help.append(goal)
    if line and len(only_help) == len(goals) and not whole.get("unplaced") and not outcome.get("named"):
        return line
    own = [g for g in outcome.get("goals") or [] if g not in only_help]
    told = await xp._told(conversation, {**outcome, "goals": own}, {**snap, "goals": goals}, whole,
                          goal_id, prior_runs)
    words = told.get("output_text") or ""
    for goal in only_help if not own else ():  # (its own words, where the coordinator's report names them)
        if raw := (await xp.goal_result(conversation, goal["goal_id"])).strip():
            words = f"\n\n{words}\n\n".replace(f"\n\n{raw}\n\n", "\n\n", 1).strip()
    for goal in own:
        if goal.get("state") in ("failed", "blocked") and not (
                await xp.goal_result(conversation, goal["goal_id"])).strip():
            words += "\n\n" + (goal.get("failure_user_message") or xperfect.NO_REASON)
    if line and line["output_text"].replace("’", "'") not in words.replace("’", "'"):
        words += "\n\n" + line["output_text"]
    return {**told, "state": line["state"] if line else outcome["state"], "output_text": words.strip()}


def asked(job, goals, review):
    """The goal their answer or a review is for, where that is not simply the job's last: the Worker that ran Help, when it
    asked or is reviewed; else the one that waits for them; else Help's again, when its try ended with its own words
    (beside), its question in those."""
    saved = jobs.get(job) or {}
    mine = next((g for g in reversed(goals) if g["worker_id"] == saved.get("help_worker")), None)
    if review or saved.get("help_asks"):
        return mine
    waits = next((g for g in reversed(goals) if g.get("state") == "needs_input"), None)
    if not waits and mine and mine.get("state") == "completed" and saved.get("help_line") in (ON_COPY, CHECKING):
        return mine
    return waits


def answered(job):
    """Their next words are in: a line already told is never told again."""
    if (jobs.get(job) or {}).get("help_line"):
        jobs.amend(job, clear=("help_line", "help_asks", "help_owes"))


async def review(client, conversation):
    """Run only after the builder's turn ends. A one-slot Mac now has room for a fresh reader."""
    from brain import xperfect
    from core import help as cards, help_copy, helpers

    job = next((j for j in jobs.peek().values() if j.get("conversation_id") == conversation
                and j.get("help_review") and attended(j)), None)
    if not job:
        return ""
    key, ticket = job["help_review"]
    waiting = ticket
    identity = job["job_id"]
    profile, account = xperfect.parts(cards.worker_route(job))
    ask = False
    try:
        packet = await asyncio.to_thread(help_copy.packet, key, ticket)
        instructions = "\n\n".join([(SKILL / "check.md").read_text(),
                                     (SKILL.parent / "review-loop/SKILL.md").read_text(), json.dumps(packet)])
        if profile == xperfect.LOCAL:
            if not client.here():
                raise ValueError
            profile, account = client.profile, ""
        if not profile:
            raise ValueError
        result = await client.think("Review a copy", instructions, profile, account=account, wait=300,
                                    role="Independent reviewer for this job. Read the evidence only. Change nothing.")
        if result["state"] != "completed" or result.get("unframed"):
            raise ValueError
        verdict = helpers.json_object(result["output_text"])
        current = jobs.get(identity)
        if (current.get("help_review") != [key, ticket] or current.get("state") not in jobs.WORKING
                or current.get("state") in jobs.STOPPING):
            return ""
        step = await asyncio.to_thread(help_copy.decide, key, ticket, verdict)
        if step == "ready":
            line = "The copy is ready in the chat on your Mac. Would you like to try it?"
            ask = True
        elif step == "after_report":
            line = "The copy is ready in the chat on your Mac. You can try it after the report."
            ask = True
        elif step == "stopped":
            try:
                reason = cards.plain(verdict["gap"]) if len(verdict["gap"]) <= 90 else ""
            except cards.Refused:
                reason = ""
            line = "I couldn’t verify " + (reason or "the fix in the copy") + ". Should I prepare a report instead?"
            ask = True
        else:
            waiting = None  # decide consumed this ticket. Only a new check can be waiting now.
            note = (f"Independent review of {packet['stage']}. Next step: {step}.\n"
                    f"{verdict['reason']}\nFollow {SKILL / 'SKILL.md'} in the original job. "
                    f"Your brief is {xperfect.job_text(identity, 'brief')}.")
            if not jobs.amend(identity, clear=("help_review",)):
                await asyncio.to_thread(help_copy.stopped, key, waiting)
                return ""
            goal = await client.answer(conversation, f"check-{ticket}", note, job=identity, review=True)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, xperfect.httpx.HTTPError):
        if await asyncio.to_thread(help_copy.stopped, key, waiting):
            line = ("I couldn’t get an independent check, so nothing changed. Should I prepare a report?"
                    if waiting else ENDED)
            ask = True
        elif waiting is None and (jobs.get(identity) or {}).get("help_review"):
            # The next check proves the Worker received the instruction. Follow its existing goal.
            goal = f"{xperfect.split(conversation)[1]}-check-{ticket}"[:160]
        else:
            return ""
    if not ask:
        jobs.amend(identity, goal_id=goal, help_owes=bool(job.get("help_owes") or not job.get("goal_id")))
        return goal
    jobs.amend(identity, clear=("help_review",), help_line=line, help_asks=ask)
    return ""


def worker(action, brief, data):
    from brain.xperfect import job_text
    from core import help as cards

    key = brief.name.removesuffix("-brief.txt")
    job = jobs.get(key)
    if (not key or job_text(key, "brief") != brief or not brief.is_file() or not attended(job)
            or job.get("state") not in jobs.WORKING or job.get("state") == "stopping"):
        raise cards.Refused("Help needs the person's own active job.")
    if action == "help_status":
        return cards.status(key)
    data = dict(data)
    if me := os.environ.get("GLASSHIVE_WORKER_ID"):  # (xPerfect names each Worker to what it runs)
        jobs.amend(key, help_worker=me)
    if action == "help_health":
        health = job.get("help_health") or cards.help_health(job)
        if not jobs.amend(key, clear=("help_line", "help_asks"), help_health=health):
            raise cards.Refused("That job ended.")
        return health
    if action == "help_ask":
        line = data.get("question")
        if (not isinstance(line, str) or len(line.strip()) < 3 or len(line) > 220
                or len(re.findall("[?？؟]", line)) > 1 or any(c in line for c in "\n\r/@\\")):
            raise cards.Refused("Ask just one short question without personal details.")
        jobs.amend(key, help_line=line, help_asks=True)
        return line
    if action == "help_send":
        if set(data) - {"summary", "idea", "omit"}:
            raise cards.Refused("Only the plain description belongs here.")
        cards.help_send(data.get("summary"), job=job, idea=data.get("idea", False), omit=data.get("omit", []))
        line = "What I’d send is in the chat on your Mac. You can check every line there before you press Send."
    elif action in ("help_copy", "help_revise"):
        from core import help_copy
        dest = help_copy.begin(job, data, revise=action == "help_revise")
        jobs.amend(key, help_asks=False, help_line=ON_COPY)
        return {"copy": str(dest), "prompt": (SKILL / "prompt.md").read_text()}
    elif action == "help_check":
        from core import help_copy
        ticket = help_copy.prepare(job, data)
        jobs.amend(key, help_review=ticket, help_asks=False, help_line=CHECKING)
        return "Finish this turn now. The independent review comes back to this same job."
    elif action == "help_example":
        from core import help_copy
        help_copy.example(job, data)
        line = "The result is in the copy. How did that work for you?"
        jobs.amend(key, help_line=line, help_asks=True)
        return line
    else:
        raise cards.Refused("Help can only prepare the card.")
    jobs.amend(key, help_line=line, help_asks=False)
    return line


if __name__ == "__main__":
    import sys

    from core.help import Refused

    try:
        from brain.xperfect import job_text
        _, operation, job = sys.argv
        payload = {} if operation in ("help_health", "help_status") else json.loads(sys.stdin.read(4097))
        if not isinstance(payload, dict):
            raise ValueError
        print(json.dumps(worker(operation, job_text(job, "brief"), payload), ensure_ascii=False))
    except Refused as e:
        sys.exit(str(e))
    except (OSError, ValueError, TypeError, KeyError):
        sys.exit("I couldn't prepare this. Nothing was sent.")
