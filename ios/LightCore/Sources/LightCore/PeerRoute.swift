import Foundation
import Network
import Security
import os

/// An existing app QR already identifies the Mac. Discovery selects a path, never a trust anchor.
/// HTTPS and WSS still terminate at the paired Mac. WebRTC still authenticates media with ICE and DTLS.
public final class PeerRoute: @unchecked Sendable {
    enum Service: String { case page, call, media, datagram }

    struct Identity {
        let host: String
        let page: UInt16
        let prefix: String

        init?(origin: URL, pin: Data, enrolled: Bool = false) {
            guard origin == Address.origin(origin.absoluteString), let host = origin.host,
                  (enrolled || host.hasSuffix(".local")), pin.count == 32,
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
    private var streams = [ObjectIdentifier: (local: NWConnection, peer: NWConnection?, established: Service?)]()
    private var localCallLost: (@Sendable () -> Void)?
    private var checkHandoff: (@Sendable () -> Void)?

    /// This is a physical transport change, distinct from a transient signaling failure.
    public func onLocalCallLoss(_ callback: (@Sendable () -> Void)?, checkHandoff: (@Sendable () -> Void)? = nil) {
        queue.async { [weak self] in
            self?.localCallLost = callback
            self?.checkHandoff = checkHandoff
        }
    }

    /// A file of the page, or an old stream of a room that already runs another way, takes nothing from it. No word would come
    /// that the page is back.
    static func cutsPage(_ gone: Set<ObjectIdentifier>, room: Set<ObjectIdentifier>) -> Bool {
        !room.isEmpty && room.isSubset(of: gone)
    }

    static func replacingLocalCall(_ established: [Service], enrolled: Bool) -> Bool {
        enrolled && established.contains(.call) && (established.contains(.media) || established.contains(.datagram))
    }
    private var stopped = false
    init(_ id: Identity, account: String? = nil) {
        self.id = id
        self.account = account
    }

    // A pinned page keeps its loopback proxy when it enrolls and across network changes.
    // Ordinary streams use a new path only before their first byte. An opted-in native
    // stream keeps its authenticated upstream and acknowledges positions on both carriers.
    private let account: String?
    private let localOnly = OSAllocatedUnfairLock(initialState: false)
    private var directPage = false
    private var pageRoom = Set<ObjectIdentifier>()  // (the streams that carry the page's own room, by either way)
    private let onPageCut = OSAllocatedUnfairLock<(@Sendable () -> Void)?>(initialState: nil)
    /// The page's room went with the Wi-Fi: it is out of it until it says it is back.
    public func pageCut(_ told: @escaping @Sendable () -> Void) { onPageCut.withLock { $0 = told } }
    let enabled = OSAllocatedUnfairLock(initialState: false)
    private var startMonitoring: (() -> Void)?
    public var usesCompanion: Bool { account != nil && !localOnly.withLock { $0 } }
    var canRelay: Bool { usesCompanion && enabled.withLock { $0 } }
    public var awaitingEnrollment: Bool { usesCompanion && !canRelay }

    // Preserve the ordinary direct-page retry through Nearby on a Mac without relay support.
    @MainActor public var usesPeerRoute: Bool {
        queue.sync { account == nil || canRelay || localChoice?.direct == false }
    }
    private let callPort = OSAllocatedUnfairLock<NWEndpoint.Port?>(initialState: nil)
    private var direct = false
    private var monitor: NWPathMonitor?
    private var revokeObserver: NSObjectProtocol?
    private var generation = 0
    private var probeTask: Task<Void, Never>?
    private var localChoice: PeerRoute?
    private var checkingLocal = true
    private var retryProbe: (() -> Void)?
    private var retryAt = DispatchTime.distantFuture
    private var opening = [ObjectIdentifier: (service: Service, proxy: Bool)]()
    private var pipes = [ObjectIdentifier: WirePipe]()
    private var spares = [(service: Service, pipe: WirePipe)]()
    private var shown = true  // (the app is in front)
    private var handoffs = [ObjectIdentifier: HandoffFlow]()
    private var privateMedia: UInt16?
    private var handsOff = false  // (the Mac says so only on a page loaded at home, never through the relay)
    private var verifyHandoff: (@Sendable (SecTrust, String) -> Bool)?

    /// Scope the candidate to the native Room. The web page keeps its own ICE choices.
    /// A call that begins away from the Mac needs it as well: ordinary WebRTC leaves the loopback interface out,
    /// and the listener need not be within reach of a mobile address.
    @MainActor public func beginContinuity(trusts: @escaping @Sendable (SecTrust, String) -> Bool)
        -> (remote: UInt16, local: UInt16)? {
        guard let account, CompanionRelay.credential(account) != nil else { return nil }
        return bridge(trusts)
    }

    func bridge(_ trusts: @escaping @Sendable (SecTrust, String) -> Bool) -> (remote: UInt16, local: UInt16)? {
        queue.sync {
            guard !stopped, canRelay, handsOff || localChoice == nil,
                  let port = privateMedia, let media = ports.withLock({ $0?.media }) else { return nil }
            verifyHandoff = trusts
            warm(.media, 1)  // (on its way while the call's room opens)
            return (media, port)
        }
    }

    @MainActor public func endContinuity() {
        queue.sync {
            verifyHandoff = nil
            Array(handoffs.keys).forEach(close)
            dropSpares(shown ? .media : nil)  // (away from the app iOS stops it, and a stream kept until then is dead)
            warm(.call, 1)
        }
    }

    /// Away from the Mac each stream takes half a second or more to open, and one asked for after the other held the page
    /// for seconds. The first ones open together with the app, and one for a call stands ready while the page is in front.
    private func warm(_ service: Service, _ count: Int) {
        guard !stopped, shown, canRelay, !checkingLocal, localChoice == nil, let account,
              let config = CompanionRelay.credential(account) else { return }
        for _ in 0 ..< max(0, count - spares.count { $0.service == service }) {
            let pipe = WirePipe(service, local: nil, proxy: false, config: config, queue: queue) {}
            pipe.finishes { [weak self, weak pipe] in
                guard let self, let pipe else { return }
                spares.removeAll { $0.pipe === pipe }
                pipe.stop()
                // One the Mac let stand is opened again. A Mac that hangs up on a silent stream is not called all the time.
                if service == .call, pipe.age > 60 { warm(.call, 1) }
            }
            spares.append((service, pipe))
            pipe.start()
            queue.asyncAfter(deadline: .now() + 12) { [weak self, weak pipe] in
                guard let self, let pipe, service != .call || !pipe.opened,
                      spares.contains(where: { $0.pipe === pipe }) else { return }
                spares.removeAll { $0.pipe === pipe }
                pipe.stop()
            }
        }
    }

    private func warm() {
        guard ports.withLock({ $0 == nil }) else { return warm(.call, 1) }
        warm(.page, 6)  // (the page is still to come: what it opens until it is in its room)
        warm(.call, 3)
    }

    private func dropSpares(_ service: Service? = nil) {
        let gone = spares.filter { service == nil || $0.service == service }
        spares.removeAll { service == nil || $0.service == service }
        gone.forEach { $0.pipe.stop() }
    }

    /// iOS ends the streams of an app it stops. Back in front they are opened anew, before the page asks.
    public func inFront(_ now: Bool) {
        queue.async { [weak self] in
            guard let self, shown != now else { return }
            shown = now
            if now { warm(.call, 2) } else if verifyHandoff == nil { dropSpares() }
        }
    }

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

    enum Start: Equatable {
        case local, enrolled, refuse
        init(stored: Bool, pairing: Bool, forced: Bool) {
            // A fresh QR must reach the Mac locally, even if this same Mac was enrolled before.
            if stored && !pairing { self = .enrolled }
            else { self = forced ? .refuse : .local }
        }
    }

    /// Whether `find` comes back at once, whether the Mac is there or not: this iPhone has the Mac's other way in already.
    public static func atOnce(origin: URL, scanned: Data?, root: Data?) -> Bool {
        (scanned ?? root.map(TrustPin.digest)).flatMap { CompanionRelay.account(origin: origin, pin: $0) }
            .flatMap(CompanionRelay.credential) != nil
    }

    public static func find(origin: URL, scanned: Data?, root: Data?,
                            preferNearby: Bool = false, pairing: Bool = false,
                            observe: @escaping @Sendable (String) -> Void = { _ in }) async throws -> PeerRoute? {
        let pin = scanned ?? root.map(TrustPin.digest)
        let account = pin.flatMap { CompanionRelay.account(origin: origin, pin: $0) }
        let stored = !pairing && account.flatMap(CompanionRelay.credential) != nil
        let start = Start(stored: stored, pairing: pairing, forced: CompanionRelay.forced)
        if start == .refuse {
            CompanionRelay.note("enrollment-unavailable")
            throw RelayError.notTheDoor
        }
        guard let pin, let account, let id = Identity(origin: origin, pin: pin, enrolled: start == .enrolled)
        else { observe("not a paired local origin"); return nil }

        // Keep the full cold discovery window before enrollment. A nil result here still passes
        // the original direct certificate challenge to WebKit, including a refused certificate.
        let first: PeerRoute?
        if start == .local {
            guard let selected = try await findLocal(id: id, scanned: scanned, root: root,
                                                     preferNearby: preferNearby, observe: observe) else { return nil }
            first = selected
        } else { first = nil }
        let route = PeerRoute(id, account: account)
        do {
            let call = try await route.listen(.any, web: false, fixed: .call)
            route.callPort.withLock { $0 = call }
            try Task.checkCancellation()
            route.queue.async { [route] in
                if let first {
                    route.localChoice = first
                    route.checkingLocal = false
                    route.startMonitoring = { [weak route] in
                        route?.watch(scanned: scanned, root: root, preferNearby: preferNearby)
                    }
                } else {
                    route.watch(scanned: scanned, root: root, preferNearby: preferNearby)
                }
            }
            observe(first == nil ? "companion proxy ready" : "local proxy ready")
            return route
        } catch {
            first?.stop()
            route.stop()
            throw error
        }
    }

    /// The same page calls this after its local room joined and its authenticated enrollment completed.
    /// A fresh pairing cannot activate a stale credential before that point.
    public func enrollmentUpdated() {
        queue.async { [weak self] in
            guard let self, !stopped, usesCompanion, let account, ports.withLock({ $0 != nil }),
                  CompanionRelay.credential(account) != nil else { return }
            enabled.withLock { $0 = true }
            startMonitoring?()
            startMonitoring = nil
        }
    }

    /// Only race pinned TLS handshakes. Never race pairing requests.
    private static func findLocal(id: Identity, scanned: Data?, root: Data?, preferNearby: Bool,
                                  observe: @escaping @Sendable (String) -> Void) async throws -> PeerRoute? {
        guard let page = NWEndpoint.Port(rawValue: id.page) else { throw RelayError.notTheDoor }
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
                        route.direct = !peer
                        result.resume(.success(page))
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

    /// Only a verified local page can win the initial head start. A cellular path skips discovery.
    /// Keep the same page and its draft mounted when WebKit or LiveKit reconnects later.
    private func watch(scanned: Data?, root: Data?, preferNearby: Bool) {
        guard let account, !stopped else { return }
        enabled.withLock { $0 = true }
        revokeObserver = NotificationCenter.default.addObserver(forName: CompanionRelay.revoked,
                                                               object: nil, queue: nil) { [weak self] notice in
            guard notice.object as? String == account else { return }
            self?.queue.async { [weak self] in
                guard let self else { return }
                enabled.withLock { $0 = false }
                dropSpares()
                Array(pipes.keys).forEach(close)
                verifyHandoff = nil
                Array(handoffs.keys).forEach(close)
            }
        }
        if CompanionRelay.forced {
            CompanionRelay.note("require-cellular")
            finishCheck()
            return
        }
        let paths = NWPathMonitor()
        monitor = paths
        paths.pathUpdateHandler = { [weak self] path in
            guard let self, !stopped, usesCompanion else { return }
            let cellular = path.usesInterfaceType(.cellular) && !path.usesInterfaceType(.wifi)
            generation += 1
            // Enrollment need not disturb an already working local connection. A peer Wi-Fi
            // session can be live even while the default internet path is cellular.
            if generation == 1, let choice = localChoice, !cellular || !choice.direct { return }
            directPage = false
            probeTask?.cancel()
            probeTask = nil
            localChoice?.stop()
            localChoice = nil
            retryProbe = nil
            dropSpares()
            if cellular {
                // If both the native signal socket and the old media path
                // are being retired, start the SDK's replacement immediately.
                // The web page, a lone socket and an existing relay stay independent.
                for flow in Array(handoffs.values) { flow.cellularBecamePrimary() }
                var paths = streams.values.compactMap { $0.established }
                if handoffs.values.contains(where: { $0.isSignal }) { paths.append(.call) }
                if handoffs.values.contains(where: { $0.isMedia }) {
                    // A surviving ICE socket can be a spare. Let the actual
                    // subscriber verify this one-way move, once per call.
                    checkHandoff?()
                    checkHandoff = nil
                } else if Self.replacingLocalCall(paths, enrolled: canRelay) {
                    localCallLost?()
                }
                let gone = Set(streams.filter { $0.value.peer != nil && self.opening[$0.key] == nil }.keys)
                let cut = Self.cutsPage(gone, room: pageRoom)
                for key in Array(streams.keys) where streams[key]?.peer != nil {
                    if gone.contains(key) { close(key) } else { openWire(key) }
                }
                if cut { onPageCut.withLock { $0 }?() }
                finishCheck()
                return
            }
            if path.usesInterfaceType(.wifi) {
                for flow in handoffs.values { flow.wifiReturned() }
            }
            retryProbe = { [weak self] in
                self?.checkLocal(scanned: scanned, root: root, preferNearby: preferNearby)
            }
            retryProbe?()
        }
        paths.start(queue: queue)
    }

    /// The Mac was seen at home: looked for there now, not at the next turn (checkLocal looks every 30 s).
    public func lookAgain() {
        queue.async { [weak self] in
            guard let self, !stopped, localChoice == nil else { return }
            retryProbe?()
        }
    }

    private func checkLocal(scanned: Data?, root: Data?, preferNearby: Bool) {
        guard !stopped, probeTask == nil else { return }
        let epoch = generation
        checkingLocal = true
        retryAt = .now() + 30
        // One shared grace interval per network. Never add this delay to each page resource.
        queue.asyncAfter(deadline: .now() + .milliseconds(250)) { [weak self] in
            guard let self, generation == epoch else { return }
            finishCheck()
        }
        probeTask = Task { [weak self, id] in
            let result = try? await PeerRoute.findLocal(id: id, scanned: scanned, root: root,
                                                        preferNearby: preferNearby, observe: { _ in })
            guard let self, !Task.isCancelled else { result?.stop(); return }
            queue.async { [weak self] in
                guard let self, !stopped, generation == epoch else { result?.stop(); return }
                probeTask = nil
                localChoice = result
                finishCheck()
            }
        }
    }

    private func finishCheck() {
        checkingLocal = false
        if localChoice != nil {
            dropSpares()  // (found at home after all)
        } else if generation < 3 {
            warm()
        } else {
            // (a network that comes and goes: the relay takes only so many new streams from one iPhone)
            queue.asyncAfter(deadline: .now() + .milliseconds(500)) { [weak self, generation] in
                if let self, self.generation == generation { warm(.call, 1) }
            }
        }
        for key in Array(opening.keys) where streams[key]?.peer == nil { routeStream(key) }
    }

    private func routeStream(_ key: ObjectIdentifier) {
        guard let request = opening[key] else { return }
        guard let choice = localChoice else {
            if !checkingLocal { openWire(key) }
            return
        }
        let endpoint: NWEndpoint
        if choice.direct {
            let ports = self.ports.withLock { $0 }
            let number: UInt16?
            switch request.service {
            case .page: number = id.page
            case .call: number = ports?.call
            case .media: number = ports?.media
            case .datagram: number = ports?.udp
            }
            guard let number, let port = NWEndpoint.Port(rawValue: number) else { return close(key) }
            endpoint = .hostPort(host: NWEndpoint.Host(id.host), port: port)
        } else {
            endpoint = choice.destination(request.service)
        }
        openLocal(key, request.service, proxy: request.proxy, endpoint: endpoint)
    }

    private func openWire(_ key: ObjectIdentifier) {
        guard let request = opening.removeValue(forKey: key), let local = streams[key]?.local else { return }
        streams[key]?.peer?.cancel()
        streams[key]?.peer = nil
        // Look it up for each new stream. A removed or rotated key cannot be used for a later reconnect.
        if request.service == .page { directPage = false }
        guard canRelay, request.service != .datagram, let account, let credential = CompanionRelay.credential(account)
        else { return close(key) }
        if request.proxy, request.service == .call { pageRoom.insert(key) }
        let finished: @Sendable () -> Void = { [weak self, weak local] in
            guard let self, let local, streams[key]?.local === local else { return }
            close(key)
        }
        if let at = spares.firstIndex(where: { $0.service == request.service }) {
            let pipe = spares.remove(at: at).pipe
            pipes[key] = pipe
            pipe.carry(local, proxy: request.proxy, finished: finished)
            if request.service == .call { warm(.call, 1) }
            return
        }
        let pipe = WirePipe(request.service, local: local, proxy: request.proxy, config: credential, queue: queue,
                            finished: finished)
        pipes[key] = pipe
        pipe.start()
    }

    /// Proof from this app session only. The account covers the exact host, port and full root pin.
    public struct DirectPage: Sendable {
        let account: String

        func matches(_ current: String, awaitingEnrollment: Bool, idle: Bool) -> Bool {
            awaitingEnrollment && idle && current == account
        }
    }

    /// A Mac which turned off relay access may stop sending the voice header. Only a pinned
    /// direct page may return to ordinary LAN handling. The caller must clear the WebKit proxy.
    /// Missing data never authorizes a new port or credential and never relaxes a forced test.
    @MainActor public func resumeDirectPage(rescanning previous: DirectPage?) -> DirectPage? {
        guard !CompanionRelay.forced, let account else { return nil }
        let page = DirectPage(account: account)
        if !usesCompanion { return page }
        guard ports.withLock({ $0 == nil }) else { return nil }
        return queue.sync {
            guard !stopped, localChoice?.direct == true, pipes.isEmpty else { return nil }
            // WebKit can reuse its existing connection for a new code. Require a fresh direct
            // TLS probe above even when no socket reached this attempt's loopback listener.
            guard directPage || previous?.matches(account, awaitingEnrollment: awaitingEnrollment,
                                                  idle: streams.isEmpty && opening.isEmpty) == true else { return nil }
            localOnly.withLock { $0 = true }
            startMonitoring = nil
            monitor?.cancel()
            monitor = nil
            retryProbe = nil
            return page
        }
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
        if !CompanionRelay.forced { config.matchDomains = [id.host] }
        config.allowFailover = false
        return config
    }

    /// Only an authenticated main-page response can supply ports. Open the ICE TCP listener before
    /// WebKit starts a room. Keep normal UDP and any already working local path available to LiveKit.
    @MainActor public func prepareVoice(_ header: String, udp: String? = nil, handoff: Bool = false) async throws {
        guard let current = Ports(header, page: id.page, udp: udp),
              let media = NWEndpoint.Port(rawValue: current.media) else { throw RelayError.notTheDoor }
        if handoff { queue.sync { handsOff = true } }
        if usesCompanion, queue.sync(execute: { privateMedia == nil }),
           let bound = try? await listen(.any, web: false, fixed: .media) {
            queue.sync { privateMedia = bound.rawValue }
        }
        if let opened = ports.withLock({ $0 }) {
            // The optional service can leave without invalidating the paired TCP route.
            guard opened.call == current.call, opened.media == current.media else { throw RelayError.notTheDoor }
            return
        }
        // Keep older Macs on their existing transport. A local UDP bind failure must not disable TCP.
        if !CompanionRelay.forced, let raw = current.udp, let port = NWEndpoint.Port(rawValue: raw) {
            _ = try? await listen(port, web: false, udp: true)
        }
        _ = try await listen(media, web: false)
        ports.withLock { $0 = current }
    }

    func signaling(for door: URL) -> NWEndpoint? {
        guard door.scheme == "wss", door.host?.lowercased() == id.host,
              let call = ports.withLock({ $0?.call }), door.port ?? 443 == Int(call) else { return nil }
        if usesCompanion {
            return callPort.withLock { $0.map { .hostPort(host: .ipv4(.loopback), port: $0) } }
        }
        return destination(.call)
    }

    private func listen(_ port: NWEndpoint.Port, web: Bool, udp: Bool = false,
                        fixed: Service? = nil) async throws -> NWEndpoint.Port {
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
                streams[key] = (local, nil, nil)
                local.stateUpdateHandler = { [weak self] state in
                    switch state {
                    case .failed, .cancelled: self?.close(key)
                    default: break
                    }
                }
                local.start(queue: queue)
                queue.asyncAfter(deadline: .now() + (canRelay ? 15 : 8)) { [weak self, weak local] in
                    guard let self, let local, let stream = streams[key], stream.local === local,
                          stream.peer?.state != .ready, pipes[key]?.opened != true,
                          handoffs[key]?.established != true else { return }
                    close(key)
                }
                if web { readHeader(key, Data()) }
                else if let fixed { connectNative(key, fixed) }
                else { connect(key, udp ? .datagram : .media) }
            }
            listener.start(queue: queue)
            queue.asyncAfter(deadline: .now() + 3) { opened.resume(.failure(RelayError.closed)) }
        }
        guard let bound = try await opened.value else { throw RelayError.closed }
        return bound
    }

    private func connectNative(_ key: ObjectIdentifier, _ service: Service) {
        guard let local = streams[key]?.local else { return }
        if service == .media, verifyHandoff == nil { return close(key) }
        guard let verifyHandoff, canRelay, let account, let choice = localChoice,
              handoffs.count < 6, let raw = ports.withLock({ $0?.call }),
              let port = NWEndpoint.Port(rawValue: raw), let config = CompanionRelay.credential(account)
        else { return connect(key, service) }
        let flow = HandoffFlow(service, local: local, name: id.host, config: config, queue: queue,
                               trusts: verifyHandoff) { [weak self, weak local] established in
            guard let self, let local, streams[key]?.local === local else { return }
            handoffs.removeValue(forKey: key)
            // Only pre-auth failures leave the local stream untouched.
            if established { close(key) } else { connect(key, service) }
        }
        handoffs[key] = flow
        let endpoint = choice.direct ? NWEndpoint.hostPort(host: .init(id.host), port: port) : choice.destination(.call)
        flow.start(endpoint: endpoint)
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
                connect(key, service, proxy: true)
            } else { close(key) }
        }
    }

    private func connect(_ key: ObjectIdentifier, _ service: Service, proxy: Bool = false) {
        if localOnly.withLock({ $0 }) {
            guard proxy, service == .page, let port = NWEndpoint.Port(rawValue: id.page) else { return close(key) }
            return openLocal(key, service, proxy: true, endpoint: .hostPort(host: .init(id.host), port: port))
        }
        guard usesCompanion else { return openLocal(key, service, proxy: proxy, endpoint: destination(service)) }
        if localChoice == nil, .now() >= retryAt { retryProbe?() }
        opening[key] = (service, proxy)
        routeStream(key)
    }

    private func openLocal(_ key: ObjectIdentifier, _ service: Service, proxy: Bool, endpoint: NWEndpoint) {
        guard let local = streams[key]?.local else { return }
        let options = service == .datagram ? NWParameters.udp : NWParameters.tcp
        if case .service = endpoint { Self.enableWiFi(options) }
        else {
            options.prohibitedInterfaceTypes = [.cellular, .loopback]
        }
        let peer = NWConnection(to: endpoint, using: options)
        streams[key]?.peer = peer
        peer.stateUpdateHandler = { [weak self, weak peer] state in
            guard let self, let peer, streams[key]?.peer === peer else { return }
            switch state {
            case .ready:
                opening.removeValue(forKey: key)
                if !proxy { streams[key]?.established = service } else if service == .call { pageRoom.insert(key) }
                if service == .page, case .hostPort = endpoint { directPage = true }
                if proxy {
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
            case .failed, .cancelled:
                if opening[key] != nil { openWire(key) } else { close(key) }
            default: break
            }
        }
        if canRelay {
            // Fall back only before the first byte. TLS, ICE and reconnects remain owned by the caller.
            queue.asyncAfter(deadline: .now() + .milliseconds(700)) { [weak self, weak peer] in
                guard let self, let peer, streams[key]?.peer === peer, opening[key] != nil else { return }
                openWire(key)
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
        pageRoom.remove(key)
        opening.removeValue(forKey: key)
        pipes.removeValue(forKey: key)?.stop()
        handoffs.removeValue(forKey: key)?.stop()
        stream.peer?.cancel()
        stream.local.cancel()
    }

    public func stop() {
        queue.async { [self] in
            stopped = true
            localCallLost = nil
            checkHandoff = nil
            verifyHandoff = nil
            startMonitoring = nil
            dropSpares()
            finishProbes()
            finishDiscovery()
            listeners.forEach { $0.cancel() }
            listeners.removeAll()
            Array(streams.keys).forEach(close)
            ports.withLock { $0 = nil }
            callPort.withLock { $0 = nil }
            probeTask?.cancel()
            probeTask = nil
            localChoice?.stop()
            localChoice = nil
            monitor?.cancel()
            monitor = nil
            if let revokeObserver { NotificationCenter.default.removeObserver(revokeObserver) }
            revokeObserver = nil
        }
    }
}
