# Viventium AI on iPhone

Use the iPhone app to type and call in the same conversation as your Mac.
The Mac runs the assistant. The iPhone uses that connection and needs no
separate Viventium AI account.

## Install and pair

1. [Set up Viventium AI on your Mac](../docs/install.md). Use the Mac app
   and the iPhone source from the same release. For a source install, use your existing folder.
   For the Mac download or Homebrew, find your Mac app’s version in [Releases](https://github.com/ProjectViventium/viventium-ai/releases).
   Download **Source code (zip)** and unzip it.
2. On the Mac, open `ios/Light.xcodeproj` in Xcode 26 or later and let it resolve the
   pinned packages. Select the app target and open **Signing & Capabilities**.
   Choose your team, and change **Bundle Identifier** to one of your own, such as
   `com.example.viventium`: Apple refuses the one in the project for any other team.
   Choose your iPhone with iOS 17 or later as the destination. Choose
   **Product → Run** to install the app.
   For voice away from home, build it once more with the script: run
   `bash ios/tools/build-device.sh` in the folder that holds `ios`. It uses the team and
   identifier you chose. Then open **Window → Devices and Simulators** in Xcode, select
   your iPhone, click **+** under **Installed Apps** and choose `Light.app` in
   `~/Library/Developer/Xcode/DerivedData/Light-Receiver/Build/Build/Products/Debug-iphoneos`.
3. Keep both devices on the same Wi-Fi. In Viventium AI on the Mac, open
   **Settings → Channels → Phone** and select **Connect your phone** if shown.
4. Open Viventium AI on the iPhone. During setup, allow the camera to scan,
   the microphone for calls and notes, and Local Network to reach your Mac.
   Scan the code on the Mac. Chat opens after pairing. You can chat by text
   with the microphone off. Tap **Talk**, **Quiet** or **Listen** to start voice.

## The experience

1. Open the Mac’s pairing code on the phone. The link contains a one-time code
   and the Mac’s certificate fingerprint. The app checks the pin and remembers
   a successful pairing when the room connects. A failed replacement can return
   to the previous Mac.
2. Chat opens automatically. The top bar holds **Settings**, **Talk**, **Quiet**,
   **Listen** and playback sound. The typing area stays available. Scroll the
   messages to reveal a temporary divider. Tap to expand or restore the
   conversation, or drag to choose its height. The transcript floats over the
   face without resizing it. On iOS 26 and later the sheet under the raised
   transcript is native Liquid Glass, and the face glows through. The three
   modes at the top stand on it too, in the same bar while you type and while
   you talk. On earlier iOS versions WebKit blurs what is behind the text and
   the bar keeps its own look.
   Open **Settings** once. The Mac's settings come first: scanning its code
   opens them too. **This iPhone** stands at the end of the same sheet with
   appearance, Soulface size (**Auto**, **Small**, **Medium**, **Large**) and permissions. A
   phone paired before that, or removed on the Mac, scans the code once more.
   The sheet keeps the room and draft open. **Soulface** is in the shared settings. The phone remembers its
   own size for each paired Mac.
   The rest of the Mac's settings are there too, with Memory, Scheduling,
   Subconscious and Prompts. Keys, sign-ins, channel setup, installations and
   system actions stay on the Mac. **Remove** stops settings access
   without ending chat or calls. Forgetting paired phones also ends all grants.
   A temporary call visit does not include settings.
3. Tap **Talk**, **Quiet** or **Listen** to start voice in chat. Tap another
   mode to switch. Tap the selected mode again to stop, including while it
   starts. Mute the microphone or playback in the top bar. Mute during
   connection discards the opening words and blocks input until you unmute.
   The voice plays from
   the iPhone's loud speaker, or in the headphones or car that are connected. The
   icon beside Settings shows which one. Tap it and pick another in Apple's own
   list. If you pick the iPhone, at the ear, the next call starts there too. The Mac confirms
   the initial mode before microphone publication. An unmuted call shows
   **On** to VoiceOver when audio is active and the Mac confirms listening.
   A recently active voice conversation resumes without another greeting
   within the same 30-minute window as Life.
4. Live words and completed replies appear in the conversation. If its page
   loses the connection during a call, for example behind a lock, the words it
   missed stand under the top bar until the next reply (an
   older Viventium AI on the Mac does not tell the phone of this). Muting the
   microphone during an answer lets playback and the words finish. The
   microphone stays muted until you unmute it. Ending voice releases it and
   keeps the open draft in place.

   A matching Mac signs the chosen mode on this phone’s call leg. The app
   checks the signed choice and the voice agent’s support before publishing.
   Without both it asks a compatible agent to confirm the mode. A conflicting
   signed mode stops the start. A replacement voice agent requires a fresh
   selection so the first mode cannot overwrite a later choice.
5. Chat opens on the saved conversation while the iPhone looks for the Mac.
   A line by the message box tells you when the Mac is away. You can still
   press **Send**. Saved text messages go once when the same Mac returns,
   even after you close the app. A draft or an unfinished edit waits for you.
   Choose an unsent file or GIF again after reopening. The app saves voice
   and video recordings separately. A note for another Mac cannot be retried
   on this one.

   If the Mac no longer knows the phone, open **Settings → Scan a new code**.
   The app checks that the waiting text is saved before it opens the scanner.
   If the check fails, the text stays in chat. Save or discard an unsaved
   recording before scanning.

   The same address and certificate restore the original queue. A different
   address or certificate, even on the same Mac, starts a separate pairing.
   The new pairing cannot read or send the old messages. If words were left
   behind, **Unsent messages** opens on the iPhone. You can also open it in
   **Settings** to copy a draft, a changed message or a waiting line.

   The phone keeps the page, recent history and waiting text in one protected
   file. Each list the page sends to the app must be **under 900,000 UTF-8
   bytes** as JSON, including metadata. History and waiting text have separate
   limits. Drafts and edits count toward the waiting list.

   A separate picture shows the conversation until chat draws it. A call, a
   selected file, an earlier scroll position or a missing Mac prevents a new
   picture. The previous picture lasts only while the conversation matches.
   iOS locks both files with the phone and excludes them from backups. Losing
   the pairing clears the old history and picture. A message removed on the
   Mac while offline can stay visible until the next connection.

   Without a saved page, a paired phone shows the message box and Settings
   for 8 seconds before it explains the wait. After a scan it does so after
   2.5 seconds. Tap or drag the field to light it up. Reduce Motion disables the effect.

When the app goes to the background, it pauses playback in the conversation.
Return and press Play to continue. A partly rendered video is never offered as
a complete movie. The original voice remains available.

## Calls in the background

An active call uses CallKit and the system call audio route. Keep the call
running when switching apps. The app follows [iOS route changes](https://developer.apple.com/documentation/avfaudio/responding-to-audio-route-changes)
and rechecks media after CallKit reactivates audio. Select a call device with
the icon beside Settings or on the iPhone's own call screen. A connected Bluetooth device needs hands-free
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

## Away from home

At home the phone reaches the Mac by itself; nothing is set up for that.

Away from home the phone uses Viventium AI's relay, whose address comes with the
Mac app and this source. To use your own instead (see the
[relay guide](../tools/companion-relay/README.md)), give its address with the
command under [Set up the Mac](#set-up-the-mac). The same command with `off`
turns this path off: the Mac then contacts no relay, also after a restart or an
update. Pair at home once. After the room
joins, the Mac gives the phone a private route over the existing authenticated,
pinned connection. The phone keeps it in its device-only Keychain, uses the local
connection when available, and can switch to the relay on cellular or an
isolated network. What passes is encrypted between the phone and the Mac. The relay
has a monthly limit, and one Mac can use a twentieth of it. When either is used up,
the phone works at home only until the next month.

### Moving a call to cellular

An enrolled Mac on its saved network can keep a native call open across a
Wi-Fi loss. The device build below prepares a cellular connection while a
local call runs, including calls reached through Nearby. This uses some
mobile data and battery even before the switch. The chat page and idle app
do not open these standby connections. Each new call can choose Wi-Fi again.

For these calls the app routes the verified LiveKit ICE TCP candidate through
a private loopback listener. For a bridged room, the phone also restricts
the WebRTC source to loopback when creating each peer connection. Using
only a local destination can still leave a socket bound to the Wi-Fi
adapter. The serialized factory restores its normal adapter settings after
creation, including on failure. Only the bridge changes carriers.

The phone and Mac keep the same local signaling and media sockets.
Each carrier needs the Mac certificate and a new signed
challenge tied to its role, service and random stream ID. The relay cannot
create an upstream or select a destination. Only the Mac can attach a
replacement to an existing stream. The device signs the previous cellular
challenge along with the new one to replace a stale connection. Only one
replacement can use each challenge. After losing a promoted connection the
Mac allows up to three seconds to attach again. Media and signaling recover
independently. Each stream resumes at the last acknowledged byte, within a
512 KiB window in each direction. On Wi-Fi, a late acknowledgment first
triggers a probe over the backup. Once cellular takes over, 600 ms without
outbound progress triggers a one-byte replay. The Mac acknowledges the
duplicate without forwarding it twice. If the same bytes remain unconfirmed
600 ms later, the phone tries one signed replacement at that position.
Incoming traffic alone does not prove the microphone path works.

The phone checks the active subscriber after the network changes. A fresh
packet count that stays flat for 2.5 seconds during the five-second check can
trigger one LiveKit rejoin. Two advancing reports can end the check early.
Missing statistics, a suspended audio session or a replaced track cannot
trigger this recovery. A platform-suspended app cannot run these checks.

While a receiver rejoins, the Mac holds the reply within its remaining
24-second recovery budget. A rejoin does not restart the budget. The
eight-second limit for missing playback receipts still applies to an
attached receiver. The final words still require confirmed playback.

If the Mac lacks this capability the app uses its existing call route.
With no cellular service a working Wi-Fi call can continue. Losing both
paths can still cause an ordinary LiveKit reconnect. Forgetting a device
or disabling remote access retires the private route.

The Mac must be awake, online and running Viventium AI on its saved home
network. The relay only carries existing paired sessions. A new QR exchange
still requires a local route. Mobile coverage, the carrier and recovery of
WebRTC media can all interrupt speech. A successful signaling reconnect does
not guarantee audio delivery. General chat can resume when iOS wakes the app.
The background audio session is reserved for real calls.

When the app wakes, returns to the foreground or ends a native call, a
new chat reconnect gets five seconds to recover. If the page already
observed a continuous reconnect while hidden or during the call, it
counts that time toward the five seconds. It still allows at least 250 ms
for queued events on wake. If the room is still reconnecting, the page
releases it once and uses the usual join flow.
An active call, a file on its way or a join prevents the release. Text and
attachments stay in the mounted composer.
This grace period does not bound total network or join time.

### Set up the Mac

Viventium AI's relay needs no setup. To use none, or your own, run one command in
Terminal, in the folder Viventium AI runs from. For the Mac download and Homebrew
that is `~/.viventium-light`; for a source install it is your own folder.

To use no relay:

```sh
cd ~/.viventium-light && .venv/bin/python -B -m call.relay.access off
```

It prints nothing when it worked. To use your own relay, give its address:

```sh
cd ~/.viventium-light && .venv/bin/python -B -m call.relay.access wss://relay.example.org
```

It prints the Mac's public key. Viventium AI's relay takes any Mac that proves its
own key, so there is nothing to register. Only a relay that lists its Macs needs
that key on its list; a Mac it does not list works at home only. `default`
instead of an address goes back to the relay this release came with.
Use a secure DNS origin without a path, credentials or port. See the
[server guide](../tools/companion-relay/README.md) for setup, quotas and
verification. The phone automatically refreshes the choice on its next
successful local join. For a lost device, use **Forget paired phones**
on the Mac and pair remaining phones again. A paired group shares one transport
credential.

### Device build

From the repository root run
`bash ios/tools/build-device.sh DEVELOPMENT_TEAM="$TEAM"`. Xcode must be
configured for the intended device. This builds from the pinned SwiftPM
versions in a separate APFS copy. The adapter reads current receiver
statistics during reconnection and invokes the SDK's full rejoin if the
quick path stalls. An ordinary Xcode build uses the slower periodic
statistics and does not enable per-room handoff. The isolated adapter
maps only a paired server's exact loopback ICE TCP candidate for the opted-in
native room. Recheck the receiver and candidate adapters before changing the
SDK pin. Run `ios/tools/test_recovery_stats.py` with the resolved and adapted
package directories, then exercise the signed app over both interfaces.

## Boundaries

- The relay checks an enrolled Mac and a paired group's proof for each
  stream. The Mac checks the proof again. Page, signaling and media have
  fixed destinations. The original TLS pin and WebRTC protection still apply.
- The paired page uses the same editor and transcript as the Mac. Only a voice
  or video note started in the paired, visible main conversation can use WebKit
  capture. Permission must still belong to that note when the system answers.
  Settings and other sheets cannot record. Putting the app away, opening
  Settings or starting a call stops capture. The page keeps a valid take
  until you send it, discard it or reload the page. Send waits until the
  call ends and requires a new tap. Calls keep their own native
  audio session and accept a handoff only from the paired main frame.
  Hold a note or tap its menu. Download opens Files for a local copy.
  Share or forward opens the system chooser. A new video note receives speech
  and text. A previously rendered video reply can still be played and saved.
  The project key `ViventiumVoiceNoteGlass` in the app's `Info.plist` enables
  native Liquid Glass behind voice players on iOS 26 and later. Set it to
  false to keep the original design. Older devices, older paired pages and
  Reduce Transparency use the original surfaces automatically. Only the
  positions, sizes and corner radii of settled, visible players cross this bridge.
  The token route checks the page and its owner before minting the voice leg.
  The native audio metadata is a routing hint. It grants no access.
- Call setup waits for both room and audio readiness. After a media drop, the
  app waits for sustained packet progress before signaling readiness. The agent
  can hold interrupted playout for up to 24 seconds per speech. Packet activity
  alone cannot prove that words reached the listener.
- During an active sentence the Mac pauses LiveKit’s audio and synchronized text
  together. The same signed phone call can use the remaining budget to
  return, open a fresh receiver and confirm media readiness.
  A different call, a stop or an expired wait discards the rest of the speech.
  [RoomIO](https://github.com/livekit/agents/blob/main/livekit-agents/livekit/agents/voice/room_io/_output.py)
  may drop queued audio on pause. During speech the phone reports the
  last voiced sample for this receiver. A changed receiver can report its
  final position while the Mac still holds the same signed call. The Mac
  normally holds up to 800 ms of outgoing audio in memory, or 400 ms on
  older clients. When playback was advancing and a report is late, it can
  temporarily retain up to 1.2 seconds to keep sending without losing the
  unconfirmed tail. The extra time to send ends after 800 ms without an
  update. A fresh but delayed position keeps the larger buffer until the
  receiver catches up. An explicit wait stops delivery immediately. A late final
  report or a queued repair keeps the same segment open until it can finish,
  is cancelled or times out. A slow connection can still cause a gap,
  omitted audio or repetition. This path needs no second player or additional
  model turn.
  The saved reply has a separate state even when the final words match
  the last live preview exactly.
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
- The app covers the conversation once it is in the background, so iOS keeps no
  picture of it for the app switcher. Store recordings, codes,
  logs, test profiles and screenshots outside the source checkout.

## Checks

The shared core has tests that need no phone and no Mac copy:

```sh
(cd ios/LightCore && swift test)
```

