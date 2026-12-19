# Viventium on iPhone

Use the iPhone app to type and call in the same conversation as your Mac.
The Mac runs the assistant. The iPhone uses that connection and needs no
separate Viventium account.

## Install and pair

1. [Set up Viventium AI on your Mac](../docs/install.md). Use the Mac app
   and the iPhone source from the same release.
2. On the Mac, open `ios/Light.xcodeproj` in Xcode and let it resolve the
   pinned packages. Select the app target, then choose your team in
   **Signing & Capabilities**. Choose your iPhone with iOS 17 or later as the
   destination. Choose **Product → Run** to install the app.
3. Keep both devices on the same Wi-Fi. In Viventium on the Mac, open
   **Settings → Channels → Phone** and select **Connect your phone**.
4. Open Viventium on the iPhone and scan the code on the Mac. Allow local
   network access when asked. Chat opens after pairing. Tap **Voice call**
   to talk and allow microphone access when asked.

## The experience

1. The pairing link contains a one-time code and the Mac’s certificate
   fingerprint. The app checks the pin and remembers
   a successful pairing when the room connects. A failed replacement can return
   to the previous Mac.
2. Chat opens automatically. The two [menus](https://developer.apple.com/design/human-interface-guidelines/menus)
   at the top show the current Soulface and size. Tap the face name to change
   its style. Tap **Auto**, **Large** or **Small** to change its size. Auto
   adapts to the conversation. Tap a small face to expand it. These choices
   stay on the phone for this Mac. Sound and **Voice call** sit in the same row.
   Open **iPhone Settings** to follow the system appearance or choose a light or
   dark theme, adjust captions, check camera and microphone access or open iOS Settings.
   The sheet keeps the room and draft in place. Appearance and caption size
   stay on this device. Account, model and channel administration stays on the Mac.
   An older Mac may show **Settings** and its original controls. The new Soulface
   menus and chat connection checks require the matching Mac code.
3. Tap **Voice call** to join the same room. Chat starts quiet. The native
   call owns the microphone. Switch to **Chat** to type during the call.
   Tap the timer to return, or use the top bar to change mode, mute, silence
   playback or end the call directly. Ending keeps a draft in the open page.
   A recently active voice conversation resumes without another greeting,
   even if the app reopens in a new room. This uses the same 30-minute pause
   as Life. Native controls and a meter remain if the renderer cannot draw.
4. Use **Talk**, **Wing**, or **Listen only**. The selected mode follows the
   Mac’s confirmation. The phone shows words as the assistant speaks and keeps recent
   completed replies visible even with sound off. End releases the microphone
   and returns to the conversation. Muting the mic during a reply lets it
   finish with its caption. The phone stays muted until you unmute it.
5. When the Mac is unreachable the phone retries automatically. Tap or drag
   the waiting field to light it up. Reduce Motion disables the effect.
   A brief connection notice waits for the conversation to be usable.
   While typing in the foreground, the paired page checks whether the Mac
   can respond. After repeated misses, Send waits for a successful check.
   The app keeps unsent text in the open page and never sends it automatically.
   Closing the app or losing the web process can discard unsent work.

## Calls in the background

An active call uses CallKit and the system call audio route. Keep the call
running when switching apps. The app follows [iOS route changes](https://developer.apple.com/documentation/avfaudio/responding-to-audio-route-changes)
and rechecks media after CallKit reactivates audio. Select an available call
device with the route picker. A connected Bluetooth device needs hands-free
calling support for two-way voice. Verify input and output on each real device.
A file-only test cannot establish headset audio or recovery from a cellular call.

## Connecting nearby

The Mac starts its bundled Nearby helper while phone access is on and the saved
network is active. It checks the selected Wi-Fi address and the running LiveKit
server before offering the page, signaling and media over Bonjour. A second
active Wi-Fi interface disables this helper. The standard LAN route remains
available on the saved network. The Mac closes the helper when it detects a
network change. A temporary visit on another Wi-Fi permits an existing phone
through the normal restricted route. It cannot start a new pairing through Nearby.

The phone uses [Apple peer-to-peer networking](https://developer.apple.com/documentation/Network/NWParameters/includePeerToPeer)
and a direct connection with the same pinned origin. This can help when a router
isolates its clients. It still requires an available route, an awake Mac and local
network permission. The helper does not provide an internet relay.

## Boundaries

- Keep the Mac awake and reachable. Pairing uses local HTTPS with a pinned
  certificate. LiveKit carries calls. Pairing by itself does not enable
  access over the internet.
- The paired page uses the existing editor and transcript. WebKit capture is
  denied. The native call accepts a handoff only from its paired main frame.
  The token route checks the page and its owner before minting the voice leg.
  The native audio metadata is a routing hint. It grants no access.
- Call setup waits for both room and audio readiness. After a media drop, the
  app waits for sustained packet progress before signaling readiness. The agent
  can hold interrupted playout for up to 24 seconds per speech. Packet activity
  alone cannot prove that words reached the listener.
- During an active sentence the Mac pauses LiveKit’s audio and synchronized text
  together. It allows up to eight seconds within that total budget for the same
  signed phone call to return, open a fresh receiver and confirm media readiness.
  A different call, a stop or an expired wait discards the rest of the speech.
  [RoomIO](https://github.com/livekit/agents/blob/main/livekit-agents/livekit/agents/voice/room_io/_output.py)
  may drop queued audio on pause. The Mac keeps up to 400 ms of outgoing speech in
  memory for this gap. Only a replaced subscriber can receive this overlap. A
  brief repetition is possible. A word already in flight at the end of playback
  may be lost. No extra player, new model turn or stored audio file is involved.
- The phone uses [LiveKit synchronized transcriptions](https://docs.livekit.io/agents/multimodality/text/)
  for provisional words from the active agent’s audio track. A [signaling drop](https://docs.livekit.io/intro/basics/connect/#network-changes-and-reconnection)
  hides them until fresh words arrive on the same stream and audio route. A
  track replacement or a completed reply clears this preview.
  A [late subscriber](https://docs.livekit.io/transport/data/text-streams/)
  cannot join a text stream in progress. After an authorized full rejoin, new
  words from LiveKit’s synchronized text output refresh the temporary preview
  through the current receiver’s versioned reply snapshot. A provisional
  phrase does not enter the saved transcript. The separate saved snapshot keeps up to four replies, prioritizing the newest within a 12 KiB
  text budget. Longer text stays in Chat. The agent uses LiveKit RPC first.
  A short-lived notice can route the same request through the paired page.
  A changed track, generation, phone, or call invalidates a stale response.
- The app obscures the conversation when inactive. Store recordings, codes,
  logs, test profiles and screenshots outside the source checkout.

## Simulator verification

Build the app with the pinned Swift packages. Run the web and agent components
from this checkout with a dedicated test profile, test-only ports, a reachable
local name, and local speech and model services. Never point QA at a live profile.

```sh
(cd ios/LightCore && swift test)
xcodebuild build-for-testing -project ios/Light.xcodeproj -scheme Light \
  -destination "platform=iOS Simulator,id=$SIMULATOR_ID" CODE_SIGNING_ALLOWED=NO
```

Use the matching xctestrun with test-without-building. Run tests serially.
Use the Debug Simulator build for launch arguments that specify local file paths.
The call cases use an isolated host. Set TEST_RUNNER_VIV_RETAINED=1 for a
paired Simulator and TEST_RUNNER_VIV_SHOTS to an empty private directory.

| Check | Fixture and assertion |
| --- | --- |
| CompanionTests/testChat | Pass TEST_RUNNER_VIV_SCAN on first use and TEST_RUNNER_VIV_TURNS for the private log. Match the fresh typed exchange and the exact visible answer before and after relaunch. |
| CompanionTests/testPhoneSettings | With a test room and its turn log, open Settings over an unsent draft, change the caption size, reopen, restore the choice and send once. Check the answer on screen. Exercise an older toolbar and the current phone button separately. |
| CompanionTests/testCaptionSizeAfterRelaunch | Change the caption size, close the sheet, relaunch without a scan, verify the choice and restore the original size. |
| CompanionTests/testPhonePermissions | Check the app-specific iOS Settings destination and two-way sync. Requires a Simulator runtime with a working Settings app index. Reaching only the system root fails this check. Record a separate real-device result. |
| CompanionTests/testPhoneToolbar | Check sound and call controls at the top, 44-point targets, appearance, relaunch and the return to System. Repeat with an older Mac. |
| CompanionTests/testCallInChat | Supply a silent WAV in TEST_RUNNER_VIV_SILENT. Verify mode changes, mute, Home and return, hang-up from chat and the retained draft. Sample the room across the call. |
| CompanionTests/testPhoneFaces | Open each built-in face on the paired Simulator. Inspect the captured images. Check Small, expand and restore Auto. |
| CompanionTests/testPersonalize | Use TEST_RUNNER_VIV_RETAINED=1. Select Filament, relaunch, verify, then restore Field. Supply the silent fixture to check the same face in voice and chat during a call. |
| CompanionTests/testFailedCall | Supply a missing test audio path. Check safe failure, both exits and the absence of stale call controls. |
| CompanionTests/testModes | A silent mono WAV in TEST_RUNNER_VIV_SILENT enables manual rendering. Check mute in the call and in chat, both other modes, redial and Talk. |
| CompanionTests/testDraftReconnect | Set TEST_RUNNER_VIV_DROP_HOST=1 with a controlled test host. Stop after the draft screenshot. Restart after the offline screenshot. Check disabled Send, retained text and one exchange. Repeat with TEST_RUNNER_VIV_ERASE=1. Clear and retype offline and verify recovery stays pending. |
| CompanionTests/testWaiting | Start with the test host down. Restore it after the drag screenshot. Check automatic return. |
| CompanionTests/testReplacement | Set TEST_RUNNER_VIV_BAD_SCAN to a non-working test link. Return to the saved Mac and relaunch. |
| CallTests/testACallFromThePage | Set TEST_RUNNER_VIV_VOICE to mono WAV, VIV_HEARD to a new file and VIV_TURNS to the test event log, each with the TEST_RUNNER_ prefix. Set VIV_CHAT_RETURN=1 and provide VIV_QUESTION and VIV_EXPECT to match the spoken input and visible answer. Run normally, then with VIV_RECONNECT set to quick or full between turns and speaking or speakingFull for a quick or full reconnect during reply audio. |

For a longer reply, set TEST_RUNNER_VIV_LIVE=1 to require a visible partial
caption before the completed answer. During a mid-reply interruption the test waits
for the reconnect acknowledgement before checking for fresh words. Use
TEST_RUNNER_VIV_SPEAK_MS to interrupt later in a reply, up to 5000 ms after
speech begins. The full reconnect case must show one question, a hold, a
fresh subscription, a confirmed resume, and the answer in the same room.
Verify the first and last words on the received track. Set
TEST_RUNNER_VIV_MID_MUTE=1 for a separate long answer. The test mutes after
the first words and checks the completed reply before unmuting. Use
a new screenshot folder in TEST_RUNNER_VIV_SHOTS for each run.
Verify the actual received audio independently against the answer. The
Simulator injects a file in place of microphone input, captures the received
track and keeps the speaker silent. A device check is still required for
camera scanning, acoustic quality, interruptions by iOS, CallKit, locked-screen
audio, power consumption and network changes outside the test host.

For an interruption during speech, compare two elapsed times from the same
SDK simulation. The first ends when the room reconnects and the Mac confirms
listening. The second ends after the renderer receives 120 ms of speech above
approximately −43 dBFS after that acknowledgement. It measures delivery at
the app. The signal may have continued through a signaling reconnect.

## Private device test

An expired local build may show “No Longer Available.” Use the same signing
team and bundle identifier to install over it. Confirm the device in
[Device Hub](https://developer.apple.com/documentation/xcode/managing-your-simulated-and-physical-devices-in-device-hub).
Use a separate test Mac and verify wireless transport before each device run.
Never reuse a live profile.

The physical Debug trial requires a new VIV_TEST_PROFILE UUID and
VIV_VOICE_PROOF=1. VIV_TEST_VOICE=1 selects a file-only call and suppresses
the web audio output. Use a synthetic PhoneTrial.wav and a fresh one-use
PhoneTrial.png in the app cache. The trial uses its own preferences and web
store. Confirm a second launch without an image and a real answer after
reconnection. Verify the native caption view, the received track and the
matching completed turn. Keep the recordings private. Use VIV_TEST_CLEANUP=1
with the same trial UUID to clear only its test data after verification.

[iPhone Mirroring](https://support.apple.com/en-mide/120421) does not supply
camera or microphone access. This silent trial cannot certify acoustic
quality, camera scanning, or a call over an untested network.
