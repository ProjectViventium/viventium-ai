import LightCore
import SwiftUI
import WebKit

/// Keep chat mounted, including its draft and any live call. Only the matching Mac
/// serves this view. The app never requests the desktop's loopback-only API.
struct MacSettings<Phone: View>: View {
    let paired: Paired
    let alone: Bool  // (its Mac does not answer)
    let phone: Phone

    @ViewBuilder
    var body: some View {
        if let page = paired.page?.macSettings, page.error == nil {
            SettingsPage(page: page, alone: alone, footer: UIHostingConfiguration { phone }.margins(.all, 0))
                .ignoresSafeArea(.container, edges: .bottom)  // (no line of text is cut above the home indicator)
        } else {
            ScrollView {
                VStack(spacing: 10) {
                    Label("Mac settings", systemImage: "desktopcomputer")
                        .font(Look.type(21, 620))
                    Text(paired.page?.macSettings.error ?? "Reconnect to your Mac to open its settings.").font(Look.type(16))
                    Button("Try again") { paired.page?.macSettings.open() }
                        .frame(minHeight: 44)
                        .buttonStyle(.bordered)
                }
                .multilineTextAlignment(.center)
                .padding(.horizontal, 32)
                .padding(.vertical, 24)
                phone
            }
        }
    }
}

/// One scroll owner. The iPhone's own controls stand natively below the document, so WebKit
/// keeps its viewport, sticky section links, keyboard handling and accessibility scrolling.
/// Nothing from the iPhone controls is exposed to the Mac's JavaScript.
final class SettingsWebView: WKWebView {
    fileprivate var drawn = false  // (it shows the Mac's settings, not an empty page)
    private var footer: (UIView & UIContentView)?
    private var watched: [NSKeyValueObservation] = []
    private var alone = false

    func show(_ configuration: any UIContentConfiguration, alone: Bool) {
        self.alone = alone
        if let footer {
            footer.configuration = configuration
        } else {
            let view = configuration.makeContentView()
            view.backgroundColor = .clear
            scrollView.contentInsetAdjustmentBehavior = .never
            scrollView.addSubview(view)
            footer = view
            // (the page grows and shrinks, and iOS takes its room back when the chat's keyboard goes away behind this sheet)
            watched = [scrollView.observe(\.contentSize) { [weak self] _, _ in
                MainActor.assumeIsolated { self?.setNeedsLayout() }
            }, scrollView.observe(\.contentInset) { [weak self] _, _ in
                MainActor.assumeIsolated { self?.setNeedsLayout() }
            }, observe(\.title) { web, _ in
                MainActor.assumeIsolated { web.setNeedsLayout() }
            }]
        }
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let width = scrollView.bounds.width
        guard let footer, width > 0 else { return }
        let fitting = CGSize(width: width, height: UIView.layoutFittingCompressedSize.height)
        // (not below a page of its own, Memory or another: call/ui on-phone.tsx. With no Mac there the way to a new code is in it)
        footer.isHidden = !alone && title?.hasPrefix("Settings · ") == true
        let height = footer.isHidden ? 0 : ceil(footer.systemLayoutSizeFitting(fitting,
                                                        withHorizontalFittingPriority: .required,
                                                        verticalFittingPriority: .fittingSizeLevel).height)
        let end = scrollView.contentSize.height
        let top = max(end, scrollView.bounds.height)  // (below the first screen until the page stands)
        footer.frame = CGRect(x: 0, y: top, width: width, height: height)
        let below = top - end + height + safeAreaInsets.bottom
        guard scrollView.contentInset.bottom != below else { return }
        scrollView.contentInset.bottom = below
        scrollView.verticalScrollIndicatorInsets.bottom = safeAreaInsets.bottom
    }
}

private struct SettingsPage: UIViewRepresentable {
    let page: MacSettingsPage
    let alone: Bool
    let footer: any UIContentConfiguration

    func makeUIView(context: Context) -> SettingsWebView { page.open() }
    func updateUIView(_ web: SettingsWebView, context: Context) { web.show(footer, alone: alone) }
    static func dismantleUIView(_ web: SettingsWebView, coordinator: ()) { web.scrollView.contentOffset = .zero }  // (opened again from its top)
}

/// The Mac's settings page, one for each page of the conversation: loaded and drawn behind the chat as soon as that stands,
/// then kept. A tap on Settings shows it as it is, and the page itself looks for news then. Put away it is in no window, so
/// WebKit counts it as hidden and it asks the Mac for nothing. A newer copy is drawn beside it and takes its place only then.
@MainActor @Observable
final class MacSettingsPage: NSObject, WKNavigationDelegate, WKUIDelegate {
    private(set) var error: String?
    @ObservationIgnored private var web: SettingsWebView?  // (the one the sheet shows)
    @ObservationIgnored private var coming: SettingsWebView?  // (on its way, under the chat)
    @ObservationIgnored private var wanted = false  // (a newer copy was asked for while one was on its way)
    @ObservationIgnored private(set) var looked = false  // (open, or still finishing its last change)
    @ObservationIgnored private var leaving: Task<Void, Never>?
    @ObservationIgnored var showFace = false

    // Show the menu immediately. Only a hold with old settings needs a fresh word from this Mac.
    func mood() async -> String? {
        guard paired.chatReady, let web, web.drawn, matches(web.url) else { return nil }
        let script = """
        const data = document.getElementById('soulface')?.dataset;
        const age = Date.now() - Date.parse(data?.asOf);
        if (age >= 0 && age < 60000) return data.mood || null;
        const response = await fetch('/api/token/settings?fresh=1', {
          cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(4000)
        });
        if (!response.ok) return null;
        const { companion, character } = await response.json();
        if (companion && character?.on)
          return character.bands.find(b => b.on && b.id === 'mood')?.word || null;
        """
        let word = (try? await web.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: .defaultClient)) as? String
        guard !Task.isCancelled, paired.chatReady, web === self.web, matches(web.url) else { return nil }
        return word
    }

    private func takeShortcut(_ page: SettingsWebView) {
        guard showFace, current, looked, page === web, page.drawn else { return }
        showFace = false
        page.evaluateJavaScript("window.dispatchEvent(new Event('viv:choose-soulface'))")
    }
    @ObservationIgnored private weak var shell: ShellCoordinator?
    @ObservationIgnored private let paired: Paired
    @ObservationIgnored private let origin: URL?
    @ObservationIgnored private var drawing: Task<Void, Never>?

    init(_ shell: ShellCoordinator, paired: Paired) {
        self.shell = shell
        self.paired = paired
        origin = paired.current
    }

    private var current: Bool { shell != nil && shell === paired.page && paired.current == origin }

    /// The conversation stands, or stands again: the settings are made ready under it, seen by nobody. One that is kept is
    /// followed by a newer copy, for the Mac may have a newer page now; again false: only when there is none.
    func prepare(again: Bool = true) {
        if again, looked, web != nil { wanted = true }
        guard current, shell?.settingsStore() != nil, let window = shell?.window, web == nil || again && !looked else { return }
        guard coming == nil else {
            wanted = wanted || again
            return
        }
        error = nil
        let next = made()
        coming = next
        next.frame = window.bounds
        next.alpha = 0
        next.isUserInteractionEnabled = false
        window.insertSubview(next, at: 0)  // (WebKit draws only what is in a window; this lies under everything in it)
        load(next)
    }

    /// The sheet takes it: at once as it stands, or on its way when nothing was ready yet.
    @discardableResult
    func open() -> SettingsWebView {
        leaving?.cancel()
        leaving = nil
        looked = true
        let retry = error != nil
        error = nil
        let new = web == nil && coming == nil
        let web = self.web ?? coming ?? made()
        self.web = web
        if web === coming { coming = nil }
        web.removeFromSuperview()
        web.alpha = 1
        web.isUserInteractionEnabled = true
        if new { load(web, retry: retry) }
        takeShortcut(web)
        // (the look may have been changed while it was in no window)
        web.evaluateJavaScript("""
        window.dispatchEvent(new StorageEvent('storage', { key: 'theme', newValue: localStorage.getItem('theme') })); 0
        """)
        return web
    }

    /// The sheet is gone: a fault told in it belongs to that opening alone, and one that never drew itself is not kept.
    func putAway() {
        showFace = false
        web?.pauseAllMediaPlayback(completionHandler: nil)  // (a voice being tried)
        guard let web, web.drawn else { return left() }
        // Done dismisses immediately. Keep the page for writes already in flight.
        // A Mac that never answers must not prevent a route change indefinitely.
        leaving?.cancel()
        leaving = Task { [weak self, weak web] in
            let script = """
            const saved = window.vivSettingsSaved;
            if (saved) await Promise.race([saved, new Promise(done => setTimeout(done, 12000))]);
            """
            _ = try? await web?.callAsyncJavaScript(script, arguments: [:], in: nil, contentWorld: .page)
            if !Task.isCancelled { self?.left() }
        }
    }

    private func left() {
        leaving = nil
        looked = false
        defer { shell?.resumeRoom() }
        error = nil
        if let web, !web.drawn, drawing == nil { drop(web) }
        guard wanted, coming == nil else { return }
        wanted = false
        prepare()
    }

    func close() {
        leaving?.cancel()
        leaving = nil
        [web, coming].forEach(drop)
    }

    private func drop(_ one: SettingsWebView?) {
        guard let one else { return }
        one.navigationDelegate = nil
        one.uiDelegate = nil
        one.stopLoading()
        if one.alpha == 0 { one.removeFromSuperview() }
        if one === web { web = nil }
        if one === coming { coming = nil }
        guard one === loading else { return }
        drawing?.cancel()
        drawing = nil
    }

    private func made() -> SettingsWebView {
        let setup = WKWebViewConfiguration()
        if let store = shell?.settingsStore() { setup.websiteDataStore = store }
        // WebKit can report a successful navigation even when the saved document's scripts are gone.
        let missing = """
        addEventListener('error', event => {
          if (event.target instanceof HTMLScriptElement) window.missingScript = true;
        }, true);
        """
        setup.userContentController.addUserScript(WKUserScript(source: missing, injectionTime: .atDocumentStart,
                                                                forMainFrameOnly: true, in: .defaultClient))
        let web = SettingsWebView(frame: .zero, configuration: setup)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.backgroundColor = .clear
        return web
    }

    private func load(_ web: SettingsWebView, retry: Bool = false) {
        guard current, let origin, shell?.settingsStore() != nil else {
            return failed(web, "Reconnect to your Mac to open its settings.")
        }
        let request = URLRequest(url: origin.appending(path: "settings/phone"), cachePolicy: .useProtocolCachePolicy, timeoutInterval: 12)
        // (until the conversation stands, or with the Mac away: the page of last time, which says itself what its Mac answers)
        if !retry, !paired.chatReady, let last = paired.lastPage, let document = last.settings, let url = request.url,
           let answer = last.answer(to: url, with: document) {
            web.loadSimulatedRequest(request, response: answer, responseData: document)
        } else {
            web.load(request)
        }
        drawing?.cancel()
        loading = web
        drawing = Task { [weak self, weak web] in
            for _ in 0 ..< 200 {
                try? await Task.sleep(for: .milliseconds(100))
                guard !Task.isCancelled, let web else { return }
                if web.isLoading { continue }
                let check = "document.querySelector('.vs-seg, .vs-access h2') ? 'ready' : window.missingScript ? 'missing' : ''"
                let state = try? await web.evaluateJavaScript(check, contentWorld: .defaultClient) as? String
                if state == "missing" { break }
                if state == "ready", !web.isLoading {
                    web.drawn = true
                    self?.takeShortcut(web)
                    break
                }
            }
            guard !Task.isCancelled, let self, let web else { return }
            drawing = nil
            if web === coming {
                coming = nil
                if web.drawn, !looked || self.web == nil {
                    drop(self.web)
                    self.web = web
                } else {
                    wanted = wanted || web.drawn
                    drop(web)
                }
            } else if web === self.web, !web.drawn {
                failed(web, "Couldn’t load your Mac’s settings.")
            }
            if web.alpha == 0 { web.removeFromSuperview() }
            guard wanted else { return }
            wanted = false
            prepare()
        }
    }
    @ObservationIgnored private weak var loading: SettingsWebView?  // (the one `drawing` waits for)

    /// Nothing of this one can be shown. The next opening, or Try again, begins anew; with nobody looking nothing is said.
    private func failed(_ one: WKWebView, _ why: String) {
        let shown = one === web
        drop(one as? SettingsWebView)
        guard looked, shown || web == nil else { return }
        Task { @MainActor [weak self] in self?.error = why }  // (never while SwiftUI is making the view)
    }

    func webView(_ web: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping @MainActor (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard current, let shell else { return completionHandler(.cancelAuthenticationChallenge, nil) }
        shell.answer(challenge, completionHandler)
    }

    private func matches(_ url: URL?) -> Bool {
        guard current, let url else { return false }
        return Address.origin(url.absoluteString) == origin && url.path == "/settings/phone"
    }

    func webView(_ web: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.targetFrame?.isMainFrame == true && matches(action.request.url) ? .allow : .cancel)
    }

    func webView(_ web: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        guard matches(response.response.url), let http = response.response as? HTTPURLResponse,
              http.statusCode == 200, http.mimeType == "text/html" else {
            decisionHandler(.cancel)
            let code = (response.response as? HTTPURLResponse)?.statusCode ?? 0
            if web === coming, (400 ..< 500).contains(code) { drop(self.web) }  // (this iPhone may not see them any more)
            return failed(web, code == 404
                ? "This Mac version only shares calls and chat. Update Viventium AI on your Mac for settings access."
                : code == 403 ? "Settings are unavailable on this connection. Reconnect on your home network." : Self.unreached)
        }
        decisionHandler(.allow)
    }

    private static let unreached = "Couldn’t reach Viventium AI. Check that your Mac is awake and connected."

    private func missed(_ web: WKWebView, _ error: Error) {
        guard (error as NSError).code != NSURLErrorCancelled else { return }
        failed(web, Self.unreached)
    }

    func webView(_ web: WKWebView, didFailProvisionalNavigation _: WKNavigation!, withError error: Error) { missed(web, error) }

    func webView(_ web: WKWebView, didFail _: WKNavigation!, withError error: Error) { missed(web, error) }

    func webViewWebContentProcessDidTerminate(_ gone: WKWebView) {
        guard looked, let web, gone === web else { return drop(gone as? SettingsWebView) }  // (iOS took a page nobody saw)
        drop(coming)
        web.drawn = false
        load(web)
    }

    func webView(_ web: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping @MainActor (WKPermissionDecision) -> Void) {
        decisionHandler(.deny)
    }
}
