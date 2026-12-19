import Foundation
import Security
import XCTest
@testable import LightCore

#if os(macOS)  // (the certificates are made with /usr/bin/openssl, which only the Mac has; on a phone the bench adds a root)
/// The app's pin on the Mac's doors, on a Mac with no phone: synthetic roots and door certificates made the way
/// call/phone.py makes them (a root that may sign only one name, a door certificate of 800 days), with the phone's own
/// trusted roots played by a stand-in.
final class TrustPinTests: XCTestCase {
    static let host = "test-mac.local"
    var work: URL!

    override func setUpWithError() throws {
        work = FileManager.default.temporaryDirectory.appendingPathComponent("lightcore-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: work, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: work)
    }

    // -- What the tests are made of --

    func openssl(_ args: [String], in folder: URL) throws {
        let run = Process()
        run.executableURL = URL(fileURLWithPath: "/usr/bin/openssl")
        run.arguments = args
        run.currentDirectoryURL = folder
        run.standardOutput = FileHandle.nullDevice
        run.standardError = FileHandle.nullDevice
        try run.run()
        run.waitUntilExit()
        XCTAssertEqual(run.terminationStatus, 0, "openssl \(args.first ?? "")")
    }

    func certificate(_ file: URL) throws -> SecCertificate {
        let pem = try String(contentsOf: file, encoding: .utf8)
        let body = pem.components(separatedBy: "\n").filter { !$0.hasPrefix("-----") }.joined()
        let der = try XCTUnwrap(Data(base64Encoded: body))
        return try XCTUnwrap(SecCertificateCreateWithData(nil, der as CFData))
    }

    /// A root for `host` (its name constraints as call/phone.py root_settings), and a door certificate it signs for
    /// `signs` (the root's own name unless a test says otherwise).
    func root(_ name: String, for host: String = host, signs: String = host,
              aliases: [String] = []) throws -> (root: SecCertificate, door: SecCertificate) {
        let folder = work.appendingPathComponent(name)
        let constraints = aliases.map { "permitted;DNS:\($0),excluded;DNS:.\($0)," }.joined()
        let names = aliases.map { ",DNS:\($0)" }.joined()
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try """
        [req]
        distinguished_name = dn
        prompt = no
        x509_extensions = ext
        [dn]
        CN = Viventium on test-mac
        O = Viventium AI
        [ext]
        basicConstraints = critical,CA:TRUE,pathlen:0
        keyUsage = critical,keyCertSign,cRLSign
        subjectKeyIdentifier = hash
        nameConstraints = critical,\(constraints)permitted;DNS:\(host),excluded;DNS:.\(host),excluded;IP:0.0.0.0/0.0.0.0,excluded;IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0

        """.write(to: folder.appendingPathComponent("root.cnf"), atomically: true, encoding: .utf8)
        try """
        [req]
        distinguished_name = dn
        prompt = no
        [dn]
        CN = \(signs)
        [ext]
        basicConstraints = critical,CA:FALSE
        keyUsage = critical,digitalSignature,keyEncipherment
        extendedKeyUsage = serverAuth
        subjectAltName = DNS:\(signs)\(names)
        authorityKeyIdentifier = keyid

        """.write(to: folder.appendingPathComponent("doors.cnf"), atomically: true, encoding: .utf8)
        try openssl(["req", "-x509", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "3650", "-config", "root.cnf",
                     "-keyout", "root.key", "-out", "root.crt"], in: folder)
        try openssl(["req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256", "-config", "doors.cnf", "-keyout", "doors.key",
                     "-out", "doors.csr"], in: folder)
        try openssl(["x509", "-req", "-in", "doors.csr", "-CA", "root.crt", "-CAkey", "root.key", "-set_serial", "4242",
                     "-sha256", "-days", "800", "-extfile", "doors.cnf", "-extensions", "ext", "-out", "doors.crt"], in: folder)
        return (try certificate(folder.appendingPathComponent("root.crt")), try certificate(folder.appendingPathComponent("doors.crt")))
    }

    /// What a door presents: its certificate, then the root (call/phone.py doors.crt).
    func presented(_ made: (root: SecCertificate, door: SecCertificate)) throws -> SecTrust {
        var trust: SecTrust?
        XCTAssertEqual(SecTrustCreateWithCertificates([made.door, made.root] as CFArray, SecPolicyCreateBasicX509(), &trust), errSecSuccess)
        return try XCTUnwrap(trust)
    }

    /// The phone's own check, trusting these roots only (the ones the person turned on).
    func phone(trusting roots: [SecCertificate]) -> (SecTrust, String) -> Bool {
        { trust, host in
            SecTrustSetPolicies(trust, SecPolicyCreateSSL(true, host as CFString))
            SecTrustSetAnchorCertificates(trust, roots as CFArray)
            SecTrustSetAnchorCertificatesOnly(trust, true)
            return SecTrustEvaluateWithError(trust, nil)
        }
    }

    func der(_ certificate: SecCertificate) -> Data { SecCertificateCopyData(certificate) as Data }

    // -- The cases --

    func testTheAlternateMustBeNamedByTheSameServerCertificate() throws {
        let away = "desk.example.test"
        let pair = try root("both", aliases: [away])
        let trust = try presented(pair)
        let anchor = der(pair.root)
        XCTAssertEqual(TrustPin.decide(trust, host: away, pinned: nil, scanned: TrustPin.digest(anchor)),
                       .trusted(pin: anchor))
        XCTAssertTrue(TrustPin.alsoNames(Self.host, trust: trust, root: anchor))
        XCTAssertFalse(TrustPin.alsoNames("desk", trust: trust, root: anchor))
        XCTAssertFalse(TrustPin.alsoNames("different.local", trust: trust, root: anchor))
        XCTAssertTrue(SecTrustEvaluateWithError(trust, nil))
    }

    func testFirstContactPinsTheRootThePhoneTrusts() throws {
        let his = try root("his")
        let decided = TrustPin.decide(try presented(his), host: Self.host, pinned: nil, phone: phone(trusting: [his.root]))
        XCTAssertEqual(decided, .trusted(pin: der(his.root)))
    }

    func testThePinnedRootIsTrusted() throws {
        let his = try root("his")
        let decided = TrustPin.decide(try presented(his), host: Self.host, pinned: der(his.root), phone: phone(trusting: [his.root]))
        XCTAssertEqual(decided, .trusted(pin: nil))
    }

    func testAnotherRootThePhoneAlsoTrustsIsRefused() throws {
        let his = try root("his")
        let other = try root("other")  // The same name with a new root should fail, regardless of who supplied it.
        let decided = TrustPin.decide(try presented(other), host: Self.host, pinned: der(his.root),
                                      phone: phone(trusting: [his.root, other.root]))
        XCTAssertEqual(decided, .refused(.notTheRootPinned))
    }

    func testThePinNeverLoosensThePhonesOwnCheck() throws {
        let his = try root("his")  // (pinned, but the person took the root off the phone)
        let decided = TrustPin.decide(try presented(his), host: Self.host, pinned: der(his.root), phone: phone(trusting: []))
        XCTAssertEqual(decided, .refused(.phoneRefused))
    }

    func testAnotherNameIsRefused() throws {
        let his = try root("his")
        let decided = TrustPin.decide(try presented(his), host: "other-mac.local", pinned: der(his.root),
                                      phone: phone(trusting: [his.root]))
        XCTAssertEqual(decided, .refused(.phoneRefused))
    }

    // -- Scanned: the code on the Mac names its root; nothing is installed on the phone --

    func testTheScannedRootIsTrustedOnANewPhone() throws {
        let his = try root("his")
        let decided = TrustPin.decide(try presented(his), host: Self.host, pinned: nil, scanned: TrustPin.digest(der(his.root)),
                                      phone: phone(trusting: []))
        XCTAssertEqual(decided, .trusted(pin: der(his.root)))
        let later = TrustPin.decide(try presented(his), host: Self.host, pinned: der(his.root),
                                    scanned: TrustPin.digest(der(his.root)), phone: phone(trusting: []))
        XCTAssertEqual(later, .trusted(pin: nil))
    }

    func testAnotherRootThanTheScannedOneIsRefused() throws {
        let his = try root("his")
        let other = try root("other")  // (a root the phone even trusts, for the same name: still not the one scanned)
        let decided = TrustPin.decide(try presented(other), host: Self.host, pinned: nil,
                                      scanned: TrustPin.digest(der(his.root)), phone: phone(trusting: [other.root]))
        XCTAssertEqual(decided, .refused(.notTheRootPinned))
    }

    func testTheScannedRootStillChecksTheName() throws {
        let his = try root("his")
        let decided = TrustPin.decide(try presented(his), host: "other-mac.local", pinned: nil,
                                      scanned: TrustPin.digest(der(his.root)), phone: phone(trusting: [his.root]))
        XCTAssertEqual(decided, .refused(.notTheRootPinned))
        let wide = try root("wide", signs: "elsewhere.local")  // (outside the root's own name)
        let outside = TrustPin.decide(try presented(wide), host: "elsewhere.local", pinned: nil,
                                      scanned: TrustPin.digest(der(wide.root)), phone: phone(trusting: []))
        XCTAssertEqual(outside, .refused(.notTheRootPinned))
    }

    func testTheRootSignsForItsOwnNameOnly() throws {
        // (call/phone.py never keeps the root's key; this test keeps it to make what it must never sign)
        let his = try root("his", signs: "elsewhere.local")
        let first = TrustPin.decide(try presented(his), host: "elsewhere.local", pinned: nil, phone: phone(trusting: [his.root]))
        XCTAssertEqual(first, .refused(.phoneRefused))
    }
}
#endif
