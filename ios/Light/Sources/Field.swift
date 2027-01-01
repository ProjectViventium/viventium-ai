import SwiftUI
import LightCore
import UIKit

/// The aware field: a fine mesh of triangles laid over what the camera sees, ripples running across it, so the
/// first screen already feels awake.
/// - `window`: where to point the camera. The mesh parts round it like water round a lens, so the camera is clear
///   there, and its edge is lit by the mesh itself (nothing is drawn round it). When the code is found the window
///   glides to the code and wraps it.
/// - `focus`: where a code was found: a bright ripple breaks from it and the field leans in.
/// - `seen`: what the camera picks out now (codes, blocks of text): the field leans toward each, small ripples round it.
/// - `calm`: while the Mac is being reached, the field gathers into a soft glow in the middle, a ping going out from
///   it, as if she were arriving.
/// Drawn in one Canvas, its lines and dots sorted into a few brightness steps (a handful of draws a frame). Still under
/// Reduce Motion.
struct Field: View {
    var focus: CGPoint?
    var seen: [CGPoint] = []
    var calm = false
    var window: CGRect?
    var interactive = false
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var born = Date()
    @State private var found: Date?
    @State private var glide = Glide()
    @GestureState private var finger: CGPoint?
    @State private var trail: [Spark] = []
    @State private var ripple: Spark?

    // TimelineView uses wall time. DragGesture timestamps can use time since boot.
    private struct Spark {
        let point: CGPoint
        let time: Date

        func intensity(at now: Date, duration: Double) -> Double {
            max(0, 1 - max(0, now.timeIntervalSince(time)) / duration)
        }
    }

    // Only the waiting field takes touches. Keep a short, distance-sampled tail, even at 120 Hz.
    private var touch: some Gesture {
        DragGesture(minimumDistance: 0)
            .updating($finger) { value, point, _ in point = value.location }
            .onChanged { value in
                guard !still else { return }
                let here = Spark(point: value.location, time: .now)
                if value.translation == .zero {
                    trail.removeAll(keepingCapacity: true)
                    ripple = here
                }
                if let last = trail.last, hypot(last.point.x - here.point.x, last.point.y - here.point.y) < 9 { return }
                if trail.count == 12 { trail.removeFirst() }
                trail.append(here)
            }
            .onEnded { value in
                guard !still else { return }
                ripple = Spark(point: value.location, time: .now)
            }
    }

    var body: some View {
        TimelineView(.animation(minimumInterval: nil, paused: still)) { timeline in
            Canvas { context, size in
                draw(in: &context, size: size, now: timeline.date)
            }
        }
        .overlay {
            if interactive && !still {
                Color.clear.contentShape(Rectangle()).gesture(touch)
            }
        }
        .allowsHitTesting(interactive && !still)
        .accessibilityHidden(true)
        .onChange(of: still) { _, _ in
            trail.removeAll()
            ripple = nil
        }
        .onChange(of: focus) { _, at in found = at == nil ? nil : Date() }
        .onAppear { glide = Glide(to: window) }
        .onChange(of: window) { _, to in glide = glide.moving(to: to) }
    }

    /// The window between where it was and where it goes, on the settle curve.
    struct Glide {
        var from: CGRect?
        var to: CGRect?
        var since = Date.distantPast

        func at(_ now: Date) -> CGRect? {
            guard let to else { return nil }
            guard let from else { return to }
            let x = min(1, max(0, now.timeIntervalSince(since) / 0.7))
            let k = 1 - pow(1 - x, 4)  // (close to cubic-bezier(.16, 1, .3, 1))
            func mix(_ a: CGFloat, _ b: CGFloat) -> CGFloat { a + (b - a) * k }
            return CGRect(x: mix(from.minX, to.minX), y: mix(from.minY, to.minY),
                          width: mix(from.width, to.width), height: mix(from.height, to.height))
        }

        func moving(to next: CGRect?) -> Glide {
            Glide(from: at(Date()) ?? next, to: next, since: Date())
        }
    }

    private static let steps = 6

    /// How far a point is outside a rounded rectangle (below 0: inside).
    private static func outside(_ p: CGPoint, _ r: CGRect, corner: CGFloat) -> CGFloat {
        let qx = abs(p.x - r.midX) - r.width / 2 + corner
        let qy = abs(p.y - r.midY) - r.height / 2 + corner
        return hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - corner
    }

    private func draw(in context: inout GraphicsContext, size: CGSize, now: Date) {
        guard size.width > 1, size.height > 1 else { return }
        let t = still ? 0 : now.timeIntervalSince(born) * (interactive ? 1.68 : calm ? 1.35 : 1)
        let gap: CGFloat = calm ? 30 : 26
        let rise = gap * 0.866  // (rows of equal triangles)
        let columns = Int(size.width / gap) + 3
        let rows = Int(size.height / rise) + 3
        let wide = max(size.width, size.height)
        let lens = glide.at(now)
        // (the field's own centre drifts a little, so it never looks like a still pattern)
        let centre = CGPoint(x: size.width * (0.5 + (calm ? 0.0 : 0.16) * sin(t * 0.21)),
                             y: size.height * (calm ? 0.5 : 0.46) + size.height * (calm ? 0.0 : 0.1) * cos(t * 0.17))
        let since = found.map { now.timeIntervalSince($0) } ?? .infinity
        let burst = max(0, 1 - since / 1.6)  // (the ripple from a found code, gone in 1.6 s)
        let ping = calm ? (t.truncatingRemainder(dividingBy: 2.6)) / 2.6 : 0  // (0 to 1: the listening ring's age)

        // The scanner always draws light over the lens. On pearl the same ripples need ink.
        let pearl = calm && scheme == .light
        let sea = pearl ? Color(red: 0.08, green: 0.49, blue: 0.44) : Color(red: 0.32, green: 0.94, blue: 0.85)
        let ice = Color(red: 0.55, green: 0.81, blue: 1)
        let amplitude = ripple?.intensity(at: now, duration: 1.1) ?? 0
        let radius = (1 - amplitude) * min(480, wide * 0.56)
        var sparks = trail.compactMap { spot -> (CGPoint, Double)? in
            let power = spot.intensity(at: now, duration: 0.48)
            return power > 0 ? (spot.point, power) : nil
        }
        if !still, let finger { sparks.append((finger, 1)) }
        let active = interactive || amplitude > 0 || !sparks.isEmpty
        var energy = [Double](repeating: 0, count: active ? columns * rows : 0)
        var points = [CGPoint](repeating: .zero, count: columns * rows)
        var light = [Double](repeating: 0, count: columns * rows)
        for row in 0 ..< rows {
            for column in 0 ..< columns {
                let rest = CGPoint(x: CGFloat(column) * gap - gap + (row % 2 == 1 ? gap / 2 : 0),
                                   y: CGFloat(row) * rise - rise)
                var dx = rest.x - centre.x, dy = rest.y - centre.y
                let d = max(1, sqrt(dx * dx + dy * dy))
                dx /= d; dy /= d
                let phase = Double(d) / (calm ? 52 : 38) - t * 2.2
                let wave = sin(phase)
                var push = CGFloat(wave) * (calm ? 2.6 : 5)
                var glow = 0.13 + 0.4 * pow((wave + 1) / 2, 4) * (0.45 + 0.55 * exp(-Double(d) / Double(wide * 0.55)))
                if !calm {  // (and slow, wide waves rolling across the whole scene while it looks)
                    let sweep = sin(Double(rest.x * 0.55 + rest.y) / 96 - t * 1.25)
                    push += CGFloat(sweep) * 2.5
                    glow += 0.22 * pow((sweep + 1) / 2, 6)
                }
                if calm {
                    let ring = Double(wide) * 0.75 * ping
                    let on = exp(-pow((Double(d) - ring) / 34, 2)) * (1 - ping)
                    if interactive {
                        energy[row * columns + column] = on * 0.5
                    }
                    push += CGFloat(on) * 5
                    glow += on * 0.45
                    let pull = exp(-Double(d) / Double(wide * 0.3)) * (0.7 + 0.3 * sin(t * 1.6))  // (drawn in)
                    push -= CGFloat(pull) * 16
                    glow += pull * 0.3
                }
                var at = CGPoint(x: rest.x + dx * push, y: rest.y + dy * push)
                if burst > 0, let focus {
                    var fx = rest.x - focus.x, fy = rest.y - focus.y
                    let fd = max(1, sqrt(fx * fx + fy * fy))
                    fx /= fd; fy /= fd
                    let ring = since * 520
                    let on = exp(-pow((Double(fd) - ring) / 30, 2)) * burst
                    let near = exp(-Double(fd) / 90) * burst  // (the field leans in where the code is)
                    at.x += fx * CGFloat(on * 9) - fx * CGFloat(near * 6)
                    at.y += fy * CGFloat(on * 9) - fy * CGFloat(near * 6)
                    glow += on * 0.9 + near * 0.5
                }
                for spot in seen {  // (what the camera picks out: leaned toward, small ripples round it)
                    var sx = rest.x - spot.x, sy = rest.y - spot.y
                    let sd = max(1, sqrt(sx * sx + sy * sy))
                    sx /= sd; sy /= sd
                    let near = exp(-Double(sd) / 70)
                    let ripple = sin(Double(sd) / 14 - t * 5) * near
                    at.x += sx * CGFloat(ripple * 3 - near * 4)
                    at.y += sy * CGFloat(ripple * 3 - near * 4)
                    glow += near * 0.3 + max(0, ripple) * 0.2
                }
                if let lens {  // (the mesh parts round the window; its edge catches the light)
                    let corner = min(lens.width, lens.height) * 0.14
                    let out = Self.outside(at, lens, corner: corner)
                    var lx = at.x - lens.midX, ly = at.y - lens.midY
                    let ld = max(1, sqrt(lx * lx + ly * ly))
                    lx /= ld; ly /= ld
                    let bend = 14 * exp(-Double(max(0, out)) / 34)  // (pushed out, most at the edge)
                    at.x += lx * CGFloat(bend); at.y += ly * CGFloat(bend)
                    let edge = exp(-pow(Double(out - 10) / 16, 2))
                    let breath = 0.75 + 0.25 * sin(t * 1.3)
                    glow = glow * min(1, max(0, Double(out + 4) / 22)) + edge * 0.5 * breath
                }
                if active {
                    var power = 0.0
                    if amplitude > 0, let ripple {
                        let x = rest.x - ripple.point.x, y = rest.y - ripple.point.y
                        let distance = max(1, sqrt(x * x + y * y))
                        let crest = (distance - radius) / 30
                        power = exp(-crest * crest) * amplitude
                        at.x += x / distance * power * 12
                        at.y += y / distance * power * 12
                    }
                    for (spot, strength) in sparks {
                        let x = rest.x - spot.x, y = rest.y - spot.y
                        let near = max(0, 1 - (x * x + y * y) / (89 * 89))
                        power = max(power, strength * near * near)
                    }
                    let index = row * columns + column
                    energy[index] = max(energy[index], power)
                    glow += power * 0.84
                }
                // (quiet toward the edges of the screen, where the words are)
                let ex = min(at.x, size.width - at.x) / (size.width * 0.18)
                let ey = min(at.y, size.height - at.y) / (size.height * 0.16)
                let fade = Double(min(1, max(0, min(ex, ey))))
                points[row * columns + column] = at
                light[row * columns + column] = min(1, glow * (0.25 + 0.75 * fade))
            }
        }

        var lit = [Path](repeating: Path(), count: Self.steps)
        var lines = [Path](repeating: Path(), count: Self.steps)
        var dots = [Path](repeating: Path(), count: Self.steps)
        func step(_ value: Double) -> Int { min(Self.steps - 1, Int(value * Double(Self.steps) / 0.66)) }
        func link(_ a: Int, _ b: Int) {
            let level = step(min(light[a], light[b]))
            guard level > 0 else { return }
            lines[level].move(to: points[a])
            lines[level].addLine(to: points[b])
            if active {
                let intensity = step(min(energy[a], energy[b]))
                if intensity > 0 {
                    lit[intensity].move(to: points[a])
                    lit[intensity].addLine(to: points[b])
                }
            }
        }
        for row in 0 ..< rows {
            for column in 0 ..< columns {
                let here = row * columns + column
                if column + 1 < columns { link(here, here + 1) }
                if row + 1 < rows {  // (down to the two points below: equal triangles)
                    let below = here + columns
                    if row % 2 == 0 {
                        if column > 0 { link(here, below - 1) }
                        link(here, below)
                    } else {
                        link(here, below)
                        if column + 1 < columns { link(here, below + 1) }
                    }
                }
                let level = step(light[here])
                guard level > 0 else { continue }
                let p = points[here]
                let r = 0.7 + 1.5 * light[here]
                dots[level].addEllipse(in: CGRect(x: p.x - r, y: p.y - r, width: r * 2, height: r * 2))
            }
        }
        context.blendMode = pearl ? .normal : .plusLighter
        if calm {  // (her glow in the middle, breathing)
            let r = wide * (interactive ? 0.30 : 0.24) * (1 + 0.06 * sin(t * 1.6))
            let colors: [Color] = interactive
                ? [Look.on.opacity(0.24), sea.opacity(0.13), ice.opacity(0.065), .clear]
                : [Look.on.opacity(0.2), Look.on.opacity(0.05), .clear]
            context.fill(Path(ellipseIn: CGRect(x: centre.x - r, y: centre.y - r, width: r * 2, height: r * 2)),
                         with: .radialGradient(Gradient(colors: colors),
                                               center: centre, startRadius: 0, endRadius: r))
        }
        if window != nil {  // (over the camera: a soft dark edge under the light, so it reads on a bright screen too)
            var shade = context
            shade.blendMode = .normal
            for level in 2 ..< Self.steps {
                let strength = Double(level) / Double(Self.steps - 1)
                shade.stroke(lines[level], with: .color(.black.opacity(0.06 + 0.16 * strength)), lineWidth: 2)
                shade.stroke(dots[level], with: .color(.black.opacity(0.1 + 0.2 * strength)), lineWidth: 1.6)
            }
        }
        if active {
            for (point, strength) in sparks {
                let r = 52 * strength
                let halo = Gradient(colors: [Look.on.opacity(0.46 * strength), ice.opacity(0.1 * strength), .clear])
                context.fill(Path(ellipseIn: CGRect(x: point.x - r, y: point.y - r, width: 2 * r, height: 2 * r)),
                             with: .radialGradient(halo, center: point, startRadius: 0, endRadius: r))
            }
            for level in 1 ..< Self.steps {
                let strength = Double(level) / Double(Self.steps - 1)
                context.stroke(lit[level], with: .color(sea.opacity(0.14 * strength)), lineWidth: 5)
                context.stroke(lit[level], with: .color(sea.opacity(0.78 * strength)), lineWidth: 1.2)
            }
        }
        for level in 1 ..< Self.steps {
            let strength = Double(level) / Double(Self.steps - 1)
            context.stroke(lines[level], with: .color((pearl ? Look.ink : Look.text).opacity(0.04 + 0.24 * strength)), lineWidth: 0.6)
            context.fill(dots[level], with: .color((pearl ? Look.ink : Look.on).opacity(0.14 + 0.72 * strength)))
        }
    }
}

/// While connecting without a page of last time. A paired iPhone shows its ordinary screen (FirstLook), where a tap counts at
/// once and is done when the page is there; after a scan the mark alone stands in the field's glow. An ordinary connect says
/// nothing; a wait that has become one is said, for a paired iPhone with the page's three modes in their own place. If the Mac
/// is unreachable, show the connection state and possible actions while retrying automatically.
struct Reaching: View {
    let paired: Paired
    private var needsLocalNetwork: Bool { paired.localNetworkOff }
    private var miss: String {  // (the phone's own error, for a Debug build's UI test only)
        ""
    }

    @State private var long = false  // (this connect has taken long enough to be said)
    @Environment(\.scenePhase) private var phase
    private var told: Bool { long || needsLocalNetwork || paired.missed > 0 || paired.problem != nil }
    private var plain: Bool { !paired.pendingScan && !told }
    private var retrying: Bool {
        phase == .active && !needsLocalNetwork && paired.problem == .unreachable
    }

    private var title: String {
        needsLocalNetwork ? "Local Network is off" : paired.missed > 0 ? "Waiting for your Mac" : "Finding your Mac"
    }

    /// The phone cannot tell a Mac that is off from one on another network, so the sentence holds for both. Its own
    /// network it knows.
    static func waiting(network: String, away: Bool) -> String {
        network == "no network" ? "This iPhone has no network. I’ll reconnect as soon as it does."
            : away ? "I’ll reconnect as soon as your Mac is on, with Viventium AI open."
            : "I’ll reconnect as soon as your Mac is on, with Viventium AI open, and both are on your home network."
    }

    private var line: String? {
        needsLocalNetwork ? "Turn on Local Network for Viventium AI in Settings, and it connects on its own."
            : paired.missed > 0 ? Self.waiting(network: paired.network, away: comesFromAway) : nil
    }

    /// Whether this iPhone reaches its Mac from anywhere: through the relay, or the way they set up themselves.
    private var comesFromAway: Bool {
        paired.away != nil || paired.address.map { PeerRoute.atOnce(origin: $0, scanned: paired.scanned, root: paired.root) } == true
    }

    var body: some View {
        ZStack {
            if plain { FirstLook(paired: paired) } else { notice }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("viv-reaching")
        .accessibilityValue(miss)
        .task {
            // (a paired phone keeps its message box and Settings meanwhile)
            try? await Task.sleep(for: .milliseconds(paired.pendingScan ? 2500 : 8000))
            if !Task.isCancelled { long = true }
        }
        .onChange(of: Nearby.shared.endpoints) { old, new in
            guard retrying, let home = paired.address,
                  new.subtracting(old).contains(where: {
                      PeerRoute.recognizes($0, origin: home, scanned: paired.scanned, root: paired.root)
                  }) else { return }
            paired.retry()
        }
        .onChange(of: needsLocalNetwork) { _, blocked in
            if !blocked && retrying { paired.retry() }
        }
        // A retry clock belongs to one failure. A foreground or discovery event
        // can end the wait early without starting a second connection.
        .task(id: retrying ? paired.missed : nil) {
            guard retrying else { return }
            let missed = paired.missed
            let cap = paired.address?.host?.hasSuffix(".local") == true ? 2500 : 8000
            let delay = min(cap, 350 << min(5, max(0, missed - 1)))
            do { try await Task.sleep(for: .milliseconds(delay)) } catch { return }
            guard !Task.isCancelled, retrying, missed == paired.missed else { return }
            paired.retry()
        }
    }

    private var notice: some View {
        Notice(title: title, line: line, interactive: true, quiet: !told) {
            if needsLocalNetwork {
                Button("Open Settings") {
                    if let settings = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(settings) }
                }
                .buttonStyle(Pill())
            }
            if told && (!paired.pendingScan || paired.missed > 0) {  // (a first scan too, once its Mac has not answered: nothing else leads on)
                Button("Scan a new code") { paired.startScan() }
                    .buttonStyle(Pill(main: false))
            }
        }
        .overlay(alignment: .top) {
            // (the places of the page's bar: LightApp's CallBar and the page's own .vx-phone-tools)
            HStack(spacing: 4) {
                Color.clear.frame(width: 92, height: 44)
                if (paired.problem == nil || paired.problem == .unreachable) && !needsLocalNetwork && !paired.pendingScan {
                    ModeCapsule(selection: paired.tapped, ready: false, settled: false, tap: paired.tap) { _ in false }
                } else {
                    Spacer(minLength: 0)
                }
                Color.clear.frame(width: 92, height: 44)
            }
            .padding(.horizontal, 10)
            .frame(height: 58)
        }
    }
}

/// Every message of the app, in one shape: her calm field, her mark in its glow, the title, one line, and what to do
/// (the main action first, a quieter one under it). The words change in place; the screen never goes blank.
struct Notice<Actions: View>: View {
    let title: String
    let line: String?
    var interactive = false
    var quiet = false  // (the words wait: only the field and her mark)
    @ViewBuilder let actions: Actions
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var breathe = false
    @State private var shown = false

    // The same render and light treatment as the mark on the Mac's pearl page.
    @ViewBuilder private var mark: some View {
        let glass = Image("Glass").resizable().scaledToFit()
        if scheme == .light { glass.colorInvert().hueRotation(.degrees(180)).contrast(1.35) }
        else { glass }
    }

    var body: some View {
        let ground = scheme == .dark ? Look.page : Look.pearl
        ZStack {
            ground.ignoresSafeArea()
            Field(calm: true, interactive: interactive)
                .ignoresSafeArea()
                .overlay {
                    mark
                        .frame(width: 96, height: 96)
                        .shadow(color: .mint.opacity(interactive ? (breathe ? 0.36 : 0.14) : 0), radius: 14)
                        .opacity(breathe ? 1 : 0.84)
                        .animation(still ? nil : .easeInOut(duration: 1.4).repeatForever(autoreverses: true), value: breathe)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
            LinearGradient(colors: [.clear, ground.opacity(0.72), ground.opacity(0.9)],  // (the words stand clear)
                           startPoint: UnitPoint(x: 0.5, y: 0.52), endPoint: .bottom)
                .ignoresSafeArea()
                .allowsHitTesting(false)
            VStack(spacing: 0) {
                Spacer()
                VStack(spacing: 10) {
                    Text(title)
                        .font(Look.type(24, 620))
                        .tracking(-0.8)
                        .foregroundStyle(scheme == .dark ? Look.text : Look.ink)
                        .multilineTextAlignment(.center)
                        .accessibilityAddTraits(.isHeader)
                    if let line {
                        Text(line)
                            .font(Look.type(15))
                            .foregroundStyle(scheme == .dark ? Look.soft : Look.chatSoft)
                            .multilineTextAlignment(.center)
                            .lineSpacing(2)
                    }
                }
                .padding(.horizontal, 36)
                .allowsHitTesting(false)
                // Replace the text in place. Crossfading two differently
                // sized messages draws the old title over the new hint.
                .transaction { $0.animation = nil }
                VStack(spacing: 10) { actions }
                    .padding(.top, 26)
                Spacer().frame(height: 44)
            }
            .opacity(shown && !quiet ? 1 : 0)
            .offset(y: (shown && !quiet) || still ? 0 : 10)
            .animation(still ? nil : Look.settle, value: quiet)
            .accessibilityHidden(quiet)
        }
        .onAppear {
            breathe = !still
            withAnimation(still ? nil : Look.settle) { shown = true }
        }
        .onChange(of: still) { _, reduced in
            breathe = !reduced
        }
    }
}

/// One quiet confirmation over the centre of the toolbar. The chat is
/// immediately usable. Brief transport updates never replay the arrival. Where nothing was paired (stood), nobody waited for
/// anything: said only when the Mac was away for a while.
struct Arrival: View {
    let ready: Bool
    let stood: Bool
    let quiet: Bool
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var seen = false
    @State private var lost: ContinuousClock.Instant?
    @State private var label: String?

    var body: some View {
        ZStack {
            if let label, ready, !quiet {
                HStack(spacing: 6) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundStyle(Color.mint)
                        .shadow(color: .mint.opacity(0.52), radius: 5)
                        .accessibilityHidden(true)
                    Text(label).font(.subheadline.weight(.semibold)).lineLimit(1)
                }
                .foregroundStyle(.white)
                .padding(.horizontal, 14).frame(height: 36)
                .background(LinearGradient(colors: [Color(red: 0.07, green: 0.22, blue: 0.23), Look.page],
                                           startPoint: .topLeading, endPoint: .bottomTrailing), in: Capsule())
                .overlay(Capsule().strokeBorder(.mint.opacity(0.50), lineWidth: 0.75))
                .shadow(color: .mint.opacity(0.24), radius: 12, y: 3)
                .accessibilityIdentifier("connection-ready")
                .transition(still ? .identity : .asymmetric(insertion: .scale(scale: 0.83).combined(with: .opacity),
                                                           removal: .opacity))
            }
        }
        .padding(.top, 60)
        .allowsHitTesting(false)
        .task(id: ready) {
            guard ready else {
                label = nil
                lost = .now
                return
            }
            let returning = seen
            seen = true
            let least: Duration = stood ? .seconds(8) : returning ? .milliseconds(650) : .zero
            guard !quiet, (lost?.duration(to: .now) ?? .zero) >= least else { return }
            withAnimation(still ? nil : .spring(duration: 0.32, bounce: 0.26)) {
                label = returning ? "Back online" : "Connected"
            }
            do { try await Task.sleep(for: .milliseconds(1250)) } catch { return }
            withAnimation(still ? nil : .easeOut(duration: 0.19)) { label = nil }
        }
        .onChange(of: quiet) { _, quiet in if quiet { label = nil } }
    }
}
