"""The coordinator's own configuration, shared by vx and its isolated bench (tools/bench): xPerfect's native coordinator
with its model, its effort, whether a Worker's result wakes it, and its brief (manager.md, with the ask-first
rule first and main's awareness paragraph). Only the keys this xPerfect reads: its CoordinatorConfig refuses any other,
and a refused configuration fails every hand-off (access, manager_fallback_route_id and native_host need
xPerfect patches this pin does not have)."""
from pathlib import Path

BRIEF = Path(__file__).with_name("manager.md")
# The local model is not in xPerfect's model catalog: a catalog id on the local route (vx coordinator()).
MAX_GOALS = 1000  # her one coordinator holds every message as a goal (brain/coordinator.py): xPerfect's own most
LOCAL_CATALOG = {"claude-code": "claude-code:opus", "codex-cli": "codex-cli:native-default"}


def configuration(model: str, effort: str, *, wake: bool, results_effort: str = "") -> dict:
    """GLASSHIVE_COORDINATOR_CONFIG_JSON: model is a catalog id ("claude-code:opus"), effort its level; wake: a Worker's
    result wakes the coordinator to check it against the ask (vx: never on this Mac's one GPU, nor for an attended
    Grok job, which reports through its own Worker). results_effort: the level of that check (xperfect-0046), apart
    from the planning turns' effort: it reads a finished report against the ask, and every second of it comes before
    she can tell the result; "": effort. xPerfect reads it as each such check starts, never stored with a
    conversation, so a change takes effect at the next check; a model without that level checks at effort. max_goals:
    one conversation holds her messages until it is full (brain/coordinator.py ROLL_AT), xPerfect's own most. A
    conversation keeps the rest of the configuration it was made with; a changed brief reaches hers with its next
    message (brain/coordinator.py new_brief)."""
    return {"model": model, "effort": effort, **({"results_effort": results_effort} if results_effort and wake else {}),
            "wake_on_results": wake, "max_goals": MAX_GOALS, "developer_instructions": BRIEF.read_text().strip()}
