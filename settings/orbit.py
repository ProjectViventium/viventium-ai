"""Read only what the person opened. No work, clock, model or memory refresh starts here."""
import time

from core import jobs, life, schedules

# The worker's state, never a decision based on the words of the job.
STATES = {"starting": "Starting", "admitted": "Accepted", "queued": "Queued", "running": "In progress",
          "stopping": "Stopping", "unreachable": "Status unknown", "needs_input": "Needs you",
          "failed": "Failed", "stopped": "Stopped", "cancelled": "Cancelled", "completed": "Result",
          jobs.STOP_UNCONFIRMED: "Stop unconfirmed", jobs.BACKUP_ON_HOLD: "Backup on hold"}


def _work(active: bool) -> list[dict]:
    now, items, count = time.time(), [], 0
    for job in jobs.peek(strict=True).values():
        # Respect a delayed, held, private-channel or explicitly quiet delivery. A question they pressed Stop on stays open.
        asks = job.get("held") == "stopped" and job.get("state") == "needs_input"
        if (job.get("dest") == "telegram" or (job.get("held") and not asks) or now < float(job.get("not_before") or 0)
                or (job.get("quiet") and not jobs.weighed_tell(job))):
            continue
        state = job.get("state")
        finished = job.get("finished")
        if finished and now - finished >= jobs.FOLLOW_UP:
            continue
        approval = any(a.get("expires_at", 0) > now for a in (job.get("approvals") or {}).values())
        label = "Approval" if approval else STATES.get(state)
        if not label or not job.get("request"):
            continue
        current = not (approval or finished) and jobs.working(job)
        if current:
            count += 1
        if current != active:
            continue
        if state == "stopping" and not current:
            label = STATES[jobs.STOP_UNCONFIRMED]
        needs = approval or state in ("needs_input", "failed", "unreachable", "stopping", *jobs.PROVISIONAL_RESULTS)
        detail = job.get("question") if state == "needs_input" else None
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
        at = job.get("result_at") or finished or job["t"]
        title = job["request"]
        card = {"id": job["job_id"], "label": label, "title": title[:500] + ("…" if len(title) > 500 else ""), "at": at}
        if detail:
            card["detail"] = detail[:2000] + ("…" if len(detail) > 2000 else "")
        items.append((not needs, -at, card))
    cards = [card for _, _, card in sorted(items, key=lambda item: item[:2])[:6]]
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
