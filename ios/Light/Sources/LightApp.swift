import LightCore
import SwiftUI
import Network

// - Shell.swift shows the page served by the Mac in a full-screen web view.
//   LightCore TrustPin checks the Mac using the root identified by the QR code or pinned
//   during manual pairing.
// - The call: the page's microphone button hands the call to the app (the `vivCall` bridge), which joins the same
//   room natively as a call leg of the page (call/ui/app/api/token `leg`), so it goes on with the
//   phone locked or in another app (Call.swift, CallKit). End lets the microphone go.
@main
struct LightApp: App {
    @State private var paired = Paired()
    @State private var call = CallSession()

    init() { Look.loadType() }

    var body: some Scene {
        WindowGroup {
            #if DEBUG
            if PhoneTrial.cleaning {
                Text("Ending the private device test").task { await PhoneTrial.removeTrial() }
            } else { app }
            #else
            app
            #endif
        }
    }

    private var app: some View {
        Root(paired: paired, call: call)
            #if DEBUG
            .defaultAppStorage(PhoneTrial.preferences)
            #endif
            .onOpenURL { paired.take($0.absoluteString) }  // (the code on the Mac, from the iPhone's Camera)
    }
}

/// Select the route before constructing WebKit. Each scan or retry owns one lifetime.
/// A slow completion from an old network must never reconfigure a new page.
private struct PhonePage: View {
    let origin: URL
    let paired: Paired
    let call: CallSession
    @State private var route: PeerRoute?
    @State private var proxy: ProxyConfiguration?
    @State private var prepared = false
    @State private var settings = false
    @Environment(\.scenePhase) private var phase

    var body: some View {
        Group {
            if prepared {
                Shell(origin: origin, paired: paired, call: call, nearby: route, proxy: proxy,
                      presenting: call.screenUp, settings: $settings)
                    .overlay(alignment: .top) {
                        Arrival(ready: paired.chatReady && !paired.reaching && paired.problem == nil,
                                quiet: phase != .active || settings || call.phase != .idle)
                    }
                    .sheet(isPresented: $settings) {
                        PhoneSettings().presentationDetents([.fraction(0.79), .large])
                    }
                    .onChange(of: call.screenUp || paired.reaching || paired.problem != nil) { _, busy in
                        if busy { settings = false }
                    }
            } else {
                Color.clear.task {
                    let attempt = paired.round
                    var path: PeerRoute?
                    let configuration: ProxyConfiguration?
                    do {
                        path = try await PeerRoute.find(origin: origin, scanned: paired.scanned, root: paired.root,
                                                        preferNearby: paired.preferNearby) { event in
                            #if DEBUG
                            PhoneTrial.note(event)
                            #endif
                        }
                        configuration = try await path?.configuration()
                    } catch {
                        path?.stop()
                        guard !Task.isCancelled, attempt == paired.round else { return }
                        Nearby.shared.ask()  // Shell hasn't opened to report Local Network permission.
                        paired.unreachable()
                        return
                    }
                    guard !Task.isCancelled, attempt == paired.round else { path?.stop(); return }
                    proxy = configuration
                    route = path
                    prepared = true
                }
            }
        }
    }
}

struct Root: View {
    let paired: Paired
    let call: CallSession
    @Environment(\.scenePhase) private var phase

    var body: some View {
        #if DEBUG && targetEnvironment(simulator)
        if let show = TestVoice.show { Staged(show: show) } else { app }
        #else
        app
        #endif
    }

    @AppStorage("phoneAppearance") private var appearance = PhoneAppearance.system
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var still

    private var app: some View {
        ZStack(alignment: .top) {
            // (behind the bars above and below the page: the page's own colour, never black)
            (call.screenUp || scheme == .dark ? Look.page : Look.pearl).ignoresSafeArea()
            if paired.address != nil, let origin = paired.current {
                PhonePage(origin: origin, paired: paired, call: call)
                    .id("\(origin.absoluteString) \(paired.round)")
                    .mask(alignment: .top) {
                        if call.screenUp {
                            Rectangle().frame(height: call.faceFrame.height).offset(y: call.faceFrame.minY)
                        } else { Rectangle() }
                    }
                    .opacity(!call.screenUp || call.faceVisible ? 1 : 0)
                    .allowsHitTesting(!call.screenUp)
                    .accessibilityHidden(call.screenUp)
                if paired.reaching || paired.problem == .unreachable {
                    Reaching(paired: paired).transition(.opacity)
                } else if let problem = paired.problem {
                    TrustProblem(problem: problem, paired: paired)
                }
            } else {
                PairScreen(paired: paired)
            }
            if paired.canReturn && !paired.calling {
                Button("Return to paired Mac", action: paired.returnToSaved)
                    .buttonStyle(Pill(main: false)).padding(.top, 8)
            }
            if call.screenUp {
                CallScreen(call: call)
            } else if call.phase != .idle {
                CallBar(call: call)
            }
        }
        .preferredColorScheme(appearance.scheme)
        .coordinateSpace(name: "Companion")
        .overlay {
            if phase != .active {
                Look.page.ignoresSafeArea().overlay {
                    Image("Glass").resizable().scaledToFit().frame(width: 60, height: 60)
                }
                .accessibilityHidden(true)
                .transition(.identity)
            }
        }
        .animation(still ? nil : .easeOut(duration: 0.20), value: paired.reaching)
        .onChange(of: phase) { _, now in if now == .active { paired.wake() } }  // (back in front: reached at once)
    }
}

#if DEBUG && targetEnvironment(simulator)
/// One message staged for a look on the Simulator (VIV_TEST_SHOW), drawn by the app's own views with nothing reached.
/// It keeps a made-up Mac in this app's settings: the next real run starts from a fresh install.
struct Staged: View {
    let show: String
    @State private var paired = Paired()

    var body: some View {
        Group {
            switch show {
            case "local-network-off": Reaching(paired: paired)
            case "trust-new": TrustProblem(problem: .newRoot, paired: paired)
            case "scan-again": TrustProblem(problem: .newRoot, paired: paired)
            default: TrustProblem(problem: .notTrustedYet, paired: paired)
            }
        }
        .onAppear {
            if let mac = URL(string: "https://mac.local:3443") {
                paired.pair(mac, scanned: show == "scan-again" ? Data(count: 32) : nil)
            }
            if show == "local-network-off" { Nearby.shared.stageRefused() }
        }
    }
}
#endif
