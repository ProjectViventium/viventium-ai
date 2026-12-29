import AVFoundation
import AVKit
import CoreText
import LightCore
import SwiftUI
import UIKit
import VisionKit

/// The design language of the Mac app: graphite, plain words, no outlines, nothing warm on a control;
/// what is on is white with ink on it; 44 pt touch targets at least; one spring for every control.
enum Look {
    static let page = Color(red: 0x0d / 255, green: 0x0e / 255, blue: 0x11 / 255)
    static let pearl = Color(red: 0xee / 255, green: 0xf0 / 255, blue: 0xf3 / 255)  // (the page in light appearance)
    static let text = Color(red: 0xf7 / 255, green: 0xf3 / 255, blue: 0xec / 255)
    static let soft = Color(red: 0xb8 / 255, green: 0xbb / 255, blue: 0xc2 / 255)
    static let on = Color(red: 0xf5 / 255, green: 0xf6 / 255, blue: 0xf8 / 255)
    static let ink = Color(red: 0x15 / 255, green: 0x17 / 255, blue: 0x1c / 255)
    static let low = Color(red: 0xed / 255, green: 0x91 / 255, blue: 0x87 / 255)
    static let surface = Color.white.opacity(0.07)

    // The conversation's own colours, light and dark, as its style sheet has them (call/ui conversation.css, --chat-*).
    static let chatGround = pair((0xee, 0xf0, 0xf3, 1), (0x0e, 0x0f, 0x12, 1))
    static let chatInk = pair((0x20, 0x22, 0x28, 1), (0xf0, 0xf1, 0xf4, 1))
    static let chatSoft = pair((0x52, 0x57, 0x62, 1), (0xc2, 0xc6, 0xcf, 1))
    static let chatLine = pair((34, 40, 56, 0.13), (232, 240, 255, 0.16))
    static let chatGlass = pair((255, 255, 255, 0.69), (26, 27, 30, 0.77))
    static let chatEdge = pair((20, 24, 34, 0.11), (255, 255, 255, 0.10))
    static let chatShadow = pair((3, 11, 30, 0.16), (0, 0, 0, 0.58))

    private typealias Shade = (CGFloat, CGFloat, CGFloat, CGFloat)
    private static func pair(_ light: Shade, _ dark: Shade) -> Color {
        Color(uiColor: UIColor { now in
            let (r, g, b, a) = now.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: r / 255, green: g / 255, blue: b / 255, alpha: a)
        })
    }
    static let spring = Animation.spring(duration: 0.22, bounce: 0.22)
    /// The settle curve, cubic-bezier(.16, 1, .3, 1): how a screen and its words arrive.
    static let settle = Animation.timingCurve(0.16, 1, 0.3, 1, duration: 0.7)

    /// Inter Tight, xPerfect.ai's own face (the page's too), at a weight on its variable axis: 450 for words, 560 for
    /// a control, 620 for a title. It follows the person's text size.
    static func type(_ size: CGFloat, _ weight: CGFloat = 450, grows: Bool = true) -> Font {
        let face = UIFontDescriptor(fontAttributes: [
            .name: "InterTight-Regular",
            UIFontDescriptor.AttributeName(rawValue: kCTFontVariationAttribute as String): [0x7767_6874: weight],  // (wght)
        ])
        let font = UIFont(descriptor: face, size: size)
        return Font((grows ? UIFontMetrics.default.scaledFont(for: font) : font) as CTFont)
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

/// A button as on the Mac's page: ivory on graphite, ink on pearl, or a quieter tonal one. Pressed, it
/// gives under the finger on the one spring. No outline.
struct Pill: ButtonStyle {
    var main = true
    @Environment(\.colorScheme) private var scheme

    func makeBody(configuration: Configuration) -> some View {
        let dark = scheme == .dark
        let surface = dark ? Look.surface : Look.ink.opacity(0.07)
        configuration.label
            .font(Look.type(main ? 17 : 15, main ? 620 : 560))
            .foregroundStyle(main ? (dark ? Look.ink : Look.on) : (dark ? Look.text : Look.ink))
            .padding(.horizontal, main ? 30 : 22)
            .frame(minHeight: main ? 52 : 44)
            .background(main ? (dark ? Look.on : Look.ink) : surface, in: Capsule())
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .opacity(configuration.isPressed ? 0.9 : 1)
            .animation(Look.spring, value: configuration.isPressed)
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
    let paired: Paired
    let behind: ColorScheme  // (what the app behind this sheet shows: with System chosen, the iPhone's own)
    @Environment(\.dismiss) private var close
    @Environment(\.scenePhase) private var phase
    @Environment(\.colorScheme) private var scheme
    @AppStorage("phoneAppearance") private var appearance = PhoneAppearance.system
    @State private var given = false  // (this opening of the sheet showed Light or Dark)
    @State private var microphone = access(.audio)
    @State private var camera = access(.video)
    @State private var alone = false  // (its Mac has not answered for a while)
    @State private var reviewUnsent = false

    private static func access(_ media: AVMediaType) -> String? {  // (said only when it is off)
        switch AVCaptureDevice.authorizationStatus(for: media) {
        case .denied: "Off"
        case .restricted: "Restricted"
        default: nil
        }
    }

    var body: some View {
        NavigationStack {
            MacSettings(paired: paired, alone: alone || paired.needsPair, phone: controls)
                .background((scheme == .dark ? Look.page : Look.pearl).ignoresSafeArea())
                .navigationTitle("Settings")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { close() } } }
                .tint(scheme == .dark ? Look.on : Look.ink)
        }
        // (an open sheet never lets go of a scheme it was given: only then is System said to it as what the iPhone shows)
        .preferredColorScheme(appearance.scheme ?? (given ? behind : nil))
        .phoneNotice(paired, visible: phase == .active)
        .sheet(isPresented: $reviewUnsent) { UnsentMessages(words: paired.earlierWords) }
        .onChange(of: appearance, initial: true) { _, value in if value != .system { given = true } }
        .onChange(of: phase) { _, value in
            if value == .active {
                microphone = Self.access(.audio)
                camera = Self.access(.video)
            }
        }
        .task(id: paired.chatReady) {
            alone = false
            guard !paired.chatReady else { return }
            try? await Task.sleep(until: paired.quietSince + .seconds(8))
            alone = !Task.isCancelled
        }
    }

    private var controls: some View {
        let dark = scheme == .dark
        let ink = dark ? Look.text : Look.ink
        return VStack(alignment: .leading, spacing: 12) {
            Text("This iPhone")
                .font(Look.type(25, 620))
                .accessibilityAddTraits(.isHeader)
            choices("Appearance", PhoneAppearance.allCases, selected: appearance) { appearance = $0 }
            if !paired.pendingScan {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Soulface size")
                    choices("Soulface size", Paired.Scale.allCases, selected: paired.scale ?? .auto,
                            idPrefix: "Soulface size ", choose: paired.chooseSoulScale)
                }
            }

            // (without its Mac: another one, or this one set up anew. The chat's own page stands meanwhile, and has no way there)
            if alone || paired.needsPair, !paired.calling {
                Divider()
                Button {
                    let scan = { close(); paired.startScan() }
                    if let page = paired.page { page.keepBox(then: scan) } else { scan() }
                } label: {
                    row("Scan a new code", "qrcode.viewfinder", ink)
                }
                .buttonStyle(.plain)
            }
            if !paired.earlierWords.isEmpty {
                Button { reviewUnsent = true } label: { row("Unsent messages", "text.bubble", ink) }
                    .buttonStyle(.plain)
            }
            if let policy = URL(string: "https://www.viventium.ai/privacy") {
                Link(destination: policy) {
                    row("Privacy", "hand.raised", ink)
                }
                .buttonStyle(.plain)
            }
            if microphone != nil || camera != nil || paired.localNetworkOff {
                Divider()
                VStack(alignment: .leading, spacing: 9) {
                    if let microphone { LabeledContent("Microphone", value: microphone) }
                    if let camera { LabeledContent("Camera", value: camera) }
                    if paired.localNetworkOff { LabeledContent("Local Network", value: "Off") }
                    Button {
                        if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                    } label: {
                        row("Open iOS Settings", "arrow.up.forward.app", ink)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .foregroundStyle(ink)
        .font(Look.type(16, 500))
        .padding(16)
        .background(Color.white.opacity(dark ? 0.055 : 0.68), in: RoundedRectangle(cornerRadius: 24))
        .padding(.horizontal, 10)  // (as wide as the Mac's cards above it)
        .padding(.bottom, 16)
    }

    private func row(_ title: String, _ image: String, _ ink: Color) -> some View {
        Label(title, systemImage: image)
            .font(Look.type(16, 560))
            .frame(maxWidth: .infinity, minHeight: 44)
            .background(ink.opacity(0.06), in: RoundedRectangle(cornerRadius: 15))
    }

    private func choices<Choice: RawRepresentable & Hashable>(
        _ title: String, _ values: [Choice], selected: Choice,
        idPrefix: String = "", choose: @escaping (Choice) -> Void
    ) -> some View where Choice.RawValue == String {
        let ink = scheme == .dark ? Look.on : Look.ink
        let inverse = scheme == .dark ? Look.ink : Look.on
        let buttons = ForEach(values, id: \.self) { value in
            let active = value == selected
            let label = value.rawValue.capitalized
            Button { choose(value) } label: {
                Text(label)
                    .font(Look.type(16, 560))
                    .fixedSize(horizontal: true, vertical: false)
                    .padding(.horizontal, 8)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .foregroundStyle(active ? inverse : ink)
                    .background(active ? ink : .clear, in: RoundedRectangle(cornerRadius: 15))
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier(idPrefix + label)
            .accessibilityAddTraits(active ? .isSelected : [])
        }
        return ViewThatFits(in: .horizontal) {
            HStack(spacing: 0) { buttons }
            VStack(spacing: 0) { buttons }
        }
        .padding(3)
        .background(ink.opacity(0.06), in: RoundedRectangle(cornerRadius: 18))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(title)
    }
}

/// Where her voice plays now, drawn as that device. A tap opens Apple's own list over it: this iPhone, its speaker,
/// headphones, a car, and any Bluetooth device near it.
private struct SoundPlace: View {
    let call: CallSession
    @Environment(\.isEnabled) private var enabled

    var body: some View {
        PageIcon(call.output.place).shown
            .opacity(enabled ? 1 : 0.55)  // (as PagePress shows its neighbours)
            .overlay { AppleList(call: call, enabled: enabled) }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isButton)
            .accessibilityLabel("Where the sound plays")
            .accessibilityValue(call.output.name)
            .accessibilityIdentifier("Sound place")
    }

    private struct AppleList: UIViewRepresentable {
        let call: CallSession
        let enabled: Bool

        func makeCoordinator() -> Opened { Opened(call) }

        func makeUIView(context: Context) -> AVRoutePickerView {
            let picker = AVRoutePickerView()
            picker.delegate = context.coordinator
            picker.prioritizesVideoDevices = false
            picker.tintColor = .clear  // (the page's own icon under it is the one that shows)
            picker.activeTintColor = .clear
            return picker
        }

        func updateUIView(_ picker: AVRoutePickerView, context _: Context) { picker.isUserInteractionEnabled = enabled }

        @MainActor final class Opened: NSObject, AVRoutePickerViewDelegate {
            private let call: CallSession
            private var closing: Task<Void, Never>?

            init(_ call: CallSession) { self.call = call }

            func routePickerViewWillBeginPresentingRoutes(_: AVRoutePickerView) {
                closing?.cancel()
                call.listOpen = true
            }

            func routePickerViewDidEndPresentingRoutes(_: AVRoutePickerView) {
                closing = Task { [call] in
                    guard (try? await Task.sleep(for: .seconds(2))) != nil else { return }
                    call.listOpen = false
                }
            }
        }
    }
}


// Voice stays in the conversation. There is no navigation, focus change, duplicated canvas or second chat. While it is on,
// the page hides its own bar and this one stands in the same 58 points, on the page itself, with the same capsule, icons
// and type (conversation.css .vx-phone-tools). Nothing moves: the capsule leaves the microphone's place free on both bars, and
// one more on its left, where this bar shows where her voice plays. Her words stand once, in the conversation under it. Only
// words the page missed while it was cut off stand here (LightCore/WordsOnce).
/// Talk, Quiet and Listen, as the page's bar shows them, in the page's own place: on the opening screen, while the page is
/// still on its way, and during a call. The chosen one is lit at the tap, with the small turning mark until it is on.
struct ModeCapsule: View {
    let selection: String?
    let ready: Bool
    let settled: Bool
    let tap: (String) -> Void
    var muted = false
    var seen = true  // (false: it can be tapped where a picture shows it)
    let resting: (Bool) -> Bool  // (whether a mode cannot be pressed now, given whether it is the chosen one)
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Namespace private var highlight

    var body: some View {
        HStack(spacing: 0) {
            ForEach(Array(CallSession.modes.enumerated()), id: \.element.id) { place, item in
                let current = item.id == selection
                Button { tap(item.id) } label: {
                    HStack(spacing: 4) {
                        if current && !ready { Waiting() }
                        if seen { Text(item.name).font(Look.type(14, 590)).lineLimit(1).minimumScaleFactor(0.5) } else { Color.clear }
                    }
                    .frame(minWidth: 44, maxWidth: .infinity, minHeight: 44)
                    .foregroundStyle(current ? Look.chatGround : Look.chatInk)
                    .background {
                        if current { Capsule(style: .circular).fill(Look.chatInk).matchedGeometryEffect(id: "mode", in: highlight) }
                    }
                    .overlay(alignment: .leading) {
                        if seen && place > 0 && !current && CallSession.modes[place - 1].id != selection {
                            Look.chatLine.frame(width: 1, height: 16)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .accessibilityIdentifier("voice-" + item.id)
                .accessibilityLabel(item.name)
                .accessibilityValue(current ? (ready ? (muted ? "Muted" : "On") : "Connecting") : "Off")
                .accessibilityHint(current ? "Tap again to turn off voice" : selection == nil ? "Start a voice call" : "Change voice mode")
                .accessibilityAddTraits(current && ready ? [.isSelected] : [])
                .disabled(resting(current))
            }
        }
        .padding(2)
        .modifier(BarGlass(seen: seen))
        .frame(maxWidth: 252)
        .frame(maxWidth: .infinity)
        .animation(reduceMotion ? nil : Look.spring, value: selection)
        .animation(reduceMotion ? nil : Look.spring, value: settled)
    }
}

/// The conversation's screen with nothing in it yet, until the page has drawn itself: no picture of last time fits (LastLook), or
/// this is a paired iPhone's first opening after an update. Bar and message box stand where the page has them (its style sheet's
/// measures), in the look chosen; a tap on a mode, Settings or the box is kept for the page (Paired.swift).
struct FirstLook: View {
    let paired: Paired
    var seen = true  // (false: over the picture of last time, draw only the controls that can change)
    private static var place: some View { Color.clear.frame(width: 44, height: 44).contentShape(Rectangle()) }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 4) {
                Button(action: paired.tapSettings) {
                    if seen { PageIcon.settings.shown } else { Self.place }
                }
                .accessibilityLabel("Settings")
                Color.clear.frame(width: 44, height: 44)
                ModeCapsule(selection: paired.tapped, ready: false, settled: false, tap: paired.tap,
                            seen: seen || paired.tapped != nil) { _ in false }
                Color.clear.frame(width: 44, height: 44)
                Button(action: paired.tapSound) {
                    (paired.chatMuted ? PageIcon.speakerOff : .speaker).shown
                        .foregroundStyle(Look.chatSoft)
                }
                .background { if !seen { Circle().fill(Look.chatGround).frame(width: 30, height: 30) } }
                .accessibilityLabel("Speaker")
                .accessibilityValue(paired.chatMuted ? "Off" : "On")
            }
            .padding(.horizontal, 10)
            .frame(height: 58)
            Spacer(minLength: 0)
            HStack(spacing: 0) {
                Button(action: paired.tapClip) {
                    PageIcon.clip.drawn(16).frame(width: 44, height: 44).opacity(seen ? 1 : 0)
                }
                .accessibilityLabel("Attach files")
                Button(action: paired.tapBox) {
                    Text("What’s on your mind?").font(Look.type(16, grows: false)).foregroundStyle(Look.chatSoft)
                        .lineLimit(1).padding(.leading, 8).opacity(seen ? 1 : 0)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading).contentShape(Rectangle())
                }
                // A press on a picture must never start a recording or raise the keyboard.
                Group {
                    Image(systemName: "face.smiling").frame(width: 44, height: 44)
                    PageIcon.microphone.drawn(16).foregroundStyle(Look.chatGround).frame(width: 44, height: 44)
                        .background(Look.chatInk, in: Circle())
                }
                .opacity(seen ? 0.53 : 0).accessibilityHidden(true)
            }
            .padding(.horizontal, 10).frame(height: 58)
            .modifier(BarGlass(round: 24, seen: seen))
            .padding(.horizontal, 9).padding(.bottom, 9)
        }
        .buttonStyle(PagePress())
        .foregroundStyle(Look.chatInk)
        .background { if seen { Look.chatGround.ignoresSafeArea() } }
    }
}

struct CallBar: View {
    let call: CallSession
    let paired: Paired
    @Binding var settings: Bool
    @Environment(\.scenePhase) private var scene

    /// Nobody talks: each control presses the page's own (Shell.press) and shows what the page says of it.
    private var rests: Bool { call.rests }

    private var status: String {
        if let issue = call.modeIssue { return issue }
        if case .failed(let why) = call.phase { return why }
        if call.phase == .on && !call.mediaReady { return call.line }
        return ""
    }

    private var silent: Bool { rests ? paired.chatMuted : call.soundOff }

    private var modes: some View {
        ModeCapsule(selection: rests ? paired.bar?.waits : call.selection,
                    ready: call.mediaReady && (call.micMuted || !call.mode.isEmpty) && !call.changingMode, settled: call.mediaReady,
                    tap: { mode in if rests { paired.page?.press(.mode(mode)) } else { call.tap(mode) } },
                    muted: !rests && call.micMuted) { current in
            rests ? !current && paired.bar?.pressable == false
                : call.phase == .ending || (!current && (call.phase != .on || call.changingMode))
        }
    }

    var body: some View {
        VStack(spacing: 3) {
            if rests && !paired.barStands {
                // The screen below has controls of its own here.
                Color.clear.frame(height: 58).allowsHitTesting(false)
            } else {
                HStack(spacing: 4) {
                    Button { if rests { paired.page?.press(.settings) } else { settings = true } } label: { PageIcon.settings.shown }
                        .accessibilityLabel("Settings")
                    if rests {
                        Color.clear.frame(width: 44, height: 44)
                    } else {
                        SoundPlace(call: call)  // (as wide as the microphone, so the capsule stays in the middle)
                            .disabled(call.phase != .on)
                    }
                    modes
                    if rests {
                        Color.clear.frame(width: 44, height: 44)
                    } else {
                        Button(action: call.toggleMic) {
                            (call.micMuted ? PageIcon.microphoneOff : .microphone).shown
                                .background(Look.chatInk.opacity(call.heSpeaks && !call.micMuted ? 0.12 : 0), in: Circle())
                        }
                        .foregroundStyle(call.micMuted ? Look.chatSoft : Look.chatInk)
                        .disabled(call.phase == .ending)
                        .accessibilityIdentifier("Mute")
                        .accessibilityAddTraits(call.micMuted ? [.isSelected] : [])
                        .accessibilityLabel(call.micMuted ? "Unmute microphone" : "Mute microphone")
                    }
                    Button { if rests { paired.page?.press(.sound) } else { call.toggleSound() } } label: {
                        (silent ? PageIcon.speakerOff : .speaker).shown
                    }
                    .foregroundStyle(Look.chatSoft)
                    .disabled(!rests && (call.phase == .ending || TestVoice.quiet || CallSession.simulator))
                    .accessibilityIdentifier("Sound off")
                    .accessibilityAddTraits(silent ? [.isSelected] : [])
                    .accessibilityLabel(silent ? "Unmute speaker" : "Mute speaker")
                }
                .buttonStyle(PagePress())
                .foregroundStyle(Look.chatInk)
                .padding(.horizontal, 10)
                .frame(height: 58)
            }
            if !status.isEmpty {
                HStack(spacing: 4) {
                    Text(status).font(Look.type(15, 500))
                        .accessibilityIdentifier("Call status")
                    if case .failed = call.phase {
                        Button(action: call.close) {
                            Image(systemName: "xmark").frame(width: 44, height: 44).contentShape(Rectangle())
                        }
                        .foregroundStyle(Look.chatInk)
                        .accessibilityLabel("Dismiss")
                    }
                }.padding(.horizontal, 14).frame(minHeight: 40)
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 20))
            }
            if scene == .active, call.words.standHere, let words = call.caption.lines.last, !words.isEmpty {
                ScrollView {
                    Text(verbatim: words)
                        .font(Look.type(18, 500))
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: .infinity)
                        .padding(.horizontal, 14).padding(.vertical, 9)
                        .accessibilityIdentifier("Words the page missed")
                }
                .defaultScrollAnchor(.bottom)
                .scrollBounceBehavior(.basedOnSize)
                .frame(maxHeight: 116).fixedSize(horizontal: false, vertical: true)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                .padding(.horizontal, 14)
                .privacySensitive()
            }
        }
    }
}


/// What the bar's controls stand on: Apple's own glass from iOS 26 on, which takes its light from what lies under it and
/// gives way under a finger; before it, the page's own capsule.
private struct BarGlass: ViewModifier {
    var round: CGFloat?  // (its corners; none: a capsule)
    var seen = true
    func body(content: Content) -> some View {
        if !seen {
            content
        } else if #available(iOS 26, *) {
            content.glassEffect(.regular.interactive(), in: round.map { AnyShape(RoundedRectangle(cornerRadius: $0)) } ?? AnyShape(Capsule()))
        } else {
            content.background { PageGlass() }
        }
    }
}

/// The capsule of the page's bar: its glass, its hairline and the shadow that shows only outside it.
private struct PageGlass: View {
    var body: some View {
        ZStack {
            Capsule(style: .circular).inset(by: 6).fill(Look.chatShadow).blur(radius: 5).offset(y: 3)
                .mask { Capsule(style: .circular).inset(by: -16).subtracting(Capsule(style: .circular)) }
            Capsule(style: .circular).fill(Look.chatGlass)
            Capsule(style: .circular).strokeBorder(Look.chatEdge, lineWidth: 1)
        }
    }
}

/// A control that cannot be used keeps its place and its colour, a little fainter; no press changes its shape.
private struct PagePress: ButtonStyle {
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.55 : enabled ? 1 : 0.55)
    }
}

/// The small turning mark beside a mode on its way on, one turn a second, as on the page.
private struct Waiting: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(paused: reduceMotion)) { time in
            PageIcon.waiting.drawn(13)
                .rotationEffect(.degrees(time.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1) * 360))
        }
        .accessibilityHidden(true)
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

    /// The camera is on screen (or, on the Simulator, the picture standing in for it).
    private var looking: Bool {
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
                Spacer().frame(height: paired.canReturn ? 20 : 52)
            }
        }
        .preferredColorScheme(.dark)
        .onAppear(perform: standIn)
        .onChange(of: phase) { _, now in if now == .active { camera = Camera.now() } }  // (back from Settings)
    }

    /// What the camera sees: Apple's own live scanner.
    @ViewBuilder private var lens: some View {
        Scanner(found: take, saw: { seen = $0 }, failed: { camera = .off })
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
        paired.take(link)
    }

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

    /// Request each system choice once. Declining either still allows text chat.
    @MainActor static func askAtSetup() async {
        if Scanner.works && AVCaptureDevice.authorizationStatus(for: .video) == .notDetermined {
            _ = await AVCaptureDevice.requestAccess(for: .video)
        }
        if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
            _ = await AVCaptureDevice.requestAccess(for: .audio)
        }
        Nearby.shared.ask()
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
                if case let .barcode(code) = item, let text = code.payloadStringValue, PhoneLink.isScan(text) {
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
