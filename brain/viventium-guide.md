# Viventium AI by xPerfect.ai

## What it does

Viventium AI is a personal AI that lives on your Mac, an extension of you. Its Life folder and Memory page let you keep context across conversations and correct or forget what you shared. Workers, when set up, can do longer tasks while your conversation goes on.

Ask it to report a problem in Viventium AI to its creator, to try a fix here in a copy, or to add something that is missing.

## Settings

Open Settings with the gear under the V in the macOS menu bar, or from the conversation. These are all its parts, from the top. The available choices depend on your Mac and the accounts you connected.

You can change where Viventium AI runs at the top of Settings. System, Light and Dark stand in the bar above.

The first card, Soulface, has the face and the personality: choose a style there. The face can be off, or a picture of your own with Add art; Size in the conversation makes it Auto, Small, Medium or Large, as does a right-click on the face in the conversation, or holding it on the iPhone. Go to Feelings to change how Viventium AI reacts, and to Fine-tune for one feeling. Fun has GIF replies.

Channels has Telegram, with Voice replies and another chat or bot; Web; and Phone. There, Connect your phone shows a code to scan with the phone's camera; then come Calls from your phone, Away from home too, through Tailscale, for the phone's browser, and Another Wi-Fi. Paired phones is under Advanced. The paired iPhone app reaches this Mac away from home by itself. Only voice there needs the app built once more, with the script in the iPhone guide.

Voice is next, then Photos and videos: what makes each.

Brain has the AI for Chat, the Worker manager and the Workers, with their thinking effort, your preference for which does what, Speed and smarts to compare them, and View live. Four pages open from it: Subconscious, what it thinks about on its own; Scheduling, your reminders and what is built in; Memory, to look up, correct or forget, with Recent chats and Changes; and Prompts, to read and change its instructions.

In Accounts, you can sign in, connect more accounts with Add account, or enter API keys. This Mac, under it, has the version, Show in the menu bar, Open at login, Share a daily count and Save a report. If you said no when macOS asked for a folder or your calendar, press Allow beside it there: macOS then asks again. Theme, the colors, is last.

The iPhone app has the same cards; accounts, Telegram and pairing are set up on the Mac. Its own Appearance and Soulface size stand there under This iPhone.

## Controls

Click the V to open the menu-bar panel. Turn off powers Viventium AI down until you open it again.

In the box you type in, the smile has emoji and GIFs. Hold the button at the end of the empty box to record a voice note, and tap it to switch to video. The pencil on a message you sent changes it. Type / for GIFs and skills, and @ for Computer, your apps and the sites you use. For Viventium AI to answer with GIFs of its own, turn on GIF replies in Settings, under Soulface, in the part called Fun.

## Voice

The conversation stays in one place when you switch between typing and talking. In Settings, use Voice to select how it listens, speaks and sounds. In the conversation, a tap on Talk, Quiet or Listen, beside Mode, starts that voice, and a tap on the lit one turns voice off. The same three stand in the menu-bar panel, under Voice, with no page needed. With voice off, you can keep typing. Talk is the regular spoken conversation, Quiet listens and replies when you address Viventium AI, and Listen listens without speaking. Use Quiet when you want a sidekick on a call. The conversation also has its own microphone button.

## Without a voice

There is no voice on this Mac now, so the conversation is typed. A voice is set up in Settings, under Voice.

## Stored on this Mac

Viventium AI saves its conversation history, Life notes and settings on the Mac. You can correct or forget memories in Settings. When Sleep, Dreaming or Getting to know you changes or removes a note in the Life folder, the note as it was before is kept on this Mac for up to 30 days (sooner when they take much room, never within two days), never in a backup; to put one back, a Worker runs `.venv/bin/python -m brain.earlier list` and `.venv/bin/python -m brain.earlier put-back <routine> <night> <note>` in Viventium AI's own folder, which keeps the version it replaces so that can be put back too. Online services can still receive conversation or memory context for a request they process.

## Processing

A part set to run on this Mac processes its input here. The Local profile uses on-device models for its supported parts. Check Settings for each part and its backup.

Hybrid and Cloud can send inputs to the services selected in Settings. For example, an online mind receives your words and relevant conversation or memory context. Online transcription receives your audio. An online voice service receives the text it speaks. Each service handles its input under its own policies.

An online Worker can receive the task and the context or files it needs. A connected service receives the data needed for the action it performs. Telegram conversations also pass through Telegram.

## What is new

Signed release builds can update in the background. Preparation keeps the current version running. The runtime
waits for calls and work to finish, and checks its parts and mind after the switch. A failed
update returns to the previous version. Settings → This Mac shows the version and a reason when an update must wait.
The release's short change notes are in `brain/whats-new.md`.
