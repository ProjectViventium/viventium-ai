"""Read only what the person opened. No work, clock, model or memory refresh starts here."""
import time

from core import jobs, life, schedules

# The worker's state, never a decision based on the words of the job.
STATES = {"starting": "Starting", "admitted": "Accepted", "queued": "Queued", "running": "In progress",
          "stopping": "Stopping", "unreachable": "Status unknown", "needs_input": "Needs you",
          "failed": "Failed", "stopped": "Stopped", "cancelled": "Cancelled", "completed": "Result",
          jobs.STOP_UNCONFIRMED: "Stop unconfirmed", jobs.BACKUP_ON_HOLD: "Backup on hold",
          jobs.ACCOUNTS_OUT: "Waiting"}


def _work(active: bool) -> list[dict]:
    now, items, count = time.time(), [], 0
    for job in jobs.peek(strict=True).values():
        # Respect a delayed, held, private-channel or explicitly quiet delivery. A question they pressed Stop on stays open.
        asks = job.get("held") == "stopped" and job.get("state") == "needs_input"
        if (job.get("dest") == "telegram" or (job.get("held") and not asks) or now < float(job.get("not_before") or 0)
                or jobs.kept_quiet(job)):
            continue
        state = job.get("state")
        finished = job.get("finished")
        if finished and now - finished >= jobs.FOLLOW_UP:
            continue
        approval = any(a.get("expires_at", 0) > now for a in (job.get("approvals") or {}).values())
        label = "Approval" if approval else STATES.get(state)
        if not label or not (job.get("request") or job.get("instruction")):
            continue
        step = ("", "")
        if not (approval or finished) and job.get("requirement") and state in ("running", "admitted", jobs.ACCOUNTS_OUT):
            from core.doctor import setup_step
            step = setup_step(job)
        current = not (approval or finished or step[0]) and jobs.working(job)
        if current:
            count += 1
        if current != active:
            continue
        if state == "stopping" and not current:
            label = STATES[jobs.STOP_UNCONFIRMED]
        needs = approval or state in ("needs_input", "failed", "unreachable", "stopping", *jobs.PROVISIONAL_RESULTS)
        detail = job.get("question") if state == "needs_input" else None
        source = ""
        if step[0]:
            label = "Needs you"
            detail, source = step
        elif not approval and (state == "unreachable" and jobs.unstarted(job)
                             or state == jobs.ACCOUNTS_OUT and not job.get("conversation_id")):
            from core.doctor import job_step
            label = "Waiting"
            detail, source = job_step(job)
        elif state == jobs.ACCOUNTS_OUT and not approval:
            detail = "Your job will start when an AI is available."
        if state == "completed" and not approval:
            # A Worker may describe a link without publishing a file. Use the current chat receipt.
            receipt = job.get("telling") or {}
            if job.get("worker_files_pending") or job.get("pending_publications"):
                label = "Files pending"
            elif (receipt.get("offered") and receipt.get("channel") in ("typed", "call")
                  and job.get("version") and receipt.get("version") == job["version"]):
                label = "File offered in chat"
            else:
                label = "Text result"
            detail = job.get("output")  # Never expose the internal result envelope or Worker brief.
        if job.get("moved_from") or job.get("fallback"):
            names = {"claude-code": "Claude", "codex-cli": "ChatGPT", "grok-build": "Grok", "local": "this Mac"}
            before = names.get((job.get("moved_from") or job.get("route") or "").partition("@")[0])
            after = names.get(((job.get("fallback") or "").split(",")[-1] or job.get("harness") or "").partition("@")[0])
            if before and after and before != after:
                detail = f"This job moved to {after} because {before} was unavailable." + (f" {detail}" if detail else "")
        at = job.get("result_at") or finished or job["t"]
        title = job.get("request") or "A job you asked for"  # (its words were forgotten, the job was not)
        card = {"id": job["job_id"], "label": label, "title": title[:500] + ("…" if len(title) > 500 else ""), "at": at}
        if source:
            card["source"] = source
        if step[0]:
            card["harness"] = ((job.get("fallback") or "").split(",")[-1] or job["harness"]).partition("@")[0]
        if detail:
            card["detail"] = detail[:2000] + ("…" if len(detail) > 2000 else "")
        priority = 0 if approval or "source" in card else 1 if needs else 2
        items.append((priority, -at, card))
    cards = [card for index, (priority, _, card) in enumerate(sorted(items, key=lambda item: item[:2]))
             if index < 6 or priority == 0]
    if count and not active:
        cards.insert(1, {"id": "@active", "source": "active", "title": f"{count} in flight"})
    return cards


def _life() -> list[dict]:
    # Use the same model-written priorities as Memory, with corrections and forgotten lines applied.
    plans = [{"id": s["id"], "title": s["what"], "label": "Scheduled", "source": "scheduling",
              "at": schedules.instant(s["at"]).timestamp()}
             for s in schedules.upcoming() if not s.get("paused")]
    notes = []
    if life.life():
        from settings.memory import _standing
        notes = [{"id": row["mark"], "title": row.get("now", row["text"]), "label": "In mind", "source": "memory"}
                 for row in _standing() if row["section"] == life.CORE_SECTIONS[3]]
    return (plans[:3] + notes + plans[3:])[:6]


def show(topic: str) -> list[dict]:
    if topic == "Life":
        return _life()
    if topic in ("Work", "Active"):
        return _work(topic == "Active")
    raise ValueError("Unknown topic")
