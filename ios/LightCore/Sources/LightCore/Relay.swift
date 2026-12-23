import Foundation
import Network
import os
import Security

/// LiveKit Swift uses the phone's trusted roots. Scanning a code does not install a system root.
/// During a call, the app gives LiveKit a local WebSocket endpoint and relays bytes through
/// a TLS connection to the Mac. The relay listens only on loopback (127.0.0.1, random port).
/// The `trusts` check uses TrustPin with the root scanned or pinned at pairing.
/// A different root, a wrong name or a failed check closes the connection.
public final class Relay: @unchecked Sendable {
    private static let log = Logger(subsystem: "ai.viventium.light", category: "relay")
    /// What LiveKit is given in place of the call door: the same path and query, on the loopback door.
    public private(set) var url: URL
    private let listener: NWListener
    private let queue = DispatchQueue(label: "viv.relay")
    private var carried: [Dial] = []  // (on `queue`)
    private var stopped = false  // (on `queue`)

    private init(door: URL, listener: NWListener) {
        url = door
        self.listener = listener
    }

    /// Open the loopback door for `door` (the Mac's call door, wss). `reach`: where to connect when the name cannot be
    /// looked up (a test's 127.0.0.1); the TLS name checked is always the door's own.
    public static func start(to door: URL, reach: String? = nil,
                             trusts: @escaping @Sendable (SecTrust) -> Bool) async throws -> Relay {
        try await start(to: door, alternate: nil, reach: reach) { trust, _ in trusts(trust) }
    }

    /// Both names come from the app's pairing. Only the TLS host changes, never the port,
    /// room or token. Each new LiveKit connection (including a reconnect) makes its own choice.
    public static func start(to door: URL, alternate: String?, preferAlternate: Bool = false, reach: String? = nil,
                             nearby: PeerRoute? = nil,
                             trusts: @escaping @Sendable (SecTrust, String) -> Bool) async throws -> Relay {
        guard door.scheme?.lowercased() == "wss", let host = door.host, !host.isEmpty,
              let number = UInt16(exactly: door.port ?? 443), number > 0,
              let port = NWEndpoint.Port(rawValue: number) else { throw RelayError.notTheDoor }
        if nearby?.usesCompanion == true || CompanionRelay.forced {
            guard nearby?.signaling(for: door) != nil else { throw RelayError.notTheDoor }
        }
        let local = NWParameters.tcp
        // (bound to 127.0.0.1, so only this phone reaches it. Not `acceptLocalOnly`: on iOS that resets every loopback
        // connection)
        local.requiredLocalEndpoint = .hostPort(host: .ipv4(.loopback), port: .any)
        let listener = try NWListener(using: local)
        let relay = Relay(door: door, listener: listener)
        let names: [String]
        if let alternate, !alternate.isEmpty, alternate.lowercased() != host.lowercased() {
            names = preferAlternate ? [alternate, host] : [host, alternate]
        } else {
            names = [host]
        }
        let opened = Opened()
        listener.stateUpdateHandler = { state in
            switch state {
            case .ready: opened.resume(.success(listener.port))
            case let .failed(error): opened.resume(.failure(error))
            case .cancelled: opened.resume(.failure(RelayError.closed))
            default: break
            }
        }
        listener.newConnectionHandler = { [weak relay] inbound in  // (on the relay's queue)
            guard let relay, !relay.stopped else { return inbound.cancel() }
            // A first local call can outlive enrollment. Recheck before each reconnect.
            let managed = nearby?.canRelay == true || CompanionRelay.forced
            var targets = (managed ? [] : names).map { name in
                Self.outbound(to: .hostPort(host: .init(reach ?? name), port: port),
                              name: name, queue: relay.queue, trusts: trusts)
            }
            if let endpoint = nearby?.signaling(for: door) {
                targets.insert(Self.outbound(to: endpoint, name: host, queue: relay.queue, trusts: trusts), at: 0)
                // A stream that stood ready can have died without a word: after a second the same way is dialled once more,
                // and whichever the Mac answers carries the call.
                if managed { targets.append(Self.outbound(to: endpoint, name: host, queue: relay.queue, trusts: trusts)) }
            }
            guard !targets.isEmpty else { return inbound.cancel() }
            let dial = Dial(relay: relay, inbound: inbound, targets: targets)
            relay.carried.append(dial)
            dial.start(on: relay.queue, timeout: managed ? 16 : 4)
        }
        listener.start(queue: relay.queue)
        relay.queue.asyncAfter(deadline: .now() + 5) { opened.resume(.failure(RelayError.closed)) }  // (never ready)
        do {
            guard let bound = try await opened.value,
                  var parts = URLComponents(url: door, resolvingAgainstBaseURL: false) else { throw RelayError.closed }
            parts.scheme = "ws"
            parts.host = "127.0.0.1"
            parts.port = Int(bound.rawValue)
            guard let url = parts.url else { throw RelayError.closed }
            relay.url = url
            return relay
        } catch {
            relay.stop()
            throw error
        }
    }

    /// Close the door (the call ended). Nothing is taken after this. LiveKit has just sent its goodbye and closes its own
    /// end within 250 ms, so a connection in use ends with it. Cut at once, the goodbye was lost on a slow way to the Mac:
    /// the old call stayed in the room for 20 seconds and the next one was refused. After a second nothing is left open.
    public func stop() {
        queue.async { [self] in
            guard !stopped else { return }
            stopped = true
            listener.cancel()
            carried.filter { !$0.selected }.forEach { $0.close() }
            queue.asyncAfter(deadline: .now() + 1) { [self] in
                let calls = carried
                carried.removeAll()
                calls.forEach { $0.close() }
            }
        }
    }

    static func outbound(to endpoint: NWEndpoint, name: String, queue: DispatchQueue,
                          handoff: Bool = false, wifi: Bool = false,
                          trusts: @escaping @Sendable (SecTrust, String) -> Bool) -> NWConnection {
        let tls = NWProtocolTLS.Options()
        sec_protocol_options_set_tls_server_name(tls.securityProtocolOptions, name)
        sec_protocol_options_set_min_tls_protocol_version(tls.securityProtocolOptions, .TLSv12)
        sec_protocol_options_set_verify_block(tls.securityProtocolOptions, { _, trust, complete in
            let trusted = trusts(sec_trust_copy_ref(trust).takeRetainedValue(), name)
            if !trusted { Self.log.error("his Mac's call door: not the root scanned or pinned, closed") }
            complete(trusted)
        }, queue)
        let tcp = NWProtocolTCP.Options()
        if handoff {
            sec_protocol_options_add_tls_application_protocol(tls.securityProtocolOptions, CallStream.alpn)
            tcp.noDelay = true
        }
        let options = NWParameters(tls: tls, tcp: tcp)
        if wifi { options.requiredInterfaceType = .wifi }
        if case .service = endpoint { PeerRoute.enableWiFi(options) }
        return NWConnection(to: endpoint, using: options)
    }

    /// All callbacks run on the relay queue. Race TLS only. Never read from LiveKit until
    /// one path has passed trust, and never retry that byte stream after choosing a path.
    private final class Dial: @unchecked Sendable {
        private weak var relay: Relay?
        private let inbound: NWConnection
        private var targets: [NWConnection]
        private var alternate: [NWConnection]
        private(set) var selected = false  // (a way to the Mac is chosen and carries bytes)

        init(relay: Relay, inbound: NWConnection, targets: [NWConnection]) {
            self.relay = relay
            self.inbound = inbound
            self.targets = targets
            alternate = Array(targets.dropFirst())
        }

        func start(on queue: DispatchQueue, timeout: Int) {
            inbound.stateUpdateHandler = { [weak self] state in
                switch state {
                case .failed, .cancelled: self?.close()
                default: break
                }
            }
            inbound.start(queue: queue)
            for target in targets {
                target.stateUpdateHandler = { [weak self, weak target] state in
                    guard let self, let target, targets.contains(where: { $0 === target }) else { return }
                    switch state {
                    case .ready where !selected:
                        selected = true
                        targets.filter { $0 !== target }.forEach { $0.cancel() }
                        targets = [target]
                        let close: @Sendable () -> Void = { [weak self] in self?.close() }
                        Relay.pump(from: inbound, to: target, close: close)
                        Relay.pump(from: target, to: inbound, close: close)
                    case .failed, .cancelled:
                        targets.removeAll { $0 === target }
                        if targets.isEmpty { close() } else { tryAlternate(on: queue) }
                    default: break
                    }
                }
            }
            targets.first?.start(queue: queue)
            // A stalled lookup must leave time for the alternate within the existing deadline.
            queue.asyncAfter(deadline: .now() + 1) { [weak self] in self?.tryAlternate(on: queue) }
            queue.asyncAfter(deadline: .now() + .seconds(timeout)) { [weak self] in
                if let self, !selected { close() }
            }
        }

        private func tryAlternate(on queue: DispatchQueue) {
            guard !selected else { return }
            let remaining = alternate
            alternate.removeAll()
            remaining.forEach { $0.start(queue: queue) }
        }

        func close() {
            inbound.cancel()
            targets.forEach { $0.cancel() }
            targets.removeAll()
            relay?.carried.removeAll { $0 === self }
        }
    }

    /// One read in flight each way: the next only once this one is sent. The last bytes and the end are sent before
    /// both sides close.
    static func pump(from: NWConnection, to: NWConnection, close: @escaping @Sendable () -> Void) {
        from.receive(minimumIncompleteLength: 1, maximumLength: 1 << 16) { data, _, complete, error in
            guard error == nil else { return close() }
            guard complete || !(data?.isEmpty ?? true) else { return pump(from: from, to: to, close: close) }
            to.send(content: data, contentContext: complete ? .finalMessage : .defaultMessage, isComplete: true,
                    completion: .contentProcessed { sent in
                        if sent != nil || complete { close() } else { pump(from: from, to: to, close: close) }
                    })
        }
    }

    /// The listener's port, once: ready or failed, whichever comes first.
    final class Opened: @unchecked Sendable {
        private let lock = NSLock()
        private var waiting: CheckedContinuation<NWEndpoint.Port?, Error>?
        private var result: Result<NWEndpoint.Port?, Error>?

        func resume(_ value: Result<NWEndpoint.Port?, Error>) {
            lock.lock()
            defer { lock.unlock() }
            guard result == nil else { return }
            result = value
            waiting?.resume(with: value)
            waiting = nil
        }

        var value: NWEndpoint.Port? {
            get async throws {
                try await withCheckedThrowingContinuation { next in
                    lock.lock()
                    defer { lock.unlock() }
                    if let result { next.resume(with: result) } else { waiting = next }
                }
            }
        }
    }
}

public enum RelayError: Error, Equatable {
    case notTheDoor  // not a wss address with a name
    case closed      // the loopback door could not open
}
