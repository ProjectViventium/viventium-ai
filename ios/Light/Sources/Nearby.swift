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

