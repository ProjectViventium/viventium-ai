import Foundation

/// Positions in one authenticated, ordered byte stream. Switching the physical carrier never
/// gives TLS or ICE a second copy of a byte. Only a contiguous prefix can be acknowledged.
struct CallStream {
    static let limit = 512 * 1024
    static let chunk = 16 * 1024
    static let end = UInt32.max, promote = UInt32.max - 1
    static let alpn = "viv-handoff/1"

    struct Frame {
        let offset: UInt64
        let count: UInt32
        init(_ offset: UInt64, _ count: UInt32) {
            self.offset = offset
            self.count = count
        }
        init?(_ header: Data) {
            guard header.count == 12 else { return nil }
            self.offset = header.prefix(8).reduce(0) { $0 << 8 | UInt64($1) }
            self.count = header.suffix(4).reduce(0) { $0 << 8 | UInt32($1) }
            guard count <= chunk || count == end || (count == promote && offset == 0) else { return nil }
        }
        var bytes: Data {
            var data = withUnsafeBytes(of: offset.bigEndian) { Data($0) }
            withUnsafeBytes(of: count.bigEndian) { data.append(contentsOf: $0) }
            return data
        }
    }
    private(set) var sent: UInt64 = 0
    private(set) var received: UInt64 = 0
    private(set) var acknowledged: UInt64 = 0
    private var pending = Data()
    var capacity: Int { min(Self.chunk, Self.limit - pending.count) }
    var inFlight: Bool { !pending.isEmpty }
    var ack: Data { Frame(received, 0).bytes }

    mutating func send(_ data: Data) -> Data? {
        guard !data.isEmpty, data.count <= capacity else { return nil }
        let packet = Frame(sent, UInt32(data.count)).bytes + data
        pending.append(data)
        sent += UInt64(data.count)
        return packet
    }

    mutating func confirm(_ position: UInt64) -> Bool {
        guard position <= sent else { return false }
        if position > acknowledged {
            pending.removeFirst(Int(position - acknowledged))
            acknowledged = position
        }
        return true
    }

    /// A late copy from the old path can overlap any part of a retransmission.
    mutating func accept(offset: UInt64, bytes: Data) -> Data? {
        guard !bytes.isEmpty, bytes.count <= Self.chunk, offset <= received else { return nil }
        let fresh = bytes.dropFirst(Int(min(received - offset, UInt64(bytes.count))))
        received += UInt64(fresh.count)
        return fresh
    }

    /// Resend only the oldest outstanding byte. The Mac de-duplicates it
    /// and returns the cumulative ACK, even if the first copy already arrived.
    func probe(ifUnchanged prior: UInt64) -> Data? {
        guard prior == acknowledged, let byte = pending.first else { return nil }
        return Frame(acknowledged, 1).bytes + Data([byte])
    }

    func replay(_ write: (Data) -> Void) {
        var offset = acknowledged
        while offset < sent {
            let bytes = pending.dropFirst(Int(offset - acknowledged)).prefix(Self.chunk)
            write(Frame(offset, UInt32(bytes.count)).bytes + bytes)
            offset += UInt64(bytes.count)
        }
    }
}
