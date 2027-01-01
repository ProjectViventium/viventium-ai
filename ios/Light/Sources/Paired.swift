import Foundation
import LightCore
import Network
import Observation
import Security
import UIKit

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

    func tap(_ mode: String) {
        settingsUntil = nil
        keep(tapped == mode ? nil : mode, until: .now + .seconds(20))
        page?.handTaps()
    }

    private func keep(_ mode: String?, until: ContinuousClock.Instant) {
        tapped = mode
        tappedUntil = until
        guard mode != nil else { return }
        Task { [weak self] in
            try? await Task.sleep(until: until, clock: .continuous)
            if let self, self.tappedUntil == until { self.tapped = nil }
        }
    }

    func dropTap() { (tapped, held, settingsUntil, boxUntil, clipUntil) = (nil, nil, nil, nil, nil) }

    /// Settings or the message box tapped on the opening's picture: they open the moment the page stands. As on the page,
    /// Settings take a waiting mode and the box back; a mode or the box tapped behind them takes them back.
    @ObservationIgnored private var settingsUntil: ContinuousClock.Instant?
    @ObservationIgnored private var boxUntil: ContinuousClock.Instant?
    func tapSettings() {
        dropTap()
        settingsUntil = .now + .seconds(20)
        page?.handTaps()
    }
    func tapBox() {
        settingsUntil = nil
        boxUntil = .now + .seconds(20)
        page?.handTaps()
    }
    func takeBox() -> Bool {
        defer { boxUntil = nil }
        return boxUntil.map { $0 > .now } ?? false
    }
    /// Sound is a preference, independent of the next button pressed. Carry
    /// its final value across opening, never a delayed toggle.
    @ObservationIgnored var soundChanged = false
    func tapSound() {
        chatMuted.toggle()
        soundChanged = true
        page?.handTaps()
    }
    @ObservationIgnored private var clipUntil: ContinuousClock.Instant?
    func tapClip() {
        clipUntil = .now + .seconds(20)
        page?.handTaps()
    }
    func takeClip() -> Bool {
        defer { clipUntil = nil }
        return clipUntil.map { $0 > .now } ?? false
    }
    func takeSettings() -> Bool {
        defer { settingsUntil = nil }
        return settingsUntil.map { $0 > .now } ?? false
    }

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

    private(set) var round = 0 { didSet { photoOpen = false } }
    var photoOpen = false
    var viewingPhoto: Bool { photoOpen && !reaching && problem == nil }
    /// True from a scan, cold start or retry until the page loads or fails.
    private(set) var reaching = false
    // Composer readiness drives feedback only. Room admission still owns pairing.
    var chatReady = false {
        didSet {
            if chatReady { waitsAt = -1 }
            else if oldValue { quietSince = .now }
        }
    }
    @ObservationIgnored private(set) var quietSince = ContinuousClock.now
    /// The page was moved under the opening's picture.
    var scrolls = 0
    /// The three modes of the page shown, as its own buttons say it now (Shell.ownBar): the one it waits with, and whether they
    /// can be pressed. Nil while the page has none.
    struct PageBar: Equatable { var waits: String?; var pressable: Bool }
    var bar: PageBar?
    /// The app's own bar stands over the page's.
    var barStands: Bool { bar != nil && !reaching && problem == nil }
    /// Tries that found no Mac since the last time the page loaded (the reaching screen then says what to do).
    private(set) var missed = 0
    /// The Mac has responded during this attempt, even if the page is still rendering.
    private(set) var answered = false
    var needsPair = false
    var notice: String?
    /// The phone's own error for the last try that found no Mac (a Debug build shows it to its UI test only).
    var lastMiss = ""
    /// The conversation's page as it last stood here, shown at once at the next opening (KeptPage).
    @ObservationIgnored private var last: KeptPage?
    var reviewUnsent = false
    /// Never give the page another pairing's words, even at the same address.
    var earlierWords: [String] {
        last?.elsewhere?.reversed().flatMap { KeptPage.words($0.lines) } ?? []
    }
    /// This iPhone was paired since the app began: the one time "Connected" is news.
    private(set) var pairedNow = false
    /// The page of this opening was shown from what was kept: no waiting screen stands over it while it draws.
    private(set) var fromKept = false
    /// The conversation's page has drawn itself since the app began.
    var drawn = false
    /// The colours the app stands in now.
    @ObservationIgnored var dark = false
    /// The page shown goes on trying by itself while the Mac is away, and is never replaced for that: every way to the Mac is
    /// tried behind it. (With another name of the Mac and no relay only the app can go to the other name.)
    @ObservationIgnored var stays = false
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
    @ObservationIgnored var directPage: PeerRoute.DirectPage?
    private var pendingMute: Bool?
    private var samePair: Bool {
        address == kept.url(forKey: "address") && scanned == kept.data(forKey: "scanned")
    }
    // Two verified addresses for one Mac have separate WebKit local storage.
    // Carry only the appearance choices between them. A replacement Mac
    // must join successfully before it can replace the previous preference.
    /// The page owns the names of faces and palettes. A custom picture stays on its own page.
    struct Choice: RawRepresentable, Equatable {
        let rawValue: String
        init?(rawValue: String) {
            guard rawValue != "art", rawValue.wholeMatch(of: #/[a-z][a-z0-9-]{0,31}/#) != nil else { return nil }
            self.rawValue = rawValue
        }
    }
    enum Scale: String, CaseIterable { case auto, small, medium, large }
    var palette: Choice? { samePair ? kept.string(forKey: "chatPalette").flatMap(Choice.init) : nil }
    var face: Choice? { samePair ? kept.string(forKey: "soulBody").flatMap(Choice.init) : nil }
    var scale: Scale? {
        access(keyPath: \.scale)
        return samePair ? kept.string(forKey: "soulScale").flatMap(Scale.init) : nil
    }

    private func saveScale(_ value: Scale?) {
        withMutation(keyPath: \.scale) { kept.set(value?.rawValue, forKey: "soulScale") }
        LastLook.forget()
    }

    func chooseSoulScale(_ choice: Scale) {
        guard address != nil, !pendingScan, samePair else { return }
        saveScale(choice)
        page?.applySoulScale(choice)
    }

    func remember(face: Choice?, scale: Scale?, palette: Choice?) {
        guard !pendingScan, samePair else { return }
        // An untouched route has no preference. It must not erase a choice on the
        // other route during an upgrade, even when only one menu has been used.
        if let palette, palette != self.palette {
            kept.set(palette.rawValue, forKey: "chatPalette")
            LastLook.forget()
        }
        if let face, face != self.face {
            kept.set(face.rawValue, forKey: "soulBody")
            LastLook.forget()
        }
        // Import a pre-upgrade choice once. A late pagehide or face change
        // from another route must not undo a size selected on the phone.
        if let scale, self.scale == nil {
            saveScale(scale)
        }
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

    /// The single-use code is spent before the conversation paints. A retry
    /// on either route now uses the cookie. Only a room join commits the Mac.
    func enteringChat(from page: URL?, to next: URL) {
        guard pendingScan, opening?.path == "/pair", PhoneLink.entersChat(from: page, to: next, on: current) else { return }
        opening = nil
        openedAt = nil
    }

    /// What was kept, if it is this Mac's and nothing is being paired.
    var lastPage: KeptPage? { opening == nil && !pendingScan && problem == nil ? ofThisMac : nil }
    private var ofThisMac: KeptPage? {
        if last == nil, writing == nil { last = KeptPage.read() }  // (the app may have started under a lock)
        guard let address, let pinned else { return nil }
        return last?.forMac(address, pin: pinned)
    }
    /// Pending lines for this Mac survive a new pairing.
    var unsent: String { ofThisMac?.unsent ?? "[]" }
    var pinned: Data? { scanned ?? root.map(TrustPin.digest) }

    /// Something of the page that stands is kept for the next opening, only while it is the paired Mac's.
    @discardableResult
    func keepPage(_ change: (inout KeptPage) -> Void) -> Task<Bool, Never>? {
        guard !pendingScan, let address, let pinned else { return nil }
        // (one that stands there and cannot be read yet is never written over: the iPhone is still locked)
        guard var now = ofThisMac ?? (KeptPage.locked ? nil : KeptPage(mac: address, pin: pinned)) else { return nil }
        change(&now)
        guard now != last else {
            // Retry save can give us exactly the list that only made it to memory.
            if unwritten { return save(now) }
            return writing ?? Task { true }
        }
        // (more lines than a screen shows, counted from the newest: how many the Mac sends is not always the same)
        if LastLook.mayExist, now.html != last?.html ||
            now.unsent != last?.unsent && !(pictureHasEmptyBox && (now.unsent == "[]" || now.draft != nil)) ||
            now.said != last?.said && KeptPage.end(now.said) != KeptPage.end(last?.said ?? "[]") {
            LastLook.forget()
        }
        // A second draft can arrive before a refused clear finishes. It needs the same compact fallback.
        let cleared = now.said == "[]" && (last?.said != "[]" || clearingHistory)
        last = now
        return save(now, clearing: cleared)
    }
    @ObservationIgnored private var unwritten = false  // (the iPhone was locked just then: written at the next look at it)
    @ObservationIgnored private var writing: Task<Bool, Never>?
    @ObservationIgnored private var clearingHistory = false
    @ObservationIgnored private var revision = 0
    @ObservationIgnored private var protection = UIBackgroundTaskIdentifier.invalid

    private final class Pending {
        var page: KeptPage?
        init(_ page: KeptPage?) { self.page = page }
    }
    @ObservationIgnored private var pending: Pending?

    /// Replace only a draft still waiting for disk. Its callers share the final result.
    /// Sending, removing and switching Macs each retain their own place in the queue.
    @discardableResult
    private func save(_ page: KeptPage?, clearing: Bool = false) -> Task<Bool, Never> {
        if clearing == clearingHistory, let pending, let waiting = pending.page, let page, let writing,
           page.replacesDraft(in: waiting) {
            pending.page = page
            return writing
        }
        revision += 1
        unwritten = false
        clearingHistory = clearing
        let next = Pending(page)
        pending = next
        let disk = Task.detached(priority: .userInitiated) { [writing] in
            _ = await writing?.value
            let page = await MainActor.run {
                if self.pending === next { self.pending = nil }
                return next.page
            }
            guard let page else {
                if !KeptPage.locked { KeptPage.remove() }
                return (saved: true, trimmed: false)
            }
            let saved = page.write()
            guard !saved, clearing else { return (saved: saved, trimmed: false) }
            // A refused replacement must not leave the withdrawn conversation on disk.
            KeptPage.remove()
            let draft = page.withoutHistory
            return (saved: draft.hasWaiting && draft.write(), trimmed: true)
        }
        let result = Task { [weak self, revision] in
            let result = await disk.value
            if let self, self.revision == revision {
                let page = next.page
                if result.trimmed { self.last = page?.withoutHistory }
                self.clearingHistory = false
                self.unwritten = !result.saved
                self.writing = nil
                self.endSave()
            }
            return result.saved
        }
        writing = result
        if UIApplication.shared.applicationState != .active { protectSave() }
        return result
    }

    func protectSave() {
        guard writing != nil, protection == .invalid else { return }
        protection = UIApplication.shared.beginBackgroundTask { [weak self] in self?.endSave() }
    }

    private func endSave() {
        guard protection != .invalid else { return }
        UIApplication.shared.endBackgroundTask(protection)
        protection = .invalid
    }

    /// Forget the conversation, never words still waiting for their own Mac.
    func dropPage() {
        kept.removeObject(forKey: "chatPalette")
        let draft = ofThisMac?.withoutHistory
        last = draft
        // On a switch the previous file is already isolated by its pin.
        save(draft?.hasWaiting == true ? draft : nil, clearing: !pendingScan)
        LastLook.remove()
        fromKept = false
    }

    func shownFromKept(_ now: Bool) { fromKept = now }

    // Only an empty composer can safely be covered with a newer draft on launch.
    @ObservationIgnored var pictureHasEmptyBox = false

    init() {
        last = KeptPage.read()
        address = kept.url(forKey: "address")
        away = kept.url(forKey: "away")
        root = kept.data(forKey: "root")
        scanned = kept.data(forKey: "scanned")
        reaching = address != nil
        viaAway = firstAway
        fromKept = lastPage?.html.isEmpty == false
        pictureHasEmptyBox = lastPage?.unsent == "[]"
        path.pathUpdateHandler = { [weak self] now in Task { @MainActor in self?.moved(now) } }
        path.start(queue: .main)
    }

    /// The page's origin this try goes to: home, or the Mac's tailnet origin.
    var current: URL? { viaAway ? (away ?? address) : address }

    /// iOS keeps this iPhone from the only way it has to its Mac.
    var localNetworkOff: Bool {
        away == nil && address?.host?.lowercased().hasSuffix(".local") == true && Nearby.shared.refused
    }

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
        if !calling, !pendingScan, !answered, problem == nil, reaching, waitsAt != round {
            retry()
        } else {
            wake()
        }
    }

    /// Back in front, or this iPhone's network moved: a Mac out of reach is tried again (home first), and a page shown
    /// is asked whether the Mac still answers.
    func wake() {
        quietSince = .now
        if unwritten, let last { save(last) }
        if calling {
            if afterCall == nil { afterCall = { $0.wake() } }
            return
        }
        // (its page was made while nothing could be read: what waits to be sent, or the whole page, comes in now)
        if blind, !KeptPage.locked {
            blind = false
            if let last = lastPage, !chatReady || last.unsent != "[]" { return again() }
        }
        if waitsAt == round, !chatReady, problem == nil {
            let attempt = round
            Task { [weak self] in await self?.resumeWaiting(attempt) }
        } else if problem == .unreachable { retry() } else if !reaching, problem == nil { recheck?() }
    }
    @ObservationIgnored var blind = false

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
        fromKept = false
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
    func take(_ text: String, typed: Bool = false) -> Bool {
        guard !calling, typed || PhoneLink.isScan(text) else { return false }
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
        // (the page of last time stands meanwhile: both names in turn, and no screen over it. Each try is a new page, so once
        // it has drawn itself it is left to its reader for half a minute between two)
        if away != nil, fromKept, rejected == nil {
            guard drawn else { viaAway.toggle(); return again() }
            let attempt = round
            guard waitsAt != attempt else { return }
            waitsAt = attempt
            Task { @MainActor [weak self] in
                while self?.waitsAt == attempt, self?.round == attempt {
                    try? await Task.sleep(for: .seconds(30))
                    await self?.resumeWaiting(attempt)
                }
            }
            return
        }
        problem = rejected ?? .unreachable
        reaching = false
        missed += 1
    }

    @ObservationIgnored private var waitsAt = -1  // (the round whose page the next try waits behind)

    /// A network change beats the backoff. A saved draft follows it through again().
    /// A recording, file, unsaved change or open Settings still owns its page.
    private func resumeWaiting(_ attempt: Int) async {
        func waiting() -> Bool {
            round == attempt && waitsAt == attempt && !calling && !chatReady && problem == nil &&
                !pendingScan && !needsPair && alternateHost != nil
        }
        guard waiting() else { return }
        let keep = await page?.drafting(moving: true) ?? false
        guard waiting() else { return }
        if keep { recheck?(); return }
        viaAway.toggle()
        again()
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
        waitsAt = -1
        needsPair = false
        if pendingScan {
            let muted = chatMuted
            if !samePair {
                kept.removeObject(forKey: "soulBody")
                saveScale(nil)
                let waiting = last.map { !KeptPage.words($0.unsent).isEmpty } ?? false
                dropPage()
                reviewUnsent = waiting && !earlierWords.isEmpty
            }
            kept.set(address, forKey: "address")
            kept.set(away, forKey: "away")
            kept.set(root, forKey: "root")
            kept.set(scanned, forKey: "scanned")
            kept.set(muted, forKey: "chatMuted")
            kept.removeObject(forKey: "way")
            pendingMute = nil
            pendingScan = false
            pairedNow = true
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
        let before = page?.asItStands()
        if let held, held.until > .now { keep(held.mode, until: held.until) }  // (for the page that comes)
        held = nil
        if let openedAt, openedAt.duration(to: .now) >= .seconds(300) {
            if pendingScan, opening?.path == "/pair" {
                startScan()
                notice = "That code expired. Scan a new one from your Mac."
                return
            }
            opening = nil
            self.openedAt = nil
        }
        problem = nil
        reaching = true
        chatReady = false
        bar = nil
        answered = false
        fromKept = lastPage?.html.isEmpty == false
        if fromKept, LastLook.first == nil { LastLook.first = LastLook.read() ?? before?.look }
        round += 1
        // (what was open over it opens on the new one)
        if before?.settings == true { tapSettings() } else if before?.typing == true { tapBox() }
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

/// The conversation's page as it last stood, so that the next opening begins with it, Mac there or not: its document (which
/// holds nothing of the conversation), the answer's own headers, the last lines, and the words sent that have not arrived.
/// One file on this iPhone only: unreadable while it is locked, and in no backup.
struct KeptPage: Codable, Equatable {
    let mac: URL
    let pin: Data
    var html = Data()
    var before: Data?  // (the page before `html`, whose every file is here, until `html` itself has stood here once)
    var settings: Data?  // (the settings' page: a document without a value in it, like the conversation's)
    var headers: [String: String] = [:]
    var said = "[]"
    var unsent = "[]"
    struct Waiting: Codable, Equatable {
        let mac: URL
        let pin: Data
        let lines: String
    }
    var elsewhere: [Waiting]?  // Absent on earlier versions. Never given to the web page.
    var hasWaiting: Bool { unsent != "[]" || elsewhere?.isEmpty == false }
    var withoutHistory: Self { Self(mac: mac, pin: pin, unsent: unsent, elsewhere: elsewhere) }

    /// A scan previews only its own outbox. The switch is saved only when that Mac joins.
    func forMac(_ address: URL, pin key: Data) -> Self {
        if mac == address, pin == key { return self }
        var queue = elsewhere ?? []
        var next = Self(mac: address, pin: key)
        if let index = queue.firstIndex(where: { $0.mac == address && $0.pin == key }) {
            next.unsent = queue.remove(at: index).lines
        }
        if unsent != "[]" { queue.append(Waiting(mac: mac, pin: pin, lines: unsent)) }
        next.elsewhere = queue.isEmpty ? nil : queue
        return next
    }

    /// What the app needs of the answer again: the speech and room routes (Shell.webView(_:decidePolicyFor:)).
    static let names = ["X-Viventium-Nearby", "X-Viventium-Nearby-UDP", "X-Viventium-Handoff"]
    private static var file: URL { URL.applicationSupportDirectory.appending(path: "last-page.json") }

    static func read() -> KeptPage? {
        (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode(KeptPage.self, from: $0) }
    }

    /// It is there, and iOS does not give it out: this iPhone is locked.
    static var locked: Bool { FileManager.default.fileExists(atPath: file.path) && (try? Data(contentsOf: file)) == nil }

    func write() -> Bool {
        var file = Self.file
        try? FileManager.default.createDirectory(at: .applicationSupportDirectory, withIntermediateDirectories: true)
        guard let data = try? JSONEncoder().encode(self),
              (try? data.write(to: file, options: [.atomic, .completeFileProtection])) != nil else { return false }
        var alone = URLResourceValues()
        alone.isExcludedFromBackup = true
        try? file.setResourceValues(alone)
        return true
    }

    static func remove() { try? FileManager.default.removeItem(at: file) }

    /// The answer WebKit is given: a real HTTP one, so everything that reads an answer of the Mac reads this one too.
    func answer(to url: URL, with document: Data? = nil) -> HTTPURLResponse? {
        guard !(document ?? html).isEmpty else { return nil }
        return HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1",
                               headerFields: headers.merging(["Content-Type": "text/html; charset=utf-8"]) { $1 })
    }

    /// Lines the page gave, as a list it can be given again; anything else is not taken.
    static func list(_ text: String) -> String? {
        guard text.utf8.count < 900_000, let data = text.data(using: .utf8),
              (try? JSONSerialization.jsonObject(with: data)) is [Any] else { return nil }
        return text
    }

    private static func lines(_ text: String) -> [[String: Any]] {
        (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [[String: Any]] ?? []
    }

    func replacesDraft(in previous: Self) -> Bool {
        var copy = previous
        copy.unsent = unsent
        guard copy == self, previous.unsent != unsent else { return false }
        let old = Self.lines(previous.unsent), new = Self.lines(unsent)
        guard old.first?["key"] as? String == "box", new.first?["key"] as? String == "box" else { return false }
        return (Array(old.dropFirst()) as NSArray).isEqual(to: Array(new.dropFirst()))
    }

    /// Never put an edit, attachment or queued send in the opening message box.
    var draft: String? {
        let pending = Self.lines(unsent)
        guard pending.count == 1, let box = pending.first, box["key"] as? String == "box",
              box["edit"] == nil, (box["names"] as? [String])?.isEmpty == true,
              let text = box["text"] as? String, !text.isEmpty else { return nil }
        return text
    }

    /// A changed message can sit beside a separate draft. Neither is a sent reply.
    static func words(_ list: String) -> [String] {
        lines(list).flatMap { line in
            let edit = line["edit"] as? [String: Any]
            return [line["text"] as? String, edit?["replacement"] as? String].compactMap { $0 }.filter { !$0.isEmpty }
        }
    }

    /// Two lists of what waits to be sent, each line once by its own key.
    static func both(_ old: String, _ new: String) -> String {
        let later = lines(new), keys = Set(later.compactMap { $0["key"] as? String })
        let all = lines(old).filter { !keys.contains($0["key"] as? String ?? "") } + later
        return (try? JSONSerialization.data(withJSONObject: all)).flatMap { String(data: $0, encoding: .utf8) } ?? new
    }

    /// Its last thirty lines.
    static func end(_ list: String) -> NSArray {
        let all = (try? JSONSerialization.jsonObject(with: Data(list.utf8))) as? [Any] ?? []
        return all.suffix(30) as NSArray
    }

    /// The same list inside a script: JSON is JavaScript but for these two line ends, and "</" could close the script.
    static func script(_ list: String) -> String {
        list.replacingOccurrences(of: "\u{2028}", with: "\\u2028").replacingOccurrences(of: "\u{2029}", with: "\\u2029")
            .replacingOccurrences(of: "</", with: "<\\/")
    }
}
