"""Her settings: a small application of its own.

    catalog.py   what can be chosen (data: parts, providers, models, plain words)
    models.py    newer models of its rows, beside it
    store.py     where a choice is kept (a marked block in the private profile files; her own small memory)
    runtime.py   the adapter to what runs (vx, Keychain, sign-ins, a restart that waits for a calm moment)
    service.py   the two calls the page makes: show() and apply()
    samples.py   a short recording of each voice, to hear before choosing

The page is call/ui/app/settings; it talks to this through one route (call/ui/app/api/settings).
"""


# Sign-ins whose page asks for a code that stands in its link: setup opens no other (core/grok_sign_in.login browser_only), and
# its window says what is left to do there.
CODE_FILLED = {"grok_mind"}


def setup_catalog():
    """Chat capability for the installer before any account checks. This never confirms sign-in."""
    from .catalog import PARTS, setup_accounts

    plans = {item["needs"] for item in PARTS["mind"]["options"] if item["where"] == "plan"}
    return [dict(row, carriesMind=row["connect"] in plans, **({"codeFilled": True} if row["connect"] in CODE_FILLED else {}))
            for row in setup_accounts()]


from settings import models  # noqa: E402,F401  (its rows join the catalog's before anyone reads them)
