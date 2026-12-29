# Download inventory and verification

Scope: a clean Mac, the app installer, `vx up`, and the Settings install actions.
The package contains source and locks; it does not contain a model.

| Input / execution path | Pin and verification | Remaining limit |
| --- | --- | --- |
| Native app payload | The package builder exports selected source, records its release digest, then signs the app and checks the installed copy. | Developer ID signing and notarization are not done yet. The launcher's copy check is a release stamp, not a fresh hash of every product file. |
| Apple's developer tools | The Mac download includes the menu bar app and the nearby iPhone helper. A source install builds them with Apple's Command Line Tools. | Without those tools the conversation can run in the browser. Building the iPhone app requires Xcode. |
| System programs, a source install or a Mac first set up before release 174, with Homebrew | `brewed`: uv, pnpm, node/npm, Python, LiveKit server, whisper.cpp when used, ffmpeg, ripgrep, git. Homebrew verifies bottles/source against formula checksums. After Homebrew runs, the installer checks for each required command again. If tools are missing on Apple silicon, it installs the pinned set below in Viventium AI's own folder. | Formula versions and their transitive dependencies are selected by Homebrew, not a Viventium AI lock. No shared program is upgraded. |
| System programs, the app's first setup on Apple silicon, whatever is installed there, and any Apple silicon Mac without Homebrew | `user_tools`, with no administrator or password. pixi 0.86.0 (archive SHA-256 in `vx`) installs `tools/system/pixi.lock` with `--frozen`: conda-forge, every package pinned by SHA-256, one environment with whisper.cpp. Where Anaconda's server is closed, the same files come from pixi's makers (`repo.prefix.dev`). It goes into `system-tools/sets/ID` of the data folder, ID from the lock's SHA-256. LiveKit server is Homebrew's macOS 15 bottle, SHA-256 in `tools/system/livekit-server.sha256.txt`. Only a whole set becomes `current`. In the app's first setup uv and then node come in front of the whole set, each in a folder of its own (`system-tools/first/NAME`): uv from the same lock, node as the one file its makers sign and ship (nodejs.org, 31 MB, version and SHA-256 in `tools/system/node-first.txt`, the same version as the lock's). macOS checks each new file once, one after the other, and the lock's node is 40 of them. On a quick line that file comes beside the sign-in's packages, on a slow one behind them. It is one try: where nodejs.org does not answer within 4 s, sends less than 50 KB/s for 10 s, is not through after 150 s, or sends a file that does not verify, node comes from the lock there too. The page starts on that node while the rest still comes, and a later start removes those folders once macOS has looked at the whole set's node. `system-tools/bin` holds a link per named tool and LiveKit server, and goes first on the PATH, also in the login shells a Worker's program starts, where macOS would put `/usr/bin` with its developer-tools stubs first (an xPerfect patch gives macOS's `path_helper` a root of its own in the Worker's home; the person's shell files are neither read nor changed). So a Worker's `python3` and `git` are these; Apple's other stubs (`swift`, `make`, `clang`, `pip3` and the rest) answer that the developer tools are missing and open no install window (a second xPerfect patch sets `DEVELOPER_DIR` to the folder those tools would land in, on a Mac without them); installed later, they are found there at once, and `xcode-select --install` opens its window as ever. The rest of the set (its own curl, openssl) is never on the PATH. A changed lock or pin installs again; pixi's download cache is removed after a whole install. An update installs the new release's set and LiveKit server beside the ones in use before its switch, with no time limit (`update-prepare`, only when its own set is current), so the first start after it only swaps them; the set and LiveKit server used before stay until the next swap, so an update rolled back swaps back with no download. | Package versions change only with a release's lock. A failed or offline try keeps the set in use, its tools and pixi's cache, and the next try goes on from there. |
| Claude Code / Codex | New Viventium AI-owned installs use official npm native archives for Claude 2.1.356 and Codex 0.179.0. Darwin arm64/x64 SHA-512 values are in `core/downloads.json`. No npm lifecycle script executes. Extract to a private stage, then publish the entry point. Verify installed files in full on startup. | On a small Mac no start waits for a program nobody asked for: a pressed Connect gets the one it needs at once (`vx subscriptions NAME --get`), the rest comes in the background behind her first line (`setup_later`). A program already used on this Mac still comes first, because an account may be found with it; on a small Mac, in the app's first setup the others come beside it, and the first line waits for none of them. One writer of a program at a time (a kernel lock in `state/downloads`). Working shared CLIs are reused. If a CLI cannot report its version, the installer uses a verified private copy of the same CLI. The shared version and path go to private `state/downloads/shared-NAME.json`. Their bytes are outside Viventium AI's control. Settings uses the last verified file stats and rejects changed files. |
| Grok Build | npm `@xai-official/grok` 1.0.50, scripts disabled, native binary SHA-256 per Mac architecture in `tools/grok-build-pin.json`. A stage replaces the entry point only after verification. Settings uses this same installer. | npm transport uses registry integrity; only the checked native binary is executed. |
| xPerfect | Gitlink `07dac785b8d5398dc5722b16e7d89784fe43a07e`; exports carry `brain/xperfect.pin`. Archive SHA-256 in `brain/xperfect.archive.sha256.txt`. Full ordered patch proof precedes application. `brain/xperfect.files.json` records each resulting source file, execute bits, the base pin and every patch digest. Startup and status check those bytes, including files outside patch hunks. A Git install also retains the existing HEAD/index verdict. | Drift stops startup. It is preserved for review, not overwritten. Install a fresh copy to repair it. |
| Root Python packages | `uv.lock`, distribution URLs and hashes; `uv sync --locked`. A first start gets the `sign-in` group of `pyproject.toml` before anything else (`first_part`: its uv alone from the set above, her Python, and what the look for accounts and a sign-in load); setup adds the rest behind the accounts window. A checkout also gets the `test` group. Includes LiveKit, Silero's packaged ONNX VAD, and Transformers/HF code. | Python `3.12` selects a patch release. uv's own Python catalogue supplies and verifies a managed interpreter if needed. Package build scripts are trusted code from these locked inputs. |
| Voice Python packages | `speech/tts/uv.lock`, hashes; `uv sync --locked`, mlx-audio 0.6.4, and webrtcvad-wheels 2.0.14.post1 in place of the source-only webrtcvad dependency. | Voice setup permits wheels only (`no-build`); no Apple compiler is needed. |
| xPerfect Python packages | Its pinned archive includes the runtime and UI uv locks. Its host uses `uv sync --frozen --no-dev`. | Editable local source is covered by the source-file verdict; installed environments remain runtime state. |
| Call UI / npm | `call/ui/pnpm-lock.yaml` has exact versions and integrity; `pnpm install --frozen-lockfile`. `package.json` names pnpm 9.15.9. A release brings its page built, so only what the page runs on comes (`--prod --no-optional`: Next, React and shiki). A page that has to be built, in a checkout or after damage, gets the full set first. | On a Mac with Homebrew, its pnpm executable is shared. Package lifecycle/build code is trusted from the lock. Developer-only `shadcn@latest` is not an installer action. |
| Voice snapshot | `mlx-community/chatterbox-turbo-8bit` at `2f2e21a03863f86a1274d1060dcc188e7cde77e1`. Each runtime file has its upstream LFS SHA-256 or Git blob digest and size in `core/downloads.json`. | Custom, unreviewed voice models stop with a way to select the shipped voice. |
| First voice | `gradium/phonon-31m-en` at `a924866d9e6e2ad91fc3c797d3ef28587f021026` and one voice file, Marlowe, from `gradium/phonon-voices` at `6eb682034a8b7ddf8b0cc14664975b93f1bcb403`: about 65 MB, on every Mac. Each file has its SHA-256 and size in `core/downloads.json` and is checked again before the voice loads. | It speaks English; the macOS voice speaks other languages. The first spoken word waits for it up to 30 seconds; then the macOS voice speaks until it is here. Where nothing arrives, setup asks again each minute. |
| Speech tokenizer snapshot | `mlx-community/S3TokenizerV2` at `e0c9886f0e1c35ae85b1f27277416fb19fc72bec`, every runtime file checked as above. | mlx-audio's nested default-branch lookup resolves only to this verified private cache, offline. |
| LiveKit turn snapshots | English `ebcab0c09c2b62d926e92180d364df3aaae68a09`; multilingual `87e35fcb1e60a569bea70346191c4886ea92e281`. Required tokenizer/config/language files and quantized ONNX files have checked digests and sizes. The plugin's tag aliases resolve to these commits in Viventium AI's private cache. | No training weights or other ONNX variants are fetched. This replaces the plugin's mutable-tag download step. |
| Whisper hearing / VAD | Immutable HF commits `5359861c739e955e79d9a303bcbc70fb988958b1` and `9ffd54a1e1ee413ddf265af9913beaf518d1639b`; both binary SHA-256 values remain in `vx`. | In `~/.cache/whisper`; where the person cannot write there (a sudo once), a file that is not there yet goes to `cache/whisper` of the data folder and is used from there on (`vx cached`, `core/paths.py cached`). Each file verifies before the hearing server starts. |
| Parakeet hearing, on a Mac Whisper is too slow on | `istupakov/parakeet-tdt-0.6b-v3-onnx` at `14bad591109f9512ad41f964d38c55b3c5d4a67e`: four files, about 660 MB, every size and SHA-256 in `core/downloads.json`. | It resumes, starts only once every file is verified, and runs on the onnxruntime `uv.lock` already pins. |
| Ollama server | 0.40.15 Darwin archive SHA-256 in `vx`; stage unpack, then publish. | In `~/.cache/viventium-light`, or in the data folder by the same rule as Whisper. Existing executable installs are reused; there is no full executable-file audit for Ollama. |
| Ollama model pulls | Selected profile names: Qwen 3.6, Qwen 3 1.7B, embedding models, or the person's selected model. Ollama checks content-addressed blobs before it publishes its model manifest. | Tags, including `latest`, remain mutable. Viventium AI adds no model-digest pins to Ollama. |
| Optional picture/video tools | Settings has immutable HF media revisions and file verification; MFLUX has its own requirements, stable-diffusion.cpp its qualified source commit. `tools/media/make` builds it. | Optional runtimes and their transitive dependencies are not frozen. See `settings/install.py` and `tools/media`. |
| Optional add-ons | Settings checks the supplied package digest when configured and every declared file digest before readiness. | A locally supplied package is trusted by whoever supplies it. No add-on is required by startup. |
| Optional audio classifier | Only the project's own sound tests fetch it, and they are not in the public source: a uv environment and the classifier's own model loader. | Its requirements and model downloads are outside the required install path. |
| Browser | A person's installed Chrome; no browser executable is downloaded by the normal app installer. | Playwright browser downloads belong to developer QA, not first use. |

The detailed Python/UI dependency list remains in `docs/dependencies.csv` and the locks above.
HF file identities were read from the official model API at each immutable revision. Native harness archive
integrities were read from the official npm registry version metadata.

## Repair and updates

- An older shared Codex can continue to run Worker tasks. Chat needs the isolated tools in version 0.179 or later.
  Setup can install a verified private copy for chat without replacing the shared command.

- A partial download stays in a private staging file. Setup checks completed bytes before it installs them.
  It resumes a valid transfer and starts that file over if the server rejects the offset or returns the wrong range.
  If the connection drops, the Mac app retries automatically. In Terminal, run `./vx up` again if setup exits.
- The Mac app keeps the current screen during the first one-second retry. Later retries show **Try again**
  and the next attempt time. Setup resumes on reconnect and backs off to one retry every 30 seconds
  during a longer interruption. A service can ask it to wait for up to one hour.
  A longer wait, missing file, denied download or verification failure gives a specific next step.
- From 32 GB, with an online account for chat and for the Workers, the model for this Mac (about 23 GB) comes after the
  window opens and after the smaller downloads. Settings shows how far it is, or why it waits. It goes on by itself,
  also after a restart. If the account cannot answer before that, setup waits for the model as its backup.
- Low disk space has its own message. Setup continues once there is enough room.
  Voice and hearing files use `state/downloads/hub` or `VX_STATE/downloads/hub`, separate from shared caches.
  Settings checks the installed tools. The voice launcher verifies both snapshots before loading the server.
- xPerfect drift: keep the changed checkout; install a fresh copy of the matching release. Startup does not discard
  edits. A developer changing the pin or patch series must review the new source and regenerate the file list with
  `python3 tools/package/xperfect_files.py VERIFIED_UPSTREAM_ARCHIVE.tgz`. This command checks the archive's recorded
  SHA-256 and applies the complete patch series before it writes anything. Commit the pin, digest, patches and file list together.
- To update a HF or harness pin, review the official immutable revision/version and its file digests, update
  `core/downloads.json`, and run the download and affected install tests. Local manifests are the trust anchors;
  remote metadata alone cannot mark a downloaded file ready.

## Existing installs

Shared HF snapshots and blobs are read in place, including files under older revisions. Each candidate must match
the manifest's size and every digest. Viventium AI tries an APFS clone, then a hard link, then a copy. It verifies the
staged file again before publishing it. Shared files and refs are never edited. Only unmatched files are fetched.

`vx up` prepares the first voice, the larger local voice, turn models and the hearing in background processes. The first voice begins as soon as setup's first part is in. Setup called by `up` also defers the
HF files. The agent and conversation do not wait for these downloads or for voice warm-up. Missing turn files keep
the optional local inference runners out of agent startup; that worker uses the existing turn fallback until its
next restart. The voice reports preparation, downloading or failure in the conversation. It uses its configured
backup, or the first voice, then changes back in the same call when the verified download completes.

On smaller Macs using online chat, a private model used only for Deep Memory can download and
warm up while you type. The memory refresh starts when the model answers. `vx status` shows preparation
or a pending retry. The keeper retries an interrupted transfer without restarting chat. Models needed
for local chat, its backup or local Workers still finish setup before the conversation opens.

Read-only first-restart plan: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python core/downloads.py upgrade-report`.

How often the released files were downloaded (per release, per file, a total; `--json` too), read by hand with one
public GET to GitHub's release list: `python3 tools/package/download_counts.py`.
