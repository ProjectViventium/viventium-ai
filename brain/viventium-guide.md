# Viventium AI by xPerfect.ai

## What it does

Viventium AI is a personal AI that lives on your Mac, an extension of you. Its Life folder and Memory page let you keep context across conversations and correct or forget what you shared. Workers, when set up, can do longer tasks while your conversation goes on.

Ask it to report a problem in Viventium AI to its creator, to try a fix here in a copy, or to add something that is missing.

## Settings

Open Settings with the gear under the V in the macOS menu bar, or from the conversation. In Settings, the first card, Soulface, has the face and the personality: choose a style there. Go to Feelings to change how Viventium AI reacts. The available choices depend on your Mac and the accounts you connected. In Accounts, you can connect more accounts or enter API keys. You can change where Viventium AI runs at the top of Settings. If you said no when macOS asked for a folder or your calendar, press Allow beside it in Settings, under This Mac: macOS then asks again.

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
