import Foundation
import XCTest
@testable import LightCore

final class PhoneLinkTests: XCTestCase {
    let first = "https://companion.example:3443/pair#code=SAMPLE23&root=" + String(repeating: "1b", count: 32)
    let home = URL(string: "https://desk.local:3443")!

    func testCameraOnlyTakesAPairingCode() {
        let code = "desk.local:3443/pair#code=ABCD2345"
        let pin = "&root=" + String(repeating: "1b", count: 32)
        XCTAssertTrue(PhoneLink.isScan("viventium://" + code + pin + "&home=desk.local"))
        XCTAssertTrue(PhoneLink.isScan("https://" + code))
        for other in ["https://example.org", "https://example.org/news#code=ABCD2345", "hello",
                      "http://" + code, "https://someone@" + code, "viventium://desk.local/pair",
                      "https://" + code + "&code=ABCD2345", "https://" + code + "&root=12",
                      "https://" + code + pin + pin, "https://desk.local/pair#code=ABCD"] {
            XCTAssertFalse(PhoneLink.isScan(other))
        }
    }

    func testChatTransitionSpendsTheCodeBeforeEitherRouteRetries() throws {
        let away = try XCTUnwrap(Address.origin(first))
        let page = away.appendingPathComponent("pair")
        XCTAssertTrue(PhoneLink.entersChat(from: page, to: away, on: away))
        XCTAssertTrue(PhoneLink.entersChat(from: page, to: away.appendingPathComponent(""), on: away))
        XCTAssertFalse(PhoneLink.entersChat(from: page, to: home, on: away))
        XCTAssertFalse(PhoneLink.entersChat(from: page, to: page, on: away))
        XCTAssertFalse(PhoneLink.entersChat(from: nil, to: away, on: away))
        XCTAssertFalse(PhoneLink.entersChat(from: away, to: away, on: away))
        XCTAssertFalse(PhoneLink.entersChat(from: page, to: URL(string: "https://companion.example:3444/")!, on: away))
        XCTAssertEqual(PhoneLink.request(nil, on: home, pinned: true), home)
    }

    func testPrivateScanAndCallKeepTheExactSingleLabel() throws {
        let payload = "viventium://desk-2:3443/pair#code=SAMPLE23&root=" + String(repeating: "1b", count: 32) + "&home=desk.local"
        let link = try XCTUnwrap(URL(string: Address.https(payload)))
        let origin = try XCTUnwrap(Address.origin(payload))
        XCTAssertEqual(origin, URL(string: "https://desk-2:3443"))
        XCTAssertEqual(PhoneLink.homeHint(in: link), home)
        XCTAssertEqual(PhoneLink.request(link, on: origin, pinned: true), link)
        XCTAssertEqual(PhoneLink.request(link, on: home, pinned: true).fragment, link.fragment)
        let body = ["serverUrl": "wss://desk-2:7443", "token": "synthetic"]
        let call = try HandOff.accept(body, from: origin, mainFrame: true, paired: origin).get()
        XCTAssertEqual(call.serverURL.host, "desk-2")
        XCTAssertEqual(HandOff.accept(body, from: home, mainFrame: true, paired: origin), .failure(.notThePage))
        let other = ["serverUrl": "wss://desk-2.example.test:7443", "token": "synthetic"]
        XCTAssertEqual(HandOff.accept(other, from: origin, mainFrame: true, paired: origin), .failure(.notThisMac))
    }

    func testScanCarriesOnlyTheHomeName() throws {
        let link = try XCTUnwrap(URL(string: first + "&home=Desk.local"))
        XCTAssertEqual(PhoneLink.homeHint(in: link), home)
        XCTAssertEqual(PhoneLink.request(link, on: Address.origin(first)!, pinned: true), link)
        let retried = PhoneLink.request(link, on: home, pinned: true)
        XCTAssertEqual(retried.host, home.host)
        XCTAssertEqual(retried.port, home.port)
        XCTAssertEqual(retried.path, "/pair")
        XCTAssertEqual(retried.fragment, link.fragment)
        XCTAssertNil(PhoneLink.homeHint(in: retried))
        XCTAssertEqual(PhoneLink.request(nil, on: home, pinned: true), home)
    }

    func testLegacyCodesAndInvalidHints() {
        for name in ["", ".local", "desk.other", "x.desk.local", "-desk.local", "desk-.local",
                     "one%40two.local", "x:42.local", "x%2Fpath.local", String(repeating: "x", count: 64) + ".local"] {
            XCTAssertNil(PhoneLink.homeHint(in: URL(string: first + "&home=" + name)!))
        }
        let old = URL(string: "https://desk.example:3443/pair#code=SAMPLE23&home=desk.local")!
        XCTAssertNil(PhoneLink.homeHint(in: old))
        XCTAssertEqual(PhoneLink.request(old, on: home, pinned: false), home)
        XCTAssertNil(PhoneLink.homeHint(in: URL(string: first)!))
    }

    func testNeverCarriesOtherRequestsOrChangesPort() {
        let other = URL(string: first.replacingOccurrences(of: "/pair", with: "/settings"))!
        XCTAssertEqual(PhoneLink.request(other, on: home, pinned: true), home)
        let link = URL(string: first)!
        let different = URL(string: "https://desk.local:4043")!
        XCTAssertEqual(PhoneLink.request(link, on: different, pinned: true), different)
    }
}
