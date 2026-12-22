import Foundation
import XCTest
@testable import LightCore

final class CallStreamTests: XCTestCase {
    private typealias Frame = CallStream.Frame

    private func replay(_ stream: CallStream) -> [Data] {
        var packets: [Data] = []
        stream.replay { packets.append($0) }
        return packets
    }

    func testPromotedProbeIsBoundedAndNeverRepeatsAudio() throws {
        var sender = CallStream(), receiver = CallStream()
        XCTAssertNil(sender.probe(ifUnchanged: sender.acknowledged))
        let payload = Data([1, 2, 3, 4])
        _ = try XCTUnwrap(sender.send(payload))
        let initial = sender.acknowledged
        _ = try XCTUnwrap(sender.send(Data([5])))
        let stalled = try XCTUnwrap(sender.probe(ifUnchanged: initial))
        XCTAssertEqual(stalled, Frame(0, 1).bytes + Data([1]))
        XCTAssertEqual(receiver.accept(offset: 0, bytes: payload), payload)
        XCTAssertEqual(receiver.accept(offset: 0, bytes: stalled.suffix(1)), Data())
        XCTAssertTrue(sender.confirm(2))
        XCTAssertNil(sender.probe(ifUnchanged: initial))
        let partial = sender.acknowledged
        XCTAssertEqual(sender.probe(ifUnchanged: partial), Frame(2, 1).bytes + Data([3]))
        XCTAssertEqual(sender.accept(offset: 0, bytes: Data([7])), Data([7]))
        // The incoming stream cannot vouch for the unacknowledged uplink.
        XCTAssertEqual(sender.probe(ifUnchanged: partial), Frame(2, 1).bytes + Data([3]))
        XCTAssertTrue(sender.confirm(5))
        XCTAssertNil(sender.probe(ifUnchanged: sender.acknowledged))
    }

    func testNetworkOrderAndControlFramesMatchTheMac() throws {
        XCTAssertEqual(CallStream.alpn, "viv-handoff/1")
        // Python struct.Struct("!QI"). Use fixed bytes so equally wrong encoders
        // and decoders cannot pass by round-tripping each other's output.
        let offset: UInt64 = 0x0123456789abcdef
        let prefix = Data([1, 35, 69, 103, 137, 171, 205, 239])
        let packet = prefix + Data([0, 0, 0x12, 0x34])
        XCTAssertEqual(Frame(offset, 0x1234).bytes, packet)
        let frame = try XCTUnwrap(Frame((Data([9]) + packet).dropFirst()))
        XCTAssertEqual(frame.offset, offset)
        XCTAssertEqual(frame.count, 0x1234)
        XCTAssertEqual(Frame(offset, 0).bytes, prefix + Data(count: 4))
        XCTAssertEqual(Frame(prefix + Data(count: 4))?.count, 0)
        let promote = Data(count: 8) + Data([255, 255, 255, 254])
        XCTAssertEqual(Frame(0, CallStream.promote).bytes, promote)
        XCTAssertEqual(Frame(promote)?.count, CallStream.promote)
        let end = prefix + Data(repeating: 255, count: 4)
        XCTAssertEqual(Frame(offset, CallStream.end).bytes, end)
        XCTAssertEqual(Frame(end)?.count, CallStream.end)
    }

    func testHeaderLimitsRejectMalformedControlsAndOversizeBeforeBodyRead() {
        for n in [0, 1, 8, 11, 13, 20] { XCTAssertNil(Frame(Data(count: n))) }
        XCTAssertEqual(CallStream.chunk, 16 * 1024)
        XCTAssertEqual(Frame(Frame(0, 16_384).bytes)?.count, 16_384)
        for length: UInt32 in [16_385, 524_288, .max - 2] {
            XCTAssertNil(Frame(Frame(0, length).bytes))
        }
        XCTAssertNil(Frame(Frame(1, CallStream.promote).bytes))
        XCTAssertNil(Frame(Frame(.max, CallStream.promote).bytes))
    }

    func testLateAndImpossibleAcksCannotRewindOrDiscardPendingData() {
        var s = CallStream()
        XCTAssertNotNil(s.send(Data([1, 2, 3])))
        XCTAssertNotNil(s.send(Data([4, 5, 6, 7])))
        XCTAssertTrue(s.confirm(5))
        let tail = Frame(5, 2).bytes + Data([6, 7])
        for position: UInt64 in [5, 3, 0, 8, .max] {
            XCTAssertEqual(s.confirm(position), position <= 7)
            XCTAssertEqual(s.acknowledged, 5)
            XCTAssertEqual(replay(s), [tail])
        }
        XCTAssertTrue(s.confirm(7))
        XCTAssertEqual(s.send(Data([8])), Frame(7, 1).bytes + Data([8]))
    }

    func testFullWindowAppliesBackpressureAndReleasesOnlyConfirmedBytes() throws {
        var s = CallStream()
        XCTAssertEqual(CallStream.limit, 512 * 1024)
        XCTAssertFalse(s.inFlight)
        XCTAssertNil(s.send(Data()))
        XCTAssertNil(s.send(Data(count: CallStream.chunk + 1)))
        XCTAssertEqual(s.sent, 0)
        for n in 0..<32 {
            XCTAssertEqual(s.capacity, CallStream.chunk)
            let packet = try XCTUnwrap(s.send(Data(repeating: UInt8(n), count: CallStream.chunk)))
            XCTAssertEqual(Frame(packet.prefix(12))?.offset, UInt64(n * CallStream.chunk))
            XCTAssertEqual(packet.count, 12 + CallStream.chunk)
        }
        let full = UInt64(CallStream.limit)
        XCTAssertEqual(s.sent, full)
        XCTAssertEqual(s.capacity, 0)
        XCTAssertTrue(s.inFlight)
        XCTAssertNil(s.send(Data([1])))
        XCTAssertFalse(s.confirm(full + 1))
        XCTAssertFalse(s.confirm(.max))
        XCTAssertEqual(s.acknowledged, 0)
        XCTAssertEqual(s.capacity, 0)
        XCTAssertTrue(s.confirm(7))
        XCTAssertEqual(s.capacity, 7)
        XCTAssertNil(s.send(Data(count: 8)))
        let tail = Data(repeating: 42, count: 7)
        XCTAssertEqual(s.send(tail), Frame(full, 7).bytes + tail)
        XCTAssertEqual(s.capacity, 0)
        XCTAssertTrue(s.confirm(full))
        XCTAssertEqual(replay(s), [Frame(full, 7).bytes + tail])
        XCTAssertTrue(s.confirm(full + 7))
        XCTAssertFalse(s.inFlight)
        XCTAssertEqual(s.capacity, CallStream.chunk)
        XCTAssertTrue(replay(s).isEmpty)
    }

    func testLostAckAndChangedFrameBoundariesDeliverExactlyOnce() throws {
        var sender = CallStream(), receiver = CallStream()
        let first = Data(repeating: 1, count: 7)
        let second = Data(repeating: 2, count: 9)
        let third = Data(repeating: 3, count: CallStream.chunk)
        for bytes in [first, second, third] { XCTAssertNotNil(sender.send(bytes)) }
        var delivered = try XCTUnwrap(receiver.accept(offset: 0, bytes: first))
        XCTAssertTrue(sender.confirm(try XCTUnwrap(Frame(receiver.ack)).offset))
        // The second payload made it across Wi-Fi. Its ACK did not.
        delivered += try XCTUnwrap(receiver.accept(offset: 7, bytes: second))
        let lateAck = receiver.ack
        let packets = replay(sender)
        XCTAssertEqual(packets.count, 2)
        XCTAssertEqual(packets, replay(sender))
        XCTAssertEqual(sender.acknowledged, 7)
        for packet in packets {
            let frame = try XCTUnwrap(Frame(packet.prefix(12)))
            XCTAssertEqual(frame.offset, sender.acknowledged)
            let body = packet.dropFirst(12)
            XCTAssertEqual(Int(frame.count), body.count)
            delivered += try XCTUnwrap(receiver.accept(offset: frame.offset, bytes: body))
            XCTAssertEqual(receiver.accept(offset: frame.offset, bytes: body), Data())
            XCTAssertTrue(sender.confirm(try XCTUnwrap(Frame(receiver.ack)).offset))
        }
        XCTAssertEqual(delivered, first + second + third)
        XCTAssertEqual(receiver.accept(offset: 7, bytes: second), Data())
        XCTAssertTrue(sender.confirm(try XCTUnwrap(Frame(lateAck)).offset))
        XCTAssertTrue(sender.confirm(sender.sent))
        XCTAssertEqual(sender.acknowledged, UInt64(delivered.count))
        XCTAssertEqual(receiver.received, sender.sent)
        XCTAssertFalse(sender.inFlight)
        XCTAssertTrue(replay(sender).isEmpty)
    }

    func testGapsAndInvalidBodiesCannotAdvanceTheCumulativeAck() {
        var s = CallStream()
        XCTAssertNil(s.accept(offset: 1, bytes: Data([2])))
        XCTAssertEqual(s.ack, Data(count: 12))
        XCTAssertEqual(s.accept(offset: 0, bytes: Data([1, 2, 3])), Data([1, 2, 3]))
        let ack = s.ack
        XCTAssertEqual(ack, Frame(3, 0).bytes)
        for offset: UInt64 in [4, 524_288, .max] {
            XCTAssertNil(s.accept(offset: offset, bytes: Data([5])))
        }
        XCTAssertNil(s.accept(offset: 3, bytes: Data()))
        XCTAssertNil(s.accept(offset: 0, bytes: Data(count: CallStream.chunk + 1)))
        XCTAssertEqual(s.ack, ack)
        XCTAssertEqual(s.accept(offset: 1, bytes: Data([2, 3, 4])), Data([4]))
        XCTAssertEqual(s.accept(offset: 4, bytes: Data([5])), Data([5]))
        XCTAssertEqual(s.ack, Frame(5, 0).bytes)
        // The other direction has its own byte positions.
        XCTAssertFalse(s.confirm(5))
        XCTAssertEqual(s.send(Data([6])), Frame(0, 1).bytes + Data([6]))
        XCTAssertTrue(s.confirm(1))
        XCTAssertEqual(s.ack, Frame(5, 0).bytes)
    }
}
