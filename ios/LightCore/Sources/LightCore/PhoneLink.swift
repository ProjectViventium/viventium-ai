import Foundation

/// A scan can carry the Mac's two names. Both use the same HTTPS port and the same pinned root.
/// The code is never part of a saved origin. Only /pair can be retried at another name.
public enum PhoneLink {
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
