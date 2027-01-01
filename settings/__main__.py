"""python -m settings show | apply < JSON | menu [apply < JSON] | applier | sample [voice] | install ID | recognize
                      | phone-off | own-sign-in NAME | worker-sign-in NAME | setup-accounts [voice] | setup-hear ID VOICE
                      | subconscious show|apply | scheduling show|apply | prompts show|apply   (the pages of their own)"""
import contextlib
import json
import os
import signal
import sys

if sys.argv[1:2] not in (["subconscious"], ["scheduling"], ["prompts"], ["orbit"], ["suggestions"]):  # (these need only their own module)
    from settings import runtime, service

action = sys.argv[1] if len(sys.argv) > 1 else "show"
if action == "help":
    from core import help as cards
    try:
        print(json.dumps(cards.page(json.load(sys.stdin))))
    except cards.Refused as e:
        print(json.dumps({"error": str(e)}))
elif action == "applier":
    runtime.applier()
elif action == "first-run-key":  # the native window, before the page is running
    name = sys.argv[2] if len(sys.argv) > 2 else "OPENAI_API_KEY"
    why = runtime.first_run_key(sys.stdin.read(301).strip(), os.environ, name, *sys.argv[3:4])
    if why:
        print(why)
        sys.exit(1)
    print("API key saved.")
    with contextlib.suppress(Exception):  # (the key is saved, whatever this look says)
        if service.speaks_with(name, os.environ):
            print("voice")  # (the window starts her again behind it: her agent took its keys when it started)
elif action == "setup-accounts":
    from core import later
    later.stands_back()  # (its check asks their AI through LiveKit, which loads it at its top, and no sound is unpacked: settings/probe.py)
    rows = service.setup_accounts(os.environ, switches=True)  # (the setup window's own look: its switches)
    if sys.argv[2:3] != ["voice"]:
        print(json.dumps(rows))
        sys.exit(0)
    voice = None
    with contextlib.suppress(Exception):  # (the accounts are said, whatever the voice's own look meets)
        voice = service.setup_voice(rows, os.environ)
    print(json.dumps({"accounts": rows, "voice": voice}))
elif action == "setup-hear":  # (the recording that row plays)
    print(service.setup_hear(*sys.argv[2:4]))
elif action == "plan-found":  # (vx plan_found)
    sys.exit(0 if service.plan_found(os.environ) else 1)
elif action == "setup-connect":
    if sys.argv[3:] not in ([], ["--another"]) or len(sys.argv) < 3:
        sys.exit(1)
    state = service.setup_connect(sys.argv[2], another=bool(sys.argv[3:]), found=(found := []))
    if sys.argv[2] == "chatgpt_mind":
        print(json.dumps({"state": state, **({"found": True} if found else {})}))
    else:
        print("signed_in" if state == "connected" else state)
        with contextlib.suppress(Exception):  # (signed in, whatever this look says; as for a key above)
            if state == "connected" and service.speaks_with(sys.argv[2], os.environ):
                print("voice")
    sys.exit(0 if state == "connected" else 1)
elif action == "setup-terminal":
    if len(sys.argv) > 3 or not sys.stdin.isatty():
        sys.exit(1)
    choice = service.setup_terminal(os.environ, sys.argv[2] if len(sys.argv) == 3 else None, sys.stdin, sys.stderr)
    if not choice:
        sys.exit(1)
    print(choice)
elif action == "goes-on":  # (vx next_plan: the mind this profile runs on, from its environment)
    sys.exit(0 if service.goes_on({"where": "plan", "env": {"QUEEN": os.environ.get("QUEEN", "")}}, os.environ) else 1)
elif action == "keep-models":  # (vx, before a start: 0 when it wrote a line this start has to read)
    late = sys.argv[2:3] == ["late"]  # (the first setup, right before she starts)
    if late:
        service.hear_late()
    joined = service.join_workers() if late else service.look_for_workers()
    sys.exit(0 if service.keep_models() or joined else 1)
elif action == "join-workers":  # (the first setup's window, she being ready: an account connected meanwhile)
    service.join_workers(up=True, wait=True)  # The window does not wait for this check. It can wait for a save.
elif action == "workers-later":  # (one connected since: behind a look at Settings, and by itself in a quiet hour)
    service.workers_later(sys.argv[2:3] == ["quiet"])
elif action == "account-off":  # (vx first_choice: 0 when this Mac's own sign-in is switched off in Accounts)
    sys.exit(0 if sys.argv[2] in service.turned_off() else 1)
elif action == "setup-mind":
    if len(sys.argv) > 2:  # Done, while she already runs
        signal.alarm(5)
        sys.exit(0 if service.chat_follows(sys.argv[2]) == sys.argv[2] else 1)
    sys.exit(0 if service.choose_chat(os.environ) else 1)
elif action == "chat-follows":  # (the first setup's window: the accounts are others now, and she runs)
    signal.alarm(service.FOLLOW_MOST)  # (one that hangs ends here: the window asks again)
    print(service.chat_follows())
elif action == "own-sign-in":  # a sign-in Light makes itself, from start to end (the page starts it: runtime.sign_in)
    sys.exit(0 if runtime.own_sign_in_done(sys.argv[2] if len(sys.argv) > 2 else "") else 1)
elif action == "claude-sign-in":
    sys.exit(0 if runtime.claude_sign_in(float(sys.argv[2])) else 1)
elif action == "worker-sign-in":  # a harness's own login whose end is its only answer (the page starts it: runtime.sign_in)
    sys.exit(0 if runtime.worker_sign_in_done(sys.argv[2]) else 1)
elif action == "end-sign-in":  # an added account's sign-in, ended if still unfinished after its time (runtime)
    runtime.end_sign_in(sys.argv[2], sys.argv[3], float(sys.argv[4]))
elif action == "check-chat-plan":
    service.check_chat_plan()
elif action == "chatgpt-connect":
    sys.exit(0 if runtime.finish_chatgpt(sys.argv[2], jobs=sys.argv[3:] == ["jobs"]) else 1)
elif action == "install":  # one thing this Mac lacks, from start to end (settings/install.py)
    from settings import install
    sys.exit(install.run(sys.argv[2] if len(sys.argv) > 2 else ""))
elif action == "brought":  # vx's own download of a model, its lines on stdin (vx model_beside)
    from settings import install
    install.brought(sys.argv[2], int(sys.argv[3]))
elif action == "recognize":  # at each start (vx up): photo and video models already here, proved with no download
    from settings import install
    for item in install.recognize():
        print(f"{install.name(item)} was already on this Mac: its files are checked, and it is ready.", flush=True)
elif action in ("subconscious", "scheduling", "prompts"):  # a page of its own: its own two calls
    import importlib
    page = importlib.import_module(f"settings.{action}")
    print(json.dumps(page.apply(json.load(sys.stdin)) if sys.argv[2:3] == ["apply"] else page.show()))
elif action == "suggestions":
    from settings import suggestions
    if sys.argv[2:] == ["icons"]:
        print(json.dumps(suggestions.icons(set(json.load(sys.stdin)))))
    elif sys.argv[2:] == ["sites"]:
        import signal
        # Let the private snapshot unwind even if the page server times out.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
        if os.getpriority(os.PRIO_PROCESS, 0) < 10:
            os.setpriority(os.PRIO_PROCESS, 0, 10)
        try:
            answer = json.dumps(suggestions.browser_sites())
        except Exception:  # A history error can contain the address itself. Never print its traceback.
            answer = "[]"
        print(answer)
    else:
        watch = {}
        print(json.dumps({"body": suggestions.show(watch), "watch": watch}))
elif action == "orbit":  # the open conversation shortcut, read only
    from settings import orbit
    print(json.dumps(orbit.show(sys.argv[2])))
elif action == "menu":  # the menu bar's panel (tools/menubar/main.swift): what it shows, or one change from it
    print(json.dumps(service.menu_apply(json.load(sys.stdin)) if sys.argv[2:3] == ["apply"] else service.menu()))
elif action == "phone-off":  # ./vx restore: calling from the phone off until it is paired on this Mac again (no restart)
    if service.phone_off():
        print("Calling from your phone is off: its pairing never travels in a backup. Turn it on and pair it again in "
              "Settings, Channels, Phone.")
elif action == "sample":
    from settings import samples
    samples.main(sys.argv[2:])
else:  # (with the files its last look read, for the page's server: it answers from that look until one changes)
    print(json.dumps({**(service.apply(json.load(sys.stdin)) if action == "apply" else service.show()),
                      "watch": runtime.watched()}))
