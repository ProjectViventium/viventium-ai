import AVFoundation
import AudioToolbox

/// The page encodes one file for the whole take. Only samples from this press
/// travel to it, in mono packets, never through a call or a speaker.
@MainActor
final class NoteInput {
    typealias Answer = @MainActor @Sendable (Any?, String?) -> Void
    private(set) var id: String?
    private var source: NoteSamples?
    private var interrupted: (id: String, tail: String)?
    private var firstPacket = false
    private var waiting: Answer?
    private var watchdog: Timer?
    private typealias Capture = (mic: NoteSamples, restore: @Sendable () -> Void)
    private var opening: Task<Capture?, Never>?
    // The next take or call inherits the session only after the previous take releases it.
    private(set) static var restoring: Task<Void, Never>?

    func start(_ key: String, available: @escaping @MainActor () -> Bool) async -> Bool {
        guard id == nil, AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else { return false }
        id = key
        let task = Task.detached(priority: .userInitiated) { [before = Self.restoring] () -> Capture? in
            await before?.value
            guard !Task.isCancelled else { return nil }
            let session = AVAudioSession.sharedInstance()
            let category = session.category, mode = session.mode, options = session.categoryOptions
            let restore: @Sendable () -> Void = {
                guard session.category == .playAndRecord, session.mode == .default else { return }
                try? session.setActive(false, options: .notifyOthersOnDeactivation)
                try? session.setCategory(category, mode: mode, options: options)
            }
            do {
                try session.setCategory(.playAndRecord, mode: .default, options: [.allowBluetoothHFP, .defaultToSpeaker])
                try session.setActive(true)
            } catch { restore(); return nil }
            let mic = NoteSamples()
            guard !Task.isCancelled, mic.prepare(), !Task.isCancelled, mic.start() else {
                mic.stop()
                restore()
                return nil
            }
            return (mic, restore)
        }
        opening = task
        let capture = await task.value
        guard !task.isCancelled, id == key else { return false }
        guard let mic = capture?.mic, available() else { stop(); return false }
        source = mic
        interrupted = nil
        firstPacket = true
        mic.notify = { [weak self, weak mic] in
            if self?.source === mic { self?.give() }
        }
        watchdog = Timer.scheduledTimer(withTimeInterval: 4, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated { _ = self?.stop(preserve: true) }
        }
        return true
    }

    func read(_ reply: @escaping Answer) {
        guard waiting == nil else { return reply(false, nil) }
        watchdog?.fireDate = Date().addingTimeInterval(4)
        waiting = reply
        give()
    }

    private func give() {
        guard let reply = waiting, let (bytes, first) = source?.take() else { return }
        waiting = nil
        if firstPacket, let first { reply([bytes.base64EncodedString(), first], nil) }
        else { reply(bytes.base64EncodedString(), nil) }
        firstPacket = false
    }

    func finish(_ key: String) -> Any {
        if key == id { return stop() }
        if interrupted?.id == key {
            let tail = interrupted?.tail ?? ""
            interrupted = nil
            return ["partial": tail]
        }
        return false
    }

    @discardableResult func stop(preserve: Bool = false) -> Any {
        watchdog?.invalidate()
        watchdog = nil
        let finished = source?.stop() == true
        let tail = source?.take(final: true)?.0.base64EncodedString() ?? ""
        if !preserve { interrupted = nil }
        else if let id { interrupted = (id, tail) }
        id = nil
        if let opening {
            opening.cancel()
            let started = source != nil
            Self.restoring = Task.detached(priority: .userInitiated) {
                guard let capture = await opening.value else { return }
                if !started { capture.mic.stop() }
                capture.restore()
            }
            self.opening = nil
        }
        source = nil
        waiting?(false, nil)
        waiting = nil
        if finished { return tail }
        return ["partial": tail]
    }
}

// Audio packets are appended on the input queue. A final read on the main
// thread drains that queue, even when its last notification is still pending.
final class NoteSamples: @unchecked Sendable {
    private let queue = DispatchQueue(label: "note.samples")
    private var bytes = Data(), first: Double?
    private var device: AudioQueueRef?
    private var running = false
    #if os(macOS)
    private var selected: String?
    var current: Bool { selected != nil && selected == AVCaptureDevice.default(for: .audio)?.uniqueID }
    #endif
    var notify: (@MainActor () -> Void)?

    func prepare() -> Bool {
        var shape = AudioStreamBasicDescription(mSampleRate: 24000, mFormatID: kAudioFormatLinearPCM,
            mFormatFlags: kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked,
            mBytesPerPacket: 2, mFramesPerPacket: 1, mBytesPerFrame: 2, mChannelsPerFrame: 1, mBitsPerChannel: 16, mReserved: 0)
        var created: AudioQueueRef?
        let status = AudioQueueNewInputWithDispatchQueue(&created, &shape, 0, queue) { [weak self] input, buffer, time, _, _ in
            let size = Int(buffer.pointee.mAudioDataByteSize)
            if let self, size > 0 {
                if self.bytes.isEmpty, time.pointee.mFlags.contains(.hostTimeValid) {
                    let at = AVAudioTime.seconds(forHostTime: time.pointee.mHostTime)
                    let age = AVAudioTime.seconds(forHostTime: mach_absolute_time()) - at
                    if age >= 0 && age < 5 { self.first = (Date().timeIntervalSince1970 - age) * 1000 }
                }
                self.bytes.append(buffer.pointee.mAudioData.assumingMemoryBound(to: UInt8.self), count: size)
                DispatchQueue.main.async { [weak self] in self?.notify?() }
            }
            AudioQueueEnqueueBuffer(input, buffer, 0, nil)
        }
        guard status == noErr, let input = created else { return false }
        device = input
        #if os(macOS)
        // Pin this take. Unplugging a headset must not silently open a room microphone.
        guard let uid = AVCaptureDevice.default(for: .audio)?.uniqueID else { stop(); return false }
        var choice: CFString = uid as CFString
        let pinned = withUnsafePointer(to: &choice) {
            AudioQueueSetProperty(input, kAudioQueueProperty_CurrentDevice, $0, UInt32(MemoryLayout<CFString>.size))
        }
        guard pinned == noErr else { stop(); return false }
        selected = uid
        #endif
        for _ in 0..<4 {
            var block: AudioQueueBufferRef?
            guard AudioQueueAllocateBuffer(input, 960, &block) == noErr, let block,
                  AudioQueueEnqueueBuffer(input, block, 0, nil) == noErr else { stop(); return false }
        }
        return true
    }
    func start() -> Bool {
        guard let device, !running, AudioQueueStart(device, nil) == noErr else { return false }
        running = true
        return true
    }
    func take(final: Bool = false) -> (Data, Double?)? {
        queue.sync {
            guard final || bytes.count >= 1920 else { return nil }
            defer { bytes = Data(); first = nil }
            return (bytes, first)
        }
    }
    @discardableResult func stop() -> Bool {
        notify = nil
        guard let device else { return false }
        let stopped = !running || AudioQueueStop(device, true) == noErr
        let disposed = AudioQueueDispose(device, true) == noErr
        self.device = nil
        running = false
        return stopped && disposed
    }
    deinit { if let device { AudioQueueDispose(device, true) } }
}
