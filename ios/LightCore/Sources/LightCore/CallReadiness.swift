import Foundation

/// The room and the system audio session can be ready in either order.
/// Only one publication may start for this call. End invalidates late callbacks.
public struct CallReadiness {
    public let id: UUID
    private var room = false
    private var audio = false
    private var publishing = false
    private var retried = false
    private var ended = false

    public init(_ id: UUID) { self.id = id }

    /// The caller must first classify a transport timeout. Never reopen a
    /// connected leg or start a second microphone after a late callback.
    public mutating func retryTimedOutJoin(_ call: UUID) -> Bool {
        guard call == id, !ended, !retried, !room, !publishing else { return false }
        retried = true
        return true
    }

    public mutating func roomConnected(_ call: UUID) {
        if id == call && !ended { room = true }
    }

    public mutating func audioActive(_ active: Bool, for call: UUID) {
        if id == call && !ended { audio = active }
    }

    public mutating func beginPublishing(_ call: UUID) -> Bool {
        guard id == call, room, audio, !publishing, !ended else { return false }
        publishing = true
        return true
    }

    public func connected(_ call: UUID, engineRunning: Bool, microphonePublished: Bool, muted: Bool = false) -> Bool {
        id == call && !ended && publishing && audio && engineRunning && microphonePublished == !muted
    }

    public func canReceive(_ call: UUID) -> Bool {
        id == call && room && publishing && audio && !ended
    }

    public enum Stage: String { case room, audio, microphone }
    public var waitingFor: Stage {
        if !room { return .room }
        if !audio { return .audio }
        return .microphone
    }

    public mutating func end() { ended = true }
}

/// Inbound RTP is a hint, never an audio receipt. A new track may not have
/// any statistics until after the greeting. Only a known stall can delay it.
public struct CallPlayout {
    /// A page request can finish after a full reconnect, track replacement or redial.
    public struct Route: Equatable {
        public let call: UUID
        public let leg: String
        public let sid: String
        public let generation: String

        public init(call: UUID, leg: String, sid: String, generation: String) {
            self.call = call
            self.leg = leg
            self.sid = sid
            self.generation = generation
        }
    }

    /// Consecutive WebRTC reports can distinguish fresh inbound media from
    /// buffered playback. A counter alone cannot distinguish an isolated burst.
    private struct Report {
        let stream: String
        let packets: UInt64
        let time: TimeInterval
        let lastPacketMS: Double?
        let received: UInt64?

        func follows(_ old: Report) -> Bool {
            guard stream == old.stream, packets > old.packets, old.packets > 0,
                  (0.65...1.6).contains(time - old.time) else { return false }
            if let lastPacketMS, let previous = old.lastPacketMS, previous > 0 {
                // WebRTC timestamps are in milliseconds. One coalesced burst
                // cannot prove the transport stayed up across both reports.
                return lastPacketMS - previous >= 500
            }
            guard let received, let before = old.received, received >= before else { return false }
            // Half a second of real samples on the 48 kHz Opus stream.
            return received - before >= 24_000
        }
    }
    private var report: Report?
    // Read only on a new receiver. Keep the SDK’s normal cadence independent
    // so missing or stale rapid samples cannot disrupt the fallback.
    private var probe: Report?
    private var latestFresh: Report?
    private var probingReplacement = false
    private var continuous: (route: Route, last: Report)?
    private var verifying = false
    private var count: UInt64?
    private var advanced: TimeInterval?
    private var sampled: TimeInterval?
    private var sampledStream: String?
    private var handoff: (time: TimeInterval, stream: String, packets: UInt64)?
    private var recoveringTrack = false
    private var flowingSince: TimeInterval?
    public var waitingForMedia: Bool { reconnecting || recoveringTrack }
    // A fresh, authorized caption remains useful even if track stats disappear.
    // Do not resurface a prior answer as the result of a new interruption.
    public private(set) var captionsCurrent = true
    // An older Mac may have no input acknowledgement. Its call still works.
    public private(set) var listening: Bool?
    public private(set) var mode: String?
    public mutating func invalidateInput() {
        listening = nil
        handoff = nil
    }

    private var version = 0
    private var replyIDs = Set<String>()
    private var lastReplyID: String?
    private var pendingRecovery = false
    private var snapshotRoute: Route?
    private var reconnecting = false
    public private(set) var snapshotPending = false
    public private(set) var recovering = false
    public private(set) var lines: [String] = []

    // LiveKit synchronizes these temporary words to the agent's audio. A
    // different route, a newer stream, or a saved reply ends this preview.
    private var resumedWords: String?
    private var preview: (route: Route, stream: String, text: String, visible: Bool)?

    public mutating func beginPreview(_ stream: String, on route: Route) {
        resumedWords = nil
        preview = (route, stream, "", false)
    }

    public mutating func appendPreview(_ chunk: String, stream: String, on current: Route?) -> Bool {
        guard !chunk.isEmpty, let active = preview, active.stream == stream, active.route == current else { return false }
        // This view is transient. Bound the work even during very long speech.
        preview?.text = String((active.text + chunk).suffix(1200))
        preview?.visible = !reconnecting
        return true
    }

    public struct Caption: Equatable {
        public let lines: [String]
        public let live: Bool
        public let id: String?
    }

    /// A saved answer can contain exactly the same words as the last partial.
    /// Change the phase and words together, including after a signaling restart.
    public func caption(on current: Route?) -> Caption {
        if let text = previewText(on: current) { return Caption(lines: [text], live: true, id: preview?.stream) }
        let saved = captions(on: current, soundOff: false)
        return Caption(lines: saved, live: false, id: saved.isEmpty ? nil : lastReplyID)
    }

    public func previewText(on current: Route?) -> String? {
        if let current, current == snapshotRoute, !reconnecting, let resumedWords { return resumedWords }
        guard let preview, preview.visible, preview.route == current else { return nil }
        return preview.text
    }

    public func isPreview(_ stream: String, on route: Route) -> Bool {
        !reconnecting && preview?.stream == stream && preview?.route == route && preview?.visible == true
    }

    public mutating func endPreview(_ stream: String) {
        if preview?.stream == stream { preview = nil }
    }

    public init() {}

    public func captions(on current: Route?, soundOff: Bool) -> [String] {
        // The speaker and the transcript are independent. Keep both on the current leg.
        guard let current, snapshotRoute == current,
              !waitingForMedia || captionsCurrent else { return [] }
        return lines
    }

    public mutating func sample(_ packets: UInt64?, now: TimeInterval, stream: String? = nil,
                                lastPacketMS: Double? = nil, received: UInt64? = nil) {
        guard let packets else {
            report = nil
            sampled = nil
            return
        }
        sampled = now
        sampledStream = stream
        let next = stream.map { Report(stream: $0, packets: packets, time: now,
                                       lastPacketMS: lastPacketMS, received: received) }
        let advancing = count.map { packets > $0 } ?? (packets > 0)
        // The first one-second update can contain packets from before the
        // switch. Require two advancing post-switch reports to disarm.
        if let handoff, let report, report.time >= handoff.time, advancing,
           let next, next.follows(report) {
            self.handoff = nil
        }
        if verifying, !reconnecting, advancing, let report, let next, next.follows(report),
           now - (advanced ?? now) <= 2.3 {
            recoveringTrack = false
            verifying = false
        }
        report = advancing ? next : nil
        if packets != count {
            if recoveringTrack {
                // Following a drop the first burst can stop again. Require
                // progress across several samples before releasing held audio.
                if count == nil || packets < (count ?? 0) || now - (advanced ?? now) > 2.3 {
                    flowingSince = packets > 0 ? now : nil
                } else if let flowingSince, now - flowingSince >= 2.7 {
                    recoveringTrack = false
                } else if flowingSince == nil {
                    flowingSince = now
                }
            }
            count = packets
            advanced = now
        } else if stalled(now: now) {
            // A real stall always needs the longer recovery window below.
            verifying = false
            if !recoveringTrack { captionsCurrent = false }
            flowingSince = nil
            recoveringTrack = true
            pendingRecovery = true
            recovering = true
        }
    }

    /// Only watch the live subscriber through a physical path change.
    /// Never infer a broken connection from silence, a missing report,
    /// an old sample or a different stream.
    public mutating func beginHandoff(now: TimeInterval) {
        // The first flat report can arrive before the path notification.
        guard !waitingForMedia, let count, count > 0, let sampled, let sampledStream,
              (0...1.8).contains(now - sampled) else { return }
        handoff = (now, sampledStream, count)
    }

    public mutating func takeHandoffStall(now: TimeInterval) -> Bool {
        guard let prior = handoff else { return false }
        guard sampled == now, sampledStream == prior.stream, let count, count >= prior.packets,
              (0...5).contains(now - prior.time), !reconnecting else {
            handoff = nil
            return false
        }
        guard now - prior.time >= 2.5, stalled(now: now) else { return false }
        handoff = nil
        return true
    }

    public func stalled(now: TimeInterval) -> Bool {
        guard let advanced, let sampled, now - sampled <= 1.8 else { return false }
        return now - advanced >= 2.5
    }

    /// Both the subscriber RPC and the signaling challenge use this check.
    /// A healthy initial call can start before statistics arrive. After a known
    /// outage, neither silence nor a single burst establishes recovery.
    public func canPlay(now: TimeInterval) -> Bool {
        !reconnecting && !recoveringTrack && !stalled(now: now)
    }

    public var needsReplacementProof: Bool {
        probingReplacement && verifying && !reconnecting && recoveringTrack
    }

    /// Evidence on the current replacement receiver only. Two actual packet
    /// arrivals must span a useful part of a second on both clocks. Opus
    /// discontinuous transmission can be as sparse as 5 packets per second.
    @discardableResult
    public mutating func confirmReplacement(_ packets: UInt64, stream: String, now: TimeInterval,
                                            lastPacketMS: Double, reportMS: Double) -> Bool {
        guard needsReplacementProof, !stream.isEmpty,
              packets > 0, lastPacketMS.isFinite, lastPacketMS > 0 else { probe = nil; return false }
        guard (0...250).contains(reportMS - lastPacketMS) else {
            // A cached report ages during Opus silence. It cannot establish
            // liveness or erase a previously valid sample of that exact packet.
            if let probe, let latestFresh, probe.stream == stream, latestFresh.stream == stream,
               latestFresh.packets == packets, latestFresh.lastPacketMS == lastPacketMS,
               reportMS.isFinite, reportMS > lastPacketMS, now >= latestFresh.time,
               now - probe.time <= 0.6 { return false }
            probe = nil
            return false
        }
        let next = Report(stream: stream, packets: packets, time: now, lastPacketMS: lastPacketMS, received: nil)
        let previous = latestFresh
        latestFresh = next
        guard let first = probe, first.stream == stream, let initial = first.lastPacketMS,
              let previous, previous.stream == stream, let last = previous.lastPacketMS,
              packets >= previous.packets, lastPacketMS >= last, now >= previous.time,
              now - first.time <= 0.6 else {
            probe = next
            return false
        }
        let elapsed = now - first.time
        guard packets > first.packets, elapsed >= 0.15, lastPacketMS - initial >= 140,
              lastPacketMS - initial <= elapsed * 1000 + 180 else { return false }
        // Update the baseline. The next regular sample still detects stalls.
        verifying = false
        probingReplacement = false
        probe = nil
        recoveringTrack = false
        sampled = now
        sampledStream = stream
        advanced = now
        count = packets
        report = next
        return true
    }

    public mutating func restartTrack() {
        probingReplacement = true
        probe = nil
        continuous = nil
        verifying = true
        preview = nil
        resetSnapshot()
    }

    private mutating func resetSnapshot() {
        resumedWords = nil
        snapshotRoute = nil
        snapshotPending = true
        captionsCurrent = false
        pendingRecovery = true
        resetMedia()
    }

    /// Signaling can deliver a one-use caption before LiveKit completes the reconnect.
    /// A stall may have already marked the start of this interruption.
    public mutating func beginReconnect(on current: Route? = nil) {
        handoff = nil
        probingReplacement = false
        probe = nil
        continuous = nil
        if !reconnecting, !recoveringTrack, let current, let report {
            continuous = (current, report)
        }
        // A signaling reconnect may leave the audio track and its ordered
        // transcript intact. Hide the partial until this stream delivers a
        // fresh chunk after recovery. Track replacement always discards it.
        resumedWords = nil
        reconnecting = true
        preview?.visible = false
        if !recoveringTrack || !captionsCurrent { resetSnapshot() }
    }

    public mutating func finishReconnect(on current: Route?, quick: Bool = false) {
        defer {
            reconnecting = false
            // Only a signaling restart may reuse the prior report. A new
            // participant, call, track or full rejoin needs fresh evidence.
            if quick, let continuous, current == continuous.route {
                report = continuous.last
                verifying = true
                // Let the normal continuity report or two fresh readings
                // prove this exact receiver, whichever arrives first.
                probingReplacement = true
            }
            continuous = nil
        }
        guard reconnecting, let current else { return restartTrack() }
        if preview?.route != current { preview = nil }
        guard current == snapshotRoute else { return resetSnapshot() }
        resetMedia()
    }

    private mutating func resetMedia() {
        probe = nil
        invalidateInput()
        recoveringTrack = true
        flowingSince = nil
        sampled = nil
        report = nil
        count = nil
        advanced = nil
        recovering = true
    }

    public mutating func apply(_ data: String, from route: Route, current: Route?) -> Bool {
        guard route == current, apply(data, generation: route.generation, requireNew: true) else { return false }
        snapshotRoute = route
        snapshotPending = false
        return true
    }

    /// Current-call snapshots replace older ones, including when a message
    /// has been forgotten. Ignore late duplicates and superseded snapshots.
    mutating func apply(_ data: String, generation: String, requireNew: Bool = false) -> Bool {
        struct Reply: Decodable { let id: String; let text: String }
        struct Snapshot: Decodable {
            let generation: String
            let version: Int
            let replies: [Reply]
            let preview: String?
            let delayed: Bool
            let listening: Bool?
            let mode: String?
        }
        guard let snapshot = try? JSONDecoder().decode(Snapshot.self, from: Data(data.utf8)),
              snapshot.generation == generation, snapshot.replies.count <= 4 else { return false }
        guard snapshot.version > version else { return !requireNew }
        version = snapshot.version
        resumedWords = snapshot.preview.flatMap { $0.isEmpty ? nil : String($0.suffix(1200)) }
        listening = snapshot.listening
        if let value = snapshot.mode, ["talk", "wing", "listen"].contains(value) { mode = value }
        var seen = Set<String>()
        lastReplyID = nil
        lines = snapshot.replies.compactMap { row in
            guard !row.id.isEmpty, !row.text.isEmpty, seen.insert(row.id).inserted else { return nil }
            lastReplyID = row.id
            return row.text
        }
        // Repeated words may be a new reply. A retry or deletion alone is not.
        let newReply = !seen.isSubset(of: replyIDs)
        replyIDs = seen
        if newReply {
            resumedWords = nil
            preview = nil
            captionsCurrent = true
            recovering = waitingForMedia || pendingRecovery || snapshot.delayed
            pendingRecovery = false
        } else if snapshot.delayed {
            recovering = true
        }
        return true
    }
}
