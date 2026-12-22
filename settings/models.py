"""Models offered beside the ones settings/catalog.py names. That file also holds her voices' own texts and is kept byte
for byte, so a newer model of a program already there is one line here: it is that row again, with the model's own name.

Loaded with the package (settings/__init__.py), so whoever reads catalog.PARTS finds these rows in it.
"""
from settings import catalog

# part, the row it is a newer model of, its own id, its name on the page, its provider's id for it
NEWER = (
    ("mind", "claude-opus", "claude-opus-56", "Claude Opus 5.6", "claude-opus-5-6"),
    ("mind", "claude-plan", "claude-plan-56", "Claude Opus 5.6", "claude-opus-5-6"),
    ("hands", "claude", "claude-56", "Claude Opus 5.6", "claude-opus-5-6"),
)


def _add() -> None:
    for part, older, own, name, exact in NEWER:
        rows = catalog.PARTS[part]["options"]
        at = next(i for i, row in enumerate(rows) if row["id"] == older)
        row = {k: v for k, v in rows[at].items() if k not in ("timed", "pick")}  # (measured, and recommended, for that one)
        row.update(id=own, model=name, tried=False)
        if part == "mind":
            row["env"] = {**row["env"], "QUEEN_MODEL": exact}
        else:
            # Another model of the same Worker program. A program runs one model at a time, so this one is chosen instead
            # of the row it names, never beside it (WORKER_MODEL_<HARNESS>); wherever only the program counts (a card, a
            # routine, the manager), that row stands for both.
            row.update(instead=older, exact=exact)
        rows.insert(at + 1, row)


_add()


def program(option_id: str) -> str:
    """The row that stands for a Worker's program: a row that is another model of it names that one ("instead")."""
    return str((catalog.option("hands", option_id) or {}).get("instead", option_id))


def running(option: dict, env) -> dict:
    """The Worker row whose model this program runs now (WORKER_MODEL_<HARNESS>, when it is one of ours), else the row itself."""
    named = env.get(f"WORKER_MODEL_{catalog.HARNESS_ENV.get(option.get('harness', ''), '')}", "")
    return next((o for o in catalog.PARTS["hands"]["options"] if named and o.get("exact") == named and o["where"] != "mac"
                 and o["harness"] == option.get("harness") and option["where"] != "mac"), option)
