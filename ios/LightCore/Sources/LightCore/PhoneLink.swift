import Foundation

/// A scan can carry the Mac's two names. Both use the same HTTPS port and the same pinned root.
/// The code is never part of a saved origin. Only /pair can be retried at another name.
public enum PhoneLink {
    /// Only the pairing link from Phone settings can consume a camera scan.
    /// A legacy code may omit the root. Never fall back from a malformed pin.
    public static func isScan(_ text: String) -> Bool {
        let link = Address.https(text)
        guard Address.origin(link) != nil, let parts = URLComponents(string: link),
              parts.scheme?.lowercased() == "https", parts.percentEncodedPath == "/pair", parts.query == nil,
              let fragment = parts.percentEncodedFragment,
              let items = URLComponents(string: "?" + fragment)?.queryItems else { return false }
        let codes = items.filter { $0.name == "code" }, roots = items.filter { $0.name == "root" }
        guard codes.count == 1, let code = codes[0].value, code.utf8.count == 8, code.allSatisfy(\.isASCII),
              code.uppercased().allSatisfy({ "23456789ABCDEFGHJKMNPQRSTVWXYZ".contains($0) }) else { return false }
        return roots.isEmpty || (roots.count == 1 && Address.scannedRoot(link) != nil)
    }

    /// The pairing page leaves for chat only after the server has answered.
    /// A redirect, another port or an unrelated document is not that transition.
    public static func entersChat(from page: URL?, to next: URL, on route: URL?) -> Bool {
        guard let route, let page, page.path == "/pair", next.path.isEmpty || next.path == "/" else { return false }
        return Address.origin(page.absoluteString) == route && Address.origin(next.absoluteString) == route
    }

    public static func homeHint(in link: URL) -> URL? {
        guard link.path == "/pair", link.scheme == "https",
              let primary = link.host?.lowercased(), !primary.hasSuffix(".local"),
              Address.scannedRoot(link.absoluteString) != nil,
              let fragment = URLComponents(url: link, resolvingAgainstBaseURL: false)?.percentEncodedFragment,
              let items = URLComponents(string: "?" + fragment)?.queryItems,
              let name = items.first(where: { $0.name == "home" })?.value?.lowercased(),
              name.hasSuffix(".local") else { return nil }
        let label = name.dropLast(6)
        guard (1...63).contains(label.utf8.count), label.first != "-", label.last != "-",
              label.utf8.allSatisfy({ (97...122).contains($0) || (48...57).contains($0) || $0 == 45 })
        else { return nil }
        var home = URLComponents()
        home.scheme = "https"
        home.host = name
        home.port = link.port
        return home.url
    }

    /// Use the selected route's origin even when the previous attempt failed before the page opened.
    /// Only the pairing fragment survives a change of route.
    public static func request(_ opening: URL?, on route: URL, pinned: Bool) -> URL {
        guard let opening else { return route }
        if Address.origin(opening.absoluteString) == route { return opening }
        guard pinned, opening.path == "/pair", opening.port == route.port,
              route.scheme == "https", let routeOrigin = Address.origin(route.absoluteString),
              routeOrigin == route, var target = URLComponents(url: route, resolvingAgainstBaseURL: false) else {
            return route
        }
        target.path = "/pair"
        target.percentEncodedFragment = URLComponents(url: opening, resolvingAgainstBaseURL: false)?.percentEncodedFragment
        return target.url ?? route
    }
}
