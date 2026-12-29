"""Offline checks. Run with python3 -B ios/tools/test_recovery_stats.py [resolved adapted]."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import recovery_stats as adapter


# Compile the actual adapter against small data-only types. Do not start
# LiveKit, a microphone, an ICE connection, or a signaling server.
TYPES = """
import Foundation
struct IceCandidate {
    let sdp: String
    let sdpMLineIndex: Int32
    let sdpMid: String?
}
struct Livekit_SessionDescription {
    var sdp: String
    let id: UInt32
    func modifying(_ block: (inout Self) -> Void) -> Self {
        var copy = self
        block(&copy)
        return copy
    }
}
final class StateSync<Value>: @unchecked Sendable {
    var value: Value
    init(_ initial: Value) { value = initial }
    func read<T>(_ block: (Value) -> T) -> T { block(value) }
    func mutate(_ block: (inout Value) -> Void) { block(&value) }
}
actor SignalClient {
    nonisolated let companionMedia = StateSync<CompanionMediaRoute?>(nil)
}
final class Room: NSObject {
    let signalClient = SignalClient()
}
"""

CHECKS = r"""
let room = Room(), other = Room()
let signal = room.signalClient
let source = "candidate:12 1 TCP 12345 127.0.0.1 7881 typ host generation 0 tcptype passive ufrag x"
let mapped = source.replacingOccurrences(of: " 7881 ", with: " 50123 ")
let rejected = [
    (" TCP ", " udp "), ("127.0.0.1", "192.0.2.5"), ("127.0.0.1", "::1"),
    ("127.0.0.1", "127.0.0.2"), (" 7881 ", " 50123 "), (" 7881 ", " 7882 "),
    (" 7881 ", " 07881 "), ("passive", "active"), ("passive", "so"),
    ("tcptype passive ", ""), ("tcptype passive", "tcptype active tcptype passive"),
    ("ufrag x", "ufrag x\ncandidate:2"), ("ufrag x", "ufrag x\0"),
].map { source.replacingOccurrences(of: $0.0, with: $0.1) } + ["candidate:short", ""]
func trickle(_ value: String) -> IceCandidate {
    IceCandidate(sdp: value, sdpMLineIndex: 2, sdpMid: "audio")
}
let lines = "v=0\r\na=ice-ufrag:abc\nm=audio 9 RTP/AVP 0\r\n"
let end = "a=end-of-candidates\r\n\r\na=sendrecv"
let input = lines + "a=" + source + "\n" +
    rejected.prefix(11).map { "a=\($0)\r\n" }.joined() + "a=remote-candidates:1 192.0.2.5 80\r\n" + end
let description = Livekit_SessionDescription(sdp: input, id: 91)

room.setCompanionMediaPort(7881, local: 50123)
for bad in rejected { precondition(signal.companionCandidate(trickle(bad)) == nil) }
let good = signal.companionCandidate(trickle(source))
precondition(good?.sdp == mapped && good?.sdpMLineIndex == 2 && good?.sdpMid == "audio")
let incoming = signal.companionSDP(description, incoming: true)
precondition(incoming.id == 91 && incoming.sdp == lines + "a=" + mapped + "\n" + end)
precondition(signal.companionSDP(description).sdp == lines + end)
precondition(other.signalClient.companionSDP(description).sdp == input)
precondition(other.signalClient.companionCandidate(trickle(rejected[0]))?.sdp == rejected[0])
room.setCompanionMediaPort(7881)
precondition(signal.companionCandidate(trickle(source))?.sdp == source)
room.setCompanionMediaPort(7881, local: 0)
precondition(signal.companionCandidate(trickle(source)) == nil)
room.setCompanionMediaPort(nil, local: 50123)
precondition(signal.companionSDP(description).sdp == input)
precondition(signal.companionSDP(description, incoming: true).sdp == input)
precondition(signal.companionCandidate(trickle(rejected[0]))?.sdp == rejected[0])
"""


class Adapter(unittest.TestCase):
    def test_scoped_candidates(self):
        swift = TYPES + adapter.COMPANION.replace("import LiveKitNanopb", "") + CHECKS
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["xcrun", "swift", "-swift-version", "6", "-module-cache-path", tmp, "-"],
                           input=swift, text=True, check=True, cwd=tmp)

    def test_bridge_mask_is_scoped_to_synchronous_creation(self):
        # Run the adapter's actual factory body, including the nil return path.
        swift = """
struct LKRTCMediaConstraints {}
struct LKRTCPeerConnection {}
class LKRTCPeerConnectionFactoryOptions {
    var ignoreLoopbackNetworkAdapter = false
    var ignoreWiFiNetworkAdapter = false
    var ignoreCellularNetworkAdapter = false
    var ignoreVPNNetworkAdapter = false
    var ignoreEthernetNetworkAdapter = false
    var mask: [Bool] {
        [ignoreLoopbackNetworkAdapter, ignoreWiFiNetworkAdapter, ignoreCellularNetworkAdapter,
         ignoreVPNNetworkAdapter, ignoreEthernetNetworkAdapter]
    }
}
final class Factory {
    var current = LKRTCPeerConnectionFactoryOptions()
    init() {
        // WebRTC ignores loopback initially. Fresh ObjC option flags start at zero.
        current.ignoreLoopbackNetworkAdapter = true
    }
    var seen = [[Bool]]()
    var changes = 0
    func setOptions(_ options: LKRTCPeerConnectionFactoryOptions) {
        current = options
        changes += 1
    }
    func peerConnection(with success: Bool, constraints: LKRTCMediaConstraints) -> LKRTCPeerConnection? {
        seen.append(current.mask)
        return success ? .init() : nil
    }
}
struct RTC {
    let peerConnectionFactory = Factory()
    func create(_ configuration: Bool, """ + adapter.LOCAL_CREATE + """
            constraints: constraints)
    }
}
let rtc = RTC()
let normal = [true, false, false, false, false]
let local = [false, true, true, true, true]
for (bridge, success) in [(false, true), (true, true), (false, true), (true, false), (false, true)] {
    let pc = rtc.create(success, constraints: .init(), bridged: bridge)
    precondition((pc != nil) == success)
    precondition(rtc.peerConnectionFactory.seen.last == (bridge ? local : normal))
    precondition(rtc.peerConnectionFactory.current.mask == normal)
}
precondition(rtc.peerConnectionFactory.changes == 4)
"""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["xcrun", "swift", "-swift-version", "6", "-module-cache-path", tmp, "-"],
                           input=swift, text=True, check=True, cwd=tmp)

    def test_unreviewed_factory_is_rejected(self):
        with self.assertRaises(SystemExit):
            adapter.route_transport(adapter.TRANSPORT_CALL, adapter.CREATE)
        with self.assertRaises(SystemExit):
            adapter.route_transport("changed", adapter.CREATE)

    def test_unknown_sdk_is_rejected(self):
        with self.assertRaises(SystemExit):
            adapter.route_signal("actor SignalClient: Loggable {}")
        with self.assertRaises(SystemExit):
            adapter.republish("func republishAllTracks() {}")

    def test_first_announcement_uses_the_microphone_state(self):
        flag = 'populator.disableDtx = !audioPublishOptions.dtx'
        adapted = adapter.starting_mute(flag)
        self.assertEqual(adapted.split(), ['populator.muted', '=', 'track.isMuted', *flag.split()])
        for changed in ('', flag + flag, adapted):
            with self.assertRaises(SystemExit):
                adapter.starting_mute(changed)

    def test_a_track_published_again_no_longer_says_words_come_first(self):
        # Run the adapter's own lines on small types: only a microphone's options change.
        swift = """
protocol TrackPublishOptions {}
final class AudioPublishOptions: TrackPublishOptions {
    let dtx: Bool, preConnect: Bool
    init(dtx: Bool, preConnect: Bool) { self.dtx = dtx; self.preConnect = preConnect }
    func withPreconnect(_ on: Bool) -> AudioPublishOptions { .init(dtx: dtx, preConnect: on) }
}
struct VideoPublishOptions: TrackPublishOptions { let name = "screen" }
struct Track { let publishOptions: TrackPublishOptions? }
var sent = [TrackPublishOptions?]()
@MainActor func _publish(track: Track, options: TrackPublishOptions?) async throws { sent.append(options) }
for mediaTrack in [Track(publishOptions: AudioPublishOptions(dtx: false, preConnect: true)),
                   Track(publishOptions: VideoPublishOptions()), Track(publishOptions: nil)] {
    """ + adapter.REPUBLISH_PLAIN + """
}
let voice = sent[0] as? AudioPublishOptions
precondition(sent.count == 3 && voice?.preConnect == false && voice?.dtx == false)
precondition(sent[1] is VideoPublishOptions && sent[2] == nil)
"""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["xcrun", "swift", "-swift-version", "6", "-module-cache-path", tmp, "-"],
                           input=swift, text=True, check=True, cwd=tmp)


def check_copy(resolved, adapted):
    folder = Path("checkouts/client-sdk-swift/Sources/LiveKit")
    old, new = Path(resolved) / folder, Path(adapted) / folder
    signal = Path("Core/SignalClient.swift")
    transport, rtc = Path("Core/Transport.swift"), Path("Core/RTC.swift")
    modified = adapter.route_transport((old / transport).read_text(), (old / rtc).read_text())
    for name, content in zip((transport, rtc), modified):
        assert not (new / name).samefile(old / name)
        assert (new / name).read_text() == content
    assert not (new / signal).samefile(old / signal)
    source = (new / signal).read_text()
    assert source == adapter.route_signal((old / signal).read_text())
    assert source.count("companionSDP(") == 7  # JOIN, two inbound, two outbound, two sync
    assert "companionCandidate(rtcCandidate.toLKType())" in source
    assert "guard companionMedia.read({ $0 == nil }) else { return }" in source
    speaker = Path("Participant/LocalParticipant.swift")
    assert not (new / speaker).samefile(old / speaker)
    assert (new / speaker).read_text() == adapter.starting_mute(adapter.republish((old / speaker).read_text()))
    assert (new / "Core/CompanionMedia.swift").read_text() == adapter.COMPANION
    assert (new / "Track/ReceiverSnapshot.swift").read_text() == adapter.EXTRA


if __name__ == "__main__":
    if len(sys.argv) == 3:
        check_copy(*sys.argv[1:])
        del sys.argv[1:]
    unittest.main()
