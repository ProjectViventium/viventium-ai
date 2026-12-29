# Licences

Viventium AI by xPerfect.ai uses [FSL-1.1-ALv2](../LICENSE), copyright 2026 xPerfect.ai.
Each release becomes Apache 2.0 two years after that release.

The Mac app is not signed with a Developer ID or notarized yet; see [Build, sign and package](distribution.md).

The Mac disk image includes the native launcher, Viventium AI source, dependency lockfiles, LiveKit starter code,
fonts and provider marks. Both the disk image and the public source include voice samples for the settings
screen. Both exclude the research audio clips. The disk image also brings the conversation page ready to run, with the
JavaScript libraries it runs on. All other dependencies and the model weights download from their upstream distributors.
The package excludes the GPL sound-check tool, its test classifier, tests, the unused Aura visualizer and
unused fonts. See [dependencies.csv](dependencies.csv) for the dependency inventory.

## Included notices

| Part | Licence and notice |
| --- | --- |
| LiveKit starter code | MIT. See [LiveKit's licence](../call/ui/LICENSE). Viventium AI removes the Polyform Non-Resale Aura visualizer. |
| The conversation page's libraries, in the app only (`call/ui/.next/node_modules`) | Next.js, React, Shiki and what they run on: MIT, Apache-2.0 and BSD-3-Clause. Each library's own licence text is beside it there, also for the parts Next.js carries inside, where Next.js has one. Two have no text of their own: `@next/env` belongs to Next.js (MIT, Copyright (c) 2025 Vercel, Inc., in `next/license.md`), and `client-only` to React (MIT, Copyright (c) Meta Platforms, Inc. and affiliates, in `react/LICENSE`). |
| Inter Tight, Public Sans and Commit Mono | SIL OFL 1.1. The full notices are [beside the fonts](../call/ui/fonts/), including the [Commit Mono font licence](../call/ui/fonts/CommitMono-OFL.txt). |
| Brain surface | [Colin 27, 2008](https://www.bic.mni.mcgill.ca/ServicesAtlases/Colin27Highres). Copyright (C) 1993–2009 Louis Collins, McConnell Brain Imaging Centre, Montreal Neurological Institute, McGill University. The licence permits modification and redistribution with the copyright notice. The authors provide no warranty. We extracted the grey and white matter surface, simplified it and added lighting data and illustrative paths. The [model](../call/ui/lib/soul/bodies/colin27.glb) embeds the notice. |
| Brain regions | [CerebrA](https://doi.gin.g-node.org/10.12751/g-node.be5e62/), Manera, Dadar, Fonov and Collins (2020), [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), accessed through [TemplateFlow](https://github.com/templateflow/tpl-MNI152NLin2009cSym). The simplified overlay uses the thalamus, caudate, putamen, hippocampus, amygdala and brainstem. The surface groups the four outer lobes, cerebellum, brainstem, cingulate and insula using atlas labels and [FreeSurfer lobe conventions](https://surfer.nmr.mgh.harvard.edu/fswiki/CorticalParcellation). The two reference brains differ. This is an illustration. |
| Provider marks | See [mark provenance](../call/ui/public/marks/PROVENANCE.md) and the [LobeHub MIT notice](notices/LobeHub-MIT.txt). Brand rights remain with the mark holders. |
| Media package (`tools/media/viventium_media`) | Copied from Project Viventium (`viventium_v0_4/MCPs/local-media`). FSL-1.1-ALv2, Copyright 2026 Project Viventium Contributors. Notice kept: [Project-Viventium-FSL.txt](notices/Project-Viventium-FSL.txt). |
| Feelings kernel (`brain/feelings_kernel.py`) | Ported from the Viventium LibreChat fork (`packages/api/src/feelings`). MIT, as that repository's LICENSE file reads. Notice kept: [Viventium-LibreChat-fork-MIT.txt](notices/Viventium-LibreChat-fork-MIT.txt). |
| Character prompts and Feelings prompts | Copied from the same fork (`viventium/source_of_truth/prompts`). MIT, same notice file. |
| Feelings plugin values (the Nature profiles and the capsule size limit) | From viventium-feelings. Apache-2.0, as its manifest says. Notice kept: [Viventium-Feelings-Apache-2.0.txt](notices/Viventium-Feelings-Apache-2.0.txt). |
| Life template (`life-template/`) | Copied from Project Viventium (`templates/life-v0.01`). FSL-1.1-ALv2, same notice file as the media package. |
| Brie's coat | Made for Viventium AI with an AI image generator. |
| The app's icon and the installer window's picture (`tools/menubar/icon.webp`, `tools/package/drag-window.webp`) | Made for Viventium AI with an AI image generator, then cut to shape and adjusted. The V is Viventium AI's own mark. |
| The diagram and the xPerfect.ai banner in the README (`docs/images/how-it-fits-*.png`, `docs/images/xperfect-banner-*.jpg`) | Made for Viventium AI. The banner carries xPerfect.ai's own mark, set in Inter Tight. |
| Simplex noise 3D (the noise routine in `call/ui/lib/soul/bodies/common.js`) | Ian McEwan and Stefan Gustavson, Ashima Arts. MIT, as the credit beside the code says. Notice kept: [Ashima-Arts-simplex-noise-MIT.txt](notices/Ashima-Arts-simplex-noise-MIT.txt). |
| Emoji search terms | [emojilib](https://www.npmjs.com/package/emojilib), by Mu-An Chiou. [MIT notice](notices/emojilib-MIT.txt). The device draws the emoji. |
| MP4 video replies | Mediabunny 1.66.8, used unmodified. [MPL 2.0 notice](notices/mediabunny-MPL-2.0.txt) and [source for this version](https://registry.npmjs.org/mediabunny/-/mediabunny-1.66.8.tgz). |
| Reactions | The nine bundled GIFs are original Viventium AI artwork. The optional [GifSnap catalog](https://gifsnap.com/docs) supplies external media on request. Its media belong to their respective owners and are outside the software licence. Set `NEXT_PUBLIC_GIFSNAP=off` when building the shared page to keep only local choices where distribution rights are unclear. |

The pinned [xPerfect source](https://github.com/xPerfectAI/xPerfect) downloads with its Apache-2.0 licence
and NOTICE. When changing the xPerfect pin, update `brain/xperfect.archive.sha256.txt` with the SHA-256
of GitHub's archive for that commit. Viventium AI's patches to it are in `brain/patches/`; the xPerfect lines they
carry stay under xPerfect's Apache-2.0 licence. Homebrew tools, Ollama and the Python and other JavaScript
packages keep their upstream distribution terms. [Ollama 0.40.15](https://github.com/ollama/ollama/blob/v0.40.15/LICENSE)
uses MIT. Its release also carries licences for bundled parts. LiveKit's optional Krisp package has its own
terms and the call page does not import it.

## System tools

Viventium AI downloads and verifies the pinned [official Homebrew installer](https://github.com/Homebrew/brew/releases/tag/7.0.15).
macOS Installer handles approval. The Mac’s Homebrew owner installs and upgrades formulae in the normal Homebrew prefix.
Viventium AI’s maintainers update the installer pin and checksum. Apple owns updates to any Command Line Tools the Mac needs.
The apps and formulae carry notices for their bundled dependencies.

On an Apple silicon Mac without Homebrew, the same tools come from conda-forge through
[pixi](https://pixi.sh) (BSD-3-Clause), as `tools/system/pixi.lock` pins them, and LiveKit server
from Homebrew's bottle. They go into Viventium AI's own data folder, with each package's own licence; conda-forge's
FFmpeg is its GPL build. There, the upgrade owner in the table below is Viventium AI's maintainers, through that lock.
The one Node.js file that serves the page on the first day comes from [its makers](https://nodejs.org) (MIT), as
`tools/system/node-first.txt` pins it; that lock's own takes its place. The Python that a first sign-in runs on comes from
[python-build-standalone](https://github.com/astral-sh/python-build-standalone) (Python-2.0, with each library's own licence
in it), as `tools/system/sign-in.txt` pins it: the same one uv brings.

| Tool | Licence | Upgrade owner |
| --- | --- | --- |
| Homebrew | BSD-2-Clause | Homebrew owner |
| uv | Apache-2.0 or MIT | Homebrew owner |
| pnpm | MIT | Homebrew owner |
| Node.js / npm | MIT / Artistic-2.0 | Homebrew owner |
| Python | Python-2.0 | Homebrew owner |
| LiveKit server | Apache-2.0 | Homebrew owner |
| whisper.cpp | MIT | Homebrew owner |
| FFmpeg Homebrew formula | GPL-3.0-or-later | Homebrew owner |
| ripgrep | MIT or Unlicense | Homebrew owner |
| Git Homebrew formula | GPL-2.0, LGPL-2.1, BSD-3-Clause and MIT across its parts | Homebrew owner |
| Xcode Command Line Tools and macOS speech | Apple software terms | Apple and the Mac’s administrator |
| stable-diffusion.cpp, optional | MIT | Viventium AI’s maintainers, through the pinned revision |

stable-diffusion.cpp is built on the Mac from its public source at the
pinned revision (`f5df5f8`) when the optional video model is added. It is not shipped in the package. Its LICENSE file
at that revision reads MIT, Copyright (c) 2023 leejet; the projects it builds in keep their own terms.

## Downloaded models

| Model | Terms checked |
| --- | --- |
| Qwen 3.6 and Qwen3 1.7B | Apache-2.0 in the [Qwen 3.6](https://ollama.com/library/qwen3.6) and [Qwen3 1.7B](https://ollama.com/library/qwen3:1.7b) Ollama entries. |
| Qwen3 Embedding 0.6B | Apache-2.0 from [Qwen](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B). |
| Whisper large-v3-turbo and Silero VAD 5.1.2 | MIT from [OpenAI](https://huggingface.co/openai/whisper-large-v3-turbo), [whisper.cpp's Whisper conversion](https://huggingface.co/ggerganov/whisper.cpp), and [whisper.cpp's VAD conversion](https://huggingface.co/ggml-org/whisper-vad). |
| Parakeet TDT 0.6B v3 | CC-BY-4.0 from [NVIDIA](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3), and in the [ONNX conversion](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) that Viventium AI downloads unchanged. |
| LiveKit turn detector | [LiveKit Model License](https://huggingface.co/livekit/turn-detector). Viventium AI uses it only through LiveKit Agents. |
| Chatterbox Turbo MLX 8-bit | Apache-2.0 in the [conversion card](https://huggingface.co/mlx-community/chatterbox-turbo-8bit). |
| Phonon 31M English and its 42 English voices | Apache-2.0 in the [model card](https://huggingface.co/gradium/phonon-31m-en) and the [voices card](https://huggingface.co/gradium/phonon-voices), both from Gradium. The previews use 30 catalogue voices and 12 characters made with Gradium Voice Design. The model builds on Pocket TTS and the Mimi codec by Kyutai. [Gradium says](https://gradium.ai/phonon) its catalog voices were designed and none is a recording of a real person. |
| S3TokenizerV2 MLX | The [conversion card](https://huggingface.co/mlx-community/S3TokenizerV2) identifies [CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B), which declares Apache-2.0. The conversion publishes no licence of its own. |
| Z-Image Turbo MLX Q8 | Apache-2.0 in the [pinned model card](https://huggingface.co/mflux-community/z-image-turbo-mflux-q8/tree/4ccff28917346aa9daae49cd3c477cf5260a242c). |
| Qwen Image 2.1, optional | [Qwen Research License](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE) allows research and evaluation. Commercial use requires a separate licence. |
| MiniMax H3, optional | [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE) sets territorial, attribution and commercial terms. |
| AST AudioSet, test only | BSD-3-Clause in the [model card](https://huggingface.co/MIT/ast-finetuned-audioset-10-10-0.4593). Excluded with the sound check. |

Known limits: the optional restricted models (Qwen Image 2.1, MiniMax H3) stay under their own terms, and the
S3TokenizerV2 conversion publishes no licence of its own, so its terms are not confirmed.
