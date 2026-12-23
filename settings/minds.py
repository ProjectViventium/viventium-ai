"""Which of your subscriptions answers in her chat when the chosen one cannot, and in which order: the one place her mind
(brain/queen.py) and the settings page (settings/service.py) read it from."""
from settings import models

# Which of your subscriptions her mind can run on, by the Worker that runs on the same one: her Workers' order is yours.
MIND_OF = {"claude-code": "claude_plan", "codex-cli": "chatgpt_plan", "grok-build": "xai_plan"}


def next_minds(env) -> list[dict]:
    """Your other subscriptions, as mind choices, in the order her chat goes on with them when the one she is on cannot
    answer: her Workers' order (WORKER_PROFILE, then WORKER_FALLBACK), then the rest. None for a mind on a key or on this
    Mac. Whether each is signed in is its reader's question (brain/queen._next_subscriptions, settings/service)."""
    mind = env.get("QUEEN", "")
    if mind not in MIND_OF.values():
        return []
    order = [env.get("WORKER_PROFILE", ""), *env.get("WORKER_FALLBACK", "").replace(",", " ").split(), *MIND_OF]
    names = dict.fromkeys(MIND_OF[harness] for harness in order if harness in MIND_OF)
    # (a subscription with more than one model: the one you chose last for chat there, else its first)
    return [row for name in names if name != mind and (row := models.chosen_mind(name, env))]
