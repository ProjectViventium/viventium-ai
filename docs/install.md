# Install Viventium AI

Your first conversation, with a picture of each step.

**[Download for Mac](https://github.com/ProjectViventium/viventium-ai/releases/latest/download/Viventium-AI.dmg)**

Using Terminal? [Install from source](#install-from-source).

## 1. Download and open

Open the downloaded disk image and drag **Viventium AI** into **Applications**. Apple has not notarized the app yet,
so the first time you open it macOS says **Not Opened**. Choose **Done**, not Move to Trash. Then go to
**System Settings › Privacy & Security**, scroll down, click **Open Anyway** and enter your Mac password if prompted.
macOS asks this once. If you are not an administrator of this Mac, it asks for an administrator's name and password.

<img src="images/install-1-download.png" alt="Drag Viventium AI from the left to Applications on the right, along a ribbon of glass. Under it, the Open Anyway step." width="524">

Open **Viventium AI** from Applications. Its icon is a **V** in coloured glass.

## 2. Let the Mac get ready

On Apple silicon, a new installation downloads its own tools. You do not need to install Python or Homebrew.
Stay online while it downloads what it needs.
If **Viventium AI cannot reach the internet** appears, check your connection, VPN or proxy. Setup resumes automatically.
Viventium AI retries interrupted downloads automatically. If the service asks you to wait, setup shows when
it will resume, even if you reopen the app. If the connection keeps dropping at the same point,
setup tries a fresh transfer and then waits for a reconnect. You can also click **Try again**.
If Viventium AI cannot verify the download service, check your Mac’s date and time or try another network.
Setup resumes when you reconnect. If it cannot save a file, check that you can save files in your home
folder and click **Try again**. If you need more space, setup resumes when you make room.
You can connect your AI while setup continues. If setup closes before the first answer,
open the app again to continue. If a speech file has to wait, you can still
type in a ready conversation.

## 3. Connect your AI

You can press **Connect** right away. If something still has to be prepared, the sign-in opens by itself afterwards.
One account is enough. Connect the others here too, if you like: this screen stays until you press **Done**.
Everything else gets ready behind it.
One account answers in chat, and the others stand by. You can change which one in Settings.
Once an account can chat, **Voice** names the voice that speaks. You can leave it as it is.
Press play to hear it, or its name to choose another one. A voice you choose stays when you connect more accounts.
**Subscription** or an enabled switch means the account is already connected.
If a plan is off or unavailable, you can choose a different plan.
If the first plan cannot answer, connect another one. Setup can use it and keeps your saved preferences.
While a plan check or approval is pending, setup can use another ready plan. It waits before using a saved API key.
If your saved account was rejected, choose **Reconnect** or **Another account**.
If only a key is saved, **Connect plan** adds a subscription.
Using a saved API key can incur charges.

If Codex already has a compatible ChatGPT subscription, setup shows **ChatGPT** once.
You can start without another sign-in. At a plan limit, the reset time appears when the provider supplies it.
You can choose another available plan. Codex can also run worker tasks.
Any supported Mac runs with one account. With 32 GB of memory or more it can also run fully on the Mac, with no account.
If setup says **Optional**, you can skip sign-in.

To add an account, click **Connect** beside it.
A desktop app can be signed in while the browser still needs your approval.
If you see **Opens in browser**, its page opens by itself.
If you see **Finish in browser**, switch to your browser. It may recognize your account.
Check the account shown, sign in or get a plan if asked, and approve access. Grok may show **Grok Build**.
Return to Viventium AI when you finish. If sign-in fails, click **Retry** when it appears.

For an API key, click **or API key** beside the provider. If the option is hidden, click **More choices** first.
You can also add accounts later in Settings.

<img src="images/connect.png" alt="Your AI accounts: Claude is on, ChatGPT and Grok each have a Connect button, and Done goes on" width="460">

Viventium AI can save the files you ask for in the folders you allow.
During setup, macOS asks for access to your folders, calendar and microphone.
It asks for camera access only if you allow microphone access and your Mac has a camera.
Choose **Allow** for the microphone to talk by voice and for the camera to send video notes. You can also type.

## 4. Say hello

Press **Done**, and the conversation opens as soon as everything is ready. Viventium AI asks you one short question, by name, and waits.
In the Mac window, when Viventium AI has said it aloud and macOS already allows your microphone, **Talk** then turns on
by itself, this one time, so you can simply answer. Tap **Talk** to turn it off. If you type instead, or say nothing for
about a minute, it turns off by itself.
You can also type at the bottom and press **Send**. If your answer starts a task, Viventium AI gets to work.
Otherwise, the V panel in the menu bar can highlight Settings and, when voice is available, Quiet.

Look just above the message box for the selected model and plan. **Local** means chat uses a model on this Mac.
Select that line to open **Brain**. At the top center, **Mode** turns voice on: tap **Talk**, **Quiet** or
**Listen**. Tap another to change it, or tap the lit one to turn voice off.
If you have two or more named inputs, use the arrow beside the microphone to choose one.
Use the speaker to mute this page. Replies stay visible.
Open **Settings** to follow the system appearance or choose a light or dark theme.

The Mac window uses the microphone answer you gave macOS, and asks nothing more.
To change it, use **System Settings → Privacy & Security → Microphone**. A browser manages its own microphone permission.
Recording a video note also needs Camera access. You can change it in the same Privacy & Security panel.

If a browser shows **Turn on sound**, click it to hear the greeting. If you muted playback, press the speaker again.

While setup runs, Viventium AI looks for context for your first conversation. macOS may ask about your calendar and
folders. You can decline and still chat. A folder you decline stays closed to Viventium AI, but declining does not stop
the first look described below. Viventium AI keeps its notes about you in a folder of its own in Documents, your Life
folder (`~/Documents/Viventium/Life`). macOS asks about Documents and about your calendar separately. Allow Documents if
Viventium AI may look at your own files there. Allow both if it may also keep a note of your coming days. Said no and
changed your mind? Open Settings, press Allow under This
Mac, and macOS asks you again. For its first question, your chosen AI gets the name on your Mac. With a ChatGPT
or Grok plan, it can also get the name on that account. If the name on your Mac is a person's, it goes by that one.
What it has learned from your notes can help it tell who is there, and help it later in the conversation.

On Macs with a local memory model, that model reads parts of a few recent notes, documents and message exports in
the Documents, Desktop and Downloads folders you allow. It does this at setup, and after an update from a version
without it, until it has found something once. Up to three short phrases copied from those files, with the file's
date, can reach the AI you connected; from this check, the files and their names do not. On an 8 GB Mac this local
check is unavailable.

When connected, a Claude Worker handles Claude Code history and a Codex Worker handles Codex history. Each uses its own
account. On a new Mac, or where Viventium AI has not got to know you yet, the Worker's first look also goes through the
folders you allowed, what your other apps keep in `~/Library/Application Support`, and your messages and mail if macOS
lets it. One that breaks off may already have read some of it, and is tried again, three times in all. One stopped for
a call or a talk, or turned away by your plan before it read anything, does not count. Once one has done its work, it
does not come again. macOS does not ask you about most of what those apps keep. Every later pass reads only the stored
conversations. What it reads goes to the AI it runs on. macOS keeps Messages and Mail closed unless you
give Viventium AI Full Disk Access yourself in System Settings; it never asks for that. The first look needs 30 GB of
free space and a signed-in Claude or ChatGPT Worker, or the Local setup, where all of it stays on this Mac. If Viventium
AI runs on your Grok plan and no Claude or ChatGPT plan is connected, or the one connected is out of usage in the first
24 hours after you set up, a smaller first look comes first, only on a Mac set up with release 160 or later. It reads
each folder you allow once, at setup or when the first notes appear there: the beginning of up to 12 recent notes,
documents and message exports at a time, up to 8 KB of text from each, goes to Grok with the day it was last changed
(to up to three of your plan's models at once; at most six times for the same folders, each later than the last, if it
fails), without file names. From message exports it sends only what you wrote yourself. If you allow no folder, it
reads nothing. The same notes can go to both. A Claude or ChatGPT plan that has usage again, or that you connect later,
can still take its own first look, as described above. That one goes through these folders too, and through your
messages and mail where macOS lets it. A note Grok refuses to read is left out; the others go again in smaller parts. A
file is skipped where the part it reads seems to hold a password, a key or a card number. A Mac that was set up with an
earlier release reads and sends nothing here. This look leaves messages, mail, other apps and your Claude Code and
Codex conversations unread. If Viventium AI runs on your Claude or ChatGPT plan, the same smaller look can go to one of
that plan's models, and only during setup. A signed-in Claude or ChatGPT Worker can still take its own first look, as
described above. This first look uses browser history only when Viventium AI runs fully on this Mac.

## Install from source

On an 8, 16 or 24 GB Mac, setup in Terminal uses an AI account you already connected in Viventium AI.
If asked, choose a listed plan for Claude, ChatGPT or Grok and approve access in your browser.

You can chat without Apple’s developer tools. To build the menu bar app and nearby iPhone helper
from source, install Apple’s Command Line Tools first. The Mac download includes both.

In the [Terminal steps](../README.md#from-the-source), copy both lines together.
If the first line is cut off, scroll the code block to the right to see the end.
Keep Terminal open until setup finishes or Viventium AI says you can close it.
Keep `viventium-ai-main`. It holds your history and settings. Run `./vx up` there to start Viventium AI again.

## Pair an iPhone

**In the phone's browser,** on the same Wi-Fi as your Mac, with no app to install: on the Mac, open **Settings →
Channels → Phone** and choose **No app on this phone? Pair in the browser**. Scan the code. A phone new to
your Mac warns once: choose to go on, and the page shows how to trust your Mac's certificate.

**With the iPhone app,** also away from home. It is not in the App Store yet, so you build it with Xcode 26 or
later. Use the iPhone source from the same release as your Mac app.

- **Mac download or Homebrew.** Find your Mac app’s version in [Releases](https://github.com/ProjectViventium/viventium-ai/releases). Download **Source code (zip)** and unzip it.
- **Source install.** Use your existing folder.

In that folder, open `ios/README.md` and follow **Install and pair**.
It covers the build for your iPhone and the one that has voice away from home.
Keep the Mac awake and both devices on the same Wi-Fi.
On the Mac, open **Settings → Channels → Phone**. Click **Connect your phone** if shown.
On the iPhone, open Viventium AI, scan the code and allow local network access if asked.

Chat opens by itself. Tap **Talk**, **Quiet** or **Listen** at the top to start voice, another to change it, and the
lit one to turn it off. Live words show in the conversation.
The icon beside the sliders shows where the voice plays: tap it for the speaker, the iPhone or your Bluetooth headphones.
Tap the sliders to open **Settings** for the appearance, the face's size and permissions.

| Chat | Voice, with **Talk** on |
|---|---|
| <img src="images/iphone-chat.jpg" alt="Chat on the iPhone, with Talk, Quiet and Listen at the top" width="220"> | <img src="images/iphone-talk.jpg" alt="Talk is lit at the top: tap it again to turn voice off" width="220"> |

## The V in the menu bar

Click the **V** to open the panel. Point at a control to see what it does at the top of the panel.

If voice is available, choose **Talk**, **Quiet** or **Listen** in the top row. You can speak without opening a page.
A dot on the V shows the active mode. Click the lit button again to return to chat only.
Your choice stays in effect after a restart.

<img src="images/menu-bar.png" alt="The V panel explains each control when you point at it" width="759">

## Work in the background

Ask for a file or some research. You can keep talking while a Worker handles the job.
The result appears in your conversation.

If a Worker asks permission, read the request. Open **Details** if you need more information.
Choose **No** if you are unsure. This may be the only choice if the change is unclear.

**Allow** gives permission for one action. Some requests also offer
**Allow everything for this job**. Choose it only if you want the Worker to
run commands and edit files for the rest of this job without asking again.
It also allows this job's requests of that kind that are already open.
A command can change or delete files too. A web page may still be asked for by itself.

A request you can allow waits up to seven days, one with only **No** about a minute. Then
Viventium AI refuses it, and the job may stop before it finishes.

When the file is ready, select its name in the conversation to read a note there, or **Download** to save a copy.

## Settings

Open **Settings** from the V panel. At the top, choose where Viventium AI runs.
With **Local** selected, you can see which model runs on your Mac.
Once the chat model and tools are ready, you can reopen Local chat without Wi-Fi.
If the optional memory model is unavailable, Local keeps word search working.
It retries meaning search in the background without restarting your conversation.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/settings-dark.png">
  <img src="images/settings-light.png" alt="Choose where Viventium AI runs in Settings">
</picture>

Open **Brain** and click **View live**. Send a message or start a call to see the steps Viventium AI takes.
Choose a region or a step to inspect it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/brain-dark.png">
  <img src="images/brain-light.png" alt="Brain view before the first conversation">
</picture>

## If something stops

### Not enough space

The Mac needs more free space for the first setup.
Free up the amount shown. Viventium AI goes on by itself.

<img src="images/not-enough-space.png" alt="Not enough space. Free up 18 GB. Viventium AI goes on by itself." width="460">

### Viventium AI did not start

A setup step did not finish. The window says which.
Press **Try again**. Setup goes on from where it stopped.

<img src="images/did-not-start.png" alt="Viventium AI did not start, with the reason and Try again" width="460">

Still stuck? The window's one line names the step; include it when you ask for help.

### App updates

If you use **Open at login**, leave it on. Before the next update check, close just the setup
window if it is idle. Wait for any installation or sign-in to finish first.

Viventium AI may restore a window you had open. Even if setup stays closed, macOS may ask for
microphone access. The update can finish while you decide.

If the window is gone and the usual **V** is missing from the menu bar, open **Viventium AI** once from
**Applications**. Wait a few minutes. If the app stays closed or still shows the old version,
leave the app and its files in place and ask for help.

## Later

- The installed app opens by itself when you log in. A copy run from source does not. To stop that, open **Settings** and turn off **Open at login** under
  **This Mac**. An update keeps your choice. After the first start macOS may show a notice, **App Background Activity**:
  Viventium AI can run in the background. There is nothing to do.
- **Turn off:** the power control in the V panel. Viventium AI rests until you open the app again, or until the Mac
  restarts when it starts at login.
- **Installed from source:** the viventium-ai-main folder holds Viventium AI's conversation history and settings, so keep
  it where it is. `./vx up` in that folder starts Viventium AI, and `./vx backup` keeps a checked copy outside it.
- **Remove:** turn off **Open at login**, turn Viventium AI off, then move Viventium AI from Applications to the Bin. Your Life notes,
  sign-ins and Viventium AI's own data folder (installed from source, the viventium-ai-main folder) stay on the Mac until
  you delete them.
