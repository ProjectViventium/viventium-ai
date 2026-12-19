import Foundation

/// The Mac's page address from Settings → Channels → Phone.
/// Keep only an HTTPS origin with a hostname and no account details. Drop the path, query and fragment.
public enum Address {
    /// The app's own link (`viventium://`, what the code on the Mac carries so the iPhone's Camera opens this app, not a
    /// browser), read as the https link of the same door. Anything else is left as it is.
    public static func https(_ link: String) -> String {
        let text = link.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let colon = text.range(of: "://"), text[..<colon.lowerBound].lowercased() == "viventium" else { return text }
        return "https" + text[colon.lowerBound...]
    }

    public static func origin(_ typed: String) -> URL? {
        var text = https(typed)
        if !text.contains("://") { text = "https://" + text }
        guard var parts = URLComponents(string: text), parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil
        else { return nil }
        parts.scheme = "https"
        parts.host = host.lowercased()
        parts.path = ""
        parts.query = nil
        parts.fragment = nil
        return parts.url
    }

    /// The root's SHA-256 a scanned code carries after # (`root=`, 64 hex digits), nil when it carries none.
    public static func scannedRoot(_ link: String) -> Data? {
        guard let fragment = URLComponents(string: https(link))?.fragment,
              let hex = URLComponents(string: "?" + fragment)?.queryItems?.first(where: { $0.name == "root" })?.value,
              hex.count == 64 else { return nil }
        var bytes = Data()
        var at = hex.startIndex
        while at < hex.endIndex {
            let next = hex.index(at, offsetBy: 2)
            guard let byte = UInt8(hex[at ..< next], radix: 16) else { return nil }
            bytes.append(byte)
            at = next
        }
        return bytes
    }

    /// The call endpoint and paired page use the same host even when their ports differ.
    public static func sameMac(_ url: URL, _ paired: URL) -> Bool {
        guard let a = url.host?.lowercased(), let b = paired.host?.lowercased() else { return false }
        return a == b
    }
}

/// The page hands off a call through `vivCall`. It supplies the LiveKit address, the token
/// issued by the Mac for a call leg in the same room (call/ui/app/api/token), and the
/// current mode (Talk, Wing or Listen only).
public struct CallHandOff: Equatable {
    public let serverURL: URL
    public let token: String
    public let mode: String?
}

public enum HandOffRefusal: Error, Equatable {
    case notThePage   // not the paired page itself (another frame, another address)
    case malformed    // not the page's message
    case notSecure    // LiveKit not over wss
    case notThisMac   // LiveKit on another name than the page's
}

public enum HandOff {
    /// The page's message, accepted only from the paired page's main frame, and only for LiveKit over wss on the same
    /// name as the page (the Mac's call door). Anything else is refused: the app never joins a room somewhere else.
    public static func accept(_ body: Any, from origin: URL?, mainFrame: Bool, paired: URL) -> Result<CallHandOff, HandOffRefusal> {
        guard mainFrame, let origin, origin.scheme == "https", Address.sameMac(origin, paired),
              origin.port == paired.port else { return .failure(.notThePage) }
        guard let said = body as? [String: Any], let server = said["serverUrl"] as? String,
              let token = said["token"] as? String, !token.isEmpty, token.utf8.count <= 8192,
              let url = URLComponents(string: server)?.url
        else { return .failure(.malformed) }
        let mode = said["mode"] as? String
        if let mode, mode.isEmpty || mode.utf8.count > 32 { return .failure(.malformed) }
        guard url.scheme == "wss", url.user == nil, url.password == nil else { return .failure(.notSecure) }
        guard Address.sameMac(url, paired) else { return .failure(.notThisMac) }
        return .success(CallHandOff(serverURL: url, token: token, mode: mode))
    }
}
