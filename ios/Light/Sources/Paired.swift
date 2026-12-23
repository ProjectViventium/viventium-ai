import Foundation
import LightCore
import Network
import Observation
import Security

/// The paired Mac's HTTPS origin and the root verified by LightCore TrustPin. The address and root
/// survive reloads and cold starts. The web view manages the separate pairing code and cookie
/// in its own store. The address and root are public.
@MainActor
@Observable
final class Paired {
    enum Problem: Equatable {
        case notTrustedYet  // the phone does not trust Viventium's root (its steps in Safari, once)
        case newRoot        // the Mac made a new root since this phone was paired
        case unreachable    // the Mac did not answer (another Wi-Fi, asleep, or Local Network not allowed)
    }

    private(set) var address: URL?
    /// The Mac advertises its tailnet origin on the home network when calling from away is enabled.
    /// When home does not answer, the app goes there by itself; one pairing holds at both.
    private(set) var away: URL?
    /// This try goes the other way (away), not home.
    private(set) var viaAway = false
    /// What each way said on its last try, for the (i): "" while untried.
    private(set) var homeSaid = ""
    private(set) var awaySaid = ""
    /// This iPhone's network now, for the (i).
    private(set) var network = ""
    /// The live conversation owns the current WebKit store and trust decisions.
    @ObservationIgnored weak var page: ShellCoordinator?
    /// Asks the page shown now whether the Mac still answers (Shell sets it): after this iPhone's network moved.
    @ObservationIgnored var recheck: (() -> Void)?
    @ObservationIgnored private let path = NWPathMonitor()
    @ObservationIgnored private var routers = ""
    /// This round of tries already went the other way (home and away each tried once).
    @ObservationIgnored private var switched = false
    @ObservationIgnored private var rejected: Problem?
    @ObservationIgnored private(set) var calling = false
    @ObservationIgnored private(set) var preferNearby = false
    @ObservationIgnored private var afterCall: ((Paired) -> Void)?

    /// A room that actually connected determines the preferred route for later launches.
    private var firstAway: Bool { pendingScan ? viaAway : away != nil && kept.string(forKey: "way") == "away" }
    private(set) var problem: Problem? { didSet { if let problem, problem != .unreachable { dropTap() } } }
    /// A mode tapped on the opening screen, before the page stands: kept for the page, which starts it by itself the moment
    /// she is here (call/ui/lib/native-call.ts whenHere). A second tap takes it back; no microphone opens meanwhile.
    private(set) var tapped: String?
    @ObservationIgnored private var tappedUntil = ContinuousClock.now
    /// What the page itself keeps now, and until when: the page may be lost before its call begins (roomLost).
    @ObservationIgnored private var held: (mode: String, until: ContinuousClock.Instant)?

    func tap(_ mode: String) { keep(tapped == mode ? nil : mode, until: .now + .seconds(20)) }

    private func keep(_ mode: String?, until: ContinuousClock.Instant) {
        tapped = mode
        tappedUntil = until
        guard mode != nil else { return }
        Task { [weak self] in
            try? await Task.sleep(until: until, clock: .continuous)
            if let self, self.tappedUntil == until { self.tapped = nil }
        }
    }

    func dropTap() { (tapped, held) = (nil, nil) }

    /// Once, for the page, with the milliseconds it is still good for.
    func takeTap() -> (mode: String, left: Int)? {
        defer { tapped = nil }
        let left = ContinuousClock.now.duration(to: tappedUntil)
        guard let tapped, left > .zero else { return nil }
        return (tapped, Int(left / .milliseconds(1)))
    }

    /// The page's own word about its kept tap: "talk:15000" (a mode and its milliseconds), or "" when it is over.
    func pageKeeps(_ word: Substring) {
        let part = word.split(separator: ":")
        held = part.count == 2 ? Int(part[1]).map { (String(part[0]), .now + .milliseconds(min(max($0, 0), 20_000))) } : nil
    }

    private(set) var round = 0  // (each try again loads the page afresh)
    /// True from a scan, cold start or retry until the page loads or fails.
    private(set) var reaching = false
    // Composer readiness drives feedback only. Room admission still owns pairing.
    var chatReady = false
    /// The three modes of the page shown, as its own buttons say it now (Shell.ownBar): the one it waits with, and whether they
    /// can be pressed. Nil while the page has none.
    struct PageBar: Equatable { var waits: String?; var pressable: Bool }
    var bar: PageBar?
    /// The app's own bar stands over the page's.
    var barStands: Bool { bar != nil && !reaching && problem == nil }
    /// Tries that found no Mac since the last time the page loaded (the reaching screen then says what to do).
    private(set) var missed = 0
    /// The Mac has responded during this attempt, even if the page is still rendering.
    @ObservationIgnored private(set) var answered = false
    /// The phone's own error for the last try that found no Mac (a Debug build shows it to its UI test only).
    var lastMiss = ""
    @ObservationIgnored private(set) var root: Data?
    /// The root's SHA-256 the scanned code carried: that root only, with nothing installed on the phone (TrustPin).
    @ObservationIgnored private(set) var scanned: Data?
    @ObservationIgnored private(set) var opening: URL?  // (the code's own link, loaded once: the page pairs itself)
    // Only names covered by the same certificate may be remembered together or share a pairing.
    @ObservationIgnored private var checkingNames = false
    @ObservationIgnored private var openedAt: ContinuousClock.Instant?
    @ObservationIgnored private let kept = UserDefaults.standard

    var appearance: PhoneAppearance? {
        kept.string(forKey: "phoneAppearance").flatMap(PhoneAppearance.init(rawValue:))
    }

    func adoptAppearance(_ choice: PhoneAppearance) {
        if appearance == nil { kept.set(choice.rawValue, forKey: "phoneAppearance") }
    }

    // A scan is tentative until the paired web room joins. Keep the previous
    // working pairing on disk through bad codes, network loss and force quits.
    private(set) var pendingScan = false
    private var pendingMute: Bool?
    private var samePair: Bool {
        address == kept.url(forKey: "address") && scanned == kept.data(forKey: "scanned")
    }
    // Two verified addresses for one Mac have separate WebKit local storage.
    // Carry only the appearance choices between them. A replacement Mac
    // must join successfully before it can replace the previous preference.
    /// The name of a face her page offers. The page owns the list; a picture of the person's own stays where it was added.
    struct Face: RawRepresentable, Equatable {
        let rawValue: String
        init?(rawValue: String) {
            guard rawValue != "art", rawValue.wholeMatch(of: #/[a-z][a-z0-9-]{0,31}/#) != nil else { return nil }
            self.rawValue = rawValue
        }
    }
    enum Scale: String, CaseIterable { case auto, small, large }
    var face: Face? { samePair ? kept.string(forKey: "soulBody").flatMap(Face.init) : nil }
    var scale: Scale? {
        access(keyPath: \.scale)
        return samePair ? kept.string(forKey: "soulScale").flatMap(Scale.init) : nil
    }

    private func saveScale(_ value: Scale?) {
        withMutation(keyPath: \.scale) { kept.set(value?.rawValue, forKey: "soulScale") }
    }

    func chooseSoulScale(_ choice: Scale) {
        guard address != nil, !pendingScan, samePair else { return }
        saveScale(choice)
        page?.applySoulScale(choice)
    }

    func remember(face: Face?, scale: Scale?) -> Bool {
        guard !pendingScan, samePair else { return false }
        // An untouched route has no preference. It must not erase a choice on the
        // other route during an upgrade, even when only one menu has been used.
        var changed = false
        if let face, face != self.face {
            kept.set(face.rawValue, forKey: "soulBody")
            changed = true
        }
        // Import a pre-upgrade choice once. A late pagehide or face change
        // from another route must not undo a size selected on the phone.
        if let scale, self.scale == nil {
            saveScale(scale)
            changed = true
        }
        return changed
    }

    var canReturn: Bool { pendingScan && kept.url(forKey: "address") != nil }

    func returnToSaved() {
        guard canReturn, !calling else { return }
        opening = nil
        openedAt = nil
        checkingNames = false
        pendingScan = false
        pendingMute = nil
        address = kept.url(forKey: "address")
        away = kept.url(forKey: "away")
        scanned = kept.data(forKey: "scanned")
        root = kept.data(forKey: "root")
        missed = 0
        preferNearby = false
        homeSaid = ""
        awaySaid = ""
        retry()
    }

    var chatMuted: Bool {
        get {
            access(keyPath: \.chatMuted)
            if let pendingMute { return pendingMute }
            if pendingScan && !samePair { return true }
            return kept.object(forKey: "chatMuted") as? Bool ?? true
        }
        set {
            withMutation(keyPath: \.chatMuted) {
                if pendingScan { pendingMute = newValue }
                else { kept.set(newValue, forKey: "chatMuted") }
            }
        }
    }

    var cookieHosts: [String] {
        guard alternateHost != nil else { return [] }
        return (firstAway ? [away, address] : [address, away]).compactMap { $0?.host?.lowercased() }
    }

    var nameToConfirm: String? {
        checkingNames ? (viaAway ? address : away)?.host : nil
    }

    func confirmNames(_ verified: Bool) {
        guard checkingNames else { return }
        if !verified {
            address = current
            away = nil
            viaAway = false
        }
        checkingNames = false
    }

    func request(on route: URL) -> URL {
        PhoneLink.request(opening, on: route, pinned: scanned != nil)
    }

    init() {
        address = kept.url(forKey: "address")
        away = kept.url(forKey: "away")
        root = kept.data(forKey: "root")
        scanned = kept.data(forKey: "scanned")
        reaching = address != nil
        viaAway = firstAway
        path.pathUpdateHandler = { [weak self] now in Task { @MainActor in self?.moved(now) } }
        path.start(queue: .main)
    }

    /// The page's origin this try goes to: home, or the Mac's tailnet origin.
    var current: URL? { viaAway ? (away ?? address) : address }

    /// The other name must already belong to this pairing. A pending QR hint is insufficient.
    var alternateHost: String? {
        guard !checkingNames, root != nil || scanned != nil, let away, let address,
              away.port == address.port else { return nil }
        return (viaAway ? address : away).host
    }

    /// Keep the web room behind the native call. A lost web process or a failed route
    /// still needs recovery after End, even when the original view is gone.
    func holdPage() { calling = true }

    func releasePage() {
        calling = false
        let resume = afterCall
        afterCall = nil
        resume?(self)
    }

    /// One of the Mac's names (home or away): its pages stay in the app and its certificate goes through TrustPin.
    func isHisMac(_ host: String) -> Bool {
        let host = host.lowercased()
        return !host.isEmpty && [address, away].contains { $0?.host?.lowercased() == host }
    }

    /// Save the alternate origin advertised by the Mac (X-Viventium-Away) for use when home is unreachable.
    func learn(away told: URL) {
        guard !checkingNames, told.scheme == "https", told.host != nil,
              Address.origin(told.absoluteString) == told, told.port == address?.port,
              told.host?.lowercased() != address?.host?.lowercased(), told != away else { return }
        away = told
        guard !pendingScan else { return }
        kept.set(told, forKey: "away")
        kept.removeObject(forKey: "way")  // The replacement route has not joined a room yet.
    }

    /// This iPhone's network moved (another router, Wi-Fi to mobile data, or back): what was out of reach is tried again
    /// at once, and a page shown is asked whether the Mac still answers, with nothing for the person to do.
    private func moved(_ now: NWPath) {
        network = now.status != .satisfied ? "no network" : now.usesInterfaceType(.wifi) ? "Wi\u{2011}Fi"
            : now.usesInterfaceType(.cellular) ? "mobile data" : now.usesInterfaceType(.wiredEthernet) ? "a cable" : "a network"
        let mark = "\(now.status) \(now.availableInterfaces.map(\.name)) \(now.gateways.map { "\($0)" })"
        defer { routers = mark }
        guard !routers.isEmpty, mark != routers, now.status == .satisfied, address != nil else { return }
        // Abandon an unresolved socket on the old path immediately. Preserve
        // active calls, the mounted composer, and uncommitted QR redemptions.
        if !calling, !pendingScan, !answered, problem == nil, reaching {
            retry()
        } else {
            wake()
        }
    }

    /// Back in front, or this iPhone's network moved: a Mac out of reach is tried again (home first), and a page shown
    /// is asked whether the Mac still answers.
    func wake() {
        if calling {
            if afterCall == nil { afterCall = { $0.wake() } }
            return
        }
        if problem == .unreachable { retry() } else if !reaching, problem == nil { recheck?() }
    }

    /// A new round of tries, the way that last connected first.
    func retry() {
        if calling { afterCall = { $0.retry() }; return }
        rejected = nil
        viaAway = firstAway
        switched = false
        again()
    }

    /// The page shown stopped reaching the Mac (its network moved): the other way at once, quietly.
    func lost(_ said: String) {
        if calling { afterCall = { $0.lost(said) }; return }
        if viaAway { awaySaid = said } else { homeSaid = said }
        if away != nil {
            switched = true
            viaAway.toggle()
        }
        again()
    }

    /// `link`: the whole link the code on the Mac carries (its pairing code after #), opened once in place of the origin;
    /// `scanned`: the root's SHA-256 the code carries.
    func pair(_ origin: URL, opening link: URL? = nil, scanned named: Data? = nil) {
        guard !calling else { return }
        rejected = nil
        preferNearby = false
        pendingScan = true
        pendingMute = nil
        opening = link
        openedAt = link == nil ? nil : .now
        checkingNames = false
        round += 1  // (a new code on the same Mac pairs afresh too)
        dropTap()
        if origin != address || named != scanned {  // A new issuer must tell us its own alternate.
            away = nil
        }
        address = origin
        root = nil
        scanned = named
        problem = nil
        reaching = true
        chatReady = false
        bar = nil
        answered = false
        missed = 0
        viaAway = false  // (the code's link is home's)
        switched = false
        homeSaid = ""
        awaySaid = ""
    }

    /// The app or the iPhone Camera opens the Mac's `viventium://` link. Keep the origin
    /// and open the full link once to submit the pairing code automatically.
    @discardableResult
    func take(_ text: String) -> Bool {
        guard !calling else { return false }
        let link = Address.https(text)
        guard let origin = Address.origin(link) else { return false }
        let whole = URL(string: link)
        let more = whole.map { $0.path.count > 1 || $0.fragment != nil } ?? false
        pair(origin, opening: more ? whole : nil, scanned: Address.scannedRoot(link))
        if let whole, let home = PhoneLink.homeHint(in: whole) {
            // The QR prefers the configured away origin. The local name is a temporary hint
            // until the authenticated certificate covers both. Neither the code nor hint is saved.
            address = home
            away = origin
            viaAway = true
            checkingNames = true
        }
        return true
    }

    func pin(_ der: Data) {
        root = der
        if !pendingScan { kept.set(der, forKey: "root") }
    }

    func refused(_ why: TrustRefusal) {
        guard problem == nil else { return }
        if calling { afterCall = { $0.refused(why) }; return }
        let issue: Problem = why == .notTheRootPinned ? .newRoot : .notTrustedYet
        if !switched, alternateHost != nil {
            rejected = issue
            unreachable("not trusted")
            return
        }
        problem = rejected ?? issue
        reaching = false
    }

    /// This try found no Mac (`said`: what the phone said, in a few words): the other way at once; when both found
    /// none, the reaching screen says so while the app keeps trying (retry).
    func unreachable(_ said: String = "unreachable") {
        guard problem == nil else { return }
        if calling { afterCall = { $0.unreachable(said) }; return }
        if viaAway { awaySaid = said } else { homeSaid = said }
        if away != nil, !switched {
            switched = true
            viaAway.toggle()
            again()
            return
        }
        problem = rejected ?? .unreachable
        reaching = false
        missed += 1
    }

    /// A LAN page can load on networks which separately block signaling or media.
    /// Give the authenticated peer one chance before normal route cycling resumes.
    func roomLost(onPeer: Bool) {
        guard problem == nil else { return }
        if calling { afterCall = { $0.roomLost(onPeer: onPeer) }; return }
        if let held, held.until > .now { keep(held.mode, until: held.until) }  // (for the page that comes)
        held = nil
        if !viaAway, !onPeer, !preferNearby, address?.host?.hasSuffix(".local") == true,
           scanned != nil || root != nil {
            preferNearby = true
            again()
        } else {
            preferNearby = false
            unreachable("connection lost")
        }
    }

    /// A document response is not redemption. Its script must still contact the Mac.
    /// Keep the code only in memory until a real page appears, or until its five-minute lifetime.
    func heard() {
        guard !answered, problem == nil else { return }
        answered = true
        let attempt = round
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(18))
            guard let self, self.round == attempt, self.reaching else { return }
            self.unreachable("page did not open")
        }
    }

    func reached() {
        guard problem == nil else { return }
        rejected = nil
        answered = true
        opening = nil
        openedAt = nil
        reaching = false
    }

    /// The joining message can be shown before the call service is available.
    /// Remember the route only when the room is actually connected.
    func joined() {
        guard problem == nil, let address, root != nil || scanned != nil, !checkingNames else { return }
        if pendingScan {
            let muted = chatMuted
            if !samePair {
                kept.removeObject(forKey: "soulBody")
                saveScale(nil)
            }
            kept.set(address, forKey: "address")
            kept.set(away, forKey: "away")
            kept.set(root, forKey: "root")
            kept.set(scanned, forKey: "scanned")
            kept.set(muted, forKey: "chatMuted")
            kept.removeObject(forKey: "way")
            pendingMute = nil
            pendingScan = false
        }
        preferNearby = false
        rejected = nil
        missed = 0
        if viaAway { awaySaid = "connected" } else { homeSaid = "connected" }
        if away != nil && !checkingNames { kept.set(viaAway ? "away" : "home", forKey: "way") }
        switched = false
    }

    /// Try again with what is kept (after the person trusted the root in Safari).
    func again() {
        if calling { afterCall = { $0.again() }; return }
        if let openedAt, openedAt.duration(to: .now) >= .seconds(300) {
            // Don't replay an expired code. A retained cookie can still open the conversation.
            opening = nil
            self.openedAt = nil
        }
        problem = nil
        reaching = true
        chatReady = false
        bar = nil
        answered = false
        round += 1
    }

    /// A new scan can be cancelled without losing the last working pairing.
    func startScan() {
        guard !calling else { return }
        rejected = nil
        round += 1
        opening = nil
        openedAt = nil
        checkingNames = false
        address = nil
        root = nil
        scanned = nil
        problem = nil
        reaching = false
        bar = nil
        missed = 0
        pendingScan = true
        pendingMute = nil
        away = nil
        viaAway = false
    }
}
