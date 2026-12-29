import Foundation
import Network
import XCTest
@testable import LightCore

final class PeerRouteTests: XCTestCase {
    private let pin = Data(0..<32)
    private let home = URL(string: "https://desk.local:4543")!

    func testDirectRescanKeepsOnlyTheSameIdlePinnedMacBeforeEnrollment() throws {
        let account = try XCTUnwrap(CompanionRelay.account(origin: home, pin: pin))
        let page = PeerRoute.DirectPage(account: account)
        XCTAssertTrue(page.matches(account, awaitingEnrollment: true, idle: true))
        XCTAssertFalse(page.matches(account, awaitingEnrollment: false, idle: true))
        XCTAssertFalse(page.matches(account, awaitingEnrollment: true, idle: false))
        for (origin, root) in [(home, Data(count: 32)), (URL(string: "https://other.local:4543")!, pin),
                               (URL(string: "https://desk.local:4544")!, pin)] {
            let other = try XCTUnwrap(CompanionRelay.account(origin: origin, pin: root))
            XCTAssertFalse(page.matches(other, awaitingEnrollment: true, idle: true))
        }
    }

    func testRefusedListenerCanStartInsideWindowButRetriesStayBounded() {
        let now = DispatchTime.now()
        let window = PeerRoute.ProbeWindow(start: now)
        XCTAssertEqual(window.retry(.posix(.ECONNREFUSED), attempt: 0, at: now), now + .milliseconds(350))
        XCTAssertNil(window.retry(.posix(.ECONNREFUSED), attempt: 4, at: now))
        XCTAssertNil(window.retry(.posix(.ECONNREFUSED), attempt: 1, at: now + 4.6))
        XCTAssertNil(window.retry(.posix(.ENETDOWN), attempt: 0, at: now))
        XCTAssertNil(window.retry(.tls(-9807), attempt: 0, at: now))
    }

    func testWakeOnlyForPairedPage() throws {
        let identity = try XCTUnwrap(PeerRoute.Identity(origin: home, pin: pin))
        let page = identity.endpoint(.page)
        XCTAssertTrue(PeerRoute.recognizes(page, origin: home, scanned: pin, root: nil))
        XCTAssertFalse(PeerRoute.recognizes(page, origin: home, scanned: Data(count: 32), root: nil))
        XCTAssertFalse(PeerRoute.recognizes(identity.endpoint(.call), origin: home, scanned: pin, root: nil))
        XCTAssertFalse(PeerRoute.recognizes(page, origin: home, scanned: nil, root: nil))
    }

    func testLateDiscoveryKeepsPinnedTLSInTheRaceOnlyOnce() {
        let start = DispatchTime.now()
        var window = PeerRoute.ProbeWindow(start: start)
        XCTAssertTrue(window.firstMatch(at: start + 4))
        XCTAssertEqual(window.onTimer(saved: true, at: start + 5), .wait)
        XCTAssertEqual(window.onTimer(saved: true, at: start + 5.5), .wait)
        XCTAssertFalse(window.firstMatch(at: start + 6))
        XCTAssertEqual(window.onTimer(saved: true, at: start + 7), .retry)
    }

    func testEarlyAndExpiredMatchesDoNotExtendTheOriginalWindow() {
        let start = DispatchTime.now()
        var early = PeerRoute.ProbeWindow(start: start)
        XCTAssertTrue(early.firstMatch(at: start + 1))
        XCTAssertFalse(early.firstMatch(at: start + 4))
        XCTAssertEqual(early.deadline, start + 5)
        var expired = PeerRoute.ProbeWindow(start: start)
        XCTAssertFalse(expired.firstMatch(at: start + 5.1))
        XCTAssertEqual(expired.deadline, start + 5)
    }

    func testOnlySilentSavedPairingsSkipTheDirectWebKitRequest() {
        let start = DispatchTime.now()
        var window = PeerRoute.ProbeWindow(start: start)
        XCTAssertEqual(window.onTimer(saved: true, at: start + 4), .wait)
        XCTAssertEqual(window.onTimer(saved: true, at: start + 5), .retry)
        XCTAssertEqual(window.onTimer(saved: false, at: start + 5), .direct)
        // A direct certificate, accepted or refused, still goes through Shell's trust handling.
        window.directAnswered = true
        XCTAssertEqual(window.onTimer(saved: true, at: start + 5), .direct)
    }

    func testUnpinnedAndNonlocalPagesStillGoStraightToWebKit() async throws {
        let unpinned = try await PeerRoute.find(origin: home, scanned: nil, root: nil)
        XCTAssertNil(unpinned)
        let away = try XCTUnwrap(URL(string: "https://desk.example:4543"))
        let nonlocal = try await PeerRoute.find(origin: away, scanned: pin, root: pin)
        XCTAssertNil(nonlocal)
    }

    func testOnlyPinnedLocalOriginsUseTheService() throws {
        let identity = try XCTUnwrap(PeerRoute.Identity(origin: home, pin: pin))
        for service in [PeerRoute.Service.page, .call, .media] {
            XCTAssertEqual(identity.endpoint(service), .service(
                name: "vl-000102030405060708090a0b0c0d0e0f-" + service.rawValue,
                type: "_viventium._tcp", domain: "local.", interface: nil))
        }
        XCTAssertNil(PeerRoute.Identity(origin: home, pin: pin.dropLast()))
        for value in ["http://desk.local", "https://desk.local.test", "https://desk.local/path",
                      "https://desk.local:0", "https://127.0.0.1", "https://desk.local#data"] {
            XCTAssertNil(PeerRoute.Identity(origin: try XCTUnwrap(URL(string: value)), pin: pin), value)
        }
    }

    func testDiscoveryUsesPeerWiFiAndOnlyTheScannedPage() throws {
        let params = PeerRoute.discoveryParameters()
        XCTAssertTrue(params.includePeerToPeer)
        XCTAssertNil(params.requiredInterface)
        for kind in [NWInterface.InterfaceType.loopback, .wiredEthernet, .cellular] {
            XCTAssertTrue(params.prohibitedInterfaceTypes?.contains(kind) == true)
        }
        let identity = try XCTUnwrap(PeerRoute.Identity(origin: home, pin: pin))
        let other = try XCTUnwrap(PeerRoute.Identity(origin: home, pin: Data(repeating: 0x42, count: 32)))
        XCTAssertTrue(identity.isPage(identity.endpoint(.page)))
        XCTAssertFalse(identity.isPage(other.endpoint(.page)))
        XCTAssertFalse(identity.isPage(identity.endpoint(.call)))
        XCTAssertFalse(identity.isPage(identity.endpoint(.media)))
        XCTAssertFalse(identity.isPage(.hostPort(host: "desk.local", port: 4543)))
        let page = identity.prefix + "-page"
        XCTAssertTrue(identity.isPage(.service(name: page, type: "_viventium._tcp.", domain: "local", interface: nil)))
        XCTAssertFalse(identity.isPage(.service(name: page, type: "_other._tcp", domain: "local.", interface: nil)))
        XCTAssertFalse(identity.isPage(.service(name: page, type: "_viventium._tcp", domain: "example.", interface: nil)))
    }

    func testOnlyPairedWebAndAuthenticatedCallAreReachable() throws {
        let identity = try XCTUnwrap(PeerRoute.Identity(origin: home, pin: pin))
        func request(_ address: String, _ signal: UInt16? = nil) -> PeerRoute.Service? {
            let data = Data("CONNECT \(address) HTTP/1.1\r\nHost: \(address)\r\n\r\n".utf8)
            return identity.service(data, signal: signal)
        }
        XCTAssertEqual(request("DESK.local:4543"), .page)
        XCTAssertNil(request("desk.local:7443"))
        XCTAssertEqual(request("desk.local:7443", 7443), .call)
        for other in ["desk.local", "other.local:4543", "desk.local:7881", "127.0.0.1:4543", "desk.local:4543/path"] {
            XCTAssertNil(request(other, 7443), other)
        }
        for invalid in ["GET / HTTP/1.1\r\n\r\n", "CONNECT desk.local:4543 HTTP/1.1\r\n",
                        "CONNECT desk.local:4543 HTTP/1.1\r\n\r\ntrailing", String(repeating: "x", count: 8193)] {
            XCTAssertNil(identity.service(Data(invalid.utf8), signal: 7443))
        }
    }

    func testAuthenticatedPortsMustBeCanonicalAndDistinct() throws {
        let valid = try XCTUnwrap(PeerRoute.Ports("7443,7881", page: 4543))
        XCTAssertEqual(valid.call, 7443)
        XCTAssertEqual(valid.media, 7881)
        for value in ["", "0,7881", "7443,0", "+7443,7881", "7443,0881", "7443,80", "7443,7881,88",
                      "7443,7443", "4543,7881", "7443,4543", "7443,65536", "7443, 7881"] {
            XCTAssertNil(PeerRoute.Ports(value, page: 4543), value)
        }
    }

    func testOptionalDatagramsKeepTheSamePairAndRequireCanonicalPorts() throws {
        let identity = try XCTUnwrap(PeerRoute.Identity(origin: home, pin: pin))
        XCTAssertEqual(identity.endpoint(.datagram), .service(
            name: "vl-000102030405060708090a0b0c0d0e0f-datagram",
            type: "_viventium._udp", domain: "local.", interface: nil))
        XCTAssertFalse(identity.isPage(identity.endpoint(.datagram)))
        XCTAssertNil(try XCTUnwrap(PeerRoute.Ports("7443,7881", page: 4543)).udp)
        XCTAssertEqual(PeerRoute.Ports("7443,7881", page: 4543, udp: "7882")?.udp, 7882)
        for raw in ["0", "53", "7443", "7881", "4543", "07882", "+7882", "-1", "65536", "7882,9", " 7882"] {
            XCTAssertNil(PeerRoute.Ports("7443,7881", page: 4543, udp: raw), raw)
        }
        let options = NWParameters.udp
        PeerRoute.enableWiFi(options)
        XCTAssertTrue(options.includePeerToPeer)
        XCTAssertEqual(Set(options.prohibitedInterfaceTypes ?? []), [.wiredEthernet, .cellular, .loopback])
    }

    func testPeerWiFiDoesNotRequireAnInfrastructureInterface() {
        let parameters = NWParameters.tcp
        PeerRoute.enableWiFi(parameters)
        XCTAssertTrue(parameters.includePeerToPeer)
        XCTAssertEqual(parameters.requiredInterfaceType, .other)
        XCTAssertEqual(Set(parameters.prohibitedInterfaceTypes ?? []), [.wiredEthernet, .cellular, .loopback])
    }
}

extension PeerRouteTests {
    func testOnlyLosingBothLocalCallPathsRequestsAFullRejoin() {
        XCTAssertFalse(PeerRoute.replacingLocalCall([], enrolled: true))
        XCTAssertFalse(PeerRoute.replacingLocalCall([.call, .page], enrolled: true))
        XCTAssertFalse(PeerRoute.replacingLocalCall([.page, .media], enrolled: true))
        XCTAssertFalse(PeerRoute.replacingLocalCall([.call, .media], enrolled: false))
        XCTAssertTrue(PeerRoute.replacingLocalCall([.call, .media], enrolled: true))
        XCTAssertTrue(PeerRoute.replacingLocalCall([.datagram, .call], enrolled: true))
    }

    func testThePageIsCutOnlyWhenNoStreamOfItsRoomIsLeft() {
        let things = (0..<3).map { _ in NSObject() }, ids = things.map(ObjectIdentifier.init)
        let file = ids[0], room = ids[1], newer = ids[2]
        XCTAssertTrue(PeerRoute.cutsPage([file, room], room: [room]))
        XCTAssertFalse(PeerRoute.cutsPage([file], room: []), "a file of the page alone")
        XCTAssertFalse(PeerRoute.cutsPage([file], room: [newer]), "its room already runs over the relay")
        XCTAssertFalse(PeerRoute.cutsPage([file, room], room: [room, newer]), "an old stream of a room that runs another way")
        XCTAssertFalse(PeerRoute.cutsPage([], room: [room]))
        withExtendedLifetime(things) {}
    }
}

extension PeerRouteTests {
    /// A page opened on mobile data comes through the relay, without the Mac's hand-off mark and with no Mac nearby.
    @MainActor func testACallThatBeginsAwayFromTheMacKeepsItsLoopbackBridge() async throws {
        let origin = URL(string: "https://desk.local:4543")!
        let id = try XCTUnwrap(PeerRoute.Identity(origin: origin, pin: Data(0..<32), enrolled: true))
        let route = PeerRoute(id, account: "away")
        defer { route.stop() }
        route.enabled.withLock { $0 = true }
        try await route.prepareVoice("47443,47881")
        let bridge = try XCTUnwrap(route.bridge { _, _ in false })
        XCTAssertEqual(bridge.remote, 47881)
        XCTAssertNotEqual(bridge.local, 47881)
        XCTAssertGreaterThan(bridge.local, 1023)
    }
}
