"""The models beside the ones settings/catalog.py names: what the programs on this Mac say they offer (core/offered.py),
so a new one is a choice as soon as its program has it, with the program's own name, levels and faster tier for it.

catalog.py also holds her voices' own texts and is kept byte for byte. Each of its rows on a subscription stands for one
program; a model that program offers is that row again under the model's name. Whoever reads catalog.PARTS finds these
rows in it, also in a process that has run for days: they are read again when the list has changed.
"""
import re

from core import offered
from settings import catalog

MEASURED = ("timed", "pick", "decides", "speed", "smart")  # (found out for the row's own model, never said of another)
PASSED_ON = ("smart", "pick")  # (only these, and only to the newest model of the row's own line: _later)
# Ids saved by version 0.5.3's first builds, whose rows for this model were written by hand.
RENAMED = {"claude-56": "claude:claude-opus-5-6", "claude-plan-56": "claude-plan:claude-opus-5-6",
           "claude-opus-56": "claude-opus:claude-opus-5-6"}
OLDER = {now: then for then, now in RENAMED.items()}
RUN = ("mind", "hands")  # (what runs a model by its name: written down where nobody chose, and with the faster replies' switch)
WHOLE = {part: tuple(catalog.PARTS[part]["options"]) for part in RUN}  # (catalog.py's own rows, reviewed)
# The Worker manager's are the Workers' own, by the same ids: the same programs, each with the model it names there.
WHOLE["manager"] = tuple({**row, **{k: v for o in WHOLE["hands"] if o["id"] == row["id"] for k, v in o.items() if k == "exact"}}
                         for row in catalog.PARTS["manager"]["options"])


# The model chat starts on where nobody chose one, on a subscription whose program puts first a model made for long work: the
# one that begins to answer soonest there, and no worse (measured on a new person's first lines). Chat asks the provider with
# this app's own sign-in, so its row stands whether that program names the model or not.
TALKS = {"xai_plan": "grok-4.5"}


def exact(part: str, row: dict) -> str:
    """The provider's own id of a row's model."""
    return (row["env"]["QUEEN_MODEL"] if part == "mind" else row.get("exact")) or ""


def _runs(part: str, row: dict) -> str:
    """The id of the model this row runs: its own, and for a row that names none (Grok's Worker) what workers() has there."""
    return exact(part, row) or (workers()[row["harness"]] if row["where"] == "plan" else "")


def _program(part: str, row: dict) -> str:
    if part == "mind":
        return offered.PROGRAM.get(row["env"]["QUEEN"], "")
    return row["harness"] if row["where"] == "plan" else ""


NAMES = {exact(part, row): row["model"] for part in WHOLE for row in WHOLE[part] if exact(part, row)}


def _name(model_id: str, said: str, where: str) -> str:
    """Its program's own name for a model, whoever wrote its row, so a list names all of them one way. Codex writes one word
    after a space and the next after a hyphen ("GPT-6.1 Terra", "GPT-6.3-Astra"): a space for all. Where the program has only
    the id (Grok), catalog.py's name for it, else that id written as a name ("grok-4.6": Grok 4.6)."""
    if where == "mac" and said:
        return said
    own = re.sub(r"-(?=[A-Za-z])", " ", said) if said != model_id else ""
    return own or NAMES.get(model_id) or (model_id[:1].upper() + model_id[1:]).replace("-", " ")


def _first(kept: dict) -> str:
    """The model a program puts first: the one it marks as its default, else the first it names that it still offers."""
    listed = kept.get("models") or [{}]
    return next((m for m in listed if m.get("default")), next((m for m in listed if not _said_of(m)), listed[0])).get("id", "")


def _line(model_id: str) -> tuple:
    """The line a model belongs to: its id without its numbers ("claude-opus-5-6": claude, opus)."""
    return tuple(part for part in model_id.split("-") if not re.fullmatch(r"[\d.]+", part))


def _stands(kept: dict) -> set[str]:
    """The models that stand in the list at once, the same for chat, the Worker manager and Workers: the first each line has
    in the order its program names them, and the one that program puts first. Every other one it offers is `more`."""
    first = {}
    for found in kept.get("models") or ():
        if not (_said_of(found) or found.get("earlier") or found.get("aside")):
            first.setdefault(_line(found["id"]), found["id"])
    return {_first(kept), *first.values()}


def _said_of(found: dict) -> dict:
    """What is true of a model on the page. `unlisted`: its program hides it, no longer names it, or names the model its
    maker has replaced it by, so it is shown only where it is your choice. `gone`: that it is no longer offered is certain
    (another sign-in or an older program also leaves models out: then nothing is said)."""
    facts = {"unlisted": bool(found.get("hidden") or found.get("dropped") or found.get("replaced_by")), "gone": found.get("sure")}
    return {name: fact for name, fact in facts.items() if fact}


def _own(part: str, row: dict) -> dict:
    """catalog.py's row under its program's name for the model, in the place its program gives it for the person signed in to
    it: one that does not stand at once (_stands) is `more`. A row that names no model (Grok's Worker) says the one it runs
    (_runs). Where no one is signed in the place stays; where the program does not name the model, the row stays as it is,
    but for a program that alone says what its Workers run: there only what it names is offered."""
    kept = offered.programs().get(_program(part, row)) or {}
    signed_in = row["where"] == "plan" and kept.get("signed_in") and bool(kept.get("models"))
    model = _runs(part, row)
    row = {**row, "model": NAMES.get(model, row["model"])}
    if signed_in and _later(kept, model):  # (that one stands at once, and is the one recommended)
        row.pop("pick", None)
    found = next((m for m in [*(kept.get("models") or ()), *_gone(kept)] if m["id"] == model), None)
    if found is None or row["where"] == "mac":  # (this Mac's server says a file's name: catalog.py's is the one to read)
        return {**row, "unlisted": True} if signed_in and _tells(_program(part, row)) else row
    row = {**row, "model": _name(found["id"], found.get("name", ""), row["where"])}
    if not signed_in or found["id"] in _stands(kept):
        return row
    return {**row, "more": True, **_said_of(found)}


def _later(kept: dict, model_id: str) -> str:
    """The newest model of this one's line, where that is a later one than it ("" where it is not)."""
    def number(i: str) -> list:
        return [int(n) for n in re.findall(r"\d+", i)]
    newest = _newest(kept, model_id)
    return newest if number(newest) > number(model_id) else ""


def _tells(program: str) -> bool:
    """Whether this program alone says what its Workers run: its own row there names no model."""
    return any(_program("hands", row) == program and not exact("hands", row) for row in WHOLE["hands"])


def _gone(kept: dict) -> list[dict]:
    return [{"id": i, "name": was.get("name", ""), "dropped": True, "sure": was.get("sure") is True,
             **{k: was[k] for k in ("efforts", "effort") if k in was}}
            for i, was in (kept.get("gone") or {}).items()]


def _rows(part: str) -> list[dict]:
    """catalog.py's rows, each followed by what else its program offers. `more`: not one that stands at once (_stands) for the
    person signed in to it."""
    out, whole = [], WHOLE[part]
    for at, row in enumerate(whole):
        out.append(_own(part, row))
        program = _program(part, row)
        same = [r for r in whole if _program(part, r) == program and r.get("needs") == row.get("needs")]
        if not program or row is not same[-1]:
            continue
        kept, named = offered.programs().get(program) or {}, {_runs(part, r) for r in same}
        heirs = {_later(kept, exact(part, r)): {k: r[k] for k in PASSED_ON if k in r} for r in same}
        first = _first(kept) if row["where"] != "mac" else ""  # (the local server puts none first)
        # (it stands at once in every part, so all three lists of a subscription stay one)
        talks = next((m for p, m in TALKS.items() if offered.PROGRAM[p] == program), "") if row["where"] == "plan" else ""
        offers = [*(kept.get("models") or ()), *_gone(kept)]
        if part == "mind" and talks and talks not in {m["id"] for m in kept.get("models") or ()}:
            offers = [{"id": talks, "name": talks}, *(m for m in offers if m["id"] != talks)]
        for found in offers:
            if found["id"] in named or (row["where"] == "key" and found["id"] != first):
                continue  # (an API key's own offer is not the program's to tell: there only the model it puts first)
            new = {k: v for k, v in same[0].items() if k not in (*MEASURED, "local_model")} | heirs.get(found["id"], {})
            new.update(id=f"{same[0]['id']}:{found['id']}", model=_name(found["id"], found.get("name", ""), row["where"]), tried=False)
            levels = [e for e in found.get("efforts") or () if e in (new.get("efforts") or () if part == "mind" else catalog.EFFORT)]
            if levels:  # (chat keeps to the levels its row has; a Worker has every one its program names)
                usual = new.get("effort", "")
                new.update(efforts=levels, effort=usual if usual in levels else found.get("effort") or levels[0])
            elif part != "mind":  # (it names none: it thinks as its program sets it)
                new = {k: v for k, v in new.items() if k not in ("efforts", "effort")}
            if part == "mind":
                new["env"] = {**same[0]["env"], "QUEEN_MODEL": found["id"]}
                if row["where"] == "mac":
                    new["local_model"] = found["id"]
            else:
                # Another model of the same Worker program. A program runs one model at a time, so this one is chosen instead
                # of the row it names, never beside it (WORKER_MODEL_<HARNESS>; the manager's own is MANAGER_MODEL_<HARNESS>);
                # wherever only the program counts (a card, a routine), that row stands for both.
                new.update(instead=same[0]["id"], exact=found["id"])
            if _said_of(found) or found["id"] != talks and (
                    row["where"] != "plan" or not kept.get("signed_in") or found["id"] not in _stands(kept)):
                new["more"] = True
                new.pop("pick", None)
            new.update(_said_of(found), **({"alias": found["alias"]} if found.get("alias") else {}))
            out.append(new)
    return out


def reviewed(part: str, row: dict) -> bool:
    """Whether this is a row of catalog.py: it stands for its program wherever only the program counts."""
    return part not in WHOLE or any(r["id"] == row["id"] for r in WHOLE[part])


def in_order(part: str, rows: list[dict]) -> list[dict]:
    """These rows with the subscriptions' models in one order, the same for every part, in the places they had: the programs as
    the Workers' own rows have them, and each one's models as it names them."""
    if part not in WHOLE:
        return list(rows)
    programs = [row["harness"] for row in WHOLE["hands"] if row["where"] == "plan"]

    def place(row: dict) -> tuple:
        kept = offered.programs().get(_program(part, row)) or {}
        order = {m["id"]: at for at, m in enumerate(kept.get("models") or ())}
        return programs.index(_program(part, row)), order.get(_runs(part, row), -1)
    plans = iter(sorted((row for row in rows if row["where"] == "plan"), key=place))
    return [next(plans) if row["where"] == "plan" else row for row in rows]


class _Rows(list):
    """A part's rows, as they are now."""

    def __init__(self, part: str) -> None:
        super().__init__(WHOLE[part])
        self.part, self.key = part, None

    def __iter__(self):
        if (key := offered.changed()) != self.key:
            self.key, self[:] = key, _rows(self.part)
        return iter(tuple(list.__iter__(self)))


for _part in WHOLE:
    catalog.PARTS[_part]["options"] = _Rows(_part)


# What faster replies cost, where they are not part of the plan (its maker bills them apart, from the first word).
PAID_APART = {"claude-code": "Paid on top of your plan"}


def tiers(part: str, row: dict) -> list[dict]:
    """The faster tiers this row's program says its model has."""
    return offered.model(_program(part, row), exact(part, row)).get("tiers") or [] if row["where"] == "plan" else []


def fast(part: str, row: dict, env) -> dict | None:
    """The page's switch for them, off until you turn it on; None where this model has none."""
    if not (found := tiers(part, row)):
        return None
    price = PAID_APART.get(_program(part, row))
    return {"name": found[0]["name"], "on": fast_on(part, row, env), **({"price": price} if price else {})}


def fast_line(part: str, row: dict) -> str:
    """This Mac's line of the models on this subscription you chose them for, by id."""
    return f"QUEEN_FAST_{row['env']['QUEEN'].upper()}" if part == "mind" else f"WORKER_FAST_{catalog.HARNESS_ENV[row['harness']]}"


def fast_on(part: str, row: dict, env) -> bool:
    return exact(part, row) in env.get(fast_line(part, row), "").split(",") if exact(part, row) else False


def said(part: str, row: dict, env) -> str:
    """What is to be said of this row where it is your choice: its program no longer offers the model and answers with its
    own default, or fast replies are on and the program answers at normal speed. "" for nothing."""
    whose = {**catalog.SIGN_INS, **catalog.OWN_SIGN_INS}.get(row.get("needs", ""), {}).get("name", "")
    if part not in WHOLE or not whose:
        return ""
    if row.get("gone"):
        return f"{whose} no longer offers this model, so its own default is used."
    if part in RUN and tiers(part, row) and fast_on(part, row, env) and (why := offered.fast_said().get(_program(part, row))):
        return f"{whose}: {why}. Replies run at normal speed."
    return ""


def older(option_id: str) -> str:
    """The id an earlier version has for this row: the same model's own where it knew it, else the row of the same place."""
    return OLDER.get(option_id) or option_id.partition(":")[0]


def to_keep(part: str, choice: dict) -> dict:
    """A choice as it is kept: in ids and levels an earlier version reads as the same place, with the choice itself beside
    them ("now"). One that met an id it did not know put the shipped choice in its place: from a plan to a key you pay.
    A manager you pressed is always kept with it: without it, an earlier version's id is a program, on what its Workers run
    ("follows", and one nobody pressed is kept as that)."""
    if part not in WHOLE:
        return choice

    def levels(option_id: str, level: str | None) -> dict:
        row = next((r for r in WHOLE[part] if r["id"] == option_id.partition(":")[0]), {})
        return {older(option_id): level} if level in (row.get("efforts") or ()) else {}
    if part == "hands":
        said = {"use": list(dict.fromkeys(older(i) for i in choice["use"])),
                "effort": {k: v for i, level in (choice.get("effort") or {}).items() for k, v in levels(i, level).items()}}
    else:
        level = levels(choice["id"], choice.get("effort"))
        said = {"id": older(choice["id"]), **({"effort": next(iter(level.values()))} if level else {})}
    now = {k: v for k, v in choice.items() if k != "now"}
    if part == "manager":
        return said if now.pop("follows", False) else {**said, "now": now}
    return now if said == now else {**said, "now": now}


def renamed(saved: dict) -> dict:
    """Her saved choices as they are now: rows once written by hand by their ids now, and each choice kept for an earlier
    version (to_keep) as it was made, while its model is still known here."""
    def new(value):
        if isinstance(value, dict):
            return {RENAMED.get(k, k): new(v) for k, v in value.items()}
        return [new(v) for v in value] if isinstance(value, list) else RENAMED.get(value, value) if isinstance(value, str) else value

    def made(part: str, choice):
        if not isinstance(choice, dict):
            return choice
        now = choice.get("now")
        ids = (now.get("use") if part == "hands" else [now.get("id")]) if isinstance(now, dict) else None
        if isinstance(ids, list) and ids and all(catalog.option(part, i) for i in ids):
            return now
        return {**{k: v for k, v in choice.items() if k != "now"}, **({"follows": True} if part == "manager" else {})}
    for name in ("last", "private"):
        if name in saved:
            saved[name] = new(saved[name])
    if isinstance(saved.get("last"), dict):
        saved["last"] = {part: {where: made(part, choice) for where, choice in places.items()} if isinstance(places, dict) else places
                         for part, places in saved["last"].items()}
    return saved


def program(option_id: str) -> str:
    """The row that stands for a Worker's program: a row that is another model of it names that one ("instead")."""
    return str((catalog.option("hands", option_id) or {}).get("instead", option_id))


def mind_line(provider: str) -> str:
    """This Mac's line for the model you chose last for chat on this subscription, when it is not its first row."""
    return f"QUEEN_LAST_{provider.upper()}"


# (each subscription that can carry her chat, each with its lines' names: settings/service.py keeps them)
MINDS = tuple(dict.fromkeys(row["env"]["QUEEN"] for row in WHOLE["mind"] if row["where"] == "plan"))
FAST = tuple(dict.fromkeys(fast_line(part, row) for part in RUN for row in WHOLE[part] if row["where"] == "plan"))


def workers() -> dict:
    """{harness: the model Workers on your sign-in run where no other is chosen (WORKER_MODEL_<HARNESS> unset)}, for vx and
    the bench: catalog.py's own row. Its row for Grok names none: what Grok puts first for the person signed in, and before
    it has said so the model her chat's first row has there (xPerfect knows that one by itself)."""
    out = {}
    for row in WHOLE["hands"]:
        if row["where"] == "plan":
            kept = offered.programs().get(row["harness"]) or {}
            chat = next((r for r in WHOLE["mind"] if r["where"] == "plan" and _program("mind", r) == row["harness"]), None)
            out[row["harness"]] = exact("hands", row) or (_first(kept) if kept.get("signed_in") else "") or (exact("mind", chat) if chat else "")
    return out


def _newest(kept: dict, model_id: str) -> str:
    """The first model of this one's line in the order its program names them ("" where it names none of that line)."""
    return next((m["id"] for m in kept.get("models") or () if _line(m["id"]) == _line(model_id)
                 and not (_said_of(m) or m.get("earlier") or m.get("aside"))), "")


def _talks(provider: str) -> dict | None:
    """The row of the model chat starts on there (TALKS); None where none is named, or its maker has put another in its place."""
    return next((o for o in catalog.PARTS["mind"]["options"] if o["where"] == "plan" and o["env"]["QUEEN"] == provider
                 and exact("mind", o) == TALKS.get(provider) and not o.get("unlisted")), None)


def starts(part: str, row: dict) -> dict | None:
    """The row chat or a Worker starts on where nobody chose a model, for this subscription (row: catalog.py's own): the
    newest of the row's own line there (a program can put another line first), and what the program puts first only where it
    has none of that line. Chat on a subscription named in TALKS: the one that answers soonest there. None while the program
    has not said so: then the row's own."""
    if part == "mind" and row["where"] == "plan" and (talks := _talks(row["env"]["QUEEN"])):
        return talks
    kept = offered.programs().get(_program(part, row)) or {}
    if row["where"] != "plan" or not kept.get("signed_in") or not (first := _first(kept)):
        return None
    first = _newest(kept, exact(part, row)) or first
    return next((o for o in catalog.PARTS[part]["options"] if exact(part, o) == first and o["where"] == "plan"
                 and o.get("needs") == row.get("needs")), None)


def of_line(names, model_id: str) -> str:
    """The first of these names that is of this model's line, else the first of them ("" for none)."""
    names = list(names)
    return next((name for name in names if _line(name) == _line(model_id)), names[0] if names else "")


def moves_on(harness: str, now: str, to: str) -> bool:
    """Whether a model that nobody chose gives way to this one: its program names it further down, or it is of another
    line, or it is certain that it is gone. Where the program does not know it (an older one, another sign-in), nothing moves."""
    kept = offered.programs().get(harness) or {}
    listed = [m["id"] for m in kept.get("models") or ()]
    if now in listed and to in listed:
        return now != to and (_line(now) != _line(to) or listed.index(to) < listed.index(now))
    return (kept.get("gone") or {}).get(now, {}).get("sure") is True


def first_mind(provider: str) -> str:
    """The model of her chat's first row on this subscription: what a quick helper asks there when none is named."""
    return next((exact("mind", r) for r in WHOLE["mind"] if r["where"] == "plan" and r["env"]["QUEEN"] == provider), "")


def mind_levels(provider: str, model_id: str) -> tuple:
    """The thinking levels her chat has for this model of a provider; () when no row has it."""
    return tuple(next((r.get("efforts") or () for r in catalog.PARTS["mind"]["options"]
                       if r["env"]["QUEEN"] == provider and exact("mind", r) == model_id), ()))


def chosen_mind(provider: str, env) -> dict | None:
    """The row chat goes on with on this subscription: the model you chose last there, else the one it starts on (TALKS), else
    its first row."""
    rows = [o for o in catalog.PARTS["mind"]["options"] if o["where"] == "plan" and o["env"]["QUEEN"] == provider]
    last = env.get("QUEEN_MODEL", "") if env.get("QUEEN") == provider else env.get(mind_line(provider), "")
    return next((o for o in rows if last and o["env"]["QUEEN_MODEL"] == last), _talks(provider) or (rows[0] if rows else None))


def running(option: dict, env) -> dict:
    """The Worker row whose model this program runs now (WORKER_MODEL_<HARNESS>, when it is one of ours), else the row
    itself as Workers show it: the manager's own is one of catalog.py's, under the name written there."""
    return _on(option, env, "WORKER_MODEL") or next((o for o in _of(option) if o["id"] == option["id"]), option)


def managing(option: dict, env) -> dict:
    """The row whose model the Worker manager runs on this program: the one you pressed for it (MANAGER_MODEL_<HARNESS>), else
    what that program's Workers run."""
    return _on(option, env, "MANAGER_MODEL") or running(option, env)


def _of(option: dict) -> list[dict]:
    return [o for o in catalog.PARTS["hands"]["options"] if option["where"] != "mac" != o["where"] and o["harness"] == option.get("harness")]


def _on(option: dict, env, line: str) -> dict | None:
    """This program's row of the model a line names; one that names no model runs what its program puts first."""
    named = env.get(f"{line}_{catalog.HARNESS_ENV.get(option.get('harness', ''), '')}", "")
    return next((o for o in _of(option) if named and (o.get("exact") or workers().get(o["harness"])) == named), None)
