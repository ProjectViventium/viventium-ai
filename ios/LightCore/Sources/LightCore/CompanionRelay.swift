import CryptoKit
import Foundation
import Network
import Security

/// A relay credential is usable only with the exact HTTPS origin and the paired root's SHA-256.
/// The caller supplies a same-origin authenticated response, never page script or a QR parameter.
public enum CompanionRelay {

    static let forced = false

    static func hex(_ data: Data) -> String {
        data.map { String(format: "%02x", $0) }.joined()
    }

    static func validHex(_ input: String) -> Bool {
        input.utf8.count == 64 && input.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    static func account(origin: URL, pin: Data) -> String? {
        guard pin.count == 32, origin == Address.origin(origin.absoluteString), let host = origin.host,
              (1...65535).contains(origin.port ?? 443) else { return nil }
        let canonical = "https://\(host):\(origin.port ?? 443)"
        return hex(TrustPin.digest(Data(canonical.utf8) + pin))
    }

    /// Accept only bare, fully qualified DNS names, with no port, credentials, IP literal or path.
    static func publicName(_ name: String) -> Bool {
        let parts = name.split(separator: ".", omittingEmptySubsequences: false)
        guard name.utf8.count <= 253, parts.count >= 2, let tld = parts.last, tld.count >= 2,
              tld.utf8.allSatisfy({ (97...122).contains($0) }) || tld.hasPrefix("xn--"),
              !["localhost", "local", "localdomain", "lan", "home", "internal", "corp", "intranet",
                "arpa", "onion", "test", "example", "invalid", "alt"].contains(tld) else { return false }
        return parts.allSatisfy { label in
            (1...63).contains(label.utf8.count) && label.first != "-" && label.last != "-"
                && label.utf8.allSatisfy { (97...122).contains($0) || (48...57).contains($0) || $0 == 45 }
        }
    }

    struct Credential: Sendable {
        let url: URL
        let signing: Curve25519.Signing.PrivateKey

        /// A valid explicit disable has no credential. Invalid input leaves the stored record intact.
        static func parse(_ data: Data) throws -> Credential? {
            guard data.count <= 2048 else { throw RelayError.notTheDoor }
            if let flag = try? JSONDecoder().decode([String: Bool].self, from: data),
               flag == ["disabled": true] { return nil }
            let fields = try JSONDecoder().decode([String: String].self, from: data)
            guard fields.count == 3, let relay = fields["relay"], relay.hasPrefix("wss://"),
                  let mac = fields["mac"], validHex(mac), let key = fields["key"], validHex(key)
            else { throw RelayError.notTheDoor }
            let name = String(relay.dropFirst(6)).lowercased()
            guard publicName(name), let url = URL(string: "wss://\(name)/\(mac)/phone", encodingInvalidCharacters: false)
            else { throw RelayError.notTheDoor }
            let bytes = try Data(stride(from: 0, to: 64, by: 2).map { offset -> UInt8 in
                guard let n = UInt8(key.dropFirst(offset).prefix(2), radix: 16) else { throw RelayError.notTheDoor }
                return n
            })
            return try Credential(url: url, signing: Curve25519.Signing.PrivateKey(rawRepresentation: bytes))
        }

        func reply(_ nonce: String, _ service: PeerRoute.Service) -> String? {
            guard service != .datagram, validHex(nonce) else { return nil }
            let message = Data("viv-proof-v1 \(nonce) \(service.rawValue)".utf8)
            guard let proof = try? signing.signature(for: message) else { return nil }
            return "open \(service.rawValue) \(hex(proof))"
        }
    }

    private static func query(_ account: String) -> [String: Any] {
        var service = "ai.viventium.light.companion.v1"
        return [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecAttrSynchronizable as String: false
        ]
    }

    private static func read(_ account: String) -> Data? {
        var request = query(account)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var saved: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &saved) == errSecSuccess else { return nil }
        return saved as? Data
    }

    static func credential(_ account: String) -> Credential? {
        guard let data = read(account) else { return nil }
        return try? Credential.parse(data)
    }

    /// Call off the UI thread. True means that a valid enrollment or explicit disable was applied.
    @discardableResult public static func save(origin: URL, pin: Data, descriptor: String) -> Bool {
        guard let account = account(origin: origin, pin: pin), descriptor.utf8.count <= 2048 else { return false }
        let data = Data(descriptor.utf8)
        do {
            if try Credential.parse(data) == nil { return remove(origin: origin, pin: pin) }
        } catch { return false }
        if read(account) == data { return true }
        let request = query(account)
        let attributes: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        ]
        let insert = request.merging(attributes) { _, value in value }
        let result = SecItemAdd(insert as CFDictionary, nil)
        if result == errSecDuplicateItem {
            return SecItemUpdate(request as CFDictionary, attributes as CFDictionary) == errSecSuccess
        }
        return result == errSecSuccess
    }

    static let revoked = Notification.Name("ai.viventium.light.companion.revoked")
    @discardableResult public static func remove(origin: URL, pin: Data) -> Bool {
        guard let account = account(origin: origin, pin: pin) else { return false }
        let result = SecItemDelete(query(account) as CFDictionary)
        guard result == errSecSuccess || result == errSecItemNotFound else { return false }
        NotificationCenter.default.post(name: revoked, object: account)
        return true
    }


    /// No endpoint, origin, key, proof, cookie or packet content is ever logged.
    static func note(_ status: @autoclosure () -> String) {
    }
}
