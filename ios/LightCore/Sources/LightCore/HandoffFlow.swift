import Foundation
import Network
import Security
import CryptoKit

/// One native signal or ICE stream. Only the paired Mac can terminate either outer TLS
/// connection. The relay transports ciphertext. The local socket and Mac upstream stay open.
/// All callbacks run on PeerRoute's serial queue.
final class HandoffFlow: @unchecked Sendable {
    private let queue: DispatchQueue
    private let service: PeerRoute.Service
    private let local: NWConnection
    private let config: CompanionRelay.Credential
    private let name: String
    private let trusts: @Sendable (SecTrust, String) -> Bool
    private let finished: @Sendable (Bool) -> Void
    private let id = Data((0..<32).map { _ in UInt8.random(in: .min ... .max) })
    private var lan: NWConnection?
    private var attempt = 0
    private var listener: NWListener?
    private var bridge: NWConnection?
    private var pipe: WirePipe?
    private var remote: NWConnection?
    private var ready = false
    private var switched = false
    private var waiting = false
    private var stopped = false
    private var reading = false
    private var retries = 0
    private var timer = false
    private var probing: UInt64?
    private var checkingRelay = false
    private var replacedAt: UInt64?
    private var stream = CallStream()
    private(set) var established = false
    // The broker can retain a dead TCP leg after the phone has lost it.
    // A replacement must prove it saw that exact attachment's challenge.
    // These values never leave this flow, except inside pinned TLS.
    private var confirmed: Data?
    private var offered: Data?
    private var recovery: DispatchTime?
    private var lastStandbyLoss: DispatchTime?
    private var active: NWConnection? { switched ? (ready ? remote : nil) : lan }

    init(_ service: PeerRoute.Service, local: NWConnection, name: String,
         config: CompanionRelay.Credential, queue: DispatchQueue,
         trusts: @escaping @Sendable (SecTrust, String) -> Bool,
         finished: @escaping @Sendable (Bool) -> Void) {
        self.service = service
        self.local = local
        self.name = name
        self.config = config
        self.queue = queue
        self.trusts = trusts
        self.finished = finished
    }

    var isSignal: Bool { established && service == .call }
    var isMedia: Bool { established && service == .media }

    func start(endpoint: NWEndpoint) {
        let peer = Relay.outbound(to: endpoint, name: name, queue: queue, handoff: true, wifi: true, trusts: trusts)
        lan = peer
        startTLS(peer, backup: false)
        queue.asyncAfter(deadline: .now() + .milliseconds(850)) { [weak self] in
            guard let self, !established, !stopped else { return }
            finish()
        }
    }

    private func owns(_ peer: NWConnection) -> Bool { !stopped && (peer === lan || peer === remote) }

    private func startTLS(_ peer: NWConnection, backup: Bool) {
        peer.stateUpdateHandler = { [weak self, weak peer] state in
            guard let self, let peer, owns(peer) else { return }
            switch state {
            case .ready:
                guard backup || peer.currentPath?.usesInterfaceType(.wifi) == true,
                      let meta = peer.metadata(definition: NWProtocolTLS.definition) as? NWProtocolTLS.Metadata,
                      let alpn = sec_protocol_metadata_get_negotiated_protocol(meta.securityProtocolMetadata),
                      String(cString: alpn) == CallStream.alpn else { return failed(peer) }
                authenticate(peer, backup: backup)
            case .failed, .cancelled: failed(peer)
            case .waiting where established && peer === active: failed(peer)
            default: break
            }
        }
        peer.viabilityUpdateHandler = { [weak self, weak peer] viable in
            guard !viable, let self, let peer, owns(peer), peer === lan, established, ready else { return }
            switchPath()
        }
        peer.start(queue: queue)
    }

    private func authenticate(_ peer: NWConnection, backup: Bool) {
        read(peer, 32) { flow, nonce in
            // If the prior reply was lost the Mac may already have rotated.
            // Normal attach cannot evict a live socket on any version.
            let previous = backup ? flow.replacementProof() : nil
            let role: UInt8 = !backup ? 0 : previous == nil ? 1 : 2
            var request = Data([flow.service == .call ? 1 : 2, role]) + flow.id
            if let previous { request.append(previous) }
            if backup { flow.offered = nonce }
            let message = Data(CallStream.alpn.utf8) + Data([0]) + nonce + request
            guard let proof = try? flow.config.signing.signature(for: message) else { return flow.failed(peer) }
            flow.write(peer, request + proof)
            flow.read(peer, 1) { flow, response in
                guard response.first == 1 else { return flow.failed(peer) }
                let path = backup ? "cellular" : "wifi"
                CompanionRelay.note("handoff \(flow.service.rawValue) ready interface=\(path)")
                if backup {
                    flow.confirmed = nonce
                    flow.offered = nil
                    flow.ready = true
                    flow.retries = 0
                    if flow.switched {
                        flow.recovery = nil
                        CompanionRelay.note("handoff \(flow.service.rawValue) reattached")
                        flow.promote(peer)
                    } else if flow.waiting { flow.switchPath() }
                } else {
                    flow.established = true
                    flow.receiveLocal()
                    flow.prepareBackup()
                }
                flow.readFrame(peer)
            }
        }
    }

    private func replacementProof() -> Data? {
        guard offered != nil else { return confirmed }
        switch retries % 3 {
        case 2: return offered
        case 0: return nil
        default: return confirmed ?? offered
        }
    }

    // The loopback bridge applies the same pinned TLS check inside the existing cellular
    // WebSocket. No local endpoint, address or destination is supplied by the broker.
    private func prepareBackup() {
        guard !stopped, remote == nil, listener == nil else { return }
        attempt += 1
        let generation = attempt
        let params = NWParameters.tcp
        params.requiredLocalEndpoint = .hostPort(host: .ipv4(.loopback), port: .any)
        guard let server = try? NWListener(using: params) else { return lostBackup() }
        listener = server
        server.stateUpdateHandler = { [weak self, weak server] state in
            guard let self, let server, !stopped, listener === server else { return }
            switch state {
            case .ready:
                guard let port = server.port else { return lostBackup() }
                let endpoint = NWEndpoint.hostPort(host: .ipv4(.loopback), port: port)
                let peer = Relay.outbound(to: endpoint, name: name, queue: queue, handoff: true, trusts: trusts)
                remote = peer
                startTLS(peer, backup: true)
            case .failed, .cancelled: lostBackup()
            default: break
            }
        }
        server.newConnectionHandler = { [weak self, weak server] inbound in
            guard let self, let server, !stopped, listener === server, bridge == nil,
                  case let .hostPort(.ipv4(host), _) = inbound.endpoint, host.rawValue == IPv4Address.loopback.rawValue
            else { inbound.cancel(); return }
            listener = nil
            server.cancel()
            bridge = inbound
            inbound.start(queue: queue)
            pipe = WirePipe(.call, local: inbound, proxy: false, config: config, queue: queue, cellularOnly: true) {
                [weak self, weak inbound] in
                guard let self, let inbound, !stopped, bridge === inbound else { return }
                lostBackup()
            }
            pipe?.start()
        }
        server.start(queue: queue)
        queue.asyncAfter(deadline: .now() + 8) { [weak self] in
            guard let self, !stopped, !ready, !switched, generation == attempt, listener != nil || remote != nil else { return }
            lostBackup()
        }
    }

    private func clearBackup() {
        checkingRelay = false
        ready = false
        probing = nil
        pipe?.stop()
        pipe = nil
        bridge?.cancel()
        bridge = nil
        listener?.cancel()
        listener = nil
        remote?.cancel()
        remote = nil
    }

    private func lostBackup() {
        guard !stopped else { return }
        if ready, !switched { lastStandbyLoss = .now() }
        clearBackup()
        retries += 1
        // The OS can report an idle socket as ready until its first real write.
        // Preserve the existing local stream through a bounded, authenticated
        // re-attachment. Never open a new upstream for partially delivered data.
        if switched, recovery == nil {
            let deadline = DispatchTime.now() + 3
            recovery = deadline
            queue.asyncAfter(deadline: deadline) { [weak self] in
                guard let self, !stopped, recovery == deadline else { return }
                finish()
            }
        }
        let delay = switched || (waiting && lan == nil)
            ? DispatchTimeInterval.milliseconds(retries == 1 ? 0 : 200)
            : .seconds(1 << min(retries, 5))
        let generation = attempt
        queue.asyncAfter(deadline: .now() + delay) { [weak self] in
            guard let self, !stopped, generation == attempt else { return }
            prepareBackup()
        }
    }

    // A default-path notification can arrive while the existing local peer is
    // still reachable. Only retire it without a standby on actual socket loss.
    func wifiReturned() {
        if lan != nil { waiting = false }
    }

    func cellularBecamePrimary() {
        guard !stopped, !switched else { return }
        if ready { switchPath() }
        else if established { waiting = true; prepareBackup() }
    }

    private func switchPath() {
        guard !stopped, !switched else { return }
        guard established else { return finish() }
        guard ready, let peer = remote else {
            guard lan == nil else { return }
            waiting = true
            prepareBackup()
            // A previously authenticated standby can reset just before the LAN
            // socket. Give that ordered pair of events the same reattach window.
            let recentlyLost = lastStandbyLoss.map { $0 + 3 >= .now() } ?? false
            queue.asyncAfter(deadline: .now() + (recentlyLost ? 3 : 1)) { [weak self] in
                guard let self, !stopped, !switched else { return }
                finish()
            }
            return
        }
        switched = true
        CompanionRelay.note("handoff \(service.rawValue) promoted up=\(stream.sent) down=\(stream.received)")
        promote(peer)
        lan?.cancel()
        lan = nil
    }

    private func promote(_ peer: NWConnection) {
        write(peer, CallStream.Frame(0, CallStream.promote).bytes)
        write(peer, stream.ack)
        stream.replay { self.write(peer, $0) }
        watchProgress()
        receiveLocal()
    }

    private func failed(_ peer: NWConnection) {
        guard owns(peer) else { return }
        if peer === remote { return lostBackup() }
        lan = nil
        peer.cancel()
        switchPath()
    }

    private func finish() {
        guard !stopped else { return }
        stop()
        finished(established)
    }

    func stop() {
        guard !stopped else { return }
        stopped = true
        CompanionRelay.note("handoff \(service.rawValue) stop cellular=\(switched) up=\(stream.sent) down=\(stream.received)")
        if established {
            active?.send(content: CallStream.Frame(stream.sent, CallStream.end).bytes, completion: .idempotent)
        }
        lan?.cancel()
        lan = nil
        clearBackup()
    }


    private func write(_ peer: NWConnection, _ bytes: Data) {
        peer.send(content: bytes, completion: .contentProcessed { [weak self, weak peer] error in
            guard error != nil, let self, let peer else { return }
            failed(peer)
        })
    }

    private func read(_ peer: NWConnection, _ length: Int,
                      _ done: @escaping @Sendable (HandoffFlow, Data) -> Void) {
        peer.receive(minimumIncompleteLength: length, maximumLength: length) { [weak self, weak peer] data, _, _, error in
            guard let self, let peer, owns(peer) else { return }
            guard error == nil, let data, data.count == length else { return failed(peer) }
            done(self, data)
        }
    }

    private func readFrame(_ peer: NWConnection) {
        guard owns(peer) else { return }
        read(peer, 12) { flow, header in
            guard let frame = CallStream.Frame(header) else { return flow.failed(peer) }
            switch frame.count {
            case 0:
                let prior = flow.stream.acknowledged
                guard flow.stream.confirm(frame.offset) else { return flow.failed(peer) }
                if frame.offset > prior {
                    if flow.probing != nil, peer === flow.remote { flow.switchPath() }
                    flow.probing = nil
                    // A replacement can acknowledge only part of a full
                    // window. There need not be another local write.
                    flow.watchProgress()
                }
                flow.receiveLocal()
                flow.readFrame(peer)
            case CallStream.end:
                guard frame.offset == flow.stream.received else { return flow.failed(peer) }
                flow.finish()
            case CallStream.promote: flow.failed(peer)
            default:
                flow.read(peer, Int(frame.count)) { flow, data in
                    guard let bytes = flow.stream.accept(offset: frame.offset, bytes: data) else {
                        return flow.failed(peer)
                    }
                    if bytes.isEmpty {
                        flow.write(peer, flow.stream.ack)
                        return flow.readFrame(peer)
                    }
                    if peer === flow.remote { flow.switchPath() }
                    let ack = flow.stream.ack
                    flow.local.send(content: bytes, completion: .contentProcessed { [weak flow] error in
                        guard let flow, !flow.stopped else { return }
                        guard error == nil else { return flow.finish() }
                        guard flow.owns(peer) else { return }
                        flow.write(peer, ack)
                        flow.readFrame(peer)
                    })
                }
            }
        }
    }

    private func receiveLocal() {
        guard !stopped, !reading, active != nil, stream.capacity > 0 else { return }
        reading = true
        local.receive(minimumIncompleteLength: 1, maximumLength: stream.capacity) { [weak self] data, _, eof, error in
            guard let self, !stopped else { return }
            reading = false
            guard error == nil, let data, let packet = stream.send(data) else { return finish() }
            if let peer = active { write(peer, packet) }
            if eof { return finish() }
            watchProgress()
            receiveLocal()
        }
    }

    // TCP can remain ready while neither application receives a byte.
    // Confirm a stall before spending the existing signed reattach. Leave
    // room inside the Mac's five-second deadline for the new TLS handshake.
    private func watchRelay(_ peer: NWConnection, afterProbe: Bool = false) {
        // Inbound traffic can keep flowing while our uplink is stuck.
        // Only an advancing acknowledgement proves outbound delivery.
        let prior = stream.acknowledged
        guard !checkingRelay, stream.inFlight, replacedAt != prior else { return }
        checkingRelay = true
        queue.asyncAfter(deadline: .now() + .milliseconds(600)) { [weak self, weak peer] in
            guard let self, let peer, !stopped, ready, remote === peer else { return }
            checkingRelay = false
            guard let byte = stream.probe(ifUnchanged: prior) else { return watchProgress() }
            if afterProbe {
                // One retry per stalled position, including a silent replacement.
                replacedAt = prior
                lostBackup()
            } else {
                write(peer, byte)
                watchRelay(peer, afterProbe: true)
            }
        }
    }

    private func watchProgress() {
        guard !stopped, stream.inFlight else { return }
        if switched {
            if ready, let peer = remote { watchRelay(peer) }
            return
        }
        guard !timer else { return }
        timer = true
        let prior = stream.acknowledged
        queue.asyncAfter(deadline: .now() + .milliseconds(250)) { [weak self] in
            guard let self, !stopped, !switched else { return }
            timer = false
            // A delayed ACK alone does not prove the other carrier still works.
            // Keep LAN alive until the backup actually acknowledges the probe.
            if stream.inFlight, stream.acknowledged == prior, probing == nil, ready, let peer = remote {
                probing = prior
                stream.replay { self.write(peer, $0) }
            }
            watchProgress()
        }
    }
}
