import AVFoundation
import LiveKit
import os

/// How loud her voice is right now, from the sound that reaches this phone (her track's own buffers), for the call
/// screen's bars: the same thing the page shows while she talks. Read by the screen at its own frame rate, never pushed.
final class HerEars: NSObject, AudioRenderer, @unchecked Sendable {
    private let lock = OSAllocatedUnfairLock(initialState: Float(0))
    private let kept: Kept?
    // Per reply. Count elapsed PCM from the first voiced buffer, including
    // pauses between words. No samples or levels leave the renderer.
    // Keep a sample clock, but acknowledge only the most recent voiced
    // sample. WebRTC may render silence during a transport outage.
    private let playout = OSAllocatedUnfairLock(initialState: (elapsed: 0.0, voiced: 0.0))
    func beginPlayout() { playout.withLock { $0 = (0, 0) } }
    func trimTrailingSilence() { playout.withLock { $0.elapsed = $0.voiced } }
    var playoutMS: Int { playout.withLock { Int($0.voiced * 1000) } }

    /// `keep`: a file this call's sound of hers is written to (the Simulator's test run only: TestVoice).
    init(keep: URL? = nil) {
        kept = keep.map(Kept.init)
    }

    /// 0 (silent) to 1 (loud), eased so the bars move like a voice and not like a meter.
    var level: Float { lock.withLock { $0 } }


    func render(pcmBuffer: AVAudioPCMBuffer) {
        kept?.write(pcmBuffer)
        guard let rms = Self.rms(pcmBuffer) else { return }
        if pcmBuffer.format.sampleRate > 0 {
            let duration = Double(pcmBuffer.frameLength) / pcmBuffer.format.sampleRate
            playout.withLock { clock in
                if clock.elapsed > 0 || rms > 0.0031623 { clock.elapsed += duration }
                if rms > 0.0031623 { clock.voiced = clock.elapsed }
            }
        }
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
    }

    /// Her sound written as it arrives, so a test can hear afterwards what this phone received.
    fileprivate final class Kept: @unchecked Sendable {
        private let lock = NSLock()
        private let url: URL
        private var file: AVAudioFile?

        init(_ url: URL) { self.url = url }


        func write(_ buffer: AVAudioPCMBuffer) {
            lock.lock()
            defer { lock.unlock() }
            if file == nil {
                try? FileManager.default.removeItem(at: url)
                file = try? AVAudioFile(forWriting: url, settings: buffer.format.settings,
                                        commonFormat: buffer.format.commonFormat, interleaved: buffer.format.isInterleaved)
            }
            try? file?.write(from: buffer)
        }
    }
}


/// Always off in the app a person uses.
enum TestVoice {
    static let said: URL? = nil
    static let heard: URL? = nil
    static let scanned: String? = nil
    static let typed = false
    static let pageHeld: Double? = nil
    static let backdrop: String? = nil
    static let show: String? = nil
    static let page: String? = nil

    // A missing test recording must never turn a silent trial into a live call.
    static let quiet = false
    static var on: Bool { said != nil }

    /// The voice, said once through the call's microphone track: handed over in pieces of a tenth of a second (LiveKit
    /// converts at most about a fifth of a second per piece), queued in order, so it plays at its own pace.
    static func say() {
    }
}
