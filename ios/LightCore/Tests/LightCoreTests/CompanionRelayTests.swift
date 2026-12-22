import CryptoKit
import Foundation
import Network
import XCTest
@testable import LightCore

final class CompanionRelayTests: XCTestCase {
    private let host = "relay.example.com"
    private let home = URL(string: "https://desk.local:4543")!
    private let pin = Data(0..<32)
    private let mac = String(repeating: "af", count: 32)

    private func descriptor(relay: String = "wss://relay.example.com", route: String? = nil,
                            key: String? = nil) throws -> Data {
        let signing = key ?? CompanionRelay.hex(Curve25519.Signing.PrivateKey().rawRepresentation)
        let json = ["relay": relay, "mac": route ?? mac, "key": signing]
        return try JSONSerialization.data(withJSONObject: json)
    }

    func testFirstEnrollmentAndFreshScansRequireLocalDiscovery() {
        XCTAssertEqual(PeerRoute.Start(stored: false, pairing: false, forced: false), .local)
        XCTAssertEqual(PeerRoute.Start(stored: false, pairing: true, forced: false), .local)
        XCTAssertEqual(PeerRoute.Start(stored: true, pairing: true, forced: false), .local)
        XCTAssertEqual(PeerRoute.Start(stored: true, pairing: false, forced: false), .enrolled)
        for stored in [true, false] {
            XCTAssertEqual(PeerRoute.Start(stored: stored, pairing: true, forced: true), .refuse)
        }
        XCTAssertEqual(PeerRoute.Start(stored: false, pairing: false, forced: true), .refuse)
        XCTAssertEqual(PeerRoute.Start(stored: true, pairing: false, forced: true), .enrolled)
    }

    func testFreshScansDoNotBootstrapUnpinnedOrNonlocalProxies() async throws {
        let unpinned = try await PeerRoute.find(origin: home, scanned: nil, root: nil, pairing: true)
        XCTAssertNil(unpinned)
        let alias = try XCTUnwrap(URL(string: "https://desk.example:4543"))
        let nonlocal = try await PeerRoute.find(origin: alias, scanned: pin, root: nil, pairing: true)
        XCTAssertNil(nonlocal)
    }

    func testAccountBoundToExactOriginAndRootDigest() throws {
        let root = Data(repeating: 1, count: 128)
        let digest = TrustPin.digest(root)
        let account = try XCTUnwrap(CompanionRelay.account(origin: home, pin: digest))
        XCTAssertEqual(account.count, 64)
        XCTAssertEqual(account, CompanionRelay.account(origin: home, pin: TrustPin.digest(root)))
        XCTAssertNotEqual(account, CompanionRelay.account(origin: home, pin: pin))
        XCTAssertNotEqual(account, CompanionRelay.account(origin: URL(string: "https://desk.local:4544")!, pin: digest))
        XCTAssertNotEqual(account, CompanionRelay.account(origin: URL(string: "https://desk2.local:4543")!, pin: digest))
        XCTAssertNil(CompanionRelay.account(origin: home, pin: root))
        for url in ["http://desk.local", "https://user:@desk.local", "https://desk.local:0",
                    "https://desk.local/path", "https://desk.local?q", "https://desk.local#fragment"] {
            XCTAssertNil(CompanionRelay.account(origin: URL(string: url)!, pin: digest))
        }
    }

    func testOnlyExplicitDisableRemovesARecord() throws {
        XCTAssertNil(try CompanionRelay.Credential.parse(Data(#"{"disabled":true}"#.utf8)))
        for invalid in [#"{"disabled":false}"#, #"{"disabled":1}"#, #"{"disabled":true,"key":"x"}"#, "{}", "[]", ""] {
            XCTAssertThrowsError(try CompanionRelay.Credential.parse(Data(invalid.utf8)))
        }
        let valid = try XCTUnwrap(CompanionRelay.Credential.parse(descriptor()))
        XCTAssertEqual(valid.url.absoluteString, "wss://\(host)/\(mac)/phone")
        XCTAssertThrowsError(try CompanionRelay.Credential.parse(descriptor(route: mac.uppercased())))
        XCTAssertThrowsError(try CompanionRelay.Credential.parse(descriptor(key: mac.uppercased())))
        XCTAssertThrowsError(try CompanionRelay.Credential.parse(descriptor(route: String(mac.dropLast()))))
        XCTAssertThrowsError(try CompanionRelay.Credential.parse(descriptor(key: String(mac.dropLast()))))
        XCTAssertThrowsError(try CompanionRelay.Credential.parse(Data(count: 2049)))
    }

    func testBarePublicDNSOnly() throws {
        for target in ["ws://relay.example.com", "https://relay.example.com", "wss://relay.example.com:443",
                       "wss://relay.example.com/", "wss://relay.example.com?q", "wss://relay.example.com#x",
                       "wss://user:@relay.example.com", "wss://relay.example.com/phone", "wss://relay.example.com.",
                       "wss://127.0.0.1", "wss://[::1]", "wss://localhost", "wss://10.0.0.1", "wss://relay.local",
                       "wss://192.0.2.1", "wss://relay.internal", "wss://a..com", "wss://-x.com",
                       "wss://foo-.com", "wss://relay.example%2ecom", "wss://relay.lan", "wss://relay.localhost"] {
            XCTAssertThrowsError(try CompanionRelay.Credential.parse(descriptor(relay: target)), target)
        }
    }

    func testNoPrivateAddressAfterResolution() {
        for value in ["0.0.0.0", "10.1.2.3", "100.64.0.1", "127.0.0.1", "169.254.1.2", "172.16.0.4",
                      "192.168.0.2", "192.0.2.1", "198.18.0.1", "224.0.0.1", "255.255.255.255",
                      "::1", "::", "fc00::1", "fe80::1", "2001:db8::1", "::ffff:192.168.0.1", "64:ff9b::a00:1"] {
            XCTAssertFalse(CompanionRelay.Credential.publicAddress(.init(value)), value)
        }
        for value in ["8.8.8.8", "2606:4700:4700::1111", "64:ff9b::808:808"] {
            XCTAssertTrue(CompanionRelay.Credential.publicAddress(.init(value)), value)
        }
    }

    func testOnlyThreeAuthenticatedServices() throws {
        let key = Curve25519.Signing.PrivateKey()
        let data = try descriptor(key: CompanionRelay.hex(key.rawRepresentation))
        let config = try XCTUnwrap(CompanionRelay.Credential.parse(data))
        let nonce = String(repeating: "e5", count: 32)
        for service in [PeerRoute.Service.page, .call, .media] {
            let reply = try XCTUnwrap(config.reply(nonce, service))
            let prefix = "open \(service.rawValue) "
            XCTAssertTrue(reply.hasPrefix(prefix))
            let proof = reply.dropFirst(prefix.count)
            XCTAssertEqual(proof.count, 128)
            let signature = try Data(stride(from: 0, to: proof.count, by: 2).map {
                try XCTUnwrap(UInt8(proof.dropFirst($0).prefix(2), radix: 16))
            })
            XCTAssertTrue(reply == prefix + CompanionRelay.hex(signature))
            let body = Data("viv-proof-v1 \(nonce) \(service.rawValue)".utf8)
            XCTAssertTrue(key.publicKey.isValidSignature(signature, for: body))
            XCTAssertFalse(key.publicKey.isValidSignature(signature, for: body + Data([0])))
        }
        XCTAssertNil(config.reply(nonce, .datagram))
        for malformed in [nonce + "\n", String(nonce.dropLast()), nonce.uppercased(), String(repeating: "z", count: 64)] {
            XCTAssertNil(config.reply(malformed, .media))
        }
    }

    func testActualParametersForAutomaticAndForcedRoutes() throws {
        let config = try XCTUnwrap(CompanionRelay.Credential.parse(descriptor()))
        for forced in [true, false] {
            let params = config.parameters(cellularOnly: forced, limit: 32768)
            XCTAssertEqual(params.requiredInterfaceType, forced ? .cellular : .other)
            XCTAssertEqual(Set(params.prohibitedInterfaceTypes ?? []), forced ? [.loopback, .wifi, .wiredEthernet] : [.loopback])
            XCTAssertTrue(params.preferNoProxies)
            XCTAssertTrue(params.defaultProtocolStack.applicationProtocols.first is NWProtocolWebSocket.Options)
            XCTAssertNil(CompanionRelay.Credential.interface(nil, cellularOnly: forced))
        }
        #if os(macOS)
        XCTAssertFalse(CompanionRelay.forced)
        #endif
    }
}
