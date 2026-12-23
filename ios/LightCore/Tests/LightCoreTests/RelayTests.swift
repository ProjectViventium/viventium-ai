import Foundation
import Network
import os
import Security
import XCTest
@testable import LightCore

#if os(macOS)
/// Test the relay on macOS with a TLS endpoint matching call/phone.py (a server certificate and its
/// root, both presented), the relay in front of it, and a plain client on the loopback as LiveKit would be. The door's
/// identity stays in memory (never in this Mac's keychain).
extension TrustPinTests {
    func testTheRelayCarriesTheCallToTheScannedRoot() async throws {
        let his = try root("his")
        let door = try Door(folder: work.appendingPathComponent("his"))
        let relay = try await Relay.start(to: URL(string: "wss://\(Self.host):\(door.port)/rtc?x=1")!, reach: "127.0.0.1") { trust in
            TrustPin.decide(trust, host: Self.host, pinned: nil, scanned: TrustPin.digest(self.der(his.root))).isTrusted
        }
        defer { relay.stop() }
        XCTAssertEqual(relay.url.scheme, "ws")
        XCTAssertEqual(relay.url.host, "127.0.0.1")
        XCTAssertEqual(relay.url.path, "/rtc")
        XCTAssertEqual(relay.url.query, "x=1")
        let heard = await Client.say("hello", to: relay.url)
        XCTAssertEqual(heard, "hello")
        door.stop()
    }

    func testTheRelayRefusesAnotherRoot() async throws {
        let his = try root("his")
        _ = try root("other")  // (the same name, another root: the Mac's new one, or someone else's)
        let door = try Door(folder: work.appendingPathComponent("other"))
        let relay = try await Relay.start(to: URL(string: "wss://\(Self.host):\(door.port)")!, reach: "127.0.0.1") { trust in
            TrustPin.decide(trust, host: Self.host, pinned: nil, scanned: TrustPin.digest(self.der(his.root))).isTrusted
        }
        defer { relay.stop() }
        let heard = await Client.say("hello", to: relay.url)
        XCTAssertEqual(heard, "", "closed, with nothing back, through a refused root (nil: it hung)")
        XCTAssertEqual(door.received, 0, "nothing reached the door")
        door.stop()
    }

    func testTheRelayRefusesTheWrongNameAndUsesTheOtherUnderTheSamePin() async throws {
        let his = try root("his")
        let digest = TrustPin.digest(der(his.root))
        let door = try Door(folder: work.appendingPathComponent("his"))
        defer { door.stop() }
        let seen = OSAllocatedUnfairLock(initialState: [String]())
        let relay = try await Relay.start(to: URL(string: "wss://\(Self.host):\(door.port)/rtc")!,
                                          alternate: "elsewhere.example", preferAlternate: true, reach: "127.0.0.1") { trust, host in
            seen.withLock { $0.append(host) }
            return TrustPin.decide(trust, host: host, pinned: nil, scanned: digest).isTrusted
        }
        defer { relay.stop() }
        let answer = await Client.say("one", to: relay.url)
        XCTAssertEqual(answer, "one")
        XCTAssertEqual(seen.withLock { $0 }, ["elsewhere.example", Self.host])
        XCTAssertEqual(door.received, 3)
    }

    func testNewSignalUsesCurrentRouteAndNeverReplaysAnOldStream() async throws {
        let away = "desk-2"
        let his = try root("dual", aliases: ["desk-2.example.test", away])
        let digest = TrustPin.digest(der(his.root))
        let trust = try presented(his)
        XCTAssertTrue(TrustPin.decide(trust, host: away, pinned: nil, scanned: digest).isTrusted)
        XCTAssertTrue(TrustPin.alsoNames(Self.host, trust: trust, root: der(his.root)))
        XCTAssertFalse(TrustPin.alsoNames("other", trust: trust, root: der(his.root)))
        let door = try Door(folder: work.appendingPathComponent("dual"))
        defer { door.stop() }
        let allowed = OSAllocatedUnfairLock(initialState: away)
        let relay = try await Relay.start(to: URL(string: "wss://\(Self.host):\(door.port)/rtc")!,
                                          alternate: away, preferAlternate: true, reach: "127.0.0.1") { trust, host in
            allowed.withLock { $0 == host } && TrustPin.decide(trust, host: host, pinned: nil, scanned: digest).isTrusted
        }
        defer { relay.stop() }
        let first = await Client.say("first", to: relay.url)
        XCTAssertEqual(first, "first")
        allowed.withLock { $0 = Self.host }
        let next = await Client.say("second", to: relay.url)
        XCTAssertEqual(next, "second")
        allowed.withLock { $0 = "" }
        let refused = await Client.say("neither", to: relay.url)
        XCTAssertEqual(refused, "")
        XCTAssertEqual(door.received, "firstsecond".utf8.count)
    }

    /// Ending a call sends one last message and closes at once. The Mac must hear it: without it the old call stays in the
    /// room for its whole grace time, and the next Talk, Quiet or Listen is refused.
    func testTheLastWordsReachTheMacWhenTheCallEnds() async throws {
        let his = try root("goodbye")
        let door = try Door(folder: work.appendingPathComponent("goodbye"))
        defer { door.stop() }
        let bye = String(repeating: "bye", count: 100)
        for call in 1...10 {
            let relay = try await Relay.start(to: URL(string: "wss://\(Self.host):\(door.port)/rtc")!, reach: "127.0.0.1") { trust in
                TrustPin.decide(trust, host: Self.host, pinned: nil, scanned: TrustPin.digest(self.der(his.root))).isTrusted
            }
            await Client.sayAndLeave("hello", then: bye, to: relay.url) { relay.stop() }
            let whole = call * ("hello".utf8.count + bye.utf8.count)
            for _ in 0..<100 where door.received < whole { try await Task.sleep(for: .milliseconds(20)) }
            XCTAssertEqual(door.received, whole, "call \(call)")
            guard door.received == whole else { return }
        }
    }

    /// A Mac that never answers the goodbye does not keep the relay's connections open.
    func testAnEndedCallClosesEvenWhenNobodyHangsUp() async throws {
        let his = try root("silent")
        let door = try Door(folder: work.appendingPathComponent("silent"))
        defer { door.stop() }
        let relay = try await Relay.start(to: URL(string: "wss://\(Self.host):\(door.port)/rtc")!, reach: "127.0.0.1") { trust in
            TrustPin.decide(trust, host: Self.host, pinned: nil, scanned: TrustPin.digest(self.der(his.root))).isTrusted
        }
        let url = relay.url
        let one = await Client.stay("hello", to: url)
        relay.stop()
        let late = await Client.say("late", to: url)
        XCTAssertNotEqual(late, "late")  // (nothing new is taken after the end)
        let closed = await Client.closes(one, within: 3)
        XCTAssertTrue(closed)
    }

    func testTheRelayGivesUpWhenHisMacIsOutOfReach() async throws {
        let his = try root("his")
        // (192.0.2.1, kept for documentation: nothing ever answers, so the way to the Mac hangs while it tries; LiveKit's
        // request must not stay queued for later)
        let relay = try await Relay.start(to: URL(string: "wss://\(Self.host):7843/rtc")!, reach: "192.0.2.1") { trust in
            TrustPin.decide(trust, host: Self.host, pinned: nil, scanned: TrustPin.digest(self.der(his.root))).isTrusted
        }
        defer { relay.stop() }
        let heard = await Client.say("hello", to: relay.url)
        XCTAssertEqual(heard, "", "closed within the relay's limit, before LiveKit's own (nil: it stayed open)")
    }

    func testTheRelayOnlyTakesTheCallDoor() async {
        do {
            _ = try await Relay.start(to: URL(string: "ws://\(Self.host):7443")!) { _ in true }
            XCTFail("a plain ws door is not his call door")
        } catch {
            XCTAssertEqual(error as? RelayError, .notTheDoor)
        }
    }
}

/// A TLS echo door on the loopback, with a door certificate and its root from `folder` (TrustPinTests.root).
private final class Door: @unchecked Sendable {
    private(set) var port: UInt16 = 0
    private let listener: NWListener
    private let lock = NSLock()
    private var count = 0
    var received: Int { lock.withLock { count } }

    init(folder: URL) throws {
        let run = Process()
        run.executableURL = URL(fileURLWithPath: "/usr/bin/openssl")
        run.arguments = ["pkcs12", "-export", "-inkey", "doors.key", "-in", "doors.crt", "-certfile", "root.crt",
                         "-out", "doors.p12", "-passout", "pass:test"]
        run.currentDirectoryURL = folder
        run.standardOutput = FileHandle.nullDevice
        run.standardError = FileHandle.nullDevice
        try run.run()
        run.waitUntilExit()
        guard #available(macOS 15, *) else { throw XCTSkip("an identity kept in memory needs macOS 15") }
        let p12 = try Data(contentsOf: folder.appendingPathComponent("doors.p12"))
        var items: CFArray?
        let options = [kSecImportExportPassphrase: "test", kSecImportToMemoryOnly: true] as [CFString: Any]
        guard SecPKCS12Import(p12 as CFData, options as CFDictionary, &items) == errSecSuccess,
              let first = (items as? [[CFString: Any]])?.first,
              let identity = first[kSecImportItemIdentity].map({ $0 as! SecIdentity }) else { throw XCTSkip("no identity") }
        let chain = (first[kSecImportItemCertChain] as? [SecCertificate]) ?? []
        let tls = NWProtocolTLS.Options()
        sec_protocol_options_set_local_identity(tls.securityProtocolOptions,
                                                sec_identity_create_with_certificates(identity, chain as CFArray)!)
        let params = NWParameters(tls: tls, tcp: .init())
        params.requiredLocalEndpoint = .hostPort(host: .ipv4(.loopback), port: .any)
        listener = try NWListener(using: params)
        let queue = DispatchQueue(label: "test.door")
        let ready = DispatchSemaphore(value: 0)
        listener.stateUpdateHandler = { if case .ready = $0 { ready.signal() } }
        listener.newConnectionHandler = { [weak self] one in
            one.start(queue: queue)
            self?.echo(one)
        }
        listener.start(queue: queue)
        guard ready.wait(timeout: .now() + 5) == .success, let bound = listener.port else { throw XCTSkip("no door") }
        port = bound.rawValue
    }

    private func echo(_ one: NWConnection) {
        one.receive(minimumIncompleteLength: 1, maximumLength: 1024) { [weak self] data, _, complete, error in
            if let data, !data.isEmpty {
                self?.lock.withLock { self?.count += data.count }
                one.send(content: data, completion: .idempotent)
            }
            if !complete, error == nil { self?.echo(one) }
        }
    }

    func stop() { listener.cancel() }
}

/// LiveKit's side, played plainly: a TCP connection to the loopback door, one message, what comes back within 5 s
/// ("" when it closed with nothing, nil when nothing happened at all).
private enum Client {
    /// Say `text`, hear it back, then say `last` and end the call the moment it is handed over, as the app does.
    static func sayAndLeave(_ text: String, then last: String, to url: URL, end: @escaping @Sendable () -> Void) async {
        let one = await stay(text, to: url)
        await withCheckedContinuation { (next: CheckedContinuation<Void, Never>) in
            one.send(content: Data(last.utf8), completion: .contentProcessed { _ in
                end()
                next.resume()
            })
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.25) { one.cancel() }  // (the voice library's own wait)
    }

    /// Say `text`, hear it back, and keep the connection.
    static func stay(_ text: String, to url: URL) async -> NWConnection {
        let one = NWConnection(host: .init(url.host!), port: .init(integerLiteral: UInt16(url.port!)), using: .tcp)
        one.start(queue: DispatchQueue(label: "test.stay"))
        one.send(content: Data(text.utf8), completion: .idempotent)
        await withCheckedContinuation { (next: CheckedContinuation<Void, Never>) in
            one.receive(minimumIncompleteLength: text.utf8.count, maximumLength: 1024) { _, _, _, _ in next.resume() }
        }
        return one
    }

    static func closes(_ one: NWConnection, within seconds: Double) async -> Bool {
        let opened = Relay.Opened()
        one.receive(minimumIncompleteLength: 1, maximumLength: 1024) { data, _, complete, error in
            if data?.isEmpty ?? true, complete || error != nil { opened.resume(.success(1)) }
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + seconds) { opened.resume(.success(nil)) }
        return (try? await opened.value) != nil
    }

    static func say(_ text: String, to url: URL) async -> String? {
        let one = NWConnection(host: .init(url.host!), port: .init(integerLiteral: UInt16(url.port!)), using: .tcp)
        let queue = DispatchQueue(label: "test.client")
        one.start(queue: queue)
        one.send(content: Data(text.utf8), completion: .idempotent)
        defer { one.cancel() }
        return await withCheckedContinuation { next in
            let once = Once()
            let finish: @Sendable (String?) -> Void = { heard in
                if once.first() { next.resume(returning: heard) }
            }
            one.receive(minimumIncompleteLength: text.utf8.count, maximumLength: 1024) { data, _, _, _ in
                finish(data.map { String(decoding: $0, as: UTF8.self) } ?? "")
            }
            queue.asyncAfter(deadline: .now() + 5) { finish(nil) }
        }
    }
}

private final class Once: @unchecked Sendable {
    private let lock = NSLock()
    private var done = false
    func first() -> Bool { lock.withLock { defer { done = true }; return !done } }
}
#endif
