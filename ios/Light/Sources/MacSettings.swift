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
                phone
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
                .padding(.bottom, 24)
            }
        } else {
            SettingsPage(paired: paired, header: UIHostingConfiguration {
                VStack(spacing: 0) {
                    phone
                    if loading { ProgressView("Opening Mac settings…").padding(.vertical) }
                }
            }.margins(.all, 0), loading: $loading, error: $error)
                .ignoresSafeArea(.container, edges: .bottom)  // (no line of text is cut above the home indicator)
        }
    }
}

/// One scroll owner. A native header above the document lets WebKit keep its own
/// viewport, sticky section links, keyboard handling and accessibility scrolling.
/// Nothing from the iPhone controls is exposed to the Mac's JavaScript.
private final class SettingsWebView: WKWebView {
    private var header: (UIView & UIContentView)?

    func show(_ configuration: any UIContentConfiguration) {
        if let header {
            header.configuration = configuration
        } else {
            let view = configuration.makeContentView()
            view.backgroundColor = .clear
            scrollView.contentInsetAdjustmentBehavior = .never
            scrollView.addSubview(view)
            header = view
        }
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        if scrollView.contentInset.bottom != safeAreaInsets.bottom {
            scrollView.contentInset.bottom = safeAreaInsets.bottom
            scrollView.verticalScrollIndicatorInsets.bottom = safeAreaInsets.bottom
        }
        let width = scrollView.bounds.width
        guard let header, width > 0 else { return }
        let fitting = CGSize(width: width, height: UIView.layoutFittingCompressedSize.height)
        let height = ceil(header.systemLayoutSizeFitting(fitting,
                                                        withHorizontalFittingPriority: .required,
                                                        verticalFittingPriority: .fittingSizeLevel).height)
        header.frame = CGRect(x: 0, y: -height, width: width, height: height)
        let previous = scrollView.contentInset.top
        guard previous != height else { return }
        let atTop = scrollView.contentOffset.y <= -previous + 1
        scrollView.contentInset.top = height
        if atTop { scrollView.contentOffset.y = -height }
    }
}

private struct SettingsPage: UIViewRepresentable {
    let paired: Paired
    let header: any UIContentConfiguration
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
                            cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12))
        return web
    }

    func updateUIView(_ web: SettingsWebView, context: Context) { web.show(header) }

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
                    ? "This Mac version only shares calls and chat. Update Viventium on your Mac for settings access."
                    : "Settings are unavailable on this connection. Reconnect on your home network."
                return decisionHandler(.cancel)
            }
            decisionHandler(.allow)
        }

        func webView(_ web: WKWebView, didFinish navigation: WKNavigation!) { parent.loading = false }

        private func failed(_ error: Error) {
            guard parent.error == nil, (error as NSError).code != NSURLErrorCancelled else { return }
            parent.error = "Couldn’t reach Viventium. Check that your Mac is awake and connected."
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
