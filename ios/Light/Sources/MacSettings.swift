import LightCore
import SwiftUI
import WebKit

/// Keep chat mounted, including its draft and any live call. Only the matching Mac
/// serves this view. The app never requests the desktop's loopback-only API.
struct MacSettings<Phone: View>: View {
    let paired: Paired
    let phone: Phone
    @State private var error: String?
    @State private var loading = true

    @ViewBuilder
    var body: some View {
        if let error {
            ScrollView {
                VStack(spacing: 10) {
                    Label("Mac settings", systemImage: "desktopcomputer")
                        .font(Look.type(21, 620))
                    Text(error).font(Look.type(16))
                    Button("Try again") { loading = true; self.error = nil }
                        .frame(minHeight: 44)
                        .buttonStyle(.bordered)
                }
                .multilineTextAlignment(.center)
                .padding(.horizontal, 32)
                .padding(.vertical, 24)
                phone
            }
        } else {
            SettingsPage(paired: paired, footer: UIHostingConfiguration { phone }.margins(.all, 0),
                         loading: $loading, error: $error)
                .ignoresSafeArea(.container, edges: .bottom)  // (no line of text is cut above the home indicator)
                .overlay(alignment: .top) {
                    if loading { ProgressView("Opening Mac settings…").padding(.vertical, 24).allowsHitTesting(false) }
                }
        }
    }
}

/// One scroll owner. The iPhone's own controls stand natively below the document, so WebKit
/// keeps its viewport, sticky section links, keyboard handling and accessibility scrolling.
/// Nothing from the iPhone controls is exposed to the Mac's JavaScript.
private final class SettingsWebView: WKWebView {
    private var footer: (UIView & UIContentView)?
    private var watched: [NSKeyValueObservation] = []

    func show(_ configuration: any UIContentConfiguration) {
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
            }]
        }
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        let width = scrollView.bounds.width
        guard let footer, width > 0 else { return }
        let fitting = CGSize(width: width, height: UIView.layoutFittingCompressedSize.height)
        let height = ceil(footer.systemLayoutSizeFitting(fitting,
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
    let paired: Paired
    let footer: any UIContentConfiguration
    @Binding var loading: Bool
    @Binding var error: String?

    func makeCoordinator() -> Delegate { Delegate(self) }

    func makeUIView(context: Context) -> SettingsWebView {
        let setup = WKWebViewConfiguration()
        let coordinator = context.coordinator
        guard let origin = paired.current, let store = paired.page?.settingsStore() else {
            Task { @MainActor in error = "Reconnect to your Mac to open its settings." }
            return SettingsWebView()
        }
        setup.websiteDataStore = store
        let web = SettingsWebView(frame: .zero, configuration: setup)
        web.navigationDelegate = coordinator
        web.uiDelegate = coordinator
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.backgroundColor = .clear
        web.load(URLRequest(url: origin.appending(path: "settings/phone"),
                            cachePolicy: .useProtocolCachePolicy, timeoutInterval: 12))
        return web
    }

    func updateUIView(_ web: SettingsWebView, context: Context) { web.show(footer) }

    static func dismantleUIView(_ web: SettingsWebView, coordinator: Delegate) {
        web.navigationDelegate = nil
        web.uiDelegate = nil
        web.stopLoading()
    }

    @MainActor
    final class Delegate: NSObject, WKNavigationDelegate, WKUIDelegate {
        private let parent: SettingsPage
        private let origin: URL?
        private weak var page: ShellCoordinator?

        init(_ parent: SettingsPage) {
            self.parent = parent
            self.origin = parent.paired.current
            self.page = parent.paired.page
        }

        func webView(_ web: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                     completionHandler: @escaping @MainActor (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
            guard let page, page === parent.paired.page else {
                return completionHandler(.cancelAuthenticationChallenge, nil)
            }
            page.answer(challenge, completionHandler)
        }

        private func matches(_ url: URL?) -> Bool {
            guard let url, let origin, parent.paired.current == origin, page != nil,
                  page === parent.paired.page else { return false }
            return Address.origin(url.absoluteString) == origin && url.path == "/settings/phone"
        }

        func webView(_ web: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
            let permitted = action.targetFrame?.isMainFrame == true && matches(action.request.url)
            decisionHandler(permitted ? .allow : .cancel)
        }

        func webView(_ web: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
            guard matches(response.response.url), let http = response.response as? HTTPURLResponse,
                  http.statusCode == 200, http.mimeType == "text/html" else {
                parent.error = (response.response as? HTTPURLResponse)?.statusCode == 404
                    ? "This Mac version only shares calls and chat. Update Viventium AI on your Mac for settings access."
                    : "Settings are unavailable on this connection. Reconnect on your home network."
                return decisionHandler(.cancel)
            }
            decisionHandler(.allow)
        }

        func webView(_ web: WKWebView, didCommit navigation: WKNavigation!) { parent.loading = false }

        private func failed(_ error: Error) {
            guard parent.error == nil, (error as NSError).code != NSURLErrorCancelled else { return }
            parent.error = "Couldn’t reach Viventium AI. Check that your Mac is awake and connected."
        }

        func webView(_ web: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            failed(error)
        }

        func webView(_ web: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            failed(error)
        }

        func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
            parent.error = "The settings page closed. Your conversation is still open."
        }

        func webView(_ web: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                     initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                     decisionHandler: @escaping @MainActor (WKPermissionDecision) -> Void) {
            decisionHandler(.deny)
        }
    }
}
