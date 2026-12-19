import Network
import Observation

/// iPhone's Local Network permission: asked on the first screen with the camera (every permission first), so a scan
/// never waits on iPhone's question, and whether it was refused, so the reaching screen says so plainly.
@MainActor
@Observable
final class Nearby {
    static let shared = Nearby()
    private(set) var endpoints = Set<NWEndpoint>()
    private(set) var refused = false
    @ObservationIgnored private var browser: NWBrowser?

    /// A quiet look for Viventium on this Wi-Fi (`_viventium._tcp`, declared in Info.plist): iPhone asks the person
    /// once; a refusal comes back as the policy-denied answer (-65570), and an allow later in Settings as ready.
    func ask() {
        guard browser == nil else { return }
        let look = NWBrowser(for: .bonjour(type: "_viventium._tcp", domain: nil), using: NWParameters())
        look.stateUpdateHandler = { [weak self] state in
            Task { @MainActor in self?.saw(state) }
        }
        look.browseResultsChangedHandler = { [weak self] results, _ in
            let services = Set(results.map(\.endpoint))
            Task { @MainActor in self?.endpoints = services }
        }
        look.start(queue: .main)
        browser = look
    }

    #if DEBUG && targetEnvironment(simulator)
    /// The Simulator never refuses Local Network: its message is shown for a look (VIV_TEST_SHOW).
    func stageRefused() { refused = true }
    #endif

    private func saw(_ state: NWBrowser.State) {
        switch state {
        case let .waiting(error), let .failed(error):
            if case let .dns(code) = error, code == -65570 { refused = true }
        case .ready:
            refused = false
        default:
            break
        }
    }
}

#if DEBUG && !targetEnvironment(simulator)
import Foundation
import LightCore
import Security

/// Opt-in physical QA for this paired Mac only. Test the two service handshakes over Wi-Fi,
/// even if a development cable is present. No code, cookies, media or application data sent.
enum WiFiReceipt {
    static func check(_ address: URL, scanned: Data) {
        let env = ProcessInfo.processInfo.environment
        guard let name = address.host, name.hasSuffix(".local"),
              let page = address.port.flatMap(UInt16.init(exactly:)),
              let given = env["VIV_TEST_MAC_WIFI"], let ip = IPv4Address(given),
              let call = env["VIV_TEST_SIGNAL_PORT"].flatMap(UInt16.init),
              page > 0, call > 0 else { return }
        let octets = Array(ip.rawValue)
        guard octets[0] == 10 || (octets[0] == 172 && (16...31).contains(octets[1])) ||
            (octets[0] == 192 && octets[1] == 168) else { return }
        for (service, number) in [("page", page), ("signal", call)] {
            guard let port = NWEndpoint.Port(rawValue: number) else { continue }
            for (kind, host) in [("name", NWEndpoint.Host(name)), ("address", .ipv4(ip))] {
                let tls = NWProtocolTLS.Options()
                sec_protocol_options_set_tls_server_name(tls.securityProtocolOptions, name)
                sec_protocol_options_set_min_tls_protocol_version(tls.securityProtocolOptions, .TLSv12)
                sec_protocol_options_set_verify_block(tls.securityProtocolOptions, { _, trust, done in
                    done(TrustPin.decide(sec_trust_copy_ref(trust).takeRetainedValue(),
                                         host: name, pinned: nil, scanned: scanned).isTrusted)
                }, .main)
                let options = NWParameters(tls: tls, tcp: .init())
                options.requiredInterfaceType = .wifi
                options.includePeerToPeer = false
                let connection = NWConnection(host: host, port: port, using: options)
                let file = URL.cachesDirectory.appending(path: "WiFi-\(service)-\(kind).txt")
                func save(_ state: String) {
                    let text = "\(Date.now.ISO8601Format()) \(service) \(kind) required Wi-Fi. \(state)"
                    try? Data(text.utf8).write(to: file, options: .atomic)
                }
                save("Started")
                connection.stateUpdateHandler = { state in
                    switch state {
                    case .ready:
                        save(connection.currentPath?.usesInterfaceType(.wifi) == true ? "Pinned TLS ready on Wi-Fi" : "Unexpected path")
                        connection.cancel()
                    case let .failed(error): save("Failed \(error)")
                    case let .waiting(error): save("Waiting \(error)")
                    default: break
                    }
                }
                connection.start(queue: .main)
                DispatchQueue.main.asyncAfter(deadline: .now() + 12) {
                    switch connection.state {
                    case .failed, .cancelled, .ready: break
                    case .waiting(let error): save("Timeout while waiting \(error)")
                    default: save("Timeout")
                    }
                    connection.cancel()
                }
            }
        }
    }
}
#endif
