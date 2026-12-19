import AVFoundation
import LiveKit
import os
#if DEBUG && !targetEnvironment(simulator)
import Network
import UIKit
#endif

/// How loud her voice is right now, from the sound that reaches this phone (her track's own buffers), for the call
/// screen's bars: the same thing the page shows while she talks. Read by the screen at its own frame rate, never pushed.
final class HerEars: NSObject, AudioRenderer, @unchecked Sendable {
    private let lock = OSAllocatedUnfairLock(initialState: Float(0))
    private let kept: Kept?

    /// `keep`: a file this call's sound of hers is written to (the Simulator's test run only: TestVoice).
    init(keep: URL? = nil) {
        kept = keep.map(Kept.init)
    }

    /// 0 (silent) to 1 (loud), eased so the bars move like a voice and not like a meter.
    var level: Float { lock.withLock { $0 } }

    #if DEBUG && targetEnvironment(simulator)
    // Measure new PCM buffers after the listening acknowledgement, never the smoothed meter.
    private struct Recovery {
        let interrupted: TimeInterval
        var speech: TimeInterval = 0
        var elapsed: TimeInterval?
    }
    private let recovery = OSAllocatedUnfairLock<Recovery?>(initialState: nil)

    func measureRecovery(since interruption: TimeInterval) {
        recovery.withLock { $0 = Recovery(interrupted: interruption) }
    }
    #endif

    func render(pcmBuffer: AVAudioPCMBuffer) {
        kept?.write(pcmBuffer)
        guard let rms = Self.rms(pcmBuffer) else { return }
        #if DEBUG && targetEnvironment(simulator)
        if rms > 0.0071 { // about -43 dBFS, the same floor as the delivered audio test
            recovery.withLock { receipt in
                guard var active = receipt, active.elapsed == nil else { return }
                active.speech += Double(pcmBuffer.frameLength) / pcmBuffer.format.sampleRate
                if active.speech >= 0.12 {
                    active.elapsed = ProcessInfo.processInfo.systemUptime - active.interrupted
                }
                receipt = active
            }
        }
        #endif
        // (speech sits around -40 to -10 dBFS: that range fills the bars)
        let loud = max(0, min(1, (20 * log10(max(rms, 1e-6)) + 50) / 40))
        lock.withLock { now in now = loud > now ? now + (loud - now) * 0.6 : now + (loud - now) * 0.15 }
    }

    fileprivate static func rms(_ pcmBuffer: AVAudioPCMBuffer) -> Float? {
        let count = Int(pcmBuffer.frameLength)
        guard count > 0 else { return nil }
        var sum: Float = 0
        if let samples = pcmBuffer.floatChannelData?[0] {
            for i in 0 ..< count { sum += samples[i] * samples[i] }
        } else if let samples = pcmBuffer.int16ChannelData?[0] {  // (WebRTC hands her sound over as 16-bit)
            for i in 0 ..< count { let one = Float(samples[i]) / 32768; sum += one * one }
        } else {
            return nil
        }
        return (sum / Float(count)).squareRoot()
    }

    func quiet() {
        lock.withLock { $0 = 0 }
        #if DEBUG && targetEnvironment(simulator)
        kept?.finish()
        if let file = ProcessInfo.processInfo.environment["VIV_TEST_TIMING"],
           let elapsed = recovery.withLock({ $0?.elapsed }) {
            let url = URL(fileURLWithPath: file).deletingLastPathComponent().appendingPathComponent("reconnect-audio-seconds.txt")
            try? Data(String(format: "%.3f", elapsed).utf8).write(to: url, options: .atomic)
        }
        recovery.withLock { $0 = nil }
        #endif
    }

    /// Her sound written as it arrives, so a test can hear afterwards what this phone received.
    fileprivate final class Kept: @unchecked Sendable {
        private let lock = NSLock()
        private let url: URL
        private var file: AVAudioFile?

        init(_ url: URL) { self.url = url }

        #if DEBUG && targetEnvironment(simulator)
        private var closed = false

        // Finalize the WAV header before XCTest reads the received sound.
        func finish() {
            lock.lock()
            defer { lock.unlock() }
            closed = true
            file = nil
        }
        #endif

        func write(_ buffer: AVAudioPCMBuffer) {
            lock.lock()
            defer { lock.unlock() }
            #if DEBUG && targetEnvironment(simulator)
            guard !closed else { return }
            #endif
            if file == nil {
                try? FileManager.default.removeItem(at: url)
                file = try? AVAudioFile(forWriting: url, settings: buffer.format.settings,
                                        commonFormat: buffer.format.commonFormat, interleaved: buffer.format.isInterleaved)
            }
            try? file?.write(from: buffer)
        }
    }
}

#if DEBUG && !targetEnvironment(simulator)
/// Physical test only. Microphone samples are reduced to elapsed time and time above -50 dBFS.
/// No input samples, text, tokens, hardware identifiers or device names are kept.
private class VoiceLevels: NSObject, AudioRenderer, @unchecked Sendable {
    private let totals = OSAllocatedUnfairLock(initialState: (seconds: 0.0, audible: 0.0))

    func render(pcmBuffer: AVAudioPCMBuffer) {
        _ = measure(pcmBuffer)
    }

    func measure(_ buffer: AVAudioPCMBuffer) -> Bool {
        guard let rms = HerEars.rms(buffer), buffer.format.sampleRate > 0 else { return false }
        let duration = Double(buffer.frameLength) / buffer.format.sampleRate
        let audible = rms > 0.0031623
        totals.withLock {
            $0.seconds += duration
            if audible { $0.audible += duration }
        }
        return audible
    }

    var milliseconds: [String: Int] {
        totals.withLock { ["total": Int($0.seconds * 1000), "audible": Int($0.audible * 1000)] }
    }
}

/// Only attached to a remote track from a LiveKit agent. The optional short clip starts with agent audio
/// after the local participant has spoken. The clip proves receipt, independently of the physical speaker.
private final class AgentReply: VoiceLevels, @unchecked Sendable {
    private struct Clip {
        var destination: URL?
        var armed = false
        var writer: HerEars.Kept?
        var seconds = 0.0
    }

    private let clip = OSAllocatedUnfairLock(initialState: Clip())

    init(destination: URL?) {
        super.init()
        clip.withLock { $0.destination = destination }
    }

    func arm() { clip.withLock { $0.armed = true } }
    func close() { clip.withLock { $0 = Clip() } }

    override func render(pcmBuffer: AVAudioPCMBuffer) {
        let audible = measure(pcmBuffer)
        clip.withLock { sample in
            guard let url = sample.destination, sample.armed, audible || sample.writer != nil,
                  pcmBuffer.format.sampleRate > 0, pcmBuffer.format.sampleRate <= 48_000,
                  pcmBuffer.format.channelCount <= 2 else { return }
            sample.seconds += Double(pcmBuffer.frameLength) / pcmBuffer.format.sampleRate
            guard sample.seconds <= (TestVoice.quiet ? 60 : 12) else {
                sample = Clip()
                return
            }
            if sample.writer == nil { sample.writer = HerEars.Kept(url) }
            sample.writer?.write(pcmBuffer)
        }
    }
}

/// Enabled only by the physical Debug test launch. Two calls at most. Look in the test app's
/// Library/Caches/VoiceProof. A new opted-in run replaces only these three private test files.
@MainActor
final class WirelessVoiceProof {
    private let folder = URL.cachesDirectory.appending(path: "VoiceProof", directoryHint: .isDirectory)
    private let file: FileHandle
    private var mic: VoiceLevels?
    private var agent: AgentReply?
    private weak var agentTrack: RemoteAudioTrack?
    private var sampling: Task<Void, Never>?
    private var attempt = 0

    init?() {
        guard ProcessInfo.processInfo.environment["VIV_VOICE_PROOF"] == "1", !PhoneTrial.cleaning else { return nil }
        do {
            let files = FileManager.default
            try files.createDirectory(at: folder, withIntermediateDirectories: true)
            for name in ["agent-1.caf", "agent-2.caf"] {
                let old = folder.appending(path: name)
                if files.fileExists(atPath: old.path) { try files.removeItem(at: old) }
            }
            let receipt = folder.appending(path: "receipt.jsonl")
            try Data().write(to: receipt, options: [.atomic, .completeFileProtectionUnlessOpen])
            file = try FileHandle(forWritingTo: receipt)
        } catch {
            print("Voice proof unavailable")
            return nil
        }
    }

    func begin(_ room: Room) {
        guard attempt < 2 else { return }
        attempt += 1
        let mic = VoiceLevels()
        self.mic = mic
        let keep = ProcessInfo.processInfo.environment["VIV_AGENT_CLIPS"] == "1"
        agent = AgentReply(destination: keep ? folder.appending(path: "agent-\(attempt).caf") : nil)
        AudioManager.shared.add(localAudioRenderer: mic)
        record("start", room)
        sampling = Task { [weak self] in
            for _ in 0 ..< 150 {
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
                self?.record("sample", room)
            }
            // Stop periodic samples only. End and deactivation still need a receipt.
            self?.record("limit", room)
        }
    }

    func subscribe(_ track: RemoteAudioTrack) {
        if let agent {
            agentTrack = track
            track.add(audioRenderer: agent)
        }
    }

    func heardCaller() { agent?.arm() }

    // The SDK may return only the first candidate. Classify it only if it belongs to
    // the selected pair. Keep neither addresses nor candidate identifiers.
    private func mediaRoute(_ stats: TrackStatistics?) -> String {
        guard let stats, let selected = stats.transportStats?.selectedCandidatePairId,
              let pair = stats.iceCandidatePair.first(where: { $0.id == selected }),
              let peer = stats.remoteIceCandidate, peer.id == pair.remoteCandidateId,
              let address = peer.address, let ip = IPv4Address(address) else { return "unknown" }
        let bytes = Array(ip.rawValue)
        if ip == .loopback { return "loopback-ipv4" }
        if bytes[0] == 100 && (64...127).contains(bytes[1]) { return "shared-ipv4" }
        if bytes[0] == 10 || (bytes[0] == 172 && (16...31).contains(bytes[1])) ||
            (bytes[0] == 192 && bytes[1] == 168) { return "private-ipv4" }
        return "other"
    }

    func record(_ event: String, _ room: Room) {
        guard mic != nil || (event == "deactivate" && attempt > 0) else { return }
        let session = AVAudioSession.sharedInstance()
        let route = session.currentRoute
        let local = room.localParticipant
        var row: [String: Any] = [
            "time": Date.now.timeIntervalSince1970, "call": attempt, "event": event,
            "background": UIApplication.shared.applicationState == .background,
            "engine": AudioManager.shared.isEngineRunning, "volume": session.outputVolume,
            "manual": AudioManager.shared.isManualRenderingMode,
            "gain": AudioManager.shared.mixer.outputVolume, "inputGain": AudioManager.shared.mixer.micVolume,
            "input": route.inputs.map { $0.portType.rawValue }, "output": route.outputs.map { $0.portType.rawValue },
            "connected": room.connectionState == .connected, "micEnabled": local.isMicrophoneEnabled(),
            "micPublished": local.audioTracks.contains { $0.source == .microphone },
        ]
        row["room"] = room.name
        row["leg"] = local.identity?.stringValue
        row["page"] = local.attributes["viv.leg_of"]
        row["micMs"] = mic?.milliseconds
        row["agentMs"] = agent?.milliseconds
        let up = local.audioTracks.first { $0.source == .microphone }?.track?.statistics
        let down = agentTrack?.statistics
        row["micRoute"] = mediaRoute(up)
        row["agentRoute"] = mediaRoute(down)
        row["micPackets"] = up?.outboundRtpStream.first?.packetsSent
        row["agentPackets"] = down?.inboundRtpStream.first?.packetsReceived
        do {
            var line = try JSONSerialization.data(withJSONObject: row)
            line.append(10)
            try file.write(contentsOf: line)
        } catch {
            print("Voice proof incomplete")
        }
    }

    func finish(_ room: Room, event: String = "end") {
        guard let mic else { return }
        sampling?.cancel()
        sampling = nil
        AudioManager.shared.remove(localAudioRenderer: mic)
        agent?.close()
        record(event, room)
        self.mic = nil
        agentTrack = nil
        agent = nil
    }
}
#endif

/// Debug simulator calls use a synthetic voice in place of a microphone and keep the returned
/// sound kept in a file in place of a speaker. LiveKit's no-device mode, so the Mac's own microphone and speakers are
/// never opened. Set by the test's launch: VIV_TEST_VOICE (a sound file to say once she has greeted) and VIV_TEST_HEARD
/// (where her sound is kept); VIV_TEST_SCAN stands in for the camera. A separate opt-in physical trial
/// can mix a test question into a real published track. Its engine still requires microphone permission.
enum TestVoice {
    #if DEBUG && targetEnvironment(simulator)
    static let said: URL? = ProcessInfo.processInfo.environment["VIV_TEST_VOICE"].map(URL.init(fileURLWithPath:))
    static let heard: URL? = ProcessInfo.processInfo.environment["VIV_TEST_HEARD"].map(URL.init(fileURLWithPath:))
    /// The Simulator has no camera. Supply the QR payload to the pairing screen as a scan result.
    static let scanned: String? = ProcessInfo.processInfo.environment["VIV_TEST_SCAN"]
    /// The address typed in place of a scan: only for a test that asks for it (VIV_TEST_TYPED), never on a screen
    /// a person sees.
    static let typed = ProcessInfo.processInfo.environment["VIV_TEST_TYPED"] != nil
    /// A picture in place of the camera (VIV_TEST_BACKDROP), so the field and the words can be seen over a real scene;
    /// with VIV_TEST_SCAN as well, the code is found in it after a moment, as a scan would find it.
    static let backdrop: String? = ProcessInfo.processInfo.environment["VIV_TEST_BACKDROP"]
    /// One message shown as the app shows it, with nothing reached (VIV_TEST_SHOW: local-network-off, trust-first,
    /// trust-new, scan-again), for a look at each on the Simulator.
    static let show: String? = ProcessInfo.processInfo.environment["VIV_TEST_SHOW"]
    #else
    #if DEBUG
    static let said: URL? = PhoneTrial.speech
    #else
    static let said: URL? = nil
    #endif
    static let heard: URL? = nil
    static let scanned: String? = nil
    static let typed = false
    static let backdrop: String? = nil
    static let show: String? = nil
    #endif

    // A missing test recording must never turn a silent trial into a live call.
    #if DEBUG && !targetEnvironment(simulator)
    static let quiet = ProcessInfo.processInfo.environment["VIV_TEST_VOICE"] == "1"
    #elseif DEBUG && targetEnvironment(simulator)
    static let quiet = said != nil
    #else
    static let quiet = false
    #endif
    static var on: Bool { said != nil }

    /// The voice, said once through the call's microphone track: handed over in pieces of a tenth of a second (LiveKit
    /// converts at most about a fifth of a second per piece), queued in order, so it plays at its own pace.
    static func say() {
        guard let said, let file = try? AVAudioFile(forReading: said) else { return }
        let piece = AVAudioFrameCount(file.processingFormat.sampleRate / 10)
        while file.framePosition < file.length {
            guard let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: piece),
                  (try? file.read(into: buffer, frameCount: piece)) != nil, buffer.frameLength > 0 else { return }
            AudioManager.shared.mixer.capture(appAudio: buffer)
        }
    }
}
