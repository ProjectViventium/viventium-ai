import AVFoundation
import AVKit
import CoreText
import LightCore
import SwiftUI
import UIKit
import VisionKit

/// Graphite controls use plain words and no outlines. Active controls use dark text on white.
/// Every control uses the same spring and a touch target of at least 44 pt.
enum Look {
    static let page = Color(red: 0x0d / 255, green: 0x0e / 255, blue: 0x11 / 255)
    static let pearl = Color(red: 0xee / 255, green: 0xf0 / 255, blue: 0xf3 / 255)  // (the page in light appearance)
    static let text = Color(red: 0xf7 / 255, green: 0xf3 / 255, blue: 0xec / 255)
    static let soft = Color(red: 0xb8 / 255, green: 0xbb / 255, blue: 0xc2 / 255)
    static let on = Color(red: 0xf5 / 255, green: 0xf6 / 255, blue: 0xf8 / 255)
    static let ink = Color(red: 0x15 / 255, green: 0x17 / 255, blue: 0x1c / 255)
    static let low = Color(red: 0xed / 255, green: 0x91 / 255, blue: 0x87 / 255)
    static let surface = Color.white.opacity(0.07)
    static let spring = Animation.spring(duration: 0.22, bounce: 0.22)
    /// The settle curve, cubic-bezier(.16, 1, .3, 1): how a screen and its words arrive.
    static let settle = Animation.timingCurve(0.16, 1, 0.3, 1, duration: 0.7)

    /// Inter Tight, xPerfect.ai's own face (the page's too), at a weight on its variable axis: 450 for words, 560 for
    /// a control, 620 for a title. It follows the person's text size.
    static func type(_ size: CGFloat, _ weight: CGFloat = 450) -> Font {
        let face = UIFontDescriptor(fontAttributes: [
            .name: "InterTight-Regular",
            UIFontDescriptor.AttributeName(rawValue: kCTFontVariationAttribute as String): [0x7767_6874: weight],  // (wght)
        ])
        return Font(UIFontMetrics.default.scaledFont(for: UIFont(descriptor: face, size: size)) as CTFont)
    }

    /// Loaded once at launch from the app's own copy (SIL OFL, Fonts/InterTight-OFL.txt).
    static func loadType() {
        guard let file = Bundle.main.url(forResource: "InterTight-Variable", withExtension: "woff2") else {
            return assertionFailure("Inter Tight is not in the app")
        }
        CTFontManagerRegisterFontsForURL(file as CFURL, .process, nil)
        if UIFont(name: "InterTight-Regular", size: 12) == nil { assertionFailure("Inter Tight did not load") }
    }
}

/// A button as on the Mac's page: ivory with ink on it (the one thing to do), or a quieter tonal one. Pressed, it
/// gives under the finger on the one spring. No outline.
struct Pill: ButtonStyle {
    var main = true

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Look.type(main ? 17 : 15, main ? 620 : 560))
            .foregroundStyle(main ? Look.ink : Look.text)
            .padding(.horizontal, main ? 30 : 22)
            .frame(minHeight: main ? 52 : 44)
            .background(main ? Look.on : Look.surface, in: Capsule())
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .opacity(configuration.isPressed ? 0.9 : 1)
            .animation(Look.spring, value: configuration.isPressed)
    }
}

private struct CaptionStyle: ViewModifier {
    @AppStorage("largeCallCaptions") private var large = false

    func body(content: Content) -> some View {
        content.font(Look.type(large ? 24 : 18, 500))
    }
}

/// A single phone preference for the native chrome, Settings and the paired page.
enum PhoneAppearance: String, CaseIterable {
    case system, light, dark
    var scheme: ColorScheme? {
        switch self {
        case .light: .light
        case .dark: .dark
        case .system: nil
        }
    }
}

/// Device choices stay on the phone. Reading system permissions never asks for access.
struct PhoneSettings: View {
    @Environment(\.dismiss) private var close
    @Environment(\.scenePhase) private var phase
    @AppStorage("largeCallCaptions") private var largeCaptions = false
    @AppStorage("phoneAppearance") private var appearance = PhoneAppearance.system
    @State private var microphone = access(.audio)
    @State private var camera = access(.video)

    private static func access(_ media: AVMediaType) -> String {
        switch AVCaptureDevice.authorizationStatus(for: media) {
        case .authorized: "Allowed"
        case .denied: "Off"
        case .restricted: "Restricted"
        case .notDetermined: "Not requested"
        @unknown default: "Unknown"
        }
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Appearance") {
                    Picker("Appearance", selection: $appearance) {
                        ForEach(PhoneAppearance.allCases, id: \.self) { value in
                            Text(value.rawValue.capitalized).tag(value)
                        }
                    }
                    .pickerStyle(.segmented)
                }
                Section("Voice calls") {
                    Toggle("Larger captions", isOn: $largeCaptions)
                    Text("This is how call captions look.")
                        .modifier(CaptionStyle())
                }
                Section {
                    LabeledContent("Microphone", value: microphone)
                    LabeledContent("Camera", value: camera)
                    Button("Open iOS Settings") {
                        if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                    }
                } header: {
                    Text("Permissions")
                } footer: {
                    Text("Manage accounts, models and channels in Viventium on your Mac.")
                }
            }
            .navigationTitle("iPhone Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { close() } } }
        }
        .onChange(of: phase) { _, value in
            if value == .active {
                microphone = Self.access(.audio)
                camera = Self.access(.video)
            }
        }
    }
}

// -- The call screen --

struct CallScreen: View {
    let call: CallSession
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        GeometryReader { screen in
            VStack(spacing: 0) {
                HStack {
                    Button { call.screenUp = false } label: {
                        Label("Chat", systemImage: "chevron.down")
                            .font(Look.type(15, 560))
                            .padding(.horizontal, 16)
                            .frame(minHeight: 44)
                            .background(Look.surface, in: Capsule())
                    }
                    .accessibilityLabel("Back to the conversation")
                    Spacer()
                    if let since = call.connectedAt, call.phase == .on {
                        HStack(spacing: 7) {
                            Image(systemName: call.micMuted ? "mic.slash" : "phone.fill")
                                .font(.system(size: 13))
                            Text(since, style: .timer)
                                .monospacedDigit()
                                .fixedSize()
                        }
                        .font(Look.type(15, 560))
                        .foregroundStyle(Look.soft)
                    }
                }
                .padding(.horizontal, 20)
                .padding(.top, 6)

                Color.clear
                    .overlay {
                        if !call.faceVisible {
                            HerBars(ears: call.ears, heSpeaks: call.heSpeaks)
                                .scaleEffect(min(1, screen.size.height / 740))
                        }
                    }
                    .onGeometryChange(for: CGRect.self) { $0.frame(in: .named("Companion")) } action: {
                        call.faceFrame = $0
                    }
                    .accessibilityElement()
                    .accessibilityLabel("Soulface")
                    .accessibilityValue(call.faceVisible ? "Active" : "Voice meter")
                Text("Viventium AI")
                    .font(Look.type(27, 620))
                    .tracking(-0.8)
                    .padding(.bottom, 12)

                let preview = call.liveCaption
                let captions = preview.map { [$0] } ?? call.captions
                let showLine = !call.line.isEmpty && (captions.isEmpty || !call.mediaReady || call.mode != "talk")
                VStack(spacing: 6) {
                    if showLine {
                        Text(call.line).font(Look.type(16)).foregroundStyle(Look.soft)
                            .accessibilityIdentifier("Call status")
                    }
                    if scenePhase == .active && !captions.isEmpty {
                        ScrollView {
                            VStack(spacing: 9) {
                                ForEach(captions.indices, id: \.self) { index in
                                    Text(verbatim: captions[index])
                                        .modifier(CaptionStyle())
                                        .foregroundStyle(index == captions.indices.last ? Look.text : Look.soft)
                                        .accessibilityIdentifier(preview != nil ? "Live reply" :
                                            (index == captions.indices.last ? "Current reply" : "Previous reply"))
                                }
                            }.frame(maxWidth: .infinity, minHeight: min(144, screen.size.height * 0.18) - (showLine ? 36 : 0))
                        }
                        #if DEBUG && !targetEnvironment(simulator)
                        // A trial can confirm that the visible native view updated, without saving any words.
                        .onChange(of: captions.last, initial: true) { _, text in
                            guard PhoneTrial.id != nil, TestVoice.quiet, let text, !text.isEmpty else { return }
                            PhoneTrial.note((preview == nil ? "caption final " : "caption live ") + String(text.count))
                        }
                        #endif
                        .defaultScrollAnchor(.bottom)
                        .scrollBounceBehavior(.basedOnSize)
                        .privacySensitive()
                    }
                }
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
                .frame(height: min(144, screen.size.height * 0.18), alignment: .top)

                if case .failed = call.phase {
                    Button("Close") { call.close() }.buttonStyle(Pill()).padding(.vertical, 48)
                } else {
                    if let why = call.modeIssue {
                        Text(why).font(Look.type(14)).foregroundStyle(Look.low)
                    }
                    Modes(mode: call.mode, choose: call.choose)
                        .disabled(call.phase != .on || call.changingMode || call.mode.isEmpty)
                        .opacity(call.phase == .on ? 1 : 0.5)
                        .padding(.top, 18)
                    HStack(alignment: .top, spacing: 0) {
                        Group {
                            Control(name: "Mute", icon: "mic.slash.fill", on: call.micMuted, action: call.toggleMic)
                                .frame(maxWidth: .infinity)
                            Control(name: "Sound off", icon: "speaker.slash.fill", on: call.soundOff, action: call.toggleSound)
                                .frame(maxWidth: .infinity)
                            VStack(spacing: 8) {
                                RoutePicker()
                                    .frame(width: 62, height: 62)
                                    .background(Look.surface, in: Circle())
                                    .accessibilityLabel("Where the sound plays")
                                Text("Audio").font(Look.type(13)).foregroundStyle(Look.soft)
                            }.frame(maxWidth: .infinity)
                        }
                        .disabled(call.phase != .on)
                        .opacity(call.phase == .on ? 1 : 0.5)
                        VStack(spacing: 8) {
                            Button(action: call.end) {
                                Image(systemName: "phone.down.fill")
                                    .font(.system(size: 24, weight: .semibold))
                                    .foregroundStyle(Look.low)
                                    .frame(width: 62, height: 62)
                                    .background(Look.low.opacity(0.16), in: Circle())
                            }
                            .accessibilityLabel("End the call")
                            Text("End").font(Look.type(13)).foregroundStyle(Look.soft)
                        }.frame(maxWidth: .infinity)
                    }
                    .padding(.horizontal, 12)
                    .padding(.top, min(34, screen.size.height * 0.04))
                    .padding(.bottom, 20)
                }
            }
            .foregroundStyle(Look.text)
            .environment(\.colorScheme, .dark)
        }
        .onDisappear { call.faceVisible = false }
    }
}

/// Her voice as the page shows it: bars that rest as dots and rise while she talks (the sound that reaches this phone),
/// and under them a thin line that lights when the caller speaks.
struct HerBars: View {
    let ears: HerEars
    let heSpeaks: Bool
    private static let shape: [CGFloat] = [0.5, 0.78, 1, 0.78, 0.5]

    var body: some View {
        VStack(spacing: 22) {
            TimelineView(.animation) { time in
                let level = CGFloat(ears.level)
                let now = time.date.timeIntervalSinceReferenceDate
                HStack(spacing: 12) {
                    ForEach(0 ..< 5, id: \.self) { i in
                        let alive = 0.72 + 0.28 * sin(now * 8 + Double(i) * 1.4)
                        Capsule()
                            .fill(Look.text)
                            .frame(width: 16, height: 16 + 124 * level * Self.shape[i] * alive)
                    }
                }
                .frame(height: 150)
            }
            Capsule()
                .fill(Look.text.opacity(heSpeaks ? 0.85 : 0.14))
                .frame(width: heSpeaks ? 132 : 56, height: 2)
                .animation(Look.spring, value: heSpeaks)
        }
        .accessibilityElement()
        .accessibilityLabel(heSpeaks ? "Viventium AI hears you" : "Viventium AI's voice")
    }
}

/// One control: round, a tonal fill; lit white with ink on it while it is on. Its word and icon never change.
struct Control: View {
    let name: String
    let icon: String
    let on: Bool
    let action: @MainActor () -> Void

    var body: some View {
        VStack(spacing: 8) {
            Button(action: action) {
                Image(systemName: icon)
                    .font(.system(size: 24, weight: .semibold))
                    .foregroundStyle(on ? Look.ink : Look.text)
                    .frame(width: 62, height: 62)
                    .background(on ? Look.on : Look.surface, in: Circle())
            }
            .accessibilityLabel(name)
            .accessibilityAddTraits(on ? [.isSelected] : [])
            Text(name).font(Look.type(13)).foregroundStyle(Look.soft)
        }
        .animation(Look.spring, value: on)
    }
}

/// Talk, Wing, Listen only: the chosen one lit, the others plain.
struct Modes: View {
    let mode: String
    let choose: @MainActor (String) -> Void
    @Namespace private var lit

    var body: some View {
        HStack(spacing: 4) {
            ForEach(CallSession.modes) { one in
                Button {
                    withAnimation(Look.spring) { choose(one.id) }
                } label: {
                    Text(one.name)
                        .font(Look.type(14, 560))
                        .foregroundStyle(one.id == mode ? Look.ink : Look.soft)
                        .padding(.horizontal, 16)
                        .frame(minHeight: 44)
                        .background {
                            if one.id == mode { Capsule().fill(Look.on).matchedGeometryEffect(id: "lit", in: lit) }
                        }
                }
                .accessibilityAddTraits(one.id == mode ? [.isSelected] : [])
            }
        }
        .padding(4)
        .background(Look.surface, in: Capsule())
        .accessibilityElement(children: .contain)
        .accessibilityLabel("How Viventium AI is on this call")
    }
}

/// Apple's own route picker: speaker, receiver, Bluetooth, AirPlay.
struct RoutePicker: UIViewRepresentable {
    func makeUIView(context _: Context) -> AVRoutePickerView {
        let picker = AVRoutePickerView()
        picker.tintColor = UIColor(Look.text)
        picker.activeTintColor = UIColor(Look.on)
        picker.prioritizesVideoDevices = false
        return picker
    }

    func updateUIView(_: AVRoutePickerView, context _: Context) {}
}

/// The native call replaces the top controls while chat stays mounted.
struct CallBar: View {
    let call: CallSession

    private var status: String {
        if call.phase == .joining { return "Connecting" }
        if call.phase == .ending { return "Ending" }
        if !call.audioActive { return "Audio paused" }
        if !call.mediaReady { return "Reconnecting" }
        return call.micMuted ? "Muted" : "Mic on"
    }

    private var mode: String {
        CallSession.modes.first { $0.id == call.mode }?.name ?? "Mode"
    }

    var body: some View {
        VStack(spacing: 2) {
            HStack(spacing: 4) {
                Button { call.shown = true } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "phone.fill").font(.system(size: 14))
                        if let since = call.connectedAt, call.mediaReady {
                            Text(since, style: .timer).monospacedDigit().fixedSize()
                        } else { Text(status).lineLimit(1).minimumScaleFactor(0.76) }
                    }
                    .font(Look.type(15, 600))
                    .padding(.horizontal, 12).frame(minWidth: 44, minHeight: 44)
                    .foregroundStyle(.primary)
                    .background(Color.mint.opacity(0.19), in: Capsule())
                }
                .accessibilityIdentifier("Return to call")
                .accessibilityLabel("Back to call")
                .accessibilityValue(status)
                Menu {
                    ForEach(CallSession.modes) { item in
                        Button { call.choose(item.id) } label: {
                            if item.id == call.mode { Label(item.name, systemImage: "checkmark") }
                            else { Text(item.name) }
                        }
                    }
                } label: {
                    HStack(spacing: 5) {
                        Text(mode).lineLimit(1).minimumScaleFactor(0.78)
                        if call.changingMode { ProgressView().controlSize(.small) }
                        else { Image(systemName: "chevron.down").font(.system(size: 10, weight: .bold)) }
                    }
                    .font(Look.type(15, 560)).padding(.horizontal, 6)
                    .frame(minWidth: 44, minHeight: 44)
                }
                .accessibilityLabel("Call mode").accessibilityValue(mode)
                .disabled(call.phase != .on || call.changingMode || call.mode.isEmpty)
                Spacer(minLength: 0)
                Button(action: call.toggleMic) {
                    Image(systemName: call.micMuted ? "mic.slash.fill" : "mic.fill")
                        .frame(width: 44, height: 44)
                        .background(.primary.opacity(call.micMuted ? 0.12 : 0), in: Circle())
                        .contentShape(Rectangle())
                }
                .accessibilityIdentifier("Mute")
                .accessibilityLabel("Mute").accessibilityAddTraits(call.micMuted ? [.isSelected] : [])
                .disabled(call.phase != .on)
                Button(action: call.toggleSound) {
                    Image(systemName: call.soundOff ? "speaker.slash.fill" : "speaker.wave.2.fill")
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityIdentifier("Sound off")
                .accessibilityLabel("Sound off").accessibilityAddTraits(call.soundOff ? [.isSelected] : [])
                .disabled(call.phase != .on)
                Button(action: call.end) {
                    Image(systemName: "phone.down.fill")
                        .foregroundStyle(.white).frame(width: 44, height: 44)
                        .background(Color(red: 0.84, green: 0.16, blue: 0.21), in: Circle())
                }
                .disabled(call.phase == .ending)
                .accessibilityLabel("End the call")
            }
            .font(.system(size: 18, weight: .medium))
            .buttonStyle(.plain)
            .padding(.horizontal, 10)
            .frame(height: 58)
            if let issue = call.modeIssue {
                Text(issue).font(.footnote.weight(.medium)).padding(8).background(.regularMaterial, in: Capsule())
            }
        }
        .foregroundStyle(.primary)
    }
}

// -- Pairing with a single scan of the code on the Mac --

/// The pairing screen scans the Mac's code. The code carries the address, the one-time pairing
/// code and the root fingerprint. The iPhone Camera can also open the same
/// code straight into this app (`viventium://`, LightApp onOpenURL). With no camera here (not allowed yet, or none),
/// the screen says to scan with the Camera, and offers the one switch that would let this screen scan.
struct PairScreen: View {
    let paired: Paired
    @Environment(\.scenePhase) private var phase
    @State private var camera = Camera.now()
    @State private var code: CGRect?  // (where the code was found: the window wraps it, the ripple breaks from it)
    @State private var seen: [CGPoint] = []  // (what the camera picks out now: the field leans toward each)
    #if DEBUG && targetEnvironment(simulator)
    @State private var typed = ""  // (the Simulator has no camera: its UI test types the test copy's address)
    private let backdrop = TestVoice.backdrop.flatMap(UIImage.init(contentsOfFile:))
    #endif

    /// The camera is on screen (or, on the Simulator, the picture standing in for it).
    private var looking: Bool {
        #if DEBUG && targetEnvironment(simulator)
        if backdrop != nil { return true }
        #endif
        return camera == .ready
    }

    /// Where to point: a clear window a little above the middle, the field parted round it.
    private static func window(in size: CGSize) -> CGRect {
        let side = min(260, size.width * 0.64)
        return CGRect(x: (size.width - side) / 2, y: size.height * 0.45 - side / 2, width: side, height: side)
    }

    var body: some View {
        ZStack {
            Look.page.ignoresSafeArea()
            if looking {
                lens.ignoresSafeArea()
                LinearGradient(colors: [Look.page.opacity(0.8), Look.page.opacity(0.1), .clear, Look.page.opacity(0.2),
                                        Look.page.opacity(0.9)],
                               startPoint: .top, endPoint: .bottom)
                    .ignoresSafeArea()
                    .allowsHitTesting(false)
            }
            GeometryReader { space in
                Field(focus: code.map { CGPoint(x: $0.midX, y: $0.midY) }, seen: seen,
                      window: looking ? (code?.insetBy(dx: -22, dy: -22) ?? Self.window(in: space.size)) : nil)
            }
            .ignoresSafeArea()
            VStack(spacing: 0) {
                Brand().padding(.top, 20)
                Spacer()
                Text(code != nil ? "Found your Mac"
                     : looking ? "Scan the code on your Mac" : "Scan the code on your Mac with your iPhone's Camera")
                    .font(Look.type(22, 620))
                    .tracking(-0.6)
                    .multilineTextAlignment(.center)
                    .foregroundStyle(Look.text)
                    .padding(.horizontal, 36)
                    .contentTransition(.opacity)
                    .animation(Look.settle, value: code)
                if camera == .denied {
                    Button("Allow the camera") {
                        if let settings = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(settings) }
                    }
                    .buttonStyle(Pill())
                    .padding(.top, 22)
                }
                #if DEBUG && targetEnvironment(simulator)
                if camera != .ready && TestVoice.typed { typeIt.padding(.top, 22) }
                #endif
                Spacer().frame(height: 52)
            }
        }
        .preferredColorScheme(.dark)
        .onAppear(perform: standIn)
        .task {
            camera = await Camera.ask()
            Nearby.shared.ask()  // (Local Network next, here on the first screen: a scan never waits on it)
        }
        .onChange(of: phase) { _, now in if now == .active { camera = Camera.now() } }  // (back from Settings)
    }

    /// What the camera sees: Apple's own live scanner.
    @ViewBuilder private var lens: some View {
        #if DEBUG && targetEnvironment(simulator)
        if let backdrop {
            Image(uiImage: backdrop).resizable().scaledToFill()
        }
        #else
        Scanner(found: take, saw: { seen = $0 }, failed: { camera = .off })
        #endif
    }

    // Start discovery on the first valid frame, without waiting for the view transition.
    private func take(_ text: String, at: CGRect) {
        guard code == nil, paired.take(text) else { return }
        code = at
        UIImpactFeedbackGenerator(style: .soft).impactOccurred()
    }

    /// The Simulator's stand-in for a scan (a Debug build only): taken at once for the tests; with a picture standing
    /// in for the camera, found in it after a moment, as the camera would.
    private func standIn() {
        guard let link = TestVoice.scanned else { return }
        #if DEBUG && targetEnvironment(simulator)
        if backdrop != nil {
            Task {
                try? await Task.sleep(for: .milliseconds(600))
                let screen = UIScreen.main.bounds.size
                let middle = CGPoint(x: screen.width / 2, y: screen.height * 0.45)
                seen = [CGPoint(x: middle.x - 120, y: middle.y - 170), CGPoint(x: middle.x + 90, y: middle.y + 160), middle]
                try? await Task.sleep(for: .milliseconds(2400))
                take(link, at: CGRect(x: middle.x - 80, y: middle.y - 80, width: 160, height: 160))
            }
            return
        }
        #endif
        paired.take(link)
    }

    #if DEBUG && targetEnvironment(simulator)
    private var typeIt: some View {
        HStack(spacing: 10) {
            TextField("", text: $typed, prompt: Text("Address").foregroundStyle(Look.soft))
                .keyboardType(.URL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .onSubmit { paired.take(typed) }
                .foregroundStyle(Look.text)
                .padding(.horizontal, 18)
                .frame(minHeight: 50)
                .background(Look.surface, in: Capsule())
            Button("Open") { paired.take(typed) }
                .buttonStyle(Pill())
        }
        .padding(.horizontal, 24)
    }
    #endif
}

/// The mark and the name, as on the Mac's page: the glass V as rendered.
struct Brand: View {
    var body: some View {
        VStack(spacing: 10) {
            Image("Glass")
                .resizable()
                .scaledToFit()
                .frame(width: 64, height: 64)
                .accessibilityHidden(true)
            Text("Viventium AI")
                .font(Look.type(17, 590))
                .tracking(-0.2)
                .foregroundStyle(Look.text)
        }
    }
}

/// Whether this screen may scan: ready, not allowed (only Settings can allow it now), or no camera at all.
enum Camera: Equatable {
    case ready, denied, off

    @MainActor static func now() -> Camera {
        guard Scanner.works else { return .off }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized, .notDetermined: return .ready
        case .denied, .restricted: return .denied
        @unknown default: return .off
        }
    }

    /// The pairing screen asks for camera access before starting the scanner.
    @MainActor static func ask() async -> Camera {
        guard Scanner.works else { return .off }
        if AVCaptureDevice.authorizationStatus(for: .video) == .notDetermined {
            _ = await AVCaptureDevice.requestAccess(for: .video)
        }
        return now()
    }
}

/// Apple's own live scanner (VisionKit), for QR codes only; the first code with a payload is taken.
struct Scanner: UIViewControllerRepresentable {
    let found: (String, CGRect) -> Void  // (the code's text, and its box on screen)
    var saw: ([CGPoint]) -> Void = { _ in }  // (the centres of what it picks out now: codes and blocks of text)
    let failed: () -> Void

    static var works: Bool { DataScannerViewController.isSupported }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr]), .text()],
                                                qualityLevel: .balanced, recognizesMultipleItems: true,
                                                isHighFrameRateTrackingEnabled: false, isHighlightingEnabled: false)  // (the field marks it)
        scanner.delegate = context.coordinator
        DispatchQueue.main.async {  // (once it is on screen; no camera allowed: the typed way round)
            do { try scanner.startScanning() } catch { failed() }
        }
        return scanner
    }

    func updateUIViewController(_: DataScannerViewController, context _: Context) {}

    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator _: Coordinator) {
        scanner.stopScanning()
    }

    func makeCoordinator() -> Coordinator { Coordinator(found: found, saw: saw) }

    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        private let found: (String, CGRect) -> Void
        private let saw: ([CGPoint]) -> Void
        private var done = false

        init(found: @escaping (String, CGRect) -> Void, saw: @escaping ([CGPoint]) -> Void) {
            self.found = found
            self.saw = saw
        }

        private static func centre(_ item: RecognizedItem) -> CGPoint {
            let b = item.bounds
            return CGPoint(x: (b.topLeft.x + b.topRight.x + b.bottomLeft.x + b.bottomRight.x) / 4,
                           y: (b.topLeft.y + b.topRight.y + b.bottomLeft.y + b.bottomRight.y) / 4)
        }

        private static func box(_ item: RecognizedItem) -> CGRect {
            let b = item.bounds, xs = [b.topLeft.x, b.topRight.x, b.bottomLeft.x, b.bottomRight.x],
                ys = [b.topLeft.y, b.topRight.y, b.bottomLeft.y, b.bottomRight.y]
            return CGRect(x: xs.min()!, y: ys.min()!, width: xs.max()! - xs.min()!, height: ys.max()! - ys.min()!)
        }

        private func look(_ all: [RecognizedItem]) { saw(all.prefix(12).map(Self.centre)) }

        func dataScanner(_: DataScannerViewController, didUpdate _: [RecognizedItem], allItems: [RecognizedItem]) {
            look(allItems)
        }

        func dataScanner(_: DataScannerViewController, didRemove _: [RecognizedItem], allItems: [RecognizedItem]) {
            look(allItems)
        }

        func dataScanner(_: DataScannerViewController, didAdd items: [RecognizedItem], allItems: [RecognizedItem]) {
            look(allItems)
            guard !done else { return }
            for item in items {
                if case let .barcode(code) = item, let text = code.payloadStringValue, Address.origin(text) != nil {
                    done = true
                    found(text, Self.box(item))
                    return
                }
            }
        }
    }
}

/// The page could not be trusted: what to do, in plain words, in the one shape every message has.
struct TrustProblem: View {
    let problem: Paired.Problem
    let paired: Paired
    private var scannedAgain: Bool { paired.scanned != nil }  // (scanned: nothing to install, only a fresh scan)

    var body: some View {
        Notice(title: scannedAgain ? "Scan the code again"
               : problem == .newRoot ? "Your Mac's certificate is new" : "Trust Viventium AI on this iPhone first",
               line: scannedAgain ? "Your Mac's code changed since this phone scanned it."
               : problem == .newRoot
               ? "Open the address in Safari and follow its steps to trust the new one. Then pair again here."
               : "Open the address in Safari once and follow its steps. Then come back here.") {
            if !scannedAgain, let address = paired.address {
                Button("Open in Safari") { UIApplication.shared.open(address.appendingPathComponent("pair")) }
                    .buttonStyle(Pill())
            }
            Button(scannedAgain ? "Scan again" : problem == .newRoot ? "Pair again" : "Try again") {
                if problem == .newRoot { paired.startScan() } else { paired.again() }
            }
            .buttonStyle(Pill(main: scannedAgain))
        }
    }
}
