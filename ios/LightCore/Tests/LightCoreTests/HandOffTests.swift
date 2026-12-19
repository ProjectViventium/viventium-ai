import Foundation
import XCTest
@testable import LightCore

/// What the app takes from the page's bridge, and the address the person types: synthetic names and tokens only.
final class HandOffTests: XCTestCase {
    let paired = URL(string: "https://test-mac.local:9443")!
    let page = URL(string: "https://test-mac.local:9443")!
    let said: [String: Any] = ["serverUrl": "wss://test-mac.local:9444", "token": "synthetic.token.value", "mode": "wing"]

    func accept(_ body: Any, from origin: URL? = nil, mainFrame: Bool = true) -> Result<CallHandOff, HandOffRefusal> {
        HandOff.accept(body, from: origin ?? page, mainFrame: mainFrame, paired: paired)
    }

    func testTheCallDoorOnThePagesOwnMacIsTaken() {
        XCTAssertEqual(accept(said), .success(CallHandOff(serverURL: URL(string: "wss://test-mac.local:9444")!,
                                                           token: "synthetic.token.value", mode: "wing")))
    }

    func testWithoutAModeItIsStillTaken() {
        var bare = said
        bare["mode"] = nil
        XCTAssertEqual(try? accept(bare).get().mode, .some(nil))
    }

    func testNotOverWssIsRefused() {
        var plain = said
        plain["serverUrl"] = "ws://test-mac.local:9444"
        XCTAssertEqual(accept(plain), .failure(.notSecure))
        plain["serverUrl"] = "https://test-mac.local:9444"
        XCTAssertEqual(accept(plain), .failure(.notSecure))
    }

    func testAnotherMacIsRefused() {
        var elsewhere = said
        elsewhere["serverUrl"] = "wss://other.example:9444"
        XCTAssertEqual(accept(elsewhere), .failure(.notThisMac))
        elsewhere["serverUrl"] = "wss://someone@\(paired.host!):9444"
        XCTAssertEqual(accept(elsewhere), .failure(.notSecure))
    }

    func testOnlyThePairedPagesMainFrameIsHeard() {
        XCTAssertEqual(accept(said, mainFrame: false), .failure(.notThePage))
        XCTAssertEqual(accept(said, from: URL(string: "https://other.example:9443")!), .failure(.notThePage))
        XCTAssertEqual(accept(said, from: URL(string: "https://test-mac.local:9444")!), .failure(.notThePage))
        XCTAssertEqual(accept(said, from: URL(string: "http://test-mac.local:9443")!), .failure(.notThePage))
    }

    func testAnythingElseIsRefused() {
        XCTAssertEqual(accept("call"), .failure(.malformed))
        XCTAssertEqual(accept(["serverUrl": "wss://test-mac.local:9444"]), .failure(.malformed))
        XCTAssertEqual(accept(["serverUrl": "wss://test-mac.local:9444", "token": 42]), .failure(.malformed))
        XCTAssertEqual(accept(["serverUrl": "wss://test-mac.local:9444", "token": ""]), .failure(.malformed))
        XCTAssertEqual(accept(["serverUrl": "wss://test-mac.local:9444", "token": String(repeating: "x", count: 9000)]),
                       .failure(.malformed))
        XCTAssertEqual(accept(["serverUrl": "wss://test-mac.local:9444", "token": "t", "mode": ""]), .failure(.malformed))
    }

    func testTheTypedAddressKeepsOnlyAnHttpsOrigin() {
        XCTAssertEqual(Address.origin("https://Test-Mac.local:9443/"), URL(string: "https://test-mac.local:9443"))
        XCTAssertEqual(Address.origin("  test-mac.local:9443 "), URL(string: "https://test-mac.local:9443"))
        XCTAssertEqual(Address.origin("https://test-mac.local:9443/pair?x=1#y"), URL(string: "https://test-mac.local:9443"))
        XCTAssertNil(Address.origin("http://test-mac.local:9443"))
        XCTAssertNil(Address.origin("https://someone@\(paired.host!):9443"))
        XCTAssertNil(Address.origin(""))
    }

    func testTheCallDoorIsTheSameMacOnAnotherPort() {
        XCTAssertTrue(Address.sameMac(URL(string: "wss://TEST-MAC.local:9444")!, paired))
        XCTAssertFalse(Address.sameMac(URL(string: "wss://test-mac.local.example:9444")!, paired))
    }
}

extension HandOffTests {
    func testTheScannedCodeCarriesTheRoot() {
        let hex = String(repeating: "0a", count: 32)
        XCTAssertEqual(Address.scannedRoot("https://m.local:3443/pair#code=ABCD2345&root=\(hex)"), Data(repeating: 10, count: 32))
        XCTAssertEqual(Address.scannedRoot("https://m.local:3443/pair#code=ABCD2345&root=\(hex.uppercased())"),
                       Data(repeating: 10, count: 32))
        XCTAssertNil(Address.scannedRoot("https://m.local:3443/pair#code=ABCD2345"))
        XCTAssertNil(Address.scannedRoot("https://m.local:3443/pair#code=ABCD2345&root=\(hex.dropLast(2))"))
        XCTAssertNil(Address.scannedRoot("https://m.local:3443/pair#code=ABCD2345&root=\(hex.dropLast(2))zz"))
        XCTAssertNil(Address.scannedRoot("m.local:3443"))
    }
    func testTheAppsOwnLinkIsTheSameDoor() {
        let hex = String(repeating: "0a", count: 32)
        let link = "viventium://Test-Mac.local:3443/pair#code=ABCD2345&root=\(hex)"
        XCTAssertEqual(Address.https(link), "https://Test-Mac.local:3443/pair#code=ABCD2345&root=\(hex)")
        XCTAssertEqual(Address.origin(link), URL(string: "https://test-mac.local:3443"))
        XCTAssertEqual(Address.scannedRoot(link), Data(repeating: 10, count: 32))
        XCTAssertEqual(Address.https("https://m.local:3443/pair"), "https://m.local:3443/pair")
        XCTAssertNil(Address.origin("viventium-other://m.local:3443"))
        XCTAssertNil(Address.origin("ftp://m.local:3443"))
    }
}

