"""Build an isolated SwiftPM cache with LiveKit receiver and companion adapters.

Use Xcode's resolved, pinned packages as input. Never edit a shared checkout.
"""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess

EXTRA = """
internal import LiveKitWebRTC
import Foundation
// Observe a replacement receiver between ordinary one-second reports. Do not
// publish these observations to delegates or reset the SDK's timer/history.
extension RemoteAudioTrack {
    @nonobjc public func inboundSnapshot() async -> TrackStatistics? {
        let (transport, receiver) = _state.read { ($0.transport, $0.rtpReceiver) }
        guard let transport, let receiver else { return nil }
        let report = await transport.statistics(for: receiver)
        return TrackStatistics(from: Array(report.statistics.values), prevStatistics: nil)
    }
}

// Whether the first packet of this microphone's own sound has gone out.
extension LocalAudioTrack {
    @nonobjc public func soundFlows() async -> Bool {
        let (transport, sender) = _state.read { ($0.transport, $0.rtpSender) }
        guard let transport, let sender else { return false }
        let report = await transport.statistics(for: sender)
        return TrackStatistics(from: Array(report.statistics.values), prevStatistics: nil)
            .outboundRtpStream.contains { ($0.packetsSent ?? 0) > 0 }
    }
}

// Request the SDK's own full rejoin only when a quick rejoin left
// a connected room with a demonstrably stalled subscriber.
extension Room {
    @nonobjc public func reconnectStalledTransport() async throws {
        try await startReconnect(reason: .transport, nextReconnectMode: .full)
    }
}
"""

COMPANION = r"""
import LiveKitNanopb

// The app owns a per-call TCP listener. Only the authenticated server's
// loopback candidate can reach it. Keep ordinary rooms on stock WebRTC.
struct CompanionMediaRoute: Sendable {
    let remote: UInt16
    let local: UInt16

    func candidate(_ raw: String) -> String? {
        let fields = raw.split(separator: " ")
        guard remote != 0, local != 0, raw.utf8.allSatisfy({ (32...126).contains($0) }),
              fields.count >= 10, fields.count.isMultiple(of: 2),
              fields[0].hasPrefix("candidate:"), fields[2].lowercased() == "tcp",
              fields[4] == "127.0.0.1", fields[5] == String(remote), fields[6] == "typ" else {
            return nil
        }
        let types = stride(from: 8, to: fields.count, by: 2).filter { fields[$0].lowercased() == "tcptype" }
        guard types.count == 1, fields[types[0] + 1].lowercased() == "passive" else { return nil }
        var result = raw
        result.replaceSubrange(fields[5].startIndex..<fields[5].endIndex, with: String(local))
        return result
    }

    func filter(_ sdp: String, incoming: Bool) -> String {
        var result = ""
        // Swift treats CRLF as one Character. Preserve line endings and any
        // trailing blank lines, including SDP without a final newline.
        for line in sdp.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline) {
            let end = line.endIndex == sdp.endIndex ? sdp.endIndex : sdp.index(after: line.endIndex)
            if line.hasPrefix("a=candidate:") {
                guard incoming, let mapped = candidate(String(line.dropFirst(2))) else { continue }
                result += "a=" + mapped
                result += sdp[line.endIndex..<end]
            } else if !line.hasPrefix("a=remote-candidates:") {
                result += sdp[line.startIndex..<end]
            }
        }
        return result
    }
}

extension SignalClient {
    nonisolated func companionSDP(_ description: Livekit_SessionDescription,
                                  incoming: Bool = false) -> Livekit_SessionDescription {
        guard let route = companionMedia.read({ $0 }) else { return description }
        let filtered = route.filter(description.sdp, incoming: incoming)
        return description.modifying { $0.sdp = filtered }
    }

    nonisolated func companionCandidate(_ candidate: IceCandidate) -> IceCandidate? {
        guard let route = companionMedia.read({ $0 }) else { return candidate }
        guard let sdp = route.candidate(candidate.sdp) else { return nil }
        return IceCandidate(sdp: sdp, sdpMLineIndex: candidate.sdpMLineIndex, sdpMid: candidate.sdpMid)
    }
}

extension Room {
    /// Set before connect, including nil for a later ordinary call on this room.
    @nonobjc public func setCompanionMediaPort(_ port: UInt16?, local: UInt16? = nil) {
        signalClient.companionMedia.mutate { route in
            route = port.map { CompanionMediaRoute(remote: $0, local: local ?? $0) }
        }
    }
}
"""


def route_signal(source: str) -> str:
    """Filter at the room's own signaling boundary, including JOIN and resume."""
    changes = [
        ('actor SignalClient: Loggable {', '''actor SignalClient: Loggable {
    nonisolated let companionMedia = StateSync<CompanionMediaRoute?>(nil)''', 1),
        ('publisherOffer: publisherOffer)', 'publisherOffer: publisherOffer.map { companionSDP($0) })', 1),
        ('sd.toRTCType()', 'companionSDP(sd, incoming: true).toRTCType()', 2),
        ('let iceCandidate = rtcCandidate.toLKType()',
         'guard let iceCandidate = companionCandidate(rtcCandidate.toLKType()) else { return }', 1),
        ('func sendCandidate(candidate: IceCandidate, target: Livekit_SignalTarget) async throws {',
         '''func sendCandidate(candidate: IceCandidate, target: Livekit_SignalTarget) async throws {
        guard companionMedia.read({ $0 == nil }) else { return }''', 1),
    ]
    for kind in ('offer', 'answer'):
        value = f'{kind}.toPBType(offerId: offerId)'
        changes.append((value, f'companionSDP({value})', 1))
        changes.append((f'$0.{kind} = {kind}\n', f'$0.{kind} = companionSDP({kind})\n', 1))
    for old, new, expected in changes:
        if source.count(old) != expected:
            raise SystemExit('Review the pinned LiveKit signaling paths before adapting them')
        source = source.replace(old, new)
    return source



# No interface selection leaks to another room. In this SDK, every connection
# is created synchronously through this one helper on the serial RTC actor.
TRANSPORT_CALL = "guard let pc = RTC.createPeerConnection(config, constraints: .defaultPCConstraints) else {"
SCOPED_CALL = """let bridged = (delegate as? Room)?.signalClient.companionMedia.read { $0 != nil } ?? false
        guard let pc = RTC.createPeerConnection(config, constraints: .defaultPCConstraints, bridged: bridged) else {"""
CREATE = """constraints: LKRTCMediaConstraints) -> LKRTCPeerConnection?
    {
        peerConnectionFactory.peerConnection(with: configuration,"""
LOCAL_CREATE = """constraints: LKRTCMediaConstraints, bridged: Bool) -> LKRTCPeerConnection?
    {
        // The authenticated local bridge owns Wi-Fi and cellular. A loopback
        // destination alone still allows ICE to bind its source to Wi-Fi.
        // WebRTC snapshots the mask when constructing the port allocator.
        if bridged {
            let local = LKRTCPeerConnectionFactoryOptions()
            local.ignoreLoopbackNetworkAdapter = false
            local.ignoreWiFiNetworkAdapter = true
            local.ignoreCellularNetworkAdapter = true
            local.ignoreVPNNetworkAdapter = true
            local.ignoreEthernetNetworkAdapter = true
            peerConnectionFactory.setOptions(local)
        }
        defer {
            if bridged {
                // Restore the native default mask, including on creation failure.
                let ordinary = LKRTCPeerConnectionFactoryOptions()
                ordinary.ignoreLoopbackNetworkAdapter = true
                peerConnectionFactory.setOptions(ordinary)
            }
        }
        return peerConnectionFactory.peerConnection(with: configuration,"""


# What was said before the call opened is sent once, with the microphone's first publishing. A full rejoin publishes the
# same track again with its first options; still marked as holding such words, her side waits 3 seconds for them, deaf.
REPUBLISH = "try await _publish(track: mediaTrack, options: mediaTrack.publishOptions)"
REPUBLISH_PLAIN = """let first = mediaTrack.publishOptions
                try await _publish(track: mediaTrack, options: (first as? AudioPublishOptions)?.withPreconnect(false) ?? first)"""


def republish(source: str) -> str:
    if source.count(REPUBLISH) != 1:
        raise SystemExit('Review how the pinned LiveKit publishes again after a full rejoin before adapting it')
    return source.replace(REPUBLISH, REPUBLISH_PLAIN)


def starting_mute(source: str) -> str:
    # A track muted before publication has no later change to announce.
    flag = 'populator.disableDtx = !audioPublishOptions.dtx'
    if source.count(flag) != 1 or 'populator.muted =' in source:
        raise SystemExit('Review how the pinned LiveKit announces a muted audio track before adapting it')
    return source.replace(flag, 'populator.muted = track.isMuted\n                    ' + flag)


def route_transport(transport: str, rtc: str) -> tuple[str, str]:
    if (transport.count(TRANSPORT_CALL) != 1 or rtc.count(CREATE) != 1
            or rtc.count('@RTC extension RTC {') != 1 or rtc.count('.peerConnection(with:') != 1):
        raise SystemExit('Review the pinned LiveKit connection factory before adapting it')
    return transport.replace(TRANSPORT_CALL, SCOPED_CALL), rtc.replace(CREATE, LOCAL_CREATE)


def prepare(source: Path, target: Path):
    if target.exists() or source in target.parents:
        raise SystemExit("Supply a new, separate build directory")
    lock = Path(__file__).resolve().parents[1] / 'Light.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved'
    pinned = next(p['state']['revision'] for p in json.loads(lock.read_text())['pins'] if p['identity'] == 'client-sdk-swift')
    checkout = source / 'checkouts/client-sdk-swift'
    file = Path('Sources/LiveKit/Track/Track.swift')
    signal = Path('Sources/LiveKit/Core/SignalClient.swift')
    old = (checkout / file).read_bytes()
    original = (checkout / signal).read_bytes()
    transport = signal.with_name('Transport.swift')
    rtc = signal.with_name('RTC.swift')
    speaker = Path('Sources/LiveKit/Participant/LocalParticipant.swift')
    initial = (checkout / transport).read_bytes()
    factory = (checkout / rtc).read_bytes()
    local = (checkout / speaker).read_bytes()
    if (subprocess.check_output(['git', '-C', checkout, 'rev-parse', 'HEAD']).decode().strip() != pinned
            or hashlib.sha256(initial).hexdigest() != 'cdc8a486e149f47cc7686486ed7bc7f508ac8ac26c922ae9ada3ab1ca2fd4ccf'
            or hashlib.sha256(factory).hexdigest() != '5e3f4172d5a14ee79496f08628faa779292ed995d082271e5f7b16d4858b91b0'
            or hashlib.sha256(local).hexdigest() != 'd7f38bc6c0b1355a457855106be94ebc718d0c0de4daa70f7294aef921972d50'
            or hashlib.sha256(old).hexdigest() != '3bb006fe223c779e85465a9114dc741a9e69a9ce10f57155b7697cc57ab5999e'
            or hashlib.sha256(original).hexdigest() != '84f91c43b46ae4a28de8cbb7a6d7502c0fd612a2684a2d71c7231092f26fe4be'
            or subprocess.check_output(['git', '-C', checkout, 'status', '--porcelain'])):
        raise SystemExit('Review the LiveKit pin before preparing the receiver adapter')
    patched = route_signal(original.decode())
    rejoined = starting_mute(republish(local.decode()))
    scoped, creation = route_transport(initial.decode(), factory.decode())
    subprocess.run(['cp', '-cR', source, target], check=True)
    copy = target / 'checkouts/client-sdk-swift'
    for item in (file, signal, transport, rtc, speaker):
        if not (copy / item).resolve().is_relative_to(target) or (copy / item).samefile(checkout / item):
            raise SystemExit('The build cache must be independent')
    with (copy / file.parent / 'ReceiverSnapshot.swift').open('x') as swift:
        swift.write(EXTRA)
    with (copy / signal.parent / 'CompanionMedia.swift').open('x') as swift:
        swift.write(COMPANION)
    for item, contents in ((signal, patched), (transport, scoped), (rtc, creation), (speaker, rejoined)):
        (copy / item).chmod(0o600)
        (copy / item).write_text(contents)

if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('resolved', type=Path)
    cli.add_argument('new_cache', type=Path)
    args = cli.parse_args()
    prepare(args.resolved.resolve(), args.new_cache.resolve())
