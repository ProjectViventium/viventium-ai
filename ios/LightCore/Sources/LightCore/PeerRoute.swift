import Foundation
import Network
import os

/// An existing app QR already identifies the Mac. Discovery selects a path, never a trust anchor.
/// HTTPS and WSS still terminate at the paired Mac. WebRTC still authenticates media with ICE and DTLS.
public final class PeerRoute: @unchecked Sendable {
    enum Service: String { case page, call, media, datagram }

    struct Identity {
        let host: String
        let page: UInt16
        let prefix: String

        init?(origin: URL, pin: Data) {
            guard origin == Address.origin(origin.absoluteString), let host = origin.host,
                  host.hasSuffix(".local"), pin.count == 32,
                  let port = UInt16(exactly: origin.port ?? 443), port > 0 else { return nil }
            self.host = host
            page = port
            prefix = "vl-" + pin.prefix(16).map { String(format: "%02x", $0) }.joined()
        }

        static let kind = "_viventium._tcp"

        func endpoint(_ service: Service, interface: NWInterface? = nil) -> NWEndpoint {
            .service(name: prefix + "-" + service.rawValue, type: service == .datagram ? "_viventium._udp" : Self.kind, domain: "local.", interface: interface)
        }

        func isPage(_ endpoint: NWEndpoint) -> Bool {
            guard case let .service(name, type, domain, _) = endpoint else { return false }
            return name == prefix + "-page" && (type == Self.kind || type == Self.kind + ".")
                && (domain == "local." || domain == "local")
        }

        /// WebKit may split its CONNECT across reads. No other authority, body or method is accepted.
        func service(_ data: Data, signal: UInt16?) -> Service? {
            guard data.count <= 8192, let text = String(data: data, encoding: .ascii),
                  let end = text.range(of: "\r\n\r\n"), end.upperBound == text.endIndex,
                  let line = text.components(separatedBy: "\r\n").first else { return nil }
            let fields = line.split(separator: " ", omittingEmptySubsequences: false)
            guard fields.count == 3, fields[0] == "CONNECT", fields[2] == "HTTP/1.1" else { return nil }
            let authority = fields[1].lowercased()
            if authority == "\(host):\(page)" { return .page }
            if let signal, authority == "\(host):\(signal)" { return .call }
            return nil
        }
    }

    struct Ports: Equatable {
        let call: UInt16
        let media: UInt16
        let udp: UInt16?
        init?(_ header: String, page: UInt16, udp: String? = nil) {
            let fields = header.split(separator: ",", omittingEmptySubsequences: false)
            guard fields.count == 2, let call = UInt16(fields[0]), let media = UInt16(fields[1]),
                  header == "\(call),\(media)", call > 0, media >= 1024,
                  Set([page, call, media]).count == 3 else { return nil }
            self.call = call
            self.media = media
            if let udp {
                guard let n = UInt16(udp), n >= 1024, String(n) == udp, ![page, call, media].contains(n) else { return nil }
                self.udp = n
            } else { self.udp = nil }
        }
    }

    /// An exact Bonjour match still needs a pinned TLS handshake. Give the first match
    /// up to three more seconds, without letting repeated advertisements keep us waiting.
    struct ProbeWindow {
        enum Action { case wait, direct, retry }
        private(set) var deadline: DispatchTime
        private var matched = false
        var directAnswered = false

        init(start: DispatchTime = .now()) { deadline = start + 5 }

        mutating func firstMatch(at now: DispatchTime = .now()) -> Bool {
            guard !matched, now <= deadline else { return false }
            matched = true
            deadline = max(deadline, now + 3)
            return true
        }

        // An awake Mac can advertise before its listener opens. Recheck only
        // a definite refusal. Waiting connections already retry in Network.framework.
        func retry(_ error: NWError, attempt: Int, at now: DispatchTime = .now()) -> DispatchTime? {
            let delays = [350, 750, 1500, 1800]
            guard case .posix(.ECONNREFUSED) = error, delays.indices.contains(attempt) else { return nil }
            let next = now + .milliseconds(delays[attempt])
            return next < deadline ? next : nil
        }

        func onTimer(saved: Bool, at now: DispatchTime = .now()) -> Action {
            if now < deadline { return .wait }
            // Keep WebKit's first-use and direct certificate challenges, including refusals.
            return saved && !directAnswered ? .retry : .direct
        }
    }

    private let id: Identity
    private let queue = DispatchQueue(label: "viv.nearby")
    private let ports = OSAllocatedUnfairLock<Ports?>(initialState: nil)
    // All mutable network state is owned by queue. A page owns this route until its last call ends.
    private let scope = OSAllocatedUnfairLock<NWInterface?>(initialState: nil)
    private var discovery: NWBrowser?
    private var probes = [NWEndpoint: NWConnection]()
    private var window = ProbeWindow()
    private var listeners = [NWListener]()
    private var streams = [ObjectIdentifier: (local: NWConnection, peer: NWConnection?)]()
    private var stopped = false
    private init(_ id: Identity) { self.id = id }

    static func enableWiFi(_ parameters: NWParameters) {
        parameters.includePeerToPeer = true
        parameters.prohibitedInterfaceTypes = [.wiredEthernet, .cellular, .loopback]
    }

    static func discoveryParameters() -> NWParameters {
        let parameters = NWParameters()
        enableWiFi(parameters)
        return parameters
    }

    /// A matching advertisement wakes discovery. Only a verified handshake can select a route.
    public static func recognizes(_ endpoint: NWEndpoint, origin: URL, scanned: Data?, root: Data?) -> Bool {
        guard let pin = scanned ?? root.map(TrustPin.digest) else { return false }
        return Identity(origin: origin, pin: pin)?.isPage(endpoint) == true
    }

    /// An idle peer interface needs active Bonjour discovery, even if we already know the
    /// expected service name. Only race TLS handshakes. Never race pairing requests.
    public static func find(origin: URL, scanned: Data?, root: Data?,
                            preferNearby: Bool = false, observe: @escaping @Sendable (String) -> Void = { _ in }) async throws -> PeerRoute? {
        guard let pin = scanned ?? root.map(TrustPin.digest), let id = Identity(origin: origin, pin: pin),
              let page = NWEndpoint.Port(rawValue: id.page) else { observe("not a paired local origin"); return nil }
        let route = PeerRoute(id)
        let result = Relay.Opened()
        route.queue.async { [route] in
            let browser = NWBrowser(for: .bonjour(type: Identity.kind, domain: nil), using: discoveryParameters())
            route.discovery = browser
            // Only the page with the exact scanned identity may be tried. Limit simultaneous scopes.
            @Sendable func probe(_ route: PeerRoute, _ endpoint: NWEndpoint, attempt: Int = 0) {
                guard !route.stopped, route.probes[endpoint] == nil, route.probes.count < 5 else { return }
                let peer = id.isPage(endpoint)
                let check = Relay.outbound(to: endpoint, name: id.host, queue: route.queue) { [weak route] trust, name in
                    if !peer { route?.window.directAnswered = true }
                    let trusted = TrustPin.decide(trust, host: name, pinned: root, scanned: scanned).isTrusted
                    observe(trusted ? "trusted handshake" : "untrusted handshake")
                    return trusted
                }
                route.probes[endpoint] = check
                check.stateUpdateHandler = { [weak route, weak check] state in
                    guard let route, let check, route.probes[endpoint] === check else { return }
                    let path = peer ? "nearby " : "direct "
                    switch state {
                    case .ready:
                        guard peer || !preferNearby else { return }
                        if case let .service(_, _, _, interface) = endpoint {
                            route.scope.withLock { $0 = interface }
                        }
                        observe(path + "ready")
                        route.finishProbes()
                        if !peer { route.finishDiscovery() }
                        result.resume(.success(peer ? page : nil))
                    case .failed(let error):
                        observe(path + "failed " + String(error.errorCode))
                        guard peer || !preferNearby,
                              let next = route.window.retry(error, attempt: attempt) else { return }
                        route.queue.asyncAfter(deadline: next) { [weak route, weak check] in
                            guard let route, let check, !route.stopped, route.probes[endpoint] === check,
                                  DispatchTime.now() < route.window.deadline else { return }
                            route.probes[endpoint] = nil
                            probe(route, endpoint, attempt: attempt + 1)
                        }
                    case .waiting(let error): observe(path + "waiting " + String(error.errorCode))
                    default: break
                    }
                }
                check.start(queue: route.queue)
            }
            browser.stateUpdateHandler = { state in
                switch state {
                case .ready: observe("discovery ready")
                case .waiting(let error), .failed(let error):
                    if case let .dns(code) = error, code == -65570 { observe("discovery permission denied") }
                    else { observe("discovery unavailable " + String(error.errorCode)) }
                default: break
                }
            }
            browser.browseResultsChangedHandler = { [weak route] results, _ in
                guard let route, !route.probes.isEmpty else { return }
                let matches = results.filter { id.isPage($0.endpoint) }
                observe(matches.isEmpty ? (results.isEmpty ? "discovery empty" : "discovery no match") : "discovery matched")
                let first = !matches.isEmpty && route.window.firstMatch()
                for match in matches {
                    // A speculative lookup can fail before the Mac starts advertising.
                    if first, case .failed = route.probes[match.endpoint]?.state {
                        route.probes[match.endpoint] = nil
                    }
                    probe(route, match.endpoint)
                }
            }
            browser.start(queue: route.queue)
            probe(route, .hostPort(host: NWEndpoint.Host(id.host), port: page))
            probe(route, id.endpoint(.page))
            @Sendable func waitForRoute(_ route: PeerRoute) {
                route.queue.asyncAfter(deadline: route.window.deadline) { [weak route] in
                    guard let route, !route.probes.isEmpty else { return }
                    let action = route.window.onTimer(saved: root != nil)
                    if action == .wait { return waitForRoute(route) }
                    observe("route timeout")
                    route.finishProbes()
                    route.finishDiscovery()
                    result.resume(action == .retry ? .failure(URLError(.timedOut)) : .success(nil))
                }
            }
            waitForRoute(route)
            // Keep discovery on the selected peer route while WebKit and LiveKit open
            // separate streams. An initial TCP handshake alone does not keep peer Wi-Fi awake.
        }
        let winner = try await withTaskCancellationHandler {
            try await result.value
        } onCancel: {
            route.stop()
            result.resume(.success(nil))
        }
        guard winner != nil, !Task.isCancelled else { route.stop(); return nil }
        return route
    }

    private func finishProbes() {
        probes.values.forEach { $0.cancel() }
        probes.removeAll()
    }

    private func finishDiscovery() {
        discovery?.cancel()
        discovery = nil
    }

    private func destination(_ service: Service) -> NWEndpoint {
        id.endpoint(service, interface: scope.withLock { $0 })
    }

    public func configuration() async throws -> ProxyConfiguration {
        let port = try await listen(.any, web: true)
        var config = ProxyConfiguration(httpCONNECTProxy: .hostPort(host: .ipv4(.loopback), port: port))
        config.matchDomains = [id.host]
        config.allowFailover = false
        return config
    }

    /// Only an authenticated main-page response can supply ports. Open the ICE TCP listener before
    /// WebKit starts a room. Keep normal UDP and any already working local path available to LiveKit.
    @MainActor public func prepareVoice(_ header: String, udp: String? = nil) async throws {
        guard let current = Ports(header, page: id.page, udp: udp),
              let media = NWEndpoint.Port(rawValue: current.media) else { throw RelayError.notTheDoor }
        if let opened = ports.withLock({ $0 }) {
            // The optional service can leave without invalidating the paired TCP route.
            guard opened.call == current.call, opened.media == current.media else { throw RelayError.notTheDoor }
            return
        }
        // Keep older Macs on their existing transport. A local UDP bind failure must not disable TCP.
        if let raw = current.udp, let port = NWEndpoint.Port(rawValue: raw) {
            _ = try? await listen(port, web: false, udp: true)
        }
        _ = try await listen(media, web: false)
        ports.withLock { $0 = current }
    }

    func signaling(for door: URL) -> NWEndpoint? {
        guard door.scheme == "wss", door.host?.lowercased() == id.host,
              let call = ports.withLock({ $0?.call }), door.port ?? 443 == Int(call) else { return nil }
        return destination(.call)
    }

    private func listen(_ port: NWEndpoint.Port, web: Bool, udp: Bool = false) async throws -> NWEndpoint.Port {
        let loopback = udp ? NWParameters.udp : NWParameters.tcp
        loopback.requiredLocalEndpoint = .hostPort(host: .ipv4(.loopback), port: port)
        let listener = try NWListener(using: loopback)
        let opened = Relay.Opened()
        queue.async { [self] in
            guard !stopped else { opened.resume(.failure(RelayError.closed)); return }
            listeners.append(listener)
            listener.stateUpdateHandler = { [weak active = listener] state in
                switch state {
                case .ready: opened.resume(.success(active?.port))
                case .failed, .cancelled: opened.resume(.failure(RelayError.closed))
                default: break
                }
            }
            listener.newConnectionHandler = { [weak self] local in
                guard let self, !stopped, streams.count < (udp ? 16 : 32) else { local.cancel(); return }
                let key = ObjectIdentifier(local)
                streams[key] = (local, nil)
                local.stateUpdateHandler = { [weak self] state in
                    switch state {
                    case .failed, .cancelled: self?.close(key)
                    default: break
                    }
                }
                local.start(queue: queue)
                queue.asyncAfter(deadline: .now() + 8) { [weak self, weak local] in
                    guard let self, let local, let stream = streams[key], stream.local === local,
                          stream.peer?.state != .ready else { return }
                    close(key)
                }
                if web { readHeader(key, Data()) } else { connect(key, udp ? .datagram : .media) }
            }
            listener.start(queue: queue)
            queue.asyncAfter(deadline: .now() + 3) { opened.resume(.failure(RelayError.closed)) }
        }
        guard let bound = try await opened.value else { throw RelayError.closed }
        return bound
    }

    private func readHeader(_ key: ObjectIdentifier, _ prefix: Data) {
        streams[key]?.local.receive(minimumIncompleteLength: 1, maximumLength: 8192 - prefix.count) {
            [weak self] chunk, _, ended, error in
            guard let self else { return }
            guard let chunk, !chunk.isEmpty, !ended, error == nil else { close(key); return }
            let data = prefix + chunk
            if data.range(of: Data([13, 10, 13, 10])) == nil, data.count < 8192 {
                readHeader(key, data)
            } else if let service = id.service(data, signal: ports.withLock({ $0?.call })) {
                connect(key, service)
            } else { close(key) }
        }
    }

    private func connect(_ key: ObjectIdentifier, _ service: Service) {
        guard let local = streams[key]?.local else { return }
        let options = service == .datagram ? NWParameters.udp : NWParameters.tcp
        Self.enableWiFi(options)
        let peer = NWConnection(to: destination(service), using: options)
        streams[key]?.peer = peer
        peer.stateUpdateHandler = { [weak self, weak peer] state in
            guard let self, let peer, streams[key]?.peer === peer else { return }
            switch state {
            case .ready:
                if service == .page || service == .call {
                    local.send(content: Data("HTTP/1.1 200 Connection Established\r\n\r\n".utf8), completion: .idempotent)
                }
                let done: @Sendable () -> Void = { [weak self, weak peer] in
                    guard let self, let peer, streams[key]?.peer === peer else { return }
                    close(key)
                }
                if service == .datagram {
                    guard peer.currentPath?.usesInterfaceType(.wifi) == true else { return done() }
                    datagrams[key] = .now()
                    expire(key)
                    forward(key, local, peer)
                    forward(key, peer, local)
                } else {
                    Relay.pump(from: peer, to: local, close: done)
                    Relay.pump(from: local, to: peer, close: done)
                }
            case .failed, .cancelled: close(key)
            default: break
            }
        }
        peer.start(queue: queue)
    }

    // NWListener supplies a flow per sender. Keep datagram boundaries and backpressure.
    private var datagrams = [ObjectIdentifier: DispatchTime]()
    private func forward(_ key: ObjectIdentifier, _ from: NWConnection, _ to: NWConnection) {
        guard datagrams[key] != nil else { return }
        from.receiveMessage { [weak self] bytes, _, complete, error in
            guard let self, datagrams[key] != nil else { return }
            guard error == nil, complete, let bytes, !bytes.isEmpty else { return close(key) }
            datagrams[key] = .now()
            to.send(content: bytes, completion: .contentProcessed { [weak self] error in
                guard let self else { return }
                if error == nil { forward(key, from, to) } else { close(key) }
            })
        }
    }
    private func expire(_ key: ObjectIdentifier) {
        queue.asyncAfter(deadline: .now() + 15) { [weak self] in
            guard let self, let last = datagrams[key] else { return }
            if last + 30 < .now() { close(key) } else { expire(key) }
        }
    }

    private func close(_ key: ObjectIdentifier) {
        datagrams.removeValue(forKey: key)
        guard let stream = streams.removeValue(forKey: key) else { return }
        stream.peer?.cancel()
        stream.local.cancel()
    }

    public func stop() {
        queue.async { [self] in
            stopped = true
            finishProbes()
            finishDiscovery()
            listeners.forEach { $0.cancel() }
            listeners.removeAll()
            Array(streams.keys).forEach(close)
            ports.withLock { $0 = nil }
        }
    }
}
