import AVFoundation
import CallKit
import LightCore
import LiveKit
import Observation
import OSLog
import Security
import UIKit

/// The native call joins the same room as the page. The Mac issues a token for this call leg through
/// call/ui/app/api/token (`leg`). The agent follows the phone microphone while the page keeps chat, files,
/// Stop and sound controls. The page mutes playback during the call (call/ui/lib/native-call.ts).
///
/// - CallKit shows it as a real call (lock screen, Dynamic Island, Bluetooth buttons, interruptions); with the audio
///   and VoIP background modes it goes on with the phone locked or in another app. No push notification is needed.
/// - The controls: Mute, Sound off (her voice not played here), where it plays (Apple's own list of this phone's speaker,
///   the iPhone at the ear and Bluetooth: LightCore/SoundOutput), and the page's three modes, told on the room exactly as
///   the page tells them (topic "viv.mode", call/ui/components/app/call-mode.tsx).
/// - End: the microphone track unpublished and stopped (not only muted), the room left and the audio engine off, so
///   the phone shows no microphone in use afterwards.
/// - On the Simulator (whose microphone and speaker are the Mac's) the microphone never opens and her sound never
///   plays: the call starts muted and stays muted. A Debug build's test (TestVoice) says a synthetic voice instead and
///   keeps her sound in a file, with no device opened at all.
/// - Her voice moves the screen's bars (HerEars: the sound that reaches this phone), as on the page; a line under them
///   lights when LiveKit detects the caller speaking.
@MainActor
@Observable
final class CallSession: NSObject {
    enum Phase: Equatable {
        case idle
        case joining
        case on
        case ending
        case failed(String)
    }

    struct Mode: Identifiable {
        let id: String
        let name: String
    }

    static let modes = [Mode(id: "talk", name: "Talk"), Mode(id: "wing", name: "Quiet"), Mode(id: "listen", name: "Listen")]
    static let waiting: [String: String] = [  // (the page's own lines: view-controller.tsx)
        "talk": "Viventium AI is listening. Say hello.",
        "wing": "I’ll answer when you talk to me.",
        "listen": "I’ll listen without speaking.",
    ]
    #if targetEnvironment(simulator)
    static let simulator = true
    #else
    static let simulator = false
    #endif

    private(set) var phase: Phase = .idle
    // A failure is a notice left after releasing the call, not a claim on the microphone.
    var rests: Bool {
        switch phase {
        case .idle, .failed: true
        case .joining, .on, .ending: false
        }
    }
    private(set) var micMuted = false
    private(set) var soundOff = false
    @ObservationIgnored private let kept = UserDefaults.standard
    private(set) var output = SoundOutput()
    /// Apple's list is open, or was a moment ago: a move of the sound is the person's then, whatever reason iOS gives.
    @ObservationIgnored var listOpen = false
    @ObservationIgnored private var soundOn = false  // (CallKit handed the phone's sound to this call)
    var words = WordsOnce()
    // Only the active agent knows which setting took effect, including after a redial.
    var mode: String { playout.mode ?? "" }
    private(set) var changingMode = false
    private(set) var modeIssue: String?
    @ObservationIgnored private var modeChange: Task<Void, Never>?
    private(set) var heSpeaks = false  // (LiveKit's own speaker detection, in the room)
    /// Someone has spoken since the call began or the mode changed. The mode hint can now disappear (the page
    /// shows it only before the conversation starts, and again as a toast on a new mode).
    private(set) var talked = false
    private var playout = CallPlayout() {
        didSet {
            if phase == .on, playout.listening == true, oldValue.listening != true {
                modeDeadline.cancel()
                mark("Mac listening")
            }
            // (here, not in a view: a locked phone draws none)
            let now = caption
            var next = words
            next.reply(now.lines.isEmpty ? nil : now.id, live: now.live, inFront: UIApplication.shared.applicationState != .background)
            if next != words { words = next }
        }
    }
    private var captionRoute: CallPlayout.Route? {
        guard phase == .on, let callID, let leg = room.localParticipant.identity?.stringValue,
              let sid = room.localParticipant.sid?.stringValue,
              let receiver, let agent = room.remoteParticipants[receiver], agent.kind == .agent,
              let replyTrack, agent.audioTracks.contains(where: { $0.track === replyTrack }) else { return nil }
        return CallPlayout.Route(call: callID, leg: leg, sid: sid, generation: generation)
    }

    var caption: CallPlayout.Caption { playout.caption(on: captionRoute) }

    @ObservationIgnored private var receiverCheck: Task<Void, Never>?
    @ObservationIgnored private weak var localRoute: PeerRoute?
    @ObservationIgnored private var renderedTail: (route: CallPlayout.Route, until: TimeInterval)?
    @ObservationIgnored private var supportsFlow = false
    @ObservationIgnored private var supportsFinalPosition = false
    @ObservationIgnored private var previousPosition: (generation: String, ms: Int)?
    @ObservationIgnored private var mediaEpoch: UInt32 = 0
    @ObservationIgnored private var trimOnReceipt = false

    var captions: [String] {
        playout.captions(on: captionRoute, soundOff: soundOff)
    }
    @ObservationIgnored private weak var replyTrack: RemoteAudioTrack?
    @ObservationIgnored private var receiver: Participant.Identity?
    @ObservationIgnored private var generation = ""
    @ObservationIgnored private var registerTask: Task<Void, Never>?
    @ObservationIgnored private var readReplies: (@MainActor ([String: String]) async -> String?)?
    @ObservationIgnored private var lastNotice: String?
    @ObservationIgnored private var replyTask: Task<Void, Never>?
    @ObservationIgnored private var signalTask: Task<Void, Never>?
    @ObservationIgnored private var answered = ""
    @ObservationIgnored private var handlersReady = false
    private static let log = Logger(subsystem: "ai.viventium.light", category: "Voice")
    @ObservationIgnored private let deadline = VoiceDeadline()
    @ObservationIgnored private let modeDeadline = VoiceDeadline()
    /// The room's connection is gone and the same call is being brought back (connectRoom): `gone` once that has taken a
    /// minute. After five the call ends, and says so.
    @ObservationIgnored private var lost = false
    @ObservationIgnored private let lostDeadline = VoiceDeadline()
    private var gone = false
    @ObservationIgnored private weak var confirmedAgent: RemoteParticipant?
    @ObservationIgnored private var confirmedSID: String?
    @ObservationIgnored private var signedStart = false
    @ObservationIgnored private var connection: Task<Void, Error>?
    private var selected: String?
    private var initialSelection: String?
    var selection: String? {
        guard phase == .joining || phase == .on else { return nil }
        return mode.isEmpty ? selected : mode
    }

    private func mark(_ step: String) {
        // Only fixed event names. Never log an address, token, transcript or device identifier.
        Self.log.notice("Voice \(step, privacy: .public)")
    }

    private(set) var connectedAt: Date?
    var audioActive: Bool { callID.map { readiness?.canReceive($0) == true } ?? false }
    var mediaReady: Bool {
        phase == .on && audioActive && !playout.waitingForMedia && (micMuted || playout.listening == true)
    }
    /// One connection for both directions. With two, each call through this app's one local way stood still for a second
    /// before the second one was taken, and the offer needed a trip of its own.
    @ObservationIgnored private let room = Room(roomOptions: RoomOptions(singlePeerConnection: true))
    @ObservationIgnored let ears = HerEars(keep: TestVoice.heard)
    @ObservationIgnored private let provider: CXProvider
    @ObservationIgnored private let controller = CXCallController()
    @ObservationIgnored private var events: RoomEvents?
    @ObservationIgnored private var handOff: CallHandOff?
    @ObservationIgnored private var openRelay: (() async throws -> Relay)?
    @ObservationIgnored private var firstWords: PreConnectAudioBuffer?
    @ObservationIgnored private var recording: Task<Void, Never>?
    @ObservationIgnored private var taken = false
    @ObservationIgnored private var lines: Set<String> = []
    @ObservationIgnored private var finished: (() -> Void)?
    @ObservationIgnored private var relay: Relay?  // (open only while this call starts or runs)
    private var readiness: CallReadiness?
    private var callID: UUID? { readiness?.id }
    @ObservationIgnored private var leaving = false
    @ObservationIgnored private var publication: Task<LocalTrackPublication?, Error>?
    @ObservationIgnored private var withCallKit = false

    override init() {
        let setup = CXProviderConfiguration()
        setup.supportsVideo = false
        setup.maximumCallGroups = 1
        setup.maximumCallsPerCallGroup = 1
        setup.supportedHandleTypes = [.generic]
        setup.includesCallsInRecents = false
        provider = CXProvider(configuration: setup)
        super.init()
        provider.setDelegate(self, queue: nil)  // (the main queue)
        // CallKit owns the audio session; LiveKit's engine runs only between CallKit's activate and deactivate.
        AudioManager.shared.audioSession.isAutomaticConfigurationEnabled = false
        try? AudioManager.shared.setEngineAvailability(.none)
        let events = RoomEvents(self, ears: ears)
        room.add(delegate: events)
        self.events = events
        output = SoundOutput(atEar: kept.bool(forKey: "callAtTheEar"))
        NotificationCenter.default.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) {
            [weak self] note in
            let reason = (note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt).flatMap(AVAudioSession.RouteChangeReason.init)
            MainActor.assumeIsolated { self?.soundMoved(reason) }
        }
    }

    /// Her voice's place on this phone, when the call gets the sound and when it is on (nil), and at each move after it. Only
    /// a pick is a choice: in Apple's list, or on the system's own call screen, which iOS tells as an override.
    private func soundMoved(_ reason: AVAudioSession.RouteChangeReason?) {
        guard withCallKit, soundOn, let port = AVAudioSession.sharedInstance().currentRoute.outputs.first else { return }
        let place: SoundOutput.Place = switch port.portType {
        case .builtInReceiver: .ear
        case .builtInSpeaker: .loud
        case .headphones, .bluetoothHFP, .bluetoothA2DP, .bluetoothLE, .usbAudio: .headphones
        case .carAudio: .car
        default: .other
        }
        let headset = AVAudioSession.sharedInstance().availableInputs?.contains { $0.portType != .builtInMic } ?? false
        // (while a call joins, iOS and the call's own setup move it; and headphones taken away are no choice, list or not)
        let gone = reason == .oldDeviceUnavailable && !headset
        let chosen = phase == .on && reason != nil && (reason == .override || listOpen && !gone)
        let aloud = output.moved(to: place, name: port.portName, chosen: chosen)
        mark("sound \(place.rawValue) \(reason.map { String($0.rawValue) } ?? "start")")
        kept.set(output.atEar, forKey: "callAtTheEar")
        // (a headset that is there gets its moment while the call joins: asking for the speaker would take the call from it)
        if aloud, phase == .on || !headset { try? AVAudioSession.sharedInstance().overrideOutputAudioPort(.speaker) }
    }

    var line: String {
        switch phase {
        case .idle, .ending: return ""
        case .joining: return ""
        case .on:
            if !audioActive { return "Call audio paused" }
            if playout.waitingForMedia { return gone ? Self.goneLine : "Reconnecting audio…" }
            if playout.snapshotPending { return "Your replies will be in chat when the call ends." }
            // The phone can publish before the Mac starts receiving its first words.
            guard !micMuted, playout.listening == true, !talked || mode == "wing" || mode == "listen" else { return "" }
            return Self.waiting[mode] ?? ""
        case let .failed(why): return why
        }
    }

    // -- Starting: the page handed its call over --

    /// `trusts`: the app's own check of the Mac's call door (TrustPin, with the root scanned or pinned at pairing).
    func start(_ given: CallHandOff, initialMode: String? = nil, alternate: String?, preferAlternate: Bool, nearby: PeerRoute? = nil,
               readReplies: (@MainActor ([String: String]) async -> String?)? = nil,
               trusts check: @escaping @Sendable (SecTrust, String) -> Bool, finished: @escaping () -> Void) {
        guard rests else { return }
        initialSelection = initialMode
        selected = initialMode ?? given.mode ?? "talk"
        handOff = given
        self.readReplies = readReplies
        openRelay = {
            try await Relay.start(to: given.serverURL, alternate: alternate, preferAlternate: preferAlternate, nearby: nearby, trusts: check)
        }
        self.finished = finished
        words = WordsOnce()  // (a page that never says it is back, an older Mac's, leaves nothing over from before)
        talked = false
        micMuted = Self.simulator && !TestVoice.on
        (askedMuted, micChange) = (micMuted, nil)
        presses = []
        soundOff = Self.simulator
        let id = UUID()
        readiness = CallReadiness(id)
        #if VIV_FRESH_RTP
        localRoute = nearby
        let bridge = nearby?.beginContinuity(trusts: check)
        room.setCompanionMediaPort(bridge?.remote, local: bridge?.local)
        nearby?.onLocalCallLoss({ [weak self] in
            Task { @MainActor [weak self] in
                guard let self, phase == .on, callID == id,
                      room.connectionState == .connected, audioActive else { return }
                try? await room.reconnectStalledTransport()
            }
        }, checkHandoff: { [weak self] in
            Task { @MainActor [weak self] in
                guard let self, phase == .on, callID == id, audioActive,
                      room.connectionState == .connected, captionRoute != nil else { return }
                playout.beginHandoff(now: ProcessInfo.processInfo.systemUptime)
            }
        })
        #endif
        phase = .joining
        mark("requested")
        Task { [self] in
            if !Self.simulator && !TestVoice.quiet {
                let allowed = await LiveKitSDK.ensureDeviceAccess(for: [.audio])
                guard joining(id) else { return }
                if !allowed {
                    return await failed(id, "Allow the microphone for Viventium AI in Settings, then try again.")
                }
            }
            await NoteInput.restoring?.value
            guard joining(id) else { return }
            // Refresh the audio-session ID in callservicesd
            // before every outgoing transaction, including after an interruption.
            _ = AVAudioSession.sharedInstance()
            let configuration = provider.configuration
            provider.configuration = configuration
            deadline.arm(after: .seconds(20)) { [weak self] in
                guard let self, self.joining(id) else { return }
                let stage = self.readiness?.waitingFor ?? .room
                self.mark("timeout " + stage.rawValue)
                let reason: String
                switch stage {
                case .room: reason = "Couldn’t reach your Mac for voice."
                case .audio: reason = "iPhone audio didn’t start."
                case .microphone: reason = "The microphone didn’t start."
                }
                await self.failed(id, reason)
            }
            let begin = CXStartCallAction(call: id, handle: CXHandle(type: .generic, value: "Viventium AI"))
            do {
                try await controller.request(CXTransaction(action: begin))
            } catch {
                guard joining(id) else { return }
                guard Self.simulator else { return await failed(id) }
                // A Simulator without telephony uses the same room, with no device microphone.
                do {
                    try audioOn(activate: true)
                    readiness?.audioActive(true, for: id)
                    await join(id)
                } catch { await failed(id) }
            }
        }
    }

    private func audioOn(activate: Bool) throws {
        if TestVoice.quiet {
            guard AudioManager.shared.isManualRenderingMode else { throw CancellationError() }
            // No-device rendering uses a fixed virtual graph, with no microphone.
            try AudioManager.shared.setEngineAvailability(.default)
            return
        }
        if activate {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playAndRecord, mode: .voiceChat, options: [.allowBluetoothHFP])
            try session.setActive(true)
        }
        AudioManager.shared.mixer.outputVolume = soundOff || Self.simulator || TestVoice.quiet ? 0 : 1
        if Self.simulator { AudioManager.shared.mixer.micVolume = 0 }
        try AudioManager.shared.setEngineAvailability(.init(isInputAvailable: !micMuted, isOutputAvailable: true))
    }


    static let goneLine = "No connection. I’ll be back as soon as it is."
    static let endedLine = "The connection was gone too long, so the call ended. Tap a mode to talk again."

    /// A lift, a tunnel, a Mac that restarts its network: LiveKit holds the same call and comes back into it by itself. Its
    /// own ten tries are over in about a minute. These last about the five minutes this call waits (lostFor), three
    /// seconds apart at most, so the call is back soon after the network is.
    private static let patient = ConnectOptions(reconnectAttempts: 120, reconnectMaxDelay: 3)

    // Drain only the SDK operation at End. The caller can itself be waiting for leave().
    private func connectRoom(_ relay: Relay, token: String) async throws {
        let address = relay.url.absoluteString
        let attempt = Task { [self, room] in
            try Task.checkCancellation()
            try await room.connect(url: address, token: token, connectOptions: Self.patient)
        }
        connection = attempt
        try await attempt.value
    }

    private func join(_ id: UUID) async {
        guard let given = handOff, let openRelay, joining(id) else { return }
        do {
            // LiveKit uses the phone's trusted roots. The app's loopback relay verifies the Mac's call endpoint
            // against the scanned or pinned root without installing a root on the phone.
            let relay = try await openRelay()
            guard joining(id) else { return relay.stop() }
            self.relay = relay
            await installHandlers()
            guard joining(id) else { return }
            do {
                try await connectRoom(relay, token: given.token)
            } catch let failure as LiveKitError where failure.type == .timedOut {
                // Reuse the same signed invitation, pinned transport and CallKit
                // deadline. No credential or permission failure is retried.
                guard joining(id), !Task.isCancelled, room.connectionState == .disconnected,
                      readiness?.retryTimedOutJoin(id) == true else { throw failure }
                try await connectRoom(relay, token: given.token)
            }
            guard joining(id) else { return }  // (End while joining: leave() has it)
            mark("room connected")
            if let initial = initialSelection {
                // Select the requested mode on this same conversation before
                // sharing the microphone. Never silently fall back to Talk.
                mark("confirming mode")
                // She may still be on her way into the room (a tap while the page joined): her answer's own time counts
                // from the moment she is there.
                modeWithin(.seconds(12), id)
                let confirmed = await confirm(initial, for: id)
                guard joining(id) else { return }
                modeDeadline.cancel()
                guard confirmed else {
                    return await failed(id, "Couldn’t confirm the voice mode on your Mac.")
                }
                mark("mode confirmed")
            }
            readiness?.roomConnected(id)
            await publishWhenReady(id)
        } catch { await failed(id) }
    }

    /// An explicit Listen choice must win over a saved Talk default before
    /// first publication. A transport send alone is not acknowledgement.
    private func confirmation(_ mode: String, from agent: RemoteParticipant) -> VoiceAction.Start {
        let leg = room.localParticipant.attributes
        let other = room.remoteParticipants.values.contains { participant in
            guard participant.kind != .agent, let page = leg["viv.leg_of"] else { return false }
            if participant.attributes["viv.leg_of"] == page { return true }
            return participant.identity?.stringValue == page &&
                participant.trackPublications.values.contains { $0.source == .microphone }
        }
        return VoiceAction.startMode(mode, leg: leg, agent: agent.attributes, competing: other)
    }

    private var modeStillApproved: Bool {
        guard let initialSelection else { return true }
        guard let agent = confirmedAgent, let sid = confirmedSID, sid == agent.sid?.stringValue,
              VoiceAction.stillPresent(agent, among: room.remoteParticipants.values.filter { $0.kind == .agent })
        else { return false }
        let route = confirmation(initialSelection, from: agent)
        return route != .refuse && (!signedStart || route == .signed)
    }

    // The SDK's RPC timer starts after the data channel opens.
    private func modeWithin(_ time: Duration, _ id: UUID) {
        modeDeadline.arm(after: time) { [weak self] in
            guard let self, self.joining(id) else { return }
            self.mark("timeout mode")
            await self.failed(id, "Couldn’t confirm the voice mode on your Mac.")
        }
    }

    private func confirm(_ initial: String, for id: UUID) async -> Bool {
        var limit = ContinuousClock.now.advanced(by: .seconds(12)), here = false
        while joining(id), !Task.isCancelled, ContinuousClock.now < limit {
            let people = room.remoteParticipants.values.filter { $0.kind == .agent }
            guard people.count <= 1 else { return false }
            if let agent = people.first, let identity = agent.identity, let sid = agent.sid?.stringValue {
                if !here {
                    here = true
                    limit = ContinuousClock.now.advanced(by: .seconds(5))
                    modeWithin(.seconds(5), id)
                }
                // Subscriber updates can be batched until a track is published.
                // On matching versions the immutable leg already carries the choice.
                switch confirmation(initial, from: agent) {
                case .refuse: return false
                case .signed:
                    confirmedAgent = agent
                    confirmedSID = sid
                    signedStart = true
                    mark("signed mode")
                    return true
                case .askAgent: break
                }
                do {
                    let result = try await room.localParticipant.performRpc(destinationIdentity: identity,
                        method: "viv.mode.begin", payload: initial, responseTimeout: 2, maxRoundTripLatency: 1)
                    guard result == initial, room.remoteParticipants[identity] === agent else {
                        mark("mode mismatched")
                        return false
                    }
                    guard joining(id) else { return false }
                    confirmedAgent = agent
                    confirmedSID = sid
                    return true
                } catch let e as RpcError where [2001, RpcError.BuiltInError.unsupportedMethod.code,
                                                 RpcError.BuiltInError.connectionTimeout.code,
                                                 RpcError.BuiltInError.responseTimeout.code].contains(e.code) {
                    // The data channel can win the race with the Mac’s participant
                    // roster or registration, or with an agent still starting. Asking the same
                    // again is safe there. A permission refusal is never retried.
                    mark("mode awaiting room")
                } catch let error as RpcError {
                    mark("mode RPC " + String(error.code))
                    return false
                } catch {
                    mark("mode transport error")
                    return false
                }
            }
            do { try await Task.sleep(for: .milliseconds(125)) } catch { return false }
        }
        return false
    }

    /// Publishing with the engine disabled skips LiveKit’s first-frame check.
    /// CallKit may activate before or after the room connects.
    private func publishWhenReady(_ id: UUID) async {
        guard joining(id), readiness?.beginPublishing(id) == true else { return }
        do {
            mark("publishing microphone")
            let publish = Task { [self] () -> LocalTrackPublication? in
                try Task.checkCancellation()
                guard joining(id), modeStillApproved else { throw CancellationError() }
                if TestVoice.quiet && !AudioManager.shared.isManualRenderingMode { throw CancellationError() }
                try? await room.localParticipant.setTrackSubscriptionPermissions(allParticipantsAllowed: confirmedSID == nil,
                    trackPermissions: confirmedSID.map { [ParticipantTrackPermission(participantSid: $0, allTracksAllowed: true)] } ?? [])
                // A mute can arrive during either wait. Decide at the microphone, not at entry.
                let track = micMuted ? nil : await firstTrack()
                guard joining(id), modeStillApproved else { throw CancellationError() }
                if micMuted {
                    // The Mac identifies a call by its track, even on mute. The
                    // engine cannot open input and the track starts disabled.
                    let silent = await LocalAudioTrack.createTrack()
                    try await silent.mute()
                    guard joining(id), inputBlocked else {
                        throw CancellationError()
                    }
                    return try await room.localParticipant.publish(audioTrack: silent)
                }
                if let track {
                    let sent = try await room.localParticipant.publish(audioTrack: track, options: AudioPublishOptions(preConnect: true))
                    if !micMuted { handOver(track) }
                    return sent
                }
                return try await room.localParticipant.setMicrophone(enabled: true)
            }
            publication = publish
            let track = try await publish.value
            guard joining(id) else { return }
            // If the request crossed a publication already in flight, input is
            // blocked at the engine. Silence the publication before showing On.
            if micMuted, let track, !track.isMuted {
                try await track.mute()
                guard joining(id) else { return }
            }
            publication = nil
            guard modeStillApproved else {
                return await failed(id, "Voice changed on your Mac. Try again.")
            }
            if TestVoice.quiet { AudioManager.shared.mixer.micVolume = 0 }
            let enabled = room.localParticipant.isMicrophoneEnabled()
            // A muted start has no input and may have nothing to play yet.
            // Unmuted calls still require a running engine.
            let ready = TestVoice.quiet ? AudioManager.shared.isManualRenderingMode
                                        : Self.simulator || AudioManager.shared.isEngineRunning
                                            || (micMuted && AudioManager.shared.engineAvailability.isOutputAvailable)
            guard room.connectionState == .connected, track != nil,
                  !micMuted || inputBlocked,
                  readiness?.connected(id, engineRunning: ready,
                                       microphonePublished: enabled, muted: micMuted) == true
            else { return await failed(id, "The microphone didn’t start. Try the call again.") }
            deadline.cancel()
            mark(micMuted ? "joined muted" : "microphone ready")
            connectedAt = Date()
            phase = .on
            soundMoved(nil)  // (opening the microphone can move it back to the ear)
            awaitFirstInput(id)
            offerPlayout()
            if withCallKit { provider.reportOutgoingCall(with: id, connectedAt: nil) }
            if TestVoice.on { Task { await sayOnceGreeted(id) } }
        } catch { await failed(id) }
    }

    /// A muted start can receive audio before the Mac has any input to acknowledge.
    private func awaitFirstInput(_ id: UUID) {
        guard initialSelection != nil, !micMuted, playout.listening != true else { return }
        modeDeadline.arm(after: .seconds(8)) { [weak self] in
            guard let self, self.callID == id, self.phase == .on,
                  self.audioActive, !self.micMuted, self.playout.listening != true else { return }
            self.mark("timeout listening")
            await self.failed(id, "Your Mac didn’t start listening. Try again.")
        }
    }

    /// LiveKit keeps the first words on the phone until the microphone is published.
    /// A call that ends before then discards the recording.
    private func keepFirstWords(_ id: UUID) {
        guard firstWords == nil, !micMuted, joining(id), publication == nil else { return }
        let kept = PreConnectAudioBuffer(room: room)
        firstWords = kept
        recording = Task { [weak self] in
            try? await kept.startRecording(timeout: 30)  // (the longest start, 20 s, and handOver's 8)
            self?.room.remove(delegate: kept)
            guard let self, firstWords === kept, callID == id, phase == .joining || phase == .on else {
                return kept.stopRecording(flush: true)
            }
            mark("hearing from the tap")
        }
    }

    /// Wait for both the microphone and the receiving track to be ready.
    private func handOver(_ track: LocalAudioTrack) {
        guard let id = callID, let kept = firstWords, kept.recorder?.track === track else { return }
        let most = ContinuousClock.now.advanced(by: .seconds(8))
        Task { [weak self] in
            while let self, firstWords === kept, ContinuousClock.now < most {
                if let agent = (confirmedAgent ?? room.remoteParticipants.values.first(where: { $0.kind == .agent && $0.state == .active })),
                   agent.state == .active, let identity = agent.identity {
                    do {
                        guard callID == id, !micMuted, firstWords === kept, modeStillApproved else { return }
                        try await kept.sendAudioData(to: room, agents: [identity])
                        if firstWords === kept { mark("first words handed over") }
                    } catch {
                        if firstWords === kept { firstWordsLost(id) }
                    }
                    return
                }
                try? await Task.sleep(for: .milliseconds(20))
            }
            if let self, firstWords === kept { firstWordsLost(id) }
        }
        Task { [weak self] in
            var flowing: ContinuousClock.Instant?
            while let self, firstWords === kept, ContinuousClock.now < most {
                if taken || playout.listening == true {
                    if flowing == nil, await Self.flows(track) { flowing = .now }
                    if let flowing, lineMade(track) || flowing.advanced(by: .seconds(3)) < .now { break }
                }
                try? await Task.sleep(for: .milliseconds(20))
            }
            kept.stopRecording()
        }
    }

    /// What was said at the tap did not go: LiveKit waits for the way to the Mac itself and reads what it kept only once, so
    /// nothing is left to send again. Whoever spoke is told in the Mac's own words for it (call/agent.py HEARING_LINES).
    private func firstWordsLost(_ id: UUID) {
        mark("first words not sent")
        guard phase == .joining || phase == .on, callID == id, !micMuted else { return }
        modeIssue = Self.notHeard
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(8))
            if let self, modeIssue == Self.notHeard { modeIssue = nil }
        }
    }
    private static let notHeard = "That did not come through. Please type it, or say it again."

    private static func flows(_ track: LocalAudioTrack) async -> Bool {
        #if VIV_FRESH_RTP
        await track.soundFlows()
        #else
        true
        #endif
    }

    /// The agent advertises support for viv.line and acknowledges each microphone. A Mac that does not
    /// say so never tells: there the sound's own start has to do, and nothing waits.
    private func lineMade(_ track: LocalAudioTrack) -> Bool {
        let agent = room.remoteParticipants.values.first { $0.kind == .agent && $0.state == .active }
        return agent?.attributes["viv.line"] != "1" || track.sid.map { lines.contains($0.stringValue) } == true
    }

    fileprivate func told(line: String, by from: Room) {
        if from === room, phase == .joining || phase == .on { lines.insert(line) }
    }

    fileprivate func microphoneTaken(_ from: Room) {
        if from === room, phase == .joining || phase == .on { taken = true }
    }

    private func firstTrack() async -> LocalAudioTrack? {
        await recording?.value
        guard let recorder = firstWords?.recorder else { return nil }
        return recorder.track
    }


    private func failed(_ id: UUID, _ why: String = "The call did not start. Try again from the conversation.") async {
        guard callID == id, phase == .joining || phase == .on else { return }
        if withCallKit { provider.reportCall(with: id, endedAt: nil, reason: .failed) }
        await leave(id, failure: why)
    }

    private func joining(_ id: UUID) -> Bool { phase == .joining && callID == id }

    /// TestVoice: the synthetic voice said once her greeting is over (heard here, then quiet for a second and a
    /// half), or after twenty seconds at most.
    private func sayOnceGreeted(_ id: UUID) async {
        var heard = false
        var quiet = 0
        for _ in 0 ..< 200 {
            try? await Task.sleep(for: .milliseconds(100))
            guard phase == .on, callID == id else { return }
            heard = heard || ears.level > 0.15
            quiet = ears.level < 0.05 ? quiet + 1 : 0
            if heard && quiet >= 15 { break }
        }
        TestVoice.say()
    }



    fileprivate func speaking(he: Bool, she: Bool) {
        heSpeaks = he && phase == .on
        talked = talked || (phase == .on && (he || she))
    }

    // This is the same call, with no second audio player or additional user action.
    // A fresh request traverses the subscriber link just before the Mac sends sound.
    // Only the subscribed agent's current audio track may supply provisional
    // words. Text streams from other participants (including the caller's
    // transcript) never count as her words.
    private func captionStream(_ reader: TextStreamReader, from sender: Participant.Identity) async throws {
        guard sender == receiver, let route = captionRoute,
              let track = replyTrack?.sid?.stringValue,
              reader.info.attributes["lk.transcribed_track_id"] == track else { return }
        let id = reader.info.id
        playout.beginPreview(id, on: route)
        defer { playout.endPreview(id) }
        for try await chunk in reader where !chunk.isEmpty {
            guard sender == receiver, route == captionRoute,
                  playout.appendPreview(chunk, stream: id, on: captionRoute) else { return }
        }
        // Only the Mac can commit text. If the push was lost, request the
        // current signed snapshot once before letting this preview expire.
        try? await Task.sleep(for: .milliseconds(450))
        guard !Task.isCancelled, route == captionRoute, sender == receiver,
              playout.isPreview(id, on: route) else { return }
        if let data = try? await room.localParticipant.performRpc(destinationIdentity: sender,
            method: "viv.replies.read", payload: route.generation, responseTimeout: 2, maxRoundTripLatency: 1),
           !Task.isCancelled, route == captionRoute, sender == receiver, playout.isPreview(id, on: route) {
            _ = playout.apply(data, from: route, current: captionRoute)
        }
    }

    @ObservationIgnored private var streamsReady = false
    private func installHandlers() async {
        if !streamsReady {
            do {
                try await room.registerTextStreamHandler(for: "lk.transcription") { [weak self] reader, sender in
                    try await self?.captionStream(reader, from: sender)
                }
                streamsReady = true
            } catch { /* Older hosts still send signed completed replies. */ }
        }
        if handlersReady { return }
        do {
            try await room.registerRpcMethod("viv.playout") { [weak self] request in
                // Recheck after a short playout window. A single immediate ACK
                // can precede a transport break while the jitter buffer fills.
                try await Task.sleep(for: .milliseconds(80))
                return await self?.answer(request.callerIdentity, request.payload, caption: false) ?? "closed"
            }
            try await room.registerRpcMethod("viv.playout.position") { [weak self] request in
                await self?.position(request.callerIdentity, request.payload) ?? "closed"
            }
            try await room.registerRpcMethod("viv.replies") { [weak self] request in
                await self?.answer(request.callerIdentity, request.payload, caption: true) ?? "closed"
            }
            handlersReady = true
        } catch {
            await room.unregisterRpcMethod("viv.playout")
            await room.unregisterRpcMethod("viv.playout.position")
            await room.unregisterRpcMethod("viv.replies")
        }
    }

    // A full rejoin can interrupt speech before the Mac sees a departure.
    // Never report the position of a different receiver, even on the same call.
    private func position(_ caller: Participant.Identity, _ payload: String) -> String {
        guard caller == receiver, let route = captionRoute,
              payload == route.generation, audioActive else { return "closed" }
        guard room.connectionState == .connected, !playout.waitingForMedia else { return "wait" }
        if trimOnReceipt {
            ears.trimTrailingSilence()
            trimOnReceipt = false
        }
        return "\(mediaEpoch):\(ears.playoutMS)"
    }

    private func answer(_ caller: Participant.Identity, _ payload: String, caption: Bool) -> String {
        guard caller == receiver, let route = captionRoute else { return "wait" }
        if caption {
            return playout.apply(payload, from: route, current: route) ? "ok" : "stale"
        }
        guard payload == generation else { return "stale" }
        guard room.connectionState == .connected, let id = callID,
              readiness?.canReceive(id) == true,
              TestVoice.quiet ? AudioManager.shared.isManualRenderingMode :
                (Self.simulator || AudioManager.shared.isEngineRunning) else { return "wait" }
        let now = ProcessInfo.processInfo.systemUptime
        guard playout.canPlay(now: now) else { return "wait" }
        mediaEpoch = 0
        trimOnReceipt = false
        ears.beginPlayout()
        if supportsFlow, let renderedTail, renderedTail.route == route, now <= renderedTail.until {
            return "flowing"
        }
        return "ready"
    }

    // Signaling may recover before the subscriber data channel. Reply to
    // the active agent only, through this leg, once actual media is flowing.
    fileprivate func signal(_ participant: Participant) {
        guard let identity = participant.identity, participant.kind == .agent,
              room.remoteParticipants[identity] === participant, identity == receiver,
              let nonce = participant.attributes["viv.playout"], UUID(uuidString: nonce) != nil,
              nonce != answered, phase == .on, let id = callID else { return }
        let track = generation
        signalTask?.cancel()
        signalTask = Task { [weak self] in
            for delay in [80, 200, 400, 800, 1000] {
                do { try await Task.sleep(for: .milliseconds(delay)) } catch { return }
                guard let self, id == callID, phase == .on, track == generation,
                      room.remoteParticipants[identity]?.attributes["viv.playout"] == nonce else { return }
                guard ["ready", "flowing"].contains(answer(identity, track, caption: false)) else { continue }
                answered = nonce
                _ = try? await room.localParticipant.performRpc(destinationIdentity: identity,
                    method: "viv.playout.open", payload: track + ":" + nonce,
                    responseTimeout: 2, maxRoundTripLatency: 1)
                return
            }
        }
    }

    // Only a notice crosses signaling. Fetch on the pinned page, then check the
    // same call, agent, leg and audio track again before accepting any text.
    fileprivate func notice(_ participant: Participant) {
        guard let identity = participant.identity, participant.kind == .agent,
              identity == receiver, room.remoteParticipants[identity] === participant,
              let nonce = participant.attributes["viv.replies"], nonce.utf8.count == 32, nonce != lastNotice,
              let readReplies, let route = captionRoute else { return }
        replyTask?.cancel()
        replyTask = Task { [weak self] in
            let body = ["notice": nonce, "leg": route.leg, "sid": route.sid, "generation": route.generation]
            var text: String?
            for delay in [0, 250, 650] {
                do { try await Task.sleep(for: .milliseconds(delay)) } catch { return }
                guard let self, route == captionRoute, receiver == identity,
                      room.remoteParticipants[identity] === participant,
                      participant.attributes["viv.replies"] == nonce else { return }
                text = await readReplies(body)
                if text != nil { break }
            }
            guard let text, !Task.isCancelled, let self,
                  room.remoteParticipants[identity] === participant, receiver == identity,
                  participant.attributes["viv.replies"] == nonce,
                  playout.apply(text, from: route, current: captionRoute) else { return }
            lastNotice = nonce
            _ = try? await room.localParticipant.performRpc(destinationIdentity: identity,
                method: "viv.playout.open", payload: route.generation + ":" + nonce,
                responseTimeout: 2, maxRoundTripLatency: 1)
        }
    }

    fileprivate func subscribed(_ track: RemoteAudioTrack, from participant: RemoteParticipant, priorMS: Int) {
        guard phase == .on || phase == .joining, let identity = participant.identity,
              room.remoteParticipants[identity] === participant,
              participant.audioTracks.contains(where: { $0.track === track }),
              let events, replyTrack !== track else { return }
        // A track can change on reconnect. A different worker cannot inherit
        // a live mode choice or the old worker's caption sequence.
        if let sid = confirmedSID, participant.sid?.stringValue != sid, let id = callID {
            stopAudio()
            if withCallKit { provider.reportCall(with: id, endedAt: nil, reason: .failed) }
            Task { await leave(id, failure: "Voice restarted on your Mac. Tap a mode to resume.") }
            return
        }
        replyTrack?.remove(delegate: events)
        receiverCheck?.cancel()
        // The last position RPC on the previous channel can be lost. Give
        // the Mac the final sample clock once, on this replacement's attach.
        previousPosition = receiver == identity && supportsFinalPosition && priorMS > 0
            ? (generation, priorMS) : nil
        if receiver != nil { playout.restartTrack() }
        receiver = identity
        replyTrack = track
        generation = UUID().uuidString
        track.add(delegate: events)
        Task { await track.set(reportStatistics: true) }
        offerPlayout()
        verifyReplacement()
        notice(participant)
    }

    /// A full reconnect creates a new WebRTC receiver. Sample that receiver
    /// briefly instead of waiting for two one-second delegate callbacks.
    /// Without the adapter, or with sparse packets, the normal checks remain.
    private func verifyReplacement(afterQuick: Bool = false) {
        #if VIV_FRESH_RTP
        guard room.connectionState == .connected, let track = replyTrack, let route = captionRoute, playout.needsReplacementProof else { return }
        receiverCheck?.cancel()
        receiverCheck = Task { [weak self, weak track] in
            let start = ProcessInfo.processInfo.systemUptime
            var initial: UInt64?
            var moving = false
            var observations = 0
            for _ in 0..<23 {
                guard let self, let track, !Task.isCancelled, track === replyTrack,
                      route == captionRoute, playout.needsReplacementProof else { return }
                let sample = await track.inboundSnapshot()?.inboundRtpStream.first
                let now = ProcessInfo.processInfo.systemUptime
                guard !Task.isCancelled, track === replyTrack, route == captionRoute,
                      playout.needsReplacementProof else { return }
                if let count = sample?.packetsReceived {
                    if initial == nil { initial = count }
                    if initial != count { moving = true }
                    observations += 1
                }
                if afterQuick, !moving, observations >= 8, now - start > 1.1,
                   room.connectionState == .connected, phase == .on, audioActive {
                    // A connected signal socket can precede a failed ICE restart.
                    // Never interrupt a progressing subscriber or a suspended call.
                    let room = self.room
                    Task { @MainActor [weak self, weak track] in
                        guard let self, let track, track === replyTrack, route == captionRoute,
                              room.connectionState == .connected, phase == .on, audioActive,
                              playout.needsReplacementProof else { return }
                        try? await room.reconnectStalledTransport()
                    }
                    return
                }
                if let sample, let count = sample.packetsReceived, let last = sample.lastPacketReceivedTimestamp,
                   playout.confirmReplacement(count, stream: sample.id, now: now, lastPacketMS: last,
                                               reportMS: sample.timestamp / 1000) {
                    if let energy = sample.totalAudioEnergy, let seconds = sample.totalSamplesDuration,
                       let received = sample.totalSamplesReceived, let concealed = sample.concealedSamples,
                       received >= concealed, received - concealed >= 4800, seconds >= 0.10,
                       energy / seconds > 0.00005 {
                        renderedTail = (route, now + 0.35)
                    }
                    mediaRestored()
                    return
                }
                do { try await Task.sleep(for: .milliseconds(70)) } catch { return }
            }
        }
        #endif
    }

    fileprivate func receive(_ count: UInt64?, track: Track, stream: String?, lastPacket: Double?, samples: UInt64?) {
        guard phase == .on, track === replyTrack else { return }
        let waiting = playout.waitingForMedia
        let now = ProcessInfo.processInfo.systemUptime
        playout.sample(count, now: now, stream: stream, lastPacketMS: lastPacket, received: samples)
        if waiting && !playout.waitingForMedia { mediaRestored() }
        #if VIV_FRESH_RTP
        if playout.takeHandoffStall(now: now), let route = captionRoute {
            // The SDK owns this rejoin. Its didStartReconnect callback
            // cancels receiver probes, never the task doing the rejoin.
            Task { @MainActor [weak self, weak track] in
                guard let self, let track, !Task.isCancelled, track === replyTrack, route == captionRoute,
                      room.connectionState == .connected, phase == .on, audioActive,
                      playout.stalled(now: ProcessInfo.processInfo.systemUptime) else { return }
                try? await room.reconnectStalledTransport()
            }
        }
        #endif
    }

    private func mediaRestored() {
        if let receiver, let agent = room.remoteParticipants[receiver] { signal(agent) }
        // A quick rejoin can leave an RPC on the old channel until its timeout.
        // Reattach when this same subscriber actually advances. The Mac can
        // replace that one stale query without waiting for its deadline.
        if trimOnReceipt && supportsFinalPosition { offerPlayout() }
    }

    fileprivate func reconnecting(_ sender: Room) {
        guard phase == .on, room === sender else { return }
        renderedTail = nil
        receiverCheck?.cancel()
        playout.beginReconnect(on: captionRoute)
        guard !lost, let id = callID else { return }  // (one wait for one loss, whatever way LiveKit tries next)
        lost = true
        lostFor(id)
    }

    /// Said after a minute; over after five.
    private func lostFor(_ id: UUID) {
        lostDeadline.arm(after: .seconds(60)) { [weak self] in
            guard let self, callID == id, lost else { return }
            gone = true
            lostDeadline.arm(after: .seconds(240)) { [weak self] in
                guard let self, callID == id, lost else { return }
                await failed(id, Self.endedLine)
            }
        }
    }

    private func found() {
        lostDeadline.cancel()
        (lost, gone) = (false, false)
    }

    fileprivate func microphonePublished(_ sender: Room) {
        guard room === sender, phase == .on, !micMuted, playout.listening != true,
              room.connectionState == .connected else { return }
        offerPlayout()
    }

    fileprivate func reconnected(_ sender: Room, mode: ReconnectMode) {
        guard phase == .on, room === sender, room.connectionState == .connected else { return }
        found()
        if mode == .quick {
            mediaEpoch &+= 1
            trimOnReceipt = true
        }
        playout.finishReconnect(on: captionRoute, quick: mode == .quick)
        verifyReplacement(afterQuick: mode == .quick)
        offerPlayout()
        if let receiver, let person = room.remoteParticipants[receiver] {
            signal(person)
            notice(person)
        }
    }

    /// Reuse the signed call leg. An older Mac can simply continue without this extension.
    private func offerPlayout() {
        guard let route = captionRoute, let receiver else { return }
        registerTask?.cancel()
        registerTask = Task { [weak self] in
            guard let self else { return }
            for delay in [0, 300, 1000, 3000] {
                do {
                    try await Task.sleep(for: .milliseconds(delay))
                    guard handlersReady, route == captionRoute else { return }
                    let result: String
                    do {
                        let prior = previousPosition.map { ":\($0.generation):\($0.ms)" } ?? ""
                        result = try await room.localParticipant.performRpc(
                            destinationIdentity: receiver, method: "viv.playout.attach",
                            payload: route.generation + ":" + route.sid + prior, responseTimeout: 3, maxRoundTripLatency: 1)
                        guard !Task.isCancelled, route == captionRoute else { return }
                        supportsFlow = true
                        previousPosition = nil
                        supportsFinalPosition = (try? JSONSerialization.jsonObject(with: Data(result.utf8))
                            as? [String: Any])?["finalPosition"] as? Bool == true
                    } catch let error as RpcError where error.code == RpcError.BuiltInError.unsupportedMethod.code {
                        // Compatibility only for Macs predating participant-bound registration.
                        guard !Task.isCancelled, route == captionRoute else { return }
                        result = try await room.localParticipant.performRpc(
                            destinationIdentity: receiver, method: "viv.playout.open", payload: route.generation,
                            responseTimeout: 3, maxRoundTripLatency: 1)
                    }
                    guard !Task.isCancelled, route == captionRoute else { return }
                    if playout.apply(result, from: route, current: captionRoute) {
                        if playout.listening != false || micMuted { return }
                    }
                } catch {
                    if Task.isCancelled { return }
                }
            }
        }
    }

    // -- The controls --

    /// What was pressed last, in the app or on the system's call screen. `micMuted` says what is true, and follows.
    @ObservationIgnored private var askedMuted = false
    @ObservationIgnored private var micChange: Task<Bool, Never>?
    @ObservationIgnored private var presses: Set<UUID> = []  // (made here, on their way through the system)

    func toggleMic() {
        guard let id = callID, phase == .on || joining(id) else { return }
        let muted = !askedMuted
        ask(muted: muted, id)
        if withCallKit { tellSystem(muted: muted, id) } else { setMic(muted: muted, id: id) }
    }

    private func ask(muted: Bool, _ id: UUID) {
        askedMuted = muted
        if joining(id) { openingMic(muted: muted, id: id) }
    }

    /// The system's call screen shows the same. It hands the press back (CXSetMutedCallAction), or refuses it: it counts all the same.
    private func tellSystem(muted: Bool, _ id: UUID) {
        let action = CXSetMutedCallAction(call: id, muted: muted)
        presses.insert(action.uuid)
        controller.request(CXTransaction(action: action)) { [weak self] error in
            guard error != nil else { return }
            Task { @MainActor in _ = self?.setMic(muted: muted, id: id) }
        }
    }

    /// Block capture immediately, including an engine starting on another queue.
    /// Activation will use the same choice if the system still owns the audio session.
    private func openingMic(muted: Bool, id: UUID) {
        guard joining(id), micMuted != muted else { return }
        // Once it is being published it opens as soon as the call is on (setMic).
        guard muted || (publication == nil && (!Self.simulator || TestVoice.on)) else { return }
        if muted {
            firstWords?.stopRecording(flush: true)
            firstWords = nil
        }
        do {
            try setInput(!muted)
            micMuted = muted
            if !muted, soundOn { keepFirstWords(id) }  // (heard from this press on, as from the tap that began the call)
        } catch {
            if muted { end() }
        }
    }

    private var inputBlocked: Bool {
        let audio = AudioManager.shared
        return audio.isManualRenderingMode || !audio.engineAvailability.isInputAvailable
    }

    private func setInput(_ enabled: Bool) throws {
        let audio = AudioManager.shared
        guard !audio.isManualRenderingMode else { return }
        let current = audio.engineAvailability
        guard current.isInputAvailable != enabled, !enabled || current.isOutputAvailable else { return }
        try audio.setEngineAvailability(.init(isInputAvailable: enabled, isOutputAvailable: current.isOutputAvailable))
    }

    /// The microphone as asked, shown only once LiveKit did it (a failed change keeps what is true). One change at a time,
    /// in the order of the presses: one that a later press took back is passed over, so the last one always stands.
    @discardableResult
    private func setMic(muted: Bool, id: UUID) -> Task<Bool, Never> {
        let change = Task { [weak self, micChange] in
            _ = await micChange?.value
            return await self?.change(muted: muted, id: id) ?? false
        }
        micChange = change
        return change
    }

    private func change(muted asked: Bool, id: UUID) async -> Bool {
        // (pressed while the microphone is being published: made as soon as the call is on)
        while joining(id), publication != nil, asked == askedMuted, asked != micMuted { try? await Task.sleep(for: .milliseconds(20)) }
        guard id == callID, phase == .on || joining(id) else { return false }
        guard asked == askedMuted else { return false }  // (taken back since: the call screen is not to show it either)
        let muted = asked || (Self.simulator && !TestVoice.on)  // (the Simulator's microphone is the Mac's: never on)
        let done = muted == micMuted ? true : phase == .on ? await switchMic(muted: muted, id: id) : false
        if !done || muted != asked, id == callID, askedMuted == asked { askedMuted = micMuted }
        return done
    }

    private func switchMic(muted: Bool, id: UUID) async -> Bool {
        if muted {
            firstWords?.stopRecording(flush: true)
            firstWords = nil
        } else {
            do { try setInput(true) } catch { return false }
        }
        guard (try? await room.localParticipant.setMicrophone(enabled: !muted)) != nil else {
            if !muted, id == callID, micMuted { try? setInput(false) }
            return false
        }
        guard id == callID, phase == .on else { return false }
        micMuted = muted
        playout.invalidateInput()
        if !muted {
            if playout.mode == nil { awaitFirstInput(id) }
            offerPlayout()
        }
        return true
    }

    func toggleSound() {
        soundOff = !soundOff || Self.simulator || TestVoice.quiet
        AudioManager.shared.mixer.outputVolume = soundOff ? 0 : 1
    }

    func tap(_ id: String) {
        switch VoiceAction.tap(id, current: selection, busy: phase != .on || changingMode) {
        case .stop: end()
        case .change(let next): choose(next)
        case .start, .ignore: break // The paired page opens the first leg.
        }
    }

    private func choose(_ id: String) {
        guard phase == .on, !changingMode, let callID, Self.modes.contains(where: { $0.id == id }) else { return }
        modeIssue = nil
        guard id != mode else { return }
        changingMode = true
        modeChange = Task { [weak self] in
            guard let self, self.callID == callID, phase == .on else { return }
            defer { if self.callID == callID { changingMode = false } }
            do {
                _ = try await room.localParticipant.sendText(id, for: "viv.mode")
                guard !Task.isCancelled, self.callID == callID, phase == .on else { return }
                // No playout snapshot exists before the first unmute. The selection
                // stays local until then. Only a Mac snapshot can set the live mode.
                if micMuted && playout.mode == nil {
                    selected = id
                    return
                }
                for step in 0..<40 {
                    guard !Task.isCancelled, self.callID == callID, phase == .on else { return }
                    if mode == id { talked = false; return }
                    if step == 10 { offerPlayout() }
                    try await Task.sleep(for: .milliseconds(100))
                }
            } catch { }
            guard !Task.isCancelled, self.callID == callID, phase == .on else { return }
            if mode != id { modeIssue = "Couldn’t confirm the change. Try again." }
        }
    }

    func close() {
        if case .failed = phase { phase = .idle }
    }

    // -- Ending --

    private func stopAudio() {
        deadline.cancel()
        guard phase != .ending else { return }
        let starting = phase == .joining
        phase = .ending
        modeChange?.cancel()
        modeChange = nil
        changingMode = false
        modeIssue = nil
        readiness?.end()
        localRoute?.onLocalCallLoss(nil)
        registerTask?.cancel()
        registerTask = nil
        receiverCheck?.cancel()
        receiverCheck = nil
        renderedTail = nil
        supportsFlow = false
        supportsFinalPosition = false
        previousPosition = nil
        signalTask?.cancel()
        signalTask = nil
        replyTask?.cancel()
        replyTask = nil
        readReplies = nil
        lastNotice = nil
        answered = ""
        if let events { replyTrack?.remove(delegate: events) }
        generation = ""
        replyTrack = nil
        receiver = nil
        playout = CallPlayout()
        modeDeadline.cancel()
        found()
        confirmedAgent = nil
        confirmedSID = nil
        signedStart = false
        connection?.cancel()
        publication?.cancel()
        firstWords?.stopRecording(flush: true)
        (taken, lines) = (false, [])
        if starting, recording != nil { try? AudioManager.shared.stopLocalRecording() }  // (kept, and never sent)
        firstWords = nil
        recording = nil
        try? AudioManager.shared.setEngineAvailability(.none)
    }

    func end() {
        guard let id = callID, phase == .joining || phase == .on else { return }
        stopAudio()
        if withCallKit {
            let action = CXEndCallAction(call: id)
            deadline.arm(after: .seconds(4)) { [weak self] in await self?.endLocally(id) }
            controller.request(CXTransaction(action: action)) { [weak self] error in
                guard error != nil else { return }
                Task { @MainActor in await self?.endLocally(id) }
            }
        } else {
            Task { await leave(id) }
        }
    }

    private func endLocally(_ id: UUID) async {
        guard callID == id, !leaving, phase == .ending else { return }
        if withCallKit { provider.reportCall(with: id, endedAt: nil, reason: .failed) }
        await leave(id)
    }

    /// Shut down audio immediately, before unpublishing the track or waiting for the network.
    private func leave(_ id: UUID, failure: String? = nil) async {
        guard callID == id, !leaving else { return }
        leaving = true
        stopAudio()
        // LiveKit takes a snapshot for unpublishAll. Include a track still being added at End.
        _ = await connection?.result
        connection = nil
        _ = await publication?.result
        publication = nil
        await room.localParticipant.unpublishAll()
        await room.disconnect()
        #if VIV_FRESH_RTP
        room.setCompanionMediaPort(nil)
        localRoute?.endContinuity()
        #endif
        localRoute = nil
        relay?.stop()
        relay = nil
        if !withCallKit && Self.simulator && !TestVoice.on {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
        readiness = nil
        handOff = nil
        openRelay = nil
        withCallKit = false
        soundOn = false
        listOpen = false  // (the bar goes with Apple's list still open: its closing is never told)
        words = WordsOnce()
        heSpeaks = false
        ears.quiet()
        leaving = false
        connectedAt = nil
        selected = nil
        initialSelection = nil
        phase = failure.map(Phase.failed) ?? .idle
        let release = finished
        finished = nil
        release?()
        mark(failure == nil ? "released" : "failed")
    }

    /// Her agent left while the call was on: it stopped or failed. Nobody else comes to this room and the page begins its
    /// next conversation only after the call, so the call ends instead of keeping the microphone open for nobody.
    /// Changing networks can take everyone out of the room for a moment: she has a few connected seconds to be back.
    fileprivate func sheLeft(_ sender: Room) {
        guard phase == .on, room === sender, let id = callID else { return }
        Task { [weak self] in
            repeat {
                try? await Task.sleep(for: .seconds(4))
                guard let self, self.callID == id, self.phase == .on else { return }
            } while sender.connectionState != .connected
            guard !sender.remoteParticipants.values.contains(where: { $0.kind == .agent }) else { return }
            await self?.failed(id, "Viventium AI stopped, so the call ended. You can call again.")
        }
    }

    /// The room closed without End here (her side ended it, or the network went for good).
    fileprivate func roomClosed() {
        guard phase == .on, room.connectionState == .disconnected, let id = callID else { return }
        // (LiveKit gave up on a connection that never came back: that is no hanging up, and is said)
        guard !lost else {
            let message = gone ? Self.endedLine : "The connection was lost, so the call ended. Tap a mode to talk again."
            Task { await failed(id, message) }
            return
        }
        if withCallKit { provider.reportCall(with: id, endedAt: nil, reason: .remoteEnded) }
        Task { await leave(id) }
    }
}

extension CallSession: CXProviderDelegate {
    nonisolated func providerDidReset(_: CXProvider) {
        MainActor.assumeIsolated {
            guard let id = callID else { return }
            Task { await self.leave(id) }
        }
    }

    nonisolated func provider(_ provider: CXProvider, perform action: CXStartCallAction) {
        MainActor.assumeIsolated {
            let id = action.callUUID
            guard joining(id), !withCallKit else { return action.fail() }
            do {
                try AVAudioSession.sharedInstance().setCategory(.playAndRecord, mode: .voiceChat, options: [.allowBluetoothHFP])
            } catch {
                action.fail()
                Task { await self.failed(id) }
                return
            }
            mark("CallKit started")
            withCallKit = true
            provider.reportOutgoingCall(with: id, startedConnectingAt: nil)
            action.fulfill()
            // A tap in the app can precede the system's start action.
            if micMuted { tellSystem(muted: true, id) }
            Task { await self.join(id) }
        }
    }

    nonisolated func provider(_: CXProvider, timedOutPerforming action: CXAction) {
        MainActor.assumeIsolated {
            // CallKit owns the expired action. Never fulfill or fail it again.
            guard let action = action as? CXCallAction, action.callUUID == callID else { return }
            let id = action.callUUID
            if action is CXStartCallAction, joining(id) {
                Task { if self.joining(id) { await self.failed(id, "iPhone audio didn’t start.") } }
            } else if action is CXEndCallAction {
                stopAudio()
                Task { await self.endLocally(id) }
            }
        }
    }

    nonisolated func provider(_: CXProvider, perform action: CXSetMutedCallAction) {
        MainActor.assumeIsolated {
            let id = action.callUUID, muted = action.isMuted
            guard id == callID, phase == .on || joining(id) else { return action.fail() }
            if presses.remove(action.uuid) == nil { ask(muted: muted, id) }  // (pressed on the system's own screen)
            let change = setMic(muted: muted, id: id)
            Task {
                let applied = await change.value
                guard !action.isComplete, action.timeoutDate > Date() else { return }
                if applied { action.fulfill() } else { action.fail() }
            }
        }
    }

    nonisolated func provider(_: CXProvider, perform action: CXEndCallAction) {
        MainActor.assumeIsolated {
            let id = action.callUUID
            guard id == callID else { return action.fail() }
            // The audio stops here, even if disconnecting from the server takes time.
            stopAudio()
            action.fulfill()
            Task { await self.leave(id) }
        }
    }

    nonisolated func provider(_: CXProvider, didActivate _: AVAudioSession) {
        MainActor.assumeIsolated {
            guard withCallKit, let id = callID, joining(id) || phase == .on else { return }
            do {
                mark("audio activated")
                try audioOn(activate: false)
                readiness?.audioActive(true, for: id)
                soundOn = true
                soundMoved(nil)
                if phase == .on {
                    // CallKit has restored the existing engine after an interruption.
                    // Keep its route and mute state, refresh only the listening receipt.
                    offerPlayout()
                } else {
                    keepFirstWords(id)
                    Task { await self.publishWhenReady(id) }
                }
            } catch {
                Task { await self.failed(id, "The audio did not start. Try the call again.") }
            }
        }
    }

    nonisolated func provider(_: CXProvider, didDeactivate _: AVAudioSession) {
        MainActor.assumeIsolated {
            guard withCallKit, let id = callID else { return }
            mark("audio deactivated")
            soundOn = false
            readiness?.audioActive(false, for: id)
            playout.invalidateInput()
            try? AudioManager.shared.setEngineAvailability(.none)
        }
    }
}

/// LiveKit's room events, handed to the call on the main actor; her sound to the call's ears as it comes.
final class RoomEvents: NSObject, RoomDelegate, TrackDelegate, @unchecked Sendable {
    private weak var call: CallSession?
    private let ears: HerEars

    init(_ call: CallSession, ears: HerEars) {
        self.call = call
        self.ears = ears
    }

    func room(_: Room, participant: RemoteParticipant, didSubscribeTrack publication: RemoteTrackPublication) {
        guard participant.kind == .agent, let track = publication.track as? RemoteAudioTrack else { return }
        let priorMS = ears.playoutMS
        track.add(audioRenderer: ears)
        Task { @MainActor [weak self] in self?.call?.subscribed(track, from: participant, priorMS: priorMS) }
    }

    func room(_: Room, participant: RemoteParticipant, didUnsubscribeTrack publication: RemoteTrackPublication) {
        (publication.track as? RemoteAudioTrack)?.remove(audioRenderer: ears)
    }

    func room(_: Room, didUpdateSpeakingParticipants participants: [Participant]) {
        let he = participants.contains { $0 is LocalParticipant }
        let she = participants.contains { $0.kind == .agent }
        Task { @MainActor [weak self] in self?.call?.speaking(he: he, she: she) }
    }

    func room(_: Room, participant: Participant, didUpdateAttributes attributes: [String: String]) {
        guard participant.kind == .agent else { return }
        DispatchQueue.main.async { [weak self] in
            if attributes["viv.playout"] != nil { self?.call?.signal(participant) }
            if attributes["viv.replies"] != nil { self?.call?.notice(participant) }
        }
    }

    func track(_ track: Track, didUpdateStatistics statistics: TrackStatistics,
               simulcastStatistics _: [VideoCodec: TrackStatistics]) {
        let inbound = statistics.inboundRtpStream.first
        let packets = inbound?.packetsReceived
        let stream = inbound?.id
        let last = inbound?.lastPacketReceivedTimestamp
        let samples: UInt64?
        if let total = inbound?.totalSamplesReceived, let hidden = inbound?.concealedSamples, total >= hidden {
            samples = total - hidden
        } else { samples = nil }
        Task { @MainActor [weak self] in
            self?.call?.receive(packets, track: track, stream: stream, lastPacket: last, samples: samples)
        }
    }

    func room(_ room: Room, participant _: LocalParticipant, didPublishTrack publication: LocalTrackPublication) {
        guard publication.source == .microphone else { return }
        DispatchQueue.main.async { [weak self] in self?.call?.microphonePublished(room) }
    }

    func room(_ room: Room, participant _: LocalParticipant, remoteDidSubscribeTrack publication: LocalTrackPublication) {
        guard publication.source == .microphone else { return }
        DispatchQueue.main.async { [weak self] in self?.call?.microphoneTaken(room) }
    }

    func room(_ room: Room, participant: RemoteParticipant?, didReceiveData data: Data, forTopic topic: String,
              encryptionType _: EncryptionType) {
        guard topic == "viv.line", participant?.kind == .agent, let line = String(data: data, encoding: .utf8) else { return }
        DispatchQueue.main.async { [weak self] in self?.call?.told(line: line, by: room) }
    }

    // Preserve the SDK's serial order with participant attribute notifications.
    func room(_ room: Room, didStartReconnectWithMode _: ReconnectMode) {
        DispatchQueue.main.async { [weak self] in self?.call?.reconnecting(room) }
    }

    func room(_ room: Room, didCompleteReconnectWithMode mode: ReconnectMode) {
        DispatchQueue.main.async { [weak self] in self?.call?.reconnected(room, mode: mode) }
    }

    func room(_ room: Room, participantDidDisconnect participant: RemoteParticipant) {
        guard participant.kind == .agent else { return }
        DispatchQueue.main.async { [weak self] in self?.call?.sheLeft(room) }
    }

    func room(_: Room, didDisconnectWithError _: LiveKitError?) {
        Task { @MainActor [weak self] in self?.call?.roomClosed() }
    }
}
