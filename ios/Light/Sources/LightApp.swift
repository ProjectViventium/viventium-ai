import AVFAudio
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

    init() {
    }

    var body: some Scene {
        WindowGroup {
            app
        }
    }

    private var app: some View {
        Root(paired: paired, call: call)
            .onOpenURL { url in  // The iPhone's Camera can replace the same page as the scanner in Settings.
                guard let page = paired.page else { paired.take(url.absoluteString); return }
                page.keepBox { paired.take(url.absoluteString) }
            }
    }
}

extension View {
    /// Only the visible surface presents a notice, including on return to the app.
    func phoneNotice(_ paired: Paired, visible: Bool) -> some View {
        alert(paired.notice ?? "", isPresented: Binding(
            get: { visible && paired.notice != nil },
            set: { if !$0 { paired.notice = nil } }
        )) { Button("OK", role: .cancel) {} }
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
    @State private var lift = ThreadLift()
    let controls: CGFloat
    @Binding var settings: Bool
    @Environment(\.scenePhase) private var phase
    @Environment(\.colorScheme) private var scheme
    private var waitingForPaint: Bool { phase == .active && paired.answered && paired.reaching }

    var body: some View {
        ZStack {  // (one view whatever stands in it: a Group would begin the search below anew when the page comes)
            if prepared {
                Shell(origin: origin, paired: paired, call: call, nearby: route, proxy: proxy,
                      settings: $settings, lift: lift)
                    .background { ThreadGlass(state: lift) }
                    .overlay(alignment: .top) {
                        if paired.chatReady && !paired.viewingPhoto && !settings && phase == .active {
                            ThreadHandle(state: lift, paired: paired)
                        }
                    }
                    .overlay(alignment: .top) {
                        Arrival(ready: paired.chatReady && !paired.reaching && paired.problem == nil, stood: !paired.pairedNow,
                                quiet: phase != .active || settings || call.phase != .idle)
                    }
                    .onChange(of: controls, initial: true) { _, height in
                        lift.controls = max(58, ceil(height))
                        paired.page?.liftThread(lift.fraction)
                    }
                    .sheet(isPresented: $settings, onDismiss: {
                        paired.page?.macSettings.putAway()
                        paired.page?.resumeExport()
                    }) {
                        PhoneSettings(paired: paired, behind: scheme).presentationDetents([.large])
                            .overlay { PrivacyCover() }
                    }
                    .onChange(of: settings) { _, shown in if shown { paired.page?.endNote(preserve: true) } }
                    .onChange(of: paired.reaching || paired.problem != nil) { _, busy in
                        if busy { settings = false }
                    }
            } else {
                Color.clear
            }
        }
        .task {
            let attempt = paired.round
            if paired.lastPage?.html.isEmpty == false { paired.shownFromKept(true) }  // (read only now, after a start under a lock)
            // The page of last time does not wait for the search: it stands, and is given the way once that is found
            // (Shell.updateUIView). It goes on by the Mac's own name until then.
            let stands = paired.fromKept && !PeerRoute.atOnce(origin: origin, scanned: paired.scanned, root: paired.root)
            if stands { prepared = true }
            while !Task.isCancelled, attempt == paired.round {
                var path: PeerRoute?
                do {
                    path = try await PeerRoute.find(origin: origin, scanned: paired.scanned, root: paired.root,
                                                    preferNearby: paired.preferNearby, pairing: paired.pendingScan) { event in
                    }
                    let configuration = try await path?.configuration()
                    guard !Task.isCancelled, attempt == paired.round else { path?.stop(); return }
                    proxy = configuration
                    route = path
                    prepared = true
                    return
                } catch {
                    path?.stop()
                    guard !Task.isCancelled, attempt == paired.round else { return }
                    guard stands else {
                        Nearby.shared.ask()  // Shell hasn't opened to report Local Network permission.
                        return paired.unreachable()
                    }
                    try? await Task.sleep(for: .seconds(10))  // (the page stands: looked for again, for as long as it does)
                }
            }
        }
        // WebKit can join a room in the background while the frames that confirm first paint are suspended.
        // Each new page or foreground visit gets its own time to paint.
        .task(id: waitingForPaint) {
            guard waitingForPaint else { return }
            do { try await Task.sleep(for: .seconds(18)) } catch { return }
            guard !Task.isCancelled, waitingForPaint else { return }
            paired.unreachable("page did not open")
        }
    }
}

private struct PrivacyCover: View {
    var dark = false  // (only the camera stays dark in every appearance)
    @Environment(\.scenePhase) private var phase
    var body: some View {
        // Do not cover controls during transient inactive states, including
        // the system audio panel. Keep a private snapshot in the background, in the colour of what stands there: iOS
        // shows it for a moment as the app comes back.
        if phase == .background {
            (dark ? Look.page : Look.chatGround).ignoresSafeArea()
                .overlay { Image("Glass") }
                .allowsHitTesting(false)
                .accessibilityHidden(true)
                .transition(.identity)
        }
    }
}

/// The person can copy one message. Neither this sheet nor the clipboard travels to the Mac.
struct UnsentMessages: View {
    let words: [String]
    @Environment(\.dismiss) private var dismiss
    @State private var copied: Int?

    var body: some View {
        NavigationStack {
            List {
                Section("From a previous pairing") {
                    ForEach(words.indices, id: \.self) { i in
                        HStack {
                            Text(verbatim: words[i]).lineLimit(4)
                            Spacer()
                            Button {
                                UIPasteboard.general.setItems([["public.utf8-plain-text": words[i]]], options: [.localOnly: true])
                                copied = i
                            } label: {
                                Image(systemName: copied == i ? "checkmark" : "doc.on.doc")
                                    .frame(width: 44, height: 44)
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(copied == i ? "Copied" : "Copy message")
                        }
                        .listRowBackground(Color(uiColor: .secondarySystemGroupedBackground))
                    }
                }
            }
            .navigationTitle("Unsent messages")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .tint(.primary)
        .presentationDetents([.medium, .large])
        .overlay { PrivacyCover() }
    }
}

struct Root: View {
    @Bindable var paired: Paired
    let call: CallSession
    @Environment(\.scenePhase) private var phase

    var body: some View {
        app
    }

    @State private var settings = false
    @State private var controls: CGFloat = 58
    private var settingUp: Bool { paired.address == nil || paired.pendingScan }
    /// The first frame of an opening is the kept picture alone: iOS shows an empty screen until that frame is made, and the
    /// web view and the glass take their time. They come right behind it, under the picture.
    @State private var begun = LastLook.first == nil
    @AppStorage("phoneAppearance") private var appearance = PhoneAppearance.system
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var still

    private var returnButton: some View {
        Button("Return to paired Mac", action: paired.returnToSaved)
            .buttonStyle(Pill(main: false))
    }

    private var app: some View {
        let canReturn = paired.canReturn && !paired.calling
        // Match the .vx-photo backdrop through both safe areas. Keep WebKit in the chosen appearance.
        let photo = paired.viewingPhoto
        let ground = scheme == .dark ? Look.page : Look.pearl
        return ZStack(alignment: .top) {
            (photo ? Color(red: 8 / 255, green: 10 / 255, blue: 13 / 255) : ground).ignoresSafeArea()
            if !begun, LastLook.stands(paired, dark: (appearance.scheme ?? scheme) == .dark) != nil {
                Color.clear
            } else if paired.address != nil, let origin = paired.current {
                PhonePage(origin: origin, paired: paired, call: call, controls: controls, settings: $settings)
                    .id("\(origin.absoluteString) \(paired.round)")
                if paired.reaching && !paired.fromKept || paired.problem == .unreachable {
                    Reaching(paired: paired).transition(.opacity)
                } else if let problem = paired.problem {
                    TrustProblem(problem: problem, paired: paired)
                } else if paired.reaching, LastLook.stands(paired, dark: (appearance.scheme ?? scheme) == .dark) == nil {
                    // (the page of last time is here, and no picture of it: a line sent since, or the other look)
                    FirstLook(paired: paired).transition(.opacity)
                }
            } else {
                PairScreen(paired: paired)
                    .safeAreaInset(edge: .bottom, spacing: 0) {
                        if canReturn { returnButton.padding(.bottom, 24) }
                    }
                    .environment(\.colorScheme, .dark)  // The lens and its controls share one dark background.
            }
            if canReturn && paired.address != nil {
                returnButton.padding(.top, paired.barStands ? controls + 8 : 8)
            }
            if call.phase != .idle || paired.barStands {
                CallBar(call: call, paired: paired, settings: $settings)
                    .environment(\.colorScheme, photo ? .dark : scheme)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { controls = $0 }
                    .onDisappear { controls = 58 }
                    // (it stands at once where the opening screen's modes fade away under it)
                    .transition(.asymmetric(insertion: .identity, removal: .opacity))
            }
        }
        .task {
            try? await Task.sleep(for: .milliseconds(50))
            begun = true
        }
        // The iPhone Camera can open a pairing link without ever showing our scanner.
        .task(id: settingUp) {
            if settingUp { await Camera.askAtSetup() }
        }
        .statusBarHidden(photo && !settings && phase == .active)
        .preferredColorScheme(appearance.scheme)
        .phoneNotice(paired, visible: phase == .active && !settings)
        .sheet(isPresented: $paired.reviewUnsent) { UnsentMessages(words: paired.earlierWords) }
        .overlay {
            // (each page that begins anew has its own: iOS may end the one behind the app)
            OpeningLook(paired: paired, dark: (appearance.scheme ?? scheme) == .dark).id(paired.round)
        }
        .overlay { PrivacyCover(dark: paired.address == nil) }
        .animation(still ? nil : .easeOut(duration: 0.20), value: paired.reaching)
        .onChange(of: Nearby.shared.endpoints) { old, new in
            guard !paired.reaching, paired.problem == nil, let home = paired.address,
                  new.subtracting(old).contains(where: {
                      PeerRoute.recognizes($0, origin: home, scanned: paired.scanned, root: paired.root)
                  }) else { return }
            paired.page?.lookAgain()
            paired.wake()
        }
        .onChange(of: (appearance.scheme ?? scheme) == .dark, initial: true) { _, now in paired.dark = now }
        .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)) { note in
            // A competing audio session can interrupt a recording while the page is still in front.
            if note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue {
                paired.page?.pauseActiveNote()
            }
        }
        .onChange(of: phase) { old, now in
            if now == .active {  // (back in front: reached at once)
                paired.page?.resumeExport()
                paired.wake()
                paired.page?.backToBox()
            }
            if old == .active, now == .inactive {
                paired.protectSave()
                paired.page?.keepBox()  // (its words first: the picture shows them)
                paired.page?.keepLook(leaving: true)
            }
            if now == .inactive { paired.page?.pauseActiveNote() }
            if now == .background {
                paired.page?.putAway()
                paired.dropTap()  // (put away: a call never starts by itself later)
            }
        }
    }
}



/// Only geometry crosses the page boundary. Keep the scroll view, editor, and
/// renderer in the same document as the person pulls the conversation up.
@Observable @MainActor
final class ThreadLift {
    private(set) var top: CGFloat = 0
    private(set) var travel: CGFloat = 0
    var controls: CGFloat = 58
    private(set) var fraction: CGFloat = 0
    private(set) var visible = false
    /// What the glass under the raised messages takes its light from: the page's own small live picture of the face.
    private(set) var under: UIImage?
    @ObservationIgnored private var fade: Task<Void, Never>?
    @ObservationIgnored private var anchor: CGFloat?
    @ObservationIgnored private var token = 0
    var dragging: Bool { anchor != nil }

    func measured(_ y: CGFloat, travel height: CGFloat, scroll: Bool) {
        guard y.isFinite, height.isFinite, (0...5000).contains(y), (0...5000).contains(height) else { return }
        top = y
        travel = height
        if height < 16 { visible = false }
        else if scroll && !dragging { reveal() }
    }

    func lit(_ picture: String) {
        guard picture.utf8.count < 200_000 else { return }
        under = Data(base64Encoded: picture).flatMap(UIImage.init(data:))
    }

    func reveal() {
        fade?.cancel()
        visible = true
        fade = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(2.6)) } catch { return }
            self?.visible = false
        }
    }

    func move(by dy: CGFloat, page: ShellCoordinator?) {
        guard travel > 0 else { return }
        if anchor == nil { token += 1; anchor = fraction; fade?.cancel() }
        set((anchor ?? fraction) - dy / travel, page: page)
    }

    private func set(_ amount: CGFloat, page: ShellCoordinator?) {
        fraction = min(1, max(0, amount))
        page?.liftThread(fraction)
    }

    func toggle(_ page: ShellCoordinator?, animate: Bool) {
        let next: CGFloat = fraction < 0.5 ? 1 : 0
        let start = fraction
        token += 1
        let epoch = token
        guard animate else { set(next, page: page); reveal(); return }
        Task { [weak self, weak page] in
            for i in 1...12 {
                guard let self, self.token == epoch, let page else { return }
                let t = CGFloat(i) / 12
                self.set(start + (next - start) * (1 - pow(1 - t, 3)), page: page)
                try? await Task.sleep(for: .milliseconds(16))
            }
        }
        reveal()
    }

    func release() {
        anchor = nil
        reveal()
    }

    func reset() {
        token += 1
        fade?.cancel()
        anchor = nil
        visible = false
        fraction = 0
        travel = 0
        under = nil
    }
}

/// Apple's glass has no public way into a web page. It lies here, under the see-through page, which leaves its own
/// ground and face out where the messages rise over them (call/ui lib/phone-glass.ts). An older Mac sends no picture and
/// keeps the page's own blur. Reduce Transparency is the glass's own business.
private struct ThreadGlass: View {
    let state: ThreadLift

    var body: some View {
        if #available(iOS 26, *), let under = state.under {
            Color.clear
                .overlay(alignment: .top) { Image(uiImage: under).resizable().scaledToFit() }
                .overlay {
                    Color.clear.glassEffect(.regular, in: UnevenRoundedRectangle(topLeadingRadius: 24, topTrailingRadius: 24))
                        .padding(.top, state.top).padding(.bottom, -60)  // (past the home bar: no lower edge)
                }
                .allowsHitTesting(false)
                .accessibilityHidden(true)
        }
    }
}

private struct ThreadHandle: View {
    let state: ThreadLift
    let paired: Paired
    @Environment(\.accessibilityReduceMotion) private var still
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @GestureState private var pressing = false

    /// Plain, as a sheet's grabber is: it sits on the edge of the messages' glass, and glass never lies on glass.
    private var handle: some View {
        Capsule().fill(.primary.opacity(0.6)).frame(width: 38, height: 4)
    }

    var body: some View {
        if state.travel >= 16 && (state.visible || voiceOver) {
            handle
                .frame(width: 92, height: 44)
                .contentShape(Rectangle())
                .scaleEffect(pressing && !still ? 1.07 : 1)
                .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .global)
                    .updating($pressing) { _, down, _ in down = true }
                    .onChanged { event in
                        if state.dragging || abs(event.translation.height) >= 4 {
                            state.move(by: event.translation.height, page: paired.page)
                        }
                    }
                    .onEnded { event in
                        if state.dragging { state.release() }
                        else if abs(event.translation.width) < 12 {
                            state.toggle(paired.page, animate: !still)
                        }
                    })
                .onChange(of: pressing) { _, down in
                    if !down && state.dragging { state.release() }
                }
                .accessibilityElement()
                .accessibilityAddTraits(.isButton)
                .accessibilityLabel(state.fraction < 0.5 ? "Expand messages" : "Show more of Soulface")
                .accessibilityIdentifier("Message divider")
                .accessibilityValue("\(Int((state.fraction * 100).rounded()))%")
                .accessibilityAction { state.toggle(paired.page, animate: !still) }
                .accessibilityAdjustableAction { direction in
                    state.move(by: state.travel * (direction == .increment ? -0.25 : 0.25), page: paired.page)
                    state.release()
                }
                .offset(y: max(58, state.top - 14))  // (just inside the sheet, as the system's own grabber)
                .transition(.opacity)
        }
    }
}
