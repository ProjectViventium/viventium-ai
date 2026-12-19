import AVFoundation
import CallKit
import LightCore
import LiveKit
import Observation
import Security

/// The native call joins the same room as the page. The Mac issues a token for this call leg through
/// call/ui/app/api/token (`leg`). The agent follows the phone microphone while the page keeps chat, files,
/// Stop and sound controls. The page mutes playback during the call (call/ui/lib/native-call.ts).
///
/// - CallKit shows it as a real call (lock screen, Dynamic Island, Bluetooth buttons, interruptions); with the audio
///   and VoIP background modes it goes on with the phone locked or in another app. No push notification is needed.
/// - The controls: Mute, Sound off (her voice not played here), Audio (Apple's route picker), and the page's three
///   modes, told on the room exactly as the page tells them (topic "viv.mode", call/ui/components/app/call-mode.tsx).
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

    static let modes = [Mode(id: "talk", name: "Talk"), Mode(id: "wing", name: "Wing"), Mode(id: "listen", name: "Listen only")]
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
    private(set) var micMuted = false
    private(set) var soundOff = false
    // Only the active agent knows which setting took effect, including after a redial.
    var mode: String { playout.mode ?? "" }
    private(set) var changingMode = false
    private(set) var modeIssue: String?
    @ObservationIgnored private var modeChange: Task<Void, Never>?
    private(set) var heSpeaks = false  // (LiveKit's own speaker detection, in the room)
    /// Someone has spoken since the call began or the mode changed. The mode hint can now disappear (the page
    /// shows it only before the conversation starts, and again as a toast on a new mode).
    private(set) var talked = false
    private var playout = CallPlayout()
    private var captionRoute: CallPlayout.Route? {
        guard phase == .on, let callID, let leg = room.localParticipant.identity?.stringValue,
              let sid = room.localParticipant.sid?.stringValue,
              let receiver, let agent = room.remoteParticipants[receiver], agent.kind == .agent,
              let replyTrack, agent.audioTracks.contains(where: { $0.track === replyTrack }) else { return nil }
        return CallPlayout.Route(call: callID, leg: leg, sid: sid, generation: generation)
    }

    var liveCaption: String? { playout.previewText(on: captionRoute) }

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
    // Only geometry and normalized activity leave the native call. If the page
    // sleeps or cannot draw, the native controls, captions and meter stay usable.
    var faceFrame: CGRect = .zero
    var faceVisible = false
    private(set) var connectedAt: Date?
    var audioActive: Bool { callID.map { readiness?.canReceive($0) == true } ?? false }
    var mediaReady: Bool { phase == .on && audioActive && !playout.waitingForMedia }
    var shown = true  // the call screen over the page (false: the conversation, with a bar back to the call)

    /// The call screen is up: a call is on and not put aside for the conversation.
    var screenUp: Bool {
        get { phase != .idle && shown }
        set {
            guard !newValue else { return }
            if case .failed = phase { close() }
            else { shown = false }
        }
    }

    #if DEBUG && !targetEnvironment(simulator)
    @ObservationIgnored private let room = Room(roomOptions: RoomOptions(
        reportRemoteTrackStatistics: ProcessInfo.processInfo.environment["VIV_VOICE_PROOF"] == "1"))
    #else
    @ObservationIgnored private let room = Room()
    #endif
    @ObservationIgnored let ears = HerEars(keep: TestVoice.heard)
    #if DEBUG && !targetEnvironment(simulator)
    @ObservationIgnored fileprivate let proof = WirelessVoiceProof()
    #endif
    @ObservationIgnored private let provider: CXProvider
    @ObservationIgnored private let controller = CXCallController()
    @ObservationIgnored private var events: RoomEvents?
    @ObservationIgnored private var handOff: CallHandOff?
    @ObservationIgnored private var openRelay: (() async throws -> Relay)?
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
    }

    var line: String {
        switch phase {
        case .idle, .ending: return ""
        case .joining: return "Joining..."
        case .on:
            if !audioActive { return "Call audio paused" }
            if playout.waitingForMedia { return "Reconnecting audio…" }
            if playout.snapshotPending { return "Your replies will be in chat when the call ends." }
            // The phone can publish before the Mac starts receiving its first words.
            guard !micMuted, playout.listening == true, !talked || mode == "wing" || mode == "listen" else { return "" }
            return Self.waiting[mode] ?? ""
        case let .failed(why): return why
        }
    }

    // -- Starting: the page handed its call over --

    /// `trusts`: the app's own check of the Mac's call door (TrustPin, with the root scanned or pinned at pairing).
    func start(_ given: CallHandOff, alternate: String?, preferAlternate: Bool, nearby: PeerRoute? = nil,
               readReplies: (@MainActor ([String: String]) async -> String?)? = nil,
               trusts check: @escaping @Sendable (SecTrust, String) -> Bool, finished: @escaping () -> Void) {
        switch phase {
        case .joining, .on, .ending:
            shown = true  // (one call at a time: the page's button again shows this one)
            return
        case .idle, .failed:
            break
        }
        handOff = given
        self.readReplies = readReplies
        openRelay = {
            try await Relay.start(to: given.serverURL, alternate: alternate, preferAlternate: preferAlternate, nearby: nearby, trusts: check)
        }
        self.finished = finished
        talked = false
        micMuted = Self.simulator && !TestVoice.on
        soundOff = Self.simulator
        #if DEBUG
        if TestVoice.quiet {
            // The remote track renderer still measures the received samples.
            soundOff = true
            AudioManager.shared.mixer.outputVolume = 0
            AudioManager.shared.mixer.micVolume = 0
            // The mixer can create new nodes on activation. No-device mode keeps hardware
            // input out of a recorded trial even if a new microphone node has unit gain.
            guard let input = TestVoice.said, let file = try? AVAudioFile(forReading: input), file.length > 0,
                  AudioManager.shared.isManualRenderingMode || (try? AudioManager.shared.setManualRenderingMode(true)) != nil,
                  AudioManager.shared.isManualRenderingMode else {
                PhoneTrial.note("silent test input unavailable")
                phase = .failed("The silent test input is unavailable.")
                shown = true
                self.finished = nil
                self.readReplies = nil
                handOff = nil
                openRelay = nil
                finished()
                return
            }
        }
        #endif
        let id = UUID()
        readiness = CallReadiness(id)
        phase = .joining
        shown = true
        Task {
            if !Self.simulator && !TestVoice.quiet {
                let allowed = await LiveKitSDK.ensureDeviceAccess(for: [.audio])
                guard joining(id) else { return }
                if !allowed {
                    return await failed(id, "Allow the microphone for Viventium AI in Settings, then try again.")
                }
            }
            guard joining(id) else { return }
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
        if TestVoice.quiet && !AudioManager.shared.isManualRenderingMode { throw CancellationError() }
        if TestVoice.quiet {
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
        try AudioManager.shared.setEngineAvailability(
            Self.simulator ? AudioEngineAvailability(isInputAvailable: false, isOutputAvailable: true) : .default)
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
            try await room.connect(url: relay.url.absoluteString, token: given.token)
            guard joining(id) else { return }  // (End while joining: leave() has it)
            readiness?.roomConnected(id)
            await publishWhenReady(id)
        } catch { await failed(id) }
    }

    /// Publishing with the engine disabled skips LiveKit’s first-frame check.
    /// CallKit may activate before or after the room connects.
    private func publishWhenReady(_ id: UUID) async {
        guard joining(id), readiness?.beginPublishing(id) == true else { return }
        do {
            let publish = Task { [room, micMuted] in
                try Task.checkCancellation()
                if TestVoice.quiet && !AudioManager.shared.isManualRenderingMode { throw CancellationError() }
                return try await room.localParticipant.setMicrophone(enabled: !micMuted)
            }
            publication = publish
            let track = try await publish.value
            guard joining(id) else { return }
            publication = nil
            if TestVoice.quiet { AudioManager.shared.mixer.micVolume = 0 }
            let published = track != nil && room.localParticipant.isMicrophoneEnabled()
            // In a recorded QA call LiveKit intentionally runs without the device engine.
            // Require manual rendering and real track publication. Normal calls still require hardware.
            let ready = TestVoice.quiet ? AudioManager.shared.isManualRenderingMode
                                        : Self.simulator || AudioManager.shared.isEngineRunning
            guard room.connectionState == .connected,
                  readiness?.connected(id, engineRunning: ready,
                                       microphonePublished: published || (Self.simulator && micMuted)) == true
            else { return await failed(id, "The microphone didn’t start. Try the call again.") }
            connectedAt = Date()
            phase = .on
            offerPlayout()
            #if DEBUG && !targetEnvironment(simulator)
            proof?.record("connected", room)
            if let duration = PhoneTrial.duration {
                Task { [weak self] in
                    try? await Task.sleep(for: .seconds(duration))
                    guard let self, phase == .on, callID == id else { return }
                    PhoneTrial.note("test timer requested End")
                    end()
                }
            }
            #endif
            if withCallKit { provider.reportOutgoingCall(with: id, connectedAt: nil) }
            if TestVoice.on { Task { await sayOnceGreeted(id) } }
        } catch { await failed(id) }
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
        #if DEBUG && !targetEnvironment(simulator)
        if TestVoice.quiet, PhoneTrial.id != nil,
           ProcessInfo.processInfo.environment["VIV_TEST_ON_LISTEN"] == "1" {
            for _ in 0 ..< 200 {
                guard phase == .on, callID == id else { return }
                if playout.listening == true, captions.isEmpty, line == Self.waiting[mode] {
                    PhoneTrial.note("listening cue recorded input")
                    TestVoice.say()
                    return
                }
                try? await Task.sleep(for: .milliseconds(20))
            }
            PhoneTrial.note("no listening cue")
            return
        }
        if TestVoice.quiet, PhoneTrial.id != nil,
           ProcessInfo.processInfo.environment["VIV_TEST_EARLY"] == "1" {
            guard phase == .on, callID == id else { return }
            PhoneTrial.note("early recorded input")
            TestVoice.say()
            return
        }
        #endif
        var heard = false
        var quiet = 0
        for _ in 0 ..< 200 {
            try? await Task.sleep(for: .milliseconds(100))
            guard phase == .on, callID == id else { return }
            heard = heard || ears.level > 0.15
            quiet = ears.level < 0.05 ? quiet + 1 : 0
            if heard && quiet >= 15 { break }
            #if DEBUG
            // A returning phone can open in listening mode without a spoken greeting.
            if !heard, quiet >= 30, playout.listening == true { break }
            #endif
        }
        #if DEBUG
        PhoneTrial.note("recorded input")
        #endif
        #if DEBUG && targetEnvironment(simulator)
        if let kind = ProcessInfo.processInfo.environment["VIV_TEST_RECONNECT"],
           ["quick", "full", "speaking", "speakingFull"].contains(kind) {
            let duringReply = kind == "speaking" || kind == "speakingFull"
            // Between turns or while actually receiving an answer. In the latter
            // case wait for the greeting to have ended, then submit exactly once.
            if duringReply {
                guard quiet >= 15 else { return }
                TestVoice.say()
                for _ in 0..<700 {
                    guard phase == .on, callID == id else { return }
                    if ears.level > 0.15 { break }
                    try? await Task.sleep(for: .milliseconds(50))
                }
                if let ms = Int(ProcessInfo.processInfo.environment["VIV_TEST_SPEAK_MS"] ?? ""),
                   (1...5000).contains(ms) {
                    try? await Task.sleep(for: .milliseconds(ms))
                    // Only interrupt a live utterance, never the quiet interval after it.
                    for _ in 0..<20 where ears.level <= 0.15 {
                        try? await Task.sleep(for: .milliseconds(25))
                    }
                }
                guard phase == .on, callID == id, ears.level > 0.15 else { return }
            }
            let before = reconnections
            let interruptedAt = ProcessInfo.processInfo.systemUptime
            do { try await room.debug_simulate(scenario: kind == "full" || kind == "speakingFull" ? .fullReconnect : .quickReconnect) }
            catch { return }
            for _ in 0..<240 {
                guard phase == .on, callID == id else { return }
                if reconnections > before && playout.listening == true { break }
                try? await Task.sleep(for: .milliseconds(100))
            }
            guard reconnections > before && playout.listening == true else { return }
            if let proof = ProcessInfo.processInfo.environment["VIV_TEST_TIMING"] {
                // Time only the SDK recovery through the Mac's listening acknowledgement.
                // Audio delivery and visible captions are checked independently.
                let ready = ProcessInfo.processInfo.systemUptime - interruptedAt
                try? Data(String(format: "%.3f", ready).utf8).write(to: URL(fileURLWithPath: proof), options: .atomic)
            }
            if duringReply {
                ears.measureRecovery(since: interruptedAt)
                return
            }
        }
        #endif
        TestVoice.say()
    }

    #if DEBUG && targetEnvironment(simulator)
    private var reconnections = 0
    #endif

    fileprivate func speaking(he: Bool, she: Bool) {
        heSpeaks = he && phase == .on
        #if DEBUG && !targetEnvironment(simulator)
        if heSpeaks { proof?.heardCaller() }
        #endif
        talked = talked || (phase == .on && (he || she))
    }

    // This is the same call, with no second audio player or additional user action.
    // A fresh request traverses the subscriber link just before the Mac sends sound.
    // Only the subscribed agent's current audio track may supply provisional
    // words. Text streams from other participants (including the caller's
    // transcript) never populate the assistant's caption area.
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
        // A committed snapshot can arrive just after the stream closes.
        try? await Task.sleep(for: .milliseconds(450))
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
            try await room.registerRpcMethod("viv.replies") { [weak self] request in
                await self?.answer(request.callerIdentity, request.payload, caption: true) ?? "closed"
            }
            handlersReady = true
        } catch {
            await room.unregisterRpcMethod("viv.playout")
            await room.unregisterRpcMethod("viv.replies")
        }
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
        return playout.canPlay(now: ProcessInfo.processInfo.systemUptime) ? "ready" : "wait"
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
                guard answer(identity, track, caption: false) == "ready" else { continue }
                answered = nonce
                #if DEBUG && !targetEnvironment(simulator)
                if TestVoice.quiet { PhoneTrial.note("signal reply") }
                #endif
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
            #if DEBUG && !targetEnvironment(simulator)
            if TestVoice.quiet { PhoneTrial.note("paired caption applied") }
            #endif
            _ = try? await room.localParticipant.performRpc(destinationIdentity: identity,
                method: "viv.playout.open", payload: route.generation + ":" + nonce,
                responseTimeout: 2, maxRoundTripLatency: 1)
        }
    }

    fileprivate func subscribed(_ track: RemoteAudioTrack, from participant: RemoteParticipant) {
        guard phase == .on || phase == .joining, let identity = participant.identity,
              room.remoteParticipants[identity] === participant,
              participant.audioTracks.contains(where: { $0.track === track }),
              let events, replyTrack !== track else { return }
        replyTrack?.remove(delegate: events)
        if receiver != nil { playout.restartTrack() }
        receiver = identity
        replyTrack = track
        generation = UUID().uuidString
        track.add(delegate: events)
        Task { await track.set(reportStatistics: true) }
        offerPlayout()
        notice(participant)
    }

    fileprivate func receive(_ count: UInt64?, track: Track, stream: String?, lastPacket: Double?, samples: UInt64?) {
        guard phase == .on, track === replyTrack else { return }
        let waiting = playout.waitingForMedia
        playout.sample(count, now: ProcessInfo.processInfo.systemUptime,
                       stream: stream, lastPacketMS: lastPacket, received: samples)
        if waiting && !playout.waitingForMedia, let receiver, let agent = room.remoteParticipants[receiver] {
            signal(agent)
        }
    }

    fileprivate func reconnecting(_ sender: Room) {
        guard phase == .on, room === sender else { return }
        playout.beginReconnect(on: captionRoute)
    }

    fileprivate func microphonePublished(_ sender: Room) {
        guard room === sender, phase == .on, !micMuted, playout.listening != true,
              room.connectionState == .connected else { return }
        offerPlayout()
    }

    fileprivate func reconnected(_ sender: Room, mode: ReconnectMode) {
        guard phase == .on, room === sender, room.connectionState == .connected else { return }
        #if DEBUG && targetEnvironment(simulator)
        reconnections += 1
        #endif
        playout.finishReconnect(on: captionRoute, quick: mode == .quick)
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
                    let result = try await room.localParticipant.performRpc(
                        destinationIdentity: receiver, method: "viv.playout.open", payload: route.generation,
                        responseTimeout: 3, maxRoundTripLatency: 1)
                    guard !Task.isCancelled, route == captionRoute else { return }
                    if playout.apply(result, from: route, current: captionRoute) {
                        #if DEBUG && !targetEnvironment(simulator)
                        if TestVoice.quiet { PhoneTrial.note(playout.listening == true ? "call snapshot listening" : "call snapshot") }
                        #endif
                        if playout.listening != false || micMuted { return }
                    }
                } catch {
                    if Task.isCancelled { return }
                    #if DEBUG && !targetEnvironment(simulator)
                    if TestVoice.quiet { PhoneTrial.note("snapshot missing " + String(describing: type(of: error))) }
                    #endif
                }
            }
        }
    }

    // -- The controls --

    func toggleMic() {
        guard phase == .on else { return }
        if withCallKit, let id = callID {
            controller.request(CXTransaction(action: CXSetMutedCallAction(call: id, muted: !micMuted))) { _ in }
        } else {
            if let id = callID { Task { await setMic(muted: !micMuted, id: id) } }
        }
    }

    /// The microphone as asked, shown only once LiveKit did it (a failed change keeps what is true).
    @discardableResult
    private func setMic(muted: Bool, id: UUID) async -> Bool {
        guard id == callID, phase == .on else { return false }
        let muted = muted || (Self.simulator && !TestVoice.on)  // (the Simulator's microphone is the Mac's: never on)
        guard (try? await room.localParticipant.setMicrophone(enabled: !muted)) != nil else { return false }
        guard id == callID, phase == .on else { return false }
        micMuted = muted
        playout.invalidateInput()
        if !muted { offerPlayout() }
        return true
    }

    func toggleSound() {
        soundOff = !soundOff || Self.simulator || TestVoice.quiet
        AudioManager.shared.mixer.outputVolume = soundOff ? 0 : 1
    }

    func choose(_ id: String) {
        guard phase == .on, !changingMode, let callID, Self.modes.contains(where: { $0.id == id }) else { return }
        modeIssue = nil
        guard id != mode else { return }
        changingMode = true
        modeChange = Task { [weak self] in
            guard let self, self.callID == callID, phase == .on else { return }
            defer { if self.callID == callID { changingMode = false } }
            do {
                _ = try await room.localParticipant.sendText(id, for: "viv.mode")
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
        phase = .ending
        modeChange?.cancel()
        modeChange = nil
        changingMode = false
        modeIssue = nil
        readiness?.end()
        registerTask?.cancel()
        registerTask = nil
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
        publication?.cancel()
        try? AudioManager.shared.setEngineAvailability(.none)
    }

    func end() {
        guard let id = callID, phase == .joining || phase == .on else { return }
        stopAudio()
        if withCallKit {
            controller.request(CXTransaction(action: CXEndCallAction(call: id))) { [weak self] error in
                if error != nil { Task { @MainActor in await self?.leave(id) } }
            }
        } else {
            Task { await leave(id) }
        }
    }

    /// Shut down audio immediately, before unpublishing the track or waiting for the network.
    private func leave(_ id: UUID, failure: String? = nil) async {
        guard callID == id, !leaving else { return }
        leaving = true
        stopAudio()
        // LiveKit takes a snapshot for unpublishAll. Include a track still being added at End.
        _ = await publication?.result
        publication = nil
        await room.localParticipant.unpublishAll()
        await room.disconnect()
        relay?.stop()
        relay = nil
        if !withCallKit && Self.simulator && !TestVoice.on {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
        #if DEBUG && !targetEnvironment(simulator)
        proof?.finish(room)
        #endif
        readiness = nil
        handOff = nil
        openRelay = nil
        withCallKit = false
        heSpeaks = false
        ears.quiet()
        leaving = false
        connectedAt = nil
        faceVisible = false
        phase = failure.map(Phase.failed) ?? .idle
        if failure != nil { shown = true }
        let release = finished
        finished = nil
        release?()
    }

    /// The room closed without End here (her side ended it, or the network went for good).
    fileprivate func roomClosed() {
        guard phase == .on, room.connectionState == .disconnected, let id = callID else { return }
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
            withCallKit = true
            #if DEBUG && !targetEnvironment(simulator)
            proof?.begin(room)
            #endif
            provider.reportOutgoingCall(with: id, startedConnectingAt: nil)
            action.fulfill()
            Task { await self.join(id) }
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(20))
                guard let self, self.joining(id) else { return }
                await self.failed(id, "The call took too long to connect. Try again.")
            }
        }
    }

    nonisolated func provider(_: CXProvider, perform action: CXSetMutedCallAction) {
        MainActor.assumeIsolated {
            let id = action.callUUID, muted = action.isMuted
            guard id == callID, phase == .on else { return action.fail() }
            Task {
                if await self.setMic(muted: muted, id: id) { action.fulfill() } else { action.fail() }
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
                try audioOn(activate: false)
                readiness?.audioActive(true, for: id)
                #if DEBUG && !targetEnvironment(simulator)
                proof?.record("activate", room)
                #endif
                if phase == .on {
                    // CallKit has restored the existing engine after an interruption.
                    // Keep its route and mute state, refresh only the listening receipt.
                    offerPlayout()
                } else {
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
            readiness?.audioActive(false, for: id)
            playout.invalidateInput()
            try? AudioManager.shared.setEngineAvailability(.none)
            #if DEBUG && !targetEnvironment(simulator)
            proof?.record("deactivate", room)
            #endif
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
        track.add(audioRenderer: ears)
        Task { @MainActor [weak self] in self?.call?.subscribed(track, from: participant) }
        #if DEBUG && !targetEnvironment(simulator)
        Task { @MainActor [weak self] in self?.call?.proof?.subscribe(track) }
        #endif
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

    // Preserve the SDK's serial order with participant attribute notifications.
    func room(_ room: Room, didStartReconnectWithMode _: ReconnectMode) {
        DispatchQueue.main.async { [weak self] in self?.call?.reconnecting(room) }
    }

    func room(_ room: Room, didCompleteReconnectWithMode mode: ReconnectMode) {
        DispatchQueue.main.async { [weak self] in self?.call?.reconnected(room, mode: mode) }
    }

    func room(_: Room, didDisconnectWithError _: LiveKitError?) {
        Task { @MainActor [weak self] in self?.call?.roomClosed() }
    }
}
