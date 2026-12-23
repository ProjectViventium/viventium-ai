import Foundation
import Network
import Security

extension CompanionRelay.Credential {
    // URL endpoints preserve the exact WebSocket path. No URLSession cookies, redirects or login challenges.
    // Network.framework validates the host against system TLS trust. There is no custom trust override.
    func parameters(cellularOnly: Bool, limit: Int) -> NWParameters {
        let tls = NWProtocolTLS.Options()
        if let host = url.host { sec_protocol_options_set_tls_server_name(tls.securityProtocolOptions, host) }
        sec_protocol_options_set_min_tls_protocol_version(tls.securityProtocolOptions, .TLSv12)
        let tcp = NWProtocolTCP.Options()
        tcp.noDelay = true
        let options = NWParameters(tls: tls, tcp: tcp)
        options.preferNoProxies = true
        options.prohibitedInterfaceTypes = [.loopback]
        if cellularOnly {
            options.requiredInterfaceType = .cellular
            options.prohibitedInterfaceTypes = [.loopback, .wifi, .wiredEthernet]
        }
        let web = NWProtocolWebSocket.Options()
        web.autoReplyPing = true
        web.maximumMessageSize = limit
        options.defaultProtocolStack.applicationProtocols.insert(web, at: 0)
        return options
    }

    /// Reject private and special destinations after DNS resolution, before signing a challenge.
    static func publicAddress(_ host: NWEndpoint.Host) -> Bool {
        switch host {
        case let .ipv4(ip):
            let b = Array(ip.rawValue)
            switch (b[0], b[1], b[2]) {
            case (0, _, _), (10, _, _), (100, 64...127, _), (127, _, _), (169, 254, _),
                 (172, 16...31, _), (192, 0, 0), (192, 0, 2), (192, 88, 99), (192, 168, _),
                 (198, 18...19, _), (198, 51, 100), (203, 0, 113), (224...255, _, _): return false
            default: return true
            }
        case let .ipv6(ip):
            if let v4 = ip.asIPv4 { return publicAddress(.ipv4(v4)) }
            let bytes = Array(ip.rawValue)
            if bytes.starts(with: [0, 0x64, 0xff, 0x9b] + Array(repeating: 0, count: 8)),
               let v4 = IPv4Address(Data(bytes.suffix(4))) { return publicAddress(.ipv4(v4)) }
            return (0x20...0x3f).contains(bytes[0]) && !bytes.starts(with: [0x20, 0x01, 0x0d, 0xb8])
        default: return false
        }
    }

    static func interface(_ path: NWPath?, cellularOnly: Bool) -> String? {
        guard let path, path.status == .satisfied, !path.usesInterfaceType(.loopback),
              case .hostPort(let host, let port) = path.remoteEndpoint, port == .https,
              publicAddress(host) else { return nil }
        let cellular = path.usesInterfaceType(.cellular)
        let wifi = path.usesInterfaceType(.wifi)
        let wired = path.usesInterfaceType(.wiredEthernet)
        if cellularOnly && (!cellular || wifi || wired) { return nil }
        return cellular ? "cellular" : wifi ? "wifi" : wired ? "ethernet" : "other"
    }
}

/// A single TLS WebSocket per inner connection. Network.framework scopes the socket itself.
/// All callbacks run on the route's serial queue, with one write outstanding in each direction.
final class WirePipe: @unchecked Sendable {
    private static let limit = 32768
    private let service: PeerRoute.Service
    private var local: NWConnection?  // (nobody yet: a stream opened before anything asks for it)
    private let queue: DispatchQueue
    private let config: CompanionRelay.Credential
    private var socket: NWConnection
    private var finished: @Sendable () -> Void
    private var proxy: Bool
    private let cellularOnly: Bool
    private var ended = false
    private var interface: String?
    private(set) var opened = false
    private var handing = false, over = false  // (bytes are on their way to the page; the relay's side has ended)
    private var up = 0, down = 0
    private var said: Data?  // (what was said on a stream that stood ready, until its first answer)
    private var listening = false  // (a read of `local` is under way)
    private var next = DispatchTime.now()
    private let born = DispatchTime.now()
    var age: Double { Double(DispatchTime.now().uptimeNanoseconds - born.uptimeNanoseconds) / 1e9 }

    init(_ service: PeerRoute.Service, local: NWConnection?, proxy: Bool, config: CompanionRelay.Credential,
         queue: DispatchQueue, cellularOnly: Bool = CompanionRelay.forced,
         finished: @escaping @Sendable () -> Void) {
        self.service = service
        self.local = local
        self.proxy = proxy
        self.cellularOnly = cellularOnly
        self.queue = queue
        self.finished = finished
        self.config = config
        socket = NWConnection(to: .url(config.url), using: config.parameters(cellularOnly: cellularOnly, limit: Self.limit))
    }

    func finishes(_ then: @escaping @Sendable () -> Void) { finished = then }

    /// Carries `local` from here on: at once when the stream is open, else as soon as it is.
    func carry(_ local: NWConnection, proxy: Bool, finished: @escaping @Sendable () -> Void) {
        CompanionRelay.note("\(service.rawValue) taken \(opened ? "open" : "opening")")
        self.local = local
        self.proxy = proxy
        self.finished = finished
        guard opened else { return }
        said = Data()
        begin(local)
    }

    /// The Mac lets go of a stream that stood ready for long. When that meets the first words on it, they go out once more, on a
    /// new stream. Nothing was answered yet, so nothing was done with them.
    private func again() -> Bool {
        guard opened, said != nil, !handing, !over else { return false }
        CompanionRelay.note("\(service.rawValue) again")
        opened = false
        interface = nil
        socket.cancel()
        socket = NWConnection(to: .url(config.url), using: config.parameters(cellularOnly: cellularOnly, limit: Self.limit))
        start()
        return true
    }

    private func repeatSaid(_ local: NWConnection, _ words: Data) {
        said = nil
        let waits = listening  // (then that read goes on by itself)
        guard !words.isEmpty else { return waits ? () : fromLocal(local) }
        send(.binary, words) { pipe in
            pipe.up += words.count
            if !waits { pipe.fromLocal(local) }
        }
    }

    private func begin(_ local: NWConnection) {
        if proxy {
            local.send(content: Data("HTTP/1.1 200 Connection Established\r\n\r\n".utf8), completion: .idempotent)
        }
        fromLocal(local)
    }

    func start() {
        CompanionRelay.note("\(service.rawValue) begin")
        // A connected TCP socket cannot change its destination. NWPath
        // updates can omit a remote endpoint during radio transitions.
        // Keep the established connection until it fails. Cellular-only
        // sockets still enforce the interface on the socket itself.
        socket.pathUpdateHandler = { [weak self, weak socket = self.socket] path in
            guard let self, socket === self.socket, !ended, interface != nil, path.status == .satisfied else { return }
            if let actual = CompanionRelay.Credential.interface(path, cellularOnly: cellularOnly) {
                interface = actual
            }
        }
        socket.stateUpdateHandler = { [weak self, weak socket = self.socket] state in
            guard let self, let socket, socket === self.socket, !ended else { return }
            switch state {
            case .ready:
                guard interface == nil, let actual = CompanionRelay.Credential.interface(socket.currentPath, cellularOnly: cellularOnly) else {
                    return fail("path-refused")
                }
                interface = actual
                count("connected")
                authenticate()
            case .failed(let error):
                // An open stream's end comes through its read, after every byte before it. This word can overtake them.
                guard opened else { return fail("failed-\(error.errorCode)") }
                queue.asyncAfter(deadline: .now() + 1) { [weak self, weak socket = self.socket] in
                    if let self, socket === self.socket, !ended { fail("failed-\(error.errorCode)") }
                }
            case .waiting(let error):
                if interface != nil { return fail("connection-lost") }
                if case .tls = error { return fail("tls-refused") }
                if case .posix(.ECONNABORTED) = error { return fail("upgrade-refused") }
                CompanionRelay.note("\(service.rawValue) waiting-\(error.errorCode)")
            case .cancelled: finished()
            default: break
            }
        }
        socket.start(queue: queue)
    }

    private func authenticate() {
        receive(.text) { pipe, data in
            guard let nonce = String(data: data, encoding: .ascii),
                  let reply = pipe.config.reply(nonce, pipe.service) else { return pipe.fail("challenge") }
            pipe.send(.text, Data(reply.utf8)) { pipe in
                pipe.receive(.text) { pipe, ack in
                    guard ack == Data("ok".utf8) else { return pipe.fail("denied") }
                    pipe.opened = true
                    pipe.count("open")
                    if let local = pipe.local, let said = pipe.said { pipe.repeatSaid(local, said) }
                    else if let local = pipe.local { pipe.begin(local) }
                    pipe.fromBroker()
                }
            }
        }
    }

    private func receive(_ opcode: NWProtocolWebSocket.Opcode, _ next: @escaping @Sendable (WirePipe, Data) -> Void) {
        socket.receiveMessage { [weak self, weak socket = self.socket] data, context, complete, error in
            guard let self, socket === self.socket, !ended else { return }
            if let error { return fail("rx-\(error.errorCode)") }
            guard complete, let metadata = context?.protocolMetadata(definition: NWProtocolWebSocket.definition)
                    as? NWProtocolWebSocket.Metadata else { return fail("frame") }
            switch metadata.opcode {
            case .ping, .pong: return receive(opcode, next)
            case .close: return end()
            default: break
            }
            guard metadata.opcode == opcode, let data, !data.isEmpty, data.count <= Self.limit else {
                return fail("frame")
            }
            next(self, data)
        }
    }

    private func send(_ opcode: NWProtocolWebSocket.Opcode, _ bytes: Data, _ next: @escaping @Sendable (WirePipe) -> Void) {
        let meta = NWProtocolWebSocket.Metadata(opcode: opcode)
        let context = NWConnection.ContentContext(identifier: "wire", metadata: [meta])
        socket.send(content: bytes, contentContext: context, completion: .contentProcessed { [weak self, weak socket = self.socket] error in
            guard let self, socket === self.socket, !ended else { return }
            if let error { return fail("tx-\(error.errorCode)") }
            next(self)
        })
    }

    private func fromLocal(_ local: NWConnection) {
        listening = true
        local.receive(minimumIncompleteLength: 1, maximumLength: Self.limit) { [weak self] data, _, eof, error in
            guard let self, !ended else { return }
            listening = false
            guard error == nil, let data, !data.isEmpty else { return finished() }
            said?.append(data)
            if let said, said.count > Self.limit { self.said = nil }
            guard opened else { return }  // (a new stream is on its way and begins with these words)
            send(.binary, data) { pipe in
                pipe.up += data.count
                pipe.count()
                if eof { pipe.finished() } else { pipe.fromLocal(local) }
            }
        }
    }

    private func fromBroker() {
        receive(.binary) { pipe, data in
            guard let local = pipe.local else { return pipe.fail("early") }  // (the Mac never speaks first)
            pipe.said = nil
            pipe.handing = true
            local.send(content: data, completion: .contentProcessed { [weak pipe] error in
                guard let pipe, !pipe.ended else { return }
                pipe.handing = false
                guard error == nil, !pipe.over else { return pipe.finished() }
                pipe.down += data.count
                pipe.count()
                pipe.fromBroker()
            })
        }
    }

    private func count(_ state: String? = nil) {
        let now = DispatchTime.now()
        guard state != nil || now >= next else { return }
        next = now + 3
        CompanionRelay.note("\(service.rawValue) \(state ?? "bytes") interface=\(interface ?? "none") up=\(up) down=\(down)")
    }

    private func fail(_ code: String) {
        CompanionRelay.note("\(service.rawValue) \(code)")
        end()
    }

    /// The relay's side has ended. What came before it reaches the page first.
    private func end() {
        if handing { over = true } else if !again() { finished() }
    }

    func stop() {
        guard !ended else { return }
        ended = true
        socket.cancel()
        count("close")
    }
}
