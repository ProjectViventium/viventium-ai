import LightCore
import AVFoundation
import SwiftUI
import UIKit
import WebKit
import Network

// This choice travels with the app. Older phones and older paired pages keep the web player.
private let voiceNoteGlass = Bundle.main.object(forInfoDictionaryKey: "ViventiumVoiceNoteGlass") as? Bool == true

/// The Mac serves the full-screen conversation. WebKit handles chat, Send, attachments (the page's file
/// picker) and downloads (Files for local chat, Share for other attachments). Nothing of the page is rebuilt here.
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
            const palette = localStorage.getItem('viventium.palette') || '';
            window.webkit.messageHandlers.vivPair.postMessage({face, size, palette});
          } catch {}
        };
        // Settings writes in another view. A Mac change paints in this one.
        // Keep the confirmed value in storage, never a preview on the page.
        window.addEventListener('storage', e => { if (e.key === key || e.key === 'viventium.palette') save(); });
        if (root) new MutationObserver(save).observe(root, {attributeFilter: ['data-palette']});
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
        if let test = TestVoice.page {
            content.addUserScript(WKUserScript(source: test, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        // next-themes reads this before first paint. Import an existing choice
        // on upgrade instead of resetting someone's preferred appearance.
        let theme = """
        if (location.pathname === '/') {
          window.vivNoteCamera = true;
          window.vivFeedback = kind => {
            if (kind === 'selection' || kind === 'snap') window.webkit.messageHandlers.vivPair.postMessage(kind);
          };
          addEventListener('viv:selection', () => window.vivFeedback('selection'));
          try {
            const body = '\(paired.face?.rawValue ?? "")', scale = '\(paired.scale?.rawValue ?? "")';
            if (body) localStorage.setItem('viventium.soul.body', body);
            if (scale) localStorage.setItem('viventium.conversation.size', scale);
            const palette = '\(paired.palette?.rawValue ?? "")';
            if (palette) localStorage.setItem('viventium.palette', palette);
            const theme = '\(appearance?.rawValue ?? "")';
            if (theme) localStorage.setItem('theme', theme);
            else window.webkit.messageHandlers.vivPair.postMessage('theme:' + (localStorage.getItem('theme') || 'system'));
          } catch {}
        }
        """
        content.addUserScript(WKUserScript(source: theme, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        // WebKit also calls a scripted click a link activation. Only a real press in this
        // document can ask for Mail. The page cannot call this isolated handler itself.
        content.addUserScript(WKUserScript(source: """
            document.addEventListener('click', event => {
              if (!event.isTrusted || event.defaultPrevented) return;
              const link = event.target.closest?.('a[href]');
              if (link?.protocol !== 'mailto:' || link.hasAttribute('download')) return;
              event.preventDefault();
              window.webkit.messageHandlers.vivMail.postMessage(link.href);
            });
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .defaultClient))
        content.addUserScript(WKUserScript(source: "document.documentElement?.setAttribute('data-viv-phone', ''); document.documentElement?.setAttribute('data-viv-inline', ''); window.vivInlineVoice = true; window.vivChatMuted = \(muted);",
                                           injectionTime: .atDocumentStart, forMainFrameOnly: true))
        if #available(iOS 26, *) {
            let notes = voiceNoteGlass ? "document.documentElement?.setAttribute('data-viv-voice-glass', '');" : ""
            content.addUserScript(WKUserScript(source: "document.documentElement?.setAttribute('data-viv-glass', 'box');" + notes,
                                               injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        let kept = paired.lastPage
        if kept == nil, KeptPage.locked { paired.blind = true }
        content.addUserScript(WKUserScript(source: """
        if (location.pathname === '/') {
          window.vivStays = \(paired.stays);
          window.vivLast = \(KeptPage.script(kept?.said ?? "[]"));
          window.vivMac = '\(paired.pinned?.base64EncodedString() ?? "")';
          window.vivUnsent = \(KeptPage.script(paired.unsent));
          window.vivKeeps = \(!paired.pendingScan);  // (what waits there, and words in the box, are given to the next page)
          // (a file of a kept page that is not here, and that no Mac gives now)
          addEventListener('error', (e) => {
            if (e.target?.tagName === 'SCRIPT' || e.target?.rel === 'stylesheet')
              window.webkit.messageHandlers.vivPair.postMessage('missing');
          }, true);
        }
        """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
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

    // Do not spend the opening time while WebKit cannot paint, including permission sheets.
    private static func whileActive(ticks: Int, waiting: () -> Bool) async {
        var left = ticks
        while left > 0, waiting() {
            let active = UIApplication.shared.applicationState == .active
            do { try await Task.sleep(for: .milliseconds(100)) } catch { return }
            if active && UIApplication.shared.applicationState == .active { left -= 1 }
        }
    }

    func makeUIView(context: Context) -> WKWebView {
        let setup = WKWebViewConfiguration()
        setup.websiteDataStore = .default()
        setup.websiteDataStore.proxyConfigurations = proxy.map { [$0] } ?? []
        setup.allowsInlineMediaPlayback = true
        setup.mediaTypesRequiringUserActionForPlayback = []
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivCall")
        setup.userContentController.add(WeakHandler(context.coordinator), name: "vivPainted")
        setup.userContentController.addScriptMessageHandler(WeakHandler(context.coordinator), contentWorld: .page, name: "vivPair")
        setup.userContentController.addScriptMessageHandler(WeakHandler(context.coordinator), contentWorld: .page, name: "vivNoteInput")
        setup.userContentController.add(WeakHandler(context.coordinator), contentWorld: .defaultClient, name: "vivMail")
        paired.stays = paired.alternateHost == nil
            || PeerRoute.atOnce(origin: origin, scanned: paired.scanned, root: paired.root)
        Self.prepareConversation(setup.userContentController, paired: paired)
        let web = context.coordinator.made(setup)
        paired.page = context.coordinator
        // (the scanned link once: the page pairs itself; a Mac that does not answer is said within 12 s, never a blank page)
        // (the Mac says of each page itself that it is asked for afresh, and of a page's files that they stay: with a load that
        // ignores what is kept, this iPhone fetched all of them again at every opening)
        let first = URLRequest(url: paired.request(on: origin), cachePolicy: .useProtocolCachePolicy, timeoutInterval: paired.away == nil ? 12 : 6)
        let round = paired.round, waiting = paired
        let both = paired.cookieHosts
        Task { @MainActor [weak web, weak shell = context.coordinator] in
            await Self.share(setup.websiteDataStore.httpCookieStore, among: both)
            guard waiting.round == round else { return }
            // The page of last time, at once. Its files are WebKit's own kept ones; with one of them missing (the Mac had a
            // newer page last time) it is the page before it, and only then the Mac is asked as before.
            if let last = waiting.lastPage, let url = first.url, await shell?.opened(last) == true {
                waiting.shownFromKept(true)
                for document in [last.html, last.before].compactMap({ $0 }) {
                    guard let web, let shell, waiting.round == round, let answer = last.answer(to: url, with: document) else { break }
                    (shell.missing, shell.committed) = (false, false)
                    if web.url != nil { Self.prepareConversation(web.configuration.userContentController, paired: waiting) }
                    shell.shown = document
                    web.loadSimulatedRequest(first, response: answer, responseData: document)
                    await Self.whileActive(ticks: 60) { waiting.round == round && !shell.committed }  // (a busy iPhone starts it late)
                    await Self.whileActive(ticks: 40 + Int((TestVoice.pageHeld ?? 0) * 10)) {
                        waiting.round == round && waiting.reaching && !shell.missing
                    }
                    guard waiting.round == round, waiting.reaching else { return }
                }
            }
            guard waiting.round == round else { return }
            shell?.shown = nil
            waiting.shownFromKept(false)
            web?.load(first)
        }
        paired.recheck = { [weak shell = context.coordinator] in shell?.checkConnection() }
        context.coordinator.listenForCuts()
        Nearby.shared.ask()  // (paired before, from a cold start: whether Local Network was refused is known)
        Task { [weak web] in  // (no answer at all, as when iPhone holds the load for its Local Network question)
            await Self.whileActive(ticks: 140) {
                waiting.round == round && waiting.reaching && !waiting.answered
            }
            guard let web, waiting.round == round, waiting.reaching, !waiting.answered else { return }
            web.stopLoading()
            waiting.unreachable()
        }
        return web
    }

    /// Give plain words the same route to the next page as when the app goes to the background.
    /// The event only asks. The page clears vivHolds after the phone confirms storage.
    static let keepForMove = """
    const keepWords = () => {
      if (window.vivStays !== false || !window.vivKeeps || window.vivCallActive || !window.vivHolds ||
          !document.querySelector('.vx-composer textarea')?.value) return false;
      return window.dispatchEvent(new Event('viv:keep', { cancelable: true }));
    };
    """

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
      \(keepForMove)
      window.addEventListener('viv:wake', keepWords);
      // A foreground termination need not pass through scenePhase.inactive. Let the
      // page keep its own draft after the input settles, once per frame at most.
      let saving = false;
      window.addEventListener('input', e => {
        if (window.vivSavesInput || saving || e.isComposing || !e.target.matches?.('.vx-composer textarea')) return;
        saving = true;
        requestAnimationFrame(() => {
          saving = false;
          if (window.vivKeeps && window.vivHolds && e.target.isConnected && e.target.value)
            window.dispatchEvent(new Event('viv:keep', { cancelable: true }));
        });
      });
      const sync = () => {
        if (!wrap?.isConnected) wrap = document.querySelector('.vx-compose-wrap');
        const next = location.pathname === '/' && !!wrap &&
          !wrap.querySelector('.vx-connect') && !!wrap.querySelector('.vx-composer textarea');
        if (next) window.vivLegacyFace?.();
        if (next === ready) return;
        if (ready && !next) keepWords();
        ready = next;
        if (ready) window.vivKeepFace?.();
        window.webkit.messageHandlers.vivPair.postMessage(ready ? 'chatReady' : 'chatWaiting');
      };
      // The photo dialog mounts on the body. Report only opening and closing, never a zoom or pan.
      let photo = false;
      const viewer = () => {
        const open = !!document.querySelector('.vx-photo');
        if (open === photo) return;
        photo = open;
        window.webkit.messageHandlers.vivPair.postMessage(open ? 'photoOpen' : 'photoClosed');
      };
      new MutationObserver(records => {
        if (records.some(r => r.target === document.body)) viewer();
        if (!wrap?.isConnected || records.some(r => r.target === wrap)) sync();
      }).observe(document.body, { childList: true, subtree: true });
      viewer();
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
        context.coordinator.found(nearby, proxy)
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
        web.configuration.userContentController.removeScriptMessageHandler(forName: "vivPair", contentWorld: .page)
        web.configuration.userContentController.removeScriptMessageHandler(forName: "vivNoteInput", contentWorld: .page)
        web.configuration.userContentController.removeScriptMessageHandler(forName: "vivMail", contentWorld: .defaultClient)
        web.stopLoading()
    }
}

private struct SoulOptions: View {
    let paired: Paired
    let activity: String
    let width: CGFloat
    var change: () -> Void = {}
    @State private var mood: String?

    var body: some View {
        VStack(spacing: 12) {
            HStack {
                Text("Soulface").font(.headline)
                Spacer()
                Text(mood?.capitalized ?? activity.capitalized)
                    .font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
            }
            Picker("Soulface size", selection: Binding(get: { paired.scale ?? .auto }, set: paired.chooseSoulScale)) {
                ForEach(Paired.Scale.allCases, id: \.self) { size in
                    Text(size.rawValue.capitalized).tag(size)
                }
            }.pickerStyle(.segmented)
            Divider()
            Button(action: change) {
                HStack {
                    Text("Change Soulface")
                    Spacer()
                    Image(systemName: "chevron.right").font(.footnote.bold()).foregroundStyle(.secondary)
                }
                .frame(minHeight: 44).contentShape(Rectangle())
            }.buttonStyle(.plain)
        }
        .padding(.horizontal, 16).padding(.top, 16).padding(.bottom, 6)
        .frame(width: width)
        .task { mood = await paired.page?.macSettings.mood() }
    }
}

private final class SoulPopover: UIHostingController<SoulOptions>, UIPopoverPresentationControllerDelegate {
    func anchor(in web: WKWebView, top: CGFloat, height: CGFloat) {
        guard top.isFinite, height.isFinite, height > 0, height <= max(web.bounds.width, web.bounds.height) else { return }
        let frame = CGRect(x: web.bounds.midX, y: top, width: 1, height: height).intersection(web.bounds)
        if !frame.isEmpty { popoverPresentationController?.sourceRect = frame }
    }

    func adaptivePresentationStyle(for controller: UIPresentationController) -> UIModalPresentationStyle { .none }
}

@MainActor
final class ShellCoordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate,
                              UIDocumentPickerDelegate, UIAdaptivePresentationControllerDelegate {
    private let paired: Paired
    private let call: CallSession
    private let attempt: Int
    private var closed = false
    private var current: Bool { !closed && attempt == paired.round }
    private var nearby: PeerRoute?
    private weak var refused: PeerRoute?  // (stopped: never taken up later)

    /// The way to the Mac, found while the page of last time already stood: what the page opens from here on goes by it, and
    /// speech by the ports the Mac named last time (keepPage asks for them anew).
    func found(_ way: PeerRoute?, _ proxy: ProxyConfiguration?) {
        guard current, let way, way !== nearby, way !== refused, let web = main else { return }
        // (a Mac without a relay names no ways for it: the page goes on by the Mac's own name)
        guard paired.lastPage?.headers[KeptPage.names[0]] != nil else {
            refused = way
            return way.stop()
        }
        nearby = way
        web.configuration.websiteDataStore.proxyConfigurations = proxy.map { [$0] } ?? []
        listenForCuts()
        Task {
            while current, let last = paired.lastPage, await !opened(last) { try? await Task.sleep(for: .seconds(5)) }
            guard current else { return }
            web.evaluateJavaScript("window.vivWake?.()", completionHandler: nil)
            if let now = paired.lastPage?.headers[KeptPage.names[0]], now != ways, paired.fromKept { keepPage() }
        }
    }

    /// The room and speech routes that the Mac named with the page: WebKit asks nobody about a kept page's answer
    /// (webView(_:decidePolicyFor:)), so they are opened here. False when this route needs them and none were named.
    func opened(_ last: KeptPage) async -> Bool {
        guard let nearby else { return true }
        guard let ports = last.headers[KeptPage.names[0]] else { return false }
        for pause in [0, 80, 160, 320] {  // (the route before this one may still be letting go of the same port)
            try? await Task.sleep(for: .milliseconds(pause))
            guard current else { return false }
            if (try? await nearby.prepareVoice(ports, udp: last.headers[KeptPage.names[1]],
                                               handoff: last.headers[KeptPage.names[2]] == "1")) != nil {
                ways = ports
                return current
            }
        }
        return false
    }
    private var ways: String?  // (the ones a kept page's route was opened for)
    /// A file of the kept page is not here (Shell.prepareConversation).
    var missing = false
    var committed = false  // (a word of the page before it can still come after the next one was asked for)
    /// The kept document that was shown; nil: the Mac gave this page itself.
    var shown: Data?
    private var stood = false  // (the conversation's page has drawn itself: this Mac takes this iPhone)

    func listenForCuts() {
        nearby?.pageCut { [weak call] in Task { @MainActor in if let call, [.joining, .on].contains(call.phase) { call.words.page(away: true) } } }
    }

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
    private var voicePane: UIVisualEffectView?

    /// The page owns every touch, label and word. One native pass draws only the visible player outlines.
    /// The last two values are the lower corner radii. They distinguish the two speakers.
    private func glazeVoices(_ frames: [[Double]]) {
        guard #available(iOS 26, *), voiceNoteGlass, let web = main, !frames.isEmpty, frames.count <= 12,
              boxGlass.superview != nil, web.scrollView.zoomScale <= 1.01,
              frames.allSatisfy({ f in
                  f.count == 7 && f.allSatisfy { $0.isFinite && abs($0) < 5000 } &&
                  f[2] > 0 && f[3] > 0 && f[2] <= web.bounds.width + 1 && f[3] <= web.bounds.height + 1 &&
                  f.suffix(3).allSatisfy { (0...64).contains($0) }
              }) else {
            voicePane?.removeFromSuperview()
            voicePane = nil
            return
        }
        let pane = voicePane ?? UIVisualEffectView(effect: UIGlassContainerEffect())
        if voicePane == nil {
            pane.isUserInteractionEnabled = false
            pane.accessibilityElementsHidden = true
            web.scrollView.insertSubview(pane, belowSubview: boxGlass)
            voicePane = pane
        }
        pane.frame = web.scrollView.bounds
        let plates = pane.contentView.subviews
        for extra in plates.dropFirst(frames.count) { extra.removeFromSuperview() }
        for (index, f) in frames.enumerated() {
            let plate = index < plates.count ? plates[index] : UIVisualEffectView(effect: UIGlassEffect(style: .regular))
            if plate.superview == nil { pane.contentView.addSubview(plate) }
            plate.cornerConfiguration = .uniformTopRadius(.fixed(f[4]), bottomLeftRadius: .fixed(f[5]),
                                                           bottomRightRadius: .fixed(f[6]))
            plate.frame = CGRect(x: f[0] - pane.frame.minX, y: f[1] - pane.frame.minY, width: f[2], height: f[3])
        }
    }

    /// Apple's glass for the page's message box, where the page says it stands (call/ui lib/phone-glass.ts). It lies under
    /// the page in the page's own scroll view, so iOS moves both as one, with the keyboard too. An older Mac says nothing
    /// and keeps its own.
    private func glaze(_ box: [Double]) {
        guard #available(iOS 26, *), let web = main, box.count == 5, box.allSatisfy({ abs($0) <= 5000 }), box[2] > 0, box[3] > 0, box[4] >= 0
        else {
            glazeVoices([])
            return boxGlass.removeFromSuperview()
        }
        if boxGlass.superview == nil {
            boxGlass.effect = UIGlassEffect(style: .regular)
            boxGlass.isUserInteractionEnabled = false
            web.scrollView.insertSubview(boxGlass, at: 0)
        }
        boxGlass.cornerConfiguration = .uniformCorners(radius: .fixed(box[4]))
        boxGlass.frame = CGRect(x: box[0], y: box[1], width: box[2], height: box[3])
    }

    func putAway() {
        endNote(preserve: true)
        // An idle page audio context can return from Home with a frozen clock.
        // Pause WebKit before iOS interrupts it. The native call keeps its own audio.
        main?.pauseAllMediaPlayback(completionHandler: nil)
    }

    func closePage() {
        endNote()
        glazeVoices([])
        main?.scrollView.panGestureRecognizer.removeTarget(self, action: #selector(observePagePan))
        meter?.cancel()
        meter = nil
        keeping?.cancel()
        closed = true
        endExport(cancel: true)
        lift.reset()
        options?.dismiss(animated: false)
        macSettings.close()
        if !callUsesRoute { nearby?.stop() }
    }
    func applySoulScale(_ choice: Paired.Scale) {
        guard current, paired.scale == choice, let web = main, let url = web.url,
              url.path.isEmpty || url.path == "/", Address.origin(url.absoluteString) == paired.current else { return }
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

    /// What was tapped before the page stood: Settings, the message box, a mode. Asked as the page draws itself, and again at
    /// each such tap: the opening's picture lies over the drawn page for a moment longer.
    func handTaps() {
        guard current, stood, !paired.reaching, paired.problem == nil, let web = main,
              web.url?.path == "/" || web.url?.path == "" else { return }
        if paired.takeSettings() { settings = true }
        if paired.soundChanged {
            paired.soundChanged = false
            let apply = """
            window.vivChatMuted = muted;
            if (window.vivSetChatMuted) { window.vivSetChatMuted(muted); return; }
            const button = document.querySelector('.vx-call-controls > button:not(.vx-phone-settings)');
            if (button?.getAttribute('aria-pressed') === String(muted)) button.click();
            """
            web.callAsyncJavaScript(apply, arguments: ["muted": paired.chatMuted], in: nil, in: .page, completionHandler: nil)
        }
        if paired.takeClip() { press(.clip) }
        if paired.takeBox() {
            web.becomeFirstResponder()
            web.callAsyncJavaScript("document.querySelector('.vx-composer textarea')?.focus()", arguments: [:],
                                    in: nil, in: .page, completionHandler: nil)
        }
        if let tap = paired.takeTap() {
            let place = CallSession.modes.firstIndex { $0.id == tap.mode } ?? -1
            web.callAsyncJavaScript(Self.handTap, arguments: ["mode": tap.mode, "left": tap.left, "place": place],
                                    in: nil, in: .page, completionHandler: nil)
        }
    }

    enum Control { case mode(String), settings, sound, clip }

    /// A control of the bar over the page, while nobody talks: the page's own is pressed, found by its place, never by its words.
    func press(_ control: Control) {
        guard current, let web = main, web.url?.path == "/" || web.url?.path == "" else { return }
        let find = switch control {
        case .mode(let id):
            ".vx-phone-modes button:nth-of-type(\((CallSession.modes.firstIndex { $0.id == id } ?? -1) + 1))"
        case .settings: ".vx-phone-settings"
        case .sound: ".vx-call-controls > button:not(.vx-phone-settings)"
        case .clip: ".vx-draft input[type=file]"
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
        let script = """
        if (location.pathname !== '/') return;
        try { localStorage.setItem('theme', choice); } catch {}
        window.dispatchEvent(new StorageEvent('storage', { key: 'theme', newValue: choice }));
        """
        web.callAsyncJavaScript(script, arguments: ["choice": choice.rawValue], in: nil, in: .page, completionHandler: nil)
    }

    private weak var main: WKWebView?
    private weak var options: SoulPopover?
    private lazy var selectionFeedback = UISelectionFeedbackGenerator()
    private lazy var snapFeedback = UIImpactFeedbackGenerator(style: .soft)

    private enum Touch: String { case selection, snap }
    private func feedback(_ touch: Touch) {
        guard paired.chatReady, !settings, !paired.calling, call.rests,
              main?.window?.windowScene?.activationState == .foregroundActive else { return }
        // Let iOS suppress feedback while recording. Never change the audio session for a tap.
        switch touch {
        case .selection: selectionFeedback.selectionChanged()
        case .snap: snapFeedback.impactOccurred()
        }
    }

    private func soulMenu(_ activity: String, at center: CGFloat, diameter: CGFloat?) {
        guard current, paired.chatReady, !settings, !paired.reaching, paired.problem == nil,
              let web = main, let window = web.window, window.windowScene?.activationState == .foregroundActive,
              let root = window.rootViewController, root.presentedViewController == nil,
              center.isFinite, (0...web.bounds.height).contains(center), activity.count <= 32 else { return }
        let view = SoulOptions(paired: paired, activity: activity, width: min(340, web.bounds.width - 32))
        let menu = SoulPopover(rootView: view)
        menu.rootView.change = { [weak self, weak menu] in
            menu?.dismiss(animated: true) {
                guard let self, self.current, self.paired.chatReady else { return }
                self.macSettings.showFace = true
                self.paired.tapSettings()
            }
        }
        menu.modalPresentationStyle = .popover
        menu.sizingOptions = .preferredContentSize
        menu.view.backgroundColor = .clear
        guard let pop = menu.popoverPresentationController else { return }
        pop.sourceView = web
        let height = min(web.bounds.width, max(1, diameter ?? lift.travel))
        menu.anchor(in: web, top: center - height / 2, height: height)
        pop.permittedArrowDirections = [.up, .down]
        pop.delegate = menu
        options = menu
        feedback(.snap)
        root.present(menu, animated: true)
    }

    private(set) lazy var macSettings = MacSettingsPage(self, paired: paired)
    // Replacing the page also drops unsaved settings and any file still being copied.
    // Keep trying in place until the sheet lets go. A rejoin cancels the switch.
    private var deferredLoss = false
    private func roomLost() {
        if settings || macSettings.looked || exporting != nil {
            guard !deferredLoss else { return }
            deferredLoss = true
            main?.evaluateJavaScript("window.vivWake?.()", completionHandler: nil)
            return
        }
        paired.roomLost(onPeer: nearby?.usesPeerRoute == true)
    }

    func resumeRoom() {
        guard current, deferredLoss, !settings, !macSettings.looked, exporting == nil else { return }
        deferredLoss = false
        if !paired.chatReady, !paired.needsPair { roomLost() }
    }

    /// Behind the conversation, and never beside a call that is on its way.
    private func readySettings() {
        Task { [weak self] in
            repeat { try? await Task.sleep(for: .milliseconds(400)) } while self?.call.phase == .joining
            self?.macSettings.prepare()
        }
    }
    var window: UIWindow? { main?.window }

    /// The picture the next opening begins with, of the conversation at rest only (LastLook). Not at rest: the one before
    /// stays, for as long as the page kept is the same (Paired.keepPage). An older Mac's page never says its lines.
    func keepLook(leaving: Bool = false) {
        if let last = paired.lastPage, last.said == "[]" { LastLook.forget() }
        guard resting, let web = main else { return }
        // (the app is being put away: iOS lets it sleep before a file is written, unless it is asked for the moment)
        let app = UIApplication.shared
        var moment = UIBackgroundTaskIdentifier.invalid
        let over = { @MainActor in
            app.endBackgroundTask(moment)
            moment = .invalid
        }
        moment = app.beginBackgroundTask { over() }
        let keep = { @MainActor [weak self, weak web] in
            guard let self, let web, resting, let window, let look = LastLook.take(window, dark: paired.dark) else { return over() }
            web.callAsyncJavaScript(LastLook.rests, arguments: [:], in: nil, in: .page) { rests in
                guard (try? rests.get()) as? Bool == true else { return over() }
                // (the words in its box were kept meanwhile: taken once more, as it stands with them)
                let now = LastLook.holds(look) ? look : self.resting ? LastLook.take(window, dark: self.paired.dark) : nil
                if let now {
                    self.paired.pictureHasEmptyBox = self.paired.unsent == "[]"
                    LastLook.keep(now, done: over)
                } else { over() }
            }
        }
        let typing = { @MainActor in web.keyboardLayoutGuide.layoutFrame.height > web.safeAreaInsets.bottom + 1 }
        // (only as the app is put away: a box that waits for its first word keeps its keyboard)
        guard leaving, typing() else { return keep() }
        web.callAsyncJavaScript(LastLook.leaves, arguments: [:], in: nil, in: .page) { [weak self] left in
            guard (try? left.get()) as? Bool == true else { return over() }
            self?.leftBox = true
            if app.applicationState == .active {  // (back already, before the page had answered)
                self?.backToBox()
                return over()
            }
            Task { @MainActor in
                for _ in 0 ..< 14 where typing() { try? await Task.sleep(for: .milliseconds(50)) }
                try? await Task.sleep(for: .milliseconds(60))  // (the page takes the room the keyboard leaves)
                keep()
            }
        }
    }
    private var keptForScan: Task<Bool, Never>?

    /// What stands in the page's message box is given to the page that comes next (call/ui conversation-draft.tsx): iOS may end
    /// this one behind the app, and a new code takes it down.
    func keepBox(then: (@MainActor () -> Void)? = nil) {
        guard current, let web = main else { then?(); return }
        if then != nil { keptForScan = nil }
        // The event can veto a recording, but accepting it only starts the save.
        // Ask on the same ordered bridge, after the page has posted its waiting words.
        let keep = """
        const field = document.querySelector('.vx-composer textarea');
        const text = field?.value, waiting = text || (window.vivHolds ?? window.vivDraft);
        if (!window.dispatchEvent(new Event('viv:keep', { cancelable: true }))) return 'recording';
        if (!checking || !waiting) return 'ready';
        const saved = await window.webkit.messageHandlers.vivPair.postMessage('keptForScan');
        return saved && text === field?.value ? 'ready' : 'draft';
        """
        web.callAsyncJavaScript(keep, arguments: ["checking": then != nil], in: nil, in: .page) { result in
            guard self.current, self.main === web, let then else { return }
            switch (try? result.get()) as? String {
            case "ready": then()
            case "recording":
                self.paired.notice = "Save or discard the unsaved recording in chat before scanning."
            case "draft":
                self.paired.notice = "Your draft couldn’t be saved. It’s still in chat."
            default:
                self.paired.notice = "Couldn’t check your draft. Try scanning again."
            }
        }
    }

    /// This page as it stands, for the one that takes its place on another way to the Mac: a picture for the eye, and what was open.
    struct AsItStands { var look: LastLook.Look?, settings = false, typing = false }
    func asItStands() -> AsItStands? {
        guard current, stood, !paired.reaching, paired.problem == nil, let web = main else { return nil }
        let unseen = settings || UIApplication.shared.applicationState == .background
        return AsItStands(look: unseen ? nil : window.flatMap { LastLook.take($0, dark: paired.dark) }, settings: settings,
                          typing: web.keyboardLayoutGuide.layoutFrame.height > web.safeAreaInsets.bottom + 1)
    }

    /// In front again, from another app or only from Control Center: the keyboard closed for the picture comes back.
    func backToBox() {
        guard leftBox else { return }
        leftBox = false
        paired.tapBox()
    }
    private var leftBox = false
    private var readyAt: ContinuousClock.Instant?
    private var resting: Bool {
        guard let readyAt, readyAt.duration(to: .now) > .seconds(1.6) else { return false }
        return current && paired.chatReady && !paired.pendingScan && !paired.reaching && paired.problem == nil
            && call.phase == .idle && !settings && !paired.viewingPhoto && lift.fraction == 0
            && window?.rootViewController?.presentedViewController == nil
            && UIApplication.shared.applicationState != .background
    }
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
        // (under the opening's picture, once there is a page there to move)
        if current, !paired.reaching, pan.state == .began, LastLook.first != nil { paired.scrolls += 1 }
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
    private var keeping: Task<Void, Never>?
    private var newer = false  // (the Mac gives a newer page than the one shown)

    /// The Mac was seen at home again: the page's own streams look for it there now, not at their next turn.
    func lookAgain() { nearby?.lookAgain() }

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
        if saved, current, paired.current == origin, !paired.pendingScan {
            nearby?.enrollmentUpdated()
            paired.keepPage { $0.headers[KeptPage.names[2]] = "1" }  // (its calls go on when home's Wi-Fi ends)
        }
    }

    /// The page as the Mac gives it now, for the next opening, with the files it names (WebKit keeps those itself). Unseen: the
    /// page shown is not touched, so nothing moves under a finger.
    private func keepPage() {
        keeping?.cancel()
        keeping = Task { [weak self] in
            while !Task.isCancelled, await self?.keptNow() == false { try? await Task.sleep(for: .seconds(10)) }
        }
    }

    /// False while the Mac does not answer.
    private func keptNow() async -> Bool {
        guard current, !paired.pendingScan, let web = main, let page = web.url, let mac = paired.current,
              Address.origin(page.absoluteString) == mac, page.path == "/" || page.path.isEmpty else { return true }
        let script = """
        const page = async (path) => {
          const r = await fetch(path, { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(6000) });
          return r.ok && r.headers.get('Content-Type')?.startsWith('text/html') ? r : null;
        };
        const [r, s] = await Promise.all([page('/'), page('/settings/phone').catch(() => null)]);
        if (!r) return null;
        const html = await r.text(), settings = s ? await s.text() : '';
        const files = [...new Set((html + settings).match(/\\/_next\\/static\\/[^"'\\\\ )]+/g) ?? [])];
        await Promise.all(files.map((file) => fetch(file).then((one) => one.arrayBuffer())));
        return { html, settings, away: r.headers.get('X-Viventium-Away') ?? '',
                 ...Object.fromEntries(names.map((name) => [name, r.headers.get(name) ?? ''])) };
        """
        let told: [String: String]? = await withCheckedContinuation { continuation in
            web.callAsyncJavaScript(script, arguments: ["names": KeptPage.names], in: nil, in: .defaultClient) { result in
                continuation.resume(returning: (try? result.get()) as? [String: String])
            }
        }
        guard current, main === web, web.url == page, paired.current == mac else { return true }
        guard let told, let html = told["html"] else { return false }
        if let away = told["away"].flatMap(URL.init) { paired.learn(away: away) }  // (its other way in, turned on since)
        paired.keepPage {
            let new = Data(html.utf8)
            // (a newer page's own later files are here only once it has stood here: until then the one that did is kept too)
            if $0.html != new, !$0.html.isEmpty { (newer, $0.before) = (true, $0.before ?? $0.html) }
            $0.html = new
            if let settings = told["settings"], !settings.isEmpty { $0.settings = Data(settings.utf8) }
            for name in KeptPage.names { if let value = told[name], !value.isEmpty { $0.headers[name] = value } }
        }
        // (the Mac was updated: its new page now, not at the next opening; or it names other ways)
        let named = told[KeptPage.names[0]] ?? "", moved = paired.fromKept && nearby != nil && ways != nil && !named.isEmpty && named != ways
        guard newer || moved, !paired.calling else { return true }
        let drafting = await drafting()
        guard current, main === web, web.url == page, paired.current == mac, !paired.calling else { return true }
        if drafting || exporting != nil { return false }  // (never under words or files of theirs: asked again)
        paired.again()
        return true
    }

    /// A new route can restore saved words. An open Settings sheet stays: half typed words there are kept nowhere else.
    func drafting(moving: Bool = false) async -> Bool {
        guard current, !settings, exporting == nil, let web = main, let url = web.url,
              Address.origin(url.absoluteString) == paired.current, url.path == "/" || url.path.isEmpty else { return true }
        let look = """
        \(Shell.keepForMove)
        const box = document.querySelector('.vx-composer textarea');
        const held = () => !!(window.vivCallActive || (!moving && box && document.activeElement === box && box.value)
            || (window.vivHolds ?? (window.vivDraft || box?.value)));
        if (!moving || !held() || !box || document.hidden) return held();
        const text = box.value;
        if (!keepWords()) return true;
        // Let the storage reply render. A slow or failed write keeps the current document alive.
        for (let n = 0; n < 6 && held() && !document.hidden; n++)
          await new Promise(done => setTimeout(done, 16));
        return !box.isConnected || box.value !== text || window.vivHolds !== false || held();
        """
        let held = try? await web.callAsyncJavaScript(look, arguments: ["moving": moving], in: nil, contentWorld: .page)
        guard current, !settings, web === main, web.url == url, exporting == nil else { return true }
        return held as? Bool ?? true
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
        if paired.chatReady { macSettings.prepare(again: false) }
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
        guard current, paired.chatReady || paired.fromKept || stood, let web = main,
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

    func webView(_ web: WKWebView, didStartProvisionalNavigation _: WKNavigation!) {
        if web === main { endNote() }
    }

    func webView(_ web: WKWebView, didFail _: WKNavigation!, withError error: Error) {
        if web === main { missed(error) }
    }

    func webView(_ web: WKWebView, didCommit _: WKNavigation!) {
        if current, web === main {
            committed = true
            endExport(cancel: true)
            applied = nil
            checkNumber += 1
            paired.bar = nil
            paired.photoOpen = false
            paired.heard()
            glazeVoices([])
            boxGlass.removeFromSuperview()
        }
    }

    func webViewWebContentProcessDidTerminate(_ web: WKWebView) {
        if current, web === main {
            endNote()
            glazeVoices([])
            endExport(cancel: true)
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
        if current, web === main, action.sourceFrame.isMainFrame, action.targetFrame?.isMainFrame == true,
           !action.shouldPerformDownload, paired.opening != nil {
            let source = web.url?.path == "/pair" ? web.url : action.sourceFrame.request.url
            paired.enteringChat(from: source, to: url)
        }
        if ["about", "blob", "data"].contains(url.scheme ?? "") || onHisMac(url) {
            if current, web === main, action.targetFrame?.isMainFrame == true,
               !action.shouldPerformDownload, onHisMac(url), web.url != nil {
                Shell.prepareConversation(web.configuration.userContentController, paired: paired)
            }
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
            if url.path == "/" || url.path.isEmpty, let handoff = http.value(forHTTPHeaderField: KeptPage.names[2]) {
                paired.keepPage { $0.headers[KeptPage.names[2]] = handoff }  // (said with a page only, never to keepPage's look)
            }
            if url.path == "/pair", nearby.awaitingEnrollment { return decisionHandler(.allow) }
            guard let header = http.value(forHTTPHeaderField: "X-Viventium-Nearby") else {
                let previous = paired.pendingScan && !paired.viaAway ? paired.directPage : nil
                if let page = nearby.resumeDirectPage(rescanning: previous) {
                    paired.directPage = page
                    web.configuration.websiteDataStore.proxyConfigurations = []
                    decisionHandler(.allow)
                    return
                }
                decisionHandler(.cancel)
                paired.unreachable()
                return
            }
            paired.directPage = nil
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

    private let input = NoteInput()

    // A note only belongs to the paired conversation. Never lend its microphone to
    // a frame, a settings sheet, a replaced page or a pending call.
    fileprivate func noteInput(_ message: WKScriptMessage, _ reply: @escaping NoteInput.Answer) {
        let frame = message.frameInfo
        guard current, let web = main, message.webView === web, frame.webView === web, frame.isMainFrame,
              let mac = paired.current, frame.securityOrigin.protocol == "https",
              frame.securityOrigin.host == mac.host,
              (frame.securityOrigin.port == 0 ? 443 : frame.securityOrigin.port) == (mac.port ?? 443),
              let url = web.url, Address.origin(url.absoluteString) == mac, url.path.isEmpty || url.path == "/",
              let pair = message.body as? [String], pair.count == 2 else { return reply(false, nil) }
        let id = pair[0], ask = pair[1]
        if ask == "permission" || ask == "videoPermission" {
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .authorized:
                let camera = ask == "videoPermission" && AVCaptureDevice.authorizationStatus(for: .video) == .authorized
                return reply(camera ? "camera" : "granted", nil)
            case .notDetermined: return reply("prompt", nil)
            default: return reply("denied", nil)
            }
        }
        guard !id.isEmpty else { return reply(false, nil) }
        if ask == "stop" {
            if pendingNote == id { pendingNote = nil }
            return reply(input.finish(id), nil)
        }
        if ask == "read", input.id == id { return input.read(reply) }
        let video = ask == "video"
        guard ask == "start" || video, input.id == nil, pendingNote == nil else { return reply(false, nil) }
        pendingNote = id
        let round = noteGeneration
        Task { [self] in
            defer { if pendingNote == id { pendingNote = nil } }
            guard await requestedNote(web, mac, round, video ? "video" : "voice") == id,
                  pendingNote == id, input.id == nil, web.microphoneCaptureState == .none, web.cameraCaptureState == .none
            else { return reply(false, nil) }
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .authorized:
                let started = await input.start(id) {
                    self.pendingNote == id && self.current && self.call.rests && !self.paired.calling &&
                    !self.settings && web.window?.windowScene?.activationState == .foregroundActive
                }
                if started { videoNote = video ? id : nil }
                reply(started, nil)
            case .notDetermined: reply("ask", nil)
            default: reply("denied", nil)
            }
        }
    }

    // A call always has its own native audio session.
    private var noteGeneration = 0
    private var pendingNote: String?
    private func requestedNote(_ web: WKWebView, _ mac: URL, _ generation: Int, _ kind: String) async -> String? {
        let read = """
        !document.hidden && location.pathname === '/' && document.documentElement.dataset.vivNote === '\(kind)'
            && document.documentElement.dataset.vivNoteId
        """
        guard let id = try? await web.evaluateJavaScript(read) as? String, !id.isEmpty,
              current, web === main, generation == noteGeneration, paired.current == mac,
              paired.root != nil || paired.scanned != nil,
              let url = web.url, Address.origin(url.absoluteString) == mac, url.path.isEmpty || url.path == "/",
              web.window?.windowScene?.activationState == .foregroundActive, web.window?.isKeyWindow == true,
              web.window?.rootViewController?.presentedViewController == nil, !settings,
              // A paired composer can record into its local outbox while the room reconnects.
              stood, !paired.pendingScan, !paired.needsPair, !paired.reaching, paired.problem == nil,
              !paired.calling, call.rests else { return nil }
        return id
    }

    private var idleBeforeNote: Bool?
    private func recording(_ active: Bool) {
        let app = UIApplication.shared
        if active {
            guard idleBeforeNote == nil, !paired.calling, call.rests, !settings,
                  input.id != nil || main?.microphoneCaptureState == .active else { return }
            idleBeforeNote = app.isIdleTimerDisabled
            app.isIdleTimerDisabled = true
        } else if let idleBeforeNote {
            app.isIdleTimerDisabled = idleBeforeNote
            self.idleBeforeNote = nil
        }
    }

    private var videoNote: String?
    func pauseActiveNote() {
        // Control Center can leave the scene visible. A permission sheet can do
        // that too, before there is any recording to interrupt.
        guard let web = main, input.id != nil || web.microphoneCaptureState != .none || web.cameraCaptureState != .none else { return }
        endNote(preserve: true)
    }
    func endNote(preserve: Bool = false) {
        recording(false)
        noteGeneration += 1
        pendingNote = nil
        input.stop(preserve: preserve)
        videoNote = nil
        guard let web = main else { return }
        // Queue the recorder's final write first. Never wait for JavaScript to stop the sensors.
        let event = preserve ? "viv:pause-note" : "viv:cancel-note"
        web.evaluateJavaScript("window.dispatchEvent(new Event('\(event)'))")
        web.setCameraCaptureState(.none, completionHandler: nil)
        web.setMicrophoneCaptureState(.none, completionHandler: nil)
    }

    func webView(_ web: WKWebView, decideMediaCapturePermissionsFor site: WKSecurityOrigin,
                 initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType) async -> WKPermissionDecision {
        let switching = type == .camera
        guard type == .microphone || type == .cameraAndMicrophone || switching,
              web === main, frame.webView === web, frame.isMainFrame, let mac = paired.current,
              [site, frame.securityOrigin].allSatisfy({ $0.protocol == "https" && $0.host == mac.host &&
                  ($0.port == 0 ? 443 : $0.port) == (mac.port ?? 443) }) else { return .deny }
        let generation = noteGeneration
        let kind = type == .microphone ? "voice" : "video"
        func requested() async -> String? {
            guard let id = await requestedNote(web, mac, generation, kind) else { return nil }
            if let active = input.id {
                guard switching, id == active, id == videoNote, web.microphoneCaptureState == .none,
                      web.cameraCaptureState != .muted else { return nil }
                return id
            }
            if switching {
                // Only replace the lens of this take. WebKit can release the old camera first.
                guard id == videoNote, web.microphoneCaptureState == .active,
                      web.cameraCaptureState != .muted, AVCaptureDevice.authorizationStatus(for: .video) == .authorized
                else { return nil }
            } else if web.cameraCaptureState != .none || web.microphoneCaptureState != .none { return nil }
            return id
        }
        if !switching { await NoteInput.restoring?.value }
        guard let id = await requested() else { return .deny }
        if switching && input.id == nil { return .grant }
        let devices: [AVMediaType] = switching ? [.video] : type == .microphone ? [.audio] : [.audio, .video]
        for device in devices {
            if AVCaptureDevice.authorizationStatus(for: device) == .authorized { continue }
            guard AVCaptureDevice.authorizationStatus(for: device) == .notDetermined,
                  await AVCaptureDevice.requestAccess(for: device), await requested() == id else { return .deny }
        }
        videoNote = type == .microphone ? nil : id
        return .grant
    }

    // -- Another window of the Mac's page (Settings, a file): a sheet; closing it goes back to the conversation --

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
        endNote(preserve: true)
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

    // Only a note's Save to Files link uses the picker. Chat attachments use Share, even in a call.
    private var exporting: (download: WKDownload, origin: URL, ready: Bool, picker: UIDocumentPickerViewController?)?

    private func canExport(_ web: WKWebView?, _ origin: URL) -> Bool {
        // The current page can still hold the only copy of a local recording
        // after chat access ends. Its blob needs no request to the Mac.
        guard current, !paired.calling, paired.current == origin,
              let web, web === main, let url = web.url, Address.origin(url.absoluteString) == origin else { return false }
        return url.path.isEmpty || url.path == "/"
    }

    private func endExport(cancel: Bool = false) {
        guard let old = exporting else { return }
        defer { resumeRoom() }
        exporting = nil
        old.download.delegate = nil
        if cancel, old.picker == nil { paired.notice = "The file wasn’t saved. Please try again." }
        let file = saving.removeValue(forKey: ObjectIdentifier(old.download))
        let clean = {
            if let file { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        }
        if cancel, let picker = old.picker, picker.presentingViewController != nil {
            picker.dismiss(animated: false, completion: clean)
        } else if cancel, old.picker == nil, !old.ready {
            old.download.cancel { _ in clean() }
        } else {
            clean()
        }
    }

    func documentPicker(_ picker: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        if exporting?.picker === picker { endExport() }
    }

    func documentPickerWasCancelled(_ picker: UIDocumentPickerViewController) {
        if exporting?.picker === picker { endExport() }
    }

    func presentationControllerDidDismiss(_ controller: UIPresentationController) {
        if exporting?.picker === controller.presentedViewController { endExport() }
    }

    func webView(_ web: WKWebView, navigationAction action: WKNavigationAction, didBecome download: WKDownload) {
        if let url = action.request.url, url.scheme == "blob" {
            let frame = action.sourceFrame, site = frame.securityOrigin
            guard current, web === main, action.shouldPerformDownload, frame.webView === web, frame.isMainFrame,
                  let origin = paired.current, let page = web.url, Address.origin(page.absoluteString) == origin,
                  page.path.isEmpty || page.path == "/",
                  site.protocol == "https", site.host == origin.host, (site.port == 0 ? 443 : site.port) == (origin.port ?? 443)
            else { return download.cancel(nil) }
            // A blob URL from WebKit can carry the fragment in its string only.
            if URLComponents(string: url.absoluteString)?.fragment == "viv-note" {
                guard exporting == nil, canExport(web, origin) else {
                    paired.notice = paired.calling ? "End the call before saving this recording."
                        : "A file is already being saved. Try again when it finishes."
                    return download.cancel(nil)
                }
                exporting = (download, origin, false, nil)
            }
        }
        download.delegate = self
    }

    func webView(_: WKWebView, navigationResponse response: WKNavigationResponse, didBecome download: WKDownload) {
        guard response.response.url?.scheme != "blob" else { return download.cancel(nil) }
        download.delegate = self
    }

    private func exportFailed(_ download: WKDownload) {
        guard let pending = exporting, pending.download === download, pending.picker == nil else { return }
        endExport()
        paired.notice = "The file wasn’t saved. Please try again."
    }

    func download(_ download: WKDownload, decideDestinationUsing _: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping @MainActor (URL?) -> Void) {
        guard download.delegate === self, saving[ObjectIdentifier(download)] == nil else { return completionHandler(nil) }
        if let pending = exporting, pending.download === download, !canExport(download.webView, pending.origin) {
            exportFailed(download)
            return completionHandler(nil)
        }
        guard current else { return completionHandler(nil) }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        let name = (suggestedFilename as NSString).lastPathComponent
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        } catch {
            exportFailed(download)
            return completionHandler(nil)
        }
        let file = folder.appendingPathComponent(["", ".", "..", "/"].contains(name) ? "file" : name)
        saving[ObjectIdentifier(download)] = file
        completionHandler(file)
    }

    /// The download may finish behind Settings or another app. Only presentation waits.
    func resumeExport() {
        guard let pending = exporting, pending.ready, pending.picker == nil else { return }
        let download = pending.download
        guard canExport(download.webView, pending.origin), let file = saving[ObjectIdentifier(download)]
        else { return exportFailed(download) }
        guard !settings, UIApplication.shared.applicationState == .active else { return }
        guard let window = main?.window, window.windowScene?.activationState == .foregroundActive,
              let root = window.rootViewController, root.presentedViewController == nil,
              !root.isBeingDismissed else { return exportFailed(download) }
        let picker = UIDocumentPickerViewController(forExporting: [file], asCopy: true)
        exporting?.picker = picker
        picker.delegate = self
        // Keep the source until Files finishes copying it or the person cancels.
        root.present(picker, animated: true) { [weak self, weak picker] in
            guard let picker else { return }
            guard let self, self.exporting?.picker === picker else {
                picker.dismiss(animated: false)
                return
            }
            picker.presentationController?.delegate = self
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        if exporting?.download === download {
            exporting?.ready = true
            resumeExport()
            return
        }
        guard let file = saving.removeValue(forKey: ObjectIdentifier(download)) else { return }
        guard let web = download.webView, let shown = top(of: web) else {
            try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
            return
        }
        let share = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        share.completionWithItemsHandler = { _, _, _, _ in  // (saved or not: the private copy goes)
            try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        }
        share.popoverPresentationController?.sourceView = web
        shown.present(share, animated: true)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData _: Data?) {
        if exporting?.download === download {
            guard exporting?.picker == nil else { return }
            // The actual Cancel button is handled by documentPickerWasCancelled.
            exportFailed(download)
            return
        }
        if let file = saving.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        }
    }


    // -- The page hands its call over --

    /// The page lost the room while the call goes on. Under the call's mark it leaves its own recovery alone (lib/native-call.ts,
    /// components/app/app.tsx): after more than a few seconds it would say "Reconnecting" for the rest of the call, and a
    /// line typed meanwhile would wait. So the mark is taken off it until it is back: it says what is so, goes on trying,
    /// and gets the place it had.
    private func pageApart() {
        call.words.page(away: true)
        guard apart == nil, !alone else { return }
        apart = Task { [weak self] in
            repeat {
                try? await Task.sleep(for: .seconds(1))  // (a short break mends itself, and nothing is lost)
                guard let self, current, call.words.away, call.phase == .on || call.phase == .joining else { break }
                guard call.phase == .on else { continue }
                alone = true
                mark(false, stays: true)
            } while self?.alone == false
            self?.apart = nil
        }
    }

    private func pageBack() {
        call.words.page(away: false)
        guard alone else { return }
        alone = false
        mark(call.phase == .on, stays: paired.stays)
    }

    private var apart: Task<Void, Never>?
    private var alone = false

    private func mark(_ active: Bool, stays: Bool) {
        main?.callAsyncJavaScript("window.vivStays = stays; window.vivCallActive = active; window.dispatchEvent(new CustomEvent('vivCallActive', { detail: active }));",
                                  arguments: ["active": active, "stays": stays], in: nil, in: .page, completionHandler: nil)
    }

    private func callActive(_ active: Bool) {
        guard current else { return }
        // The level meter stops while locked. The call keeps the microphone until End.
        main?.callAsyncJavaScript("""
            document.documentElement.toggleAttribute('data-viv-phone-call', active);
            document.documentElement.toggleAttribute('data-viv-active', active);
            window.vivCallActive = active;
            window.dispatchEvent(new CustomEvent('vivCallActive', { detail: active }));
            """,
                                  arguments: ["active": active], in: nil, in: .page, completionHandler: nil)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               reply: (Task<Bool, Never>?) -> Void = { _ in }) {
        guard current, let mac = paired.current, message.frameInfo.isMainFrame else { return }
        let from = message.frameInfo.securityOrigin
        var origin = URLComponents()
        origin.scheme = from.protocol
        origin.host = from.host
        if from.port != 0 { origin.port = from.port }
        if message.name == "vivPainted" || message.name == "vivPair" || message.name == "vivMail" {
            guard message.webView === main, origin.url == mac, let page = main?.url,
                  Address.origin(page.absoluteString) == mac else { return }
            if message.name == "vivMail" {
                guard page.path.isEmpty || page.path == "/", let address = message.body as? String,
                      let url = URL(string: address), url.scheme?.lowercased() == "mailto" else { return }
                UIApplication.shared.open(url) { [weak self] opened in
                    guard !opened, let self, self.current else { return }
                    self.paired.notice = "Couldn’t open an email app."
                }
                return
            }
            if message.name == "vivPainted" {
                guard let path = message.body as? String, path == page.path || (path == "/" && page.path.isEmpty)
                else { return }
                paired.reached()
                if path == "/pair", !paired.pendingScan { paired.dropPage() }  // (this Mac no longer knows this iPhone)
                if paired.fromKept { keepPage() }
                if path == "/" {
                    stood = true
                    paired.drawn = true
                    readySettings()
                    if let html = paired.lastPage?.html, shown == nil || shown == html { paired.keepPage { $0.before = nil } }
                }
                handTaps()
            } else if (page.path == "/" || page.path.isEmpty),
                      let body = message.body as? [String: Any], let activity = body["soulMenu"] as? String,
                      let y = body["center"] as? CGFloat {
                soulMenu(activity, at: y, diameter: body["diameter"] as? CGFloat)
            } else if (page.path == "/" || page.path.isEmpty),
                      let body = message.body as? [String: Any],
                      let y = body["threadTop"] as? CGFloat, let height = body["travel"] as? CGFloat,
                      let scrolling = body["scrolling"] as? Bool {
                guard let web = main, y.isFinite, y <= web.bounds.height,
                      height.isFinite, height <= web.bounds.height else { return }
                lift.measured(y, travel: height, scroll: scrolling)
                if let options, let frame = body["faceFrame"] as? [CGFloat], frame.count == 2 {
                    options.anchor(in: web, top: frame[0], height: frame[1])
                }
            } else if (page.path == "/" || page.path.isEmpty),
                      let glass = (message.body as? [String: String])?["glass"] {
                lift.lit(glass)
            } else if (page.path == "/" || page.path.isEmpty),
                      let box = (message.body as? [String: [Double]])?["box"] {
                glaze(box)
            } else if (page.path == "/" || page.path.isEmpty),
                      let frames = (message.body as? [String: [[Double]]])?["voices"] {
                glazeVoices(frames)
            } else if (page.path == "/" || page.path.isEmpty),
                      let pick = message.body as? [String: String] {
                let said = pick["said"].flatMap(KeptPage.list), unsent = pick["unsent"].flatMap(KeptPage.list)
                if pick["unsent"] != nil { keptForScan = nil }
                if said != nil || unsent != nil {
                    let blind = paired.blind  // (the page does not know the lines kept before it: they stay beside its own)
                    let saved = paired.keepPage {
                        $0.said = said ?? $0.said
                        if let unsent { $0.unsent = blind ? KeptPage.both($0.unsent, unsent) : unsent }
                    }
                    if unsent != nil {
                        keptForScan = saved
                        reply(saved)
                    }
                    return
                }
                let face = pick["face"].flatMap(Paired.Choice.init)
                let size = pick["size"].flatMap(Paired.Scale.init)
                let palette = pick["palette"].flatMap(Paired.Choice.init)
                paired.remember(face: face, scale: size, palette: palette)
            } else if page.path == "/pair", let event = message.body as? String {
                if event == "retry" { paired.unreachable("connection lost") }
                if event == "scan" { paired.startScan() }
            } else if page.path == "/" || page.path.isEmpty, let event = message.body as? String {
                if event == "photoOpen" || event == "photoClosed" { paired.photoOpen = event == "photoOpen" }
                if event == "noteRecording" || event == "noteEnded" { return recording(event == "noteRecording") }
                if event == "keptForScan" { return reply(keptForScan) }
                if let touch = Touch(rawValue: event) { return feedback(touch) }
                if event.hasPrefix("theme:"), let value = PhoneAppearance(rawValue: String(event.dropFirst(6))) {
                    paired.adoptAppearance(value)
                }
                if event == "settings", paired.problem == nil {
                    main?.endEditing(true)
                    paired.tapSettings()  // (at once, or as soon as the page stands)
                }
                if event == "muteChat" || event == "unmuteChat" {
                    paired.chatMuted = event == "muteChat"
                }
                if event == "missing", committed { missing = true }
                if event == "noBar" { paired.bar = nil }
                if event.hasPrefix("bar:") {  // (Shell.ownBar: the place of the waiting mode or -1, then "off")
                    let part = event.dropFirst(4).split(separator: ":"), place = part.first.flatMap { Int($0) } ?? -1
                    paired.bar = .init(waits: CallSession.modes.indices.contains(place) ? CallSession.modes[place].id : nil,
                                       pressable: part.count < 2)
                }
                if event == "chatReady" || event == "chatWaiting" {
                    paired.chatReady = event == "chatReady"
                    readyAt = paired.chatReady ? .now : nil
                    if paired.chatReady {
                        readySettings()
                        Task { [weak self] in
                            try? await Task.sleep(for: .seconds(3))
                            self?.keepLook()
                        }
                    }
                    // An earlier Mac page never posts "joined"; its ready composer is the connected room
                    // (.vx-connect gone), so a new scan is kept and survives a reopen.
                    if event == "chatReady" && paired.pendingScan { paired.joined() }
                    if let choice = paired.appearance { applyAppearance(choice) }
                }
                if event.hasPrefix("tap:") { paired.pageKeeps(event.dropFirst(4)) }
                if event == "apart" { pageApart() }
                if event == "unpaired" { paired.needsPair = true }
                if event == "joined" {
                    deferredLoss = false
                    pageBack()
                    checkNumber += 1
                    paired.joined()
                    Task { [weak self] in await self?.refreshCompanion() }
                    keepPage()
                    main?.evaluateJavaScript("window.vivKeepFace?.(); window.vivKeeps = \(!paired.pendingScan)")  // (a page made while its code was scanned, too)
                }
                if event == "lost" { roomLost() }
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
            endNote(preserve: true)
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
                self?.pageBack()
                paired.releasePage()
                self?.callActive(false)  // A replacement page joins on its own.
            })
        } else if !paired.calling { callActive(false) }
    }
}

/// The bridge holds its handler weakly (WebKit keeps a strong one).
final class WeakHandler: NSObject, WKScriptMessageHandler, WKScriptMessageHandlerWithReply {
    private weak var target: ShellCoordinator?

    init(_ target: ShellCoordinator) { self.target = target }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(controller, didReceive: message)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        if message.name == "vivNoteInput" {
            guard let target else { return replyHandler(false, nil) }
            return target.noteInput(message, replyHandler)
        }
        var saved: Task<Bool, Never>?
        target?.userContentController(controller, didReceive: message) { saved = $0 }
        guard let saved else { return replyHandler(false, nil) }
        Task { replyHandler(await saved.value, nil) }
    }
}
