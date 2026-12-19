import LightCore
import SwiftUI
import UIKit
import WebKit
import Network

/// The Mac serves the full-screen conversation. WebKit handles chat, Send, attachments (the page's file
/// picker) and download (saved, then the share sheet: Save to Files). Nothing of the page is rebuilt here.
///
/// - TrustPin checks every challenge WebKit forwards for the Mac, including downloads and WebSockets.
///   Verification uses the paired or scanned root. A refusal cancels the request.
/// - Where it goes: the Mac's own pages stay here. Phone settings open locally over chat. A link
///   anywhere else opens in Safari.
/// - The home address comes from the code. The Mac may also advertise a tailnet address for use away.
///   The page's pairing cookie is copied to both, so one pairing holds at either (call/ui/app/api/token/pairing.ts).
/// - Out of reach: home, then away, then quietly again; a network move or coming back to the front tries at once.
/// - The call: the page's microphone button, in this app only, posts {serverUrl, token, mode} to `vivCall`
///   (call/ui/lib/native-call.ts). LightCore HandOff accepts it only from the paired page’s main frame.
struct Shell: UIViewRepresentable {
    let origin: URL
    let paired: Paired
    let call: CallSession
    let nearby: PeerRoute?
    let proxy: ProxyConfiguration?
    let presenting: Bool
    @Binding var settings: Bool
    @AppStorage("phoneAppearance") private var appearance = PhoneAppearance.system
    @Environment(\.scenePhase) private var scene

    func makeCoordinator() -> ShellCoordinator {
        ShellCoordinator(paired: paired, call: call, nearby: nearby, settings: $settings)
    }

    // A previous Mac UI renders its desktop toolbar even on a paired phone. Its
    // React router changes the page without asking WKNavigationDelegate. Keep the
    // conversation mounted and route only that toolbar's settings controls here.
    private static let phoneSettings = """
    (() => {
      const show = () => window.webkit.messageHandlers.vivPair.postMessage('settings');
      window.vivPhoneSettings = show;
      const toolbar = 'header.vx-toolbar';
      const settings = toolbar + ' .startcap > button.vx-action:first-child';
      const finder = toolbar + ' .endcap > button.vx-action[aria-haspopup="dialog"]';
      const open = event => {
        event.preventDefault();
        event.stopImmediatePropagation();
        show();
      };
      window.addEventListener('click', event => {
        if (location.pathname === '/' && event.target instanceof Element &&
            event.target.closest(settings + ', ' + finder)) open(event);
      }, true);
      window.addEventListener('keydown', event => {
        if (location.pathname !== '/' || event.isComposing || event.defaultPrevented ||
            !(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey) return;
        if (event.key === ',' || (document.querySelector(finder) &&
            ['f','1','2','3','4','5','6','7','8'].includes(event.key))) open(event);
      }, true);
      document.addEventListener('DOMContentLoaded', () => {
        // The toolbar can mount after hydration or a transition from pairing.
        const style = document.createElement('style');
        // Earlier hosts ship the Mac toolbar. Keep the original live
        // controls and their handlers, reflow them into its single top row.
        style.textContent = finder + '{ display: none !important }' + `
          html:has(header.vx-toolbar + .vx-room:not([hidden])) { --vx-bar: 58px }
          header.vx-toolbar:has(+ .vx-room:not([hidden])) {
            height: 58px; grid-template-rows: 58px; padding-inline: 10px;
            background: transparent; box-shadow: none; backdrop-filter: none;
            -webkit-backdrop-filter: none; pointer-events: none;
          }
          header.vx-toolbar:has(+ .vx-room:not([hidden])) .startcap button {
            pointer-events: auto; min-height: 44px; border-radius: 24px;
          }
          header.vx-toolbar:has(+ .vx-room:not([hidden])) :is(.schemes,.crumb) { display: none }
          header.vx-toolbar + .vx-room .vx-chat .vx-composer {
            padding-block: 7px; filter: none; backdrop-filter: none; -webkit-backdrop-filter: none;
          }
          header.vx-toolbar + .vx-room .vx-composer > div:first-child { border: none }
          header.vx-toolbar + .vx-room .vx-draft { margin-bottom: 0 }
          header.vx-toolbar + .vx-room .vx-compose-foot {
            position: fixed; top: 7px; right: 10px; height: 44px;
            display: flex; flex-direction: row-reverse; gap: 4px;
          }
          header.vx-toolbar + .vx-room .vx-compose-foot button {
            min-width: 44px; min-height: 44px; border-radius: 50%;
          }
          header.vx-toolbar + .vx-room .vx-input-devices button[data-slot=toggle] {
            background: var(--chat-ink); color: var(--chat-ground);
          }
          html[data-viv-active] header.vx-toolbar:has(+ .vx-room:not([hidden])),
          html[data-viv-active] header.vx-toolbar + .vx-room .vx-compose-foot { visibility: hidden }
        `;
        document.head.append(style);
      }, { once: true });
    })();
    """

    // This controller is exclusive to the main conversation. Refresh the scripts
    // together so a reload of the same web view also uses the latest choice.
    static func prepareConversation(_ content: WKUserContentController, muted: Bool, appearance: PhoneAppearance?) {
        content.removeAllUserScripts()
        // next-themes reads this before first paint. Import an existing choice
        // on upgrade instead of resetting someone's preferred appearance.
        let theme = """
        if (location.pathname === '/') {
          try {
            const theme = '\(appearance?.rawValue ?? "")';
            if (theme) localStorage.setItem('theme', theme);
            else window.webkit.messageHandlers.vivPair.postMessage('theme:' + (localStorage.getItem('theme') || 'system'));
          } catch {}
        }
        """
        content.addUserScript(WKUserScript(source: theme, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        content.addUserScript(WKUserScript(source: "document.documentElement?.setAttribute('data-viv-phone', ''); window.vivChatMuted = \(muted);",
                                           injectionTime: .atDocumentStart, forMainFrameOnly: true))
        content.addUserScript(WKUserScript(source: phoneSettings, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        content.addUserScript(WKUserScript(source: painted, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
    }

    func makeUIView(context: Context) -> WKWebView {
        let setup = WKWebViewConfiguration()
        #if DEBUG
        setup.websiteDataStore = PhoneTrial.store()
        #else
        setup.websiteDataStore = .default()
        #endif
        setup.websiteDataStore.proxyConfigurations = proxy.map { [$0] } ?? []
        setup.allowsInlineMediaPlayback = true
        setup.mediaTypesRequiringUserActionForPlayback = []
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivCall")
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivPainted")
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivPair")
        Self.prepareConversation(setup.userContentController, muted: paired.chatMuted, appearance: paired.appearance)
        let web = context.coordinator.made(setup)
        #if DEBUG
        PhoneTrial.note(nearby == nil ? "standard route" : "nearby TLS verified")
        #endif
        // (the scanned link once: the page pairs itself; a Mac that does not answer is said within 12 s, never a blank page)
        let first = URLRequest(url: paired.request(on: origin), cachePolicy: nearby == nil ? .useProtocolCachePolicy : .reloadIgnoringLocalCacheData,
                               timeoutInterval: paired.away == nil ? 12 : 6)
        let round = paired.round, waiting = paired
        let both = paired.cookieHosts
        Task { @MainActor [weak web] in
            #if DEBUG
            if CallSession.simulator || TestVoice.quiet {
                // No hardware output from a greeting before the tester can reach
                // the speaker control. The separate LiveKit test leg records to file.
                await web?.setAllMediaPlaybackSuspended(true)
                PhoneTrial.note("recorded trial web playback suspended")
            }
            #endif
            await Self.share(setup.websiteDataStore.httpCookieStore, among: both)
            guard waiting.round == round else { return }
            web?.load(first)
        }
        paired.recheck = { [weak shell = context.coordinator] in shell?.checkConnection() }
        Nearby.shared.ask()  // (paired before, from a cold start: whether Local Network was refused is known)
        Task { [weak web] in  // (no answer at all, as when iPhone holds the load for its Local Network question)
            try? await Task.sleep(for: .seconds(14))
            guard let web, waiting.round == round, waiting.reaching, !waiting.answered else { return }
            web.stopLoading()
            waiting.unreachable()
        }
        return web
    }

    /// Loaded is not seen: a page can load empty and draw itself later with its scripts (the pair page stays empty
    /// while it pairs, then goes on). This tells the app once the page shows its first words, two frames later, so the
    /// reaching screen lifts onto a drawn page, never onto an empty one.
    static let painted = """
    (() => {
      // The theme switch has accessible text even on an empty page. Only the page's own
      // content can dismiss the waiting screen, after the view's fade has started.
      const content = () => {
        const main = document.querySelector('main:not([aria-busy="true"])');
        if (!main) return null;
        return Array.from(main.querySelectorAll('textarea, [role="status"], h1, button')).find(node =>
          node.getClientRects().length && (!node.checkVisibility ||
            node.checkVisibility({ opacityProperty: true, visibilityProperty: true })));
      };
      // Both the current and previous Mac UI render .vx-connect precisely
      // while the composer is waiting. Never infer readiness from a page load.
      let wrap, ready;
      const sync = () => {
        if (!wrap?.isConnected) wrap = document.querySelector('.vx-compose-wrap');
        const next = location.pathname === '/' && !!wrap &&
          !wrap.querySelector('.vx-connect') && !!wrap.querySelector('.vx-composer textarea');
        if (next === ready) return;
        ready = next;
        window.webkit.messageHandlers.vivPair.postMessage(ready ? 'chatReady' : 'chatWaiting');
      };
      new MutationObserver(records => {
        if (!wrap?.isConnected || records.some(r => r.target === wrap)) sync();
      }).observe(document.body, { childList: true, subtree: true });
      sync();
      let pending = false;
      const observe = () => {
        if (pending || !content()) return;
        pending = true;
        requestAnimationFrame(() => requestAnimationFrame(() => {
          pending = false;
          const node = content();
          if (!node) return;
          watch.disconnect();
          document.removeEventListener('transitionend', observe, true);
          document.removeEventListener('animationend', observe, true);
          window.webkit.messageHandlers.vivPainted.postMessage(location.pathname);
        }));
      };
      // CSS transitions can reveal content without another DOM mutation.
      document.addEventListener('transitionend', observe, true);
      document.addEventListener('animationend', observe, true);
      const watch = new MutationObserver(observe);
      watch.observe(document.documentElement, { childList: true, subtree: true, attributes: true,
        attributeFilter: ['aria-busy', 'style', 'class', 'hidden'] });
      observe();
    })();
    """

    func updateUIView(_ web: WKWebView, context: Context) {
        context.coordinator.applyAppearance(appearance)
        context.coordinator.showFace(scene == .active && call.phase != .idle, expanded: presenting)
    }

    /// The page's pairing cookie, copied from whichever of the Mac's names has it to the others, so one pairing holds at
    /// home and away (the Mac takes a cookie signed for either of its names).
    static func share(_ store: WKHTTPCookieStore, among hosts: [String]) async {
        guard hosts.count == 2 else { return }
        let all = await store.allCookies()
        let pairings = hosts.compactMap { host in
            all.first { $0.domain.lowercased() == host && $0.name == "vx_phone" && $0.path == "/api/token"
                && $0.isSecure && $0.isHTTPOnly }
        }
        // pairing.ts gives every redemption the same lifetime. A new scan can finish
        // before the first room joins. Keep the last joined route only for ties.
        guard let cookie = pairings.max(by: {
            ($0.expiresDate ?? .distantPast) < ($1.expiresDate ?? .distantPast)
        }) else { return }
        for host in hosts where host != cookie.domain.lowercased()
            && !pairings.contains(where: { $0.domain.lowercased() == host && $0.value == cookie.value }) {
            var made: [HTTPCookiePropertyKey: Any] = [
                .name: cookie.name, .value: cookie.value, .domain: host, .path: cookie.path, .secure: "TRUE",
                HTTPCookiePropertyKey("HttpOnly"): "TRUE", .sameSitePolicy: HTTPCookieStringPolicy.sameSiteStrict,
            ]
            if let end = cookie.expiresDate { made[.expires] = end }
            if let copy = HTTPCookie(properties: made) { await store.setCookie(copy) }
        }
    }

    static func dismantleUIView(_ web: WKWebView, coordinator: ShellCoordinator) {
        coordinator.closePage()
        web.configuration.userContentController.removeScriptMessageHandler(forName: "vivCall")
        web.configuration.userContentController.removeScriptMessageHandler(forName: "vivPainted")
        web.configuration.userContentController.removeScriptMessageHandler(forName: "vivPair")
        web.stopLoading()
    }
}

@MainActor
final class ShellCoordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate {
    private let paired: Paired
    private let call: CallSession
    private let attempt: Int
    private var closed = false
    private var current: Bool { !closed && attempt == paired.round }
    private let nearby: PeerRoute?

    private var callUsesRoute = false

    private var meter: Task<Void, Never>?
    private var expandedMeter = false

    /// Keep the same Soulface and room alive through Chat → Call → Chat.
    /// Send a coalesced level, never PCM. No sampling while hidden or in the background.
    func showFace(_ show: Bool, expanded: Bool) {
        guard current, let web = main else { return }
        // Changing screens only changes layout. Keep the same audio source
        // while chatting, without stealing focus from the text field.
        guard show != (meter != nil) || (show && expanded != expandedMeter) else { return }
        meter?.cancel()
        meter = nil
        expandedMeter = expanded
        if !show {
            web.evaluateJavaScript("window.vivPresent?.(null)")
            return
        }
        if expanded { web.endEditing(true) }
        meter = Task { @MainActor [weak web, weak call] in
            var last: NSDictionary?
            var ticks = 0
            while !Task.isCancelled, let call, let web, call.phase != .idle, call.screenUp == expanded {
                let frame = expanded ? call.faceFrame : .zero
                if !expanded || frame.height > 0 {
                    let live = call.mediaReady
                    let level = live && (!call.soundOff || TestVoice.on) ? call.ears.level : 0
                    let data: [String: Any] = [
                        "top": frame.minY, "height": frame.height, "live": live, "mode": call.mode,
                        "input": live && !call.micMuted && call.heSpeaks ? 0.6 : 0,
                        "output": (level * 25).rounded() / 25
                    ]
                    // A slow web view can have only one update in flight. Poll once
                    // a second at rest to notice loss or recovery of its renderer.
                    if last?.isEqual(to: data) != true || ticks >= 12 {
                        let visible: Bool = await withCheckedContinuation { continuation in
                            web.callAsyncJavaScript("return window.vivPresent?.(meter) === true",
                                arguments: ["meter": data], in: nil, in: .page) { result in
                                continuation.resume(returning: (try? result.get()) as? Bool == true)
                            }
                        }
                        guard !Task.isCancelled, call.screenUp == expanded else { return }
                        if expanded { call.faceVisible = visible }
                        last = data as NSDictionary
                        ticks = 0
                    }
                    ticks += 1
                }
                try? await Task.sleep(for: .milliseconds(80))
            }
        }
    }

    func closePage() {
        meter?.cancel()
        meter = nil
        closed = true
        if !callUsesRoute { nearby?.stop() }
    }
    private var applied: PhoneAppearance?

    func applyAppearance(_ choice: PhoneAppearance) {
        guard current, choice != applied, paired.appearance == choice,
              let web = main, let url = web.url, url.path.isEmpty || url.path == "/",
              Address.origin(url.absoluteString) == paired.current else { return }
        applied = choice
        Shell.prepareConversation(web.configuration.userContentController, muted: paired.chatMuted, appearance: choice)
        let script = """
        if (location.pathname !== '/') return;
        try { localStorage.setItem('theme', choice); } catch {}
        window.dispatchEvent(new StorageEvent('storage', { key: 'theme', newValue: choice }));
        """
        web.callAsyncJavaScript(script, arguments: ["choice": choice.rawValue], in: nil, in: .page, completionHandler: nil)
    }

    private weak var main: WKWebView?
    private var checkNumber = 0
    private var saving: [ObjectIdentifier: URL] = [:]
    private var sheets: [ObjectIdentifier: UIViewController] = [:]

    @Binding private var settings: Bool

    init(paired: Paired, call: CallSession, nearby: PeerRoute?, settings: Binding<Bool>) {
        _settings = settings
        self.nearby = nearby
        self.paired = paired
        self.call = call
        attempt = paired.round
    }

    func made(_ setup: WKWebViewConfiguration) -> WKWebView {
        let web = WKWebView(frame: .zero, configuration: setup)
        if main == nil { main = web }
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        // Let the shell's appearance show through during a keyboard resize.
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.backgroundColor = .clear
        #if DEBUG
        web.isInspectable = true
        #endif
        return web
    }

    /// Whether the Mac still answers the page shown (asked after this iPhone's network moved, or back in front): a quiet
    /// look from the page itself; no answer within 6 s goes the other way, with nothing for the person to do.
    private func fetchReplies(_ body: [String: String]) async -> String? {
        guard current, paired.calling, let web = main, let mac = paired.current,
              let page = web.url, Address.origin(page.absoluteString) == mac,
              page.path == "/" || page.path.isEmpty else { return nil }
        let script = """
        if (location.origin !== new URL(expected).origin || location.pathname !== '/') return null;
        const r = await fetch('/api/token', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            mode: 'same-origin', credentials: 'same-origin', redirect: 'error',
            cache: 'no-store', signal: AbortSignal.timeout(2500),
            body: JSON.stringify({ replies: payload })
        });
        return r.ok ? await r.text() : null;
        """
        let text: String? = await withCheckedContinuation { continuation in
            web.callAsyncJavaScript(script, arguments: ["expected": mac.absoluteString, "payload": body],
                                    in: nil, in: .defaultClient) { result in
                continuation.resume(returning: (try? result.get()) as? String)
            }
        }
        guard current, paired.calling, paired.current == mac, main === web, web.url == page else { return nil }
        return text
    }

    func checkConnection() {
        guard current, let web = main else { return }
        checkNumber += 1
        let number = checkNumber
        // The user can start a draft while HEAD is in flight. A late timeout
        // or 5xx must leave the current document (and its files) alive, too.
        let look = """
        // Keep the mounted session in charge of recovery. On an older Mac,
        // do not throw away the composer if a late HTTP response fails.
        if (window.vivWake) { window.vivWake(); return 204; }
        const keep = () => window.vivDraft || document.querySelector('.vx-composer textarea')?.value ||
            window.vivCallActive;
        if (keep()) return 204;
        try {
            const r = await fetch(location.origin + '/', {
                method: 'HEAD', cache: 'no-store', signal: AbortSignal.timeout(6000)
            });
            return keep() ? 204 : r.status;
        } catch (error) {
            if (keep()) return 204;
            throw error;
        }
        """
        web.callAsyncJavaScript(look, arguments: [:], in: nil, in: .page) { [weak self, weak web] result in
            // A newer check, navigation or joined room supersedes this response.
            guard let self, current, checkNumber == number, let web, web === main else { return }
            switch result {
            case let .failure(error): self.lost(error)
            case let .success(code) where (code as? Int ?? 0) >= 500:
                self.lost(URLError(.badServerResponse))
            default: break
            }
        }
    }

    // -- Trust --

    // Trust evaluation can take network time. Complete the challenge only for the
    // page and pin which requested it, even if the user scans again in the meantime.
    private func answer(_ challenge: URLAuthenticationChallenge,
                        _ finish: @escaping @MainActor (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard current else { return finish(.cancelAuthenticationChallenge, nil) }
        let space = challenge.protectionSpace
        let host = space.host
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = space.serverTrust, paired.isHisMac(host) else { return finish(.performDefaultHandling, nil) }
        let pinned = paired.root, scanned = paired.scanned, other = paired.nameToConfirm
        Task { @MainActor in
            let (decision, both) = await Task.detached(priority: .userInitiated) {
                let result = TrustPin.decide(trust, host: host, pinned: pinned, scanned: scanned)
                if case let .trusted(pin) = result, let root = pin ?? pinned, let other {
                    return (result, TrustPin.alsoNames(other, trust: trust, root: root))
                }
                return (result, false)
            }.value
            guard current, paired.scanned == scanned, paired.isHisMac(host) else {
                return finish(.cancelAuthenticationChallenge, nil)
            }
            switch decision {
            case let .trusted(pin):
                if let pin {
                    guard paired.root == pinned || paired.root == pin else {
                        return finish(.cancelAuthenticationChallenge, nil)
                    }
                    paired.pin(pin)
                }
                if other == paired.nameToConfirm { paired.confirmNames(both) }
                finish(.useCredential, URLCredential(trust: trust))
            case let .refused(why):
                paired.refused(why)
                finish(.cancelAuthenticationChallenge, nil)
            }
        }
    }

    func webView(_: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping @MainActor (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        answer(challenge, completionHandler)
    }

    func download(_: WKDownload, didReceive challenge: URLAuthenticationChallenge,
                  completionHandler: @escaping @MainActor (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        answer(challenge, completionHandler)
    }

    // -- The Mac out of reach (another Wi-Fi, asleep, Local Network not allowed): said plainly, tried again --

    func webView(_ web: WKWebView, didFailProvisionalNavigation _: WKNavigation!, withError error: Error) {
        if web === main { missed(error) }
    }

    func webView(_ web: WKWebView, didFail _: WKNavigation!, withError error: Error) {
        if web === main { missed(error) }
    }

    func webView(_ web: WKWebView, didCommit _: WKNavigation!) {
        if current, web === main {
            applied = nil
            checkNumber += 1
            paired.heard()
        }
    }

    func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
        if current, web === main { paired.again() }
    }

    private func missed(_ error: Error) {
        guard current else { return }
        let failure = error as NSError
        // (cancelled: a trust refusal already said why, or a newer load took over; a download is not a miss)
        if failure.domain == NSURLErrorDomain, failure.code == NSURLErrorCancelled { return }
        if failure.domain == "WebKitErrorDomain", failure.code == 102 { return }  // (frame load interrupted: a download)
        var said = "\(failure.domain) \(failure.code)"
        if let under = failure.userInfo[NSUnderlyingErrorKey] as? NSError { said += " / \(under.domain) \(under.code)" }
        if let path = failure.userInfo["_NSURLErrorNWPathKey"] { said += " / \(path)" }
        #if DEBUG
        PhoneTrial.note("load error "+failure.domain+" "+String(failure.code))
        #endif
        paired.lastMiss = said
        if paired.problem == nil { paired.unreachable(Self.short(failure)) }
    }

    /// The page shown found the Mac gone (its look after a network move failed): the other way, quietly.
    func lost(_ error: Error) {
        guard current, !paired.reaching, paired.problem == nil else { return }
        paired.lost(Self.short(error as NSError))
    }

    /// What the phone said, in a few words, for the (i).
    static func short(_ failure: NSError) -> String {
        guard failure.domain == NSURLErrorDomain else { return "no answer" }
        switch failure.code {
        case NSURLErrorTimedOut: return "no answer"
        case NSURLErrorCannotConnectToHost: return "unreachable"
        case NSURLErrorCannotFindHost, NSURLErrorDNSLookupFailed: return "name not found"
        case NSURLErrorNotConnectedToInternet: return "offline"
        case NSURLErrorNetworkConnectionLost: return "connection lost"
        case NSURLErrorSecureConnectionFailed, NSURLErrorServerCertificateUntrusted: return "not trusted"
        default: return "no answer"
        }
    }

    // -- Where it goes --

    private static func web(_ url: URL) -> Bool { ["https", "http"].contains(url.scheme?.lowercased() ?? "") }

    private func onHisMac(_ url: URL) -> Bool { url.scheme == "https" && paired.isHisMac(url.host ?? "") }

    func webView(_ web: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if current, web === main, paired.calling, action.targetFrame?.isMainFrame == true,
           onHisMac(url), !action.shouldPerformDownload {
            paired.again()  // Deferred until the call leg has closed.
            return decisionHandler(.cancel)
        }
        if ["about", "blob", "data"].contains(url.scheme ?? "") || onHisMac(url) {
            return decisionHandler(action.shouldPerformDownload ? .download : .allow)
        }
        // Only a web link the user tapped can open in Safari. Ignore scripts and other schemes.
        if action.targetFrame?.isMainFrame != false, action.navigationType == .linkActivated, Self.web(url) {
            UIApplication.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ web: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        let disposition = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        let attachment = disposition.lowercased().hasPrefix("attachment")
        if current, response.isForMainFrame, let http = response.response as? HTTPURLResponse, let url = http.url, onHisMac(url),
           let told = http.value(forHTTPHeaderField: "X-Viventium-Away"), let away = URL(string: told) {
            paired.learn(away: away)  // (the Mac's other way in, kept for when home does not answer)
        }
        guard current else { return decisionHandler(.cancel) }
        if let nearby, web === main, response.isForMainFrame, !attachment, response.canShowMIMEType,
           let http = response.response as? HTTPURLResponse, let url = http.url,
           Address.origin(url.absoluteString) == paired.current, (200..<300).contains(http.statusCode) {
            guard let header = http.value(forHTTPHeaderField: "X-Viventium-Nearby") else {
                decisionHandler(.cancel)
                paired.unreachable()
                return
            }
            Task { @MainActor in
                do {
                    try await nearby.prepareVoice(header, udp: http.value(forHTTPHeaderField: "X-Viventium-Nearby-UDP"))
                    #if DEBUG
                    PhoneTrial.note("nearby page and voice ready")
                    #endif
                    decisionHandler(current ? .allow : .cancel)
                } catch {
                    decisionHandler(.cancel)
                    if current { paired.unreachable() }
                }
            }
            return
        }
        decisionHandler(attachment || !response.canShowMIMEType ? .download : .allow)
    }

    // -- Another window of the Mac's page (Settings, a file): a sheet; closing it goes back to the conversation --

    // WKWebView and any sheet are text and file surfaces. Only a native call can capture audio.
    func webView(_: WKWebView, requestMediaCapturePermissionFor _: WKSecurityOrigin,
                 initiatedByFrame _: WKFrameInfo, type _: WKMediaCaptureType,
                 decisionHandler: @escaping @MainActor (WKPermissionDecision) -> Void) {
        decisionHandler(.deny)
    }

    func webView(_ web: WKWebView, createWebViewWith setup: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures _: WKWindowFeatures) -> WKWebView? {
        guard let url = action.request.url, onHisMac(url) else {
            if let url = action.request.url, action.navigationType == .linkActivated, Self.web(url) {
                UIApplication.shared.open(url)
            }
            return nil
        }
        // WebKit supplies a configuration copy, but its content controller can be shared.
        // Give the sheet only its own marker. The conversation keeps its call bridges.
        let content = WKUserContentController()
        content.addUserScript(WKUserScript(source: "window.vivSheet = true;", injectionTime: .atDocumentStart,
                                           forMainFrameOnly: true))
        setup.userContentController = content
        let sheet = made(setup)
        let holder = UIViewController()
        holder.view = sheet
        holder.navigationItem.rightBarButtonItem = UIBarButtonItem(
            systemItem: .done, primaryAction: UIAction { [weak self, weak sheet] _ in
                if let sheet { self?.close(sheet) }
            })
        let frame = UINavigationController(rootViewController: holder)
        sheets[ObjectIdentifier(sheet)] = frame
        top(of: web)?.present(frame, animated: true)
        return sheet
    }

    func webViewDidClose(_ web: WKWebView) { close(web) }

    private func close(_ web: WKWebView) {
        sheets.removeValue(forKey: ObjectIdentifier(web))?.dismiss(animated: true)
    }

    private func top(of view: UIView) -> UIViewController? {
        var shown = view.window?.rootViewController
        while let next = shown?.presentedViewController { shown = next }
        return shown
    }

    // -- Downloads: kept in this app's temporary folder, then the share sheet --

    func webView(_: WKWebView, navigationAction _: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_: WKWebView, navigationResponse _: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing _: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping @MainActor (URL?) -> Void) {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        let name = (suggestedFilename as NSString).lastPathComponent
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        } catch {
            return completionHandler(nil)
        }
        let file = folder.appendingPathComponent(name.isEmpty || name == ".." ? "file" : name)
        saving[ObjectIdentifier(download)] = file
        completionHandler(file)
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = saving.removeValue(forKey: ObjectIdentifier(download)), let web = download.webView,
              let shown = top(of: web) else { return }
        let share = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        share.completionWithItemsHandler = { _, _, _, _ in  // (saved or not: the private copy goes)
            try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        }
        share.popoverPresentationController?.sourceView = web
        shown.present(share, animated: true)
    }

    func download(_ download: WKDownload, didFailWithError _: Error, resumeData _: Data?) {
        if let file = saving.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        }
    }

    // -- The page hands its call over --

    private func callActive(_ active: Bool) {
        guard current else { return }
        main?.callAsyncJavaScript("document.documentElement.toggleAttribute('data-viv-active', active); window.vivCallActive = active; window.dispatchEvent(new CustomEvent('vivCallActive', { detail: active }));",
                                  arguments: ["active": active], in: nil, in: .page, completionHandler: nil)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard current, let mac = paired.current, message.frameInfo.isMainFrame else { return }
        let from = message.frameInfo.securityOrigin
        var origin = URLComponents()
        origin.scheme = from.protocol
        origin.host = from.host
        if from.port != 0 { origin.port = from.port }
        if message.name == "vivPainted" || message.name == "vivPair" {
            guard message.webView === main, origin.url == mac, let page = main?.url,
                  Address.origin(page.absoluteString) == mac else { return }
            if message.name == "vivPainted" {
                guard let path = message.body as? String, path == page.path || (path == "/" && page.path.isEmpty)
                else { return }
                paired.reached()
            } else if page.path == "/pair", let event = message.body as? String {
                if event == "retry" { paired.unreachable("connection lost") }
                if event == "scan" { paired.startScan() }
            } else if page.path == "/" || page.path.isEmpty, let event = message.body as? String {
                if event.hasPrefix("theme:"), let value = PhoneAppearance(rawValue: String(event.dropFirst(6))) {
                    paired.adoptAppearance(value)
                }
                if event == "settings", !call.screenUp, !paired.reaching, paired.problem == nil {
                    main?.endEditing(true)
                    settings = true
                }
                if event == "muteChat" || event == "unmuteChat" {
                    paired.chatMuted = event == "muteChat"
                    Shell.prepareConversation(controller, muted: paired.chatMuted, appearance: paired.appearance)
                }
                if event == "chatReady" || event == "chatWaiting" {
                    paired.chatReady = event == "chatReady"
                    if let choice = paired.appearance { applyAppearance(choice) }
                }
                if event == "joined" {
                    checkNumber += 1
                    paired.joined()
                    #if DEBUG
                    PhoneTrial.note("web room joined")
                    #endif
                }
                if event == "lost" { paired.roomLost(onPeer: nearby != nil) }
            }
            return
        }
        guard message.name == "vivCall", message.webView === main, origin.url == mac,
              let page = main?.url, Address.origin(page.absoluteString) == mac,
              page.path == "/" || page.path.isEmpty else { return }
        if case let .success(handOff) = HandOff.accept(message.body, from: origin.url,
                                                       mainFrame: message.frameInfo.isMainFrame, paired: mac) {
            guard !paired.calling else { call.shown = true; return }
            let root = paired.root, scanned = paired.scanned
            guard root != nil || scanned != nil else { return }
            checkNumber += 1
            paired.holdPage()
            callUsesRoute = nearby != nil
            callActive(true)
            call.start(handOff, alternate: paired.alternateHost, preferAlternate: !paired.viaAway, nearby: nearby,
                       readReplies: { [weak self] body in await self?.fetchReplies(body) }, trusts: { trust, name in
                TrustPin.decide(trust, host: name, pinned: root, scanned: scanned).isTrusted
            }, finished: { [weak self, paired, nearby] in
                // A background web process can vanish while CallKit still owns the ICE connection.
                self?.callUsesRoute = false
                if self?.closed != false { nearby?.stop() }
                paired.releasePage()
                self?.callActive(false)  // A replacement page joins on its own.
            })
        }
    }
}

/// The bridge holds its handler weakly (WebKit keeps a strong one).
final class WeakHandler: NSObject, WKScriptMessageHandler {
    private weak var target: WKScriptMessageHandler?

    init(_ target: WKScriptMessageHandler) { self.target = target }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(controller, didReceive: message)
    }
}
