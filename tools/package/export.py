#!/usr/bin/env python3
"""Export the product from a private Git checkout without copying its history or runtime."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
ROOT_FILES = {".gitignore", ".python-version", "pyproject.toml", "uv.lock", "vx", "LICENSE", "SECURITY.md", "README.md", "CHANGELOG.md",
              "CONTRIBUTING.md", "CODE_OF_CONDUCT.md"}
COMMUNITY = {".github/pull_request_template.md", ".github/ISSUE_TEMPLATE/config.yml", ".github/ISSUE_TEMPLATE/bug_report.yml",
             ".github/ISSUE_TEMPLATE/idea.yml"}  # (GitHub reads these by name; the rest of .github stays out)
DOCS = {"docs/licences.md", "docs/dependencies.csv", "docs/distribution.md", "docs/downloads.md", "docs/notices/LobeHub-MIT.txt",
        "docs/notices/Project-Viventium-FSL.txt", "docs/notices/Viventium-LibreChat-fork-MIT.txt",
        "docs/notices/Viventium-Feelings-Apache-2.0.txt", "docs/notices/Ashima-Arts-simplex-noise-MIT.txt",
        "docs/notices/emojilib-MIT.txt", "docs/notices/mediabunny-MPL-2.0.txt",
        # (the notices of the copied parts: docs/licences.md)
        "docs/install.md"}  # (the README and the install guide are written for the public; their pictures: BINARY)
WORKER_TOOLS = {"tools/grok-build-pin.json", "tools/grok-worker-auth", "brain/keychain-guard/security"}
IPHONE_PROJECT = {
    "ios/.gitignore", "ios/README.md", "ios/Light.xcodeproj/project.pbxproj",
    "ios/Light.xcodeproj/project.xcworkspace/contents.xcworkspacedata",
    "ios/Light.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved",
    "ios/Light.xcodeproj/xcshareddata/xcschemes/Light.xcscheme", "ios/LightCore/Package.swift",
    "ios/Light/PrivacyInfo.xcprivacy",
    "ios/Light/Info.plist", "ios/Light/Sources/Settings.bundle/Root.plist",
}
# (the phone's build tools, each read whole: build-device.sh keeps its execute bit, recovery_stats.py is what the build
# runs, test_recovery_stats.py is the offline check ios/README.md tells the builder to run)
IPHONE_TOOLS = {"ios/tools/build-device.sh", "ios/tools/recovery_stats.py", "ios/tools/test_recovery_stats.py"}
# (the relay server's guide and build, where ios/README.md sends a self-hosted operator; each read whole; never in the app)
RELAY_SERVER = {f"tools/companion-relay/{name}" for name in (
    "README.md", "broker.py", "prepare.py", "quota.py", "requirements.txt", "test_service.py")}
IPHONE_SWIFT = {"ios/Light/Sources", "ios/LightCore/Sources/LightCore", "ios/LightCore/Tests/LightCoreTests"}
# The phone's test harness stays in the development checkout: the trial file, the app tests that drive it, their target
# in the project, and every DEBUG branch (public_phone). A Release build compiles the same code from either source.
PHONE_TRIAL = "ios/Light/Sources/PhoneTrial.swift"
TEST_TARGET = re.compile(rb"^(\t+)AA0{20}2[0-9A]\b[^\n]*(?:,|;|\{\n(?s:.*?)^\1\};)\n", re.M)  # (its objects and each mention of them)
EMPTY_SECTION = re.compile(rb"/\* Begin (\w+) section \*/\n/\* End \1 section \*/\n\n")
TESTABLE = re.compile(rb"\n *<TestableReference\b.*?</TestableReference>", re.S)
PRIVATE_PART = re.compile(rb"<!-- private -->\n.*?<!-- end private -->\n", re.S)
PHONE_HARNESS = re.compile(rb"PhoneTrial|TrialWatch|LightUITests|RealPhoneTests|VIV_(?!FRESH_RTP\b)[A-Z]|"
                           rb"^\s*#(?:else)?if\b.*\bDEBUG\b|<!-- (?:end )?private -->")
SOUL_MODULES = {"call/ui/lib/soul/bodies/colin27.glb", "call/ui/lib/soul/bodies/brie-coat.webp"} | {f"call/ui/lib/soul/{module}.js" for module in (
    "art-format", "bodies/art", "bodies/brie", "bodies/catalog",
    "bodies/common", "bodies/field", "bodies/index", "expression", "forces",
    "palette", "places", "presence", "state", "world", "corona",
    "bodies/dot", "bodies/face", "bodies/filament", "bodies/tree", "bodies/brain", "bodies/brain-signals",
    "filament/activity-performance", "filament/atlas-particle-field", "filament/atlas-studies",
    "filament/field-expression", "filament/form-studies", "filament/face-states", "filament/presence-geometry",
)}
CATALOG = "call/ui/lib/soul/bodies/catalog.js"
PRIVATE_BODIES = re.compile(rb"  // private: .*?  // end private\n", re.S)  # (a body for this Mac alone, in bodies/private)
PRODUCT = {"brain", "call", "chat", "core", "life-template", "settings", "speech"}
PROFILES = {"cloud", "hybrid", "local", "small-8", "small-16", "small-24"}
TEXT_SUFFIXES = {".css", ".csv", ".env", ".example", ".json", ".lock", ".md", ".mjs", ".patch",
                 ".py", ".rb", ".sh", ".svg", ".swift", ".toml", ".ts", ".tsx", ".txt", ".yaml"}
SPEAKERS = "|".join(map(re.escape, json.loads((ROOT / "core/phonon_voices.json").read_text())))
BINARY = re.compile(
    r"core/hearing\.wav|"
    r"call/ui/public/reactions/(?:heart|laugh|night|party|thanks|thinking|wave|wow|yes)\.gif|"
    r"call/ui/(?:lib/soul/bodies/(?:colin27\.glb|brie-coat\.webp)|app/icon\.png|fonts/(?:CommitMono-(?:400|700)-(?:Italic|Regular)\.otf|"
    r"InterTight-Variable\.woff2|PublicSans-Variable\.ttf)|public/(?:"
    rf"marks/(?:viventium-logo\.png|v-glass\.webp)|samples/(?:alloy|chatterbox|eve|phonon|phonon-(?:{SPEAKERS}))\.wav))|"
    r"speech/sounds/(?:chatterbox-turbo-8bit-default|xai-eve)/(?:chuckle|gasp|laugh|sigh)-[1-6]\.wav|"
    r"ios/Light/Sources/Assets\.xcassets/(?:"
    r"AppIcon\.appiconset/AppIcon-1024|Glass\.imageset/Glass|Mark\.imageset/Mark)\.png|"
    r"docs/images/[a-z0-9-]+\.(?:jpg|png)|tools/(?:menubar/icon|package/drag-window)\.webp"
)
RUNTIME_DIRS = {".git", ".github", ".next", ".venv", ".build", "__pycache__", "backups", "exports",
                "logs", "models", "node_modules", "private", "screenshots", "sessions", "state"}
EMAIL = re.compile(rb"(?<![\w@])([a-z0-9][a-z0-9._%+-]*@[a-z0-9.-]+\.[a-z]{2,})(?![\w.-])", re.I)
PATH_OR_CHAT = re.compile(rb"(?<![\w.])/(?:Us" rb"ers|ho" rb"me)/[\w.-]+/|(?:co" rb"dex://|cla" rb"ude\.ai/chat/)")
# What the phone project must never carry (ios/): a device id, a signing team (the builder passes theirs at build time,
# ios/README.md), or an address at a named host outside the reviewed public sites and the reserved test names.
DEVICE_ID = re.compile(rb"(?<![0-9A-Fa-f])0000[0-9A-Fa-f]{4}-[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")
SIGNING_TEAM = re.compile(rb"(?:DEVELOPMENT_TEAM|DevelopmentTeam)\s*=\s*\"?[A-Z0-9]{10}\b")
URL_HOST = re.compile(rb"[a-z][a-z0-9+.-]*://(?:[^/\s@\"'<>]*@)?([A-Za-z0-9.-]+)", re.I)
TEST_HOSTS = (b"example", b"test", b"local", b"localhost", b"invalid", b"internal", b"lan")  # (RFC 2606, 6761, 6762)
PUBLIC_HOSTS = (b"example.com", b"example.org", b"example.net", b"apple.com", b"github.com", b"livekit.io", b"sil.org",
                b"viventium.ai")


def private_host(value):
    """A named host in an address that is neither a reserved test name nor a reviewed public site."""
    for found in URL_HOST.findall(value):
        host = found.rstrip(b".").lower()
        labels = host.split(b".")
        if (len(labels) < 2 or not all(re.fullmatch(rb"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label) for label in labels)
                or labels[-1].isdigit()):
            continue  # (a bare name, a number address or a malformed name a test feeds in: not a site)
        if labels[-1] in TEST_HOSTS or any(host == site or host.endswith(b"." + site) for site in PUBLIC_HOSTS):
            continue
        return True
    return False


APPROVED_ADDRESSES = {
    "call/ui/fonts/CommitMono-OFL.txt": {b"eigi0088" b"@gmail.com"},  # copyright notice
    "brain/night.py": {b"night" b"@viventium.invalid"},  # synthetic record source
    "tools/menubar/main.swift": {b"uBlock0" b"@raymondhill.net"},  # the public id of a browser extension, not an address
    "brain/patches/xperfect-0058-a-failure-reason-keeps-no-e-mail-address-id-or-token.patch":
        {b"pat.quill" b"@example.invalid"},  # the made-up address its own test redacts
    "brain/patches/xperfect-0064-what-the-programs-offer.patch":
        {b"one" b"@example.test", b"two" b"@example.test"},  # made-up accounts of its own test, never kept by it
    "brain/patches/xperfect-0076-a-chosen-model-that-is-gone.patch":
        {b"one" b"@example.test", b"two" b"@example.test"},  # the same two, in its own test
}
APPROVED_PATHS = {  # made-up paths in a patch's own test, kept byte for byte so the patch still applies
    "tools/companion-relay/README.md": {b"/ho" b"me/data/"},  # the relay host's own storage mount, no person's folder
    "brain/patches/xperfect-0041-a-failed-workers-own-reason-beside-its-class.patch": {b"/Us" b"ers/someone/"},
    "brain/patches/xperfect-0044-a-claude-worker-that-links-no-file-delivers-the-files-its-tools-wrote.patch": {b"/Us" b"ers/synthetic/"},
    "brain/patches/xperfect-0058-a-failure-reason-keeps-no-e-mail-address-id-or-token.patch": {b"/Us" b"ers/synthetic-person/"},
    "brain/patches/xperfect-0064-what-the-programs-offer.patch": {b"/Us" b"ers/someone/"},
    "brain/patches/xperfect-0078-each-program-keeps-its-own-sign-in.patch": {b"/ho" b"me/.codex/"},  # a search pattern of its test
}
APPROVED_NAME_LINES = {  # the maker's own lines, by the SHA-256 of each exact line: the name passes there and nowhere else
    "README.md": {
        "e0ef61dbc99841a1454f7a4a7c21dda49ee7314cc645113c1db0e5213eb1b859",  # the "Made by" heading
        "0903093db3012d40d497bb13203592a46dbb3ac7fa3e9617839f3fbc6a2a9114",  # its links, line 1 of 3
        "2533c47f8ca63a26ebc86b3109a2d9e06890a023fdd076ed11d58ff815cae12e",  # line 2
        "7329411fe4b6083c74573fcb6bd4a282ceb8df1e8376b5114f878a156dd3b011",  # line 3
    },
}
# The public words check lives only in the development checkout; an export of an export says it is not run.
WORDS_CHECK = ROOT / "tests" / "probes" / "r52_public_docs.py"
APPROVED_FINDINGS = {  # a secret scan's hit on a made-up value in a patch's own test: (file, rule, line): the value
    ("brain/patches/xperfect-0041-a-failed-workers-own-reason-beside-its-class.patch", "generic-api-key", 144):
        b"token=" b"abcdef123456",
}


def selected(name, *, payload):
    path = PurePosixPath(name)
    head = path.parts[0]
    if name in ROOT_FILES or name in DOCS or name in WORKER_TOOLS or name in COMMUNITY or name.startswith("docs/images/"):
        return True
    if not payload and name.startswith("speech/sounds/") and name.endswith(".wav"):
        return False  # (research and build clips: the runtime never plays them, so the public source does not carry them)
    if (set(path.parts) & RUNTIME_DIRS or any(part.startswith(("state-", ".next-")) for part in path.parts)
            or name.endswith((".local.env", ".env.local"))):
        return False
    if head == "ios":  # Xcode builds the phone separately. Keep user settings and signing data out.
        return not payload and name != PHONE_TRIAL and (
            name in IPHONE_PROJECT | IPHONE_TOOLS or BINARY.fullmatch(name) is not None or
            (path.suffix == ".swift" and path.parent.as_posix() in IPHONE_SWIFT) or
            (name.startswith("ios/Light/Sources/Assets.xcassets/") and path.name == "Contents.json"))
    if head == "profiles":
        return name == "profiles/resources.tsv" or (
            len(path.parts) == 2 and path.suffix == ".env" and path.stem in PROFILES)
    if head in PRODUCT:
        return name != "brain/xperfect" and not name.startswith("brain/xperfect/") and name != "call/ui/README.md"
    return name == "tools/nearby/main.swift" or name.startswith(("tools/media/", "tools/menubar/", "tools/desktop/", "tools/system/")) or (
        not payload and (name.startswith("tools/package/") or name in RELAY_SERVER)
    )


def public_phone(name, contents):
    """A phone file as the public source carries it: without the test harness. The compiler's own rule decides what a
    DEBUG branch is, through Apple's unifdef; Swift's one word it does not know is spelled its way and back."""
    if name.endswith(".swift"):
        cut = subprocess.run(["unifdef", "-t", "-UDEBUG"], input=contents.replace(b"#elseif", b"#elif"),
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if cut.returncode not in (0, 1):
            raise SystemExit(f"The DEBUG branches could not be cut: {name}")
        contents = cut.stdout.replace(b"#elif", b"#elseif")
    elif name.endswith(".pbxproj"):
        contents = EMPTY_SECTION.sub(b"", TEST_TARGET.sub(b"", contents))
    elif name.endswith(".xcscheme"):
        contents = TESTABLE.sub(b"", contents)
    elif name.endswith(".md"):
        contents = PRIVATE_PART.sub(b"", contents)
    left = [str(n) for n, line in enumerate(contents.splitlines(), 1) if PHONE_HARNESS.search(line)]
    if left:
        raise SystemExit(f"The phone's test harness is still in {name}, lines {', '.join(left[:20])}")
    return contents


def identities():
    configured_name = subprocess.run(["git", "-C", str(ROOT), "config", "--get", "user.name"],
                                     capture_output=True, text=True).stdout
    import pwd
    account = pwd.getpwuid(os.getuid()).pw_name  # (the account's own name, never the last part of whatever HOME is)
    names = {account, ROOT.owner(), *configured_name.split()} - {"root", "admin", "runner", "user"}
    return {name.encode() for name in names if len(name) > 2}


def identity_failures(tree, names):
    """Locations in the tree that hold an address, a private path or one of the names. A line APPROVED_NAME_LINES
    names, byte for byte, may hold a name; its addresses and paths are still checked. In the page built at export
    (BUILT_PAGE: minified libraries) a name counts as a whole word only: a library's own longer word that begins like
    a name is not one; the name alone, in any case, still is. The libraries in it (PAGE_LIBRARIES) name their makers with
    their addresses, in the licence texts too: these pass there, and there alone; a private path or a name does not."""
    private_name = re.compile(rb"\b(?:" + b"|".join(map(re.escape, names)) + rb")\w*\b", re.I) if names else None
    whole_name = re.compile(rb"\b(?:" + b"|".join(map(re.escape, names)) + rb")\b", re.I) if names else None
    failed = []
    for file in sorted(tree.rglob("*")):
        if not file.is_file():
            continue
        name = file.relative_to(tree).as_posix()
        names_here = whole_name if name.startswith(BUILT_PAGE + "/") else private_name
        raw = file.read_bytes()
        if BINARY.fullmatch(name):
            raw = b"\n".join(re.findall(rb"[\x20-\x7e]{8,}", raw))
        for line, value in enumerate(raw.splitlines(), 1):
            emails = set(EMAIL.findall(value)) - APPROVED_ADDRESSES.get(name, set())
            emails = {email for email in emails if not re.search(rb"\d@\d", email)
                      and not name.startswith(PAGE_LIBRARIES + "/")}
            name_hit = names_here and names_here.search(value)
            if name_hit and hashlib.sha256(value).hexdigest() in APPROVED_NAME_LINES.get(name, set()):
                name_hit = None
            path_hit = PATH_OR_CHAT.search(value)
            if path_hit and path_hit.group(0) in APPROVED_PATHS.get(name, set()) and not name_hit:
                path_hit = None
            phone = name.startswith("ios/") and (DEVICE_ID.search(value) or SIGNING_TEAM.search(value)
                                                 or private_host(value))
            if path_hit or emails or name_hit or phone:
                failed.append(f"{name}:{line}")
        if PATH_OR_CHAT.search(os.fsencode("/" + name)) or (private_name and private_name.search(os.fsencode(name))):
            failed.append(f"{name} (filename)")
    return failed


def scanner_env():
    return {name: value for name, value in os.environ.items() if not name.startswith("GITLEAKS_")}


BUILT_PAGE = "call/ui/.next"
# Her page is built once here, for the app, in this fixed folder: Next writes the folder it built in into its server
# files, so a build in the checkout or a temporary folder shipped that path (66 files). This one names no one.
PAGE_BUILD = Path("/private/tmp/viventium-page")
PAGE_LEFT_OUT = ("cache", "trace", "types", "standalone")  # (the build's own cache and records: nothing its server reads)
# Next writes keys into the page it builds: a preview (draft mode) signing and encryption key and an action
# (server action) encryption key, made at random. Shipped, every install would share them. The page uses neither feature,
# so the build is given these placeholders, which are no secret, through Next's own key cache and environment; vx gives
# the page server its own action key at every start (start_ui), which Next reads before the built one.
PAGE_PREVIEW = {"previewModeId": "0" * 32, "previewModeSigningKey": "0" * 64, "previewModeEncryptionKey": "0" * 64}
PAGE_ACTION_KEY = "A" * 43 + "="  # (32 zero bytes)


# What the page runs on goes into the built page, so that a first start fetches nothing and needs node alone: Next's own
# server (.next/standalone/server.js) as the program .next/next, and the libraries Next names for it (call/ui/next.config.mjs,
# VX_SHIP_PAGE) in .next/node_modules, where node finds them from there. vx starts it (start_ui), or puts it away.
PAGE_LIBRARIES = BUILT_PAGE + "/node_modules"
PAGE_SERVER = (  # (each text stands once in Next's file, or it has changed and must be read again)
    ("const dir = path.join(__dirname)\n", "const dir = path.join(__dirname, '..')\n"),
    # (it stays in the folder vx starts it in; next.config.mjs, which reads her data home's settings, does not run here)
    ("process.chdir(__dirname)\n", "if (process.env.VX_HOME)\n  require('@next/env').loadEnvConfig("
                                   "path.join(path.resolve(process.env.VX_HOME), 'call', 'ui'))\n"),
    ("process.env.HOSTNAME || '0.0.0.0'", "'127.0.0.1'"),  # (this Mac only, whatever the environment says)
)
# Next names these too, and this page never loads them: its server for a page built by its other builder (TURBOPACK) or with
# React's experimental half, neither of which this one is, and its panel for developers. 2.6 MB, 0.75 packed.
PAGE_NEVER_LOADS = {f"next/dist/compiled/{name}.js" for name in (
    "next-server/app-page-turbo.runtime.prod", "next-server/app-page-experimental.runtime.prod",
    "next-server/app-page-turbo-experimental.runtime.prod", "next-server/pages-turbo.runtime.prod", "next-devtools/index")}
LICENCE_TEXT = re.compile(r"(?:licen[cs]e|notice|copying)(?:[-.](?!js|ts|json)[\w-]+)*", re.I)
NO_LICENCE_TEXT = {"@next/env", "client-only"}  # (their makers put none in the package: docs/licences.md)
PAGE_ENDS = 15  # (seconds the page's server has to end by itself after its trial)
PROGRAM_FILE = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\x7fELF")


def page_runs_on(ui):
    """Put what the built page runs on into it: its server, each library file once under its package's own name, with the
    licence texts that stand on its way, and the list of their sizes vx checks them by."""
    page, alone = ui / ".next", ui / ".next/standalone"
    if not (alone / "server.js").is_file():
        raise SystemExit("The page build wrote no server of its own.")
    server = (alone / "server.js").read_text()
    for old, new in PAGE_SERVER:
        if server.count(old) != 1:
            raise SystemExit("Next's own server file has changed. Read it and PAGE_SERVER again.")
        server = server.replace(old, new)
    (page / "next").write_text("#!/usr/bin/env node\n" + server)
    (page / "next").chmod(0o755)  # (run by its own name, as Next's command is: vx, start_ui)
    folders, told, seen, left = {}, set(), set(), set()
    for file in sorted((alone / "node_modules").rglob("*")):
        if file.is_symlink() or not file.is_file():  # (pnpm's links: each file is carried once, where it really lies)
            continue
        before, _, flat = file.relative_to(alone).as_posix().rpartition("node_modules/")
        package = "/".join(flat.split("/")[:2 if flat.startswith("@") else 1])
        home = f"{before}node_modules/{package}"
        if folders.setdefault(package, home) != home:
            raise SystemExit(f"The page runs on two copies of one library: {package}")
        if flat in PAGE_NEVER_LOADS:
            left.add(flat)
            continue
        with file.open("rb") as head:
            if head.read(4).startswith(PROGRAM_FILE) or file.suffix == ".node":
                raise SystemExit(f"A library of the page is a program: {flat}")
        target = page / "node_modules" / flat
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target)
        for part in Path(flat).parents:
            if part in seen or not part.as_posix().startswith(package):
                continue
            seen.add(part)
            source = ui / f"{before}node_modules" / part
            for text in sorted(source.iterdir()) if source.is_dir() else ():
                if LICENCE_TEXT.fullmatch(text.name) and text.is_file():
                    shutil.copyfile(text, page / "node_modules" / part / text.name)
                    told.add(package)
    if gone := sorted(PAGE_NEVER_LOADS - left):
        raise SystemExit("Next names other files now. Read PAGE_NEVER_LOADS again: " + ", ".join(gone))
    if untold := sorted(set(folders) - told - NO_LICENCE_TEXT):
        raise SystemExit("A library of the page has no licence text: " + ", ".join(untold))
    carried = [page / "next", *sorted(f for f in (page / "node_modules").rglob("*") if f.is_file())]
    (page / "start.files").write_text("".join(f"{f.stat().st_size} {f.relative_to(page).as_posix()}\n" for f in carried))
    print(f"The page brings {len(folders)} libraries: {len(carried)} files, "
          f"{sum(f.stat().st_size for f in carried) / 1e6:.1f} MB.", file=sys.stderr)


def page_answers(ui):
    """The page as a new Mac starts it: by node alone, with no library beside it but its own."""
    shutil.rmtree(ui / "node_modules")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    env = {"PATH": os.environ["PATH"], "PORT": str(port), "VX_ROOT": str(PAGE_BUILD), "NEXT_TELEMETRY_DISABLED": "1"}
    server = subprocess.Popen([str(ui / ".next/next")], cwd=PAGE_BUILD, env=env, stdout=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as said:
                    return said.status == 200
            except OSError:
                if server.poll() is not None:
                    return False
                time.sleep(0.25)
        return False
    finally:
        server.terminate()
        try:
            server.wait(PAGE_ENDS)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


def ship_page(tree):
    """Build the page from the tree's own sources in PAGE_BUILD and put its runtime output into the tree. Nothing that
    names this checkout, this home or the export's folder may ship; the build folder goes either way."""
    ui = PAGE_BUILD / "call/ui"
    # (one folder, one export at a time: a second waits here until the first ends. Every account of this Mac can write
    # beside it, so a link under either name, or a folder that is not ours to remove, stops the export)
    turn = os.open(f"{PAGE_BUILD}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(turn, fcntl.LOCK_EX)
        shutil.rmtree(PAGE_BUILD, ignore_errors=True)
        PAGE_BUILD.mkdir(mode=0o700)
    except BaseException:
        os.close(turn)
        raise
    try:
        shutil.copytree(tree / "call/ui", ui)
        (ui / ".next/cache").mkdir(parents=True)
        (ui / ".next/cache/.previewinfo").write_text(json.dumps({**PAGE_PREVIEW, "expireAt": 4102444800000}))
        env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1", "VX_UPDATE_BUILD": "1", "VX_SHIP_PAGE": "1",
               "NEXT_SERVER_ACTIONS_ENCRYPTION_KEY": PAGE_ACTION_KEY}
        for key in ("VX_HOME", "NEXT_DIST_DIR"):
            env.pop(key, None)
        subprocess.run(["pnpm", "install", "--frozen-lockfile", "--prefer-offline", "--silent"], cwd=ui, env=env,
                       check=True)
        subprocess.run([str(ui / "node_modules/.bin/next"), "build"], cwd=ui, env=env, check=True,
                       stdout=subprocess.DEVNULL)
        preview = json.loads((ui / ".next/prerender-manifest.json").read_text()).get("preview") or {}
        action = json.loads((ui / ".next/server/server-reference-manifest.json").read_text()).get("encryptionKey")
        if {k: preview.get(k) for k in PAGE_PREVIEW} != PAGE_PREVIEW or action != PAGE_ACTION_KEY:
            raise SystemExit("The page build made its own keys; none may ship.")
        page_runs_on(ui)
        needles = {os.fsencode(str(p)) for p in (ROOT, ROOT.resolve(), Path.home(), tree, tree.resolve())}
        carried = sorted(str(f.relative_to(ui)) for f in (ui / ".next").rglob("*")
                         if f.is_file() and f.relative_to(ui / ".next").parts[0] not in PAGE_LEFT_OUT
                         and any(n in f.read_bytes() for n in needles))
        if carried:
            raise SystemExit("The page build carries a build or home path (locations only):\n" + "\n".join(carried))
        if not page_answers(ui):
            raise SystemExit("The page does not start with what it brings.")
        # (*.nft.json: Next's notes of which file needs which library; its server does not read them)
        shutil.copytree(ui / ".next", tree / BUILT_PAGE, ignore=lambda folder, names: [
            n for n in names if n.endswith(".nft.json") or Path(folder) == ui / ".next" and n in PAGE_LEFT_OUT])
    finally:
        shutil.rmtree(PAGE_BUILD, ignore_errors=True)
        os.close(turn)


def scan(tree):
    failed = identity_failures(tree, identities())
    if failed:
        raise SystemExit("Identity scan failed (locations only):\n" + "\n".join(failed))
    # (the scanner's own rules, whole: no note on a line, no settings file in the tree and none of this Mac's lets a key pass)
    told = [name for folder in ("", PAGE_LIBRARIES + "/") for name in (folder + ".gitleaks.toml", folder + ".gitleaksignore")
            if os.path.lexists(tree / name)]
    if told:
        raise SystemExit("The tree carries settings of the secret scan: " + ", ".join(told))
    # (the scanner passes over every folder named node_modules without a word: the page's own is scanned from inside)
    for part in (tree, tree / PAGE_LIBRARIES):
        if not part.is_dir():
            continue
        with tempfile.TemporaryDirectory(prefix="light-scan-") as temp:
            report = Path(temp) / "findings.json"
            result = subprocess.run(["gitleaks", "dir", "--ignore-gitleaks-allow", "--redact=100", "--no-banner",
                                     "--log-level=error", "--report-format=json", f"--report-path={report}", "."], cwd=part,
                                    env=scanner_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if result.returncode:
                found = json.loads(report.read_text()) if report.is_file() else []
                if part == tree:
                    found = [built_match(tree, item, Path(temp)) for item in found]
                    left = [item for item in found if not approved_finding(tree, item) and not built_code(item)]
                else:
                    left = [item for item in found if not library_code(part, item)]
                if result.returncode != 1 or not found or left:
                    for item in left:
                        print(f"{(part / item['File']).relative_to(tree).as_posix()}:{item['StartLine']} ({item['RuleID']})")
                    raise SystemExit(f"Secret scan did not pass (gitleaks exit {result.returncode}).")


def public_words(tree):
    """The words of the public source: the development checkout's own check, with its list of lines already read, run
    on the tree about to be exported. A finding that is not on that list stops the export. Locations only."""
    if not WORDS_CHECK.is_file():
        raise SystemExit(f"Public words check is missing: {WORDS_CHECK.name}")
    result = subprocess.run([sys.executable, "-B", str(WORDS_CHECK), str(tree), "--list"], capture_output=True, text=True)
    said = result.stdout.splitlines()
    verdict = [json.loads(line.split(" ", 1)[1]).get("result") for line in said if line.startswith("PROBE_RESULT {")]
    if result.returncode == 0 and verdict == ["PASS"]:
        return
    found = [line for line in said if line.strip() and not line.startswith(("allowed: ", "PROBE_RESULT "))]
    raise SystemExit("Public words check did not pass (locations only):\n"
                     + "\n".join(found or [f"the check did not finish (exit {result.returncode})"]))


# The secret scan's loose rule (generic-api-key) on the page built at export has one harmless hit: minified code that
# counts a font's keys and atlases (no example stands here: this file is scanned too). It is judged by the whole matched
# text, to its end, and by those two names: the hit's value alone can be the harmless start of a longer string that
# holds a password.
# Anything else, any other rule, and the same text outside the built page still stop the export.
BUILT_CODE = re.compile(r"\w{1,3}\.keyCount,\w{1,3}=\w{1,3}\.atlasCount;")


def built_code(item):
    return (item.get("RuleID") == "generic-api-key" and str(item.get("File", "")).startswith(BUILT_PAGE + "/")
            and not item.get("Tags") and bool(BUILT_CODE.fullmatch(str(item.get("Match", "")))))


# Two harmless hits in the libraries the page brings, each for its rule in that very file (its SHA-256): a line of code
# that hands one variable to three names, and a run of letters inside a small program's text form. Next's next version
# is another file: read the hit again before its sum goes here.
LIBRARY_CODE = {
    ("next/dist/compiled/jsonwebtoken/index.js", "generic-api-key"):
        "42cae7ba7318ed801eb44009f998be693d19ee5e594b9aeacf12117ac5976f68",
    ("next/dist/compiled/edge-runtime/index.js", "square-access-token"):
        "06703ed6b001b0f02f8043bb499f3716f2c3b76b7df628a1cea30d1ee671edb2",
}


def library_code(libraries, item):
    read = LIBRARY_CODE.get((item.get("File"), item.get("RuleID")))
    return read is not None and hashlib.sha256((libraries / item["File"]).read_bytes()).hexdigest() == read


def built_match(tree, item, temp):
    """A loose-rule hit in the built page, with its text read again from that file alone (the main scan redacts it), in
    a private temporary report; never printed. Every other hit comes back as it was."""
    if item.get("RuleID") != "generic-api-key" or not str(item.get("File", "")).startswith(BUILT_PAGE + "/"):
        return item
    report = temp / "built.json"
    report.unlink(missing_ok=True)
    subprocess.run(["gitleaks", "dir", "--ignore-gitleaks-allow", "--redact=0", "--no-banner", "--log-level=error",
                    "--report-format=json", f"--report-path={report}", item["File"]], cwd=tree, env=scanner_env(),
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    again = json.loads(report.read_text()) if report.is_file() else []
    report.unlink(missing_ok=True)
    same = [a for a in again if (a.get("RuleID"), a.get("StartLine"), a.get("StartColumn")) ==
            (item.get("RuleID"), item.get("StartLine"), item.get("StartColumn"))]
    return {**item, "Match": same[0].get("Match", "")} if len(same) == 1 else item


def approved_finding(tree, item):
    """A hit APPROVED_FINDINGS names, at its line, with its made-up value still on that line."""
    value = APPROVED_FINDINGS.get((item.get("File"), item.get("RuleID"), item.get("StartLine")))
    if not value:
        return False
    lines = (Path(tree) / item["File"]).read_bytes().splitlines()
    return item["StartLine"] <= len(lines) and value in lines[item["StartLine"] - 1]


# The relay a release starts with (call/relay/access.py reads a missing file as none). The one public relay goes out in
# the source and in the app. Any other address is left out of the public source, whatever is set; an app built for
# testing can carry one (VX_EXPORT_PRIVATE_RELAY=1).
PRIVATE_RELAY = "call/relay/default.origin"
PUBLIC_RELAY = b"wss://viventium-relay.azurewebsites.net"


def private_relay_kept(payload, address=b""):
    if address.strip() == PUBLIC_RELAY or payload and os.environ.get("VX_EXPORT_PRIVATE_RELAY") == "1":
        return True
    print(f"Left out: {PRIVATE_RELAY} names a private relay host, so this export has no default relay.")
    return False


def export(destination, *, payload):
    manifest = ROOT / ".vx-export-files"
    listing = manifest.read_bytes() if manifest.is_file() else subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-files", "--stage", "-z"])
    with tempfile.TemporaryDirectory(prefix=".light-export-", dir=destination.parent) as temp:
        tree = Path(temp) / "tree"
        tree.mkdir()
        pin = None
        included = []
        for entry in listing.split(b"\0"):
            if not entry:
                continue
            meta, encoded = entry.split(b"\t", 1)
            mode, oid, stage = meta.decode().split()
            name = os.fsdecode(encoded)
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\n" in name or not path.parts:
                raise SystemExit("Invalid source path in file list.")
            if name == "brain/xperfect" and mode == "160000" and stage == "0":
                if not re.fullmatch(r"[0-9a-f]{40}", oid):
                    raise SystemExit("Invalid xPerfect pin.")
                pin = oid
                included.append(entry)
            if not selected(name, payload=payload):
                continue
            if stage != "0" or mode not in {"100644", "100755"}:
                raise SystemExit(f"Unexpected index entry: {name}")
            source = ROOT / name
            if any(parent.is_symlink() for parent in source.parents if parent != ROOT and ROOT in parent.parents):
                raise SystemExit(f"Unexpected symlink parent: {name}")
            if not source.exists() and not source.is_symlink():
                continue
            if not stat.S_ISREG(source.lstat().st_mode):
                raise SystemExit(f"Unexpected file type: {name}")
            target = tree / name
            if name == PRIVATE_RELAY:
                if not private_relay_kept(payload, source.read_bytes()):
                    continue
            elif target.suffix not in TEXT_SUFFIXES and not BINARY.fullmatch(name) and name not in ROOT_FILES | COMMUNITY | WORKER_TOOLS | SOUL_MODULES | IPHONE_PROJECT | {
                "profiles/resources.tsv", "call/ui/app/api/token/settings/reason.js", "call/ui/lib/mac-key.js", "call/ui/lib/wav.js", "call/ui/LICENSE", "call/ui/.prettierignore", "call/ui/.prettierrc", "call/ui/.gitignore", "call/ui/.npmrc", "call/ui/.env.example", "speech/tts/.python-version", "tools/media/make", "tools/desktop/hold"
            }:
                raise SystemExit(f"Unreviewed file type: {name}")
            contents = source.read_bytes()
            if name == CATALOG:
                contents = PRIVATE_BODIES.sub(b"", contents)
                if b"private" in contents:
                    raise SystemExit("A private body is still in the picker's list.")
            if not BINARY.fullmatch(name):
                contents.decode("utf-8")
                if name.startswith("ios/"):
                    contents = public_phone(name, contents)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents)
            target.chmod(0o755 if mode == "100755" else 0o644)
            # Keep file paths and modes in the clean export. Only the upstream xPerfect pin needs a Git object ID.
            included.append(f"{mode} - 0\t".encode() + encoded)
        if not pin:
            raise SystemExit("xPerfect pin is missing.")
        if any(not (tree / name).is_file() for name in SOUL_MODULES):
            raise SystemExit("Incomplete Soulface renderer. Check the package source manifest before building.")
        archive_pin = tree / "brain/xperfect.archive.sha256.txt"
        if not archive_pin.is_file() or not re.fullmatch(rf"{pin} [0-9a-f]{{64}}\n", archive_pin.read_text()):
            raise SystemExit("The xPerfect archive checksum must match the selected commit.")
        (tree / "brain/xperfect.pin").write_text(pin + "\n")
        # Check the exact staged patch series before the app can replace a working copy.
        sys.path.insert(0, str(ROOT))
        from core.downloads import xperfect_proof
        xperfect_proof(tree, pin)
        if payload:
            ship_page(tree)
        scan(tree)
        if not payload:
            if manifest.is_file():  # (an exported source exporting again: it has no tests, and was checked when made)
                print("Public words check not run: this source is itself an export, checked when it was made.", file=sys.stderr)
            else:
                public_words(tree)
            (tree / manifest.name).write_bytes(b"\0".join(included) + b"\0")
        if payload:
            (tree / ".vx-owned-files").write_text("\n".join(sorted(
                str(p.relative_to(tree)) for p in tree.rglob("*") if p.is_file())) + "\n")
            digest = hashlib.sha256()
            for file in sorted(tree.rglob("*")):
                if file.is_file():
                    digest.update(os.fsencode(file.relative_to(tree)) + b"\0" + hashlib.sha256(file.read_bytes()).digest())
            (tree / ".vx-release").write_text(digest.hexdigest() + " packaged\n")
        # Reserve the destination before moving. Never replace a previous export.
        destination.mkdir()
        try:
            os.replace(tree, destination)
        except OSError:
            destination.rmdir()
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--payload", action="store_true", help="prepare the runtime payload for the app")
    args = parser.parse_args()
    out = args.destination.resolve()
    export(out, payload=args.payload)
    print(out)
