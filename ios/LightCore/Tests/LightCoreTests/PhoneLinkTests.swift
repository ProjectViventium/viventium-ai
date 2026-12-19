import Foundation
import XCTest
@testable import LightCore

final class PhoneLinkTests: XCTestCase {
    let first = "https://companion.example:3443/pair#code=SAMPLE23&root=" + String(repeating: "1b", count: 32)
    let home = URL(string: "https://desk.local:3443")!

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
