<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/viventium-v-dark.svg">
    <img src="docs/images/viventium-v-light.svg" alt="Viventium AI" width="96">
  </picture>
</p>

<h1 align="center">Extend yourself beyond.</h1>

<p align="center">
  <b>Viventium AI</b> lives on your Mac. It remembers you, thinks between your messages, and gets long work done
  while you keep talking.
</p>

<p align="center">
  For anyone, technical or not. Nothing to learn: your AI works around the clock while you review and direct.
</p>

<p align="center">
  <a href="https://github.com/ProjectViventium/viventium-ai/releases/latest/download/Viventium-AI.dmg"><b>Download for Mac</b></a>
</p>

<p align="center">
  Free. Runs on the AI subscription you already have, or fully on your Mac.<br>
  Apple silicon Mac, macOS 15 or later, one AI account. <a href="#what-you-need">The free space it needs</a>.
</p>

<p align="center">
  By <a href="https://xperfect.ai">xPerfect.ai</a> ·
  <a href="#licence-and-security">Open Source</a> ·
  <a href="#install">Homebrew</a> ·
  <a href="docs/install.md">Docs</a> ·
  <a href="CHANGELOG.md">What's new</a> ·
  <a href="https://github.com/ProjectViventium/viventium-ai/discussions">Community</a>
</p>

<!-- FILM SLOT. When the film exists, replace the menu bar picture below with this block.
     The poster is a still of the film with a play mark, 1280 x 720, light and dark.
     FILM_URL is the film as uploaded to GitHub (a github.com/user-attachments/assets/... link), which plays silently.
<p align="center">
  <a href="FILM_URL">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/images/film-poster-dark.jpg">
      <img src="docs/images/film-poster-light.jpg" alt="The film, 45 seconds: the real app, from a first hello to finished work" width="880">
    </picture>
  </a>
</p>
-->
<p align="center">
  <img src="docs/images/menu-bar.png" alt="The V in the menu bar: its panel explains each control" width="759">
</p>

<table>
  <tr>
    <td width="54%" valign="middle">
      <b>1. Download it</b> and drag it into Applications.<br><br>
      <b>2. Connect one AI account</b> you already have. One is enough.<br><br>
      <b>3. Say hello.</b> The conversation opens by itself.<br><br>
      <a href="docs/install.md">Each step, with a picture</a>
    </td>
    <td width="46%" align="center">
      <img src="docs/images/connect.png" alt="Connect your AI: Claude, ChatGPT and Grok, each with a Connect button" width="368">
    </td>
  </tr>
</table>

## What it does

<!-- TILE PICTURES. Each tile gets one picture, 800 x 500, light and dark, named
     docs/images/tile-<name>-light.jpg and docs/images/tile-<name>-dark.jpg, with <name> one of:
     memory, work, ahead, brain, face, mac. Put this above the tile's title in its cell:
     <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/tile-memory-dark.jpg"><img src="docs/images/tile-memory-light.jpg" alt="" width="400"></picture><br>
-->
<table>
  <tr>
    <td width="33%" valign="top">
      <b>It remembers you.</b><br>
      Tell it once. Next week it still knows, and picks up where you left off.
    </td>
    <td width="33%" valign="top">
      <b>Keep talking.</b><br>
      Hand a long job to Claude Code, Codex or Grok. The conversation never stops for it.
    </td>
    <td width="33%" valign="top">
      <b>It speaks first.</b><br>
      It brings up what matters, when it matters, and stays quiet when nothing does.
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <b>Watch it think.</b><br>
      Every light in its brain is a real step it just took.
    </td>
    <td width="33%" valign="top">
      <b>A mood of its own.</b><br>
      A simulated mood shapes how it talks, with a face that shows it.
    </td>
    <td width="33%" valign="top">
      <b>Your Mac, your AI.</b><br>
      Your history and notes stay in files on your Mac. You choose the AI behind it.
    </td>
  </tr>
</table>

Talk, type, call it, or write on Telegram. It is one conversation.
[Pair an iPhone](https://github.com/ProjectViventium/viventium-ai/blob/v0.5.1/ios/README.md#install-and-pair) to keep talking while you move around.

## How it fits together

```mermaid
flowchart TB
  you["You"]
  subgraph doors["One conversation"]
    mac["Mac app<br>window and menu bar"]
    tg["Telegram<br>the same talk"]
    phone["iPhone<br>chat and calls"]
  end
  mind["Conscious Mind<br>Fast Chat: answers at once, never blocked"]
  subgraph around["Beside it"]
    memory["Memory<br>knows you, recalls"]
    mood["Mood<br>simulated, shapes the voice"]
    sub["Background thinking<br>between your messages"]
    accounts["Your AI accounts<br>found by itself, or local"]
  end
  coord["Coordinator<br>knows the whole conversation, runs the work"]
  subgraph workers["Workers, many at once"]
    codex["Codex"]
    claude["Claude Code"]
    grok["Grok"]
  end
  kept["Results, kept until delivered"]
  you --> doors --> mind
  mind --- around
  mind -- "one flag: work is needed" --> coord
  coord --> workers --> kept
  kept -- "told once, by the Conscious Mind" --> mind
```

The talk never waits for the work.

## Install

**Download.** [`Viventium-AI.dmg`](https://github.com/ProjectViventium/viventium-ai/releases/latest/download/Viventium-AI.dmg).
Drag it into Applications and open it. The first time, macOS asks once: in System Settings › Privacy & Security,
click **Open Anyway** and enter your Mac password. Then it adds a few free system tools by itself.
[Each step, with a picture](docs/install.md).

**Homebrew.** One line, and updates the same way.

```bash
brew install --cask projectviventium/tap/viventium-ai
```

**From the source.** Read it, change it, build your own. Open Terminal (in Applications, Utilities) and paste:

```bash
(set -o pipefail && curl -fsSL https://github.com/ProjectViventium/viventium-ai/archive/refs/heads/main.tar.gz | tar xz) &&
cd viventium-ai-main && ./vx up
```

`./vx up` gets the Mac ready, downloads its parts and opens the conversation. Connect one AI account
when asked. You can use the conversation without Apple's developer tools. To build the menu bar app
and the nearby iPhone helper from source, install Apple's Command Line Tools first. The Mac download
includes both.

### Updating a source install

Turn Viventium off from the V panel, then run the same two lines again in Terminal, from the folder that holds
viventium-ai-main. The download replaces Viventium's code in that folder and leaves its conversation history and
settings (its state and logs folders) as they are; `./vx up` then installs what changed and starts the new version.
Reload any Viventium page that was open.

Known limit: a file that a later release removes stays in the folder, and Viventium reads some of its folders by name
(its xPerfect patches and its prompts), so such a leftover could still be used. A release that removes one of those
says so in the [changelog](CHANGELOG.md), with what to delete.

## What you need

- A Mac with Apple silicon (M1 or later) and macOS 15 or later.
- One AI account you already have. A Mac with 32 GB of memory or more can also run fully on its own, with no account.
- Free disk space for the first setup:

| Memory | What runs on this Mac | Free space |
| --- | --- | --- |
| 8 GB | Typing and word search | About 9 GB |
| 16 GB | Adds meaning search and a small local model for Deep Memory | About 14 GB |
| 24 GB | Adds a local voice for one call at a time | About 15 GB |
| 32 GB and up | Everything, online or fully on this Mac | About 35 GB |

<a name="what-stays-on-your-mac"></a>

## What leaves your Mac

What you say goes to the AI account you chose, so it can answer. Fully local, it stays on your Mac, except what you
ask it to look up. Your history, notes and memory are files on your Mac either way.

In more detail: sign-ins and keys are kept in the macOS Keychain. When a part is set to an online service, that
service receives what the request needs, through your own account: your words for an online mind (with the time, and
the time zone and region your Mac is set to, so it knows where you are; for its first hello, also your name on the
Mac; and what it keeps in mind of you, such as your coming days from your notes and, once you allow it, your
calendar), the text to speak for an online voice, the task and its files for an online Worker. On Telegram, your
messages and its replies go through Telegram, as any chat there does; calling from away, once you turn it on, reaches
this Mac through your own Tailscale network, encrypted between your devices. Settings shows which parts are online,
and each can be moved to this Mac where it has the memory for it.

To get to know you, it summarizes your conversations in Claude Code and Codex on this Mac, starting at its first
run with the newest month. This is always on. A Claude Worker on your Claude account reads Claude Code's, a Codex
Worker reads Codex's; a source with no Worker set up is not read. On the Local setup all of it runs on this Mac,
and only then is your browser history read too. The notes it writes are files in your Life folder: a summary of
each conversation, and what it learned about you. Your chosen AI and Workers can read these notes, including when
they run online.

Viventium is an AI. Its mood is simulated, and it is not a therapist.

## Help

- Questions and ideas: [Discussions](https://github.com/ProjectViventium/viventium-ai/discussions).
- Something broke or is unclear: [open an issue](https://github.com/ProjectViventium/viventium-ai/issues/new/choose).
- A security problem: report it privately, see [SECURITY.md](SECURITY.md).
- To help build it: [CONTRIBUTING.md](CONTRIBUTING.md).

[What its first run looks like, step by step](docs/install.md) · [Build, sign and package](docs/distribution.md) ·
[Third-party licences](docs/licences.md) · [Downloads and how they are checked](docs/downloads.md) ·
[What changed in each release](CHANGELOG.md)

## Licence and security

Open Source under [FSL-1.1-ALv2](LICENSE): read it, run it and change it. Each release also becomes Apache 2.0 two
years after it ships. A security problem: report it privately, see [SECURITY.md](SECURITY.md). To help, see
[CONTRIBUTING.md](CONTRIBUTING.md).

## Made by Adrien Beyk

[GitHub](https://github.com/adrienbeyk) · [Instagram](https://www.instagram.com/adrienbeyk/) ·
[LinkedIn](https://www.linkedin.com/in/adrienbeyk) · [YouTube](https://www.youtube.com/@adrienbeyk) ·
[X](https://x.com/AdrienBeyk)

---

<!-- BANNER SLOT. When the banner exists, put this above the text banner below and keep the text as its caption.
     1600 x 400, light and dark, in the look of xperfect.ai.
<p align="center">
  <a href="https://xperfect.ai">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/images/xperfect-banner-dark.jpg">
      <img src="docs/images/xperfect-banner-light.jpg" alt="xPerfect.ai: your expertise, multiplied." width="880">
    </picture>
  </a>
</p>
-->
<p align="center">
  <b>xPerfect.ai: your expertise, multiplied.</b><br>
  From the company behind Viventium AI. AI Workers for the work that matters, finished and checked.<br>
  <a href="https://xperfect.ai"><b>Visit xPerfect.ai</b></a>
</p>
