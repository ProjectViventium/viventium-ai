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
    @Binding var settings: Bool
    let lift: ThreadLift
    @AppStorage("phoneAppearance") private var appearance = PhoneAppearance.system
    @Environment(\.scenePhase) private var scene

    func makeCoordinator() -> ShellCoordinator {
        ShellCoordinator(paired: paired, call: call, nearby: nearby, settings: $settings, lift: lift)
    }

    // A previous Mac UI renders its desktop toolbar even on a paired phone. Its
    // React router changes the page without asking WKNavigationDelegate. Keep the
    // conversation mounted and route only that toolbar's settings controls here.
    private static let phoneSettings = """
    (() => {
      const show = () => window.webkit.messageHandlers.vivPair.postMessage('settings');
      window.vivPhoneSettings = show;
      // Earlier Mac pages own the renderer but their desktop-only presence request
      // leaves it off. Use that page's normal preference events after React mounts.
      // No desktop settings request, extra renderer, microphone or new room.
      const root = document.documentElement;
      const key = 'viventium.soul.body';
      const bodies = ['Field','Filament','Dot','Face','Tree','Brain','Brie'];
      if (location.pathname === '/') {
        const save = () => {
          try {
            const face = localStorage.getItem(key) || '';
            const size = localStorage.getItem('viventium.conversation.size') || '';
            window.webkit.messageHandlers.vivPair.postMessage({face, size});
          } catch {}
        };
        window.addEventListener('storage', e => { if (e.key === key) save(); });
        window.addEventListener('viv:soul-body', save);
        window.addEventListener('pagehide', save);
        document.addEventListener('change', e => {
          if (e.target.closest?.('.vx-thread-size,.viv-face-menus')) requestAnimationFrame(save);
        });
        document.addEventListener('click', e => {
          if (e.target.closest?.('.vx-compact-touch')) requestAnimationFrame(save);
        });
        window.vivKeepFace = save;
      }
      const enable = () => window.dispatchEvent(new CustomEvent('viv:soul-saved',
        { detail: { shown: 'soulface', bands: {} } }));
      window.vivLegacyFace = () => {
        if (location.pathname !== '/' || document.querySelector('.vx-phone-tools')) return;
        const room = document.querySelector('header.vx-toolbar + .vx-room:not([hidden])');
        const size = room?.querySelector('.vx-stage .vx-thread-size select');
        if (!size) return;
        const bar = room.previousElementSibling;
        const existing = bar.querySelector('.viv-face-menus');
        if (existing?.source === size) return;
        existing?.remove();
        const group = document.createElement('div');
        group.className = 'viv-face-menus';
        group.source = size;
        group.setAttribute('role','group');
        group.setAttribute('aria-label','Soulface controls');
        const add = (name, options) => {
          const label = document.createElement('label');
          const select = document.createElement('select');
          select.setAttribute('aria-label',name);
          for (const option of options) select.add(option);
          label.append(select);
          group.append(label);
          return select;
        };
        const face = add('Soulface', bodies.map(name => new Option(name, name.toLowerCase())));
        try {
          const saved = localStorage.getItem(key);
          if (bodies.some(name => name.toLowerCase() === saved)) face.value = saved;
        } catch {}
        face.onchange = () => {
          try {
            localStorage.setItem(key,face.value);
            window.dispatchEvent(new StorageEvent('storage',{key,newValue:face.value}));
            enable();
          } catch { face.setCustomValidity('Cannot save this face on this phone.'); face.reportValidity(); }
        };
        const scale = add('Soulface size',Array.from(size.options,o => new Option(o.text,o.value)));
        scale.value = size.value;
        scale.onchange = () => {
          size.value = scale.value;
          size.dispatchEvent(new Event('change',{bubbles:true}));
        };
        group.sync = () => { if (scale.value !== size.value) scale.value = size.value; };
        bar.append(group);
        const settingsButton = bar.querySelector('.startcap > button');
        settingsButton?.setAttribute('aria-label','Settings');
        enable();
        setTimeout(() => {
          if (group.isConnected && room.querySelector('.vx-identity')) enable();
        }, 380);
        window.vivPresent = meter => {
          const large = meter?.height > 0;
          root.toggleAttribute('data-viv-active', !!meter);
          root.toggleAttribute('data-legacy-call',large);
          if (large) {
            root.style.setProperty('--call-top',meter.top + 'px');
            root.style.setProperty('--call-height',meter.height + 'px');
          } else {
            root.style.removeProperty('--call-top');
            root.style.removeProperty('--call-height');
          }
          return large && !!room.querySelector('.vx-soul canvas[data-body][data-activity]');
        };
      };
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
          header.vx-toolbar:has(.viv-face-menus) .startcap button:first-child {
            font-size: 0; width: 44px; padding: 0; gap: 0; display: grid; place-items: center;
          }
          .viv-face-menus {
            position: absolute; top: 7px; left: 56px; right: 104px; margin: auto;
            display: flex; width: max-content; max-width: calc(100% - 160px);
            align-items: center; border-radius: 24px; pointer-events: auto;
            background: var(--chat-glass,rgba(128,128,128,.09));
            box-shadow: inset 0 0 0 1px var(--chat-edge,rgba(128,128,128,.18));
          }
          .viv-face-menus label { min-width: 0; position: relative; }
          .viv-face-menus label+label::before { content:''; position:absolute; left:0; top:13px; height:18px; width:1px; background:currentColor; opacity:.22 }
          .viv-face-menus label::after { content:''; position:absolute; right:11px; top:18px; width:6px; height:6px; border:solid currentColor; border-width:0 1px 1px 0; transform:rotate(45deg); pointer-events:none }
          .viv-face-menus select {
            appearance:none; background:transparent; color:inherit; border:0; padding:0 24px 0 13px;
            height:44px; width:100%; min-width:54px; font:560 14px -apple-system,system-ui;
          }
          .viv-face-menus select:active { background:rgba(128,128,128,.12); border-radius:22px }
          @media (max-width: 349px) {
            .viv-face-menus {left:46px; right:95px; max-width:calc(100% - 141px)}
            .viv-face-menus select {font-size:13px;padding-inline:9px 21px}
          }
          header.vx-toolbar:has(.viv-face-menus) + .vx-room .vx-stage .vx-thread-size {display:none}
          html[data-legacy-call] .vx-chat { visibility:hidden }
          html[data-legacy-call] .vx-chat .vx-stage {
            position:fixed; inset:var(--call-top) 0 auto; height:var(--call-height);
            visibility:visible; background:#0d0e11; overflow:hidden;
          }
          html[data-legacy-call] .vx-locus { --face-side:min(100cqh,100cqw) }
          html[data-legacy-call] .vx-stage :is(.vx-soul-label,.vx-active-work,.vx-compact-touch,.vx-orbit) {visibility:hidden}
          html[data-viv-active] header.vx-toolbar:has(+ .vx-room:not([hidden])),
          html[data-viv-active] header.vx-toolbar + .vx-room .vx-compose-foot { visibility: hidden }
        `;
        document.head.append(style);
      }, { once: true });
    })();
    """

    // This controller is exclusive to the main conversation. Refresh the scripts
    // together so a reload of the same web view also uses the latest choice.
    static func prepareConversation(_ content: WKUserContentController, paired: Paired) {
        let muted = paired.chatMuted, appearance = paired.appearance
        content.removeAllUserScripts()
        // next-themes reads this before first paint. Import an existing choice
        // on upgrade instead of resetting someone's preferred appearance.
        let theme = """
        if (location.pathname === '/') {
          try {
            const body = '\(paired.face?.rawValue ?? "")', scale = '\(paired.scale?.rawValue ?? "")';
            if (body) localStorage.setItem('viventium.soul.body', body);
            if (scale) localStorage.setItem('viventium.conversation.size', scale);
            const theme = '\(appearance?.rawValue ?? "")';
            if (theme) localStorage.setItem('theme', theme);
            else window.webkit.messageHandlers.vivPair.postMessage('theme:' + (localStorage.getItem('theme') || 'system'));
          } catch {}
        }
        """
        content.addUserScript(WKUserScript(source: theme, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        content.addUserScript(WKUserScript(source: "document.documentElement?.setAttribute('data-viv-phone', ''); document.documentElement?.setAttribute('data-viv-inline', ''); window.vivInlineVoice = true; window.vivChatMuted = \(muted);",
                                           injectionTime: .atDocumentStart, forMainFrameOnly: true))
        if #available(iOS 26, *) {
            content.addUserScript(WKUserScript(source: "document.documentElement?.setAttribute('data-viv-glass', 'box');",
                                               injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        content.addUserScript(WKUserScript(source: phoneSettings, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        content.addUserScript(WKUserScript(source: painted, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        content.addUserScript(WKUserScript(source: ownBar, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
    }

    /// The app's own bar stands over the page's, whose controls stay there unseen, are pressed for him (press) and say what the
    /// bar shows. The page keeps the bar's place free above its lines too. A page without the three modes keeps its bar.
    private static let ownBar = """
    (() => {
      if (location.pathname !== '/') return;
      const sheet = new CSSStyleSheet();
      const under = '.vx-chat:is([data-on-call], :has(.vx-phone-modes))';
      sheet.replaceSync(`.vx-phone-tools:has(.vx-phone-modes) { visibility: hidden; }
        ${under} { padding-top: 58px; } ${under} .vx-conversation { padding-top: 0; }`);
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
      let said;
      const look = () => {
        const modes = [...document.querySelectorAll('.vx-phone-tools .vx-phone-modes button')];
        const now = !modes.length ? 'noBar' : 'bar:' + modes.findIndex((b) => b.getAttribute('aria-busy') === 'true')
          + (modes.every((b) => b.disabled) ? ':off' : '');
        if (now === said) return;
        said = now;
        window.webkit.messageHandlers.vivPair.postMessage(now);
      };
      new MutationObserver(look).observe(document.body,
        { childList: true, subtree: true, attributes: true, attributeFilter: ['aria-busy', 'disabled'] });
      look();
    })();
    """

    func makeUIView(context: Context) -> WKWebView {
        let setup = WKWebViewConfiguration()
        setup.websiteDataStore = .default()
        setup.websiteDataStore.proxyConfigurations = proxy.map { [$0] } ?? []
        setup.allowsInlineMediaPlayback = true
        setup.mediaTypesRequiringUserActionForPlayback = []
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivCall")
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivPainted")
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivPair")
        Self.prepareConversation(setup.userContentController, paired: paired)
        let web = context.coordinator.made(setup)
        paired.page = context.coordinator
        // (the scanned link once: the page pairs itself; a Mac that does not answer is said within 12 s, never a blank page)
        // (the Mac says of each page itself that it is asked for afresh, and of a page's files that they stay: with a load that
        // ignores what is kept, this iPhone fetched all of them again at every opening)
        let first = URLRequest(url: paired.request(on: origin), cachePolicy: .useProtocolCachePolicy, timeoutInterval: paired.away == nil ? 12 : 6)
        let round = paired.round, waiting = paired
        let both = paired.cookieHosts
        Task { @MainActor [weak web] in
            await Self.share(setup.websiteDataStore.httpCookieStore, among: both)
            guard waiting.round == round else { return }
            web?.load(first)
        }
        paired.recheck = { [weak shell = context.coordinator] in shell?.checkConnection() }
        // (her words stand on the call's own bar until the page says it is in the room again)
        nearby?.pageCut { [weak call] in Task { @MainActor in if let call, [.joining, .on].contains(call.phase) { call.words.page(away: true) } } }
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
        if (next) window.vivLegacyFace?.();
        if (next === ready) return;
        ready = next;
        if (ready) window.vivKeepFace?.();
        window.webkit.messageHandlers.vivPair.postMessage(ready ? 'chatReady' : 'chatWaiting');
      };
      new MutationObserver(records => {
        if (!wrap?.isConnected || records.some(r => r.target === wrap)) sync();
      }).observe(document.body, { childList: true, subtree: true });
      sync();
      document.addEventListener('change', () => requestAnimationFrame(() =>
        document.querySelector('.viv-face-menus')?.sync?.()));
      document.addEventListener('click', e => {
        if (e.target.closest?.('.vx-compact-touch')) requestAnimationFrame(() =>
          document.querySelector('.viv-face-menus')?.sync?.());
      });
      let pending = false;
      const observe = () => {
        if (pending || !content()) return;
        pending = true;
        requestAnimationFrame(() => requestAnimationFrame(() => {
          pending = false;
          const node = content();
          if (!node) return;
          window.vivLegacyFace?.();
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
        context.coordinator.showFace(scene == .active && (call.phase == .on || call.phase == .joining))
        nearby?.inFront(scene != .background)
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

    /// Keep the same Soulface and room alive through Chat → Call → Chat.
    /// Send a coalesced level, never PCM. No sampling while hidden or in the background.
    func showFace(_ show: Bool) {
        guard current, let web = main, show != (meter != nil) else { return }
        meter?.cancel()
        meter = nil
        guard show else {
            web.evaluateJavaScript("window.vivPresent?.(null)")
            return
        }
        meter = Task { @MainActor [weak web, weak call] in
            var last: NSDictionary?
            var ticks = 0
            while !Task.isCancelled, let call, let web, call.phase == .on || call.phase == .joining {
                let live = call.mediaReady
                let level = live && (!call.soundOff || TestVoice.on) ? call.ears.level : 0
                let data: [String: Any] = [
                    "top": 0, "height": 0, "live": live, "mode": call.mode,
                    "input": live && !call.micMuted && call.heSpeaks ? 0.6 : 0,
                    "output": (level * 25).rounded() / 25
                ]
                if last?.isEqual(to: data) != true || ticks >= 12 {
                    await withCheckedContinuation { continuation in
                        web.callAsyncJavaScript("window.vivPresent?.(meter)", arguments: ["meter": data],
                                               in: nil, in: .page) { _ in continuation.resume() }
                    }
                    last = data as NSDictionary
                    ticks = 0
                }
                ticks += 1
                do { try await Task.sleep(for: .milliseconds(80)) } catch { return }
            }
        }
    }

    private let boxGlass = UIVisualEffectView()

    /// Apple's glass for the page's message box, where the page says it stands (call/ui lib/phone-glass.ts). It lies under
    /// the page in the page's own scroll view, so iOS moves both as one, with the keyboard too. An older Mac says nothing
    /// and keeps its own.
    private func glaze(_ box: [Double]) {
        guard #available(iOS 26, *), let web = main, box.count == 5, box.allSatisfy({ abs($0) <= 5000 }), box[2] > 0, box[3] > 0, box[4] >= 0
        else { return boxGlass.removeFromSuperview() }
        if boxGlass.superview == nil {
            boxGlass.effect = UIGlassEffect(style: .regular)
            boxGlass.isUserInteractionEnabled = false
            web.scrollView.insertSubview(boxGlass, at: 0)
        }
        boxGlass.cornerConfiguration = .uniformCorners(radius: .fixed(box[4]))
        boxGlass.frame = CGRect(x: box[0], y: box[1], width: box[2], height: box[3])
    }

    func closePage() {
        main?.scrollView.panGestureRecognizer.removeTarget(self, action: #selector(observePagePan))
        meter?.cancel()
        meter = nil
        closed = true
        lift.reset()
        if !callUsesRoute { nearby?.stop() }
    }
    func applySoulScale(_ choice: Paired.Scale) {
        guard current, paired.scale == choice, let web = main, let url = web.url,
              url.path.isEmpty || url.path == "/", Address.origin(url.absoluteString) == paired.current else { return }
        Shell.prepareConversation(web.configuration.userContentController, paired: paired)
        let script = """
        if (location.pathname !== '/') return;
        try { localStorage.setItem('viventium.conversation.size', size); } catch {}
        window.dispatchEvent(new CustomEvent('viv:phone-size', {detail: {size}}));
        const legacy = document.querySelector('.vx-thread-size:not(.vx-phone-body) select');
        if (legacy && legacy.value !== size) {
          legacy.value = size;
          legacy.dispatchEvent(new Event('change', {bubbles: true}));
        }
        """
        web.callAsyncJavaScript(script, arguments: ["size": choice.rawValue], in: nil, in: .page, completionHandler: nil)
    }

    enum Control { case mode(String), settings, sound }

    /// A control of the bar over the page, while nobody talks: the page's own is pressed, found by its place, never by its words.
    func press(_ control: Control) {
        guard current, let web = main, web.url?.path == "/" || web.url?.path == "" else { return }
        let find = switch control {
        case .mode(let id):
            ".vx-phone-modes button:nth-of-type(\((CallSession.modes.firstIndex { $0.id == id } ?? -1) + 1))"
        case .settings: ".vx-phone-settings"
        case .sound: ".vx-call-controls > button:not(.vx-phone-settings)"
        }
        web.callAsyncJavaScript("const button = document.querySelector(find); if (button && !button.disabled) button.click();",
                                arguments: ["find": find], in: nil, in: .page, completionHandler: nil)
    }

    private var sendingHeight = false
    private var queuedHeight: CGFloat?
    func liftThread(_ fraction: CGFloat) {
        guard current, let web = main, let url = web.url, url.path.isEmpty || url.path == "/",
              Address.origin(url.absoluteString) == paired.current else { return }
        if sendingHeight { queuedHeight = fraction; return }
        sendingHeight = true
        web.callAsyncJavaScript("window.dispatchEvent(new CustomEvent('viv:thread-height',{ detail:{fraction,controls} }))",
            arguments: ["fraction": fraction, "controls": lift.controls], in: nil, in: .page) { [weak self] _ in
                guard let self else { return }
                self.sendingHeight = false
                if let latest = self.queuedHeight {
                    self.queuedHeight = nil
                    self.liftThread(latest)
                }
            }
    }

    private var applied: PhoneAppearance?

    func applyAppearance(_ choice: PhoneAppearance) {
        guard current, choice != applied, paired.appearance == choice,
              let web = main, let url = web.url, url.path.isEmpty || url.path == "/",
              Address.origin(url.absoluteString) == paired.current else { return }
        applied = choice
        Shell.prepareConversation(web.configuration.userContentController, paired: paired)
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

    private let lift: ThreadLift
    init(paired: Paired, call: CallSession, nearby: PeerRoute?, settings: Binding<Bool>, lift: ThreadLift) {
        self.lift = lift
        _settings = settings
        self.nearby = nearby
        self.paired = paired
        self.call = call
        attempt = paired.round
    }

    // An indirect scroll (including Mirroring) can move WebKit’s outer scroll
    // view without dispatching touchmove or wheel inside the transcript. Observe
    // the existing recognizer. Do not replace its delegate or take touches.
    // Like iOS scroll indicators, the divider fades a moment after the scroll ENDS, not after it began.
    @objc private func observePagePan(_ pan: UIPanGestureRecognizer) {
        guard current, !settings, paired.chatReady, !lift.dragging, lift.travel >= 16, let web = main else { return }
        if lift.visible {
            if [.changed, .ended, .cancelled].contains(pan.state) { lift.reveal() }
            return
        }
        guard pan.state == .began || pan.state == .changed else { return }
        let delta = pan.translation(in: web)
        let start = pan.location(in: web).y - delta.y
        guard abs(delta.y) >= 3, abs(delta.y) > abs(delta.x),
              start >= lift.top, start < web.bounds.height - 76 else { return }
        lift.reveal()
    }

    func made(_ setup: WKWebViewConfiguration) -> WKWebView {
        let web = WKWebView(frame: .zero, configuration: setup)
        if main == nil {
            main = web
            web.scrollView.panGestureRecognizer.addTarget(self, action: #selector(observePagePan))
        }
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        // Let the shell's appearance show through during a keyboard resize.
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.backgroundColor = .clear
        return web
    }

    private var enrolling = false

    // Only after this Mac has accepted this phone and the room has actually joined.
    // Use the isolated WebKit world and HttpOnly cookie. The document never handles
    // the signing material. An older host simply renews its cookie with a 204.
    private func refreshCompanion() async {
        guard current, !enrolling, !paired.viaAway, paired.problem == nil,
              let origin = paired.current, origin == paired.address, let web = main,
              let page = web.url, Address.origin(page.absoluteString) == origin,
              let pin = paired.scanned ?? paired.root.map(TrustPin.digest) else { return }
        enrolling = true
        defer { enrolling = false }
        let script = """
        if (location.origin !== new URL(expected).origin || location.pathname !== '/') return null;
        for (const delay of [0, 400, 1200, 3200]) {
            if (delay) await new Promise(resolve => setTimeout(resolve, delay));
            const r = await fetch('/api/token/pair', {
                method: 'PUT', mode: 'same-origin', credentials: 'same-origin',
                redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(3500),
                headers: {'Content-Type': 'application/json', 'X-Viventium-Relay':'enroll'},
                body: JSON.stringify({trusted:true})
            });
            if (r.status === 503) continue;
            if (r.status !== 200 || !r.headers.get('Content-Type')?.startsWith('application/json')) return null;
            return await r.text();
        }
        return null;
        """
        let data: String? = await withCheckedContinuation { continuation in
            web.callAsyncJavaScript(script, arguments: ["expected":origin.absoluteString],
                                    in: nil, in: .defaultClient) { result in
                continuation.resume(returning: (try? result.get()) as? String)
            }
        }
        guard let data, current, main === web, web.url == page, paired.current == origin,
              (paired.scanned ?? paired.root.map(TrustPin.digest)) == pin else { return }
        let saved = await Task.detached(priority: .utility) {
            CompanionRelay.save(origin: origin, pin: pin, descriptor: data)
        }.value
        if saved, current, paired.current == origin, !paired.pendingScan { nearby?.enrollmentUpdated() }
    }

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

    /// Whether the Mac still answers the page shown (asked after this iPhone's network moved, or back in front): a quiet
    /// look from the page itself; no answer within 6 s goes the other way, with nothing for the person to do.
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
    // Give Settings the conversation's existing WebKit store and pinned route only.
    // It has no call bridge, app script handlers, downloads or capture permissions.
    func settingsStore() -> WKWebsiteDataStore? {
        guard current, paired.chatReady, let web = main,
              let url = web.url, Address.origin(url.absoluteString) == paired.current else { return nil }
        return web.configuration.websiteDataStore
    }

    func answer(_ challenge: URLAuthenticationChallenge,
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
            paired.bar = nil
            paired.heard()
            boxGlass.removeFromSuperview()
        }
    }

    func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
        if current, web === main {
            call.words.page(away: true)
            paired.again()
        }
    }

    /// The page takes the tap itself. One from an earlier Mac does not know it: its own button is pressed as soon as it can be.
    private static let handTap = """
    const tap = window.vivTapped = { mode, left }, until = Date.now() + left;
    window.dispatchEvent(new Event('vivTapped'));
    const gone = () => { if (document.hidden && window.vivTapped === tap) delete window.vivTapped; };
    document.addEventListener('visibilitychange', gone, { once: true });
    const press = () => {
      if (window.vivTapped !== tap || Date.now() > until || document.hidden || window.vivCallActive
          || document.querySelector('.vx-phone-modes [aria-busy="true"]')) return;
      const button = document.querySelectorAll('.vx-phone-modes button')[place];  // (by its place: every page keeps the order, not the words)
      if (!button || button.disabled) return void setTimeout(press, 100);
      delete window.vivTapped;
      button.click();
    };
    setTimeout(press, 1500);
    """

    private func missed(_ error: Error) {
        guard current else { return }
        let failure = error as NSError
        // (cancelled: a trust refusal already said why, or a newer load took over; a download is not a miss)
        if failure.domain == NSURLErrorDomain, failure.code == NSURLErrorCancelled { return }
        if failure.domain == "WebKitErrorDomain", failure.code == 102 { return }  // (frame load interrupted: a download)
        var said = "\(failure.domain) \(failure.code)"
        if let under = failure.userInfo[NSUnderlyingErrorKey] as? NSError { said += " / \(under.domain) \(under.code)" }
        if let path = failure.userInfo["_NSURLErrorNWPathKey"] { said += " / \(path)" }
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
            if url.path == "/pair", nearby.awaitingEnrollment { return decisionHandler(.allow) }
            guard let header = http.value(forHTTPHeaderField: "X-Viventium-Nearby") else {
                if nearby.resumeDirectPage() {
                    web.configuration.websiteDataStore.proxyConfigurations = []
                    decisionHandler(.allow)
                    return
                }
                decisionHandler(.cancel)
                paired.unreachable()
                return
            }
            Task { @MainActor in
                do {
                    try await nearby.prepareVoice(header, udp: http.value(forHTTPHeaderField: "X-Viventium-Nearby-UDP"),
                                                  handoff: http.value(forHTTPHeaderField: "X-Viventium-Handoff") == "1")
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
                if path == "/", let tap = paired.takeTap() {  // (tapped while this page was still on its way)
                    let place = CallSession.modes.firstIndex { $0.id == tap.mode } ?? -1
                    main?.callAsyncJavaScript(Self.handTap, arguments: ["mode": tap.mode, "left": tap.left, "place": place],
                                              in: nil, in: .page, completionHandler: nil)
                }
            } else if (page.path == "/" || page.path.isEmpty),
                      let body = message.body as? [String: Any],
                      let y = body["threadTop"] as? CGFloat, let height = body["travel"] as? CGFloat,
                      let scrolling = body["scrolling"] as? Bool {
                guard let web = main, y.isFinite, y <= web.bounds.height,
                      height.isFinite, height <= web.bounds.height else { return }
                lift.measured(y, travel: height, scroll: scrolling)
            } else if (page.path == "/" || page.path.isEmpty),
                      let glass = (message.body as? [String: String])?["glass"] {
                lift.lit(glass)
            } else if (page.path == "/" || page.path.isEmpty),
                      let box = (message.body as? [String: [Double]])?["box"] {
                glaze(box)
            } else if (page.path == "/" || page.path.isEmpty),
                      let pick = message.body as? [String: String] {
                let face = pick["face"].flatMap(Paired.Face.init)
                let size = pick["size"].flatMap(Paired.Scale.init)
                if paired.remember(face: face, scale: size) {
                    Shell.prepareConversation(controller, paired: paired)
                }
            } else if page.path == "/pair", let event = message.body as? String {
                if event == "retry" { paired.unreachable("connection lost") }
                if event == "scan" { paired.startScan() }
            } else if page.path == "/" || page.path.isEmpty, let event = message.body as? String {
                if event.hasPrefix("theme:"), let value = PhoneAppearance(rawValue: String(event.dropFirst(6))) {
                    paired.adoptAppearance(value)
                }
                if event == "settings", !paired.reaching, paired.problem == nil {
                    main?.endEditing(true)
                    settings = true
                }
                if event == "muteChat" || event == "unmuteChat" {
                    paired.chatMuted = event == "muteChat"
                    Shell.prepareConversation(controller, paired: paired)
                }
                if event == "noBar" { paired.bar = nil }
                if event.hasPrefix("bar:") {  // (Shell.ownBar: the place of the waiting mode or -1, then "off")
                    let part = event.dropFirst(4).split(separator: ":"), place = part.first.flatMap { Int($0) } ?? -1
                    paired.bar = .init(waits: CallSession.modes.indices.contains(place) ? CallSession.modes[place].id : nil,
                                       pressable: part.count < 2)
                }
                if event == "chatReady" || event == "chatWaiting" {
                    paired.chatReady = event == "chatReady"
                    // An earlier Mac page never posts "joined"; its ready composer is the connected room
                    // (.vx-connect gone), so a new scan is kept and survives a reopen.
                    if event == "chatReady" && paired.pendingScan { paired.joined() }
                    if let choice = paired.appearance { applyAppearance(choice) }
                }
                if event.hasPrefix("tap:") { paired.pageKeeps(event.dropFirst(4)) }
                if event == "apart" { call.words.page(away: true) }
                if event == "joined" {
                    call.words.page(away: false)
                    checkNumber += 1
                    paired.joined()
                    Task { [weak self] in await self?.refreshCompanion() }
                    main?.evaluateJavaScript("window.vivKeepFace?.()")
                }
                if event == "lost" { paired.roomLost(onPeer: nearby?.usesPeerRoute == true) }
            }
            return
        }
        guard message.name == "vivCall", message.webView === main, origin.url == mac,
              let page = main?.url, Address.origin(page.absoluteString) == mac,
              page.path == "/" || page.path.isEmpty else { return }
        if case let .success(handOff) = HandOff.accept(message.body, from: origin.url,
                                                       mainFrame: message.frameInfo.isMainFrame, paired: mac) {
            guard !paired.calling else { return }
            paired.dropTap()  // (this is its call)
            let inline = (message.body as? [String: Any])?["inline"] as? Bool == true
            let choice = inline ? handOff.mode : nil
            guard !inline || CallSession.modes.contains(where: { $0.id == choice }) else {
                callActive(false)
                return
            }
            let root = paired.root, scanned = paired.scanned
            guard root != nil || scanned != nil else { callActive(false); return }
            checkNumber += 1
            paired.holdPage()
            callUsesRoute = nearby != nil
            callActive(true)
            call.start(handOff, initialMode: choice, alternate: paired.alternateHost, preferAlternate: !paired.viaAway, nearby: nearby,
                       readReplies: { [weak self] body in await self?.fetchReplies(body) }, trusts: { trust, name in
                TrustPin.decide(trust, host: name, pinned: root, scanned: scanned).isTrusted
            }, finished: { [weak self, paired, nearby] in
                // A background web process can vanish while CallKit still owns the ICE connection.
                self?.callUsesRoute = false
                if self?.closed != false { nearby?.stop() }
                paired.releasePage()
                self?.callActive(false)  // A replacement page joins on its own.
            })
        } else if !paired.calling { callActive(false) }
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
