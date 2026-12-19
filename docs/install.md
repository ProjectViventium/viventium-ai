# Install Viventium AI

Your first conversation, with a picture of each step.

**[Download for Mac](https://github.com/ProjectViventium/viventium-ai/releases/latest/download/Viventium-AI.dmg)**

## 1. Download and open

Open the downloaded disk image. Drag **Viventium AI** into **Applications**.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/install-1-download.png">
  <img src="images/install-1-download.jpg" alt="Drag Viventium AI on the right to the Applications folder on the left." width="524">
</picture>

Open **Viventium AI** from Applications. Look for the large **V** on its icon.
If macOS blocks it, go to **System Settings › Privacy & Security**.
Click **Open Anyway** and enter your Mac password if prompted.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/install-2-applications.png">
  <img src="images/install-2-applications.jpg" alt="Finder shows Viventium AI selected in blue in the Applications folder." width="454">
</picture>

## 2. Let the Mac get ready

Viventium downloads the tools it needs. If your Mac already has Homebrew, Viventium uses it.
Otherwise, it keeps the tools in its own folder. You can connect your AI while setup continues.

## 3. Connect your AI

Click **Connect** beside **Claude**, **ChatGPT** or **Grok**. Sign in with that provider in your browser,
then return to Viventium. To use an API key, click **+**. You can add more accounts later in Settings.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/connect.png">
  <img src="images/install-3-connect.jpg" alt="Connect your AI with Claude, ChatGPT or Grok" width="460">
</picture>

On a Mac with 32 GB of memory or more, Viventium can also start with no account and run fully on the Mac.

On first launch, macOS may ask for microphone access as setup finishes. Choose **Allow** to talk by voice.
You can also type.

## 4. Say hello

When everything is ready, the conversation opens by itself. Viventium asks you one short question, by name, and waits
for your answer: type, or press the microphone and talk. Then, unless your answer starts some work, it tells you about
Wing and Settings, lighting each in the menu bar's panel.

Some browsers keep a page silent until you click on it. If yours does, the page shows **Turn on sound**: click it
(or click anywhere on the page, or start typing) and Viventium says hello. It waits for you rather than speak
into silence.

For that first question, Viventium uses your name on the Mac (or your connected account's name), with the time, the
time zone and the region your Mac is set to, and what it has learned about you so far (below). It asks for no
permission. These go to the mind Viventium runs on (the one you connected, or the model on this Mac).

While the Mac gets ready, Viventium starts getting to know you. In the background, a Claude Worker reads your recent
Claude Code conversations and a Codex Worker your Codex ones, each on its own account, and they write what they learn
into your Life folder. Your first question may name one recent thing from them. Your browser history is read only while
Viventium runs fully on this Mac, by the model on this Mac. Installing Viventium is the yes to this: nothing is asked.

## Install from source

Follow the [Terminal steps](../README.md#install) to start the conversation from source. Building the menu
bar app and the nearby iPhone helper also needs Apple's Command Line Tools. Both come with the Mac download.

## Pair an iPhone

[Build the companion app in Xcode](https://github.com/ProjectViventium/viventium-ai/blob/v0.5.1/ios/README.md#install-and-pair) using the same release as your Mac.
On the Mac, open **Settings → Channels → Phone** and choose **Connect your phone**.
With both devices on the same Wi-Fi, open the iPhone app and scan the code. Keep the Mac awake.

Choose a face and size in chat. The phone button starts a call. Open the settings button to adjust captions
and appearance on the iPhone.

| Choose a face | Talk with captions | Adjust the display |
| --- | --- | --- |
| ![The Soulface menu in chat](images/iphone-face.jpg) | ![A call showing its caption and mode controls](images/iphone-call.jpg) | ![Appearance and caption settings](images/iphone-settings.jpg) |

## The V in the menu bar

Click the **V** to open the panel. Point at a control to see what it does at the top of the panel.

Choose **Talk**, **Wing** or **Listen only** in the top row. You can speak without opening a page.
A dot on the V shows the active mode. Click the lit button again to return to chat only.
Your choice stays in effect after a restart.

<img src="images/menu-bar.png" alt="The V panel explains each control when you point at it" width="759">

## Work in the background

Ask for a file or some research. You can keep talking while a Worker handles the job.
The result appears in your conversation.

If a Worker asks permission, read the request. Open **Details** if you need more information.
Choose **Deny** if you are unsure. This may be the only choice if the change is unclear.

**Allow** gives permission for one action. Some requests also offer
**Allow commands and file edits for this job**. Choose it only if you want the Worker to
run commands and edit files for the rest of this job without asking again.
A command can change files too.

If you do not answer in time, Viventium refuses the request. The job may stop before it finishes.

When the file is ready, select **Download** beside its name in the conversation. Choose where to save it.

## Settings

Open **Settings** from the V panel. At the top, choose where Viventium runs.
With **Local** selected, you can see which model runs on your Mac.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/settings-dark.png">
  <img src="images/settings-light.png" alt="Choose where Viventium runs in Settings">
</picture>

Open **Brain** and click **View live**. Send a message or start a call to see the steps Viventium takes.
Choose a region or a step to inspect it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/brain-dark.png">
  <img src="images/brain-light.png" alt="Brain view before the first conversation">
</picture>

## If something stops

### Not enough space

The Mac needs more free space for the first setup.
Free up the amount shown. Viventium goes on by itself.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/not-enough-space.png">
  <img src="images/not-enough-space.jpg" alt="Not enough space. This Mac needs 18 GB more. Free the amount shown on your Mac." width="572">
</picture>

### Viventium did not start

A setup step did not finish. The window says which.
Press **Try again**. Setup goes on from where it stopped.

![Viventium did not start, with the reason](images/did-not-start.jpg)

Still stuck? The window's one line names the step; include it when you ask for help.

### App updates

If you use **Open at login**, leave it on. Before the next update check, close just the setup
window if it is idle. Wait for any installation or sign-in to finish first.

Viventium may restore a window you had open. Even if setup stays closed, macOS may ask for
microphone access. The update can finish while you decide.

If the window is gone and the usual **V** is missing from the menu bar, open **Viventium AI** once from
**Applications**. Wait a few minutes. If the app stays closed or still shows the old version,
leave the app and its files in place and ask for help.

## Later

- In **Settings**, look under **This Mac** for **Open at login**.
- **Turn off:** the power control in the V panel. Viventium rests until you open the app again, or until the Mac
  restarts when it starts at login.
- **Installed from source:** the viventium-ai-main folder holds Viventium's conversation history and settings, so keep
  it where it is. `./vx up` in that folder starts Viventium, and `./vx backup` keeps a checked copy outside it.
- **Remove:** turn off **Open at login**, turn Viventium off, then move Viventium AI from Applications to the Bin. Your Life notes,
  sign-ins and Viventium's own data folder (installed from source, the viventium-ai-main folder) stay on the Mac until
  you delete them.
