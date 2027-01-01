"""The two calls the settings page makes: show() what she runs on, and apply() one change.

Every change saves by itself; there is nothing to confirm. What a change touches decides how it lands:

    a personality, a Feelings band, the call mode, your sentence for the Workers             at once, no restart
    her voice (talking), on its own                                                         at once, no restart
    start at login, the menu bar                                                            at once (vx)
    what a part runs on, Telegram on or off                                                 checked first
        (./vx ready: keys, sign-ins, memory), then she restarts when no call and no job is running

A profile (Local, Hybrid, Cloud) says where each part runs: on this Mac or online. The option itself is the
one you last chose for that place, never a default we fixed; your choices are remembered per place.
"""

import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext, redirect_stdout, suppress
from dataclasses import asdict
from urllib.parse import urlparse

from core import downloads, facts, grok_voices, offered, openrouter, phonon_voices, plans, resources, telegram_approvals, which_hearing
from settings import CODE_FILLED, art, catalog, files, install, limits, minds, models, probe, runtime, store
from settings.catalog import PARTS

# _TAILNET_HERE: call/tailnet.py is imported inside the three functions that use it (away, phone_off, apply), never at
# the top. settings' own start (python -m settings: an interrupted restore recovered before any profile loads) needs
# only core/ and settings/, and must start even when the call package cannot be imported (tests/backup_restore_test.py,
# backup_recovery_test.py).

NATURES = [p["id"] for p in catalog.PERSONALITIES]
PALETTES = ("sand", "mono", "ginger")
ON_MAC = next(o["id"] for o in PARTS["hands"]["options"] if o["where"] == "mac")  # the Worker on this Mac
PRIVATE = ("QUEEN_URL", "OPENAI_API_KEY_ITEM", "ANTHROPIC_API_KEY_ITEM", "XAI_API_KEY_ITEM", "ASSEMBLYAI_API_KEY_ITEM",
           "OPENROUTER_API_KEY_ITEM", "STT_MODEL")
HANDS_KEYS = ["WORKERS", "WORKERS_LOCAL", "WORKER_PROFILE", "WORKER_FALLBACK", "XPERFECT_STATE"] \
    + [f"WORKER_{line}_{name}" for line in ("MODEL", "EFFORT") for name in catalog.HARNESS_ENV.values()]
MANAGER_KEYS = ["MANAGER_PROFILE", "MANAGER_EFFORT"] + [f"MANAGER_MODEL_{name}" for name in catalog.HARNESS_ENV.values()]
KEYS = sorted({k for part in PARTS.values() for o in part["options"] for k in o.get("env", {})} | set(HANDS_KEYS) | set(PRIVATE)
              | set(MANAGER_KEYS) | {models.mind_line(provider) for provider in models.MINDS} | set(models.FAST)
              | {"QUEEN_EFFORT", "FEELINGS", "TELEGRAM", "TELEGRAM_TOKEN_ITEM", "KEYS_OFF", "QUEEN_FALLBACK", "MISSING_KEY",
                 "VX_LAN_ORIGIN", "VX_LAN_LIVEKIT_URL", "VX_LAN_NETWORK", "VX_PHONE", "MEMORY_MODEL", "SMALL_MAC_TIER",
                 "WORKERS_OPTIONAL", "STT_AUTO"})
PHONE_KEYS = ("VX_LAN_ORIGIN", "VX_LAN_LIVEKIT_URL", "VX_LAN_NETWORK", "VX_PHONE")  # (this Mac's lines for the phone)
# A subscription, as the Worker that runs on it (catalog.ACCOUNTS plan ids, PARTS hands option ids)
PLAN_WORKER = {"claude": "claude", "codex": "codex", "grok": "grok-build"}
# ...its harness (a route: this Mac's own sign-in), and its provider in xPerfect's Connections (your other accounts)
PLAN_HARNESS = {"claude": "claude-code", "codex": "codex-cli", "grok": "grok-build"}
PLAN_PROVIDER = {"claude": "claude", "codex": "codex", "grok": "grok"}
PLAN_OF_HARNESS = {h: p for p, h in PLAN_HARNESS.items()}
SHARED_WORKERS = {o["needs"]: o["harness"] for o in PARTS["hands"]["options"] if o.get("needs") in catalog.OWN_SIGN_INS}
TALKS_LAST = "grok_mind"  # the plan setup gives her chat only where no other plan can carry it (she hears and speaks on it all the same)


def _connected_items() -> list[dict]:
    items = runtime.xperfect("GET", "/v1/provider-accounts").get("items") or []
    return sorted(items, key=lambda a: str(a.get("created_at") or ""))


def _ready_accounts(items) -> tuple[dict, dict]:
    ready: dict[str, list[dict]] = {}
    displayed: dict[str, list[str]] = {}
    for item in items:
        account_id = str(item.get("account_id") or "")
        provider = str(item.get("provider") or "")
        displayed.setdefault(provider, [""]).append(account_id)
        if item.get("status") == "ready" and (home := runtime.account_home(account_id)):
            ready.setdefault(provider, []).append(
                {"id": account_id, "label": str(item.get("label") or ""), "home": str(home)})
    # When some rows cannot answer, retain only the display numbers of the rows that can.
    positions = {}
    gone = set(removed())
    for provider, ids in displayed.items():
        available = ["", *(a["id"] for a in ready.get(provider, []))]
        harness = PLAN_HARNESS.get(provider)
        if harness and (len(available) != len(ids) or harness in gone):
            order = in_order(harness, ids[1:] if harness in gone else ids)
            positions[provider] = [order.index(i) + 1 if i in order else 0 for i in available]
    return ready, positions


def connected() -> list[dict]:
    """Show the provider's accounts and keep the ready ones for questions."""
    from core import accounts as found
    try:
        items = _connected_items()
    except RuntimeError:
        return []
    for item in items:  # (xPerfect's own check found these signed in: an older "sign in" mark no longer holds)
        if item.get("status") == "ready":
            try:
                found.verified(str(item.get("account_id") or ""), item.get("last_verified_at"))
            except (OSError, ValueError):
                pass
    known = found.states()
    if _ready_accounts(items) == (known.get("added") or {}, known.get("positions") or {}):
        return items
    try:
        with runtime.locked("connected-accounts"):
            # Recheck under the same lock as removal. An older look cannot restore a removed account.
            items = _connected_items()
            found.during_question(found.keep_added, *_ready_accounts(items))
    except (OSError, RuntimeError):
        pass
    return items


def turned_off() -> list[str]:
    """The ways her Workers run that you turned off (a route: "codex-cli", or "codex-cli@<account>")."""
    off = store.remembered().get("accounts_off") or []
    return [str(t) for t in off] if isinstance(off, list) else []


def removed() -> list[str]:
    """Removed addresses, including added accounts a running process may still have cached.
    This Mac’s own sign-ins are also switched off and can be added back."""
    gone = store.remembered().get("accounts_removed") or []
    return [str(t) for t in gone] if isinstance(gone, list) else []


def signed_in_again(plan: str, same) -> None:
    """A sign-in finished on the row Remove was pressed on: this Mac's own sign-in is back in it, used again if it was
    used until that Remove. One switched off by hand before it stays off. `same`: whether both are one person and
    workspace. Another's leaves it out and writes nothing: jobs would run on the account just removed."""
    harness = PLAN_HARNESS[plan]

    def back(saved):
        if harness in (saved.get("accounts_removed") or []):
            for name in ("accounts_removed", *(("accounts_off", "removed_on") if harness in (saved.get("removed_on") or []) else ())):
                saved[name] = [t for t in saved.get(name) or [] if t != harness]
    if harness in removed() and same():
        store.remember(back)
        runtime.recheck(plan)


def in_order(harness: str, ids: list[str]) -> list[str]:
    """A subscription's sign-ins ("" this Mac's own, else an added account's id) in his order (core/accounts.ordered)."""
    from core.accounts import ordered
    return [t.partition("@")[2] for t in ordered([harness if not i else f"{harness}@{i}" for i in ids])]


# -- Reading: which option a running setup is --

def read_choice(part: str, env: dict) -> dict:
    """The option these settings amount to, in the page's terms ({"id": "other"} when set by hand to something
    the page does not offer: shown as it is, never rewritten)."""
    if part == "hands":
        if env.get("WORKERS") == "local":
            return {"use": [ON_MAC], "effort": {}}
        by_harness = {o["harness"]: models.running(o, env) for o in PARTS["hands"]["options"] if o["where"] != "mac" and "instead" not in o}
        named = [env.get("WORKER_PROFILE", "")] + [h for h in env.get("WORKER_FALLBACK", "").split(",") if h]
        use = [by_harness[h]["id"] for h in dict.fromkeys(named) if h in by_harness]
        effort = {by_harness[h]["id"]: env.get(f"WORKER_EFFORT_{catalog.HARNESS_ENV[h]}") or by_harness[h].get("effort", "")
                  for h in dict.fromkeys(named) if h in by_harness and by_harness[h].get("efforts")}
        if not use:
            return {"use": ["other"], "effort": {}}
        # The Worker on this Mac beside the online ones (WORKERS_LOCAL): preferred ("first"), or one of them ("also").
        beside = env.get("WORKERS_LOCAL", "")
        return {"use": [ON_MAC, *use] if beside == "first" else [*use, ON_MAC] if beside == "also" else use, "effort": effort}
    if part == "manager":  # unset, the one that manages is the first Worker's harness
        if env.get("WORKERS") == "local":
            return {"id": "qwen-local"}
        harness = env.get("MANAGER_PROFILE") or env.get("WORKER_PROFILE", "")
        option = next((o for o in PARTS["manager"]["options"] if o.get("harness") == harness and o["where"] != "mac"), None)
        if option is None:
            return {"id": "other"}
        level = env.get("MANAGER_EFFORT") or env.get(f"WORKER_EFFORT_{catalog.HARNESS_ENV[harness]}") or option.get("effort", "")
        option = models.managing(option, env)
        if env.get(f"MANAGER_MODEL_{catalog.HARNESS_ENV[harness]}") and level not in option.get("efforts", ()):
            level = option.get("effort", "")  # (your own choice of a model, without the Workers' level: its own, as vx sets it)
        return {"id": option["id"], **({"effort": level} if option.get("efforts") else {})}
    match = {"listen": ("STT",), "talk": ("TTS", "TTS_THROUGH"), "mind": ("QUEEN", "QUEEN_MODEL")}[part]
    for option in PARTS[part]["options"]:
        if all(env.get(key, "") == option["env"].get(key, "") for key in match):
            chosen = {"id": option["id"]}
            if option.get("efforts"):
                chosen["effort"] = env.get(PARTS[part]["effort"]) or option["effort"]
            return chosen
    return {"id": "other"}


def _shared_off(env: dict) -> set[str]:
    """Workers using the very sign-in switched off in Accounts or in setup. An older setup's switch was for chat alone: it
    stays so until the next press."""
    return {h for name, h in SHARED_WORKERS.items() if name in env.get("KEYS_OFF", "").split()
            or runtime.own_is_off(name) and (h in turned_off() or not runtime.setup_off(name))}


def choices(env: dict) -> dict:
    picked = {part: read_choice(part, env) for part in PARTS}
    if off := _shared_off(env):
        hands = picked["hands"]
        hands["use"] = [i for i in hands["use"] if (catalog.option("hands", i) or {}).get("harness") not in off] or ["other"]
    return picked


def first(part: str, choice: dict) -> str:
    return choice["use"][0] if part == "hands" else choice["id"]


def place(part: str, choice: dict) -> str:
    """Where a choice runs: "mac" or "cloud" ("" for one set by hand); "both" for Workers on this Mac beside
    online ones, which no profile says (the page shows that as your own mix)."""
    ids = choice["use"] if part == "hands" else [choice["id"]]
    kinds = {catalog.kind(option["where"]) if (option := catalog.option(part, i)) else "" for i in ids}
    return kinds.pop() if len(kinds) == 1 else "" if "" in kinds else "both"


# -- Writing: the exact lines a choice needs --

def lines(part: str, choice: dict) -> dict:
    if part == "hands":
        chosen = [catalog.option("hands", option_id) for option_id in choice["use"]]
        options = [o for o in chosen if o["where"] != "mac"]  # the online ones, in your order
        if not options:  # every Worker on this Mac
            return {"WORKERS": "local", "WORKERS_LOCAL": "", "WORKER_PROFILE": chosen[0]["harness"], "WORKER_FALLBACK": "",
                    "XPERFECT_STATE": "brain/state-local"}
        # Online Workers, and with them the one on this Mac if you ticked it too: preferred ("first") or not ("also").
        # It runs on its own xPerfect beside the online one (brain/xperfect.py), so it is never a backup of theirs.
        out = {"WORKERS": "signed-in", "WORKER_PROFILE": options[0]["harness"], "XPERFECT_STATE": "brain/state-cloud",
               "WORKER_FALLBACK": ",".join(o["harness"] for o in options[1:]),
               "WORKERS_LOCAL": "" if len(options) == len(chosen) else "first" if chosen[0]["where"] == "mac" else "also"}
        for option in options:
            # (a model whose program names no levels runs at the program's own; unset, a program's level is its row's)
            level = choice.get("effort", {}).get(option["id"]) or option.get("effort", "") if option.get("efforts") else "default"
            usual = catalog.option("hands", models.program(option["id"])).get("effort")
            out[f"WORKER_EFFORT_{catalog.HARNESS_ENV[option['harness']]}"] = level if level != usual else ""
            if any(o.get("instead") == models.program(option["id"]) for o in PARTS["hands"]["options"]):  # (it has more than one)
                out[f"WORKER_MODEL_{catalog.HARNESS_ENV[option['harness']]}"] = option["exact"] if "instead" in option else ""
        return out
    option = catalog.option(part, choice["id"])
    if part == "manager":
        if option["where"] == "mac":
            return {"MANAGER_PROFILE": "", "MANAGER_EFFORT": ""}
        return {"MANAGER_PROFILE": option["harness"], f"MANAGER_MODEL_{catalog.HARNESS_ENV[option['harness']]}":
                option.get("exact") or models.workers()[option["harness"]],
                "MANAGER_EFFORT": choice.get("effort") or option.get("effort", "") if option.get("efforts") else "default"}
    out = dict(option["env"])
    if option.get("efforts"):
        out[PARTS[part]["effort"]] = choice.get("effort") or option["effort"]
    return out


def private_keys(part: str, option: dict | None) -> tuple:
    """The private lines an online option may need: the Keychain item its key lives in, and for her mind your own
    endpoint (for listening, its model). None for what runs on this Mac."""
    if not option or option.get("where") == "mac" or part not in ("listen", "talk", "mind"):
        return ()
    need = str(option.get("needs", ""))
    return tuple(([f"{need}_ITEM"] if need.endswith("_API_KEY") else [])
                 + (["QUEEN_URL"] if part == "mind" else ["STT_MODEL"] if part == "listen" else []))


def same_account(part: str, one: str, other: str) -> bool:
    """Whether two options of a part run on one provider account: the same option, or two online ones that need the same
    key (GPT-6.1 Sol and GPT-6.2 Sol, both on your OpenAI key and endpoint). Their private lines are that account's."""
    a, b = catalog.option(part, one), catalog.option(part, other)
    return bool(a and b) and (one == other or (bool(private_keys(part, a)) and a.get("needs") == b.get("needs")))


def private_lines(part: str, choice: dict, profile: str, plains: dict, running: dict, tracked: dict, saved: dict) -> tuple:
    """An online option's private lines (your own endpoint, the Keychain item your key lives in), each on its own, a
    line set empty as much as one with a value: (the ones in force by your own hand, the ones the page keeps for you).
    A line is yours as written when this profile's own files set it and choose this option's account. Else, while this
    profile runs an option of its account and its block keeps any of its lines, those are its lines (an update that
    makes that option the shipped default never drops them; one kept empty stays empty). Else it comes from the first
    that has it: what this profile had for this option, then for another of its account, when it was last chosen here
    (kept in her settings when you chose another), your own lines in another profile where its account runs. Only the
    lines of that account (same_account): choosing a voice never brings a mind's endpoint, and a mind of another
    provider never inherits one written for GPT-6.1 Sol; GPT-6.2 Sol, on the same key, does.
    plains: each profile without the page's blocks; running: as vx loads it; tracked: its tracked file alone."""
    option_id = choice.get("id", "")
    keys = private_keys(part, catalog.option(part, option_id))
    if not keys:
        return {}, {}

    def chooses(values: dict) -> bool:
        return same_account(part, choices(values)[part].get("id", ""), option_id)

    def his(values: dict, other: str) -> dict:  # (set in the user's own files: unlike what the tracked profile says)
        return {k: values[k] for k in keys if values.get(k, "") != tracked[other].get(k, "")}
    # (keep user settings, including deliberately empty values)
    hand = {k: plains[profile].get(k, "") for k in store.assigned(profile, list(keys))} if chooses(plains[profile]) else {}
    block = store.block(profile) if chooses(running[profile]) else {}
    kept = {k: block[k] for k in keys if k in block}  # (any of them kept here for this option: these are its lines)
    left = saved.get("private", {}).get(profile, {}).get(part, {})  # (by option: this one's first, then its account's)
    places = [kept] if kept else [left.get(option_id, {}), *[theirs for other_id, theirs in left.items()
                                                             if other_id != option_id and same_account(part, other_id, option_id)],
                                  *[his(values, other) for other, values in running.items() if other != profile and chooses(values)]]
    found = {}
    for k in keys:
        if k in hand:
            continue
        if place := next((p for p in places if k in p), None):
            found[k] = str(place[k])
    return hand, found


def leaving(target: str, chosen: dict, running: dict) -> dict:
    """The private lines the page keeps in this profile's block for an option you are leaving now, by part and option:
    kept in her settings, they come back when you choose it here again (private_lines)."""
    block, out = store.block(target), {}
    for part in ("listen", "talk", "mind"):
        was = choices(running[target])[part].get("id", "")
        if was and was != chosen[part].get("id"):
            if mine := {k: block[k] for k in private_keys(part, catalog.option(part, was)) if k in block}:
                out.setdefault(part, {})[was] = mine
    return out


# -- What an option still needs before it can run here --

def needs(part: str, option: dict, env: dict) -> str:
    """"" (ready), "key:NAME", "signin:NAME" or "model" (not downloaded)."""
    need = option.get("needs", "")
    if need.endswith("_API_KEY"):
        return "" if runtime.has_key(need, env) else f"key:{need}"
    if need in catalog.OWN_SIGN_INS:  # (Light's own sign-in, in its Keychain item; turned off as a key is, and off wins)
        return "" if runtime.own_signed_in(need) and need not in env.get("KEYS_OFF", "").split() and not runtime.own_is_off(need) else f"signin:{need}"
    if need:
        if plan_route(part, option) and PLAN_HARNESS.get(need) in turned_off():  # (the plan's switch in Accounts is off:
            return f"signin:{need}"  # her hearing and her voice obey it, core/codex_grant.py, so its row is not ready)
        return "" if runtime.signed_in(need) else f"signin:{need}"
    if option.get("local_model") and option["local_model"] not in runtime.local_models():
        return "model"
    if option.get("local_media") and not runtime.media_weights(option["local_media"]):
        return "model"
    return ""


def _works(option: dict, env: dict) -> bool:
    """Whether this Worker can do jobs, on an account you added too. A start needs one with a sign-in of this Mac's own
    before it, and so does the one that manages (vx sign_in): needs."""
    need = needs("hands", option, env)
    return not need or option.get("needs") in PLAN_HARNESS and bool(_added_on(PLAN_HARNESS[option["needs"]], {*turned_off(), *removed()}))


def runs_on(option: dict) -> str:
    """Where a hearing or a voice runs and on whose account: the words of a row the catalogue gives none."""
    if option["where"] == "mac":
        return "Comes with your Mac"
    return f"Online, on your {sign_in_name(option['needs'])} {option['where']}"  # (a plan or a key)


def describe(part: str, option: dict, env: dict) -> dict:
    if part in ("listen", "talk") and not option.get("words"):
        option = {**option, "words": [runs_on(option)]}
    out = {k: option[k] for k in ("id", "provider", "model", "title", "detail", "mark", "where", "words", "speed", "smart",
                                  "timed", "efforts", "effort", "sample", "backup", "pick", "instead", "more", "unlisted") if k in option}
    out["tried"] = option.get("tried", True)
    if part == "mind":  # (it decides itself when work goes to a Worker, or a quick check beside it does: brain/queen)
        out["decides"] = bool(option.get("decides"))
    out["needs"] = "" if part == "hands" and _works(option, env) else needs(part, option, env)
    if out["needs"] == "model":  # not on this Mac yet: one click gets it (settings/install.py)
        out["install"] = install.status(option.get("local_media") or option["local_model"])
    if need := option.get("needs", ""):
        # A Worker can still be signed in while its account is off.
        if part == "hands" and (harness := PLAN_HARNESS.get(need)) and harness in (off := turned_off()):
            if not _added_on(harness, {*off, *removed()}):
                out["needs"] = f"signin:{need}"
        out["needs_name"] = sign_in_name(need)
        out["account"] = next((a["id"] for a in catalog.ACCOUNTS if need in (a.get("plan"), a.get("mind"), a.get("key"))), "")
        # Keep the exact route even when connected. A Worker plan and a Chat subscription
        # can belong to the same provider without granting the same use.
        out["connection"] = next((line for a in catalog.ACCOUNTS for line in ("key", "mind", "plan")
                                  if a.get(line) == need), "")
    if part in models.RUN and (fast := models.fast(part, option, env)):
        out["fast"] = fast
    if part == "mind" and option.get("needs") == "chatgpt_mind":  # (its own list says what it lost, never this Mac's Codex)
        option = {**option, "gone": bool(runtime.chatgpt_instead(models.exact(part, option)))}
    if said := models.said(part, option, env) or unmanaged(part, option, out["needs"], env):
        out["said"] = said
    if option.get("backup"):
        out["backup_name"] = next(o for o in PARTS[part]["options"] if o["id"] == option["backup"])["provider"]
        if part == "talk" and (option["env"]["TTS"] in grok_voices.ROUTES and env.get("SMALL_MAC_TIER") in ("8", "16") or
                               option["backup"] == "mac-speech" and option["id"] != "phonon"):  # (speech/factory._backups)
            out.update(backup="phonon", backup_name=phonon_voices.VOICES[phonon_voices.picked()]["name"])
        if part == "listen" and cannot(catalog.option(part, "whisper"), env):  # (vx local_hearing: the hearing this Mac has)
            out.update(backup="parakeet", backup_name="Parakeet")
    if part == "talk" and option["env"]["TTS"] in grok_voices.ROUTES:  # (one row, whichever of Grok's voices is picked in it)
        through, saved = option["env"].get("TTS_THROUGH", ""), store.remembered()
        out["voice"] = grok_voices.spoken(grok_voices.picked(env, saved) or grok_voices.EVE, through)
        if not through and grok_voices.gone(out["voice"], saved):
            out["words"] = [f"Grok no longer has {grok_voices.name(out['voice'])}"]
        out["voices"] = grok_voices.choices(out["voice"], through)
        out.setdefault("sample", grok_voices.EVE)  # (Eve's recording comes with the page: heard before anything is connected)
    elif part == "talk" and option["id"] == "phonon":
        out["voice"] = phonon_voices.picked(env.get("TTS_VOICE") if env.get("TTS") == "phonon" else None)
        out["voices"] = phonon_voices.choices(out["voice"])
    elif part == "talk" and "sample" not in out:  # ("mac": this Mac's own voice, whichever it is, says it as it is played)
        out["sample"] = "mac" if option["env"]["TTS"] == "mac_say" else option["env"]["TTS_VOICE"]
    if not out["tried"] and (route := plan_route(part, option)):  # (a plan may keep this for itself: shown as working
        said = plans.last(route, part)  # once it has answered this account here)
        out["tried"] = said == 200
        if said != 200:
            out["words"] = [{402: "Nothing left right now"}.get(said, "Refused for your account")] if said \
                else option.get("words") or []
    if why := cannot(option, env):  # (gray, and why stands where the other rows have their words)
        out = {k: v for k, v in out.items() if k not in ("speed", "timed")} | {"words": [why], "cannot": True}
    return out


def cannot(option: dict, env: dict) -> str:
    """Why this Mac cannot run an option it does list, in the words its row has: Whisper on a small Mac that is too slow for
    it (core/which_hearing.py tried it)."""
    tier = env.get("SMALL_MAC_TIER")
    return which_hearing.why_not(tier) if tier and option["id"] == "whisper" else ""


def plan_route(part: str, option: dict) -> str:
    """The connected plan this ear or voice goes through (core/plans.py), or ""."""
    route = option.get("env", {}).get({"listen": "STT", "talk": "TTS"}.get(part, ""), "")
    return route if route in plans.PLANS else ""


def unmanaged(part: str, option: dict, missing: str, env: dict) -> str:
    """What is said of a Worker manager whose AI does not manage (xperfect.COORDINATING; vx coordinator never wakes it), while
    one that does is signed in here: without one there is nothing to choose. Signed out, the row asks for the sign-in."""
    if part != "manager" or option["where"] != "plan" or missing:
        return ""
    from brain import xperfect  # (a new Mac's packages may still be on their way: only a manager's row waits for them)
    if option["harness"] in xperfect.COORDINATING:
        return ""
    if all(needs(part, o, env) for o in PARTS[part]["options"] if o["harness"] in xperfect.COORDINATING and o["where"] == "plan"):
        return ""
    return f"{sign_in_name(option['needs'])} can't manage jobs yet."


def sign_in_name(need: str) -> str:
    """A key's or a sign-in's name, as the page says it."""
    return catalog.KEY_NAMES.get(need) or (catalog.OWN_SIGN_INS.get(need) or catalog.SIGN_INS.get(need) or {}).get("name", need)


# -- Her own Feelings (brain/feelings.py owns them; this only asks) --

def feeling(env: dict):
    os.environ["FEELINGS"] = env.get("FEELINGS") or "off"
    from brain import feelings
    return feelings


BOUNDS = [20, 40, 60, 80]  # where levels 1 to 4 begin, as the engine has always had them (0-19 ... 80-100)
LEAST = 5  # points each level keeps, so every level can still be reached


def character(env: dict) -> dict:
    """Personality and Feelings as the page draws them: each band's level now, where it rests, how fast it comes
    back, its recent path (the trail), where each of its five levels begins, and what each says (main Viventium's words,
    or yours in their place, and your own words added). `tune`: the engine keeps thresholds and level words of yours
    (its state carries levelBounds and levelWords: brain/feelings); without it they are as shipped."""
    from brain import feelings_kernel as kernel
    state = feeling(env).state()
    # (none of it runs yet, as a Mac with 8 GB begins: the personality picked meanwhile, kept until Feelings go on)
    picked = next((n for n in (env.get("FEELINGS"), store.remembered().get("nature")) if n in NATURES), "warm")
    nature = state.get("nature") or picked
    trail, yours = state.get("trail") or [], state.get("additions") or {}
    says = kernel.policy()["levels"] if state.get("bands") else {}
    words = {band.id: band.words for band in kernel.BANDS}
    bounds, worded = state.get("levelBounds") or {}, state.get("levelWords") or {}
    # (the level each feeling is at now, as her note reads it, from the engine's unrounded value: words for that level
    # are in use while it and Feelings are on)
    using = {band_id: b["level"] if b["enabled"] and state.get("enabled") else None
             for band_id, b in (state.get("bands") or {}).items()}
    bands = [{"id": band_id, "name": b["name"], "low": b["low"], "high": b["high"], "color": b["color"], "word": b["word"],
              "now": round(b["current"]), "rest": round(b["nature"]), "on": bool(b["enabled"]), "pace": round(b["halfLifeMinutes"]),
              "trail": [{"t": e["timestamp"], "from": round(e["before"]), "to": round(e["after"])} for e in trail if e["band"] == band_id][-16:],
              "bounds": [round(x) for x in bounds.get(band_id) or BOUNDS],
              "levels": [{"word": words[band_id][n], "text": (worded.get(band_id) or {}).get(level_id) or says[band_id][level_id],
                          "original": says[band_id][level_id], "yours": yours.get(band_id, {}).get(level_id, ""),
                          "inUse": using[band_id] == n}
                         for n, level_id in enumerate(kernel.LEVEL_IDS)]}
             for band_id, b in (state.get("bands") or {}).items()]
    inner = state.get("innerState") or {}
    return {"on": bool(state.get("enabled")), "nature": nature, "manner": state.get("manner") or "", "bands": bands, "as_of": state.get("asOf", ""),
            "natures": [{**p, "rests": [kernel.PROFILES[p["id"]][band_id] for band_id in kernel.BAND_IDS]} for p in catalog.PERSONALITIES],
            "inner": {"text": inner.get("text", ""), "at": inner.get("generatedAt", "")} if inner.get("text") else None,
            "module": (env.get("FEELINGS") or "off") != "off", "tune": "levelBounds" in state and "levelWords" in state}


def bounds_why(at) -> str:
    """"" when these four thresholds can be kept (whole numbers, rising, each level keeping LEAST points), else why not."""
    try:
        at = [int(x) for x in at]
    except (TypeError, ValueError):
        return "Those are not thresholds."
    if len(at) != 4 or any(b - a < LEAST for a, b in zip([0, *at], [*at, 101])):
        return f"Each level keeps at least {LEAST} points."
    return ""


def keep_media(kind: str, option: dict) -> None:
    """Remember which tool makes photos or videos, as the Workers need to hear it (read per job, no restart)."""
    def keep(s: dict) -> None:
        s.setdefault("media", {})[kind] = option["id"]
        if option.get("local_media"):  # a model on this Mac: any Worker runs tools/media/make. A tool online leaves the
            s.setdefault("media_local", {})[kind] = option["local_media"]  # choice for this Mac as it was (kept apart)
        if kind == "photos":  # (the Worker whose own tool makes pictures; "" when every Worker can)
            s["photos_by"] = option.get("harness", "")
    store.remember(keep)


def media(env: dict, saved: dict) -> dict:
    """Photos and videos: what can make them here, and the one chosen for each (the first that can run, until
    you choose)."""
    parts, chosen = {}, {}
    for kind, spec in catalog.MEDIA.items():
        options = [describe(kind, option, env) for option in spec["options"]]
        ready = [o["id"] for o in options if not o["needs"]]
        kept = (saved.get("media") or {}).get(kind, "")
        chosen[kind] = kept if kept in ready else (ready[0] if ready else "")
        parts[kind] = {"name": spec["name"], "hint": spec["hint"], "options": options}
    return {"parts": parts, "choices": chosen}


def _can_check_chat(env: dict, chat: dict) -> bool:
    """A returning online user with no chat choice, prior refusal or switch against using this Mac's plan; or her chat's
    plan kept from its own program, asked again once a start (a sign-out or another account there shows at the next
    open, never a stale ready)."""
    kept = chat.get("transport") == "codex"
    if (runtime.OFFLINE or runtime.BENCH or runtime.tests_running() or not (runtime.LOGS / ".first-ready").is_file()
            or runtime.profile_now() == "local" or env.get("QUEEN") in (None, "", "ollama")
            or runtime.applying().get("state") in ("waiting", "restarting")
            or chat.get("pending") or chat.get("checking") or chat.get("codex_off")
            or (not kept and (chat.get("state") != "signed_out" or chat.get("on") or chat.get("transport")
                              or chat.get("last") or chat.get("registrations")))):
        return False
    from core import chatgpt_sign_in
    try:
        if not kept and chatgpt_sign_in.connection.has_chat_choice():
            return False
    except (OSError, ValueError):
        return False
    names = ("codex", "chatgpt_mind")
    return not (set(names).intersection(env.get("KEYS_OFF", "").split()) or any(runtime.own_is_off(n) for n in names)
                or PLAN_HARNESS["codex"] in turned_off() or PLAN_HARNESS["codex"] in removed())


def check_chat_plan() -> None:
    """Complete a Settings check outside its request. No turn, profile change or Worker authorization."""
    from core import chatgpt_sign_in as sign_in, codex_plan

    flag = runtime.LOGS / "settings-chat-check"
    with runtime.locked("settings-chat-check"):
        if flag.is_symlink() or store.read(flag) != "checking":
            return
        result = "retry"
        try:
            profile = runtime.profile_now()
            if runtime.OFFLINE or runtime.BENCH or profile == "local":
                return
            paths = (*store.files(profile), runtime.LOGS / "profile", runtime.LOGS / "agent.pid",
                     runtime.LOGS / ".first-ready", sign_in.connection.file)
            before = [_revision(path) for path in paths]
            env = store.values(profile, ["QUEEN", "KEYS_OFF"])
            chat = runtime.chatgpt_status()
            if not _can_check_chat(env, chat):
                return
            found = codex_plan.discover(install.tool_path("codex", for_chat=True), kept=sign_in.connection.codex_kept())
            found = _limit_known(found)
            if chat.get("transport") == "codex":  # (her kept plan: what its program says now is what every look says)
                if found.get("checking") or (not found.get("on")
                                             and found.get("state") not in ("signed_out", "not_subscription")):
                    return  # (a temporary or tool problem changes nothing: asked again later)
                with runtime.locked("settings-save", wait=False) as editing:
                    if editing is None or before != [_revision(path) for path in paths]:
                        return
                    sign_in.connection.codex_checked(found)
                    result = "done"
                return
            if not found.get("on"):
                if not found.get("checking"):
                    result = "done"
                return
            # A browser approval, account removal, permission or profile change during discovery takes precedence.
            with runtime.locked("settings-save", wait=False) as editing:
                if (editing is None or before != [_revision(path) for path in paths]
                        or not _can_check_chat(env, chat)):
                    return
                if sign_in.connection.use_codex(found, returning=True):
                    result = "done"
        except (OSError, ValueError, sign_in.SignInError):
            pass
        finally:
            store.write(flag, result)


def accounts(env: dict) -> list[dict]:
    """Each provider once: its subscription on this Mac (signed in, used by her Workers or turned off), the other
    accounts you added for it (xPerfect's Connections: each its own sign-in), its key (in the Keychain and used,
    never the key itself), and how each was last found (core/accounts: limited, a log-in needed, not answering).
    Turning one off only stops Light using it: this Mac's sign-in and the Keychain item stay, since main
    Viventium and other tools share them. An account you added is xPerfect's own, and removing it removes only
    that."""
    from core import accounts as found
    added = connected()  # (first: what it says xPerfect's own checks found decides the states read next)
    states, off, reported = found.states(), set(turned_off()), runtime.reported_limits()
    now = time.time()
    setup = {row["id"]: row for row in catalog.setup_accounts()}
    # (each subscription's sign-in, and who each sign-in is where an added one is ready to compare (same()), asked at once)
    plans = [a["plan"] for a in catalog.ACCOUNTS if a.get("plan")]
    ready = {p: [str(a.get("account_id")) for a in added if a.get("provider") == PLAN_PROVIDER.get(p) and a.get("status") == "ready"]
             for p in plans}
    runtime.side_by_side(*[lambda p=p: runtime.signed_in(p) for p in plans],
                         *[lambda p=p: runtime.identity(p) for p in plans],
                         *[lambda p=p, i=i: runtime.identity(p, i) for p in plans for i in ready[p]])
    states = found.states()  # (again: a sign-in of this Mac's own its program just found ends an older mark: found_in)
    gone = set(removed())
    hands = read_choice("hands", env)["use"]
    out = []
    for account in catalog.ACCOUNTS:
        name = account["key"]
        row = {"id": account["id"], "name": account["name"], "product": account["product"], "mark": account["mark"],
               "key": {"name": name, "on": runtime.key_kept(name, env), "use": name not in env.get("KEYS_OFF", "").split()
                       and not (name == "OPENAI_API_KEY" and runtime.own_is_off(name)),
                       "state": standing(states.get(f"key:{name}"), None, now),
                       # (what found its fault, where not a turn of her mind's: "voice", her voice's own provider; the
                       # page counts it only while that use is chosen)
                       **({"by": by} if (by := str((states.get(f"key:{name}") or {}).get("by") or "")) else {}),
                       # (one made in the browser, never pasted: the page has Connect there, and its sign-in while one waits)
                       **({"browser": openrouter.under_way()} if name == openrouter.KEY else {}),
                       **({"page": KEY_PAGE[name]} if name in KEY_PAGE else {})}}
        if spec := setup.get(account["id"]):
            row.update(connect=spec["connect"], background=spec["background"])
        named_plans = []  # (as its program names them: her chat's sign-in first, then this Mac's own, then the added ones)
        if plan := account.get("plan"):
            harness = PLAN_HARNESS.get(plan, "")
            mine = [other(a, harness, off, states, reported["accounts"]) for a in added
                    if a.get("provider") == PLAN_PROVIDER.get(plan)]
            row["plan"] = {"id": plan, "name": catalog.SIGN_INS[plan]["name"], "on": runtime.signed_in(plan),
                           "installed": runtime.installed(plan), "use": harness not in off,
                           "state": standing(states.get(f"plan:{plan}"), reported["this_mac"].get(harness), now),
                           "removed": harness in gone,
                           # (the saved order of its sign-ins: "" this Mac's own, else an added account's id; the top one first)
                           "order": in_order(harness, ["", *(a["id"] for a in mine)]),
                           "accounts": same(plan, mine, harness in gone)}
            for sign_in in (row["plan"], *row["plan"]["accounts"]):  # (why it stays, only while it is her Workers' last way)
                if why := last_way(harness if sign_in is row["plan"] else f"{harness}@{sign_in['id']}", hands, added):
                    sign_in["stays"] = why
                own = sign_in is row["plan"]
                if (own or sign_in["status"] == "ready") and (names := runtime.brought(plan, "" if own else sign_in["id"])):
                    sign_in["brings"] = names
            if row["plan"]["on"] and (email := runtime.email_of(plan)):  # (the page names each sign-in by its address)
                row["plan"]["email"] = email
            if row["plan"]["on"] and (named := plan_name(runtime.plan_of(plan))):  # (as its sign-in check said it)
                row["plan"]["plan_name"] = named
            if row["plan"]["on"]:  # (this Mac's own sign-in is not read for this, since a read could renew it under the user's own
                # apps: what its own jobs last reported, with its time)
                report = reported["this_mac"].get(harness) or {}
                named_plans.append(None if harness in gone else report.get("plan"))
                if (line := limits.reported_line(report, time.time())) != limits.NOT_KNOWN:
                    row["plan"]["line"] = line  # (nothing until a job has reported it)
                    if named := plan_name(report.get("plan")):  # (the last job's own plan: its sign-in may have changed since)
                        row["plan"]["job_plan_name"] = named
            named_plans += [(reported["accounts"].get(str(a.get("account_id") or "")) or {}).get("plan") for a in added
                            if a.get("provider") == PLAN_PROVIDER.get(plan) and a.get("status") == "ready"]
            if not row["plan"]["on"] and runtime.sign_in_unavailable(plan):  # (no answer yet: that is not signed out)
                row["plan"]["checking"] = True
            if not row["plan"]["installed"]:  # its own tool is not on this Mac yet: one click gets it
                row["plan"]["install"] = install.status(plan)
            if not row["plan"]["on"] and runtime.signing_in(plan):  # (its own sign-in, started here, under way)
                row["plan"]["signing_in"] = True
        if mind := account.get("mind"):  # (her mind on your subscription: Light's own sign-in, apart from the Workers')
            issue = standing(states.get(found.route(mind)), None, now)
            row["mind"] = {"id": mind, "use": mind not in env.get("KEYS_OFF", "").split() and not runtime.own_is_off(mind),
                           "state": issue, **runtime.own_sign_in(mind)}
            if row["mind"].pop("used_up", False) and row["mind"]["state"] == "connected":
                row["mind"]["state"] = "limited"  # (signed in, and at the limit chat met on it: core/chatgpt_sign_in _used_up)
            if row["mind"].get("transport") == "codex":
                named_plans.insert(0, row["mind"].get("plan"))
                row["mind"]["plan"] = plan_name(row["mind"].get("plan"))
            # (a kept plan is asked even when its Workers' sign-in is gone: a sign-out there is what it must show)
            if (mind == "chatgpt_mind" and (row["plan"]["on"] or row["mind"].get("transport") == "codex")
                    and row["plan"]["use"] and not row["plan"]["removed"]
                    and _can_check_chat(env, row["mind"]) and runtime.check_existing_plan()):
                row["mind"]["checking"] = True
        if plan == "codex" and (credit := api_credit(named_plans)):
            row["credit"] = credit
        if plan and harness in found.ALONE:  # (its program cannot say whether it is signed in: core/harness_status)
            row["plan"]["needed"] = own_sign_in_needed(harness, states, env, row["mind"]["on"])
            if row["plan"]["needed"]:  # (the row says this one thing, as where a program says itself that it is signed out)
                row["plan"]["state"] = "sign_in"
        for entry, key in [(row.get("mind"), found.route(mind) if mind else ""),
                           (row.get("plan"), f"plan:{plan}")]:
            if entry and entry.get("use") and entry.get("on") and entry.get("state") in ("down", "refused", "limited", "unavailable"):
                failure = states.get(key) or {}
                if failure.get("seen"):
                    row["failed_at"] = max(row.get("failed_at", 0), failure["seen"])
                reason = failure.get("reason")
                if advice := found.advice(states.get(key)):
                    row["advice"] = advice
                    if reason == "request":
                        row["declined"] = "mind" if entry is row.get("mind") else "plan"
                    break
        if row["key"]["on"] and row["key"]["use"] and row["key"]["state"] in ("down", "refused", "limited", "unavailable"):
            if advice := found.advice(states.get(f"key:{name}")):
                row["key"]["advice"] = advice
        for added_row in row.get("plan", {}).get("accounts", []):
            if added_row.get("state") and (advice := found.advice(states.get("account:" + added_row["id"]))):
                added_row["advice"] = advice
        out.append(row)
    from core import doctor
    doctor.account_checks(out, env)
    return out


def own_sign_in_needed(harness: str, states: dict, env: dict, chat: bool) -> bool:
    """Whether her Workers need this harness's own sign-in, apart from the chat's (core/accounts.ALONE), and do not have
    it: a run nobody asked for found it missing and none has worked since, or a routine or cortex that is on is set to run
    there and it was never made here (looked at once the chat's is there: that one comes first). A job the person asks for
    runs on the chat's own, so nothing else asks for this."""
    from core import accounts as found
    own = states.get(found.ALONE[harness]) or {}
    # (kept on the route itself by a version before this one)
    if "sign_in" in (own.get("state"), (states.get(found.route(harness)) or {}).get("state")):
        return True
    if own.get("answered") or not chat:
        return False
    from brain import night, rounds
    from core import routines
    from settings import subconscious
    if rounds.local(env):
        return False
    if any(r["on"] and r["id"] in night.NIGHT and night.place(r, env)[1] == harness for r in routines.read()):
        return True
    cards = subconscious.chosen()
    return cards["coordinator"]["on"] and any(
        rounds.cortex_place(c, env).harness == harness for c in cards["cortices"] if c["on"] and subconscious.in_round(c))


def setup_plan_issue(status: dict, option: dict) -> str:
    """A saved connection and a plan that can answer now are separate facts. Use local status only."""
    if not status.get("on") or status.get("checking") or status.get("state", "connected") != "connected":
        return "Plan unavailable"
    have = status.get("models")
    if have is not None and models.exact("mind", starts_on(option, have, named_by(status))) not in have:
        return "Model not included in this plan"
    return ""


def _limit_known(found: dict) -> dict:
    """What the plan's own program just said of its usage limit, kept where every part of hers looks: no Worker and no
    first look waits for an account that cannot answer. The mark goes only when that program named how much is used and
    there is some left: an allowance it could not read in time looks like one that is there. Returned is what a row may
    say: such an unread one stays at the limit already known of the same person, with its reset, until that has passed,
    never on for a moment in between."""
    from core import accounts
    route = PLAN_HARNESS["codex"]
    last = accounts.states().get(accounts.route(route)) or {}
    kept = last.get("state") == "limited" and accounts.resting(route)
    limited = found.get("on") is True and found.get("state") == "limited"
    whose = found.get("identity") or ""
    same = bool(whose) and last.get("whose") == whose
    with suppress(OSError):
        if limited and not (kept and same):
            if kept and last.get("whose"):
                accounts.up(route)  # (another person's: its reset is not this one's)
            accounts.down(route, "provider_rate_limited", until=found.get("reset"), whose=whose)
        elif kept and not limited and found.get("allowance_read") is True:
            accounts.up(route)
    reset = last.get("until") or 0
    if (kept and same and found.get("on") is True and found.get("state") == "connected"
            and found.get("allowance_read") is not True and (not reset or reset > time.time())):
        return {**found, "state": "limited", "carriesMind": False, "reset": int(reset)}
    return found


def _setup_sign_in(name, env, option, *, off=None, native_row=False):
    """An existing grant wins. During first use only, ask the provider's app about an existing chat plan."""
    status = runtime.own_sign_in(name)
    if status.get("transport") == "codex" and ("codex" in env.get("KEYS_OFF", "").split()
            or PLAN_HARNESS["codex"] in (turned_off() if off is None else off)):
        return {**status, "on": False, "state": "off"}
    if (name != "chatgpt_mind" or runtime.OFFLINE or runtime.BENCH or not option
            or status.get("on") or status.get("state") != "signed_out" or status.get("registrations")
            or status.get("checking") or status.get("pending") or status.get("last") == "denied"
            or status.get("codex_off") or status.get("transport") == "codex"
            or (runtime.LOGS / ".first-ready").exists()
            # Choosing a plan clears .first-run before the app finishes opening. Keep the native rows accurate.
            or not ((runtime.LOGS / ".first-run").is_file()
                    or (native_row and env.get("VX_FROM_APP") and (runtime.LOGS / ".first-conversation-pending").is_file()))
            or (env.get("PROFILE") == "local" and (runtime.LOGS / "profile").is_file())
            or {name, "codex"}.intersection(env.get("KEYS_OFF", "").split()) or runtime.own_is_off(name)
            or PLAN_HARNESS["codex"] in (turned_off() if off is None else off)):
        return status
    from core import chatgpt_sign_in as sign_in, codex_plan

    found = codex_plan.discover(install.tool_path("codex", for_chat=True))
    if not found["on"] or not (found["carriesMind"] or found["state"] == "limited"):
        if found.get("checking"):
            return {**status, "checking": True}
        # Browser sign-in works without Codex. A download is not a pending account check.
        if (found["state"] in ("not_installed", "incompatible") and (runtime.LOGS / "up.progress").is_file()
                and not (runtime.LOGS / ".setup-done").exists()):
            return {**status, "_preparing_tool": True}
        return status
    found = _limit_known(found)
    return {**status, "state": found["state"], "on": True, "transport": "codex", "privacy": "",
            "plan": found["plan"], "models": found["models"], "reset": found.get("reset"), "_found": found}


def _keep_plan(status):
    """Use the detected plan only when setup actually selects it. Never save a credential."""
    if not (found := status.get("_found")):
        return True
    from core import chatgpt_sign_in as sign_in
    if runtime.own_is_off(sign_in.NEEDS) or PLAN_HARNESS["codex"] in turned_off():
        return False
    try:
        return sign_in.connection.use_codex(found)
    except (OSError, ValueError, sign_in.SignInError):
        return False


def setup_connect(name: str, another: bool = False, found: list | None = None) -> str:
    return noted_sign_in(name, "setup", lambda noted: _setup_connect(name, another, noted, found))


def settings_connect(name: str, login) -> str:
    """The same line for one begun in Settings: the sign-in alone, noted before anything behind it (runtime.finish_chatgpt, own_sign_in_done)."""
    return noted_sign_in(name, "settings", lambda noted: _sign_in(name, noted, login, alone=True))


def noted_sign_in(name: str, begun: str, run) -> str:
    """One Connect, and one line of how it ended and how long it took (core/facts: words and numbers, nothing of the account)."""
    if name not in catalog.OWN_SIGN_INS:
        return "off"
    began, noted = time.monotonic(), {"how": "failed"}
    try:
        state = run(noted)
        if state == "connected" and os.environ.get("VX_RUNTIME") == "live" and not (runtime.OFFLINE or runtime.BENCH):
            from core import doctor
            with suppress(OSError):
                doctor.retry_check(name, new=True)
        if noted["how"] == "failed":
            noted["how"] = state
        return state
    finally:
        facts.fact("signin", who=name, by=begun, how=noted["how"], step=noted.get("step"), n=noted.get("n"), s=round(time.monotonic() - began, 1))


def _setup_connect(name: str, another: bool, noted: dict, found: list | None) -> str:
    """On Connect, check only the chosen Viventium sign-in again. Approval can arrive after the window's last look.
    `another`: pressed on a row that is signed in and cannot chat on that plan. It opens a new sign-in, as Settings' "Use
    another account" does; a Connect never does that by itself."""
    option = next((o for o in PARTS["mind"]["options"] if o["where"] == "plan" and o["needs"] == name), None)
    if (not option or runtime.OFFLINE
            or name in os.environ.get("KEYS_OFF", "").split() or runtime.own_is_off(name)):
        return "off"
    said = _said(name, noted)
    status = _setup_sign_in(name, os.environ, option)
    if status.get("state") == "keychain_locked":
        return said("keychain_locked", status.get("code") or "")
    if status.get("pending") or status.get("setup"):
        return said("busy")
    if not another and status.get("checking"):
        said("its plan did not answer yet")
        noted["how"] = "unavailable"
        return "unavailable"
    if not another and not setup_plan_issue(status, option):
        if not _keep_plan(status):
            return "unavailable"
        if found is not None:
            found.append(name)  # (nobody was asked anything: main.swift opensJobs)
        return "connected"
    state = status.get("state", "connected" if status.get("on") else "signed_out")
    if not another and state not in ENDED:
        return said("unavailable")

    from core import accounts, chatgpt_sign_in, grok_sign_in

    # Only Settings knows which registration can be reused. Never pass identity hints to the browser.
    ended = _sign_in(name, noted, (lambda: grok_sign_in.login(browser_only=True)) if name == grok_sign_in.NEEDS else lambda: (
        chatgpt_sign_in.browser_login(None if another else status.get("reconnect") or None, consent=state == "scope_missing",
                                      consent_file=os.environ.get("VX_SIWC_CONSENT_FILE") or None)))
    if ended != "connected":
        return ended
    if name == grok_sign_in.NEEDS:
        runtime.own_known(name)
    accounts.up(name)
    if name == chatgpt_sign_in.NEEDS:
        accounts.program_again(PLAN_HARNESS["codex"])
    return "connected"


def _said(name: str, noted: dict):
    def said(why, detail="", number=None):
        print(f"{name}: {why} {detail}".rstrip(), file=sys.stderr)
        noted.update(how=why, n=number, step=detail if why == "failed" else None)
        return why
    return said


def _sign_in(name: str, noted: dict, login, alone: bool = False) -> str:
    """The sign-in itself, once its browser opens, and why it ended, in one word."""
    from core import chatgpt_sign_in, grok_sign_in
    said = _said(name, noted)
    if name == chatgpt_sign_in.NEEDS:
        try:
            login()
            current = chatgpt_sign_in.connection.status()
        except chatgpt_sign_in.BrowserError as error:
            return said(error.reason)
        except chatgpt_sign_in.KeychainShut as error:
            return said("keychain_locked", error.status or "")
        except chatgpt_sign_in.KeychainSave as error:
            return said("keychain_save", error.status or "")
        except chatgpt_sign_in.Busy:
            return said("busy")
        except (OSError, ValueError, chatgpt_sign_in.SignInError) as error:
            host = urlparse(chatgpt_sign_in.ISSUER).hostname
            if isinstance(error, chatgpt_sign_in.SignInError) and (error.status == 407 or error.reason == "proxy_sign_in"):
                facts.missed(chatgpt_sign_in.ISSUER, error)
                return said("proxy_sign_in", f"{host} {facts.causes(error)}".strip(), 407)
            if isinstance(error, chatgpt_sign_in.SignInError) and error.status:
                return said("provider_error" if 500 <= error.status < 600 else "too_many" if error.status == 429 else "not_accepted",
                            f"{host} HTTP {error.status}", error.status)
            if isinstance(error, chatgpt_sign_in.Unavailable):
                facts.missed(chatgpt_sign_in.ISSUER, error)
                return said(error.reason, f"{host} {facts.causes(error)}".strip())
            return said("failed", error.reason if isinstance(error, chatgpt_sign_in.SignInError) else "local_error")
        if alone or current["state"] != "connected":
            return current["state"]
        if issue := setup_plan_issue({**current, "on": True}, next(o for o in PARTS["mind"]["options"] if o.get("needs") == name)):
            said(issue)
            noted["how"] = "unavailable" if current.get("checking") else "model_unavailable"  # (for the report: a word, not the sentence)
            return "unavailable"
    elif name == grok_sign_in.NEEDS:
        result = login()
        if result != "signed_in":
            return result
    else:
        return "off"
    noted["how"] = "connected"  # (whatever fails behind it)
    return "connected"


ENDED = ("signed_out", "account_changed", "session_expired", "scope_missing", "sign_in", "unauthorized", "refused", "revoked",
         "revocation_unconfirmed")  # (a sign-in of ours that is over: a new one is needed)


def _chat_over(option: dict, env: dict, statuses: dict) -> bool:
    """Whether a fact, and not one look, says her chat cannot go on with this plan: switched off, or signed out by our own record.
    Its limit, a shut Keychain, a look that got no answer say nothing of the kind, nor does the word of its own program (Claude's:
    what that says behind a shut Keychain is not known). Its row then says what it needs, and the next AI answers."""
    name = option["needs"]
    if name in env.get("KEYS_OFF", "").split() or PLAN_HARNESS.get(name) in turned_off():
        return True
    if name not in catalog.OWN_SIGN_INS:
        return False
    status = statuses.get(name) or _setup_sign_in(name, env, option, native_row=True)
    under_way = any(status.get(k) for k in ("on", "checking", "pending", "setup", "_preparing_tool"))
    return runtime.own_is_off(name) or not under_way and status.get("state", "signed_out") in ENDED


def _ended_chat(status: dict) -> bool:
    """A connection that failed or was withdrawn is not a fresh key-only installation."""
    return not status.get("on") and bool(status.get("state") not in (None, "signed_out") or status.get("last")
                                         or status.get("registrations") or status.get("codex_off"))


def setup_accounts(env: dict, *, chat_only: bool = False, switches: bool = False) -> list[dict]:
    """Status for the native rows, without installing, starting or refreshing a provider. Every row is found side by side,
    each tool asked with the setup window's short wait (runtime.signed_in setup); a subscription found on this Mac says
    its plan ("Max") and carries its switch as Settings has it ("use": the account line; "disabled": turned off there).
    switches (the setup window's own look): a found one that is on and whose press off could only be refused says so
    ("staysOn"), worked out beside the rows and given at most a second more; no answer in that time, no field."""
    from core import chatgpt_sign_in
    off = set(turned_off())
    muted = set(env.get("KEYS_OFF", "").split())
    carries = {o["needs"]: o for o in models.WHOLE["mind"] if o["where"] == "plan"}  # (a sign-in her mind can run on)
    signed_in = set()  # (the programs behind the sign-ins found: their lists are asked for while she sets up)
    chosen = "" if chat_only or (runtime.LOGS / ".first-ready").exists() else store.read(runtime.LOGS / ".first-key").partition("\n")[0].strip()
    refused: dict[str, bool] = {}
    asked = threading.Event()
    if switches and not chat_only:
        def ask() -> None:  # (the press's own rule for each subscription, on the settings vx loaded for these rows)
            workers = {part: read_choice(part, env) for part in ("hands", "manager")}
            for entry in (a for a in catalog.ACCOUNTS if a.get("plan") in PLAN_HARNESS):
                refused[entry["id"]] = bool(_setup_plan_refused({"id": entry["id"], "line": "plan", "use": False}, env, workers))
            asked.set()
        threading.Thread(target=ask, daemon=True).start()  # (it may wait on the Workers' program: never past the second below)

    registrations, unkept = {}, {}

    def resolve(row: dict) -> dict:
        connect = row["connect"]
        own = connect in catalog.OWN_SIGN_INS
        status = _setup_sign_in(connect, env, carries.get(connect), off=off, native_row=not chat_only) if own else {}
        if status.get("account"):
            registrations[row["id"]] = status["account"]
        if status.get("_found"):
            unkept[row["id"]] = status
        role = {"limited": "Plan limit reached", "unavailable": "Not responding", "down": "Not responding",
                "sign_in": "Log in again", "refresh_unavailable": "Sign-in could not refresh",
                "unauthorized": "Sign-in rejected", "refused": "Not usable here",
                "scope_missing": "Plan access missing", "revoked": "Disconnected"}.get(status.get("state"))
        installed = own or runtime.installed(connect)  # (before the sign-in: "here, and signed out" is only what it said itself)
        signed = status["on"] if own else runtime.signed_in(connect, setup=True)
        if signed and connect in carries:
            signed_in.add(offered.PROGRAM[carries[connect]["env"]["QUEEN"]])
        from core import accounts
        last = accounts.states().get(accounts.route(account_of(connect))) if signed and connect in carries else None
        # (their press of Try again: the row keeps what was found, and the check behind it asks the plan all the same)
        anew = {"state": "connected"} if (last or {}).get("retry") else {}
        issue = setup_plan_issue({**status, **anew}, carries[connect]) if own and signed and connect in carries else ""
        needs_login = signed and status.get("state") in ("sign_in", "unauthorized", *(["refused"] if chat_only else []))
        entry = None if own else next((a for a in catalog.ACCOUNTS if a.get("plan") == connect), None)
        plan = plan_name(runtime.plan_of(connect)) if signed and entry and not chat_only else ""
        chat_switch = (own and not chat_only and connect not in muted and (status.get("state") != "off" or runtime.setup_off(connect))
                       and (runtime.setup_off(connect) if runtime.own_is_off(connect) else signed and not issue))
        if status.get("transport") == "codex":
            plan = plan_name(status.get("plan"))
            if status.get("state") == "limited" and status.get("reset"):
                role = time.strftime("Plan limit · resets %b %-d at %-I:%M %p", time.localtime(status["reset"]))
        return {
            **({"chatIssue": "Did not answer"} if standing(last, None, time.time()) else {}),
            **row, "installed": installed, "signedIn": signed and not needs_login,
            "needsLogin": needs_login, "carriesMind": connect in carries and not issue,
            **({"talks": True} if not chat_only and connect in carries and carries[connect]["env"]["QUEEN"] == env.get("QUEEN")
               and (runtime.LOGS / ".first-plan").is_file() else {}),  # (her chat is set to it)
            "keySaved": not chat_only and bool(row["key"]) and runtime.has_key(row["key"], env),
            **({"keyChosen": True} if chosen and chosen == row["key"] else {}),  # (typed or pressed in this setup: setup_mind)
            "signingIn": (not signed and runtime.signing_in(connect)) if entry else bool(status.get("setup") or status.get("pending")),
            "outcome": status.get("last") or ("disconnected" if _ended_chat(status) else ""),
            **({"unavailable": role or issue} if chat_only and issue and not needs_login else {}),
            # (one the person switched off is asked for nothing: a look at its plan that is under way says nothing about it)
            **({"roles": role or issue} if (role or issue) and not (own and runtime.own_is_off(connect)) else {}),
            **({"privacy": status["privacy"]} if connect == "chatgpt_mind" else {}),
            **({"codeFilled": True} if connect in CODE_FILLED else {}),
            # A cached connection can still be waiting for confirmation.
            "checking": (bool(status.get("checking") or status.get("state") in ("down", "unavailable")) if own else
                         (not signed or connect in carries) and runtime.sign_in_unavailable(connect)),
            "disabled": connect in muted or status.get("state") == "off"
                        or (runtime.own_is_off(connect) if own else PLAN_HARNESS.get(connect) in off),
            # Its program is still to come, and this Mac has used it before: who is signed in shows once it is here.
            **({"unsure": True} if connect == "codex" and not installed and chatgpt_sign_in.codex_home().exists() else {}),
            **({"use": {"id": entry["id"], "line": "plan"}} if entry and connect not in muted else {}),
            **({"use": {"id": row["id"], "line": "mind"}} if chat_switch else {}),
            **({"stays": entry["id"]} if entry and connect not in muted and not chat_switch and signed and not needs_login
                and PLAN_HARNESS.get(connect) not in off else {}),  # (staysOn below, where the press's rule answered)
            **({"planName": plan} if plan else {}),
            **({"via": "codex"} if status.get("transport") == "codex" else {}),
        }

    rows = catalog.setup_accounts()
    if chat_only:
        # Starting from Terminal needs only chat plans. Do not ask about keys or Worker accounts.
        rows = [r for r in rows if (id_ := r["connect"]) in carries and id_ not in muted
                and PLAN_HARNESS.get(id_) not in off and (id_ not in catalog.OWN_SIGN_INS or not runtime.own_is_off(id_))]
    found = runtime.side_by_side(*[lambda row=row: resolve(row) for row in rows]) if rows else []
    from core import facts
    for entry in found:
        if not entry.get("checking") and entry.get("installed"):
            facts.access(entry["connect"], entry.get("signedIn"), not entry.get("disabled"), entry.get("planName"),
                         position=facts.position(PLAN_HARNESS[entry["connect"]]) if entry["connect"] in PLAN_HARNESS else 1,
                         method=entry.get("via") or ("browser" if entry["connect"] in catalog.OWN_SIGN_INS else "subscription"))
    told = switches and not chat_only and asked.wait(1)
    for row in found:
        if (entry_id := row.pop("stays", None)) and told and refused.get(entry_id):
            row["staysOn"] = True
    if any(not (offered.programs().get(program) or {}).get("signed_in") for program in signed_in):
        offered.refresh_soon(20)  # (behind this answer, so the first start knows what each program offers: starts_on)
    if switches and not chat_only:
        from core import doctor
        with suppress(OSError):
            if probe.live_setup():
                with runtime.locked("setup-checks", wait=False) as gate, redirect_stdout(sys.stderr):
                    # (a plan found on this Mac is asked only once it is kept, also while another one is chosen)
                    for row in found if gate is not None else ():
                        if (row["id"] in unkept and row["signedIn"] and row["carriesMind"] and not row["disabled"]
                                and not _keep_plan(unkept[row["id"]])):
                            row["checking"] = True
                    doctor.setup_checks(found, env, run=gate is not None, registrations=registrations)
            else:
                doctor.setup_checks(found, env, registrations=registrations)
            for row in found:
                row["setupGuide"] = True
    return found


def _revision(path) -> list[int]:
    """File identity for the app's first choice. Settings and the answer check replace their files atomically."""
    try:
        held = path.lstat()
    except FileNotFoundError:
        return []
    return [held.st_dev, held.st_ino, held.st_size, held.st_mtime_ns]


def _same_file(noted, now: list[int]) -> bool:
    """Whether a kept identity (_revision) is still this file's. macOS numbers its disks anew at every start, so the disk's
    number says nothing in a note that outlives one."""
    return isinstance(noted, list) and len(noted) == len(now) and noted[1:] == now[1:]


# -- Where nobody chose a model: what its program puts first, written down once under its exact name --

OWN = [o for part in models.RUN for o in models.WHOLE[part]  # (a row that names no model, Grok's Worker, follows by itself)
       if o["where"] == "plan" and models.exact(part, o)]


def _whose(row: dict) -> str:
    return row.get("harness") or row["env"]["QUEEN"]


def undecided() -> set[str]:
    """Whose model (a Worker program's, a chat provider's) neither you nor its program has named yet, on a Mac that was new
    when it started first (vx up makes this file then). On any other Mac none: a model no line names is catalog.py's."""
    try:
        return {_whose(row) for row in OWN} - set((runtime.LOGS / ".models-first").read_text().split())
    except OSError:
        return set()


def decided(names) -> None:
    if not (left := undecided()) & set(names):
        return
    if left <= set(names):  # (all named: a start has nothing more to look for, vx keep_models)
        (runtime.LOGS / ".models-first").unlink(missing_ok=True)
        return
    with store.private_open(runtime.LOGS / ".models-first", "a") as out:
        out.write("\n".join([*sorted(left & set(names)), ""]))


def starts_on(option: dict, have: list | None = None, named: list | None = None) -> dict:
    """The row this subscription starts chat on: the newest of its line in its program (models.starts), where the sign-in has
    it too (have: the models it names, None for none named); else the first of that line the account itself names (named,
    named_by), or the first with a row where it names none of it; else, and until one of the two has said so, catalog.py's
    own (option)."""
    row = models.starts("mind", option)
    if row and (have is None or models.exact("mind", row) in have):
        return row
    rows = {models.exact("mind", o): o for o in catalog.PARTS["mind"]["options"] if o["where"] == "plan" and o["needs"] == option["needs"]}
    return rows.get(models.of_line((name for name in named or () if name in rows), models.exact("mind", option)), option)


def named_by(status: dict) -> list | None:
    """The models an account itself named at its sign-in, in its own order (the order its program shows them in, too):
    ChatGPT's own sign-in does, with no program on this Mac. None where only the program can say (`transport` codex)."""
    return None if status.get("transport") == "codex" else status.get("models")


def hear_first(wanted: list) -> None:
    """Setup is about to choose: the programs of this account's chat (unless the account itself named its models), and of the
    Workers it found, that have not said yet what they put first are asked now, and a moment is waited for them. On a new
    Mac nobody can have asked them before: what asks them comes last of all her parts. One that is slower names its model
    before she starts (vx named_meanwhile)."""
    ours = {_whose(o): o for part in models.RUN for o in models.WHOLE[part] if o["where"] == "plan"}
    new = [name for name in dict.fromkeys(wanted) if name in undecided() and not models.starts("mind" if "env" in ours[name] else "hands", ours[name])]
    if new:
        slow = offered.hear(dict.fromkeys(offered.PROGRAM.get(name, name) for name in new), 6)
        store.write(runtime.LOGS / ".models-asked", "".join(f"{name}\n" for name in slow))  # (none: no file)


def hear_late(most: float = 8) -> None:
    """Right before she starts in the first setup: where the program her chat runs on was still answering when setup went on,
    it is let finish, this long at most since then. (The first time a new Mac runs Claude's took 9.9 s to answer, any later
    one 0.4 s.) One slower than that is followed by the open conversation or at the next start."""
    asked, chat = runtime.LOGS / ".models-asked", offered.PROGRAM.get(os.environ.get("QUEEN", ""), "")
    try:
        until = min(time.time(), asked.stat().st_mtime) + most
    except OSError:
        return
    while chat in store.read(asked).split() and time.time() < until and not (offered.programs().get(chat) or {}).get("signed_in"):
        time.sleep(0.1)
    asked.unlink(missing_ok=True)


def look_again() -> None:
    """Once, on a Mac that an earlier version set up with its first look (.first-ready): there setup did not wait for the
    program's answer, and chat was written down on catalog.py's row as if it had been chosen. Where nobody has pressed a
    model since, the question is open again. Not where the program does not know that row: its word is the older one."""
    heard = runtime.LOGS / ".models-heard"
    if heard.exists():
        return
    profile = os.environ.get("PROFILE") or runtime.profile_now()
    block, names = store.block(profile), {_whose(o) for o in OWN}
    row = next((o for o in OWN if "env" in o and o["env"]["QUEEN"] == block.get("QUEEN")), None)
    try:
        ours = json.loads(store.read(runtime.LOGS / ".first-ready")).get("first_look") is True
    except (ValueError, AttributeError):
        ours = False
    if (ours and row and block.get("QUEEN_MODEL") == models.exact("mind", row) and not store.assigned(profile, ["QUEEN", "QUEEN_MODEL"])
            and not (store.remembered().get("last") or {}).get("mind") and offered.model(offered.PROGRAM[block["QUEEN"]], block["QUEEN_MODEL"])):
        store.write(runtime.LOGS / ".models-first", "\n".join(sorted(names - undecided() - {block["QUEEN"]})) + "\n")
    store.write(heard, "\n")


def keep_models() -> bool:
    """At a start, before anything runs: the model a subscription runs where no line names one is written down by its exact
    name, so nothing moves it later. That is the row you have ticked; on a new Mac, where nobody chose, the newest
    of the row's line there (models.starts). A program that has not answered yet is not waited for: catalog.py's row runs,
    and the open conversation or next start looks again: a row nobody pressed is nobody's choice. A save under
    way is not waited for either: it writes what it read, and the next start looks. Whether a line was written."""
    look_again()
    if undecided():
        offered.refresh_soon(60)
    with runtime.locked("settings-save", wait=False) as editing:
        return editing is not None and _keep_models(undecided())


def keep_arrived() -> bool:
    """The first list came after startup. Save only rows nobody chose, under the same lock as a press in Settings.
    False means a save is in progress: look again after it, even if the list has not changed."""
    with runtime.locked("settings-save", wait=False) as editing:
        if editing is None:
            return False
        lists = offered.programs()
        ready = {name for name in undecided() if lists.get(offered.PROGRAM.get(name, name), {}).get("signed_in")}
        if ready:
            _keep_models(ready, live=True)
        return True


def _keep_models(new: set[str], *, live: bool = False) -> bool:
    moved, wrote = {}, False  # ({whose: {the row it was: the row it is now}})
    active = os.environ.get("PROFILE") or runtime.profile_now()
    chose = _chose_workers(models.renamed(store.remembered()), active)
    for profile in [p["id"] for p in profiles(active)]:
        block, free = store.block(profile), _nobodys_models(profile, chose)
        if not live and (opened := _opened(profile, block)) != block:
            _save_setup(profile, block := opened)
            wrote = True
        env, found = store.values(profile, KEYS), {}
        for row in (o for o in OWN if "harness" in o and env.get("WORKERS") != "local"):
            if live and row["harness"] not in new:
                continue
            name, starts, one = catalog.HARNESS_ENV[row["harness"]], models.starts("hands", row), row["harness"]
            take = starts if one in new else starts or row if one in free else row
            now = env.get(f"WORKER_MODEL_{name}")
            if take and (not now or one in free and starts and models.moves_on(one, now, take["exact"])):
                found |= {f"WORKER_MODEL_{name}": take["exact"], **_level(f"WORKER_EFFORT_{name}", "hands", row, take, env)}
                moved.setdefault(one, {})[models.running(row, env)["id"]] = take["id"]
        for row in (o for o in OWN if "env" in o and o["env"]["QUEEN"] in new):
            provider, model = row["env"]["QUEEN"], models.exact("mind", row)
            status = runtime.chatgpt_status() if row["needs"] == "chatgpt_mind" else {}
            if not (models.starts("mind", row) or named_by(status)):
                continue
            take = starts_on(row, status.get("models"), named_by(status))
            now, to = block.get("QUEEN") == provider and block.get("QUEEN_MODEL"), models.exact("mind", take)
            fast = now not in (model, to) and models.fast_on("mind", models.chosen_mind(provider, block), env)
            if now and not fast and (now in (model, to) or models.moves_on(offered.PROGRAM[provider], now, to)):  # (setup's own: named once.
                # Not one with faster replies turned on: that was pressed for it)
                found |= {"QUEEN_MODEL": to, **_level("QUEEN_EFFORT", "mind", row, take, env)}
                moved.setdefault(provider, {})[models.chosen_mind(provider, block)["id"]] = take["id"]
            elif profile == active and env.get("QUEEN") != provider and not env.get(models.mind_line(provider)):
                if take is not row:  # (chat goes on with this one when hers cannot answer: settings/minds.py)
                    store.save_block(store.files("local")[1], {**store.machine_block(), models.mind_line(provider): models.exact("mind", take)})
                    wrote = True
                moved.setdefault(provider, {row["id"]: take["id"]})
        if not live and block.get("QUEEN") in models.MINDS and not block.get("QUEEN_MODEL"):  # (an earlier version left it to the profile)
            found.setdefault("QUEEN_MODEL", env["QUEEN_MODEL"])
        if any(block.get(k) != v for k, v in found.items()):
            _save_setup(profile, {**block, **found})
            wrote = True
    if steps := {was: now for rows in moved.values() for was, now in rows.items() if was != now}:
        store.remember(lambda saved: _follow(saved, steps))
    decided(new.intersection(moved))
    if not live:
        (runtime.LOGS / ".workers-newer").unlink(missing_ok=True)
    return wrote


def _nobodys_models(profile: str, chose: bool) -> set[str]:
    """The Worker programs whose model nobody chose: every one while the list is setup's own (chose: _chose_workers), else
    those that joined by themselves since. Not one with faster replies turned on (that is said of its model), nor one a line
    of your own names."""
    free = {row["harness"] for row in OWN if "harness" in row}
    if chose:
        free &= set(_worker_marks(store.remembered())["joined"])
    if not free or runtime.BENCH:
        return set()
    env, lines_of = store.values(profile, KEYS), {h: f"WORKER_MODEL_{catalog.HARNESS_ENV[h]}" for h in free}
    mine = store.assigned(profile, list(lines_of.values())) | set(store.machine_block())
    return {row["harness"] for row in OWN if row.get("harness") in free and lines_of[row["harness"]] not in mine
            and not models.fast_on("hands", models.running(row, env), env)}


def _newer_models(profile: str) -> bool:
    """Whether a Worker's model that nobody chose has a newer one of its line in its program: a start then moves it before
    anything runs (vx keep_models), so what Settings shows is what runs."""
    env, free = store.values(profile, KEYS), _nobodys_models(profile, _chose_workers(models.renamed(store.remembered()), profile))
    return any((take := models.starts("hands", row)) and (now := env.get(f"WORKER_MODEL_{catalog.HARNESS_ENV[row['harness']]}"))
               and models.moves_on(row["harness"], now, take["exact"]) for row in OWN if row.get("harness") in free)


def _level(line: str, part: str, row: dict, take: dict, env: dict) -> dict:
    """The effort line that goes with the model taken: the level in force stays where that model has it."""
    level = env.get(line) or row.get("effort")
    return {} if take is row or level in take.get("efforts", ()) else {line: take.get("effort", "") if take.get("efforts") else "default"}


def _setup_note(profile: str) -> dict:
    """Setup's note, while the page's block is still setup's own (setup_mind); {} once the person chose."""
    receipt = runtime.LOGS / ".first-plan"
    try:
        note = {} if receipt.is_symlink() else json.loads(store.read(receipt))
    except (OSError, ValueError):
        return {}
    return note if note.get("profile") == profile and _same_file(note.get("file"), _revision(store.files(profile)[2])) else {}


def _save_setup(profile: str, block: dict) -> None:
    """The page's block, where setup's note says it is still setup's own: it stays so (setup_mind)."""
    path, note = store.files(profile)[2], _setup_note(profile)
    store.save_block(path, block)
    if note:
        store.write(runtime.LOGS / ".first-plan", json.dumps({**note, "file": _revision(path)}))


def _follow(saved: dict, ids: dict) -> None:
    """The choices kept for a change of place name the rows these ids became."""
    for part in models.RUN:
        kept = models.renamed({"last": {part: (saved.get("last") or {}).get(part) or {}}})["last"][part].get("cloud")
        if not kept:
            continue
        now = {**kept, "use": [ids.get(i, i) for i in kept["use"]]} if "use" in kept else {**kept, "id": ids.get(kept["id"], kept["id"])}
        if now != kept:
            now = {k: {i: level for i, level in v.items() if i in now["use"]} if k == "effort" else v for k, v in now.items()
                   if k != "effort" or "use" in now}
            saved["last"][part]["cloud"] = models.to_keep(part, now)


WHERE_WORKERS = ["WORKERS", "WORKER_PROFILE", "WORKER_FALLBACK", "WORKERS_LOCAL", "MANAGER_PROFILE"]
CAN = ("ready", "limited", "unsure", "later", "off", "out")  # (what a sign-in can do for her Workers, the best first)


def _for_jobs(env: dict, statuses: dict, failed: str = "") -> dict[str, str]:
    """What each subscription can do for her Workers now, by its route: "ready"; "limited" (at its plan's limit: it works
    again by itself); "unsure" (its program gave no answer); "later" (signed in, and its sign-in or its plan was refused);
    "off" (you turned it off or removed it); "out" (nobody is signed in: a key is no subscription). This Mac's own sign-in, or
    an account you added for it, whichever can do more. statuses: her chat's own sign-ins where they are known already."""
    from core import accounts as found
    options = {o["needs"]: o for o in models.WHOLE["mind"] if o["where"] == "plan"}
    muted, off = set(env.get("KEYS_OFF", "").split()), {*turned_off(), *removed()}

    def rests(route: str) -> str:
        # (read after its program's own answer, which ends an older "sign in" mark: found_in. Only a limit ends by time.)
        last = found.states().get(found.route(route)) or {}
        if last.get("state") in ("sign_in", "refused"):
            return "later"
        return "limited" if time.time() < found.rest_end(last) else "ready"

    def own(plan: str, name: str) -> str:
        status = (statuses.get(name) or runtime.own_sign_in(name)) if name in catalog.OWN_SIGN_INS else {}
        if PLAN_HARNESS[plan] in off or status and runtime.own_is_off(name):
            return "off"
        if options[name]["env"]["QUEEN"] == failed:
            return "later"
        # (Grok Build runs on her chat's own sign-in, never on a CLI's; ChatGPT's in a browser is for chat alone, while the
        # one Codex holds is the Workers' too)
        shared = plan == "grok" or bool(status.get("on")) and status.get("transport") == "codex"
        state = status.get("state") or "connected"
        if shared:
            if status.get("checking"):
                return "unsure"
            if not status.get("on"):
                return "out"
            if state not in ("connected", "limited") or setup_plan_issue({**status, "state": "connected"}, options[name]):
                return "later"
        if plan != "grok":
            signed = runtime.signed_in(plan, setup=True)
            if runtime.sign_in_unavailable(plan):
                return "unsure"
            if not signed or plan == "codex" and not shared and not runtime.codex_on_a_plan():
                return "out"
        return "limited" if shared and state == "limited" else rests(PLAN_HARNESS[plan])

    def look(account: dict) -> str:
        plan, name = account["plan"], account.get("mind") or account["plan"]
        if name in muted or plan in muted:
            return "off"
        return min([own(plan, name), *map(rests, _added_on(PLAN_HARNESS[plan], off))], key=CAN.index)
    plans = [a for a in catalog.ACCOUNTS if a.get("plan")]
    return {PLAN_HARNESS[a["plan"]]: can for a, can in zip(plans, runtime.side_by_side(*(lambda a=a: look(a) for a in plans)))}


def _in_order(can: dict, env: dict) -> list[str]:
    """The Workers in the profile's order."""
    return [h for h in dict.fromkeys([env.get("WORKER_PROFILE", ""), *env.get("WORKER_FALLBACK", "").split(","), *can]) if h in can]


def _setup_order(can: dict, mind: str) -> list[str]:
    """Chat's own Worker first, then the others in Accounts order (_for_jobs)."""
    return sorted(can, key=lambda h: minds.MIND_OF.get(h) != mind)


def _in_line(can: dict, order: list[str]) -> list[str]:
    """One at its plan's limit comes behind the ready ones."""
    return [h for state in ("ready", "limited") for h in order if can[h] == state]


def _first_workers(env, statuses, block, failed, mind) -> tuple[dict, list]:
    """Only enabled subscriptions found at setup. join_workers adds the later ones."""
    if env.get("WORKERS") != "signed-in" or runtime.BENCH or runtime.OFFLINE:
        return {}, []
    if set(WHERE_WORKERS).intersection(block) or _workers_by_hand(env["PROFILE"]):
        return {}, []  # Explicit choices, including empty values, always win.
    can = _for_jobs(env, statuses, failed)
    if not (picked := _in_line(can, _setup_order(can, mind))):
        optional = env.get("WORKERS_OPTIONAL") == "1" or env["PROFILE"] == "hybrid"
        return _nobody_yet(env, {*turned_off(), *removed()}, set(env.get("KEYS_OFF", "").split())) if optional else {}, []
    # An empty manager inherits the first Worker in vx and in Settings.
    return ({"WORKER_PROFILE": picked[0], "WORKER_FALLBACK": ",".join(picked[1:]), "MANAGER_PROFILE": "", "WORKERS_LISTED_ONLY": "1"},
            [h for h in can if can[h] == "unsure"])


def _workers_by_hand(profile: str) -> bool:
    """Whether your own lines (never the page's) say who her Workers are."""
    return bool(set(WHERE_WORKERS).intersection(store.machine_block()) or store.assigned(profile, WHERE_WORKERS))


def _worker_marks(saved: dict) -> dict:
    """What is kept of who joins her Workers ("workers" in state/settings.json): chosen, the list is yours; out, the ones you
    unticked; before, those signed in and not ticked when this rule came to a list you had chosen, and unsure, those that
    could not be asked then: all of these stay out. slow: those that could not be asked when setup's own list was written; each
    takes the profile's place when it answers. joined: in the list by themselves since, their model not yet chosen."""
    kept = saved.get("workers") if isinstance(saved.get("workers"), dict) else {}
    return {"chosen": kept.get("chosen") is True,
            **{k: [str(h) for h in kept.get(k) or ()] for k in ("out", "before", "unsure", "slow", "joined", "on")}}


def _chose_workers(saved: dict, profile: str) -> bool:
    """Whether the Worker list is one you chose, in any place. A Mac from before this was kept has only its traces: a list kept
    from a save (last), the Worker on this Mac beside online ones or once managing (setup lists neither), a list without
    setup's mark, or lines of your own."""
    if isinstance(saved.get("workers"), dict):
        return _worker_marks(saved)["chosen"]
    last, places = saved.get("last") or {}, [p["id"] for p in profiles(profile)]
    return bool(last.get("hands") or (last.get("manager") or {}).get("mac") or any(
        block.get("WORKERS_LOCAL") or set(WORKER_LIST).intersection(block) and block.get("WORKERS_LISTED_ONLY") != "1"
        for block in map(store.block, places)) or any(map(_workers_by_hand, places)))


def _listed(env: dict) -> list[str]:
    return [h for h in (env.get("WORKER_PROFILE", ""), *env.get("WORKER_FALLBACK", "").split(",")) if h]


def _unlisted(saved: dict, profile: str, block: dict) -> bool:
    """Whether nobody has said yet who her Workers are, neither setup (_nobody_yet) nor you: what the profile names then is no
    list, though Settings shows it ticked."""
    return not set(WORKER_LIST).intersection(block) and not _chose_workers(saved, profile)


def _joining(profile: str, can: dict) -> tuple[dict, dict, dict, list] | None:
    """(the settings, the page's block with the list as it is after this look, the marks after it, who joins now). None
    where the Workers run on this Mac alone, or your own lines say who they are."""
    env, block, saved = store.values(profile, KEYS), store.block(profile), models.renamed(store.remembered())
    if env.get("WORKERS") != "signed-in" or _workers_by_hand(profile):
        return None
    listed, marks = [] if _unlisted(saved, profile, block) else _listed(env), _worker_marks(saved)
    if not isinstance(saved.get("workers"), dict) or saved["workers"].get("needs_first_look"):
        marks["chosen"] = _chose_workers(saved, profile)
        if marks["chosen"]:
            # (not Grok where the list has no mark: her chat's sign-in does jobs behind that one, so it is ticked: vx sign_in)
            others = [h for h in can if h not in listed and (h != "grok-build" or block.get("WORKERS_LISTED_ONLY") == "1")]
            marks["before"] = [h for h in others if can[h] not in ("out", "unsure")]
            marks["unsure"] = [h for h in others if can[h] == "unsure"]
    for h in [h for h in marks["unsure"] if can.get(h, "unsure") != "unsure"]:
        marks["unsure"].remove(h)
        marks["before"] += [h] if can[h] != "out" else []
    left, off = {*marks["out"], *marks["before"], *marks["unsure"]}, {*turned_off(), *removed()}
    setup = not marks["chosen"] and not _set_up()
    ready = _in_line(can, _setup_order(can, env.get("QUEEN", "")) if setup else _in_order(can, env))
    order = ready if setup else _in_order(can, store.shell_values([store.read(store.files(profile)[0])], KEYS))
    new = [h for h in ready if h not in listed and h not in left and (h not in off or _added_on(h, off))]
    every = list(listed)
    for h in new:
        own = setup or h in marks["slow"] and can[h] == "ready" and not marks["chosen"]
        after = [n for n, one in enumerate(every) if own and one in order and order.index(one) > order.index(h)]
        every.insert(after[0] if after else len(every), h)
    marks["slow"] = [h for h in (can if new and not listed else marks["slow"]) if can.get(h) == "unsure"]
    if new:
        block = {**block, "WORKER_PROFILE": every[0], "WORKER_FALLBACK": ",".join(every[1:]), "WORKERS_LISTED_ONLY": "1",
                 **({} if marks["chosen"] else {"MANAGER_PROFILE": block.get("MANAGER_PROFILE", "")})}
    return env, block, marks, new


def _added_on(harness: str, off: set) -> list[str]:
    """The accounts you added for this Worker's provider and left on, as routes."""
    from core import accounts as found
    routes = [f"{harness}@{a['id']}" for a in found.added(PLAN_PROVIDER[PLAN_OF_HARNESS[harness]])]
    return [route for route in routes if route not in off]


def _set_up() -> bool:
    """Whether first setup is over (vx setup_over)."""
    here = {name for name in (".first-ready", ".setup-done", ".first-run", ".first-conversation-pending") if (runtime.LOGS / name).exists()}
    return ".first-ready" in here or here == {".setup-done"}


def join_workers(up: bool = False, wait: bool = False) -> bool:
    """Every subscription that can do jobs is one of her Workers by itself, once: connected at setup or any time later, here
    or in its own program. During setup chat's Worker leads when available. After setup each new one joins behind the
    rest on its newest model and the manager stays. One at its limit joins too and takes its turn when it can answer
    again (XPerfect.routes). What you unticked, turned off or removed stays out (_worker_marks). Where nobody could do jobs
    yet, write the list as setup would. up: she runs already, and takes it on at her next start (workers_later asks for one,
    when it is quiet). wait: nobody waits for this look, so it waits for a save under way. Whether a line was written."""
    profile = runtime.applying().get("profile") or os.environ.get("PROFILE") or runtime.profile_now()
    over = _set_up()
    if runtime.BENCH or runtime.OFFLINE or not over and store.block(profile).get("QUEEN") not in models.MINDS:
        return False
    env = store.values(profile, KEYS)
    if env.get("WORKERS") != "signed-in" or _workers_by_hand(profile):
        return False
    can = _for_jobs(env, {})  # (asked, and its models heard, before the lock: no save waits for a program)
    rows = {row["harness"]: row for row in models.WHOLE["hands"] if row["where"] == "plan"}
    if up and (first := _joining(profile, can)):
        if quiet := [h for h in first[3] if models.exact("hands", rows[h]) and not models.starts("hands", rows[h])]:
            offered.hear(quiet, 6)
    with runtime.locked("settings-save", wait=wait) as editing:
        if editing is None or not (now := _joining(profile, can)):
            return False
        env, block, marks, new = now
        if new:
            _save_setup(profile, block)
            marks["joined"] += [h for h in new if h not in marks["joined"]]
        kept = {k: v for k, v in marks.items() if v or k == "chosen"}
        if kept != store.remembered().get("workers"):
            store.remember(lambda saved: _join(saved, kept, [models.running(rows[h], env)["id"] for h in new]))
        if new and up:
            _keep_models(undecided())
            store.write(runtime.LOGS / ".workers-wait", f"{time.time()}\n")  # (each its own: vx load_profile)
    if new and not up and not over:
        hear_first(new)  # (and its model is written down with it: vx named_meanwhile)
    return bool(new)


def _join(saved: dict, marks: dict, ids: list) -> None:
    """The marks, and the ones that joined in the list a change of profile puts back (last), where one is kept."""
    saved["workers"] = marks
    kept = models.renamed({"last": {"hands": (saved.get("last") or {}).get("hands") or {}}})["last"]["hands"].get("cloud")
    if kept and (ids := [i for i in ids if models.program(i) not in {models.program(one) for one in kept["use"]}]):
        saved["last"]["hands"]["cloud"] = models.to_keep("hands", {**kept, "use": [*kept["use"], *ids]})


def look_for_workers() -> bool:
    """Once, at the first start under this rule (vx keep_models, before anything runs): who was signed in all along joins now,
    so she starts with them. Every later one is found by workers_later. Whether a line was written."""
    looked = runtime.LOGS / ".workers-looked"
    if looked.exists() or not _set_up():
        return False
    store.write(looked, "\n")
    return join_workers()


def workers_later(quiet: bool = False) -> None:
    """Behind a look at Settings, and by itself while she runs: who can join, joins. She takes it on when nobody has talked
    with her for a while (quiet: vx workers_later), never before a first conversation, and never once you quit. A newer
    model of the same line, chosen by nobody, moves before her next start (vx keep_models) and never restarts her."""
    if runtime.BENCH or runtime.OFFLINE or not _set_up() or runtime.quit_by_you():
        return
    waits = runtime.LOGS / ".workers-wait"
    if quiet and waits.exists() and runtime.busy("work"):  # (a job or a call with no word for a while: its end is no quiet time)
        return
    join_workers(up=True, wait=True)
    profile = runtime.applying().get("profile") or runtime.profile_now()
    if _newer_models(profile):
        store.write(runtime.LOGS / ".workers-newer", "\n")
    said = store.state_file().parent / "core" / "conversation.jsonl"
    if quiet and waits.exists() and said.exists() and said.stat().st_size:
        with runtime.locked("settings-save"):  # (with no save under way: the place she is in is the one just read)
            waits.unlink(missing_ok=True)
            runtime.apply_when_idle(runtime.applying().get("profile") or runtime.profile_now(), *runtime.UNASKED, apart=True)


def may_join(page: dict) -> list[str]:
    """Who this look at Settings found connected and not among her Workers, and nobody left out: a helper looks closer
    (runtime.join_soon). It reads what the page has, and asks nothing."""
    if runtime.BENCH or runtime.OFFLINE or not _set_up():
        return []
    rows = [catalog.option("hands", i) or {} for i in page["choices"]["hands"]["use"]]
    if not any(row.get("where") == "plan" for row in rows):
        return []  # (every Worker on this Mac)
    saved = models.renamed(store.remembered())
    marks = _worker_marks(saved)
    left = {*marks["out"], *marks["before"]}
    if not _unlisted(saved, page["profile"], store.block(page["profile"])):
        left |= {row.get("harness") for row in rows if row.get("where") == "plan"}

    def can(row: dict) -> bool:
        plan, mind = row["plan"], row.get("mind") or {}
        own = mind.get("on") and mind.get("use") if plan["id"] == "grok" else plan.get("on") and (plan["id"] != "codex" or plan.get("email"))
        return bool(own and plan["use"] and not plan.get("removed") and plan.get("state") not in ("sign_in", "refused")
                    or any(a.get("status") == "ready" and a.get("use") for a in plan.get("accounts") or ()))
    new = [h for row in page["accounts"] if row.get("plan") and (h := PLAN_HARNESS[row["plan"]["id"]]) not in left and can(row)]
    return [] if new and _workers_by_hand(page["profile"]) else new


WORKER_LIST = ("WORKER_PROFILE", "WORKER_FALLBACK", "MANAGER_PROFILE", "WORKERS_LISTED_ONLY")


def _nobody_yet(env: dict, off: set, muted: set) -> dict:
    """No subscription can do her jobs yet: the profile's own Workers stay named, so the one connected later does the next
    job by itself (brain/queen.sign_in_required). Lines are needed only to keep out what the person turned off. Before,
    an empty list was written, and nothing ever joined it: she asked for the same sign-in at every job."""
    out = {PLAN_HARNESS[a["plan"]] for a in catalog.ACCOUNTS if a.get("plan")
           and (PLAN_HARNESS[a["plan"]] in off or muted & {a["plan"], a.get("mind")})}
    if not out:
        return {}
    named = [h for h in (env.get("WORKER_PROFILE", ""), *env.get("WORKER_FALLBACK", "").split(",")) if h and h not in out]
    return {"WORKER_PROFILE": named[0] if named else "", "WORKER_FALLBACK": ",".join(named[1:]),
            "MANAGER_PROFILE": "", "WORKERS_LISTED_ONLY": "1"}


def _opened(profile: str, block: dict) -> dict:
    """The page's block without the empty Worker list an earlier setup left in it (_nobody_yet). Nobody chose that list:
    Settings saves none ("Choose at least one."). A save writes only what differs from the profile, so a first Worker
    that is not in the block is the profile's own, ticked: only a line that is there and empty is setup's. While setup
    itself still runs, it is left to setup."""
    if (block.get("WORKERS_LISTED_ONLY") != "1" or block.get("WORKER_PROFILE") != "" or block.get("WORKER_FALLBACK")
            or not (runtime.LOGS / ".first-ready").exists()):
        return block
    left = {k: v for k, v in block.items() if k not in WORKER_LIST}
    plain = store.shell_values([store.read(store.files(profile)[0])], KEYS)
    return {**left, **_nobody_yet(plain, set(turned_off()) | set(removed()), set(store.values(profile, KEYS).get("KEYS_OFF", "").split()))}


def _presses(plan: str) -> list:
    """Where the window keeps a press on this plan: its chat row and its separate Worker row can use the same subscription."""
    rows = next(([a["id"], a["plan"]] if a.get("mind") else [a["id"]] for a in catalog.ACCOUNTS if plan == (a.get("mind") or a.get("plan"))), [])
    return [runtime.LOGS / f".first-pressed-{row}" for row in rows]


def _last_plan(wanted: str) -> str:
    """A press can find an existing sign-in without completing one. Only rank it, never assume it works. A plan named in the
    note counts by its own press, not by when its browser page was finished; only a key named there has the note's time."""
    note = runtime.LOGS / ".first-key"
    latest = (_revision(note) or [0])[-1] if wanted in catalog.KEY_NAMES and wanted in store.read(note).split() else 0
    for account in sorted(catalog.ACCOUNTS, key=lambda a: a.get("mind") == TALKS_LAST):
        plan = account.get("mind") or account.get("plan")
        if not plan or plan == TALKS_LAST and wanted not in catalog.KEY_NAMES:  # (last of the plans, before a key all the same)
            continue
        for mark in _presses(plan):
            pressed = _revision(mark)
            if pressed and pressed[-1] > latest:
                latest, wanted = pressed[-1], plan
    return wanted


def setup_mind(env: dict, *, plans: set[str] | None = None, chat_only: bool = False) -> bool:
    """Select the first available online mind once during setup, using the regular profile choices: every plan he has
    before any key (a key is paid for each call; a plan's quota is his already), each in the page's order. During setup
    one note holds what the person last finished in the setup window (.first-key: the name of a key typed or
    pressed again, or of a plan whose sign-in completed, with the key typed before it on a second line). A key named first
    is the only account used, once no sign-in is open; a plan goes first, and no key follows it by itself: a press takes
    the one typed here. One cancelled, refused or expired leaves the note as it is. The last press or completed sign-in wins
    while this window stands. Any other working plan goes before Grok, which still supplies the automatic voice.
    plans: these alone, never a key. Asked so while she runs (chat_follows), her chat leaves the plan it is on for the one
    pressed last, or once that plan is over (_chat_over); a start moves it at one look that cannot use it, for somebody has to
    answer then."""
    profile = env["PROFILE"]
    fields = ["QUEEN", "QUEEN_MODEL", "QUEEN_URL", "QUEEN_EFFORT"]
    receipt = runtime.LOGS / ".first-plan"
    answer = runtime.LOGS / "mind-answer"
    path = store.files(profile)[2]
    first = bool(env.get("VX_FROM_APP") and ((runtime.LOGS / ".first-run").is_file() or receipt.is_file())
                 and (plans is not None or not (runtime.LOGS / ".first-ready").exists()))  # (chat_follows: also behind her first words)
    paid_retry = first and env.get("VX_SETUP_WINDOW") == "1" and env.get("VX_SETUP_PAID_KEY") == "1"
    options = models.WHOLE["mind"]  # (setup chooses a subscription or a key; a subscription's model: starts_on)
    kept = store.read(runtime.LOGS / ".first-key").split() if first else []
    kept = [n for n in kept if n in {o.get("needs") for o in options}] or [""]
    wanted = kept[0]
    typed = kept[-1] if kept[-1] in catalog.KEY_NAMES and runtime.has_key(kept[-1], env) else ""  # (a key since deleted is none)
    chosen = typed if typed == wanted else ""
    pressed = _last_plan(wanted) if first else wanted  # (with a key named: a plan pressed after it was typed)
    if first and chosen and pressed == chosen:  # (typed after them: an older press counts no more, nor once the note is gone)
        for plan in {o["needs"] for o in options if o["where"] == "plan"}:
            for mark in _presses(plan):
                if mark.exists():
                    os.utime(mark, (0, 0))  # (its row still says it was connected here)
    if not chosen:
        wanted = pressed
    revision = _revision(path) if first else []
    block = store.block(profile)
    read = dict(block)
    keep_workers = False
    current, before, failed, automatic_backup = "", "", False, False  # (before: the key she talked on until this plan)
    statuses, tried = {}, set()  # (tried: the plans that did not answer in this setup)
    if store.assigned(profile, fields):
        return env.get("QUEEN") not in ("", "ollama")
    if set(fields).intersection(block):
        # A manual choice, even a new save of the same settings, is final.
        try:
            saved = json.loads(store.read(receipt)) if revision and not receipt.is_symlink() else None
        except (ValueError, OSError):
            saved = None
        verdict = store.read(answer).splitlines() if not answer.is_symlink() else []
        silent = verdict[1:2] == [profile] and verdict[0].partition(" ")[0] in ("refused", "failed", "silent")
        joins = {o["needs"]: o["env"]["QUEEN"] for o in options if o["where"] == "plan"}.get(wanted, block.get("QUEEN"))
        if (saved is None and first and (silent or wanted != TALKS_LAST and joins != block.get("QUEEN"))
                and (runtime.LOGS / ".first-run").is_file() and not (store.remembered().get("last") or {}).get("mind")):
            # Setup began in a release that kept no record once she had answered: its own choice is still open.
            saved = dict(profile=profile, file=revision, backup="QUEEN_FALLBACK" in block, workers=block.get("WORKERS_LISTED_ONLY") == "1")
        if not isinstance(saved, dict) or saved.get("profile") != profile or not _same_file(saved.get("file"), revision):
            return env.get("QUEEN") not in ("", "ollama")
        current = block.get("QUEEN", "")
        automatic_backup = saved.get("backup") is True
        keep_workers = chat_only and saved.get("workers") is True
        if not chat_only and saved.get("workers") is True:
            for field in WORKER_LIST:
                block.pop(field, None)
        result = verdict[0].partition(" ")[0] if verdict[1:2] == [profile] and not _same_file(saved.get("answer"), _revision(answer)) else ""
        if result == "answered" and chosen and current in models.MINDS:
            if pressed == chosen:
                return True  # A key added beside a working subscription never moves chat to paid calls.
            wanted, chosen = pressed, ""
        whose = verdict[3] if len(verdict) > 3 else current  # (her chat may have moved since that start chose: chat_follows)
        failed = result in ("refused", "failed", "silent") and whose == current
        tried = {*(saved.get("tried") or []), *([whose] if result in ("refused", "failed", "silent") else [])}
        before = saved.get("key") or ""
        if failed and before:
            if paid_retry and not chosen and runtime.has_key(before, env):
                wanted, chosen, pressed = before, before, ""
            elif not paid_retry and chosen == before:
                # A press that found an existing plan can leave the old key first in the note.
                wanted, chosen = pressed, ""
    # Native approval may open or finish while a plan is being checked.
    with runtime.locked("setup-approval", wait=False) as approval:
        held = approval is None
        observed = os.fstat(approval.fileno()).st_mtime_ns if approval else None

    # ChatGPT, where only its row "For longer jobs" was pressed (the window dates that press 0): behind a plan found here.
    marks = [mark[-1] for mark in map(_revision, _presses("chatgpt_mind")) if mark]
    aside = "chatgpt_mind" if marks and not any(marks) else None

    def order(option):
        # After a failed first answer try another approved plan before the same one. Never move to a paid key.
        mind, name = option["env"].get("QUEEN"), option.get("needs")
        same = mind == current
        return (option["where"] != "plan", failed and same, mind in tried and name != wanted, name == TALKS_LAST,
                name != wanted, bool(current) and not same, name == aside)

    # The one key setup may take: chosen, or typed here and pressed again, else the one it took before any choice.
    took = next((o["needs"] for o in options if o["where"] == "key" and o["env"].get("QUEEN") == current
                 and runtime.has_key(o["needs"], env)), "") if current else ""
    if first and took and not (chosen or failed):  # (she talks on it: it stays until a plan pressed can. One only found moves nothing)
        wanted, chosen, pressed = took, took, pressed or _last_plan(took)
    only = chosen or (paid_retry and typed) or (took if wanted in ("", took) else "")
    hers = next((o for o in options if o["where"] == "plan" and o["env"].get("QUEEN") == current), None) if current else None
    for option in sorted(options, key=order):
        if option["where"] != "plan" and (held or (not only and not paid_retry and (current or wanted))):
            return False  # A temporary plan problem must not trigger setup with a metered key.
        if plans is not None and (option["where"] != "plan" or option["needs"] not in plans):
            continue
        if option["where"] == "mac":
            continue
        name = option.get("needs", "")
        if option["where"] == "key" and only and name != only:
            continue
        if name in catalog.OWN_SIGN_INS:
            if name in env.get("KEYS_OFF", "").split() or runtime.own_is_off(name):
                continue
            status = statuses[name] = _setup_sign_in(name, env, option, native_row=True)  # (as the window's own row)
            # Between subscriptions the next can answer for a completed choice. A paid key has no such fallback.
            completed = (plans is not None and hers is not None and not failed and kept[0] == pressed == name == "chatgpt_mind"
                         and status.get("state") != "off" and any(marks))
            if not completed and status.get("on") and status.get("checking") and (not only or name == pressed):
                status = statuses[name] = runtime.own_sign_in(name, patient=True)
            # Keep automatic fallback to a paid key on hold while a plan tool could still arrive.
            if completed:
                if current == option["env"]["QUEEN"]:
                    return True
            elif status.get("pending") or status.get("setup"):
                held = True
                continue
            elif status.get("checking") or status.get("_preparing_tool") or status.get("state") == "unavailable":
                held = held or not only
                continue
            elif chosen and (name != pressed or not status.get("on")):
                continue
            elif not status.get("on"):
                if first and not paid_retry and _ended_chat(status):
                    held = True
                continue
            elif setup_plan_issue(status, option) or (not status.get("_found") and not runtime.own_signed_in(name)):
                held = held or not chosen
                continue
        elif option["where"] == "plan":
            if name in env.get("KEYS_OFF", "").split() or PLAN_HARNESS.get(name) in turned_off():
                continue
            completed = plans == {name} and hers is not None and not failed and kept[0] == pressed == name
            signed = completed or runtime.signed_in(name, setup=True)
            if signed and not completed and not only and runtime.sign_in_unavailable(name):  # (the same)
                signed = runtime.signed_in(name, setup=True, patient=True)
            if plans is None and not held and not signed and not runtime.signing_in(name) and not runtime.sign_in_unavailable(name):
                # A cached negative can predate the end of browser approval. Keep known plans through slow checks.
                runtime.recheck(name)
                signed = runtime.signed_in(name, setup=True)
            if not completed and not only and runtime.sign_in_unavailable(name) or (not signed and runtime.signing_in(name)):
                held = True
                continue
            if chosen and name != pressed or not signed:
                continue
        elif needs("mind", option, env):
            continue
        if plans is not None and hers and not failed and option is not hers and name != wanted and not _chat_over(hers, env, statuses):
            return True
        if profile == "hybrid":
            block.setdefault("WORKERS_OPTIONAL", "1")
        key = option["where"] == "key"
        workers, slow = {}, []
        if not chat_only and option["where"] == "plan" and (first or ((runtime.LOGS / ".first-run").is_file()
                                                    and not (runtime.LOGS / ".first-ready").exists())):
            workers, slow = _first_workers(env, statuses, block, current if failed else "", option["env"]["QUEEN"])
        own = status if option["where"] == "plan" and name in catalog.OWN_SIGN_INS else {}
        if not chat_only and option["where"] == "plan":
            hear_first([*([] if named_by(own) else [option["env"]["QUEEN"]]), *filter(None, [
                workers.get("WORKER_PROFILE"), *workers.get("WORKER_FALLBACK", "").split(",")])])
        # A list that arrives during the save did not choose this model. Leave it for the next look.
        answered = models.starts("mind", option)
        picked = lines("mind", {"id": starts_on(option, own.get("models"), named_by(own))["id"]})
        if env.get("SMALL_MAC_TIER") and picked.get("QUEEN_FALLBACK") == "local":
            picked["QUEEN_FALLBACK"] = ""  # A small Mac cannot run the full local backup.
        with runtime.locked("setup-approval", wait=False) if key else nullcontext() as approval:
            if key and (approval is None or os.fstat(approval.fileno()).st_mtime_ns != observed):
                return False
            # (a tap in her window or a switch in setup's may be saved at this very moment: without it the connected account
            # would be passed over)
            with runtime.locked("settings-save", wait=20) if first else nullcontext() as editing:
                if first and editing is not None and _revision(path) != revision:  # (a voice pressed in setup's window meanwhile is no choice of chat)
                    now = store.block(profile)
                    if {k: v for k, v in now.items() if k not in VOICE_LINES} == {k: v for k, v in read.items() if k not in VOICE_LINES}:
                        revision = _revision(path)
                        block = {k: v for k, v in block.items() if k not in VOICE_LINES} | {k: v for k, v in now.items() if k in VOICE_LINES}
                if first and (editing is None or _revision(path) != revision or store.assigned(profile, fields)):
                    return False
                # The user can turn off chat while discovery is in flight. Respect it before committing a choice.
                if first and key and not chosen and not paid_retry and (any(runtime.setup_off(n) for n in catalog.OWN_SIGN_INS)
                                                                        or PLAN_HARNESS["claude"] in turned_off()):
                    return False
                if first and option["where"] == "plan" and PLAN_HARNESS.get(name) in turned_off():
                    return False
                if name in catalog.OWN_SIGN_INS and (runtime.own_is_off(name) or not _keep_plan(status)):
                    return False
                if key and (paid_retry or name == before) or not key and (failed or wanted == TALKS_LAST) and wanted and name != wanted:
                    # (the note follows the plan taken, and the press on the one that failed is used up)
                    for mark in _presses(next((o["needs"] for o in options if failed and o["env"].get("QUEEN") == current), "")):
                        mark.unlink(missing_ok=True)
                    store.write(runtime.LOGS / ".first-key", name if key or not typed else f"{name}\n{typed}")
                if current and picked.get("QUEEN") == current:
                    return True
                if current:
                    for field in fields:
                        block.pop(field, None)
                if automatic_backup:
                    block.pop("QUEEN_FALLBACK", None)
                if "QUEEN_FALLBACK" in block or store.assigned(profile, ["QUEEN_FALLBACK"]):
                    picked.pop("QUEEN_FALLBACK", None)
                store.save_block(path, {**block, **picked, **workers})
                if workers and (slow or _worker_marks(store.remembered())["slow"]):
                    store.remember(lambda saved: saved.update(workers={"chosen": False, **(saved.get("workers") or {}), "slow": slow}))
                if answered:
                    decided([picked["QUEEN"]])
                if first:
                    note = dict(profile=profile, file=_revision(path), answer=_revision(answer), backup="QUEEN_FALLBACK" in picked)
                    if workers or keep_workers:
                        note["workers"] = True
                    if talked := "" if key else before if failed else took:
                        note["key"] = talked
                    if tried := tried - {picked["QUEEN"]}:  # (the one taken now is asked anew)
                        note["tried"] = sorted(tried)
                    store.write(receipt, json.dumps(note))
        return True
    return False


def choose_chat(env: dict, *, plans: set[str] | None = None, chat_only: bool = False) -> bool:
    """setup_mind, asked again where a switch, a press or another's choice came while it looked: a slow look would else put her
    on an AI that was switched off, or keep her from the one switched on again."""
    path = store.files(env["PROFILE"])[2]

    def said() -> tuple:
        rows = [mark for o in models.WHOLE["mind"] if o["where"] == "plan" for mark in _presses(o["needs"])]
        return [runtime.own_is_off(n) for n in catalog.OWN_SIGN_INS], turned_off(), [_revision(m) for m in (runtime.LOGS / ".first-key", *rows)]
    for _ in range(3):
        before, file = said(), _revision(path)
        done = setup_mind(env, plans=plans, chat_only=chat_only)
        if said() == before and (done or _revision(path) == file):
            break
    return done


FOLLOW_MOST = 60  # seconds


def chat_follows(only: str = "") -> str:
    """In the first setup, once a start has chosen: an account was connected, switched or signed out, and her chat goes to the AI
    it is for now while she runs (brain/live_mind.py), with no start. The window asks for it (main.swift chatFollows), also behind
    her first words for what was begun before Done: it keeps setup's note that long. A choice made in Settings ends it (_setup_note).
    The account her chat is on then, "" where setup has no say in it."""
    profile = runtime.profile_now()
    if not os.environ.get("VX_FROM_APP") or profile == "local" or not _setup_note(profile):
        return ""
    was = store.block(profile)
    env = {**os.environ, **store.values(profile, [*KEYS, "SMALL_MAC_TIER"]), "PROFILE": profile}
    choose_chat(env, chat_only=bool(only), plans={only} if only else {o["needs"] for o in models.WHOLE["mind"] if o["where"] == "plan"})
    now = store.block(profile)
    if any(now.get(line) != was.get(line) for line in WORKER_LIST):
        store.write(runtime.LOGS / ".workers-wait", f"{time.time()}\n")  # (as join_workers: her Workers' own start takes it on)
    return next((o["needs"] for o in models.WHOLE["mind"] if o["where"] == "plan" and o["env"].get("QUEEN") == now.get("QUEEN")), "")


def plan_found(env: dict) -> bool:
    """Whether a plan found on this Mac can carry her chat now."""
    return any(r["installed"] and r["signedIn"] and r["carriesMind"] and not r["checking"] and not r.get("unavailable")
               for r in setup_accounts(env, chat_only=True))


def setup_terminal(env: dict, selected: str | None, reader, terminal) -> str:
    """First start from source. Only vx opens a browser, once, for the plan the person picks."""
    if not env.get("SMALL_MAC_TIER"):
        return ""
    rows = [r for r in setup_accounts(env, chat_only=True) if r["installed"]]
    ready = {r["connect"] for r in rows if r["signedIn"] and not r["checking"] and not r.get("unavailable")}
    if selected is not None:
        # The previous connection can still work during approval of another account.
        confirmed = selected in ready and not any(r["connect"] == selected and r["signingIn"] for r in rows)
        return "ready" if confirmed and setup_mind(env, plans={selected}) else ""
    if setup_mind(env, plans=ready):
        return "ready"
    if any(r["signingIn"] for r in rows):
        print("Finish the sign-in already open in your browser.", file=terminal)
        return ""
    if ready or not rows or all(r["checking"] or r.get("unavailable") for r in rows):
        print("Viventium AI could not confirm a chat connection.", file=terminal)
        return ""

    print("Choose a chat plan to connect in your browser.", file=terminal)
    choices = {}
    for row in rows:
        if row["checking"]:
            print(f'  {row["product"]} is still checking.', file=terminal)
            continue
        if row.get("unavailable"):
            print(f'  {row["product"]} · {row["unavailable"]}', file=terminal)
            continue
        key = str(len(choices) + 1)
        choices[key] = row["connect"]
        print(f'  {key}. {row["product"]}', file=terminal)
        if row.get("privacy"):
            print(f'     {row["privacy"]}', file=terminal)
    print("Enter a number, or press Return to cancel. ", end="", file=terminal, flush=True)
    chosen = choices.get(reader.readline().strip())
    if not chosen:
        return ""
    # A connection can finish, start or be switched off while the question is on screen.
    if chosen in catalog.OWN_SIGN_INS:
        runtime.own_known(chosen)
    else:
        runtime.recheck(chosen)
    latest = setup_accounts(env, chat_only=True)
    current = next((r for r in latest if r["connect"] == chosen and r["installed"]), None)
    if not current or current["checking"] or current.get("unavailable") or any(r["signingIn"] for r in latest):
        return ""
    if current["signedIn"]:
        return "ready" if setup_mind(env, plans={chosen}) else ""
    return chosen


PLAN_WORDS = {"max": "Max", "pro": "Pro", "plus": "Plus", "team": "Team", "enterprise": "Enterprise",
              "business": "Business", "edu": "Edu", "free": "Free", "go": "Go"}


def plan_name(plan: str) -> str:
    """A subscription's plan in plain words ("max" -> "Max"); "" when there is none."""
    plan = plan.strip().lower() if isinstance(plan, str) else ""
    return PLAN_WORDS.get(plan) or re.sub(r"[_-]+", " ", plan).strip().capitalize()


# Where a person makes the key they paste (developers.openai.com/api/docs/quickstart): the page links there from the open field
KEY_PAGE = {"OPENAI_API_KEY": "https://platform.openai.com/api-keys"}

# OpenAI's monthly API credit comes with these plans (help.openai.com/en/articles/20001626): each by
# the name Codex reports (openai/codex 968b7400 codex-rs/tui/src/status/helpers.rs; its "business" is an Enterprise plan),
# with OpenAI's name for it and the page where OpenAI says to claim it, once. The person claims it there; nothing here does,
# and no program is told whether they have: the line stays.
API_CREDIT = {**dict.fromkeys(("prolite", "pro", "promax"), ("Pro", "https://chatgpt.com/settings/billing")),
              **dict.fromkeys(("team", "self_serve_business_prolite"),
                              ("Business", "https://platform.openai.com/settings/organization/billing/"))}


def api_credit(plans: list) -> dict:
    """The first of a person's ChatGPT plans that has the credit, as {"plan", "url"}; {} when none is known to."""
    return next(({"plan": API_CREDIT[plan][0], "url": API_CREDIT[plan][1]} for plan in plans if plan in API_CREDIT), {})


def same(plan: str, mine: list[dict], own_removed: bool = False) -> list[dict]:
    """Each account you added that is signed in as the same account as this Mac's own sign-in (unless you removed that
    from the page), or as one you added before it, says so ("same": whose): it is no backup, since one limit stops both.
    Sign in with another account for one. Asked only when one is signed in."""
    if not any(row["status"] == "ready" for row in mine):
        return mine
    runtime.side_by_side(lambda: runtime.signed_in_as(plan),  # (each asked at the same time; kept for the look)
                         *[lambda row=row: runtime.signed_in_as(plan, row["id"]) for row in mine if row["status"] == "ready"])
    seen = {who: "yours"} if not own_removed and (who := runtime.signed_in_as(plan)) else {}
    for row in mine:
        if row["status"] == "ready" and (who := runtime.signed_in_as(plan, row["id"])):
            if who in seen:
                row["same"] = seen[who]
            else:
                seen[who] = row["label"]
    return mine


def standing(last: dict | None, report: dict | None, now: float) -> str:
    """How an account was last found (core/accounts), as the page may still say it now. Needing a log-in, or refused,
    stands until an answer or a sign-in clears it there. At its limit: until the reset its provider gave, however near (her
    Workers pass it over longer: core/accounts rest_end), and as long as it rests (RESTS) where that gave none; or while a
    window its own jobs last reported is used up and not reset yet (settings/limits).
    Not answering: as long as a limit rests (nothing rests it; the next job that finds it so says it again). Older than
    that, it is not said: before, a limit found days before still read "Limited" later, since only an answer on that
    same route clears a finding. Only the page reads this; her routing reads core/accounts as before."""
    from core import accounts as found
    state = str((last or {}).get("state") or "")
    if state and (last.get("miss") or last.get("retry")):
        return state  # a timer permits a new attempt, only an answer ends the finding
    if state not in ("limited", "down"):
        return state
    seen, named = last.get("seen"), None if last.get("unnamed") else found._epoch(last.get("until"))
    if state == "limited" and named:
        if now < named:
            return state
    elif type(seen) in (int, float) and now - seen < found.RESTS["limited"]:
        return state
    if state == "limited" and any(w["used_percent"] >= 100 for w in limits.current(report or {}, now).get("windows", [])):
        return state
    return ""


_CHECKING: set[str] = set()  # (accounts whose status check this page started and that has not answered yet)
_CHECKING_LOCK = threading.Lock()


def _checking(account_id: str) -> bool:
    """An account you added that a run marked to sign in again: whether its own status check (xPerfect's, as after a
    sign-in) is still to answer. The page starts it when it is due (core/accounts RECHECK, one clock with her Workers'
    routes) and never waits for it: still signed in, the account is ready at the page's next look and its "sign in
    again" is cleared; signed out, it offers the sign-in as before."""
    with _CHECKING_LOCK:
        if account_id in _CHECKING:
            return True
        from core import accounts as found
        try:
            if not found.recheck_due(account_id):
                return False
        except (OSError, ValueError):
            return False
        _CHECKING.add(account_id)

    def check() -> None:
        try:
            began = time.time()
            if str(runtime.xperfect("GET", f"/v1/provider-accounts/{account_id}/setup").get("status")) == "ready":
                found.verified(account_id, began)  # (its own check, begun then, found it signed in)
        except (RuntimeError, OSError, ValueError) as e:
            runtime.logged("checking an added account's sign-in", f"{type(e).__name__}: {e}")
        finally:
            with _CHECKING_LOCK:
                _CHECKING.discard(account_id)

    threading.Thread(target=check, name="account-check", daemon=True).start()
    return True


def other(added: dict, harness: str, off: set, states: dict, reported: dict | None = None) -> dict:
    """An account you added, as the page shows it: while its sign-in runs, where to finish it; when that sign-in
    ended without finishing (closed, or xPerfect restarted under it), or its provider later signed it out, a way to
    sign in again. Never shown as signed in unless xPerfect says ready."""
    account_id = str(added.get("account_id") or "")
    row = {"id": account_id, "label": str(added.get("label") or "Another account"), "status": str(added.get("status") or ""),
           "use": f"{harness}@{account_id}" not in off,
           "state": standing(states.get(f"account:{account_id}"), (reported or {}).get(account_id), time.time())}
    if row["status"] == "connecting":  # (asked only then: with no sign-in running, its answer is a check of that home)
        try:
            setup = runtime.xperfect("GET", f"/v1/provider-accounts/{account_id}/setup")
        except RuntimeError:
            setup = {}
        if setup.get("status") == "connecting":
            row["setup"] = {"url": str(setup.get("setup_url") or ""), "code": str(setup.get("setup_code") or ""),
                            "input": bool(setup.get("input_required"))}
        elif setup.get("status"):  # (it ended, signed in or not: "complete" says only that it ended)
            row["status"] = str(setup["status"])
    if (added.get("status") == "action_required" and added.get("auth_method", "subscription") == "subscription"
            and _checking(account_id)):
        row["checking"] = True  # (its check has not answered: no sign-in offered until it has)
    elif row["status"] not in ("ready", "connecting"):
        row["setup"] = {"url": "", "code": "", "input": False, "again": True}
    if row["status"] == "ready" and (email := runtime.email_of(PLAN_OF_HARNESS.get(harness, ""), account_id)):
        row["email"] = email  # (the page names it by its address; its label stays "Claude 2" in every record)
    if row["status"] == "ready" and added.get("auth_method", "subscription") == "subscription":
        # (how much is left: what its own Worker jobs last reported, with its time; never asked)
        found = (reported or {}).get(str(added.get("account_id") or "")) or {}
        line = limits.reported_line(found, time.time())
        row.update({**({"plan_name": named} if (named := plan_name(found.get("plan") or "")) else {}),
                    **({"line": line} if line != limits.NOT_KNOWN else {})})  # (nothing until a job has reported it)
    return row


def account_of(needs: str, tried: frozenset[str] = frozenset()) -> str:
    """The account a mind choice is asked on, as core/accounts names it: for Claude, the sign-in of theirs it goes on with
    (brain/fastmind.next_route)."""
    if needs != "claude":
        return needs
    from core import helpers
    which = helpers.first_sign_in(tried)[0]
    return f"claude-code@{which}" if which else "claude-code"


def next_minds(env: dict, resting: bool = True) -> list[str]:
    """Your other subscriptions that answer when the chosen one cannot, in order, as the page names them: signed in and on
    (brain/queen._next_subscriptions). resting False: without those last found unable to answer."""
    from core import accounts
    states = {} if resting else accounts.states()
    return [_answers_as(o) for o in minds.next_minds(env) if not needs("mind", o, env)
            and not accounts.refusal_for_routing(account_of(o["needs"]), states)]


def _answers_as(option: dict) -> str:
    """The name of the model that answers for this row of chat: its own, or the one ChatGPT puts first where it took it back."""
    instead = runtime.chatgpt_instead(models.exact("mind", option)) if option.get("needs") == "chatgpt_mind" else {}
    return next((o["model"] for o in PARTS["mind"]["options"] if instead and o["where"] == "plan" and o["needs"] == option["needs"]
                 and models.exact("mind", o) == instead["id"]), option["model"])


def goes_on(option: dict | None, env: dict) -> bool:
    """Whether her chat goes on with another subscription of yours, signed in and on, while the one this mind runs on is not
    (in your order: brain/queen). Then nothing is asked for it, and it stays your choice for when it is back."""
    return bool(option) and option["where"] == "plan" and any(
        not needs("mind", o, env) for o in minds.next_minds({**env, "QUEEN": option["env"]["QUEEN"]}))


def backup(env: dict, now: dict) -> str:
    """What answers when her chosen mind cannot, in order, as the page names it ("" for nothing): your other
    subscriptions, then her declared backup."""
    last = own_backup(env, now)
    names = [*next_minds(env), *([last] if last and last != "No backup available" else [])]
    return ", then ".join(names) or last


def backup_answering(env: dict, now: dict) -> str:
    """The first of them that can answer now."""
    last = own_backup(env, now)
    return next(iter(next_minds(env, resting=False)), last)


def own_backup(env: dict, now: dict) -> str:
    """The mind's declared backup ("" for none): this Mac's model, for an online mind."""
    if place("mind", now["mind"]) != "cloud":
        return ""
    if env.get("QUEEN") == "chatgpt_plan" and env.get("SMALL_MAC_TIER") and not (
            env.get("QUEEN_FALLBACK") == "openai" and runtime.has_key("OPENAI_API_KEY", env)):
        return "No backup available"
    if env.get("QUEEN_FALLBACK") == "openai":
        if now["mind"].get("id") == "openai-sol":
            return ""
        return "OpenAI" if runtime.has_key("OPENAI_API_KEY", env) else "OpenAI (key needed)"
    if env.get("QUEEN_FALLBACK") != "local":
        return ""
    if env.get("SMALL_MAC_TIER") and (model := install.MODELS.get(env.get("MEMORY_MODEL"))):
        return f"{model['name']} on this Mac"
    local = next((o for o in PARTS["mind"]["options"] if o["where"] == "mac"), None)
    name = f"{local['model']} on this Mac" if local and local.get("model") else "This Mac's model"
    return name + (" (not downloaded yet)" if install.coming(env.get("MEMORY_MODEL") or "qwen3.6:latest") else "")


def backup_now(env: dict, now: dict) -> str:
    """Whether the backup is answering for her online mind right now, and why: "key" when this Mac has no key for it to
    use (missing, or turned off: it is not built at all, and on Hybrid it runs as Local runs it, vx stand_in), else how
    its key was last found (core/accounts: "limited", "sign_in", "down"; LiveKit set it aside and brain/queen recorded
    it), "" while the mind itself answers."""
    option = catalog.option("mind", now["mind"].get("id", ""))
    need = str((option or {}).get("needs", ""))
    if not backup(env, now) or not option or not (need.endswith("_API_KEY") or need == "claude" or need in catalog.OWN_SIGN_INS):
        return ""
    if env.get("QUEEN_FALLBACK") == "openai" and not runtime.has_key("OPENAI_API_KEY", env):
        return ""
    if needs("mind", option, env):  # (no key, or no sign-in of Light's, to use: its backup answers alone)
        return "key" if need.endswith("_API_KEY") else "sign_in"
    if need == "chatgpt_mind" and (chat := runtime.chatgpt_status()).get("on"):
        return {"connected": "limited" if chat.get("used_up") else "", "unavailable": "down"}.get(chat["state"], chat["state"])
    from core import accounts
    states = accounts.states()
    last = states.get(accounts.route(account_of(need)))
    # The next attempt may start on the first sign-in again, even when another just answered.
    reply = states.get("mind_last") or {}
    if (last and need == "claude" and reply.get("provider") == "Claude" and reply.get("profile") == env.get("PROFILE")
            and (reply.get("seen") or 0) > (last.get("seen") or 0)):
        return ""
    return standing(last, None, time.time()) if not need.endswith("_API_KEY") else str((last or {}).get("state", ""))


def backup_attempt(env: dict, now: dict) -> dict:
    """Which choice backup_now is about, and when its account was last found so: the page says it only for that choice,
    in its own words (before: right after a subscription was chosen, the line still carried the key's 'refused'
    and worded it as the subscription's, though nothing had asked the subscription yet)."""
    if not backup_now(env, now):
        return {"backup_of": ""}
    option = catalog.option("mind", now["mind"].get("id", "")) or {}
    from core import accounts
    seen = accounts.states().get(accounts.route(account_of(str(option.get("needs", "")))), {}).get("seen")
    return {"backup_of": option.get("id", ""), **({"backup_seen": seen} if isinstance(seen, (int, float)) else {})}


def paused(env: dict, now: dict) -> bool:
    """Whether her replies pause: her mind runs on a sign-in of Light's own (your Grok subscription) that is turned off or
    missing, with no backup declared to answer meanwhile. Your choice holds; the page says so, plainly."""
    option = catalog.option("mind", now["mind"].get("id", "")) or {}
    ready = bool(backup(env, now))
    if env.get("QUEEN_FALLBACK") == "openai":
        ready = ready and runtime.has_key("OPENAI_API_KEY", env)
    return option.get("needs") in catalog.OWN_SIGN_INS and bool(needs("mind", option, env)) and not ready


def last_way(way: str, hands: list[str], added: list[dict]) -> str:
    """Why this way of her Workers cannot go, off or away: it is the only one on, of the Workers you chose (each on this
    Mac's sign-in or an account you added; one on this Mac's own model is always there). "" when it can. The one rule: a
    change is refused by it, and the page is told by it before it offers anything."""
    ways = set()
    for worker in hands:
        option = catalog.option("hands", worker)
        if option is None or option["where"] == "mac":
            return ""
        harness = option["harness"]
        ways |= {harness, *(f"{harness}@{a['account_id']}" for a in added
                            if PLAN_HARNESS.get(str(a.get("provider"))) == harness and str(a.get("status")) == "ready")}
    return "Keep at least one way for your Workers to run." if ways - set(turned_off()) == {way} else ""


def account(want: dict, env: dict, chosen: dict) -> str | dict:
    """One account turned off or on. A key: not loaded into anything (KEYS_OFF, this Mac's line). A subscription
    on this Mac, or an account you added: her Workers stop running on it (accounts_off, read by each job), and
    the next account of that provider, or the next Worker you chose, does the work; the manager moves when its
    own sign-in is turned off. Returns why not, or what to apply."""
    entry = next((a for a in catalog.ACCOUNTS if a["id"] == want.get("id")), None)
    if entry is None or want.get("line") not in ("plan", "key", "account", "mind") or (want["line"] == "mind" and not entry.get("mind")):
        return "That account does not exist."
    use = bool(want.get("use"))
    if want["line"] in ("key", "mind"):  # (her mind's own sign-in is turned off as a key is: nothing signed out)
        name = entry["key"] if want["line"] == "key" else entry["mind"]
        off = [k for k in env.get("KEYS_OFF", "").split() if k != name] + ([] if use else [name])
        return {"keys_off": " ".join(off)}
    harness = PLAN_HARNESS.get(entry.get("plan", ""))
    if harness is None:
        return "That account has no subscription."
    added = [a for a in connected() if a.get("provider") == PLAN_PROVIDER[entry["plan"]] and str(a.get("status")) == "ready"]
    if want["line"] == "account" and not any(str(a.get("account_id")) == str(want.get("account")) for a in connected()):
        return "That account does not exist."
    token = harness if want["line"] == "plan" else f"{harness}@{want['account']}"
    if not use and (why := last_way(token, chosen["hands"]["use"], connected())):
        return why
    off = [t for t in turned_off() if t != token] + ([] if use else [token])
    out = {"accounts_off": off}
    manager = catalog.option("manager", chosen["manager"]["id"])
    if want["line"] == "plan" and not use and manager and manager.get("harness") == harness:
        left = [w for w in chosen["hands"]["use"] if (o := catalog.option("hands", w)) and o["where"] != "mac" and o["harness"] not in off]
        if left:  # (the manager ran on this Mac's sign-in of it: the first Worker whose own sign-in is on manages)
            out["manager"] = {"id": left[0]}
    del added
    return out


def add_account(want: dict) -> str:
    """Another account of a provider for her Workers: xPerfect makes its own home for it and starts that
    provider's own sign-in (it opens in your browser, or gives a code). Returns why not, or ""."""
    entry = next((a for a in catalog.ACCOUNTS if a["id"] == want.get("id")), None)
    if entry is None or entry.get("plan") not in PLAN_PROVIDER:
        return "That provider has no subscription to add."
    provider = PLAN_PROVIDER[entry["plan"]]
    with runtime.locked("add-account"):  # (one add at a time: a second click while one is made waits, then sees it)
        accounts = [a for a in connected() if a.get("provider") == provider]
        if any(a.get("status") == "connecting" for a in accounts):  # (one of them is still signing in: finish that first)
            return (f"Another {entry['product']} account is still signing in. Finish it in your browser, or it ends by "
                    "itself in a few minutes.")
        try:
            made = runtime.xperfect("POST", "/v1/provider-accounts", {"provider": provider, "label": f"{entry['product']} {len(accounts) + 2}",
                                                                      "auth_method": "subscription", "platform_support": "supported"})
            runtime.bound_sign_in(str(made["account_id"]))  # (before it is asked for: one that begins although its answer is late ends too)
            runtime.xperfect("POST", f"/v1/provider-accounts/{made['account_id']}/setup")
        except (RuntimeError, KeyError) as e:  # (xPerfect's own words go to her settings log, never to the page)
            runtime.logged(f"adding a {provider} account", f"{type(e).__name__}: {e}")
            return f"Another {entry['product']} account could not be added. Try again in a moment."
    recheck(want)
    return ""


def sign_in_again(want: dict) -> str:
    """An account you added whose sign-in ended without finishing, or that its provider signed out: its own sign-in
    again, in its own home (it opens in your browser, or gives a code). Returns why not, or ""."""
    account_id = str(want.get("account") or "")
    account = next((a for a in connected() if str(a.get("account_id")) == account_id), None)
    if account is None:
        return "That account does not exist."
    try:
        runtime.xperfect("POST", f"/v1/provider-accounts/{account_id}/setup")
    except RuntimeError as e:
        runtime.logged("signing an added account in again", f"{type(e).__name__}: {e}")
        return "Its sign-in could not start, so nothing changed. Try again in a moment."
    runtime.bound_sign_in(account_id)
    from core import accounts
    accounts.up(f"account:{account_id}")  # (signed in again: tried among the first again; found out again, it rests)
    accounts.program_again(PLAN_HARNESS.get(str(account.get("provider") or ""), ""))
    recheck(want)
    return ""


def remove_account(want: dict, hands: list[str] = ()) -> str:
    """An account you added, removed from xPerfect (its own home and sign-in only; nothing of this Mac's), unless it is the
    last way of the Workers you chose (hands). Returns why not, or ""."""
    account_id, added = str(want.get("account") or ""), connected()
    account = next((a for a in added if str(a.get("account_id")) == account_id), None)
    if account is None:
        return "That account does not exist."
    address = f"{PLAN_HARNESS.get(str(account.get('provider')), '')}@{account_id}"
    if why := last_way(address, hands, added):
        return why
    from core import accounts
    try:
        with runtime.locked("connected-accounts"):
            # A refresh cannot put the old list back between this write and disconnect.
            accounts.forget_added(account_id)
            try:
                runtime.xperfect("POST", f"/v1/provider-accounts/{account_id}/setup/cancel")
            except RuntimeError:
                pass  # (no sign-in running)
            try:
                runtime.xperfect("POST", f"/v1/provider-accounts/{account_id}/disconnect")
            except RuntimeError:
                pass  # (already disconnected)
            runtime.xperfect("DELETE", f"/v1/provider-accounts/{account_id}")
    except OSError:
        return "The saved account list could not be changed. Try again in a moment."
    except RuntimeError as e:
        runtime.logged("removing an added account", f"{type(e).__name__}: {e}")
        return "That account could not be removed, so it is still there. Try again in a moment."
    def forget(s: dict) -> None:
        s["accounts_removed"] = [*removed(), address]  # a running process can still have this address cached
        s["accounts_off"] = [t for t in turned_off() if not t.endswith(f"@{account_id}")]
        s["accounts_order"] = [t for t in kept_order() if not t.endswith(f"@{account_id}")]
    store.remember(forget)
    recheck(want)
    return ""


def kept_order() -> list[str]:
    """His order of the sign-ins, as routes ("claude-code@<id>", "claude-code", ...), as he last left it on the page."""
    kept = store.remembered().get("accounts_order") or []
    return [str(t) for t in kept] if isinstance(kept, list) else []


def order_accounts(want: dict) -> str:
    """A subscription's sign-ins in the order he put them in (dragged, or moved with the keys): "" this Mac's own, else an
    added account's id; the top one is used first, by her Workers, her helpers and her chat mind. Kept at once in her
    settings. Returns why not, or ""."""
    entry = next((a for a in catalog.ACCOUNTS if a["id"] == want.get("id")), None)
    if entry is None or entry.get("plan") not in PLAN_HARNESS:
        return "That provider has no subscription."
    harness = PLAN_HARNESS[entry["plan"]]
    ids = [str(i) for i in want.get("order") or []]
    known = {""} | {str(a.get("account_id")) for a in connected() if a.get("provider") == PLAN_PROVIDER[entry["plan"]]}
    if len(set(ids)) != len(ids) or not set(ids) <= known:
        return "Those accounts have changed. Try again."
    mine = [harness if not i else f"{harness}@{i}" for i in ids]
    store.remember(lambda s: s.__setitem__(
        "accounts_order", [t for t in kept_order() if t.partition("@")[0] != harness] + mine))
    return ""


def recheck(want: dict) -> None:
    """An account of a provider changed here (added, removed, signed in again, turned off or on): its subscription's
    check runs again at this answer's look, never waiting out what was last found of it (runtime.recheck)."""
    entry = next((a for a in catalog.ACCOUNTS if a["id"] == want.get("id")), None)
    if entry and entry.get("plan"):
        runtime.recheck(entry["plan"])


# -- Calling from your phone on the same Wi-Fi (call/phone.py; who may: call/ui/app/api/token) --

def phone(env: dict) -> dict:
    """Whether calling from the phone is on (this Mac's VX_LAN_ORIGIN, unless VX_PHONE=off says otherwise), where the
    phone opens it, whether this Mac is on a network a phone could reach it on now, and on the one it was turned on in,
    and the fingerprint of the certificate the phone trusts (to check on the phone, once)."""
    on = runtime.phone_on(env)
    where = runtime.phone_address()
    moved = on and env.get("VX_LAN_ORIGIN") != where["page"]  # (this Mac was renamed since: turn it on again)
    far = away(env) if on else {"on": False}
    home = (env.get("VX_LAN_ORIGIN") if on else where["page"]) + "/pair"
    # (calling from away ready: the phone uses its tailnet address everywhere; the one on this Wi-Fi is the home backup)
    return {"on": on, "page": far["page"] if far.get("step") == "ready" else home, "home": home, "network": bool(where["ip"]),
            "moved": moved, "elsewhere": on and bool(where["ip"]) and where.get("network", "") != env.get("VX_LAN_NETWORK", ""),
            "fingerprint": runtime.phone_fingerprint() if on else "",
            "renewed": on and runtime.phone_renewed(),  # (a paired phone trusts the old root: it needs the new one)
            "away": far}


# The one step left before calling from away works, as Tailscale on this Mac says it is (call/tailnet.py status): each
# is done when Tailscale says so, never when someone says it is.
STEPS = {"missing": "app", "off": "open", "signed_out": "sign_in", "stopped": "connect", "starting": "wait"}


def away(env: dict) -> dict:
    """Calling from away, through Tailscale (its own switch, under calling from the phone): off, or on with the one step
    left (get Tailscale, open it and allow its VPN, sign in, turn it on, MagicDNS, the phone joins with the same account,
    ready) and, once this Mac has its tailnet name, the address the phone opens (it pairs there once). Tailscale is not
    asked while it is off."""
    from call import tailnet  # (here, not at the top: see _TAILNET_HERE)
    if not tailnet.on():
        return {"on": False}
    me = runtime.tailnet_now()
    # (ready only once the doors opened under this name and LiveKit offers the tailnet address: vx's keeper starts it
    # again with it, never during a call; until then a call from away would have no sound, so it says "opening")
    step = STEPS.get(me.state) or ("magicdns" if not me.name else "opening" if not runtime.away_open(me)
                                   else "phone" if not me.phone else "ready")
    try:
        port = urlparse(env.get("VX_LAN_ORIGIN", "")).port or 3443
    except ValueError:
        port = 3443
    host = me.name if port == 443 else f"{me.name}:{port}"
    return {"on": True, "step": step, "page": f"https://{host}/pair" if step in ("phone", "ready") else ""}


def phone_lines(mine: dict, on: dict | None, plain: dict) -> dict:
    """This Mac's own lines for calling from the phone: on, its address, doors and network; off, none of the page's, and
    VX_PHONE=off when a line of your own would still turn it on (vx then sets the phone's lines empty, whatever any
    file says)."""
    for key in PHONE_KEYS:
        mine.pop(key, None)
    if on:
        mine.update(on)
    elif plain.get("VX_LAN_ORIGIN") or plain.get("VX_LAN_LIVEKIT_URL"):
        mine["VX_PHONE"] = "off"
    return mine


def phone_off(always: bool = False) -> bool:
    """Calling from the phone off in this Mac's own lines, its doors closed, at once and with no restart (Off on the page,
    whatever comes after it; or ./vx restore, whose phone was paired on another Mac or before and whose pairing never
    travels). True when it was on."""
    was = phone(store.values(runtime.profile_now(), KEYS))["on"]
    if not was and not always:
        return False
    machine = store.files("local")[1]
    head = store.split(store.read(machine))[0]
    plain = {p["id"]: store.values(p["id"], KEYS, blocks=False) for p in profiles(runtime.profile_now())}
    hand = {k: v for values in plain.values() for k, v in values.items() if k in PHONE_KEYS and v}
    from call import tailnet  # (here, not at the top: see _TAILNET_HERE)
    tailnet.turn(False)  # (calling from away goes with it: it lives under calling from the phone)
    runtime.doors_off()  # (first: nothing after this can leave a door open)
    store.write(machine, store.join(head, phone_lines(dict(store.machine_block()), None, hand)))
    return was


def move_phone(env: dict) -> dict | None:
    """Calling from the phone, on, moved to the network this Mac is on now (his press on the Phone tile: Use this
    Wi-Fi): this Mac's line written and the network kept for the doors running now, which open on it within a second
    by themselves (call/phone.py Doors), with no restart: a call, Telegram and the doorbell go on. None when more than
    the network would change (this Mac renamed since: the doors' address is new, so they start again with her)."""
    from call import phone as doors  # (only here; call/phone.py imports nothing of the settings)
    where = runtime.phone_address()
    if not where["ip"] or not where.get("network"):
        return no("This Mac is not on a network your phone could reach it on right now.")
    if env.get("VX_LAN_ORIGIN") != where["page"] or env.get("VX_LAN_LIVEKIT_URL") != where["call"]:
        return None
    store.save_block(store.files("local")[1], {**store.machine_block(), "VX_LAN_NETWORK": where["network"]})
    doors.keep_network(where["network"])
    return {"ok": True, "state": show()}


# -- show --

def profiles(active: str) -> list[dict]:
    small = [p for p in catalog.SMALL_PROFILES if p["id"] == active and store.files(active)[0].exists()]
    return [{**p, "resources": asdict(resources.requirements(p["id"]))}
            for p in (small or [p for p in catalog.PROFILES if store.files(p["id"])[0].exists()])]


def available_option(part: str, option: dict, env: dict) -> bool:
    if part == "mind" and option.get("needs") == "chatgpt_mind" and not runtime.OFFLINE:
        model, status = option["env"]["QUEEN_MODEL"], runtime.chatgpt_status()
        named = status.get("models")
        # (signed out it names no models, and a new sign-in's list comes a moment behind it: the rows that stood and asked for
        # the login, as every other company's do, stand until then too)
        return (not status["on"] or named is None and (models.reviewed(part, option) or not option.get("more"))
                or model in (named or ()) or bool(runtime.chatgpt_instead(model)))
    if not env.get("SMALL_MAC_TIER"):
        return True
    if option.get("local_model"):
        return False
    if env["SMALL_MAC_TIER"] != "24" and option["id"] == "chatterbox":
        return False
    return True


# Models nobody is offered until they ask for them, by a word of their name. A saved `models_left_out` takes its place, an
# empty one too.
LEFT_OUT = ["haiku", "sonnet"]


def is_left_out(part: str, option: dict, words: list) -> bool:
    """Whether a word you left out names this model: its program's own short name for it, or one whole part of the model's
    id between its dashes (an earlier model is listed by its id alone). Never the first part, which says whose model it is."""
    return bool({option.get("alias"), *models.exact(part, option).lower().split("-")[1:]} & set(words))


def shown(part: str, option: dict, env: dict, chosen: list, left_out: list) -> bool:
    """Whether the page has this row. What you chose always stands there. A model its program hides, has replaced or no
    longer names, or of a line you left out, does not; one the program does not put first shows once it can be used. A
    Worker program's own row is always sent (`unlisted` keeps it off the list): it stands for the program in its cards."""
    if option["id"] in chosen:
        return True
    if not available_option(part, option, env):
        return False
    if models.reviewed(part, option):
        return part == "hands" or not option.get("unlisted")
    return not (option.get("unlisted") or is_left_out(part, option, left_out) or option.get("more") and needs(part, option, env))


def voice_available(env: dict) -> bool:
    return env.get("STT") != "off"


def show() -> dict:
    """What the page shows, in one look (runtime.look): the slow questions (the Keychain, each sign-in, the phone's
    network, vx's lines) asked once each, side by side, then the page put together from their answers."""
    with runtime.look():
        page = _show()
    offered.refresh_soon()  # (the list as it is now is on the page; a newer one is asked for behind it, and the page follows)
    if new := may_join(page):
        runtime.join_soon(new)
    connected = {o["account"] for o in page["parts"]["talk"]["options"] if "voices" in o and o.get("account") and not o["needs"]}
    if openrouter.ID in connected:  # (Grok's voices too, from whoever is connected for them)
        openrouter.refresh_soon()
    if connected - {openrouter.ID}:
        grok_voices.refresh_soon()
    return page


def _show() -> dict:
    from core import accounts as found

    applying = runtime.applying()
    profile = applying.get("profile") or runtime.profile_now()  # (a saved change she has not restarted into yet)
    places = profiles(profile)
    env = store.values(profile, KEYS)
    hers = character(env)  # (first: it sets FEELINGS in this process's environment, before any thread starts a program)
    with ThreadPoolExecutor(max_workers=24) as pool:  # (each thread mostly waits on a program it started)
        plain = [pool.submit(store.values, p["id"], KEYS, blocks=False) for p in places]
        later = {name: pool.submit(question) for name, question in (
            ("phone", lambda: phone(env)), ("system", runtime.system), ("accounts", lambda: accounts({**env, "PROFILE": profile})),
            ("usage", runtime.reported_limits), ("telegram", lambda: runtime.telegram(env)))}
        for question in ([lambda k=k: runtime.key_kept(k, env) for k in catalog.KEY_NAMES]
                         + [lambda n=n: runtime.signed_in(n) for n in catalog.SIGN_INS]
                         + [lambda n=n: runtime.own_signed_in(n) for n in catalog.OWN_SIGN_INS]):
            pool.submit(question)  # (asked now; each answer is kept for the look, and used below where it is needed)
        defaults = {p["id"]: choices(values.result()) for p, values in zip(places, plain)}
        return _page(profile, places, env, defaults, choices(env), models.renamed(store.remembered()), hers, later, applying)


def _page(profile, places, env, defaults, now, saved, hers, later, applying) -> dict:
    """The page from one look's answers (later: the parts still being asked, each taken where it is shown)."""
    from core import accounts as found

    current = {**env, "PROFILE": profile}
    from core import facts
    try:
        facts.settings(later["accounts"].result(), env, saved, now, later["usage"].result())
    except Exception:  # noqa: BLE001 (a broken observation must not stop Settings)
        pass
    left_out = LEFT_OUT if saved.get("models_left_out") is None else saved["models_left_out"]  # (is_left_out)
    return {
        "profile": profile,
        "profiles": places,
        "mix": any(place(part, now[part]) != place(part, defaults[profile][part]) for part in PARTS),
        "choices": now,
        "parts": {part: {"name": spec["name"], "region": spec["region"], "many": spec.get("many", False),
                         # (the manager's empty group is left out: a way that is not there yet is no choice)
                         "absent": {} if part == "manager" else spec.get("absent", {}),
                         # (Workers on this Mac beside online ones: the manager you choose manages the online work)
                         "hint": catalog.MANAGER_BESIDE if part == "manager" and place("hands", now["hands"]) == "both" else spec["hint"],
                         "options": [describe(part, o, env) for o in models.in_order(part, spec["options"])
                                     if shown(part, o, env, now[part].get("use") or [now[part].get("id")], left_out)]}
                  for part, spec in PARTS.items()},
        "voice_available": voice_available(env),
        "ask": catalog.ASK, "accounts": later["accounts"].result(), "media": media(env, saved), "backup": backup(env, now),
        "backup_answers": backup_answering(env, now),
        "backup_now": backup_now(current, now), **backup_attempt(current, now), "paused": paused(env, now),
        "last_mind": found.last_mind(profile), "mind_chosen_at": saved.get("mind_chosen_at", 0),
        "where": catalog.WHERE, "speed": catalog.SPEED, "smart": catalog.SMART, "effort_names": catalog.EFFORT,
        "workers_note": saved.get("workers_note", ""),
        "call_mode": saved.get("call_mode", "talk"), "call_modes": catalog.CALL_MODES,
        "gif_replies": saved.get("gif_replies") is True,
        "palette": saved["palette"] if saved.get("palette") in PALETTES else "sand",
        "presence": presence(saved),
        # (the voice switch: a voice message gets a voice reply unless it is off; read by chat/telegram.py
        # at each voice note, so a change needs no restart)
        "channels": {"telegram": telegram(later["telegram"].result(), saved),
                     "web": runtime.web(), "phone": later["phone"].result()},
        "character": hers,
        "system": later["system"].result(),
        "usage_status": later["usage"].result()["status"],  # (no report is never shown as zero left)
        "files": files.listed(),
        "applying": applying,
        "installing": install.running(),
    }


def telegram(bot: dict, saved: dict) -> dict:
    """Telegram as the page shows it: her bot (runtime.telegram), the voice switch, and whether a chat of yours is paired."""
    return {**bot, "voice": saved.get("telegram_voice", True) is not False,
            "approvals": telegram_approvals.ready(bot["id"]) if bot["id"] else False,
            "paired": telegram_approvals.paired(bot["id"]) if bot["id"] else False}


def set_presence(shown) -> str:
    """Both choices ship with the page. No download, helper or restart."""
    if shown not in ("dots", "soulface"):
        return "That choice does not exist."
    store.remember(lambda s: s.__setitem__("presence", shown))
    return ""


def set_face(name) -> str:
    """Which face she has: one choice for the Mac and its phones. The page owns the list; "art" is the person's own picture
    (set_art) and there only while the Mac keeps one."""
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", name) or (
            name == "art" and not store.remembered().get("art")):
        return "That face does not exist."

    def change(saved: dict) -> None:
        if name == "art":
            saved["face_before"] = _beside(saved)
        saved["face"] = name
    store.remember(change)
    return ""


def _beside(saved: dict) -> str:
    """The face the person's own picture stands in for: it comes back when the picture is taken away."""
    return str(saved.get("face_before" if saved.get("face") == "art" else "face") or "")


def set_art(said) -> str:
    """The person's own picture (settings/art.py), one for the Mac and its phones, and her face from now on. "": taken away."""
    name = art.keep(said) if said != "" else ""
    if said != "" and not name:
        return "That picture could not be used. Try another image."

    def change(saved: dict) -> None:
        before = _beside(saved)
        if name:
            saved.update(art=name, face="art", face_before=before)
        elif saved.pop("art", "") and saved.get("face") == "art":
            saved["face"] = before or "brain"
    store.remember(change)
    art.only(name)
    return ""


def set_call_mode(mode, at=None) -> str:
    """Talk, Quiet or Listen: the next call's, and the open conversation's at once (core/live.py). at: when it was
    chosen, from a page that saves its choice after the fact; one older than the last choice written is not kept (a page's
    save can arrive after a later choice from the menu bar's panel, and must not undo it). Unsaid, or later than now: now."""
    if mode not in [m["id"] for m in catalog.CALL_MODES]:
        return "That call mode does not exist."
    now = time.time()
    when = min(float(at), now) if isinstance(at, (int, float)) and not isinstance(at, bool) and at == at else now

    def keep(saved: dict) -> None:  # (with when it was chosen: chosen again while a call had switched itself, every open
        if float(saved.get("call_mode_at") or 0) <= when:  # call still follows; an older choice changes nothing)
            saved.update(call_mode=mode, call_mode_at=round(when, 3))
    store.remember(keep)
    return ""


def presence(saved: dict) -> dict:
    """Honour the saved switch, including an explicit choice of dots on an older Mac."""
    chosen = "dots" if saved.get("presence") == "dots" else "soulface"
    return {"chosen": chosen, "shown": chosen, "face": str(saved.get("face") or ""), "art": str(saved.get("art") or ""),
            "soulface": {"here": True, "can": True, "install": None, "entry": "builtin"}}


# -- The menu bar's panel (tools/menubar/main.swift, through ./vx settings menu) --

def stands_in(env: dict) -> bool:
    """Whether this profile lets an online part whose key is missing start on its declared backup (MISSING_KEY=backup:
    Hybrid; vx stand_in does the same when she starts)."""
    return env.get("MISSING_KEY") == "backup"


def stood_in(key: str, now: dict, env: dict) -> bool:
    """Whether a part of her chosen setup needs this key and its backup answers for it while it is missing."""
    if key == "grok_mind" and env.get("QUEEN") == "xai_plan" and env.get("QUEEN_FALLBACK") == "openai":
        return True
    if not stands_in(env):
        return False
    for part in ("talk", "mind"):
        option = catalog.option(part, now["choices"][part].get("id", "")) or {}
        if option.get("needs") == key and (option.get("backup") or (part == "mind" and env.get("QUEEN_FALLBACK") == "local")):
            return True
    return False


VOICE_KEYS = ("XAI_API_KEY", "OPENAI_API_KEY", "ASSEMBLYAI_API_KEY")  # (the keys she speaks or hears with, read at her start)


def mind_lacked(key: str, now: dict) -> bool:
    """Whether her chosen mind had to do without this key (or sign-in), as the page stood before: it answers only once she has
    restarted with it (runtime.applying)."""
    chosen = now["choices"]["mind"].get("id")
    return any(o["id"] == chosen and o["needs"] in (f"key:{key}", f"signin:{key}") for o in now["parts"]["mind"]["options"])


def speaks_with(key: str, env: dict, parts: tuple = ("listen", "talk")) -> bool:
    """Whether she speaks or hears with this key, as the profile stands now (an automatic voice takes a key as it comes)."""
    env = store.values(env.get("PROFILE") or runtime.profile_now(), KEYS)
    return any((catalog.option(part, read_choice(part, env)["id"]) or {}).get("needs") == key for part in parts)


def chat_on(env: dict) -> dict:
    """What her chat runs on with these settings, whoever wrote them: a plan with a model by hand that no row has is still
    that plan (the row of its you chose last, else its first)."""
    choice, provider = read_choice("mind", env), env.get("QUEEN", "")
    if choice["id"] == "other" and provider in models.MINDS:
        row, level = models.chosen_mind(provider, {**env, "QUEEN": ""}), env.get("QUEEN_EFFORT")
        choice = {"id": row["id"], "effort": level if level in row.get("efforts", []) else row.get("effort", "")}
    return choice


def on_plan(choice: dict) -> bool:
    return (catalog.option("mind", choice.get("id", "")) or {}).get("where") == "plan"


def chat_chosen(saved: dict, profile: str, env: dict) -> dict:
    """What her chat runs on in this profile, where that counts as chosen ({"id": "other"}: it does not). A plan always does,
    however it came there. A key only while nothing is kept, and where setup or a line by your hand names it: the key a
    profile ships with is nobody's choice."""
    mind = chat_on(env)
    named = not saved.get("last", {}).get("mind", {}).get("cloud") and (
        "QUEEN" in store.block(profile) or store.assigned(profile, ["QUEEN"]))
    return mind if on_plan(mind) or named else {"id": "other"}


def chat_stays(saved: dict, target: str, profile: str, env: dict, places: list[str]) -> dict:
    """Your choices, for a profile (target) chosen by name while she runs on another (profile, env), with the plan her chat
    is on now as the last one chosen: setup's choice and lines by your hand are no press on the page. With no plan now and
    none kept, it is what your files name: the target's own first, then this one's, then any other's. A key by your hand in
    the target's own file is your choice for it (put_back's own)."""
    now, last = chat_chosen(saved, profile, env), saved.get("last", {}).get("mind", {})
    if on_plan(now):
        if store.assigned(target, ["QUEEN"]) and not on_plan(chat_on(store.values(target, KEYS, blocks=False))):
            return saved
    elif not last.get("cloud"):
        minds = [now if p == profile else chat_chosen(saved, p, store.values(p, KEYS)) for p in dict.fromkeys([target, profile, *places])]
        now = next((m for m in minds if place("mind", m) == "cloud"), now)
    if place("mind", now) != "cloud":
        return saved
    return {**saved, "last": {**saved.get("last", {}), "mind": {**last, "cloud": now}}}


def meanwhile(part: str, choice: dict, env: dict) -> bool:
    """Whether a start goes on without a sign-in this choice lacks, the choice and its order kept for when it is back: chat
    on your next plan (goes_on), the Workers on the first of yours signed in, their manager with them (vx sign_in)."""
    if part == "mind":
        return goes_on(catalog.option("mind", choice.get("id", "")), env)
    return part == "manager" or part == "hands" and any(
        o["where"] == "plan" and not needs("hands", o, env) for i in choice["use"] if (o := catalog.option("hands", i)))


def put_back(part: str, own: dict, saved: dict, env: dict) -> tuple[dict, str]:
    """The option a profile chosen by name runs this part on, and why it cannot be used now: the one last chosen for its
    place when it can run here, or only lacks a sign-in the start goes on without (meanwhile), else the profile's own. Chat on
    a plan never becomes a key you pay for by itself: then the plan's stays the choice, and the reason is said."""
    last = saved.get("last", {}).get(part, {}).get(place(part, own))
    if not last or not (why := check(part, last, env)):
        return last or own, ""
    if not check(part, last, env, away=True) and meanwhile(part, last, env):
        return last, ""
    where = [(catalog.option(part, choice.get("id", "")) or {}).get("where") for choice in (last, own)] if part == "mind" else []
    return (last, why) if where == ["plan", "key"] else (own, "")


def picks(target: str, env: dict, saved: dict, defaults: dict) -> dict:
    """The options a profile chosen by name runs on (as apply() chooses them)."""
    return {part: put_back(part, defaults[target][part], saved, env)[0] for part in PARTS}


def reach(target: str, saved: dict, defaults: dict) -> dict:
    """What a place (Local, Hybrid, Cloud) still needs on this Mac before it can start, as ./vx ready decides it, in a few
    words, and what fixes it: {} when it can start. On a profile that lets a backup stand in, a key whose part has a
    declared backup on this Mac is no need; one subscription signed in is enough for the Workers and their manager (vx
    sign_in). {"need": "signin", "plans": [...]} (the sign-ins that would do), {"need": "key", "keys": [...]},
    {"need": "model"}."""
    env = store.values(target, KEYS)
    chosen = picks(target, env, saved, defaults)
    plans, keys, model = [], [], False
    workers = [o for i in chosen["hands"]["use"] if (o := catalog.option("hands", i))]
    grok = catalog.option("hands", "grok-build")
    if (env.get("WORKERS_OPTIONAL") != "1"
            and not any(o["where"] == "mac" or not needs("hands", o, env) for o in workers)
            and needs("hands", grok, env)):
        plans = [o["needs"] for o in workers if o.get("needs") in catalog.SIGN_INS or o.get("needs") in catalog.OWN_SIGN_INS]
    for part in ("listen", "talk", "mind"):  # (the manager runs on a Worker's sign-in when its own is missing: vx sign_in)
        options = [o for o in [catalog.option(part, chosen[part].get("id", ""))] if o]
        for option in options:
            need = needs(part, option, env)
            backed = option.get("backup") or (part == "mind" and env.get("QUEEN_FALLBACK") == "local")
            if part == "mind" and env.get("QUEEN_FALLBACK") == "openai" and runtime.has_key("OPENAI_API_KEY", env):
                continue
            if need.startswith("key:") and not (stands_in(env) and backed):
                keys.append(need[4:])
            elif need.startswith("signin:") and not (stands_in(env) and backed) and not (part == "mind" and goes_on(option, env)):
                plans.append(need[7:])
            elif need == "model":
                model = True
    if plans:  # (the Workers' sign-ins first: what one click starts; then her mind's own)
        plans = list(dict.fromkeys(plans))
        names = list(dict.fromkeys(sign_in_name(p) for p in plans))
        return {"need": "signin", "plans": plans, "say": f"Sign in to {' or '.join(names)}"}
    if keys:
        keys = list(dict.fromkeys(keys))
        names = [catalog.KEY_NAMES.get(k, k) for k in keys]
        return {"need": "key", "keys": keys,
                "say": f"Needs your {', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else names[0]} key{'s' if len(names) > 1 else ''}"}
    if model:
        return {"need": "model", "say": "Its model is not on this Mac yet"}
    return {}


def menu() -> dict:
    """What the menu bar's panel shows, read quickly (no Feelings, accounts list or installs): where she runs and what
    each place still needs here; the open conversation's ears and mode (core/live.py), else the next call's mode; a
    change of place still being applied. (Her living face is Settings' own switch: the panel has no eye.)"""
    from core import live
    applying = runtime.applying()
    profile = applying.get("profile") or runtime.profile_now()
    saved = models.renamed(store.remembered())
    places = profiles(profile)
    plains = {p["id"]: store.values(p["id"], KEYS, blocks=False) for p in places}
    defaults, env = {p: choices(plain) for p, plain in plains.items()}, store.values(profile, KEYS)
    talk = live.conversation()
    return {
        "profile": profile,
        "applying": applying,
        "places": [{"id": p["id"], "name": p["name"],
                    **reach(p["id"], chat_stays(saved, p["id"], profile, env, list(plains)), defaults)} for p in places],
        "voice_available": voice_available(env),
        "open": bool(talk),
        "ears": bool(talk.get("ears")),
        "mode": talk.get("mode") or saved.get("call_mode", "talk"),
        "modes": catalog.CALL_MODES,
    }


def _in_setup() -> bool:
    """The app's first setup, until her first conversation: its window alone changes what it shows then."""
    return bool(os.environ.get("VX_FROM_APP")) and not (runtime.LOGS / ".first-ready").exists() and any(
        (runtime.LOGS / f).is_file() for f in (".first-run", ".first-plan", ".first-conversation-pending"))


def _setup_chat_switch(asked: dict) -> dict:
    """Setup's one switch for an AI: its chat and its jobs, as in Settings. On again gives back what this Off took, never
    Workers turned off in Settings before. Startup owns the first profile choice."""
    entry = next((a for a in catalog.ACCOUNTS if a["id"] == asked.get("id")), {})
    name, harness = entry.get("mind"), PLAN_HARNESS.get(entry.get("plan"))

    def jobs(saved):
        rest = {k: [t for t in saved.get(k) or [] if t != harness] for k in ("accounts_off", "setup_off")}
        if asked["use"] and harness in (saved.get("setup_off") or []):
            saved.update(rest)
        elif not asked["use"] and harness not in (saved.get("accounts_off") or []):
            saved.update({k: [*kept, harness] for k, kept in rest.items()})

    with runtime.saving():
        if (name not in catalog.OWN_SIGN_INS or type(asked.get("use")) is not bool or not _in_setup()
                or name in os.environ.get("KEYS_OFF", "").split()
                or (runtime.own_is_off(name) and not runtime.setup_off(name))):
            return {"ok": False, "why": "Change this in Settings once Viventium AI is on."}
        store.remember(jobs)
        runtime.own_off(name, not asked["use"], setup=True)
    return {"ok": True}


VOICE_LINES = {k for o in PARTS["talk"]["options"] for k in o["env"]} - set(catalog.LOCAL_VOICE)


def _recording(sample: str) -> str:
    """Where a voice's recording stands on this Mac (the page plays the same one: call/ui/app/api/samples), "" for none yet."""
    from settings import samples
    places = (samples.path(sample), runtime.CODE / "call/ui/public/samples" / f"{sample}.wav", runtime.data("state/voices", runtime.ROOT) / f"{sample}.wav")
    return next((str(p) for p in places if p.is_file()), "")


def setup_voice(rows: list[dict], env: dict) -> dict | None:
    """The voice row of the setup window: the one that will speak on what is connected (rows: setup_accounts), and the others
    that can right now, each once however many accounts bring it. Settings' own list; its More choices, the macOS voice and
    what is still to come stay there. While no place is chosen yet it is the one setup starts in once an account can chat (vx
    app_first_choice). None where nobody can talk, or where a line of their own hand names a voice no row has."""
    place = env.get("PROFILE") or runtime.profile_now()
    if place == "local" and any(row["keySaved"] or row["carriesMind"] and row["signedIn"] and not row["disabled"] for row in rows):
        place = "hybrid"
    voices, asks = [], False
    with runtime.look():
        env = store.values(place, KEYS)
        now, every = read_choice("talk", env)["id"], PARTS["talk"]["options"]
        if not voice_available(env) or now == "other":
            return None
        if now == "chatterbox" and downloads.voice_status() != "ready":  # (until it is here Marlowe speaks: speech/factory.py)
            now = "phonon"
        for option in sorted(every, key=lambda o: (o["id"] != now, o["where"] != "plan")):  # (a plan's own before a key's: that one is paid for)
            speaks = option["env"]["TTS"]
            if option["id"] != now and (
                    speaks == "mac_say" or not available_option("talk", option, env)
                    or speaks == "mlx_local" and downloads.voice_status() != "ready"
                    or plan_route("talk", option) and not option.get("tried", True) and plans.last(speaks, "talk") != 200
                    or needs("talk", option, env)):
                continue
            asks = asks or speaks in grok_voices.ROUTES and option.get("needs") != openrouter.KEY
            row = describe("talk", option, env)
            for voice in row.get("voices") or [{"id": "", "name": row.get("title") or row["model"], "sample": row["sample"]}]:
                if voice.get("more") or any(voice["sample"] == v["sample"] for _, v in voices):
                    continue
                voices.append((every.index(option), {
                    "id": option["id"], "voice": voice["id"], "name": voice["name"], "says": voice.get("says", ""), "by": option["mark"],
                    "sample": voice["sample"], "on": option["id"] == now and voice["id"] == row.get("voice", "")}))
    if asks:
        grok_voices.refresh_soon()
    return {"voices": [{**v, "sample": _recording(v["sample"])} for _, v in sorted(voices, key=lambda v: v[0])]}


def setup_hear(option_id: str, voice: str) -> str:
    """The recording to play for a voice of that row: Grok's others are made the first time, as in Settings. "" when none came."""
    option = catalog.option("talk", option_id)
    if option is None:
        return ""
    if option["env"]["TTS"] in grok_voices.ROUTES:
        sample = grok_voices.sample(voice)
        return _recording(sample) or (_recording(sample) if grok_voices.record(voice, option_id) else "")
    return _recording(phonon_voices.sample(voice) if option_id == "phonon" else describe("talk", option, store.values(runtime.profile_now(), KEYS))["sample"])


def _setup_voice_chosen(asked: dict) -> dict:
    """A voice pressed in the setup window: a chosen one, so no account connected later moves it, and it speaks from the next
    sentence on (speech/live.py). It is written for every place setup can still start in, beside setup's own choice of chat."""
    choice = {k: asked[k] for k in ("id", "voice") if asked.get(k)}
    with runtime.saving():
        if not _in_setup():
            return {"ok": False, "why": "Change this in Settings once Viventium AI is on."}
        here = os.environ.get("PROFILE") or runtime.profile_now()
        if why := check("talk", choice, store.values(here, KEYS)):
            return {"ok": False, "why": why}
        option, voice = catalog.option("talk", choice["id"]), choice.get("voice")
        for place in (p["id"] for p in profiles(here)):
            texts = [store.read(f) for f in store.files(place)]
            plain = store.shell_values([texts[0], *(store.split(t)[0] for t in texts[1:])], [*VOICE_LINES, "SMALL_MAC_TIER"])
            wanted = {k: v for k, v in option["env"].items() if k in VOICE_LINES}
            if wanted["TTS"] in grok_voices.ROUTES and plain.get("SMALL_MAC_TIER") in ("8", "16"):
                wanted["TTS_FALLBACK"] = "mac_say"  # (no room for the local voice model: speech/factory.py)
            if voice:
                wanted["TTS_VOICE"] = voice
            block = {k: v for k, v in store.block(place).items() if k not in VOICE_LINES}
            _save_setup(place, block | {k: v for k, v in wanted.items() if k == "TTS" or plain.get(k, "") != v})
        store.remember(lambda saved: remember_choice(saved, "talk", choice))
    return {"ok": True}


def _setup_plan_refused(asked: dict, env: dict, chosen: dict) -> str:
    """Why the setup window's switch on a subscription found on this Mac cannot do what it is pressed for, "" when it can:
    as Settings' own switch, except that a change that would also move who manages her Workers waits for Settings, so
    nothing restarts her while she starts. One rule for the press (menu_apply) and for the switch drawn (setup_accounts:
    a row whose press off could only be refused stays on, with no switch)."""
    made = account(asked, env, chosen)
    if isinstance(made, str):
        return made
    return "" if set(made) == {"accounts_off"} else "Change this in Settings once Viventium AI is on."


def menu_apply(want: dict) -> dict:
    """One change from the menu bar's panel, then the panel as it is now ({"ok", "why"?, "menu"}). Her ears and the
    mode at once (the open conversation follows them: core/live.py); a place the way the settings page applies it
    (checked first, then she switches over when she is free). Never her living face: that is Settings' own switch."""
    if runtime.tests_running():
        return {"ok": False, "why": "Viventium AI is being tested right now.", "menu": menu()}
    why = ""
    if "ears" in want:  # (an ask, not a setting: one page claims it, the open one or the next to open: core/live.py)
        from core import live
        if not voice_available(store.values(runtime.profile_now(), KEYS)):
            why = "Hearing is off on this Mac."
        else:
            if "mode" in want:  # (a voice mode from the menu bar, one tap: its mode first, so her ears open in it)
                why = set_call_mode(want["mode"])
            if not why:
                live.ask_ears(bool(want["ears"]))
    elif "mode" in want:
        why = set_call_mode(want["mode"])
    elif "retry_plan" in want:
        from core import accounts as found, doctor
        if want["retry_plan"] in ("claude-code", "chatgpt_mind", "grok_mind"):
            found.retry(want["retry_plan"])
            doctor.retry_check(want["retry_plan"])
    elif "profile" in want:
        done = apply({"profile": want["profile"]})
        why = "" if done.get("ok") else done.get("why", "")
    elif "account" in want:  # (the setup window's switch on a subscription found on this Mac: as Settings' own switch,
        # its Workers' use of it off or on at once; a change that would also move who manages them waits for Settings,
        # so nothing restarts her while she starts)
        asked = want["account"] if isinstance(want["account"], dict) else {}
        if asked.get("line") == "mind":
            return _setup_chat_switch(asked)
        why = _setup_plan_refused(asked, store.values(runtime.profile_now(), KEYS), dict(show()["choices"])) \
            if asked.get("line") == "plan" else "That is not something the menu bar can change."
        if not why:
            with runtime.saving():  # (and not refused while she starts, as in apply: this switch stands beside that start)
                done = _apply({"account": asked})
            why = "" if done.get("ok") else done.get("why", "")
    elif isinstance(want.get("voice"), dict):  # (the setup window's voice row)
        return _setup_voice_chosen(want["voice"])
    else:
        why = "That is not something the menu bar can change."
    return {"ok": not why, **({"why": why} if why else {}), "menu": menu()}


# -- apply --

def no(why: str, **more) -> dict:
    return {"ok": False, "why": why, **more}


def not_deployed(asked: dict, had: dict, stays: str = "") -> str:
    """Why nothing changed when her mind's provider answered that it has no such model there (./vx ready asked it first,
    settings/probe.py NOT_THERE): the model, whose provider, and what Viventium stays on (the profile it stays on, when
    another profile was asked for)."""
    mind, was = catalog.option("mind", asked.get("id", "")), catalog.option("mind", had.get("id", ""))
    whose = f"your {mind['provider']} provider" if mind else "your provider"
    if mind and was and mind["id"] == was["id"] and not stays:  # (the mind it runs on now: no longer there)
        return f"Nothing changed: {whose} does not have {mind['model']} deployed, so Viventium AI keeps what it had."
    keeps = stays or (was["model"] if was else "what it had")
    return f"Nothing changed: {whose} does not have {mind['model'] if mind else 'that model'} deployed yet, so Viventium AI stays on {keeps}."


def check(part: str, choice: dict, env: dict, away: bool = False) -> str:
    """"" when this choice exists and can run here, else why not in plain words (never changes anything). away: a sign-in it
    lacks is no reason."""
    ids = choice.get("use") if part == "hands" else [choice.get("id")]
    if not ids or len(set(ids)) != len(ids):
        return "Choose at least one."
    if part == "hands" and len({models.program(i) for i in ids}) != len(ids):
        twice = next(i for i in ids if sum(models.program(i) == models.program(o) for o in ids) > 1)
        return f"Your Workers run one {sign_in_name(catalog.option('hands', twice)['needs'])} model at a time. Choose one of them."
    ready = part == "hands" and any(o and not needs(part, o, env) for o in (catalog.option(part, i) for i in ids))
    for option_id in ids:
        option = catalog.option(part, option_id)
        if option is None:
            return "That choice does not exist."
        if why := cannot(option, env):
            return f"{option['provider']} cannot run here: {why[0].lower()}{why[1:]}."
        need = "" if ready and _works(option, env) else needs(part, option, env)
        signed_out = away and need.startswith("signin:")
        if not signed_out and not available_option(part, option, env):  # (signed out, ChatGPT names no models to be found in)
            if option.get("local_model"):
                return "This choice needs more memory."
            if part == "mind":
                return "OpenAI is the backup on this Mac."
            return "This voice option is unavailable on this Mac."
        level = (choice.get("effort", {}).get(option_id) if part == "hands" else choice.get("effort")) or option.get("effort")
        if level and level not in option.get("efforts", []):
            return "That effort level does not exist for it."
        if need.startswith("key:"):
            return f"{option['provider']} needs your key first."
        if need.startswith("signin:") and not signed_out:
            return f"Sign in to {sign_in_name(need[7:])} first."
        if need == "model":
            return f"Install {option['model']} first."
        if "voice" in choice:
            voice = choice["voice"]
            if part != "talk" or not isinstance(voice, str) or not (
                    option_id == "phonon" and voice in phonon_voices.VOICES or
                    option["env"]["TTS"] in grok_voices.ROUTES and grok_voices.there(voice, option["env"].get("TTS_THROUGH", ""))):
                return "That choice does not exist."
    return ""


def keep_left(saved: dict, target: str, left: dict) -> None:
    """What leaving() found, kept in her settings by profile, part and option (private_lines brings it back)."""
    for part, options in left.items():  # (by the ids an earlier version has for them too: models.to_keep)
        saved.setdefault("private", {}).setdefault(target, {}).setdefault(part, {}).update({models.older(i): kept for i, kept in options.items()})


def remember_choice(saved: dict, part: str, choice: dict) -> None:
    if "voice" in choice:
        if choice["id"] == "phonon":
            saved["phonon_voice"] = choice["voice"]
            phonon_voices.prepare(choice["voice"])
        else:
            saved["grok_voice"] = choice["voice"]
        choice = {k: v for k, v in choice.items() if k != "voice"}
    if (where := place(part, choice)) in ("mac", "cloud"):  # (what a profile puts back; never a mix of both places)
        saved.setdefault("last", {}).setdefault(part, {})[where] = models.to_keep(part, choice)


def with_joined(hands: dict, had: list, now: dict, env: dict) -> tuple[dict, list]:
    """The Worker list a page sent, with those that joined since that page was drawn (had: what it showed): it could not know
    them, so their absence is no untick. One gives way to a model of its own program that was picked there. (list, them)"""
    use = hands.get("use")
    if not isinstance(use, list) or not all(isinstance(i, str) for i in [*use, *had]):
        return hands, []
    seen = {models.program(i) for i in [*had, *use]}
    unseen = [i for i in now["use"] if models.program(i) not in seen]
    keep = [i for i in unseen if (o := catalog.option("hands", i)) and _works(o, env)]
    level = {i: now["effort"][i] for i in keep if i in now["effort"]}
    return {**hands, "use": [*use, *keep], "effort": {**level, **(hands.get("effort") or {})}}, unseen


def ticked_workers(saved: dict, chose: bool, was: list, use: list, unseen: list, touched: set) -> dict | None:
    """Who joins her Workers by themselves, after a save of the list (_worker_marks): one you unticked stays out until you
    tick it, and the model of one you left untouched is still nobody's choice. A first look still has to settle the
    other programs on an older list, even when this save already records an untick."""
    def programs(ids: list) -> list[str]:
        return ["local" if o["where"] == "mac" else o["harness"] for i in ids if (o := catalog.option("hands", i))]
    first = chose and (not isinstance(saved.get("workers"), dict) or saved["workers"].get("needs_first_look"))
    marks, on, hidden = _worker_marks(saved), programs(use), programs(unseen)
    marks["on"] = on
    marks["out"] = [h for h in dict.fromkeys([*marks["out"], *programs(was)]) if h not in on and (h in marks["out"] or h not in hidden)]
    marks["before"], marks["unsure"] = ([h for h in marks[k] if h not in on] for k in ("before", "unsure"))
    marks["joined"] = [h for h in (marks["joined"] if chose else on) if h in on and h not in touched]
    return {k: v for k, v in {**marks, "chosen": True, "needs_first_look": first}.items() if v}


def first_start_runs() -> bool:
    """The app's first setup is starting her behind her window. What she runs on is chosen in there (vx app_first_choice), so
    a part changed before that would be written for a place she does not go to."""
    return ((runtime.LOGS / ".first-conversation-pending").exists() and not (runtime.LOGS / ".first-ready").exists()
            and runtime.alive(runtime.LOGS / "up.lock/pid"))


def apply(want: dict) -> dict:
    """One change from the page, one save at a time (runtime.saving: a second quick click sees the first one's)."""
    if first_start_runs() and {"profile", "telegram", "telegram_token", "phone", "fast", "account", *PARTS} & set(want):
        return no("Viventium AI is still getting ready. Try again in a moment.")
    with runtime.saving():
        return _apply(want)


def _system_switches(want: dict, system: dict) -> str:
    for name in ("login", "menubar"):
        if name in want and bool(want[name]) != system[name]:
            if why := runtime.set_system(name, bool(want[name])):
                return why
    return ""


def _preferences(want: dict) -> str:
    if "gif_replies" in want:
        if not isinstance(want["gif_replies"], bool):
            return "GIF replies are on or off."
        store.remember(lambda s: s.__setitem__("gif_replies", want["gif_replies"]))
    if "presence" in want and (why := set_presence(want["presence"])):
        return why
    if want.pop("older", False) and store.remembered().get("art"):
        want.pop("art", None)  # (a page hands over the picture it had from before: never in place of the one kept here)
        want.pop("face", None)
    if "art" in want and (why := set_art(want["art"])):  # (before the face: one said with it stands)
        return why
    if "face" in want and (why := set_face(want["face"])):
        return why
    if "call_mode" in want and (why := set_call_mode(want["call_mode"], want.get("call_mode_at"))):
        return why
    if "telegram_voice" in want:  # the voice switch for voice replies on Telegram (chat/telegram.py VOICE_SWITCH)
        if not isinstance(want["telegram_voice"], bool):
            return "Voice replies are on or off."
        store.remember(lambda s: s.__setitem__("telegram_voice", want["telegram_voice"]))
    return ""


def _apply(want: dict) -> dict:
    if runtime.tests_running():
        return no("Viventium AI is being tested right now. Try again when it ends.")
    # Return only what changed. The page server already has the rest, including the accounts.
    if "retry_plan" in want:
        from core import accounts as found
        name = want["retry_plan"]
        allowed = {*found.OWN, "claude-code", *(f"claude-code@{a['id']}" for a in found.added("claude"))}
        if len(want) != 1 or not isinstance(name, str) or name not in allowed:
            return no("That account does not exist.")
        from core import doctor
        found.retry(name)
        doctor.retry_check(name)
        return {"ok": True, "state": show()}
    if "palette" in want:
        if len(want) != 1 or want["palette"] not in PALETTES:
            return no("Choose Sand, Mono or Ginger.")
        store.remember(lambda s: s.update(want))
    elif "update_count" in want:
        if why := runtime.set_system("update_count", want["update_count"]):
            return no(why)
        return {"ok": True, "partial": True, "state": {"system": runtime.update_count()}}
    elif want and want.keys() <= {"login", "menubar"}:
        if why := _system_switches(want, runtime.system()):
            return no(why)
        return {"ok": True, "partial": True, "state": {"system": runtime.system()}}
    elif want and want.keys() <= {"gif_replies", "presence", "telegram_voice", "call_mode", "call_mode_at"}:
        if why := _preferences(want):
            return no(why)
    else:
        return _apply_page(want)
    with runtime.look():
        saved = store.remembered()
    state = {k: saved[k] for k in ("palette", "gif_replies", "call_mode") if k in want}
    if "presence" in want:
        state["presence"] = presence(saved)
    if "telegram_voice" in want:
        state["channels"] = {"telegram": {"voice": saved["telegram_voice"]}}
    return {"ok": True, "partial": True, "state": state}


def _jobs_page(now: dict) -> bool:
    """As in setup, check again at launch. The minute starts at approval even if the page was asleep."""
    from core import live
    row = next((a for a in now["accounts"] if a.get("mind", {}).get("id") == "chatgpt_mind"), None)
    if not row or not (jobs := row.get("plan")):
        return False
    chat = row["mind"]
    if (not chat["on"] or not chat["use"] or chat["state"] != "connected" or chat.get("checking")
            or chat.get("transport") == "codex" or chat.get("last") or jobs["on"] or not jobs["use"]
            or not jobs["installed"] or jobs.get("checking") or jobs.get("removed") or jobs["accounts"]):
        return False
    if any(a.get("mind", {}).get("pending") or a.get("mind", {}).get("setup") or a.get("plan", {}).get("signing_in")
           or a["key"].get("browser", {}).get("url") or any(x["status"] == "connecting" for x in a.get("plan", {}).get("accounts", []))
           for a in now["accounts"]) or any(r.get("asking") for r in now["system"].get("refused", [])):
        return False
    rooms = live.conversations()
    if any(c.get("speaking") or (c.get("call") and time.time() - c.get("acted", 0) < 120) for c in rooms):
        return False
    if any(c.get("call") for c in rooms):
        with suppress(OSError):
            if time.time() - (live.ROOMS.parent / "conversation.jsonl").stat().st_mtime < 120:
                return False
    try:
        stamp = runtime._kept(runtime.LOGS / ".jobs-ready")
        if not (0 <= time.time() - stamp["wall"] < 60 and 0 <= time.monotonic() - stamp["up"] < 60):
            return False
        (runtime.LOGS / ".jobs-page").touch(exist_ok=False)
        return True
    except (KeyError, TypeError, OSError):
        return False


def _apply_page(want: dict) -> dict:
    from call import tailnet
    now = show()
    profile, env = now["profile"], store.values(now["profile"], KEYS)
    saved = models.renamed(store.remembered())
    had, unseen = want.get("had"), []
    want = {k: v for k, v in want.items() if k != "had"}
    if isinstance(had, list) and isinstance(want.get("hands"), dict):
        want["hands"], unseen = with_joined(want["hands"], had, now["choices"]["hands"], env)

    # At once, no restart: these are hers, or this Mac's.
    if "models_left_out" in want:
        lines_out = want["models_left_out"]
        if not isinstance(lines_out, list) or not all(isinstance(w, str) and w.isalnum() for w in lines_out):
            return no("That choice does not exist.")
        store.remember(lambda s: s.__setitem__("models_left_out", sorted({w.lower() for w in lines_out})))
        return {"ok": True, "state": show()}
    if "telegram_token" in want:
        why = runtime.connect_telegram(want["telegram_token"], env)
        if why:
            return no(why)
        bot = runtime.telegram(env)
        if now["channels"]["telegram"]["id"] != bot["id"]:
            telegram_approvals.revoke()
        if not bot["on"]:
            return _apply({"telegram": True})
        runtime.apply_when_idle(profile, "telegram bot")
        return {"ok": True, "state": show()}
    if want.get("telegram_disconnect") is True:  # (her bot let go: its token, its paired chat; Telegram off until
        why = runtime.disconnect_telegram(env)      # another bot is connected, which turns it on: telegram_token)
        if why:
            return no(why)
        try:
            telegram_approvals.revoke()
        except (OSError, ValueError, TypeError):
            pass  # (its token is gone: no bot can be reached by the chat it paired)
        return _apply({"telegram": False})
    if want.get("telegram_revoke") is True:
        try:
            telegram_approvals.revoke()
        except (OSError, ValueError, TypeError):
            return no("Viventium AI could not forget the Telegram chat.")
        return {"ok": True, "state": show()}
    if want.get("telegram_approvals") is True:
        bot = now["channels"]["telegram"]
        if not (bot["on"] and bot["connected"] and bot["id"] and re.fullmatch(r"@[A-Za-z0-9_]+", bot["bot"])):
            return no("Turn on your connected Telegram bot first.")
        try:
            link = telegram_approvals.pairing_link(bot["id"], bot["bot"])
        except (OSError, ValueError, TypeError):
            return no("Viventium AI could not read the Telegram owner settings.")
        return {"ok": True, "telegram_approval_link": link}
    if "key" in want:  # (kept in the Keychain; nothing of it is written or returned)
        from core import accounts
        key = str(want["key"].get("name", ""))
        why = runtime.add_key(key, str(want["key"].get("value", "")), env)
        if why:
            return no(why)
        plans.new_key(key)
        accounts.up(key)  # (what the one before it was refused with is not said of this one)
        # (she took her keys when she started: one her voice or her hearing can run on is hers at her next calm moment, also
        # before its row is chosen, and also a new one in the place of one that was refused)
        if stood_in(key, now, env) or key in VOICE_KEYS:
            # (kept while her first start goes on: that start chooses the place she goes to)
            runtime.apply_when_idle("" if first_start_runs() else profile, f"key {key}" + (", backup" if mind_lacked(key, now) else ""))
        return {"ok": True, "state": show()}
    if "chatgpt" in want:
        from core import accounts, chatgpt_sign_in as sign_in
        choice = want["chatgpt"]
        if not isinstance(choice, dict):
            return no("Choose a ChatGPT action.")
        action, registration = choice.get("action"), choice.get("account")
        if action == "connect" and (registration is None or isinstance(registration, str)):
            if registration is not None and not any(r["account"] == registration for r in runtime.chatgpt_status()["registrations"]):
                return no("That ChatGPT account does not exist.")
            row = next((a for a in now.get("accounts", []) if a["id"] == "openai"), {})
            chat, plan = row.get("mind", {}), row.get("plan", {})
            jobs = bool(not registration and not row.get("companion") and not row.get("key", {}).get("on")
                        and chat.get("id") == "chatgpt_mind" and chat.get("use") and not chat.get("on")
                        and not any(chat.get(k) for k in ("pending", "checking", "reconnect", "registrations", "last"))
                        and (not chat.get("state") or chat["state"] == "signed_out") and plan.get("use")
                        and not any(plan.get(k) for k in ("on", "removed", "accounts", "signing_in")))
            why = runtime.connect_chatgpt(registration, jobs=jobs)
            if not why and jobs and not plan["installed"] and not runtime.OFFLINE:
                with suppress(OSError):
                    install.start("codex")
            return no(why) if why else {"ok": True, "state": show()}
        try:
            if action == "again":
                if not runtime.OFFLINE:
                    sign_in.connection.reopen()
            elif action == "cancel":
                runtime.cancel_sign_in(sign_in.NEEDS)
            elif action == "disconnect" and not runtime.OFFLINE:
                sign_in.connection.disconnect()
                accounts.down(sign_in.NEEDS, "provider_auth_missing")
            else:
                return no("Choose a ChatGPT action.")
        except (OSError, sign_in.SignInError):
            return no("ChatGPT could not apply that change.")
        return {"ok": True, "state": show()}
    if "grok" in want:  # (her chat's own Grok sign-in ended from its row's Remove; this Mac's other tools stay signed in)
        from core import accounts, grok_sign_in
        if want["grok"] != {"action": "disconnect"}:
            return no("Choose a Grok action.")
        try:
            runtime.sign_out(grok_sign_in.NEEDS)
        except (OSError, grok_sign_in.Unavailable):
            return no("Grok could not apply that change. Try again in a moment.")
        accounts.down(grok_sign_in.NEEDS, "provider_auth_missing")
        return {"ok": True, "state": show()}
    if want.get("sign_in") == openrouter.ID:  # (a key made in the browser; the row it was pressed in is chosen then)
        row = str(want.get("sign_in_for") or "")
        if row and not any((o := catalog.option(part, row)) and o.get("needs") == openrouter.KEY for part in ("listen", "talk")):
            return no("That choice does not exist.")
        why = openrouter.start(row)
        return no(why) if why else {"ok": True, "state": show()}
    if "sign_in" in want:
        if want["sign_in"] == "codex" and want.get("sign_in_for") == "chatgpt_mind" and not _jobs_page(now):
            return {"ok": True, "state": now}
        why = runtime.sign_in(str(want["sign_in"]))
        return no(why) if why else {"ok": True, "state": show()}
    if "sign_in_cancel" in want:  # (a sign-in of Light's own that waits: ended, nothing kept from it)
        if want["sign_in_cancel"] == openrouter.ID:
            openrouter.cancel()
        runtime.cancel_sign_in(str(want["sign_in_cancel"]))
        return {"ok": True, "state": show()}
    if "install" in want:  # something not on this Mac yet: a quiet helper gets it, and the page shows how far it is
        if want["install"] == "soulface":
            return no("Soulface is built in. Its switch is beside its name.")
        why = install.start(str(want["install"]))
        return no(why) if why else {"ok": True, "state": show()}
    if "workers_note" in want:
        store.remember(lambda s: s.__setitem__("workers_note", str(want["workers_note"])[:600].strip()))
    if "media" in want:  # which tool makes photos and videos: kept with the Workers' sentence, read per job
        kind, option_id = str(want["media"].get("kind")), str(want["media"].get("id"))
        option = next((o for o in catalog.MEDIA.get(kind, {}).get("options", []) if o["id"] == option_id), None)
        if option is None:
            return no("That choice does not exist.")
        if why := needs(kind, option, env):
            return no("Log in to its subscription first." if why.startswith("signin") else f"Install {option['provider']} {option['model']} first.")
        keep_media(kind, option)
    if why := _preferences(want):
        return no(why)
    if want.get("show") == "privacy":  # where macOS lists what may read your folders (you tick it there yourself)
        runtime.show_privacy()
    if "allow" in want:  # a folder or the calendar you had refused: macOS asks again, by this press alone
        why = runtime.allow_again(str(want["allow"]))
        return no(why) if why else {"ok": True, "state": show()}
    if want.get("phone") is False:  # (off at once and for good: its doors closed and its lines written first, so nothing
        # that comes after it, a check that fails included, turns it back on; her parts drop it at their next start)
        phone_off(always=True)
        runtime.apply_when_idle(profile, "phone off")
        want = {k: v for k, v in want.items() if k != "phone"}
        if not want:
            return {"ok": True, "state": show()}
    if want == {"phone": True} and now["channels"]["phone"]["on"] and (moved := move_phone(env)) is not None:
        return moved  # (Use this Wi-Fi: only the network moved, at once and with no restart)
    if "away" in want:  # calling from away, through Tailscale: saved at once; the doors on the tailnet open (or shut)
        # within seconds by themselves (call/phone.py Doors), and the page takes (or refuses) its address at once
        if not isinstance(want["away"], bool):
            return no("Calling from away is on or off.")
        if want["away"] and not now["channels"]["phone"]["on"]:
            return no("Turn on Call from your phone first.")
        tailnet.turn(want["away"])
        if want["away"]:  # (what Light does for the user: gets Tailscale, or opens it for its sign-in and its VPN's Allow)
            step = away(env)["step"]
            if step in ("app", "open", "sign_in", "connect"):
                runtime.open_tailscale("get" if step == "app" else "open")
        return {"ok": True, "state": show()}
    if want.get("away_step") in ("get", "open"):  # the step's own button, again
        if not tailnet.on():
            return no("Calling from away is off.")
        runtime.open_tailscale(want["away_step"])
        return {"ok": True, "state": show()}
    if want.get("forget_phones"):  # every paired phone unpaired at once, no restart
        why = runtime.forget_phones()
        return no(why) if why else {"ok": True, "state": show()}
    if "remove_file" in want:  # a file you sent, removed now (only from her inbox: settings/files.py)
        why = files.remove(str(want["remove_file"]))
        return no(why) if why else {"ok": True, "state": show()}
    if why := _system_switches(want, now.get("system", {})):
        return no(why)
    hers = now["character"]
    if not hers["module"] and "nature" in want:  # (answered with yes before, and gone)
        if want["nature"] not in NATURES:
            return no("That personality does not exist.")
        store.remember(lambda saved: saved.__setitem__("nature", want["nature"]))
        hers = {**hers, "nature": want["nature"]}
    if hers["module"] and any(k in want for k in ("feelings", "nature", "band", "reset_feelings", "words", "bounds", "says")):
        control = feeling(env).control
        try:
            if "nature" in want and want["nature"] != hers["nature"]:
                if want["nature"] not in NATURES:
                    return no("That personality does not exist.")
                control("nature", want["nature"])
            if "feelings" in want and bool(want["feelings"]) != hers["on"]:
                control("resume" if want["feelings"] else "pause")
            if want.get("reset_feelings"):
                control("reset")
            if band := want.get("band"):
                if "on" in band:
                    control("on" if band["on"] else "off", band=str(band.get("id")))
                if "rest" in band:
                    control("rest", band=str(band.get("id")), value=float(band["rest"]))
                if "now" in band:
                    control("set", band=str(band.get("id")), value=float(band["now"]))
                if "pace" in band:
                    control("pace", band=str(band.get("id")), value=float(band["pace"]))
            if words := want.get("words"):
                control("words", choice=str(words.get("text", ""))[:600], band=str(words.get("band")), value=int(words.get("level", -1)))
            if (bounds := want.get("bounds")) is not None:  # where each level begins (thresholds and ranges)
                if why := bounds_why((bounds or {}).get("at")):
                    return no(why)
                control("bounds", band=str(bounds.get("band")), choice=",".join(str(int(x)) for x in bounds["at"]))
            if says := want.get("says"):  # what a level says, in your words in place of main's ("" puts main's back)
                control("says", choice=str(says.get("text", "")).strip()[:1200], band=str(says.get("band")), value=int(says.get("level", -1)))
        except (ValueError, TypeError):
            return no("That is not something Feelings can do.")

    # Accounts you add or remove for her Workers (xPerfect's Connections): at once, no restart.
    if "add_account" in want:
        why = add_account(want["add_account"])
        return no(why) if why else {"ok": True, "state": show()}
    if "accounts_order" in want:  # (the saved order of a subscription's sign-ins: read at each question, no restart)
        why = order_accounts(want["accounts_order"])
        return no(why) if why else {"ok": True, "state": show()}
    if "remove_account" in want and want["remove_account"].get("account"):
        why = remove_account(want["remove_account"], now["choices"]["hands"]["use"])
        return no(why) if why else {"ok": True, "state": show()}
    change_visibility = "remove_account" in want or "add_back" in want
    if change_visibility:
        # This Mac's own sign-in removed from the page: Viventium stops using it (turned off, as its switch does: every
        # route obeys it, and the Workers keep one way to run) and forgets it; Claude and Codex here stay signed in.
        # Put back from Add account: on again, where it was in the saved order. Nothing is signed in or out either way.
        back = "add_back" in want
        line = {"id": str((want.get("add_back") or want.get("remove_account") or {}).get("id") or ""), "line": "plan", "use": back}
        want = {"account": line}
    if "account_signin" in want:  # (an account you added whose sign-in ended: its sign-in again)
        why = sign_in_again(want["account_signin"])
        return no(why) if why else {"ok": True, "state": show()}
    if "account_input" in want:  # (a code the provider's sign-in asks you to paste back)
        try:
            runtime.xperfect("POST", f"/v1/provider-accounts/{want['account_input'].get('account', '')}/setup/input",
                             {"value": str(want["account_input"].get("value", ""))[:400]})
        except RuntimeError as e:
            runtime.logged("a sign-in code for an added account", f"{type(e).__name__}: {e}")
            return no("The code was not taken. Check it and try again.")
        return {"ok": True, "state": show()}
    keys_off, restart, back, managed = None, False, set(), "manager" in want  # (managed: the manager's model is one you pressed, now or before)
    if "account" in want:  # (an account off or on: what it amounts to, applied as the same choices would be)
        harness = PLAN_HARNESS.get(next((a.get("plan") for a in catalog.ACCOUNTS if a["id"] == want["account"].get("id")), ""))
        # (setup's Off took chat and jobs: On in Settings gives both back, whichever line the page could send. Setup's own
        # row for jobs is its own switch.)
        both = (bool(want["account"].get("use")) and harness in turned_off() and harness in (store.remembered().get("setup_off") or [])
                and (want["account"].get("line") == "mind" or want["account"].get("line") == "plan" and not _in_setup()))
        if both:
            want["account"] = {**want["account"], "line": "mind"}
        made = account(want["account"], env, dict(now["choices"]))
        if isinstance(made, str):
            return no(made)
        if both:
            made["accounts_off"] = [t for t in turned_off() if t != harness]
        # (the ChatGPT plan's use turned on again while it is her mind: she moves back onto it, so its sign-in is asked
        # first, as when it is chosen below)
        line, mind_now = want["account"], (catalog.option("mind", now["choices"]["mind"].get("id", "")) or {}).get("needs")
        name = next((a.get("mind") for a in catalog.ACCOUNTS if a["id"] == line.get("id")), None)
        if (line.get("line") == "mind" and line.get("use") and name == mind_now == "chatgpt_mind"
                and (name in env.get("KEYS_OFF", "").split() or runtime.own_is_off(name))
                and (why := runtime.chatgpt_check(turning_on=True))):
            return no(why)
        recheck(want["account"])
        keys_off = made.pop("keys_off", None)
        if keys_off is not None:  # (her mind's own sign-in turned off or on: a call and Telegram follow it at their next
            # request, brain/queen._turned_off; she restarts at her next calm moment, never checked first and never put
            # back: your choice holds, also with no backup, when her replies pause. A key's line stays as on main.)
            toggled = set(keys_off.split()) ^ set(env.get("KEYS_OFF", "").split())
            restart = bool(toggled & set(catalog.OWN_SIGN_INS))
            if want["account"].get("line") == "key" and want["account"].get("id") == "openai" \
                    and (env.get("SMALL_MAC_TIER") or runtime.own_is_off("OPENAI_API_KEY")):
                changed_switch = runtime.own_is_off("OPENAI_API_KEY") == bool(want["account"].get("use"))
                runtime.own_off("OPENAI_API_KEY", not want["account"].get("use"))
                restart = changed_switch or (bool(env.get("SMALL_MAC_TIER")) and bool(toggled))
            if want["account"].get("line") == "key":  # (a voice of hers on this key: off, nothing more goes to its company)
                key = next((a["key"] for a in catalog.ACCOUNTS if a["id"] == want["account"].get("id")), "")
                back = {"backup"} if want["account"].get("use") and mind_lacked(key, now) else back
                if key in toggled and key in VOICE_KEYS:
                    # (on again: hers as a pasted one is, whatever an automatic voice made of its absence; off with a hearing
                    # picked by hand on it too: she would start with nothing to hear with, so that waits)
                    picked = env.get("STT_AUTO") != "1" and speaks_with(key, env, ("listen",))
                    restart = restart or bool(want["account"].get("use")) or (speaks_with(key, env) and not picked)
            if want["account"].get("line") == "mind":  # (the page's own switch, as asked, whatever a profile line says:
                # turned on, it is cleared even when KEYS_OFF never named it; no profile line undoes it)
                name = next((a["mind"] for a in catalog.ACCOUNTS if a["id"] == want["account"].get("id") and a.get("mind")), "")
                if want["account"].get("use") and name == "grok_mind" and env.get("QUEEN_FALLBACK") and mind_lacked(name, now):
                    back = {"backup"}  # (a talk begun with it off has only her backup: runtime.own_sign_in_done)
                if name and runtime.own_is_off(name) != (not want["account"].get("use")):
                    runtime.own_off(name, not want["account"].get("use"))
                    restart = True
                if shared := SHARED_WORKERS.get(name):
                    made["accounts_off"] = [t for t in turned_off() if t != shared] + ([] if line["use"] else [shared])
        if (routes_off := made.pop("accounts_off", None)) is not None:  # read by each job: at once, no restart
            # A removed sign-in and its switch must change in the same saved copy.
            def switches(saved):
                if change_visibility:
                    before = saved.get("accounts_removed") or []
                    gone = [t for t in before if t != harness]
                    saved["accounts_removed"] = gone if line["use"] else [*gone, harness]
                    if line["use"] or harness not in before:  # (used until this Remove: signing in again brings that back)
                        on = [t for t in saved.get("removed_on") or [] if t != harness]
                        saved["removed_on"] = on if line["use"] or harness in (saved.get("accounts_off") or []) else [*on, harness]
                saved["accounts_off"] = routes_off
                if harness in (saved.get("setup_off") or []):  # (pressed by hand now: no longer setup's to give back)
                    saved["setup_off"] = [t for t in saved["setup_off"] if t != harness]
            store.remember(switches)
            if not made and keys_off is None:
                return {"ok": True, "state": show()}
        want = {**{k: v for k, v in want.items() if k != "account"}, **made}

    # Nothing she runs on was asked (the mode, a sentence, this Mac's own switches): it is kept already, and her files stay.
    # (Written anew here, the lines setup had chosen left them, and the first tap on Talk restarted her.)
    asked_of = {"profile", "telegram", "phone", "fast", *PARTS, *(() if hers["module"] else ("feelings",))}
    if keys_off is None and not restart and not asked_of.intersection(want):
        return {"ok": True, "state": show()}

    # What she runs on: checked first, then applied when she is free.
    target = want.get("profile", profile)
    if target not in [p["id"] for p in now["profiles"]]:
        return no("That profile does not exist.")
    plains = {p["id"]: store.values(p["id"], KEYS, blocks=False) for p in now["profiles"]}
    defaults = {p: choices(plain) for p, plain in plains.items()}
    stands_in_for = set()
    if "profile" in want:  # a profile says where each part runs; the option is the one last chosen for that place
        # (asked for by name, a profile always puts every part back where it says, also from "your own mix")
        # (its own Workers, where none were ever chosen: on the models written down for them, keep_models)
        kept = {k: v for k, v in store.block(target).items() if k.startswith(("WORKER_MODEL_", "WORKER_EFFORT_"))}
        defaults[target].update({part: read_choice(part, {**plains[target], **kept}) for part in ("hands", "manager")})
        chosen, lately = {}, chat_stays(saved, target, profile, env, list(plains))
        for part in PARTS:
            chosen[part], why = put_back(part, defaults[target][part], lately, env)
            kept = lately.get("last", {}).get(part, {}).get(place(part, defaults[target][part]))
            if kept and chosen[part] != kept and not check(part, kept, env, away=True):
                stands_in_for.add(part)  # (yours only lacks its sign-in: what runs meanwhile is not your choice)
            if part == "manager":
                managed = managed or chosen[part] == kept and not kept.get("follows")
            if why and part not in want:
                return no(why)
    else:
        # Keep the saved Worker order while a shared sign-in is switched off.
        chosen = dict(now["choices"], hands=read_choice("hands", env))
    for part in PARTS:
        if part in want:
            chosen[part] = want[part]
            if why := check(part, want[part], env):
                return no(why)
    # Onto the ChatGPT plan: its sign-in is asked first, by a refresh and no model turn (a sign-in already revoked
    # would leave her backup answering every turn; ./vx ready lets a backup cover it). A dead one keeps
    # what she has, and the page asks for the sign-in. (A profile chosen by name asks nothing while your next plan answers.)
    onto = [catalog.option("mind", c.get("id", "")) or {} for c in (chosen["mind"], now["choices"]["mind"])]
    if onto[0].get("needs") == "chatgpt_mind" != onto[1].get("needs") and ("mind" in want or not goes_on(onto[0], env)) \
            and (why := runtime.chatgpt_check()):
        return no(why)
    # Work on this Mac manages itself. Only a change of Workers can move work on or off this Mac.
    if "other" not in (first("manager", chosen["manager"]), first("hands", chosen["hands"])) \
            and (place("manager", chosen["manager"]) == "mac") != (place("hands", chosen["hands"]) == "mac"):
        online = [i for i in chosen["hands"]["use"] if catalog.option("hands", i)["where"] != "mac"]
        if "manager" in want:
            return no("Choose only Workers on this Mac first." if online else "Choose an online Worker first.")
        kept = saved.get("last", {}).get("manager", {}).get("cloud")
        if online and kept and not kept.get("follows") and not check("manager", kept, env, away=True):
            chosen["manager"], managed = kept, True
        else:
            chosen["manager"], managed = {"id": (online or chosen["hands"]["use"])[0]}, False
    # Parts that now sit where another profile puts them: she is on that profile (one name for one truth).
    if "profile" not in want:
        places = {part: place(part, chosen[part]) for part in PARTS}
        fits = [p for p in defaults if all(place(part, defaults[p][part]) == places[part] for part in PARTS)]
        target = profile if profile in fits or not fits else fits[0]

    # What you press is your choice, also while its program has not said what it puts first (keep_models).
    level, was = chosen["hands"].get("effort", {}), now["choices"]["hands"]
    on = {i: o["harness"] for i in chosen["hands"]["use"] if "hands" in want and i not in unseen and (o := catalog.option("hands", i)) and o["where"] == "plan"}
    touched = {h for i, h in on.items() if i not in was["use"] or level.get(i, was["effort"].get(i)) != was["effort"].get(i)}
    pressed = touched | {h for h in on.values() if env.get(f"WORKER_MODEL_{catalog.HARNESS_ENV[h]}")}
    chose = _chose_workers(saved, profile)
    # A profile restores its Workers too. Keep automatic setup automatic until a list has been chosen.
    restore = "profile" in want and chose and "other" not in chosen["hands"]["use"]
    ticks = ticked_workers(saved, chose, was["use"], chosen["hands"]["use"], unseen, touched) if "hands" in want or restore else None
    if ticks is None and not chose and not isinstance(saved.get("workers"), dict):
        ticks = {"chosen": False}  # (said before another place is kept as if it had been chosen: remember_choice)
    if "mind" in want and on_plan(chosen["mind"]):
        pressed.add(catalog.option("mind", chosen["mind"]["id"])["env"]["QUEEN"])

    plain, block = plains[target], {}
    # Rebuilding this profile for another setting must not reopen its Worker list or require a Worker for chat.
    previous = store.block(target)
    block |= {k: "1" for k in ("WORKERS_LISTED_ONLY", "WORKERS_OPTIONAL") if previous.get(k) == "1"}
    if "hands" in want or any("grok-build" in _worker_marks(saved)[k] for k in ("out", "before", "unsure")):
        block["WORKERS_LISTED_ONLY"] = "1"  # (her chat's Grok sign-in alone never brings an unticked Grok back: vx sign_in)
    # What a subscription runs stays under its name until you press another (keep_models): a program you only untick keeps
    # its model and level, for the manager, a card or a routine that runs on it (the Worker on this Mac runs on such a
    # program too, and says nothing about its subscription); chat's model is named also where the profile comes with it.
    ticked = {catalog.HARNESS_ENV.get(o.get("harness", "")) for i in chosen["hands"]["use"] if (o := catalog.option("hands", i)) and o["where"] != "mac"}
    # With every Worker on this Mac, a level left there would be theirs (vx coordinator): only the models stay then.
    stays = ("WORKER_MODEL_", "WORKER_EFFORT_") if ticked else "WORKER_MODEL_"
    unticked = {k: v for k, v in previous.items() if k.startswith(stays) and k.split("_", 2)[2] not in ticked}
    # (a small Mac comes with a plan as its own: where neither you nor setup chose one, its line stays the profile's; and
    # a model you wrote by hand is written there already)
    by_name = on_plan(chosen["mind"]) and ("mind" in want or bool({"QUEEN", "QUEEN_MODEL"} & set(previous))
                                           or first("mind", chosen["mind"]) != first("mind", defaults[target]["mind"])) \
        and not store.assigned(target, ["QUEEN_MODEL"])
    named = ("QUEEN", "QUEEN_MODEL") if by_name else ()
    # The manager's model is a line of its own once you pressed one there; until then it is what its program's Workers run.
    kept = {**previous, **({} if "profile" in want or place("manager", chosen["manager"]) == "mac" else store.block(profile))}
    manages = {k: v for k, v in kept.items() if k.startswith("MANAGER_MODEL_")}
    manages |= {k: v for k, v in lines("manager", chosen["manager"]).items() if k.startswith("MANAGER_MODEL_")} if managed else {}
    # (each profile as it runs now, and what its tracked file alone says: where an option's private lines are)
    running = {p["id"]: store.values(p["id"], KEYS) for p in now["profiles"]}
    tracked = {p["id"]: store.shell_values([store.read(store.files(p["id"])[0])], KEYS) for p in now["profiles"]}
    for part in PARTS:
        choice = chosen[part]
        if first(part, choice) == "other":  # set by hand: keep whatever the block already says for this part
            keys = HANDS_KEYS if part == "hands" else MANAGER_KEYS if part == "manager" else \
                [k for o in PARTS[part]["options"] for k in o["env"]] + ["QUEEN_EFFORT"]
            block.update({k: v for k, v in store.block(target).items() if k in keys})
            continue
        own = {**(unticked if part == "hands" else {}), **lines(part, choice)}
        if part == "manager":
            own = {**{k: v for k, v in own.items() if not k.startswith("MANAGER_MODEL_")}, **manages}
        for key in [k for k in own if k.startswith("WORKER_MODEL_") and not own[k]]:
            if plain.get(key) and not any(o.get("exact") == plain[key] for o in PARTS["hands"]["options"]):
                del own[key]  # (a model named by hand that no row has: it stays, as your own lines do)
        for row in (catalog.option("hands", i) for i in choice["use"]) if part == "hands" else ():
            key = f"WORKER_MODEL_{catalog.HARNESS_ENV.get(row.get('harness', ''), '')}"
            if row["where"] == "plan" and row.get("exact") and not own.get(key) and (previous.get(key) or row["harness"] in pressed) \
                    and (not plain.get(key) or key in own):
                own[key] = row["exact"]  # (named once, or pressed now: by its name, so a later version's list moves nothing)
        if part == "talk" and own.get("TTS") in ("xai", "xai_plan") and env.get("SMALL_MAC_TIER") in ("8", "16"):
            own["TTS_FALLBACK"] = "mac_say"
        if part == "mind" and own.get("QUEEN_FALLBACK") == "local" != plain.get("QUEEN_FALLBACK") and tracked[target].get("SMALL_MAC_TIER"):
            own["QUEEN_FALLBACK"] = ""  # (as at setup: a small Mac cannot run the full local backup)
        grok = part == "talk" and catalog.option(part, choice["id"])["env"]["TTS"] in grok_voices.ROUTES
        automatic_voice = part == "talk" and tracked[target].get("TTS") == "auto"
        fixed_voice = automatic_voice and ("talk" in want or "TTS" in store.block(target)
                                         or first(part, choice) != first(part, defaults[target][part])
                                         or grok and saved.get("grok_voice", grok_voices.EVE) != grok_voices.EVE)
        # (a small Mac's hearing follows what it keeps up with, or its key, until you press one: core/which_hearing.py)
        small_ears = part == "listen" and bool(tracked[target].get("SMALL_MAC_TIER"))
        if part == "talk" and automatic_voice and not fixed_voice:
            own = {}  # An unrelated setting must not turn the automatic voice into a saved choice.
        elif small_ears and "listen" not in want:
            own = {k: v for k, v in previous.items() if k in own}
        elif part not in ("hands", "manager") and not fixed_voice and not small_ears and first(part, choice) == first(part, defaults[target][part]):
            # The profile's own option: its lines are the shipped profile's, so an update to them is followed; only the
            # thinking effort is yours, and a plan's name (an option chosen elsewhere carries its lines from the catalog).
            own = {k: v for k, v in own.items() if k == PARTS[part].get("effort") or part == "mind" and k in named}
        if part == "talk" and choice["id"] == "phonon" and (not automatic_voice or fixed_voice):
            written = plain.get("TTS_VOICE", "") if plain.get("TTS") == "phonon" else ""  # (a line of their own hand)
            picked = saved.get("phonon_voice", "")
            own["TTS_VOICE"] = choice.get("voice") or (picked if "TTS_VOICE" in previous else written) or picked or written
        if grok and (not automatic_voice or fixed_voice):
            voice, through = choice.get("voice") or grok_voices.stays(plain, previous, running[target], saved), own.get("TTS_THROUGH", "")
            if part in want and not through and grok_voices.gone(voice or grok_voices.EVE, saved):
                return no(f"Grok no longer has {grok_voices.name(voice or grok_voices.EVE)}.")
            if voice:
                own["TTS_VOICE"] = grok_voices.spoken(voice, through)  # (theirs, also on a row that is the profile's own)
        # (your own lines stay in force as they are; the ones the page keeps for you are written as they are, empty too)
        hand, found = private_lines(part, choice, target, plains, running, tracked, saved)
        wanted = {**own, **hand}
        if part == "manager" and first("hands", chosen["hands"]) != "other":
            # Unset, the manager is the first Worker's harness at that Worker's effort: a choice equal to that says nothing.
            if wanted["MANAGER_PROFILE"] == lines("hands", chosen["hands"])["WORKER_PROFILE"]:
                wanted["MANAGER_PROFILE"] = ""
            levels = {models.program(i): level for i, level in chosen["hands"].get("effort", {}).items() if i in chosen["hands"]["use"]}
            program = models.program(choice["id"])
            follows = levels.get(program) or unticked.get(f"WORKER_EFFORT_{catalog.HARNESS_ENV.get(wanted['MANAGER_PROFILE'])}") \
                or (catalog.option("manager", program) or {}).get("effort", "")
            if wanted["MANAGER_EFFORT"] == follows:
                wanted["MANAGER_EFFORT"] = ""
        block.update({k: v for k, v in wanted.items() if plain.get(k, "") != v or k in named})
        if fixed_voice:
            block["TTS"] = wanted["TTS"]  # Even a choice equal to today's default stays the person's choice.
        if small_ears:
            block.update({k: wanted[k] for k in own})  # (the same)
            if "listen" in want and choice["id"] == "whisper":
                which_hearing.forget()  # (picked again: tried again)
        block.update(found)
    left = leaving(target, chosen, running)
    base, machine, own = store.files(target)
    machine_plain = store.shell_values([store.read(base), store.split(store.read(machine))[0]], KEYS)
    mine = dict(store.machine_block())
    if "telegram" in want:
        mine.pop("TELEGRAM", None)
        if bool(want["telegram"]) != (machine_plain.get("TELEGRAM", "") != "off"):
            mine["TELEGRAM"] = "on" if want["telegram"] else "off"
    if "phone" in want:  # calling from the phone: the page's two doors on this Mac's name (./vx opens them at its start)
        on = None
        if want["phone"]:  # (its network remembered: the doors stay shut on any other)
            where = runtime.phone_address()
            if not where["ip"] or not where.get("network"):
                return no("This Mac is not on a network your phone could reach it on right now.")
            on = {"VX_LAN_ORIGIN": where["page"], "VX_LAN_LIVEKIT_URL": where["call"], "VX_LAN_NETWORK": where["network"]}
        phone_lines(mine, on, plain)
    if "fast" in want:  # (fast replies of one model on a subscription, for chat or for the Workers: this Mac's line)
        asked_for = want["fast"] if isinstance(want["fast"], dict) else {}
        row = catalog.option(asked_for.get("part"), str(asked_for.get("id"))) if asked_for.get("part") in models.RUN else None
        if not row or row["where"] != "plan" or not models.exact(asked_for["part"], row) or type(asked_for.get("on")) is not bool:
            return no("That choice does not exist.")
        line, one = models.fast_line(asked_for["part"], row), models.exact(asked_for["part"], row)
        fast = [m for m in env.get(line, "").split(",") if m and m != one] + [one] * asked_for["on"]
        mine.pop(line, None)
        if fast:
            mine[line] = ",".join(fast)
    if keys_off is not None:  # (a key Light does not load: this Mac's line, read by vx and the page)
        mine.pop("KEYS_OFF", None)
        if keys_off:
            mine["KEYS_OFF"] = keys_off
    # A subscription with more than one model for chat: the one you chose last there is this Mac's line, whatever profile
    # you were on, so her chat goes on with that one when it comes back to it (settings/minds.py). None: its first row.
    mind = (catalog.option("mind", first("mind", chosen["mind"])) or {}).get("env") or running[target]
    for provider in models.MINDS:
        line = models.mind_line(provider)
        on = next((e for e in (mind, env) if e.get("QUEEN") == provider), {})
        last = models.chosen_mind(provider, {line: on.get("QUEEN_MODEL") or env.get(line, "")})["env"]["QUEEN_MODEL"]
        mine.pop(line, None)
        if last != models.chosen_mind(provider, {})["env"]["QUEEN_MODEL"]:
            mine[line] = last
    if not hers["module"] and want.get("feelings"):  # the one case that is a profile line: the module itself, on
        mine["FEELINGS"] = hers["nature"]

    before = {own: store.read(own), machine: store.read(machine)}
    after = {own: store.join(store.split(before[own])[0], block), machine: store.join(store.split(before[machine])[0], mine)}
    changed = target != profile or any(before[f] != after[f] for f in before)
    # (what changed, by name: never a value; fast replies in chat are her mind's own, and a call takes them on as it does)
    asked = ", ".join(sorted({"mind" if name == "fast" and want["fast"].get("part") == "mind" else name for name in want} | back))
    if "mind" in want and onto[0].get("where") == "plan":
        from core import accounts as found
        found.retry(account_of(onto[0]["needs"]))
    for part in {"listen", "talk"} & set(want):
        if route := plan_route(part, catalog.option(part, chosen[part].get("id", "")) or {}):
            plans.forget(route, part)
    if restart and not changed and set(want) <= {"talk"} and target == profile:  # (only the page's own switch moved)
        runtime.apply_when_idle(target, asked)
        return {"ok": True, "state": show()}
    if changed:
        for file, text in after.items():
            store.write(file, text)
        if restart and set(want) <= {"talk"} and target == profile:
            runtime.apply_when_idle(target, asked)
            return {"ok": True, "state": show()}
        if set(want) <= {"talk"} and target == profile:
            # Her voice alone: a call and Telegram read it from these files when they change (speech/live.py), so the
            # next words she says are in it. Nothing restarts and nothing waits for a call to end (a voice that
            # changed only after the call felt like a bug). What it needs was checked above.
            store.remember(lambda s: [keep_left(s, target, left)] + [remember_choice(s, part, chosen[part]) for part in PARTS if part in want])
            return {"ok": True, "state": show()}
        checked = runtime.vx("ready", target, timeout=180)
        if not runtime.ran(f"checking {target} before switching over", checked):
            # Nothing was stopped, and the files are put back as they were. Why, in vx's own words, is in her settings
            # log; the page says what did not change.
            for file, text in before.items():
                store.write(file, text)
            names = {p["id"]: p["name"] for p in now["profiles"]}
            if checked.returncode == probe.NOT_THERE:  # (her mind's provider has no such model there)
                return no(not_deployed(chosen["mind"], now["choices"]["mind"], names.get(profile, profile) if target != profile else ""))
            if target != profile:
                return no(f"Nothing changed: {names.get(target, target)} cannot start on this Mac right now, so Viventium AI "
                          f"stays on {names.get(profile, profile)}.")
            return no("Nothing changed: that choice cannot start on this Mac right now, so Viventium AI keeps what it had.")
        if not hers["module"] and want.get("feelings"):  # (over a mood kept from before, as a backup of another Mac
            control = feeling(mine).control                # brings one: its own personality and its pause would win over
            control("resume")                              # what was picked and switched on here)
            if "nature" in want or store.remembered().get("nature") in NATURES:
                control("nature", hers["nature"])
                store.remember(lambda saved: saved.pop("nature", None))  # (hers from here on: her feelings keep it)
        runtime.apply_when_idle(target, asked)
        store.remember(lambda s: keep_left(s, target, left))
    decided(pressed)
    ran = chat_chosen(saved, profile, env) if {"mind", "profile"} & set(want) else {"id": "other"}  # (left now, to come back to)
    if not managed:
        chosen["manager"] = {**chosen["manager"], "follows": True}

    def keep(s):
        if chosen["mind"]["id"] != now["choices"]["mind"]["id"]:
            s["mind_chosen_at"] = time.time()
        remember_choice(s, "mind", ran)
        for part in PARTS:
            if part in want or "profile" in want and part not in stands_in_for:
                remember_choice(s, part, chosen[part])
        if ticks:
            s["workers"] = ticks
    store.remember(keep)
    return {"ok": True, "state": show()}
