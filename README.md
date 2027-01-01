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
  Any Mac with Apple silicon (M1 or later) and 8 GB of memory or more, macOS 15 or later, and one account with Claude, ChatGPT or Grok, unless your Mac runs the chat itself.<br>
  <a href="#what-you-need">The free space it needs</a>.
</p>

<p align="center">
  By <a href="https://xperfect.ai">xPerfect.ai</a> ·
  <a href="#licence-and-security">Open Source</a> ·
  <a href="#install">Homebrew</a> ·
  <a href="docs/install.md">Docs</a> ·
  <a href="CHANGELOG.md">What's new</a> ·
  <a href="https://github.com/ProjectViventium/viventium-ai/discussions">Community</a>
</p>

<p align="center">
  <img src="docs/images/menu-bar.png" alt="The V in the menu bar: its panel explains each control" width="759">
</p>

<table>
  <tr>
    <td width="54%" valign="middle">
      <b>1. Download it</b>, open the file and drag Viventium AI into Applications. When macOS says
      <b>Not Opened</b>, choose <b>Done</b>, not Move to Trash. Then go to
      <b>System Settings › Privacy &amp; Security</b>, scroll down and click <b>Open Anyway</b>.<br><br>
      <b>2. Connect the AI accounts</b> you already have, then press <b>Done</b>. One is enough.<br><br>
      <b>3. Say hello.</b> The conversation opens by itself.<br><br>
      <a href="docs/install.md">Each step, with a picture</a>
    </td>
    <td width="46%" align="center">
      <img src="docs/images/connect.png" alt="Your AI accounts: Claude is on, ChatGPT and Grok each have a Connect button, and Done goes on" width="368">
    </td>
  </tr>
</table>

## What it does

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
      <a href="call/ui/lib/soul/SOULFACE.md">Add a face of your own</a>.
    </td>
    <td width="33%" valign="top">
      <b>Your Mac, your AI.</b><br>
      Your history and notes stay in files on your Mac. You choose the AI behind it.
    </td>
  </tr>
</table>

Talk, type, call it, or write on Telegram. It is one conversation.
In the top bar, **Mode** holds **Talk**, **Quiet** (it answers only when you speak to it, and finished work waits in the conversation) and **Listen**: tap one to turn voice on, tap it again to turn it off.
[Pair an iPhone](docs/install.md#pair-an-iphone) to keep talking while you move around.

## How it fits together

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-fits-dark.png">
    <img src="docs/images/how-it-fits-light.png" alt="You reach one Conscious Mind through the Mac app, the iPhone app or Telegram, by typing or by voice. On a Mac that runs voice, transcription can stay there: private, free and unlimited. Memory and context, and a personality with feelings and emotional reactions, shape every reply. Two xPerfect coordinators share Workers that run in parallel: one does what you ask, the other wakes the background agents that can help. Results are saved until they are delivered. At night, sleep and dreaming get the context ready for the next conversation." width="880">
  </picture>
</p>

The talk never waits for the work.

## Install

**Download.** [`Viventium-AI.dmg`](https://github.com/ProjectViventium/viventium-ai/releases/latest/download/Viventium-AI.dmg).
Open the disk image, drag **Viventium AI** into **Applications** and open it from there. Apple has not notarized the app
yet, so the first time macOS says **Not Opened**. Choose **Done**, not Move to Trash. Then go to
**System Settings › Privacy & Security**, scroll down, click **Open Anyway** and enter your Mac password if prompted.
Viventium AI uses the tools already on your Mac and downloads what it needs.
[Each step, with a picture](docs/install.md).

**Homebrew.** One line. After that the app updates itself.

```bash
brew install --cask projectviventium/tap/viventium-ai
```

macOS says **Not Opened** the first time here too: choose **Done**, then go to **System Settings › Privacy & Security**,
scroll down and click **Open Anyway**.

### From the source

Read it, change it, build your own.

On an 8, 16 or 24 GB Mac, setup in Terminal uses an AI account you already connected in Viventium AI.
If asked, choose a listed plan for Claude, ChatGPT or Grok and approve access in your browser.

You can chat without Apple’s developer tools. To build the menu bar app and nearby iPhone helper
from source, install Apple’s Command Line Tools first. The Mac download includes both.

Open Terminal in Applications › Utilities and paste both lines together.

```bash
(set -o pipefail && curl -fsSL https://github.com/ProjectViventium/viventium-ai/archive/refs/heads/main.tar.gz | tar xz) &&
cd viventium-ai-main && ./vx up
```

Keep Terminal open until setup finishes or Viventium AI says you can close it.
Keep `viventium-ai-main`. It holds your history and settings. Run `./vx up` there to start Viventium AI again.

### Updating a source install

Turn Viventium AI off from the V panel. If there is no V, run `./vx down` in `viventium-ai-main`.
Run the two install lines again from the folder that contains `viventium-ai-main`.
The download replaces Viventium AI's code in that folder and leaves its conversation history and
settings (its state and logs folders) as they are; `./vx up` then installs what changed and starts the new version.
Reload any Viventium AI page that was open.

Known limit: a file that a later release removes stays in the folder, and Viventium AI reads some of its folders by
name (its changes to xPerfect, the program that runs its Workers, and its prompts), so such a leftover could still
be used. A release that removes one of those says so in the [changelog](CHANGELOG.md), with what to delete.

## What you need

- A Mac with Apple silicon (M1 or later), 8 GB of memory or more, and macOS 15 or later.
- One AI account you already have: Claude, ChatGPT or Grok, unless your Mac runs the chat itself.
- Free disk space for the first setup:

| Memory | What runs on this Mac | Free space |
| --- | --- | --- |
| 8 GB | Talking, typing and word search | About 14 GB |
| 16 GB | Adds meaning search and a small local model for Deep Memory | About 14 GB |
| 24 GB | Adds a local voice that can laugh and sigh, for one call at a time | About 15 GB |
| 32 GB and up | All of this. Chat can also run fully on this Mac, with no account | About 35 GB |

<a name="what-stays-on-your-mac"></a>

## What leaves your Mac

What you say goes to the AI account you chose, so it can answer. Fully local, it stays on your Mac, except what you
ask it to look up. Your history, notes and memory are files on your Mac either way.
Suggestions after `@` come from your apps and from your history in Chrome, Edge, Brave or Arc, and stay between your
Mac and your paired phone until you pick one and send it.
A GIF search goes to GifSnap. A report from Help goes to Viventium AI's makers only when you press Send.
**Save a report**, in the Help menu and in Settings under **This Mac**, puts one small text file in your Downloads
folder. It lists programs and browser extensions by name or identifier, and your Mac's screens, sound, network and
permissions by kind, never by the names you gave them. It shows account types, limits, the reason an account gave
for a refusal, how long things took and when you talked in the last two days. It leaves out your conversations,
files and keys. It goes nowhere unless you send it.

By default, Viventium AI adds its build and the approximate time since the last check to one daily update check, without an ID or activity details.
Turn off **Share a daily count** in Settings under **This Mac** to keep checking for updates without sharing counts.
The AI program you connect may report its use to its maker.

In more detail: the API keys you add are kept in the macOS Keychain. Sign-ins are kept there or in files on your Mac,
depending on how you signed in. To use the Claude or Codex account already on your Mac, Viventium AI lets Claude Code or
Codex use its own saved sign-in, where it is kept. It keeps no copy on disk. It opens the Codex one itself for two things only:
to see whose account it is, and to put back a newer sign-in that an earlier version had kept in its own copy.
When a part is set to an online service, that
service receives what the request needs, through your own account: your words, and the photos and files you send with
them, for an online mind (with the time, and
the time zone and region your Mac is set to, so it knows where you are; for its first hello, also your name on the
Mac and on the account you connected; and what it keeps in mind of you, such as your coming days from your notes and, once you allow it, your
calendar), the sound of your voice for online hearing, the text to speak for an online voice, the task and its files
for an online Worker. On Telegram, your
messages and its replies go through Telegram, as any chat there does; calling from a browser away from home,
once you turn it on, reaches this Mac through your own Tailscale network, encrypted between your devices. Settings shows which parts are online,
and each can be moved to this Mac where it has the memory for it.
On a Mac with 8 GB of memory where you never chose how it hears you, a Grok or OpenAI key you connect does the hearing,
and your voice goes there while the microphone is on. To keep hearing on your Mac, then choose Parakeet in Settings,
under Voice.

The iPhone app reaches your Mac directly on your Wi-Fi. Once any phone is paired, in the app or in its browser, your Mac
also keeps a connection open to Viventium AI's relay, so the iPhone app reaches it away from home too. What you say and see passes
through it encrypted between the phone and your Mac. The relay sees the internet addresses of the two, the
public keys of both, and how much passes and when. Viventium AI's makers run it. The relay itself saves only how much passed in
the month, no key and no address. It has one monthly limit for everyone who uses it, and one Mac can use a twentieth
of it. Once either is used up, the phone works at home only until the next month. With no phone paired, your Mac
never contacts it. The [iPhone guide](ios/README.md#away-from-home) says how to use your own relay, or none.

To get to know you, it summarizes your conversations in Claude Code and Codex on this Mac, starting at its first run
with the newest month. This runs by itself while the Mac has 30 GB of free space, and the app has no switch for it. A
Claude Worker on your Claude account reads Claude Code's, a Codex Worker reads Codex's; a source with no Worker set up
is not read. On a new Mac, or where Viventium AI has not got to know you yet, its first look also goes through what else
macOS lets it read: the folders you allowed at setup, what your other apps keep in `~/Library/Application Support`, and
your messages and mail. One that breaks off may already have read some of it, and is tried again, three times in all.
One stopped for a call or a talk, or turned away by your plan before it read anything, does not count. Once one has done
its work, it does not come again. macOS asks you about the folders, but not about most of what those apps keep. Every
later pass reads only those conversations. What it reads goes to the AI it runs on. macOS keeps Messages and Mail closed
unless you give Viventium AI Full Disk Access yourself; it never asks for that. It is told to leave passwords, keys and
sign-ins alone. With nothing stored in Claude Code or Codex, it still takes this first look, once a Claude or ChatGPT
Worker is signed in.

If Viventium AI runs on your Grok plan and no Claude or ChatGPT plan is connected, or the one connected is out of usage
in the first 24 hours after you set up, a smaller first look comes first, and only a Mac set up with release 160 or
later gets it. It reads each folder you allow once: at setup, or later, when the first notes appear there or Grok
becomes your only AI. Each time, Viventium AI picks up to 12 recent notes, documents and message exports in the
Documents, Desktop and Downloads folders you allowed. It sends Grok the beginning of each, up to 8 KB of text, and the
day it was last changed, without file names. From message exports it sends only what you wrote yourself. A file is
skipped where the part it reads seems to hold a password, a key or a card number. It asks up to three of your plan's
models at once and takes the first useful answer. If that fails, it tries again, each time later, at most six times for
the same folders. If Grok refuses the notes because of one of them, they go again in smaller parts and that note stays
out. What comes back is up to 12 short lines about you, such as an appointment and its day. This look leaves your
messages, your mail, your other apps and your conversations in Claude Code and Codex unread. If you allow no folder,
nothing is read. The same notes can go to both. A Claude or ChatGPT plan that has usage again, or that you connect
later, can still take its own first look, as described above. That one goes through these folders too, and through your
messages and mail where macOS lets it. A Mac that was set up with an earlier release reads and sends nothing here.

If Viventium AI runs on your Claude or ChatGPT plan, the same smaller look can go to one of that plan's models, and only
during setup. A signed-in Claude or ChatGPT Worker can still take its own first look, as described above.

Only the Local setup uses your browser history to get to know you, entirely on this Mac. The
notes it writes are files in your Life folder: a summary of each conversation, and what it learned about you. Your
chosen AI and Workers can read these notes, including when they run online.

On Macs with a local memory model (16 GB of memory or more), that model also reads parts of a few recent notes,
documents and message exports in the Documents, Desktop and Downloads folders you allowed. It does this at setup, and
after an update from a version without it, until it has found something once. It is told to pick everyday topics and
leave out anything private. Up to three short phrases, copied from those files and at most eight words each, then join
what Viventium AI knows about you, with the file's date. Your chosen AI reads them, also when it runs online. This
check sends it neither the files nor their names. The first look above is different: it reads the folders you allowed
too, and what it reads there goes to the AI it runs on. Where your chat takes the smaller look, this check is left out once
that one has found something.

Viventium AI's mood is simulated, and it is not a therapist.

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

<p align="center">
  <a href="https://xperfect.ai">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/images/xperfect-banner-dark.jpg">
      <img src="docs/images/xperfect-banner-light.jpg" alt="xPerfect.ai: your expertise, multiplied. The company behind Viventium AI" width="880">
    </picture>
  </a>
</p>

<p align="center">
  AI Workers for the work that matters, finished and checked.<br>
  <a href="https://xperfect.ai"><b>Visit xPerfect.ai</b></a>
</p>
