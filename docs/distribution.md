# Build a macOS candidate

Use Apple silicon with macOS 15 or later, Apple Command Line Tools, Python 3 and Gitleaks. From the source folder:

```sh
python3 tools/package/export.py ./source-export
tools/package/build.sh ./build 0.1.0 1
```

Give each command a new output directory. The export reads tracked product files and carries a file list
so the exported folder can build the same product. The build leaves a DMG and its drag-to-Applications layout.
The app contains the source it needs for setup. It installs that source in `~/.viventium-light` on first open
and keeps the app bundle read-only. Models and other dependencies come from their upstream distributors during
setup. On Apple silicon the app's first setup installs Viventium AI's own pinned set into
`~/.viventium-light-home/system-tools`, without an administrator password. An existing installation can still
use Homebrew. Setup and updates use the project's package index settings.
Apple’s developer tools are not needed to run the downloaded app. A small Mac can
require one Grok sign-in, as explained in the setup window.

See [the download inventory](downloads.md) for pins, verification, remaining limits and repair steps.

With no signing identity named, the build seals the assembled app with an ad-hoc signature, without hardened runtime. That
is for trying it. A release is signed with the release certificate or a Developer ID, both with hardened runtime for the app
and its nested code (see the next section). The build verifies the seal on the mounted image and
again after copying the app out, then runs that signed copy with `--icon` to load its libraries and exit without
touching an installation. A launch failure fails the build. The candidate has no Developer ID signature or notarization. Gatekeeper
can block a quarantined copy.

## One certificate for every release

macOS keeps what a person allowed (folders, microphone, calendar) for the signature it was given to. An ad-hoc signature is
new in every build, so an ad-hoc update is a new app to macOS and asks again. Until a Developer ID is there,
every release is therefore signed with one certificate of our own, made once.

`tools/package/signing.sh make` makes it: a self-signed code-signing certificate, valid for 20 years, its key in a keychain
file of its own outside the repository. It runs once, ever. It writes the certificate's two hashes to `tools/package/release-signing.json`, which is committed: a release is built only for the certificate named there.
The keychain's password is a random one in the login keychain, and macOS asks the maintainer before any program may read
it: press Allow, never Always Allow, or any program could read it from then on. The keychain itself is open only from
`signing.sh open` to `signing.sh lock`, and on the Mac's search list only while one command runs (`signing.sh use`, the whole
build for a release). While it is open, any program of yours can sign with it, so lock it after every release. Keep an offline copy of both. If the key is lost, every person answers macOS's questions
once more. If it is stolen it cannot be revoked, and its holder could sign a program that inherits what people allowed.

`tools/package/signing.sh check APP` refuses an app the certificate did not sign. It asks codesign whether the signature is
that certificate's; it does not read what the app says of itself. A designated requirement is only words, so an ad-hoc app can
name our certificate, and a requirement on the identifier alone would let any program take the name and the microphone with it.

The first update onto the certificate asks once more, and so does the later step to a Developer ID. Seen on a test Mac on
21 December 2026 with the real updater: after an ad-hoc update macOS asked for microphone and calendar again, an update
from one signed version to the next asked nothing, and an ad-hoc app that took our identifier was asked for microphone
and calendar, not given them.

An app built from source with `./vx app` is signed ad-hoc, so macOS asks again after a rebuild that changes it. To keep one
signature over your own rebuilds, name your identity in `VX_SIGN_IDENTITY` and the keychain file that holds it in
`VX_SIGN_KEYCHAIN`, and run `tools/package/signing.sh use ./vx app`.

## Signing and notarization

The candidate is not signed with a Developer ID and not notarized yet. The expected signing identity is
**Developer ID Application: xPerfect.ai (TEAMID)**, which needs an Apple Developer Program membership for xPerfect.ai.

`tools/package/release.sh` runs the whole chain (see the release plan below). Before anything goes to Apple,
`tools/package/signcheck.py --release` checks what the notary service requires. Every Mach-O in the app must be one
the build makes, with none loose or inside an archive. Each must be signed by one Developer ID Application identity,
with hardened runtime and a secure timestamp, and none may be debuggable. The app is notarized and stapled before its
disk image is made, so a first open finds its ticket offline. Then the disk image is signed, notarized and stapled,
and Gatekeeper (`spctl`) must accept both as notarized Developer ID.

Without an Apple account, `release.sh --stand-in` runs every local step for real: the build signed ad-hoc with
hardened runtime (`VX_SIGN_STANDIN=1`), the checks under stand-in rules, the zip and the disk image. Apple's steps,
the update key's and the draft are printed and counted as not run. With Sparkle in, a stand-in's launcher loads
Sparkle's ad-hoc framework only through a library exception. build.sh never uses it with a Developer ID,
and the Developer ID rules refuse it. A Developer ID build loads Sparkle as its own team's code, so its first launch is
the first proof of that load.

Follow [Apple's notarization workflow](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow).
Release approval still needs the maintainer's update key and public feed, Developer ID and a clean-Mac proof of the runtime handoff. Test the stapled image and the update path on clean Macs before distribution.
Test first launch on a bare Mac and on a developer's Mac with Homebrew, Apple's developer tools,
python.org's Python without its certificates, an old Node, a custom `uv.toml`, `~/.codex` and `~/.claude`.
Test an update with ChatGPT connected. A change of Python can affect Keychain access.
If setup stopped before the first reply, the update may ask you to connect again.

## Automatic updates

Release builds supply `VX_UPDATE_FEED` and `VX_UPDATE_PUBLIC_KEY` together. The public key is base64 Ed25519.
Only those builds link the pinned, SHA-256-checked official Sparkle framework. Ordinary builds and `./vx app`
contain no updater. The host is the mark or login keeper, with one updater lock. An update relaunch uses a private
marker and brings back a window that was open or that you were waiting for. App replacement leaves the runtime running outside the bundle.

The packaged runtime is `~/.viventium-light`. Its fixed private home is the sibling
`~/.viventium-light-home`, selected by `VX_HOME`. Checkout paths stay unchanged when it is unset.
`VX_STATE`, `VX_LOGS` and the settings-root override still work. Immutable profile defaults stay in the release;
private profile overrides are read from the home. Next reads its `.env.local` from the home without file links.

The persistent set is state, logs, xPerfect state, the local Codex home, private profiles, the page's private env,
media weights and sdcpp binaries, TTS sample outputs, and backups. Life, Keychain, provider sign-ins and external
model caches keep their existing independent homes. Python environments, node packages, page builds, the native
build, downloaded xPerfect source and harness programs are rebuilt or prepared for each release. Only directory
links are used for managed environments. Atomic settings writes cannot replace a persistent-file link.

If a first installation stopped before Python was available, the native installer can resume it. It requires the
first-run marker, an intact supported payload, and no completed setup, checkout or previous release. It takes the
lifecycle and preparation locks, verifies both payloads and atomically exchanges their directories. The unfinished
folder stays intact under a unique name. The private home stays in place. A running installation still uses the
update and rollback steps below.

Preparation has no crash checkpoints: the complete mark is written last. Recovery discards unfinished stages.
A build that failed three times waits for a newer one; its count is read before anything is prepared for it.
The switch checks typed work, takes the stable sibling kernel lock, checks again, stops her, asserts that every
recorded session and xPerfect supervisor stopped, exchanges current and staged release directories atomically, and
runs the new release's own `vx up` health criteria. Only then is the old release renamed to previous, and the one
before it set aside. The atomic exchange keeps the normal executable path present even if power fails. One previous
release remains: the last one that ran. A build that failed waits complete in its stage and is tried from there.
The adoption of an older install keeps the same order. Naming the way back is one rename at a time, the one before
moved aside first and removed last, so previous is never a half copy. The journal stays, marked, until the way back is
named, and a stop before that is finished by the next start or the app's next try, never undone.

Before an exchange, anything outside the release manifest and explicit rebuild outputs refuses the update.
Lifecycle commands, settings restarts and native open/reopen/keeper/relaunch paths share the same lock. Data
writers do not take it. Marker files are display/recovery hints. Helpers inherit recorded sessions; native
xPerfect subprocesses retain separate cancellation groups within that session. The optional generic session
launcher and managed-environment hooks contain no Viventium AI paths or admission middleware.

Rollback exchanges release directories back and starts the old release with the same home. Current data stays.
A build whose switch did not end is never left as previous: rollback puts it back in its stage.
Only an incompatible schema increase restores its checked SQLite-aware snapshot. Restore intent and completion
are durable before old startup, so recovery cannot overwrite conversations accepted after a completed restore.
Migrations must stay additive and repeatable. `SCHEMA` increases only for incompatible changes.

Preparation measures free space throughout heavy work and keeps the product's 3.5 GB floor. Startup and stop subprocesses have bounded deadlines and a guardian that retains
the lifecycle lock until a cancelled child ends. Backups have bounded retention. A version waits after three
failed switches. Older installations without the lifecycle gate require installation from the new download.

`./vx update` remains the manual Git route: fetch tags, refuse local changes including submodules, back up,
fast-forward only, then `./vx up`.

## Release plan

The update signing key is the maintainer's to create and keep. Never generate one implicitly. It stays in the
maintainer's Keychain under one account name (`UPDATE_KEY_ACCOUNT`). The release tools read it there, never from a
file, and each tool's first read asks for the login keychain password. Before anything is signed, the Keychain's
public key (`generate_keys --account … -p`) must equal the key the built app carries, and the app must carry exactly
the release's feed. A wrong key would strand every install: no later update could be accepted.

Releases and their signed feed need a **public, ungated host**; a private repository cannot serve
Sparkle. The feed is the website's own `updates/appcast.xml`: each release replaces it, and after the deploy a GET of
the feed URL must return the release's file byte for byte. A release is Developer ID signed and notarized, or, with
`--own-certificate`, the app signed with the release certificate and Apple's steps left out (macOS then asks for Open Anyway at
the first open). Its disk image carries no signature of its own: macOS would stop a signed one that Apple does not know
before the installer's window is seen; the feed's signature covers its bytes. A release is never signed ad-hoc. Build it
from the public source, never from a working copy that holds anything private.

With the release certificate, name three things: `VX_SIGN_KEYCHAIN`, the file that holds its key;
`VX_SIGN_TIMESTAMP`, whether Apple's time service signs for it (yes: tried on 21 December 2026); and `VX_SIGN_LIBRARY`,
whether the launcher needs macOS's exception to load Sparkle (yes: both carry the same certificate, but without an Apple
team macOS refuses to load one into the other, and the app stops at launch; with the updater in, the build refuses `no`
before it makes anything). The exception has a price until a Developer ID
is there: macOS no longer checks who signed a library the launcher loads, so a program that can change the app's files
could run inside it with what the person allowed. Run
`tools/package/signing.sh open` before the build and `tools/package/signing.sh lock` after it.

```sh
tools/package/release.sh --dry-run v0.5.3-175 0.5.3 175 \
  --output ./release-plan --url-prefix https://downloads.example.invalid/releases/download
```

Dry run prints the chain and checks version and feed gates without building, signing, accessing a key or writing to
GitHub. The real chain builds with the version and Developer ID identity, signs nested Sparkle code inside-out,
checks, notarizes and staples the app (Accepted only), makes, signs, notarizes and staples the disk image, has
Gatekeeper assess both, checks the Keychain's key against the app's, runs `sign_update` and `generate_appcast`, verifies the signed feed and creates a **draft**
in the named public release repository. The sanitized source must have its own clean Git history,
with HEAD tagged exactly `vX.Y.Z-BUILD`, the app version and the build number; the remote tag must already exist. A
second build of a version so has its own tag and page, and the first one's stay as they are. The disk image is
`Viventium-AI-VERSION-BUILD.dmg`, the feed's file; `Viventium-AI.dmg`, the same bytes copied and
compared once the image is final, is uploaded beside it for the fixed `releases/latest/download/` link. Every enclosure must be signed, and every download URL
must contain the release tag. Publishing that draft is the rollout; the script never publishes it.

Sparkle accepts an update whose EdDSA signature matches the installed key even when its code signature differs,
so an ad-hoc install can move to the Developer ID build with the same key. It refuses an unsigned update to a
signed app, a broken signature and a removed key. The key can change only through a Developer ID disk image from
the same team. `signcheck.py --previous OLD_APP` applies these rules before a release.

Sparkle flags are automatic checks and downloads, verification before extraction, and required signed feeds. Its
default daily check applies. See [Sparkle's delegate contract](https://sparkle-project.org/documentation/api-reference/Protocols/SPUUpdaterDelegate.html)
and [publishing guide](https://sparkle-project.org/documentation/publishing/).
