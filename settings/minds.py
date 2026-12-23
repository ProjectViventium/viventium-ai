"""Which of your subscriptions answers in her chat when the chosen one cannot, and in which order: the one place her mind
(brain/queen.py) and the settings page (settings/service.py) read it from."""
from settings import models

# Which of your subscriptions her mind can run on, by the Worker that runs on the same one: her Workers' order is yours.
MIND_OF = {"claude-code": "claude_plan", "codex-cli": "chatgpt_plan", "grok-build": "xai_plan"}


def _on(row: dict) -> bool:
    """Whether you have this subscription on. ChatGPT's and Grok's chat have a switch of their own, read with their sign-in;
    Claude's is its line under Accounts: this Mac's sign-in, or an account you added."""
    if row["needs"] != "claude":
        return True
    from core import accounts, helpers
    off = helpers._turned_off()
    return any(route not in off for route in ("claude-code", *(f"claude-code@{a['id']}" for a in accounts.added("claude"))))


def next_minds(env) -> list[dict]:
    """Your other subscriptions, as mind choices, in the order her chat goes on with them when the one she is on cannot
    answer: her Workers' order (WORKER_PROFILE, then WORKER_FALLBACK), then the rest. None for a mind on a key or on this
    Mac, and never one you turned off. Whether each is signed in is its reader's question (brain/queen._next_subscriptions,
    settings/service)."""
    mind = env.get("QUEEN", "")
    if mind not in MIND_OF.values():
        return []
    order = [env.get("WORKER_PROFILE", ""), *env.get("WORKER_FALLBACK", "").replace(",", " ").split(), *MIND_OF]
    names = dict.fromkeys(MIND_OF[harness] for harness in order if harness in MIND_OF)
    # (a subscription with more than one model: the one you chose last for chat there, else its first)
    return [row for name in names if name != mind and (row := models.chosen_mind(name, env)) and _on(row)]
