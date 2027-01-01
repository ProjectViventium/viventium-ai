// Viventium's one small native program: the mark in the menu bar and its panel, the window that says what is happening
// while she starts or sets up, and (started with --keep, by launchd, when Viventium starts with this Mac) the keeper that
// runs `./vx keep` every two minutes (while none runs, the copy that is open does). One file, AppKit only. vx builds it
// once, as the app "Viventium AI" in your Applications folder, and starts it with the project folder. It knows nothing
// about Viventium's parts: it reads `./vx status`, runs `./vx up` / `./vx down`, asks `./vx settings menu` what its panel
// shows and changes it there, and starts a subscription's own sign-in with `./vx subscriptions NAME`, as you would.
//
// Opening the app starts Viventium:
// opened like any app (Applications, Launchpad, Spotlight, the Dock), it starts her when she rests, and sets her up the
// first time, saying only what the moment needs in a small glass window, then opens her page; while she runs, it only
// opens the page. Quit stops her; opening it again starts her. No terminal, ever, after the first command.
//
// The menu bar mark opens a panel with icon controls. The first greeting can point to those controls.
//
// Why an app, and why the keeper lives here: macOS lets no background program read Documents, Desktop or Downloads
// until you allow that program by name. launchd running /bin/bash on ./vx there just fails ("Operation not
// permitted") and nobody is asked; an app is asked for properly, once, and everything it starts is allowed with it.
import AppKit
import Darwin
import Network

let firstLine = Date()  // (this app's own first moment: Opening)
let given = CommandLine.arguments.count > 1 && !CommandLine.arguments[1].hasPrefix("-") ? CommandLine.arguments[1] : nil
let built = Bundle.main.object(forInfoDictionaryKey: "ViventiumRoot") as? String
let appSource = Bundle.main.object(forInfoDictionaryKey: "ViventiumSource") as? String ?? ""
let packaged = Bundle.main.object(forInfoDictionaryKey: "ViventiumPackaged") as? Bool == true
// (--act is a check's click with no screen, and each --...-dry a check's run with stand-ins, made on an unpackaged build
// only: his app, packaged, refuses every one here, before it reads its home, its folder or its state, so no saved
// mode, no keep mark, no moment marked asked and no voice comes of one)
if packaged, let check = CommandLine.arguments.first(where: { $0 == "--act" || ($0.hasPrefix("--") && $0.hasSuffix("-dry")) }) {
    print(check == "--act" ? "--act refused: a packaged app takes no check clicks (an unpackaged build runs them)"
          : "\(check) refused: a packaged app takes no check runs (an unpackaged build runs them)")
    exit(2)
}
// Which Viventium this app is (typed, written by vx into its Info.plist): "dev", the copy that is always a new user's
// experience, shows a small DEV mark on her logo; absent or anything else is his own.
let instance = Bundle.main.object(forInfoDictionaryKey: "ViventiumInstance") as? String ?? "live"
let home = FileManager.default.homeDirectoryForCurrentUser
let installed = home.appendingPathComponent(".viventium-light", isDirectory: true)
let root = packaged ? installed.path : [given, built].compactMap { $0 }.first {
    FileManager.default.isExecutableFile(atPath: "\($0)/vx")
}
    ?? FileManager.default.currentDirectoryPath
// Opened by a person (Finder, Launchpad, Spotlight, the Dock), not started by vx or launchd: it opens her, then goes.
let opened = given == nil && !CommandLine.arguments.contains(where: { $0.hasPrefix("--") })
let openNote = Notification.Name("ai.viventium.light.open")  // (a running mark is asked to open her: one app, one mark)
// The dev copy's own parts (its Info.plist's ViventiumInstanceFile, kept by tools/bench/dev): the vx that acts on it alone,
// its page, its logs, its folder, how it starts and stops. The dev app never runs the checkout's vx, never opens port 3400
// and never reads or writes <root>/logs: those are his live Light's.
struct InstanceParts: Equatable {
    let vx: String, page: String, logs: String, folder: String
    let start: [String]?, stop: [String]?
    var voice: String? = nil  // (where its voice in the menu bar goes: a bench's files; never this Mac's own devices)
}

func instanceParts(file path: String?) -> InstanceParts? {
    guard let path, let data = FileManager.default.contents(atPath: path),
          let found = try? JSONSerialization.jsonObject(with: data) as? [String: Any], found["kind"] as? String == "dev",
          let vx = found["vx"] as? String, let page = found["page"] as? String,
          let logs = found["logs"] as? String, let folder = found["folder"] as? String,
          !vx.isEmpty, !page.isEmpty, !logs.isEmpty, !folder.isEmpty else { return nil }
    let words = { (key: String) in (found[key] as? [String]).flatMap { $0.isEmpty ? nil : $0 } }
    return InstanceParts(vx: vx, page: page, logs: logs, folder: folder, start: words("start"), stop: words("stop"),
                         voice: found["voice"] as? String)
}

let parts = instance == "dev" ? instanceParts(file: Bundle.main.object(forInfoDictionaryKey: "ViventiumInstanceFile") as? String) : nil
let openNoteObject: String? = parts?.folder ?? root  // (this installation's own: another Viventium's app is never asked)
/// What two copies of this installation's app say to each other (Bar.copySaid), by a note of its own: an older app, which
/// takes every openNote as a person's open, does not hear it.
let copiesNote = Notification.Name("ai.viventium.light.copies")
func tell(_ said: [String: Any]) {
    DistributedNotificationCenter.default().postNotificationName(copiesNote, object: openNoteObject, userInfo: said, deliverImmediately: true)
}
let page = parts?.page ?? (instance == "dev" ? "http://127.0.0.1:3700"  // (the dev copy never opens his page, even unset)
    // (the installed app: vx's own port, always. One set in the person's own session is another program's, and vx never takes it)
    : "http://localhost:\(packaged ? "3400" : ProcessInfo.processInfo.environment["UI_PORT"] ?? "3400")")
let keepArgument = CommandLine.arguments.contains("--keep")
let privacy = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders")!
// Whether macOS let the keeper in, for the settings page to say (outside the project: it must be writable when blocked).
let keptFile = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
    instance == "dev" ? "Library/Application Support/Viventium Light Dev/keep.json" : "Library/Application Support/Viventium Light/keep.json")
let updateMarker = CommandLine.arguments.contains("--update-dry") || CommandLine.arguments.contains("--quit-dry")
    ? URL(fileURLWithPath: root).appendingPathComponent("update-relaunch")
    : keptFile.deletingLastPathComponent().appendingPathComponent("update-relaunch")
// Static values initialize on first use: --icon never reads the home marker. The mark is read once, whole, on the
// first use of any of them, so a value first used after the relaunch has taken the mark still says what it said.
enum UpdateLaunch {
    private static let said: [Substring] = packaged || CommandLine.arguments.contains("--update-dry")
        ? (try? String(contentsOf: updateMarker, encoding: .utf8))?.split(whereSeparator: \.isNewline) ?? [] : []
    static let relaunch = said.first == "relaunch"
    static let keep = keepArgument || (relaunch && said.contains("keep"))
    // A window a person had open (Connect, while not signed in yet) comes back after the relaunch. An older release put
    // its update in seconds after a person's open, before her window was there, and said none was open: she then ran with
    // nothing on screen. No page of hers up yet, in a copy that is not macOS's login copy, is that person still waiting.
    // Only once she has answered here: setup a person closed before signing in never comes back with an update.
    static let open = relaunch && (said.contains("open")
        || (!keep && here(".first-ready") && URL(string: page).flatMap { WorkspaceListener.current($0) } == nil))
}
/// The mark an install leaves for the relaunched copy: its role, and whether a person's window was open.
func relaunchMarker(keep: Bool, window: Bool) -> String { "relaunch\n" + (keep ? "keep\n" : "") + (window ? "open\n" : "") }
/// A relaunch takes its mark once, as it starts: what it said, then the mark goes (a later open is an ordinary one).
func takeRelaunchMark() -> (relaunch: Bool, open: Bool) {
    let mark = (relaunch: UpdateLaunch.relaunch, open: UpdateLaunch.open)
    if mark.relaunch { try? FileManager.default.removeItem(at: updateMarker) }
    return mark
}
func noteRelaunch(window: Bool) { note(window ? "update relaunch: her window comes back" : "update relaunch: no window was open") }
var updateRelaunch: Bool { UpdateLaunch.relaunch }
var keeping: Bool { UpdateLaunch.keep }
/// Her window in front, under her own name. When this app lived in the menu bar alone a moment before, macOS leaves the
/// last app's name and menus at the top of the screen until another app comes forward first: the Dock does, for a moment.
/// The Dock is handed the app's own picture too: after an update it goes on showing the one it had saved.
func comeForward() {
    NSApp.activate(ignoringOtherApps: true)
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
        guard NSApp.activationPolicy() == .regular else { return }
        if let picture = Bundle.main.url(forResource: "AppIcon", withExtension: "icns") {
            NSApp.applicationIconImage = NSImage(contentsOf: picture)
        }
        guard NSApp.isActive, NSWorkspace.shared.menuBarOwningApplication?.processIdentifier != getpid() else { return }
        NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.dock").first?.activate(options: [])
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { NSApp.activate(ignoringOtherApps: true) }
    }
}
/// The app web pages open in.
func browser() -> String? {
    URL(string: "https://example.com").flatMap { NSWorkspace.shared.urlForApplication(toOpen: $0) }.flatMap { Bundle(url: $0)?.bundleIdentifier }  // (Safari has two paths)
}
/// It is the app in front: a person who has gone on to other work is not called back.
func browserInFront() -> Bool {
    guard let front = NSWorkspace.shared.frontmostApplication?.bundleIdentifier else { return false }
    return browser() == front
}
/// Its windows on the screen: one that only starts is the app in front for some seconds with none. (macOS lists the windows without a
/// question: no name is asked for.)
func browserWindows() -> Set<Int> {
    windowsShown(browser().map { Set(NSRunningApplication.runningApplications(withBundleIdentifier: $0).map(\.processIdentifier)) } ?? [])
}
func windowsShown(_ apps: Set<pid_t>) -> Set<Int> {
    let shown = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
    return Set(shown.compactMap { one in
        guard let app = one[kCGWindowOwnerPID as String] as? pid_t, apps.contains(app), one[kCGWindowLayer as String] as? Int == 0,
              let bounds = one[kCGWindowBounds as String] as? NSDictionary, let frame = CGRect(dictionaryRepresentation: bounds),
              frame.width > 200, frame.height > 200 else { return nil }
        return one[kCGWindowNumber as String] as? Int
    })
}
/// Another app that opens web pages is in front with a window of its own: the page was handed on to it.
func anotherBrowserShows() -> Bool {
    guard let page = URL(string: "https://example.com"), let front = NSWorkspace.shared.frontmostApplication, front.processIdentifier != getpid(),
          let at = front.bundleURL?.standardizedFileURL, NSWorkspace.shared.urlsForApplications(toOpen: page).contains(where: { $0.standardizedFileURL == at })
    else { return false }
    return !windowsShown([front.processIdentifier]).isEmpty
}
/// What this app shows a person right now, for an update relaunch to bring back (set by the menu bar).
var windowShown: () -> Bool = { false }
/// Her window closed (set by the menu bar: a copy started only to show it, with no mark, goes then).
var workspaceClosed: () -> Void = {}
var workspaceWhole: () -> Void = {}  // (her page, made ahead behind its window, is there now)
var workspaceEndsApp: () -> Bool = { false }  // (this copy is only that window, and ends with it)
/// Whether an install must wait: a start this app made, or a sign-in, is under way (set by the menu bar).
var installWaits: () -> Bool = { false }
/// What stands typed in her page and was not sent: a number that changes with it, never the words; 0 for nothing (set by the
/// menu bar).
var typedNotSent: (@escaping (Int) -> Void) -> Void = { $0(0) }
func updateRelaunchData(opening: Bool = false) -> Data {
    let keepRole = keeping || vx(["autostart"]).said.contains("autostart: on")
    let shown = opening || windowShown()  // (the copy that opens her: her window is what the person is waiting for)
    note(shown ? "update installs: her window is open" : "update installs: no window open")
    return Data(relaunchMarker(keep: keepRole, window: shown).utf8)
}
var installingApp = false
/// Another copy of this app puts an update in right now (its mark is a minute old at most): a quit asked of this copy
/// then is the update's, not a person's. It goes at once and she runs on.
func updateGoesIn() -> Bool {
    let at = (try? FileManager.default.attributesOfItem(atPath: updateMarker.path))?[.modificationDate] as? Date
    return at.map { abs($0.timeIntervalSinceNow) < 60 } ?? false
}
let adoptingOpen = CommandLine.arguments.contains("--adopt-open")
let updatesOnOpen = CommandLine.arguments.contains("--update-on-open")
// Started by a person's open that goes once she is up: her window is this copy's to open, as it stays (openConversation).
let pageOnOpen = CommandLine.arguments.contains("--page")
// Finder and the login item both start the signed app without the shell that built it.
let appHome = instance == "live" && root == built ? Bundle.main.object(forInfoDictionaryKey: "ViventiumDataHome") as? String : nil
let appState = Bundle.main.object(forInfoDictionaryKey: "ViventiumState") as? String
let fixedHome = packaged ? root + "-home" : appHome.flatMap { $0.hasPrefix("/") ? $0 : nil }
let fixedState = !packaged && fixedHome != nil ? appState.flatMap { $0.hasPrefix("/") ? $0 : nil } : nil
let dataHome = fixedHome ?? URL(fileURLWithPath: ProcessInfo.processInfo.environment["VX_HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? root).path
// Native adapter for core.paths; bootstrap must work before Python is installed.
func dataPath(_ relative: String) -> String {
    let pieces = relative.split(separator: "/", maxSplits: 1).map(String.init)
    let key = ["state": "VX_STATE"][pieces[0]]  // (never VX_LOGS: a run's own log lines, core/paths.py)
    let base = key.flatMap { fixedHome != nil ? fixedState : ProcessInfo.processInfo.environment[$0] }.flatMap { $0.isEmpty ? nil : $0 } ?? "\(dataHome)/\(pieces[0])"
    return base + (pieces.count > 1 ? "/" + pieces[1] : "")
}
// The dev copy's own folder holds its state and logs; otherwise her fixed data home (core.paths).
func ownPath(_ relative: String) -> String { parts.map { "\($0.folder)/\(relative)" } ?? dataPath(relative) }
let logs = parts?.logs ?? dataPath("logs")
func here(_ name: String) -> Bool { FileManager.default.fileExists(atPath: "\(logs)/\(name)") }
// (--act: a click done without a screen; what it would open is printed, and its change is made at once)
let dry = CommandLine.arguments.contains("--act") || CommandLine.arguments.contains("--stop-dry")

// MARK: - Mac workspace
// One window on the page this Mac serves. The web process owns conversation state. Its one native
// message changes appearance only. File selection, links and microphone use WebKit's delegates.
import WebKit

/// A local URL identifies a site, not the program currently serving it. Only reuse a choice for
/// the same UI listener from navigation through capture. vx records its group, start time and name.
struct WorkspaceListener: Equatable {
    let pid: pid_t
    let started: Date
    let socketID: UInt64

    static func current(_ url: URL) -> Self? {
        guard let port = url.port, (1024...65535).contains(port),
              let text = try? String(contentsOfFile: "\(logs)/ui.pid", encoding: .utf8),
              let group = pid_t(text.trimmingCharacters(in: .whitespacesAndNewlines)), group > 1,
              getpgid(group) == group, let start = processStarted(group),
              let record = try? String(contentsOfFile: "\(logs)/launched/\(group)", encoding: .utf8),
              isUI(record, started: start), url.host == "127.0.0.1" || (url.host == "localhost" && ipv6Free(port))
        else { return nil }
        var pids = [pid_t](repeating: 0, count: 32)
        let size = Int32(pids.count * MemoryLayout<pid_t>.stride)
        let bytes = proc_listpids(UInt32(PROC_PGRP_ONLY), UInt32(group), &pids, size)
        guard bytes > 0, bytes < size else { return nil }
        for pid in pids.prefix(Int(bytes) / MemoryLayout<pid_t>.stride) where pid > 1 && getpgid(pid) == group {
            guard let born = processStarted(pid), let socketID = listening(pid, port: port),
                  processStarted(pid) == born, processStarted(group) == start else { continue }
            return Self(pid: pid, started: born, socketID: socketID)
        }
        return nil
    }

    static func isUI(_ record: String, started: Date) -> Bool {
        let fields = record.components(separatedBy: "\n")
        guard fields.count >= 3, fields[0] == "ui", fields[2] == "next" else { return false }
        // macOS ps formats whole seconds with %c. vx compresses spaces in that local launch record.
        var seconds = time_t(started.timeIntervalSince1970.rounded(.down))
        var stamp = tm()
        // Its line 7, where there is one, is the start as no time zone or language changes it (vx's began): then only that.
        let plain = fields.count > 6 && !fields[6].isEmpty
        guard (plain ? gmtime_r(&seconds, &stamp) : localtime_r(&seconds, &stamp)) != nil else { return false }
        // Accept the C launch and the current process locale. Change only this thread during strftime.
        for language in plain ? ["C"] : ["C", ""] {
            guard let locale = newlocale(LC_TIME_MASK, language, nil) else { continue }
            defer { freelocale(locale) }
            var buffer = [CChar](repeating: 0, count: 100)
            guard let prior = uselocale(locale) else { continue }
            let count = strftime(&buffer, buffer.count, "%c", &stamp)
            uselocale(prior)
            guard count > 0, let value = String(validatingUTF8: buffer) else { continue }
            if fields[plain ? 6 : 1] == value.split(separator: " ").joined(separator: " ") { return true }
        }
        return false
    }

    // Next binds IPv4. A different listener on ::1 could receive a localhost request instead.
    // Test for that conflict without listening, connecting, sending data or inspecting another program.
    private static func ipv6Free(_ port: Int) -> Bool {
        let fd = socket(AF_INET6, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { close(fd) }
        var address = sockaddr_in6()
        address.sin6_len = UInt8(MemoryLayout<sockaddr_in6>.size)
        address.sin6_family = sa_family_t(AF_INET6)
        address.sin6_addr = in6addr_loopback
        address.sin6_port = UInt16(port).bigEndian
        return withUnsafePointer(to: &address) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in6>.size)) == 0
            }
        }
    }

    private static func listening(_ pid: pid_t, port: Int) -> UInt64? {
        let stride = MemoryLayout<proc_fdinfo>.stride
        // A busy Next server can fill the initial buffer. Retry only complete records and bound the scan.
        var fds = [proc_fdinfo](repeating: proc_fdinfo(), count: 512)
        var bytes: Int32
        while true {
            let capacity = Int32(fds.count * stride)
            bytes = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, &fds, capacity)
            guard bytes > 0, bytes <= capacity, Int(bytes) % stride == 0 else { return nil }
            if bytes < capacity { break }
            guard fds.count < 16_384 else { return nil }
            fds = [proc_fdinfo](repeating: proc_fdinfo(), count: fds.count * 2)
        }
        for fd in fds.prefix(Int(bytes) / stride) where fd.proc_fdtype == PROX_FDTYPE_SOCKET {
            var info = socket_fdinfo()
            let size = Int32(MemoryLayout<socket_fdinfo>.size)
            guard proc_pidfdinfo(pid, fd.proc_fd, PROC_PIDFDSOCKETINFO, &info, size) == size,
                  let id = listenerID(info.psi, port: port) else { continue }
            return id
        }
        return nil
    }

    static func listenerID(_ info: socket_info, port: Int) -> UInt64? {
        guard info.soi_family == AF_INET, info.soi_protocol == IPPROTO_TCP, info.soi_kind == SOCKINFO_TCP else { return nil }
        let tcp = info.soi_proto.pri_tcp, ip = tcp.tcpsi_ini
        guard tcp.tcpsi_state == TSI_S_LISTEN, ip.insi_lport == Int32(UInt16(port).bigEndian),
              ip.insi_laddr.ina_46.i46a_addr4.s_addr == UInt32(0x7f000001).bigEndian else { return nil }
        return ip.insi_gencnt
    }
}

/// Her window as it was last seen: a picture of the conversation, for an opening that has to wait for her page's server. It
/// stays on this Mac, the person's alone, in a folder of this app's own that no backup and no update copies (core/backup.py),
/// and it is gone once anything was forgotten or corrected since its page was loaded.
struct LastSeen: Codable {
    /// listens: her mode or her microphone, by which she hears (a picture kept before says nothing of it)
    struct Button: Codable {
        var at: [Double], sign: String, listens = false
        init(from decoder: Decoder) throws {
            let its = try decoder.container(keyedBy: CodingKeys.self)
            (at, sign) = (try its.decode([Double].self, forKey: .at), try its.decode(String.self, forKey: .sign))
            listens = try its.decodeIfPresent(Bool.self, forKey: .listens) ?? false
        }
    }
    /// What her page tells of itself with it: her face was there, the conversation had the larger place, where the words of its
    /// box stand (from the top left, with their size), and what could be pressed.
    struct Said: Codable { var face = false, compact = false, box = [Double](), buttons = [Button]() }
    var picture = Data(), width = 0.0, height = 0.0, dark = false, changes = "", said = Said()
    static let desk = DispatchQueue(label: "her window as last seen", qos: .utility)
    static var file: URL { URL(fileURLWithPath: ownPath("window/last-seen")) }
    /// The list of what was forgotten or corrected (core/life.py ledger_file), as it stands: none told when it cannot be seen.
    static func changes() -> String? {
        var at = stat()
        if stat(ownPath("state/core/memory-changes.jsonl"), &at) != 0 { return errno == ENOENT ? "none" : nil }
        return "\(at.st_ino).\(at.st_size).\(at.st_mtimespec.tv_sec).\(at.st_mtimespec.tv_nsec)"
    }
    static func read() -> LastSeen? {
        guard let data = try? Data(contentsOf: file) else { return nil }
        if let kept = try? PropertyListDecoder().decode(LastSeen.self, from: data), kept.changes == changes() { return kept }
        gone()
        return nil
    }
    static func gone() {
        desk.async { for end in ["", ".part"] { try? FileManager.default.removeItem(atPath: file.path + end) } }
    }
    func keep() {
        let file = Self.file, folder = file.deletingLastPathComponent(), part = file.path + ".part"
        let whole = PropertyListEncoder()
        whole.outputFormat = .binary
        guard changes == Self.changes(), let data = try? whole.encode(self) else { return Self.gone() }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        guard FileManager.default.createFile(atPath: part, contents: data, attributes: [.posixPermissions: 0o600]) else { return }
        rename(part, file.path)
        if changes != Self.changes() { Self.gone() }  // (forgotten in this very moment)
    }
}

/// What is said from an opening of her window until her page is there and has the microphone: her page's own keeping begins
/// only once it runs (call/ui/lib/first-words.ts), seconds later on a busy Mac. Only where Talk or Listen was left on and macOS
/// allows the microphone already, so that her page goes on in it by itself (MacWorkspace.talks()). In this app's memory alone,
/// never in a file or a log. Her page takes it once, as the one parcel of first words it sends her, however long her start
/// takes: five minutes at the longest. All of it is kept until then; what goes to her is 90 s at most (what her end of the line
/// takes: call/agent.py WORDS_ARRIVE), and what is over goes where nobody spoke (fitted). It is gone at Quit, at a press on the
/// picture of her window, when Talk or the microphone goes off, when her window closes, and at those five minutes.
@MainActor
final class OpeningWords {
    // (the rate her ears take, one channel, 16 bit; how much of it goes to her; how long it holds that for her page)
    nonisolated static let rate = 24000.0, whole: TimeInterval = 90, held: TimeInterval = 300
    nonisolated(unsafe) static private(set) var reading = false  // (this app's own: no other program's, microphoneTaken)
    var gone: @MainActor (String) -> Void = { _ in }  // (why it went: for the log and her page, never the sound)
    private(set) var over = false
    var inputs: @MainActor () -> (reading: String, devices: [(id: String, name: String)])? = { nil }
    private(set) var picked: String?
    static func onlyInput(_ name: String, among devices: [(id: String, name: String)]) -> String? {
        guard !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        let found = devices.filter { $0.name == name }
        return found.count == 1 ? found[0].id : nil
    }
    private func matches(_ name: String) -> Bool {
        guard let (reading, devices) = inputs() else { return false }
        return Self.onlyInput(name, among: devices) == reading
    }
    // (the answer to a hand-over that waits for the microphone's last sound)
    private var waiting: (@MainActor (Any) -> Void)?
    // (flowed: the mark of her line in what is kept)
    private var said = Data(), heardTo: TimeInterval?, flowed: Int?, stop: (() -> Void)?, looks: Timer?, still: @MainActor () -> Bool = { false }
    private let clock: () -> TimeInterval, began: TimeInterval

    private let talk: Bool
    init(clock: @escaping () -> TimeInterval, talk: Bool = false) {
        (self.clock, began, self.talk) = (clock, clock(), talk)
    }

    /// listen opens the microphone and gives each piece of its sound on the main thread, with the moment the last of it was
    /// said; it answers how to close it, or nil where it cannot be read. still: Talk and the microphone are on yet.
    func start(listen: (@escaping @MainActor (Data, TimeInterval) -> Void) -> (() -> Void)?, still: @escaping @MainActor () -> Bool) -> Bool {
        stop = listen { [weak self] sound, at in self?.keep(sound, at) }
        guard stop != nil else {
            over = true
            return false
        }
        Self.reading = true
        self.still = still
        // (in every mode of the run loop: a menu held open or a window being dragged stops no look)
        let looks = Timer(timeInterval: 0.25, repeats: true) { [weak self] _ in MainActor.assumeIsolated { _ = self?.holds() } }
        RunLoop.main.add(looks, forMode: .common)
        self.looks = looks
        return true
    }
    /// Whether it may still be kept and given: within its five minutes, with Talk and the microphone on. Else it goes now, at
    /// the look and at every ask alike.
    private func holds() -> Bool {
        guard !over else { return false }
        if clock() - began >= Self.held { drop("let go after five minutes: her page never took it") }
        else if !still() {
            answered("")  // (a hand-over in its wait gets an empty parcel, before it goes: her page sends nothing in its place)
            drop("let go: Talk or the microphone is off")
        }
        return !over
    }
    private func answered(_ it: Any) {
        let reply = waiting
        waiting = nil
        reply?(it)
    }
    /// The microphone still gives its sound. One that stopped (another device, a change of its rate) gives none, silently.
    /// (3 s: a busy main thread hands its pieces late, never that late)
    private func hears() -> Bool {
        if clock() - (heardTo ?? began) < 3 { return true }
        drop("let go: the microphone gave no more sound")
        return false
    }
    private func keep(_ sound: Data, _ at: TimeInterval) {
        guard !over else { return }
        said.append(sound)
        heardTo = at
    }
    /// What goes to her of what was said, in its order, 90 s at most. What is over goes where nobody spoke: out of the longest
    /// such stretch, and of the next one only where that is too short. Nobody spoke where the sound stays even, however loud the
    /// room is (a fan, a street): speech goes up and down within every second. Half a second on each side of it counts as speech,
    /// and so does a pause inside a sentence. Where there is no such stretch (a television, keys, talk without a pause), or too
    /// little of it, one piece goes: the one that holds least of a voice.
    nonisolated static func fitted(_ said: Data) -> Data {
        let tenth = Int(rate / 10), least = 10  // (tenths: with half a second on each side, longer than a pause in a sentence)
        var over = said.count / 2 - Int(whole * rate), cuts = [Range<Int>]()  // (in samples)
        guard over > 0 else { return said }
        // How loud each tenth is, in dB, where a voice has its strength (about 100 to 800 Hz): the last thousandth of a second
        // less the one before it, so that neither a hiss nor a low rumble covers a voice. (+ 1: next to nothing is as even as nothing)
        let step = 24
        let loud: [Double] = said.withUnsafeBytes { bytes in
            func sample(_ n: Int) -> Int { n < 0 ? 0 : Int(Int16(littleEndian: bytes.loadUnaligned(fromByteOffset: 2 * n, as: Int16.self))) }
            var last = 0, before = 0
            return (0..<said.count / 2 / tenth).map { at in
                var power = 0.0
                for n in at * tenth..<(at + 1) * tenth {
                    last += sample(n) - sample(n - step)
                    before += sample(n - step) - sample(n - 2 * step)
                    let moved = Double(last - before) / Double(step)
                    power += moved * moved
                }
                return 10 * log10(power / Double(tenth) + 1)
            }
        }
        for most in [3.0, 6.0] {  // (dB: the evenest first; a room that is less even only where that does not do)
            var even = [Range<Int>]()  // (in tenths: each with half a second around it that is as even)
            for at in 0..<max(loud.count - 5, 0) {  // (its last half second may be a word begun)
                let near = loud[max(at - 5, 0)...at + 5]
                guard near.max()! - near.min()! < most else { continue }
                if let last = even.last, last.upperBound == at { even[even.count - 1] = last.lowerBound..<at + 1 } else { even.append(at..<at + 1) }
            }
            (over, cuts) = (said.count / 2 - Int(whole * rate), [])
            for one in even.filter({ $0.count >= least }).sorted(by: { $0.count > $1.count }) where over > 0 {
                let from = one.lowerBound * tenth, long = min(one.count * tenth, over)
                cuts.append(from..<from + long)
                over -= long
            }
            if over == 0 { break }
        }
        var fits = said
        for cut in cuts.sorted(by: { $0.lowerBound > $1.lowerBound }) {  // (from the end on, so each stands where it was found)
            fits.removeSubrange(fits.startIndex + 2 * cut.lowerBound..<fits.startIndex + 2 * cut.upperBound)
        }
        guard over > 0 else { return fits }
        var left = loud.map { pow(10, $0 / 10) }  // (each tenth that is there yet, by how much of a voice it can hold)
        for cut in cuts.sorted(by: { $0.lowerBound > $1.lowerBound }) { left.removeSubrange(cut.lowerBound / tenth..<cut.upperBound / tenth) }
        // (half a second on each side of a voice counts as voice here too)
        left = left.indices.map { left[max($0 - 5, 0)...min($0 + 5, left.count - 1)].max()! }
        let long = (over + tenth - 1) / tenth
        var sum = left[..<long].reduce(0, +), lowest = sum, from = 0
        for at in stride(from: 1, through: left.count - long - 5, by: 1) {
            sum += left[at + long - 1] - left[at - 1]
            if sum < lowest { (lowest, from) = (sum, at) }
        }
        let start = fits.startIndex + 2 * from * tenth
        fits.removeSubrange(start..<start + 2 * over)
        return fits
    }
    /// What was said up to this moment, in bytes: what the microphone still holds counted in.
    private func upTo() -> Int {
        let behind = heardTo.map { min(max(clock() - $0, 0), 0.5) } ?? 0
        return said.count + 2 * Int(behind * Self.rate)
    }
    /// Her page's asks (vivFirstWords): whether it is kept for it ("take"), the moment its own sound flows to her ("flows"),
    /// and what goes to her: up to that moment, or up to now where she says only now that her end of the line is made ("send
    /// hers"). Given once; after that, and once it went, nothing: false, and her page sends its own in its place. Where Talk or
    /// the microphone goes off at the ask or while it waits, an empty parcel, so that nothing goes; it is answered before it
    /// goes, for its going takes this ask away from her page.
    func answer(_ ask: String, _ reply: @escaping @MainActor (Any) -> Void) {
        switch ask {
        case "take": reply(holds())
        case _ where ask.hasPrefix("take "):
            let name = String(ask.dropFirst(5))
            guard holds() else { return reply("") }
            guard talk, matches(name) else { reply(false); return drop("taken back by her page") }
            picked = name
            reply(true)
        case "flows":
            // A named input must still match at handover, even if only the page received sound.
            if holds(), picked != nil || hears(), flowed == nil { flowed = upTo() }
            reply(!over)
        case "send", "send hers":
            guard waiting == nil else { return reply(false) }  // (one waiting at a time: the first is the one it goes to)
            waiting = reply
            guard holds() else { return answered(false) }
            if ask == "send hers" || flowed == nil { flowed = upTo() }  // (its end, marked as her line's is)
            let until = clock() + 0.5
            func hand() {
                let end = flowed ?? 0, on = holds()
                guard waiting != nil else { return }  // (answered in that look: Talk or the microphone went off)
                if on, said.count < end, clock() < until {  // (what the microphone still holds: a moment)
                    return DispatchQueue.main.asyncAfter(deadline: .now() + 0.02) { MainActor.assumeIsolated { hand() } }
                }
                guard on else { return answered(false) }
                if let picked, !matches(picked) { answered(""); return drop("taken back by her page") }
                guard hears() else { return }
                let words = Self.fitted(said.prefix(end))
                guard !words.isEmpty else {
                    answered(false)
                    return drop("let go: no sound came")
                }
                answered(words.base64EncodedString())
                drop("handed to her page, \(String(format: "%.1f", Double(words.count) / 2 / Self.rate)) s")
            }
            hand()
        default:
            drop("taken back by her page")
            reply(true)
        }
    }
    func drop(_ why: String) {
        guard !over else { return }
        over = true
        answered(false)  // (closed while waiting for the last piece)
        stop?()
        stop = nil
        looks?.invalidate()
        said = Data()
        Self.reading = false
        gone(why)
    }
}

@MainActor
final class MacWorkspace: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate,
    WKScriptMessageHandler, WKScriptMessageHandlerWithReply, WKDownloadDelegate, NSApplicationDelegate {
    static let shared = MacWorkspace()
    private override init() {
        super.init()
        NotificationCenter.default.addObserver(self, selector: #selector(hidingNote(_:)),
                                               name: NSApplication.willHideNotification, object: nil)
    }
    private var win: NSWindow?
    private var view: WKWebView?
    private var origin: URL?
    private var target: URL?
    private var attempts = 0
    private var startProblem = false
    private var retry: DispatchWorkItem?
    private var recovery: NSView?
    private var separate = false
    private var ready = false
    private var shown = false
    private(set) var turningOff = false
    private let pageAnswers = 5.0  // s: how long a page is asked for what stands typed in it
    private var starter: Process?
    private var pending: String?
    private var loadedOn: String?  // (the version in place when her page was last asked for)
    private var updates = false  // (her page was told that an update moves in: tellUpdate)
    private var loads = 0  // (each load of her page, so a wait for one never answers for the next)
    private var drawn = false  // (her page's own words are on the window: until then it says it is opening)
    private var drawing = false  // (her page is there and makes them)
    private var painted = false  // (and they have been on a screen: a page made ahead has its words, and no picture yet)
    private var painting = false  // (it is there now for that, clear: paint)
    private let drawingLimit = 8000  // ms
    private let opening = "Opening Viventium AI…"
    private var part: String?  // (the place on her page it is told as it starts: load)
    // Her page on its way over from the other copy's window (copySaid): this one is there, clear, until that page is drawn in
    // it, so the page the person looks at never gives way to the opening line. Asked for by the person, it is seen at once.
    private(set) var unseen = false
    private var comes = false
    private(set) var words: Int?  // (how much the other copy's page said as this one was asked for: other by now, this one is loaded again)
    private let unseenLimit = 60.0  // (the other copy went, or words stay in it: this page does not wait in the dark for good)
    private let joiningLimit = 20.0  // (her conversation does not come: her page as it is, then)
    func comeUnseen(_ words: Int?) {  // (said just before it is asked for, for that one opening)
        self.words = words
        if unseen { return reload() }
        if put != nil { win?.close() }  // (one kept behind a closed window has not joined: it would be seen without its conversation)
        comes = true
        DispatchQueue.main.async { DispatchQueue.main.async { self.comes = false } }
    }
    private var after: (() -> Void)?
    /// Her page opens behind the small window that stands, which goes (`then`) once her page is drawn, and at `standsLimit` at the
    /// latest: nobody looks at an empty window, or at none, in between.
    func showOnceDrawn(_ url: URL, then: @escaping () -> Void) {
        guard after == nil else { return }  // (asked twice)
        if put != nil {  // (made ahead, there or still on its way: it comes as soon as it is drawn and painted)
            after = { [weak self] in self?.show(url); then() }
            paint()
        } else {
            guard win == nil else { show(url); return then() }  // (there already)
            after = then
            comes = true
            show(url)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + standsLimit) { [weak self] in self?.givesWay() }
    }
    private let standsLimit = 8.0  // s
    /// WebKit paints nothing in a window that is on no screen: a page made ahead stood empty in the place of setup's window for
    /// two seconds. So it is put there clear, out of the way of every press, until it has made its first picture: while setup's
    /// window stands, so that it is at once there afterwards, and at the latest before that one goes.
    private func paint() {
        guard put != nil, hasDrawn, !painting, let win else { return }
        guard !painted, loadedOn == releaseStamp(), let view else { return givesWay() }
        let mine = loads
        let over = { [weak self] (made: Bool) in
            guard let self, self.painting, self.loads == mine else { return }
            self.painted = made
            if self.after != nil { return self.givesWay() }
            self.win?.orderOut(nil)
            self.seen()
        }
        painting = true
        win.alphaValue = 0
        win.ignoresMouseEvents = true
        win.orderFrontRegardless()
        DispatchQueue.main.asyncAfter(deadline: .now() + standsLimit) { over(false) }  // (no picture, on a screen that is off)
        view.callAsyncJavaScript("""
            return await new Promise(done => {
                const look = () => document.hidden ? setTimeout(look, 20) : requestAnimationFrame(() => requestAnimationFrame(done))
                look()
            })
            """, arguments: [:], in: nil, in: .page) { if case .success = $0 { over(true) } }  // (a page that went made none: windowWillClose opens it anew)
    }
    private func givesWay() {
        guard let after else { return }
        self.after = nil
        if put == nil {
            seen()
            win?.makeKeyAndOrderFront(nil)
        }
        after()
        if win != nil { comeForward() }
    }
    var hasDrawn: Bool { drawn && ready }
    func comesForward() {  // (what stands in it stays, Settings too)
        guard open, let win else { return }
        win.deminiaturize(nil)
        win.makeKeyAndOrderFront(nil)
        comeForward()
    }
    var wholeBehind: Bool { put != nil && hasDrawn }  // (made ahead and there)
    var isMade: Bool { win != nil }
    private func stands() {
        guard wholeBehind else { return }
        workspaceWhole()
        if after != nil || NSApp.activationPolicy() == .regular { paint() }  // (not over other apps, where this one is a mark alone)
    }
    /// Out of sight again, as one the person closed: what is typed in it stays.
    func goBehind() {
        after = nil  // (it was on its way in the place of setup's window: that one stays now)
        // (a full screen cannot go behind: closed, it would take what is typed in it along)
        let talked = Self.talks() != nil
        if let win, put == nil, !win.styleMask.contains(.fullScreen), windowShouldClose(win) { win.close() }
        if talked { keepsTalking(true) }  // (nobody turned it off)
    }
    /// Her start is at work behind this window (Bar.pageFirst): its page's server comes with it, in a few seconds as a rule. It is
    /// looked for all the time and loaded once it is proved hers, its opening line waits longer, and "did not answer" is no word
    /// for it. Her page is told (vivStarts), so it says as little about her not being there yet.
    var starts = false {
        didSet {
            guard oldValue != starts else { return }
            tells()
            if ready { view?.evaluateJavaScript("window.vivStarts = \(starts)") }  // (the page that stands is told too)
            if !starts && open && !ready { attempts = 0 }  // (and from here on it is said when it does not answer)
        }
    }
    /// That start stopped: a window with nothing of hers in it yet goes, for the one that says why.
    func closeUndrawn() -> Bool {
        if !hasDrawn { win?.close() }
        return !open
    }
    var visible: Bool { win?.isVisible == true && !unseen && !painting }
    var onScreen: Bool {  // macOS shows it (isVisible is true as soon as it was asked for)
        guard let win, win.windowNumber > 0, let said = CGWindowListCopyWindowInfo(.optionIncludingWindow, CGWindowID(win.windowNumber)) as? [[String: Any]] else { return false }
        return said.first?[kCGWindowIsOnscreen as String] as? Bool == true
    }
    var open: Bool { win != nil && (put == nil || comesSoon) }  // (minimized or hidden too)
    var comesSoon: Bool { after != nil }  // (in the place of the small window that still stands: showOnceDrawn)
    // Closed by the person, her page stays, out of sight and silent, so opening her again is there at once. It counts as closed
    // everywhere else. Its conversation goes on for half an hour and is then over (call/ui/components/app/app.tsx). The page
    // goes when this Mac runs short of memory.
    private var put: DispatchSourceMemoryPressure?
    private var ahead = false  // (made before anybody asked for it: prepare)
    var inFront: Bool { visible && win?.isMiniaturized == false && NSApp.isActive }
    private let defaults = UserDefaults.standard

    nonisolated static func local(_ url: URL) -> Bool {
        url.scheme == "http" && (url.host == "127.0.0.1" || url.host == "localhost")
            && url.port != nil && url.user == nil && url.password == nil
    }
    private func matches(_ url: URL?) -> Bool {
        guard let url, let origin else { return false }
        return Self.local(url) && url.host == origin.host && url.port == origin.port
    }
    private func trusted(_ frame: WKFrameInfo) -> Bool {
        let site = frame.securityOrigin
        return frame.isMainFrame && site.protocol == "http" && site.host == origin?.host
            && site.port == origin?.port && matches(view?.url)
    }
    /// Her page made ready out of sight, as behind a closed window, so that its first opening is at once too. Not while this
    /// Mac is short of memory.
    func prepare(_ url: URL) -> Bool {
        var level: Int32 = 0, size = MemoryLayout<Int32>.size
        guard win == nil, !turningOff, sysctlbyname("kern.memorystatus_vm_pressure_level", &level, &size, nil, 0) == 0, level == 1 else { return false }
        ahead = true
        show(url)
        ahead = false
        if win != nil { putBehind() }
        return win != nil
    }
    private func putBehind() {
        let short = DispatchSource.makeMemoryPressureSource(eventMask: [.warning, .critical], queue: .main)
        short.setEventHandler { [weak self] in
            guard let self, self.put != nil else { return }
            self.unlessHeld { if self.put != nil { self.win?.close() } }
        }
        put = short
        short.activate()
    }
    func show(_ url: URL, separate: Bool = false) {
        guard !turningOff, Self.local(url) else { return }
        if put != nil, !matches(url) || !ready || loadedOn != releaseStamp() { win?.close() }  // (another place or version now)
        if let win, matches(url) {
            if ready && !painted { asLeft(LastSeen.read()) }
            takeOut()
            seen()
            if ready && !painted {  // (made ahead, and never on a screen: as it was last seen until its first picture is there)
                drawn = false
                asSeen = lastSeen(for: url)
                offerRecovery(opening, action: nil)
                whenDrawn()
            }
            win.deminiaturize(nil)
            win.makeKeyAndOrderFront(nil)
            comeForward()
            if !ready { target = url; reload(); return }
            if let hash = url.fragment, ["brain","accounts","account-openai"].contains(hash) {
                send(hash)
            } else { send(url.path.hasPrefix("/settings") ? "settings" : "chat") }
            return
        }
        self.separate = separate
        target = url
        origin = url
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let rect = NSRect(x: 0, y: 0, width: min(1440, screen.width - 52), height: min(936, screen.height - 75))
        let w = HerWindow(contentRect: rect, styleMask: [.titled,.closable,.resizable,.miniaturizable],
                         backing: .buffered, defer: false)
        stopSaves()
        win = w
        w.title = "Viventium AI"
        w.titlebarAppearsTransparent = true
        w.isReleasedWhenClosed = false
        w.minSize = NSSize(width: 480, height: 470)
        w.delegate = self
        w.center()
        w.setFrameAutosaveName("ViventiumWorkspace")
        let browser = webView(in: rect)
        view = browser
        beside = !otherCopies().isEmpty
        tells()
        w.contentView = browser
        apply(defaults.string(forKey: "workspace.appearance") ?? "system")
        unseen = comes
        comes = false
        if !unseen && !ahead && NSApp.activationPolicy() != .regular { NSApp.setActivationPolicy(.regular) }
        if !ahead { menus() }  // (its menus come with its window: takeOut)
        asSeen = lastSeen(for: url)
        if !separate { offerRecovery(opening, action: nil) }
        if ahead {
        } else if unseen {
            w.alphaValue = 0
            w.ignoresMouseEvents = true
            w.orderFrontRegardless()
            DispatchQueue.main.asyncAfter(deadline: .now() + unseenLimit) { [weak self, weak w] in
                guard let self, self.unseen, let w, self.win === w else { return }
                w.close()
            }
        } else {
            w.makeKeyAndOrderFront(nil)
            comeForward()
        }
        load()
    }
    private func webView(in rect: NSRect) -> WKWebView {
        let config = WKWebViewConfiguration()
        // Her page joins its room as it opens, and WebKit then gives this Mac a .local name for the call (its filter of the
        // candidates), which makes macOS ask "find devices on local networks?". This page is this Mac's own and talks to
        // 127.0.0.1 alone: the filter is off for it, so nothing is asked (seen and cured on a fresh test Mac).
        if config.preferences.responds(to: Selector(("_setICECandidateFilteringEnabled:"))) {
            config.preferences.setValue(false, forKey: "ICECandidateFilteringEnabled")
        } else {
            note("window: this WebKit has no ICE candidate filter setting; macOS may ask about local network devices")
        }
        config.websiteDataStore = .default()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.userContentController.add(self, name: "appearance")
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "vivPress")
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "vivNoteInput")
        let browser = WKWebView(frame: rect, configuration: config)
        // (until her page paints, the window's own colour shows, never WebKit's white: a dark open never flashes white)
        if browser.responds(to: Selector(("_setDrawsBackground:"))) || browser.responds(to: Selector(("setDrawsBackground:"))) {
            browser.setValue(false, forKey: "drawsBackground")
        } else {
            note("window: this WebKit cannot leave its background undrawn; it shows white until her page paints")
        }
        browser.navigationDelegate = self
        browser.uiDelegate = self
        browser.allowsBackForwardNavigationGestures = false
        return browser
    }
    /// What each page of this window is told before its first line, for as long as it is so: that it is behind its window (it asks
    /// for no conversation, call/ui/lib/put-away.ts), that her start is at work, and that another copy's window was there first
    /// (her page may stand in that one: this one leaves it its place, call/ui/lib/kept-pass.ts).
    private func tells() {
        guard let told = view?.configuration.userContentController else { return }
        told.removeAllUserScripts()
        told.addUserScript(WKUserScript(source: Self.tellsBox, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        for (name, so) in [("vivAway", ahead || put != nil), ("vivStarts", starts), ("vivBeside", beside)] where so {
            told.addUserScript(WKUserScript(source: "window.\(name) = true", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        if !separate, Self.helloComes {
            told.addUserScript(WKUserScript(source: "window.vivHello = true", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        if !separate, !elsewhere, let mode = Self.talks() {
            told.addUserScript(WKUserScript(source: "window.vivTalks = '\(mode)'", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
    }
    private var beside = false  // (settled as this window is made: the copy that was there first is never told so)
    /// At each look: the other copy went, so this window is the only one, and the page in it keeps its own place from here on.
    func aloneNow() {
        guard beside, ready, otherCopies().isEmpty else { return }  // (a page that is not there yet would not hear it)
        beside = false
        tells()
        view?.evaluateJavaScript("window.vivBeside = false; window.dispatchEvent(new Event('viv-alone'))")
    }
    private func seen() {
        guard unseen || painting, let win else { return }
        (unseen, painting) = (false, false)
        win.alphaValue = 1
        win.ignoresMouseEvents = false
        if NSApp.activationPolicy() != .regular { NSApp.setActivationPolicy(.regular) }
        if drawing && !drawn { whenDrawn() }  // (looked at now: her page as it comes, and its limit)
    }
    func windowDidBecomeKey(_ notification: Notification) {  // (the keyboard is never in a window nobody sees)
        seen()
        keepOpeningWords()
    }
    func windowWillMiniaturize(_ notification: Notification) {
        if notification.object as? NSWindow === win { hidingNote(notification) }
    }
    private func apply(_ theme: String) {
        guard let win, ["dark","light","system"].contains(theme) else { return }
        win.appearance = theme == "system" ? nil : NSAppearance(named: theme == "light" ? .aqua : .darkAqua)
        let dark = win.effectiveAppearance.bestMatch(from: [.darkAqua,.aqua]) == .darkAqua
        win.backgroundColor = NSColor(srgbRed: dark ? 0.061 : 0.942, green: dark ? 0.065 : 0.95,
                                      blue: dark ? 0.079 : 0.962, alpha: 1)
        view?.underPageBackgroundColor = win.backgroundColor
        recovery?.needsDisplay = true
        defaults.set(theme, forKey: "workspace.appearance")
    }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "appearance", trusted(message.frameInfo) else { return }
        if let told = message.body as? [String: String], let box = told["box"] { return inBox = box }
        guard let theme = message.body as? String else { return }
        if theme == "report" { return savesReport() }  // (Settings, This Mac)
        // Her very first hello was said: her page asks whether Talk may go on by itself (call/ui/lib/first-hello.ts). Only
        // with this window in front, the microphone allowed already, and none in use by any program: one that takes dictation
        // puts its words in after it has let the microphone go. A busy microphone or a window behind another can be asked about again.
        // (Not to a page that still loads: send() keeps that word in the place of another.)
        if theme == "hello" {
            guard ready else { return }
            if put != nil || microphoneNow() != "allowed" { return send("no") }
            if microphoneTaken() { return send("busy") }
            send(NSApp.isActive && win?.isKeyWindow == true ? "hear" : "not now")
            return
        }
        if ["note started", "note ended", "note locked", "note writing", "note secure", "note refused"].contains(theme) {
            return markNote(message, active: ["note started", "note locked"].contains(theme))
        }
        if theme == "talks" || theme == "talks no more" {
            // (no choice of theirs: a page put away turns its microphone off, and one whose microphone this app itself stopped, as
            // an update takes her page's server or her page is loaded again, says that it ended)
            let ours = theme == "talks no more" && (turningOff || cut.map { Date().timeIntervalSince($0) < 5 } == true)
            cut = nil
            if put == nil, !ours { keepsTalking(theme == "talks") }
            return
        }
        apply(theme)
    }
    /// Her window comes in front while her page is not there yet, with Talk or Listen left on: what is said from here on is
    /// kept for her page (OpeningWords), which goes on in it by itself (tells(): vivTalks). Never in Quiet, never in a window
    /// nobody sees or one made ahead, never beside another copy that has the microphone. Her page asks for it on its own way
    /// (vivFirstWords), there only for as long as it is kept: a page from before never asks, and gets nothing.
    private var openingWords: OpeningWords? {  // (its picture shows her mode and microphone as on while this app keeps what is said,
        // and on from there where her page has the microphone itself by now)
        didSet { (recovery as? Cover)?.hears = openingWords != nil || view?.microphoneCaptureState == .active }
    }
    private var openingClose: NSObjectProtocol?
    private weak var openingKeptIn: NSWindow?  // (once in an opening: coming in front again is no new minute)
    private func keepOpeningWords() {
        guard openingWords == nil, let win, openingKeptIn !== win, win.isVisible else { return }
        // (her window's first coming in front decides it, once: never a later one, a reload of her page or a failed start)
        openingKeptIn = win
        if let close = openingClose { NotificationCenter.default.removeObserver(close) }
        openingClose = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: win, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.openingWords?.drop("let go: her window closed")
                if let close = self.openingClose { NotificationCenter.default.removeObserver(close) }
                (self.openingClose, self.openingKeptIn) = (nil, nil)  // (the next opening is a new one)
            }
        }
        guard !ready, !ahead, !unseen, put == nil, !separate, !turningOff, let told = view?.configuration.userContentController,
              !elsewhere, ["talk", "listen"].contains(Self.talks() ?? "") else { return }
        keepForPage(told)
    }
    // The same short recording on a press of Talk. The page gives each press its own name: a late ask from an
    // earlier microphone cannot take the new one's sound or turn it off.
    private var openingPress: String?
    private func keepForPage(_ told: WKUserContentController, press: String? = nil, input: String? = nil) {
        let words = OpeningWords(clock: openingClock, talk: press != nil || Self.talks() == "talk")
        guard words.start(listen: { openingMicrophone($0, for: words, input: input) }, still: { [weak self, weak words] in
            guard self?.win?.isVisible == true, let mode = Self.talks() else { return false }
            if words?.picked != nil { return mode == "talk" }
            return press != nil || mode != "wing"  // (on a press her mode can still be on its way to the settings)
        }) else { return note("window: what is said at its opening is not kept, the microphone could not be read") }
        openingWords = words
        openingPress = press
        if press == nil {
            told.removeScriptMessageHandler(forName: "vivFirstWords", contentWorld: .page)  // (one name once, or WebKit throws)
            told.addScriptMessageHandler(self, contentWorld: .page, name: "vivFirstWords")
        }
        words.gone = { [weak self, weak words, weak told] why in
            guard let self, let words, self.openingWords === words else { return }
            self.openingWords = nil
            self.openingPress = nil
            if press != nil { return note("window: what was said at the press is \(why)") }
            told?.removeScriptMessageHandler(forName: "vivFirstWords", contentWorld: .page)
            note("window: what was said at its opening is \(why)")
            // (a page that has it on its way keeps its own from here on: first-words.ts)
            self.view?.evaluateJavaScript("window.dispatchEvent(new Event('viv-first-words-gone'))")
        }
    }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard trusted(message.frameInfo) else { return replyHandler(false, nil) }
        if message.name == "vivNoteInput" { return noteInput(message, replyHandler) }
        if message.name == "vivPress", let pair = message.body as? [String], pair.count == 2 {
            let id = pair[0], ask = pair[1]
            if ask == "start" || ask.hasPrefix("start ") {
                let input = ask == "start" ? nil : String(ask.dropFirst(6))
                return replyHandler(startPress(id, input: input, from: message.frameInfo, in: controller), nil)
            }
            guard openingPress == id, let openingWords else { return replyHandler(false, nil) }
            return openingWords.answer(ask) { replyHandler($0, nil) }
        }
        guard message.name == "vivFirstWords", openingPress == nil, let ask = message.body as? String, let openingWords else {
            return replyHandler(false, nil)
        }
        openingWords.answer(ask) { replyHandler($0, nil) }
    }
    private func startPress(_ id: String, input: String?, from frame: WKFrameInfo, in controller: WKUserContentController) -> Bool {
        guard openingWords == nil, !ahead, !unseen, put == nil, !separate, !turningOff, win?.isVisible == true,
              let view, frame.webView === view, hersLoaded, let url = view.url, let listener,
              WorkspaceListener.current(url) == listener, !elsewhere else { return false }
        keepForPage(controller, press: id, input: input)
        return openingPress == id
    }
    private func endPress() {
        if openingPress != nil { openingWords?.drop("let go: her page went") }
    }
    /// Talk, Quiet or Listen, on in this window as the person chose it, kept in this app's logs folder from that moment on: her
    /// page goes on in it again by itself (vivTalks: agent-control-bar.tsx), whatever ended this app or that page. Its mode is
    /// the saved one. Not where macOS does not allow the microphone, nor beside her voice in the menu bar, which has it then.
    nonisolated static var talksKept: String { "\(logs)/window-voice" }
    nonisolated static func talks() -> String? {
        let files = FileManager.default, mode = readJSON(ownPath("state/settings.json"))["call_mode"] as? String ?? "talk"
        return files.fileExists(atPath: talksKept) && !files.fileExists(atPath: "\(logs)/voice-here") && microphoneNow() == "allowed"
            && ["talk", "wing", "listen"].contains(mode) ? mode : nil
    }
    /// Her very first hello is still to come, and Talk goes on by itself behind it (her page's "hello"): the page is told, so its bar
    /// stands as on its way from the first moment (call/ui/lib/first-hello.ts). Not where macOS does not allow the microphone.
    /// Setup's record is there before her window opens by itself (.first-ready, in place of the pending one), and her hello comes behind
    /// it: until she has taken it (asks/first-conversation), as she herself asks (core/live.first_conversation).
    nonisolated static var helloComes: Bool {
        let here = { (name: String) in FileManager.default.fileExists(atPath: name) }
        return (here("\(logs)/.first-conversation-pending") || readJSON("\(logs)/.first-ready")["first_conversation"] as? Bool == true)
            && !here(ownPath("state/core/asks/first-conversation")) && !here(ownPath("state/core/conversation.jsonl"))
            && microphoneNow() == "allowed"
    }
    /// The microphone is on in the other copy's window (two of them run for a while after a restart of this Mac), never in both.
    private var elsewhere: Bool {
        guard let view, view.microphoneCaptureState == .none else { return false }
        return !otherCopies().isEmpty && microphoneTaken()
    }
    func keepsTalking(_ on: Bool) {
        guard !separate else { return }
        if on { FileManager.default.createFile(atPath: Self.talksKept, contents: Data(), attributes: [.posixPermissions: 0o600]) }
        else { try? FileManager.default.removeItem(atPath: Self.talksKept) }
        tells()  // (for a page that comes without load)
    }
    private func load() {
        guard var target else { return }
        // (asked for at the press, before anything said whose page answers there: another program's, or the same app of another
        // person on this Mac, is as no page yet)
        guard !starts || WorkspaceListener.current(target) != nil else { return failed(URLError(.cannotConnectToHost)) }
        tells()  // (as it is now: Talk changed to Quiet since says nothing of its own)
        ready = false
        drawn = false
        drawing = false
        painted = false
        loads += 1
        loadedOn = releaseStamp()
        changesAtLoad = LastSeen.changes()
        // (that very page stands here: asked for with a place on it, #accounts, WebKit would only move within it, load
        // nothing and never say it is done. So it is loaded without, and told its place as it starts)
        part = nil
        func bare(_ url: URL?) -> String? { url?.absoluteString.components(separatedBy: "#").first }
        if let place = target.fragment, let page = bare(target), page == bare(view?.url), let whole = URL(string: page) {
            part = place
            target = whole
        }
        view?.load(URLRequest(url: target, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 14))
    }
    @objc private func reloadPressed() {
        // (a page that is stuck would not load either, and one whose voice was cut off stays without it when it is loaded again in
        // the same program: so what the person asks for is always a page of a new one)
        // Keep the page during a recording, a message edit or a Help draft.
        if put == nil, asked != nil || ready { return unlessHeld { [weak self] in self?.anew("loaded again by the person") } }
        answered = loads  // (asked for by the person, it need not have answered before)
        if put == nil { asks() }
        reload()
    }
    private func unlessHeld(_ go: @escaping () -> Void) {
        guard let page = view else { return go() }
        var told = false
        func once(_ held: Bool?) {
            guard !told, view === page else { return }
            told = true
            if !(held ?? (put != nil)) { go() }
        }
        page.evaluateJavaScript("window.vivHolds === true") { said, _ in once(said as? Bool) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { once(nil) }  // Only a requested reload can replace a silent page.
    }
    @objc private func reload() {
        if put != nil { win?.close(); return }
        if ready, matches(view?.url) { target = view?.url }
        retry?.cancel()
        attempts = 0
        startProblem = false
        if ready && drawn { clearRecovery() } else { offerRecovery(opening, action: nil) }
        load()
    }
    /// Her page can stop for good while its program lives: macOS ends the part of WebKit that draws and plays when it hangs, and
    /// a page that waits for that part then waits for ever. Its window is empty, nobody hears the person though Talk is lit, it
    /// swallows every key, and loaded again it would only wait on in the same program. So at each look (5 s) her page is asked
    /// for what stands in its box; one that has given no answer for half a minute, and whose program did nothing in all that
    /// time, is made anew, in the same window. One that is only slow stays: on a Mac with too much to do a page at work is
    /// silent for as long, so it gets two minutes, and so does one that has not answered yet since it was loaded. A look that
    /// comes late counts as one, however long this Mac slept or stood still; those that make up for it right behind it count
    /// for nothing. And it never goes round and round: each page taken away gives the next one twice as long, until one has
    /// answered for two minutes.
    func stillAnswers(_ now: Double = Double(clock_gettime_nsec_np(CLOCK_MONOTONIC)) / 1e9) {  // (it runs on while this Mac sleeps)
        let apart = now - lookedAt
        lookedAt = now
        guard let view, !turningOff else { return asked = nil }
        renewsSound(of: view, now)
        if view !== whom { asked = nil }  // (another page than the one that was asked: closed and opened again meanwhile)
        guard let load = asked else {
            let seen = put == nil && (hasDrawn || drawing) && (win?.isVisible == true || Self.talks() != nil)
            if silent > 0 || !seen { steady = now } else if now - steady >= 120 { patience = 6 }
            // A page that still answers keeps its window. Reload remains the person's choice.
            if drawn { blank = 0 }
            if seen, ready, !drawn, !starts, !updates, !unseen, openingWords == nil, apart >= 3, answered == loads {
                blank += 1
                if blank == 8, let sheet = recovery as? Cover {
                    sheet.offerReload?()
                    sheet.hint?.stringValue = "If the conversation stays blank, save a report from Help, then restart your Mac."
                }
            }
            if seen { asks() }
            return
        }
        let before = worked
        worked = Self.work(of: view)
        let still = (0..<0.001 * apart).contains(worked - before)  // (of 5 s one that waits for ever used 0.0004, a busy one 0.2 and more)
        if !still { idle = 0 }
        guard apart >= 3 else { return }
        silent += 1
        if still { idle += 1 }
        guard answered == load && idle >= patience || silent >= 4 * patience else { return }
        patience *= 2
        replaces(view, "her page no longer answers (\(idle) looks without work, \(silent) in all)")
    }
    private func replaces(_ view: WKWebView, _ why: String) {
        if put == nil { return anew(why) }
        note("window: behind its window \(why), the next opening makes a new one")
        keepsTyped()
        ends(view)
        win?.close()
    }
    /// Her voice and the microphone run in a program of WebKit's beside the page's own. On a Mac with too much to do it is ended
    /// for not answering in time and another one takes its place; her page stands and writes, and what it plays is never heard
    /// again, with Talk or the microphone turned off and on too. So another program than at the look before is a reason for a new
    /// page: at the next look at which she says nothing, 10 s behind it at the latest, once her page is there and no update moves
    /// in, and never twice within two minutes, so that a full Mac makes no ring of new pages. Where Talk is off it waits until
    /// Talk is on; behind a closed window her page goes, and the next opening makes a new one. What a new page would lose is
    /// waited for: a card that asks for a yes, files not sent, a line that still waits for her, an open edit or Help draft.
    private func renewsSound(of view: WKWebView, _ now: Double) {
        let own = Self.program("_webProcessIdentifier", of: view), its = Self.program("_gpuProcessIdentifier", of: view)
        if own != player { (player, plays, swapped) = (own, 0, nil) }  // (another page, or this one loaded again in a new program: it plays by the one that is there)
        if its != 0 {
            if plays != 0, its != plays, swapped == nil { swapped = now }
            plays = its
        }
        guard let since = swapped, put != nil || Self.talks() != nil, ready, drawn, !updates, now - renewed >= 120,
              now - since >= 10 || openConversations()?.contains(where: { $0["speaking"] as? Bool == true }) != true else { return }
        view.evaluateJavaScript("""
            window.vivHolds === true || !!document.querySelector('[data-worker-approval="open"], [aria-label="Files to send"], [data-unsent]')
            """) { [weak self, weak view] held, _ in
            guard let self, held as? Bool == false, let view, self.view === view, self.swapped != nil else { return }
            (self.swapped, self.renewed) = (nil, now)
            self.replaces(view, "the program that plays and hears for her page is another one")
        }
    }
    private var player: pid_t = 0, plays: pid_t = 0  // (her page's own program, and the one that plays for it)
    private var swapped: Double?, renewed = -Double.infinity  // (since when that is another one, and the last new page for it)
    /// The number of a program that works for a page, as WebKit tells it; 0: none now, or not told.
    private static func program(_ which: String, of page: WKWebView) -> pid_t {
        page.responds(to: Selector((which))) ? (page.value(forKey: which) as? NSNumber)?.int32Value ?? 0 : 0
    }
    private func asks() {
        (asked, silent, idle, whom) = (loads, 0, 0, view)
        worked = view.map(Self.work) ?? .infinity
        let mine = loads
        view?.evaluateJavaScript(Self.tellsBox) { [weak self, weak view] said, _ in
            guard let self, self.view === view else { return }
            self.asked = nil
            if let said = said as? String, self.loads == mine { (self.answered, self.inBox) = (mine, said) }
        }
    }
    private var lookedAt = 0.0, blank = 0
    private var asked: Int?, answered: Int?  // (the load of her page that was asked and is silent yet, and the last one that has answered)
    private var silent = 0, idle = 0  // (looks since it was asked, and those of them in which its program did nothing)
    private var worked = Double.infinity  // (s of the processor its first thread had used at the last look)
    /// What a page's program has done so far: the time of its first thread, which makes the page and answers for it. Not to be
    /// read: endless, so that its page is never taken for one that stands still.
    private static func work(of page: WKWebView) -> Double {
        let pid = program("_webProcessIdentifier", of: page)
        guard pid > 0 else { return .infinity }
        var thread: UInt64 = 0, it = proc_threadinfo()
        let size = Int32(MemoryLayout<proc_threadinfo>.size)
        guard proc_pidinfo(pid, PROC_PIDLISTTHREADS, 0, &thread, 8) == 8,
              proc_pidinfo(pid, PROC_PIDTHREADINFO, thread, &it, size) == size else { return .infinity }
        return Double(it.pth_user_time + it.pth_system_time) / 1e9
    }
    private var patience = 6, steady = 0.0  // (the looks a silent page is given, and since when every answer has come before the next look)
    private var inBox = ""  // (what stands in its box, told at each change and at each answer: it goes back into the box of the page that comes)
    private weak var whom: WKWebView?  // (the page that was asked)
    private static let tellsBox = """
        (() => {
            const box = () => document.querySelector('.vx-composer textarea:not([data-editing])')?.value
            const tell = () => { if (box() !== undefined) webkit.messageHandlers.appearance.postMessage({ box: box() }) }
            if (!window.vivTold) for (const kind of ['input', 'keyup', 'click']) addEventListener(kind, () => setTimeout(tell), true)
            window.vivTold = true
            return box() ?? ''
        })()
        """
    private func keepsTyped() {
        typed.left = [inBox, typed.left].filter { !$0.isEmpty }.joined(separator: "\n")
        inBox = ""
    }
    /// The program of a page that no longer answers ends here and now: awake after all, it would listen and speak beside the new one.
    private func ends(_ old: WKWebView) {
        old.configuration.userContentController.removeAllScriptMessageHandlers()
        (old.navigationDelegate, old.uiDelegate) = (nil, nil)
        let kill = Selector(("_killWebContentProcessAndResetState"))
        if old.responds(to: kill) { old.perform(kill) } else { note("window: this WebKit ends a page's program only by itself") }
    }
    /// A page of its own program, in the place of one that no longer answers, that the person asked to have again, or of the version before.
    private func anew(_ why: String) {
        guard let old = view, let win else { return }
        note("window: \(why), a new one takes its place")
        if matches(old.url) { target = old.url }
        openingWords?.drop("let go: \(why)")
        ends(old)
        retry?.cancel()
        clearRecovery()
        keepsTyped()
        let browser = webView(in: old.frame)
        view = browser
        win.contentView = browser
        win.makeFirstResponder(browser)
        apply(defaults.string(forKey: "workspace.appearance") ?? "system")
        (asked, ready, attempts, startProblem) = (nil, false, 0, false)
        asSeen = target.flatMap { lastSeen(for: $0) }
        offerRecovery(opening, action: nil)
        load()
    }
    /// Ending WebKit can skip pagehide. Give the page time to leave its room before the next window needs it.
    func leaveRoom(_ finished: @escaping () -> Void) {
        guard let view else { return finished() }
        var left = false
        func once() {
            guard !left else { return }
            left = true
            finished()
        }
        view.callAsyncJavaScript("await window.vivLeave?.()", arguments: [:], in: nil, in: .page) { _ in once() }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.75) { once() }  // (a page that no longer answers)
    }

    /// A page open through a whole switch is still the version before's. It is loaded once more, where it stands. While somebody
    /// talks in it, or words or files in it are not sent, it stays as it is until a later look (each 2 minutes). Talk left on
    /// where nobody speaks holds nothing: it is on again by itself (keepsTalking).
    func renew() {
        let now = releaseStamp()
        guard now != nil, loadedOn != nil, loadedOn != now else { return }
        guard let old = view else { return }
        func replace() {
            leaveRoom {
                guard self.view === old else { return }
                if self.put != nil { self.win?.close(); return }
                // A file or words may have arrived while the old page was leaving. Keep it and resume that visit.
                func resume() { old.evaluateJavaScript("window.vivResume?.()") }
                self.ifNothingHeld(talking: Self.talks() != nil && !talkedJustNow(), otherwise: resume) {
                    guard self.openingWords == nil else { return resume() }
                    self.anew("an update moved in while it was open")
                }
            }
        }
        if put != nil { return replace() }
        guard openingWords == nil else { return }  // (said at the opening and not with her yet: the page that stands here takes them)
        ifNothingHeld(talking: Self.talks() != nil && !talkedJustNow(), replace)
    }
    /// An update moves in while her page stands here: her parts go and come back, and the page says that, not that something is
    /// wrong (window.vivUpdates: call/ui/lib/start-call.ts). Told at each look while it lasts, so a page loaded since knows it.
    func tellUpdate(_ now: Bool) {
        guard now || updates else { return }
        updates = now
        view?.evaluateJavaScript("window.vivUpdates = \(now)")
    }
    /// Something its Settings page shows changed on this Mac: the page looks at once (lib/use-settings.ts).
    func lookAgain() { view?.evaluateJavaScript("window.dispatchEvent(new Event('vs-look'))") }
    /// Runs `go` if her page is there and nothing in it would be lost: no microphone on, no words or files not sent, no
    /// sent line that still waits for her, no file being chosen: macOS gives it to the page that asked for it alone.
    func ifNothingHeld(talking: Bool = false, otherwise: @escaping () -> Void = {}, _ go: @escaping () -> Void) {
        guard ready, !turningOff, win?.attachedSheet == nil, let view, talking || view.microphoneCaptureState == .none else { return otherwise() }
        view.evaluateJavaScript("""
            !!window.vivDraft || !!document.documentElement.dataset.vivNoteId ||
            [...document.querySelectorAll('textarea,input')].some(e => e.value.trim()
                && !['checkbox', 'radio', 'range', 'file', 'hidden'].includes(e.type))
                || !!document.querySelector('[aria-label="Files to send"], [data-unsent]')
            """) { [weak self] held, _ in
            guard let self, self.view === view else { return }
            guard held as? Bool == false, self.ready else { return otherwise() }
            go()
        }
    }
    /// What stands typed in her page, or chosen as a file, and is not sent, or was sent and still waits for her: a number
    /// that changes with it, never the words themselves; 0 for nothing, below -1 where only sent lines wait, and -1 for a
    /// page that does not answer.
    func typedNotSent(_ tell: @escaping (Int) -> Void) {
        guard ready, let view else { return tell(0) }
        if win?.attachedSheet != nil { return tell(1) }  // (a file is being chosen)
        var told = false
        func once(_ mark: Int) { if !told { told = true; tell(mark) } }
        view.evaluateJavaScript("""
            (() => {
                const files = document.querySelector('[aria-label="Files to send"]')
                const words = document.querySelector('.vx-composer textarea')?.value.trim() ?? ''
                const waits = [...document.querySelectorAll('[data-unsent]')].map(e => '/' + e.textContent).join('')
                const draft = window.vivHolds || (window.vivDraft && !waits)
                const help = document.querySelector('[data-help] textarea')?.value ?? ''
                const note = document.documentElement.dataset.vivNoteId || (draft ? 'draft' + help : '')
                if (!words && !files && !waits && !note) return 0
                let mark = 1
                for (const sign of words + '/' + (files?.textContent ?? '') + waits + note) mark = (mark * 31 + sign.codePointAt(0)) % 1000000007
                return words || files || note ? mark + 1 : -mark - 2
            })()
            """) { said, _ in once(said as? Int ?? 0) }
        DispatchQueue.main.asyncAfter(deadline: .now() + pageAnswers) { once(-1) }
    }
    /// As above, for her page to go on in the other copy's window: nor while she works on an answer. `go` is told how much
    /// stands in the conversation, never what; -1 in Settings.
    func ifFreeToMove(_ go: @escaping (Int) -> Void) {
        ifNothingHeld { [weak self] in
            self?.view?.evaluateJavaScript("""
                location.pathname.startsWith('/settings') ? -1 : document.querySelector('.vx-thread [role="status"] .shimmer') ? null
                    : (document.querySelector('.vx-thread [data-slot="message-scroller-content"]')?.textContent ?? '').length
                """) { said, _ in if let said = said as? Int { go(said) } }
        }
    }
    // A window app of its own (ViventiumLocalUI, tools/menubar/local_workspace.py) may name a starter for its page.
    private var launcher: URL? {
        (Bundle.main.object(forInfoDictionaryKey: "ViventiumLocalStart") as? String).map { URL(fileURLWithPath: $0) }
    }
    private func clearRecovery() {
        if let sheet = recovery as? Cover, sheet.box != nil {
            typed = (sheet.lines, sheet.left)
            sheet.leaves = true
            win?.makeFirstResponder(view)
        }
        recovery?.removeFromSuperview()
        recovery = nil
    }
    /// Her page is loaded some seconds before it draws: its words are made in it. The window's own sheet stands until they are
    /// on it, with the opening line from 2 s on. Behind 8 s any words of its own will do, but while its talk is not there yet
    /// (.vx-opening: it comes with 'Settings' over an empty room) or with none, the sheet stays: nobody looks at an empty window.
    /// Unseen, nobody waits for it: there it is drawn once her conversation stands in it as in the page it takes the place of.
    private func whenDrawn() {
        let whole = unseen && after == nil
        drawing = true
        looks += 1
        let mine = (loads, looks)
        let waiting = waitingForFrames == loads
        if !whole && !waiting {
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(drawingLimit)) { [weak self] in
                guard let self, self.loads == mine.0, !self.drawn, self.put == nil else { return }
                (self.recovery as? Cover)?.offerReload?()
                self.view?.evaluateJavaScript("document.querySelector(':not([hidden]) > .vx-opening') ? 'opening mark' : document.body?.innerText.trim() ? null : 'no text'") { result, _ in
                    if let why = result as? String { note("window: waiting for the page (\(why))") }
                }
            }
        }
        let there = { [weak self] in
            guard let self, (self.loads, self.looks) == mine, !self.drawn else { return }
            self.drawn = true
            self.wakes()
            if self.put != nil { return self.stands() }  // (made ahead, it has to be loaded too: didFinish)
            self.painted = true
            if self.after != nil { return self.givesWay() }
            if self.unseen { tell(["pageDrawn": true]) }
        }
        view?.callAsyncJavaScript("""
            return await new Promise(done => {
                const joined = () => performance.now() > joining
                    || (document.querySelector('.vx-conversation') && !document.querySelector('.vx-connect')
                        && (!words || document.querySelector('.vx-thread [data-message-id]')))
                // (its picture stands: until the last lines, her box and her face are there as in it, on the screen)
                const asSeen = () => !seen || (!document.hidden && (location.pathname !== '/' || (document.querySelector('.vx-composer textarea')
                    && document.querySelector('.vx-thread [data-message-id]') && (!face || document.querySelector('canvas[data-body]')))))
                const from = whole ? 0 : performance.now()
                const look = () => {
                    const late = performance.now() - from >= limit
                    const there = !document.querySelector(':not([hidden]) > .vx-opening')
                        && ((late && !whole) || ((!whole || joined()) && asSeen() && document.readyState !== 'loading'))
                        && [...(document.body?.querySelectorAll('*') ?? [])].some(e => !e.children.length && e.textContent.trim()
                            && !e.matches('script, style, noscript, template')
                            && (!e.checkVisibility || e.checkVisibility({ opacityProperty: true, visibilityProperty: true })))
                    if (!there) return !(whole && late) && setTimeout(look, late ? 200 : 40)
                    if (whole) setTimeout(() => done(document.hidden), 1000)  // (her face and the lines fade in)
                    else if (document.hidden) done()
                    else if (seen) setTimeout(done, Math.min(400, Math.max(0, from + limit - performance.now())))  // (her face fades in under it, within the limit)
                    else {
                        const timer = waiting ? 0 : setTimeout(() => done('no frame'), 1000)
                        requestAnimationFrame(() => requestAnimationFrame(() => { clearTimeout(timer); done() }))
                    }
                }
                look()
            })
            """, arguments: ["limit": whole ? Int(unseenLimit * 1000) : drawingLimit, "whole": whole, "words": words ?? 1,
                             "seen": asSeen != nil, "face": asSeen?.said.face == true,
                             "joining": joiningLimit * 1000, "waiting": waiting], in: nil, in: .page) { [weak self] in
            guard case .success(let hidden) = $0, let self, (self.loads, self.looks) == mine else { return }
            self.answered = mine.0
            if hidden as? String == "no frame" {
                note("window: waiting for the page (no frame)")
                self.waitingForFrames = mine.0
                return self.whenDrawn()
            }
            if whole { note("window: her page is drawn, for the other copy's to give way (hidden: \(hidden ?? "-"))") }
            there()
        }
    }
    private var asSeen: LastSeen?  // (for this opening)
    private var changesAtLoad: String?  // (what was forgotten since may still stand in this page)
    private var typed = (lines: [String](), left: "")  // (on that picture, until her page has it)
    private var looks = 0, waitingForFrames: Int?
    private var dark: Bool { win?.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua }
    private func lastSeen(for url: URL) -> LastSeen? {
        guard !separate, !ahead, !unseen, ["", "/"].contains(url.path), url.fragment == nil, let size = view?.bounds.size,
              let kept = LastSeen.read(), kept.width == size.width, kept.height == size.height, kept.dark == dark else { return nil }
        return kept
    }
    /// Her page opens in the layout of that picture, so nothing moves as the one gives way to the other (agent-session-block.tsx).
    private func asLeft(_ last: LastSeen?) {
        if last?.said.compact == true { view?.evaluateJavaScript("window.vivAsLeft = true") }
    }
    // (a button is known by its words and by whether it is on, a link by where it goes: never by its place)
    private static let sign = """
        const sign = (e) => [e.getAttribute('aria-label') || e.textContent.trim(), e.getAttribute('aria-pressed'), e.getAttribute('href')].join('|')
        const found = () => [...document.querySelectorAll('button, a')].filter(e => (e.matches('a') || !e.closest('.vx-thread')) && e.checkVisibility())
        const listens = (e) => !!e.closest('.vx-mode-choices, [aria-label="Toggle microphone"]')

        """
    /// Told by her page a moment after the conversation in sight last changed, at its end and with nothing half done in it: then
    /// that is how her window was last seen, however this app ends.
    private func watch(first: Bool) {
        guard !separate, let view else { return }
        let mine = loads
        view.callAsyncJavaScript(Self.sign + """
            return await new Promise(done => {
                const half = '[role="dialog"], [aria-label="Files to send"], [data-unsent], [data-worker-approval="open"], .vx-thread .shimmer,'
                    + '[data-help]:not(:empty), [aria-label="Stop"], .vx-connect[data-problem], .vx-connect[data-late], .vx-compose-wrap [role="alert"]'
                let timer
                const look = () => {
                    const box = document.querySelector('.vx-composer textarea'), thread = document.querySelector('[data-slot="message-scroller-viewport"]')
                    if (location.pathname !== '/' || !box || box.value || document.querySelector(half) || !thread?.querySelector('[data-message-id]')
                        || thread.scrollHeight - thread.scrollTop - thread.clientHeight > 4) return
                    changes.disconnect()
                    removeEventListener('resize', soon)
                    const at = box.getBoundingClientRect(), its = getComputedStyle(box), n = parseFloat
                    done(JSON.stringify({
                        face: !!document.querySelector('canvas[data-body]'), compact: !!document.querySelector('.vx-conversation[data-compact="true"]'),
                        box: [at.x + n(its.paddingLeft), at.y + n(its.paddingTop), at.width - n(its.paddingLeft) - n(its.paddingRight),
                            at.height - n(its.paddingTop) - n(its.paddingBottom), n(its.fontSize)],
                        buttons: found().map(e => { const r = e.getBoundingClientRect(); return { at: [r.x, r.y, r.width, r.height], sign: sign(e), listens: listens(e) } }) }))
                }
                const soon = () => { clearTimeout(timer); timer = setTimeout(look, 1500) }
                const changes = new MutationObserver(soon)
                changes.observe(document, { subtree: true, childList: true, characterData: true,
                    attributeFilter: ['data-size', 'data-compact', 'data-body', 'hidden', 'aria-pressed'] })  // (Talk or the microphone turned on or off: the picture as it stands then)
                changes.observe(document.documentElement, { childList: true, attributeFilter: ['class'] })
                addEventListener('resize', soon)
                if (first) soon()
            })
            """, arguments: ["first": first], in: nil, in: .defaultClient) { [weak self] in
            guard let self, self.loads == mine, case .success(let told) = $0 else { return }
            if let told = told as? String, let said = try? JSONDecoder().decode(LastSeen.Said.self, from: Data(told.utf8)) { self.keepAsSeen(said) }
            self.watch(first: false)
        }
    }
    private func keepAsSeen(_ said: LastSeen.Said) {
        guard put == nil, hasDrawn, !unseen, !painting, recovery == nil, !turningOff, let view else { return }
        guard let changes = LastSeen.changes(), changes == changesAtLoad else { return LastSeen.gone() }
        let mine = loads, size = view.bounds.size
        let seen = LastSeen(width: size.width, height: size.height, dark: dark, changes: changes, said: said)
        let how = WKSnapshotConfiguration()
        how.afterScreenUpdates = false
        view.takeSnapshot(with: how) { [weak self] image, _ in
            guard let self, self.loads == mine, view.url?.path == "/", view.bounds.size == size,
                  let made = image?.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return }
            LastSeen.desk.async {
                var seen = seen
                seen.picture = NSBitmapImageRep(cgImage: made).representation(using: .png, properties: [:]) ?? Data()
                seen.keep()
            }
        }
    }
    /// Her page stands. What was sent on its picture goes to her first, line by line, while the picture still takes what is
    /// typed. Then the rest goes into her box, a press to its button, and the picture melts into her page.
    private func wakes() {
        asSeen = nil
        guard let sheet = recovery as? Cover else { return clearRecovery() }
        guard sheet.box != nil || sheet.used else {
            clearRecovery()
            typed = ([], "")
            return
        }
        let mine = loads
        guard let line = sheet.lines.first else {
            // (a word an input method is still at ends in the box it began in, for 10 s: her page would get its letters, and the method a new word)
            guard sheet.waited < 100, (sheet.box?.currentEditor() as? NSTextView)?.hasMarkedText() == true else { return melts(sheet) }
            sheet.waited += 1
            return DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { [weak self, weak sheet] in
                if let self, let sheet, self.loads == mine, self.recovery === sheet { self.wakes() }
            }
        }
        sheet.goes = true
        view?.callAsyncJavaScript(Self.puts + """
            const own = box?.value
            if (!box) return false
            put(line, 0)  // (no place for the / and @ list: Return sends the line as it was typed)
            const sends = async () => {
                for (let n = 0; n < 5; n++) await null  // (her page takes it up, before any key)
                box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
                await new Promise(done => setTimeout(done, 30))
            }
            await sends()
            if (box.value === line) await sends()
            if (own && !box.value) put(own)
            return true
            """, arguments: ["line": line], in: nil, in: .defaultClient) { [weak self, weak sheet] in
            sheet?.goes = false
            guard let self, self.loads == mine, let sheet, self.recovery === sheet else { return }
            guard case .success(let taken) = $0, taken as? Bool == true else { return self.melts(sheet) }
            if sheet.lines.first == line { sheet.lines.removeFirst() }
            self.wakes()
        }
    }
    private static let puts = """
        const box = document.querySelector('.vx-composer textarea')
        const put = (words, at = words.length) => {
            Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, words)
            box.setSelectionRange(at, at)
            box.dispatchEvent(new Event('input', { bubbles: true }))
        }

        """
    private func melts(_ sheet: Cover) {
        note("window: opened as it was last seen, her page is there after \(String(format: "%.1f", -(sheet.opens ?? Date()).timeIntervalSinceNow)) s")
        let left = sheet.lines.isEmpty ? sheet.left : "", onAgain = sheet.silenced && !sheet.pressedOff
        typed = (sheet.lines, sheet.left)  // (until her box has it)
        let cursor = sheet.box?.currentEditor().map { $0.string.utf16.count - NSMaxRange($0.selectedRange) } ?? 0  // (from the end)
        recovery = nil
        sheet.leaves = true
        if sheet.box != nil { win?.makeFirstResponder(view) }
        if !left.isEmpty || !sheet.pressed.isEmpty {
            view?.callAsyncJavaScript(Self.sign + Self.puts + """
                if (box && left) {  // (her page may have put the same words back itself)
                    const all = left.startsWith(box.value) ? left : box.value + left
                    put(all, all.length - cursor)
                }
                for (let n = 0; n < 5; n++) await null
                // (Talk, Quiet, Listen or the microphone pressed there is pressed to be on: one that came on by itself meanwhile is left on.
                // One pressed while it showed as on, as this app kept what was said, is pressed to be off)
                const off = (its) => its.replace('|true|', '|false|'), lit = (e) => e.getAttribute('aria-pressed') === 'true'
                // (its own button, also where Settings lies over it by now)
                const all = () => [...document.querySelectorAll('button')].filter(listens)
                const hers = () => all().filter(e => off(sign(e)) === off(ears)).sort((a, b) => b.checkVisibility() - a.checkVisibility())[0]
                const its = ears ? hers() : null, on = all().some(lit)
                if (its && lit(its) === toOff) its.click()
                // (pressed to be off: her page takes it at once, but its Talk may come on by
                // itself a moment later still. So for 3 s it is pressed again while it shows on, until the person presses there themselves:
                // on Talk, Quiet, Listen or the microphone. What they write or open meanwhile does not end it)
                if (its && toOff) (async () => {
                    let theirs = false
                    const mine = (e) => { if (e.isTrusted && e.target instanceof Element && listens(e.target)) theirs = true }
                    for (const kind of ['pointerdown', 'keydown']) addEventListener(kind, mine, true)
                    const last = Date.now() + 30000
                    for (let until = Date.now() + 3000; Date.now() < until && !theirs; ) {
                        await new Promise((go) => setTimeout(go, 50))
                        const now = hers()
                        if (theirs || !now || !lit(now)) continue
                        if (now.disabled) until = Math.min(Date.now() + 3000, last)  // (it takes no press yet: from when it does)
                        else now.click()
                    }
                    for (const kind of ['pointerdown', 'keydown']) removeEventListener(kind, mine, true)
                })()
                const other = pressed === ears ? [] : found().filter(e => sign(e) === pressed)
                if (other.length === 1) other[0].click()
                return { box: !!box, on }
                """, arguments: ["left": left, "cursor": cursor, "pressed": sheet.pressed, "ears": sheet.ears, "toOff": sheet.pressedOff], in: nil, in: .defaultClient) { [weak self] in
                guard let self, case .success(let said) = $0, let now = said as? [String: Bool] else { return }
                if !left.isEmpty, now["box"] == true { (self.inBox, self.typed) = (left, ([], "")) }
                // (off and on again on that picture, and on in her page all the while: that page has nothing new to say of it)
                if onAgain, now["on"] == true, self.view != nil, self.put == nil { self.keepsTalking(true) }
            }
        } else if sheet.lines.isEmpty { typed = ([], "") }
        NSAnimationContext.runAnimationGroup({ $0.duration = 0.2; sheet.animator().alphaValue = 0 }, completionHandler: { sheet.removeFromSuperview() })
    }
    /// Her page puts the cursor in its own box as it is drawn, and WebKit gives it the keyboard with that. As long as the picture
    /// over it takes what is written, the keyboard stays there: what was typed or sent in between went to the empty box below.
    private final class HerWindow: NSWindow {
        // (painted ahead and clear, nobody asked for it: setup's window closed just then gives it no keyboard, which would show it)
        override var canBecomeKey: Bool { !(MacWorkspace.shared.painting && !MacWorkspace.shared.comesSoon) && super.canBecomeKey }
        override func makeFirstResponder(_ next: NSResponder?) -> Bool {
            let written = contentView?.subviews.contains { ($0 as? Cover).map { $0.box != nil && !$0.leaves } ?? false } ?? false
            return !(written && next is WKWebView) && super.makeFirstResponder(next)
        }
    }
    private final class Cover: NSView, NSTextFieldDelegate {
        var opens: Date?  // (since when it covers an opening)
        var offerReload: (() -> Void)?
        weak var hint: NSTextField?
        private(set) var seen: NSBitmapImageRep?, box: NSTextField?, pressed = "", buttons = [LastSeen.Button]()
        /// Her mode or microphone as pressed last, whatever else is pressed there behind it; to be off or on; and whether it was
        /// pressed off there at all.
        private(set) var ears = "", pressedOff = false, silenced = false
        private let patch = NSView()  // (over the words that stand in an empty box)
        private var veils = [NSView](), itsEars = [NSView]()  // (itsEars: the veils over her mode and microphone)
        /// This app keeps what is said (OpeningWords): her mode and microphone, lit in the picture, then show as on, as they are.
        var hears = false { didSet { itsEars.forEach { $0.isHidden = hears } } }
        var earsPressed: ((Bool) -> Void)?  // (her mode or microphone pressed on the picture while this app keeps what is said; to be off)
        var lines = [String](), kept = "", leaves = false, waited = 0, goes = false  // (goes: the first line is on its way to her)
        private var sent = false  // (a line sent stays in the box, chosen, until the next one is begun)
        private var text: String { box.map { $0.currentEditor()?.string ?? $0.stringValue } ?? kept }
        var left: String { sent ? "" : text }
        var used: Bool { !lines.isEmpty || !left.isEmpty || !pressed.isEmpty }
        /// As her window was last seen, with a box that takes words.
        func stands(as last: LastSeen) {
            let its = last.said.box
            guard box == nil, its.count == 5, let made = NSBitmapImageRep(data: last.picture) else { return }
            seen = made
            buttons = last.said.buttons
            let place = NSRect(x: its[0], y: bounds.height - its[1] - its[3], width: its[2], height: its[3])
            let across = Double(made.pixelsWide) / bounds.width, down = Double(made.pixelsHigh) / bounds.height
            patch.frame = place
            patch.wantsLayer = true
            patch.layer?.backgroundColor = made.colorAt(x: Int((place.maxX - 2) * across), y: Int((bounds.height - place.midY) * down))?.cgColor
            patch.isHidden = kept.isEmpty
            for lit in buttons where lit.sign.contains("|true|") {  // (not on yet: her microphone, above all, unless this app hears)
                let veil = NSView(frame: area(of: lit))
                veil.wantsLayer = true
                veil.layer?.backgroundColor = (window?.backgroundColor ?? .windowBackgroundColor).withAlphaComponent(0.7).cgColor
                addSubview(veil)
                veils.append(veil)
                if lit.listens { itsEars.append(veil) }
                veil.isHidden = hears && lit.listens
            }
            let field = NSTextField(string: kept)
            field.frame = place.insetBy(dx: -2, dy: 0)
            field.isBordered = false
            field.drawsBackground = false
            field.focusRingType = .none
            field.font = .systemFont(ofSize: its[4])
            field.cell?.usesSingleLineMode = true
            field.cell?.isScrollable = true
            field.setAccessibilityLabel("What’s on your mind?")
            field.delegate = self
            addSubview(patch)
            addSubview(field)
            box = field
            window?.makeFirstResponder(field)
            field.currentEditor()?.selectedRange = NSRange(location: (kept as NSString).length, length: 0)
        }
        func controlTextDidChange(_ notification: Notification) {
            if sent, lines.count > (goes ? 1 : 0), let last = lines.last, text.isEmpty || (text.hasPrefix(last) && text != last) { lines.removeLast() }  // (taken back, or gone on with)
            sent = false
            patch.isHidden = text.isEmpty || seen == nil
        }
        func control(_ control: NSControl, textView: NSTextView, doCommandBy command: Selector) -> Bool {
            if command == #selector(NSResponder.insertTab(_:)) || command == #selector(NSResponder.insertBacktab(_:)) { return true }
            guard command == #selector(NSResponder.insertNewline(_:)) else { return false }
            if NSApp.currentEvent?.modifierFlags.contains(.shift) == true { textView.insertNewlineIgnoringFieldEditor(nil); return true }
            if !left.trimmingCharacters(in: .whitespaces).isEmpty {
                lines.append(left)
                sent = true
            }
            textView.selectAll(nil)
            return true
        }
        /// It stands long: the line says why, small, right above the box, and the talk stays. (With no picture: in the middle)
        func says(_ line: NSStackView, middle: NSLayoutConstraint) {
            line.isHidden = false
            guard seen != nil else { return }
            middle.isActive = false
            line.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -(patch.frame.maxY + 22)).isActive = true
            line.edgeInsets = NSEdgeInsets(top: 5, left: 12, bottom: 5, right: 12)
            line.wantsLayer = true
            line.layer?.cornerRadius = 12
            line.layer?.backgroundColor = (window?.backgroundColor ?? .windowBackgroundColor).cgColor
        }
        /// Her window is not as it was any more (another size): what is typed stays.
        func isOver() {
            seen = nil
            patch.isHidden = true
            veils.forEach { $0.removeFromSuperview() }
            (veils, itsEars) = ([], [])
            needsDisplay = true
        }
        override func setFrameSize(_ size: NSSize) {
            if seen != nil, size != frame.size { isOver() }
            super.setFrameSize(size)
            needsDisplay = true
        }
        override func draw(_ dirty: NSRect) {
            (window?.backgroundColor ?? .windowBackgroundColor).setFill()
            dirty.fill()
            seen?.draw(in: bounds)
        }
        override func hitTest(_ point: NSPoint) -> NSView? { leaves && frame.contains(point) ? self : super.hitTest(point) }
        override func mouseDown(with event: NSEvent) {  // (nothing under it is pressed)
            guard seen != nil, !leaves else { return }
            let at = convert(event.locationInWindow, from: nil)
            guard let it = buttons.last(where: { area(of: $0).contains(at) }) else { return }
            if it.listens, event.clickCount > 1, ears == it.sign { return }  // (a double click is one press: it never turns on what it turned off)
            pressed = it.sign
            if it.listens {
                (ears, pressedOff) = (it.sign, hears && it.sign.contains("|true|"))
                silenced = silenced || pressedOff
            }
            if hears && it.listens { earsPressed?(pressedOff) }  // (off, Quiet or another mode: what is kept goes; a press elsewhere keeps it)
            if it.listens { hears = false }
        }
        private func area(of button: LastSeen.Button) -> NSRect {
            NSRect(x: button.at[0], y: bounds.height - button.at[1] - button.at[3], width: button.at[2], height: button.at[3])
        }
        override func rightMouseDown(with event: NSEvent) {}
        override func scrollWheel(with event: NSEvent) {}
    }
    private func offerRecovery(_ text: String, action: String? = "Try Again") {
        guard let container = win?.contentView else { return }
        let before = recovery as? Cover, since = before?.opens ?? Date()
        if text == opening, before?.box != nil { return }  // (her window as last seen stands already, or what is typed on it)
        clearRecovery()
        let label = NSTextField(wrappingLabelWithString: text)
        label.isSelectable = false  // (a click on it would take the keyboard from her page)
        label.maximumNumberOfLines = 0
        label.alignment = .center
        label.preferredMaxLayoutWidth = 390
        let stack = NSStackView(views: [label])
        stack.orientation = .vertical
        stack.spacing = 6
        stack.translatesAutoresizingMaskIntoConstraints = false
        if let action { stack.addArrangedSubview(NSButton(title: action, target: self, action: #selector(reloadPressed))) }
        let sheet = Cover(frame: container.bounds)  // (over her page while it draws: one line at a time)
        sheet.autoresizingMask = [.width, .height]
        sheet.addSubview(stack)
        container.addSubview(sheet)
        stack.centerXAnchor.constraint(equalTo: sheet.centerXAnchor).isActive = true
        let middle = stack.centerYAnchor.constraint(equalTo: sheet.centerYAnchor)
        middle.isActive = true
        recovery = sheet
        (sheet.lines, sheet.kept) = typed
        sheet.hears = openingWords != nil
        sheet.earsPressed = { [weak self] off in
            self?.openingWords?.drop("let go: her mode or microphone pressed on the picture of her window")
            // (pressed to be off: Talk is not kept for the next opening, and a page that has begun does not go on in it by itself)
            guard off else { return }
            self?.keepsTalking(false)
            self?.view?.evaluateJavaScript("window.vivTalks = undefined")
        }
        guard text == opening else { return }
        // Opening is said only once it has taken two seconds, as her page says its own (call/ui/styles/shell.css), or ten while
        // she starts behind it.
        sheet.hint = label
        sheet.opens = since
        sheet.offerReload = { [weak self, weak sheet] in  // (keep the same box and all its waiting lines)
            guard let self, let sheet else { return }
            sheet.offerReload = nil
            stack.addArrangedSubview(NSButton(title: "Reload", target: self, action: #selector(reloadPressed)))
            if stack.isHidden { sheet.says(stack, middle: middle) }
        }
        // Her window as it was last seen says nothing for as long, and then that line comes over it: never an empty page again.
        let left = (starts || asSeen != nil ? 10 : 2) + since.timeIntervalSinceNow
        if left > 0, let asSeen, asSeen.changes == LastSeen.changes(), asSeen.width == sheet.bounds.width, asSeen.height == sheet.bounds.height {
            sheet.stands(as: asSeen)
        }
        stack.isHidden = left > 0
        if left > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + left) {
                if !sheet.leaves && stack.isHidden { sheet.says(stack, middle: middle) }
            }
        }
    }
    /// What the window knows went wrong, and only that: her page that never answered (0), this copy's start file missing
    /// (66), or there but not readable (13: macOS's Files & Folders). A start file's problem is said once, never retried over.
    private func problem(_ code: Int32) {
        retry?.cancel()
        startProblem = code != 0
        // (her page cannot be started, or has not answered for about a minute while no start of hers is at work behind it: it
        // is not on its way, so what is said is let go and the microphone closes. A start at work never says it (failed()): a
        // slow one keeps what is said, within OpeningWords.held; so does an update that moves in, behind which her page comes
        // back by itself. One that comes later still keeps its own from there)
        if code != 0 || !updates {
            openingWords?.drop(code == 0 ? "let go: her page did not answer" : "let go: her page could not be started")
        }
        offerRecovery(code == 66 ? "This copy is missing required files. Open the original Viventium AI app or restore the workspace."
            : code == 13 ? "Viventium AI could not open its start file. Allow it in System Settings → Privacy & Security → Files & Folders."
            : "Viventium AI's page did not answer. Reload to try again.", action: code == 0 ? "Reload" : "Try Again")
    }
    private func launch() {
        guard let launcher, FileManager.default.isExecutableFile(atPath: launcher.path) else { problem(66); return }
        let process = Process()
        process.executableURL = launcher
        process.arguments = ["up"]
        process.standardInput = FileHandle.nullDevice
        starter = process
        do { try process.run() } catch {
            let said = error as NSError, under = said.userInfo[NSUnderlyingErrorKey] as? NSError
            let denied = said.code == NSFileReadNoPermissionError || [said, under].contains { e in
                e?.domain == NSPOSIXErrorDomain && (e?.code == Int(EPERM) || e?.code == Int(EACCES)) }
            problem(denied ? 13 : 66)
        }
    }
    private func failed(_ error: Error) {
        guard (error as NSError).code != NSURLErrorCancelled, view != nil, !startProblem else { return }
        if put != nil { win?.close(); return }  // (nobody waits for it: made anew when it is asked for)
        ready = false
        loads += 1  // (nothing waits for this one any more)
        retry?.cancel()
        if recovery == nil { offerRecovery(opening, action: nil) }
        if separate && attempts == 0 && starter?.isRunning != true { launch() }
        guard !startProblem else { return }
        attempts += 1
        if attempts == 24 && !starts { problem(0) }  // (said once, and still tried: after a slow start or update her page opens by itself)
        let work = DispatchWorkItem { [weak self] in self?.load() }
        retry = work
        DispatchQueue.main.asyncAfter(deadline:.now() + (starts && attempts < 100 ? 0.3 : min(4, 0.35 * Double(attempts))), execute:work)
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { failed(error) }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed(error) }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if webView === view { stopNoteInput() }
        if matches(webView.url) { target = webView.url }
        keepsTyped()
        if put != nil { win?.close(); return }
        ready = false  // (nothing of it stands in the window any more)
        reload()
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard matches(webView.url) else { return }
        attempts = 0
        retry?.cancel()
        ready = true
        if !shown {  // (its one line: when the conversation is first in the window, for a timed open)
            shown = true
            print("Viventium AI window: page shown")
            fflush(stdout)
        }
        if let cmd = pending { pending = nil; send(cmd) }
        stands()
        watch(first: true)
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if matches(url) || (url.scheme == "blob" && trusted(action.sourceFrame)) {
            if action.shouldPerformDownload { decisionHandler(.download); return }
            if action.targetFrame == nil { decisionHandler(.cancel); webView.load(action.request); return }
            decisionHandler(.allow)
            return
        }
        if action.navigationType == .linkActivated && trusted(action.sourceFrame)
            && (["https","http","mailto","tel","tg"].contains(url.scheme ?? "")
                || ["Accessibility", "ScreenCapture"].contains(where: {
                    url.absoluteString == "x-apple.systempreferences:com.apple.preference.security?Privacy_" + $0
                })) {  // (a link in her reply: your browser, as before)
            if !SetupBrowser.openExtension(url) { NSWorkspace.shared.open(url) }
        }
        decisionHandler(.cancel)
    }
    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let attachment = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().hasPrefix("attachment") == true
        decisionHandler(response.canShowMIMEType && !attachment ? .allow : .download)
    }
    // WebKit needs a new file even after Replace. Only a completed download may take the chosen name.
    private struct SavedVersion: Equatable {
        let device: dev_t, inode: ino_t, seconds: time_t, nanos: Int
        static func read(_ url: URL) throws -> Self? {
            var info = stat()
            guard lstat(url.path, &info) == 0 else {
                if errno == ENOENT { return nil }
                throw CocoaError(.fileReadUnknown)
            }
            guard info.st_mode & S_IFMT == S_IFREG else { throw CocoaError(.fileWriteNoPermission) }
            return Self(device: info.st_dev, inode: info.st_ino,
                        seconds: info.st_ctimespec.tv_sec, nanos: info.st_ctimespec.tv_nsec)
        }
    }
    private enum Save {
        case requested, choosing(NSSavePanel), writing(URL, to: URL, replacing: SavedVersion?)
    }
    private var saves: [WKDownload: Save] = [:]
    private func receive(_ download: WKDownload) {
        guard saves[download] == nil else { return }
        saves[download] = .requested
        download.delegate = self
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { receive(download) }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { receive(download) }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping @MainActor (URL?) -> Void) {
        guard case .requested? = saves[download] else { return completionHandler(nil) }
        guard let win, let view, download.webView === view else {
            saves[download] = nil
            return completionHandler(nil)
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
        saves[download] = .choosing(panel)
        panel.beginSheetModal(for: win) { [weak self] result in
            guard let self, case .choosing? = self.saves.removeValue(forKey: download),
                  result == .OK, self.win === win, self.view === view else { return completionHandler(nil) }
            do {
                guard let url = panel.url else { throw CocoaError(.fileWriteUnknown) }
                let version = try SavedVersion.read(url)
                let part = url.deletingLastPathComponent().appendingPathComponent("." + UUID().uuidString + ".part")
                self.stopSaves(to: url)
                self.saves[download] = .writing(part, to: url, replacing: version)
                completionHandler(part)
            } catch {
                completionHandler(nil)
                self.saveFailed()
            }
        }
    }
    private func stopSaves(to target: URL? = nil) {
        for (download, save) in saves {
            if let target { guard case .writing(_, target, _) = save else { continue } }
            saves[download] = nil  // Ignore any late finish, including one during cancellation.
            switch save {
            case .choosing(let panel): panel.cancel(nil)
            case .writing(let part, _, _): download.cancel { _ in unlink(part.path) }
            case .requested: download.cancel(nil)
            }
        }
    }
    private func saveFailed() {
        guard let win else { return }
        let alert = NSAlert()
        alert.messageText = "Couldn’t save this file"
        alert.informativeText = "Try a different name or folder."
        alert.beginSheetModal(for: win)
    }
    func downloadDidFinish(_ download: WKDownload) {
        guard case let .writing(part, url, version)? = saves.removeValue(forKey: download) else { return }
        do {
            guard try SavedVersion.read(part) != nil, try SavedVersion.read(url) == version,
                  renamex_np(part.path, url.path, version == nil ? UInt32(RENAME_EXCL) : 0) == 0 else {
                throw CocoaError(.fileWriteUnknown)
            }
        } catch {
            unlink(part.path)
            saveFailed()
        }
    }
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard let save = saves.removeValue(forKey: download) else { return }
        if case .choosing(let panel) = save { panel.cancel(nil) }
        if case .writing(let part, _, _) = save {
            unlink(part.path)
            return saveFailed()
        }
        if download.webView === view, (error as? URLError)?.code != .cancelled,
           (error as? CocoaError)?.code != .userCancelled { saveFailed() }
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard trusted(frame), let win else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: win) { completionHandler($0 == .OK ? panel.urls : nil) }
    }
    // The idle queue owns memory only. Start and stop run serially on the
    // main actor, after the active press and page have been checked.
    // The video device's transport identifies a software feed. A source name
    // or the number of lenses on a real camera tells us nothing about that.
    private func physicalCameras() -> [String]? {
        guard AVCaptureDevice.authorizationStatus(for: .video) == .authorized else { return nil }
        let cameras = AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera, .continuityCamera, .external],
                                                       mediaType: .video, position: .unspecified).devices.filter { $0.isConnected }
        return cameras.filter { UInt32(bitPattern: $0.transportType) != kAudioDeviceTransportTypeVirtual }.map(\.localizedName)
    }
    private var noteSource: NoteSamples?
    private var filmInput = false
    private var noteReady: NoteSamples?
    private var sounding: String?
    private var pendingNote: String?
    private var interruptedNote: (id: String, tail: String)?
    private var requestedSound: (@MainActor @Sendable (Any?, String?) -> Void)?
    private var noteWatch: Timer?
    private var firstNotePacket = false

    @discardableResult private func stopNoteInput(preserve: Bool = false) -> Any {
        pendingNote = nil
        noteWatch?.invalidate()
        noteWatch = nil
        let finished = noteSource?.stop() == true
        let tail = noteSource?.take(final: true)?.0.base64EncodedString() ?? ""
        if preserve, let sounding { interruptedNote = (sounding, tail) }
        noteSource = nil
        filmInput = false
        sounding = nil
        requestedSound?(false, nil)
        requestedSound = nil
        if finished { return tail }
        return ["partial": tail]
    }
    private func giveSound() {
        guard let reply = requestedSound, let (bytes, first) = noteSource?.take() else { return }
        requestedSound = nil
        if firstNotePacket, let first { reply([bytes.base64EncodedString(), first], nil) }
        else { reply(bytes.base64EncodedString(), nil) }
        firstNotePacket = false
    }
    private func noteInput(_ message: WKScriptMessage, _ reply: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard let pair = message.body as? [String], pair.count == 2,
              let view, message.webView === view, message.frameInfo.webView === view,
              hersLoaded, let url = view.url, url.path.isEmpty || url.path == "/", let listener
        else { return reply(false, nil) }
        let id = pair[0], ask = pair[1]
        if ask == "permission" || ask == "videoPermission" {
            switch microphoneNow() {
            case "allowed":
                let camera = ask == "videoPermission" && AVCaptureDevice.authorizationStatus(for: .video) == .authorized
                return reply(camera ? "camera" : "granted", nil)
            case "ask": return reply("prompt", nil)
            default: return reply("denied", nil)
            }
        }
        guard !id.isEmpty else { return reply(false, nil) }
        if ask == "stop" {
            if pendingNote == id { pendingNote = nil }
            if interruptedNote?.id == id {
                let tail = interruptedNote?.tail ?? ""
                interruptedNote = nil
                return reply(["partial": tail], nil)
            }
            if id == sounding { return reply(stopNoteInput(), nil) }
            return reply(false, nil)
        }
        if id == sounding {
            if ask == "cameras", filmInput, noteCapture, trusted(message.frameInfo), WorkspaceListener.current(url) == listener {
                return reply(physicalCameras(), nil)
            }
            guard ask == "read", requestedSound == nil else { return reply(false, nil) }
            noteWatch?.fireDate = Date().addingTimeInterval(4)
            requestedSound = reply
            return giveSound()
        }
        let video = ask == "video"
        guard ask == "start" || video, noteCapture, pendingNote == nil, noteSource == nil, inFront, win?.isKeyWindow == true,
              !turningOff, put == nil, openingWords == nil, view.microphoneCaptureState == .none,
              view.cameraCaptureState == .none, WorkspaceListener.current(url) == listener
        else { return reply(false, nil) }
        guard microphoneNow() == "allowed" else { return reply(microphoneNow() == "ask" ? "ask" : "denied", nil) }
        let generation = noteGeneration
        pendingNote = id
        let read = """
            !document.hidden && !window.vivCallActive && location.pathname === '/' &&
                document.documentElement.dataset.vivNote === '\(video ? "video" : "voice")' && document.documentElement.dataset.vivNoteId
            """
        view.evaluateJavaScript(read) { [self] value, _ in
            guard self.pendingNote == id else { return reply(false, nil) }
            self.pendingNote = nil
            guard value as? String == id, self.view === view, self.noteCapture, self.noteGeneration == generation,
                  self.trusted(message.frameInfo), self.listener == listener, self.inFront, self.win?.isKeyWindow == true,
                  view.url == url, WorkspaceListener.current(url) == listener, microphoneNow() == "allowed",
                  self.openingWords == nil, self.noteSource == nil, view.microphoneCaptureState == .none,
                  !self.turningOff, self.put == nil else { return reply(false, nil) }
            let reader = self.noteReady?.current == true ? self.noteReady! : NoteSamples()
            self.noteReady = nil
            guard reader.current || reader.prepare(), reader.start() else { return reply(false, nil) }
            self.interruptedNote = nil
            self.noteSource = reader
            self.sounding = id
            self.filmInput = video
            self.firstNotePacket = true
            reader.notify = { [weak self, weak reader] in
                if self?.noteSource === reader { self?.giveSound() }
            }
            self.noteWatch = Timer.scheduledTimer(withTimeInterval: 4, repeats: false) { [weak self] _ in
                MainActor.assumeIsolated { if self?.sounding == id { self?.stopNoteInput(preserve: true) } }
            }
            reply(true, nil)
        }
    }
    private var loadingListener: WorkspaceListener?
    private var listener: WorkspaceListener?
    private var listenerExit: DispatchSourceProcess?
    private var hersLoaded = false  // (this document came from her own page's server, whichever start of it serves now)
    private var noteCapture = false
    private var noteLocked = false
    private var noteGeneration = 0
    // Send to the final IndexedDB commit or receipt. No recording or bytes cross this bridge.
    private var noteWriting = false
    private var afterNote: [() -> Void] = []
    private var noteDeadline: DispatchWorkItem?
    func waitForNote(_ then: @escaping () -> Void) -> Bool {
        guard noteWriting else { return false }
        afterNote.append(then)
        if noteDeadline == nil {
            let check = DispatchWorkItem { [weak self] in self?.endNoteWait() }
            noteDeadline = check
            DispatchQueue.main.asyncAfter(deadline: .now() + 4, execute: check)
        }
        return true
    }
    private func endNoteWait() {
        noteWriting = false
        noteDeadline?.cancel()
        noteDeadline = nil
        let waiting = afterNote
        afterNote.removeAll()
        for then in waiting { then() }
    }
    // Capture permission may be cached. This marker can only cause capture to stop, never grant it.
    private func markNote(_ message: WKScriptMessage, active: Bool) {
        guard let view, message.webView === view, message.frameInfo.webView === view, hersLoaded,
              let url = view.url, !active || url.path.isEmpty || url.path == "/",
              let listener, WorkspaceListener.current(url) == listener else { return }
        switch message.body as? String {
        case "note writing":
            noteWriting = true
            return
        case "note secure", "note refused":
            endNoteWait()
            return
        case "note locked":
            if noteCapture && win?.isKeyWindow == true { noteLocked = true }
            return
        default: break
        }
        if active && !noteCapture && view.microphoneCaptureState != .none { return }
        noteGeneration += 1
        noteCapture = active
        noteLocked = false
        if !active { stopNoteInput() }
    }
    // The microphone has one choice, macOS's own, asked once at setup (or at the first unmute if setup did not ask).
    // Only her own page gets it: its main frame, its host and port, loaded from the listener vx started. That listener
    // may be a later start of it (phone calling switched in Settings, a repaired crash): the same page asks again.

    private func endMicrophonePage() {
        endNoteWait()
        loadingListener = nil
        listenerExit?.cancel()
        listenerExit = nil
        listener = nil
        stopWindowMicrophone()
        interruptedNote = nil
        noteReady = nil
    }
    private func servedBy(_ owner: WorkspaceListener) {
        listener = owner
        listenerExit?.cancel()
        let source = DispatchSource.makeProcessSource(identifier: owner.pid, eventMask: .exit, queue: .main)
        source.setEventHandler { [weak self] in
            if self?.listener == owner { self?.endMicrophonePage() }
        }
        listenerExit = source
        source.resume()
    }
    private var cut: Date?  // (when this app itself stopped a microphone that was on, until the page has said so)
    private func stopWindowMicrophone() {
        stopNoteInput(preserve: noteCapture && hersLoaded)
        endPress()
        if !noteCapture, let view, view.microphoneCaptureState != .none { cut = Date() }
        noteGeneration += 1
        noteCapture = false
        noteLocked = false
        view?.setMicrophoneCaptureState(.none, completionHandler: nil)
        view?.setCameraCaptureState(.none, completionHandler: nil)
    }
    func windowDidResignKey(_ notification: Notification) {
        // The system camera menu takes the key window. A hands-free take remains
        // theirs until Send, Cancel, a real interruption or the window closing.
        if noteCapture && noteLocked { return }
        pauseNote()
    }
    @objc private func hidingNote(_ notification: Notification) {
        if noteCapture { pauseNote() }
    }
    private func pauseNote() {
        // Queue the last write before revoking capture. A call can continue.
        guard let view else { return }
        view.evaluateJavaScript("window.dispatchEvent(new Event('viv:pause-note'))")
        if noteCapture || view.cameraCaptureState != .none { stopWindowMicrophone() }
    }
    // Bind a new document only after commit. A fragment change inside the running conversation
    // does not start a provisional navigation or stop its microphone.
    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        guard webView === view else { return }
        endMicrophonePage()
        hersLoaded = false
        if matches(URL(string: page)), let origin { loadingListener = WorkspaceListener.current(origin) }
    }
    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        guard webView === view else { return }
        if let part {  // (before her page's own code starts: it notes the address then, and writes it back later)
            self.part = nil
            webView.callAsyncJavaScript("history.replaceState(null, '', '#' + part)", arguments: ["part": part], in: nil, in: .page)
        }
        asLeft(asSeen ?? (put == nil ? nil : LastSeen.read()))
        let mine = loads  // (loaded again over a page that stood there: its place is empty from here until the new one draws)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
            guard let self, self.loads == mine, !self.drawn, self.recovery == nil else { return }
            self.offerRecovery(self.opening, action: nil)
        }
        if recovery != nil, matches(webView.url) { offerRecovery(opening, action: nil) }  // (over "did not answer" too)
        whenDrawn()
        defer { loadingListener = nil }
        guard let owner = loadingListener, let url = webView.url, matches(url),
              WorkspaceListener.current(url) == owner else { return }
        hersLoaded = true
        servedBy(owner)
        primeNoteInput()
    }
    private func primeNoteInput() {
        // Configure the first capture without running it. No permission sheet,
        // device listener or sample until a press on this very page.
        if noteReady == nil, inFront, microphoneNow() == "allowed", openingWords == nil {
            let ready = NoteSamples()
            if ready.prepare() { noteReady = ready }
        }
    }
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor site: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        guard type == .microphone || type == .cameraAndMicrophone || type == .camera,
              webView === view, frame.webView === webView, trusted(frame),
              site.host == origin?.host, site.port == origin?.port, site.protocol == "http",
              hersLoaded, let url = webView.url, url.path.isEmpty || url.path == "/",
              let owner = WorkspaceListener.current(url)
        else { return decisionHandler(.deny) }
        if listener != owner { servedBy(owner) }
        let generation = noteGeneration
        // No note means the existing call microphone. After a system prompt the *same* gesture must still own the request.
        let read = """
            (() => {
                const {vivNote: kind = '', vivNoteId: id = ''} = document.documentElement.dataset
                if (!kind && !id) return ''
                return !document.hidden && location.pathname === '/' && kind === '\(type == .microphone ? "voice" : "video")' && id || null
            })()
            """
        func check(_ previous: String? = nil) {
            webView.evaluateJavaScript(read) { id, _ in
                guard let id = id as? String, previous == nil || previous == id, generation == self.noteGeneration,
                      self.view === webView, self.hersLoaded, self.trusted(frame), self.listener == owner,
                      webView.url == url, WorkspaceListener.current(url) == owner else { return decisionHandler(.deny) }
                if id.isEmpty {
                    guard type == .microphone, !self.noteCapture else { return decisionHandler(.deny) }
                } else if type == .camera {
                    guard self.filmInput, self.sounding == id, self.noteCapture, !self.turningOff, self.put == nil,
                          self.inFront, self.win?.isKeyWindow == true, self.openingWords == nil,
                          webView.microphoneCaptureState == .none, webView.cameraCaptureState != .muted,
                          microphoneNow() == "allowed" else { return decisionHandler(.deny) }
                } else {
                    guard self.inFront, self.win?.isKeyWindow == true, !self.turningOff, self.put == nil,
                          self.openingWords == nil, self.noteSource == nil, webView.microphoneCaptureState == .none,
                          webView.cameraCaptureState == .none else { return decisionHandler(.deny) }
                }
                switch microphoneNow() {
                case "allowed": break
                case "ask":
                    askMicrophone { yes in
                        guard yes, microphoneNow() == "allowed" else { return decisionHandler(.deny) }
                        check(id)
                    }
                    return
                default: return decisionHandler(.deny)
                }
                if type == .cameraAndMicrophone || type == .camera {
                    switch AVCaptureDevice.authorizationStatus(for: .video) {
                    case .authorized: break
                    case .notDetermined:
                        AVCaptureDevice.requestAccess(for: .video) { yes in
                            DispatchQueue.main.async {
                                guard yes, AVCaptureDevice.authorizationStatus(for: .video) == .authorized else { return decisionHandler(.deny) }
                                check(id)
                            }
                        }
                        return
                    default: return decisionHandler(.deny)
                    }
                }
                self.noteCapture = !id.isEmpty
                decisionHandler(.grant)
            }
        }
        check()
    }
    func windowWillClose(_ notification: Notification) {
        (unseen, painting) = (false, false)
        let hidden = put != nil, waiting = hidden ? after : nil
        after = nil
        put?.cancel()
        put = nil
        retry?.cancel()
        endMicrophonePage()
        stopSaves()
        view?.configuration.userContentController.removeScriptMessageHandler(forName:"appearance")
        view?.configuration.userContentController.removeScriptMessageHandler(forName: "vivPress", contentWorld: .page)
        view?.configuration.userContentController.removeScriptMessageHandler(forName: "vivNoteInput", contentWorld: .page)
        view?.navigationDelegate = nil
        view?.uiDelegate = nil
        view?.stopLoading()
        view?.loadHTMLString("", baseURL:nil)
        win?.contentView = nil
        view = nil
        win = nil
        clearRecovery()
        if hidden { keepsTyped() }
        typed = ([], (typed.lines + [typed.left]).filter { !$0.isEmpty }.joined(separator: "\n"))  // (theirs to send, at another hour)
        asSeen = nil
        attempts = 0
        ready = false
        // Turn Off still owes the running services their shutdown, even when the menu bar mark is hidden.
        guard !turningOff else { return }
        if !separate && !hidden { NSApp.setActivationPolicy(.accessory) }  // (hidden: done then, and another window may be open now)
        workspaceClosed()
        if let waiting { DispatchQueue.main.async(execute: waiting) }  // (made ahead and gone before it was drawn: opened anew)
    }

    func turnOff() {
        turningOff = true
        target = nil
        pending = nil
        win?.orderOut(nil)
        win?.close()  // Regular close cleanup releases capture and cancels recovery before services go away.
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard sender === win, !turningOff else { return true }
        if waitForNote({ [weak sender] in
            DispatchQueue.main.async { sender?.performClose(nil) }
        }) { return false }
        if !elsewhere { keepsTalking(false) }  // (closed by the person: Talk is off in it)
        guard put == nil else { return false }
        let fills = sender.styleMask.contains(.fullScreen)  // (closed there it would stay behind, empty: only a recording keeps it)
        guard ready, drawn, fills ? noteCapture : !separate && !workspaceEndsApp() else { return true }
        if noteCapture { view?.evaluateJavaScript("window.dispatchEvent(new Event('viv:pause-note'))") }
        send("away")  // (her page turns its microphone off and tells her: app.tsx, call-mode.tsx)
        stopWindowMicrophone()
        putBehind()
        // The recorder still writes after capture ends. Keep its page as in an ordinary window.
        if fills { sender.toggleFullScreen(nil) } else { hideWindow(sender) }
        return false
    }
    func windowDidExitFullScreen(_ notification: Notification) {
        guard put != nil, let win, notification.object as? NSWindow === win else { return }
        hideWindow(win)
    }
    func windowDidFailToExitFullScreen(_ window: NSWindow) {
        if window === win { takeOut() }
    }
    private func hideWindow(_ sender: NSWindow) {
        sender.orderOut(nil)
        if !separate { NSApp.setActivationPolicy(.accessory) }
    }
    private func takeOut() {
        guard let put else { return }
        put.cancel()
        self.put = nil
        if NSApp.activationPolicy() != .regular { NSApp.setActivationPolicy(.regular) }
        tells()  // (loaded again from here on, it is in use at once)
        view?.evaluateJavaScript("window.vivAway = false")  // (for a page whose code has not begun: it hears no word yet)
        view?.evaluateJavaScript("window.vivHello = \(!separate && Self.helloComes)")  // (made ahead, the microphone was not allowed yet)
        view?.evaluateJavaScript("window.vivTalks = \((elsewhere ? nil : Self.talks()).map { "'\($0)'" } ?? "undefined")")  // (as it is now: made ahead, it was told long ago)
        send("here")
        menus()
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if put != nil, let target { show(target,separate:separate) }
        else if let win {
            win.deminiaturize(nil)
            win.makeKeyAndOrderFront(nil)
            comeForward()
        } else if let target { show(target,separate:true) }
        return false
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { separate }
    private func send(_ cmd: String) {
        guard ready, let view, matches(view.url) else { pending = cmd; return }
        // (kept as well: a page from before an update knows no Help, and stays while the update waits. The next one opens it)
        if cmd == "help", loadedOn != (packaged ? appSource + "\n" : releaseStamp()) { pending = cmd }
        view.callAsyncJavaScript("window.dispatchEvent(new CustomEvent('viventium:command',{detail:command}))",
            arguments:["command":cmd], in:nil, in:.page)
    }
    @objc func command(_ item: NSMenuItem) {
        guard let cmd = item.representedObject as? String else { return }
        if let win, put == nil { seen(); win.makeKeyAndOrderFront(nil) }
        else if let origin { show(origin,separate:separate) }
        send(cmd)
    }

  func entry(
    _ m: NSMenu, _ label: String, _ action: Selector, _ key: String = "", _ cmd: String = ""
  ) -> NSMenuItem {
    let item = m.addItem(withTitle: label, action: action, keyEquivalent: key)
    if !cmd.isEmpty {
      item.representedObject = cmd
      item.target = self
    }
    return item
  }
  @objc func reportPressed() { savesReport() }
  func menus() {
    let main = NSMenu()
    func add(_ t: String) -> NSMenu {
      let sub = NSMenu(title: t)
      let item = main.addItem(withTitle: t, action: nil, keyEquivalent: "")
      item.submenu = sub
      return sub
    }
    let app = add("Viventium AI")
    _ = entry(
      app, "About Viventium AI", #selector(NSApplication.orderFrontStandardAboutPanel(_:)))
    _ = entry(app, "Settings…", #selector(command(_:)), ",", "settings")
    app.addItem(.separator())
    _ = entry(app, "Hide Viventium AI", #selector(NSApplication.hide(_:)), "h")
    _ = entry(app, separate ? "Quit Viventium AI" : "Turn off", separate ? #selector(NSApplication.terminate(_:)) : #selector(Bar.turnOff(_:)), "q")
    let edit = add("Edit")
    for (name, key, sel) in [
      ("Undo", "z", "undo:"), ("Redo", "Z", "redo:"), ("Cut", "x", "cut:"), ("Copy", "c", "copy:"),
      ("Paste", "v", "paste:"), ("Select All", "a", "selectAll:"),
    ] { _ = entry(edit, name, Selector(sel), key) }
    let go = add("View")
    for (index, v) in [
      ("Conversation", "chat"), ("Personality & Feelings", "personality"), ("Channels", "channels"), ("Voice", "voice"),
      ("Brain", "brain"), ("Accounts", "accounts"),
      ("Subconscious", "subconscious"), ("Brain Replay", "replay"), ("Memory", "memory"),
    ].enumerated() {
      _ = entry(go, v.0, #selector(command(_:)), String(index), v.1)
    }
    go.addItem(.separator())
    _ = entry(go, "Find a Setting", #selector(command(_:)), "f", "find")
    entry(go, "Reload", #selector(reloadPressed), "r").target = self
    let wm = add("Window")
    _ = entry(wm, "Minimize", #selector(NSWindow.performMiniaturize(_:)), "m")
    _ = entry(wm, "Zoom", #selector(NSWindow.performZoom(_:)))
    _ = entry(wm, "Close", #selector(NSWindow.performClose(_:)), "w")
    NSApp.windowsMenu = wm
    let help = add("Help")
    _ = entry(help, "Help with Viventium AI…", #selector(command(_:)), "?", "help")
    entry(help, "Save a Report", #selector(reportPressed)).target = self
    NSApp.helpMenu = help
    NSApp.mainMenu = main
  }

}

func go(_ url: URL) {
    if dry { print("open \(url.absoluteString)"); return }
    if let base = URL(string:page), url.host == base.host, url.scheme == base.scheme, url.port == base.port {
        DispatchQueue.main.async { MacWorkspace.shared.show(url) }
    } else {
        NSWorkspace.shared.open(url)
    }
}

// -- vx, run as you would run it --

func environment() -> [String: String] {
    var env = ProcessInfo.processInfo.environment.filter { ["HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "PATH", "VX_HOME", "VX_STATE", "VX_LOGS"].contains($0.key) }
    env["VX_NO_OPEN"] = "1"  // (this app opens the page itself, once she is ready)
    env["VX_FROM_APP"] = "1"  // (vx never restarts this app from under its own start, and says what to do in the app's words)
    if fixedHome != nil {
        env["VX_STATE"] = fixedState
        env.removeValue(forKey: "VX_LOGS")
        env["VX_HOME"] = dataHome
    }
    if packaged {
        env["HOME"] = home.path
        // (/usr/local/bin last: an Intel Mac's Homebrew brought along must not stand before macOS's own)
        env["PATH"] = "\(home.path)/.local/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin"
    } else {
        // (opened by hand, from the Dock or Finder, it gets only the system's folders: this macOS does not apply the PATH
        // vx wrote in its Info.plist's LSEnvironment, and her start then found no livekit-server or whisper-server).
        // Those folders, or the packaged list where there are none, follow the ones it was given.)
        let listed = ((Bundle.main.object(forInfoDictionaryKey: "LSEnvironment") as? [String: Any])?["PATH"] as? String)
            ?? "\(home.path)/.local/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin"
        let given = (env["PATH"] ?? "").split(separator: ":").map(String.init)
        env["PATH"] = (given + listed.split(separator: ":").map(String.init).filter { !given.contains($0) })
            .joined(separator: ":")
    }
    return env
}

// Sparkle is linked only into builds with a feed and key. No standard driver: it can never open a window.
#if canImport(Sparkle)
import Sparkle

struct UpdateCount {
    let file: URL
    let build: String

    init?(info: [String: Any], file: URL, excluded: String = "/Library/Preferences/ai.viventium.no-update-count") {
        guard info["ViventiumPackaged"] as? Bool == true, info["ViventiumCountUpdates"] as? Bool == true,
              (info["ViventiumInstance"] as? String ?? "live") == "live", info["ViventiumInstanceFile"] == nil,
              let build = info["CFBundleVersion"] as? String, build.range(of: "^[1-9][0-9]{0,5}$", options: .regularExpression) != nil,
              access(excluded, F_OK) != 0, errno == ENOENT else { return nil }
        self.build = build
        self.file = file
    }

    func prepare() {
        if access(file.path, F_OK) != 0, errno == ENOENT { writeWhole(file.path, Data("first".utf8)) }
    }

    // The updater holds updater.lock. The day counts once the feed has come: a request that failed leaves it open.
    func counted(_ day: Int) { writeWhole(file.path, Data(String(day).utf8)) }

    func parameters(feed: String?, day: Int = Int(Date().timeIntervalSince1970 / 86400)) -> [[String: String]] {
        guard feed == "https://www.viventium.ai/updates/appcast.xml",
              access(file.path + ".off", F_OK) != 0, errno == ENOENT,
              let last = try? String(contentsOf: file, encoding: .utf8) else { return [] }
        let gap: String
        if last == "first" {
            gap = "first"
        } else {
            guard let previous = Int(last), previous > 0, previous < day else { return [] }
            switch day - previous {
            case 1: gap = "1"
            case 2...7: gap = "2-7"
            case 8...28: gap = "8-28"
            default: gap = "longer"
            }
        }
        return [("build", build), ("gap", gap)].map { key, value in
            ["key": key, "value": value, "displayKey": key, "displayValue": value]
        }
    }
}

final class SilentUpdates: NSObject, SPUUpdaterDelegate, SPUUserDriver {
    private var count: UpdateCount? {
        let env = ProcessInfo.processInfo.environment
        guard env["VX_SETTINGS_BENCH"] != "1", env["VX_SETTINGS_OFFLINE"] != "1" else { return nil }
        return UpdateCount(info: Bundle.main.infoDictionary ?? [:], file: URL(fileURLWithPath: dataPath("state/update-count")))
    }

    private var countDay: Int?
    func feedParameters(for updater: SPUUpdater, sendingSystemProfile sendingProfile: Bool) -> [[String: String]] {
        countDay = nil
        guard !sendingProfile, let count else { return [] }
        let day = Int(Date().timeIntervalSince1970 / 86400)
        let fields = count.parameters(feed: updater.feedURL?.absoluteString, day: day)
        if !fields.isEmpty { countDay = day }
        return fields
    }
    func updater(_ updater: SPUUpdater, didFinishLoading appcast: SUAppcast) {
        guard let day = countDay, let count else { return }
        countDay = nil
        count.counted(day)
    }

    var updater: SPUUpdater?
    var lock: Int32 = -1
    var finished: (() -> Void)?
    var coming = false           // an update is downloaded and not ready yet: the updater's installer already works on it
    var held: ((Bool) -> Void)?  // an update this copy has ready, put in as soon as it is free
    /// This copy brings an update in: if it left now, the installer would ask every other copy to quit, with no mark to
    /// read, and nobody would open the new app.
    var atWork: Bool { coming || held != nil || installingApp }
    /// This copy goes: a look for an update, or its download, ends with it. It is due again, so the next copy looks as
    /// soon as it has the updater, not a day later.
    func dueAgain() {
        guard updater?.sessionInProgress == true else { return }
        UserDefaults.standard.removeObject(forKey: "SULastCheckTime")
        UserDefaults.standard.synchronize()
    }
    var leaving: (() -> Void)?   // what the copy that opened her still does if that update does not go in
    var leavingLimit = 30.0      // s
    var typed = (mark: 0, since: 0.0)  // what stood in her page unsent at the last look, and since when it stands so
    var typedLimit = 86_400.0    // s this Mac was awake: words nobody has touched for so long are forgotten, and hold no
                                 // update back (a lid closed over a weekend is no day in which nobody came back to them)
    var waitingLimit = 3_600.0   // s, the same for sent lines that only wait for her: she takes them as she starts, and one
                                 // still there after so long may need this very update to get her started
    func start(onFinished: (() -> Void)? = nil) {
        guard packaged,
              let feed = Bundle.main.object(forInfoDictionaryKey: "SUFeedURL") as? String, !feed.isEmpty,
              let key = Bundle.main.object(forInfoDictionaryKey: "SUPublicEDKey") as? String, !key.isEmpty else { return }
        try? FileManager.default.createDirectory(at: updateMarker.deletingLastPathComponent(), withIntermediateDirectories: true)
        guard updater == nil else { return }
        lock = open(updateMarker.deletingLastPathComponent().appendingPathComponent("updater.lock").path, O_CREAT | O_RDWR, 0o600)
        guard lock >= 0, flock(lock, LOCK_EX | LOCK_NB) == 0 else {
            if lock >= 0 { close(lock); lock = -1 }  // (another copy hosts it; tried again later)
            if onFinished != nil { onFinished?() }
            return
        }
        finished = onFinished
        let made = SPUUpdater(hostBundle: .main, applicationBundle: .main, userDriver: self, delegate: self)
        updater = made
        do {
            count?.prepare()
            try made.start()
            if onFinished != nil { made.checkForUpdatesInBackground() }
        } catch { note("Update check paused: \(error.localizedDescription)"); finished?(); finished = nil }
    }
    var looksAgain = 10.0        // s
    /// Runs `go` once nothing a person started is under way (checked again every 10 s): their words and files in her page
    /// that are not sent count too, for they live there alone and would be gone with it.
    func whenFree(_ go: @escaping () -> Void) {
        let later = { DispatchQueue.main.asyncAfter(deadline: .now() + self.looksAgain) { self.whenFree(go) } }
        if installWaits() { return later() }
        typedNotSent { mark in
            let awake = ProcessInfo.processInfo.systemUptime
            if mark != -1, mark != self.typed.mark {  // (no answer: what stood there still counts)
                self.typed = (mark, mark < 0 && self.typed.mark < 0 ? self.typed.since : awake)  // (one line more waits no longer)
            }
            let written = self.typed.mark != 0 && awake - self.typed.since < (self.typed.mark < 0 ? self.waitingLimit : self.typedLimit)
            if written || installWaits() { return later() }
            if self.typed.mark < 0 { self.typed.mark = 0 }  // (a line that waits at a later update has its own time)
            go()
        }
    }
    func install(_ block: @escaping () -> Void) {
        hold { opening in
            do {
                try updateRelaunchData(opening: opening).write(to: updateMarker, options: .atomic)
                installingApp = true  // replacing the app must not stop the separately installed runtime
                opensAgain()
                DispatchQueue.main.async { block() }
            } catch { note("Update waits: could not keep the relaunch marker") }
        }
    }
    /// An update that is ready waits here until this copy is free, and is put in once.
    func hold(_ go: @escaping (Bool) -> Void) {
        coming = false
        held = go
        whenFree { self.putIn(opening: self.leaving != nil) }
    }
    func putIn(opening: Bool) {
        guard let go = held else { return }
        held = nil
        go(opening)
    }
    /// The copy that opened her is about to give her window to another copy and leave. An update it holds would then go
    /// in as it leaves, with nobody to start the new app: her window ran on in the old program, with no mark in the
    /// menu bar. It is put in now instead, and its relaunch brings her window back. One that is downloaded and not ready
    /// yet is waited for the same way: this copy left, the installer asked the next one to quit, and she stayed closed.
    /// True: the caller stays until then; if the update stops, or nothing came of it in 30 s, `leave` runs and she opens
    /// as usual.
    func installsBeforeLeaving(_ leave: @escaping () -> Void) -> Bool {
        putIn(opening: true)
        guard installingApp || coming else { return false }
        if coming { note("an update is just coming in: her window waits for it") }
        leaving = leave
        DispatchQueue.main.asyncAfter(deadline: .now() + leavingLimit) { if self.leaving != nil { self.stopped() } }
        return true
    }
    func stopped() {
        coming = false
        installingApp = false
        try? FileManager.default.removeItem(at: updateMarker)
        let go = leaving
        leaving = nil
        go?()
    }
    func updater(_ updater: SPUUpdater, didDownloadUpdate item: SUAppcastItem) { coming = true }
    func updater(_ updater: SPUUpdater, willInstallUpdateOnQuit item: SUAppcastItem,
                 immediateInstallationBlock block: @escaping () -> Void) -> Bool {
        install(block)
        return true
    }
    func updater(_ updater: SPUUpdater, didFinishUpdateCycleFor updateCheck: SPUUpdateCheck, error: Error?) {
        if error != nil { stopped() }
        lookedForUpdate(error, brought: coming || held != nil)
        coming = false
        if !installingApp { finished?(); finished = nil }
    }
    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) {
        reply(SUUpdatePermissionResponse(automaticUpdateChecks: true, automaticUpdateDownloading: true, sendSystemProfile: false))
    }
    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {}
    func showUpdateFound(with appcastItem: SUAppcastItem, state: SPUUserUpdateState, reply: @escaping (SPUUserUpdateChoice) -> Void) { reply(.install) }
    func showUpdateReleaseNotes(with downloadData: SPUDownloadData) {}
    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: Error) {}
    func showUpdateNotFoundWithError(_ error: Error, acknowledgement: @escaping () -> Void) { acknowledgement() }
    func showUpdaterError(_ error: Error, acknowledgement: @escaping () -> Void) { note("Update waits: \(error.localizedDescription)"); acknowledgement() }
    func showDownloadInitiated(cancellation: @escaping () -> Void) {}
    func showDownloadDidReceiveExpectedContentLength(_ expectedContentLength: UInt64) {}
    func showDownloadDidReceiveData(ofLength length: UInt64) {}
    func showDownloadDidStartExtractingUpdate() {}
    func showExtractionReceivedProgress(_ progress: Double) {}
    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) {
        hold { opening in
            do {
                try updateRelaunchData(opening: opening).write(to: updateMarker, options: .atomic)
                installingApp = true
                opensAgain()
                reply(.install)
            } catch { reply(.dismiss) }
        }
    }
    func showInstallingUpdate(withApplicationTerminated applicationTerminated: Bool, retryTerminatingApplication: @escaping () -> Void) {}
    func showUpdateInstalledAndRelaunched(_ relaunched: Bool, acknowledgement: @escaping () -> Void) { acknowledgement() }
    func dismissUpdateInstallation() {}
}
let silentUpdates = SilentUpdates()
#endif

// This is the runtime's one lock, also used by vx and the coordinator. No
// descriptor reaches a service. Display markers never grant or deny entry.
func installLock(_ exclusive: Bool = false) throws -> Int32 {
    let file = installed.deletingLastPathComponent().appendingPathComponent(installed.lastPathComponent + "-admission.lock")
    let fd = open(file.path, O_CREAT | O_RDWR | O_CLOEXEC, 0o600)
    guard fd >= 0 else { throw CocoaError(.fileWriteUnknown) }
    guard flock(fd, exclusive ? LOCK_EX : LOCK_SH) == 0 else {
        close(fd); throw CocoaError(.fileWriteUnknown)
    }
    return fd
}


func requiresManualInstall(at folder: URL) -> Bool {
    FileManager.default.fileExists(atPath: folder.path) &&
        !FileManager.default.fileExists(atPath: folder.appendingPathComponent("core/update_gate.py").path) &&
        !olderInstall(at: folder)
}

/// A packaged release from before the lifecycle gate (releases 45 to 62: her data inside its folder): stamped, no gate,
/// no checkout. The new payload adopts it once (core/updates.py: her data moves beside it, checked; any failure puts it
/// back). Until then nothing here runs it: its `vx` would read this app's home paths and start her empty.
func olderInstall(at folder: URL) -> Bool {
    let fm = FileManager.default
    let stamp = folder.appendingPathComponent(".vx-release")
    return (try? folder.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink) == false &&
        ((try? fm.attributesOfItem(atPath: stamp.path)[.size] as? NSNumber)?.intValue ?? 0) > 0 &&
        !fm.fileExists(atPath: folder.appendingPathComponent("core/update_gate.py").path) &&
        !fm.fileExists(atPath: folder.appendingPathComponent(".git").path)
}

/// What the window says while an older install moves to this version: the updater's own last word, or that it is moving.
func movingNote() -> String {
    let notice = installed.deletingLastPathComponent().appendingPathComponent(installed.lastPathComponent + "-update-status.json")
    let said = ((try? JSONSerialization.jsonObject(with: Data(contentsOf: notice))) as? [String: Any])?["reason"] as? String
    return said ?? ""
}

func needsRuntimeAdoption(at folder: URL, source: String) -> Bool {
    if requiresManualInstall(at: folder) { return false }
    if olderInstall(at: folder) { return true }
    let journal = folder.deletingLastPathComponent().appendingPathComponent(folder.lastPathComponent + "-update.json")
    if FileManager.default.fileExists(atPath: journal.path) { return true }
    let stamp = try? String(contentsOf: folder.appendingPathComponent(".vx-release"), encoding: .utf8)
    return stamp != nil && stamp != source + "\n"
}

/// Native counterpart of core.updates.mutate, using the same checkpoint protocol.
/// Bootstrap has no managed Python yet. Keep the native filesystem boundary here.
func mutate(_ operation: String, _ file: URL, _ other: URL? = nil, data: Data? = nil) throws {
    let fm = FileManager.default
    switch operation {
    case "mkdir": try fm.createDirectory(at: file, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    case "remove": if fm.fileExists(atPath: file.path) { try fm.removeItem(at: file) }
    case "tree": try fm.copyItem(at: other!, to: file)
    case "rename":
        guard rename(file.path, other!.path) == 0 else { throw CocoaError(.fileWriteUnknown) }
    case "chmod":
        guard chmod(file.path, 0o700) == 0 else { throw CocoaError(.fileWriteUnknown) }
    case "atomic":
        let temporary = file.appendingPathExtension("tmp")
        try mutate("write", temporary, data: data)
        try mutate("rename", temporary, file)
        return
    case "write":
        let fd = open(file.path, O_WRONLY | O_CREAT | O_TRUNC, 0o600)
        guard fd >= 0 else { throw CocoaError(.fileWriteUnknown) }
        _ = fchmod(fd, 0o600)
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        try handle.write(contentsOf: data!)
        try handle.synchronize()
        try handle.close()
    default: throw CocoaError(.fileWriteUnknown)
    }
    // The payload copy is closed before its directory is made visible.
    for path in [file, file.deletingLastPathComponent(), other?.deletingLastPathComponent()].compactMap({ $0 }) {
        let fd = open(path.path, O_RDONLY)
        if fd >= 0 { _ = fsync(fd); close(fd) }
    }

}

func reclaimInterruptedCopies(in home: URL) throws {
    let fm = FileManager.default
    for folder in try fm.contentsOfDirectory(at: home, includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey]) {
        guard folder.lastPathComponent.hasPrefix(".viventium-light-copy-") || folder.lastPathComponent.hasPrefix(".viventium-light-install-") else { continue }
        let kind = try folder.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        if kind.isDirectory == true && kind.isSymbolicLink != true { try mutate("remove", folder) }
    }
}

/// The version in place, by its release stamp.
func releaseStamp() -> String? { try? String(contentsOf: installed.appendingPathComponent(".vx-release"), encoding: .utf8) }

/// What a start that ended with no reason of its own means while an update moves in. The switch ends what runs of the
/// version before, a start of it too, and on a slow Mac that version may not come up beside the one being made ready:
/// that is no failed setup. "waits": this copy still moves the update in (`coming`: it is made ready or switches), and
/// opens her at its end; "opens": it has moved in since that start began; "failed": no update had a part in it.
func endedStart(began: String?, now: String?, coming: Bool, preparing: Bool) -> String {
    let moved = began != nil && now != nil && began != now
    if preparing && (moved || coming) { return "waits" }
    return moved ? "opens" : "failed"
}

/// A packaged first start can lose its connection before the updater's Python exists. Only this
/// phase belongs to the native installer. A release that has run always takes the normal updater.
func beforePython(at folder: URL, source: String) -> Bool {
    let fm = FileManager.default
    let sibling = { (suffix: String) in URL(fileURLWithPath: folder.path + suffix) }
    let log = sibling("-home/logs")
    // (the first window's own mark too: a start that ended at its first line, on an Intel "env" in front, left no other)
    guard [".first-run", ".first-conversation-pending"].contains(where: { fm.fileExists(atPath: log.appendingPathComponent($0).path) }),
          !fm.isExecutableFile(atPath: folder.appendingPathComponent(".venv/bin/python").path),
          fm.fileExists(atPath: folder.appendingPathComponent("core/update_gate.py").path),
          let mark = try? String(contentsOf: folder.appendingPathComponent(".vx-release"), encoding: .utf8),
          mark != source + "\n",
          let files = try? fm.contentsOfDirectory(atPath: log.path) else { return false }
    return !files.contains { $0 == ".first-ready" || $0 == "mind-answer" || $0.hasPrefix(".setup-done") }
        && !["-home/state/schema.json", "-previous", "-previous-leaving", "-previous-removing", "-update.json", "-update-status.json",
             "/.git", "/.vx-complete", "/.vx-adopted"].contains { fm.fileExists(atPath: sibling($0).path) }
}

/// A first setup by another version that never came to her first answer (core/updates.py never_answered): that version is not
/// started again. This app's takes its place, and this Mac is set up as a new one.
func unfinishedSetup(at folder: URL, source: String) -> Bool {
    let there = { (name: String) in FileManager.default.fileExists(atPath: folder.path + "-home/" + name) }
    return beforePython(at: folder, source: source)
        || needsRuntimeAdoption(at: folder, source: source) && !olderInstall(at: folder)
            && FileManager.default.isExecutableFile(atPath: folder.path + "/.venv/bin/python")
            && (there("logs/.first-run") || there("logs/.first-conversation-pending"))
            && !there("logs/.first-ready") && !there("state/core/conversation.jsonl")
}

/// Whether a round of the keeper keeps the version in place: this app's own, and the one before it while this app's is
/// made ready beside it, or cannot be (no room, no network, a build that failed). An open by hand starts it then too.
/// Left to the updater: a switch at work, an older install still to be moved, a first setup that never ended.
func keepsInPlace(at folder: URL, source: String) -> Bool {
    guard let mark = try? String(contentsOf: folder.appendingPathComponent(".vx-release"), encoding: .utf8) else { return false }
    return mark == source + "\n" || !(FileManager.default.fileExists(atPath: folder.path + "-update.json")
        || requiresManualInstall(at: folder) || olderInstall(at: folder) || unfinishedSetup(at: folder, source: source))
}

/// Recreate export.py's component-ordered digest and build.sh's versioned release stamp.
/// Do not follow links. A partial environment is kept with its original folder, never reused.
func intactPayload(_ root: URL, stamp: String, partial: Bool) throws -> Bool {
    let fm = FileManager.default
    func kind(_ url: URL) throws -> FileAttributeType? {
        let info = try fm.attributesOfItem(atPath: url.path)
        guard (info[.ownerAccountID] as? NSNumber)?.uint32Value == getuid(),
              let type = info[.type] as? FileAttributeType,
              type == .typeDirectory || (type == .typeRegular && (info[.referenceCount] as? NSNumber)?.intValue == 1)
        else { return nil }
        return type
    }
    let mark = root.appendingPathComponent(".vx-release")
    let version = root.appendingPathComponent(".vx-version")
    let manifest = root.appendingPathComponent(".vx-owned-files")
    guard try kind(root) == .typeDirectory, try kind(mark) == .typeRegular, try kind(version) == .typeRegular,
          try kind(manifest) == .typeRegular, try String(contentsOf: mark, encoding: .utf8) == stamp + "\n",
          fm.isExecutableFile(atPath: root.appendingPathComponent("vx").path) else { return false }
    var remaining = Set(try String(contentsOf: manifest, encoding: .utf8).components(separatedBy: "\n").filter { !$0.isEmpty })
    guard remaining.isSuperset(of: ["vx", "core/update_gate.py"]) else { return false }
    remaining.insert(".vx-owned-files")
    var digest = SHA256()
    func visit(_ dir: URL, prefix: String) throws -> Bool {
        for name in try fm.contentsOfDirectory(atPath: dir.path).sorted(by: { $0.utf8.lexicographicallyPrecedes($1.utf8) }) {
            let file = dir.appendingPathComponent(name)
            let rel = prefix + name
            if rel == ".vx-release" || rel == ".vx-version" { continue }
            switch try kind(file) {
            case .typeDirectory:
                if partial && [".venv", "tools/harnesses", "tools/grok-build"].contains(rel) { continue }
                // Before the environment exists, the packaged status check imports core/paths.py
                // with the system Python. Keep that bytecode with the interrupted release only.
                if partial && rel == "core/__pycache__" {
                    let start = "paths.cpython-", end = ".pyc"
                    for entry in try fm.contentsOfDirectory(atPath: file.path) {
                        let version = entry.dropFirst(start.count).dropLast(end.count)
                        guard entry == ".DS_Store" || entry.hasPrefix(start) && entry.hasSuffix(end) && !version.isEmpty
                                && version.utf8.allSatisfy({ (48...57).contains($0) }),
                              try kind(file.appendingPathComponent(entry)) == .typeRegular else { return false }
                    }
                    continue
                }
                guard remaining.contains(where: { $0.hasPrefix(rel + "/") }),
                      try visit(file, prefix: rel + "/") else { return false }
            case .typeRegular:
                if partial && name == ".DS_Store" { continue }  // (the Finder's own, once somebody has looked into the folder)
                guard remaining.remove(rel) != nil else { return false }
                digest.update(data: Data((rel + "\0").utf8))
                digest.update(data: Data(SHA256.hash(data: try Data(contentsOf: file, options: .mappedIfSafe))))
            default: return false
            }
        }
        return true
    }
    guard try visit(root, prefix: ""), remaining.isEmpty else { return false }
    func hex(_ value: SHA256.Digest) -> String { value.map { String(format: "%02x", $0) }.joined() }
    var bytes = Data((hex(digest.finalize()) + " packaged\n").utf8)
    bytes.append(try Data(contentsOf: version))
    return hex(SHA256.hash(data: bytes)) + " packaged" == stamp
}

/// Called under the same admission lock as the first-start shell. Never exchange a prepared release.
/// Either side of the one atomic swap leaves a whole installer at the original path. There is no
/// cleanup of the exchanged folder: the interrupted copy is kept intact outside the active paths.
func replaceUnfinishedSetup(at folder: URL, with payload: URL, source: String,
                             trusted: Set<String> = [  // (tools/package/build_number.py stops a release that misses one)
                                 "df8ca2ead218ddf4ca7f388cf1bbb32299081d26911d46a1fcea2230f9623871 packaged",  // release 63
                                 "dc48271f767fe3712b56e32c4d7b30054c01286122e33c2b1d976cbffeecd9ca packaged",  // release 64
                                 "d591e52017dac22ddd272c506c91ed4f369c0401999f4999a498f71ee01da4bf packaged",  // release 65
                                 "da2f7b786b9f32732e87313e7ccba763476970f83c4648d2c54edfad367a1ac2 packaged",  // release 66
                                 "a4112f43e40b3de297f82c062f6582ebbd74adf50175d74d3f7a78e9b865ebd2 packaged",  // build 67, a test
                                 "aaf5f40ac792363abb5104060c51e0fdd1c1ce70825a55ead75cfc0bf413f842 packaged",  // build 68, a test
                                 "675e2f061f0338fe0ce344e3acf610fcb074d1762495b3bd25a54fddf78e4875 packaged",  // release 150
                                 "45cf0055dabb0b33d1209e845386c39cfa77b5ee38e5eae25c98a5542a02ffee packaged",  // release 153
                                 "8efd2f2009b843de18b1965c8cbec64a14656cef3f63cd3950afb87983d26966 packaged",  // release 154
                                 "62e9c029cb7158ccc30eb664dfc77e61b868f81760b6fb48572746a2f8471a92 packaged",  // release 155
                                 "a868d7257623a1dbfddba7c16385a08f136fc99781ba0296f1b2dfd882e523ac packaged",  // release 156
                                 "6f259fe57300467916e2b86238b4802445cc228f8f58b7b22787a7608fdc1505 packaged",  // release 157
                                 "a377c407aa3571314921a9c8b759606ea952085c264820308840a3e25affc0da packaged",  // release 158
                                 "012182b0fc0bc2cb0659deb20b2194d9a9583d6db53bafb1c8b319554b8abd31 packaged",  // release 159
                                 "27180317e1bdc3e3cee3ff87b3200d29578b0c44ddb0707923217540545c0b0d packaged",  // release 160
                                 "57a723ce724ae0336d7d211b4d427ef03aa683cc13019d9d4114d3761b51ceef packaged",  // release 161
                                 "96dc3e7f6b6e2ac7d052f898e2fb3db00dfda6334c8868117a470f55b8640ee2 packaged",  // release 163
                                 "5fe873ddbf6a063fbf18bbab815acacfb5942265cb8605a1a9253bef7841ab72 packaged",  // release 164
                                 "36faad05924bdbd37dcbdecf002c8bebd8964fd27c5562b1214f42d60ec17993 packaged",  // release 165
                                 "7f2f973c29f069fba7f8f489787f330e3ad75810f7628b24cebd526d4f9d75fe packaged",  // release 166
                                 "511534afa4b51aea2bd199f97e980d1a8a635f6660c4d5c283e28569cb4bf8f5 packaged",  // release 168
                                 "0fce0bd6edd2db25d4001348fcc3f9a008cb8054d447b67c42ad09af5e2f36e9 packaged",  // release 173
                                 "3f4b829c45109b2ffde0ccb0fb60ce7861be784d40fd95f7dbf270e1f268649b packaged",  // release 174
                                 "6f5e44e3e933249e572056cbc21e761ca4bd60a373690952f0420963b5922a50 packaged"  // release 175
                             ]) throws {
    let fm = FileManager.default
    let parent = folder.deletingLastPathComponent()
    let lock = open(folder.path + "-prepare.lock", O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0o600)
    guard lock >= 0 else { throw CocoaError(.fileWriteUnknown) }
    defer { close(lock) }
    var info = stat()
    guard flock(lock, LOCK_EX | LOCK_NB) == 0, fstat(lock, &info) == 0, info.st_size == 0, info.st_nlink == 1,
          info.st_uid == getuid(), info.st_mode & S_IFMT == S_IFREG,
          (try fm.attributesOfItem(atPath: folder.path + "-home")[.type] as? FileAttributeType) == .typeDirectory,
          (try fm.attributesOfItem(atPath: folder.path + "-home/logs")[.type] as? FileAttributeType) == .typeDirectory,
          [".first-run", ".first-conversation-pending"].contains(where: {
              (try? fm.attributesOfItem(atPath: folder.path + "-home/logs/" + $0))?[.type] as? FileAttributeType == .typeRegular
          }),
          !fm.fileExists(atPath: folder.path + "-next"),
          beforePython(at: folder, source: source) else { throw CocoaError(.fileWriteFileExists) }
    let old = try String(contentsOf: folder.appendingPathComponent(".vx-release"), encoding: .utf8)
        .trimmingCharacters(in: .newlines)
    guard trusted.contains(old), try intactPayload(folder, stamp: old, partial: true) else {
        throw CocoaError(.fileWriteFileExists)
    }
    func space() throws {
        let free = try fm.attributesOfFileSystem(forPath: parent.path)[.systemFreeSize] as? NSNumber
        guard (free?.int64Value ?? 0) > 3_500_000_000 else { throw CocoaError(.fileWriteOutOfSpace) }
    }
    try space()
    let stage = parent.appendingPathComponent(folder.lastPathComponent + "-incomplete-" + UUID().uuidString)
    do {
        try mutate("tree", stage, payload)
        try mutate("chmod", stage)
        try space()
        guard try intactPayload(stage, stamp: source, partial: false),
              beforePython(at: folder, source: source),
              renamex_np(folder.path, stage.path, UInt32(RENAME_SWAP)) == 0 else { throw CocoaError(.fileWriteFileExists) }
    } catch {
        try? mutate("remove", stage)
        throw error
    }
    let fd = open(parent.path, O_RDONLY)
    if fd >= 0 { _ = fsync(fd); close(fd) }
}

/// Copy the release payload once, without writing into the app bundle or replacing a user's runtime.
func folderFailed(_ error: Error) -> Never {
    NSApp.setActivationPolicy(.regular)
    NSApp.activate(ignoringOtherApps: true)
    let alert = NSAlert()
    alert.messageText = "Viventium AI could not set up its folder"
    alert.informativeText = (error as? CocoaError)?.code == .fileWriteFileExists
        ? "This folder cannot be used safely. Your existing files have been kept."
        : "Check the free space on this Mac and open Viventium AI again."
    alert.runModal()
    exit(1)
}

func installPackagedRuntime() throws {
    guard !requiresManualInstall(at: installed) else { throw CocoaError(.fileWriteFileExists) }
    var held = try installLock(true)
    defer { if held >= 0 { flock(held, LOCK_UN); close(held) } }
    func release() { flock(held, LOCK_UN); close(held); held = -1 }
    let fm = FileManager.default
    if fm.fileExists(atPath: home.appendingPathComponent(".viventium-light-update.json").path),
       let payload = Bundle.main.url(forResource: "Light", withExtension: nil) {
        let recover = Process()
        recover.executableURL = URL(fileURLWithPath: "/bin/bash")
        recover.arguments = [payload.appendingPathComponent("vx").path, "update-recover", installed.path]
        recover.currentDirectoryURL = payload
        recover.environment = environment()
        recover.standardInput = FileHandle.nullDevice
        recover.standardOutput = FileHandle.nullDevice
        recover.standardError = FileHandle.nullDevice
        release()
        try recover.run(); recover.waitUntilExit()
        held = try installLock(true)
        guard recover.terminationStatus == 0 else { throw CocoaError(.fileWriteUnknown) }
    }
    try reclaimInterruptedCopies(in: home)
    let stamp = installed.appendingPathComponent(".vx-release")
    func matches() -> Bool {
        (try? installed.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink) == false &&
            (try? String(contentsOf: stamp, encoding: .utf8)) == appSource + "\n" &&
            fm.isExecutableFile(atPath: "\(installed.path)/vx")
    }
    if !matches() {
        guard let payload = Bundle.main.url(forResource: "Light", withExtension: nil),
              (try? installed.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink) != true else {
            throw CocoaError(.fileWriteFileExists)
        }
        if beforePython(at: installed, source: appSource) {
            try replaceUnfinishedSetup(at: installed, with: payload, source: appSource)
        } else if fm.fileExists(atPath: installed.path) {
            // The new payload owns preparation, recovery and switching. No part knowledge in Swift.
            try reclaimInterruptedCopies(in: home)
            if matches() { return }
            let next = home.appendingPathComponent(".viventium-light-next", isDirectory: true)
            let nextStamp = try? String(contentsOf: next.appendingPathComponent(".vx-release"), encoding: .utf8)
            if nextStamp != appSource + "\n" {
                if fm.fileExists(atPath: next.path) { try mutate("remove", next) }
                // copyItem uses APFS clones. Check measured free space, not apparent bytes.
                let floor: Int64 = 3_500_000_000
                let free = (try fm.attributesOfFileSystem(forPath: home.path)[.systemFreeSize] as? NSNumber)?.int64Value ?? 0
                if free <= floor {
                    if unfinishedSetup(at: installed, source: appSource) { throw CocoaError(.fileWriteOutOfSpace) }
                    // (merged into the notice: its count of a build's failures stays, core/updates.py)
                    let notice = home.appendingPathComponent(".viventium-light-update-status.json")
                    var reason = ((try? JSONSerialization.jsonObject(with: Data(contentsOf: notice))) as? [String: Any]) ?? [:]
                    reason["reason"] = String(format: "Update waits · Needs %.2f GB more free (3.5 GB kept free).", Double(floor - free + 1) / 1_000_000_000)
                    try mutate("atomic", notice, data: JSONSerialization.data(withJSONObject: reason))
                    return
                }
                let copying = home.appendingPathComponent(".viventium-light-copy-\(UUID().uuidString)")
                defer { try? mutate("remove", copying) }
                try mutate("tree", copying, payload)
                let after = (try fm.attributesOfFileSystem(forPath: home.path)[.systemFreeSize] as? NSNumber)?.int64Value ?? 0
                guard after > floor else {
                    if unfinishedSetup(at: installed, source: appSource) { throw CocoaError(.fileWriteOutOfSpace) }
                    return
                }
                try mutate("rename", copying, next)
            }
            let run = Process()
            // (at the usual priority: a start gives its own to every part. core/updates.py lowers it for the preparation only)
            run.executableURL = URL(fileURLWithPath: "/bin/bash")
            run.arguments = [next.appendingPathComponent("vx").path, "update-adopt", installed.path]
            run.currentDirectoryURL = next
            run.environment = environment()
            let app = Bundle.main.bundleURL.path
            if !liesReadOnly(app) { run.environment?["VX_UPDATE_APP"] = app }
            let log = URL(fileURLWithPath: logs).appendingPathComponent("update-prepare.log")
            try mutate("mkdir", log.deletingLastPathComponent())
            try mutate("write", log, data: Data())
            let output = try FileHandle(forWritingTo: log)
            run.standardOutput = output; run.standardError = output
            run.standardInput = FileHandle.nullDevice
            release()
            try run.run()
            run.waitUntilExit()
            if run.terminationStatus != 0 { throw CocoaError(run.terminationStatus == 28 ? .fileWriteOutOfSpace : .fileWriteUnknown) }
            return
        } else {
            let staging = home.appendingPathComponent(".viventium-light-install-\(UUID().uuidString)", isDirectory: true)
            try mutate("mkdir", staging)
            defer { try? mutate("remove", staging) }
            let copy = staging.appendingPathComponent("Light", isDirectory: true)
            try mutate("tree", copy, payload)
            try mutate("chmod", copy)
            if let address = ProcessInfo.processInfo.environment["VX_FIRST_INSTALL_CHECKPOINT"] {
                let hook = Process()
                hook.executableURL = URL(fileURLWithPath: "/usr/bin/perl")
                hook.arguments = ["-MIO::Socket::INET", "-e", "my $s=IO::Socket::INET->new(PeerAddr=>$ARGV[0],Proto=>'tcp') or die $!; print $s qq(first_install\\n); my $ok; read($s,$ok,1);", address]
                try hook.run(); hook.waitUntilExit()
            }
            do { try mutate("rename", copy, installed) } catch {
                if !matches() { throw error }
            }
        }
    }
    let persistent = URL(fileURLWithPath: dataHome)
    try mutate("mkdir", persistent)
    try mutate("atomic", persistent.appendingPathComponent(".vx-app"), data: Data((Bundle.main.bundleURL.path + "\n").utf8))
}

/// One run of `./vx ARGS` (its answer, and whether it could run at all: 126, or "Operation not permitted", is macOS
/// keeping the folder closed), with `input` on its standard input.
/// Her voice here coming back by itself: the wait before try `tries` (1 first): 5, 10, 20, 40, then 60 s at most.
func voiceWait(_ tries: Int) -> TimeInterval { min(60, 5 * pow(2, Double(max(tries, 1) - 1))) }

/// The program and arguments for `vx ARGS`: this checkout's vx; for the dev copy, its own vx (its stop for `down`, its
/// start for `up`). nil: the dev copy without its parts, which runs nothing at all.
func vxCommand(_ args: [String], dev: Bool = instance == "dev", parts: InstanceParts? = parts) -> (program: String, args: [String], folder: String)? {
    if packaged && (olderInstall(at: installed) || unfinishedSetup(at: installed, source: appSource)) {
        return nil  // A new app never starts an unfinished older installer.
    }
    guard dev else { return ("/bin/bash", ["\(root)/vx"] + args, root) }
    guard let parts else { return nil }
    if args.first == "down", let stop = parts.stop { return (stop[0], Array(stop.dropFirst()), parts.folder) }
    if args.first == "up", let start = parts.start { return (start[0], Array(start.dropFirst()), parts.folder) }
    return (parts.vx, args, parts.folder)
}

// A resumed setup keeps its original pending record. Refresh its sign-in once per launch.
let setupOpened = Date().timeIntervalSince1970

func vx(_ args: [String], input: String? = nil, started: ((Process) -> Void)? = nil) -> (said: String, code: Int32, allowed: Bool) {
    guard let command = vxCommand(args) else { return ("", 127, true) }
    let run = Process()
    run.executableURL = URL(fileURLWithPath: command.program)
    run.arguments = command.args
    run.currentDirectoryURL = URL(fileURLWithPath: command.folder)
    run.environment = environment()
    let out = Pipe(), into = Pipe()
    run.standardOutput = out
    run.standardError = args.first == "status" || args.first == "keep" ? out : FileHandle.nullDevice
    let checking = args == ["setup-accounts", "check"]
    if args.first == "setup-accounts" { run.environment?["VX_SETUP_OPENED"] = String(setupOpened) }
    if checking { run.environment?["VX_SETUP_WINDOW"] = "1" }
    run.standardInput = checking || input != nil ? into : FileHandle.nullDevice
    do { try run.run() } catch { return ("", 127, false) }
    started?(run)
    if let input {
        try? into.fileHandleForWriting.write(contentsOf: Data(input.utf8))
        try? into.fileHandleForWriting.close()
    }
    let data = out.fileHandleForReading.readDataToEndOfFile()
    run.waitUntilExit()
    let text = String(data: data, encoding: .utf8) ?? ""
    return (text, run.terminationStatus, !(run.terminationStatus == 126 || text.contains("Operation not permitted")))
}

/// One round of `./vx keep`. False when macOS would not let it read the project folder.
func keep(started: ((Process) -> Void)? = nil) -> Bool {
    let (said, _, allowed) = vx(["keep"], started: started)
    FileHandle.standardOutput.write(said.data(using: .utf8)!)  // (launchd sends it to logs/keep.log)
    // (the copy that is open has no such log, and never writes that one: vx open_at_login reads it as launchd's)
    if !keeping, let first = said.split(whereSeparator: \.isNewline).first { note(String(first)) }
    let kept: [String: Any] = ["blocked": !allowed, "at": Int(Date().timeIntervalSince1970), "root": root,
                               "pid": ProcessInfo.processInfo.processIdentifier, "source": appSource]
    try? FileManager.default.createDirectory(at: keptFile.deletingLastPathComponent(), withIntermediateDirectories: true)
    if let data = try? JSONSerialization.data(withJSONObject: kept) { try? data.write(to: keptFile, options: .atomic) }
    return allowed
}

/// `./vx up [PLACE]`, each line it says handed to `line` as it comes, then its exit status to `done` (both on the main
/// thread). Foundation starts it as a process group of its own (its pid is its group's), so a Quit stops the whole of it:
/// its downloads and builds too (stopping()). No place: the one she last ran; the first time, Local or Hybrid by itself.
@discardableResult
func startHer(place: String? = nil, setupInput: Pipe? = nil, useSavedKey: Bool = false,
              line: @escaping (String) -> Void, done: @escaping (Int32) -> Void) -> Process {
    let run = Process()
    guard let command = vxCommand(["up"] + (place.map { [$0] } ?? [])) else {
        DispatchQueue.main.async { done(127) }
        return run
    }
    run.executableURL = URL(fileURLWithPath: command.program)
    run.arguments = command.args
    run.currentDirectoryURL = URL(fileURLWithPath: command.folder)
    var env = environment()
    if setupInput != nil {
        env["VX_SETUP_WINDOW"] = "1"
        if useSavedKey { env["VX_SETUP_PAID_KEY"] = "1" }
    }
    env["VX_ASKED_BY"] = "the app: \(Asked.now())"
    run.environment = env
    let began = ProcessInfo.processInfo.systemUptime
    func ended(_ code: Int32) {  // (for "Save a report": how long it took, and how this Mac was when it failed)
        fact(logs, "end", [("code", "\(code)"), ("s", String(format: "%.0f", ProcessInfo.processInfo.systemUptime - began))])
        if code != 0 { fact(logs, "mac", MacNow().values) } else { DispatchQueue.global(qos: .utility).async { rememberMac(reportFrom()) } }
    }
    let out = Pipe()
    run.standardOutput = out
    run.standardError = out
    if let setupInput { run.standardInput = setupInput } else { run.standardInput = FileHandle.nullDevice }
    out.fileHandleForReading.readabilityHandler = { handle in
        let data = handle.availableData
        guard !data.isEmpty, let text = String(data: data, encoding: .utf8) else { return }
        for piece in text.split(whereSeparator: { $0 == "\n" || $0 == "\r" }) {
            let said = piece.trimmingCharacters(in: .whitespaces)
            if !said.isEmpty { DispatchQueue.main.async { line(said) } }
        }
    }
    run.terminationHandler = { finished in
        out.fileHandleForReading.readabilityHandler = nil
        DispatchQueue.main.async { done(finished.terminationStatus) }
        ended(finished.terminationStatus)  // (behind it: nothing waits for a note)
    }
    do { try run.run() } catch {
        DispatchQueue.main.async { done(127) }
        ended(127)
    }
    return run
}

/// A start this app made, stopped whole (its process group: vx and what it runs in the foreground). True once it is gone.
@discardableResult
func stopping(_ run: Process?) -> Bool {
    guard let run, run.isRunning else { return true }
    let group = getpgid(run.processIdentifier) == run.processIdentifier ? -run.processIdentifier : run.processIdentifier
    kill(group, SIGTERM)  // (its group: the start and what it runs in the foreground; never this app's own group)
    for _ in 0..<50 where run.isRunning { usleep(100_000) }
    if run.isRunning { kill(group, SIGKILL); usleep(200_000) }
    return !run.isRunning
}

/// The quit reasons macOS gives (the quit Apple event's kAEQuitReason) when it ends this session: typed codes.
let sessionEndReasons: [OSType: String] = [
    OSType(kAELogOut): "log out", OSType(kAEReallyLogOut): "log out", OSType(kAEShowRestartDialog): "restart",
    OSType(kAERestart): "restart", OSType(kAEShowShutdownDialog): "shut down", OSType(kAEShutDown): "shut down"]

/// Whether this quit is macOS ending the session, and which way: the quit Apple event's own reason, or AppKit's notice
/// that this Mac logs out or powers off (willPowerOffNotification). nil: a person's Quit (the panel, the menu,
/// Command-Q, the Dock), and she rests as before. (A restart used to write the rest mark, and the keeper then left her down.)
func sessionEnd(_ event: NSAppleEventDescriptor?, poweringOff: Bool) -> String? {
    if let event, event.eventClass == AEEventClass(kCoreEventClass), event.eventID == AEEventID(kAEQuitApplication),
       let why = event.attributeDescriptor(forKeyword: AEKeyword(kAEQuitReason))
           ?? event.paramDescriptor(forKeyword: AEKeyword(kAEQuitReason)),
       let said = sessionEndReasons[why.typeCodeValue] {
        return said
    }
    return poweringOff ? "log out, restart or shut down" : nil
}

func isUp(_ status: String) -> Bool {
    status.contains("agent: up") && status.contains("ui: up") && !mute(status) && !asking(status) && !awaitingAnswer(status)
}

func awaitingAnswer(_ status: String) -> Bool {
    status.contains("ui: up") && status.split(whereSeparator: \.isNewline).contains {
        $0.trimmingCharacters(in: .whitespaces) == "mind: connected, awaiting first answer"
    }
}
func mindFailure(_ status: String) -> String {
    let prefix = "mind reason: "
    return status.split(whereSeparator: \.isNewline)
        .map { $0.trimmingCharacters(in: .whitespaces) }
        .first { $0.hasPrefix(prefix) }.map { String($0.dropFirst(prefix.count)) } ?? ""
}

func restoreReason(_ status: String) -> String {
    let prefix = "restore reason: "
    return status.split(whereSeparator: \.isNewline).first { $0.hasPrefix(prefix) }
        .map { String($0.dropFirst(prefix.count)) } ?? ""
}

/// Her parts up, but her mind did not answer at the last start (./vx status says so, from logs/blocked): not ready, so
/// opening the app starts her again, which asks her mind again (every process up while her mind could not answer). One its
/// provider refused ("mind: refused") is no such mind: another start would be refused too, so she is up and her page opens.
func mute(_ status: String) -> Bool {
    status.split(whereSeparator: \.isNewline).contains { $0.trimmingCharacters(in: .whitespaces) == "mind: not answering" }
}
/// Her parts up while a start at work has not written its verdict yet (./vx status, from logs/up.lock and
/// logs/mind-answer): not ready until it says, so the panel never introduces her before it (a clean Mac: "Viventium
/// lives here" opened 15 s before the window said her mind could not answer). She is starting. No start at work: as before.
func asking(_ status: String) -> Bool {
    status.split(whereSeparator: \.isNewline).contains {
        $0.trimmingCharacters(in: .whitespaces) == "mind: not asked yet (a start is at work)"
    }
}

// What `./vx up` says of a part ("  tts: started"), in plain words (never "her": no gender on screen); anything else it
// says is already in plain words.
let partWords = ["stt": "hearing", "tts": "the voice", "agent": "the mind", "ui": "the page", "livekit": "calls",
                 "telegram": "Telegram", "chat": "Telegram", "workers": "the Workers", "xperfect": "the Workers",
                 "life-core": "memory", "life-index": "memory", "embed-model": "memory", "model": "this Mac's model",
                 "worker-model": "this Mac's model", "doorbell": "the clock", "doors": "the phone"]

func plain(_ said: String) -> String {
    let parts = said.split(separator: ":", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
    guard parts.count == 2, let words = partWords[parts[0]] else { return said }
    switch parts[1] {
    case let how where how.hasPrefix("building"): return "Getting \(words) ready"
    case let how where how.hasPrefix("started") || how.hasPrefix("ready") || how.hasPrefix("up"): return "Starting \(words)"
    default: return "\(words.prefix(1).uppercased() + words.dropFirst()): \(parts[1])"
    }
}

/// One line of what the app did, in plain words, in logs/app.log (what it opened, started, said; never anything of his).
func note(_ what: String) {
    let line = "\(ISO8601DateFormatter().string(from: Date())) \(what)\n"
    let path = "\(logs)/app.log"
    let file = open(path, O_WRONLY | O_APPEND | O_CREAT, 0o600)
    guard file >= 0 else { return }
    defer { close(file) }
    _ = line.withCString { write(file, $0, strlen($0)) }
    if lseek(file, 0, SEEK_END) > 1_000_000 { rename(path, path + ".1") }
}

func freeGB() -> Int {
    // (what df says, as vx measures it: never purgeable space vx does not count, or the window would start her again
    // and again on space vx refuses)
    if let said = ProcessInfo.processInfo.environment["VX_FREE_GB"], let gb = Int(said) { return gb }  // (a test's)
    let values = try? URL(fileURLWithPath: NSHomeDirectory()).resourceValues(forKeys: [.volumeAvailableCapacityKey])
    return (values?.volumeAvailableCapacity ?? 0) / 1_073_741_824
}

// -- The saved report (tests/report_test.py builds this part alone, up to its end mark) --
// "Save a report" makes one small file the person can open, read and send to whoever helps them. Nothing here sends it.
// The app makes it from its logs folder by itself, so it comes while nothing of Viventium AI runs, and before its Python is here.
import IOKit.ps
import SystemConfiguration

/// Use diagnostic fields for model names, routes and error classes. Never pass conversation or error text.
struct Piece {
    typealias List = [(StaticString, StaticString)]
    let said: String
    private init(_ said: String) { self.said = said }

    static func text(_ ours: StaticString) -> Piece { Piece("\(ours)") }
    static func label(_ prefix: StaticString, _ value: Any?) -> Piece {
        Piece(reportField(value as? String).map { "\(prefix)\($0)" } ?? "")
    }
    static func provider(_ raw: String?) -> Piece {
        Piece(Known.providers.first { "\($0.0)" == raw }.map { "\($0.1)" } ?? reportField(raw) ?? "-")
    }
    static func blockingFilter(_ name: String?) -> Piece {
        let known: [StaticString] = ["Bitdefender", "ESET", "Netskope", "Zscaler"]
        let filter = known.first { "\($0)" == name } ?? "not known"
        return .all(.text(". Blocking filter: "), .text(filter))
    }
    static func all(_ pieces: Piece...) -> Piece { Piece(pieces.map(\.said).joined()) }
    static func number(_ n: Double?, _ digits: Int = 0) -> Piece {
        guard let n, n.isFinite, abs(n) < 10_000_000 else { return Piece("not readable, because the value is missing or invalid") }
        return Piece(String(format: "%.\(digits)f", n))
    }
    static func yes(_ on: Bool?) -> Piece { Piece(on.map { $0 ? "yes" : "no" } ?? unavailable) }
    private static let clocks = ["d MMM HH:mm:ss", "d MMM yyyy, HH:mm:ss"].map { format in
        let clock = DateFormatter()
        clock.locale = Locale(identifier: "en_US_POSIX")
        clock.timeZone = .autoupdatingCurrent
        clock.dateFormat = format
        return clock
    }
    static func time(_ t: Double, day: Bool = false) -> Piece {
        Piece(clocks[day ? 1 : 0].string(from: Date(timeIntervalSince1970: t)))
    }
    /// The words this list has for what a log says, or "other". Nothing said at all is "-".
    static func word(_ raw: String?, _ list: List) -> Piece {
        guard let raw, !raw.isEmpty else { return Piece("-") }
        return Piece(list.first { "\($0.0)" == raw }.map { "\($0.1)" } ?? "other")
    }
    /// A local verdict may carry the app’s translation of a provider failure.
    static func appStatus(_ n: Double?) -> Piece {
        guard let n, n >= 100, n < 600 else { return Piece("") }
        let means = Known.noes.first { "\($0.0)" == String(Int(n)) }
        return .all(.text(", app status "), .number(n), means.map { .all(.text(", "), .text($0.1)) } ?? .text(""))
    }
    enum Shape: String {
        case version = #"^[0-9]{1,4}(\.[0-9]{1,5}){0,3}$"#, macBuild = #"^[0-9]{2}[A-Z][0-9]{1,5}[a-z]?$"#
        case model = #"^[A-Z][A-Za-z]{2,12}[0-9]{1,3},[0-9]{1,3}$"#, stamp = #"^[0-9a-f]{8}$"#
    }
    static func shaped(_ raw: String?, _ shape: Shape) -> Piece {
        Piece(raw.flatMap { $0.range(of: shape.rawValue, options: .regularExpression) != nil ? $0 : nil } ?? "not readable, because the format is missing or invalid")
    }
}

/// The words the report has for what the logs say. A word that is on no list is "other" there.
enum Known {
    static let parts: Piece.List = [
        ("agent", "conversation"), ("ui", "page"), ("livekit", "calls"), ("stt", "hearing"), ("tts", "voice"), ("telegram", "Telegram"),
        ("chat", "Telegram"), ("workers", "Workers"), ("xperfect", "Workers"), ("life-core", "memory"), ("life-index", "memory index"),
        ("embed-model", "memory's model"), ("model", "this Mac's model"), ("worker-model", "this Mac's small model"),
        ("doorbell", "clock's bell"), ("clock", "clock"), ("doors", "phone"), ("menubar", "app"), ("first-look", "first look"),
        ("first-greeting", "first hello"), ("first-voice", "first voice"), ("first-hearing", "first hearing"), ("first-load", "first load"),
        ("first-workers", "first Workers"), ("first-parts", "first parts"), ("first-programs", "accounts' programs"),
        ("first-engine", "Workers' engine"), ("first-page", "first page"), ("first-grok", "Grok's program"), ("page-look", "page's program"),
        ("call-look", "calls' program"), ("hearing-setup", "hearing setup"), ("hearing-files", "hearing's files"),
        ("setup-memory", "memory setup"), ("setup-deep-memory", "deep memory setup"), ("setup-later", "later setup"),
        ("media-check", "pictures' check"), ("workers-later", "later Workers"), ("old-requests", "old records"), ("whisper-try", "hearing try")]
    static let downloads: Piece.List = [
        ("the_system_tools", "system tools"), ("Viventium_AI_s_parts", "Viventium AI's parts"), ("the_Workers__manager", "Workers' manager"),
        ("Grok_Build", "Grok's program"), ("the_voice", "voice"), ("the_page", "page"), ("voice", "voice"), ("first-voice", "first voice"),
        ("hearing", "hearing"), ("ears", "hearing on this Mac"), ("harnesses", "accounts' programs"), ("preferred", "accounts' programs"),
        ("claude", "Claude's program"), ("codex", "ChatGPT's program"), ("xperfect", "Workers' manager")]
    static let steps: Piece.List = [
        ("start", "begins"), ("tools", "system tools"), ("choice_of_mind", "chooses the AI"), ("sign-in", "sign-ins"),
        ("keys_and_folders", "keys and folders"), ("choice_of_mind_again", "chooses the AI again"), ("Grok_s_program", "Grok's program"),
        ("her_page", "page"), ("waits_for_her_page", "waits for the page"), ("waits_for_her_agent", "waits for the conversation"),
        ("her_page_s_first_answer", "page's first answer"), ("waits_for_her_mind", "waits for the AI"), ("asks_her_mind", "asks the AI"),
        ("Chat", "chat is ready"), ("Ready", "ready"), ("the_Workers__settings", "Workers' settings"), ("the_Workers__engine", "Workers' engine"),
        ("the_Workers__engine_up", "Workers' engine is up"), ("the_Workers__engine_not_up", "Workers' engine is not up"),
        ("the_Workers__files", "Workers' files"), ("the_Workers__files_whole", "Workers' files are whole"),
        ("the_Workers__files_unpacked", "Workers' files are unpacked"), ("setup_done", "setup is done"),
        ("the_Workers__own_settings:_local", "Workers' own settings"), ("the_Workers__own_settings:_cloud", "Workers' own settings, online"),
        ("her_libraries:_loaded_once", "libraries loaded once"), ("the_Workers__programs", "accounts' programs"),
        ("the_Workers__programs_whole", "accounts' programs are whole"),
        ("the_Workers__programs_asked_for_their_models", "accounts' programs asked for their models"),
        ("her_page_ready", "page is ready"), ("her_hello_begins", "hello begins"), ("her_hello_sounds", "hello sounds")]
    static let stops: Piece.List = [
        ("chip", "this Mac's chip was read as Intel"), ("memory", "not enough memory (GB)"), ("disk", "not enough free space (GB needed)"),
        ("signin", "a sign-in is needed"), ("small-signin", "a sign-in is needed"), ("key", "a key is needed"), ("small-key", "a key is needed"),
        ("held", "another program is in the way, or a call is on"), ("tools", "Apple's tools are missing"), ("offline", "no internet"),
        ("terminal", "needs a press"), ("download", "a download did not finish"), ("trust", "a download server's certificate was not accepted"),
        ("proxy", "a proxy that cannot be used"), ("stalled", "a download kept stopping"), ("page-build", "the page's files"),
        ("failed", "a step failed"), ("refused", "a download was refused"), ("restore", "a restore is not finished"),
        ("mind", "the AI did not answer"), ("preparing", "still getting ready")]
    static let servers: Piece.List = [
        ("releases.astral.sh", "astral.sh"), ("github.com", "github.com"), ("codeload.github.com", "github.com"), ("raw.githubusercontent.com", "github.com"),
        ("objects.githubusercontent.com", "github.com"), ("release-assets.githubusercontent.com", "github.com"), ("ghcr.io", "ghcr.io"),
        ("pkg-containers.githubusercontent.com", "ghcr.io"), ("huggingface.co", "huggingface.co"), ("cdn-lfs.huggingface.co", "huggingface.co"),
        ("cas-bridge.xethub.hf.co", "huggingface.co"), ("nodejs.org", "nodejs.org"), ("registry.npmjs.org", "npmjs.org"),
        ("pypi.org", "pypi.org"), ("files.pythonhosted.org", "pypi.org"), ("registry.ollama.ai", "ollama.ai"), ("brew.sh", "brew.sh"),
        ("formulae.brew.sh", "brew.sh"), ("conda.anaconda.org", "anaconda.org"), ("repo.prefix.dev", "prefix.dev"),
        ("auth.openai.com", "auth.openai.com"), ("chatgpt.com", "chatgpt.com"), ("api.openai.com", "api.openai.com"),
        ("api.anthropic.com", "api.anthropic.com"), ("claude.ai", "claude.ai"), ("downloads.claude.ai", "claude.ai"),
        ("api.x.ai", "api.x.ai"), ("auth.x.ai", "auth.x.ai"), ("accounts.x.ai", "x.ai"), ("x.ai", "x.ai"), ("api.grok.com", "grok.com"),
        ("api.telegram.org", "telegram.org"), ("viventium.ai", "viventium.ai"), ("www.viventium.ai", "viventium.ai")]
    static let providers: Piece.List = [
        ("whisper_local", "Whisper"), ("mac_local", "Parakeet"), ("mlx_local", "Chatterbox"), ("openrouter_plan", "OpenRouter"),
        ("claude", "Claude"), ("codex", "ChatGPT's program"), ("grok", "Grok"), ("chatgpt_mind", "ChatGPT"), ("grok_mind", "Grok"),
        ("chatgpt_plan", "ChatGPT"), ("xai_plan", "Grok"), ("claude_plan", "Claude"), ("anthropic", "Claude (key)"), ("openai", "OpenAI (key)"),
        ("xai", "xAI (key)"), ("ollama", "this Mac's model"), ("local", "this Mac"), ("OPENAI_API_KEY", "OpenAI (key)"),
        ("ANTHROPIC_API_KEY", "Claude (key)"), ("XAI_API_KEY", "xAI (key)"), ("elevenlabs", "ElevenLabs"), ("cartesia", "Cartesia"),
        ("claude-code", "Claude"), ("codex-cli", "ChatGPT's program"), ("grok-build", "Grok")]
    /// The sign-in's own words (core/chatgpt_sign_in Unopened), and what else can end a download (core/facts why, vx fetch_note).
    static let causes: Piece.List = [
        ("certificate_failed", "certificate not accepted"), ("dns_failed", "server name not found"), ("proxy_failed", "the proxy let nothing through"),
        ("unreachable", "no connection"), ("timed_out", "no answer in time"), ("cut", "connection cut"), ("secure_line", "no secure line"),
        ("http", "the server said no, HTTP"), ("stalled", "stopped at the same point"), ("space", "not enough space"),
        ("file", "a file could not be saved"), ("unverified", "the file was not whole"), ("program", "the program did not start"),
        ("other", "another fault")]
    static let signIns: Piece.List = [
        ("begun", "begun"), ("connected", "connected"), ("signed_in", "connected"), ("not_connected", "not connected"), ("off", "off here"), ("busy", "another one is open"),
        ("keychain_locked", "macOS kept the passwords locked"), ("keychain_save", "macOS did not save it"), ("unavailable", "no answer"),
        ("provider_error", "a fault at the provider, HTTP"), ("too_many", "too many tries, HTTP"), ("not_accepted", "not accepted, HTTP"),
        ("unreachable", "no connection"), ("proxy_sign_in", "the proxy requires sign-in"),
        ("certificate_failed", "no connection, certificate not accepted"), ("callback_failed", "the browser's answer had no way back"),
        ("failed", "failed"), ("browser_failed", "the browser did not open"), ("cancelled", "cancelled"), ("denied", "said no in the browser"),
        ("expired", "not finished in time"), ("timed_out", "not finished in time"), ("signed_out", "signed out"),
        ("scope_missing", "the plan's access is missing"), ("limited", "at its limit"),
        // (the browser said yes, and the chat cannot use it: core/chatgpt_sign_in.py STOP_WORDS)
        ("model_unavailable", "connected, but this plan has no model the chat can use"), ("session_expired", "connected, but the sign-in has run out"),
        ("unauthorized", "connected, but the sign-in was turned away"), ("sign_in", "connected, but it asks for a new sign-in"), ("refused", "connected, but refused"),
        ("revoked", "connected, but the sign-in was taken back"), ("revoking", "it is being taken back"), ("revocation_unconfirmed", "taken back here, not confirmed there"),
        ("account_changed", "connected, but another account is signed in now"), ("grant_changed", "connected, but what it allows has changed"),
        ("consent_changed", "connected, but what was agreed to has changed"), ("authorization_required", "connected, but not allowed to ask"),
        ("stale_session", "it belongs to a sign-in from before"), ("refresh_unavailable", "connected, but it could not be renewed"),
        ("stream_ended", "connected, but its answer broke off"), ("timeout", "no answer in time")]
    /// Which step of a sign-in failed behind the browser (core/chatgpt_sign_in.py SignInError's reasons).
    static let signSteps: Piece.List = [
        ("approval_error", "the browser came back with an error"), ("other_registration", "it came back for another registration"),
        ("identity_missing", "no identity came"), ("identity_unverified", "the identity could not be checked"), ("other_account", "another account came"),
        ("scope_invalid", "what it allows could not be read"), ("credentials_incomplete", "the sign-in that came was not whole"),
        ("identity_scope_missing", "it did not allow the identity"), ("registration_unknown", "its registration is unknown here"),
        ("not_saved", "it could not be saved"), ("local_error", "a fault on this Mac"), ("other", "another fault")]
    static let refusalReasons: Piece.List = [
        ("no_extra_usage", "no extra usage"), ("model_not_in_plan", "model not in this plan"), ("organisation", "organisation"),
        ("request", "request"), ("program_too_old", "program too old"), ("unknown", "unknown"),
        ("spent", "extra usage exhausted"), ("third_party_usage", "needs extra usage"), ("weekly", "weekly limit"), ("session", "session limit"),
        ("effort", "thinking level declined"), ("context", "conversation too long"), ("history", "unreadable history")]
    static let planKinds: Piece.List = [
        ("max5", "Max 5x"), ("max20", "Max 20x"), ("max", "Max"), ("pro", "Pro"), ("free", "Free"), ("plus", "Plus"), ("team", "Team"), ("business", "Business"),
        ("enterprise", "Enterprise"), ("edu", "Edu"), ("go", "Go"), ("unknown", "unknown")]
    static let states: Piece.List = [
        ("up", "answers"), ("limited", "at its limit"), ("sign_in", "sign-in needed"), ("refused", "refused"), ("down", "does not answer")]
    static let kinds: Piece.List = [
        ("plan", "plan"), ("account", "added account"), ("key", "key"), ("signin", "sign-in"), ("program", "program"), ("workers", "Workers' sign-in")]
    static let askers: Piece.List = [
        ("pressed", "a press"), ("opened", "the app was opened"), ("itself", "the app by itself"), ("app", "the app"), ("keeper", "the keeper"),
        ("settings", "a change in Settings"), ("update", "an update")]
    static let openers: Piece.List = [("person", "a person"), ("update", "an update"), ("itself", "macOS at login or the app itself")]
    static let places: Piece.List = [
        ("applications", "Applications"), ("image", "the disk image"), ("moved", "a place macOS moved it to"), ("elsewhere", "another folder")]
    static let looks: Piece.List = [
        ("none", "nothing new"), ("found", "a new version"), ("brought", "a new version is downloaded"), ("failed", "it failed")]
    static let updates: Piece.List = [
        ("updated", "updated"), ("rolled_back", "went back to the version before"), ("waiting", "waits"), ("way_back_kept", "way back kept"),
        ("not_removed", "an old folder stays")]
    static let outcomes: Piece.List = [
        ("first_token", "answered"), ("answered", "answered"), ("empty", "said nothing"), ("timeout", "no answer in time"),
        ("provider_error", "a fault at the provider"), ("cancelled", "stopped"),
        ("not_authorized", "not asked, this conversation may not use it"), ("key_unavailable", "not asked, no key or sign-in for it here"),
        ("hung_before", "not asked, it had given no word a moment before"), ("no_word_in_grace", "no word in the time it had left"), ("silent", "did not answer"),
        ("failed", "failed"), ("refused", "refused"), ("connected", "ChatGPT connected"), ("offline", "no internet"), ("off", "off"),
        ("load", "this Mac could not run the model"), ("absent", "this Mac's model was not up"), ("coming", "this Mac's model is still being downloaded"),
        ("key", "no key or sign-in for it here")]
    static let noes: Piece.List = [
        ("401", "it asks for a new sign-in or another key"), ("402", "its credit is used up"), ("403", "this account may not use it"),
        ("404", "it has no such model"), ("429", "its limit is reached or it was asked too fast")]
    /// Where a fault in a conversation was: the code's own name for the place (brain/, call/, speech/).
    static let faults: Piece.List = [
        ("ClaudePlan", "the AI"), ("_OnlineMind", "the AI"), ("_OpenAIBackup", "the AI"), ("_XaiKey", "the AI"), ("_ChatGPTPlan", "the AI"), ("LLM", "the AI"),
        ("_KeySTT", "the hearing"), ("Hearing", "the hearing"), ("STT", "the hearing"), ("_StreamedTTS", "the voice"), ("_LocalTTS", "the voice"),
        ("_LocalSTT", "the hearing"), ("Direct", "the hearing"), ("hearing change", "a change of the hearing"),
        ("_AlloyTTS", "the voice"), ("_LightSpeech", "the voice"), ("Voice", "the voice"), ("TTS", "the voice"), ("StreamAdapter", "the voice"),
        ("FallbackAdapter", "the AI or the voice, and what stands behind it"), ("voice parts", "the voice's start"), ("voice change", "a change of the voice"),
        ("mind change", "a change of the AI"), ("mind_silent", "the word that the AI is silent"), ("hearing_silent", "the word that the hearing is gone"),
        ("hearing_plan", "the word about the hearing's plan"), ("voice_plan", "the word about the voice's plan"),
        ("worker_sign_in_notice", "the word about a Worker's sign-in"), ("quiet told", "telling a result"), ("files told", "telling of files"),
        ("telling", "telling a result"), ("jobs listen", "the Workers' news"), ("said elsewhere", "words from another window"), ("timing", "the timing"),
        ("status loop", "the status"), ("call place", "where the call is"), ("call waits", "a call that waits"), ("stop", "Stop"), ("resume", "going on after a break")]
    static let channels: Piece.List = [("typed", "typed"), ("voice", "spoken"), ("call", "spoken"), ("page", "page"), ("telegram", "Telegram"), ("phone", "phone")]
    static let heats: Piece.List = [("nominal", "normal"), ("fair", "warm"), ("serious", "hot"), ("critical", "too hot")]
    static let pressures: Piece.List = [("1", "normal"), ("2", "short"), ("4", "very short")]
    /// How setup found an account as it started, and why it started once more (its two lines in logs/app.log).
    static let connections: Piece.List = [
        ("off", "switched off"), ("signing-in", "signing in"), ("no-answer", "gave no answer"), ("was-on", "was connected before"), ("key", "its key"),
        ("not-looked", "not known yet"), ("not-connected", "not connected"), ("on", "connected"), ("cannot-chat", "connected and cannot chat"), ("hers", "the chat's")]
    static let again: Piece.List = [
        ("key", "a key was saved"), ("hers-is-off", "the chat's account was switched off"), ("own-model", "this Mac's own model"),
        ("found", "an account answered again"), ("connected", "an account was connected")]
    /// The app's own notes (logs/app.log) that say what happened: how one begins, and what the report says of it.
    static let notes: Piece.List = [
        ("window: Viventium AI did not start", "window: did not start"), ("window: Viventium AI needs Apple silicon", "window: needs Apple silicon"),
        ("window: Connect your AI", "window: connect your AI"), ("window: Not enough space", "window: not enough space"),
        ("window: Viventium AI cannot reach the internet", "window: no internet"), ("window: Finishing setup", "window: tries a download again"),
        ("window: Getting ", "window: tries a download again"), ("window: Waiting for the download service", "window: waits for a download"),
        ("window: Viventium AI’s mind did not answer", "window: the AI did not answer"), ("window: Chat could not open", "window: the chat could not open"),
        ("window: Updating Viventium AI", "window: updating"), ("window: Restore needs help", "window: a restore needs help"),
        ("window: macOS is not letting", "window: macOS does not let it open its folder"),
        ("window: opened as it was last seen", "the conversation's window opened"), ("window: this WebKit ends a page", "the page's program ended"),
        ("window: the microphone gave nothing", "the microphone gave nothing"), ("window: the microphone opened again", "the microphone opened again"),
        ("her voice here: live", "voice in the menu bar is on"), ("her voice here: ended", "voice in the menu bar ended"),
        ("her voice here would not start", "voice in the menu bar did not start"), ("this Mac said it logs out", "this Mac logs out or shuts down"),
        ("Update waits", "an update waits"), ("Update check paused", "looking for updates stopped"), ("set up: Done", "setup: Done was pressed"),
        ("set up: her window", "setup: the conversation opened"), ("started the ", "a sign-in was begun"),
        ("a start would not stop", "a start would not stop"), ("ended an older build", "an older copy of the app was ended")]
}

/// What is read, from where. A test gives its own folders; nothing here has a default.
struct ReportFrom {
    var root: String, logs: String, state: String
    var mac = MacNow()
    var version: String?, build: String?
    var now = Date()
    /// macOS and this app, as they are compared with an earlier start.
    var system: [String] {
        let os = ProcessInfo.processInfo.operatingSystemVersion
        return ["macOS: \(os.majorVersion).\(os.minorVersion).\(os.patchVersion)", "Viventium AI: \(version ?? "unknown") (\(build ?? "unknown"))"]
    }
}

/// Bound only the diagnostic files. Conversation history and the update journal are independent.
func expireNotes(_ logs: String, now: Date = Date()) {
    for name in ["facts.log", "app.log", "updates.jsonl", "first-start.log"] {
        let path = "\(logs)/\(name)", older = path + ".1"
        var info = stat()
        func expire() {
            guard lstat(older, &info) == 0, info.st_mode & S_IFMT == S_IFREG else { return }
            let cutoff = now.addingTimeInterval(-14 * 86400)
            if Double(info.st_mtimespec.tv_sec) < cutoff.timeIntervalSince1970 { unlink(older); return }
            // The rotated copy can straddle the cutoff. note writes sortable UTC dates.
            let url = URL(fileURLWithPath: older)
            guard name == "app.log", let data = try? Data(contentsOf: url, options: .mappedIfSafe) else { return }
            let date = ISO8601DateFormatter().string(from: cutoff).utf8
            var kept = data[...]
            while kept.prefix(20).lexicographicallyPrecedes(date), let end = kept.firstIndex(of: 10) {
                kept = kept[(end + 1)...]
            }
            if kept.isEmpty { unlink(older) }
            else if kept.count != data.count { try? kept.write(to: url, options: .atomic) }
        }
        expire()
        // Never replace a previous file that still has recent entries.
        if lstat(path, &info) == 0, info.st_mode & S_IFMT == S_IFREG,
           now.timeIntervalSince1970 - Double(info.st_birthtimespec.tv_sec) > 7 * 86400,
           renamex_np(path, older, UInt32(RENAME_EXCL)) == 0 { expire() }
    }
}

/// One line of logs/facts.log: `seconds kind name=value ...`, numbers and single words of ours (vx fact, core/facts.py, the page's own).
@discardableResult
func fact(_ logs: String, _ kind: String, _ values: [(String, String)], at: Date = Date()) -> Bool {
    let line = ([String(format: "%.1f", at.timeIntervalSince1970), kind] + values.map { "\($0.0)=\($0.1)" }).joined(separator: " ") + "\n"
    let file = open("\(logs)/facts.log", O_WRONLY | O_APPEND | O_CREAT, 0o600)
    guard file >= 0 else { return false }
    _ = line.withCString { write(file, $0, strlen($0)) }
    let size = lseek(file, 0, SEEK_END)
    close(file)
    if size > factsMost { rename("\(logs)/facts.log", "\(logs)/facts.log.1") }
    return true
}
let factsMost: off_t = 262_144  // bytes, and one older copy (vx fact, core/facts.py FILE_MOST)

/// Claude's or Codex' own program ended its sign-in in setup. Why, it says in words alone, which nobody keeps: here its code, and whether the
/// person closed it. (The other two write their own line: settings/service.py noted_sign_in.)
func noteOwnSignIn(_ logs: String, _ who: String, code: Int, closed: Bool, after seconds: TimeInterval) {
    guard ["claude", "codex"].contains(who) else { return }
    let how = code == 0 ? "connected" : closed ? "cancelled" : "failed"
    fact(logs, "signin", [("who", who), ("by", "setup"), ("how", how)] + (how == "failed" ? [("n", "\(code)")] : []) + [("s", String(format: "%.1f", seconds))])
}

/// How this Mac is now. Read from macOS in place: nothing goes over the network.
struct MacNow {
    var system = ""  // (in front of macOS's own folders: a test's)
    var most = 3.0  // seconds each reading of it may take
    var network = CFNetworkCopySystemProxySettings()?.takeRetainedValue() as? [String: Any] ?? [:]
    private func number(_ name: String) -> Double? {
        var small: Int32 = 0, large: Int64 = 0, size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0 else { return nil }
        if size == 4 { return sysctlbyname(name, &small, &size, nil, 0) == 0 ? Double(small) : nil }
        return size == 8 && sysctlbyname(name, &large, &size, nil, 0) == 0 ? Double(large) : nil
    }
    private func word(_ name: String) -> String? {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 1, size < 200 else { return nil }
        var bytes = [CChar](repeating: 0, count: size)
        return sysctlbyname(name, &bytes, &size, nil, 0) == 0 ? String(cString: bytes) : nil
    }
    private func here(_ path: String) -> Bool { FileManager.default.fileExists(atPath: system + path) }

    var load: Double? { var one = 0.0; return getloadavg(&one, 1) == 1 ? one : nil }
    var pressure: String? { number("kern.memorystatus_vm_pressure_level").map { String(Int($0)) } }
    var heat: String { ["nominal", "fair", "serious", "critical"][min(max(ProcessInfo.processInfo.thermalState.rawValue, 0), 3)] }
    var saving: Bool { ProcessInfo.processInfo.isLowPowerModeEnabled }
    var battery: Bool? {
        guard let info = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let from = IOPSGetProvidingPowerSourceType(info)?.takeUnretainedValue() as String? else { return nil }
        return from == kIOPSBatteryPowerValue
    }
    var free: Double? {
        (try? URL(fileURLWithPath: NSHomeDirectory()).resourceValues(forKeys: [.volumeAvailableCapacityKey]))?.volumeAvailableCapacity
            .map { Double($0) / 1_073_741_824 }
    }
    /// Whether a VPN is this Mac's way out, and whether there is a way out at all: by the kind of its first interface, never its name.
    var way: (net: Bool, vpn: Bool) {
        let first = ["IPv4", "IPv6"].lazy.compactMap { (SCDynamicStoreCopyValue(nil, "State:/Network/Global/\($0)" as CFString) as? [String: Any])?["PrimaryInterface"] as? String }.first
        return (first != nil, ["utun", "ipsec", "ppp", "tun", "tap"].contains { first?.hasPrefix($0) == true })
    }
    var proxies: (set: Bool, automatic: Bool, types: [String]) {
        let on = { (key: String) in (network[key] as? Int ?? 0) != 0 }
        let manual = ["HTTP", "HTTPS", "SOCKS"].filter { on($0 + "Enable") }
        let automatic = ["ProxyAutoConfig", "ProxyAutoDiscovery"].filter { on($0 + "Enable") }
        return (!manual.isEmpty, !automatic.isEmpty, manual + automatic)
    }
    /// The app an extension belongs to, by name, without its folder.
    func owner(_ item: [String: Any]) -> String {
        if let path = (item["container"] as? [String: Any])?["bundlePath"] as? String, path.hasSuffix(".app"),
           let name = reportField(String((path as NSString).lastPathComponent.dropLast(4))) { return name }
        let id = item["identifier"] as? String
        return product(id ?? "") ?? reportField(id) ?? unavailable
    }
    /// The apps owning enabled extensions.
    var filters: (network: [String], guards: [String])? {
        guard let all = guards else { return nil }
        let on = all.filter { ($0["state"] as? String)?.hasPrefix("activated_enabled") == true }
        func names(_ kind: String) -> [String] {
            on.filter { ($0["categories"] as? [String])?.contains("com.apple.system_extension." + kind) == true }.map(owner)
        }
        return (names("network_extension"), names("endpoint_security"))
    }
    /// For logs/facts.log, at a start's end: what was beside it.
    var values: [(String, String)] {
        let yes = { (on: Bool) in on ? "yes" : "no" }
        let filters = filters
        func names(_ list: [String]) -> String {
            Set(list).sorted().joined(separator: ", ").addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
        }
        return [("load", String(format: "%.1f", load ?? -1)), ("memory", pressure ?? "-"), ("heat", heat), ("saving", yes(saving)),
                ("battery", battery.map(yes) ?? "-"), ("free", String(format: "%.0f", free ?? -1)), ("net", yes(way.net)), ("vpn", yes(way.vpn)),
                ("proxy", yes(proxies.set)), ("automatic", yes(proxies.automatic)), ("filters", filters.map { String($0.network.count) } ?? "-"),
                ("guards", filters.map { String($0.guards.count) } ?? "-"), ("filterNames", names(filters?.network ?? [])),
                ("guardNames", names(filters?.guards ?? []))]
    }

    func lines(_ add: (Piece...) -> Void) {
        let os = ProcessInfo.processInfo.operatingSystemVersion
        add(.text("macOS "), .shaped("\(os.majorVersion).\(os.minorVersion).\(os.patchVersion)", .version), .text(" ("), .shaped(word("kern.osversion"), .macBuild),
            .text("), model "), .shaped(word("hw.model"), .model), .text(", memory "), .number(number("hw.memsize").map { $0 / 1_073_741_824 }),
            .text(" GB, processors "), .number(number("hw.ncpu")), .text(", on for hours: "), .number(ProcessInfo.processInfo.systemUptime / 3600))
        add(.text("Apple silicon: "), .yes(number("hw.optional.arm64") == 1), .text(", this app runs translated: "), .yes(number("sysctl.proc_translated") == 1),
            .text(", Rosetta is here: "), .yes(here("/Library/Apple/usr/share/rosetta/rosetta")), .text(", Homebrew for Intel: "), .yes(here("/usr/local/bin/brew")),
            .text(", Homebrew: "), .yes(here("/opt/homebrew/bin/brew")))
        add(.text("Load "), .number(load, 1), .text(", memory "), .word(pressure, Known.pressures), .text(", heat "), .word(heat, Known.heats),
            .text(", low power mode: "), .yes(saving), .text(", on battery: "), .yes(battery), .text(", free space "), .number(free), .text(" GB"))
        let filters = filters
        add(.text("Network: "), .yes(way.net), .text(", through a VPN: "), .yes(way.vpn), .text(", proxy: "), .yes(proxies.set),
            .text(", automatic proxy: "), .yes(proxies.automatic), .text(", programs that filter the network: "), .number(filters.map { Double($0.network.count) }),
            .text(", programs that guard this Mac: "), .number(filters.map { Double($0.guards.count) }))
    }
}

import AVFoundation

enum ReportBrowser {
    static let chrome = "com.google.Chrome", edge = "com.microsoft.edgemac"
    static let claude = "fcoeoabgfenejglbffodgkkbkcdhcgfn", chat = "hehggadaopoacecdllhhajmbjkdcmajg", edgeChat = "odlomjlbamekndcpllcnffbgeohgkmjh"
    static let browsers = [(chrome, "Google/Chrome"), (edge, "Microsoft Edge"), ("com.brave.Browser", "BraveSoftware/Brave-Browser"),
                           ("com.vivaldi.Vivaldi", "Vivaldi"), ("com.operasoftware.Opera", "com.operasoftware.Opera"),
                           ("company.thebrowser.Browser", "Arc/User Data"), ("org.chromium.Chromium", "Chromium")]

}
/// Read a bounded object, never a URL, history entry, profile label or path from it.
private func reportObject(_ path: String, plist: Bool = false, limit: Int = 4_194_304) -> [String:Any]? {
    reportData(path, plist: plist, limit: limit) as? [String:Any]
}
private func reportData(_ path: String, plist: Bool = false, limit: Int = 4_194_304) -> Any? {
    guard let file = FileHandle(forReadingAtPath: path) else { return nil }
    defer { try? file.close() }
    guard let data = try? file.read(upToCount: limit + 1), data.count <= limit else { return nil }
    if plist { return try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String:Any] }
    return try? JSONSerialization.jsonObject(with: data)
}

private func versionText(_ value: Any?) -> String {
    let value = (value as? [String: Any])?["CFBundleShortVersionString"] ?? value  // (as macOS keeps an extension's)
    return reportField(value as? String) ?? (value as? NSNumber)?.stringValue ?? unavailable
}

private let productIDs = [
    "com.bitdefender": "Bitdefender", "com.eset": "ESET", "com.sophos": "Sophos", "com.crowdstrike": "CrowdStrike Falcon",
    "com.microsoft.wdav": "Microsoft Defender", "com.symantec": "Symantec", "com.malwarebytes": "Malwarebytes",
    "com.avast": "Avast", "com.avg": "AVG", "com.kaspersky": "Kaspersky", "com.mcafee": "McAfee",
    "com.sentinelone": "SentinelOne", "com.objective-see.lulu": "LuLu", "at.obdev.littlesnitch": "Little Snitch",
    "com.zscaler": "Zscaler", "com.netskope": "Netskope", "com.cisco.anyconnect": "Cisco AnyConnect",
    "com.paloaltonetworks": "GlobalProtect", "com.nordvpn": "NordVPN", "com.wireguard": "WireGuard",
    "com.protonvpn": "Proton VPN", "net.mullvad": "Mullvad VPN", "io.tailscale": "Tailscale",
    "com.cloudflare": "Cloudflare WARP", "com.adguard": "AdGuard", "com.fortinet": "FortiClient",
    "com.openai.chat": "ChatGPT", "com.openai.codex": "Codex", "com.anthropic.claudefordesktop": "Claude",
    "ai.viventium": "Viventium AI", "com.ollama.ollama": "Ollama", "com.lmstudio": "LM Studio", "com.todesktop.230313mzl4w4u92": "Cursor"]
private func product(_ id: String) -> String? {
    let lower = id.lowercased()
    return productIDs.first { lower == $0.key || lower.hasPrefix($0.key + ".") }?.value
}

import AudioToolbox
import EventKit
import Network

/// One reading of this Mac, by name: its lines, or why there are none.
struct MacReading {
    let name: String, moves: Bool, read: () throws -> [String]
    init(_ name: String, moves: Bool = false, _ read: @escaping () throws -> [String]) { (self.name, self.moves, self.read) = (name, moves, read) }
}
struct NoReading: Error {
    let why: String
    init(_ why: String) { self.why = why }
}
/// All readings at once, each on its own thread: a disk, a program or a service of macOS that hangs costs its own line, never the report.
/// They begin now; what comes back waits for them, no longer than the limit after their beginning.
func looked(_ looks: [MacReading], within most: Double, calm: Bool = false) -> () -> [(name: String, lines: [String])] {
    final class Found { let lock = NSLock(); var lines = [Int: [String]]() }
    let found = Found(), all = DispatchGroup(), end = DispatchTime.now() + most
    for (n, look) in looks.enumerated() {
        all.enter()
        let one = Thread {
            var lines: [String]
            do { lines = try look.read() } catch { lines = ["\(look.name): could not read: \((error as? NoReading)?.why ?? "the answer has another form")"] }
            found.lock.withLock { found.lines[n] = lines }
            all.leave()
        }
        one.qualityOfService = calm ? .utility : .userInitiated
        one.start()
    }
    return {
        _ = all.wait(timeout: end)
        return found.lock.withLock { looks.enumerated().map { ($1.name, found.lines[$0] ?? ["\($1.name): could not read: no answer in \(Int(most)) s"]) } }
    }
}

/// How this Mac was at the last start that worked: the report's own lines, in one small file that the next such start replaces.
/// Behind the start and at the lowest call on the Mac: nobody waits for it, so each reading may take longer than in a report.
func rememberMac(_ from: ReportFrom) {
    var mac = from.mac
    mac.most = 30
    let looks = looked(mac.looks(from.root).filter { !$0.moves }, within: mac.most, calm: true)() + [("System", from.system)]
    let kept: [String: Any] = ["t": from.now.timeIntervalSince1970, "looks": Dictionary(uniqueKeysWithValues: looks.map { ($0.0, $0.1) })]
    guard let data = try? JSONSerialization.data(withJSONObject: kept) else { return }
    let path = "\(from.logs)/mac-at-start.json"
    guard (try? data.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil else { return }
    chmod(path, 0o600)
}
/// What is other now than at that start: what went and what came, never what stayed. A reading that failed then or now says nothing.
private func changed(_ from: ReportFrom, _ now: [(name: String, lines: [String])]) -> [String] {
    let head = "CHANGED SINCE THE LAST START THAT WORKED", kept = reportObject("\(from.logs)/mac-at-start.json")
    guard let at = kept?["t"] as? Double, let looks = kept?["looks"] as? [String: [String]] else { return [head, "Not readable, because no start that worked is kept yet.", ""] }
    /// Each line as what it is about, and what it says of it.
    func heads(_ lines: [String], _ name: String) -> [String: [String]] {
        var all = [String: [String]]()
        for line in lines.compactMap(reportLine) {
            let colon = line.range(of: ": ")
            all[colon.map { String(line[..<$0.lowerBound]) } ?? name, default: []].append(colon.map { String(line[$0.upperBound...]) } ?? line.trimmingCharacters(in: .whitespaces))
        }
        return all
    }
    var said = [String]()
    for (name, lines) in now + [("System", from.system)] {
        guard let then = looks[name], !(then + lines).contains(where: { $0.contains(": could not read: ") }) else { continue }
        let old = heads(then, name), new = heads(lines, name)
        for about in Set(old.keys).union(new.keys).sorted() {
            // (a line that stands alone is compared by the single things it lists)
            let alone = old[about, default: []].count < 2 && new[about, default: []].count < 2
            let things = { (one: [String: [String]]) in Set(one[about, default: []].flatMap { alone ? $0.components(separatedBy: ", ") : [$0] }) }
            let was = things(old), now = things(new)
            let (gone, came) = (was.subtracting(now).sorted().prefix(20).joined(separator: ", "), now.subtracting(was).sorted().prefix(20).joined(separator: ", "))
            if !gone.isEmpty || !came.isEmpty { said.append("\(about): " + (gone.isEmpty ? "new " + came : came.isEmpty ? "gone " + gone : "was \(gone), now \(came)")) }
        }
    }
    return [head + ", " + Piece.time(at, day: true).said] + (said.isEmpty ? ["Nothing that is read here."] : Array(said.prefix(100))) + [""]
}
private func reportLine(_ line: String) -> String? {
    line.rangeOfCharacter(from: .controlCharacters.union(.newlines)) == nil ? String(line.prefix(4000)) : nil
}

private extension MacNow {
    var guards: [[String:Any]]? {
        reportObject(system + "/Library/SystemExtensions/db.plist", plist: true)?["extensions"] as? [[String:Any]]
    }
    func settings() -> [String] {
        var lines = [String]()
        if !proxies.types.isEmpty { lines.append("Proxy settings on: " + proxies.types.joined(separator: ", ")) }
        let chip = digits(word("machdep.cpu.brand_string"), "Apple (?:M|A)[0-9]{1,2}(?: Max| Pro| Ultra)?") ?? unavailable
        lines.append("Chip \(chip)")
        let permissions = ["not asked", "restricted", "denied", "allowed"]
        for (name, media) in [("Microphone", AVMediaType.audio), ("Camera", AVMediaType.video)] {
            let status = AVCaptureDevice.authorizationStatus(for: media).rawValue
            lines.append("\(name): \(permissions.indices.contains(status) ? permissions[status] : unavailable)")
        }
        lines.append("Accessibility: \(AXIsProcessTrusted() ? "allowed" : "not allowed")")
        if system.isEmpty {
            let locale = Locale.current, zone = TimeZone.current
            let language = digits(locale.language.languageCode?.identifier, "[a-z]{2,3}") ?? unavailable
            let region = digits(locale.region?.identifier, "[A-Z]{2}") ?? unavailable
            lines.append("Language \(language), region \(region), time zone \(TimeZone.knownTimeZoneIdentifiers.contains(zone.identifier) ? zone.identifier : "UTC offset \(zone.secondsFromGMT()) seconds")")
        }
        return lines
    }
    func policies() -> [String] {
        var lines = [String]()
        let managed = system + "/Library/Managed Preferences/"
        let profiles = system + "/var/db/ConfigurationProfiles/Settings/"
        lines.append("Company management: " + (FileManager.default.fileExists(atPath: profiles + ".cloudConfigHasActivationRecord") ? "enrollment record present" : "not readable, because no enrollment record is visible"))
        for (name, id) in [("DNS", "com.apple.dnsSettings.managed"), ("Certificates", "com.apple.security.root"), ("Private Relay", "com.apple.applicationaccess")] {
            let policy = reportObject(managed + id + ".plist", plist: true)
            let relay = policy?["allowCloudPrivateRelay"] as? Bool
            lines.append("\(name): " + (relay == false ? "disabled by policy" : policy != nil && name != "Private Relay" ? "managed policy present" : "not readable, because no active policy is visible"))
        }
        return lines
    }
    func extensions() -> [String] {
        var lines = [String]()
        if let list = guards {
            for item in list.prefix(128) {
                let kinds = item["categories"] as? [String] ?? []
                let role = kinds.contains(where: { $0.hasSuffix(".network_extension") }) ? "Network filter or VPN"
                    : kinds.contains(where: { $0.hasSuffix(".endpoint_security") }) ? "System guard" : "Other system extension"
                let active = (item["state"] as? String).map { $0.hasPrefix("activated_enabled") ? "active" : "not active" } ?? unavailable
                lines.append("\(role): \(owner(item)) \(versionText(item["bundleVersion"] ?? item["version"])), \(active)")
            }
        } else { lines.append("Network and guard products not readable, because macOS did not supply the extension list.") }
        return lines
    }
    func daemons() -> [String] {
        var lines = [String]()
        let daemons = system + "/Library/LaunchDaemons/"
        if let files = try? FileManager.default.contentsOfDirectory(atPath: daemons) {
            var labels = Set<String>()
            for file in files where file.hasSuffix(".plist") {
                if let label = reportField(reportObject(daemons + file, plist: true)?["Label"] as? String),
                   !label.lowercased().hasPrefix("com.apple."), !label.contains("/") { labels.insert(label) }
            }
            if !labels.isEmpty { lines.append("Background programs: " + labels.sorted().prefix(40).joined(separator: ", ")) }
        }
        return lines
    }
    func apps() -> [String] {
        var lines = [String]()
        let active = system.isEmpty ? Set(NSWorkspace.shared.runningApplications.compactMap(\.bundleIdentifier)) : []
        let apps = system + "/Applications/"
        for entry in (try? FileManager.default.contentsOfDirectory(atPath: apps)) ?? [] where entry.hasSuffix(".app") {
            guard let bundle = Bundle(path: apps + entry), let id = bundle.bundleIdentifier, let name = product(id) else { continue }
            lines.append("\(name) \(versionText(bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString"))), \(active.contains(id) ? "running" : "not running")")
        }
        return lines
    }
    func browsers() -> [String] {
        var lines = [String]()
        let library = home + "/Library/"
        let preferred = system.isEmpty ? NSWorkspace.shared.urlForApplication(toOpen: URL(string: "https://example.invalid")!).flatMap { Bundle(url: $0)?.bundleIdentifier } : nil
        let browsers = ReportBrowser.browsers + [("com.apple.Safari", "Safari"), ("org.mozilla.firefox", "Firefox")]
        let names = ["Chrome", "Edge", "Brave", "Vivaldi", "Opera", "Arc", "Chromium", "Safari", "Firefox"]
        lines.append("Default browser: " + (browsers.firstIndex { $0.0 == preferred }.map { names[$0] } ?? reportField(preferred) ?? unavailable))
        for (index, browser) in browsers.enumerated() {
            let (id, path) = browser
            let root = library + "Application Support/" + path
            let url = system.isEmpty ? NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) : nil
            let profiles = path == "Safari" ? nil : try? FileManager.default.contentsOfDirectory(atPath: root)
            guard url != nil || profiles != nil else { continue }
            let bundle = url.flatMap { Bundle(url: $0) }
            lines.append("\(names[index]) \(versionText(bundle?.object(forInfoDictionaryKey: "CFBundleShortVersionString")))")
            var extensions = [String]()
            if path == "Safari" {
                lines.append("Extensions not readable.")
                continue
            } else {
                for profile in [""] + (profiles ?? []).filter({ $0 == "Default" || $0.hasPrefix("Profile ") || path == "Firefox" && $0 == "Profiles" }) {
                    let dir = root + "/" + profile + "/"
                    if path == "Firefox" {
                        for folder in (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [] {
                            let items = reportObject(dir + folder + "/extensions.json")?["addons"] as? [[String:Any]] ?? []
                            for row in items where row["type"] as? String == "extension" {
                                extensions.append(extensionLine(row["id"] as? String, row["version"], row["active"] as? Bool))
                            }
                        }
                        continue
                    }
                    var seen = Set<String>()
                    for file in ["Secure Preferences", "Preferences"] {
                        let data = reportObject(dir + file, limit: 16_777_216)?["extensions"] as? [String:Any]
                        for (key, value) in data?["settings"] as? [String:Any] ?? [:] {
                            guard let row = value as? [String:Any], seen.insert(key).inserted else { continue }
                            let manifest = row["manifest"] as? [String:Any]
                            let disabled = row["disable_reasons"] as? [Int]
                            let on = (row["state"] as? Int).map { $0 == 1 && disabled?.isEmpty != false } ?? disabled?.isEmpty
                            extensions.append(extensionLine(key, manifest?["version"], on))
                        }
                    }
                }
            }
            if extensions.isEmpty { lines.append("Extensions not readable, because no installed entries were available.") }
            lines += extensions.sorted().prefix(250)
        }
        lines.append("Extension connection and sign-in not readable, because installation does not establish either.")
        return lines
    }
    /// Where a person's own files are (a test's folder stands for all of this Mac).
    var home: String { system.isEmpty ? NSHomeDirectory() : system }

    /// When this Mac started and slept, what it moved to the disk for want of memory, its battery, its disk.
    func power() throws -> [String] {
        func moment(_ name: String) -> String {
            var at = timeval(), size = MemoryLayout<timeval>.size
            guard sysctlbyname(name, &at, &size, nil, 0) == 0 else { return "not readable" }
            return at.tv_sec == 0 ? "none since then" : Piece.time(Double(at.tv_sec), day: true).said
        }
        var swap = xsw_usage(), size = MemoryLayout<xsw_usage>.size, load = [0.0, 0.0, 0.0], disk = statfs()
        guard sysctlbyname("vm.swapusage", &swap, &size, nil, 0) == 0, getloadavg(&load, 3) == 3, statfs(NSHomeDirectory(), &disk) == 0 else { throw NoReading("macOS gave no answer") }
        var battery = "none"
        if let info = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(), let list = IOPSCopyPowerSourcesList(info)?.takeRetainedValue() as? [CFTypeRef],
           let one = list.lazy.compactMap({ IOPSGetPowerSourceDescription(info, $0)?.takeUnretainedValue() as? [String: Any] }).first(where: { $0[kIOPSTypeKey] as? String == kIOPSInternalBatteryType }),
           let left = one[kIOPSCurrentCapacityKey] as? Int { battery = "\(left) %, charging: \(said(one[kIOPSIsChargingKey] as? Bool == true))" }
        let kind = withUnsafePointer(to: &disk.f_fstypename) { $0.withMemoryRebound(to: CChar.self, capacity: 16) { String(cString: $0) } }
        let format = Piece.word(kind, [("apfs", "APFS"), ("hfs", "Mac OS Extended")]).said
        let volume = try? URL(fileURLWithPath: NSHomeDirectory()).resourceValues(forKeys: [.volumeSupportsCaseSensitiveNamesKey, .volumeIsInternalKey])
        let path = NSHomeDirectory()
        let place = !path.hasPrefix("/Users/") ? "in another place" : path.range(of: "^/Users/[A-Za-z0-9._-]+$", options: .regularExpression) == nil ? "with spaces or other letters" : "usual"
        var groups = [Int32](repeating: -1, count: 256), count = Int32(256)
        getgrouplist(NSUserName(), Int32(getgid()), &groups, &count)
        return ["This Mac started \(moment("kern.boottime")), last sleep \(moment("kern.sleeptime")), last wake \(moment("kern.waketime"))",
                String(format: "Memory moved to the disk %.1f of %.1f GB, load in 1, 5 and 15 minutes %.1f, %.1f, %.1f", Double(swap.xsu_used) / 1_073_741_824, Double(swap.xsu_total) / 1_073_741_824, load[0], load[1], load[2]),
                "Battery: \(battery)",
                "Home folder: path \(place), disk \(format), inside this Mac: \(said(volume?.volumeIsInternal == true)), "
                    + "capital letters count: \(said(volume?.volumeSupportsCaseSensitiveNames == true)), size \(disk.f_blocks * UInt64(disk.f_bsize) / 1_000_000_000) GB",
                "This person may change the Mac (administrator): \(said(groups.prefix(Int(max(0, count))).contains(80)))"]
    }
    private func said(_ on: Bool) -> String { on ? "yes" : "no" }

    /// The screens by kind and size, and what changes how everything on them looks.
    func screens() throws -> [String] {
        var ids = [CGDirectDisplayID](repeating: 0, count: 16), count: UInt32 = 0
        guard CGGetActiveDisplayList(16, &ids, &count) == .success else { throw NoReading("macOS gave no answer") }
        let look = NSWorkspace.shared
        return ["Screens: \(count)"] + ids.prefix(Int(count)).map { id in
            let mode = CGDisplayCopyDisplayMode(id), wide = max(mode?.width ?? 0, 1)
            return "  Screen \(CGDisplayIsBuiltin(id) != 0 ? "built in" : "outside"), \(mode?.width ?? 0) x \(mode?.height ?? 0) points, density \((mode?.pixelWidth ?? 0) / wide)"
                + ", \(Int(mode?.refreshRate ?? 0)) Hz" + (CGDisplayIsMain(id) != 0 ? ", the main one" : "") + (CGDisplayIsInMirrorSet(id) != 0 ? ", mirrored" : "")
        } + ["Look of the screen: dark \(said(UserDefaults.standard.string(forKey: "AppleInterfaceStyle") == "Dark")), less motion \(said(look.accessibilityDisplayShouldReduceMotion)), "
            + "less see-through \(said(look.accessibilityDisplayShouldReduceTransparency)), more contrast \(said(look.accessibilityDisplayShouldIncreaseContrast)), VoiceOver \(said(look.isVoiceOverEnabled))"]
    }

    /// The sound devices by kind alone: macOS's own list has their names, which people give them.
    func sound() throws -> [String] {
        let list = try JSONSerialization.jsonObject(with: macSays("/usr/sbin/system_profiler", ["SPAudioDataType", "-json", "-detailLevel", "mini"])) as? [String: Any]
        guard let groups = list?["SPAudioDataType"] as? [[String: Any]] else { throw NoReading("the answer has another form") }
        let all = groups.flatMap { $0["_items"] as? [[String: Any]] ?? [] }
        func kind(_ one: [String: Any]) -> String {
            let raw = (one["coreaudio_device_transport"] as? String ?? "").replacingOccurrences(of: "coreaudio_device_type_", with: "")
            return Piece.word(raw.isEmpty ? "other" : raw,
                       [("builtin", "built in"), ("bluetooth", "Bluetooth"), ("bluetoothle", "Bluetooth"), ("usb", "USB"), ("hdmi", "HDMI"), ("displayport", "DisplayPort"), ("airplay", "AirPlay"),
                        ("thunderbolt", "Thunderbolt"), ("virtual", "made by a program"), ("aggregate", "several as one"), ("continuitycapturewired", "iPhone"), ("continuitycapturewireless", "iPhone")]).said
        }
        func chosen(_ key: String) -> String {
            guard let one = all.first(where: { $0["coreaudio_default_audio_\(key)_device"] as? String == "spaudio_yes" }) else { return "none chosen" }
            let headphones = key == "output" && (one["coreaudio_output_source"] as? String)?.contains("Headphones") == true
            return kind(one) + (headphones ? " headphones" : "") + ", \((one["coreaudio_device_srate"] as? NSNumber)?.intValue ?? 0) Hz"
        }
        let kinds = Dictionary(grouping: all, by: kind).mapValues(\.count).sorted { $0.key < $1.key }
        return ["Sound out: " + chosen("output"), "Sound in: " + chosen("input"), "Sound devices: " + (kinds.isEmpty ? "none" : kinds.map { "\($0.value) \($0.key)" }.joined(separator: ", "))]
    }
    /// How loud the chosen output is: a Mac that is turned down looks like a voice that does not come.
    func loudness() throws -> [String] {
        func value<T>(_ id: AudioObjectID, _ what: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope, _ start: T) -> T? {
            var at = AudioObjectPropertyAddress(mSelector: what, mScope: scope, mElement: kAudioObjectPropertyElementMain), got = start, size = UInt32(MemoryLayout<T>.size)
            return withUnsafeMutablePointer(to: &got) { AudioObjectGetPropertyData(id, &at, 0, nil, &size, $0) } == 0 ? got : nil
        }
        guard let out = value(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultOutputDevice, kAudioObjectPropertyScopeGlobal, AudioObjectID(0)), out != 0 else { throw NoReading("no sound output is chosen") }
        let loud = value(out, kAudioHardwareServiceDeviceProperty_VirtualMainVolume, kAudioObjectPropertyScopeOutput, Float32(0)), mute = value(out, kAudioDevicePropertyMute, kAudioObjectPropertyScopeOutput, UInt32(0))
        return ["Loudness: \(loud.map { "\(Int($0 * 100)) %" } ?? "set on the device itself"), turned off: \(said(mute == 1))"]
    }

    /// The way to the internet by kind, and who looks up our servers' names. No name of a network and no address.
    func route() throws -> [String] {
        let monitor = NWPathMonitor(), came = DispatchSemaphore(value: 0)
        var path: NWPath?
        monitor.pathUpdateHandler = { if path == nil { path = $0; came.signal() } }
        monitor.start(queue: DispatchQueue(label: "report.way"))
        defer { monitor.cancel() }
        came.wait()
        guard let path else { throw NoReading("macOS gave no answer") }
        let kinds = ([(.wifi, "Wi-Fi"), (.wiredEthernet, "cable"), (.cellular, "mobile"), (.other, "VPN or another kind")] as [(NWInterface.InterfaceType, String)]).filter { path.usesInterfaceType($0.0) }.map(\.1)
        return ["Way out: \(kinds.isEmpty ? "none" : kinds.joined(separator: " and ")), reaches the internet: \(said(path.status == .satisfied)), IPv4 \(said(path.supportsIPv4)), "
            + "IPv6 \(said(path.supportsIPv6)), metered: \(said(path.isExpensive)), Low Data Mode: \(said(path.isConstrained))"]
    }
    func lookups() throws -> [String] {
        let servers = (SCDynamicStoreCopyValue(nil, "State:/Network/Global/DNS" as CFString) as? [String: Any])?["ServerAddresses"] as? [String] ?? []
        let known = [("127.", "a program on this Mac"), ("::1", "a program on this Mac"), ("8.8.", "Google"), ("2001:4860:", "Google"), ("1.1.1.", "Cloudflare"), ("1.0.0.", "Cloudflare"),
                     ("2606:4700:", "Cloudflare"), ("9.9.9.", "Quad9"), ("149.112.112.", "Quad9"), ("208.67.", "OpenDNS"), ("94.140.", "AdGuard"), ("45.90.", "NextDNS"), ("76.76.", "Control D")]
        func who(_ address: String) -> String {
            if let one = known.first(where: { address.hasPrefix($0.0) }) { return one.1 }
            let part = address.split(separator: ".").compactMap { Int($0) }
            if part.count == 4 {
                if part[0] == 100, (64...127).contains(part[1]) { return "a VPN" }
                return part[0] == 10 || part[0] == 192 && part[1] == 168 || part[0] == 172 && (16...31).contains(part[1]) || part[0] == 169 ? "the router or a company" : "another public one"
            }
            return ["fe80", "fc", "fd"].contains { address.lowercased().hasPrefix($0) } ? "the router or a company" : "another public one"
        }
        let found = Set(servers.map(who)).sorted()
        let lines = ["Server names are looked up by: " + (found.isEmpty ? "none" : found.joined(separator: ", "))]
        let head = "Our servers named in this Mac's hosts file: "
        guard let data = FileManager.default.contents(atPath: system + "/etc/hosts") else { return lines + [head + "could not read: the file is not there"] }
        let words = Set(String(decoding: data, as: UTF8.self).split(whereSeparator: \.isNewline).flatMap { $0.prefix { $0 != "#" }.split(whereSeparator: \.isWhitespace).dropFirst() }.map(String.init))
        let named = Known.servers.map { "\($0.0)" }.filter(words.contains)
        return lines + [head + (named.isEmpty ? "none" : named.joined(separator: ", "))]
    }
    func firewall() throws -> [String] {
        let said = String(decoding: try macSays("/usr/libexec/ApplicationFirewall/socketfilterfw", ["--getglobalstate"]), as: UTF8.self)
        guard let state = [("State = 0", "off"), ("State = 1", "on"), ("State = 2", "on, everything from outside is blocked")].first(where: { said.contains($0.0) }) else { throw NoReading("the answer has another form") }
        return ["macOS firewall: " + state.1]
    }
    /// Asked of macOS without a question to the person.
    func further() -> [String] {
        let calendar = ["not asked", "restricted", "denied", "allowed", "only writing"], status = EKEventStore.authorizationStatus(for: .event).rawValue
        return ["Screen recording: \(CGPreflightScreenCaptureAccess() ? "allowed" : "not allowed")", "Calendar in macOS: \(calendar.indices.contains(status) ? calendar[status] : unavailable)"]
    }

    /// Every copy of this app macOS knows of, where it is by kind and whether it runs.
    func copies() -> [String] {
        let id = "ai.viventium.light", running = system.isEmpty ? Set(NSWorkspace.shared.runningApplications.compactMap { $0.bundleURL?.path }) : []
        let folder = system + "/Applications/"
        let paths = system.isEmpty ? Set(NSWorkspace.shared.urlsForApplications(withBundleIdentifier: id).map(\.path))
            : Set(((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasSuffix(".app") }.map { folder + $0 }.filter { Bundle(path: $0)?.bundleIdentifier == id })
        // (the one that runs first, then those in Applications: these explain a fault)
        func rank(_ path: String) -> String { (running.contains(path) ? "0" : "1") + (path.hasPrefix(folder) ? "0" : "1") + path }
        let lines = paths.sorted { rank($0) < rank($1) }.map { path -> String in
            let place = path.hasPrefix(folder) || path.hasPrefix(home + "/Applications/") ? "Applications" : path.hasPrefix("/Volumes/") ? "a disk image or another disk"
                : path.contains("/AppTranslocation/") ? "a place macOS moved it to" : path.contains("/.Trash/") ? "the Trash" : "another folder"
            // (one that lies elsewhere and does not run is not opened: macOS might ask the person for that folder)
            guard place == "Applications" || running.contains(path) else { return "  Copy in \(place), version not read, not running" }
            let info = reportObject(path + "/Contents/Info.plist", plist: true)
            let number = { (key: String) in digits(info?[key] as? String, #"[0-9]+(\.[0-9]+){0,3}"#) ?? "unknown" }
            return "  Copy \(number("CFBundleShortVersionString")) (\(number("CFBundleVersion"))) in \(place), \(running.contains(path) ? "running" : "not running")"
        }
        return ["Copies of Viventium AI: \(lines.count)"] + lines.prefix(10)
    }
    /// Who holds the ports Viventium AI needs. Only this person's own programs can be seen.
    func ports(_ root: String) -> [String] {
        let ours: [UInt16: String] = [3400: "page", 7880: "calls", 8869: "clock's bell", 8930: "hearing", 8940: "voice", 11435: "this Mac's model", 11436: "this Mac's small model", 11437: "memory's model"]
        var pids = [pid_t](repeating: 0, count: 16_384), files = [proc_fdinfo](repeating: proc_fdinfo(), count: 4096), held = [UInt16: String]()
        let place = URL(fileURLWithPath: root).resolvingSymlinksInPath().path
        let count = Int(proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.stride)))
        for pid in pids.prefix(max(0, count)) where pid > 1 {
            let size = Int(proc_pidinfo(pid, PROC_PIDLISTFDS, 0, &files, Int32(files.count * MemoryLayout<proc_fdinfo>.stride)))
            for file in files.prefix(max(0, size) / MemoryLayout<proc_fdinfo>.stride) where file.proc_fdtype == UInt32(PROX_FDTYPE_SOCKET) {
                var info = socket_fdinfo()
                let whole = Int32(MemoryLayout<socket_fdinfo>.size)
                guard proc_pidfdinfo(pid, file.proc_fd, PROC_PIDFDSOCKETINFO, &info, whole) == whole, info.psi.soi_kind == Int32(SOCKINFO_TCP), info.psi.soi_proto.pri_tcp.tcpsi_state == TSI_S_LISTEN else { continue }
                let port = UInt16(bigEndian: UInt16(truncatingIfNeeded: info.psi.soi_proto.pri_tcp.tcpsi_ini.insi_lport))
                guard ours[port] != nil, held[port] == nil else { continue }
                var name = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN)), inside = proc_vnodepathinfo()
                proc_pidpath(pid, &name, UInt32(name.count))
                proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &inside, Int32(MemoryLayout<proc_vnodepathinfo>.size))
                let program = String(cString: name), at = withUnsafePointer(to: &inside.pvi_cdir.vip_path) { $0.withMemoryRebound(to: CChar.self, capacity: Int(MAXPATHLEN)) { String(cString: $0) } }
                let word = Piece.word((program as NSString).lastPathComponent, [("com.docker.backend", "Docker"), ("ollama", "Ollama"), ("node", "node"), ("livekit-server", "livekit-server"),
                    ("Python", "Python"), ("python3", "Python"), ("python3.12", "Python"), ("LM Studio", "LM Studio"), ("ssh", "ssh")]).said
                held[port] = [program, at].contains { $0.hasPrefix(place + "/") || $0 == place } ? "this copy of Viventium AI"
                    : [program, at].contains { $0.lowercased().contains("viventium") } ? "another copy of Viventium AI" : word == "other" ? "another program" : word
            }
        }
        return ours.sorted { $0.key < $1.key }.map { "Port \($0.key) (\($0.value)): \(held[$0.key] ?? "free, or held by another user of this Mac")" }
    }
    /// Which copies of the three accounts' programs are here, by the kind of their place and their version. None is run for it.
    func programs(_ root: String) -> [String] {
        let pins = reportObject("\(root)/core/downloads.json")?["harnesses"] as? [String: [String: Any]] ?? [:], number = #"[0-9]+(\.[0-9]+){1,3}"#
        let places = [("/.local/bin/", "the person's"), ("/.npm-global/bin/", "npm's"), ("/.bun/bin/", "Bun's"), ("/opt/homebrew/bin/", "Homebrew's"), ("/usr/local/bin/", "one in /usr/local")]
        return [("claude", "Claude Code"), ("codex", "Codex"), ("grok", "Grok Build")].map { name, title in
            let grok = name == "grok", mine = grok ? "\(root)/tools/grok-build/grok" : "\(root)/tools/harnesses/\(name)"
            let pin = grok ? reportObject("\(root)/tools/grok-build-pin.json")?["version"] : pins[name]?["version"]
            var found = FileManager.default.fileExists(atPath: mine) ? ["its own \(digits(pin as? String, number) ?? "of unknown version")"] : []
            for (place, whose) in places {
                let path = (place.hasPrefix("/.") ? home : system) + place + name
                guard FileManager.default.fileExists(atPath: path) else { continue }
                let real = URL(fileURLWithPath: path).resolvingSymlinksInPath().path
                let version = real.contains("/ChatGPT.app/") ? "in the ChatGPT app" : real.split(separator: "/").reversed().lazy.compactMap { digits(String($0), number) }.first ?? "of unknown version"
                found.append("\(whose) \(version)")
            }
            return "\(title): " + (found.isEmpty ? "not here" : found.joined(separator: ", "))
        }
    }
    /// How our own programs ended by a fault, from macOS's own records: kinds and times. Another program's record is not opened, or not told.
    func crashes() -> [String] {
        let own: Piece.List = [("Viventium AI", "app"), ("menubar", "app"), ("livekit-server", "calls"), ("python3.12", "Python"), ("python3.13", "Python"), ("Python", "Python"), ("node", "node"), ("llama-server", "this Mac's model"),
                               ("ollama", "this Mac's model"), ("claude", "Claude's program"), ("codex", "ChatGPT's program"), ("grok", "Grok's program")]
        let since = Date().addingTimeInterval(-14 * 86400)
        var files = [(at: Date, path: String, name: String)]()
        for folder in Set([home, system].map { $0 + "/Library/Logs/DiagnosticReports" }) {
            for name in (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? [] {
                guard name.hasPrefix("JetsamEvent-") || name.hasPrefix("panic-") || name.hasPrefix("Viventium AI_20")
                    || own.contains(where: { name.hasPrefix("\($0.0)-20") && name.hasSuffix(".ips") }) else { continue }
                if let at = (try? FileManager.default.attributesOfItem(atPath: folder + "/" + name))?[.modificationDate] as? Date, at > since { files.append((at, folder + "/" + name, name)) }
            }
        }
        files.sort { $0.at > $1.at }
        let short = files.filter { $0.name.hasPrefix("JetsamEvent-") }, panics = files.filter { $0.name.hasPrefix("panic-") }, noted = files.filter { $0.name.hasPrefix("Viventium AI_20") }
        let ended = files.filter { $0.name.hasSuffix(".ips") && !$0.name.hasPrefix("JetsamEvent-") && !$0.name.hasPrefix("panic-") }
        var lines = [String](), broken = 0
        for file in ended.prefix(40) {
            guard let data = FileManager.default.contents(atPath: file.path), let end = data.firstIndex(of: 10),
                  let one = try? JSONSerialization.jsonObject(with: data[(end + 1)...]) as? [String: Any] else { broken += 1; continue }
            guard ["coalitionName", "codeSigningID"].contains(where: { (one[$0] as? String)?.hasPrefix("ai.viventium") == true }) else { continue }
            let fault = one["exception"] as? [String: Any], ending = one["termination"] as? [String: Any]
            func word(_ value: Any?, _ list: String) -> String { let said = allowed(value as? String, list); return said == unavailable ? "another cause" : said }
            let images = one["usedImages"] as? [[String: Any]] ?? [], threads = one["threads"] as? [[String: Any]] ?? [], thread = one["faultingThread"] as? Int ?? -1
            let frames = threads.indices.contains(thread) ? threads[thread]["frames"] as? [[String: Any]] ?? [] : []
            let names = frames.compactMap { ($0["imageIndex"] as? Int).flatMap { images.indices.contains($0) ? images[$0]["name"] as? String : nil } }.filter { !$0.hasPrefix("libsystem_") && $0 != "libc++abi.dylib" }
            let place = allowed(names.first, "AppKit AttributeGraph SwiftUI WebKit WebCore JavaScriptCore Metal MetalPerformanceShaders CoreAudio AudioToolbox AVFAudio AVFCapture CoreML Accelerate Foundation CoreFoundation QuartzCore SkyLight libobjc.A.dylib libdispatch.dylib libswiftCore.dylib dyld")
            lines.append("  Crash: \(Piece.word(own.first { file.name.hasPrefix("\($0.0)-20") }.map { "\($0.0)" }, own).said) at \(Piece.time(file.at.timeIntervalSince1970).said), "
                + "\(word(fault?["type"], "EXC_CRASH EXC_BAD_ACCESS EXC_BREAKPOINT EXC_RESOURCE EXC_GUARD EXC_BAD_INSTRUCTION EXC_ARITHMETIC")), \(word(fault?["signal"], "SIGSEGV SIGABRT SIGKILL SIGBUS SIGTRAP SIGILL SIGFPE SIGTERM SIGQUIT SIGSYS")), "
                + "ended by \(word(ending?["namespace"], "SIGNAL DYLD CODESIGNING JETSAM RUNNINGBOARD TCC LIBSYSTEM OBJC GUARD SPRINGBOARD")) \((ending?["code"] as? NSNumber)?.intValue ?? 0), in \(place == unavailable ? "its own code" : place)")
        }
        let crashed = lines.count
        func sum(_ list: [(at: Date, path: String, name: String)]) -> String { "\(list.count) times" + (list.first.map { ", last \(Piece.time($0.at.timeIntervalSince1970).said)" } ?? "") }
        lines += noted.prefix(20).map { file in
            let kind = file.name.split(separator: ".").dropFirst().first.map(String.init)
            return "  macOS noted the app at \(Piece.time(file.at.timeIntervalSince1970).said): "
                + Piece.word(kind, [("hang", "stood still"), ("spin", "stood still"), ("cpu_resource", "much processor time"), ("diskwrites_resource", "much writing to the disk"), ("wakeups_resource", "woke the Mac often")]).said
        }
        return ["Crashes of our own programs in 14 days: \(crashed), crash files that could not be read: \(broken)"] + lines
            + ["This Mac ran out of memory in 14 days (JetsamEvent): \(sum(short))", "This Mac itself crashed in 14 days: \(sum(panics))"]
    }

    /// Every reading, in the report's order. Read in a pressed report alone, and so not compared with an earlier start (`moves`), is what changes by
    /// itself every minute, what may lie where macOS asks the person first (browsers, copies), and the sound, which starts system_profiler.
    func looks(_ root: String) -> [MacReading] {
        [MacReading("Chip, permissions and language", settings), MacReading("Company policies", policies), MacReading("System extensions", extensions), MacReading("Background programs", daemons), MacReading("Programs", apps),
         MacReading("Browsers", moves: true, browsers), MacReading("This Mac", moves: true) {
            var said = [String]()
            lines { (pieces: Piece...) in said.append(pieces.map(\.said).joined()) }
            return said
         }, MacReading("Power, memory and disk", moves: true, power), MacReading("Screens", screens), MacReading("Sound", moves: true, sound), MacReading("Loudness", moves: true, loudness), MacReading("Way out", route), MacReading("Server names", lookups),
         MacReading("macOS firewall", firewall), MacReading("Screen recording and calendar", further), MacReading("Copies of Viventium AI", moves: true, copies), MacReading("Ports", moves: true) { ports(root) },
         MacReading("AI programs", { programs(root) }), MacReading("Crashes", moves: true, crashes)]
    }
    /// What one of macOS's own programs says. It is ended when its time is over.
    private func macSays(_ program: String, _ words: [String]) throws -> Data {
        let run = Process(), out = Pipe()
        run.executableURL = URL(fileURLWithPath: system + program)
        run.arguments = words
        (run.standardInput, run.standardOutput, run.standardError) = (FileHandle.nullDevice, out, FileHandle.nullDevice)
        guard (try? run.run()) != nil else { throw NoReading("macOS's own program for it did not start") }
        DispatchQueue.global().asyncAfter(deadline: .now() + most) { if run.isRunning { kill(run.processIdentifier, SIGKILL) } }
        let said = out.fileHandleForReading.readDataToEndOfFile()
        run.waitUntilExit()
        guard run.terminationStatus == 0 else { throw NoReading("macOS's own program ended with a fault") }
        return said
    }
    var extensionNames: [String:String] {
        [ReportBrowser.claude:"Claude", ReportBrowser.chat:"ChatGPT", ReportBrowser.edgeChat:"ChatGPT",
         "cjpalhdlnbpafiamejdnhcphjbkeiagm":"uBlock Origin", "uBlock0@raymondhill.net":"uBlock Origin",
         "ddkjiahejlhfcafbddmgiahcphecmpfh":"uBlock Origin Lite", "gighmmpiobklfepjocnamgkkbiglidom":"AdBlock",
         "cfhdojbkjhnklbpkdaibdccddilifddb":"Adblock Plus", "nngceckbapebfimnlniiiahkandclblb":"Bitwarden",
         "aeblfdkhhhdcdjpifhhbdiojplfjncoa":"1Password", "ghbmnnjooekpmoecnnnilnnbdlolhkhi":"Google Docs Offline"]
    }
    func extensionLine(_ id: String?, _ version: Any?, _ on: Bool?) -> String {
        let name = extensionNames[id ?? ""]
        let first = name == "Claude" || name == "ChatGPT"
        return "  \(first ? "AI extension" : "Extension") \(name ?? reportField(id) ?? unavailable) \(versionText(version)), \(on.map { $0 ? "on" : "off" } ?? unavailable)"
    }
}

/// Only fields the native programs can supply. A damaged record has no free-text escape hatch.
private let unavailable = "not readable, because the source did not report it"
private func allowed(_ value: String?, _ list: String) -> String {
    guard let value, list.split(separator: " ").contains(Substring(value)) else { return unavailable }
    return value
}
private func digits(_ raw: String?, _ pattern: String) -> String? {
    guard let raw, raw.utf8.count <= 64, raw.range(of: "^(?:\(pattern))\\z", options: .regularExpression) != nil else { return nil }
    return raw
}
private func stampTime(_ raw: String?) -> String {
    guard let raw, let time = Double(raw), time > 1_600_000_000, time < 10_000_000_000 else { return unavailable }
    return Piece.time(time, day: true).said
}
private let quotes = [
    "usage_credits": "This request needs usage credits", "monthly_spend_limit": "You've hit your monthly spend limit",
    "third_party_usage": "Third-party apps use extra usage", "long_context_beta": "Long context is unavailable on this plan",
    "api": "API Error", "weekly": "You've hit your weekly limit", "session": "You've hit your session limit",
    "spent": "You're out of extra usage.", "opus": "Claude Opus is not available with the Claude Pro plan.",
    "disabled": "This organization has been disabled.", "effort": "Invalid effort level",
    "budget": "max_tokens must be greater than thinking.budget_tokens", "context": "Prompt is too long",
    "orphan": "orphaned tool_result in conversation history", "duplicate": "duplicate tool_use ID in conversation history",
    "parallel": "due to tool use concurrency issues", "history": "Failed to decrypt web search result content"]
private let codes = "invalid_request invalid_request_error authentication_failed authentication_error billing_error rate_limit rate_limit_error overloaded_error api_error unknown permission_error not_found_error server_error rateLimitExceeded usageLimitExceeded unauthorized sessionBudgetExceeded model_unavailable effort_unavailable input_too_large personal-team-blocked:spending-limit insufficient_quota rate_limit_exceeded invalid_api_key extra_usage_not_enabled extra_usage_unavailable extra_usage_exhausted model_not_found model_not_available modelNotFound organizationSpendLimitExceeded inferenceHookDenied organization_disabled badRequest contextWindowExceeded context_length_exceeded request_too_large unsupported_parameter client_version_too_old unsupported_client_version claude_code_version_too_old"

private func reportField(_ value: String?) -> String? {
    guard let value, !value.isEmpty, value.rangeOfCharacter(from: .controlCharacters.union(.newlines)) == nil else { return nil }
    return String(value.unicodeScalars.prefix(120))
}

private func detailLine(_ kind: String, _ f: [String:String], answer: String?) -> String {
    func field(_ key: String) -> String { reportField(f[key]?.removingPercentEncoding ?? f[key]) ?? unavailable }
    func value(_ key: String, _ list: String) -> String { allowed(f[key], list) }
    func number(_ key: String) -> String { digits(f[key], #"[0-9]{1,8}(?:\.[0-9]{1,4})?"#) ?? unavailable }
    var missing = [String]()
    func part(_ label: String, _ text: String, _ prefix: String? = nil, _ suffix: String = "") -> String {
        guard text != unavailable else { missing.append(label); return "" }
        return (prefix ?? ", \(label) ") + text + suffix
    }
    func finish(_ line: String) -> String { line + (missing.isEmpty ? "" : ", not reported: " + missing.joined(separator: ", ")) }
    let who = Piece.provider(f["who"]).said
    let account = field("account")
    let step = value("step", "setup chat jobs job hearing voice manager Workers backup")
    let effort = "none minimal low medium high xhigh max auto off"
    var models: String {
        var line = part("asked", field("model")) + part("effort", value("effort", effort)) + part("given", field("actual"))
        if f["thinking"] != nil || f["actual"] != nil { line += part("given effort", value("thinking", effort), ", effort ") }
        return line
    }
    let plan = Known.planKinds.first { "\($0.0)" == f["plan_kind"] }.map { "\($0.1)" } ?? field("plan_kind")
    let program = ["claude_plan":"Claude Code", "claude":"Claude Code", "codex":"Codex", "grok":"Grok Build"][f["who"] ?? ""] ?? who
    let version = field("program_version")
    var order: String { f["position"] == nil ? "" : part("position", number("position")) }
    var person: String { who + part("account", account, " (", ")") }
    var base: String {
        var line = person + (kind == "access" ? "" : order) + part("plan", plan == "unknown" ? unavailable : plan)
        line += ", program " + program + part("version", version == "unknown" ? unavailable : version, " ") + part("copy", field("source"))
        let dated = [("plan_kind","plan"), ("program_version","version"), ("source","copy")].compactMap { key, label in
            f[key + "_at"].map { ($0 == "earlier" ? "more than two days ago" : stampTime($0), label) }
        }
        for (time, fields) in Dictionary(grouping: dated, by: { $0.0 }).sorted(by: { $0.key < $1.key }) {
            line += ", " + fields.map { $0.1 }.joined(separator: "/") + " last seen " + time
        }
        return line
    }
    switch kind {
    case "program": return finish(base + models)
    case "choice":
        if f["position"] == nil { return finish("Observed during \(step), \(who)" + models) }
        return finish("\(step), \(who)" + models + part("chosen by", value("by", "hand app")) + order)
    case "window":
        let span = value("span", "primary secondary five_hour seven_day seven_day_opus seven_day_sonnet seven_day_cowork overage monthly")
        let status = "allowed allowed_warning rejected disabled exhausted"
        let extra = f["extra"] == "monthly" ? "monthly spending limit reached" : value("extra", status)
        let slot = f["position"] == nil ? "" : part("position", number("position"), " #")
        let minutes = f["minutes"] == nil ? "" : part("minutes", number("minutes"), " (", " min)")
        var line = who + part("account", account, " (", slot + ")") + part("window", span, ", ") + minutes
        line += part("status", value("status", status), " ") + part("used %", number("used")) + part("resets", stampTime(f["reset"]))
        return finish(line + part("extra usage", extra) + part("extra reset", stampTime(f["extrareset"])))
    case "check":
        let reason = Known.refusalReasons.first { "\($0.0)" == f["outcome"] }.map { "\($0.1)" }
        let result = reason ?? value("outcome", "answered chat jobs disabled approval connection vpn filter company certificate browser desktop screen accessibility start off permission_denied runtime_dependency_missing runtime_not_answering "
            + "provider_rate_limited provider_quota_exhausted provider_payment_required provider_auth_missing provider_unauthorized provider_connected_account_reconnect_required provider_forbidden provider_request_rejected")
        let source = result == "permission_denied" ? ", blocker unknown" :
            result == "chat" && f["who"] == "claude-code" ? ", destination unknown, because the program did not report it" : ""
        var line = "Setup tested " + person + part("step", step, " ") + order + part("model", field("model"), ", ")
        line += part("duration", number("ms"), " in ", " ms") + part("result", result, ": ")
        return finish(line + source)
    case "access":
        let own = value("owner", "personal company")
        let line = base + part("owner", own, ", ") + part("signed in", value("on", "yes no")) + part("enabled", value("use", "yes no"))
        return finish(line + part("method", field("method")) + part("position", number("position")))
    case "port":
        let program = f["product"] == "Viventium" ? "Viventium AI" : value("product", "Docker Ollama LMStudio node Python python3 livekit-server")
        return "Port \(number("port")) taken by \(program)"
    case "clock":
        let seconds = digits(f["seconds"], "-?[0-9]{1,8}")
        return "Clock compared with \(Piece.word(f["at"], Known.servers).said): " + (seconds == "0" ? "within a minute" : "difference in seconds \(seconds ?? unavailable)")
    case "power": return "Mac \(value("event", "sleep wake"))"
    case "reach":
        let host = Known.servers.first { "\($0.0)" == f["at"] }.map { "\($0.0)" } ?? unavailable
        if f["phase"] == "route" {
            return "\(host), VPN route " + Piece.word(f["outcome"], [("reject", "rejected"), ("blackhole", "discarded traffic")]).said
        }
        let phase = f["phase"] == "recheck" ? "TLS recheck, " : f["phase"] == "original" ? "original request, " : ""
        let issuer = value("issuer", "Bitdefender ESET Zscaler Netskope Google Amazon DigiCert Cloudflare GlobalSign LetsEncrypt")
        var line = phase + host + part("outcome", value("outcome", "reached connection dns_failed timed_out cut unreachable certificate_failed certificate company filter vpn proxy_failed secure_line http other"), ", ")
        line += part("duration", number("ms"), ", ", " ms") + ", certificate issuer " + (issuer == unavailable ? "not readable" : issuer)
        line += Piece.label(", error ", f["error"]).said + (f["phase"] == "original" && f["outcome"] != "reached" ? Piece.blockingFilter(f["blocker"]).said : "")
        return finish(line)
    default:
        let quote = quotes[f["quote"] ?? ""]
        let reason = quote ?? Piece.word(f["refusal_reason"], Known.refusalReasons).said
        let http = digits(f["http"], #"[1-5][0-9]{2}"#) ?? "not readable, because no number was supplied"
        let app = digits(f["app"], #"[1-5][0-9]{2}"#) ?? "none recorded"
        let sentence = f["words"]?.removingPercentEncoding.map { "\"\($0)\"" } ?? "see Accounts in Settings"
        let words = f["quote"] == "unlisted" ? ", unlisted reason, \(sentence)" : ""
        let request = digits(f["request"], "req_[a-zA-Z0-9]{16,48}") ?? unavailable
        var line = part("step", step, "", ", ") + base
        if f["extra"] != nil { line += part("extra usage", value("extra", "on off exhausted rejected monthly unknown")) }
        line += models + ", did not answer" + (["-", "unknown"].contains(reason) ? "" : ": \(reason)")
        line += ", provider HTTP \(http), app status \(app)" + part("kind", value("kind", codes)) + part("code", value("code", codes))
        line += words + part("request", request) + part("input tokens", number("tokens")) + part("duration", number("ms"), ", ", " ms")
        let outcome = answer.map { step == "jobs" ? $0 : $0 == "none recorded"
            ? "no answer recorded, final answer none recorded" : "continued to an answer, final answer \($0)" }
        line += part("final answer", outcome ?? unavailable, ", then ")
        return finish(line + Piece.blockingFilter(f["blocker"]).said)
    }
}

/// The report's words, whole.
func reportText(_ from: ReportFrom) -> String {
    var top = [String](), happened = [(at: Double, said: String)]()
    func add(_ pieces: Piece...) { top.append(pieces.map(\.said).joined()) }
    func at(_ t: Double, _ pieces: Piece...) { happened.append((t, pieces.map(\.said).joined())) }
    func read(_ path: String) -> String? {
        guard let file = FileHandle(forReadingAtPath: path) else { return nil }
        defer { try? file.close() }
        return (try? file.read(upToCount: 65_536)).map { String(decoding: $0, as: UTF8.self) }
    }
    func first(_ path: String) -> String? { read(path)?.split(whereSeparator: \.isNewline).first.map(String.init) }
    /// The end of a log, however long it is.
    func tail(_ name: String, _ most: UInt64 = 1_000_000) -> [String] {
        guard let file = FileHandle(forReadingAtPath: "\(from.logs)/\(name)") else { return [] }
        defer { try? file.close() }
        let size = (try? file.seekToEnd()) ?? 0
        try? file.seek(toOffset: size > most ? size - most : 0)
        let lines = String(decoding: (try? file.readToEnd()) ?? Data(), as: UTF8.self).components(separatedBy: .newlines)
        return size > most ? Array(lines.dropFirst()) : lines
    }
    func rows(_ name: String) -> [[String: Any]] {
        tail(name).compactMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any] }
    }
    /// A number only where the log has a number: digits in quotes are a word.
    func number(_ row: [String: Any], _ key: String) -> Double? {
        guard let n = row[key] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
        return n.doubleValue
    }
    func yes(_ row: [String: Any], _ key: String) -> Bool? {
        guard let n = row[key] as? NSNumber, CFGetTypeID(n) == CFBooleanGetTypeID() else { return nil }
        return n.boolValue
    }

    let offset = TimeZone.autoupdatingCurrent.secondsFromGMT(for: from.now) / 60
    add(.text("VIVENTIUM AI REPORT, "), .time(from.now.timeIntervalSince1970, day: true),
        .text(" UTC"), .label("", String(format: "%@%02d:%02d", offset < 0 ? "-" : "+", abs(offset) / 60, abs(offset) % 60)))
    add(.text("What Viventium AI noted about itself: what failed, how long things took, and when you talked in the last two days."))
    add(.text("It lists exact model names, programs, browser extensions and how this Mac is set up. It excludes your chat messages, files and keys."))
    add(.text("It was not sent anywhere. Send it to whoever helps you, if you like."))
    add()
    add(.text("THIS MAC"))
    // The Mac and the logs are independent. Join them before measuring the space left in the file.
    let macAt = top.count
    let mac = looked(from.mac.looks(from.root), within: from.mac.most)
    add()

    add(.text("VIVENTIUM AI"))
    let stamp = first("\(from.root)/.vx-release")
    add(.text("App "), .shaped(from.version, .version), .text(" ("), .shaped(from.build, .version), .text("), in use "), .shaped(first("\(from.root)/.vx-version"), .version),
        .text(" "), .shaped(stamp.map { String($0.prefix(8)) }, .stamp), .text(", version before "), .shaped(first("\(from.root)-previous/.vx-version"), .version))
    var python = [String: String]()
    for line in (read("\(from.root)/.venv/pyvenv.cfg") ?? "").split(whereSeparator: \.isNewline) {
        let pair = line.split(separator: "=", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
        if pair.count == 2 { python[pair[0]] = pair[1] }
    }
    let made = python["home"] ?? ""
    let kind = made.isEmpty ? "" : made.contains("/.viventium") || made.contains("/uv/python/") ? "own" : made.hasPrefix("/Library/Frameworks/Python.framework") ? "org"
        : made.hasPrefix("/opt/homebrew") || made.hasPrefix("/usr/local") ? "brew" : "else"
    add(.text("Its Python: "), .word(kind, [("own", "its own"), ("org", "from python.org"), ("brew", "from Homebrew"), ("else", "another one")]),
        .text(" "), .shaped(python["version_info"] ?? python["version"], .version))
    let stop = (first("\(from.logs)/blocked") ?? "").split(separator: " ").map(String.init)
    if !stop.isEmpty {
        add(.text("The last start stopped because of: "), .word(stop.first, Known.stops), .text(" "), stop.count > 1 && Double(stop[1]) != nil ? .number(Double(stop[1])) : .text(""))
    }
    let mind = (first("\(from.logs)/mind-answer") ?? "").split(separator: " ").map(String.init)
    add(.text("The AI at startup: "), mind.isEmpty ? .text("not readable, because there is no startup result") : .word(mind.first, Known.outcomes), .appStatus(mind.count > 1 ? Double(mind[1]) : nil))
    if let reason = first("\(from.logs)/workers-problem") {
        add(.text("Jobs: "), .word(reason, [("offline", "no internet"), ("stalled", "download stopped"), ("timeout", "download not moving"), ("refused", "server refused"),
            ("certificate", "certificate"), ("disk", "disk"), ("start", "program could not start")]))
    } else if first("\(from.logs)/workers-down") != nil {
        add(.text("Jobs: program could not start"))
    }
    // (each part's own record, logs/launched/PID: its name on the first line)
    var running = Set<String>()
    for name in ((try? FileManager.default.contentsOfDirectory(atPath: "\(from.logs)/launched")) ?? []).sorted() {
        guard let pid = Int32(name), pid > 1, kill(pid, 0) == 0 else { continue }
        var used = rusage_info_v2()
        guard withUnsafeMutablePointer(to: &used, { $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V2, $0) } }) == 0 else { continue }
        var base = mach_timebase_info_data_t()
        mach_timebase_info(&base)
        let seconds = Double(used.ri_user_time + used.ri_system_time) * Double(base.numer) / Double(base.denom) / 1e9
        let part = Piece.word(first("\(from.logs)/launched/\(name)"), Known.parts)
        running.insert(part.said)
        add(.text("Runs: "), part, .text(", memory "), .number(Double(used.ri_phys_footprint) / 1_048_576),
            .text(" MB, processor time "), .number(seconds, 1), .text(" s"))
    }
    add()

    for part in ["page", "calls", "conversation", "Workers"] where !running.contains(part) {
        top.append("\(part): no running part recorded")
    }
    let permissions = reportObject("\(from.state)/core/acquaint/permissions.json") ?? [:]
    let folders = permissions["folders"] as? [String:Any] ?? [:]
    for item in ["calendar", "Desktop", "Downloads", "Documents"] {
        let source = item == "calendar" ? permissions : folders
        let value = source[item] as? String ?? yes(source, item).map { $0 ? "granted" : "denied" }
        let label = item == "Desktop" ? "Files on the Mac screen" : item
        top.append("\(label): \(value == "not now" ? "not now" : allowed(value, "granted denied restricted"))")
    }
    let missing = "not readable, because the record is absent, too large or damaged"
    add(.text("SETTINGS"))
    if let settings = reportObject("\(from.state)/settings.json") {
        func origin(_ key: String) -> String {
            if settings[key] == nil { return "default" }
            if ["palette", "gif_replies", "telegram_voice", "presence"].contains(key) { return "saved by hand" }
            return "saved, who changed it is not readable, because no origin was recorded"
        }
        for (key, options, fallback) in [("palette","ginger sand mono","sand"), ("presence","soulface dots","soulface"), ("call_mode","talk listen wing","talk"), ("appearance","light dark system","")] {
            let value = settings[key] == nil ? fallback : settings[key] as? String
            let shown = allowed(value, options)
            top.append(shown == unavailable ? "\(key): not reported" : "\(key) \(shown), \(origin(key))")
        }
        for key in ["acquaint","days_ahead","telegram_voice","gif_replies"] {
            let fallback = ["telegram_voice":true, "gif_replies":false][key]
            let value = settings[key] == nil ? fallback : yes(settings, key)
            top.append(value.map { "\(key) \($0 ? "on" : "off"), \(origin(key))" } ?? "\(key): not reported")
        }
    } else { top.append(missing) }
    add(.text("JOBS AND QUEUES"))
    let talked = from.now.timeIntervalSince1970 - 172_800
    let jobs = reportObject("\(from.state)/core/jobs.json", limit: 8_388_608)
    if let jobs {
        top.append("jobs: \(jobs.count)")
        let latest = jobs.values.compactMap { $0 as? [String:Any] }.sorted { (number($0,"t") ?? 0) > (number($1,"t") ?? 0) }
        for job in latest.prefix(100) {
            let state = allowed(job["state"] as? String, "pending received accepted queued started active running blocked failed waiting completed stopped cancelled done interrupted paused starting submitted admitted stopping needs_input accounts_out room_out backup_on_hold stop_unconfirmed joined")
            let start = number(job, "admitted_at") ?? number(job, "t")
            let done = state == "completed" || state == "done"
            let terminal = done || ["failed", "cancelled", "stopped", "interrupted"].contains(state)
            let end = state == "stopped" ? number(job, "finished") ?? number(job, "stop_requested_at")
                : terminal ? number(job, "result_at") ?? number(job, "finished") : nil
            var line = "jobs: \(state == unavailable ? "not reported" : state)"
            var missing = [String]()
            if let start, start >= talked {
                if !terminal { line += ", age \(Piece.number(from.now.timeIntervalSince1970 - start).said) s since start" }
                line += ", started \(Piece.time(start).said)"
            } else if start == nil { missing.append("start") }
            else { line += ", started more than two days ago" }
            if let end { line += end >= talked ? ", ended \(Piece.time(end).said)" : ", ended more than two days ago" }
            else if terminal { missing.append("end") }
            if done {
                let route = ["fallback", "route", "harness"].compactMap { job[$0] as? String }.first { !$0.isEmpty }
                let name = job["place"] as? String == "local" ? "local" : route?.split(separator: ",").last?.prefix { $0 != "@" }.description
                if let who = Known.providers.first(where: { "\($0.0)" == name }) { line += ", finished by \(who.1)" }
                else { missing.append("finishing AI") }
            }
            line += Piece.label(", ", job["failure_class"]).said
            top.append(line + (missing.isEmpty ? "" : ", not reported: " + missing.joined(separator: ", ")))
        }
    } else { top.append("jobs: " + missing) }
    if let queue = reportData("\(from.state)/core/awaiting.json") as? [[String:Any]] {
        top.append("awaiting: \(queue.count)")
        for item in queue.prefix(100) {
            let id = (item["key"] as? String)?.split(separator: " ").first.map(String.init) ?? ""
            let job = jobs?[id] as? [String:Any] ?? [:]
            let told = number(item, "told")
            let when = told ?? number(job, "t")
            let state = ["Needs you", "Reminder", "Done", "Could not finish"].first { $0 == (item["title"] as? String ?? "") }
            let age = when.map { Piece.number(from.now.timeIntervalSince1970 - $0).said } ?? unavailable
            let since = told == nil ? "since job creation" : "since notification"
            top.append("awaiting: \(state ?? "not reported")" + (age == unavailable ? "" : ", age \(age) s \(since)"))
        }
    } else { top.append("awaiting: " + missing) }
    add(.text("ACCOUNTS, AS LAST FOUND"))
    let heading = top.count
    let accounts = reportObject("\(from.state)/core/accounts.json") ?? [:]
    func accountParts(_ route: String) -> [String] {
        route.prefix { $0 != "@" }.split(separator: ":", maxSplits: 1).map(String.init)
    }
    for (route, found) in accounts.sorted(by: { $0.key < $1.key }) {
        guard let found = found as? [String: Any] else { continue }
        let halves = accountParts(route)
        guard halves.count == 2, Known.kinds.contains(where: { "\($0.0)" == halves[0] }) else { continue }
        let who = halves[0] == "account" ? found["of"] as? String : halves[1]
        let seen = (number(found, "seen") ?? number(found, "answered")).flatMap { $0 >= talked ? $0 : nil }
        add(.word(who, Known.providers), .text(", "), .word(halves[0], Known.kinds), .text(": "), .word(found["state"] as? String ?? "up", Known.states),
            .text(", seen "), seen.map { .time($0) } ?? .text("-"))
    }
    for (route, seen) in (accounts["sign_in_answers"] as? [String: Any] ?? [:]).sorted(by: { $0.key < $1.key }) {
        let halves = accountParts(route)
        guard halves.count == 2, let seen = seen as? Double, seen >= talked else { continue }
        add(.word(halves[0] == "account" ? "" : halves[1], Known.providers), .text(", "), .word(halves[0], Known.kinds), .text(": answered a sign-in or request check at "), .time(seen))
    }
    if top.count == heading { add(.text("none noted")) }
    add()

    let cutoff = from.now.timeIntervalSince1970 - 14 * 86_400
    let turns = rows("turns.jsonl")
    var answers = [String:String]()
    for row in turns where (number(row, "t") ?? 0) >= talked && row["kind"] as? String == "mind_attempt" {
        guard let id = row["request_id"] as? String, id.count == 32 else { continue }
        answers[String(id.prefix(12))] = (row["answered_by"] as? [String:Any]).map {
            Piece.provider($0["provider"] as? String).said + Piece.label(" ", $0["model"]).said
        } ?? "none recorded"
    }
    var reached = Set<String>()
    var linked = Set<String>()
    var older = Set<String>()
    var refusals = [(Double, [String:String])]()
    var results = [String:[(at:Double, what:String)]]()
    var failures = [[String:String]:(first:Double, last:Double, count:Int, fields:[String:String], answer:String?)]()
    var current = [String:(Double,String)]()
    var totals = [String:Int]()
    var slots = [String:(String,Int,Int?,String?)]()
    var owners = [String:String]()
    var details = [String:[String:(value:String, at:Double)]]()
    // What was noted as it happened (logs/facts.log).
    var starts = [String:Int]()
    var began: Double?, last = 0.0, first: Double?, stages = Set<String>()
    for line in tail("facts.log.1") + tail("facts.log") {
        let words = line.split(separator: " ")
        guard words.count > 1, let clock = Double(words[0]), clock >= cutoff, clock < 9_999_999_999 else { continue }
        let t = words[1] == "open" ? clock : max(clock, clock - last > -2 ? last : clock)  // (vx notes whole seconds, the app tenths: in the order they were written)
        if words[1] != "open" { last = t }  // (written once its window stood, and dated at the app's first line)
        first = min(first ?? clock, clock)
        var has = [String: String]()
        for word in words.dropFirst(2) {
            if let split = word.firstIndex(of: "=") {
                has[String(word[..<split])] = String(word[word.index(after: split)...])
            }
        }
        // Replay observations in order. A later sign-in or a different position cannot explain an earlier job.
        if let provider = has["who"], let position = has["position"] {
            let slot = (provider == "claude_plan" ? "claude" : provider) + "/" + position
            if words[1] == "vacated" { details[slot] = nil }
            if ["program", "access", "refusal"].contains(words[1]), let account = has["account"] {
                if details[slot]?["account"]?.value != account { details[slot] = ["account": (account, clock)] }
                for key in ["plan_kind", "program_version", "source"] {
                    if let value = has[key], value != "unknown", !value.isEmpty {
                        details[slot]?[key] = (value, clock)
                    } else if words[1] == "refusal", has["step"] == "jobs",
                              let saved = details[slot]?[key], saved.at <= clock {
                        has[key] = saved.value
                        has[key + "_at"] = saved.at < talked ? "earlier" : String(saved.at)
                    }
                }
            }
        }
        func n(_ key: String, _ digits: Int = 0) -> Piece { .number(has[key].flatMap(Double.init), digits) }
        func number() -> Piece { has["n"] == nil ? .text("") : .all(.text(" ("), n("n"), .text(")")) }
        func on(_ key: String) -> Piece { .yes(["yes": true, "no": false][has[key] ?? ""]) }
        let since = began.map { max(t - $0, 0) }
        let way: Piece = has["proxy"] == "yes" ? .text(", through this Mac's proxy") : .text(has["proxy"] == "no" ? ", without a proxy" : "")
        switch words[1] {
        case "open":
            at(t, .text("THE APP OPENED, by "), .word(has["who"], Known.openers), .text(", from "), .word(has["from"], Known.places),
               .text(": macOS and what it asked took "), n("launch", 1), .text(" s from this opening to the app's first line"),
               has["copy"] == nil ? .text("") : .all(.text(", "), n("copy", 1), .text(" s with laying itself into Applications")),
               has["window"] == nil ? .text("") : has["window"] == "none" ? .text(", no window in the first minute")
                   : .all(.text(", its first window stood "), n("window", 1), .text(" s after that")))
        case "start":
            began = t
            at(t, .text("START, asked by "), .word(has["who"], Known.askers))
        case "down": at(t, .text("Turned off, asked by "), .word(has["who"], Known.askers))
        case "stage":
            let part = has["part"] ?? "", halves = part.split(separator: ":", maxSplits: 1).map(String.init)
            stages.insert(part)
            if halves.count == 2, ["started", "download"].contains(halves[0]) {
                let name = String(halves[1].drop { $0 == "_" })
                if halves[0] == "started" { starts[Piece.word(name, Known.parts).said, default: 0] += 1 }
                at(t, .text("  +"), .number(since), .text(" s: "), .text(halves[0] == "started" ? "started " : "gets "),
                   .word(name, halves[0] == "started" ? Known.parts : Known.downloads))
            } else { at(t, .text("  +"), .number(since), .text(" s: "), .word(part, Known.steps)) }
        case "stop":
            at(t, .text("  STOPPED: "), .word(has["why"], Known.stops),
               has["how"] != nil ? .text("") : has["why"] == "download" && has["n"] != nil ? .all(.text(", it asked for a pause of "), n("n"), .text(" s")) : number(),
               has["at"] == nil ? .text("") : .all(.text(", at "), .word(has["at"], Known.servers)),
               has["how"] == nil ? .text("") : .all(.text(": "), .word(has["how"], Known.outcomes), .appStatus(has["n"].flatMap(Double.init))))
        case "end": at(t, .text("  the start ended after "), n("s"), .text(" s, code "), n("code"))
        case "mac":
            at(t, .text("  this Mac then: load "), n("load", 1), .text(", memory "), .word(has["memory"], Known.pressures), .text(", heat "), .word(has["heat"], Known.heats),
               .text(", low power "), on("saving"), .text(", battery "), on("battery"), .text(", free GB "), n("free"), .text(", network "), on("net"),
               .text(", VPN "), on("vpn"), .text(", proxy "), on("proxy"), .text(", automatic proxy "), on("automatic"),
               .text(", filters "), n("filters"), .label(" ", has["filterNames"]?.removingPercentEncoding),
               .text(", guards "), n("guards"), .label(" ", has["guardNames"]?.removingPercentEncoding))
        case "heat": at(t, .text("This Mac's heat: "), .word(has["is"], Known.heats))
        case "download":
            at(t, .text("  DOWNLOAD of "), .word(has["part"], Known.downloads), .text(" failed: "), .word(has["why"], Known.causes),
               number(), .text(", at "), .word(has["at"], Known.servers), way)
        case "way":
            at(t, .text(has["why"] == "http" ? "  REQUEST REFUSED at " : "  NO CONNECTION to "),
               .word(has["at"], Known.servers), way, .text(": "), .word(has["why"], Known.causes), number(), .label(", error ", has["error"]), .blockingFilter(has["blocker"]))
        case "signin":
            at(t, .text("SIGN-IN to "), .word(has["who"], Known.providers), .text(has["by"] == "settings" ? " in Settings: " : ": "), .word(has["how"], Known.signIns),
               has["step"] == nil ? .text("") : .all(.text(", "), .word(has["step"], Known.signSteps)), number(), has["s"] == nil ? .text("") : .all(.text(", after "), n("s", 1), .text(" s")))
        case "vacated":
            guard let who = has["who"], let position = has["position"].flatMap(Int.init) else { continue }
            let scope = "plan/" + who
            for (key, slot) in slots where slot.0 == scope && slot.1 == position {
                current.removeValue(forKey: key)
            }
        case "job_blocked":
            if clock < talked { continue }
            if let name = digits(has["plugin"], #"[A-Za-z0-9][A-Za-z0-9._-]*"#) {
                let action: StaticString = has["reason"] == "plugin_version" ? "Updated plugin " : "Job continued without plugin "
                at(t, .text(action), .label("", name), .label(", reason ", digits(has["reason"], #"plugin_(version|files)"#)))
                continue
            }
            let code = #"[a-z][a-z0-9_]{0,63}"#
            at(t, .text("Job failed"), .label(", class ", digits(has["failure_class"], code)),
               .label(", reason ", digits(has["reason"], code)))
        case "job":
            guard let end = has["end"].flatMap(Double.init), end >= talked, end < 10_000_000_000,
                  let state = has["state"], ["completed", "failed", "stopped", "cancelled", "interrupted"].contains(state) else { continue }
            let who = Known.providers.first { state == "completed" && "\($0.0)" == has["who"] }
            let what = who.map { "\($0.1) answered" } ?? "the job \(state)"
            for (field, key) in has where field.hasPrefix("job") { results[key, default: []].append((end, what)) }
        case "refusal":
            refusals.append((clock, has))
        case "check", "program", "choice", "window", "access", "port", "power", "reach", "clock":
            let type = String(words[1])
            if type == "reach", let host = has["at"] { reached.insert(host) }
            let text = detailLine(type, has, answer: nil)
            if ["check","port","power","reach"].contains(type) {
                happened.append((t, text))
            } else {
                let position = has["position"].flatMap(Int.init)
                let role = has["step"] ?? ""
                let who = has["who"] ?? ""
                let scope = type == "choice" ? "role/" + role : "plan/" + (who == "claude_plan" ? "claude" : who)
                if let total = has["total"].flatMap(Int.init), total >= 0 { totals[scope] = total }
                if type == "choice" && position == 0 { continue }
                var key = [type, who, role, has["span"], has["position"], has["method"], has["minutes"], has["at"]].compactMap { $0 }.joined(separator: "/")
                if let position {
                    let slot = "\(scope)/\(position)"
                    if type == "choice" || type == "access" { key = slot }
                    if type == "access", let count = has["windows"].flatMap(Int.init) { totals[slot] = count }
                    let index = type == "window" ? has["index"].flatMap(Int.init) : nil
                    if let index { key = "\(slot)/\(index)" }
                    if type == "access" { owners[slot] = has["account"] }
                    slots[key] = (scope, position, index, has["account"])
                }
                current[key] = (has["observed"].flatMap(Double.init).flatMap { $0 >= cutoff && $0 < 10_000_000_000 ? $0 : nil } ?? t, text)
            }
        case "account":
            let state = Piece.all(.text("Account "), .word(has["who"], Known.providers), .text(" ("), .word(has["as"], Known.kinds), .text("): "), .word(has["is"], Known.states))
            if clock >= talked { at(t, state) }
            else if has["is"] != "up" { older.insert(state.said) }
        case "look": at(t, .text("Looked for an update: "), .word(has["how"], Known.looks), number())
        case "take":
            if clock < talked { continue }
            at(t, .word(has["media"], [("voice", "voice"), ("video", "video")]), .text(" note, first sound "), n("first"),
               .text(" ms, "), n("length"), .text(" ms, "),
               .word(has["end"], [("sent", "sent"), ("kept", "kept"), ("discarded", "discarded")]), .text(" ("),
               .word(has["why"], [("release", "release"), ("send", "Send"), ("cancel", "cancel"), ("interrupted", "interrupted"),
                                  ("limit", "length limit"), ("noInput", "no input"), ("short", "too short"), ("waiting", "awaiting receipt"),
                                  ("failed", "capture failed"), ("retry", "retrying")]), .text(")"))
        case "voice":
            if t < talked { continue }
            at(t, .text("  spoken answer of "), n("s", 1), .text(" s: sound late "), n("lost"), .text(" ms in all, the page stood still "), n("still"),
               .text(" ms at most, load "), n("load", 1))
        default: continue
        }
    }
    for (part, count) in starts.sorted(by: { $0.key < $1.key }) where count > 1 {
        top.append("\(part) started \(count) times in this record")
    }
    // Drop slots removed from the latest list even when all changes share a timestamp.
    for (key, (scope, position, index, account)) in slots {
        let slot = "\(scope)/\(position)"
        if position > (totals[scope] ?? Int.max) || (index ?? 0) > (totals[slot] ?? Int.max)
            || (owners[slot] != nil && owners[slot] != account) {
            current.removeValue(forKey: key)
        }
    }
    add(.text("ACCOUNT DETAILS AND LIMITS, LAST OBSERVED"))
    if !current.keys.contains(where: { $0.hasPrefix("clock/") }) {
        add(.text("Clock accuracy not readable, because no recent server time is available."))
    }
    if current.isEmpty { add(.text("Not readable, because no account check was recorded.")) }
    for (t, text) in current.values.sorted(by: { $0.0 > $1.0 }).prefix(100) {
        top.append((t < talked ? "Earlier" : Piece.time(t).said) + "  " + text)
    }
    for (t, has) in refusals {
        var cause = has.filter { !["link", "job", "request", "tokens", "ms"].contains($0.key) && !$0.key.hasSuffix("_at") }
        if t < talked && has["step"] != "setup" { older.insert(detailLine("refusal", cause, answer: nil)); continue }
        if let link = has["link"], let who = has["who"] { linked.insert(link + "/" + who) }
        // The first result after this refusal belongs to it. A later change can have a different outcome.
        let result = has["job"].flatMap { results[$0]?.first { $0.at >= t } }
        cause["answer"] = result?.what ?? answers[has["link"] ?? ""]
        let old = failures[cause]
        let answer = result.map { "\($0.what) at \(Piece.time($0.at).said.suffix(8))" } ?? cause["answer"]
        failures[cause] = (old?.first ?? t, t, (old?.count ?? 0) + 1, has, answer)
    }
    if !failures.isEmpty {
        add(.text("Only provider HTTP below is a confirmed server number. Startup and conversation entries use app status codes."))
        add(.text("REFUSALS, MOST RECENT FIRST"))
        for fault in failures.values.sorted(by: { $0.last > $1.last }).prefix(60) {
            top.append("\(fault.count) \(fault.count == 1 ? "time" : "times"), first \(Piece.time(fault.first).said), last \(Piece.time(fault.last).said)  \(detailLine("refusal", fault.fields, answer: fault.answer))")
        }
    }
    if !older.isEmpty {
        add(.text("Earlier faults within 14 days, activity times withheld"))
        top.append(contentsOf: older.sorted().prefix(60))
    }
    let unseen = Known.servers.map { "\($0.0)" }.filter { !reached.contains($0) }
    if !unseen.isEmpty {
        top.append("Server timings not readable, because no timed request was recorded for " + unseen.joined(separator: ", "))
    }
    // The very first start's steps: what facts.log has not. The conversation notes its own there alone (call/agent.py FIRST_START), the first
    // hello among them, and a Mac from before facts.log has them all there.
    for line in tail("first-start.log.1") + tail("first-start.log") {
        let words = line.split(separator: " ", maxSplits: 2).map(String.init)
        guard words.count == 3, let t = Double(words[0]), t >= cutoff, t < 9_999_999_999 else { continue }
        let part = String(words[2].map { $0.isASCII && ($0.isLetter || $0.isNumber || ":-".contains($0)) ? $0 : "_" })
        if let first, t >= first - 2, stages.contains(part) { continue }
        if t < talked, part.hasPrefix("her_hello") { continue }
        let halves = part.split(separator: ":", maxSplits: 1).map(String.init)
        if halves.count == 2, halves[0] == "started" { at(t, .text("  first start, started "), .word(String(words[2].dropFirst(9)), Known.parts)) }
        else if halves.count == 2, halves[0] == "download" { at(t, .text("  first start, gets "), .word(String(halves[1].drop { $0 == "_" }), Known.downloads)) }
        else { at(t, .text("  first start: "), .word(part, Known.steps)) }
    }
    let zoned = ISO8601DateFormatter()
    for line in tail("app.log.1", 200_000) + tail("app.log", 200_000) {
        let halves = line.split(separator: " ", maxSplits: 1).map(String.init)
        guard halves.count == 2, let t = zoned.date(from: halves[0])?.timeIntervalSince1970, t >= cutoff else { continue }
        let has = Dictionary(halves[1].split(separator: " ").map { $0.split(separator: "=", maxSplits: 1).map(String.init) }.filter { $0.count == 2 }
            .map { ($0[0], $0[1]) }, uniquingKeysWith: { first, _ in first })
        if halves[1].hasPrefix("setup starts by=") {
            func how(_ id: String) -> Piece {
                let words = (has[id] ?? "").split(separator: ",").map { Piece.word(String($0), Known.connections) }
                return .all(words.first ?? .text("-"), words.count > 1 ? .all(.text(" and "), words[1]) : .text(""))
            }
            at(t, .text("Setup starts it. Claude: "), how("anthropic"), .text("; ChatGPT: "), how("openai"), .text("; Grok: "), how("xai"),
               has["codex"] == nil ? .text("") : .all(.text("; Codex: "), how("codex")))
            continue
        }
        if halves[1].hasPrefix("setup asks for one more start why=") {
            at(t, .text("Setup starts it once more: "), .word(has["why"], Known.again))
            continue
        }
        if halves[1].hasPrefix("setup: her chat ") {
            let words = halves[1].dropFirst("setup: her chat ".count).split(separator: " ").map(String.init)
            if words.starts(with: ["goes", "on", "with"]) { at(t, .text("Setup: the chat goes on with "), .word(words.last, Known.providers)) }
            else if words.first == "could" { at(t, .text("Setup: where the chat goes on could not be asked")) }
            continue
        }
        guard let known = Known.notes.first(where: { halves[1].hasPrefix("\($0.0)") }) else { continue }
        if t < talked, ["her voice here", "window: the microphone"].contains(where: { "\(known.0)".hasPrefix($0) }) { continue }
        at(t, .text("App: "), .text(known.1))
    }
    for row in rows("updates.jsonl.1") + rows("updates.jsonl") {
        guard let t = number(row, "at") ?? number(row, "started"), t >= cutoff, t < 9_999_999_999 else { continue }
        at(t, .text("UPDATE from "), .shaped(row["from"] as? String, .version), .text(" to "), .shaped(row["to"] as? String, .version), .text(": "),
           .word(row["result"] as? String, Known.updates))
    }
    // How long each answer took (logs/turns.jsonl): its numbers, never its words.
    var asked = [String: Double]()
    var still = [Double]()
    for row in turns {
        guard let t = number(row, "t"), t > talked, t < 9_999_999_999 else { continue }
        func n(_ key: String, _ digits: Int = 1) -> Piece { .number(number(row, key), digits) }
        let room = row["room"] as? String ?? ""
        switch row["kind"] as? String {
        case "turn":
            let how = row["metrics"] as? [String: Any] ?? [:]
            guard row["role"] as? String == "assistant" else {
                guard row["role"] as? String == "user" else { continue }
                asked[room] = t
                at(t, .text("They wrote or spoke ("), .word(row["channel"] as? String, Known.channels), .text(")"))
                continue
            }
            let speaks = number(how, "started_speaking_at"), ends = number(how, "stopped_speaking_at")
            let wait = asked.removeValue(forKey: room).map { max((speaks ?? t) - $0, 0) }
            at(t, .text("ANSWER ("), .word(row["channel"] as? String, Known.channels), .text(")"),
               wait.map { .all(.text(" after "), .number($0, 1), .text(" s")) } ?? .text(""),
               .text(", first word of the AI "), .number(number(how, "llm_node_ttft"), 1), .text(" s, first sound "), .number(number(how, "tts_node_ttfb"), 1),
               .text(" s, whole wait "), .number(number(how, "e2e_latency"), 1), .text(" s, spoken for "),
               .number(speaks.flatMap { s in ends.map { max($0 - s, 0) } }, 1), .text(" s, stopped by them: "), .yes(yes(row, "interrupted")))
        case "llm":
            at(t, .text("  the AI: first word "), n("ttft"), .text(" s, whole "), n("duration"), .text(" s, tokens in "), n("prompt", 0), .text(", out "), n("completion", 0))
        case "mind_attempt":
            if let id = row["request_id"] as? String, id.count == 32,
               let answer = answers[String(id.prefix(12))], answer != "none recorded" {
                happened.append((t, "  final answer " + answer))
            }
            // (in the order they are asked in, brain/queen.py slots; one that nobody asked is no fault, and is not here)
            for (key, what) in [("primary", "chosen AI"), ("sibling", "second AI"), ("sibling2", "third AI"), ("fresh", "chosen AI once more"),
                                ("backup", "backup AI")] as [(String, StaticString)] {
                guard let one = row[key] as? [String: Any], let outcome = one["outcome"] as? String, outcome != "not_attempted" else { continue }
                // This attempt is already counted with the provider's answer. Its local status is not a second HTTP error.
                if outcome == "provider_error", let id = row["request_id"] as? String, let who = one["provider"] as? String,
                   linked.contains(String(id.prefix(12)) + "/" + who) { continue }
                let seconds = { (words: StaticString, key: String) -> Piece in number(one, key).map { .all(.text(words), .number($0, 1), .text(" s")) } ?? .text("") }
                let error = one["error"] as? [String: Any] ?? [:]
                at(t, .text("  "), .text(what), .text(" "), .provider(one["provider"] as? String), .text(": "), .word(outcome, Known.outcomes),
                   .appStatus(number(error, "status")), seconds(", first word ", "first_token_seconds"), seconds(", ended after ", "elapsed_seconds"),
                   .label(", model ", one["model"]), .label(", error ", error["class"]))
            }
        case "stood_still":
            if let s = number(row, "s"), s.isFinite, s >= 0 { still.append(s) }
            at(t, .text("  the conversation stood still "), n("s", 2), .text(" s, of it at work "), n("cpu", 2), .text(" s, this Mac gave it no processor: "), .yes(yes(row, "taken")))
        case "spoken_by": at(t, .text("  the voice: "), .word(row["provider"] as? String, Known.providers), .text(", first sound "), n("ttfb", 2), .text(" s"))
        case "greeting_tts": at(t, .text("  the hello: "), n("audio"), .text(" s of sound, first after "), n("ttfb", 2), .text(" s"))
        case "voice_late": at(t, .text("  THE VOICE WAS LATE, "), n("seconds"), .text(" s"))
        case "hearing_late": at(t, .text("  the hearing was late, "), n("seconds"), .text(" s"))
        case "hearing_ready": at(t, .text("  the hearing was ready after "), n("seconds"), .text(" s"))
        case "no_network": at(t, .text("  NO NETWORK in a conversation"))
        case "error": at(t, .text("  a fault in a conversation, in "), .word(row["source"] as? String, Known.faults))
        case "greeting": if yes(row, "said") == false { at(t, .text("  NO HELLO: the AI was too late for it, or the person spoke first")) }  // (one row for both)
        case "call_start":
            asked[room] = nil
            at(t, .text("A conversation began"))
        default: continue
        }
    }

    top.append("The conversation stood still in two days: \(still.count) times" + (still.isEmpty ? "" :
        String(format: ", longest %.1f s, together %.1f s", still.max() ?? 0, still.reduce(0, +))))

    // The newest is what is asked about: where there is too much, the oldest goes.
    var order = [(at: Double, said: String, times: Int)]()
    for one in happened.filter({ $0.at >= cutoff && $0.at < 10_000_000_000 }).enumerated().sorted(by: { ($0.element.at, $0.offset) < ($1.element.at, $1.offset) }).map(\.element) {
        if order.last?.said == one.said { order[order.count - 1].times += 1 } else { order.append((one.at, one.said, 1)) }
    }
    let now = mac()
    top.insert(contentsOf: now.flatMap(\.lines) + [""] + changed(from, now).dropLast(), at: macAt)
    let room = reportMost - max(20_000, top.reduce(300) { $0 + $1.utf8.count + 1 })
    var size = 0, kept = [String]()
    for one in order.reversed() {
        let line = "\(Piece.time(one.at).said)  \(one.said)" + (one.times > 1 ? " (\(one.times) times)" : "")
        size += line.utf8.count + 1
        guard kept.count < 1500, size < room else { break }
        kept.append(line)
    }
    add(.text("WHAT HAPPENED, OLDEST FIRST ("), .number(Double(kept.count)), .text(" of "), .number(Double(order.count)), .text(")"))
    return String(decoding: (top + kept.reversed()).joined(separator: "\n").utf8.prefix(reportMost - 4), as: UTF8.self) + "\n"
}
let reportMost = 200_000  // bytes

/// The report as a file, in the first folder that takes it. A folder macOS closed to this app is not asked for again.
func saveReport(_ from: ReportFrom, into folders: [String]) -> URL? {
    let clock = DateFormatter()
    clock.locale = Locale(identifier: "en_US_POSIX")
    clock.dateFormat = "yyyy-MM-dd HH.mm.ss"
    let words = Data(reportText(from).utf8), name = "Viventium AI report \(clock.string(from: from.now))"
    for folder in folders {
        let directory = URL(fileURLWithPath: folder, isDirectory: true)
        let part = directory.appendingPathComponent("." + UUID().uuidString + ".part")
        guard (try? words.write(to: part, options: .withoutOverwriting)) != nil else { continue }
        // As for downloads, publish the complete file only if the name is still free.
        for copy in 1... {
            let suffix = copy == 1 ? "" : " (\(copy))"
            let file = directory.appendingPathComponent(name + suffix + ".txt")
            if renamex_np(part.path, file.path, UInt32(RENAME_EXCL)) == 0 { return file }
            if errno != EEXIST { break }
        }
        unlink(part.path)
    }
    return nil
}

/// Who asked for a start, in one word: a press a moment ago, the app opening, or the app by itself (a retry, a wait that is over).
enum Asked {
    static var pressed = -60.0, before = false
    static func press() { pressed = ProcessInfo.processInfo.systemUptime }
    static func now() -> String {
        defer { before = true }
        return ProcessInfo.processInfo.systemUptime - pressed < 5 ? "pressed" : before ? "itself" : "opened"
    }
}
// -- End of the saved report --

/// For "Save a report": how a look for an update ended (1001: Sparkle's own number for "nothing new").
func lookedForUpdate(_ error: Error?, brought: Bool) {
    let code = (error as NSError?)?.code
    fact(logs, "look", code == nil ? [("how", brought ? "brought" : "found")] : code == 1001 ? [("how", "none")] : [("how", "failed"), ("n", "\(code!)")])
}

/// For "Save a report": how long macOS took before this app's first line (its own check of the app, and what it asked the person), how
/// long this app then took to its first window, and where it was opened from. One line for each time the app starts.
enum Opening {
    static var stands: (NSWindow) -> Bool = { $0.styleMask.contains(.titled) && $0.occlusionState.contains(.visible) }
    private static var values = [(String, String)](), watch: NSObjectProtocol?

    static func from(_ path: String) -> String {
        path.hasPrefix("/Volumes/") ? "image" : path.contains("/AppTranslocation/") ? "moved"
            : ["/Applications/", home.path + "/Applications/"].contains { path.hasPrefix($0) } ? "applications" : "elsewhere"
    }
    static func begins(who: String) {
        let seconds = { (from: Date?, to: Date) in from.map { String(format: "%.1f", max(0, to.timeIntervalSince($0))) } ?? "-" }
        let laid = ProcessInfo.processInfo.environment[laidMark].flatMap(Double.init).map { Date(timeIntervalSince1970: $0) }  // (the copy in the disk image)
        values = [("who", who), ("from", laid == nil ? from(Bundle.main.bundlePath) : "image"),
                  ("launch", seconds(processStarted(getpid()), firstLine))] + (laid == nil ? [] : [("copy", seconds(laid, firstLine))])
        guard who == "person" else { return keep() }
        watch = NotificationCenter.default.addObserver(forName: NSWindow.didChangeOcclusionStateNotification, object: nil, queue: .main) { said in
            guard let window = said.object as? NSWindow, stands(window) else { return }
            stood(at: Date())
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 60) { stood(at: nil) }  // (none in a minute: that is said)
    }
    /// Told by macOS when this Mac grows hot or cools down, which slows everything on it.
    static func heats() {
        NotificationCenter.default.addObserver(forName: ProcessInfo.thermalStateDidChangeNotification, object: nil, queue: .main) { _ in
            fact(logs, "heat", [("is", MacNow().heat)])
        }
    }
    private static func stood(at: Date?) {
        guard let on = watch else { return }
        NotificationCenter.default.removeObserver(on)
        watch = nil
        values.append(("window", seconds(at)))
        keep()
    }
    private static func seconds(_ at: Date?) -> String { at.map { String(format: "%.1f", $0.timeIntervalSince(firstLine)) } ?? "none" }
    /// On a new Mac her folder is made behind the first window: the line waits for it.
    private static func keep(_ tries: Int = 150) {
        if fact(logs, "open", values, at: firstLine) || tries == 0 { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { keep(tries - 1) }
    }
}

func reportFrom() -> ReportFrom {
    let of = { (key: String) in Bundle.main.object(forInfoDictionaryKey: key) as? String }
    return ReportFrom(root: root, logs: logs, state: dataPath("state"), mac: MacNow(system: dry ? root : ""), version: of("CFBundleShortVersionString"), build: of("CFBundleVersion"))
}

/// "Save a report", pressed: one small file in Downloads (the home folder where macOS keeps that one closed), shown in Finder. It asks
/// nothing of its own and sends nothing, and needs neither her core nor Python: it works where a start did not.
func savesReport() {
    let from = reportFrom()
    if dry { return print("report \(saveReport(from, into: [logs])?.lastPathComponent ?? "not saved")") }
    DispatchQueue.global(qos: .userInitiated).async {
        let file = saveReport(from, into: [home.appendingPathComponent("Downloads").path, home.path, logs])
        DispatchQueue.main.async {
            if let file { return NSWorkspace.shared.activateFileViewerSelecting([file]) }
            let sorry = NSAlert()
            sorry.messageText = "The report could not be saved"
            sorry.informativeText = "Try again."
            sorry.runModal()
        }
    }
}

// -- How things look (the design language: graphite, no outlines, no warm fill on any control, a crisp mark) --

func tone(_ dark: NSColor, _ light: NSColor) -> NSColor {
    NSColor(name: nil) { $0.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? dark : light }
}
func hex(_ value: UInt32, _ alpha: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat(value >> 16 & 255) / 255, green: CGFloat(value >> 8 & 255) / 255, blue: CGFloat(value & 255) / 255, alpha: alpha)
}
let ink = tone(hex(0xf7f3ec), hex(0x15171c))  // text
let soft = tone(hex(0xb8bbc2), hex(0x555963))  // a quieter line
let onFill = tone(hex(0xf5f6f8), hex(0x15171c))  // a control that is on: plain white on graphite, ink on pearl
let onInk = tone(hex(0x15171c), hex(0xffffff))
let offFill = tone(NSColor(white: 1, alpha: 0.075), hex(0x15171c, 0.06))
let hoverFill = tone(NSColor(white: 1, alpha: 0.13), hex(0x15171c, 0.11))
let graphite = tone(hex(0x15171b), hex(0xeef0f3))  // (renders only: the glass macOS draws is not in a picture)

// Let macOS choose the system face, optical size and language fallback.
func face(_ size: CGFloat, _ weight: NSFont.Weight = .regular) -> NSFont {
    NSFont.systemFont(ofSize: size, weight: weight)
}

// Her mark, traced from the logo (a V whose right stroke is an i), drawn `wide` points across, centred in `box`
// (flipped: y grows downwards).
private func markPath(in box: NSRect, wide: CGFloat, radius: CGFloat = 0) -> NSBezierPath {
    let shapes: [[(CGFloat, CGFloat)]] = [[(266, 286), (396, 286), (505, 550), (447, 671)],
                                          [(648, 286), (757, 286), (704, 404), (596, 404)],
                                          [(585, 428), (694, 428), (556, 738), (450, 738)]]
    let scale = wide / 491.0
    let left = box.minX + (box.width - 491 * scale) / 2 - 266 * scale, top = box.minY + (box.height - 452 * scale) / 2 - 286 * scale
    let path = CGMutablePath()
    for shape in shapes {
        let points = shape.map { NSPoint(x: left + $0.0 * scale, y: top + $0.1 * scale) }
        let start = points[0], end = points[points.count - 1]
        path.move(to: CGPoint(x: (start.x + end.x) / 2, y: (start.y + end.y) / 2))
        for i in points.indices {
            if radius > 0 {
                path.addArc(tangent1End: points[i], tangent2End: points[(i + 1) % points.count], radius: radius)
            } else {
                path.addLine(to: points[i])
            }
        }
        path.closeSubpath()
    }
    return NSBezierPath(cgPath: path)
}

func drawMark(in box: NSRect, wide: CGFloat, color: NSColor) {
    color.setFill()
    markPath(in: box, wide: wide).fill()
}

// The mark in the menu bar, as a template image: macOS tints it. The dev copy (instance "dev") carries a small code
// sign, </>, at its bottom right, cut out of the mark so it reads at menu-bar size in either tint.
func mark(dim: Bool, dev: Bool = instance == "dev", dot: Bool = false) -> NSImage {
    let image = NSImage(size: NSSize(width: dev ? 22 : 18, height: 18), flipped: true) { box in
        let tone = NSColor.black.withAlphaComponent(dim ? 0.45 : 1)
        drawMark(in: NSRect(x: 0, y: 0, width: 18, height: 18), wide: 15, color: tone)
        if dev { devBadge(in: NSRect(x: box.width - 12, y: box.height - 9, width: 12, height: 9), color: tone) }
        if dot, let context = NSGraphicsContext.current {  // (the voice dot's place, cut out: MarkDot draws it in colour)
            let spot = markDotSpot(dev: dev)
            context.compositingOperation = .clear
            NSBezierPath(ovalIn: NSRect(x: spot.x - spot.side / 2 - 1.3, y: spot.y - spot.side / 2 - 1.3,
                                        width: spot.side + 2.6, height: spot.side + 2.6)).fill()
            context.compositingOperation = .sourceOver
        }
        return true
    }
    image.isTemplate = true
    image.accessibilityDescription = dev ? "Viventium AI (development)" : "Viventium AI"
    return image
}

/// Where the voice dot sits on her mark, in the mark's own (flipped) points: its bottom right, where the V leaves room;
/// its top right on the dev copy, whose sign holds the bottom right.
func markDotSpot(dev: Bool = instance == "dev") -> (x: CGFloat, y: CGFloat, side: CGFloat) {
    dev ? (x: 18.6, y: 3.4, side: 6.6) : (x: 14.6, y: 14.6, side: 6.6)
}

/// A voice mode's dot: filled, with a hairline only where it would melt into its ground (white on a light ground,
/// dark grey on a dark one).
func drawVoiceDot(_ color: NSColor, center: NSPoint, side: CGFloat, darkGround: Bool) {
    let box = NSRect(x: center.x - side / 2, y: center.y - side / 2, width: side, height: side)
    color.setFill()
    NSBezierPath(ovalIn: box).fill()
    let rgb = color.usingColorSpace(.sRGB) ?? color
    let light = 0.2126 * rgb.redComponent + 0.7152 * rgb.greenComponent + 0.0722 * rgb.blueComponent
    let ring: NSColor? = light > 0.8 && !darkGround ? NSColor(white: 0, alpha: 0.32) : light < 0.25 && darkGround ? NSColor(white: 1, alpha: 0.42) : nil
    if let ring {
        let edge = NSBezierPath(ovalIn: box.insetBy(dx: 0.35, dy: 0.35))
        edge.lineWidth = 0.7
        ring.setStroke()
        edge.stroke()
    }
}

/// The voice mode's dot on her mark in the menu bar, over the hole mark(dot:) cuts for it; nothing for chat only.
final class MarkDot: NSView {
    var color: NSColor? { didSet { if color != oldValue { needsDisplay = true } } }
    override var isFlipped: Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }  // (a click is the mark's)
    override func draw(_ dirty: NSRect) {
        guard let color else { return }
        let dev = instance == "dev", spot = markDotSpot(dev: dev)
        let origin = NSPoint(x: (bounds.width - (dev ? 22 : 18)) / 2, y: (bounds.height - 18) / 2)
        drawVoiceDot(color, center: NSPoint(x: origin.x + spot.x, y: origin.y + spot.y), side: spot.side,
                     darkGround: effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua)
    }
}

/// The Voice group's divider: a thin Mac separator either side of its name.
func divider(_ title: String, wide: CGFloat = 212) -> NSView {
    let word = NSTextField(labelWithString: title)
    word.font = face(11, .medium)
    word.textColor = soft
    word.setContentHuggingPriority(.required, for: .horizontal)
    let lines = [NSBox(), NSBox()]
    let row = NSStackView(views: [lines[0], word, lines[1]])
    for line in lines {
        line.boxType = .separator
        line.setContentHuggingPriority(.defaultLow, for: .horizontal)
    }
    row.orientation = .horizontal
    row.alignment = .centerY
    row.spacing = 8
    row.translatesAutoresizingMaskIntoConstraints = false
    row.widthAnchor.constraint(equalToConstant: wide).isActive = true
    lines[0].widthAnchor.constraint(equalTo: lines[1].widthAnchor).isActive = true
    return row
}

/// The DEV sign: a small solid tile with </> cut out of it, and a clear ring around the tile where it meets the mark.
func devBadge(in tile: NSRect, color: NSColor) {
    guard let context = NSGraphicsContext.current else { return }
    context.saveGraphicsState()
    context.compositingOperation = .clear
    NSBezierPath(roundedRect: tile.insetBy(dx: -1.2, dy: -1.2), xRadius: 3.4, yRadius: 3.4).fill()
    context.compositingOperation = .sourceOver
    color.setFill()
    NSBezierPath(roundedRect: tile, xRadius: 2.4, yRadius: 2.4).fill()
    // </>: two chevrons and a slash, cut out (flipped: y grows downwards)
    let sign = NSBezierPath()
    let mid = tile.midY, h = tile.height * 0.30, x = tile.minX
    sign.move(to: NSPoint(x: x + 3.6, y: mid - h)); sign.line(to: NSPoint(x: x + 1.9, y: mid)); sign.line(to: NSPoint(x: x + 3.6, y: mid + h))
    sign.move(to: NSPoint(x: x + 8.4, y: mid - h)); sign.line(to: NSPoint(x: x + 10.1, y: mid)); sign.line(to: NSPoint(x: x + 8.4, y: mid + h))
    sign.move(to: NSPoint(x: x + 6.9, y: mid - h - 0.4)); sign.line(to: NSPoint(x: x + 5.1, y: mid + h + 0.4))
    sign.lineWidth = 1.1
    sign.lineCapStyle = .round
    sign.lineJoinStyle = .round
    context.compositingOperation = .clear
    sign.stroke()
    context.restoreGraphicsState()
}

// The Dock's and Finder's icon: the V in coloured glass on a pearl tile (tools/menubar/icon.webp, 1024, its tile on the
// Mac's own icon grid, so Finder adds no grey tile of its own). It is read while the app is built, never while it runs.
// (packaged, the app's own picture, never the installed copy's: the launch check runs the app before any copy exists)
let ownFiles = packaged ? "\(Bundle.main.resourcePath ?? "")/Light" : root
let iconArt = ownFiles + "/tools/menubar/icon.webp"
func icon(side: CGFloat, dev: Bool = instance == "dev") -> NSImage {
    NSImage(size: NSSize(width: side, height: side), flipped: true) { box in
        let tile = box.insetBy(dx: side * 0.097, dy: side * 0.097)
        guard let art = NSImage(contentsOfFile: iconArt) else { return false }
        art.draw(in: box, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true,
                 hints: [.interpolation: NSImageInterpolation.high.rawValue])
        if dev {
            // (drawn at the menu-bar sign's own size, 12 by 9, then scaled to the tile)
            let scale = tile.width * 0.34 / 12
            let sign = NSImage(size: NSSize(width: 12 * scale + 2.4 * scale, height: 9 * scale + 2.4 * scale), flipped: true) { _ in
                NSGraphicsContext.current?.cgContext.scaleBy(x: scale, y: scale)
                devBadge(in: NSRect(x: 1.2, y: 1.2, width: 12, height: 9), color: hex(0x15171c))
                return true
            }
            sign.draw(in: NSRect(x: tile.maxX - sign.size.width - tile.width * 0.06, y: tile.maxY - sign.size.height - tile.width * 0.06,
                                 width: sign.size.width, height: sign.size.height))
        }
        return true
    }
}

/// An icon by name: an SF Symbol, or a provider's own mark from the page's (call/ui/public/marks, drawn in one tone,
/// never its brand colour on a control), or "hybrid": this Mac with a small cloud above it. Template images: tinted when drawn.
func glyph(_ name: String, size: CGFloat) -> NSImage? {
    if name == "hybrid", let mac = glyph("laptopcomputer", size: size), let cloud = glyph("cloud.fill", size: size * 0.62) {
        let made = NSImage(size: NSSize(width: mac.size.width + size * 0.2, height: mac.size.height + size * 0.28), flipped: false) { box in
            mac.draw(in: NSRect(x: 0, y: 0, width: mac.size.width, height: mac.size.height))
            cloud.draw(in: NSRect(x: box.width - cloud.size.width, y: box.height - cloud.size.height,
                                  width: cloud.size.width, height: cloud.size.height))
            return true
        }
        made.isTemplate = true
        return made
    }
    if name.hasPrefix("mark:") {
        let mark = "/call/ui/public/marks/\(name.dropFirst(5)).svg"  // (setup's first picture stands before the installed copy does)
        guard let image = NSImage(contentsOfFile: root + mark) ?? NSImage(contentsOfFile: ownFiles + mark) else { return nil }
        image.size = NSSize(width: size, height: size)
        image.isTemplate = true
        return image
    }
    guard let symbol = NSImage(systemSymbolName: name, accessibilityDescription: nil)?
        .withSymbolConfiguration(NSImage.SymbolConfiguration(pointSize: size, weight: .regular)) else { return nil }
    symbol.isTemplate = true
    return symbol
}

/// A template image drawn in one colour, centred in `box`.
func paint(_ image: NSImage, in box: NSRect, color: NSColor) {
    let size = image.size, at = NSRect(x: box.midX - size.width / 2, y: box.midY - size.height / 2, width: size.width, height: size.height)
    let tinted = NSImage(size: size, flipped: false) { rect in
        image.draw(in: rect)
        color.set()
        rect.fill(using: .sourceAtop)
        return true
    }
    tinted.draw(in: at.integral)
}

// -- What the panel shows (./vx settings menu: settings/service.py menu) --

struct Place { var id = "", name = "", need = "", say = "", plans: [String] = [] }
struct Look {
    var profile = "", applying = "", waitingFor = "", why = "", mindFailure = "", recoveryReason = ""
    var recoveryFailed = false
    var places: [Place] = []
    var open = false, ears = false, mode = "talk", voiceAvailable = true
    var read = false  // (an answer came: before it, nothing is shown that it would decide)

    init() {}
    init(_ json: [String: Any]) {
        read = true
        profile = json["profile"] as? String ?? ""
        let applying = json["applying"] as? [String: Any] ?? [:]
        self.applying = applying["state"] as? String ?? ""
        waitingFor = applying["for"] as? String ?? ""
        why = applying["why"] as? String ?? ""
        places = (json["places"] as? [[String: Any]] ?? []).map {
            Place(id: $0["id"] as? String ?? "", name: $0["name"] as? String ?? "", need: $0["need"] as? String ?? "",
                  say: $0["say"] as? String ?? "", plans: $0["plans"] as? [String] ?? [])
        }
        open = json["open"] as? Bool ?? false
        ears = json["ears"] as? Bool ?? false
        mode = json["mode"] as? String ?? "talk"
        voiceAvailable = json["voice_available"] as? Bool ?? true
    }
}

/// Her voice's program loaded before his tap, and what became of that tap.
final class LoadedVoice {
    let run: Process, input: Pipe
    private var ready = false, unsaid: [String] = []
    var saving = false  // (his mode is still being saved: "saved" comes once it is)
    var took = false  // (it began: his tap is its own)
    var missed = false  // (it ended without)
    var told = ""

    init?(_ made: (run: Process, input: Pipe)?) {
        guard let made else { return nil }
        (run, input) = made
    }

    /// One line to it, once it waits for one (a program that ends instead never had it).
    func say(_ line: String) {
        guard ready else { return unsaid.append(line) }
        try? input.fileHandleForWriting.write(contentsOf: Data((line + "\n").utf8))
    }

    func waits() {
        ready = true
        unsaid.forEach(say)
        unsaid = []
    }
}

/// A child's output read line by line on its own reader, and its end told on the main queue once, after both its output
/// closed and it exited: its last line, said as it ended (why it stays off), is never lost to a race between the two.
/// Its output held open by another (a child of its own): its end is told two seconds after it exited anyway.
func readLines(of run: Process, from out: Pipe, line: @escaping (String) -> Void, ended: @escaping (Int32) -> Void) {
    final class Reading { var rest = Data(), closed = false, status: Int32 = 0, told = false }
    let reading = Reading(), both = DispatchGroup()
    let once = { (code: Int32) in  // (main queue only)
        if reading.told { return }
        reading.told = true
        ended(code)
    }
    both.enter()
    both.enter()
    out.fileHandleForReading.readabilityHandler = { handle in  // (one reader at a time: this handle's own queue)
        let data = handle.availableData
        if data.isEmpty {
            if reading.closed { return }
            reading.closed = true
            handle.readabilityHandler = nil
            if !reading.rest.isEmpty { line(String(decoding: reading.rest, as: UTF8.self)) }
            reading.rest = Data()
            return both.leave()
        }
        reading.rest.append(data)
        while let cut = reading.rest.firstIndex(of: 0x0A) {
            line(String(decoding: reading.rest[reading.rest.startIndex..<cut], as: UTF8.self))
            reading.rest = Data(reading.rest[reading.rest.index(after: cut)...])
        }
    }
    run.terminationHandler = { finished in
        reading.status = finished.terminationStatus
        both.leave()
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { once(finished.terminationStatus) }
    }
    both.notify(queue: .main) { once(reading.status) }
}

func parse(_ said: String) -> [String: Any]? {
    guard let data = said.data(using: .utf8), let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
    return json
}

/// The subscriptions this Mac's tools can use, and which are signed in (`./vx subscriptions`: "claude signed-in").
func subscriptions() -> [(id: String, on: Bool)] {
    vx(["subscriptions"]).said.split(separator: "\n").compactMap { line in
        let parts = line.split(separator: " ")
        return parts.count == 2 && planNames[String(parts[0])] != nil ? (String(parts[0]), parts[1] == "signed-in") : nil
    }
}
let planNames = ["claude": "Claude", "codex": "ChatGPT", "grok_mind": "Grok"]
let planMarks = ["claude": "mark:claude", "codex": "mark:openai"]

// -- The parts a surface is made of: drawn, never outlined --

/// A round logo toggle: off (a faint disc), on (lit: white on graphite, ink on pearl), or dim (this Mac cannot yet: it
/// says what it needs when pointed at, and its click leads to what fixes it). Named when pointed at; nothing written.
final class Disc: NSView {
    var on = false { didSet { needsDisplay = true; setAccessibilityValue(on) } }
    var dim = false { didSet { alphaValue = dim ? 0.38 : 1 } }
    var quiet = false  // (the small row: no disc until pointed at)
    var explanation = ""
    var hoverChanged: ((NSView, String?) -> Void)?
    var hovering = false { didSet {
        needsDisplay = true
        hoverChanged?(self, hovering ? explanation : nil)
    } }
    var highlighted = false { didSet { needsDisplay = true } }
    var image: NSImage?
    var dot: NSColor? { didSet { needsDisplay = true } }  // (a voice mode's dot, in its bottom right corner, always: its legend)
    var tapped: (() -> Void)?
    let side: CGFloat

    init(_ name: String, glyph symbol: String, side: CGFloat = 44, quiet: Bool = false, tapped: @escaping () -> Void) {
        self.side = side
        self.quiet = quiet
        self.tapped = tapped
        image = glyph(symbol, size: quiet ? 13 : 17)
        super.init(frame: NSRect(x: 0, y: 0, width: side, height: side))
        explanation = name
        setAccessibilityElement(true)
        setAccessibilityRole(quiet ? .button : .checkBox)
        setAccessibilityLabel(name)
        translatesAutoresizingMaskIntoConstraints = false
        widthAnchor.constraint(equalToConstant: side).isActive = true
        heightAnchor.constraint(equalToConstant: side).isActive = true
    }
    required init?(coder: NSCoder) { nil }

    override var intrinsicContentSize: NSSize { NSSize(width: side, height: side) }
    override func updateTrackingAreas() {
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
    }
    override func mouseEntered(with event: NSEvent) { hovering = true }
    override func mouseExited(with event: NSEvent) { hovering = false }
    override func mouseDown(with event: NSEvent) {}
    override func mouseUp(with event: NSEvent) {
        if bounds.contains(convert(event.locationInWindow, from: nil)) { tapped?() }
    }
    override func accessibilityPerformPress() -> Bool { tapped?(); return true }

    override func draw(_ dirty: NSRect) {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            if highlighted {
                for (outer, inner, opacity) in [(0.0, 1.5, 0.14), (1.5, 3.0, 0.35), (3.0, 4.5, 0.60)] {
                    ink.withAlphaComponent(opacity).setFill()
                    let glow = NSBezierPath(ovalIn: bounds.insetBy(dx: outer, dy: outer))
                    glow.appendOval(in: bounds.insetBy(dx: inner, dy: inner))
                    glow.windingRule = .evenOdd
                    glow.fill()
                }
            }
            let inset: CGFloat = highlighted ? 5 : 1
            let spot = NSPoint(x: bounds.maxX - 6, y: bounds.minY + 6), dotSide: CGFloat = 10
            NSGraphicsContext.saveGraphicsState()
            if dot != nil {  // (a gap around the dot, so it reads on a lit disc too)
                let clip = NSBezierPath(rect: bounds)
                clip.appendOval(in: NSRect(x: spot.x - dotSide / 2 - 2, y: spot.y - dotSide / 2 - 2, width: dotSide + 4, height: dotSide + 4))
                clip.windingRule = .evenOdd
                clip.addClip()
            }
            let disc = NSBezierPath(ovalIn: bounds.insetBy(dx: inset, dy: inset))
            if on { onFill.setFill(); disc.fill() } else if hovering || highlighted { hoverFill.setFill(); disc.fill() } else if !quiet { offFill.setFill(); disc.fill() }
            if let image { paint(image, in: bounds, color: on ? onInk : quiet && !hovering && !highlighted ? soft : ink) }
            NSGraphicsContext.restoreGraphicsState()
            if let dot {
                drawVoiceDot(dot, center: spot, side: dotSide, darkGround: effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua)
            }
        }
    }
}

/// A sign-in: a provider's own mark and its name, on a faint pill; signed in, it is lit and says so with a tick.
final class Pill: NSView {
    var on = false { didSet { needsDisplay = true; width?.constant = intrinsicContentSize.width } }
    var width: NSLayoutConstraint?
    var explanation = ""
    var hoverChanged: ((NSView, String?) -> Void)?
    var hovering = false { didSet {
        needsDisplay = true
        hoverChanged?(self, hovering ? explanation : nil)
    } }
    var button = false  // (the one way forward: ivory with ink, ink with white)
    let title: String, logo: NSImage?
    var tapped: (() -> Void)?

    init(_ title: String, logo: String?, button: Bool = false, tapped: @escaping () -> Void) {
        self.title = title
        self.logo = logo.flatMap { glyph($0, size: 15) }
        self.button = button
        self.tapped = tapped
        super.init(frame: .zero)
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(button ? title : "Sign in to \(title)")
        explanation = button ? title : "Sign in to \(title)"
        translatesAutoresizingMaskIntoConstraints = false
        let size = intrinsicContentSize
        width = widthAnchor.constraint(equalToConstant: size.width)
        width?.isActive = true
        heightAnchor.constraint(equalToConstant: size.height).isActive = true
    }
    required init?(coder: NSCoder) { nil }

    var words: NSAttributedString {
        NSAttributedString(string: title, attributes: [.font: face(13, .medium), .foregroundColor: NSColor.black])
    }
    override var intrinsicContentSize: NSSize {
        NSSize(width: ceil(words.size().width) + (logo == nil ? 32 : 54) + (on ? 16 : 0), height: 34)
    }
    override func updateTrackingAreas() {
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
    }
    override func mouseEntered(with event: NSEvent) { hovering = true }
    override func mouseExited(with event: NSEvent) { hovering = false }
    override func mouseDown(with event: NSEvent) {}
    override func mouseUp(with event: NSEvent) {
        if bounds.contains(convert(event.locationInWindow, from: nil)) && !on { tapped?() }
    }
    override func accessibilityPerformPress() -> Bool { if !on { tapped?() }; return true }

    override func draw(_ dirty: NSRect) {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            let lit = on || button
            (lit ? onFill : hovering ? hoverFill : offFill).setFill()
            NSBezierPath(roundedRect: bounds, xRadius: bounds.height / 2, yRadius: bounds.height / 2).fill()
            let color = lit ? onInk : ink
            var x: CGFloat = 16
            if let logo {
                paint(logo, in: NSRect(x: x, y: 0, width: 16, height: bounds.height), color: color)
                x += 22
            }
            let text = NSAttributedString(string: title, attributes: [.font: face(13, .medium), .foregroundColor: color])
            text.draw(at: NSPoint(x: x, y: (bounds.height - text.size().height) / 2))
            if on, let tick = glyph("checkmark", size: 10) {
                paint(tick, in: NSRect(x: bounds.width - 22, y: 0, width: 12, height: bounds.height), color: color)
            }
        }
    }
}

func label(_ text: String, size: CGFloat, weight: NSFont.Weight = .regular, color: NSColor = ink, wide: CGFloat = 320) -> NSTextField {
    let made = NSTextField(wrappingLabelWithString: text)
    let font = face(size, weight)
    made.font = font
    made.textColor = color
    made.alignment = .center
    made.isSelectable = false
    // (its size measured here, in its own font, so a line is never cut short by a rounding: one line, or as many as it needs)
    let fits = NSAttributedString(string: text, attributes: [.font: font])
        .boundingRect(with: NSSize(width: wide, height: 1000), options: [.usesLineFragmentOrigin, .usesFontLeading])
    made.translatesAutoresizingMaskIntoConstraints = false
    made.widthAnchor.constraint(equalToConstant: min(wide, ceil(fits.width) + 8)).isActive = true
    made.heightAnchor.constraint(equalToConstant: ceil(fits.height) + 2).isActive = true
    return made
}

func row(_ views: [NSView], spacing: CGFloat = 12, hugs: Bool = false) -> NSStackView {
    let made = NSStackView(views: views)
    if hugs { made.setHuggingPriority(.defaultHigh, for: .horizontal) }  // (as wide as its views, whatever else is asked of it)
    made.orientation = .horizontal
    made.spacing = spacing
    made.alignment = .centerY
    return made
}

// -- One app per installation --
// One mark per Viventium folder, whatever the app is called or which build it is. Read from macOS each time, never
// remembered: the copies of this app that run (by its bundle identifier), each one's folder (the one it was started
// with, else its own Info.plist's, found from the program it runs, so a renamed app is still known), whether it is the
// keeper, and when it started. (A copy opened by hand under an older name could keep running beside the keeper after
// a rename and a new build, so two marks showed.)

/// Another copy of this app, as macOS sees it now.
struct Copy: Equatable {
    let pid: pid_t
    let root: String?  // its Viventium folder (nil: not known, and then never touched)
    let keeper: Bool  // started with --keep (by launchd)
    let started: Date
    var otherProgram = false  // it runs a program file that is no longer this app's (see runsOtherProgram)
}

/// Whether a process runs a program file other than this app's own: the app was replaced under it (a newer download
/// dragged over a running one), so it is an older build however recently it started. The first file the process has
/// mapped is its program, asked of that process alone by inode; unknown is no. (Never lsof: it looks at every mounted
/// disk first, and waits as long as one of them hangs.)
func runsOtherProgram(_ pid: pid_t) -> Bool {
    var own = stat()
    guard let mine = Bundle.main.executablePath, stat(mine, &own) == 0 else { return false }
    var region = proc_regionwithpathinfo()
    let size = Int32(MemoryLayout<proc_regionwithpathinfo>.size)
    var at: UInt64 = 0
    for _ in 0..<64 {
        guard proc_pidinfo(pid, PROC_PIDREGIONPATHINFO, at, &region, size) == size else { return false }
        if region.prp_vip.vip_path.0 != 0 { return region.prp_vip.vip_vi.vi_stat.vst_ino != own.st_ino }
        at = region.prp_prinfo.pri_address + region.prp_prinfo.pri_size
    }
    return false
}

/// A process's arguments, as it was started (KERN_PROCARGS2; this user's own processes only).
func processArguments(_ pid: pid_t) -> [String]? {
    var mib: [Int32] = [CTL_KERN, KERN_PROCARGS2, pid]
    var size = 0
    guard sysctl(&mib, 3, nil, &size, nil, 0) == 0, size > MemoryLayout<Int32>.size else { return nil }
    var bytes = [UInt8](repeating: 0, count: size)
    guard sysctl(&mib, 3, &bytes, &size, nil, 0) == 0, size > MemoryLayout<Int32>.size else { return nil }
    let count = bytes.withUnsafeBytes { Int($0.load(as: Int32.self)) }
    var at = MemoryLayout<Int32>.size
    while at < size, bytes[at] != 0 { at += 1 }  // (the program's path)
    while at < size, bytes[at] == 0 { at += 1 }
    var args: [String] = []
    while args.count < count, at < size {
        let start = at
        while at < size, bytes[at] != 0 { at += 1 }
        args.append(String(decoding: bytes[start..<at], as: UTF8.self))
        at += 1
    }
    return args.count == count ? args : nil
}

/// The program a process runs, where it is now (a renamed app's new place).
func processProgram(_ pid: pid_t) -> String? {
    var path = [CChar](repeating: 0, count: 4 * Int(MAXPATHLEN))
    return proc_pidpath(pid, &path, UInt32(path.count)) > 0 ? String(cString: path) : nil
}

func processStarted(_ pid: pid_t) -> Date? {
    var info = kinfo_proc()
    var size = MemoryLayout<kinfo_proc>.stride
    var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]
    guard sysctl(&mib, 4, &info, &size, nil, 0) == 0, size > 0 else { return nil }
    let at = info.kp_proc.p_un.__p_starttime
    return Date(timeIntervalSince1970: TimeInterval(at.tv_sec) + TimeInterval(at.tv_usec) / 1_000_000)
}

func standardRoot(_ path: String) -> String { URL(fileURLWithPath: path).standardizedFileURL.resolvingSymlinksInPath().path }

/// What a process is, as a copy of this app: its folder from what it was started with (the folder given, else its
/// app's Info.plist: ViventiumPackaged, else ViventiumRoot), whether it keeps, and when it started.
func copy(_ pid: pid_t, bundle: URL? = nil) -> Copy? {
    guard let args = processArguments(pid), let started = processStarted(pid) else { return nil }
    var found: String?
    if args.count > 1, !args[1].hasPrefix("-") {
        found = args[1]
    } else {
        var places: [URL] = []
        if let program = processProgram(pid) {  // (…/Name.app/Contents/MacOS/Program)
            places.append(URL(fileURLWithPath: program).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent())
        }
        if let bundle { places.append(bundle) }
        for place in places {
            guard let info = NSDictionary(contentsOf: place.appendingPathComponent("Contents/Info.plist")) else { continue }
            if info["ViventiumPackaged"] as? Bool == true { found = installed.path; break }
            if let built = info["ViventiumRoot"] as? String { found = built; break }
        }
    }
    return Copy(pid: pid, root: found.map(standardRoot), keeper: args.contains("--keep"), started: started)
}

/// The other copies of this app that run for this installation (never this process); with `programs`, each marked when
/// it runs a program file this app's has replaced.
func otherCopies(programs: Bool = false) -> [Copy] {
    let mine = ProcessInfo.processInfo.processIdentifier
    let here = standardRoot(root)
    return NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "ai.viventium.light")
        .filter { $0.processIdentifier != mine && !$0.isTerminated }
        .compactMap { copy($0.processIdentifier, bundle: $0.bundleURL) }
        .filter { $0.root == here }
        .map { found in var marked = found; marked.otherProgram = programs && runsOtherProgram(found.pid); return marked }
}

/// When this app's program was built (its file's last change): a copy that started before it runs an older build.
func builtAt() -> Date {
    let file = Bundle.main.executablePath ?? CommandLine.arguments[0]
    return (try? FileManager.default.attributesOfItem(atPath: file)[.modificationDate] as? Date) ?? .distantPast
}

/// What a copy starting now does about the others of its installation:
/// - one that started before this build (an update, a rename), or runs a program file this one replaced (a newer
///   download dragged over it), is an old build: it is ended;
/// - a person opening it while a copy runs: that copy is asked to open her, and this one goes;
/// - the keeper starts beside a copy that is not one: it stays, and that copy gives the mark to it at its next look
///   (handsOver), once no start or setup window of its own is open;
/// - otherwise (a second keeper, or vx starting one while one runs): this one goes.
func oneApp(keeper: Bool, built: Date, others: [Copy]) -> (end: [pid_t], stay: Bool) {
    let old = others.filter { $0.otherProgram || $0.started < built.addingTimeInterval(-0.5) }
    let current = others.filter { !old.contains($0) }
    let stay = current.isEmpty || (keeper && !current.contains { $0.keeper })
    return (old.map(\.pid), stay)
}

/// This version is in (core/updates.py), and a copy still runs a program that is no longer this app's: up to release 66
/// an update could go in as that copy left, with nobody to start the new app. macOS refuses such a copy the microphone
/// and the calendar until it goes. This app then opens once in its place, as after any update: it ends the old program
/// itself (oneApp), and her window comes back if one was open. Whether it is to open: its mark is written then.
func opensInPlace(of copies: [Copy], windows: [[String: Any]], keep: () -> Bool) -> Bool {
    let old = copies.filter(\.otherProgram).map(\.pid)
    guard !old.isEmpty else { return false }
    let window = windows.contains { shown in
        (shown[kCGWindowOwnerPID as String] as? NSNumber).map { old.contains($0.int32Value) } == true
            && shown[kCGWindowLayer as String] as? Int == 0
    }
    return (try? relaunchMarker(keep: keep(), window: window).write(to: updateMarker, atomically: true, encoding: .utf8)) != nil
}

/// Whether nothing can be written where this lies: its disk image, or the place macOS lends a download it opens.
func liesReadOnly(_ path: String) -> Bool {
    var place = statfs()
    return statfs(path, &place) == 0 && place.f_flags & UInt32(MNT_RDONLY) != 0
}

func infoOf(_ app: URL) -> NSDictionary? { NSDictionary(contentsOf: app.appendingPathComponent("Contents/Info.plist")) }
func buildOf(_ app: URL) -> Int { (infoOf(app)?["CFBundleVersion"] as? String).flatMap { Int($0) } ?? 0 }

/// Opened inside its disk image, where it neither starts with this Mac nor takes an update. One that lies in Applications already
/// is opened in its place; with none there it puts itself there and opens that one. An older one in that very place is never
/// replaced here, and one that runs is never ended without a press (words may stand in it unsent): then, and where it could not be
/// put there, it says the one step left and shows the image's window (the Finder replaces no app in use). Whether this one goes.
/// Whoever may write nothing into this Mac's Applications gets it in their own; with that closed too, she goes on where she is.
func settle(_ app: URL = Bundle.main.bundleURL, readOnly: (String) -> Bool = liesReadOnly,
            places: [URL] = [URL(fileURLWithPath: "/Applications"), home.appendingPathComponent("Applications")],
            open: (URL) -> Bool = openCopy, runs: (URL) -> Bool = { !running($0).isEmpty },
            say: (URL, URL?, URL?) -> Void = sayDrag) -> Bool {
    guard readOnly(app.path) else { return false }
    let taken = places.map { $0.appendingPathComponent(app.lastPathComponent) }.filter { FileManager.default.fileExists(atPath: $0.path) }
    let hers = { (one: URL) in infoOf(one)?["ViventiumPackaged"] as? Bool == true }
    if let first = taken.first, !hers(first) { return false }  // (one a source folder made for itself is another installation's)
    if let there = taken.first(where: { hers($0) && buildOf($0) >= buildOf(app) }) { return open(there) }
    let files = FileManager.default
    let place = places.first { files.isWritableFile(atPath: files.fileExists(atPath: $0.path) ? $0.path : $0.deletingLastPathComponent().path) }
    if let there = place?.appendingPathComponent(app.lastPathComponent), !files.fileExists(atPath: there.path),
       !taken.contains(where: runs), layCopy(app, there) { return open(there) }
    say(app, taken.first(where: runs), place)
    return place != nil
}

/// This app laid into Applications by itself: made whole beside it first, so nothing half ever lies there. macOS has asked about
/// it before it let it open: a copy that is the same in every byte loses the mark of a download, else it would ask once more.
func layCopy(_ app: URL, _ there: URL) -> Bool {
    let files = FileManager.default, place = there.deletingLastPathComponent()
    do {
        try files.createDirectory(at: place, withIntermediateDirectories: true)
        let beside = try files.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: place, create: true)
        defer { try? files.removeItem(at: beside) }
        let copy = beside.appendingPathComponent(there.lastPathComponent)
        try files.copyItem(at: app, to: copy)
        guard files.contentsEqual(atPath: app.path, andPath: copy.path) else { return false }
        for one in [""] + (files.subpaths(atPath: copy.path) ?? []) {
            removexattr("\(copy.path)/\(one)", "com.apple.quarantine", XATTR_NOFOLLOW)
        }
        try files.moveItem(at: copy, to: there)
        return true
    } catch { return false }
}

func running(_ app: URL) -> [NSRunningApplication] {
    NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "ai.viventium.light")
        .filter { !$0.isTerminated && $0.bundleURL?.standardizedFileURL.path == app.standardizedFileURL.path }
}

/// Asked to quit as from its own menu, never by force. Whether it has gone in that time (it stops all its parts first).
func quits(_ app: URL, within seconds: TimeInterval = 30) -> Bool {
    let asked = running(app), until = Date().addingTimeInterval(seconds)
    asked.forEach { $0.terminate() }
    while asked.contains(where: { processStarted($0.processIdentifier) != nil }) {
        guard Date() < until else { return false }
        // (what is pressed meanwhile is taken: else macOS turns its wait ball over the window)
        if let event = NSApp.nextEvent(matching: .any, until: Date().addingTimeInterval(0.1), inMode: .default, dequeue: true) {
            NSApp.sendEvent(event)
        }
    }
    return true
}

func sayDrag(_ app: URL, older: URL?, into place: URL?) {
    if place == nil && here(".first-ready") { return }  // (said until she has been talked with once)
    let shared = place?.path == "/Applications", folder = shared ? "Applications" : "the Applications folder in your home folder"
    NSApp.setActivationPolicy(.regular)
    NSApp.activate(ignoringOtherApps: true)
    func say(_ words: String) -> NSAlert {
        let alert = NSAlert()
        alert.messageText = words
        alert.informativeText = place == nil ? "" : "Then open it from there."
        if place != nil { alert.addButton(withTitle: "Show me") }  // (else macOS's own OK)
        // (macOS does not let one opened from an image come forward: it would stand behind the Finder's window, seen by nobody)
        alert.window.level = .floating
        (alert.window as? NSPanel)?.hidesOnDeactivate = false
        DispatchQueue.main.async { alert.window.orderFrontRegardless() }
        alert.runModal()
        return alert
    }
    guard let place else { _ = say("After a restart, open Viventium AI from its disk image again."); return }
    let said = say("Drag Viventium AI into \(folder)")
    if let older {
        said.buttons.first?.isEnabled = false  // (it stays in sight, pressed, while the older one goes)
        said.window.orderFrontRegardless()
        let gone = quits(older)
        said.window.orderOut(nil)
        if !gone { _ = say("Quit Viventium AI, then drag this one into \(folder)") }
    }
    // (macOS can run it from a place it lends: the image is then the volume that holds this same build)
    let image = (FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys: nil) ?? []).first {
        $0.path != "/" && infoOf($0.appendingPathComponent(app.lastPathComponent)) != nil
            && buildOf($0.appendingPathComponent(app.lastPathComponent)) == buildOf(app)
    }
    if !shared {
        try? FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        NSWorkspace.shared.open(place)
    }
    NSWorkspace.shared.open(image ?? app.deletingLastPathComponent())
}

/// Said to the copy opened, with the number of the one that opened it: it waits until that one has gone, so it is the first
/// copy with its window first, and it settles no further. (macOS can lend one that lies in Applications too, until it was moved
/// by hand: it would open itself without end)
let settledMark = "VX_SETTLED"
let laidMark = "VX_LAID"  // (when the copy that laid this one into Applications began: Opening)

/// macOS opens that copy, a program of its own beside this one. Whether it did.
func openCopy(_ app: URL) -> Bool {
    let how = NSWorkspace.OpenConfiguration(), answered = DispatchSemaphore(value: 0)
    var opened = false
    how.createsNewApplicationInstance = true
    how.environment = [settledMark: "\(getpid())", laidMark: "\(processStarted(getpid())?.timeIntervalSince1970 ?? 0)"]
    NSWorkspace.shared.openApplication(at: app, configuration: how) { copy, _ in
        opened = copy != nil
        answered.signal()
    }
    _ = answered.wait(timeout: .now() + 30)
    return opened
}

/// A clean Quit also ends the login job. Only the next Finder open may wake that same
/// installed job. Its first keep receipt follows registration of the open observer.
func resumeStoppedKeeper() -> Bool {
    let label = "ai.viventium-light.package.keep"
    let file = home.appendingPathComponent("Library/LaunchAgents/\(label).plist")
    guard packaged, instance != "dev", here("stopped"), here(".first-ready"), !here(".first-run"),
          !needsRuntimeAdoption(at: installed, source: appSource),
          let exe = Bundle.main.executablePath,
          (try? file.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true,
          let job = NSDictionary(contentsOf: file), job["Label"] as? String == label,
          job["Program"] == nil, let given = job["ProgramArguments"] as? [String], let named = given.first,
          // (the login file names a script with the app's name, which becomes this program: vx autostart plist)
          named == exe || (try? String(contentsOfFile: named, encoding: .utf8)).map({ $0.hasPrefix("#!/bin/sh\n") && $0.hasSuffix("\nexec \"\(exe)\" \"$@\"\n") }) == true,
          Array(given.dropFirst()) == [root, "--keep"] else { return false }
    let task = Process(), output = Pipe()
    task.executableURL = URL(fileURLWithPath: "/bin/launchctl")
    task.arguments = ["kickstart", "-p", "gui/\(getuid())/\(label)"]  // never replace a running job
    task.standardOutput = output
    task.standardError = FileHandle.nullDevice
    do { try task.run() } catch { return false }
    let deadline = ProcessInfo.processInfo.systemUptime + 3
    while task.isRunning && ProcessInfo.processInfo.systemUptime < deadline { usleep(20_000) }
    guard !task.isRunning, task.terminationStatus == 0,
          let pid = pid_t(String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
              .trimmingCharacters(in: .whitespacesAndNewlines)), pid > 1 else { return false }
    repeat {
        let receipt = readJSON(keptFile.path)
        if receipt["pid"] as? Int == Int(pid), receipt["root"] as? String == root, receipt["source"] as? String == appSource,
           let at = receipt["at"] as? Int, let owner = copy(pid), owner.keeper, owner.root == standardRoot(root),
           at >= Int(owner.started.timeIntervalSince1970), processProgram(pid) == exe, !runsOtherProgram(pid) {
            return true
        }
        usleep(40_000)
    } while ProcessInfo.processInfo.systemUptime < deadline
    return false  // disabled, unloaded or no confirmed owner: keep the normal Finder path
}

/// A copy that is not the keeper gives the mark to its installation's keeper, once nothing of its own is open.
func handsOver(keeping: Bool, busy: Bool, others: [Copy]) -> Bool {
    !keeping && !busy && others.contains { $0.keeper }
}

/// An old build ended: a plain signal, never its Quit (Quit stops her: ./vx down). Waited for, then made sure.
func endCopy(_ pid: pid_t) {
    kill(pid, SIGTERM)
    for _ in 0..<30 where kill(pid, 0) == 0 { usleep(100_000) }
    if kill(pid, 0) == 0 { kill(pid, SIGKILL) }
}

/// She is opened again as soon as this copy has left (a minute at most), by macOS itself, as a click on her icon does it.
/// An update may go in as this copy leaves: then once the updater's own program has ended too, as in opensAgain.
func opensOnceGone(_ pid: pid_t = getpid(), _ app: String = Bundle.main.bundlePath, _ id: String = Bundle.main.bundleIdentifier ?? "") {
    let watch = Process()
    watch.executableURL = URL(fileURLWithPath: "/bin/sh")
    watch.arguments = ["-c", """
        i=0; while kill -0 $1 2>/dev/null; do i=$((i+1)); [ $i -lt 600 ] || exit; sleep 0.1; done
        i=0; while pgrep -qU "$(id -u),0" -f "Autoupdate $3 "; do i=$((i+1)); [ $i -lt 600 ] || exit; sleep 1; done
        exec open "$2"
        """, "sh", String(pid), app, id]
    do { try watch.run(); note("opened while she was leaving: she opens again") }
    catch { note("opened while she was leaving, and nothing opens her again (\(error.localizedDescription))") }
}

/// She is open again after an update, whatever became of it. The updater asks macOS to open her once the one copy it
/// waits for has gone: any other copy still leaving gets that open and is gone too, and an update that fails at its last
/// step opens nothing. She stayed closed, marked resting (a restart had opened her beside the login copy). So this waits
/// outside the app until the updater's own program has ended (it runs as root where an administrator had to allow it).
/// Then, while no copy came back to take the mark: 30 s for one that starts slowly, and longer, 3 minutes at most, while
/// one is still leaving; with none left, she is opened.
func opensAgain() {
    let watch = Process()
    watch.executableURL = URL(fileURLWithPath: "/bin/sh")
    watch.arguments = ["-c", """
        i=0; while pgrep -qU "$(id -u),0" -f "Autoupdate $2 "; do i=$((i+1)); [ $i -lt 600 ] || exit; sleep 1; done
        i=0; while [ -e "$3" ] && [ $i -lt 180 ]; do i=$((i+1)); sleep 1
          [ $i -lt 30 ] || pgrep -qU "$(id -u)" -f "^$1/Contents/MacOS/" || { open -g "$1"; exit; }
        done
        """, "sh", Bundle.main.bundlePath, Bundle.main.bundleIdentifier ?? "", updateMarker.path]
    do { try watch.run() } catch { note("Update: nothing watches that she opens again (\(error.localizedDescription))") }
}

// -- The panel under her mark --

/// What she is doing, as the panel needs it.
enum Now { case ready, connected, starting, resting, blocked, silent, recovery }

/// The panel's controls, built for one moment: her voice modes (Talk, Quiet, Listen); where she runs; her page,
/// Telegram (with a bot), Settings, Quit. Text only when the moment needs it: the first time, a title of three words;
/// while she is not ready, a word for what she is doing; a dimmed place clicked, the sign-ins that open it.
struct Control {
    let name: String, glyph: String, on: Bool, dim: Bool, say: String, act: String
    var dot: NSColor? = nil  // (a voice mode's own dot, in its corner: the legend of the dot on her mark)
    var explanation: String {
        if act.hasPrefix("place:") {
            let descriptions = ["place:local": "Run everything locally: maximum privacy, works fully offline",
                                "place:hybrid": "Hybrid: a good balance of privacy, speed and intelligence",
                                "place:cloud": "Use online cloud AI", "place:small-8": "Use online AI, by voice or typing",
                                "place:small-16": "Hybrid: a good balance of privacy, speed and intelligence",
                                "place:small-24": "Hybrid: a good balance of privacy, speed and intelligence"]
            let what = descriptions[act] ?? "Switch to \(name)"
            return dim && !say.isEmpty ? "\(what) · \(say)" : what
        }
        switch act {
        case "ears": return "Talk by voice"  // (what it is; whether it is on, the control shows)
        case "wing": return "Talk only when spoken to"  // (what it is; whether it is on, the control shows)
        case "listen": return "Listen but don't talk"  // (what it is; whether it is on, the control shows)
        case "page": return name == "Start" ? "Start Viventium AI" : "Open the conversation"
        case "telegram": return "Open your Telegram conversation"
        case "life": return "Open your Life folder"
        case "settings": return "Open Settings"
        case "doctor": return "Check what needs repair"
        case "report": return "Save a report in Downloads"
        case "quit": return "Turn off"
        default: return name
        }
    }
}

// Her voice modes on the Mac: each has its dot, orange for On (a regular talk), white for Quiet, dark
// grey for Listen; no dot is chat only (she neither listens nor talks). The three sit under a divider named Voice.
let voiceActs = ["ears", "wing", "listen"]
let voiceDots: [String: NSColor] = ["ears": .systemOrange, "wing": .white, "listen": hex(0x2e3138)]

/// The voice mode on now ("ears" for On, "wing", "listen"), or nil for chat only: her ears off is chat only, whatever
/// mode is kept for the next call.
func voiceMode(ears: Bool, mode: String) -> String? {
    !ears ? nil : mode == "wing" ? "wing" : mode == "listen" ? "listen" : "ears"
}

/// The voice mode on now, from her open conversations' own status (core/live.py conversation: her agent writes it and
/// refreshes it every 20 s): fresh ones whose agent still runs; ears on in any whose microphone is on this Mac (`here`:
/// her page here or her voice in this menu bar, never his phone's; a status written before `here` existed reads as
/// here), in the mode of the latest of those (never a newer quiet one's, or his phone's). None open: nil.
func liveVoice() -> String? {
    guard let talks = openConversations() else { return nil }
    var latest: (t: Double, mode: String)?
    for said in talks where said["ears"] as? Bool == true && said["here"] as? Bool != false {
        let t = said["t"] as? Double ?? 0
        if latest == nil || t > latest!.t { latest = (t, said["mode"] as? String ?? "talk") }
    }
    return voiceMode(ears: latest != nil, mode: latest?.mode ?? "talk")
}

/// Her open conversations' own status, fresh ones whose agent still runs (nil: none was ever open here).
func openConversations() -> [[String: Any]]? {
    let folder = ownPath("state/core/conversations")
    guard let names = try? FileManager.default.contentsOfDirectory(atPath: folder) else { return nil }
    var talks: [[String: Any]] = []
    for name in names where name.hasSuffix(".json") {
        let path = "\(folder)/\(name)"
        guard let at = (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date,
              Date().timeIntervalSince(at) <= 60 else { continue }
        let said = readJSON(path)
        guard said["room"] is String else { continue }
        if let pid = said["pid"] as? Int, pid > 0, kill(pid_t(pid), 0) != 0, errno == ESRCH { continue }
        talks.append(said)
    }
    return talks
}

/// Somebody talks with her now: a call is on, here or on the phone, and a word of either side was kept in the last two
/// minutes (core/relationship.py), or she speaks at this moment: hers are kept once she has said them all, and a story takes
/// longer than that (core/live.py speaking; the microphone turned off meanwhile, she still ends it); or the microphone went
/// on in these two minutes, for a first sentence is kept only once it is over (core/live.py acted). Talk left on where
/// nobody speaks is no talk.
func talkedJustNow() -> Bool {
    let talks = openConversations() ?? []
    if talks.contains(where: { $0["speaking"] as? Bool == true }) { return true }
    let calls = talks.filter { $0["call"] as? Bool == true }
    let now = Date().timeIntervalSince1970
    if calls.contains(where: { now - ($0["acted"] as? Double ?? 0) < 120 }) { return true }
    guard !calls.isEmpty,
          let said = (try? FileManager.default.attributesOfItem(atPath: ownPath("state/core/conversation.jsonl")))?[.modificationDate] as? Date
    else { return false }
    return Date().timeIntervalSince(said) < 120
}

/// His page's calls in conversations on this Mac, by room (her ears on his page here): his microphone on there, and
/// seen quiet. A room with no status now (her agent starting again) is in neither. A status from before `whose` reads
/// as core/live.this_mac reads it: no `here` is this Mac's.
func pageMicsHere() -> (on: Set<String>, quiet: Set<String>) {
    var on = Set<String>(), quiet = Set<String>()
    for said in openConversations() ?? [] {
        let whose = said["whose"] as? String ?? ((said["here"] as? Bool ?? true) ? "page" : "")
        guard whose == "page", let room = said["room"] as? String else { continue }
        if said["ears"] as? Bool == true { on.insert(room) } else { quiet.insert(room) }
    }
    return (on, quiet)
}

/// A call on his phone has her voice (a call whose microphone is not this Mac's): a voice mode tapped here does not
/// take it over, and the panel says so in one line (onPhoneLine; call/mac_voice.py PHONE).
func voiceOnPhone() -> Bool {
    (openConversations() ?? []).contains { $0["call"] as? Bool == true && $0["here"] as? Bool == false }
}

let onPhoneLine = "The voice is on your phone call."

/// Her voice here once his newer choice is in another conversation (a call there, or his microphone on): the program
/// ends at its own next look (call/mac_voice.py MOVED, this line). This app looks too, every voiceLook while the
/// program is in its room; still running voiceGrace after this app first saw that, the program is stuck (one whose
/// loop hung runs none of its own ends) and this app ends it whole. Look and grace stay well under core/live.py
/// VOICE_WAIT, so the call his newer choice began starts only once this microphone has gone (check OV5).
let movedLine = "The voice moved to another conversation."
let voiceLook: TimeInterval = 0.25
let voiceGrace: TimeInterval = 2.0

/// Her voice here's program ended whole (SIGKILL), with what it runs: a program asked to end and still running, or
/// stuck once his newer choice is elsewhere. Nothing when it has gone.
func cutVoice(_ run: Process, why: String) {
    guard run.isRunning else { return }
    note("her voice here: \(why); ended whole")
    let pid = run.processIdentifier
    kill(getpgid(pid) == pid ? -pid : pid, SIGKILL)
}

/// A voice mode tapped before this build's one moment has asked for the microphone: held, said in the panel's line.
let heldLine = "The voice starts once the microphone is allowed."

extension Bar {
    /// The phone line said only while it is true: gone at the next two-second look once his phone's call has ended.
    func phoneLineStillTrue() {
        guard told == onPhoneLine, !voiceOnPhone() else { return }
        told = ""
        if popover.isShown { draw() }
    }
}

// Her voice in this menu bar, with no page open: call/mac_voice.py (`./vx voice`), this app's own child, so macOS asks
// for the microphone once, for this app by name, with this app's sentence (NSMicrophoneUsageDescription). It starts
// only on a click on a voice mode, and only once macOS allows the microphone; it ends on chat only, on Quit, with this
// app, and by itself (call/mac_voice.py says when).
import AVFoundation
import CoreAudio
import AudioToolbox

// Audio packets are appended on the input queue. A final read on the main
// thread drains that queue, even when its last notification is still pending.
final class NoteSamples: @unchecked Sendable {
    private let queue = DispatchQueue(label: "note.samples")
    private var bytes = Data(), first: Double?
    private var device: AudioQueueRef?
    private var running = false
    #if os(macOS)
    private var selected: String?
    var current: Bool { selected != nil && selected == AVCaptureDevice.default(for: .audio)?.uniqueID }
    #endif
    var notify: (@MainActor () -> Void)?

    func prepare() -> Bool {
        var shape = AudioStreamBasicDescription(mSampleRate: 24000, mFormatID: kAudioFormatLinearPCM,
            mFormatFlags: kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked,
            mBytesPerPacket: 2, mFramesPerPacket: 1, mBytesPerFrame: 2, mChannelsPerFrame: 1, mBitsPerChannel: 16, mReserved: 0)
        var created: AudioQueueRef?
        let status = AudioQueueNewInputWithDispatchQueue(&created, &shape, 0, queue) { [weak self] input, buffer, time, _, _ in
            let size = Int(buffer.pointee.mAudioDataByteSize)
            if let self, size > 0 {
                if self.bytes.isEmpty, time.pointee.mFlags.contains(.hostTimeValid) {
                    let at = AVAudioTime.seconds(forHostTime: time.pointee.mHostTime)
                    let age = AVAudioTime.seconds(forHostTime: mach_absolute_time()) - at
                    if age >= 0 && age < 5 { self.first = (Date().timeIntervalSince1970 - age) * 1000 }
                }
                self.bytes.append(buffer.pointee.mAudioData.assumingMemoryBound(to: UInt8.self), count: size)
                DispatchQueue.main.async { [weak self] in self?.notify?() }
            }
            AudioQueueEnqueueBuffer(input, buffer, 0, nil)
        }
        guard status == noErr, let input = created else { return false }
        device = input
        #if os(macOS)
        // Pin this take. Unplugging a headset must not silently open a room microphone.
        guard let uid = AVCaptureDevice.default(for: .audio)?.uniqueID else { stop(); return false }
        var choice: CFString = uid as CFString
        let pinned = withUnsafePointer(to: &choice) {
            AudioQueueSetProperty(input, kAudioQueueProperty_CurrentDevice, $0, UInt32(MemoryLayout<CFString>.size))
        }
        guard pinned == noErr else { stop(); return false }
        selected = uid
        #endif
        for _ in 0..<4 {
            var block: AudioQueueBufferRef?
            guard AudioQueueAllocateBuffer(input, 960, &block) == noErr, let block,
                  AudioQueueEnqueueBuffer(input, block, 0, nil) == noErr else { stop(); return false }
        }
        return true
    }
    func start() -> Bool {
        guard let device, !running, AudioQueueStart(device, nil) == noErr else { return false }
        running = true
        return true
    }
    func take(final: Bool = false) -> (Data, Double?)? {
        queue.sync {
            guard final || bytes.count >= 1920 else { return nil }
            defer { bytes = Data(); first = nil }
            return (bytes, first)
        }
    }
    @discardableResult func stop() -> Bool {
        notify = nil
        guard let device else { return false }
        let stopped = !running || AudioQueueStop(device, true) == noErr
        let disposed = AudioQueueDispose(device, true) == noErr
        self.device = nil
        running = false
        return stopped && disposed
    }
    deinit { if let device { AudioQueueDispose(device, true) } }
}


let microphoneSettings = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone")!

/// What macOS says of this app's microphone: "allowed", "ask" (never asked) or "refused". Reading it never asks.
func microphoneNow() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: return "allowed"
    case .notDetermined: return "ask"
    default: return "refused"
    }
}

/// Whether any program takes sound from a microphone now, as macOS lists it (a call in another app too). Reading it opens none.
func microphoneTaken() -> Bool {
    func read(_ of: AudioObjectID, _ what: AudioObjectPropertySelector, _ into: inout [UInt32]) -> Bool {
        var at = AudioObjectPropertyAddress(mSelector: what, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size = UInt32(0)
        guard AudioObjectGetPropertyDataSize(of, &at, 0, nil, &size) == noErr else { return false }
        into = [UInt32](repeating: 0, count: Int(size) / 4)
        return AudioObjectGetPropertyData(of, &at, 0, nil, &size, &into) == noErr
    }
    var programs = [UInt32](), on = [UInt32](), pid = [UInt32]()
    guard read(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyProcessObjectList, &programs) else { return true }
    // (this app's own reading of what is said at an opening, OpeningWords, is no other program's)
    return programs.contains { read($0, kAudioProcessPropertyIsRunningInput, &on) && on.first ?? 0 != 0
        && !(OpeningWords.reading && read($0, kAudioProcessPropertyPID, &pid) && Int32(bitPattern: pid.first ?? 0) == getpid()) }
}

/// The microphone for what is said at an opening (OpeningWords), read as her page's would be: 24 kHz, one channel, 16 bit,
/// each piece on the main thread with the moment the last of it was said (openingClock). Only where macOS allows it already:
/// this never asks. Its sound stays in memory; nil where it cannot be read.
@MainActor func openingMicrophone(_ give: @escaping @MainActor (Data, TimeInterval) -> Void, for words: OpeningWords, input: String?) -> (() -> Void)? {
    guard microphoneNow() == "allowed" else { return nil }
    let reading = OpeningReading(give)
    guard reading.start(input) else { return nil }
    words.inputs = { [weak reading] in
        guard let reading, !reading.switched, let id = reading.reads else { return nil }
        return (id, OpeningReading.devices)
    }
    return { reading.stop() }
}
/// One capture session reads the selected or default microphone in the form asked of it, and goes on across a change of that
/// microphone's own rate or channels, as her page opening the same microphone with echo cancelling may make them: nothing is
/// closed and opened again there (an AVAudioEngine stops by itself then, and what was said until it opened again was lost). A
/// headset coming or going makes another microphone the default: the same session takes that one in its place. A pause in
/// what it gives goes in the log, in milliseconds by the microphone's own clock (what is said in it reaches nobody).
final class OpeningReading: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate, @unchecked Sendable {
    private let session = AVCaptureSession(), output = AVCaptureAudioDataOutput()
    private let control = DispatchQueue(label: "opening words: session"), pieces = DispatchQueue(label: "opening words: sound")
    private let give: @MainActor (Data, TimeInterval) -> Void
    // (main thread alone: still reading; the microphone it reads; where its last sound ended; since when it reads another one;
    // starts again after an error; what to undo)
    private(set) var reads: String?, switched = false
    private var pinned = false
    private var on = true, heardTo: TimeInterval?, anew: TimeInterval?, again = 0, shapeTold = false
    private var asked = openingClock()  // (when its reading was asked for: its first sound is said in the log from here)
    private var undo: [() -> Void] = []
    init(_ give: @escaping @MainActor (Data, TimeInterval) -> Void) { self.give = give }

    @MainActor static var devices: [(id: String, name: String)] {
        AVCaptureDevice.DiscoverySession(deviceTypes: [.microphone, .external], mediaType: .audio, position: .unspecified)
            .devices.filter { $0.isConnected }.map { ($0.uniqueID, $0.localizedName) }
    }
    @MainActor func start(_ name: String?) -> Bool {
        asked = openingClock()
        output.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: OpeningWords.rate, AVNumberOfChannelsKey: 1,
                                AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false,
                                AVLinearPCMIsNonInterleaved: false]
        output.setSampleBufferDelegate(self, queue: pieces)
        let device: AVCaptureDevice?
        if let name {
            guard let id = OpeningWords.onlyInput(name, among: Self.devices) else { return false }
            device = AVCaptureDevice(uniqueID: id)
            pinned = true
        } else {
            device = AVCaptureDevice.default(for: .audio)
        }
        guard let device, let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input), session.canAddOutput(output) else { return false }
        session.addInput(input)
        session.addOutput(output)
        reads = device.uniqueID
        // (another default microphone: a headset coming or going, or another one picked in System Settings; one gone)
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultInputDevice, mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        let other: AudioObjectPropertyListenerBlock = { [weak self] _, _ in MainActor.assumeIsolated { self?.follow() } }
        if AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, .main, other) == noErr {
            undo.append { AudioObjectRemovePropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, .main, other) }
        }
        let gone = NotificationCenter.default.addObserver(forName: AVCaptureDevice.wasDisconnectedNotification, object: nil, queue: .main) { [weak self] event in
            let lost = (event.object as? AVCaptureDevice)?.uniqueID
            MainActor.assumeIsolated {
                if lost == self?.reads { self?.switched = true }
                self?.follow()
            }
        }
        let failed = NotificationCenter.default.addObserver(forName: AVCaptureSession.runtimeErrorNotification, object: session, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.follow(failed: true) }
        }
        undo.append { NotificationCenter.default.removeObserver(gone); NotificationCenter.default.removeObserver(failed) }
        control.async { self.session.startRunning() }
        return true
    }
    @MainActor func stop() {
        guard on else { return }
        on = false
        undo.forEach { $0() }
        undo = []
        control.async {
            self.output.setSampleBufferDelegate(nil, queue: nil)
            self.session.stopRunning()
        }
    }
    /// The default microphone now, in place of the one it read, in the same running session; or the session again after an
    /// error, three times at most. None there any more: it gives no more sound, and what was said is let go (OpeningWords).
    @MainActor private func follow(failed: Bool = false) {
        guard on, let device = pinned ? reads.flatMap({ AVCaptureDevice(uniqueID: $0) }) : AVCaptureDevice.default(for: .audio),
              failed ? again < 3 : device.uniqueID != reads else { return }
        again += failed ? 1 : 0
        let id = device.uniqueID
        if id != reads { switched = true }
        (reads, anew) = (id, openingClock())
        control.async {
            if let device = AVCaptureDevice(uniqueID: id), let input = try? AVCaptureDeviceInput(device: device),
               !self.session.inputs.contains(where: { ($0 as? AVCaptureDeviceInput)?.device.uniqueID == id }) {
                self.session.beginConfiguration()
                self.session.inputs.forEach { self.session.removeInput($0) }
                if self.session.canAddInput(input) { self.session.addInput(input) }
                self.session.commitConfiguration()
            }
            if !self.session.isRunning { self.session.startRunning() }
        }
    }
    func captureOutput(_ output: AVCaptureOutput, didOutput buffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        let piece = openingPiece(buffer, on: session.synchronizationClock)
        DispatchQueue.main.async { MainActor.assumeIsolated { self.heard(piece) } }
    }
    @MainActor private func heard(_ piece: (sound: Data, began: TimeInterval, at: TimeInterval)?) {
        guard on else { return }
        guard let piece else {
            if !shapeTold { note("window: the microphone's sound came in another form than asked, and none of it is kept") }
            shapeTold = true
            return
        }
        // (a pause between two pieces, by the microphone's own clock; and the first piece behind another microphone taken)
        let gap = heardTo.map { max(piece.began - $0, 0) } ?? 0, ms = Int((gap * 1000).rounded())
        if heardTo == nil { note("window: the microphone's first sound came \(max(Int(((piece.began - asked) * 1000).rounded()), 0)) ms after it was asked for") }
        if let since = anew, piece.began >= since {
            anew = nil
            note("window: the microphone opened again after \(ms) ms")
        } else if gap > 0.02 { note("window: the microphone gave nothing for \(ms) ms") }
        heardTo = max(heardTo ?? piece.at, piece.at)
        give(piece.sound, piece.at)
    }
}
/// One piece of sound as the capture session gives it, in the form OpeningWords keeps (24 kHz, one channel, 16 bit), with the
/// moments its first and last sound were said by openingClock; nil in any other form.
func openingPiece(_ buffer: CMSampleBuffer, on clock: CMClock?) -> (sound: Data, began: TimeInterval, at: TimeInterval)? {
    guard let form = CMSampleBufferGetFormatDescription(buffer), let shape = CMAudioFormatDescriptionGetStreamBasicDescription(form)?.pointee,
          shape.mFormatID == kAudioFormatLinearPCM, shape.mSampleRate == OpeningWords.rate, shape.mChannelsPerFrame == 1,
          shape.mBitsPerChannel == 16, shape.mFormatFlags & kAudioFormatFlagIsFloat == 0, shape.mFormatFlags & kAudioFormatFlagIsBigEndian == 0,
          shape.mFormatFlags & kAudioFormatFlagIsNonInterleaved == 0, let block = CMSampleBufferGetDataBuffer(buffer) else { return nil }
    let length = CMBlockBufferGetDataLength(block), frames = CMSampleBufferGetNumSamples(buffer)
    guard length > 0, length == frames * 2 else { return nil }
    var sound = Data(count: length)
    guard sound.withUnsafeMutableBytes({ CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: length, destination: $0.baseAddress!) })
            == kCMBlockBufferNoErr else { return nil }
    let long = Double(frames) / OpeningWords.rate, host = CMClockGetHostTimeClock()
    let stamp = CMSyncConvertTime(CMSampleBufferGetPresentationTimeStamp(buffer), from: clock ?? host, to: host)
    let began = stamp.isValid ? stamp.seconds : openingClock() - long
    return (sound, began, began + long)
}
/// The clock of those moments: the microphone's own.
func openingClock() -> TimeInterval { AVAudioTime.seconds(forHostTime: mach_absolute_time()) }

/// macOS's own question for this app's microphone (asked once; after that it answers at once), answered on the main thread.
func askMicrophone(_ done: @escaping (Bool) -> Void) {
    AVCaptureDevice.requestAccess(for: .audio) { yes in DispatchQueue.main.async { done(yes) } }
}

struct VoiceAccess {
    var now = microphoneNow
    var ask = askMicrophone

    /// (--act: macOS is never asked; VX_MICROPHONE says what it would say, VX_MICROPHONE_ANSWER "yes" its answer,
    /// "held" none yet)
    static func forCheck() -> VoiceAccess {
        let env = ProcessInfo.processInfo.environment
        var said = env["VX_MICROPHONE"] ?? "allowed"
        return VoiceAccess(now: { said }, ask: { done in
            print("microphone asked")
            guard env["VX_MICROPHONE_ANSWER"] != "held" else { return }  // ("held": no answer yet)
            said = env["VX_MICROPHONE_ANSWER"] == "yes" ? "allowed" : "refused"
            done(said == "allowed")
        })
    }
}

/// A new build's first start (an update or a rebuild: macOS forgets what it allowed the build before): what this app
/// uses is asked for there and then, in one moment, not days later at a click. Each part a seam: a check asks nothing.
struct CatchUpAccess {
    var build = { Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "" }
    var microphone = microphoneNow
    var askForMicrophone: (@escaping (Bool) -> Void) -> Void = askMicrophone
    /// For video notes, once the microphone is allowed: asked here, or macOS's question ends the first one as it is held.
    /// Only on a Mac that has a camera, looked for off the window's thread.
    var askForCamera: (@escaping () -> Void) -> Void = { done in
        guard AVCaptureDevice.authorizationStatus(for: .video) == .notDetermined else { return done() }
        DispatchQueue.global(qos: .userInitiated).async {
            guard AVCaptureDevice.default(for: .video) != nil else { return DispatchQueue.main.async(execute: done) }
            AVCaptureDevice.requestAccess(for: .video) { _ in DispatchQueue.main.async(execute: done) }
        }
    }
    /// A checkout may itself live in Documents. Packaged copies check the person's folders
    /// once at setup, alongside installation, never on a timer or on every new build.
    var folders: (@escaping () -> Void) -> Void = { done in
        guard !packaged else { return done() }
        DispatchQueue.global(qos: .utility).async {
            for name in contextFolders {
                _ = try? FileManager.default.contentsOfDirectory(atPath: home.appendingPathComponent(name).path)
            }
            DispatchQueue.main.async { done() }
        }
    }
}

func controls(_ now: Now, _ look: Look, bot: Bool) -> (her: [Control], places: [Control], small: [Control]) {
    if now == .recovery {
        return ([], [], [
            Control(name: "Settings", glyph: "gearshape", on: false, dim: false, say: "", act: "settings"),
            Control(name: "Doctor", glyph: "stethoscope", on: false, dim: false, say: "", act: "doctor"),
            reportControl,
            Control(name: "Turn off", glyph: "power", on: false, dim: false, say: "", act: "quit"),
        ])
    }
    let voice = voiceMode(ears: now == .ready && look.ears, mode: look.mode)  // (one lit at most: the mode on now)
    let her: [Control] = [
        // (Talk is a live voice; the ear is Listen, where she only listens)
        look.voiceAvailable ? Control(name: "Talk", glyph: "waveform", on: voice == "ears", dim: false, say: "", act: "ears", dot: voiceDots["ears"]) : nil,
        look.voiceAvailable ? Control(name: "Quiet", glyph: "bird", on: voice == "wing", dim: false, say: "", act: "wing", dot: voiceDots["wing"]) : nil,
        look.voiceAvailable ? Control(name: "Listen", glyph: "ear", on: voice == "listen", dim: false, say: "", act: "listen",
                                      dot: voiceDots["listen"]) : nil,
    ].compactMap { $0 }
    let marks = ["local": "lock.laptopcomputer", "hybrid": "hybrid", "cloud": "cloud",
                 "small-8": "cloud", "small-16": "hybrid", "small-24": "hybrid"]
    let places = look.places.map {
        Control(name: $0.need.isEmpty ? $0.name : "\($0.name) · \($0.say)", glyph: marks[$0.id] ?? "circle", on: $0.id == look.profile,
                dim: !$0.need.isEmpty, say: $0.say, act: "place:\($0.id)")
    }
    let small: [Control] = [
        Control(name: now == .resting || now == .silent ? "Start" : "Conversation", glyph: now == .resting || now == .silent ? "play.fill" : "bubble.left",
                on: false, dim: false, say: "", act: "page"),
        bot && now == .ready ? Control(name: "Telegram", glyph: "paperplane", on: false, dim: false, say: "", act: "telegram") : nil,
        Control(name: "Life folder", glyph: "folder", on: false, dim: false, say: "", act: "life"),
        Control(name: "Settings", glyph: "gearshape", on: false, dim: false, say: "", act: "settings"),
        now == .silent ? reportControl : nil,
        Control(name: "Turn off", glyph: "power", on: false, dim: false, say: "", act: "quit"),
    ].compactMap { $0 }
    return (her, places, small)
}
let reportControl = Control(name: "Save a report", glyph: "square.and.arrow.down", on: false, dim: false, say: "", act: "report")  // (only while something is wrong)

/// The one line the panel writes, only when the moment needs it ("" when she is ready and nothing waits).
func stateLine(_ now: Now, _ look: Look) -> String {
    switch now {
    case .blocked: return "macOS is not letting Viventium AI start"
    case .starting: return "Starting"
    case .resting: return "Resting"
    case .connected: return "ChatGPT connected. Waiting for the first answer."
    case .silent: return look.mindFailure.isEmpty ? "Viventium AI's mind is not answering" : look.mindFailure
    case .recovery: return look.recoveryReason
    case .ready where !look.mindFailure.isEmpty: return look.mindFailure  // (there, and refused by its provider: her page says it too)
    case .ready: break
    }
    switch look.applying {
    case "restarting": return "Switching"
    case "waiting" where look.waitingFor == "call": return "Switches after this call"
    case "waiting" where look.waitingFor == "work": return "Switches when the work is done"
    case "failed": return look.why
    default: return ""
    }
}

/// A label's cell that sets its lines in the middle of its height.
final class MiddleCell: NSTextFieldCell {
    override func titleRect(forBounds rect: NSRect) -> NSRect {
        var title = super.titleRect(forBounds: rect)
        let high = cellSize(forBounds: NSRect(x: 0, y: 0, width: rect.width, height: .greatestFiniteMagnitude)).height
        title.origin.y += max(0, (title.height - high) / 2)
        title.size.height = min(high, title.height)
        return title
    }
    override func drawInterior(withFrame frame: NSRect, in view: NSView) {
        super.drawInterior(withFrame: titleRect(forBounds: frame), in: view)
    }
}

final class Panel: NSView {
    let stack = NSStackView()
    var act: ((String) -> Void)?
    let caption: NSTextField = {
        let made = NSTextField(wrappingLabelWithString: "")
        let cell = MiddleCell(textCell: "")
        cell.wraps = true
        cell.lineBreakMode = .byWordWrapping
        made.cell = cell
        return made
    }()
    weak var hoverOwner: NSView?
    weak var heading: NSView?  // (the Voice line: the name of what is pointed at takes its place, so no line is kept empty)

    func explain(_ owner: NSView, _ text: String?) {
        if let text {
            hoverOwner = owner
            caption.stringValue = text
            heading?.alphaValue = 0
        } else if hoverOwner === owner {
            clearExplanation()
        }
    }

    func clearExplanation() {
        hoverOwner = nil
        caption.stringValue = ""
        heading?.alphaValue = 1
    }

    override init(frame: NSRect) {
        super.init(frame: frame)
        caption.font = face(12)
        caption.textColor = soft
        caption.alignment = .center
        caption.isSelectable = false
        caption.translatesAutoresizingMaskIntoConstraints = false
        caption.widthAnchor.constraint(equalToConstant: 212).isActive = true
        caption.heightAnchor.constraint(equalToConstant: 32).isActive = true
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 14
        stack.edgeInsets = NSEdgeInsets(top: 18, left: 16, bottom: 14, right: 16)
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([stack.leadingAnchor.constraint(equalTo: leadingAnchor), stack.trailingAnchor.constraint(equalTo: trailingAnchor),
                                     stack.topAnchor.constraint(equalTo: topAnchor), stack.bottomAnchor.constraint(equalTo: bottomAnchor),
                                     widthAnchor.constraint(equalToConstant: 244)])
    }
    required init?(coder: NSCoder) { nil }

    /// Built again for this moment. `note`: why a change did not happen;
    /// `signIns`: a dimmed place was clicked, its sign-ins (and which are signed in).
    func show(_ now: Now, _ look: Look, note: String = "", signIns: [(id: String, on: Bool)] = [],
              bot: Bool = false, highlight: String? = nil, microphone: Bool = false) {
        clearExplanation()
        stack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        caption.removeFromSuperview()
        heading = nil
        let said = note.isEmpty ? stateLine(now, look) : note
        if !said.isEmpty {  // (the name stays whole on one line, never "Viventium" at a line's end and "AI" on the next)
            stack.addArrangedSubview(label(said.replacingOccurrences(of: " AI", with: "\u{00A0}AI"), size: 12, color: soft, wide: 212))
        }
        if microphone && now != .blocked {  // (a voice mode chosen while macOS refuses the microphone: its one way there)
            let allow = Pill("Allow the microphone", logo: nil, button: true) { [weak self] in self?.act?("microphone") }
            allow.hoverChanged = { [weak self] in self?.explain($0, $1) }
            stack.addArrangedSubview(allow)
        }
        if now == .blocked {
            let allow = Pill(allowWords(), logo: nil, button: true) { [weak self] in self?.act?("privacy") }
            allow.hoverChanged = { [weak self] in self?.explain($0, $1) }
            stack.addArrangedSubview(allow)
        } else {
            let (her, places, small) = controls(now, look, bot: bot)
            let disc = { (c: Control, quiet: Bool) -> Disc in
                let made = Disc(c.name, glyph: c.glyph, side: quiet ? 30 : 44, quiet: quiet) { [weak self] in self?.act?(c.act) }
                made.explanation = c.explanation
                made.hoverChanged = { [weak self] in self?.explain($0, $1) }
                made.on = c.on
                made.dim = c.dim
                made.highlighted = highlight?.split(separator: ",").contains { $0 == c.act } ?? false
                made.dot = c.dot
                return made
            }
            // (hugs: macOS alone may draw this row as wide as the menu, its discs at the left)
            let voice = her.filter { voiceActs.contains($0.act) }, rest = her.filter { !voiceActs.contains($0.act) }
            if !voice.isEmpty {
                let line = divider("Voice")
                stack.addArrangedSubview(line)
                stack.setCustomSpacing(12, after: line)
                stack.addArrangedSubview(row(voice.map { disc($0, false) }, hugs: true))
                heading = line
            }
            if !rest.isEmpty { stack.addArrangedSubview(row(rest.map { disc($0, false) }, hugs: true)) }
            if look.read && !places.isEmpty { stack.addArrangedSubview(row(places.map { disc($0, false) }, hugs: true)) }
            if !look.read && now != .recovery {  // (where she runs is asked as the panel opens: its room is kept, so nothing jumps)
                let room = NSView()
                room.heightAnchor.constraint(equalToConstant: 44).isActive = true
                stack.addArrangedSubview(room)
            }
            if !signIns.isEmpty {
                stack.addArrangedSubview(row(signIns.map { plan in
                    let pill = Pill(planNames[plan.id] ?? plan.id, logo: planMarks[plan.id]) { [weak self] in self?.act?("signin:\(plan.id)") }
                    pill.on = plan.on
                    pill.explanation = plan.on ? "\(pill.title) is connected" : "Sign in to \(pill.title)"
                    pill.hoverChanged = { [weak self] in self?.explain($0, $1) }
                    return pill
                }, spacing: 8, hugs: true))
            }
            stack.addArrangedSubview(row(small.map { disc($0, true) }, spacing: 8, hugs: true))
        }
        if let heading {
            addSubview(caption)
            NSLayoutConstraint.activate([caption.centerXAnchor.constraint(equalTo: centerXAnchor),
                                         caption.centerYAnchor.constraint(equalTo: heading.centerYAnchor)])
        } else {
            stack.addArrangedSubview(caption)
        }
        layoutSubtreeIfNeeded()
        // Refresh replaces the controls. Restore the caption under a stationary pointer.
        if let window, window.isVisible {
            let point = convert(window.mouseLocationOutsideOfEventStream, from: nil)
            if let disc = hitTest(point) as? Disc { disc.hovering = true }
            if let pill = hitTest(point) as? Pill { pill.hovering = true }
        }
    }
}

// -- The window: what is happening while she starts or sets up, in a few words --

/// Browser preferences can show installation, never a working connection.
enum SetupBrowser {
    static let chrome = ReportBrowser.chrome, edge = ReportBrowser.edge
    static let claude = ReportBrowser.claude, chat = ReportBrowser.chat, edgeChat = ReportBrowser.edgeChat
    static let browsers = ReportBrowser.browsers

    static func store(_ product: String, preferred: String, installed: (String) -> Bool) -> (String, String?, URL)? {
        guard ["openai", "anthropic"].contains(product) else { return nil }
        let choices = browsers.prefix(product == "openai" ? 5 : browsers.count)
        guard installed(preferred) else { return nil }
        let id = preferred, path = choices.first(where: { $0.0 == preferred })?.1
        let link = product == "anthropic" ? "https://chromewebstore.google.com/detail/claude/\(claude)"
            : id == edge ? "https://microsoftedge.microsoft.com/addons/detail/\(edgeChat)" : "https://chromewebstore.google.com/detail/chatgpt/\(chat)"
        return (id, path, URL(string: link)!)
    }

    enum ExtensionState {
        case missing, off, unverified, unsupported
        var guidance: String? {
            switch self {
            case .missing: return "Optional. Lets jobs use your browser."
            case .off: return "Optional. Turn on browser extension."
            case .unverified: return nil
            case .unsupported: return "Optional. For jobs in Chrome or Edge."
            }
        }
    }

    static func extensionState(_ product: String, at root: URL) -> ExtensionState? {
        func read(_ file: URL) throws -> [String:Any] {
            guard FileManager.default.fileExists(atPath: file.path) else { return [:] }
            return try JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String:Any] ?? [:]
        }
        do {
            let profiles = try read(root.appendingPathComponent("Local State"))["profile"] as? [String:Any]
            let name = profiles?["last_used"] as? String ?? (profiles?["last_active_profiles"] as? [String])?.first
            var profile = root
            if let name {
                guard !name.isEmpty, !name.contains("/"), name != ".", name != ".." else { return nil }
                profile.appendPathComponent(name)
            } else if FileManager.default.fileExists(atPath: root.appendingPathComponent("Default").path) {
                profile.appendPathComponent("Default")
            }
            var ids = Set(product == "anthropic" ? [claude] : [chat, edgeChat])
            var state = ExtensionState.missing
            for file in ["Secure Preferences", "Preferences"] {
                let extensions = try read(profile.appendingPathComponent(file))["extensions"] as? [String:Any]
                guard let settings = extensions?["settings"] as? [String:[String:Any]] else { continue }
                for id in ids {
                    guard let entry = settings[id] else { continue }
                    ids.remove(id) // Secure Preferences wins over a stale copy.
                    let reasons = entry["disable_reasons"]
                    if (entry["state"] as? Int ?? 1) == 1, (reasons as? Int ?? 0) == 0,
                       (reasons as? [Any] ?? []).isEmpty, entry["state"] != nil || entry["manifest"] != nil { return .unverified }
                    state = .off
                }
                if ids.isEmpty { break }
            }
            return state
        } catch { return nil }
    }

    static func eligible(_ rows: [SetupAccount]) -> [String] {
        guard !rows.contains(where: { $0.signingIn == true }) else { return [] }
        return rows.filter { ["anthropic", "openai"].contains($0.id) && $0.signedIn == true &&
            $0.disabled != true && $0.checking != true && $0.setupCheck?.browser == true }.map(\.id)
    }

    static func claim(_ mark: URL, stillOn: () -> Bool) -> Bool {
        stillOn() && (try? Data().write(to: mark, options: .withoutOverwriting)) != nil
    }

    static func offer(_ products: [String], requested: Bool, checked: @escaping (String, ExtensionState) -> Void,
                      finished: @escaping (Bool) -> Void, stillOn: @escaping (String) -> Bool) {
        let workspace = NSWorkspace.shared
        DispatchQueue.global(qos: .utility).async {
            let folder = URL(fileURLWithPath: logs)
            for product in products {
                let mark = folder.appendingPathComponent(".browser-" + product)
                let offered = FileManager.default.fileExists(atPath: mark.path)
                guard let (app, path, store) = destination(product) else { continue }
                let state: ExtensionState
                if let path {
                    guard let found = extensionState(product, at: home.appendingPathComponent("Library/Application Support/\(path)")) else { continue }
                    state = found
                } else { state = .unsupported }
                if state == .unverified || (!requested && offered) {
                    DispatchQueue.main.async { checked(product, state) }
                    continue
                }
                // A model check can take a minute. Re-read switches without launching another check.
                guard let fresh = setupAccounts(vx(["setup-accounts"]).said.data(using: .utf8)),
                      eligible(fresh).contains(product) else { continue }
                DispatchQueue.main.async {
                    guard requested ? stillOn(product) : claim(mark, stillOn: { stillOn(product) }) else { return finished(false) }
                    workspace.open([store], withApplicationAt: app, configuration: NSWorkspace.OpenConfiguration()) { _, error in
                        DispatchQueue.main.async {
                            if error != nil && !requested { try? FileManager.default.removeItem(at: mark) }
                            else { checked(product, state) }
                            finished(error == nil)
                        }
                    }
                }
                return  // One page at a time. The next account's page follows when they come back.
            }
            DispatchQueue.main.async { finished(false) }
        }
    }

    static func destination(_ product: String) -> (URL, String?, URL)? {
        let workspace = NSWorkspace.shared
        guard let preferred = workspace.urlForApplication(toOpen: URL(string: "https://example.invalid")!).flatMap({ Bundle(url: $0)?.bundleIdentifier }) else { return nil }
        guard let (id, path, link) = store(product, preferred: preferred, installed: { workspace.urlForApplication(withBundleIdentifier: $0) != nil }),
              let app = workspace.urlForApplication(withBundleIdentifier: id) else { return nil }
        return (app, path, link)
    }

    static func openExtension(_ url: URL) -> Bool {
        guard let product = ["openai", "anthropic"].first(where: {
            store($0, preferred: chrome, installed: { _ in true })?.2 == url
        }), let (app, _, link) = destination(product) else { return false }
        NSWorkspace.shared.open([link], withApplicationAt: app, configuration: NSWorkspace.OpenConfiguration()) { _, _ in }
        return true
    }
}

/// One moment of her start: busy or stopped with its one way forward.
struct SetupAccount: Decodable, Equatable {
    struct Check: Decodable, Equatable {
        let what: String
        let sentence: String
        let action: String
        let done: Bool
        let pending: Bool?
        let browser: Bool?
    }
    var setupCheck: Check?
    var setupGuide: Bool?
    var chatIssue: String?
    let id: String
    let product: String
    let mark: String
    let connect: String
    let key: String
    let background: Bool
    var installed: Bool?
    var signedIn: Bool?
    var needsLogin: Bool?  // A saved registration was rejected. Offer a new login and keep paid keys on hold.
    var keySaved: Bool?
    var keyChosen: Bool?  // (that key was typed or pressed here in this setup: the person's choice, as settings setup_mind takes it)
    var signingIn: Bool?
    var codeFilled: Bool?  // (its page asks for a code that stands there already: settings CODE_FILLED, setupHeading)
    var outcome: String?
    var roles: String?
    var privacy: String?
    var use: AccountLine?  // (a subscription this Mac's tools can sign in to: its switch, as Settings has it)
    var carriesMind: Bool?  // (her mind can run on it: a key, or a sign-in a mind option needs)
    var disabled: Bool?
    var staysOn: Bool?  // (its press off could only be refused here: settings setup_accounts; no switch, Settings changes it)
    var checking: Bool?
    var checkDelayed: Bool?  // (set locally after an unanswered account check)
    var talks: Bool?  // (her chat is set to it)
    var wasOn: Bool?  // (set locally while that check lasts: it was on for her chat at the last look that could tell)
    var unsure: Bool?  // (nobody knows yet whether it is signed in: a program still to come that this Mac has used before,
                       // settings setup_accounts; or set locally, drawn before any look could tell)
    var planName: String?
    var via: String?  // The connected plan's underlying tool, when shared with a task row.
    var mind: String?

    var canCancel: Bool { signingIn == true && (mind == connect || (connect == "claude" && ownTool)) }
    /// Its own program is not on this Mac yet (a look said so): a Connect pressed meanwhile gets it (getProgram).
    var lacksProgram: Bool { installed == false && use != nil && mind != connect }
    /// Claude Code and Codex: their own tool waits for the browser, with no word and no end of its own.
    var ownTool: Bool { installed == true && use != nil && mind != connect }

    var pressedHere: Bool { pressedAt != nil }
    var pressedAt: Date? {
        [id, via ?? ""].compactMap { (try? FileManager.default.attributesOfItem(atPath: "\(logs)/.first-pressed-\($0)"))?[.modificationDate] as? Date }.max()
    }
    var canStartChat: Bool { onForChat && checking != true }
    /// ...or was on at the last look that could tell (wasOn): one that came back without an answer switches nobody off.
    var onForChat: Bool {
        signedIn == true && disabled != true && signingIn != true && (checking == true ? wasOn == true : carriesMind ?? !background)
    }

    /// What the last look said of it, in one word, for the log of each start of setup ("hers": her chat is set to it).
    var looked: String {
        disabled == true ? "off" : signingIn == true ? "signing-in" : checking == true ? (wasOn == true ? "no-answer,was-on" : "no-answer")
            : signedIn != true ? (keySaved == true ? "key" : signedIn == nil ? "not-looked" : "not-connected") : (canStartChat || background ? "on" : "cannot-chat") + (talks == true ? ",hers" : "")
    }

    // A temporarily unavailable chat account still belongs beside the other chat choices.
    var isChatPlan: Bool { carriesMind == true || !background }

    /// A chat account that is not on yet: its row and its Connect are there however many others are on already.
    var staysInView: Bool { isChatPlan && signedIn != true && disabled != true }

    var holdsKey: Bool {
        isChatPlan && disabled != true && (waitingForPlan || needsLogin == true || (signedIn == true && !canStartChat))
    }

    // A first-use opt-out stops provider discovery. Keep its switch available without claiming a sign-in.
    var setupSwitchable: Bool {
        use != nil && (signedIn == true || (disabled == true && use?.line == "mind"))
    }

    /// Signed in here, and that plan cannot carry her chat (its limit, or no model of hers in it): the row says so and offers
    /// another account. Only where the sign-in is the app's own.
    var stuck: Bool {
        signedIn == true && carriesMind == false && !background && mind == connect
            && disabled != true && checking != true && signingIn != true
    }

    var planNotice: String? {
        if disabled == true { return setupSwitchable ? nil : "Off in Settings" }
        if stuck { return nil }  // (said under the name: setupDetail)
        if signedIn == true && !background && carriesMind == false { return roles ?? "Unavailable" }
        return nil
    }

    var waitingForPlan: Bool {
        signingIn == true || (checking == true && disabled != true)
    }

    /// One thing from the sign-in's start to its end: what the person does. The page's address comes behind these words, and
    /// then it opens by itself. (While the press still waits its row says ProgramWait.coming)
    var connectionProgress: String { "Finish in browser" }
}

/// How getting the program goes that a pressed Connect waits for (vx subscriptions NAME --get, whose exits are
/// core/downloads.py's).
struct ProgramWait {
    var id: String?
    let token = UUID()  // (an answer that comes after its press was taken back finds another one here)
    var run: Process?
    var atWork = false, tries = 0, again: TimeInterval = 0, began: TimeInterval = 0
    var says = ""  // (what stopped it: room only the person can make, or a try that failed)
    static let coming = "Opens in browser"  // (its row meanwhile: no page is open yet, and this one opens by itself)

    /// A try that goes on for a while is past what stopped the last one: whether its row says something else now.
    mutating func goesOn(at now: TimeInterval) -> Bool {
        guard atWork, !says.isEmpty, now - began > 10 else { return false }
        says = ""
        return true
    }

    /// One try ended: nil when it is here or is tried again by itself, else why it cannot be had.
    mutating func ended(_ code: Int, at now: TimeInterval) -> String? {
        run = nil
        atWork = false
        if ![0, 28].contains(code) { tries += 1 }  // (room is the person's to make, however long that takes)
        let next: TimeInterval
        switch code {
        case 0: (says, next) = ("", 5)  // (here: the look that follows says so)
        case 28: (says, next) = ("Needs 10 GB free", 10)
        case 75: (says, next) = ("", 60)  // (its server asked for a pause)
        case 65, 80: return "The download could not be verified."
        case 69, 76, 77: return "The download is not available now. Try again later."
        case 74: return "The download could not be saved."
        case 78: return "Its program could not start."
        default: (says, next) = ("Trying again", [1, 5, 10][min(tries, 3) - 1])  // (another try is ours, never theirs)
        }
        // (one end for the whole wait. What came down so far stays, and Retry goes on from there)
        if tries >= 8 { return "The download is not available now. Try again later." }
        again = now + next
        return nil
    }
}

struct AccountLine: Decodable, Hashable {
    let id: String
    let line: String
}

func setupAccounts(_ data: Data?) -> [SetupAccount]? {
    guard let data else { return nil }
    return try? JSONDecoder().decode([SetupAccount].self, from: data)
}

/// The voice as setup's window shows it: the ones that can speak right now, from Settings' own list, and which one does
/// (settings/service.py setup_voice).
struct SetupVoice: Decodable, Equatable {
    struct One: Decodable, Equatable {
        let id: String, voice: String  // (its row in Settings, and which of that row's voices)
        let name: String, says: String
        let by: String  // (whose: they stand together)
        let sample: String  // (its recording on this Mac; "": made as it is played for the first time)
        var on: Bool
        var press: String { "voice:\(id):\(voice)" }
    }
    var voices: [One]
    var now: One? { voices.first { $0.on } }
}

/// One look of setup's window: the accounts, and the voice that speaks on them. Before her own Python is here, the accounts alone:
/// the voice is still to come then.
struct SetupLook: Decodable {
    let accounts: [SetupAccount], voice: SetupVoice?
    var voiceComes: Bool?
}
func setupLook(_ data: Data?) -> SetupLook? {
    if let data, let look = try? JSONDecoder().decode(SetupLook.self, from: data) { return look }
    return setupAccounts(data).map { SetupLook(accounts: $0, voice: nil, voiceComes: true) }
}

/// A saved key or a signed-in subscription that can handle conversation on this Mac.
func setupHasChatAccount(_ accounts: [SetupAccount]) -> Bool {
    accounts.contains { $0.canStartChat } ||
        // (a key chosen here waits for no plan that is off, at its limit or cannot chat; only for a sign-in still open)
        (accounts.contains { $0.keySaved == true && $0.keyChosen == true } && !accounts.contains { $0.signingIn == true }) ||
        (accounts.contains { $0.keySaved == true } && !accounts.contains {
            $0.holdsKey || ($0.isChatPlan && (($0.disabled == true && $0.setupSwitchable)
                || ($0.signedIn != true && !($0.outcome ?? "").isEmpty)))
        })
}

/// The sign-in the Workers of a connected chat plan still need: a program of the same company that has said it is signed out,
/// or is still to come and was never used on this Mac (its press gets it at once, as every Connect's does: getProgram).
/// Its one button stands on that plan's own row, and it has no second row until it is signed in (setupRows).
func setupJobs(_ account: SetupAccount, _ accounts: [SetupAccount]) -> SetupAccount? {
    guard account.canStartChat, !account.background, !account.mark.isEmpty else { return nil }
    return accounts.first {
        $0.background && $0.mark == account.mark && $0.installed != nil && $0.signedIn != true && $0.disabled != true
            && $0.unsure != true
    }
}

/// Keep the initial check quiet. A saved plan, a recovery action or an explicit choice takes priority.
/// Keep the catalog order stable. A task-only account is always available under +.
func setupRows(_ every: [SetupAccount], checked: Bool, more: Bool, busy: Set<String>, elapsed: Bool = true)
    -> (rows: [SetupAccount], plus: Bool, plain: Bool, discovering: Bool) {
    let onItsPlan = Set(every.compactMap { setupJobs($0, every)?.id })
    let accounts = every.filter { !onItsPlan.contains($0.id) }
    guard !more, !accounts.isEmpty else { return (accounts, false, false, false) }
    let active = { (row: SetupAccount) in
        busy.contains(row.id) || row.signingIn == true || row.checkDelayed == true || row.needsLogin == true
    }
    let ready = checked && setupHasChatAccount(accounts)
    if !ready {
        let choices = accounts.filter { $0.isChatPlan } + accounts.filter { !$0.isChatPlan && active($0) }
        let checking = choices.filter { $0.waitingForPlan }
        if checked && !elapsed && busy.isEmpty && !checking.isEmpty &&
            !choices.contains(where: { active($0) || ($0.signedIn == true && !$0.waitingForPlan) || $0.disabled == true || $0.keySaved == true }) {
            return (checking, true, true, true)
        }
        return (choices, true, true, false)
    }
    let linked = Set(accounts.compactMap { $0.via })
    // (one that is on for tasks is not asked for again for chat, beside its own row)
    let onForTasks = Set(accounts.filter { !$0.isChatPlan && $0.signedIn == true && !$0.mark.isEmpty }.map(\.mark))
    let rows = accounts.filter { row in
        active(row) || (row.staysInView && !onForTasks.contains(row.mark)) || ((row.isChatPlan || !linked.contains(row.connect)) &&
            (row.signedIn == true || row.setupSwitchable || row.keySaved == true || row.waitingForPlan))
    }
    // (+ still holds the others' API keys where the only row left out stands on its plan's own)
    let keys = !onItsPlan.isEmpty && rows.contains { $0.staysInView && !$0.key.isEmpty }
    return (rows, rows.count < accounts.count || keys, false, false)
}

/// + was pressed and shows more than the list without it: pressed again, it folds that.
func setupFolds(_ accounts: [SetupAccount], checked: Bool, busy: Set<String>) -> Bool {
    let fewer = setupRows(accounts, checked: checked, more: false, busy: busy)
    return fewer.plus && (!fewer.plain || fewer.rows.count < accounts.count)
}

/// A row shown plain (`setupRows`): one still to connect, in the window that asks for her first AI.
func setupPlain(_ account: SetupAccount, _ plain: Bool) -> Bool {
    plain && account.signedIn != true && account.needsLogin != true && account.keySaved != true
}

/// The accounts as the window draws them. A look that could not tell (a slow Keychain, a program that answers late) changes
/// nothing a person sees: a row nobody pressed stays as it was `last` drawn. What may start her, open a page or use a
/// saved key reads the accounts themselves, where such a row is still `checking`.
func setupDrawn(_ accounts: [SetupAccount], last: [String: SetupAccount] = [:], pressed: Set<String> = []) -> [SetupAccount] {
    accounts.map { now in
        guard now.checking == true, now.disabled != true, now.signingIn != true, !pressed.contains(now.id) else { return now }
        let known = last[now.id].flatMap { $0.disabled == true ? nil : $0 }
        var row = known ?? now  // (the first drawing, or its switch just turned on: as that look says it)
        if known == nil { row.unsure = true }
        row.keySaved = now.keySaved
        row.checking = nil
        row.checkDelayed = nil
        return row
    }
}

/// The first look is automatic. Ask for a connection only once it is needed.
func setupHeading(_ accounts: [SetupAccount], looking: Bool, local: Bool, checked: Bool, coming: Set<String> = []) -> (String, String) {
    if looking {  // (what it looks for, by name)
        let names = accounts.filter(\.isChatPlan).map(\.product)
        return ("Welcome to Viventium AI", names.count < 2 ? "Checking this Mac…"
            : "Checking this Mac for \(names.dropLast().joined(separator: ", ")) and \(names[names.count - 1])…")
    }
    // (a page that asks for the code "shown in your terminal": what is left to do there, said as soon as that page is on its way,
    // since it covers this window; a press that still waits has none yet. Not with another company's page open too: which one
    // asks for a code nobody could tell)
    let pages = accounts.filter { $0.signingIn == true || coming.contains($0.id) }
    let there = !pages.isEmpty && pages.allSatisfy { $0.codeFilled == true } ? "The code is filled in already. Press Continue there." : nil
    if accounts.contains(where: { $0.signingIn == true }) {
        return ("Finish signing in", there ?? "")  // (where: on the account's own row, connectionProgress)
    }
    if checked && setupHasChatAccount(accounts) { return ("Your AI accounts", there ?? "Add more anytime in Settings.") }
    if accounts.contains(where: { $0.isChatPlan && $0.signedIn == true && $0.disabled != true && !$0.waitingForPlan }) {
        return ("Your AI accounts", there ?? (local ? "Use this Mac or choose another plan." : "Choose another plan for chat."))
    }
    // (someone with no account yet gets one on its page. The same words on every size of Mac)
    return ("Connect your AI", there ?? (local ? "Optional." : "One is enough. Sign in or get a plan."))
}
/// The other accounts and the keys, one click away: its name, as Settings has it.
let setupMoreWords = "More choices", setupFewerWords = "Fewer choices"
/// The one button on a connected chat plan's row whose Workers need a sign-in of their own, as in Settings.
let setupJobsWords = "Sign in for Workers"
let anotherAccountWords = "Another account"  // (signed in, and that plan cannot carry her chat: SetupAccount.stuck)

/// How long the setup window waits for this Mac's first look before it shows chat choices.
let setupLookMost: TimeInterval = 10
/// How long a Connect pressed early is kept once no start is getting its program, or while the program is here and does
/// not answer yet (its first answer took 25 s on a slow Mac).
let setupPressMost: TimeInterval = 60

/// A row's switch: a subscription found signed in on this Mac has one, on unless turned off in Settings; none where its
/// press could only be refused (`staysOn`), and the row says it is in use as a subscription.
func setupSwitch(_ account: SetupAccount) -> Bool? {
    account.setupSwitchable && account.staysOn != true ? account.disabled != true : nil
}

/// A row's few words under its name: in the first setup, why it is on where nobody pressed for it (`connect` marks each
/// press); else its plan ("Max"), or that it is connected where a press here did it, nothing once it is in use otherwise;
/// else its part, else that it is for longer jobs.
func setupDetail(_ account: SetupAccount, showSignedIn: Bool = true) -> String? {
    if account.stuck { return account.roles ?? "Unavailable" }
    if account.disabled != true, let issue = account.chatIssue, account.setupCheck?.action != "retry" { return issue }
    if account.disabled != true, let check = account.setupCheck {
        if !check.sentence.isEmpty && (showSignedIn || !check.done) { return check.sentence }
        return !showSignedIn ? nil : account.talks == true ? "Chat uses this plan." : "Signed in"
    }
    let used = account.signedIn == true && account.use != nil && (!account.isChatPlan || account.carriesMind == true || account.disabled == true)
    let pressed = account.pressedHere
    if used && account.disabled != true && !pressed && !here(".first-ready") { return "Already signed in on this Mac" }
    if let plan = account.planName { return plan }
    if account.planNotice != nil { return nil }
    if used { return pressed && account.disabled != true && !here(".first-ready") ? "Connected" : nil }
    return account.roles ?? (!account.isChatPlan && account.keySaved != true ? "For longer jobs" : nil)
}

enum Installer: String {
    case tools

    var bundleID: String {
        switch self {
        case .tools: return "com.apple.installer"
        }
    }
}

/// How the accounts step stands: it is the person's, with Done, until they press that; then her page opens as soon as she
/// is ready. (`none`: no first setup, as where a sign-in was lost later.)
enum AccountsStep { case none, open, done }

enum Moment: Equatable {
    case opening, starting, accounts, chip, privacy
    case installing(Installer, retry: Bool)
    case disk(need: Int)
    case offline(left: Int)
    case downloadRetry(part: String, next: Date)
    case downloadWait(next: Date)
    case mind(said: String, again: Bool)
    case manualUpdate, pageBuild
    case moving(said: String)
    case failed(said: String)
    case recovery(said: String)
    case recoverySettings(said: String, copies: [RestoreCopy])
    case recoveryDoctor(said: String)
    case repairing(said: String)

    var didNotStart: Bool {
        switch self {
        case .failed, .mind: return true
        default: return false
        }
    }
}

struct RestoreCopy: Decodable, Equatable {
    let name: String
    let made: String
}

func words(_ moment: Moment) -> (title: String, detail: String?) {
    switch moment {
    case .opening, .starting: return ("", nil)
    case .accounts: return ("Connect your AI", nil)  // (its line: setupHeading)
    case .installing(.tools, false): return ("Installing system tools", "Continue in macOS Installer.")
    case .installing(.tools, true): return ("System tools still needed", nil)
    case .disk(let need): return ("Not enough space", "Free up \(max(1, need - freeGB())) GB. Viventium AI goes on by itself.")
    case .chip: return ("Viventium AI needs Apple silicon", "This Mac has an Intel processor. A Mac with M1 or later works.")
    case .offline: return ("Viventium AI cannot reach the internet",
                           "Check your Wi-Fi sign-in, VPN, proxy or network filter while Viventium AI retries.")
    case .downloadWait(let next): return ("Waiting for the download service", "It asked for a pause. Viventium AI goes on by itself at "
                                          + "\(DateFormatter.localizedString(from: next, dateStyle: .none, timeStyle: .short)).")
    case .downloadRetry(let part, _): return (part.isEmpty ? "Finishing setup" : "Getting \(part)", nil)
    case .mind(let said, _): return ("Viventium AI’s mind did not answer", said.isEmpty ? nil : said)
    case .pageBuild: return ("Chat could not open", "Download Viventium AI again.")
    case .manualUpdate: return ("", "Install the new version from its download.")
    case .moving(let said): return ("Updating Viventium AI",
                                    said.isEmpty ? "Your conversations and settings stay on this Mac. This takes a few minutes." : said)
    case .failed(let said): return ("Viventium AI did not start", said.isEmpty ? "Setup could not finish. Try again." : said)
    case .recovery(let said): return ("Restore needs help", said)
    case .recoverySettings(let said, _): return ("Settings · Backups", said)
    case .recoveryDoctor(let said): return ("Doctor · Restore paused", said)
    case .repairing(let said): return (said, nil)
    case .privacy: return ("macOS is not letting Viventium AI open its folder", ownFolder() != nil ? nil
                           : "Allow Viventium AI in System Settings, Privacy and Security, Files and Folders.")
    }
}

/// A button under a finger stands until its press is taken: a press goes to the very button it began on, and the setup
/// window builds its buttons anew at every change. (AppKit's own mouseDown comes back before the finger is up.)
enum Finger {
    static var down = { NSEvent.pressedMouseButtons & 1 == 1 }
    private static var seen = -1.0, waiting = false

    /// Whether the window may be drawn now. If not, `again` is asked for once the finger is up and its press has arrived.
    static func free(again: @escaping () -> Void) -> Bool {
        let now = ProcessInfo.processInfo.systemUptime
        if down() { seen = now }
        guard now - seen < 0.2 else { return true }
        if !waiting {
            waiting = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { waiting = false; again() }
        }
        return false
    }
    static func taken() { seen = -1 }  // (what was pressed answers at once)
}

final class ActionButton: NSButton {
    private let run: () -> Void

    init(_ title: String, primary: Bool = false, quiet: Bool = false, symbol: String? = nil, compact: Bool = false, run: @escaping () -> Void) {
        self.run = run
        super.init(frame: .zero)
        self.title = title
        target = self
        action = #selector(pressed)
        isBordered = false
        attributedTitle = NSAttributedString(string: title, attributes: [
            .font: face(compact ? 12 : 13, .medium),
            .foregroundColor: primary ? NSColor.black : quiet ? soft : NSColor.white,
        ])
        if let symbol {
            image = glyph(symbol, size: title.isEmpty ? 11 : 9)
            imagePosition = title.isEmpty ? .imageOnly : .imageTrailing
            imageHugsTitle = true
            contentTintColor = quiet ? soft : .white
        }
        wantsLayer = true
        layer?.cornerRadius = 14
        layer?.backgroundColor = primary ? NSColor(white: 0.96, alpha: 1).cgColor : nil
        translatesAutoresizingMaskIntoConstraints = false
        widthAnchor.constraint(equalToConstant: intrinsicContentSize.width + (compact ? 2 : 24)).isActive = true
        heightAnchor.constraint(equalToConstant: compact ? 19 : 29).isActive = true
    }
    required init?(coder: NSCoder) { nil }
    @objc private func pressed() { Finger.taken(); run() }
}

/// One account's switch in the setup window: on, it is in use.
final class UseSwitch: NSSwitch {
    private let run: (Bool) -> Void
    override var state: NSControl.StateValue { didSet { needsDisplay = true } }
    override var wantsUpdateLayer: Bool { false }

    override func layout() {
        super.layout()
        subviews.forEach { $0.isHidden = true }  // Keep the native switch's tracking, draw its face here.
    }
    override func draw(_ dirty: NSRect) {
        let on = state == .on, radius = bounds.height / 2
        (on ? onFill : offFill).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: radius, yRadius: radius).fill()
        let x = on ? bounds.maxX - bounds.height : bounds.minX
        let knob = NSRect(x: x, y: 0, width: bounds.height, height: bounds.height).insetBy(dx: 3, dy: 3)
        (on ? onInk : soft).setFill()
        NSBezierPath(ovalIn: knob).fill()
        guard window?.firstResponder === self else { return }
        // (Tab stands here: macOS drew its frame round the face this one replaces)
        let here = NSBezierPath(roundedRect: bounds.insetBy(dx: 1.5, dy: 1.5), xRadius: radius - 1.5, yRadius: radius - 1.5)
        here.lineWidth = 1.5
        (on ? onInk : soft).setStroke()
        here.stroke()
    }
    override func becomeFirstResponder() -> Bool { needsDisplay = true; return super.becomeFirstResponder() }
    override func resignFirstResponder() -> Bool { needsDisplay = true; return super.resignFirstResponder() }

    init(on: Bool, run: @escaping (Bool) -> Void) {
        self.run = run
        super.init(frame: .zero)
        state = on ? .on : .off
        target = self
        action = #selector(flipped)
    }
    required init?(coder: NSCoder) { nil }
    @objc private func flipped() { Finger.taken(); run(state == .on) }
}

/// A voice's recording, played on a press and never by itself. `ended` once it has run out.
final class Recording: NSObject, NSSoundDelegate {
    private let sound: NSSound, ended: () -> Void

    init?(_ file: String, ended: @escaping () -> Void) {
        guard let sound = NSSound(contentsOfFile: file, byReference: true) else { return nil }
        (self.sound, self.ended) = (sound, ended)
        super.init()
        sound.delegate = self
        guard sound.play() else { return nil }
    }
    func stop() { sound.delegate = nil; sound.stop() }
    func sound(_ sound: NSSound, didFinishPlaying: Bool) { ended() }
}

final class Face: NSView {
    let stack = NSStackView()
    private var fraction: CGFloat = 0
    private var progressTimer: Timer?
    private var showProgress = false
    var act: ((String) -> Void)?
    var submitKey: ((String, String) -> Void)?
    var getting: (id: String?, says: String) = (nil, "")  // (only that program's row says what stopped it)
    var savingKeys = Set<String>()  // (a key on its way: its row says so in its buttons' place)
    var extensions = [String:SetupBrowser.ExtensionState]()
    var comingPages: Set<String> = []  // (a Connect whose page is on its way to the browser: setupHeading)
    var ownPage = ""  // (the Workers' sign-in that opened by itself: its plan stands connected, and the button keeps its words)
    var voiceComes = false  // (Done can stand already and the voice row is still to come: its place is kept)
    var voice: SetupVoice?, voiceSays = "", voicePlays = false  // (the voice row; what came of its last press, and whether its recording plays)
    var opens: (NSMenu, NSMenuItem?, NSView) -> Void = { menu, on, button in  // (as a Mac's own choice opens: the one that is on over its name)
        menu.popUp(positioning: on, at: NSPoint(x: 0, y: button.isFlipped ? 0 : button.bounds.maxY), in: button)
    }
    var switched = [AccountLine: Bool]()  // (a switch pressed and not seen saved yet: its row is drawn as pressed; Done and the title go by the last answer)
    private weak var voiceName: NSView?
    private var keyField: NSSecureTextField?
    private var keyName: String?
    private var drawn = [String: SetupAccount]()  // (each account as last drawn: setupDrawn)
    private var stoodOn = [String: Bool](), lights = [String: CFTimeInterval]()  // (whether its row last stood connected, and when its light began: greet)
    private var keyOffered = false

    override init(frame: NSRect) {
        super.init(frame: frame)
        appearance = NSAppearance(named: .darkAqua)
        wantsLayer = true
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 9
        stack.edgeInsets = NSEdgeInsets(top: 34, left: 25, bottom: 24, right: 25)
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: leadingAnchor), stack.trailingAnchor.constraint(equalTo: trailingAnchor),
            stack.topAnchor.constraint(equalTo: topAnchor), stack.bottomAnchor.constraint(equalTo: bottomAnchor),
            widthAnchor.constraint(equalToConstant: 460),
        ])
    }
    required init?(coder: NSCoder) { nil }

    func advance(_ target: CGFloat) {
        progressTimer?.invalidate()
        guard window != nil, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else {
            fraction = target
            needsDisplay = true
            return
        }
        let start = fraction
        let began = Date()
        progressTimer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { [weak self] timer in
            guard let self else { timer.invalidate(); return }
            let elapsed = min(1, Date().timeIntervalSince(began) / 0.28)
            self.fraction = start + (target - start) * (1 - pow(1 - elapsed, 2))
            self.needsDisplay = true
            if elapsed == 1 { timer.invalidate() }
        }
    }

    override func draw(_ dirtyRect: NSRect) {
        guard showProgress else { return }
        let track = NSRect(x: 20, y: 7, width: max(0, bounds.width - 40), height: 2)
        NSColor(white: 1, alpha: 0.1).setFill()
        NSBezierPath(roundedRect: track, xRadius: 1, yRadius: 1).fill()
        NSColor(white: 0.96, alpha: 0.82).setFill()
        var fill = track
        fill.size.width *= fraction
        NSBezierPath(roundedRect: fill, xRadius: 1, yRadius: 1).fill()
    }

    func show(_ moment: Moment, accounts: [SetupAccount] = [], local: Bool = false,
              pending: Set<String> = [], queued: Set<String> = [], errors: [String: String] = [:], key: String? = nil,
              waiting: Bool = false, checked: Bool = false, more: Bool = false, looking: Bool = false,
              openingConversation: Bool = false, openingLine: String = "", step: AccountsStep = .none, ready: Bool = false,
              waitsFor: String? = nil, refusedKey: String? = nil, justDone: Bool = false) {
        let unread = accounts.contains { $0.waitingForPlan }
        let accounts = setupDrawn(accounts, last: drawn, pressed: pending)
        if moment == .accounts && !looking {
            for row in accounts where row.checking != true && row.signingIn != true { drawn[row.id] = row }
        }
        let sameField = key != nil && key == keyName
        if !sameField { keyField = nil }
        let typing = keyField?.currentEditor()?.selectedRange  // (drawn anew under somebody's fingers: they type on where they were)
        keyName = key
        stack.arrangedSubviews.forEach { stack.removeArrangedSubview($0); $0.removeFromSuperview() }
        let mark = MarkView()
        stack.addArrangedSubview(mark)
        stack.setCustomSpacing(12, after: mark)
        let busy = pending.union(errors.keys).union(accounts.filter { key != nil && $0.key == key }.map(\.id))
        let shown = setupRows(accounts, checked: checked, more: more, busy: busy)
        let searching = moment == .accounts && looking
        // (Done was pressed, or an account is on and her start goes on: the window says so until her page. What went wrong on
        // another row does not hide it; a sign-in still open, or a key being typed, comes first, unless Done came after it)
        let connected = checked && setupHasChatAccount(accounts)
        let movingOn = waiting && moment == .accounts && !searching && step != .open && waitsFor == nil && (step == .done
            || (connected || openingConversation) && (busy.isEmpty || (connected && pending.isEmpty && key == nil))
                && !accounts.contains { $0.signingIn == true })
        // (Done just pressed, or macOS asking something: the step stays as it stood, and Done alone is gone. Her window is there
        // in a moment as a rule)
        let saysSo = movingOn && !justDone
        // (as soon as someone can answer in chat, and always once she could open: nobody is held at a step without a way on)
        let offersDone = moment == .accounts && !searching && (waitsFor != nil || step == .open
            && (ready || (errors["setup"] == nil && checked && (connected || local))))
        var (title, detail) = words(moment)
        if moment == .opening {
            title = "Welcome to Viventium AI"  // (only where the app brings no list of accounts: firstPicture)
        } else if moment == .accounts {
            // (a sign-in is under way once it has started: the title says so once. While the press still waits, for a program,
            // a look or a question of macOS, there is nothing to finish yet)
            var pressed = accounts
            for i in pressed.indices where pending.contains(pressed[i].id) { pressed[i].signingIn = !queued.contains(pressed[i].id) }
            (title, detail) = setupHeading(pressed, looking: searching, local: local, checked: checked, coming: comingPages)
            if !searching && !local && pending.isEmpty && !pressed.contains(where: { $0.signingIn == true || $0.stuck }),
               pressed.contains(where: { $0.setupGuide == true || $0.setupCheck != nil }) {
                detail = connected ? "Viventium AI chooses who handles chat and jobs." : "Connect one plan for chat and jobs."
            }
            if saysSo {
                title = setupHasChatAccount(accounts) ? "Your AI accounts" : "Welcome to Viventium AI"
                detail = openingLine.isEmpty ? "Opening Viventium AI…" : openingLine
            } else if let waitsFor {
                detail = "Waiting for your \(waitsFor) sign-in."
            }
        }
        if !title.isEmpty { stack.addArrangedSubview(label(title, size: 23, weight: .semibold, wide: 380)) }
        if let detail, !detail.isEmpty {
            let width: CGFloat
            if case .downloadWait = moment { width = 260 } else { width = 380 }
            let line = label(detail, size: 13, color: soft, wide: width)
            if searching || saysSo || waitsFor != nil {
                let spinner = NSProgressIndicator()
                spinner.style = .spinning
                spinner.controlSize = .small
                spinner.sizeToFit()
                spinner.startAnimation(nil)
                stack.addArrangedSubview(row([spinner, line], spacing: 7))
            } else {
                stack.addArrangedSubview(line)
            }
        } else if moment == .accounts {  // (its room stays: no row moves as a sign-in begins or ends)
            let room = NSView()
            room.heightAnchor.constraint(equalToConstant: label("A", size: 13, color: soft, wide: 380).fittingSize.height).isActive = true
            stack.addArrangedSubview(room)
        }
        showProgress = waiting && moment != .accounts  // (a bar stood still beside Done; behind Done a wheel and a line say it)
        needsDisplay = true
        switch moment {
        case .accounts where looking: break  // (this Mac's first look still under way: no row yet)
        case .accounts:
            let list = NSStackView()
            list.orientation = .vertical
            list.alignment = .width
            list.spacing = 5
            list.widthAnchor.constraint(equalToConstant: 404).isActive = true
            for var account in shown.rows {
                let refused = account.id == refusedKey
                if refused { account.keySaved = nil }  // (it is no key she can use: another is typed over it)
                let jobs = setupJobs(account, accounts)
                list.addArrangedSubview(accountRow(account, pending: pending.contains(account.id), queued: queued.contains(account.id),
                                                   error: errors[account.id] ?? jobs.flatMap { errors[$0.id] },
                                                   plain: !refused && setupPlain(account, shown.plain || (shown.plus && account.staysInView)),
                                                   jobs: jobs, jobsPending: jobs.map { pending.contains($0.id) } ?? false,
                                                   jobsQueued: jobs.map { queued.contains($0.id) } ?? false))
                if !account.key.isEmpty && key == account.key && account.keySaved != true && !savingKeys.contains(account.key) {
                    list.addArrangedSubview(secureInput(account))
                }
            }
            // (pressed again, it folds what it showed)
            let folds = more && setupFolds(accounts, checked: checked, busy: busy)
            if shown.plus || folds {
                let plus = ActionButton(folds ? setupFewerWords : setupMoreWords, quiet: true) { [weak self] in self?.act?("more-accounts") }
                let line = row([NSView(), plus], spacing: 0)  // (its last letter under Connect's)
                line.edgeInsets = NSEdgeInsets(top: 0, left: 10, bottom: 0, right: 6)
                list.addArrangedSubview(line)
            }
            if local {
                list.addArrangedSubview(accountCell("This Mac", symbol: "laptopcomputer", detail: nil, controls: []))
            }
            // (with Done: whoever leaves it as it is has nothing to press)
            if step != .none, checked && (connected || local), let voice, let now = voice.now {
                list.addArrangedSubview(voiceRow(voice, now))
            } else if step != .none, checked && (connected || local), voiceComes {  // (else Done moved down under their pointer as it came)
                let room = NSView()
                room.heightAnchor.constraint(equalToConstant: 48).isActive = true
                list.addArrangedSubview(room)
            }
            if let message = errors["setup"] {
                list.addArrangedSubview(label(message, size: 12, color: soft, wide: 400))
                list.addArrangedSubview(ActionButton("Try again") { [weak self] in self?.act?("again") })
            } else if checked && !waiting && !ready && pending.isEmpty && key == nil && accounts.contains(where: { $0.keySaved == true })
                        && !accounts.contains(where: { $0.waitingForPlan || $0.canStartChat || $0.holdsKey }) && (keyOffered || !unread) {
                keyOffered = true  // (offered only once every plan has answered; a slow look later does not take it away)
                list.addArrangedSubview(ActionButton("Retry with saved API key (pay per use)", quiet: true) { [weak self] in self?.act?("saved-key") })
            }
            if let preceding = stack.arrangedSubviews.last { stack.setCustomSpacing(18, after: preceding) }
            stack.addArrangedSubview(list)
            if offersDone {
                action("Done", "done", onReturn: key == nil)  // (Return in a key's field saves that key)
            } else if movingOn && step == .done {  // (pressed: its place stays, and the window keeps its size until it goes)
                let room = NSView()
                room.heightAnchor.constraint(equalToConstant: 29).isActive = true
                stack.setCustomSpacing(16, after: list)
                stack.addArrangedSubview(room)
            }
        case .installing(let installer, true): action("Try again", installer.rawValue)
        case .failed, .offline(left: 0):
            action("Try again", "again")
            report()
        case .downloadRetry: action("Try again", "again")
        case .chip, .pageBuild: report()
        case .recovery:
            action("Choose backup", "settings")
            stack.addArrangedSubview(row([
                ActionButton("Try again", quiet: true) { [weak self] in self?.act?("again") },
                ActionButton("Doctor", quiet: true) { [weak self] in self?.act?("doctor") },
                reportButton(),
            ]))
        case .recoverySettings(_, let copies):
            if !copies.isEmpty {
                let picker = NSPopUpButton(frame: .zero, pullsDown: false)
                picker.setAccessibilityLabel("Backup to restore")
                picker.translatesAutoresizingMaskIntoConstraints = false
                picker.widthAnchor.constraint(equalToConstant: 380).isActive = true
                for (index, copy) in copies.enumerated() {
                    picker.addItem(withTitle: "\(copy.made) · \(index + 1)")
                    picker.lastItem?.representedObject = copy.name
                }
                stack.addArrangedSubview(picker)
                stack.addArrangedSubview(label("Current files are backed up first.", size: 12, color: soft, wide: 380))
                stack.addArrangedSubview(ActionButton("Restore backup", primary: true) { [weak self] in
                    if let name = picker.selectedItem?.representedObject as? String { self?.act?("restore:\(name)") }
                })
            } else {
                stack.addArrangedSubview(label("No checked backup is available. Keep the current files before repairing a backup.",
                                               size: 12, color: soft, wide: 380))
            }
            stack.addArrangedSubview(row([
                ActionButton("Back up current files", quiet: true) { [weak self] in self?.act?("backup-current") },
                ActionButton("Doctor", quiet: true) { [weak self] in self?.act?("doctor") },
            ]))
        case .recoveryDoctor: action("Back to Settings", "settings")
        case .mind(_, let again):
            action(again ? "Try again" : "Choose another AI", again ? "again" : "mind")
            report()
        case .privacy: action(ownFolder() == nil ? "Open System Settings" : "Allow", "privacy")
        default: break
        }
        layoutSubtreeIfNeeded()
        if let typing, let keyField, keyField.window != nil {
            window?.makeFirstResponder(keyField)
            keyField.currentEditor()?.selectedRange = typing
        }
    }

    private func accountRow(_ account: SetupAccount, pending: Bool, queued: Bool, error: String?, plain: Bool = false,
                            jobs: SetupAccount? = nil, jobsPending: Bool = false, jobsQueued: Bool = false) -> NSView {
        var account = account
        let press = account.use.flatMap { switched[$0] }
        if press == false { account.disabled = true }  // (pressed on: only its switch says so, until a look has read that row)
        var actions = [NSView]()
        if !pending && !account.waitingForPlan {
            if let notice = account.planNotice {
                let status = label(notice, size: 12, color: soft, wide: 112)
                status.alignment = .right
                actions.append(status)
            } else if let on = setupSwitch(account).map({ press ?? $0 }), let line = account.use {
                let use = UseSwitch(on: on) { [weak self] on in self?.act?("use:\(line.id):\(line.line):\(on ? 1 : 0)") }
                use.setAccessibilityLabel("Use \(account.product)")
                actions.append(use)
            } else if account.signedIn == true && !account.stuck { actions.append(confirmed("Subscription")) }
            if account.keySaved == true { actions.append(confirmed("API key")) }
        }
        if actions.isEmpty || (account.keySaved == true && (account.signedIn != true || account.stuck) && account.disabled != true) {
            let saving = savingKeys.contains(account.key)
            // (pressed: the row says so to the end, through a check that is slow to answer; one that came to nothing: Retry)
            if saving && !pending && account.signingIn != true {
                actions.append(label("Saving…", size: 12, color: soft, wide: 90))
            } else if account.checking == true && account.signingIn != true && !pending && (error == nil || account.signedIn == true) {
                if account.checkDelayed == true {
                    let retry = ActionButton("Check again") { [weak self] in self?.act?("recheck:\(account.id)") }
                    retry.setAccessibilityLabel("Check \(account.product) again")
                    actions.append(retry)
                } else {
                    actions.append(label("Checking…", size: 12, color: soft, wide: 90))
                }
            } else if pending || account.signingIn == true {
                actions += underWay(account, pending: pending, queued: queued)
            } else {
                let title = account.stuck ? anotherAccountWords
                    : account.needsLogin == true ? "Reconnect" : (account.keySaved == true ? "Connect plan" : "Connect")
                // (with its key field open, what went wrong was the key: this button opens the sign-in, and says so)
                let connect = ActionButton(error == nil || keyName == account.key ? title : "Retry") { [weak self] in self?.act?("signin:\(account.connect)") }
                connect.setAccessibilityLabel(account.stuck ? "Use another \(account.product) account" : "Connect \(account.product)")
                actions.append(connect)
            }
            if !plain && !pending && !saving && !account.waitingForPlan && account.keySaved != true && !account.key.isEmpty && keyName != account.key {
                let api = ActionButton("or API key", quiet: true) { [weak self] in self?.act?("key:\(account.key)") }
                api.setAccessibilityLabel("\(account.product) API key")
                actions.append(api)
            }
        }
        let retryChat = !pending && !account.stuck && account.disabled != true && account.signingIn != true
            && !jobsPending && jobs?.signingIn != true && (account.chatIssue != nil || account.setupCheck?.action == "retry")
        if let jobs, !retryChat {  // (its Workers' own sign-in, before the switch, which stays where every row has it)
            if jobsPending || jobs.signingIn == true {
                actions = underWay(jobs, pending: jobsPending, queued: jobsQueued) + actions
            } else {
                let sign = ActionButton(setupJobsWords) { [weak self] in self?.act?("signin:\(jobs.connect)") }
                sign.setAccessibilityLabel("\(setupJobsWords) with \(account.product)")
                actions.insert(sign, at: 0)
            }
        }
        if retryChat {
            let retry = ActionButton("Try again") { [weak self] in self?.act?("check:\(account.id)") }
            retry.setAccessibilityLabel("Try \(account.product) again")
            actions.insert(retry, at: 0)
        }
        var detail = pending || account.signingIn == true ? nil : error
        // (beside an open sign-in there is no room for more words; nor does a row say "Connected" while its own is ending)
        let filled = plain || pending && account.signedIn == true || (jobsPending || jobs?.signingIn == true) && jobs?.id != ownPage
        var room: CGFloat = actions.count > 1 ? 136 : 174
        var besideName: ActionButton?
        if detail == nil && !filled {
            let note = account.signedIn == true && account.disabled != true && account.setupCheck != nil
                ? extensions[account.id]?.guidance : nil
            detail = setupDetail(account, showSignedIn: note == nil)
            if detail == nil, let note {
                detail = note
                room = 214
                let store = ActionButton("Open store", quiet: true, compact: true) { [weak self] in self?.act?("extension:" + account.id) }
                store.setAccessibilityLabel("Open store for the \(account.product) browser extension")
                if actions.count == 1 && actions.first is UseSwitch {
                    actions.insert(store, at: 0)
                } else {  // (keep room for a saved key or a subscription beside the note)
                    besideName = store
                    if actions.count == 2 && actions.allSatisfy({ $0 is NSStackView }) {
                        let badges = NSStackView(views: actions)
                        badges.orientation = .vertical
                        badges.alignment = .leading
                        badges.spacing = 2
                        actions = [badges]
                    }
                }
            }
        }
        for case let button as NSButton in actions { button.ignoresMultiClick = true }
        let plan = account.setupCheck != nil && account.disabled != true ? (account.planName.map { " · " + $0 } ?? "")
            + (account.talks == true && account.setupCheck?.done == true ? " · Chat" : "") : ""
        let cell = accountCell(account.product + plan, symbol: "mark:\(account.mark)", detail: detail,
                               controls: actions, room: room, check: account.setupCheck != nil, besideName: besideName)
        greet(cell, account, pending: pending)
        return cell
    }

    /// An account that turns to connected, or is found signed in at the first look: the V's light goes once over its row, one row
    /// behind the other. Its words and its switch stand from the first moment on, and nothing waits for the light. The window is
    /// drawn anew at each step: the light goes on where it was.
    private func greet(_ cell: NSStackView, _ account: SetupAccount, pending: Bool) {
        if account.checking != true && account.unsure != true {
            let on = !pending && account.signingIn != true && (account.signedIn == true && !account.stuck || account.keySaved == true)
            let stood = stoodOn[account.id]
            if on && stood != true && (stood == false || !here(".first-ready")) && account.disabled != true && account.planNotice == nil {
                // (as a sign-in ends her window comes from behind the browser: the light waits until it is there)
                let there = CACurrentMediaTime() + (window?.occlusionState.contains(.visible) == true ? 0 : Light.comes)
                lights[account.id] = max(there, (lights.values.max() ?? 0) + Light.behind)
            }
            stoodOn[account.id] = on
        }
        guard let began = lights[account.id], CACurrentMediaTime() < began + Light.takes, let mark = cell.arrangedSubviews.first,
              !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        let light = Light(began, mark)
        cell.addSubview(light, positioned: .below, relativeTo: nil)
        NSLayoutConstraint.activate([light.leadingAnchor.constraint(equalTo: cell.leadingAnchor), light.trailingAnchor.constraint(equalTo: cell.trailingAnchor),
                                     light.topAnchor.constraint(equalTo: cell.topAnchor), light.bottomAnchor.constraint(equalTo: cell.bottomAnchor)])
    }

    /// That light: behind the row's words, from its mark to its switch, and the mark lifts as it begins. No press ever lands on it.
    private final class Light: NSView {
        static let takes = 0.8, behind = 0.14, comes = 0.4  // s
        private let began: CFTimeInterval, mark: NSView
        private let glow = CALayer(), ray = CAGradientLayer(), soft = CAGradientLayer()  // (its own: what is set on a view's layer AppKit sets anew)

        init(_ began: CFTimeInterval, _ mark: NSView) {
            (self.began, self.mark) = (began, mark)
            super.init(frame: .zero)
            translatesAutoresizingMaskIntoConstraints = false
            (wantsLayer, mark.wantsLayer) = (true, true)
            (ray.startPoint, ray.endPoint, ray.opacity) = (CGPoint(x: 0, y: 0.5), CGPoint(x: 1, y: 0.5), 0)
            ray.colors = [0, 0.02, 0.05, 0.12, 0.19, 0.28, 0.38, 0.28, 0.15, 0.05, 0].map {
                CGColor(srgbRed: 1, green: 0.976, blue: 0.936, alpha: $0)  // (glassLight's own colour)
            }
            // (brightest in the row's middle, and ending nowhere in an edge)
            (soft.type, soft.startPoint, soft.endPoint) = (.radial, CGPoint(x: 0.5, y: 0.5), CGPoint(x: 1, y: 1))
            soft.colors = [1, 0.8, 0].map { CGColor(gray: 1, alpha: $0) }
            glow.mask = soft
            glow.addSublayer(ray)
        }
        required init?(coder: NSCoder) { nil }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
        override func layout() {
            super.layout()
            guard glow.superlayer == nil, bounds.width > 0, let layer, let lifted = mark.layer else { return }
            let wide = bounds.width * 0.8  // (it is brightest at six tenths of that: there it goes from the mark to the switch)
            (glow.frame, soft.frame, ray.frame) = (bounds, bounds, CGRect(x: -wide * 0.6, y: 0, width: wide, height: bounds.height))
            let across = CABasicAnimation(keyPath: "transform.translation.x"), there = CAKeyframeAnimation(keyPath: "opacity"), both = CAAnimationGroup()
            (across.fromValue, across.toValue, across.timingFunction) = (0, bounds.width + wide * 0.2, CAMediaTimingFunction(controlPoints: 0.4, 0, 0.3, 1))
            (there.values, there.keyTimes) = ([0, 1, 1, 0], [0, 0.15, 0.75, 1])
            both.animations = [across, there]
            both.isRemovedOnCompletion = false  // (as the V's own: else it is dropped while the window is not on the screen)
            (both.duration, both.beginTime) = (Self.takes, began)
            ray.add(both, forKey: "light")
            layer.addSublayer(glow)
            let size = lifted.bounds.size, from = lifted.anchorPoint, lift = CAKeyframeAnimation(keyPath: "transform")
            lift.values = [1, 1.28, 0.96, 1].map { (scale: CGFloat) in  // (about its middle)
                CATransform3DScale(CATransform3DMakeTranslation((0.5 - from.x) * size.width * (1 - scale), (0.5 - from.y) * size.height * (1 - scale), 0), scale, scale, 1)
            }
            (lift.keyTimes, lift.duration, lift.beginTime) = ([0, 0.35, 0.72, 1], 0.5, began)
            lift.isRemovedOnCompletion = false
            lift.timingFunctions = [.easeOut, .easeInEaseOut, .easeInEaseOut].map { CAMediaTimingFunction(name: $0) }
            lifted.add(lift, forKey: "lift")
        }
    }

    /// A sign-in that is open, or whose press still waits (queued: no page is there to go to, it opens by itself): how it
    /// stands, and its Cancel.
    private func underWay(_ account: SetupAccount, pending: Bool, queued: Bool) -> [NSView] {
        var actions = [NSView]()
        if queued {
            let why = getting.id == account.id && !comingPages.contains(account.id) ? getting.says : ""
            actions.append(label(why.isEmpty ? ProgramWait.coming : why, size: 12, color: soft, wide: 115))
        } else if pending {  // (opened from here: pressed, its page comes again)
            let page = ActionButton(account.id == ownPage ? setupJobsWords : account.connectionProgress) { [weak self] in self?.act?("page-again:\(account.id)") }
            page.setAccessibilityLabel("Open \(account.product) sign-in again")
            actions.append(page)
        } else {
            actions.append(label(account.connectionProgress, size: 12, color: soft, wide: 115))
        }
        if pending || account.canCancel {
            let cancel = ActionButton("Cancel", quiet: true) { [weak self] in self?.act?("cancel-signin:\(account.id)") }
            cancel.setAccessibilityLabel("Cancel \(account.product) sign-in")
            actions.append(cancel)
        }
        return actions
    }

    private func confirmed(_ title: String) -> NSView {
        let image = NSImageView(image: glyph("checkmark", size: 10) ?? NSImage())
        image.contentTintColor = .white
        return row([image, label(title, size: 12, color: .white, wide: 90)], spacing: 5)
    }

    private func accountCell(_ name: String, symbol: String, detail: String?, controls: [NSView], room: CGFloat = 174, check: Bool = false,
                             besideName: ActionButton? = nil) -> NSStackView {
        let image = NSImageView(image: glyph(symbol, size: 17) ?? glyph("circle", size: 17) ?? NSImage())
        image.contentTintColor = .white
        image.widthAnchor.constraint(equalToConstant: 26).isActive = true
        let names = NSStackView()
        names.orientation = .vertical
        names.alignment = .leading
        names.spacing = 2
        let nameLabel = label(name, size: 14, weight: .medium, wide: 174)
        nameLabel.alignment = .left
        names.addArrangedSubview(besideName.map { row([nameLabel, $0]) } ?? nameLabel)
        if let detail {
            let hint = label(detail, size: 11, color: soft, wide: room)
            // The cell wraps inside its own margins. Measure at the actual width beside both buttons.
            if check, let width = hint.constraints.first(where: { $0.firstAttribute == .width })?.constant,
               let height = hint.constraints.first(where: { $0.firstAttribute == .height }), let field = hint.cell {
                height.constant = max(height.constant, ceil(field.cellSize(forBounds: NSRect(x: 0, y: 0, width: width, height: 1000)).height))
            }
            hint.alignment = .left
            names.addArrangedSubview(hint)
        }
        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let cell = row([image, names, spacer] + controls, spacing: 5)
        for one in [names, spacer] { cell.setCustomSpacing(0, after: one) }  // (what stands between them is the spacer's alone)
        cell.edgeInsets = NSEdgeInsets(top: 4, left: 10, bottom: 4, right: controls.last is ActionButton ? 6 : 18)  // (one line: a button has 12 beside its word)
        cell.heightAnchor.constraint(greaterThanOrEqualToConstant: 48).isActive = true
        return cell
    }

    /// The voice that speaks on what is connected: hear it, or press its name for another.
    private func voiceRow(_ voice: SetupVoice, _ now: SetupVoice.One) -> NSView {
        let hear = ActionButton("", symbol: voicePlays ? "stop.fill" : "play.fill") { [weak self] in self?.act?("hear") }
        hear.setAccessibilityLabel(voicePlays ? "Stop \(now.name)" : "Hear \(now.name)")
        let name = ActionButton(now.name, symbol: "chevron.down") { [weak self] in
            guard let self, let button = self.voiceName else { return }
            let menu = self.voiceMenu(voice)
            self.opens(menu, menu.items.first { $0.state == .on }, button)
        }
        name.setAccessibilityLabel("\(now.name): other voices")
        voiceName = name
        for button in [hear, name] { button.ignoresMultiClick = true }  // (a double click plays, and does not stop at once)
        return accountCell("Voice", symbol: "waveform", detail: voiceSays.isEmpty ? nil : voiceSays, controls: [hear, name])
    }

    private func voiceMenu(_ voice: SetupVoice) -> NSMenu {
        let menu = NSMenu()
        menu.appearance = appearance
        for (at, one) in voice.voices.enumerated() {
            if at > 0 && voice.voices[at - 1].by != one.by { menu.addItem(.separator()) }
            let item = NSMenuItem(title: one.name, action: #selector(picksVoice(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = one.press
            item.state = one.on ? .on : .off
            if !one.says.isEmpty { item.subtitle = one.says }
            menu.addItem(item)
        }
        return menu
    }
    @objc private func picksVoice(_ item: NSMenuItem) {
        Finger.taken()
        if let press = item.representedObject as? String { act?(press) }
    }

    private func secureInput(_ account: SetupAccount) -> NSView {
        let field = keyField ?? NSSecureTextField()
        if keyField == nil {
            field.setAccessibilityLabel("\(account.product) API key")
            field.placeholderString = "Paste API key"
            field.isBordered = false
            field.focusRingType = .none
            field.drawsBackground = true
            field.backgroundColor = offFill
            field.wantsLayer = true
            field.layer?.cornerRadius = 6
            field.layer?.masksToBounds = true
            field.heightAnchor.constraint(equalToConstant: 26).isActive = true
            field.target = self
            field.action = #selector(sendKey)
            keyField = field
        }
        return row([field, ActionButton("Save", primary: true) { [weak self] in self?.sendKey() },
                    ActionButton("Cancel") { [weak self] in self?.act?("key-cancel") }], spacing: 6)
    }

    func focusKey() { if let keyField { window?.makeFirstResponder(keyField) } }

    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        if let editor = keyField?.currentEditor(), event.charactersIgnoringModifiers == "v",
           event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command {
            editor.paste(nil)
            return true
        }
        return super.performKeyEquivalent(with: event)
    }

    /// What stands typed in a key's field is sent. Whether there was anything.
    func saveTyped() -> Bool {
        guard let keyField, !(keyField.currentEditor()?.string ?? keyField.stringValue).isEmpty else { return false }
        sendKey()
        return true
    }

    @objc private func sendKey() {
        guard let keyField, let keyName else { return }
        let value = keyField.currentEditor()?.string ?? keyField.stringValue
        keyField.stringValue = ""
        submitKey?(keyName, value)
    }

    /// Under a window that says it did not start: one small file for whoever helps (savesReport).
    private func reportButton() -> NSView { ActionButton("Save a report", quiet: true) { [weak self] in self?.act?("report") } }
    private func report() { stack.addArrangedSubview(reportButton()) }

    private func action(_ title: String, _ what: String, onReturn: Bool = false) {
        stack.setCustomSpacing(16, after: stack.arrangedSubviews.last!)
        let button = ActionButton(title, primary: true) { [weak self] in self?.act?(what) }
        button.ignoresMultiClick = true  // (a double click is one press: the next Done under it means something else)
        if onReturn { button.keyEquivalent = "\r" }
        stack.addArrangedSubview(button)
    }
}

/// The page's glass V, from this app's own files: setup's first picture stands before the installed copy does.
func glassV() -> CGImage? {
    NSImage(contentsOfFile: ownFiles + "/call/ui/public/marks/v-glass.webp")?.cgImage(forProposedRect: nil, context: nil, hints: nil)
}

/// How much of that picture is shown: without its empty rim, so the glass V is as wide as the flat sign, 44 points of 48.
let glassShown: CGFloat = 0.804

/// A square picture `side` pixels wide, as the glass is worked out in: colours by the page's own rule (sRGB).
func glassSheet(_ side: Int, _ bytes: UnsafeMutableRawPointer? = nil) -> CGContext? {
    CGContext(data: bytes, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
}

import simd

/// The page's slow light on that glass, as `count` pictures of one round: the shader of call/ui/components/app/mark.tsx, line by
/// line (its LIGHT, with no pointer near), worked out here once, in some hundredths of a second. The surface is read from the
/// picture itself, so the light runs along its real bevels and folds; the V stays where it is. The shader's rates never meet
/// again; here each goes round once, so the last picture leads into the first.
func glassLight(_ glass: CGImage, side: Int, count: Int) -> [CGImage] {
    let wide = glass.width
    var bytes = [UInt8](repeating: 0, count: wide * wide * 4)
    bytes.withUnsafeMutableBytes { glassSheet(wide, $0.baseAddress)?.draw(glass, in: CGRect(x: 0, y: 0, width: wide, height: wide)) }
    // (the picture, then each half of the one before it: the levels a shader reads its softer looks from)
    var levels = [(wide: wide, at: stride(from: 0, to: bytes.count, by: 4).map { i -> SIMD4<Float> in
        let alpha = Float(bytes[i + 3])
        return alpha == 0 ? .zero : SIMD4(Float(bytes[i]) / alpha, Float(bytes[i + 1]) / alpha, Float(bytes[i + 2]) / alpha, alpha / 255)
    })]
    while levels.count < 5 {
        let (wide, at) = levels[levels.count - 1], half = wide / 2
        levels.append((half, (0..<half * half).map { i in
            let first = i / half * 2 * wide + i % half * 2
            return (at[first] + at[first + 1] + at[first + wide] + at[first + wide + 1]) / 4
        }))
    }
    func look(_ p: SIMD2<Float>, _ level: Int) -> SIMD4<Float> {
        let (wide, at) = levels[level], most = SIMD2(repeating: Float(wide - 1))
        let q = simd_clamp(p * Float(wide) - 0.5, .zero, most), x = Int(q.x), y = Int(q.y), x1 = min(x + 1, wide - 1), y1 = min(y + 1, wide - 1)
        let part = q - SIMD2(Float(x), Float(y))
        return simd_mix(simd_mix(at[y * wide + x], at[y * wide + x1], SIMD4(repeating: part.x)),
                        simd_mix(at[y1 * wide + x], at[y1 * wide + x1], SIMD4(repeating: part.x)), SIMD4(repeating: part.y))
    }
    func look(_ p: SIMD2<Float>, soft: Float) -> SIMD4<Float> {
        simd_mix(look(p, Int(soft)), look(p, Int(soft) + 1), SIMD4(repeating: soft - Float(Int(soft))))
    }
    func height(_ x: Float, _ y: Float) -> Float {
        let p = SIMD2(x, y), folds = look(p, soft: 1.2)
        return look(p, 4).w * 0.55 + look(p, soft: 2.2).w * 0.35 + (folds.x * 0.299 + folds.y * 0.587 + folds.z * 0.114) * 0.22
    }
    struct Spot { let at: Int, uv: SIMD2<Float>, n: SIMD3<Float>, r: SIMD3<Float>, thick: Float, shape: Float, rim: Float }
    let shown = Float(glassShown), d = 2 / Float(wide)
    let own = max(0, log2(Float(wide) * shown / Float(side)) - 0.5)  // (half a level sharper than a shader's own: small as it is, it stays crisp)
    let spots = (0..<side * side).compactMap { i -> Spot? in
        let uv = (SIMD2(Float(i % side) + 0.5, Float(i / side) + 0.5) / Float(side) - 0.5) * shown + 0.5, shape = look(uv, soft: own).w
        guard shape > 0.02 else { return nil }
        let n = simd_normalize(SIMD3(height(uv.x - d, uv.y) - height(uv.x + d, uv.y), height(uv.x, uv.y - d) - height(uv.x, uv.y + d), 18 * d))
        return Spot(at: i * 4, uv: uv, n: n, r: simd_reflect(SIMD3(0, 0, -1), n), thick: look(uv, 4).w, shape: shape, rim: (1 - n.z) * (1 - n.z))
    }
    return (0..<count).compactMap { one in
        let t = 2 * Float.pi * Float(one) / Float(count), swing = 0.48 * sin(t) - 0.61, axis = SIMD2(cos(swing), sin(swing))
        let key = simd_normalize(SIMD3(cos(t) * 0.9, sin(t) * 0.76 - 0.42, 0.82))
        guard let sheet = glassSheet(side), let out = sheet.data?.assumingMemoryBound(to: UInt8.self) else { return nil }
        for spot in spots {
            let (n, r) = (spot.n, spot.r)
            let glass = look(spot.uv + SIMD2(n.x, n.y) * 0.009 * sin(t + spot.thick * 3), soft: own)
            let band = simd_dot(SIMD2(r.x, r.y), axis) + simd_dot(spot.uv - 0.5, SIMD2(0.98, -0.55)) - 0.83 * sin(t + 0.41)
            let back = simd_dot(SIMD2(r.y, r.x), axis) + spot.uv.y - 0.5 + 0.7 * cos(t)
            let window = exp(-band * band * 15) * (0.29 + 0.93 * spot.rim), edge = exp(-324 * (band - 0.19) * (band - 0.19)) * 0.5
            let glint = pow(max(simd_dot(r, key), 0), 42) * 0.87, returned = exp(-back * back * 46) * (0.12 + 0.52 * spot.rim)
            let added = (window + edge + glint + returned) * 0.59
            let lit = SIMD3(glass.x, glass.y, glass.z) * (0.82 + 0.32 * max(simd_dot(n, key), 0)) + SIMD3(1, 0.976, 0.936) * added
            let alpha = simd_clamp(spot.shape + (glass.w - spot.shape) * 0.48 + added * 0.96 * spot.shape, 0, 1) * simd_smoothstep(0.02, 0.2, spot.shape)
            let colour = simd_min(lit, SIMD3(repeating: 1)) * alpha * 255 + 0.5
            (out[spot.at], out[spot.at + 1], out[spot.at + 2], out[spot.at + 3]) = (UInt8(colour.x), UInt8(colour.y), UInt8(colour.z), UInt8(alpha * 255 + 0.5))
        }
        return sheet.makeImage()
    }
}

/// The V at the top of the window: the page's glass, with the page's slow light in it. That light is worked out once, off the
/// app's thread, and Core Animation then shows it round and round by itself. With Reduce motion on, the glass stands still;
/// without its picture, the flat sign stands there.
final class MarkView: NSView {
    private static let side = 96  // (48 points on a Retina screen)
    private static let still: CGImage? = glassV().flatMap { glass in
        let sheet = glassSheet(side), rim = CGFloat(side) * (1 - 1 / glassShown) / 2
        sheet?.interpolationQuality = .high
        sheet?.draw(glass, in: CGRect(x: 0, y: 0, width: side, height: side).insetBy(dx: rim, dy: rim))
        return sheet?.makeImage()
    }
    private static let round = glassV().map { glassLight($0, side: side, count: 96) } ?? []  // (first asked for off the app's thread)
    private static var lit = [CGImage]()  // (the same, once it is there)

    override init(frame: NSRect) {
        super.init(frame: NSRect(x: 0, y: 0, width: 48, height: 48))
        translatesAutoresizingMaskIntoConstraints = false
        widthAnchor.constraint(equalToConstant: 48).isActive = true
        heightAnchor.constraint(equalToConstant: 48).isActive = true
        if Self.still != nil { wantsLayer = true }  // (its layer is there from now on, and not first as it is drawn: moves)
    }
    required init?(coder: NSCoder) { nil }
    override var isFlipped: Bool { true }
    override var wantsUpdateLayer: Bool { Self.still != nil }
    override func updateLayer() { layer?.contents = Self.still }
    override func draw(_ dirty: NSRect) {
        effectiveAppearance.performAsCurrentDrawingAppearance { drawMark(in: bounds, wide: 44, color: ink) }
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        guard window != nil, Self.still != nil, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        guard Self.lit.isEmpty else { return moves() }
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let round = Self.round
            DispatchQueue.main.async {
                Self.lit = round
                self?.moves()
            }
        }
    }

    private func moves() {
        let light = CAKeyframeAnimation(keyPath: "contents")  // (one picture melts into the next)
        light.values = Self.lit + Self.lit.prefix(1)
        light.duration = 14  // (as long as the page's light takes, there and back)
        light.repeatCount = .infinity
        light.isRemovedOnCompletion = false  // (else it is dropped while the window is not on the screen: before it opens, once it was closed)
        light.beginTime = 1  // (by this Mac's clock: the window is drawn anew at each step, and the light goes on where it was)
        light.preferredFrameRateRange = CAFrameRateRange(minimum: 8, maximum: 30, preferred: 15)
        layer?.add(light, forKey: "light")
    }
}

/// The window's surface: liquid glass on macOS 26 (NSGlassEffectView), the system's own translucent material before it.
/// The glass gives up its tint while another window is in front (each question of macOS's in the setup), and the older material
/// alone is a pale grey over a white window, so the dark ground lies under the content as well: the window stays as it was.
func glass(around content: NSView) -> NSView {
    let ground = NSColor(srgbRed: 0.085, green: 0.09, blue: 0.105, alpha: 0.88)
    content.wantsLayer = true
    content.layer?.backgroundColor = ground.cgColor
    #if compiler(>=6.2)  // (NSGlassEffectView is in the macOS 26 SDK, which comes with Swift 6.2: an older toolchain builds the rest)
    if #available(macOS 26.0, *) {
        let made = NSGlassEffectView()
        made.cornerRadius = 26
        made.tintColor = ground
        content.layer?.cornerRadius = made.cornerRadius
        made.contentView = content
        return made
    }
    #endif
    let made = NSVisualEffectView()
    made.material = .hudWindow
    made.blendingMode = .behindWindow
    made.state = .active
    content.translatesAutoresizingMaskIntoConstraints = false
    made.addSubview(content)
    NSLayoutConstraint.activate([content.leadingAnchor.constraint(equalTo: made.leadingAnchor), content.trailingAnchor.constraint(equalTo: made.trailingAnchor),
                                 content.topAnchor.constraint(equalTo: made.topAnchor), content.bottomAnchor.constraint(equalTo: made.bottomAnchor)])
    return made
}

// -- A reminder that comes due with nobody at the conversation --
// Her clock keeps it for the next conversation (core/schedules.py shown). Until then this app shows it itself, in one small panel
// under the menu bar: macOS's own notice came from its script tool, which a new Mac shows nobody and asks nobody about.

/// The reminders that wait so, each with a name of its own, the one that came first on top. One she is telling now is not among them.
/// Behind them, what she has done for them or needs them for while no place of theirs is there (core/jobs.py awaiting).
func remindersWaiting(includingDelivery: Bool = false) -> [(key: String, title: String, what: String)] {
    func list(_ name: String) -> [[String: Any]] {
        FileManager.default.contents(atPath: ownPath("state/core/\(name).json")).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [[String: Any]] } ?? []
    }
    let due = list("schedules-due").filter {
        $0["shown"] is String && (includingDelivery || ($0["presenting"] == nil && ($0["firing_at"] == nil || $0["unsaid"] != nil)))
    }
    let kept = due.isEmpty ? [] : list("schedules")
    return due.compactMap { one in
        guard let id = one["id"] as? String, let at = one["occurrence"] as? String, let item = kept.first(where: { $0["id"] as? String == id }),
              let what = (item["work"] as? Bool == true ? item["what"] : item["words"] ?? item["what"]) as? String, !what.isEmpty else { return nil }
        return ("\(id) \(at)", "Reminder", what)
    } + list("awaiting").compactMap { one in
        guard let key = one["key"] as? String, let title = one["title"] as? String, let what = one["what"] as? String else { return nil }
        return (key, title, what)
    }
}

/// The panel: the words of what waits, a press opens the conversation, its x closes it. The keyboard stays where it is, and no sound.
final class ReminderPanel: NSPanel {
    private final class Ground: NSView {
        var pressed: () -> Void = {}
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
        override func mouseDown(with event: NSEvent) {}
        override func mouseUp(with event: NSEvent) { if bounds.contains(convert(event.locationInWindow, from: nil)) { pressed() } }
        override func hitTest(_ point: NSPoint) -> NSView? {  // (the words are pressed as the panel is)
            let hit = super.hitTest(point)
            return hit is NSButton ? hit : hit == nil ? nil : self
        }
        override func isAccessibilityElement() -> Bool { true }
        override func accessibilityRole() -> NSAccessibility.Role? { .button }
        override func accessibilityPerformPress() -> Bool { pressed(); return true }
    }
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    init(_ waits: [(key: String, title: String, what: String)], open: @escaping () -> Void, close: @escaping () -> Void) {
        let wide: CGFloat = 340
        super.init(contentRect: NSRect(x: 0, y: 0, width: wide, height: 80), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        let ground = Ground()
        ground.pressed = open
        let kinds = waits.map(\.title).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }.map { kind in
            let words = waits.filter { $0.title == kind }.map(\.what)
            return (kind == "Reminder" && words.count > 1 ? "Reminders" : kind, words)
        }
        ground.setAccessibilityLabel(kinds.map { "\($0): " + $1.joined(separator: ". ") }.joined(separator: ". "))
        ground.setAccessibilityHelp("Opens the conversation")
        let picture = NSImageView(image: NSApp.applicationIconImage)
        let column = NSStackView()
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 5
        for (kind, words) in kinds {
            if let above = column.arrangedSubviews.last { column.setCustomSpacing(12, after: above) }
            let title = label(kind, size: 12, weight: .medium, color: soft, wide: 220)
            for line in [title] + words.map({ label($0.count > 180 ? $0.prefix(179) + "…" : $0, size: 14, weight: .medium, color: .white, wide: 224) }) {
                line.alignment = .left
                column.addArrangedSubview(line)
            }
        }
        let shut = NSButton(image: NSImage(systemSymbolName: "xmark", accessibilityDescription: "Close") ?? NSImage(), target: self, action: #selector(closes))
        shut.isBordered = false
        shut.contentTintColor = NSColor(white: 1, alpha: 0.6)
        shut.setAccessibilityLabel("Close")
        self.gone = close
        for one in [picture, column, shut] { one.translatesAutoresizingMaskIntoConstraints = false; ground.addSubview(one) }
        NSLayoutConstraint.activate([
            ground.widthAnchor.constraint(equalToConstant: wide),
            picture.leadingAnchor.constraint(equalTo: ground.leadingAnchor, constant: 16), picture.topAnchor.constraint(equalTo: ground.topAnchor, constant: 16),
            picture.widthAnchor.constraint(equalToConstant: 38), picture.heightAnchor.constraint(equalToConstant: 38),
            column.leadingAnchor.constraint(equalTo: picture.trailingAnchor, constant: 12), column.topAnchor.constraint(equalTo: ground.topAnchor, constant: 15),
            column.bottomAnchor.constraint(lessThanOrEqualTo: ground.bottomAnchor, constant: -16), picture.bottomAnchor.constraint(lessThanOrEqualTo: ground.bottomAnchor, constant: -16),
            shut.trailingAnchor.constraint(equalTo: ground.trailingAnchor, constant: -8), shut.topAnchor.constraint(equalTo: ground.topAnchor, constant: 8),
            shut.widthAnchor.constraint(equalToConstant: 28), shut.heightAnchor.constraint(equalToConstant: 28),
        ])
        appearance = NSAppearance(named: .darkAqua)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false  // (macOS draws a line around a window with its shadow: this one has a soft shadow of its own)
        level = .statusBar
        hidesOnDeactivate = false
        canHide = false  // (the app hidden, it is still seen)
        isReleasedWhenClosed = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        setAccessibilityLabel(kinds.map(\.0).joined(separator: ", "))
        ground.translatesAutoresizingMaskIntoConstraints = false
        let tall = max(70, ceil(ground.fittingSize.height))
        ground.heightAnchor.constraint(equalToConstant: tall).isActive = true
        ground.wantsLayer = true
        ground.layer?.backgroundColor = NSColor(srgbRed: 0.085, green: 0.09, blue: 0.105, alpha: 0.97).cgColor
        ground.layer?.cornerRadius = 22
        ground.layer?.cornerCurve = .continuous
        ground.shadow = NSShadow()
        ground.layer?.shadowColor = NSColor.black.cgColor
        ground.layer?.shadowOpacity = 0.3
        ground.layer?.shadowRadius = 12
        ground.layer?.shadowOffset = NSSize(width: 0, height: -4)
        let size = NSSize(width: wide + 2 * Self.air, height: tall + 2 * Self.air), air = NSView(frame: NSRect(origin: .zero, size: size))
        air.addSubview(ground)
        ground.leadingAnchor.constraint(equalTo: air.leadingAnchor, constant: Self.air).isActive = true
        ground.topAnchor.constraint(equalTo: air.topAnchor, constant: Self.air).isActive = true
        setContentSize(size)
        contentView = air
    }
    private static let air: CGFloat = 28  // (room for the shadow)
    private var gone: () -> Void = {}
    @objc private func closes() { gone() }

    /// Under the menu bar of the screen in use, on the right, lower than macOS's own notices: neither covers the other.
    func shows() {
        guard let room = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame else { return }
        setFrameTopLeftPoint(NSPoint(x: room.maxX - frame.width - 16 + Self.air, y: room.maxY - 116 + Self.air))
        orderFrontRegardless()
    }
}

// -- Getting to know you: nothing of ours is asked --
// Installing her is the yes: the app asks nothing of its own, ever. Only macOS asks, at setup, in one pass over its
// window from its first real screen (restAtSetup): the folders, Calendar, then this build's moment (catchUp: the
// microphone, then, for a copy run from Documents, its folders), each after the one before; a new build asks again only what macOS forgot. Answers go in
// permissions.json (core/acquaint.permissions). While Calendar is allowed and My days ahead is on, the app writes two
// weeks of events to Calendar/From_your_calendar_app.md in Life. Safari's history is never read: only Full Disk Access,
// given by hand in System Settings, would open it, and nothing here depends on that.

import CoreFoundation
import CryptoKit
import EventKit

let acquaintFolder = ownPath("state/core/acquaint")
let calendarNoteName = "From_your_calendar_app.md"  // (core/life.CALENDAR_NOTE)
let calendarDays = 14
/// Whether Calendar access is given, as macOS says it (a read only: it never asks). Setup asks macOS itself as its
/// window closes with Calendar unanswered: every permission at setup, nothing days later (a build macOS forgot is asked
/// again in its own first moment, catchUp).
/// (--act: macOS is never read or asked; VX_CALENDAR "notDetermined" says it was never asked, else it is given)
var calendarAccess: () -> EKAuthorizationStatus = {
    guard dry else { return EKEventStore.authorizationStatus(for: .event) }
    return ProcessInfo.processInfo.environment["VX_CALENDAR"] == "notDetermined" ? .notDetermined : .fullAccess
}

/// macOS's own Calendar question, as the setup window closes (askCalendar). --act never asks macOS:
/// it says so, and VX_CALENDAR_ANSWER "yes" is its answer ("held": none yet; "later": yes, a moment later; anything
/// else, refused).
func askCalendarAtSetup(_ done: @escaping (String) -> Void) {
    guard dry else { return askCalendar(done) }
    print("ask: calendar")
    let answer = ProcessInfo.processInfo.environment["VX_CALENDAR_ANSWER"]
    if answer == "later" { return DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { done("granted") } }
    if answer != "held" { done(answer == "yes" ? "granted" : "denied") }
}

/// What the later questions of setup's one pass need is loaded while the first one stands, off the main thread: each then
/// comes right behind the answer before it, and the window behind them never stops. Loading it asks macOS nothing.
let readyToAsk: () -> Void = {
    guard !dry else { return }
    DispatchQueue.global(qos: .userInitiated).async {
        _ = Calendars.store
        _ = microphoneNow()
    }
}

/// Calendar never asked of macOS yet (a read only).
func calendarUnasked() -> Bool { calendarAccess() == .notDetermined }
enum Calendars {
    static let store = EKEventStore()  // (made on first use, in setup as its questions begin: never by a check, an icon or a start)
    /// macOS's word on it for this running program, and its question to the person (a check puts its own in their place).
    static var said = { EKEventStore.authorizationStatus(for: .event) }
    static var ask: (@escaping (Bool) -> Void) -> Void = { done in
        let answer: (Bool, Error?) -> Void = { ok, _ in done(ok) }
        DispatchQueue.global(qos: .userInitiated).async {  // (made for the first time it can take seconds: never the window's)
            if #available(macOS 14.0, *) { store.requestFullAccessToEvents(completion: answer) }
            else { store.requestAccess(to: .event, completion: answer) }
        }
    }
    /// A look still at work never writes over what a newer one wrote, or puts back a note taken out since; and one that
    /// hangs holds back no other. Each takes its number as it begins (on the main thread).
    static var begun = 0
    private static var done = 0
    private static let order = NSLock()
    static func inTurn(_ number: Int, _ write: () -> Void) {
        order.lock()
        defer { order.unlock() }
        guard number >= done else { return }
        done = number
        write()
    }

    /// The events of the coming days as the note says them, right now.
    static func note() -> (text: Data, events: Int)? {
        let day = Calendar.current.startOfDay(for: Date())
        guard let end = Calendar.current.date(byAdding: .day, value: calendarDays, to: day) else { return nil }
        let found = store.events(matching: store.predicateForEvents(withStart: day, end: end, calendars: nil))
        let items = found.map { CalendarItem(title: $0.title ?? "", start: $0.startDate, end: $0.endDate, allDay: $0.isAllDay,
                                             calendar: $0.calendar?.title ?? "") }
        return (Data(calendarNote(items, from: day).utf8), items.count)
    }
    static var glancing = false  // (one at a time, on the main thread)
    private static var kept: Data?  // (as last written, or found written)
    private static let keeping = NSLock()  // (its own: kept in turn, inside inTurn)
    static func keep(_ text: Data) { keeping.withLock { kept = text } }
    /// Whether the calendar holds something else than the note does.
    static func moved() -> Bool {
        guard let was = keeping.withLock({ kept }), let now = note() else { return false }
        return now.text != was
    }
}

func readJSON(_ path: String) -> [String: Any] {
    guard let data = FileManager.default.contents(atPath: path),
          let found = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
    return found
}

/// A saved setting as a real JSON boolean (a number or a string is none), as core/state.setting reads it.
func jsonBool(_ value: Any?) -> Bool? {
    (value as? NSNumber).flatMap { CFGetTypeID($0) == CFBooleanGetTypeID() ? $0.boolValue : nil }
}

/// Getting to know you is on only when saved as true (core/acquaint.on); My days ahead unless saved as false
/// (core/life.days_on).
func acquaintSettings() -> (acquaint: Bool, days: Bool) {
    let settings = readJSON(ownPath("state/settings.json"))
    return (jsonBool(settings["acquaint"]) == true, jsonBool(settings["days_ahead"]) != false)
}

/// The pending record precedes an attended start. Only a real answer may publish the ready record.
/// Return whether the setup window is still needed. Preserve old, empty ready records.
func recordFirstConversation(in folder: String, context: [String: Any], ready: Bool) throws -> Bool {
    let pending = ".first-conversation-pending", complete = ".first-ready"
    let dir = Darwin.open(folder, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    guard dir >= 0 else { throw CocoaError(.fileWriteUnknown) }
    defer { close(dir) }
    guard flock(dir, LOCK_EX | LOCK_NB) == 0 else { throw CocoaError(.fileLocking) }
    func size(_ name: String) throws -> off_t? {
        var info = stat()
        if fstatat(dir, name, &info, AT_SYMLINK_NOFOLLOW) != 0 {
            if errno == ENOENT { return nil }
            throw CocoaError(.fileReadUnknown)
        }
        guard info.st_mode & S_IFMT == S_IFREG, info.st_nlink == 1, info.st_uid == getuid() else {
            throw CocoaError(.fileReadNoPermission)
        }
        return info.st_size
    }
    if try size(complete) != nil { return false }
    let previous = try size(pending)
    if !ready {
        if let previous, previous > 0 { return true }
        if previous == nil, try size(".setup-done") != nil, try size(".first-run") == nil { return false }
    }
    let data = try JSONSerialization.data(withJSONObject: context)
    // Use an exclusive sibling so a volume-wide temporary directory is never needed.
    let name = ready ? complete : pending
    let temp = name + "." + UUID().uuidString + ".part"
    let fd = openat(dir, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
    guard fd >= 0 else { throw CocoaError(.fileWriteUnknown) }
    defer { unlinkat(dir, temp, 0) }
    let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    try file.write(contentsOf: data)
    try file.synchronize()
    try file.close()
    // Only an empty legacy pending placeholder is replaceable. Cooperating launchers hold the directory lock.
    let expected: off_t? = ready ? nil : previous
    guard try size(name) == expected else { throw CocoaError(.fileWriteFileExists) }
    if expected != nil || renameatx_np(dir, temp, dir, name, UInt32(RENAME_EXCL)) != 0 {
        guard expected != nil || errno == ENOTSUP, try size(name) == expected,
              renameat(dir, temp, dir, name) == 0 else { throw CocoaError(.fileWriteUnknown) }
    }
    if ready && previous != nil {
        unlinkat(dir, pending, 0)
    }
    return !ready
}

/// A file written whole at once (0600, its folder 0700 when made); nothing written when it already says that.
@discardableResult
func writeWhole(_ path: String, _ data: Data) -> Bool {
    if FileManager.default.contents(atPath: path) == data { return false }
    let folder = (path as NSString).deletingLastPathComponent
    try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    let temp = path + ".part"
    guard FileManager.default.createFile(atPath: temp, contents: data, attributes: [.posixPermissions: 0o600]) else { return false }
    if Darwin.rename(temp, path) != 0 { unlink(temp); return false }
    return true
}

func keepAnswers(_ more: [String: Any]) {
    let path = "\(acquaintFolder)/permissions.json"
    let answers = readJSON(path).merging(more) { _, new in new }
    if let data = try? JSONSerialization.data(withJSONObject: answers, options: [.sortedKeys]) { writeWhole(path, data) }
}

/// The folders this app asks macOS for at setup, on every Mac, one after the other: Life lives in Documents, and any job
/// can save to the Desktop or to Downloads. One refused never keeps the next from being asked: she works without it, so
/// the question left out would come in the middle of a job.
let contextFolders = ["Documents", "Desktop", "Downloads"]

/// The one of them this copy itself lies in, if any: macOS keeps the app out of its own folder by that folder's answer.
func ownFolder() -> String? {
    let here = URL(fileURLWithPath: root).resolvingSymlinksInPath().path
    return contextFolders.first { here.hasPrefix(home.appendingPathComponent($0).resolvingSymlinksInPath().path + "/") }
}

/// One directory entry is sufficient to exercise macOS's own access check. Do not
/// enumerate the person's files on the UI thread or redirect a grant through a link.
func canListContextFolder(_ name: String) -> Bool {
    let path = home.appendingPathComponent(name).path
    let fd = Darwin.open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    guard fd >= 0 else { return false }
    guard let dir = fdopendir(fd) else { Darwin.close(fd); return false }
    defer { closedir(dir) }
    errno = 0
    return readdir(dir) != nil || errno == 0
}

/// What macOS keeps each answer under, for what this app asks at setup.
let answerKeptAs = ["Documents": "SystemPolicyDocumentsFolder", "Desktop": "SystemPolicyDesktopFolder",
                    "Downloads": "SystemPolicyDownloadsFolder", "Calendar": "Calendar"]

/// macOS's own answer for this app and that one thing, taken back: the next touch asks again. (tccutil without a name takes
/// back every app's, so never without this app's own)
func takeBackAnswer(_ service: String) {
    guard !dry, let app = Bundle.main.bundleIdentifier, !app.isEmpty else { return }
    let run = Process()
    run.executableURL = URL(fileURLWithPath: "/usr/bin/tccutil")
    run.arguments = ["reset", service, app]
    run.standardOutput = FileHandle.nullDevice
    run.standardError = FileHandle.nullDevice
    do { try run.run() } catch { return note("allow again: \(service) not taken back (\(error.localizedDescription))") }
    run.waitUntilExit()
    if run.terminationStatus != 0 { note("allow again: \(service) not taken back (\(run.terminationStatus))") }
}

func askCalendar(_ done: @escaping (String) -> Void) {
    switch Calendars.said() {
    case .fullAccess: return done("granted")
    case .notDetermined: return requestCalendar(done)
    default: return done("denied")
    }
}

/// Asked whatever macOS's word is: it goes on telling a running program 'denied' after that answer was taken back, and only the
/// asking brings its question. (A no that stands is answered at once, with nothing on the screen.)
func requestCalendar(_ done: @escaping (String) -> Void) {
    Calendars.ask { ok in DispatchQueue.main.async { done(ok ? "granted" : "denied") } }
}

/// The panel's way out while macOS keeps the app out of its own folder: asked again right here where that is one of those
/// folders, else System Settings.
func allowWords() -> String { ownFolder() == nil ? "Allow it in System Settings" : "Allow" }

struct AllowAccess {
    var takeBack = takeBackAnswer
    var folder = canListContextFolder
    var calendarGiven = { Calendars.said() == .fullAccess }
    var calendar = requestCalendar
    var makeLife = { _ = vx(["life", "make"]) }
}

struct AcquaintAccess {
    var calendarPending = { EKEventStore.authorizationStatus(for: .event) == .notDetermined }
    var calendarGiven = { EKEventStore.authorizationStatus(for: .event) == .fullAccess }
    var request = askCalendar
    /// Whether the note's own place may be opened: Life lives in Documents, and a background look must not be the first use
    /// of that folder.
    var folderGiven = {
        !packaged || (readJSON("\(acquaintFolder)/permissions.json")["folders"] as? [String: String])?["Documents"] == "granted"
    }
    var export: (@escaping () -> Void) -> Void = { waitingForLife in
        Calendars.begun += 1
        let turn = Calendars.begun
        DispatchQueue.global(qos: .userInitiated).async {
            exportCalendar(turn) { DispatchQueue.main.async { waitingForLife() } }
        }
    }
    /// A glance at the calendar alone, no file and no program: whether it moved with no word of macOS.
    var glance: (@escaping () -> Void) -> Void = { moved in
        guard !Calendars.glancing else { return }
        Calendars.glancing = true
        DispatchQueue.global(qos: .utility).async {
            let found = Calendars.moved()
            DispatchQueue.main.async {
                Calendars.glancing = false
                if found { moved() }
            }
        }
    }
    var withdraw = {
        Calendars.begun += 1
        let turn = Calendars.begun
        DispatchQueue.global(qos: .utility).async { withdrawCalendarNote(turn: turn) }
    }
}

struct CalendarItem { let title: String; let start: Date; let end: Date; let allDay: Bool; let calendar: String }

/// Their calendar note, as Life keeps it: one line per event, by its start, with its day, its times and its calendar's
/// name; titles, times and calendar names only (never its notes, its people or its place).
func calendarNote(_ items: [CalendarItem], from day: Date) -> String {
    let date = DateFormatter(), time = DateFormatter()
    date.locale = Locale(identifier: "en_US_POSIX"); date.dateFormat = "yyyy-MM-dd"
    time.locale = Locale(identifier: "en_US_POSIX"); time.dateFormat = "HH:mm"
    var lines = ["<!-- Written by Viventium AI's menu bar app from this Mac's calendar, for the \(calendarDays) days from "
                 + "\(date.string(from: day)). Written again when it changes: edit your calendar, not this note. -->",
                 "# From your calendar app", ""]
    for item in items.sorted(by: { ($0.start, $0.title, $0.end, $0.calendar) < ($1.start, $1.title, $1.end, $1.calendar) }) {
        let title = item.title.split(whereSeparator: \.isNewline).joined(separator: " ").trimmingCharacters(in: .whitespaces)
        let first = date.string(from: item.start)
        let when: String
        if item.allDay {
            let last = date.string(from: item.end.addingTimeInterval(-1))
            when = first + (last > first ? " to \(last)" : "") + ", all day"
        } else {
            let last = date.string(from: item.end)
            when = "\(first) \(time.string(from: item.start)) to " + (last == first ? "" : "\(last) ") + time.string(from: item.end)
        }
        lines.append("- \(when): \(title.isEmpty ? "(no title)" : title)" + (item.calendar.isEmpty ? "" : " (\(item.calendar))"))
    }
    if lines.count == 3 { lines.append("- Nothing in your calendar for these days.") }
    return lines.joined(separator: "\n") + "\n"
}

func exportCalendar(_ turn: Int, waitingForLife: () -> Void) {
    let settings = acquaintSettings()
    guard settings.days, EKEventStore.authorizationStatus(for: .event) == .fullAccess else { return }
    let result = vx(["life"])
    let folder = result.said.trimmingCharacters(in: .whitespacesAndNewlines)
    var isFolder: ObjCBool = false
    guard result.code == 0, !folder.isEmpty, FileManager.default.fileExists(atPath: folder, isDirectory: &isFolder),
          isFolder.boolValue else { return waitingForLife() }
    guard let now = Calendars.note(), acquaintSettings().days, EKEventStore.authorizationStatus(for: .event) == .fullAccess
    else { return }
    Calendars.inTurn(turn) {
        if writeCalendarNote(folder, now.text) { note("getting to know you: calendar note written (\(now.events) events)") }
        Calendars.keep(now.text)
    }
}

/// The calendar note written into Life, and the hash of what was written kept in Light's state outside Life
/// (state/core/light-written, as core/life._record_written keeps the standing view's): a background pass that finds
/// the note changed knows it was this app, never its Worker (core/life.light_wrote). Written after the note, so a pass
/// that looks in between counts the note as not Light's (it fails closed).
@discardableResult
func writeCalendarNote(_ folder: String, _ data: Data) -> Bool {
    let rel = "Calendar/\(calendarNoteName)"
    let path = "\(folder)/\(rel)"
    let wrote = writeWhole(path, data)
    guard wrote || FileManager.default.contents(atPath: path) == data else { return false }
    let hash = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    writeWhole(ownPath("state/core/light-written/\(rel.replacingOccurrences(of: "/", with: "--")).sha256"), Data((hash + "\n").utf8))
    return wrote
}

/// The calendar note taken out of Life once Calendar access is taken back in System Settings, My days ahead is off, or
/// they said no: My days ahead then reads no note of this app's. Only the note as this app wrote it (the hash it kept);
/// one changed since is theirs and stays. Whether it was taken out.
@discardableResult
func withdrawCalendarNote(_ given: String? = nil, turn: Int) -> Bool {
    let folder = given ?? vx(["life"]).said.trimmingCharacters(in: .whitespacesAndNewlines)
    let rel = "Calendar/\(calendarNoteName)"
    let path = "\(folder)/\(rel)", kept = ownPath("state/core/light-written/\(rel.replacingOccurrences(of: "/", with: "--")).sha256")
    guard !folder.isEmpty, let data = FileManager.default.contents(atPath: path),
          let hash = try? String(contentsOfFile: kept, encoding: .utf8),
          SHA256.hash(data: data).map({ String(format: "%02x", $0) }).joined() == hash.trimmingCharacters(in: .whitespacesAndNewlines)
    else { return false }
    var gone = false
    Calendars.inTurn(turn) { gone = (try? FileManager.default.removeItem(atPath: path)) != nil }
    guard gone else { return false }
    try? FileManager.default.removeItem(atPath: kept)
    note("getting to know you: calendar note taken out (Calendar access taken back, My days ahead off, or a no kept)")
    return true
}

// -- The app --

final class Bar: NSObject, NSApplicationDelegate, NSPopoverDelegate, NSWindowDelegate {
    var calendarAskedAtSetup = false  // (asked as the setup window closed: once, whatever macOS answers)
    var calendarAskingAtSetup = false  // (that question still unanswered: her page waits for its answer)
    var pageWaitsForCalendar = false  // (her page asked for meanwhile: it opens on that answer)
    var startsOver = false  // (the start at work was ended for another: leaveModel)
    var unreadStarts = 0  // (begun again behind Done for an account their own look could not read: five at most, two where the rows cannot read it either)
    var seenOn = Set<String>()  // (accounts a look of this setup has seen on for her chat)
    var signedInWhileStarting = false  // (an account arrived while a start ran: it begins again if that one wanted one)
    var acquaintAsking = false
    var allowing = ""  // (what macOS is asked for again now, by a press on Allow)
    var acquaintLooked: TimeInterval = 0
    var acquaintDays = false, acquaintGranted = false
    var calendarLookDue = false  // (a look for a change macOS told: planned, not begun)
    var calendarChangeLooked: TimeInterval = 0
    var calendarQuiet: TimeInterval = 1, calendarSpacing: TimeInterval = 5  // (s: after a change, and between two such looks)
    var calendarGlanced: TimeInterval = 0, calendarGlance: TimeInterval = 60
    var item: NSStatusItem?
    let markDot = MarkDot()
    let popover = NSPopover()
    let panel = Panel(frame: .zero)
    var look = Look()
    var up = false, starting: Date?, blocked = false, silent = false
    var pending = false  // (her parts up, a start at work not yet heard her mind: asking())
    var connected = false
    var window: NSWindow?
    let face = Face(frame: .zero)
    var moment: Moment = .opening
    var tour = TourRings()
    var onScreen = false  // (the panel has appeared: shown, not still opening)
    var highlight: String?
    var tourOpened = false
    var accounts = [SetupAccount]() {
        didSet {
            if statusInFlight, let row = jobsBehind, !pendingAccounts.contains(row),
               let was = oldValue.first(where: { $0.id == row }), let now = accounts.first(where: { $0.id == row }),
               was.disabled != true && now.disabled == true || was.needsLogin != true && now.needsLogin == true
                || was.signedIn == true && now.signedIn == false && now.checking != true { jobsChanges += 1 }
        }
    }
    var pendingAccounts = Set<String>()
    var cancellingAccounts = Set<String>()
    var pageAgain: String?  // (whose sign-in page is opened anew once the one before has ended)
    var cancelsSoon = Set<String>()  // (whose sign-in was taken back before a look had seen it open)
    var program = ProgramWait()  // (the program a queued Connect waits for: getProgram)
    var comingPages = Set<String>()  // (their sign-in has begun, and no browser shows its page yet: giveWay)
    var queuedAccounts = [String]()  // (in press order, each already in pendingAccounts)
    var checkDeadlines = [String: TimeInterval]()
    var accountsChecked = false  // (this Mac looked at once: the window shows what it found, with one + for the rest)
    var accountsWaited = false  // The first look finished or timed out. Never hide choices on a later poll.
    var accountsWaiting = false
    var moreAccounts = false
    var accountErrors = [String: String]()
    var editingKey: String?
    var savingKeys = Set<String>()  // (sent, and not answered yet: a field that is sent closes at once)
    var switched = [AccountLine: (on: Bool, left: Int)]()  // (a row's switch as it was pressed, until a look begun after
    var settles = Set<AccountLine>()                       // its last answer has seen it; the lines such a look settles)
    var voiceRow: SetupVoice?, voiceSays = "", voiceComes = false  // (the voice in setup's window: as a look found it, a press put on it at once)
    var voicePresses = 0, voiceSaving = 0      // (a look begun before a press, or before that was saved, says nothing of the voice)
    var hearing: (() -> Void)?, hearsAsked = 0  // (what ends the recording that plays now; the presses on it)
    /// Plays a recording and gives what stops it, nil where nothing could be played.
    var plays: (String, @escaping () -> Void) -> (() -> Void)? = { file, ended in Recording(file, ended: ended).map { one in { one.stop() } } }
    var firstWindow = false
    var openingConversation = false
    /// While the first window waits on her start: what it says in place of "Opening Viventium AI…", a download or the one
    /// word said if that stands long (once a start, never over a question or an error).
    var openingLine = "", openingStep = -1, openingLong: Timer?, openingLongSaid = false
    var turningOff = false
    /// Her icon clicked while Quit is still stopping her: she needs 15 to 20 s for it, and macOS gives that click to this
    /// copy, which leaves. So she is opened again right after.
    var openedWhileLeaving = false
    var keeperRests = false  // (a person quit the keeper: it stops her whole, this copy only goes: copySaid)
    var statusInFlight = false
    /// The accounts whose sign-in ended here with a yes while a look was under way: that look read them before it.
    var signedDuringLook = Set<String>()
    /// How far the bar has come. The first setup, opened again after Quit, goes on from there: it never goes back.
    lazy var progress: CGFloat = firstWindow ? (try? String(contentsOfFile: barKept, encoding: .utf8)).flatMap(Double.init).map { max(0, min($0, 0.9)) } ?? 0 : 0
    let barKept = "\(logs)/.first-bar"
    var didAnswer: Bool {
        // A previous setup can leave an answer for a different profile or a replaced agent.
        let path = "\(logs)/mind-answer"
        guard !silent, !pending,
              let lines = try? String(contentsOfFile: path, encoding: .utf8).components(separatedBy: "\n"),
              lines.first == "answered" else { return false }
        if here("profile") {
            guard let active = try? String(contentsOfFile: "\(logs)/profile", encoding: .utf8)
                    .trimmingCharacters(in: .whitespacesAndNewlines),
                  !active.isEmpty, lines.dropFirst().first == active else { return false }
        }
        // (a first window's own start: an update's start may have answered before this window began, with no greeting
        // written; that answer closed setup unseen, and she said nothing at first)
        for began in ["agent.pid"] + (firstWindow ? [".first-conversation-pending"] : []) where here(began) {
            let fm = FileManager.default
            guard let started = try? fm.attributesOfItem(atPath: "\(logs)/\(began)")[.modificationDate] as? Date,
                  let answered = try? fm.attributesOfItem(atPath: path)[.modificationDate] as? Date,
                  answered >= started else { return false }
        }
        return true
    }
    /// What her last start said of her mind, in one word (vx verdict).
    var mindSaid: String {
        String(((try? String(contentsOfFile: "\(logs)/mind-answer", encoding: .utf8)) ?? "").prefix(while: { !$0.isWhitespace }))
    }
    // A previous launch can leave the page and call agent running before setup receives an answer.
    var canOpenConversation: Bool {
        firstWindow ? (up && didAnswer && !startsAnew) : (up || connected)
    }
    /// Setup's step is left only where somebody can reply: what she answered before counts no more once every AI is off or signed out.
    /// (a look that could not tell, or finds the limit of the one she talks on, switches nobody off; a switch just pressed on again
    /// counts before it is saved)
    var somebodyReplies: Bool {
        !accountsChecked || canRunLocal || setupHasChatAccount(accounts)
            || accounts.contains { $0.keySaved == true } && !accounts.contains { $0.talks == true }  // (she answered on that key)
            || accounts.contains {
            $0.isChatPlan && ($0.signedIn == true && ($0.carriesMind != false || $0.talks == true) || $0.wasOn == true) && ($0.disabled != true || $0.use.flatMap { switched[$0]?.on } == true)
        }
    }
    /// Her voice here may start: she is up, or after setup her mind is connected and still to give its first answer, which is then
    /// what she says to him (a plan alone answers first only when asked). In the first setup that answer is setup's own.
    var voiceCanStart: Bool { firstWindow ? up : (up || connected) }
    /// Done was pressed on the accounts step. Until then her page never opens by itself, however ready she is: another account
    /// can be connected there first. Whatever the person then does with an account takes it back.
    var accountsDone = false
    var pageComes = false  // (her page is on its way behind this window, which stands until it is drawn: finishOpen)
    var failedMinds = Set<String>()  // One refusal per AI until a new choice or a first answer.
    var mindFailed: Bool { !failedMinds.isEmpty }
    func firstFailure() -> Bool {
        let verdict = (try? String(contentsOfFile: "\(logs)/mind-answer", encoding: .utf8)) ?? ""
        return failedMinds.insert(verdict.components(separatedBy: "\n").dropFirst(3).first ?? "").inserted
    }
    var mindRefused = false, onSavedKey = false  // (...because her provider refused; and that start was pressed for the saved key)
    var chosenFrom = [String]()  // (what stood in .first-key as that start had chosen: a key typed later is not the one refused)
    /// The row whose saved key was refused: the one that start took, else the first saved where no plan is or was on.
    var refusedKey: String? {
        guard mindRefused, accountErrors["setup"] != nil else { return nil }
        if let took = onSavedKey ? chosenFrom.last : chosenFrom.first { return accounts.first { $0.keySaved == true && $0.key == took }?.id }
        let plan = accounts.contains { $0.isChatPlan && ($0.signedIn == true || $0.needsLogin == true || !($0.outcome ?? "").isEmpty) }
        return plan ? nil : accounts.first { $0.keySaved == true }?.id
    }
    var joinsWorkers = false  // (an account was connected on that step, joinWorkers)
    let joining = DispatchGroup()  // (until that has begun: finishOpen)
    /// An account chosen while the setup window is still open. The next start checks the choice again (begin).
    var late: Data?
    var startsAnew = false  // (that start is at work: what she answered before it no longer counts)
    var leavesOnceSaved = false  // (Done was pressed over a key typed: it is saved first)
    var accountsStep: AccountsStep { !firstWindow || !settingUp ? .none : accountsDone ? .done : .open }
    var leavesNow = false  // (Done was pressed again over that wait)
    var leftAt: TimeInterval = 0  // (when Done was pressed last)
    /// Whose sign-in Done waits for while no plan here can chat yet (a saved key alone waits too): one opened in the browser within
    /// three minutes (recent), or a Connect still kept. That account is hers before her page comes, as any other connected on this
    /// step. With one on, an open page holds nobody: it goes on behind her window, and her chat follows it there (chatOpen). Only a
    /// Connect still kept for her chat, which her page would drop, is waited for then too, a minute at most. One for longer jobs
    /// alone never is: it ends with this window, and Settings offers it again.
    var waitsFor: SetupAccount? { accounts.first { awaited($0.id) } }
    /// Done waits, a minute at most, until a switch pressed there is saved and a look has seen it, and until a voice picked there is
    /// saved: once her page is there, setup's switch and its voice change nothing any more.
    var switchHolds: Bool {
        guard accountsStep == .done, ProcessInfo.processInfo.systemUptime - leftAt < setupPressMost else { return false }
        if !switched.isEmpty || voiceSaving > 0 { return true }
        // Her AI is off or signed out, and its replacement still needs its first clear look.
        return accounts.contains { $0.talks == true && ($0.disabled == true || $0.signedIn == false && $0.checking != true) }
            && !accounts.contains(where: \.onForChat)
            && accounts.contains { $0.signedIn == true && $0.disabled != true && $0.checking == true }
    }
    /// Its name in the window: that of the row its page stands on (setupJobs).
    var waitsForName: String? {
        waitsFor.map { one in accounts.first { setupJobs($0, accounts)?.id == one.id }?.product ?? one.product }
    }
    /// The accounts step is the person's again. Not with her window there: nobody sees the step, and she would never be ready.
    func takesDoneBack() {
        leavesOnceSaved = false  // (a key on its way is saved, and the step stays: another row may be typed in)
        if !pageFirst { accountsDone = false }
    }
    func awaited(_ id: String) -> Bool {
        guard accountsStep == .done, !leavesNow, id != ownPage?.id, openApprovals.contains(id) else { return false }
        let on = accounts.contains { $0.onForChat }
        if queuedAccounts.contains(id) {
            // (as it was when it was pressed, keepPress: another AI can come or go before Done)
            let jobsOnly = accounts.contains { $0.id == id && $0.connect == "codex" && $0.pressedAt == Date(timeIntervalSince1970: 0) }
            return !on || !jobsOnly && ProcessInfo.processInfo.systemUptime - leftAt < setupPressMost
        }
        return !on && recent([id])
    }
    /// Her first setup is not over: her page has never opened by it yet (recordFirstConversation).
    var settingUp: Bool { here(".first-conversation-pending") && !here(".first-ready") }
    var deferredOpen = false
    var activeApprovals: Set<String> {
        pendingAccounts.subtracting(queuedAccounts).union(cancellingAccounts).union(accounts.filter { $0.signingIn == true }.map { $0.id })
    }
    var openApprovals: Set<String> { activeApprovals.union(queuedAccounts) }
    /// The press whose page comes next: the earliest that can open now. One whose program is still on its way holds up no other.
    var nextKept: String? { queuedAccounts.first(where: canOpen) ?? queuedAccounts.first }
    func canOpen(_ id: String) -> Bool { accounts.contains { $0.id == id && $0.installed == true && $0.checking != true } }
    var approvalInProgress: Bool { !openApprovals.isEmpty }
    var approvalBegan = [String: TimeInterval]()  // (when each open sign-in was first seen, here or in another window)
    var approvalLocks = [String: Int32](), approvalRuns = [String: Process]()  // (the sign-ins this window opened)
    var connectedHere = false  // (another account, or a key, was connected in this window since)
    var jobsChanges = 0, jobsUntil = (wall: Date.distantPast, up: 0.0)
    var jobsBehind: String?  // (the row pressed in this window, until its Workers' sign-in opens or the press ends)
    var ownPage: (id: String, row: String)?  // (that sign-in while it is open, and its plan's row: nobody pressed for it, so it holds nobody who is not at it)
    var startWaits = false  // (an account arrived meanwhile: her start follows once nothing holds it)
    /// The person can still be at a sign-in in the browser: nothing of hers takes the front. A closed tab is never
    /// reported, so this ends three minutes after that sign-in opened.
    var approvalRecent: Bool { recent(openApprovals) }
    /// ...and are not back at this window: after Done, only its page in the browser in front says that they are still there.
    var atApproval: Bool { accountsStep == .done ? signInPageOpen && browserInFront() : approvalRecent }
    func recent(_ approvals: Set<String>) -> Bool {
        let now = ProcessInfo.processInfo.systemUptime
        return approvals.contains { now - (approvalBegan[$0] ?? now) < 180 && ($0 != ownPage?.id || browserInFront()) }
    }
    /// A sign-in page can stand in the browser (a press that is only kept opened none).
    var signInPageOpen: Bool { firstWindow && recent(activeApprovals) }
    /// The sign-ins somebody can still be at: three minutes long (a closed tab is never reported), and not those opened before
    /// another Connect pressed here: whoever pressed it was back.
    var atPages: Set<String> { activeApprovals.filter { recent([$0]) && (approvalBegan[$0] ?? .infinity) >= backHere } }
    /// At a sign-in page or back from one, and not gone on to other work.
    var stillHere: Bool { browserInFront() || NSApp.isActive }
    /// Setup's window stands in front of them. (macOS may keep the browser the active app behind it: backFromBrowser)
    var inFront: Bool { NSApp.isActive || browserInFront() && window?.occlusionState.contains(.visible) == true }
    /// They hold back a press that is kept; so does a page on its way or being ended, and any open one until the person is back here.
    var pageHolds: Bool {
        !comingPages.isEmpty || !cancellingAccounts.isEmpty || !atPages.isEmpty || !activeApprovals.isEmpty && !NSApp.isActive
    }
    var backHere = 0.0  // (when the last Connect was pressed here with no page on its way)
    /// The same, for her start: another account connected here starts her at once.
    var approvalHolds: Bool { approvalRecent && !connectedHere }
    var canRunLocal: Bool {
        #if arch(arm64)
        ProcessInfo.processInfo.physicalMemory >= 32 * 1024 * 1024 * 1024
        #else
        false
        #endif
    }
    var plans: [(id: String, on: Bool)] = []  // (the window's and the panel's sign-ins)
    /// A dimmed place clicked: its sign-ins shown, and kept (logs/menubar.asked) through the panel closing, so once a
    /// sign-in makes it possible she switches to it by herself. Let go after ten minutes.
    var asked: String? {
        get {
            guard let data = FileManager.default.contents(atPath: "\(logs)/menubar.asked"),
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let place = json["place"] as? String, let at = json["at"] as? Double,
                  Date().timeIntervalSince1970 - at < 600 else { return nil }
            return place
        }
        set {
            do {
            let file = "\(logs)/menubar.asked"
            if let place = newValue {
                let json = try! JSONSerialization.data(withJSONObject: ["place": place, "at": Date().timeIntervalSince1970])
                FileManager.default.createFile(atPath: file, contents: json)
            } else {
                try? FileManager.default.removeItem(atPath: file)
            }
            }
        }
    }
    var shownForCheck = false  // (--act: the panel as if open)
    var quietForCheck = false  // (--stop-dry: the window's moment, never a window)
    var spawnForCheck = false  // (--act voice-run: her voice here run for real, as a tap runs it; never otherwise)
    var changesForCheck = false  // (--act two-changes: the panel's changes saved as the app saves them, off its thread)
    // What was pressed last stays lit, a voice mode as a place: an answer that was asked for before it is older, whatever it
    // says. (how many presses were made, and how many of them are saved or refused)
    var voiceMade = 0, voiceSaved = 0, placeMade = 0, placeSaved = 0
    let changes = DispatchQueue(label: "panel changes")  // (her voice's changes, one at a time in the order made: the
    // later wins; a place's change is saved apart, since its check may take minutes)
    var shown: Bool { popover.isShown || shownForCheck }
    var starter: Process?  // (the start this app made: Quit stops it whole)
    /// The first setup's own start from "Ready" on (vx behind_her): her window opens then, and her Workers with the small parts
    /// still come behind it, in that same start. Quit stops it too; a start asked for meanwhile waits for it by itself.
    var behind: Process?
    var roundRun: Process?  // (the round of ./vx keep at work: Quit stops it whole too)
    var ran = false  // (she was up while this copy ran: keepsMeanwhile)
    var poweringOff = false  // (macOS said this Mac logs out, restarts or shuts down: watchPowerOff)
    var setupInput: Pipe?
    var attended = true  // (the start that just ended had this window until its end: closeSetupInput)
    var pageSaid: Int?  // (how much stood in this copy's page at the last look: ifFreeToMove)
    var keeperMarks = false  // the keeper runs beside this copy: the one mark, and her voice kept on, are its at once (handOver)
    var besideKeeper = false  // the keeper runs: this copy is only her page's window, until that has moved (handOver)
    var offlineTries = 0
    var downloadTries = 0
    var downloadPart = ""
    var networkWait: NWPathMonitor?
    var told = ""  // (why a change from the panel did not happen, shown until the next look)
    var voice: Process?  // (her voice in this menu bar while it runs: ./vx voice, its input this app's pipe)
    var voiceInput: Pipe?  // (kept open while it runs: this app gone, it reads the end and ends too)
    var voiceReady: LoadedVoice?  // (that program loaded as the panel opened, for his next tap: readyVoice)
    var voiceLoaded: LoadedVoice?  // (the one his tap took, her voice here now or ended while his mode was being saved)
    var voiceReadyEnded = false  // (it ended by itself, an older one refuses to wait: not tried again till the panel opens anew)
    var voiceAfterStart = false  // (a voice mode chosen while she rested: her voice here once she is up, no page)
    var voiceRetry = false  // (that choice, for the retries of a start that stopped: its own, and Try again's)
    var voiceAsking = false  // (macOS asks about the microphone at a tap now: one question; the latest tap's mode)
    var voiceAskMode = ""
    var microphoneRefused = false  // (a voice mode chosen while macOS refuses the microphone: the panel leads to it)
    var voiceStopping = false  // (asked to end, not gone yet)
    var voiceRoom: String?  // (the room its program joined, as it says: this app looks from then on, lookAtVoice)
    var voiceNewerSince: Date?  // (his newer choice elsewhere, first seen then by this app's look and at each since)
    var voiceLooking: Timer?
    var voiceCut = false  // (ended whole by this app's look: as the program's own MOVED end)
    var voiceNext: String?  // (a voice mode chosen while it was still ending: started once it has gone)
    var voiceAccess = dry ? VoiceAccess.forCheck() : VoiceAccess()
    var talksHere = true  // (she can talk on this Mac, as Settings has it; where not yet, setup asks for no microphone)
    var catchingUp = false
    var calendarGivenAtLaunch = false  // (read before the first look: acquaintLook clears a grant macOS forgot)
    var voiceBack = false  // (this run of her voice here came back by itself: a restart is not a hand-over)
    var voiceHeld: String? = nil  // (a voice mode tapped before this build's one moment asked for the microphone)
    var voiceTapped = false {  // (his tap's run, her ears not on it yet: its tries stay his tap, over voiceTapOver only)
        didSet { if !voiceTapped { voiceTapOver = [] } }
    }
    var voiceTapOver = Set<String>()  // (his page's calls here, his microphone on there when he tapped and since)
    var startHeld: ((String, Bool) -> Void)? = nil  // (a check's stand-in for what a held tap does once answered)
    var thisBuild = { CatchUpAccess().build() }
    var buildMoment = CatchUpAccess(), buildMomentCalendar = AcquaintAccess()  // (this build's one moment: a check's
    var buildMomentForCheck = false  // stand-ins, with --act and VX_MOMENT: macOS never asked)
    var pageAfterMoment = false  // (setup's window closed in this build's one moment: her page opens once it is done)
    var voiceTries = 0, voiceTryAt = Date.distantPast  // (runs since one last went live; when the next may start)
    var waitingForHearing = false
    var voiceHears = false  // (her voice here has its microphone open since the press, the call still being made)
    var voiceLiveAt: Date? = nil, voiceWhy = ""  // (this run: when her agent first followed its microphone; its last words)
    var outside: Any?, tourInput: Any?
    var returnFocus: NSRunningApplication?
    var watching: Timer?  // (a stop the window waits out: space freed, a sign-in made)
    var installer: Installer?
    var repairing = false

    @objc func about() {
        NSApp.orderFrontStandardAboutPanel(options: [
            .applicationName: "Viventium AI"])
    }

    @objc func reportPressed() { savesReport() }

    func applicationMenu() {
        let menu = NSMenu(title: "Viventium AI")
        let appMenu = NSMenu(title: "Viventium AI")
        let item = NSMenuItem()
        item.submenu = appMenu
        menu.addItem(item)
        let aboutItem = NSMenuItem(title: "About Viventium AI", action: #selector(about), keyEquivalent: "")
        aboutItem.target = self
        appMenu.addItem(aboutItem)
        appMenu.addItem(.separator())
        let quitItem = NSMenuItem(title: "Turn off", action: #selector(turnOff(_:)), keyEquivalent: "q")
        quitItem.target = self
        appMenu.addItem(quitItem)
        let help = NSMenu(title: "Help")
        help.addItem(withTitle: "Save a Report", action: #selector(reportPressed), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Help", action: nil, keyEquivalent: "").submenu = help
        NSApp.mainMenu = menu
    }

    /// macOS's notice that this Mac logs out, restarts or shuts down, kept for the quit that follows (sessionEnd).
    func watchPowerOff() {
        expireNotes(logs)
        for (notice, kind) in [(NSWorkspace.willSleepNotification, "sleep"), (NSWorkspace.didWakeNotification, "wake")] {
            NSWorkspace.shared.notificationCenter.addObserver(forName: notice, object: nil, queue: nil) { _ in
                if kind == "wake" { expireNotes(logs) }
                fact(logs, "power", [("event", kind)])
            }
        }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.willPowerOffNotification, object: nil,
                                                          queue: nil) { [weak self] _ in
            self?.poweringOff = true
            self?.openedWhileLeaving = false  // (a click before it no longer counts: see the end of applicationShouldTerminate)
            note("this Mac said it logs out, restarts or shuts down")
        }
    }

    // One installer for the launch, automatic retries and a second Finder open. Only a requested
    // window comes forward. A silent update may replace the payload without opening a window.
    var firstCopy = false  // (nothing of hers is on this Mac yet: applicationDidFinishLaunching makes her folder)
    var preparingApp = false
    var startedOn: String?  // (the version her last start here began on)
    var waitedOn: String?  // (the version whose failed start was already waited out once)
    var openAfterPreparation = false
    private var versionsLookedFor = false
    /// The copy that stays looks for a version that came in beside it, now and each two minutes.
    func looksForVersions(openAfter: Bool = false) {
        guard !versionsLookedFor else { return }
        versionsLookedFor = true
        prepareInstalledApp(openAfter: openAfter)
        Timer.scheduledTimer(withTimeInterval: 120, repeats: true) { _ in self.prepareInstalledApp(openAfter: false) }
    }
    func prepareInstalledApp(openAfter: Bool) {
        let unfinished = unfinishedSetup(at: installed, source: appSource)
        if openAfter {
            openAfterPreparation = true
            if unfinished || needsRuntimeAdoption(at: installed, source: appSource) {
                NSApp.setActivationPolicy(.regular)
                if unfinished {  // (as on a new Mac: firstInstall)
                    (firstWindow, accountsWaited) = (true, true)
                    firstPicture()
                } else {
                    say(.moving(said: olderInstall(at: installed) ? movingNote() : "Getting your conversation ready. Your files stay on this Mac."))
                }
                window?.makeKeyAndOrderFront(nil)
                comeForward()
            }
        }
        guard !preparingApp else { return }
        preparingApp = true
        DispatchQueue.global().async {
            let outOfSpace: Bool
            do {
                try installPackagedRuntime()
                outOfSpace = false
            } catch {
                outOfSpace = (error as? CocoaError)?.code == .fileWriteOutOfSpace
            }
            DispatchQueue.main.async {
                self.preparingApp = false
                let open = self.openAfterPreparation
                self.openAfterPreparation = false
                if open || (unfinished && self.window?.isVisible == true) {
                    if unfinishedSetup(at: installed, source: appSource) {
                        if outOfSpace { self.stopped("disk 4", last: "") }
                        else { self.say(.failed(said: "Setup could not resume safely. Your files are intact. Try again.")) }
                    } else { self.opening() }
                } else if case .moving = self.moment, self.window?.isVisible == true {
                    if olderInstall(at: installed) { self.say(.moving(said: movingNote())) } else { self.opening() }
                } else if self.moment.didNotStart, self.window?.isVisible == true,
                          endedStart(began: self.startedOn, now: releaseStamp(), coming: false, preparing: false) == "opens" {
                    self.networkWait?.cancel()
                    self.networkWait = nil
                    self.opening()  // (it was the version before that did not start)
                }
                // (no switch at work, here or in another copy: the version in place is the one that stays)
                if !FileManager.default.fileExists(atPath: installed.path + "-update.json") { MacWorkspace.shared.renew() }
            }
        }
    }

    func resumingFirstInstall() -> Bool {
        guard packaged && unfinishedSetup(at: installed, source: appSource) else { return false }
        prepareInstalledApp(openAfter: true)
        return true
    }

    /// The very first open: her folder is made while her window already stands. All the rest of a launch comes after it.
    func firstInstall(_ copy: @escaping () throws -> Void, then go: @escaping () -> Void) {
        preparingApp = true
        openAfterPreparation = true  // (opened once more meanwhile: this window)
        firstWindow = true
        face.act = { [weak self] in self?.act($0) }  // (a Connect pressed already is kept: connect)
        firstPicture()
        DispatchQueue.global(qos: .userInitiated).async {
            let failed = Result { try copy() }
            DispatchQueue.main.async {
                if case .failure(let error) = failed { folderFailed(error) }
                self.preparingApp = false
                self.openAfterPreparation = false
                go()
            }
        }
    }

    /// The first setup's window is the list of accounts itself from its first picture: the app brings that list along, and what
    /// gets this Mac ready goes on behind it, without a word.
    func firstPicture() {
        if accounts.isEmpty { accounts = setupAccounts(broughtAccounts()) ?? [] }
        firstPictured = true
        say(accounts.isEmpty ? .opening : .accounts)
    }
    /// What is given on the first picture and kept in her folder: as soon as that is there.
    func onceHere(_ go: @escaping () -> Void) {
        guard preparingApp && openAfterPreparation else { return go() }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { [weak self] in self?.onceHere(go) }
    }
    func broughtAccounts() -> Data? {
        Bundle.main.url(forResource: "SetupAccounts", withExtension: "json").flatMap { try? Data(contentsOf: $0) }
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        if firstCopy {
            firstCopy = false
            return firstInstall(installPackagedRuntime) { self.applicationDidFinishLaunching(note) }
        }
        // An empty saved answer means a previously granted calendar was forgotten by this build.
        let prior = readJSON("\(acquaintFolder)/permissions.json")["calendar"] as? String
        calendarGivenAtLaunch = prior == "granted" || prior == ""
        applicationMenu()
        watchPowerOff()
        if packaged && requiresManualInstall(at: installed) {
            NSApp.setActivationPolicy(.regular)
            say(.manualUpdate)
            return
        }
        panel.act = { [weak self] in self?.act($0) }
        face.act = { [weak self] in self?.act($0) }
        let holder = NSViewController()
        holder.view = panel
        popover.contentViewController = holder
        popover.behavior = .transient
        popover.delegate = self
        for name in [NSWindow.willBeginSheetNotification, NSMenu.willSendActionNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(interruptTour(_:)), name: name, object: nil)
        }
        if !opened { readTalks() }  // (a copy that opens her: opening)
        // Opened again by a person while this runs (the Dock, Launchpad, Spotlight): her page, or her start.
        DistributedNotificationCenter.default().addObserver(forName: openNote, object: openNoteObject, queue: .main) { note in
            if note.object as? String == openNoteObject { self.openAsked(attended: note.userInfo?["pagePrepared"] as? Bool != true) }
        }
        DistributedNotificationCenter.default().addObserver(forName: copiesNote, object: openNoteObject, queue: .main) { note in
            if note.object as? String == openNoteObject { self.copySaid(note.userInfo ?? [:]) }
        }
        place()
        if packaged && (!opened || updateRelaunch) { looksForVersions(openAfter: adoptingOpen) }
        windowShown = { [weak self] in
            // (just opened by a person, no window of hers made yet: it is what they wait for, so the relaunch brings it)
            self?.window?.isVisible == true || MacWorkspace.shared.visible || (personOpen && self?.window == nil && self?.staysWithPage != true)
        }
        // (a copy an open started only for her window, her mark switched off: nothing of it is left to show once the
        // window closes, so it goes, as the open itself would have; never her Quit, which stops her)
        workspaceEndsApp = { [weak self] in
            guard let self else { return false }
            return (pageOnOpen || self.staysWithPage) && !keeping && !self.markWanted && self.starter == nil && self.window?.isVisible != true
        }
        workspaceClosed = { if workspaceEndsApp() { exit(0) } }
        workspaceWhole = { [weak self] in self?.pageAtDone() }
        installWaits = { [weak self] in
            guard let self else { return false }
            // A click starts work before the next account poll can report it. (Turned off: the update goes in as she
            // leaves, with no open after it. Put in sooner, it brought back someone just turned off.)
            return self.turningOff || self.waitingForAccess || self.starter != nil || self.behind != nil || !self.pendingAccounts.isEmpty || !self.cancellingAccounts.isEmpty
                || self.accounts.contains { $0.signingIn == true }
                || talkedJustNow()  // (put in then, it took her window and her voice away in the middle of a sentence)
        }
        typedNotSent = { MacWorkspace.shared.typedNotSent($0) }
        #if canImport(Sparkle)
        // Whichever copy runs hosts the updater, from the first open (Connect, before any sign-in) to the keeper; the
        // updater's lock keeps it to one. A copy that found it taken tries again each minute (the window's copy goes).
        silentUpdates.start(onFinished: updatesOnOpen ? { self.opening() } : nil)
        Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { _ in
            if silentUpdates.updater == nil { silentUpdates.start() }
        }
        #endif
        if updateRelaunch {
            let mark = takeRelaunchMark()
            noteRelaunch(window: mark.open)
            refresh()
            if mark.open {
                NSApp.setActivationPolicy(.regular)
                opening(attended: false)
            }
        } else if opened { opening() } else if !updatesOnOpen && !adoptingOpen { refresh() }
        if pageOnOpen && !dry { go(URL(string: page)!) }  // (the open that started this copy went: her window, here)
        Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { _ in
            guard !self.turningOff else { return }
            if self.moment != .pageBuild { self.readAccounts() }
            self.leftAtDone()
            self.pageAtDone()
            self.showDot()
            self.tapStillHis()  // (his page's calls his tap goes over: still on, or his newer choice)
            if self.voiceCanStart { if self.onScreen && !self.tourOpened { self.readyVoice() } } else { self.dropReady() }  // (replaced: loaded anew)
            self.resumeVoice()  // (her voice here kept on: back by itself once she is up again)
            self.phoneLineStillTrue()
            self.remindersLook()
        }
        Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { _ in
            guard !self.turningOff else { return }
            self.followTour()
            self.allowAgain()
        }
        hearCalendar()
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { _ in
            guard !self.turningOff else { return }
            self.handOver()
            self.refresh()
            MainActor.assumeIsolated {
                MacWorkspace.shared.tellUpdate(FileManager.default.fileExists(atPath: installed.path + "-update.json"))
                MacWorkspace.shared.aloneNow()
                MacWorkspace.shared.stillAnswers()
            }
            self.acquaintLook()  // (the calendar note, as macOS allows it)
        }
        var rounding = false  // (one ./vx keep at a time, as refresh: a round still at work when the next is due skips it)
        let round = {
            guard keeping || self.keepsMeanwhile, !self.turningOff, !rounding else { return }
            rounding = true
            DispatchQueue.global().async {
                if packaged, !keepsInPlace(at: installed, source: appSource) {
                    return DispatchQueue.main.async { rounding = false }
                }
                let allowed = keep { run in DispatchQueue.main.async { self.roundRun = run } }
                DispatchQueue.main.async { rounding = false; self.roundRun = nil; self.blocked = !allowed; self.refresh() }
            }
        }
        if keeping { round() }
        Timer.scheduledTimer(withTimeInterval: 120, repeats: true) { _ in round() }
    }

    /// Whether this copy brings back a part of her that stopped, as the keeper does, though it is not the keeper: only
    /// while none runs (macOS reads the login file at the next login: vx open_at_login; or opening at login is off), once
    /// she was up while this copy ran, and never beside a start, a window or a question of its own. The dev copy never.
    /// (Never `firstWindow` here: it stays true when setup's window is closed and she is opened from the mark.)
    var keepsMeanwhile: Bool {
        ran && instance != "dev" && !attendingOpen && !waitingForAccess && starter == nil && behind == nil && installer == nil
            && window?.isVisible != true && !otherCopies().contains(where: \.keeper)
    }

    // Her mark is there whenever she runs, unless switched off in Settings (logs/menubar.off), and always while
    // macOS is blocking the keeper: then it is the one place that says so and leads to the fix.
    func place() {
        let wanted = markWanted && !keeperMarks
        if wanted, item == nil {
            item = NSStatusBar.system.statusItem(withLength: instance == "dev" ? NSStatusItem.variableLength : NSStatusItem.squareLength)
            item?.button?.toolTip = instance == "dev" ? "Viventium AI (development)" : "Viventium AI"
            item?.button?.target = self
            item?.button?.action = #selector(clicked)
            item?.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        } else if !wanted {
            if let shown = item {
                popover.performClose(nil)
                NSStatusBar.system.removeStatusItem(shown)
                item = nil
            }
            if !keeperMarks { markGone() }
        }
    }

    var markWanted: Bool { blocked || !here("menubar.off") }

    /// What her clock could tell nobody stands on the screen, once each: until it is pressed or closed, or she has told it herself.
    /// One copy of the app shows it, and says so to the clock (core/clock.py app_shows; no .pid name: vx takes those for its own parts). Never over setup.
    func remindersLook() {
        guard !dry, !turningOff, !settingUp else { return }
        guard !besideKeeper else {  // (the keeper's from now on)
            reminderPanel?.orderOut(nil)
            (reminderPanel, reminderKeys, showsReminders) = (nil, [], false)
            return
        }
        guard !NSScreen.screens.isEmpty else { return }
        if !showsReminders {
            showsReminders = true
            try? "\(getpid())".write(toFile: "\(logs)/.reminders-shown-by", atomically: true, encoding: .utf8)
        }
        let seen = Set(((try? String(contentsOfFile: "\(logs)/.reminders-seen", encoding: .utf8)) ?? "").split(separator: "\n").map(String.init))
        let waiting = Array(remindersWaiting().filter { !seen.contains($0.key) }.prefix(4)), keys = waiting.map(\.key)  // (the rest behind them)
        guard keys != reminderKeys else { return }
        reminderKeys = keys
        reminderPanel?.orderOut(nil)
        reminderPanel = nil
        guard !waiting.isEmpty else { return }
        let ends = { [weak self] in
            self?.reminderPanel?.orderOut(nil)
            // (kept for as long as they wait: this app opened again does not bring them back)
            let still = seen.intersection(remindersWaiting(includingDelivery: true).map(\.key)).union(keys)
            try? still.joined(separator: "\n").write(toFile: "\(logs)/.reminders-seen", atomically: true, encoding: .utf8)
            self?.remindersLook()
        }
        reminderPanel = ReminderPanel(waiting, open: { [weak self] in ends(); self?.act("page") }, close: ends)
        reminderPanel?.shows()
    }
    var reminderPanel: ReminderPanel?
    var reminderKeys = [String]()
    var showsReminders = false

    /// Her mark switched off in Settings: her voice here has no control left, so it ends, and neither its kept mark nor
    /// a held tap brings it back (her mark on again, it starts at his next tap).
    func markGone() {
        guard voice != nil || voiceHeld != nil || FileManager.default.fileExists(atPath: voiceKept) else { return }
        voiceHeld = nil
        keepVoice(false)
        stopVoice()
        note("her voice here: the menu bar is off; it stays off")
    }

    // Her Telegram bot's own page, when a bot is connected (its name is kept by the settings package).
    func bot() -> URL? {
        guard let data = FileManager.default.contents(atPath: "\(logs)/telegram-bot.json"),
              let found = try? JSONSerialization.jsonObject(with: data) as? [String: String],
              let name = found["bot"]?.trimmingCharacters(in: CharacterSet(charactersIn: "@")), !name.isEmpty else { return nil }
        return URL(string: "https://t.me/\(name)")
    }

    var now: Now {
        blocked ? .blocked : !look.recoveryReason.isEmpty ? .recovery : up ? .ready : starting != nil || pending ? .starting :
            connected ? .connected : silent ? .silent : .resting
    }

    /// One `./vx status` at a time (on the main thread, where every refresh is asked): one asked while one is at work runs
    /// once after it, never beside it. Before, the 5 s timer started one each time, and while a disk hung (every lsof
    /// then hung with it) they piled up; the mark keeps the last status until the one at work answers.
    var refreshing = false, refreshAgain = false
    var askedAhead = false, upSince: Date?  // (askAhead)
    var startsEnded = 0  // (how many starts of this app's have said how they stand)
    var prepared: String?  // (the version her page was made ready for: prepare)

    private var checkedPlans = false, checkingPlans = false
    private var planRows = [SetupAccount]()
    private var checkedBrowser = Set<String>()
    private var offeringBrowser = false, waitingForReturn = false

    private var checkInput: Pipe?
    private var workersWereDown = false
    private var nextPlanCheck: TimeInterval = 0, checkDelay: TimeInterval = 5
    private var checksVisible: Bool { firstWindow ? window?.isVisible == true : MainActor.assumeIsolated { MacWorkspace.shared.visible } }
    private func checkPlans() {
        guard packaged else { return }
        guard checksVisible && !turningOff else {
            try? checkInput?.fileHandleForWriting.close()
            return
        }
        guard !checkingPlans, !approvalInProgress, !pageHolds, !switchHolds, jobsBehind == nil else { return }
        if firstWindow && NSApp.isActive { offerBrowser() }
        let down = here("workers-down")
        if workersWereDown && !down { checkedPlans = false; nextPlanCheck = 0; checkDelay = 5 }
        workersWereDown = down
        let pending = firstWindow ? accounts.contains { $0.setupCheck?.pending == true } : !checkedPlans
        guard up, here(".setup-look") || pending && ProcessInfo.processInfo.systemUptime >= nextPlanCheck else { return }
        checkingPlans = true
        DispatchQueue.global(qos: .utility).async {
            try? FileManager.default.removeItem(atPath: "\(logs)/.setup-look")
            let result = vx(["setup-accounts", "check"], started: { run in
                DispatchQueue.main.async {
                    self.checkInput = run.standardInput as? Pipe
                    if self.turningOff || !self.checksVisible { try? self.checkInput?.fileHandleForWriting.close() }
                }
            })
            let rows = setupAccounts(result.said.data(using: .utf8))
            DispatchQueue.main.async {
                self.checkInput = nil
                self.checkingPlans = false
                guard self.checksVisible, let rows else { return }
                self.planRows = rows
                let pending = rows.contains { $0.setupCheck?.pending == true || $0.signingIn == true || $0.checking == true }
                self.checkedPlans = !self.firstWindow && !pending
                self.nextPlanCheck = pending ? ProcessInfo.processInfo.systemUptime + self.checkDelay : 0
                self.checkDelay = pending ? min(60, self.checkDelay * 2) : 5
                if self.firstWindow { self.readAccounts() }
                else { self.offerBrowser() }
            }
        }
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        waitingForReturn = false
        checkedBrowser.removeAll()  // A different browser profile may now be active.
        if packaged { offerBrowser() }
    }

    private func offerBrowser(_ request: String? = nil) {
        guard !offeringBrowser, !waitingForReturn, checksVisible, !turningOff, !approvalInProgress,
              !pageHolds, !switchHolds, jobsBehind == nil else { return }
        let rows = firstWindow ? accounts : planRows
        for row in rows where row.disabled == true || row.signedIn == false {
            checkedBrowser.remove(row.id)
            face.extensions[row.id] = nil
        }
        let choices = SetupBrowser.eligible(rows).filter { request == nil ? !checkedBrowser.contains($0) : $0 == request }
        guard !choices.isEmpty else { return }
        offeringBrowser = true
        SetupBrowser.offer(choices, requested: request != nil, checked: { [weak self] id, state in
            guard let self else { return }
            self.checkedBrowser.insert(id)
            let changed = self.face.extensions.updateValue(state, forKey: id) != state
            if changed && self.firstWindow && self.moment == .accounts { self.say(.accounts) }
        }, finished: { [weak self] opened in
            self?.offeringBrowser = false
            self?.waitingForReturn = opened
        }) { [weak self] id in
            guard let self else { return false }
            return self.checksVisible && !self.turningOff && !here(".setup-look") && !self.approvalInProgress && !self.pageHolds && !self.switchHolds && self.jobsBehind == nil
                && SetupBrowser.eligible(self.firstWindow ? self.accounts : self.planRows).contains(id)
        }
    }

    func refresh() {
        guard !refreshing else { refreshAgain = true; return }
        refreshing = true
        let ends = startsEnded
        DispatchQueue.global().async {
            let status = vx(["status", "look"]).said  // (what show reads and no more: this one comes every five seconds, all day)
            DispatchQueue.main.async {
                self.refreshing = false
                if ends == self.startsEnded { self.show(status) } else { self.refreshAgain = true }  // (asked before a start ended: old)
                if self.refreshAgain { self.refreshAgain = false; self.refresh() }
            }
        }
    }

    func show(_ status: String) {  // what `./vx status` says, as the mark and its panel show it
        place()
        if !blocked {
            up = isUp(status)
            silent = mute(status)
            look.mindFailure = mindFailure(status)
            look.recoveryReason = restoreReason(status)
            look.recoveryFailed = status.contains("restore blocked: yes")
            pending = asking(status)
            connected = awaitingAnswer(status)
            if up || connected { ran = true }
            leavesUnattended()
        }
        showMark()
        if !dry { askAhead(); checkPlans() }
        tick()
        prepare()
    }

    /// Her page, ready behind a window nobody has opened yet, once for each version and only while nothing is being set up:
    /// so the first opening after a start of this Mac is at once too. Not while this app came before its parts (an update that
    /// still moves in): a page from before does not know that nobody sees it, and would take a place in a room.
    func prepare() {
        guard keeping, up, !blocked, !firstWindow, !settingUp, !turningOff, window?.isVisible != true, look.recoveryReason.isEmpty,
              prepared != releaseStamp(), !(packaged && needsRuntimeAdoption(at: installed, source: appSource)), let url = URL(string: page),
              MainActor.assumeIsolated({ MacWorkspace.shared.prepare(url) }) else { return }
        prepared = releaseStamp()
    }

    /// In the first setup too, behind setup's window, from the moment her page's server answers: it stands whole when she is ready.
    /// Looked for as long as that start is at work: on a busy Mac the server's first answer took more than a minute, and her
    /// window then came minutes after Done.
    func prepareAtSetup() {
        guard packaged, !dry, firstWindow, starting != nil, !turningOff, let url = URL(string: page) else { return }
        if WorkspaceListener.current(url) != nil, MainActor.assumeIsolated({
            MacWorkspace.shared.starts = true  // (it is told so before its first line: it says nothing of her not being there yet)
            return MacWorkspace.shared.prepare(url) || MacWorkspace.shared.isMade  // (else short of memory now: once it no longer is)
        }) { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in self?.prepareAtSetup() }
    }

    /// Her mark is pale while she rests, has stopped or goes, and only then. A start at work is no rest, this app's or not:
    /// opened again, her window stood there with Talk lit, and the V over it was pale for 27 s, until ./vx had her mind's
    /// first answer.
    var coming: Bool { starting != nil || pending || connected }
    var pale: Bool { turningOff || !up && !coming }

    func showMark() {
        item?.button?.image = mark(dim: pale, dot: markDot.color != nil)
        showDot()
    }

    /// The voice mode on now, as a dot on her mark: orange On, white Quiet, dark grey Listen, none
    /// for chat only. Read from her open conversations (cheap: a folder of small files), so it is true with the panel shut.
    func showDot() {
        guard let button = item?.button else { return }
        if markDot.superview !== button {
            markDot.frame = button.bounds
            markDot.autoresizingMask = [.width, .height]
            button.addSubview(markDot)
        }
        let mode = voiceNow()
        let had = markDot.color != nil
        markDot.color = mode.flatMap { voiceDots[$0] }
        button.setAccessibilityValue(["ears": "Talk", "wing": "Quiet", "listen": "Listen"][mode ?? ""] ?? "Chat only")
        if had != (markDot.color != nil) { button.image = mark(dim: pale, dot: markDot.color != nil) }
    }

    /// The mode a microphone of this Mac is open in: her own status says it, and until her ears are on it, her voice here
    /// (its first words kept from the press: call/mac_voice.py FirstWords).
    /// (Her page's own word counts while a start is at work too; once Quit is pressed none does.)
    func voiceNow() -> String? {
        if pale { return nil }
        return liveVoice() ?? (up ? voiceMode(ears: voiceHears, mode: look.mode) : nil)
    }

    /// Every look at her (five seconds): while the panel is open, or a place asked for waits on a sign-in, what the panel
    /// shows is asked again, never a copy redrawn ("Switches after this call" stayed after it switched).
    func tick() {
        if shown || asked != nil { read() }
    }

    /// What the panel shows, asked once before anybody opens it: opened first, it had an empty band for 4 s where the places
    /// come. As soon as a voice mode is on, else a minute after she is up: Talk goes on by itself only behind her first hello.
    func askAhead() {
        upSince = up ? upSince ?? Date() : nil
        guard let upSince, !look.read, !askedAhead, liveVoice() != nil || Date().timeIntervalSince(upSince) > 60 else { return }
        askedAhead = true
        read()
    }

    @objc func interruptTour(_ notice: Notification) {
        if tourOpened { popover.performClose(nil) }
    }

    func followTour() {
        let now = Date().timeIntervalSince1970
        let data = FileManager.default.contents(atPath: ownPath("state/core/asks/control.json"))
        let lit = tour.step(now: now, cue: up && item != nil ? data.flatMap(tourCue) : nil)
        defer { if onScreen { tour.shown(now: now) } }  // (drawn in the open panel at this look: its time starts)
        guard lit != highlight else { return }
        // The person may already be choosing a file when the first cue arrives.
        if lit != nil, !popover.isShown, NSApp.windows.contains(where: { $0.attachedSheet != nil }) {
            tour.reset()
            return
        }
        highlight = lit  // (one control, or several lit at once: "wing,settings")
        if let lit {
            if popover.isShown { draw() } else { open(forTour: true) }
            note("tour highlighted \(lit)")
        } else if tourOpened {
            popover.performClose(nil)
        } else if popover.isShown {
            draw()
        }
    }

    func draw() {
        let notice = waitingForHearing && told.isEmpty ? "Getting local speech ready. You can still type." : told
        panel.show(now, look, note: notice, signIns: asked == nil ? [] : plans.filter { plan in
            look.places.first { $0.id == asked }?.plans.contains(plan.id) ?? false
        }, bot: bot() != nil, highlight: highlight, microphone: microphoneRefused)
        popover.contentSize = panel.fittingSize
    }

    @objc func clicked() {
        if popover.isShown { popover.performClose(nil) } else { open() }
    }

    func open(forTour: Bool = false) {
        guard let button = item?.button else { return }
        returnFocus = NSApp.isActive ? nil : NSWorkspace.shared.frontmostApplication
        tourOpened = forTour
        popover.behavior = forTour ? .applicationDefined : .transient
        // (its first drawing shows the mode on now, as the dot on her mark does: what ./vx says comes a moment later. A press
        // still being saved, or her voice here still starting or ending, stays what the row shows)
        if up, voiceMade == voiceSaved, !voiceStopping, !voiceAfterStart {
            let on = voiceNow()
            if on != nil || voice == nil { look.ears = on != nil }
            if let on { look.mode = on == "ears" ? "talk" : on }
        }
        draw()
        // Give the panel the keyboard without raising the conversation over the app in front.
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        if forTour {
            // The global monitor only sees clicks in other apps. Let the first click or keystroke reach the page.
            tourInput = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .keyDown]) { [weak self] event in
                if let self, self.tourOpened, event.window !== self.panel.window, event.window !== self.item?.button?.window {
                    self.popover.performClose(nil)
                }
                return event
            }
        } else {
            popover.contentViewController?.view.window?.makeKey()
        }
        outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in
            self?.popover.performClose(nil)
        }
        read()
    }

    func popoverDidShow(_ notification: Notification) {
        onScreen = true
        if !tourOpened { readyVoice() }
        tour.shown(now: Date().timeIntervalSince1970)  // (a panel opened for her tour: the ring's time starts as it appears)
    }

    func popoverWillClose(_ notification: Notification) {
        // A click on a control activates the app. Give the keyboard back before AppKit picks the conversation.
        defer { returnFocus = nil }
        guard NSApp.isActive, let app = returnFocus, !app.isTerminated, !app.isHidden else { return }
        if let hit = NSApp.currentEvent, hit.type == .leftMouseDown || hit.type == .rightMouseDown,
           hit.window !== panel.window, hit.window !== item?.button?.window { return }
        app.activate(options: [])
    }

    func popoverDidClose(_ notification: Notification) {
        onScreen = false
        dropReady()
        voiceReadyEnded = false
        tour.reset()  // (a click closes her tour at once, rings still to come too, and it opens no second time)
        panel.clearExplanation()
        if let tourInput { NSEvent.removeMonitor(tourInput) }
        tourInput = nil
        if let outside { NSEvent.removeMonitor(outside) }
        outside = nil
        told = ""
        highlight = nil
        tourOpened = false
    }

    /// What the panel shows, asked again (./vx settings menu); then, if a dimmed place was clicked and can run now, she
    /// switches to it.
    func read() {
        let waiting = asked, before = (voice: voiceSaved, place: placeSaved)
        let answered = { (said: String, signIns: [(id: String, on: Bool)]) in
            if let json = parse(said) {
                if json["pending"] as? Bool == true {
                    self.look.recoveryReason = json["reason"] as? String ?? self.look.recoveryReason
                    if self.popover.isShown { self.draw() }
                    return
                }
                var settings = self.lit(Look(json), voice: self.voiceMade != before.voice, place: self.placeMade != before.place)
                settings.mindFailure = self.look.mindFailure
                settings.recoveryReason = self.look.recoveryReason
                settings.recoveryFailed = self.look.recoveryFailed
                self.look = settings
                self.talksHere = settings.voiceAvailable
                if self.voice != nil && !self.voiceStopping { self.look.ears = true }  // (her voice here is on, before
                if self.microphoneRefused && self.voiceAccess.now() == "allowed" { self.microphoneRefused = false }
            }
            self.plans = signIns
            if let waiting, self.asked == waiting, self.look.places.first(where: { $0.id == waiting })?.need.isEmpty == true {
                self.asked = nil
                self.change(["profile": waiting])
            }
            if self.popover.isShown { self.draw() }
        }
        if dry { return answered(vx(["settings", "menu"]).said, waiting == nil ? plans : subscriptions()) }
        DispatchQueue.global().async {
            let said = vx(["settings", "menu"]).said
            let signIns = waiting == nil ? self.plans : subscriptions()
            DispatchQueue.main.async { answered(said, signIns) }
        }
    }

    /// `said` with what was pressed since it was asked for: a voice mode, or a place (its check may take minutes).
    func lit(_ said: Look, voice: Bool, place: Bool) -> Look {
        var said = said
        if voice { (said.ears, said.mode) = (look.ears, look.mode) }
        if place { (said.profile, said.applying, said.waitingFor, said.why) = (look.profile, look.applying, look.waitingFor, look.why) }
        return said
    }

    /// One change from the panel, shown at once, then made through the settings package (./vx settings menu apply).
    func change(_ want: [String: Any], then: ((Bool) -> Void)? = nil) {
        if let ears = want["ears"] as? Bool { look.ears = ears }
        if let mode = want["mode"] as? String { look.mode = mode }
        if let profile = want["profile"] as? String { look.profile = profile; look.applying = "restarting" }
        told = ""
        if popover.isShown { draw() }
        let body = String(data: try! JSONSerialization.data(withJSONObject: want, options: .sortedKeys), encoding: .utf8)!
        let place = want["profile"] != nil
        if place { placeMade += 1 } else { voiceMade += 1 }
        let before = place ? (voice: voiceSaved, place: placeMade) : (voice: voiceMade, place: placeSaved)
        note("panel: \(want.keys.sorted().joined(separator: ", "))")
        let answered = { (said: String) in
            var saved = false
            if place { self.placeSaved += 1 } else { self.voiceSaved += 1 }
            if let json = parse(said) {
                saved = json["ok"] as? Bool ?? false
                if let menu = json["menu"] as? [String: Any] {
                    var result = Look(menu)
                    // A successful save can still report the open room's previous mode.
                    if saved, let mode = want["mode"] as? String { result.mode = mode }
                    self.look = self.lit(result, voice: self.voiceMade != before.voice, place: self.placeMade != before.place)
                }
                self.told = saved ? "" : json["why"] as? String ?? ""
            } else {
                self.told = "That did not change. Try again in a moment."
            }
            if self.voice != nil && !self.voiceStopping { self.look.ears = true }  // (her voice here is on, before her
            if self.popover.isShown { self.draw() }                                // own status says so)
            then?(saved)
        }
        if dry && !changesForCheck { return answered(vx(["settings", "menu", "apply"], input: body).said) }
        (want["profile"] == nil ? changes : DispatchQueue.global()).async {
            let said = vx(["settings", "menu", "apply"], input: body).said
            DispatchQueue.main.async { answered(said) }
        }
    }

    /// A press on something in the panel ends her tour: its light goes, and the panel is one they opened themselves.
    func endTour() {
        guard highlight != nil else { return }
        tour.reset()
        highlight = nil
        tourOpened = false
        popover.behavior = .transient
        if popover.isShown { draw() }
    }

    func act(_ what: String) {
        if what == "report" { return savesReport() }
        guard !repairing else { return }
        endTour()
        Asked.press()
        if popover.isShown && (what == "page" || what == "settings") {
            returnFocus = nil
            popover.performClose(nil)
        }
        switch what {
        case "ears", "wing", "listen":  // (a voice mode, one tap: its mode, then her voice here; the mode on, tapped
            if settingUp { return openAsked() }  // (her first conversation begins in her window, as for "page")
            let mode = what == "ears" ? "talk" : what  // again: chat only)
            if voiceMode(ears: (up || voice != nil) && look.ears, mode: look.mode) == what {
                stopVoice()  // (her voice here ends; a call on her page on this Mac: its microphone asked off, as before)
                keepVoice(false)  // (chat only: his choice; it stays off)
                return change(["ears": false])
            }
            // (her voice here on: only its mode, never a second microphone; his page's call on this Mac: his tap wins,
            // her voice comes here and the page's microphone goes quiet: call/mac_voice.py)
            if voice != nil && !voiceStopping { return change(["mode": mode]) }
            if voiceOnPhone() {  // (his phone's call has her voice: nothing saved, nothing lit, one line says where)
                told = onPhoneLine
                if dry { print("told \(told)") }
                if popover.isShown { draw() }
                return
            }
            hearHim(mode)
        case let place where place.hasPrefix("place:"):
            let id = String(place.dropFirst(6))
            guard let chosen = look.places.first(where: { $0.id == id }) else { return }
            if id == look.profile && (!id.hasPrefix("small-") || chosen.need.isEmpty) { return }
            switch chosen.need {
            case "": change(["profile": id])
            case "signin":  // (its sign-ins, here; once one is made, she switches to it by herself)
                asked = id
                if dry { return print("sign-ins: " + subscriptions().filter { chosen.plans.contains($0.id) }.map { $0.id }.joined(separator: " ")) }
                draw()
                read()
            default: go(URL(string: page + "/settings#accounts")!)
            }
        case let plan where plan.hasPrefix("signin:"):
            let id = String(plan.dropFirst(7))
            note("started the \(planNames[id] ?? id) sign-in")
            if dry { _ = vx(["subscriptions", id]); return }
            if firstWindow, let account = accounts.first(where: { $0.connect == id }) {
                accountErrors[account.id] = nil
                connect(account)
            } else if id == "chatgpt_mind" {
                go(URL(string: page + "/settings#account-openai")!)
            } else {
                DispatchQueue.global().async { _ = vx(["subscriptions", id]); DispatchQueue.main.async { self.read() } }
            }
        case let item where item.hasPrefix("extension:"):
            offerBrowser(String(item.dropFirst("extension:".count)))
        case let item where item.hasPrefix("check:"):
            let id = String(item.dropFirst(6))
            guard accounts.contains(where: { $0.id == id && $0.disabled != true }),
                  let plan = ["anthropic": "claude-code", "openai": "chatgpt_mind", "xai": "grok_mind"][id] else { return }
            change(["retry_plan": plan]) { [weak self] _ in self?.readAccounts() }
        case let item where item.hasPrefix("recheck:"):
            recheckAccount(String(item.dropFirst(8)))
        // Its page was closed or lost. Only the provider's own program knows that page's address, so the open sign-in ends
        // and a new one opens (connect, as the first one ends).
        case let item where item.hasPrefix("page-again:"):
            let id = String(item.dropFirst("page-again:".count))
            guard accounts.contains(where: { $0.id == id && ($0.canCancel || $0.ownTool) }), !queuedAccounts.contains(id)
            else { return }  // (its page is on its way, and opens by itself)
            act("reopen-signin:\(id)")
            if cancellingAccounts.contains(id) { pageAgain = id }
        case let item where item.hasPrefix("cancel-signin:") || item.hasPrefix("expire-signin:") || item.hasPrefix("reopen-signin:"):
            let id = String(item.drop(while: { $0 != ":" }).dropFirst())
            // Only the person's Cancel can withdraw a newer request for the same page.
            if jobsBehind == id || item == "cancel-signin:codex" { jobsBehind = nil }
            if pageAgain == id { pageAgain = nil }
            // Reopening the browser keeps the original press, including a yes arriving across Done.
            if !item.hasPrefix("reopen-signin:"), pendingAccounts.contains(id) || queuedAccounts.contains(id) || accounts.contains(where: { $0.id == id && $0.canCancel }) {
                onceHere { try? FileManager.default.removeItem(atPath: "\(logs)/.first-pressed-\(id)") }
            }
            if queuedAccounts.contains(id) {  // (no page is open yet: only the press is taken back)
                withdrawQueued(id)
                getProgram()  // (its program's download ends with it)
                return say(.accounts)
            }
            guard let account = accounts.first(where: { $0.id == id && ($0.canCancel || $0.ownTool) }) else {
                if pendingAccounts.contains(id) { cancelsSoon.insert(id) }  // (just opened: ended by the first look that sees it)
                return
            }
            guard cancellingAccounts.insert(id).inserted else { return }
            if account.ownTool && (pendingAccounts.contains(id) || !account.canCancel) {  // (its own tool waits, started here: ended here, and connect() says the rest)
                if let run = approvalRuns[id] { run.terminate() }
                else if !pendingAccounts.contains(id) { cancellingAccounts.remove(id) }
                return
            }
            DispatchQueue.global().async {
                let result = account.ownTool
                    ? vx(["settings", "apply"], input: #"{"sign_in_cancel":"claude"}"#)
                    : vx(["subscriptions", account.connect, "--cancel"])
                DispatchQueue.main.async {
                    self.cancellingAccounts.remove(id)
                    // The original login owns its approval lock until it finishes.
                    if result.code == 0 { self.accountErrors[id] = nil }
                    self.readAccounts()
                }
            }
        case "more-accounts":
            takesDoneBack()
            moreAccounts.toggle()
            if !moreAccounts, let key = editingKey, !setupRows(accounts, checked: accountsChecked, more: false, busy: pendingAccounts)
                .rows.contains(where: { $0.key == key }) { closeKey() }  // (the field goes with its row)
            say(.accounts)
        case "done": leaveAccounts()
        case let pick where pick.hasPrefix("voice:"):  // (a voice of setup's row, "voice:ROW:VOICE")
            guard var voice = voiceRow, let one = voice.voices.first(where: { $0.press == pick }) else { return }
            hush()
            for i in voice.voices.indices { voice.voices[i].on = voice.voices[i].press == pick }
            let before = voiceRow
            (voiceRow, voiceSays) = (voice, "")
            voicePresses += 1
            voiceSaving += 1
            let press = voicePresses
            say(.accounts)
            change(["voice": ["id": one.id, "voice": one.voice]]) { [weak self] saved in
                guard let self else { return }
                self.voiceSaving -= 1
                defer { if self.voiceSaving == 0 && self.accountsStep == .done { self.deferredOpen ? self.readAccounts() : self.pageAtDone() } }  // (Done waited for it)
                guard press == self.voicePresses else { return }  // (pressed again since: that press has its own answer)
                self.voicePresses += 1
                guard !saved else { return }
                if self.accountsStep == .done { self.takesDoneBack() }  // (the step stays, with why in its row)
                (self.voiceRow, self.voiceSays) = (before, self.told.isEmpty ? "That did not change. Try again." : self.told)
                if self.firstWindow && self.moment == .accounts { self.say(.accounts) }
            }
        case "hear": hear()
        case let use where use.hasPrefix("use:"):  // (a found account's switch: "use:ID:LINE:1", as Settings' own switch)
            let parts = use.split(separator: ":").map(String.init)
            guard parts.count == 4 else { return }
            let on = parts[3] == "1", line = AccountLine(id: parts[1], line: parts[2]), pressed = Date()
            takesDoneBack()
            if let account = accounts.first(where: { $0.use == line }) {
                accountErrors[account.id] = nil
                if !on, [jobsBehind, ownPage?.row].contains(account.id) { endsJobs() }
            }
            note("set up: \(parts[1]) \(on ? "on" : "off")")
            switched[line] = (on, (switched[line]?.left ?? 0) + 1)
            settles.remove(line)
            change(["account": ["id": parts[1], "line": parts[2], "use": on]]) { [weak self] saved in
                guard let self else { return }
                self.switched[line]?.left -= 1
                guard self.switched[line]?.left == 0 else { return }  // A later press has its own answer.
                if !saved { self.switched[line] = nil }
                // Compare the saved switch with the last confirmed row, just like an outside change.
                if saved {
                    if on {
                        self.withdrawQueued()
                        if let account = self.accounts.first(where: { $0.use == line }) {
                            self.keepPress(account, at: pressed)  // (not when that save ended: another row may be pressed meanwhile)
                            self.chose(account)
                            if account.connect == "chatgpt_mind" { self.chatFollows(signedIn: true) }
                        }
                    }
                    self.readAccounts()
                    return
                }
                if self.accountsStep == .done { self.takesDoneBack() }  // (the step stays, with why in its row)
                guard let row = self.accounts.firstIndex(where: { $0.use == line }) else { return }
                self.accounts[row].disabled = on  // (refused, as Settings would refuse it: the switch goes back, and why)
                self.accountErrors[self.accounts[row].id] = self.told.isEmpty ? "That did not change. Try again." : self.told
                if self.firstWindow && self.moment == .accounts { self.say(.accounts) }
            }
        case let key where key.hasPrefix("key:"):
            takesDoneBack()
            closeKey()  // (another row's)
            editingKey = String(key.dropFirst(4))
            withdrawQueued()  // (no sign-in page opens over a key being typed, whichever account's it is)
            say(.accounts)
            face.focusKey()
        case "key-cancel":
            closeKey()
            say(.accounts)
        case "page":
            if turningOff {
                openedWhileLeaving = true
            } else if settingUp {
                openAsked()  // (her mark is there before setup is over: its window, at the step it stands at)
            } else if (up || connected) && !firstWindow && !MainActor.assumeIsolated({ MacWorkspace.shared.visible })
                        && (attendingOpen || (!foldersUnasked.isEmpty && attendOpen(inMenu: true))) {
                openConversation()  // (what a build before did not ask for is asked first, never in a job)
            } else if up || connected {
                go(URL(string: page)!)
            } else { begin() }
        case "telegram": if let url = bot() { go(url) }
        case "life":  // (his Life folder, in Finder)
            let open = { let folder = vx(["life"]).said.trimmingCharacters(in: .whitespacesAndNewlines)
                         if !folder.isEmpty { go(URL(fileURLWithPath: folder)) } }
            if dry { open() } else { DispatchQueue.global().async { open() } }
        case let start where start.hasPrefix("start:"):
            if turningOff { openedWhileLeaving = true } else { begin(place: String(start.dropFirst(6))) }
        case "settings":
            if !look.recoveryReason.isEmpty { repairSettings() }
            else if settingUp && canOpenConversation { openAsked() }  // (she is ready: her first conversation ends setup)
            else if up || connected || silent || pending { go(URL(string: page + "/settings")!) } else { begin() }
        case "doctor":
            if dry { return print(vx(["doctor"]).said) }
            DispatchQueue.global().async {
                let result = vx(["doctor"])
                DispatchQueue.main.async { self.say(.recoveryDoctor(said: result.said.trimmingCharacters(in: .whitespacesAndNewlines))) }
            }
        case "backup-current": repair(["backup"], title: "Saving current files")
        case let copy where copy.hasPrefix("restore:"):
            repair(["restore", String(copy.dropFirst(8)), "--yes"], title: "Restoring backup")
        case "quit": quit()
        case "privacy":
            guard let own = ownFolder() else { return go(privacy) }
            allow(own) { given in
                guard given else { return }
                self.blocked = false
                self.openAsked()
            }
        case "microphone": go(microphoneSettings)
        case "mind":  // (her mind did not answer: Settings opens at Brain, where another is chosen; she starts on it by herself)
            go(URL(string: page + "/settings#brain")!)
            note("opened Settings at Brain: her mind did not answer")
            if dry { return }
            window?.close()
            window = nil
        case "saved-key":
            guard firstWindow && moment == .accounts else { return }
            begin(useSavedKey: true)
        case "again": offlineTries = 0; downloadTries = 0; cameBack = false; looksForUpdate(attended: true); retryStart()
        case "tools":
            if let tool = Installer(rawValue: what) { openInstaller(tool) }
        default: break
        }
    }

    func repairSettings(message: String = "") {
        if dry { return print("Settings: Backups") }
        DispatchQueue.global().async {
            let result = vx(["settings", "recovery"])
            let json = parse(result.said)
            let data = try? JSONSerialization.data(withJSONObject: json?["backups"] as? [[String: Any]] ?? [])
            let copies = data.flatMap { try? JSONDecoder().decode([RestoreCopy].self, from: $0) } ?? []
            DispatchQueue.main.async {
                let reason = json?["reason"] as? String ?? self.look.recoveryReason
                self.say(.recoverySettings(said: [message, reason].filter { !$0.isEmpty }.joined(separator: "\n"), copies: copies))
            }
        }
    }

    func repair(_ args: [String], title: String) {
        if dry { return print(vx(args).said) }
        repairing = true
        say(.repairing(said: title))
        DispatchQueue.global().async {
            let result = vx(args)
            DispatchQueue.main.async {
                self.repairing = false
                if result.code == 0 && args.first == "restore" {
                    self.look.recoveryReason = ""
                    self.look.recoveryFailed = false
                    note("Restored a checked backup from Settings")
                    self.begin()
                } else {
                    self.repairSettings(message: result.code == 0 ? "Current incomplete files saved." : result.said.trimmingCharacters(in: .whitespacesAndNewlines))
                }
            }
        }
    }

    func openInstaller(_ tool: Installer) {
        guard installer == nil || (installer == tool && moment == .installing(tool, retry: true)) else { return }
        installer = tool
        say(.installing(tool, retry: false))
        if dry || quietForCheck { print("launch: \(tool.rawValue)"); return }

        let began = Date()
        var failed = false
        var sawDialog = false
        var app: NSRunningApplication?
        let package = URL(fileURLWithPath: "\(logs)/Homebrew.pkg")
        let native = URL(fileURLWithPath: "/System/Library/CoreServices/Installer.app")
        NSWorkspace.shared.open([package], withApplicationAt: native, configuration: .init()) { opened, error in
            DispatchQueue.main.async { app = opened; failed = error != nil }
        }
        watching?.invalidate()
        var checking = false
        watching = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { timer in
            guard !checking else { return }
            checking = true
            DispatchQueue.global().async {
                let ready = vx(["tools-ready", tool.rawValue]).code == 0
                DispatchQueue.main.async {
                    checking = false
                    guard timer.isValid else { return }
                    if ready {
                        timer.invalidate()
                        self.installer = nil
                        self.retryStart()
                        return
                    }
                    let running = app.map { !$0.isTerminated }
                        ?? NSRunningApplication.runningApplications(withBundleIdentifier: tool.bundleID).contains { !$0.isTerminated }
                    sawDialog = sawDialog || running
                    if failed || (!running && (sawDialog || Date().timeIntervalSince(began) >= 12)) {
                        self.installerEnded(tool)
                    }
                }
            }
        }
    }

    func installerEnded(_ tool: Installer) {
        if moment == .installing(tool, retry: false) { say(.installing(tool, retry: true)) }
    }

    /// The open key field closes, and with it goes what its row said of that key.
    func closeKey() {
        if let account = accounts.first(where: { $0.key == editingKey }) { accountErrors[account.id] = nil }
        editingKey = nil
    }

    func saveKey(_ name: String, _ value: String) {
        guard let account = accounts.first(where: { $0.key == name }), savingKeys.insert(name).inserted else { return }
        accountErrors[account.id] = nil
        withdrawQueued()
        if firstWindow && moment == .accounts { say(.accounts) }
        onceHere { [weak self] in self?.storeKey(account, value) }
    }

    func storeKey(_ account: SetupAccount, _ value: String) {
        let name = account.key
        // Setup takes no key while an approval may still arrive, and this key is the person's choice: as by Cancel. With a
        // plan on that can answer, the key is only added: it is never paid for in the plan's place, and no sign-in ends.
        let plan = answersAlready(besides: account) ?? (account.canStartChat ? account : nil)
        let open = plan == nil ? accounts.filter { $0.mind == $0.connect && openApprovals.contains($0.id) } : []
        let carries = plan == nil && onOwnModel(besides: account)
        DispatchQueue.global().async {
            let result = vx(["first-run-key", name] + (plan.map { [$0.connect] } ?? []), input: value)
            if result.code == 0 { for account in open { _ = vx(["subscriptions", account.connect, "--cancel"]) } }
            DispatchQueue.main.async {
                self.savingKeys.remove(name)
                if result.code == 0 {
                    if self.editingKey == name { self.editingKey = nil }  // (another row's field stays)
                    if let index = self.accounts.firstIndex(where: { $0.id == account.id }) {
                        self.accounts[index].keySaved = true
                        self.accounts[index].keyChosen = plan == nil
                        self.signedDuringLook.insert(account.id)
                    }
                    self.connectedHere = true
                    if plan == nil { self.freeSetup() }
                    if carries || self.takesVoice(result.said) { self.startsOnceMore("key", account.id, try? Data(contentsOf: URL(fileURLWithPath: "\(logs)/.first-key"))) }
                    self.readTalks()  // (a key can bring her voice: setup's own moment then asks for the microphone)
                    self.connectionChanged()
                } else {
                    let message = result.said.trimmingCharacters(in: .whitespacesAndNewlines)
                    self.accountErrors[account.id] = message.isEmpty ? "Could not save the key. Try again." : message
                }
                let leaves = self.leavesOnceSaved && result.code == 0
                self.leavesOnceSaved = false
                if self.firstWindow && self.moment == .accounts { leaves ? self.leaveAccounts() : self.say(.accounts) }
                if result.code != 0 && self.editingKey == name { self.face.focusKey() }  // (its field is open again)
            }
        }
    }

    /// Withdraw only unsent requests. A browser approval belongs to the provider until it ends.
    func withdrawQueued(_ id: String? = nil) {
        if id == nil { pageAgain = nil }
        for item in queuedAccounts where id == nil || item == id {
            if jobsBehind == item { jobsBehind = nil }
            checkDeadlines[item] = nil
            pendingAccounts.remove(item)
            anotherPressed.remove(item)
        }
        queuedAccounts.removeAll { id == nil || $0 == id }
    }

    /// Keep the normal two-second checks. A late answer can still find a subscription, never open a stale request:
    /// one kept past its time ends here, its row says so and offers it again.
    func trackChecks(_ rows: [SetupAccount]) -> [SetupAccount] {
        let now = ProcessInfo.processInfo.systemUptime
        let present = Set(rows.map { $0.id })
        for id in queuedAccounts where !present.contains(id) { withdrawQueued(id) }
        // Time behind another press or page does not count against this row's own lookup.
        let next = pageHolds || holdsPage ? nil : nextKept
        checkDeadlines = checkDeadlines.filter { present.contains($0.key) }
        return rows.map { item in
            var row = item
            let id = row.id
            let most = queuedAccounts.contains(id) ? setupPressMost : setupLookMost
            // Preparing a missing tool is a separate wait, as long as a start is at work or goes on by itself; so is a
            // question of macOS still open. An unanswered lookup never extends its own deadline.
            if queuedAccounts.contains(id) && (next != id
                || ((starter != nil || watching?.isValid == true) && row.installed != true)) {
                checkDeadlines[id] = now + most
            }
            let deadline = checkDeadlines[id] ?? (now + most)
            let unresolved = row.checking == true || (row.installed != true && checkDeadlines[id] != nil)
            if now >= deadline && queuedAccounts.contains(id) {
                if awaited(id) { takesDoneBack() }  // (its row says why: the step is the person's again)
                withdrawQueued(id)
                accountErrors[id] = "Could not connect."
            }
            if unresolved && row.disabled != true && row.signingIn != true {
                checkDeadlines[id] = deadline
                if !queuedAccounts.contains(id) { row.checking = true }
                row.checkDelayed = now >= deadline ? true : nil
            } else {
                checkDeadlines[id] = nil
                row.checkDelayed = nil
            }
            row.wasOn = row.checking == true && accounts.first { $0.id == id }?.onForChat == true ? true : nil
            return row
        }
    }

    /// The program a queued Connect needs comes at once, with a start at work or without one, and the press waits as long
    /// as that takes. A download that broke off goes on by itself; one that cannot be had ends the press with its reason. A
    /// press taken back ends it, and what came down so far stays for the next one.
    func getProgram() {
        let now = ProcessInfo.processInfo.systemUptime
        let account = turningOff ? nil : accounts.first { $0.id == queuedAccounts.first && $0.lacksProgram }
        if program.id != account?.id {
            program.run?.terminate()
            program = ProgramWait(id: account?.id)
        }
        guard let account else { return }
        checkDeadlines[account.id] = now + setupPressMost
        if program.goesOn(at: now) && firstWindow && moment == .accounts { say(.accounts) }
        guard !program.atWork, now >= program.again else { return }
        (program.atWork, program.began) = (true, now)
        let wait = program.token
        DispatchQueue.global().async {
            let code = vx(["subscriptions", account.connect, "--get"]) { run in
                DispatchQueue.main.async { if self.program.token == wait { self.program.run = run } else { run.terminate() } }
            }.code
            DispatchQueue.main.async {
                guard self.program.token == wait else { return }
                let refusal = self.program.ended(Int(code), at: ProcessInfo.processInfo.systemUptime)
                if let why = refusal {
                    if self.awaited(account.id) { self.takesDoneBack() }
                    self.withdrawQueued(account.id)
                    self.accountErrors[account.id] = why
                    self.program = ProgramWait()  // (Retry begins anew, also at once)
                }
                if self.firstWindow && self.moment == .accounts { self.say(.accounts) }
                if code == 0 || (refusal != nil && !self.queuedAccounts.isEmpty) { self.readAccounts() }
            }
        }
    }

    func recheckAccount(_ id: String) {
        guard firstWindow, let i = accounts.firstIndex(where: { $0.id == id && $0.checkDelayed == true }) else { return }
        checkDeadlines[id] = ProcessInfo.processInfo.systemUptime + setupLookMost
        accounts[i].checkDelayed = nil
        if moment == .accounts { say(.accounts) }
        readAccounts()
    }

    func readAccounts() {
        if let row = jobsBehind, !pendingAccounts.contains(row), !stillHere { jobsBehind = nil }
        getProgram()
        guard !turningOff, firstWindow || accounts.contains(where: { $0.signingIn == true }), look.recoveryReason.isEmpty else { return }
        if deferredOpen && accountsStep != .open && firstWindow && waitsFor == nil && !switchHolds && !atApproval && canOpenConversation && window?.isVisible == true {
            return openConversation()
        }
        if firstWindow && !checkDeadlines.isEmpty {
            let fresh = trackChecks(accounts)
            if accounts != fresh {
                accounts = fresh
                if moment == .accounts { say(.accounts) }
            }
        }
        guard !statusInFlight else { return }
        statusInFlight = true
        signedDuringLook = []
        let changes = jobsChanges
        settles = Set(switched.filter { $0.value.left == 0 }.keys)
        let asks = ["setup-accounts"] + (settingUp ? ["voice"] : []), pressed = voiceSaving == 0 ? voicePresses : nil, moves = chatMoves
        DispatchQueue.global().async {
            let result = vx(asks)
            let look = result.code == 0 ? setupLook(result.said.data(using: .utf8)) : nil
            DispatchQueue.main.async {
                self.statusInFlight = false
                if let row = self.jobsBehind, !self.pendingAccounts.contains(row),
                   changes != self.jobsChanges || Date() >= self.jobsUntil.wall || ProcessInfo.processInfo.systemUptime >= self.jobsUntil.up { self.jobsBehind = nil }
                guard !self.turningOff, let look else { return }
                var rows = look.accounts
                if moves != self.chatMoves { for at in rows.indices { rows[at].talks = rows[at].connect == self.chatNow ? true : nil } }
                let off = self.settles.contains { self.switched[$0]?.on == false }
                self.settles.forEach { self.switched[$0] = nil }
                for (j, row) in rows.enumerated() where row.signedIn != true && self.signedDuringLook.contains(row.id) {
                    if let now = self.accounts.first(where: { $0.id == row.id }) { rows[j] = now }
                }
                // Keep a browser approval through incomplete checks, even if setup finishes on another account.
                for (i, old) in self.accounts.enumerated() where old.signingIn == true {
                    guard let j = rows.firstIndex(where: { $0.id == old.id }) else {
                        rows.insert(old, at: min(i, rows.count))
                        continue
                    }
                    if rows[j].signingIn == false && rows[j].checking != true {
                        if !self.firstWindow { self.accounts[i].signingIn = false }
                    } else {
                        rows[j].signingIn = true
                    }
                }
                guard self.firstWindow else { return }
                let approving = self.approvalHolds
                let ready = self.trackChecks(rows)
                // (nothing is added to the step once Done is pressed)
                let speaks = pressed != self.voicePresses || self.voiceRow == nil && self.accountsStep == .done ? self.voiceRow : look.voice ?? self.voiceRow
                let changed = self.accounts != ready || !self.accountsChecked || !self.settles.isEmpty  // (a press may stand on the row)
                    || self.voiceRow != speaks
                if self.voiceRow?.now?.press != speaks?.now?.press { self.hush() }  // (another speaks now: no recording of the one before)
                self.voiceRow = speaks
                // (its place stays from then on: a look that could not tell her voice does not move Done either)
                if asks.count > 1 && look.voiceComes == true && self.accountsStep != .done { self.voiceComes = true }
                self.accountsChecked = true
                // A saved key may be waiting for the last plan check.
                let recheckKey = ready.contains { $0.keySaved == true } && !ready.contains {
                    $0.signingIn == true || $0.holdsKey
                }
                // (a sign-in or key that arrived from outside this window, such as the provider's own app: vx decides)
                let arrived = ready.contains { now in
                    let before = self.accounts.first { $0.id == now.id }
                    // A plan can become usable again without changing its sign-in.
                    if now.keySaved == true && before?.keySaved != true { return true }
                    if recheckKey && before?.checking == true && before?.signedIn == false && before?.signingIn == false
                        && now.checking == false && now.carriesMind == true && now.disabled != true
                        && now.signedIn == false && now.signingIn == false && (now.outcome ?? "").isEmpty { return true }
                    return now.canStartChat && before?.canStartChat != true
                }
                // A new approval can start in another window after an earlier attempt failed.
                for account in ready where account.signingIn == true || account.signedIn == true {
                    if let old = self.accounts.first(where: { $0.id == account.id }),
                       (account.signingIn == true && old.signingIn != true) ||
                       (account.signedIn == true && old.signedIn != true) {
                        self.accountErrors[account.id] = nil
                        if account.signedIn == true && old.signingIn == true && account.via != "codex" {
                            self.chose(old)
                        }
                    }
                }
                self.accounts = ready
                self.seenOn.formUnion(ready.filter(\.onForChat).map(\.id))
                for id in self.cancelsSoon where ready.contains(where: { $0.id == id && ($0.canCancel || $0.ownTool) }) {
                    self.cancelsSoon.remove(id)
                    self.act("cancel-signin:\(id)")
                }
                let open = self.openApprovals, now = ProcessInfo.processInfo.systemUptime
                self.approvalBegan = self.approvalBegan.filter { open.contains($0.key) }
                for id in open where self.approvalBegan[id] == nil { self.approvalBegan[id] = now }
                self.openKept()
                if self.jobsBehind != nil {
                    // A look begun before the yes can contain patched rows. Ask again before taking the sign-in lock.
                    if self.signedDuringLook.isEmpty { self.opensJobs() } else { self.readAccounts() }
                }
                if self.firstWindow && !self.setupPassDone { self.contextAtSetup() }  // (questions a sign-in page held back)
                // (the last one that could chat was switched off, or is signed out once her start was refused: the step stays, and Done again goes on without one)
                if (off || self.mindFailed && self.starter == nil) && self.accountsStep == .done && self.waitsFor == nil && !self.canRunLocal && !setupHasChatAccount(ready)
                    && !ready.contains(where: { $0.onForChat }) {
                    self.takesDoneBack()
                }
                if changed && self.moment == .accounts { self.say(.accounts) }
                self.chatFollows(look: true)
                if arrived || ((approving || self.startWaits) && ready.contains { $0.canStartChat }) { self.connectionChanged() }
                if !self.settles.isEmpty && self.accountsStep == .done { self.deferredOpen ? self.readAccounts() : self.pageAtDone() }  // (Done waited for it)
            }
        }
    }

    /// A Connect pressed early goes on once its program is here and answers, and macOS asks nothing more.
    var anotherPressed = Set<String>()  // (of the presses that wait: those on "Another account")
    func openKept() {
        guard let first = queuedAccounts.first else { return }
        if accountsDone && !awaited(first) {  // (Done no longer names this wait)
            withdrawQueued()
            return getProgram()
        }
        for id in queuedAccounts {
            guard let account = accounts.first(where: { $0.id == id }) else { continue }
            // A connection or approval can arrive while the first look is still in progress.
            let found = !anotherPressed.contains(id) && account.signedIn == true && account.checking != true && !account.stuck
                && account.disabled != true && account.signingIn != true
            // A first look can find a plan that cannot chat. Only an explicit "Another account" opens a page for it.
            if found || account.signingIn == true || account.disabled == true || (account.stuck && !anotherPressed.contains(id)) {
                withdrawQueued(id)
                if found { connectedHere = true; chose(account, found: true) }
                if moment == .accounts { say(.accounts) }
                continue
            }
            guard id == nextKept, !pageHolds, canOpen(id), !holdsPage else { continue }
            queuedAccounts.removeAll { $0 == id }
            checkDeadlines[id] = nil
            startSignIn(account)  // (still pending, and Done pressed after this Connect stays pressed)
        }
        if first != queuedAccounts.first { getProgram() }
    }

    /// One press connects a chat plan whole: behind its yes the sign-in its Workers need opens by itself, as the button on its row
    /// would open it, once on this Mac. Its program comes behind all her first word waits for (vx first-codex), and is waited for
    /// while setup's window stands in front of them. All of it is asked here, directly before it opens: never beside another
    /// sign-in, over a talk, a key being typed or a question of macOS, nor where the plan has gone meanwhile. Whoever pressed Done,
    /// or is at other work by now, has the button.
    func opensJobs() {
        guard let row = jobsBehind, !pendingAccounts.contains(row) else { return }
        guard accountsStep == .open, moment == .accounts, !turningOff, window?.isVisible == true, stillHere, !here(".jobs-page") else {
            jobsBehind = nil
            return
        }
        guard let chat = accounts.first(where: { $0.id == row }) else { return }
        if chat.disabled == true || chat.needsLogin == true || !(chat.outcome ?? "").isEmpty && !chat.onForChat {
            jobsBehind = nil
            return
        }
        guard let jobs = setupJobs(chat, accounts), canOpen(jobs.id),
              openApprovals.isEmpty, !pageHolds, !holdsPage, editingKey == nil, inFront, !talkedJustNow() else { return }
        jobsBehind = nil
        ownPage = (jobs.id, row)
        accountErrors[jobs.id] = nil
        pendingAccounts.insert(jobs.id)
        note("set up: the sign-in for Workers opens behind \(row)'s")
        startSignIn(jobs)
    }

    /// Nobody waits for that page any more (Done, the plan switched off, setup's window closed): its program ends with it.
    func endsJobs() {
        jobsBehind = nil
        if let own = ownPage { act("cancel-signin:\(own.id)") }
    }

    func connect(_ account: SetupAccount, again: Bool = false) {
        guard !turningOff, !pageFirst else { return }
        if account.connect == "codex" { jobsBehind = nil }  // (that button, pressed before its page came by itself)
        // (whoever presses here is back from the page before: only one on its way or being ended comes first, and an earlier press)
        let waits = !comingPages.isEmpty || !cancellingAccounts.isEmpty || (!again && queuedAccounts.contains(where: canOpen))
        // (a row that could not be read stands as it was last drawn, with its Connect: that press is kept too)
        guard account.signedIn != true || account.checking == true || account.stuck, account.signingIn != true, account.disabled != true,
              !cancellingAccounts.contains(account.id), pendingAccounts.insert(account.id).inserted else { return }
        takesDoneBack()
        if comingPages.isEmpty, cancellingAccounts.isEmpty { backHere = ProcessInfo.processInfo.systemUptime }
        // Only a press can ask for the second page. Starting a queued sign-in cannot renew it.
        if account.connect == "chatgpt_mind" { jobsBehind = account.id }
        onceHere { [pressed = Date()] in self.keepPress(account, at: pressed) }
        if firstWindow { screenShown(moment, checking: false) }  // (macOS's questions first, never over a sign-in page)
        if waits || account.installed != true || account.checking == true || holdsPage {
            queuedAccounts.insert(account.id, at: again ? 0 : queuedAccounts.count)
            if account.stuck { anotherPressed.insert(account.id) } else { anotherPressed.remove(account.id) }
            checkDeadlines[account.id] = ProcessInfo.processInfo.systemUptime + setupPressMost
            if moment == .accounts { say(.accounts) }
            readAccounts()
            return
        }
        connectedHere = false  // (a kept press opens by itself, and the account connected before it starts her all the same)
        startSignIn(account)
    }

    func startSignIn(_ account: SetupAccount) {
        let another = anotherPressed.remove(account.id) != nil || account.stuck
        // Downloads can finish while a browser is open. Let setup choose a plan but never a metered key.
        let approval = Darwin.open("\(logs)/setup-approval.lock", O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard approval >= 0, flock(approval, LOCK_SH | LOCK_NB) == 0, futimes(approval, nil) == 0 else {
            if approval >= 0 { Darwin.close(approval) }
            if accountsDone { takesDoneBack() }
            pendingAccounts.remove(account.id)
            if jobsBehind == account.id { jobsBehind = nil }
            accountErrors[account.id] = ownPage?.id == account.id ? nil : "Could not connect. Try again."
            if ownPage?.id == account.id { ownPage = nil }
            if moment == .accounts { say(.accounts) }
            return
        }
        let command = ["subscriptions", account.connect] + (another ? ["--another"] : []), began = ProcessInfo.processInfo.systemUptime
        approvalBegan[account.id] = began
        approvalLocks[account.id] = approval
        if account.background {  // (that program knows no end of its own, and an update waits for it: as long as the plan's own page)
            DispatchQueue.main.asyncAfter(deadline: .now() + 300) { [weak self] in
                if self?.approvalBegan[account.id] == began { self?.act("expire-signin:\(account.id)") }
            }
        }
        if firstWindow { comingPages.insert(account.id) }
        if moment == .accounts { say(.accounts) }
        if firstWindow { giveWay(account.id) }
        DispatchQueue.global().async {
            let result = vx(command) { run in
                DispatchQueue.main.async {
                    guard self.pendingAccounts.contains(account.id) else { return }
                    self.approvalRuns[account.id] = run
                    if self.ownPage?.id == account.id { FileManager.default.createFile(atPath: "\(logs)/.jobs-page", contents: nil) }
                    if account.ownTool && self.cancellingAccounts.contains(account.id) { run.terminate() }
                }
            }
            let answer = account.connect == "chatgpt_mind" ? parse(result.said) : nil, chatgptState = answer?["state"] as? String
            DispatchQueue.main.async {
                if let lock = self.approvalLocks.removeValue(forKey: account.id) { Darwin.close(lock) }
                self.approvalRuns[account.id] = nil
                let awaited = self.awaited(account.id)
                defer { self.chatSettles() }
                self.pendingAccounts.remove(account.id)
                self.comingPages.remove(account.id)
                let soon = self.cancelsSoon.remove(account.id) != nil
                let ended = self.cancellingAccounts.remove(account.id) != nil || soon
                let again = self.pageAgain == account.id
                if again { self.pageAgain = nil }
                let unasked = self.ownPage?.id == account.id
                if unasked { self.ownPage = nil }
                noteOwnSignIn(logs, account.connect, code: Int(result.code), closed: ended || again, after: ProcessInfo.processInfo.systemUptime - began)
                if self.jobsBehind == account.id, self.accountsStep != .open || !self.stillHere || ended || result.code != 0 || chatgptState != "connected" || answer?["found"] != nil {
                    self.jobsBehind = nil
                }
                if result.code == 0 && (account.connect != "chatgpt_mind"
                    || chatgptState == "connected" || chatgptState == "limited") {
                    // A rejected registration has to be checked again. Only the new usable row starts setup.
                    if self.jobsBehind == account.id { self.jobsUntil = (Date().addingTimeInterval(setupPressMost), ProcessInfo.processInfo.systemUptime + setupPressMost) }
                    self.checkedBrowser.remove(account.id)
                    self.connectedHere = true
                    self.backFromBrowser(account.id)
                    if (!ended || again || account.pressedAt != nil) && !unasked { self.chose(account) }  // (its page asked for once more, and approved meanwhile)
                    self.signedDuringLook.insert(account.id)
                    if account.needsLogin == true || another {
                        self.chatFollows(signedIn: true)  // (Done may come before that look)
                        return self.readAccounts()
                    }
                    if let index = self.accounts.firstIndex(where: { $0.id == account.id }) {
                        self.accounts[index].signedIn = true
                        self.accounts[index].signingIn = false
                        // (a sign-in of the app's own has its switch from here on, as the next look says too, half a second later)
                        if !account.background && account.disabled != true && account.use == nil && chatgptState != "limited" {
                            self.accounts[index].use = AccountLine(id: account.id, line: "mind")
                        }
                        // (that yes is the answer an earlier look could not give: the row is not drawn as it last was, with its Connect)
                        self.accounts[index].checking = nil
                        self.accounts[index].checkDelayed = nil
                    }
                    // The sign-in for jobs can bring chat beside Grok. Done may precede the next look.
                    self.chatFollows(signedIn: account.connect == "codex" && !unasked && !ended && !self.forWorkersAlone(account))
                    // (any sign-in, Workers' too: vx's setup-mind alone decides whether it can carry her mind; Claude's
                    // can. If it cannot, the start stops again at this same window.)
                    self.connectionChanged()
                    if self.jobsBehind != nil && self.openApprovals.isEmpty { self.readAccounts() }
                } else if again, !self.turningOff, let index = self.accounts.firstIndex(where: { $0.id == account.id }) {
                    self.accounts[index].signingIn = false
                    return self.connect(account.stuck ? account : self.accounts[index], again: true)
                } else {
                    let known = [
                        "expired": "Sign-in expired.", "denied": "Sign-in was refused.",
                        "browser_failed": "Could not open the browser.",
                        "keychain_locked": "Your Mac’s saved passwords are locked. Try again.", "busy": "Sign-in is already open.",
                        "keychain_save": "Could not save sign-in. Try again.", "provider_error": "ChatGPT has a problem. Try again in a few minutes.",
                        "scope_missing": "Plan access missing.", "unreachable": "\(account.connect == "grok_mind" ? "Grok" : "ChatGPT") did not answer. Check your connection.",
                        "certificate_failed": "The secure connection failed, so check your antivirus, VPN or Mac’s date.",
                        "proxy_sign_in": "Your network proxy needs you to sign in through your browser.",
                        "too_many": "Too many tries at ChatGPT. Try again in a few minutes.",
                        "not_accepted": "ChatGPT did not accept this sign-in. Try again.",
                    ]
                    let outcome = chatgptState ?? result.said.trimmingCharacters(in: .whitespacesAndNewlines)
                    // (signed in, and that account cannot chat (either): its row says why by itself)
                    let on = account.stuck || self.accounts.contains { $0.id == account.id && $0.signedIn == true }
                    let taken = ended || unasked || outcome == "cancelled"  // (a page nobody pressed for ends without a word)
                    self.accountErrors[account.id] = taken || (on && ["unavailable", "limited"].contains(outcome))
                        ? nil : (known[outcome] ?? "Could not connect.")
                    if awaited && !taken { self.takesDoneBack() }  // (as in trackChecks)
                    // (one that ran out by itself calls nobody away from another page)
                    if !(unasked && ended), outcome != "expired" || self.activeApprovals.subtracting([account.id]).isEmpty { self.backFromBrowser(account.id) }
                }
                if self.firstWindow && self.moment == .accounts { self.say(.accounts) }
                if self.deferredOpen || !self.queuedAccounts.isEmpty { self.readAccounts() }
            }
        }
    }

    /// The sign-in page asks to compare a code: her window goes behind as that page's window stands there, in front or, where the
    /// person pressed here meanwhile, behind this one. Never behind nothing, and not under a key they are typing: until then it says
    /// what is on its way. (A page handed on to another browser: behind that one after 10 s. After a minute none comes.)
    func giveWay(_ id: String, had: Set<Int>? = nil, looks: Int = 240) {
        guard activeApprovals.contains(id), !turningOff, window?.isVisible == true else {  // (away, it would come in again)
            if comingPages.remove(id) != nil, moment == .accounts { say(.accounts) }
            return
        }
        let now = browserWindows(), had = had ?? now
        let stands = !now.subtracting(had).isEmpty || !now.isEmpty && browserInFront() || looks <= 200 && anotherBrowserShows()
        if stands || looks == 0, comingPages.remove(id) != nil, moment == .accounts { say(.accounts) }  // (its row: finish it there)
        if stands && editingKey == nil { window?.orderBack(nil) } else if looks > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in self?.giveWay(id, had: had, looks: looks - 1) }
        }
    }

    /// The sign-in in the browser has ended, with a yes, a no or Cancel: her window is in front again by itself. Not over
    /// other work the person has gone on to, nor while a sign-in that began later is still open there (one before it was left).
    func backFromBrowser(_ done: String) {
        let now = ProcessInfo.processInfo.systemUptime, began = approvalBegan[done] ?? now
        guard !turningOff, !activeApprovals.contains(where: { $0 != done && approvalBegan[$0] ?? now >= began }), let window, window.isVisible,
              stillHere else { return }  // (or it is this app's own turn, its window behind)
        window.orderFrontRegardless()  // (macOS may keep the browser the active app: her window is seen all the same)
        window.makeKeyAndOrderFront(nil)
        comeForward()
    }

    /// Codex says "For longer jobs". Beside a ChatGPT with its own sign-in for chat, or a Claude that chats already, it is for
    /// Workers alone: it chooses nobody to talk.
    func forWorkersAlone(_ account: SetupAccount) -> Bool {
        account.connect == "codex" && accounts.contains {
            $0.connect == "chatgpt_mind" ? $0.signedIn == true && $0.via != "codex" : $0.connect == "claude" && $0.onForChat }  // (also while it is being looked at)
    }

    /// The press on a row, kept across Quit (setupDetail). One for Workers alone has no time to count by (settings _last_plan).
    func keepPress(_ account: SetupAccount, at time: Date) {
        let time = forWorkersAlone(account) ? Date(timeIntervalSince1970: 0) : time
        FileManager.default.createFile(atPath: "\(logs)/.first-pressed-\(account.id)", contents: nil, attributes: [.modificationDate: time])
    }

    /// Tell setup about the last sign-in even if a plan found earlier has already answered.
    /// A queued press that found an existing account keeps its original time, not the time the check finished.
    /// However late behind Done its page ends: it was begun before (a Connect takes Done back).
    func chose(_ account: SetupAccount, found: Bool = false) {
        let answers = answersAlready(besides: account) != nil || accounts.contains { $0.keySaved == true }  // (or a key she pays for)
        let plan = account.connect == "codex" ? "chatgpt_mind" : account.connect
        guard firstWindow || chatOpen && plan == "chatgpt_mind", !forWorkersAlone(account), account.connect == "codex" || account.needsLogin == true || account.stuck || (account.carriesMind ?? !account.background),
              plan != "grok_mind" || !answers || !accounts.contains(where: { $0.canStartChat && $0.id != account.id && $0.connect != "grok_mind" }) else { return }
        if !found, let mine = account.pressedAt, mine > Date(timeIntervalSince1970: 0) {
            // The press counts, not when its browser page was finished: one pressed after it, and on, keeps her chat.
            if !mindFailed, accounts.contains(where: {
                $0.canStartChat && $0.id != account.id && $0.connect != "grok_mind" && $0.pressedAt ?? mine > mine }) { return }
            let note = URL(fileURLWithPath: "\(logs)/.first-key")
            let typed = (try? String(contentsOf: note, encoding: .utf8))?.split(separator: "\n").last.map { "\n" + $0 } ?? ""
            let names = Data((plan + typed).utf8)
            try? names.write(to: note, options: .atomic)  // (under it the key typed here before)
        }
        let failed = mindFailed
        failedMinds.removeAll()  // (this one is meant for her chat now)
        // (nobody has answered yet: a start alone asks an account for her first answer)
        if accountsStep != .none && failed && starter == nil || onOwnModel(besides: account) { startsOnceMore(found ? "found" : "connected", account.id) }
    }

    /// Setup starts her once more behind the start at work, or at once (`why`: for the log).
    func startsOnceMore(_ why: String, _ row: String = "-", _ key: Data? = Data()) {
        late = key
        if key != nil { note("setup asks for one more start why=\(why) row=\(row)") }
    }

    /// Her chat goes to the account the person means while she runs, and nothing starts again: asked wherever the rows show it elsewhere,
    /// once for all they say at that moment, and twice more by the looks behind it, for Settings' own look at that account can fail like any
    /// other (`signedIn`: a sign-in just ended with a yes, before any row says so). One ask at a time. Settings decides, by facts
    /// (chat_follows). Her page waits for it a moment as it opens, and what comes later still counts (chatOpen).
    var following: TimeInterval?, asksChat = false, asksNext = false, followed = "", followedTimes = 0
    var chatNow = "", chatMoves = 0  // (whom that word named last, and how often one came: a look begun before it knows nothing of it)
    let followMost: TimeInterval = 5
    func chatFollows(look: Bool = false, signedIn: Bool = false) {
        guard !turningOff, accountsStep != .none || chatOpen, !here(".first-run"), late == nil, !mindFailed else { return }
        if asksChat { return asksNext = asksNext || signedIn }
        if !signedIn && (chatStands(accounts) || !accounts.contains { $0.onForChat && $0.talks != true }) { return followed = "" }
        let rows = accounts.map { "\($0.id)=\($0.looked),\($0.pressedAt?.timeIntervalSince1970 ?? 0)" }.joined(separator: " ")
        guard signedIn || rows != followed || look && followedTimes < 3 else { return }
        (asksChat, followed, followedTimes) = (true, rows, rows == followed ? followedTimes + 1 : 1)
        func back(_ mind: String, _ failed: String?) {
            asksChat = false
            let stays = mind.isEmpty || accounts.contains { $0.connect == mind && $0.talks == true }
            note("setup: her chat " + (failed.map { "could not be asked about (\($0))" } ?? (stays ? "stays where it is" : "goes on with \(mind)")))
            // (the rows may be older than this word)
            if !stays, !asksNext, followed == rows {
                (chatNow, chatMoves) = (mind, chatMoves + 1)
                for at in accounts.indices { accounts[at].talks = accounts[at].connect == mind ? true : nil }
            }
            let next = asksNext
            asksNext = false
            chatFollows(look: following ?? 0 > 0 || chatOpen, signedIn: next)
            pageFollows()
            chatSettles()
        }
        DispatchQueue.global().async {
            let one = vx(["settings", "chat-follows"]), mind = one.said.trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async { back(mind, one.code == 0 ? nil : "\(one.code)") }
        }
    }

    /// Her page waits for that word as it opens, `followMost` at most (`following`: since when, 0 once that time is over).
    func waitsForChat() -> Bool {
        if accounts.contains(where: { $0.talks == true }) { chatFollows(look: true) }  // (else no row says yet whom her start chose just now)
        guard asksChat else { return false }
        // A completed choice can be saved behind her page while the next account answers.
        if accounts.contains(where: { $0.talks == true && $0.canStartChat }),
           let first = (try? String(contentsOfFile: "\(logs)/.first-key", encoding: .utf8))?.split(separator: "\n").first,
           accounts.contains(where: { $0.connect == first && !$0.canStartChat && $0.disabled != true }) { return false }
        let now = ProcessInfo.processInfo.systemUptime
        if following == nil {
            following = now
            DispatchQueue.main.asyncAfter(deadline: .now() + followMost) { [weak self] in
                if let self, self.following == now { self.pageFollows(over: true) }
            }
        }
        return following! > 0
    }
    /// Her page opens behind that wait, once: that word is there, or its time is over, whichever comes first.
    func pageFollows(over: Bool = false) {
        guard let since = following, since > 0, over || !asksChat else { return }
        func finish(_ saved: Bool) {
            guard following == since else { return }
            following = 0
            guard window?.isVisible == true || pageFirst, canOpenConversation else { return }
            if !saved { note("setup: her chat switch was not confirmed") }
            openConversation()
        }
        // A live switch can hang. Save the completed choice through setup before opening her first chat.
        let none = Date(timeIntervalSince1970: 0)
        guard over, !chatStands(accounts), let choice = accounts.filter({
            $0.onForChat && $0.connect != "grok_mind" && ($0.pressedAt ?? none) > none
        }).max(by: { ($0.pressedAt ?? none) < ($1.pressedAt ?? none) }), choice.talks != true else { return finish(true) }
        followed = ""  // The earlier switch may still answer.
        DispatchQueue.main.asyncAfter(deadline: .now() + followMost) { finish(false) }
        DispatchQueue.global().async {
            let saved = vx(["settings", "setup-mind", choice.connect]).code == 0
            DispatchQueue.main.async {
                if saved { self.joinsWorkers = true }
                finish(saved)  // openConversation starts the worker check in the background.
            }
        }
    }
    /// Her page never opens on an AI that was switched off while another is on. No ask brought her chat to that one in time: a start does.
    func chatIsOff() -> Bool {
        guard let hers = accounts.first(where: { $0.talks == true && $0.disabled == true }), accounts.contains(where: \.onForChat) else { return false }
        for at in accounts.indices { accounts[at].talks = nil }  // (whom that start chooses, the next look says)
        startsOnceMore("hers-is-off", hers.id)
        return true
    }
    /// Her page stands, and what was begun before Done, a sign-in in the browser or that ask, may still move her chat: setup's note of it
    /// stays until then, and the conversation goes on with the other AI from its next reply on (brain/live_mind.py).
    var chatOpen: Bool { here(".first-ready") && here(".first-plan") }
    func chatSettles() {
        guard chatOpen, !asksChat, pendingAccounts.isEmpty else { return }
        try? FileManager.default.removeItem(atPath: "\(logs)/.first-plan")
    }

    /// Her chat is set to the account pressed last, and it has not just failed (one for Workers alone has no time, keepPress; before Grok comes any
    /// other, settings _last_plan).
    func chatStands(_ rows: [SetupAccount]) -> Bool {
        let none = Date(timeIntervalSince1970: 0), on = rows.filter { $0.onForChat && $0.connect != "grok_mind" }
        guard !mindFailed, let hers = on.first(where: { $0.talks == true }) else { return false }
        return !on.contains { $0.pressedAt ?? none > hers.pressedAt ?? none }
    }

    /// She speaks or hears with what was just connected (`said`: its settings' own word), and takes that up only as she starts:
    /// once more, behind the step. Her chat stays where it is.
    func takesVoice(_ said: String) -> Bool {
        accountsStep != .none && !here(".first-run") && here("agent.pid") && said.split(separator: "\n").contains("voice")
    }

    /// Setup settled on this Mac's own model, with no other account or key here that can carry her chat: the next one connected
    /// on this step does.
    func onOwnModel(besides account: SetupAccount) -> Bool {
        accountsStep != .none && canRunLocal && !here(".first-run")
            && !accounts.contains { $0.talks == true || $0.keySaved == true || $0.id != account.id && $0.signedIn == true && $0.carriesMind == true }
    }

    /// The plan her chat can use now, unless her first answer failed here (then the next one chosen is meant for it): the one
    /// named in .first-key, else the first found on this Mac.
    func answersAlready(besides account: SetupAccount) -> SetupAccount? {
        guard !mindFailed else { return nil }
        let on = accounts.filter { $0.canStartChat && $0.id != account.id }
        let first = (try? String(contentsOfFile: "\(logs)/.first-key", encoding: .utf8))?.split(separator: "\n").first.map(String.init)
        return on.first { $0.connect == first } ?? on.first
    }

    /// An open sign-in no longer keeps setup from a key. Its own tool goes on: an approval still counts.
    func freeSetup() {
        approvalLocks.values.forEach { Darwin.close($0) }
        approvalLocks = [:]
    }

    /// What was connected on the accounts step since setup listed her Workers joins them (settings join_workers): before she
    /// starts that start itself looks (vx named_meanwhile), and once she is up this does.
    func joinWorkers() {
        guard joinsWorkers, canOpenConversation else { return }
        joinsWorkers = false
        joining.enter()
        DispatchQueue.global().async {
            var begun = false
            let begins = { if !begun { begun = true; self.joining.leave() } }
            _ = vx(["settings", "join-workers"]) { _ in begins() }
            begins()  // (it could not start)
        }
    }

    func connectionChanged() {
        joinsWorkers = accountsStep != .none || accountsDone
        joinWorkers()
        if accountsStep != .none, late == nil, !here(".first-run"),
           (try? String(contentsOfFile: "\(logs)/profile", encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) == "local" {
            startsOnceMore("own-model", "-", (try? Data(contentsOf: URL(fileURLWithPath: "\(logs)/.first-key"))) ?? Data())
        }
        startWaits = approvalHolds
        guard !startWaits else { return }
        accountErrors["setup"] = nil
        guard firstWindow && (late != nil || !canOpenConversation) else { return }
        if starter == nil { begin() } else { signedInWhileStarting = true; leaveModel() }  // (a start at work: see stopped)
    }

    /// The first start brings this Mac's own model (22 GB, hours on many lines) where no account was on when it chose. One
    /// connected meanwhile needs none of it: that start ends, and the next finds the account (vx app_first_choice).
    func leaveModel() {
        guard !startsOver, downloadPart == "the brain", here(".first-run"), let starter else { return }
        startsOver = true
        note("set up: an account was connected while this Mac's own model came, so she starts on it")
        DispatchQueue.global().async { stopping(starter) }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if MacWorkspace.shared.visible && accountsStep != .open && !turningOff {  // (Done is still to be pressed: setup's window)
            return MacWorkspace.shared.applicationShouldHandleReopen(sender, hasVisibleWindows:hasVisibleWindows)
        }
        Asked.press()
        openAsked()
        return false
    }

    var setupWriteFailed = false
    var openRequest = UUID()
    var lookingAtFolders = false
    var pageWaitsForFolders = false
    var attendingOpen = false
    var opensInMenu = false  // (asked for in this copy's own menu: her window opens here, and this copy stays: finishOpen)
    /// A first setup's folder asks begin at its first real screen ("Connect your AI" with its rows, or her page once
    /// answered), never over the window that is still checking: the same folders in the same order, each asked once.
    var foldersMayAsk = false
    var listFolder: (String) -> Bool = canListContextFolder  // (macOS's folder question; --act stands in for it)
    func screenShown(_ shown: Moment, checking: Bool) {
        guard !foldersMayAsk, shown != .opening, !checking else { return }
        foldersMayAsk = true
        contextAtSetup()
    }
    private var permissionOwner: Int32?
    var waitingForAccess: Bool { lookingAtFolders || calendarAskingAtSetup || voiceAsking || catchingUp || pageAfterMoment }
    var firstPictured = false  // (setup's first picture stands, her start and macOS's first question still to come: firstPicture)
    var holdsPage: Bool { waitingForAccess || firstPictured }  // (a sign-in page pressed for comes after macOS's questions)

    /// A keeper can arrive while the copy opened in Finder is still setting up. Only one
    /// copy may respond to the same foreground open. No stale lock survives a crash.
    func attendOpen(inMenu: Bool = false) -> Bool {
        guard !turningOff else { return false }
        guard packaged, !dry, instance != "dev" else { return true }
        if permissionOwner == nil {
            let owner = Darwin.open("\(logs)/setup-access.lock", O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
            guard owner >= 0 else { saveFailed(); return false }
            guard flock(owner, LOCK_EX | LOCK_NB) == 0 else {
                let busy = errno == EWOULDBLOCK
                Darwin.close(owner)
                if !busy { saveFailed() }
                return false
            }
            permissionOwner = owner
        }
        if !attendingOpen { opensInMenu = inMenu }
        attendingOpen = true
        contextAtSetup()
        return true
    }

    func endOpenAccess() {
        attendingOpen = false
        opensInMenu = false
        pageWaitsForFolders = false
        guard let owner = permissionOwner, !waitingForAccess else { return }
        permissionOwner = nil
        Darwin.close(owner)
    }

    var foldersUnasked: [String] {
        let answered = readJSON("\(acquaintFolder)/permissions.json")["folders"] as? [String: String] ?? [:]
        return contextFolders.filter { answered[$0] == nil }
    }

    /// Only an attended setup or the first explicit open of a copy that missed this
    /// setup step. A recorded refusal is an answer. Resume an interrupted sequence
    /// from the first unanswered folder, without holding up downloads or sign-in.
    func contextAtSetup() {
        guard attendingOpen, !turningOff, !waitingForAccess, foldersMayAsk || !firstWindow, !signInPageOpen else { return }
        let path = "\(acquaintFolder)/permissions.json"
        guard let name = foldersUnasked.first else { return restAtSetup() }
        lookingAtFolders = true
        DispatchQueue.global(qos: .userInitiated).async {  // (a person waits for the next question)
            let allowed = self.listFolder(name)
            DispatchQueue.main.async {
                var answers = readJSON(path)["folders"] as? [String: String] ?? [:]
                if answers[name] == nil {
                    answers[name] = allowed ? "granted" : "denied"
                    keepAnswers(["folders": answers])
                }
                self.lookingAtFolders = false
                let saved = readJSON(path)["folders"] as? [String: String]
                self.continueOpenAccess(checkFolders: saved?[name] != nil)
            }
        }
    }

    func continueOpenAccess(checkFolders: Bool = true) {
        guard attendingOpen, !turningOff else { return endOpenAccess() }
        if checkFolders { contextAtSetup() }
        if pageWaitsForFolders && !lookingAtFolders && !voiceAsking {
            pageWaitsForFolders = false
            openConversation()
        }
    }

    /// A first setup asks everything in one pass, back to back over its window from its first real screen: the folders,
    /// then Calendar, then the microphone and the camera (this build's moment). Her page waits for the last answer. Only macOS asks.
    var setupPassDone = false
    func restAtSetup() {
        guard firstWindow, foldersMayAsk, attendingOpen, !turningOff, !waitingForAccess, !setupPassDone else { return }
        if !calendarAskedAtSetup && acquaintSettings().days && calendarUnasked() {
            calendarAskedAtSetup = true
            calendarAskingAtSetup = true
            return askCalendarAtSetup { calendar in
                self.calendarAskingAtSetup = false
                keepAnswers(["calendar": calendar])
                note("set up: calendar access \(calendar), asked in setup's one pass")
                self.restAtSetup()
            }
        }
        setupPassDone = true
        catchUp(buildMoment, calendar: buildMomentCalendar, atSetup: true) {
            let waiting = self.pageWaitsForFolders || self.pageWaitsForCalendar || self.pageAfterMoment
            self.pageWaitsForFolders = false
            self.pageWaitsForCalendar = false
            self.pageAfterMoment = false
            guard !self.turningOff else { return }
            self.openKept()  // (the sign-in page pressed for meanwhile, before hers)
            if self.accountsStep == .done { self.opensNow() }
            if waiting { self.openConversation() }
            self.pageAtDone()
        }
    }

    func saveFailed() {
        setupWriteFailed = true
        if dry { print("setup save failed"); return }
        say(.failed(said: "Could not save setup. Check free space and folder access, then try again."))
    }

    @discardableResult
    func trackFirstWindow() -> Bool {
        try? FileManager.default.createDirectory(atPath: logs, withIntermediateDirectories: true,
                                                  attributes: [.posixPermissions: 0o700])
        do {
            firstWindow = try recordFirstConversation(in: logs, context: firstContext, ready: false)
            setupWriteFailed = false
            return true
        } catch { saveFailed(); return false }
    }

    /// first_look: this app's folder questions say that a few notes go to the AI they connect (tools/package/build.sh).
    /// Only a setup that began with this mark lets Grok read any (brain/first_look.py).
    var firstContext: [String: Any] {
        ["first_conversation": true, "first_look": true, "mac_name": dry ? "Test" : NSFullUserName(), "locale": Locale.current.identifier]
    }

    func opening(attended: Bool = true) {
        guard !turningOff else { return }
        if resumingFirstInstall() { return }
        if packaged && requiresManualInstall(at: installed) {
            say(.manualUpdate)
            window?.makeKeyAndOrderFront(nil)
            comeForward()
            return
        }
        if packaged && olderInstall(at: installed) {
            NSApp.setActivationPolicy(.regular)
            say(.moving(said: movingNote()))
            window?.makeKeyAndOrderFront(nil)
            comeForward()
            return
        }
        let request = UUID()
        openRequest = request
        guard trackFirstWindow() else { return }
        if attended && !attendOpen() { return }
        if firstWindow {
            firstPicture()
            readyToAsk()
        }
        pageAtOnce()
        readTalks()
        DispatchQueue.global().async {
            let (said, _, allowed) = vx(["status"])
            let data = self.broughtAccounts() ?? vx(["setup-catalog"]).said.data(using: .utf8)
            DispatchQueue.main.async {
                guard self.openRequest == request else { return }
                self.blocked = !allowed
                self.firstPictured = false
                if !self.firstWindow || self.accounts.isEmpty { self.accounts = setupAccounts(data) ?? [] }  // (else in the window already)
                self.show(said)
                self.openAsked(attended: false)
            }
        }
    }

    /// A newer version is looked for behind the window: at an open, at a start that failed and at Try again, so a version that
    /// does not start is healed by the next one while it stands open. (An open that comes from an update looks at the usual
    /// times: one whose last step fails each time would open her, be looked for and fail again without end)
    func looksForUpdate(attended: Bool) {
        #if canImport(Sparkle)
        if packaged && (attended || !updateRelaunch) { silentUpdates.updater?.checkForUpdatesInBackground() }
        #endif
    }

    func openAsked(attended: Bool = true) {
        guard !turningOff else {
            if attended { openedWhileLeaving = true }
            return
        }
        if preparingApp && openAfterPreparation {
            window?.makeKeyAndOrderFront(nil)
            comeForward()
            return
        }
        if setupWriteFailed { opening(); return }
        if resumingFirstInstall() { return }
        if packaged && requiresManualInstall(at: installed) {
            say(.manualUpdate)
            window?.makeKeyAndOrderFront(nil)
            comeForward()
            return
        }
        if packaged && olderInstall(at: installed) {
            NSApp.setActivationPolicy(.regular)
            say(.moving(said: movingNote()))
            window?.makeKeyAndOrderFront(nil)
            comeForward()
            return
        }
        looksForUpdate(attended: attended)
        if !firstWindow && settingUp {
            guard trackFirstWindow() else { return }
        }
        leftAtDone()  // (closed a moment ago: that is over before this open begins)
        if attended && !attendOpen() { return }
        if starter == nil && pageFirst && !MainActor.assumeIsolated({ MacWorkspace.shared.open }) { pageFirst = false }  // (closed, and asked for again)
        defer { if blocked || look.recoveryFailed { pageGivesWay() } }
        if blocked {
            say(.privacy)
        } else if look.recoveryFailed {
            say(.recovery(said: look.recoveryReason))
        } else if canOpenConversation {
            openConversation()
            if accountsStep != .none && moment == .accounts {  // (its window was closed or lay behind: the step again)
                window?.makeKeyAndOrderFront(nil)
                comeForward()
                readAccounts()
            }
        } else {
            if case .downloadWait = moment, watching?.isValid == true {
                window?.makeKeyAndOrderFront(nil)
                return
            }
            if firstWindow && window?.isVisible != true && !(pageFirst && pageOpen()) {
                say(.accounts)
                window?.makeKeyAndOrderFront(nil)
            }
            begin()
            pageAtDone()  // (closed after Done and opened again: her window at once, not setup's first)
        }
    }

    /// The voice that speaks now, heard from its recording; pressed again, it stops. One of Grok's others says its line the first time.
    func hear() {
        guard hearing == nil, let one = voiceRow?.now else { hush(); return say(.accounts) }
        hearsAsked += 1
        let press = hearsAsked
        voiceSays = ""
        let ended = { [weak self] in
            guard let self, self.hearsAsked == press else { return }
            self.hearing = nil
            if self.firstWindow && self.moment == .accounts { self.say(.accounts) }
        }
        let play = { [weak self] (file: String) in
            guard let self, self.hearsAsked == press else { return }
            self.hearing = file.isEmpty ? nil : self.plays(file, ended)
            if self.hearing == nil { self.voiceSays = "\(one.name) could not be played just now." }
            if self.firstWindow && self.moment == .accounts { self.say(.accounts) }
        }
        guard one.sample.isEmpty else { return play(one.sample) }
        hearing = {}
        say(.accounts)
        DispatchQueue.global().async {
            let file = vx(["settings", "setup-hear", one.id, one.voice]).said.trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async { play(file) }
        }
    }
    func hush() {
        hearsAsked += 1
        hearing?()
        hearing = nil
    }

    /// Done, on the accounts step: her page at once if she is ready, else as soon as she is. A key typed there is saved first,
    /// and a sign-in may be waited for (waitsFor), until it ends or Done is pressed again; so is a switch just pressed (switchHolds).
    func leaveAccounts() {
        guard firstWindow, moment == .accounts, !leavesOnceSaved else { return }  // (pressed twice: the key is on its way)
        hush()
        endsJobs()
        leavesOnceSaved = !savingKeys.isEmpty || editingKey != nil && face.saveTyped()
        if leavesOnceSaved { return }
        leavesNow = waitsFor != nil
        following = nil
        // Only the sign-in named by Done may still open. Done again skips that wait too.
        pageAgain = nil
        if leavesNow || !atPages.isEmpty { withdrawQueued() }
        else { let next = nextKept; for id in queuedAccounts where id != next { withdrawQueued(id) } }
        getProgram()
        leftAt = ProcessInfo.processInfo.systemUptime
        unreadStarts = 0
        accountsDone = true
        cameBack = false
        opensNow()
        closeKey()
        note("set up: Done, " + (canOpenConversation ? "she is ready" : "she is still getting ready") + (waitsFor.map { ", waiting for \($0.product)" } ?? ""))
        // (at once, also while macOS still asks something)
        if waitsFor != nil || canOpenConversation { say(.accounts) }
        if canOpenConversation { return openConversation() }
        if starter == nil { begin() } else { say(.accounts) }
        pageAtDone()
    }

    /// Nothing is said of a wait that is none: the step says that she opens only once that took two seconds, as her own window
    /// does, counted from Done, or from the last answer to macOS where that came later.
    var opensSince: Date?
    func opensNow() {
        let now = Date()
        opensSince = now
        saysLong()
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
            guard let self, self.opensSince == now else { return }
            self.opensSince = nil
            if self.moment == .accounts { self.say(.accounts) }
        }
    }

    var longAfter: TimeInterval = 45
    let longWord = "The first time takes the longest…"
    /// Her start begins, or once more: behind Done the same wait goes on, with what was said of it.
    func waitsAnew() {
        openingConversation = false; openingStep = -1
        if accountsStep != .done { openingLongSaid = false; openingLong?.invalidate(); openingLong = nil }
        openingLine = openingLongSaid ? longWord : ""
        if accountsStep == .done { countsOn() }
    }
    /// Her start begins or goes a step on: the wait already counted from Done counts on, any other is counted anew.
    func countsOn() {
        if accountsStep != .done || openingLong?.isValid != true { saysLong() }
    }

    /// The one word for a wait that stands long, counted from Done, or from her start's last step where nobody has pressed it.
    /// It needs no step of hers: on a slow line the first one comes minutes behind Done. What hides the line at that moment,
    /// a sign-in waited for or a question of macOS, puts it off, no more.
    func saysLong() {
        openingLong?.invalidate()
        openingLong = Timer.scheduledTimer(withTimeInterval: longAfter, repeats: false) { [weak self] _ in
            guard let self, !self.openingLongSaid, self.starting != nil, self.openingLine.isEmpty else { return }
            // (only where the line itself stands: after Done nothing on another row hides that one)
            guard self.moment == .accounts, !self.waitingForAccess, self.accountsStep == .done ? self.waitsFor == nil && self.accountErrors["setup"] == nil
                    : self.accountsStep != .open && self.openingConversation && self.accountErrors.isEmpty && self.editingKey == nil
                        && !self.accounts.contains(where: { $0.signingIn == true })
            else {
                if self.accountsStep == .done { self.saysLong() }
                return
            }
            self.openingLongSaid = true
            self.openingLine = self.longWord
            self.say(.accounts)
        }
    }

    func openConversation() {
        guard !turningOff else { return }
        joinWorkers()
        if firstWindow && late != nil { return begin() }  // (connected while she was starting)
        if accountsStep == .open && didAnswer { return say(.accounts) }  // (she is ready; the step is the person's to leave)
        if firstWindow && waitsForChat() { return }
        if firstWindow && didAnswer && chatIsOff() { return begin() }
        if pageAfterMoment { return }
        if catchingUp { pageAfterMoment = true; return }
        if !foldersMayAsk && (!firstWindow || didAnswer) { foldersMayAsk = true; contextAtSetup() }
        if lookingAtFolders || voiceAsking {
            pageWaitsForFolders = true
            return
        }
        let needsAccess = firstWindow || attendingOpen
        if firstWindow {
            guard didAnswer else { return }
            // A different account may have answered while the browser owns an explicit sign-in: nothing of hers over it.
            // (opened again after its window was closed: she comes, unless Done still waits)
            // (her window there already: nothing opens over it, and her conversation begins in it)
            deferredOpen = !pageFirst && (waitsFor != nil || switchHolds || atApproval && window?.isVisible == true)
            if deferredOpen {
                if waitsFor != nil { say(.accounts) }
                return
            }
            // (every permission at setup, nothing days later: Calendar left unanswered on the setup page is asked of
            // macOS here, once, as the window leaves that page, and its answer kept where the quiet moment reads it;
            // her page opens once it is answered)
            if calendarAskingAtSetup {  // (macOS still asks, from here or setup's Allow: her page waits for it)
                pageWaitsForCalendar = true
                return
            }
            if !calendarAskedAtSetup && acquaintSettings().days && calendarAccess() == .notDetermined {
                calendarAskedAtSetup = true
                calendarAskingAtSetup = true
                pageWaitsForCalendar = true
                return askCalendarAtSetup { calendar in
                    self.calendarAskingAtSetup = false
                    let waiting = self.pageWaitsForCalendar
                    self.pageWaitsForCalendar = false
                    keepAnswers(["calendar": calendar])
                    note("set up: calendar access \(calendar), asked as the setup window closed")
                    if waiting && self.firstWindow { self.opensNow(); self.openConversation() }
                    else if !self.attendingOpen { self.endOpenAccess() }
                }
            }
            let connected = accounts.flatMap { account in
                [(account.signedIn == true, "\(account.product) subscription"),
                 (account.keySaved == true, "\(account.product) API key")].compactMap { $0.0 ? $0.1 : nil }
            }
            var context = firstContext
            context["connected"] = connected
            let first = settingUp
            do {
                _ = try recordFirstConversation(in: logs, context: context, ready: true)
            } catch { saveFailed(); return }
            withdrawQueued()
            chatSettles()
            hush()
            firstWindow = false
            // (her very first words are not said behind another app; a sign-in open in the browser is not covered)
            firstHello = first && waitsFor == nil && !approvalRecent
        }
        // A foreground upgrade may have a ready conversation but still need this build's permission checks.
        if needsAccess && catchUpDue() {
            window?.orderOut(nil)
            pageAfterMoment = true
            return catchUp(buildMoment, calendar: buildMomentCalendar) {
                guard self.pageAfterMoment else { return self.endOpenAccess() }
                self.pageAfterMoment = false
                self.finishOpen()
            }
        }
        finishOpen()
    }

    /// After first setup an open shows her page at once: its server is the first part of her start (vx page_first), so the last of
    /// the conversation and a box that keeps what is typed stand there within seconds of the press, and everything else comes up
    /// behind them. What macOS still has to ask is asked over it. Not for a voice mode chosen while she rested: that start brings no
    /// page. A start that stops says why in this app's small window, as ever.
    var pageFirst = false { didSet { MainActor.assumeIsolated { MacWorkspace.shared.starts = pageFirst } } }  // (her start is at work, or stopped, behind her window)
    var firstHello = false  // (setup ended in this open)
    var staysWithPage = false  // (her window is this copy's since the press, so this one stays, also the one a person opened)
    func pageAtOnce() {
        if pageFirst && MainActor.assumeIsolated({ MacWorkspace.shared.open }) {  // (this open's next try: her page is told so again)
            pageFirst = true
            return
        }
        pageFirst = false
        guard packaged, !dry, !firstWindow, !settingUp, !voiceAfterStart, !blocked, look.recoveryReason.isEmpty,
              window?.isVisible != true else { return }
        pageFirst = true
        staysWithPage = true
        go(URL(string: page)!)
    }
    /// In the first setup her window comes at Done, as at every later open: her face and a box that keeps what is typed stand there
    /// while the rest of her start goes on behind them. Once her page is whole behind setup's window, everything macOS asks is
    /// answered and no sign-in is waited for. Where nothing but this Mac's own AI answers, or its download has begun, setup's
    /// window stays: it says how far that is.
    func pageAtDone() {
        guard firstWindow, !pageFirst, !turningOff, starting != nil, accountsStep == .done, moment == .accounts, window?.isVisible == true,
              waitsFor == nil, !switchHolds, !atApproval, accountErrors["setup"] == nil, setupPassDone, !catchingUp, !lookingAtFolders, !voiceAsking,
              !calendarAskingAtSetup, !waitingForAccess, !ownAIComes, !cameBack,
              setupHasChatAccount(accounts) || accounts.contains(where: { $0.onForChat }), pageWhole() else { return }
        note("set up: her window, and her start goes on behind it")
        withdrawQueued()  // (a Connect still kept past its minute: no page of it comes over hers)
        pageFirst = true
        staysWithPage = true
        guard !dry else { go(URL(string: page)!); window?.orderOut(nil); return }
        MainActor.assumeIsolated { MacWorkspace.shared.showOnceDrawn(URL(string: page)!) { self.window?.orderOut(nil) } }
    }
    var pageWhole = { packaged && MainActor.assumeIsolated { MacWorkspace.shared.wholeBehind } }
    var pageOpen = { MainActor.assumeIsolated { MacWorkspace.shared.open } }
    var ownAIComes = false  // (this Mac's own model is on its way in this start)
    var cameBack = false  // (setup's window took its place again: it stays until the start gets further, or the person goes on)
    /// Setup's window comes back over hers: that start stopped, or needs the person. Hers goes behind it, with what was typed.
    func setupComesBack() {
        guard pageFirst, firstWindow else { return }
        pageFirst = false
        cameBack = true
        window?.makeKeyAndOrderFront(nil)
        MainActor.assumeIsolated { MacWorkspace.shared.goBehind() }
        NSApp.setActivationPolicy(.regular)  // (her window took its Dock icon with it)
        if !approvalRecent { comeForward() }  // (a sign-in page may have the keyboard: say)
    }
    /// Closed by the person before she was there: as setup's own window closed. Opened again, setup goes on where it stands.
    func leftAtDone() {
        guard pageFirst, firstWindow, !pageOpen() else { return }
        pageFirst = false
        cancelSetupWaits()
    }

    /// The small window says why she does not start: her page stays behind it, one with nothing in it yet goes.
    func pageGivesWay() {
        if firstWindow {  // (a lost line is tried again in a second by itself: nothing changes for that)
            if !(moment == .accounts && downloadTries == 1 && watching?.isValid == true) { setupComesBack() }
            return
        }
        guard pageFirst, window?.isVisible == true else { return }
        MainActor.assumeIsolated { MacWorkspace.shared.starts = false }  // (that start is over: her page may say what to do)
        guard MainActor.assumeIsolated({ MacWorkspace.shared.closeUndrawn() }) else { return }
        pageFirst = false
        NSApp.setActivationPolicy(.regular)  // (her window took its Dock icon with it)
        window?.makeKeyAndOrderFront(nil)
        comeForward()
    }

    func finishOpen() {
        let hello = firstHello
        firstHello = false
        // (the copy an update started has no arguments either, and it stays: its own menu never ends it)
        // (and the copy a person opened, or that moved a version in, stays with her window)
        if packaged && (opened || adoptingOpen) && !dry && !opensInMenu { staysWithPage = true }
        let goes = packaged && updatesOnOpen && !dry && !opensInMenu && !staysWithPage
        endOpenAccess()
        guard !turningOff else { return }
        #if canImport(Sparkle)
        if goes && silentUpdates.installsBeforeLeaving({ [weak self] in self?.finishOpen() }) { return }
        #endif
        if goes {
            window?.orderOut(nil)
            // This copy goes now, so her window is opened by the copy that stays (--page), with her mark or without it
            // (switched off: the window alone). Opened here, it would never show: queued, then gone with this copy.
            let host = Process()
            host.executableURL = Bundle.main.executableURL
            host.arguments = [root, "--page"]
            #if canImport(Sparkle)
            silentUpdates.dueAgain()
            #endif
            try? host.run()
            _ = joining.wait(timeout: .now() + 2)  // (an account that came just before her page: its joining has begun, and goes on without this copy)
            exit(0)
        }
        if staysWithPage { looksForVersions() }
        if pageFirst {
            if !MainActor.assumeIsolated({ MacWorkspace.shared.comesSoon }) {  // (else this window goes as hers comes, in front)
                window?.orderOut(nil)
                if hello { MainActor.assumeIsolated { MacWorkspace.shared.comesForward() } }
            }
            return pageStands()
        }
        guard packaged, !dry, window?.isVisible == true else {
            window?.orderOut(nil)
            return go(URL(string: page)!)
        }
        pageComes = true
        MainActor.assumeIsolated { MacWorkspace.shared.showOnceDrawn(URL(string: page)!) { self.pageComes = false; self.window?.orderOut(nil) } }
    }

    /// Her start is over, behind her window: nothing comes to the front now, the person may be elsewhere or have closed it.
    func pageStands() {
        pageFirst = false
        if !MainActor.assumeIsolated({ MacWorkspace.shared.open }) && workspaceEndsApp() { exit(0) }  // (closed meanwhile, her mark switched off: nothing is left to show)
    }

    func begin(place: String? = nil, useSavedKey: Bool = false, by caller: String = #function) {
        guard !turningOff else { return }
        if setupWriteFailed { opening(); return }
        if resumingFirstInstall() { return }
        // Reopening the Dock icon or approving an account must not shorten the service's wait.
        if case .downloadWait = moment, watching?.isValid == true {
            window?.makeKeyAndOrderFront(nil)
            return
        }
        if packaged && requiresManualInstall(at: installed) {
            say(.manualUpdate)
            window?.makeKeyAndOrderFront(nil)
            comeForward()
            return
        }
        if packaged && olderInstall(at: installed) {
            NSApp.setActivationPolicy(.regular)
            say(.moving(said: movingNote()))
            window?.makeKeyAndOrderFront(nil)
            comeForward()
            return
        }
        if starter != nil && pageFirst && window?.isVisible != true { return go(URL(string: page)!) }  // (opened again meanwhile)
        if moment == .pageBuild || starter != nil || installer != nil {
            window?.makeKeyAndOrderFront(nil)
            if !dry { comeForward() }
            leavesUnattended()
            return
        }
        // (one goes on behind her, whatever was pressed: it waits for a hello only this one brings, for minutes. It is let go below)
        if accountsStep != .none && behind != nil && late == nil { late = Data() }
        if accountsStep != .none && (late != nil || mindFailed) {
            // The previous start may have cleared the note. An empty note reloads voice without naming a plan.
            if let late, !here(".first-key") {
                try? late.write(to: URL(fileURLWithPath: "\(logs)/.first-key"), options: .withoutOverwriting)
            }
            // The start before this one waits for her first hello. The mark lets it go (vx hello_over).
            let chosen = here(".first-plan")
            startsAnew = FileManager.default.createFile(atPath: "\(logs)/\(chosen ? ".starts-anew" : ".first-run")", contents: nil) || chosen
            note("set up: she starts on what is connected now")
            late = nil
        }
        if dry { return print("start" + (place.map { " \($0)" } ?? "")) }
        if firstWindow { note("setup starts by=\(caller.prefix { $0 != "(" }) " + accounts.map { "\($0.id)=\($0.looked)" }.joined(separator: " ")) }
        watching?.invalidate()
        networkWait?.cancel()
        networkWait = nil
        accountErrors["setup"] = nil
        onSavedKey = useSavedKey
        starting = Date()
        showMark()
        startedOn = releaseStamp()
        waitsAnew()
        signedInWhileStarting = false
        let liveSetup = firstWindow && (window?.isVisible == true || pageFirst && pageOpen())
        ownAIComes = false
        pageAtOnce()
        if pageFirst && !firstWindow && window?.isVisible != true { moment = .starting } else { say(firstWindow ? .accounts : .starting) }
        face.advance(max(0.08, progress))
        readAccounts()
        // Only this window's start gets a pipe. EOF withdraws setup attendance.
        setupInput = liveSetup ? Pipe() : nil
        runs(place: place, useSavedKey: useSavedKey)
    }

    /// The first setup's window was closed and stands again. Her start could not be asked for her first answer meanwhile (started), and goes
    /// on to her Workers, for minutes on a slow line. Nobody waits for them: it ends here (vx until_anew), and the next one, which has
    /// this window, or hers behind Done, brings them behind her.
    func leavesUnattended() {
        guard firstWindow, connected, starter != nil, setupInput == nil, window?.isVisible == true || pageFirst && pageOpen(), let starting,
              let said = try? FileManager.default.attributesOfItem(atPath: "\(logs)/mind-answer")[.modificationDate] as? Date, said > starting else { return }
        FileManager.default.createFile(atPath: "\(logs)/.starts-anew", contents: nil)
    }

    /// `./vx up` itself, heard line by line to its end; the first setup's opens her window at its "Ready" already (behind).
    func runs(place: String? = nil, useSavedKey: Bool = false) {
        var last = "", ahead = false
        starter = startHer(place: place, setupInput: setupInput, useSavedKey: useSavedKey, line: { said in
            last = said
            self.heard(said)
            guard !ahead, said.hasPrefix("Chat:") || said.hasPrefix("Ready:"), self.firstWindow, self.starting != nil else { return }
            ahead = true
            self.behind = self.starter
            self.attended = self.setupInput != nil
            self.closeSetupInput()
            // (that word is given once she, her page and her mind have answered: nothing is asked again before her window opens)
            self.started(0, said: "  agent: up\n  ui: up", why: "", last: said)
        }, done: { code in
            guard !ahead else { return self.behind = nil }
            self.attended = self.setupInput != nil
            self.closeSetupInput()
            DispatchQueue.global().async {
                let said = vx(["status"]).said
                let why = (try? String(contentsOfFile: "\(logs)/blocked", encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                DispatchQueue.main.async { self.started(code, said: said, why: why, last: last) }
            }
        })
    }

    /// Her start ended with `code` (`said`: her status then): her page opens, or her voice here when a voice mode was
    /// chosen while she rested (no page), or the window says why she stopped. A voice mode's start that stopped keeps
    /// that choice for its retries (retryStart), so none of them opens her page; any other click decides anew.
    func started(_ code: Int32, said: String, why: String, last: String) {
        guard !turningOff else { return }
        starting = nil
        startsEnded += 1
        if accountsStep != .done { openingLong?.invalidate(); openingLong = nil }  // (begun once more, the wait behind Done counts on: waitsAnew)
        show(said)
        starter = nil
        let over = startsOver
        startsOver = false
        if over && code != 0 { downloadPart = ""; return begin() }
        let voice = voiceAfterStart && !firstWindow
        voiceAfterStart = false
        voiceRetry = false
        // (hers was switched off while that start came up, so it asked nobody: the next one asks the account that is on, once. None is, as
        // far as the rows can tell yet: her accounts, where the next look begins with the one it finds)
        if code == 0 && firstWindow && !mindFailed && mindSaid == "off" {
            guard accounts.contains(where: \.onForChat) else { return stopped("signin", last: "") }
            _ = firstFailure()
            return begin()
        }
        if code == 0 { startsAnew = false; failedMinds.removeAll() }
        leftAtDone()
        // Her window stands open by another door than Done (her Settings, from the menu bar's mark): she gets ready there too, and what
        // stands in it stays. Where Done is still to be pressed, setup's window comes in front of it (not over a sign-in page); the keyboard stays where they type.
        if firstWindow && !pageFirst && pageOpen() {
            if accountsStep == .open { if window?.isVisible != true || !signInPageOpen { window?.orderFront(nil) } } else if window?.isVisible != true && (accountsStep == .done || opens(code, why: why)) {
                pageFirst = true
                staysWithPage = true
            }
        }
        if !pageFirst { MainActor.assumeIsolated { MacWorkspace.shared.starts = false } }  // (told to a page made ready at setup)
        if firstWindow && window?.isVisible != true && !pageFirst { return }
        // (ChatGPT's first answer is asked only while this window stands. It was closed meanwhile and is open again: every part
        // is up, and one more start asks. That start has the window; without an answer again, it says so.)
        if code == 0 && firstWindow && !attended && mindSaid == "connected" { return begin() }
        // A refusal belongs to the AI actually asked, even when her chat has moved meanwhile.
        if code != 0 && firstWindow && why.hasPrefix("mind ") && why.hasSuffix(" other") && firstFailure() {
            return begin()
        }
        if opens(code, why: why) {
            offlineTries = 0
            downloadTries = 0
            downloadPart = ""
            if voice && code == 0 {  // (a voice mode chosen while she rested: her voice here, no page. Her mind connected and still to
                window?.orderOut(nil)  // give its first answer is no wait: that answer is what she says to him, as a plan's first one is)
                if pageFirst { looksForVersions(); pageStands() }
                if voiceCanStart { startVoice() }
            } else {
                openConversation()
            }
        } else {
            voiceRetry = voice
            stopped(why, last: plain(last))
            if case .failed = moment { looksForUpdate(attended: false) }
            pageGivesWay()
        }
    }

    /// Whether a start that ended with `code` (`why`: logs/blocked) ends at her page. One whose mind is there and was refused by
    /// its provider (a plan that ran out) does, after first setup: nothing here changes that, her page says why, and
    /// another account is connected in its Settings. (It stood at a window without them, and each open began her again.)
    func opens(_ code: Int32, why: String) -> Bool {
        canOpenConversation && (code == 0 || !firstWindow &&
            (why.hasPrefix("mind refused") || why.hasPrefix("mind failed") && mindSaid == "failed") && refusedForGood())
    }

    /// Whether the start's verdict has its sentence: the refusal is one that another account ends (vx refused_mind).
    func refusedForGood() -> Bool {
        let said = (try? String(contentsOfFile: "\(logs)/mind-answer", encoding: .utf8)) ?? ""
        return said.split(separator: "\n", omittingEmptySubsequences: false).dropFirst(2).first.map { !$0.isEmpty } ?? false
    }

    /// A start that stopped, begun again: by itself (space freed, back online, a paused download, a tool installed) or
    /// at Try again. A voice mode chosen while she rested stays the choice: her voice here, never her page.
    func retryStart() {
        voiceAfterStart = voiceRetry
        begin()
    }

    func heard(_ said: String) {
        if said == "stage: starting" {
            let note = (try? String(contentsOfFile: "\(logs)/.first-key", encoding: .utf8)) ?? ""
            chosenFrom = note.split(separator: "\n").map(String.init)
        }
        if said == "stage: starting", firstWindow, starting != nil, moment == .accounts, !openingConversation {
            openingConversation = true
        }
        // (in the first setup her page is begun by a part beside it, first-page, which says the rest in its own log)
        if ["first-page: started", "ui: started", "ui: already running"].contains(said) { prepareAtSetup() }
        if said.hasPrefix("download: the brain"), !signedInWhileStarting {  // (hours, maybe: setup's window says how far. Not for one leaveModel ends)
            ownAIComes = true
            setupComesBack()
        }
        // (the first window, waiting: one line from Done to her page, and it never goes back)
        let steps = ["stage: starting", "ui: "]  // (her page's server is there)
        if openingConversation, let step = steps.firstIndex(where: { said.hasPrefix($0) }), step > openingStep {
            openingStep = step
            openingLine = openingLongSaid ? longWord : ""  // (a download's own line ends here)
            countsOn()
            if moment == .accounts { say(.accounts) }
        }
        // (this Mac's own model comes behind "stage: starting", for hours on many lines: how far it is, in the same place)
        if openingConversation, said.hasPrefix("download: the brain") {
            openingLong?.invalidate()
            openingLine = "Downloading this Mac’s own AI" + said.dropFirst("download: the brain".count)
            if moment == .accounts && editingKey == nil { say(.accounts) }
        }
        let stages: [(String, CGFloat)] = [
            ("download: the system tools", 0.12), ("download: the Workers", 0.23),
            ("download: claude", 0.23), ("download: codex", 0.23),
            ("download: the model server", 0.27), ("download: Viventium AI's parts", 0.31),
            ("download: the voice", 0.40), ("download: the page", 0.51), ("download: hearing", 0.55),
            ("download: the brain", 0.59), ("stage: starting", 0.64), ("ui: started", 0.70), ("ui: already running", 0.70), ("workers: ready", 0.78), ("doorbell: ", 0.87), ("Chat:", 1), ("Ready:", 1),
        ]
        // (her page's server stands long before the rest of her: for the bar it counts where the start comes to it)
        let stage = said.hasPrefix("ui: ") && progress < 0.64 ? nil : stages.first(where: { said.hasPrefix($0.0) })
        if let stage, stage.1 > progress {
            progress = stage.1
            if firstWindow, starting != nil {  // (gone once she is ready)
                if stage.1 < 1 { try? "\(stage.1)".write(toFile: barKept, atomically: true, encoding: .utf8) }
                else { try? FileManager.default.removeItem(atPath: barKept) }
            }
            downloadTries = 0
            cameBack = false
            face.advance(progress)
        }
        // Use only known install steps for the window. Package output may contain private URLs.
        if let stage, stage.0.hasPrefix("download: ") {
            downloadPart = ["download: claude", "download: codex"].contains(stage.0)
                ? "the Workers’ tools" : String(stage.0.dropFirst("download: ".count))
            if signedInWhileStarting { leaveModel() }  // (connected before that download began, after her start had chosen)
        }
    }

    // A working connection can still lose a transfer. Keep a timer as well as observing a reconnect.
    func waitToRetry(in delay: TimeInterval? = nil) {
        if let delay {
            watching = Timer.scheduledTimer(withTimeInterval: delay, repeats: false) { [weak self] _ in
                guard let self else { return }
                if case .offline = self.moment, self.firstWindow, !self.accounts.contains(where: \.onForChat) {
                    self.onceOnline()
                } else { self.retryStart() }
            }
        }
        guard !quietForCheck else { return }
        let monitor = NWPathMonitor()
        networkWait = monitor
        var previous: NWPath?
        monitor.pathUpdateHandler = { [weak self, weak monitor] path in
            guard let self, let monitor, self.networkWait === monitor,
                  delay == nil || self.watching?.isValid == true else { return }
            let last = previous
            previous = path
            // Ignore the initial sample. A new working path may replace a broken one
            // without passing through an offline state.
            if let last, path.status == .satisfied, last != path { self.retryStart() }
        }
        monitor.start(queue: .main)
    }

    /// Before an account is connected, keep the window steady while waiting for downloads.
    func onceOnline() {
        let ask = Process()
        ask.executableURL = URL(fileURLWithPath: "/bin/sh")
        ask.arguments = ["-c", "for one in huggingface.co github.com; do curl -qs -o /dev/null --max-time 6 -I https://$one 2>/dev/null && exit; done; exit 1"]
        DispatchQueue.global(qos: .utility).async {
            let answered = (try? ask.run()).map { ask.waitUntilExit(); return ask.terminationStatus == 0 } ?? true
            DispatchQueue.main.async {
                guard case .offline = self.moment, self.starter == nil else { return }  // (Try again pressed meanwhile)
                if answered { self.retryStart() } else { self.stopped("offline", last: "") }
            }
        }
    }

    func stopped(_ why: String, last: String) {
        let parts = why.isEmpty && freeGB() < 2 ? ["disk", String(freeGB() + 5)] : why.split(separator: " ").map(String.init)
        watching?.invalidate()
        if parts.first != "offline" { offlineTries = 0 }
        networkWait?.cancel()
        networkWait = nil
        if parts.first != "download" { downloadTries = 0; downloadPart = "" }
        switch parts.first ?? "" {
        case "disk":
            let need = Int(parts.dropFirst().first ?? "") ?? 0
            say(.disk(need: need))
            watching = Timer.scheduledTimer(withTimeInterval: 10, repeats: true) { timer in
                if freeGB() >= need { timer.invalidate(); self.retryStart() } else { self.say(.disk(need: need)) }
            }
        case "chip": say(.chip)
        case "small-signin", "signin", "small-key", "key":
            firstWindow = true
            if signedInWhileStarting {  // (an account arrived while that start ran: setup moves on, once, and Done pressed meanwhile stands)
                signedInWhileStarting = false
                if !approvalHolds { return connectionChanged() }
            }
            // (Done is pressed and an account is on by its row: that start's own look could not read it just then, and the next one looks again)
            if accountsDone, ["small-signin", "signin"].contains(parts[0]), unreadStarts < (accounts.contains(where: \.onForChat) ? 5
                : accounts.contains { seenOn.contains($0.id) && $0.disabled != true && !$0.stuck } ? 2 : 0) {
                unreadStarts += 1
                return DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
                    if let self, self.starter == nil, self.accountsDone { self.connectionChanged() }
                }
            }
            accountsDone = false
            say(.accounts)
            readAccounts()
        case "tools":
            if let tool = Installer(rawValue: parts[0]) { openInstaller(tool) }
        case "offline":
            offlineTries = min(7, offlineTries + 1)
            say(.offline(left: 7 - offlineTries))
            waitToRetry(in: offlineTries == 1 ? 1 : 30)
        case "download":
            if parts.count == 2, let seconds = Int(parts[1]), (1...3600).contains(seconds) {
                guard downloadTries < 4 else {
                    say(.failed(said: "Viventium AI tried again four times. The download service still needs time. Try again later."))
                    return
                }
                downloadTries += 1
                // A reconnect does not cancel a service's explicit Retry-After.
                say(.downloadWait(next: Date().addingTimeInterval(TimeInterval(seconds))))
                watching = Timer.scheduledTimer(withTimeInterval: TimeInterval(seconds), repeats: false) {
                    [weak self] timer in
                    timer.invalidate()
                    self?.retryStart()
                }
            } else if downloadTries >= (parts.count == 3 ? 1 : 4) {
                // Four retries, each after its own downloads' tries (vx fetch), did not get it: a stop with one step,
                // never a retry without an end. A new network path still resumes it, as Try again does.
                // (one where a server is closed on this network, "download - its name": more of them would not open it)
                say(.failed(said: parts.count == 3 ? "The download does not work on this network. Try another network. Setup resumes when you reconnect."
                            : (downloadPart.isEmpty ? "The download" : "Getting \(downloadPart)")
                            + " did not finish. Check this Mac’s connection, then Try again."))
                waitToRetry()
            } else {
                downloadTries += 1
                let delay: TimeInterval = [1, 5, 15, 30][downloadTries - 1]
                // Keep the current screen for the immediate retry. Explicit service waits are always shown.
                if downloadTries > 1 {
                    say(.downloadRetry(part: downloadPart, next: Date().addingTimeInterval(delay)))
                }
                waitToRetry(in: delay)
            }
        case "proxy":
            say(.failed(said: "This Mac goes online through a proxy that Viventium AI cannot use yet. Try another network. Setup resumes when you reconnect."))
            waitToRetry()
        case "trust":
            say(.failed(said: "The secure connection failed, so check your antivirus, VPN or Mac’s date. Setup resumes when you reconnect."))
            waitToRetry()
        case "stalled":
            say(.failed(said: "The download keeps stopping. Try another network. Setup resumes when you reconnect."))
            waitToRetry()
        case "page-build": say(.pageBuild)
        case "held": say(.failed(said: last))
        case "failed": say(.failed(said: parts.dropFirst().joined(separator: " ")))
        case "restore":
            say(.recovery(said: parts.dropFirst(2).joined(separator: " ")))
        case "mind":
            if firstWindow {
                _ = firstFailure()
                mindRefused = parts.dropFirst().first == "refused"
                accountErrors["setup"] = last.isEmpty ? "Viventium AI could not answer." : last
                say(.accounts)
                if parts.count >= 3, parts[1] == "failed", let status = Int(parts[2]),
                   (500...599).contains(status), accounts.contains(where: \.onForChat) {
                    waitToRetry(in: 30)
                }
            } else {
                say(.mind(said: last, again: parts.dropFirst().first == "silent"))
            }
        default:
            if packaged {
                switch endedStart(began: startedOn, now: releaseStamp(),
                                  coming: needsRuntimeAdoption(at: installed, source: appSource), preparing: preparingApp) {
                case "waits" where waitedOn != startedOn:  // (once: an update that never gets ready ends in Try again)
                    waitedOn = startedOn
                    return say(.moving(said: "Getting your conversation ready. Your files stay on this Mac."))
                case "opens": return opening()
                default: break
                }
            }
            // Only typed progress is safe to show here: arbitrary process output can be a traceback.
            let stage = (try? String(contentsOfFile: "\(logs)/up.progress", encoding: .utf8))?
                .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            let parts = stage.split(separator: ":", maxSplits: 1).map(String.init)
            let detail = parts.count == 2 && parts[0] == "download"
                ? "Setting up \(parts[1].trimmingCharacters(in: .whitespaces)) did not finish. Try again." : ""
            say(.failed(said: detail))
        }
    }

    func say(_ moment: Moment) {
        guard !turningOff else { return }
        if quietForCheck { self.moment = moment; return }
        let changed = moment != self.moment
        let before = self.moment
        if changed && moment != .manualUpdate { note("window: \(words(moment).title)") }
        self.moment = moment
        // (before her own Python is here nothing can look at this Mac: the choices at once, and they stay)
        if moment == .accounts && !FileManager.default.isExecutableFile(atPath: "\(root)/.venv/bin/python") { accountsWaited = true }
        // (until this Mac's first look is back, at most 10 s: her mark, the title and its line, and no account row)
        let looking = moment == .accounts && !accountsChecked && !accountsWaited && !approvalInProgress
            && accountErrors.isEmpty && editingKey == nil && !moreAccounts
        if looking && !accountsWaiting {
            accountsWaiting = true
            DispatchQueue.main.asyncAfter(deadline: .now() + setupLookMost) { [weak self] in
                guard let self, !self.accountsWaited else { return }
                self.accountsWaited = true
                guard !self.accountsChecked || self.accounts.contains(where: { $0.waitingForPlan }) else { return }
                if self.moment == .accounts { self.say(.accounts) }
            }
        }
        if moment == .accounts && accountsChecked && !accountsWaited &&
            !setupRows(accounts, checked: true, more: moreAccounts, busy: pendingAccounts.union(accountErrors.keys),
                       elapsed: false).discovering {
            accountsWaited = true
        }
        // (Done with her ready, and until her page is drawn: the step says that she opens, as it does after a Done pressed before)
        let opens = pageComes || accountsStep == .done && canOpenConversation && waitsFor == nil
        if window == nil || Finger.free(again: { [weak self] in self.map { $0.say($0.moment) } }) {
            face.getting = (program.id, program.says)
            (face.savingKeys, face.switched, face.comingPages) = (savingKeys, switched.mapValues { $0.on }, comingPages)
            face.ownPage = ownPage?.id ?? ""
            (face.voice, face.voiceSays, face.voicePlays, face.voiceComes) = (voiceRow, voiceSays, hearing != nil, voiceComes)
            face.show(moment, accounts: accounts, local: canRunLocal, pending: pendingAccounts, queued: comingPages.union(queuedAccounts),
                      errors: accountErrors, key: editingKey,
                      waiting: starting != nil || firstPictured || opens || (downloadTries == 1 && watching?.isValid == true),
                      checked: accountsChecked, more: moreAccounts,
                      looking: looking || (moment == .accounts && accountsChecked && !accountsWaited),  // (still discovering)
                      openingConversation: openingConversation || opens, openingLine: opens ? "" : openingLine,
                      step: opens ? .done : accountsStep, ready: canOpenConversation && somebodyReplies,
                      waitsFor: waitsForName, refusedKey: refusedKey, justDone: (opensSince != nil || waitingForAccess) && (opens || ["", longWord].contains(openingLine)))  // (a download is said at once)
        }
        face.submitKey = { [weak self] name, value in self?.saveKey(name, value) }
        let size = face.fittingSize
        let new = window == nil
        if window == nil {
            let made = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                                styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: false)
            made.title = "Viventium AI"
            made.appearance = NSAppearance(named: .darkAqua)
            made.titlebarAppearsTransparent = true
            made.titleVisibility = .hidden
            made.isMovableByWindowBackground = true
            made.isReleasedWhenClosed = false
            made.delegate = self
            made.isOpaque = false
            made.backgroundColor = .clear
            made.contentView = glass(around: face)
            made.center()
            window = made
        }
        if let window, !new {
            var frame = window.frameRect(forContentRect: NSRect(origin: .zero, size: size))
            // (it grows and shrinks at its lower edge: what stands in it stays under their pointer. Its top gives way only
            // where the screen ends)
            let end = (window.screen ?? NSScreen.main)?.visibleFrame.minY ?? 0
            frame.origin = NSPoint(x: window.frame.midX - frame.width / 2, y: max(end, window.frame.maxY - frame.height))
            if frame.size != window.frame.size { window.setFrame(frame, display: true, animate: window.isVisible) }
            if changed && window.isVisible && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
                window.alphaValue = 0.72
                NSAnimationContext.runAnimationGroup { animation in
                    animation.duration = 0.18
                    window.animator().alphaValue = 1
                }
            }
        }
        // While macOS Installer is open it stands in the middle of the screen, in front, where this window stands: the
        // window steps to the screen's left edge for that moment, so what it says stays in sight beside the Installer,
        // and comes back to the middle after.
        if changed, let window, let screen = window.screen ?? NSScreen.main {
            if case .installing(_, retry: false) = moment {
                let shown = screen.visibleFrame
                window.setFrameOrigin(NSPoint(x: shown.minX + 16, y: shown.midY - window.frame.height / 2))
            } else if case .installing(_, retry: false) = before {
                window.center()
            }
        }
        if (new || changed) && !(firstWindow && approvalRecent) && !(pageFirst && window?.isVisible == true) {  // (they may write in her page beside it)
            window?.makeKeyAndOrderFront(nil)
            if new { window?.makeFirstResponder(nil) }  // (macOS drew its keyboard frame round the first Connect; Tab still begins there)
            comeForward()
        }
        let discovering = moment == .accounts && setupRows(accounts, checked: accountsChecked, more: moreAccounts,
                                                           busy: pendingAccounts.union(accountErrors.keys),
                                                           elapsed: accountsWaited).discovering
        screenShown(moment, checking: looking || discovering)
    }

    func windowWillClose(_ notification: Notification) {
        try? checkInput?.fileHandleForWriting.close()
        cancelSetupWaits()
    }

    func cancelSetupWaits() {
        hush()
        openRequest = UUID()
        firstPictured = false  // (that request's answer comes no more: a Connect pressed in the next window is not held for it)
        pageAfterMoment = false
        pageWaitsForCalendar = false
        endOpenAccess()
        deferredOpen = false
        following = nil
        endsJobs()
        withdrawQueued()
        getProgram()  // (nothing waits for a program now: its download ends)
        closeSetupInput()
        watching?.invalidate()
        networkWait?.cancel()
        networkWait = nil
    }

    func closeSetupInput() {
        try? setupInput?.fileHandleForWriting.close()
        setupInput = nil
    }

    /// The keeper runs for this folder now: one mark and one voice, its. This copy goes, without stopping her (never
    /// Quit's work), once no start or setup window of its own is open and no update is on its way in through it. Her page
    /// open here is not closed under the person: this copy is only that window from now on, and asks the keeper at each
    /// look to open the page (`copySaid`). Not while its microphone is on, or words or files in it are not sent.
    func handOver() {
        let copies = otherCopies()
        // (its start, a question of macOS or an update can hold this copy for minutes: never two marks meanwhile)
        if keeperMarks != (!keeping && copies.contains(where: \.keeper)) {
            keeperMarks.toggle()
            place()
        }
        #if canImport(Sparkle)
        guard !silentUpdates.atWork else { return }
        #endif
        if besideKeeper, !copies.contains(where: \.keeper) {
            besideKeeper = false
            if here("stopped") { return handOverNow() }  // (Quit at the keeper's mark: hers whole, this copy's page too)
        }
        guard !attendingOpen, !waitingForAccess,
              handsOver(keeping: keeping, busy: starter != nil || window?.isVisible == true, others: copies) else { return }
        guard MainActor.assumeIsolated({ MacWorkspace.shared.open }) else { return handOverNow() }
        if !besideKeeper {
            besideKeeper = true
            pageSaid = nil
            dropReady()
        }
        if voice != nil, !voiceStopping { stopVoice() }  // (kept on: the keeper's copy brings it back by itself)
        MainActor.assumeIsolated {
            MacWorkspace.shared.ifFreeToMove { words in
                defer { self.pageSaid = words }  // (her answer still grows in it: at a look that finds it as it was)
                guard self.pageSaid == nil || self.pageSaid == words else { return }
                tell(["pageMoves": words >= 0 && MacWorkspace.shared.inFront, "words": words])  // (Settings is not her page: it stays)
            }
        }
    }

    /// Said by the other copy (tell), the keeper to the one her page is still open in, or that one to the keeper.
    /// `pageMoves`: that page may come over. In front of the person, the keeper opens it; elsewhere it would come before
    /// their work, so only a keeper that shows her page already answers. It opens clear, and says `pageDrawn`: the other
    /// looks again whether anything in its page is held, and only then do the two change places (more was said there since
    /// it was asked for: it is loaded once more first). `pageHere`: it is there, the other goes.
    /// `rests`: a person quit the keeper, so the other goes too, in the middle of a start of its own as well (behind a login
    /// both come up).
    func copySaid(_ said: [AnyHashable: Any]) {
        if let front = said["pageMoves"] as? Bool {
            guard keeping, up || connected, !blocked, !look.recoveryFailed else { return }
            guard MainActor.assumeIsolated({
                let page = MacWorkspace.shared
                let words = said["words"] as? Int
                if !front || page.visible || (page.unseen && page.hasDrawn && page.words == words) { return true }
                if page.unseen && !page.hasDrawn { return false }  // (`pageDrawn` brings the other's next word)
                page.comeUnseen(words)
                return !page.unseen
            }) else { return }
            if front { openConversation() }
            pageHere()
        } else if said["pageDrawn"] != nil, besideKeeper {
            handOver()
        } else if said["pageHere"] != nil, besideKeeper {
            MainActor.assumeIsolated {
                MacWorkspace.shared.ifNothingHeld { [weak self] in
                    #if canImport(Sparkle)
                    guard !silentUpdates.atWork else { return }
                    #endif
                    if let self, self.besideKeeper, !self.turningOff {
                        note("her page moved to the keeper's window")
                        self.handOverNow()
                    }
                }
            }
        } else if said["rests"] != nil, !keeping {
            guard !turningOff else { return }
            keeperRests = true
            RunLoop.main.perform { self.quit() }  // (as below)
        } else if said["quits"] != nil, keeping {
            if turningOff { return openedWhileLeaving = false }  // (what waits below would not run any more)
            RunLoop.main.perform { self.quit() }  // (asked inside the main queue, whose next block is what lets the app go: it would wait for itself)
        }
    }

    /// Said once macOS shows this copy's window (asked for on the next turn, there some time later): until then the other
    /// copy's stays, so her page is never gone from the screen.
    func pageHere(_ looks: Int = 40) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
            guard MacWorkspace.shared.visible else { return }
            if MacWorkspace.shared.onScreen { tell(["pageHere": true]) } else if looks > 0 { self.pageHere(looks - 1) }
        }
    }

    /// This copy goes for the keeper's: her voice here first, ended whole if it has not left voiceGrace after it was
    /// asked, so no microphone of this copy stays open (kept on, the keeper's copy brings it back by itself: a restart
    /// is not a hand-over).
    func handOverNow() {
        guard !turningOff else { return }
        turningOff = true
        note("handed the mark to the keeper")
        #if canImport(Sparkle)
        silentUpdates.dueAgain()
        #endif
        if let run = voice {
            run.terminate()
            let until = Date().addingTimeInterval(voiceGrace)
            while run.isRunning && Date() < until { usleep(100_000) }
            cutVoice(run, why: "still on \(voiceGrace) s after the hand-over asked it to end")
        }
        MainActor.assumeIsolated { MacWorkspace.shared.leaveRoom { exit(0) } }
    }

    func quit() {  // she rests, and so does this mark, until the app is opened again, ./vx up or login
        popover.performClose(nil)
        // (asked while she already leaves: the last word counts, not the click before it. Told twice, macOS would end this
        // copy at once, before she is stopped)
        guard !turningOff else { return openedWhileLeaving = false }
        NSApp.terminate(nil)
    }
    @objc func turnOff(_ sender: Any?) { quit() }
    @objc func quitAgain(_ event: NSAppleEventDescriptor, reply: NSAppleEventDescriptor) { openedWhileLeaving = false }

    /// Quit's work: a start this app made stopped whole (a setup's downloads and builds too), then what of
    /// her had started already (./vx down: nothing, when nothing had). When this Mac ends the session (`sessionEnds`),
    /// her parts stop the same way but no rest is marked, so the keeper brings her back at login.
    func rest(sessionEnds: Bool = false) {
        // (marked before that start lets go of the lock: a job that waits at it for the Workers' engine would bring it up first)
        if !sessionEnds { FileManager.default.createFile(atPath: "\(logs)/stopped", contents: nil) }
        if [starter, behind].map(stopping).contains(false) { note("a start would not stop") }  // (each is told, whatever the other does)
        starter = nil
        behind = nil
        stopping(roundRun)  // (it may be starting her: never waited out)
        if keeperRests { return }
        _ = vx(sessionEnds ? ["down", "--session-ends"] : ["down"])
    }

    // The same app owns setup and the running menu bar, including when the Dock or Command-Q quits it, and when macOS
    // quits it to log out, restart or shut down (read here, on the main thread, while its quit event is current).
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if installingApp || updateGoesIn() || (packaged && requiresManualInstall(at: installed)) {
            guard MacWorkspace.shared.isMade else { return .terminateNow }
            MacWorkspace.shared.leaveRoom { sender.reply(toApplicationShouldTerminate: true) }
            return .terminateLater
        }
        guard !turningOff else { return .terminateLater }
        let ends = sessionEnd(NSAppleEventManager.shared().currentAppleEvent, poweringOff: poweringOff)
        // Keep the original quit event. All presses share the first deadline.
        if !MacWorkspace.shared.waitForNote({ [weak self] in self?.finishQuit(ends) }) {
            finishQuit(ends)
        }
        return .terminateLater
    }
    @MainActor private func finishQuit(_ ends: String?) {
        guard !turningOff else { return }
        // (a keeper that came up beside this copy while it still started her, as at a slow start, goes too: else it stays with its
        // pale mark and nothing to do)
        let keeperStays = ends == nil && !keeping && !besideKeeper && !keeperRests && otherCopies().contains(where: \.keeper)
        if besideKeeper && !keeperRests && ends == nil && otherCopies().contains(where: \.keeper) {  // (the keeper turns her off, its mark with her)
            tell(["quits": true])
            handOverNow()
            return
        }
        turningOff = true
        if keeping && ends == nil { tell(["rests": true]) }
        showMark()  // (pale from the press on: its dot stood 8 to 18 s longer, while her parts stopped)
        // (macOS asks above only once while this answer is open: a Quit from the Dock after it, or the session's end, is heard here)
        NSAppleEventManager.shared().setEventHandler(self, andSelector: #selector(quitAgain(_:reply:)),
            forEventClass: AEEventClass(kCoreEventClass), andEventID: AEEventID(kAEQuitApplication))
        #if canImport(Sparkle)
        silentUpdates.dueAgain()
        #endif
        MacWorkspace.shared.turnOff()
        window?.orderOut(nil)
        cancelSetupWaits()
        approvalRuns.values.forEach { $0.terminate() }  // (a sign-in's own tool, still waiting for the browser)
        let leaving = voice  // (asked to end here, and ended whole below if it has not gone: this app leaves next)
        voiceAtEnd()
        note(ends.map { "this Mac is going to \($0): she stops for it, and is not marked resting" }
             ?? "Quit Viventium AI: she rests until the app is opened again")
        DispatchQueue.global().async {
            if let leaving {
                for _ in 0..<Int(voiceGrace * 10) where leaving.isRunning { usleep(100_000) }
                cutVoice(leaving, why: "still on \(voiceGrace) s after Quit asked it to end")
            }
            self.rest(sessionEnds: ends != nil)
            DispatchQueue.main.async {
                // (once her parts stopped here, so its own Quit finds nothing left to stop; not where she was opened again meanwhile)
                if keeperStays && !self.openedWhileLeaving { tell(["quits": true]) }
                // (macOS's own "Quit & Reopen", after a permission is given in System Settings, quits as a log-out does and
                // opens her 3 s later, while she still stops: an open that comes after the quit counts, whatever the quit was)
                if self.openedWhileLeaving { opensOnceGone() }
                NSApp.reply(toApplicationShouldTerminate: true)
            }
        }
    }
}

extension Bar {
    /// Update the calendar note only while macOS allows it. Only a foreground open can request access.
    func acquaintLook(_ access: AcquaintAccess = AcquaintAccess()) {
        guard !turningOff, !waitingForAccess else { return }
        let settings = acquaintSettings(), given = readJSON("\(acquaintFolder)/permissions.json")
        let granted = settings.days && access.calendarGiven()
        var calendar = given["calendar"] as? String ?? ""
        if settings.days, calendar == "granted", access.calendarPending() {  // (a new build macOS has not been asked for:
            keepAnswers(["calendar": ""])                                    // asked again in this build's own first
            // foreground open, as the microphone is; the note kept meanwhile)
            note("getting to know you: calendar access no longer given to this build, asked again in its one moment")
            calendar = ""
        }
        if granted, calendar != "granted" {  // (given since, in System Settings: theirs)
            keepAnswers(["calendar": "granted"])
            note("getting to know you: calendar access given in System Settings")
            calendar = "granted"
        }
        if settings.days != acquaintDays || granted != acquaintGranted {
            acquaintLooked = 0
            acquaintDays = settings.days
            acquaintGranted = granted
        }
        guard access.folderGiven() else { return }  // (the answer is kept all the same: only the note waits for its folder)
        let now = Date().timeIntervalSince1970
        guard now - acquaintLooked >= 15 * 60 else {
            // (macOS does not tell of every change: the first event after Calendar's first start on a Mac was not told)
            guard granted, now - max(calendarGlanced, acquaintLooked) >= calendarGlance else { return }
            calendarGlanced = now
            return access.glance { [weak self] in self?.calendarChanged(access) }
        }
        acquaintLooked = now
        // (the note it wrote: written while access is given and My days ahead is on; taken out once access is taken
        // back, it is off, or the answer kept here is no; kept while macOS is asked again, until that answer)
        if granted {
            access.export { [weak self] in
                // Life may still be starting. Only this failed look can release its own debounce.
                if self?.acquaintLooked == now { self?.acquaintLooked = 0 }
            }
        } else if !calendar.isEmpty || !settings.days { access.withdraw() }
    }

    /// Hears macOS say so, from the first look on (it makes the store): nothing is asked or read for it.
    func hearCalendar(_ access: AcquaintAccess = AcquaintAccess()) {
        NotificationCenter.default.addObserver(forName: .EKEventStoreChanged, object: nil, queue: .main) { [weak self] _ in
            self?.calendarChanged(access)
        }
    }

    /// macOS says that something in their calendars changed (made here, or arrived from another device): looked at again
    /// a moment later, one look for many changes at once, and no more than one in a few seconds while a whole calendar
    /// arrives. So "look at my calendar again, I just added something" is answered from the note as it stands: with the look
    /// every 15 minutes alone, that wish went to a Worker.
    func calendarChanged(_ access: AcquaintAccess) {
        guard !calendarLookDue else { return }
        calendarLookDue = true
        let since = Date().timeIntervalSince1970 - calendarChangeLooked
        DispatchQueue.main.asyncAfter(deadline: .now() + max(calendarQuiet, min(calendarSpacing, calendarSpacing - since))) { [weak self] in
            guard let self else { return }
            self.calendarLookDue = false
            self.calendarChangeLooked = Date().timeIntervalSince1970
            self.acquaintLooked = 0  // (held back now, by a start at work or a switch off: the next look takes it)
            self.acquaintLook(access)
        }
    }

    /// Allow, pressed in Settings for a folder or the calendar macOS was told no to (settings/runtime.py allow_again): that one
    /// answer is taken back and the thing touched once, so macOS asks again, as at setup. Only by such a press, taken in its
    /// first seconds or never: no question comes by itself.
    func allowAgain(_ access: AllowAccess = AllowAccess()) {
        let path = "\(acquaintFolder)/allow.json"
        guard allowing.isEmpty, FileManager.default.fileExists(atPath: path) else { return }
        let press = readJSON(path)
        guard let what = press["what"] as? String, answerKeptAs[what] != nil, let at = press["at"] as? Double, press["taken"] == nil,
              (0..<10).contains(Date().timeIntervalSince1970 - at) else {  // (taken: by a copy that ended while macOS asked)
            unlink(path)
            return
        }
        if let taken = try? JSONSerialization.data(withJSONObject: press.merging(["taken": true]) { _, new in new }) {
            writeWhole(path, taken)  // (Settings: macOS is asking now)
        }
        allow(what, access) { _ in
            unlink(path)
            MainActor.assumeIsolated { MacWorkspace.shared.lookAgain() }
        }
    }

    func allow(_ what: String, _ access: AllowAccess = AllowAccess(), then: @escaping (Bool) -> Void) {
        guard allowing.isEmpty, let service = answerKeptAs[what] else { return }
        allowing = what
        let answered = { (answer: String) in
            if what == "Calendar" {
                keepAnswers(["calendar": answer])
            } else {
                let kept = readJSON("\(acquaintFolder)/permissions.json")["folders"] as? [String: String] ?? [:]
                keepAnswers(["folders": kept.merging([what: answer]) { _, new in new }])
            }
            self.allowing = ""
            self.acquaintLooked = 0  // (the calendar note at the next look)
            note("allow again: \(what) \(answer)")
            then(answer == "granted")
        }
        DispatchQueue.global(qos: .userInitiated).async {
            if what == "Calendar" {
                if access.calendarGiven() { return DispatchQueue.main.async { answered("granted") } }
                access.takeBack(service)
                return DispatchQueue.main.async { access.calendar(answered) }
            }
            // (touched first: switched on in System Settings since, it is open and nothing is taken back. A no that macOS keeps
            // comes at once; one that took its time was a person's answer to macOS's question just now, and is not asked again)
            let from = Date()
            var given = access.folder(what)
            if !given && Date().timeIntervalSince(from) < 1 {
                access.takeBack(service)
                given = access.folder(what)
            }
            if given && what == "Documents" { access.makeLife() }  // (else made by her next start: no memory until then)
            DispatchQueue.main.async { answered(given ? "granted" : "denied") }
        }
    }

    func acquaintAskCalendar(_ access: AcquaintAccess, then: @escaping () -> Void = {}) {
        acquaintAsking = true
        access.request { calendar in
            keepAnswers(["calendar": calendar])
            note("getting to know you: calendar access \(calendar)")
            self.acquaintAsking = false
            self.acquaintLooked = 0  // (its first calendar note at the next look)
            then()
        }
    }
}

extension Bar {
    /// A voice mode chosen with no call on this Mac: the microphone first, macOS's to allow (asked once, on this click;
    /// refused, the panel leads to its setting); then the mode, saved; then her voice here (resting: she starts first,
    /// and no page opens).
    func hearHim(_ mode: String) {
        switch instance == "dev" ? "allowed" : voiceAccess.now() {  // (the dev copy: a bench's files, no microphone)
        case "allowed": break
        case "ask":
            // Defer only to a foreground permission sequence. A keeper alone has no timer that can answer a tap.
            if catchingUp || ((attendingOpen || dry) && catchUpDue()) {
                let over = pageMicsHere().on  // (noted at his tap, before the mode is saved: a page microphone
                // turned on meanwhile is his newer choice, never one his tap takes over)
                voiceHeld = mode  // (kept as a restart keeps it: its mode saved, on until chat only or a
                voiceTapped = true  // take-over; started once that moment allows it. His tap, held: over his page's
                voiceTapOver = over  // calls here only as they were then, at once: the moment may answer first)
                return change(["mode": mode]) { saved in
                    guard saved else { self.voiceHeld = nil; return }
                    self.keepVoice(true)
                    self.voiceTries = 0
                    self.voiceTryAt = .distantPast
                    self.told = heldLine
                    if dry {
                        print("held \(mode)")
                        print("told \(self.told)")
                        if !self.voiceTapOver.isEmpty { print("over \(self.voiceTapOver.sorted().joined(separator: ","))") }
                    }
                    if self.popover.isShown { self.draw() }
                }
            }
            // (this build's moment has passed and macOS was still never asked: its setting reset since; his click.
            // Tapped again while macOS asks: one question, answered for the latest tap)
            voiceAskMode = mode
            guard !voiceAsking else { return }
            voiceAsking = true
            return voiceAccess.ask { yes in
                self.voiceAsking = false
                guard !self.turningOff else { return }
                if yes { self.hearHim(self.voiceAskMode) } else { self.refusedMicrophone() }
                self.continueOpenAccess()
            }
        default: return refusedMicrophone()
        }
        hearHimAllowed(mode)
    }

    /// His voice mode with the microphone allowed: the mode, kept on, then her voice here (his tap: over his page's
    /// calls here as they are at his tap only, or as a held tap noted them; the latest choice wins).
    func hearHimAllowed(_ mode: String, over: Set<String>? = nil) {
        let over = over ?? pageMicsHere().on  // (noted at his tap, before the mode is saved)
        microphoneRefused = false
        let kept = FileManager.default.fileExists(atPath: voiceKept)
        let before = (voiceBack, voiceTapped, voiceTapOver, voiceTries, voiceTryAt)
        let tapped = {
            self.look.ears = true  // (lit at once; her own status says so once her voice is in)
            self.look.mode = mode
            if self.popover.isShown { self.draw() }
            self.keepVoice(true)  // (on until chat only or a take-over: back by itself after a restart or his Quit)
            self.voiceBack = false
            self.voiceTapped = true
            self.voiceTapOver = over
            self.voiceTries = 0
            self.voiceTryAt = .distantPast
        }
        // (its program loaded already: it joins while the mode is saved, and opens the microphone only after that)
        let loaded = voiceCanStart && voice == nil && voiceReady?.run.isRunning == true ? voiceReady : nil
        if let loaded {
            tapped()
            loaded.saving = true
            startVoice(mode)
        }
        change(["mode": mode]) { saved in  // (the mode first: her first microphone in a room reads it)
            if let loaded {
                loaded.saving = false
                guard self.voiceLoaded === loaded else { return }  // (a later tap's program: its own save speaks to it)
                if !saved {  // (as before the tap, whole)
                    self.stopVoice()
                    (self.voiceBack, self.voiceTapped, self.voiceTapOver, self.voiceTries, self.voiceTryAt) = before
                    self.keepVoice(kept)
                } else if self.voice != nil {
                    loaded.say("saved")
                } else if loaded.missed {
                    self.look.ears = true  // (lit while it starts: the save's answer has just read her status)
                    self.startVoice(mode)
                } else if self.told.isEmpty {  // (refused meanwhile: its line, which the save's answer has just cleared)
                    self.told = loaded.told
                    if self.popover.isShown { self.draw() }
                }
                return
            }
            guard saved else { return }
            tapped()
            if self.voiceCanStart { return self.startVoice(mode) }  // (her mind's first answer is hers to give him: no new start)
            self.voiceAfterStart = true
            self.begin()
        }
    }

    func refusedMicrophone() {
        microphoneRefused = true
        look.ears = false
        told = "Viventium AI needs the microphone to hear you."
        note("a voice mode chosen: macOS does not allow the microphone")
        if dry { print("microphone refused") }
        if popover.isShown { draw() }
    }

    /// Where her voice here takes and gives its sound (VX_MAC_VOICE): this Mac's own microphone and speakers. The
    /// development copy never opens those: its parts say where; nil, it has no voice of its own.
    var voiceDevices: String? {
        let named = instance == "dev" ? parts?.voice : "platform"
        return named?.isEmpty == false ? named : nil
    }

    /// Her voice's program loaded as the panel opens, so a voice mode starts at his tap and not some moments after it:
    /// everything it needs is read in, then it waits for the tap's line (call/mac_voice.py tap_line). It asks nothing,
    /// joins nothing and opens no device before. The panel closed without that tap: it ends. So nothing of it is left
    /// between two openings, and an update never finds an old one.
    func readyVoice() {
        guard !dry || spawnForCheck, voice == nil, voiceReady == nil, !voiceReadyEnded, voiceCanStart, !turningOff, markWanted, !besideKeeper,
              instance == "dev" || voiceAccess.now() == "allowed", let devices = voiceDevices else { return }
        voiceReady = LoadedVoice(spawnVoice(devices, ready: true))
    }

    var voiceLog: String { "\(logs)/mac-voice.log" }

    func dropReady() {
        voiceReady?.run.terminate()
        voiceReady = nil
    }

    /// Her voice here: `./vx voice`, this app's own child (macOS counts its microphone as this app's), its input this
    /// app's pipe (this app gone, it ends), what it says read line by line. One at a time.
    func startVoice(_ mode: String = "") {
        guard !turningOff else { return }
        // (the menu bar switched off: her voice here would have no control left to stop it, so it never starts, as
        // markGone ends one already on)
        guard markWanted else { return note("her voice here: the menu bar is off; it does not start") }
        guard !besideKeeper else { return }  // (the keeper's copy brings it back by itself)
        if dry && !spawnForCheck { return print("voice \(mode)") }
        if voice != nil {  // (one at a time; one still ending: this one once it has gone)
            if voiceStopping { voiceNext = mode }
            return
        }
        guard let devices = voiceDevices else {
            look.ears = false
            told = "The development copy has no voice of its own."
            if popover.isShown { draw() }
            return
        }
        voiceLiveAt = nil
        voiceWhy = ""
        voiceLoaded = voiceReady?.run.isRunning == true ? voiceReady : nil
        voiceReady = nil
        if let loaded = voiceLoaded {
            var words: [String: Any] = ["back": voiceBack]
            words["over"] = voiceOverEnv()
            words["early"] = keepsFirstWords(mode)
            loaded.say(String(decoding: try! JSONSerialization.data(withJSONObject: words, options: .sortedKeys), as: UTF8.self))
            if !loaded.saving { loaded.say("saved") }
            rename(voiceLog + ".ready", voiceLog)
            voice = loaded.run
            voiceInput = loaded.input
            return note("her voice here: starting, loaded already")
        }
        guard let made = spawnVoice(devices, ready: false, early: keepsFirstWords(mode)) else {
            note("her voice here would not start")
            look.ears = false
            if voiceBack { afterVoice(1) } else { told = "The voice could not start. Try again in a moment." }
            if popover.isShown { draw() }
            return
        }
        voice = made.run
        voiceInput = made.input
        note("her voice here: starting" + (voiceBack ? " (back by itself)" : ""))
    }

    /// Whether what they say from this press on is kept until the call stands (call/mac_voice.py FirstWords): in Talk and
    /// Listen, as on the page; never at a come-back by itself, nor over a call of the page here, which hears them already.
    func keepsFirstWords(_ mode: String) -> Bool { !voiceBack && voiceTapOver.isEmpty && ["talk", "listen"].contains(mode) }

    func spawnVoice(_ devices: String, ready: Bool, early: Bool = false) -> (run: Process, input: Pipe)? {
        guard let command = vxCommand(["voice"]) else { return nil }
        let run = Process(), input = Pipe(), out = Pipe()
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)  // (a line to one just gone: an error here)
        run.executableURL = URL(fileURLWithPath: command.program)
        run.arguments = command.args
        run.currentDirectoryURL = URL(fileURLWithPath: command.folder)
        var env = environment()
        // (this Mac's microphone and speakers: only as this app asks, once allowed; "ready:": loaded before his tap, those
        // two below then come in the tap's line. A voice program older than this app refuses that word: no microphone)
        env["VX_MAC_VOICE"] = (ready ? "ready:" : "") + devices
        env["VX_PAGE"] = page  // (it asks for its place as her page on this Mac asks)
        env["VX_MAC_VOICE_BACK"] = voiceBack ? "1" : nil  // (back by itself: never over a call)
        env["VX_MAC_VOICE_OVER"] = voiceOverEnv()  // (his tap: the page calls it may take over, read again there)
        env["VX_MAC_VOICE_EARLY"] = early ? "1" : nil
        run.environment = env
        run.standardInput = input
        run.standardOutput = out
        let log = voiceLog + (ready ? ".ready" : "")  // (what it says of itself: this run's only)
        FileManager.default.createFile(atPath: log, contents: nil, attributes: [.posixPermissions: 0o600])
        run.standardError = FileHandle(forWritingAtPath: log) ?? FileHandle.nullDevice
        readLines(of: run, from: out, line: { line in
            guard let said = parse(line) else { return }
            DispatchQueue.main.async {
                let state = said["state"] as? String
                if state == "ready" {
                    for one in [self.voiceReady, self.voiceLoaded] where one?.run === run { one?.waits() }
                    return
                }
                if self.voice !== run { return }
                if state != "ended", self.voiceLoaded?.run === run { self.voiceLoaded?.took = true }
                self.heardVoice(said)
            }
        }, ended: { code in
            if self.voiceReady?.run === run {
                self.voiceReady = nil
                self.voiceReadyEnded = true
            }
            self.voiceEnded(run, code: code)
        })
        do { try run.run() } catch {
            out.fileHandleForReading.readabilityHandler = nil
            return nil
        }
        return (run, input)
    }

    func heardVoice(_ said: [String: Any]) {
        switch said["state"] as? String {
        case "hearing":
            guard voice != nil && !voiceStopping else { return }
            voiceHears = true
            return showDot()
        case "preparing":
            guard voice != nil && !voiceStopping else { return }
            waitingForHearing = true
            voiceHears = false
            showDot()
        case "joined":  // (in its room, before its microphone: from now on his newer choice elsewhere ends it)
            guard let room = said["room"] as? String, voice != nil else { return }
            waitingForHearing = false
            voiceRoom = room
            voiceNewerSince = nil
            voiceLooking?.invalidate()
            let looking = Timer(timeInterval: voiceLook, repeats: true) { [weak self] _ in self?.lookAtVoice() }
            RunLoop.main.add(looking, forMode: .common)  // (a menu or a panel open never holds it)
            voiceLooking = looking
            return
        case "live":
            voiceLiveAt = Date()  // (her agent follows its microphone: a try counts as a working one after a minute)
            voiceHears = false  // (her own status says it from here)
            voiceTapped = false  // (his tap done: a later end comes back as a restart does, never over a call)
            note("her voice here: live" + ((said["seconds"] as? Double).map { " in \($0) s" } ?? ""))
        case "took":  // (his page's microphone there went off at its ask: on again, his page's newer choice)
            if let room = said["room"] as? String { voiceTapOver.remove(room) }
            return
        case "ended":
            voiceWhy = said["why"] as? String ?? ""  // (shown only if it stays off: its exit status decides)
            note("her voice here: ended" + (voiceWhy.isEmpty ? "" : " (\(voiceWhy))"))
        default: return
        }
        if popover.isShown { draw() }
    }

    func voiceEnded(_ run: Process, code: Int32) {
        guard voice === run else { return }
        waitingForHearing = false
        voiceHears = false
        let asked = voiceStopping  // (this app asked it to end: what this app decided stands)
        let code = voiceCut && !asked ? 3 : code  // (ended whole at his newer choice: it stays off, as it would have)
        note("her voice here: ended, status \(code)\(asked ? ", as this app asked" : "")")
        voiceLooking?.invalidate()
        voiceLooking = nil
        voiceRoom = nil
        voiceNewerSince = nil
        voiceCut = false
        voice = nil
        voiceInput = nil
        voiceStopping = false
        look.ears = false  // (until her own status says otherwise: a call on her page)
        showDot()
        if let next = voiceNext {  // (chosen again while it was ending)
            voiceNext = nil
            return startVoice(next)
        }
        if !asked, let loaded = voiceLoaded, loaded.run === run, !loaded.took {  // (it left before it took his tap: an
            voiceWhy = ""  // older one, or an update moving in. Started afresh, once his mode is saved)
            loaded.missed = true
            look.ears = true
            return loaded.saving ? () : startVoice(look.mode)
        }
        if !asked { afterVoice(code) }
        voiceLoaded?.told = told
        if popover.isShown {
            read()
            readyVoice()
        }
    }

    /// While its program is in its room: his newer choice in another conversation, the program's own rule
    /// (call/mac_voice.py newer_elsewhere: a call there, or his microphone on, his phone's too). The program ends at
    /// its own next look; seen at every look of this app for voiceGrace and it still runs, it is stuck, and is ended
    /// whole here, as its own MOVED end. A leg's room is its own: his page's microphone on there is the program's to
    /// read (her ears follow one of the two at a time, call/agent.py His).
    func lookAtVoice(now: Date = Date()) {
        guard let run = voice, let mine = voiceRoom, !voiceStopping, !voiceCut else { return }
        let newer = (openConversations() ?? []).contains { said in
            (said["call"] as? Bool == true || said["ears"] as? Bool == true) && said["room"] as? String != mine
        }
        guard newer else { voiceNewerSince = nil; return }
        guard let since = voiceNewerSince else { voiceNewerSince = now; return }
        guard now.timeIntervalSince(since) >= voiceGrace, run.isRunning else { return }
        voiceCut = true
        voiceWhy = movedLine
        cutVoice(run, why: "still on \(voiceGrace) s after his newer choice in another conversation")
    }

    /// Her voice here kept on by his tap (a mark in this app's logs folder): back by itself after a restart or his Quit, until
    /// chat only or a take-over (his page, another call) ends it.
    var voiceKept: String { "\(logs)/voice-here" }

    func keepVoice(_ on: Bool) {
        if on {
            guard !here("menubar.off") else { return }  // (switched off in Settings: kept on no more, his setting wins,
            FileManager.default.createFile(atPath: voiceKept, contents: Data(), attributes: [.posixPermissions: 0o600])
            if here("menubar.off") { try? FileManager.default.removeItem(atPath: voiceKept) }  // also when a tap's save
            // answers after it: vx menubar off writes the switch before it takes this mark down)
        } else {
            try? FileManager.default.removeItem(atPath: voiceKept)
            voiceTapped = false
        }
    }

    /// What its exit status says (call/mac_voice.py), never its words: 0, ended as asked (chat only chosen there) and 3,
    /// a take-over or a refusal: it stays off (its line shown, when his tap started it); 4, or any other end (it
    /// stopped by itself): back once Viventium is up, after a wait that grows while no try goes live (voiceWait); after
    /// ten such tries, one line and it stays off.
    func afterVoice(_ code: Int32) {
        switch code {
        case 0, 3:
            keepVoice(false)
            if code == 3, !voiceBack, !voiceWhy.isEmpty { told = voiceWhy }
            note("her voice here: stays off")
        default:
            guard FileManager.default.fileExists(atPath: voiceKept) else { return }
            let lasted = voiceLiveAt.map { Date().timeIntervalSince($0) >= 60 } ?? false  // (a minute live: tries anew;
            voiceTries = lasted ? 1 : voiceTries + 1  // a loop of short calls stops after ten)
            guard voiceTries <= 10 else {
                keepVoice(false)
                told = "The voice could not start. Choose a voice mode again."
                return note("her voice here: ten tries without a call; it stays off")
            }
            voiceTryAt = Date().addingTimeInterval(voiceWait(voiceTries))
            note("her voice here: back in \(Int(voiceWait(voiceTries))) s, try \(voiceTries) of 10")
        }
    }

    /// Her voice here back by itself (a restart is not a hand-over): kept on, not running,
    /// Viventium up, its wait over. Never a prompt: on "ask" (a new build, which macOS is asked about once, at the
    /// catch-up's moment) it waits; refused, it stays off. Never over a call: the program refuses then.
    func resumeVoice(now: Date = Date()) {
        takesWindowsTalk()
        guard !turningOff, voice == nil, !voiceStopping, !voiceAfterStart, voiceHeld == nil, voiceCanStart, now >= voiceTryAt,  // (their own start
              voiceLoaded?.saving != true,  // on its way, or held, or a tap's mode still being saved)
              FileManager.default.fileExists(atPath: voiceKept), markWanted, !keeperMarks else { return }
        if instance == "dev" {
            guard parts?.voice?.isEmpty == false else { return keepVoice(false) }
        } else {
            switch voiceAccess.now() {
            case "allowed": break
            case "refused": return keepVoice(false)
            default: return
            }
        }
        voiceBack = !tapStillHis()  // (a try of his tap, her ears never on it yet: his tap, over what it went over only)
        voiceTryAt = now.addingTimeInterval(voiceWait(voiceTries + 1))  // (until its end says when)
        startVoice(look.mode)
    }

    /// Talk, Quiet or Listen was on in her window as this app ended, and nobody has that window open now (opened at login without
    /// it, or back after a crash): her voice here goes on in its place, and has the microphone alone. Only with no other copy
    /// of this app beside it (her window may stand in that one), and once no call is on any more: that window's own, ended with
    /// the app, still stands for some seconds, and a come-back over a call stays off for good (call/mac_voice.py).
    func takesWindowsTalk() {
        guard voiceCanStart, !settingUp, !waitingForAccess, !turningOff, voice == nil, starter == nil, !attendingOpen, window?.isVisible != true, markWanted,
              FileManager.default.fileExists(atPath: MacWorkspace.talksKept), !FileManager.default.fileExists(atPath: voiceKept),
              instance == "dev" || voiceAccess.now() == "allowed", otherCopies().isEmpty,
              MainActor.assumeIsolated({ !MacWorkspace.shared.open }),
              !(openConversations() ?? []).contains(where: { $0["call"] as? Bool == true || $0["ears"] as? Bool == true }),
              rename(MacWorkspace.talksKept, voiceKept) == 0 else { return }
        voiceTries = 0
        voiceTryAt = .distantPast
        note("her voice here: takes over what was on in her window")
    }

    /// Whether a try of his tap is still his tap: over his page's calls here that had his microphone on when he tapped
    /// and have had it since (each look drops one seen quiet). His page's microphone on here in any other (a call
    /// begun since, or quiet and on again) is his newer choice, the latest wins: from then on its tries come back as a
    /// restart's do, never over a call. While its run is on, a look only drops one seen quiet: the program keeps one
    /// voice at a time itself, reads his page's calls again as it joins (VX_MAC_VOICE_OVER) and says which it took.
    @discardableResult func tapStillHis() -> Bool {
        guard voiceTapped else { return false }
        guard voice == nil else {
            voiceTapOver.subtract(pageMicsHere().quiet)
            return true
        }
        let page = pageMicsHere()
        guard page.on.isSubset(of: voiceTapOver) else {
            voiceTapped = false
            note("her voice here: a call on his page here is newer than his tap; it comes back as a restart does")
            return false
        }
        voiceTapOver.subtract(page.quiet)
        return true
    }

    /// What his tap may take over, for the program (VX_MAC_VOICE_OVER): his page's calls here noted at his tap and his
    /// since; a come-back names none (it refuses any call itself).
    func voiceOverEnv() -> String? { voiceBack ? nil : voiceTapOver.sorted().joined(separator: ",") }

    /// Her voice here asked to end: it leaves its conversation, then goes; still running voiceGrace later, it is stuck
    /// and is ended whole (cutVoice). Nothing when it does not run.
    func stopVoice() {
        if dry && !spawnForCheck { return print("voice end") }
        dropReady()
        voiceLoaded = nil  // (a tap whose save is still on its way starts nothing any more)
        guard let run = voice else { return }
        voiceStopping = true
        voiceNext = nil
        run.terminate()
        DispatchQueue.main.asyncAfter(deadline: .now() + voiceGrace) {
            cutVoice(run, why: "still on \(voiceGrace) s after this app asked it to end")
        }
    }

    /// Finish an attended open with any microphone or calendar access macOS forgot. The
    /// packaged app has already checked the person's folders, alongside the downloads.
    func catchUp(_ access: CatchUpAccess = CatchUpAccess(), calendar: AcquaintAccess = AcquaintAccess(),
                 atSetup: Bool = false, done: @escaping () -> Void = {}) {
        guard !turningOff, !lookingAtFolders, !calendarAskingAtSetup,
              instance != "dev", !dry || buildMomentForCheck, !quietForCheck, !catchingUp, !acquaintAsking,
              atSetup || (!firstWindow && window?.isVisible != true) else { return done() }
        let build = access.build(), mark = "\(logs)/asked-build"
        guard !build.isEmpty, (try? String(contentsOfFile: mark, encoding: .utf8)) != build
                || permissionMissing(access, calendar) else { return done() }
        catchingUp = true
        note("a new build's first start: what macOS forgot is asked for now")
        let then = { (microphone: Bool) in  // (one after the other: the microphone, the camera, the calendar it forgot, the folders it reads)
            guard !self.turningOff, !packaged || self.attendingOpen else {
                self.catchingUp = false
                return done()
            }
            let rest = {
                if acquaintSettings().days, self.calendarGivenAtLaunch, calendar.calendarPending() {
                    self.acquaintAskCalendar(calendar) { access.folders { self.catchingUp = false; done() } }
                } else {
                    access.folders { self.catchingUp = false; done() }
                }
            }
            microphone ? access.askForCamera(rest) : rest()
        }
        // (no voice on this Mac yet: nothing to ask the microphone for; the first tap on one asks, hearHim)
        guard (talksHere || voiceHeld != nil) && access.microphone() == "ask" else {
            try? build.write(toFile: mark, atomically: true, encoding: .utf8)
            then(access.microphone() == "allowed")
            return heldVoiceAnswered(access.microphone() == "allowed")
        }
        access.askForMicrophone { yes in
            try? build.write(toFile: mark, atomically: true, encoding: .utf8)  // (marked done only once macOS has
            // answered: a copy that ends first, at a logout or a Quit, asks again at its next start)
            note("a new build's first start: the microphone \(yes ? "allowed" : "not allowed")")
            then(yes)
            self.heldVoiceAnswered(yes)  // (a voice mode tapped before this moment: now)
        }
    }

    /// Whether she can talk on this Mac, by the rule Settings shows voice by (vx voice-here: also before her Python is here).
    func readTalks() {
        DispatchQueue.global().async {
            let talks = !vx(["voice-here"]).said.contains("voice: no")
            DispatchQueue.main.async { self.talksHere = talks }
        }
    }

    // A replacement can keep its build number while macOS loses the grant. A refusal is not missing.
    func permissionMissing(_ access: CatchUpAccess, _ calendar: AcquaintAccess) -> Bool {
        packaged && attendingOpen && ((talksHere && access.microphone() == "ask") ||
            (calendarGivenAtLaunch && acquaintSettings().days && calendar.calendarPending()))
    }

    /// Whether this build's one moment (catchUp) is still to come: the microphone is asked there, never at a tap.
    func catchUpDue() -> Bool {
        let build = thisBuild()
        return !build.isEmpty && ((try? String(contentsOfFile: "\(logs)/asked-build", encoding: .utf8)) != build
                                || permissionMissing(buildMoment, buildMomentCalendar))
    }

    /// The tap held for this build's moment, once that moment has its answer: allowed, the tap goes on as his tap does
    /// (over his page's calls here only as they were at his tap) after its own checks again: a call on his phone begun
    /// since keeps it off and says so, a call on his page here begun since makes it a come-back; refused, the tap is
    /// dropped and the panel leads to the setting. Its mark kept, a restart in between brings it back as a restart
    /// does.
    func heldVoiceAnswered(_ allowed: Bool) {
        guard let mode = voiceHeld else { return }
        voiceHeld = nil
        if told == heldLine { told = "" }
        if let startHeld { return startHeld(mode, allowed) }
        guard allowed else {
            keepVoice(false)
            return refusedMicrophone()
        }
        if voice != nil && !voiceStopping { return }  // (here already: nothing more)
        if voiceOnPhone() {
            keepVoice(false)
            told = onPhoneLine
            if dry { print("told \(told)") }
            if popover.isShown { draw() }
            return
        }
        guard tapStillHis() else {  // (a call on his page here begun while it was held: his newer choice; as a
            voiceTries = 0          // restart's come-back, never over it)
            voiceTryAt = .distantPast
            return resumeVoice()
        }
        hearHimAllowed(mode, over: voiceTapOver)
    }

    /// Her voice here as this app ends: its mark stays, at his Quit as at a logout, so it is back by itself as she is:
    /// nobody turned it off. It leaves its conversation first (this app gone, it would end too).
    func voiceAtEnd() {
        stopVoice()
    }
}

// -- Checks that need no screen --

func flag(_ name: String) -> Int? { CommandLine.arguments.firstIndex(of: name) }

// `viventium-menubar ROOT --lines-check N`: N short children read as her voice here is read (readLines), each saying a
// line, then a last one as it ends (every other one with no line end): how many had both lines heard before their end.
if let at = flag("--lines-check") {
    final class Count { var whole = 0, done = 0, codes = Set<Int32>() }
    let runs = Int(CommandLine.arguments.count > at + 1 ? CommandLine.arguments[at + 1] : "") ?? 50, count = Count()
    func next() {
        final class Heard { var lines: [String] = [] }
        let run = Process(), out = Pipe(), heard = Heard()
        run.executableURL = URL(fileURLWithPath: "/bin/sh")
        run.arguments = ["-c", count.done % 2 == 0 ? "printf 'first\\nlast\\n'; exit 3" : "printf 'first\\nlast'; exit 3"]
        run.standardOutput = out
        readLines(of: run, from: out, line: { said in DispatchQueue.main.async { heard.lines.append(said) } }, ended: { code in
            if heard.lines == ["first", "last"] { count.whole += 1 }
            count.codes.insert(code)
            count.done += 1
            if count.done < runs { next() }
        })
        do { try run.run() } catch { count.done = runs }
    }
    next()
    let until = Date().addingTimeInterval(60)
    while count.done < runs && Date() < until { _ = RunLoop.main.run(mode: .default, before: Date().addingTimeInterval(0.05)) }
    print("whole \(count.whole) of \(runs), status \(count.codes.sorted())")
    exit(0)
}

// `--acquaint-look-dry LIFE [authorized|denied]`: run the normal look three times with a stand-in for EventKit (macOS
// not asked yet, or as given: full access only when "authorized"), and a stand-in request that says so, were the look
// ever to ask; "closed": Documents refused, "opened": then allowed; "changed": then changes macOS tells, five at once and
// one after their look, and one it does not tell.
// Stdin holds the note.
if let at = flag("--acquaint-look-dry"), at + 1 < CommandLine.arguments.count {
    _ = NSApplication.shared
    let folder = CommandLine.arguments[at + 1]
    let data = FileHandle.standardInput.readDataToEndOfFile()
    let bar = Bar()
    var answer: ((String) -> Void)?
    var access = AcquaintAccess()
    let extra = CommandLine.arguments.dropFirst(at + 2)
    var pending = !extra.contains("authorized") && !extra.contains("denied")
    var given = extra.contains("authorized")
    access.calendarPending = { pending }
    access.calendarGiven = { given }
    var opened = !extra.contains("closed")  // (Documents refused; "opened": allowed after the third look, then looked once more)
    access.folderGiven = { opened }
    access.request = { done in print("calendar requested"); answer = { pending = false; given = $0 == "granted"; done($0) } }
    access.export = { _ in print("calendar exported"); writeCalendarNote(folder, data) }
    access.glance = { moved in moved() }
    access.withdraw = { if withdrawCalendarNote(folder, turn: 0) { print("calendar note taken out") } }
    bar.acquaintLook(access)
    bar.acquaintLook(access)
    answer?("granted")
    bar.acquaintLook(access)
    if extra.contains("opened") { opened = true; bar.acquaintLook(access) }
    if extra.contains("changed") {  // (many changes at once, then one more right after their look)
        (bar.calendarQuiet, bar.calendarSpacing) = (0.1, 3)
        func pass(_ seconds: TimeInterval) { RunLoop.main.run(until: Date().addingTimeInterval(seconds)) }
        func changed() { NotificationCenter.default.post(name: .EKEventStoreChanged, object: nil) }
        bar.hearCalendar(access)
        for _ in 0..<5 { changed() }
        pass(1)
        print("looked again")
        changed()
        pass(0.5)
        print("not yet")
        pass(3)
        bar.acquaintLook(access)
        pass(0.5)
        print("told nothing")
        (bar.calendarGlance, bar.calendarSpacing) = (0, 0)
        bar.acquaintLook(access)
        pass(1)
    }
    exit(0)
}

// `viventium-menubar ROOT --settle-dry APP PLACE...`: APP opened as if it lay in its disk image, with those places in the stead
// of this Mac's Applications (one with a file 'runs' in it runs): what would be quit, opened or said, or that it goes on where it
// is (nothing is quit or opened; its copy is laid there).
if let at = flag("--settle-dry"), at + 2 < CommandLine.arguments.count {
    let places = CommandLine.arguments[(at + 2)...].map { URL(fileURLWithPath: $0) }
    let went = settle(URL(fileURLWithPath: CommandLine.arguments[at + 1]), readOnly: { _ in true }, places: places,
                      open: { print("open \($0.path)"); return true },
                      runs: { FileManager.default.fileExists(atPath: $0.appendingPathComponent("Contents/runs").path) },
                      say: { print($2 == nil ? "after a restart, from its image again"
                          : "drag it\($2 == places[0] ? "" : " into \($2!.path)")\($1.map { ", once \($0.path) has quit" } ?? "")") })
    print(went ? "goes" : "stays")
    exit(0)
}

// `viventium-menubar ROOT --allow-again-dry [yes|open|asked]`: the look for a press on Allow, three times, with stand-ins (no
// answer of macOS is taken back, no folder read, nothing asked): what it would do, one per line. "yes": given once macOS asks
// again; "open": given in System Settings since; "asked": macOS had not been asked, and the person says no to it.
if CommandLine.arguments.contains("--allow-again-dry") {
    _ = NSApplication.shared
    let bar = Bar(), how = CommandLine.arguments.last ?? ""
    var access = AllowAccess(), again = false
    access.takeBack = {
        again = true
        print("taken back \($0)\(readJSON("\(acquaintFolder)/allow.json")["taken"] as? Bool == true ? ", said in Settings" : "")")
    }
    access.folder = {
        print("folder \($0) touched")
        if how == "asked" { usleep(1_200_000) }
        return how == "open" || (how == "yes" && again)
    }
    // (as macOS 26.6 does it: a running program is told 'denied' behind the taking back too, and only the asking asks)
    Calendars.said = { how == "open" ? .fullAccess : .denied }
    Calendars.ask = { done in print("calendar asked"); done(how == "yes" && again) }
    for _ in 0..<3 {
        bar.allowAgain(access)
        RunLoop.main.run(until: Date().addingTimeInterval(how == "asked" ? 0.6 : 0.1))
    }
    let end = Date().addingTimeInterval(8)  // (the folder it makes is made: vx has ended, and the answer is kept)
    while !bar.allowing.isEmpty && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
    exit(0)
}

// `viventium-menubar ROOT --catch-up-dry BUILD [ask|allowed|refused]`: a new build's first look, twice, with stand-ins
// (macOS is never asked, no folder of his is read): what it asks for, one per line. The calendar as permissions.json and
// state/settings.json say, macOS not asked yet for this build.
if let at = flag("--catch-up-dry"), at + 1 < CommandLine.arguments.count {
    _ = NSApplication.shared
    let extra = CommandLine.arguments.dropFirst(at + 2)
    let bar = Bar()
    var access = CatchUpAccess()
    access.build = { CommandLine.arguments[at + 1] }
    access.microphone = { extra.first { ["ask", "allowed", "refused"].contains($0) } ?? "ask" }
    access.askForMicrophone = { done in print("microphone asked"); if !extra.contains("unanswered") { done(true) } }
    access.askForCamera = { done in if extra.contains("camera") { print("camera asked") }; done() }
    let order = extra.contains("order")  // (the real reads' shape: each folder on a queue of its own, done after the last)
    access.folders = { done in
        guard order else { print("folders read"); return done() }
        DispatchQueue.global().async {
            for name in contextFolders { print("folder \(name) read") }
            DispatchQueue.main.async { done() }
        }
    }
    var calendar = AcquaintAccess()
    var pending = true
    calendar.calendarPending = { pending }
    calendar.calendarGiven = { !pending }
    calendar.request = { done in print("calendar asked"); pending = false; done("granted") }
    calendar.export = { _ in }
    calendar.withdraw = {}
    bar.calendarGivenAtLaunch = readJSON("\(acquaintFolder)/permissions.json")["calendar"] as? String == "granted"
    if extra.contains("held") {  // (a voice mode tapped before this moment: what it does once the moment answers)
        bar.voiceHeld = "wing"
        bar.startHeld = { mode, yes in print(yes ? "voice \(mode)" : "microphone refused") }
    }
    for _ in 0..<(order ? 1 : 2) {  // (the five-second look's order: acquaintLook clears a grant macOS forgot, then catchUp)
        bar.acquaintLook(calendar)
        bar.catchUp(access, calendar: calendar) { if order { print("done: her page") } }
    }
    if order { RunLoop.main.run(until: Date().addingTimeInterval(0.5)) }
    exit(0)
}

// `viventium-menubar [ROOT] --calendar-note-dry DAY [LIFE]`: the calendar note for the events given on stdin, one JSON object a
// line ({"title", "start", "end", "all_day", "calendar"}, times in ISO 8601), as it is written for that day.
if let at = flag("--calendar-note-dry"), at + 1 < CommandLine.arguments.count {
    let iso = ISO8601DateFormatter()
    let day = DateFormatter()
    day.locale = Locale(identifier: "en_US_POSIX"); day.dateFormat = "yyyy-MM-dd"
    var items = [CalendarItem]()
    while let line = readLine() {
        guard let data = line.data(using: .utf8), let event = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let start = (event["start"] as? String).flatMap(iso.date), let end = (event["end"] as? String).flatMap(iso.date) else { continue }
        items.append(CalendarItem(title: event["title"] as? String ?? "", start: start, end: end,
                                  allDay: event["all_day"] as? Bool ?? false, calendar: event["calendar"] as? String ?? ""))
    }
    let text = calendarNote(items, from: day.date(from: CommandLine.arguments[at + 1]) ?? Date())
    // (with a Life folder after the day: written there by the app's own writer, its hash kept in state, as on)
    if at + 2 < CommandLine.arguments.count { exit(writeCalendarNote(CommandLine.arguments[at + 2], Data(text.utf8)) ? 0 : 1) }
    print(text, terminator: "")
    exit(0)
}

/// A view written to a PNG, at twice its size, in dark or light, on a plain tone (the glass and the panel's arrow are
/// drawn by macOS on screen and are not in a picture).
func picture(_ view: NSView, to file: String, dark: Bool) {
    let appearance = NSAppearance(named: dark ? .darkAqua : .aqua)!
    view.appearance = appearance
    view.layoutSubtreeIfNeeded()
    let size = view.fittingSize
    view.frame = NSRect(origin: .zero, size: size)
    view.layoutSubtreeIfNeeded()
    func sheet() -> NSBitmapImageRep {  // (twice the size by its own numbers: the view's own sheet has the screen's)
        let sheet = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size.width * 2), pixelsHigh: Int(size.height * 2), bitsPerSample: 8,
                                     samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        sheet.size = size
        return sheet
    }
    let (drawn, out) = (sheet(), sheet())
    view.cacheDisplay(in: view.bounds, to: drawn)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: out)
    appearance.performAsCurrentDrawingAppearance {
        graphite.setFill()
        NSBezierPath(roundedRect: NSRect(origin: .zero, size: size), xRadius: 22, yRadius: 22).fill()
    }
    drawn.draw(in: NSRect(origin: .zero, size: size), from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
    NSGraphicsContext.restoreGraphicsState()
    try? out.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: file))
}

/// The panel as it would open this second (./vx status and ./vx settings menu, read now); `starting`: as it is while
/// this app is starting her (a moment only the running app knows).
func panelNow(starting: Bool = false) -> (Now, Look) {
    let (status, _, allowed) = vx(["status"])
    var look = parse(vx(["settings", "menu"]).said).map(Look.init) ?? Look()
    look.mindFailure = mindFailure(status)
    look.recoveryReason = restoreReason(status)
    look.recoveryFailed = status.contains("restore blocked: yes")
    let now: Now = !allowed ? .blocked : !look.recoveryReason.isEmpty ? .recovery : isUp(status) ? .ready : starting || asking(status) ? .starting :
        awaitingAnswer(status) ? .connected : mute(status) ? .silent : .resting
    return (now, look)
}

/// Her tour in the panel (state/core/asks/control.json: {"id", "at", "tour", "control" or "controls"}): each ring she asks
/// for is held at least `tourHold` seconds, in the order asked, also after her file is cleared; one she still asks for when
/// its time is up stays while she does (until the person writes or speaks), at most `tourMost` seconds; then none, and the
/// panel closes if the tour opened it. A press ends it: on something in the panel, which then stays open as one they opened
/// themselves, or anywhere else, which closes it. Once over, the same tour lights and opens nothing again. A cue more than
/// 3 s old when first seen is not a new ring. (Once, in typed chat her
/// file was cleared at once, and Quiet rang 0.7 s, Settings 1.5 s.) A ring's time counts from when the panel shows it,
/// not from when it is asked: the panel takes about half a second to open (recorded: Quiet seen 2.5 s);
/// a ring the panel has not shown `tourShowWait` seconds after it was asked counts from then.
let tourHold: TimeInterval = 3
let tourShowWait: TimeInterval = 2
let tourMost: TimeInterval = 120  // (30 s was over before a person had read her lines and answered: 36 s)

struct TourCue: Equatable {
    let id: String
    let name: String
    let at: Double
    var tour = ""  // (which of her showings it belongs to)
}

func tourCue(_ data: Data) -> TourCue? {
    guard let cue = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let id = cue["id"] as? String,
          let at = cue["at"] as? Double,
          let name = (cue["controls"] as? [String])?.joined(separator: ",") ?? cue["control"] as? String else { return nil }
    return TourCue(id: id, name: name, at: at, tour: cue["tour"] as? String ?? "")
}

struct TourRings {
    private var showing: TourCue?
    private var since: Double = 0
    private var shownAt: Double?
    private var queue: [TourCue] = []
    private var seen: String?
    private var last = "", over = ""  // (the tour of the last ring, and the one that is over)

    /// One look (every 0.2 s): what her file asks now, nil when there is none. The control lit after it, nil for none.
    mutating func step(now: Double, cue: TourCue?) -> String? {
        if let cue, cue.id != seen {
            seen = cue.id
            if (0..<3).contains(now - cue.at) && (cue.tour.isEmpty || cue.tour != over) {
                last = cue.tour
                if showing == nil { showing = cue; since = now; shownAt = nil } else { queue.append(cue) }
            }
        }
        guard let lit = showing else { return nil }
        let start = shownAt ?? since + tourShowWait
        let held = now - start >= tourHold
        if held && (!queue.isEmpty || cue?.id != lit.id || now - start >= tourMost) {
            showing = queue.isEmpty ? nil : queue.removeFirst()
            since = now
            shownAt = nil
        }
        return showing?.name
    }

    /// The panel shows the ring lit now (drawn in an open panel, or the panel opened for it has appeared): its time
    /// starts here, once.
    mutating func shown(now: Double) {
        if showing != nil && shownAt == nil { shownAt = now }
    }

    mutating func reset() {
        over = last
        showing = nil
        shownAt = nil
        queue = []
    }
}

// `viventium-menubar ROOT --mark FILE.png`: her mark as the menu bar draws it, written large, to look at (a check).
if let at = flag("--mark"), CommandLine.arguments.count > at + 1 {
    let side = 180
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8, samplesPerPixel: 4,
                                  hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    NSColor.white.setFill()
    NSRect(x: 0, y: 0, width: side, height: side).fill()
    mark(dim: false).draw(in: NSRect(x: 0, y: 0, width: side, height: side))
    try? bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: CommandLine.arguments[at + 1]))
    exit(0)
}

// `viventium-menubar ROOT --dot`: the dot her mark shows this second: orange, white, dark, or none (chat only).
if flag("--dot") != nil {
    let mode = isUp(vx(["status"]).said) ? liveVoice() : nil
    print(["ears": "orange", "wing": "white", "listen": "dark"][mode ?? ""] ?? "none")
    exit(0)
}

// `viventium-menubar ROOT --mark-dot MODE FILE.png [light]`: her mark as the menu bar shows it with a voice mode's dot
// (ears, wing, listen; none for chat only), on a dark menu bar or a light one, drawn eight times larger (a check).
if let at = flag("--mark-dot"), CommandLine.arguments.count > at + 2 {
    _ = NSApplication.shared
    let mode = CommandLine.arguments[at + 1], file = CommandLine.arguments[at + 2]
    let dark = !CommandLine.arguments.contains("light"), scale: CGFloat = 8, box = NSSize(width: 28, height: 24)
    let out = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(box.width * scale), pixelsHigh: Int(box.height * scale), bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    out.size = box
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: out)
    (dark ? NSColor(white: 0.13, alpha: 1) : NSColor(white: 0.92, alpha: 1)).setFill()
    NSRect(origin: .zero, size: box).fill()
    let color = voiceDots[mode], dev = instance == "dev", wide: CGFloat = dev ? 22 : 18
    let tinted = NSImage(size: NSSize(width: wide, height: 18), flipped: false) { rect in
        mark(dim: false, dot: color != nil).draw(in: rect)
        (dark ? NSColor.white : NSColor.black).setFill()
        rect.fill(using: .sourceAtop)
        return true
    }
    let origin = NSPoint(x: (box.width - wide) / 2, y: (box.height - 18) / 2)
    tinted.draw(in: NSRect(origin: origin, size: NSSize(width: wide, height: 18)))
    if let color {
        let spot = markDotSpot(dev: dev)
        drawVoiceDot(color, center: NSPoint(x: origin.x + spot.x, y: origin.y + 18 - spot.y), side: spot.side, darkGround: dark)
    }
    NSGraphicsContext.restoreGraphicsState()
    try? out.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: file))
    exit(0)
}

// `viventium-menubar ROOT --menu`: the panel exactly as it would open right now, one line per control (a check that
// needs no screen): its name, then "on" (lit) or "dim" with what it needs and what a click does; a line it writes is
// quoted; nothing it does not show is printed.
if flag("--menu") != nil {
    _ = NSApplication.shared
    let (now, look) = panelNow()
    let line = stateLine(now, look)
    if !line.isEmpty { print("\"\(line)\"") }
    if now == .blocked {
        print(allowWords())
    } else {
        let (her, places, small) = controls(now, look, bot: FileManager.default.fileExists(atPath: "\(logs)/telegram-bot.json"))
        for c in her + (look.read ? places : []) + small {
            print([c.name.components(separatedBy: " · ").first!, c.on ? "on" : "", c.dim ? "dim: \(c.say)" : ""].filter { !$0.isEmpty }.joined(separator: " "))
        }
    }
    exit(0)
}

/// Every label of a drawn surface whose words need more height than its frame gives them at its width: a line cut short.
func cutLabels(_ view: NSView) -> [String] {
    var cut = [String]()
    func walk(_ parent: NSView) {
        for child in parent.subviews {
            if let field = child as? NSTextField, !field.isHidden, !field.stringValue.isEmpty, let cell = field.cell {
                let needs = cell.cellSize(forBounds: NSRect(x: 0, y: 0, width: field.frame.width, height: 10_000)).height
                if needs > field.frame.height + 0.5 {
                    cut.append("\(field.stringValue) (needs \(Int(ceil(needs))) pt, has \(Int(field.frame.height)))")
                }
            }
            walk(child)
        }
    }
    walk(view)
    return cut
}

/// The words a drawn surface shows, label by label and button by button, in order.
func labelWords(_ view: NSView) -> [String] {
    var said = [String]()
    func walk(_ parent: NSView) {
        for child in parent.subviews {
            if let field = child as? NSTextField, !field.isHidden, !field.stringValue.isEmpty { said.append(field.stringValue) }
            if let button = child as? NSButton, !button.isHidden, !button.title.isEmpty {
                said.append(button.title)
                continue  // (macOS draws the title in a field of its own inside: once on the screen, once here)
            }
            walk(child)
        }
    }
    walk(view)
    return said
}

// `viventium-menubar ROOT --tour-dry [OPEN]`: the rings her tour shows for the cues on its input, one per line ("SECONDS ID
// CONTROL [TOUR]", "SECONDS -" when her file is cleared, "SECONDS press" when the person presses), looked at every 0.2 s
// until 12 s after the last: each change of ring as
// "SECONDS CONTROL" ("SECONDS -" for none; a check that needs no screen, from the same TourRings the panel follows).
// OPEN: the seconds a closed panel takes to appear once a ring opens it (none: at once); an open panel shows a ring at
// the look that lights it.
if let at = flag("--tour-dry") {
    let opens = CommandLine.arguments.count > at + 1 ? Double(CommandLine.arguments[at + 1]) ?? 0 : 0
    var cues = [(Double, TourCue?)](), presses = [Double]()
    for line in (String(data: FileHandle.standardInput.readDataToEndOfFile(), encoding: .utf8) ?? "").split(separator: "\n") {
        let words = line.split(separator: " ").map(String.init)
        guard let at = words.first.flatMap(Double.init) else { continue }
        if words.count > 1 && words[1] == "press" { presses.append(at); continue }
        cues.append((at, words.count > 2 ? TourCue(id: words[1], name: words[2], at: at, tour: words.count > 3 ? words[3] : "") : nil))
    }
    var rings = TourRings(), file: TourCue? = nil, lit: String? = nil, appears: Double? = nil, onScreen = false
    for tick in 0...(60 + Int((cues.last?.0 ?? 0) * 5)) {
        let now = Double(tick) * 0.2
        if presses.contains(where: { $0 <= now + 0.0001 && $0 > now - 0.2 + 0.0001 }) { rings.reset() }
        for (at, cue) in cues where at <= now + 0.0001 && at > now - 0.2 + 0.0001 { file = cue }
        let next = rings.step(now: now, cue: file)
        if next == nil { onScreen = false; appears = nil } else if !onScreen && appears == nil { appears = now + opens }
        if let due = appears, now >= due - 0.0001 { onScreen = true; appears = nil }
        if onScreen { rings.shown(now: now) }
        if next != lit { print(String(format: "%.1f %@", now, next ?? "-")); lit = next }
    }
    exit(0)
}

// `viventium-menubar ROOT --render WHAT FILE.png [light] [fit]`: one surface drawn to a picture, without a click or a screen:
// "panel" (as it would open now; "panel:starting" while it starts her), "intro" (the first time, with its title),
// "asked:PLACE" (a dimmed place clicked: its sign-ins),
// or a moment of the window: "setup", "setup:DETAIL" ("setup:none": this Mac looked at, nothing found, no mind here;
// "setup:none-local": the same with a mind on this Mac; "setup:step": one account on, until Done; "setup:step-all": every
// row, all on; "setup:step-key": a key being typed; "setup:step-done": Done pressed, she gets ready;
// "setup:step-jobs": ChatGPT on, its Workers' own sign-in to make, "setup:step-jobs-open": that one open in the browser ("-own": by itself);
// "setup:step-waits": Done pressed with Grok's sign-in still open), "starting", "ready", "disk:GB", "small-signin:GB", "chip", "signin",
// "failed:WORDS", "privacy", "terminal", "mind:WORDS" (another mind), "mind-again:WORDS" (Try again). The window's sign-ins
// are the stand-in's (./vx subscriptions).
if let at = flag("--render"), CommandLine.arguments.count > at + 2 {
    _ = NSApplication.shared
    let what = CommandLine.arguments[at + 1], file = CommandLine.arguments[at + 2]
    let dark = !CommandLine.arguments.contains("light")
    let parts = what.split(separator: ":", maxSplits: 1).map(String.init)
    let rest = parts.count > 1 ? parts[1] : ""
    switch parts[0] {
    case "panel", "asked", "tour", "hover", "note":  // (note:WORDS: the panel's line saying why a tap did not happen)
        let (now, look) = panelNow(starting: rest == "starting")
        let view = Panel(frame: .zero)
        let asked = parts[0] == "asked" ? look.places.first { $0.id == rest } : nil
        view.show(now, look, note: parts[0] == "note" ? rest : "", signIns: asked.map { place in subscriptions().filter { place.plans.contains($0.id) } } ?? [],
                  bot: FileManager.default.fileExists(atPath: "\(logs)/telegram-bot.json"),
                  highlight: parts[0] == "tour" ? rest : nil)
        if parts[0] == "hover" {
            func hover(_ parent: NSView) {
                for child in parent.subviews {
                    if let disc = child as? Disc, disc.accessibilityLabel() == rest { disc.hovering = true }
                    hover(child)
                }
            }
            hover(view)
        }
        picture(view, to: file, dark: dark)
    default:
        let moments: [String: Moment] = [
            "opening": .opening, "setup": .accounts, "starting": .starting,
            "disk": .disk(need: Int(rest) ?? 0), "chip": .chip, "small-signin": .accounts, "signin": .accounts,
            "manual-update": .manualUpdate, "moving": .moving(said: rest), "failed": .failed(said: rest), "privacy": .privacy, "tools": .installing(.tools, retry: rest == "retry"),
            "restore": .recovery(said: rest),
            "restore-settings": .recoverySettings(said: rest, copies: [RestoreCopy(name: "synthetic", made: "2026-01-01 12:00:00")]),
            "restore-doctor": .recoveryDoctor(said: rest),
            "offline": .offline(left: rest == "long" ? 0 : 6),
            "download": .downloadRetry(part: rest, next: Date().addingTimeInterval(30)),
            "wait": .downloadWait(next: Date().addingTimeInterval(180)),
            "page": .pageBuild,
            "mind": .mind(said: "This Mac could not run its model.", again: false),
            "mind-again": .mind(said: "This Mac’s model is not answering.", again: true)]
        guard let moment = moments[parts[0]] else { print("unknown: \(what)"); exit(2) }
        let view = Face(frame: .zero)
        var accounts = setupAccounts(vx(["setup-catalog"]).said.data(using: .utf8)) ?? []
        if rest == "connected", let idx = accounts.indices.last { accounts[idx].signedIn = true }
        if rest == "connecting", let idx = accounts.indices.last { accounts[idx].installed = true }
        let step = rest.hasPrefix("step"), jobs = rest.hasPrefix("step-jobs")
        for i in accounts.indices where step {  // (as the look says them: Claude is on)
            accounts[i].installed = true
            accounts[i].carriesMind = accounts[i].connect != "codex"
            accounts[i].signedIn = jobs ? accounts[i].connect == "chatgpt_mind" : accounts[i].connect == "claude" || rest == "step-all"
            if jobs && accounts[i].connect == "chatgpt_mind" { accounts[i].use = AccountLine(id: accounts[i].id, line: "mind") }
            if accounts[i].background { accounts[i].use = AccountLine(id: accounts[i].id, line: "plan") }
        }
        let waits = rest == "step-waits"
        if waits, let grok = accounts.firstIndex(where: { $0.connect == "grok_mind" }) { accounts[grok].signingIn = true }
        if rest == "step-jobs-own" { view.ownPage = "codex" }
        view.show(moment, accounts: accounts, local: parts[0] != "small-signin" && rest != "small" && rest != "none" && !["step", "step-done"].contains(rest) && !waits,
                  pending: rest == "connecting" || waits ? ["xai"] : ["step-jobs-open", "step-jobs-own"].contains(rest) ? ["codex"] : [], errors: rest == "failure" ? ["xai": "Sign-in expired."] : [:],
                  key: rest == "key" ? accounts.last?.key : rest == "step-key" ? accounts.first { !$0.key.isEmpty && $0.connect != "claude" }?.key : nil,
                  waiting: [.opening, .starting, .accounts].contains(moment), checked: rest == "none" || rest == "none-local" || step,
                  more: rest == "step-all" || rest == "step-key", step: !step ? .none : rest == "step-done" || waits ? .done : .open,
                  waitsFor: waits ? "Grok" : nil)
        view.advance(rest == "connecting" ? 0.55 : 0.22)
        picture(view, to: file, dark: true)
        if CommandLine.arguments.contains("fit") {  // (each label whose words need more room than it has: "cut: WORDS")
            cutLabels(view).forEach { print("cut: \($0)") }
            print("labels: \(labelWords(view).joined(separator: " | "))")
        }
    }
    exit(0)
}

// `viventium-menubar ROOT --act WHAT`: one click on the panel as it would open now, done without a screen (a check): the
// change it makes goes through ./vx as a click's does, and what it would open is printed ("open URL", "start").
if let at = flag("--act"), CommandLine.arguments.count > at + 1 {
    // (voice-run and voice-cut run her voice for real, with this Mac's microphone and the folder's ./vx: a check's own,
    // never his app's. Only an unpackaged build run with the check's VX_VOICE_RUN_CHECK=1 runs them; anything else is
    // refused here, before any look, saved mode or keep mark. A packaged app never gets here, its --act refused at the
    // top; they are named again as the acts that open a real microphone.)
    if ["voice-run:", "voice-cut:"].contains(where: { CommandLine.arguments[at + 1].hasPrefix($0) })
        && (packaged || ProcessInfo.processInfo.environment["VX_VOICE_RUN_CHECK"] != "1") {
        print("voice-run refused: only a check runs it (an unpackaged build, VX_VOICE_RUN_CHECK=1)")
        exit(2)
    }
    _ = NSApplication.shared
    let (now, look) = panelNow()
    let clicked = Bar()
    clicked.look = look
    clicked.up = now == .ready
    clicked.connected = now == .connected
    clicked.silent = now == .silent
    clicked.pending = now == .starting  // (as it opens now: only a start at work not yet heard her mind)
    clicked.blocked = now == .blocked
    let said = ProcessInfo.processInfo.environment
    if said["VX_VOICE_HERE"] == "1" { clicked.voice = Process() }  // (her voice here on: a stand-in, never run)
    clicked.voiceTries = Int(said["VX_VOICE_TRIES"] ?? "") ?? 0
    if let build = said["VX_BUILD"] { clicked.thisBuild = { build } }  // (this build's version: its one moment due or not)
    if let lived = Double(said["VX_VOICE_LIVE_FOR"] ?? "") { clicked.voiceLiveAt = Date().addingTimeInterval(-lived) }
    clicked.voiceTapped = said["VX_VOICE_TAPPED"] == "1"
    clicked.voiceTapOver = Set((said["VX_VOICE_TAP_OVER"] ?? "").split(separator: ",").map(String.init))
    if said["VX_VOICE_RUNNING"] == "1" { clicked.voice = Process() }  // (a run on: a stand-in, never run)
    if said["VX_FIRST_WINDOW"] == "1" { clicked.firstWindow = true }  // (that window setup's, his first: a stand-in)
    if said["VX_WINDOW_SHOWN"] == "1" {  // (her window on screen, as setup's is: a stand-in, off screen and clear)
        let shown = NSWindow(contentRect: NSRect(x: -30000, y: -30000, width: 1, height: 1), styleMask: .borderless,
                             backing: .buffered, defer: false)
        shown.alphaValue = 0
        shown.orderFront(nil)
        clicked.window = shown
    }
    if let build = said["VX_MOMENT"] {  // (this build's one moment run with stand-ins: macOS never asked, no folder
        // read; VX_MICROPHONE what macOS would say, VX_MICROPHONE_ANSWER its answer, "held": none yet)
        clicked.thisBuild = { build }
        clicked.buildMoment.build = { build }
        clicked.buildMoment.microphone = { said["VX_MICROPHONE"] ?? "allowed" }
        clicked.buildMoment.askForMicrophone = { done in
            print("microphone asked")
            if said["VX_MICROPHONE_ANSWER"] != "held" { done(said["VX_MICROPHONE_ANSWER"] == "yes") }
        }
        clicked.buildMoment.askForCamera = { done in if said["VX_CAMERA"] == "ask" { print("camera asked") }; done() }
        clicked.buildMoment.folders = { done in done() }
        clicked.buildMomentCalendar.calendarPending = { false }
        clicked.buildMomentForCheck = true
        clicked.talksHere = said["VX_VOICE"] != "no"
    }
    switch CommandLine.arguments[at + 1] {
    case "report-menus":  // ("Save a Report" pressed in the Help menu of the mark's app, then in the conversation window's)
        for made in [{ clicked.applicationMenu() }, { MainActor.assumeIsolated { MacWorkspace.shared.menus() } }] as [() -> Void] {
            made()
            for help in NSApp.mainMenu?.items.compactMap(\.submenu) ?? [] where help.title == "Help" {
                for (index, item) in help.items.enumerated() where item.title == "Save a Report" { help.performActionForItem(at: index) }
            }
        }
    case "report-noted":  // (looks for an update that ended each way, this Mac's heat told by macOS, and a log at its limit)
        for (code, brought) in [(nil, true), (nil, false), (1001, false), (2001, false)] as [(Int?, Bool)] {
            lookedForUpdate(code.map { NSError(domain: "SUSparkleErrorDomain", code: $0) }, brought: brought)
        }
        Opening.heats()
        NotificationCenter.default.post(name: ProcessInfo.thermalStateDidChangeNotification, object: nil)
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        note("a")
        note("b")
    case "report-opened":  // (a person opened it and its first window stands: both are stand-ins, nothing is on a screen)
        Opening.begins(who: "person")
        Opening.stands = { $0.title == "stands" }
        let window = NSWindow(contentRect: .zero, styleMask: .titled, backing: .buffered, defer: true)
        for title in ["does not", "stands", "stands"] {
            window.title = title
            NotificationCenter.default.post(name: NSWindow.didChangeOcclusionStateNotification, object: window)
        }
        RunLoop.main.run(until: Date().addingTimeInterval(3.5))
        print([Bundle.main.bundlePath, "/Applications/V.app", "/Volumes/V/V.app", "/private/var/folders/x/AppTranslocation/y/d/V.app"].map(Opening.from).joined(separator: " "))
    case "back": clicked.resumeVoice()  // (the two-second look: her voice here back by itself, or not)
    case let answered where answered.hasPrefix("held-answered:"):  // (this build's moment answered a held tap)
        clicked.voiceHeld = "talk"
        clicked.voiceTapped = true  // (his tap, held: noted as VX_VOICE_TAP_OVER says)
        clicked.voiceTapOver = Set((said["VX_VOICE_TAP_OVER"] ?? "").split(separator: ",").map(String.init))
        clicked.heldVoiceAnswered(answered.hasSuffix(":yes"))
        print(FileManager.default.fileExists(atPath: clicked.voiceKept) ? "kept" : "off")
        if clicked.voiceBack { print("as a come-back") }
    case let end where end.hasPrefix("app-end:"):  // (this app ending: his Quit, or a session's end)
        clicked.voiceAtEnd()
        print(FileManager.default.fileExists(atPath: clicked.voiceKept) ? "kept" : "off")
    case let took where took.hasPrefix("took:"):  // (the program took his page's call there: its line)
        clicked.heardVoice(["state": "took", "room": String(took.dropFirst(5))])
        print("over: " + clicked.voiceTapOver.sorted().joined(separator: ","))
    case "hears":  // (the program's lines from the press to its end: the dot's mode after each)
        let run = Process()  // (a stand-in, never run)
        clicked.voice = run
        clicked.up = true
        var modes: [String] = []
        for state in ["joining", "hearing", "preparing", "hearing", "live", "hearing"] {
            clicked.heardVoice(["state": state])
            modes.append(clicked.voiceNow() ?? "none")
        }
        clicked.voiceEnded(run, code: 0)
        print("dot: " + (modes + [clicked.voiceNow() ?? "none"]).joined(separator: " "))
    case "mark":  // (her mark now, VX_MARK a start of this app's at work or Quit pressed; and the dot on it)
        if said["VX_MARK"] == "starting" { clicked.starting = Date() }
        if said["VX_MARK"] == "leaving" { clicked.turningOff = true }
        print((clicked.pale ? "pale" : "bright") + ", dot " + (clicked.voiceNow() ?? "none"))
    case "ahead":  // (what the panel shows, asked before it is opened, VX_UP_FOR seconds after she is up)
        clicked.look = Look()
        if let since = Double(said["VX_UP_FOR"] ?? "") { clicked.upSince = Date().addingTimeInterval(-since) }
        for _ in 0..<2 { clicked.askAhead() }
        print(clicked.look.read ? "read" : "not asked")
    case "tap-look":  // (the two-second look at his page's calls his tap goes over)
        print(clicked.tapStillHis() ? "his tap, over: " + clicked.voiceTapOver.sorted().joined(separator: ",") : "a come-back")
    case "back-as", "live-back-as":  // (the two-second look: back as his tap, or as a restart's come-back)
        if CommandLine.arguments[at + 1] == "live-back-as" { clicked.heardVoice(["state": "live"]) }
        clicked.resumeVoice()
        print(clicked.voiceBack ? "as a come-back" : "as his tap, over: " + (clicked.voiceOverEnv() ?? ""))
    case "held-back":  // (the two-second look while a tap is held for this build's moment: never its start)
        clicked.voiceHeld = "talk"
        clicked.resumeVoice()
        print(clicked.voice == nil ? "waits" : "started")
    case "phone-line":  // (the two-second look with the phone line shown: still true, or gone)
        clicked.told = onPhoneLine
        clicked.phoneLineStillTrue()
        print(clicked.told.isEmpty ? "line gone" : "told \(clicked.told)")
    case let ended where ended.hasPrefix("ended:"):  // (her voice here ended by itself with that exit status)
        clicked.voiceBack = said["VX_VOICE_BACK"] == "1"
        clicked.voiceWhy = said["VX_VOICE_WHY"] ?? ""
        let run = Process()  // (a stand-in, never run: its end as the app hears it)
        clicked.voice = run
        clicked.voiceEnded(run, code: Int32(ended.dropFirst(6)) ?? 1)
        print(FileManager.default.fileExists(atPath: clicked.voiceKept)
              ? "kept, back in \(Int(clicked.voiceTryAt.timeIntervalSinceNow.rounded())) s" : "off")
        if !clicked.told.isEmpty { print("told \(clicked.told)") }
    case let tap where tap.hasPrefix("voice-run:"):  // (his tap on a voice mode, her voice here run for real: this
        // app's start, the project's ./vx voice and what that runs, heard to its end; a check's project has its own
        // ./vx)
        clicked.spawnForCheck = true
        let ran = "\(logs)/mac-voice.log"  // (made as a run starts)
        try? FileManager.default.removeItem(atPath: ran)
        if said["VX_READY"] != nil {  // (the panel opened first, as he opens it: her voice's program loaded and waiting)
            clicked.changesForCheck = true
            clicked.readyVoice()
            RunLoop.main.run(until: Date().addingTimeInterval(said["VX_READY"] == "early" ? 0 : 1.5))
            print(clicked.voiceReady?.run.isRunning == true ? "loaded" : "not loaded")
            if said["VX_READY"] == "closed", let left = clicked.voiceReady?.run {  // (the panel closed, no voice chosen)
                clicked.dropReady()
                left.waitUntilExit()
                print("let go")
                break
            }
        }
        clicked.act(String(tap.dropFirst(10)))
        let until = Date().addingTimeInterval(40)
        var then = said["VX_THEN"]
        while Date() < until && (clicked.voice != nil || clicked.voiceLoaded?.saving == true
                                 || !FileManager.default.fileExists(atPath: ran)) {
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
            if then != nil, clicked.voiceLoaded?.missed == true, clicked.voiceLoaded?.saving == true {  // (it left untapped)
                if then == "chat" { clicked.act(String(tap.dropFirst(10))) }  // (the lit button again: chat only)
                if then == "look" { clicked.resumeVoice() }  // (the 2-second look, in the middle of the save)
                then = nil
            }
        }
        if !(said["VX_THEN"] ?? "").isEmpty {  // (every save answered, and what that answer starts heard to its end)
            var answered = false
            clicked.changes.async { DispatchQueue.main.async { answered = true } }
            let enough = Date().addingTimeInterval(1)
            while Date() < until && (!answered || Date() < enough || clicked.voice != nil) {
                RunLoop.main.run(until: Date().addingTimeInterval(0.05))
            }
        }
        if said["VX_READY"] != nil { print(clicked.voiceTapped ? "tapped" : "not tapped") }
        if let left = clicked.voice {
            left.terminate()
            print("did not end")
        }
        print(FileManager.default.fileExists(atPath: clicked.voiceKept) ? "kept" : "off")
        if !clicked.told.isEmpty { print("told \(clicked.told)") }
    case let tap where tap.hasPrefix("voice-cut:"):  // (his tap run for real, as voice-run; VX_THEN "chat": once in
        // its room, chat only chosen, this app's own end, "handover": this copy goes for the keeper's; heard to its
        // end, 20 s at most; then the next look)
        clicked.spawnForCheck = true
        let ran = "\(logs)/mac-voice.log"  // (made as a run starts)
        try? FileManager.default.removeItem(atPath: ran)
        clicked.act(String(tap.dropFirst(10)))
        let until = Date().addingTimeInterval(20)
        var chose = false
        while Date() < until && (clicked.voice != nil || !FileManager.default.fileExists(atPath: ran)) {
            if !chose && said["VX_THEN"] == "chat" && clicked.voiceRoom != nil {
                chose = true
                clicked.stopVoice()
                clicked.keepVoice(false)  // (chat only: his choice, it stays off)
            }
            if !chose && said["VX_THEN"] == "handover" && clicked.voiceRoom != nil {
                chose = true
                clicked.handOverNow()  // (the keeper's copy runs now: this copy goes, as handOver does once nothing
            }                          // of its own is open)
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        }
        if let left = clicked.voice { cutVoice(left, why: "a check's end"); print("did not end") }
        print(FileManager.default.fileExists(atPath: clicked.voiceKept) ? "kept" : "off")
        clicked.voiceTryAt = .distantPast
        clicked.resumeVoice()  // (the next look)
        print(clicked.voice == nil ? "nothing starts" : "started again")
        if let again = clicked.voice { cutVoice(again, why: "a check's end") }
        if !clicked.told.isEmpty { print("told \(clicked.told)") }
    case "setup-pass":  // (a first setup from its first real screen, her mind answering meanwhile: every macOS question
        // in order, each said with whether setup's window is still up behind it, then her page; stand-ins only:
        // VX_WINDOW_SHOWN, VX_MOMENT, VX_CALENDAR; no folder is read)
        guard clicked.trackFirstWindow() else { break }
        let up = { clicked.window?.isVisible == true ? "window up" : "no window" }
        clicked.listFolder = { name in DispatchQueue.main.sync { print("ask: folder \(name), \(up())") }; return true }
        let microphone = clicked.buildMoment.askForMicrophone
        clicked.buildMoment.askForMicrophone = { done in print("ask: microphone, \(up())"); microphone(done) }
        clicked.attendingOpen = true
        clicked.accountsDone = true  // (pressed at once: the questions still come first)
        clicked.screenShown(.accounts, checking: false)
        if clicked.up || clicked.connected { clicked.openAsked() }
        let until = Date().addingTimeInterval(4)
        while Date() < until { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
    case "first-open":  // (Done on the accounts step was pressed before, or VX_DONE=1: only then, she being ready)
        guard clicked.trackFirstWindow() else { break }
        clicked.accountsDone = said["VX_DONE"] != "1"
        if said["VX_STARTING"] == "1" { clicked.starter = Process() }
        if clicked.up || clicked.connected {
            clicked.quietForCheck = clicked.firstWindow && !clicked.didAnswer
            clicked.openAsked()
        }
        if clicked.up && said["VX_OPEN_AGAIN"] == "1" { clicked.openConversation() }  // (opened again meanwhile)
        if said["VX_DONE"] == "1" { print("step \(clicked.accountsStep), then Done"); clicked.act("done") }
    case "started":  // (her start ended, exit VX_START_CODE or 0; VX_VOICE_AFTER_START=1: a voice mode chosen while she
        // rested)
        clicked.voiceAfterStart = said["VX_VOICE_AFTER_START"] == "1"
        clicked.accountsDone = true  // (in a first setup)
        clicked.started(Int32(said["VX_START_CODE"] ?? "0") ?? 0, said: vx(["status"]).said, why: "", last: "")
    case "started-again":  // (that start stopped for VX_STOP_WHY, begun again by itself or at Try again (VX_AGAIN=1),
        // and that one ended with her up; the window never shown)
        clicked.quietForCheck = true
        clicked.voiceAfterStart = said["VX_VOICE_AFTER_START"] == "1"
        clicked.started(1, said: vx(["status"]).said, why: said["VX_STOP_WHY"] ?? "offline", last: "")
        if said["VX_AGAIN"] == "1" { clicked.act("again") } else { clicked.watching?.fire() }
        clicked.started(0, said: vx(["status"]).said, why: "", last: "")
    case "mark-off":  // (her mark switched off in Settings (logs/menubar.off): the panel's look, then the two-second
        // one; never a mark put in this Mac's menu bar by a check)
        guard here("menubar.off") else { break }
        clicked.place()
        clicked.resumeVoice()
    case "two-changes":  // (Talk, then Listen, in quick succession, or VX_CHANGES: the two changes saved as the
        // app saves them)
        clicked.changesForCheck = true
        var answered = 0
        let wanted = (said["VX_CHANGES"].flatMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) }
                      as? [[String: Any]]) ?? [["mode": "talk"], ["mode": "listen"]]
        for want in wanted { clicked.change(want) { _ in answered += 1 } }
        let until = Date().addingTimeInterval(10)
        while answered < 2 && Date() < until { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
        print("answered \(answered)")
    case "held-list":  // (Listen tapped while Quiet is held for this build's moment, VX_VOICE_TAP_OVER Quiet's list: the
        // tap's list of his page's calls before its save answers, then after)
        clicked.changesForCheck = true
        clicked.voiceHeld = "wing"
        clicked.hearHim("listen")
        print("list at the tap: \(clicked.voiceTapOver.sorted().joined(separator: ","))")
        RunLoop.main.run(until: Date().addingTimeInterval(1.5))
        print("list once saved: \(clicked.voiceTapOver.sorted().joined(separator: ","))")
    case "taps-while-asked":  // (Talk, then Quiet, tapped while macOS still asks about the microphone)
        clicked.act("ears")
        clicked.act("wing")
    case "look": clicked.read()  // (what the panel does when it reads again: a place asked for, switched to once it can run)
    case "tick":  // (the five-second look with the panel open: what it then writes)
        clicked.shownForCheck = true
        clicked.tick()
        print("\"\(stateLine(now, clicked.look))\"")
    case "first-open-again":  // (setup's window closing, and the app opened again at once: macOS may still be asking)
        clicked.trackFirstWindow()
        clicked.accountsDone = true
        if clicked.up { clicked.openConversation(); clicked.openConversation() }
    case "signin-during-start":  // (an account arriving while a start runs, that start then stopping for want of one,
        // twice; the window never shown)
        clicked.quietForCheck = true
        clicked.trackFirstWindow()
        clicked.starter = Process()  // (a stand-in, never run: a start at work)
        clicked.connectionChanged()
        clicked.starter = nil
        let why = ProcessInfo.processInfo.environment["VX_STOP_WHY"] ?? "signin"
        clicked.stopped(why, last: "")
        clicked.stopped(why, last: "")
    default: clicked.act(CommandLine.arguments[at + 1])
    }
    exit(0)
}

// `viventium-menubar ROOT --stop-dry WHY [WORDS]`: the window a start that stopped for WHY (as logs/blocked says it) shows:
// its title, its line, and its one way forward, one per line (a check that needs no screen). VX_PASSES: seconds that pass
// first, with what the window does by itself in them.
if let at = flag("--stop-dry"), CommandLine.arguments.count > at + 1 {
    _ = NSApplication.shared
    let stopped = Bar()
    stopped.quietForCheck = true
    if ProcessInfo.processInfo.environment["VX_FIRST_WINDOW"] == "1" {
        stopped.firstWindow = true
        stopped.moment = .accounts
    }
    let previousMoment = stopped.moment
    if let progress = ProcessInfo.processInfo.environment["VX_STEP"] { stopped.heard(progress) }
    for _ in 0..<(Int(ProcessInfo.processInfo.environment["VX_TRIES"] ?? "1") ?? 1) {
        stopped.stopped(CommandLine.arguments[at + 1], last: CommandLine.arguments.count > at + 2 ? CommandLine.arguments[at + 2] : "")
    }
    if let next = ProcessInfo.processInfo.environment["VX_NEXT_STOP"] { stopped.stopped(next, last: "") }
    if let tool = stopped.installer,
       ["closed", "failed"].contains(ProcessInfo.processInfo.environment["VX_INSTALLER_RESULT"] ?? "") {
        stopped.installerEnded(tool)
    }
    if let passes = ProcessInfo.processInfo.environment["VX_PASSES"].flatMap(Double.init) { RunLoop.main.run(until: Date().addingTimeInterval(passes)) }
    let (title, detail) = words(stopped.moment)
    if ProcessInfo.processInfo.environment["VX_RETRY_CLOCK"] == "1", let timer = stopped.watching {
        let deadline: Date?
        switch stopped.moment {
        case .downloadWait(let date), .downloadRetry(_, let date): deadline = date
        default: deadline = nil
        }
        let same = deadline.map { abs(timer.fireDate.timeIntervalSince($0)) < 0.5 }
            ?? (stopped.moment == previousMoment && stopped.downloadTries == 1)
        print(same ? Int(timer.fireDate.timeIntervalSinceNow.rounded()) : -1)
    }
    print(title)
    print(detail ?? "")
    switch stopped.moment {
    case .downloadRetry, .offline(left: 0):
        print("button: Try again")
        print(stopped.watching?.isValid == true ? "tries again by itself" : "")
    case .failed: print("button: Try again")
    case .mind(_, let again): print(again ? "button: Try again" : "button: Choose another AI")
    case .recovery: print("button: Choose backup\nbutton: Try again\nbutton: Doctor")
    case .opening, .offline, .downloadWait: print(stopped.watching?.isValid == true ? "tries again by itself" : "")
    case .disk: print(stopped.watching?.isValid == true ? "goes on by itself" : "")
    case .accounts: print("account rows")
    case .installing(_, true): print("button: Try again")
    case .installing(_, false), .pageBuild: break  // (no button: a corrected copy is the way, never a retry)
    default: print("")
    }
    exit(0)
}

// `viventium-menubar ROOT --setup-rows-dry CHECKED MORE [LOCAL]`: every word of the setup window's accounts moment for the
// accounts (JSON) on its input: its title and line, one row per line ("Claude · Max · switch on", a row's notice on the
// line after it), "More choices" when it shows,
// and its ask for a mind when it shows (CHECKED, MORE: 1 or 0; CHECKED L: the first look still under way, its first
// 10 s; with no mind on this Mac; a check that needs no screen, from the same rules the window draws with).
if let at = flag("--setup-rows-dry"), CommandLine.arguments.count > at + 2 {
    let given = setupAccounts(FileHandle.standardInput.readDataToEndOfFile()) ?? []
    let looking = CommandLine.arguments[at + 1] == "L", checked = CommandLine.arguments[at + 1] == "1"
    let local = CommandLine.arguments.count > at + 3 && CommandLine.arguments[at + 3] == "1"
    let more = CommandLine.arguments[at + 2] == "1", drawn = setupDrawn(given)
    let searching = looking || setupRows(given, checked: checked, more: more, busy: [], elapsed: false).discovering
    let shown = setupRows(drawn, checked: checked, more: more, busy: [])
    let heading = setupHeading(drawn, looking: searching, local: local, checked: checked)
    print(heading.0)
    print(heading.1)
    if searching { exit(0) }
    for account in shown.rows {
        let control = account.signingIn == true ? account.connectionProgress
            : account.planNotice ?? setupSwitch(account).map { $0 ? "switch on" : "switch off" } ?? (account.stuck
                ? (account.keySaved == true ? "API key · " : "") + anotherAccountWords : account.signedIn == true ? "Subscription"
            : account.needsLogin == true ? "Reconnect" : account.keySaved == true ? "API key · Connect plan" : "Connect")
        let plain = setupPlain(account, shown.plain || (shown.plus && account.staysInView))
        var said = [account.product, (plain ? nil : setupDetail(account)) ?? "-", control]
        if !plain && !account.key.isEmpty && ["Connect", anotherAccountWords].contains(control) { said.append("or API key") }
        if let jobs = setupJobs(account, drawn) { said.append(jobs.signingIn == true ? jobs.connectionProgress : setupJobsWords) }
        print(said.joined(separator: " · "))
    }
    if shown.plus { print(setupMoreWords) } else if more && setupFolds(drawn, checked: checked, busy: []) {
        print(setupFewerWords)
    }
    exit(0)
}

// `viventium-menubar ROOT --lines-dry LINE...`: the window's one line under its title after each line of `./vx up`, as
// the app hears them while it starts her, one per line ("" when it has none; a check that needs no screen).
if let at = flag("--lines-dry") {
    _ = NSApplication.shared
    let starting = Bar()
    starting.quietForCheck = true
    starting.moment = .starting
    for said in CommandLine.arguments.dropFirst(at + 1) {
        starting.heard(said.trimmingCharacters(in: .whitespaces))
        print(words(starting.moment).detail ?? "")
    }
    exit(0)
}

// `viventium-menubar ROOT --quit-dry [WHY]`: a start made as the app makes it, then Quit's work: whether all of it stopped.
// With WHY, the quit comes as macOS sends it (restart, shutdown, logout: its quit event with that reason; dock: a quit
// event with none; notice: macOS's power-off notice, then no event): first how the app reads it ("quit": a person's).
// While another copy puts an update in ("update"), this one goes at once and nothing of hers is stopped.
if let at = flag("--quit-dry") {
    _ = NSApplication.shared
    let quitting = Bar()
    if updateGoesIn(), quitting.applicationShouldTerminate(NSApplication.shared) == .terminateNow { print("update"); exit(0) }
    let why = CommandLine.arguments.count > at + 1 ? CommandLine.arguments[at + 1] : nil
    var ends: String?
    if let why {
        let reasons = ["restart": kAERestart, "shutdown": kAEShutDown, "logout": kAEReallyLogOut].mapValues { OSType($0) }
        var event: NSAppleEventDescriptor?
        if why != "notice" {
            event = NSAppleEventDescriptor(eventClass: AEEventClass(kCoreEventClass), eventID: AEEventID(kAEQuitApplication),
                                           targetDescriptor: nil, returnID: AEReturnID(kAutoGenerateReturnID),
                                           transactionID: AETransactionID(kAnyTransactionID))
            if let code = reasons[why] { event?.setAttribute(NSAppleEventDescriptor(typeCode: code), forKeyword: AEKeyword(kAEQuitReason)) }
        } else {
            quitting.watchPowerOff()  // (the app's own watch, told as macOS tells it: in this process only)
            NSWorkspace.shared.notificationCenter.post(name: NSWorkspace.willPowerOffNotification, object: NSWorkspace.shared)
        }
        ends = sessionEnd(event, poweringOff: quitting.poweringOff)
        print(ends ?? "quit")
    }
    quitting.starter = startHer(line: { _ in }, done: { _ in })
    for _ in 0..<50 where !here("up-child") { usleep(100_000) }
    quitting.rest(sessionEnds: ends != nil)
    print(quitting.starter == nil ? "stopped" : "running")
    exit(0)
}

// `viventium-menubar ROOT --icon FILE.png SIDE`: the app's icon at that size (vx makes the app's icon set with it).
if let at = flag("--icon"), CommandLine.arguments.count > at + 2, let side = Int(CommandLine.arguments[at + 2]), side > 0 {
    guard FileManager.default.fileExists(atPath: iconArt) else {
        FileHandle.standardError.write("No icon art at \(iconArt)\n".data(using: .utf8)!)
        exit(1)
    }
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: side, pixelsHigh: side, bitsPerSample: 8, samplesPerPixel: 4,
                                  hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    icon(side: CGFloat(side), dev: instance == "dev" || flag("--dev") != nil).draw(in: NSRect(x: 0, y: 0, width: side, height: side))
    try? bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: CommandLine.arguments[at + 1]))
    exit(0)
}

// `viventium-menubar ROOT --started-dry CODE [WHY]`: where a start that ended so leaves the person ("page", or "window": hers
// with why), by ./vx status now (a check that needs no screen).
if let at = flag("--started-dry"), CommandLine.arguments.count > at + 1, let code = Int32(CommandLine.arguments[at + 1]) {
    _ = NSApplication.shared
    let ended = Bar()
    ended.quietForCheck = true
    ended.firstWindow = ProcessInfo.processInfo.environment["VX_FIRST_WINDOW"] == "1"
    ended.up = isUp(vx(["status"]).said)
    print(ended.opens(code, why: CommandLine.arguments.count > at + 2 ? CommandLine.arguments[at + 2] : "") ? "page" : "window")
    exit(0)
}

// `viventium-menubar [ROOT] --open-dry`: what opening the app would do now (a check that needs no screen): "start" while
// she rests, "page" while she runs, "privacy" while macOS keeps the folder closed.
if flag("--open-dry") != nil {
    let (said, _, allowed) = vx(["status"])
    print(!allowed ? "privacy" : said.contains("restore blocked: yes") ? "recovery" : isUp(said) || awaitingAnswer(said) ? "page" : "start")
    exit(0)
}

if let check = flag("--adoption-dry"), check + 1 < CommandLine.arguments.count {
    let folder = URL(fileURLWithPath: root)
    print(requiresManualInstall(at: folder) ? "install from its download"
          : needsRuntimeAdoption(at: folder, source: CommandLine.arguments[check + 1]) ? "adopt before start" : "normal start")
    exit(0)
}

if let at = flag("--update-dry") {
    // (`--write [keep] [window]`: first leave the mark an install writes, through the install's own writer)
    let rest = CommandLine.arguments.dropFirst(at + 1)
    if rest.first == "--write" {
        try? relaunchMarker(keep: rest.contains("keep"), window: rest.contains("window"))
            .write(to: updateMarker, atomically: true, encoding: .utf8)
    }
    // (the real relaunch's own taking of the mark: what it said, read before the mark goes)
    let mark = takeRelaunchMark()
    print(!mark.relaunch ? "ordinary open"
        : mark.open ? "relaunch: her window back, no page; adopt runtime; host mark"
        : "relaunch: no window, no page; adopt runtime; host mark")
    exit(0)
}

// `Viventium ROOT --after-update`: the end of a switch (core/updates.py) asks whether an old program still runs. The mark's
// path is the yes. The switch opens the app once this look has gone: here, the new copy could take it for a running one.
// (macOS lists the windows without a question: no name is asked for.)
if packaged && flag("--after-update") != nil {
    let shown = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
    if opensInPlace(of: otherCopies(programs: true), windows: shown, keep: { vx(["autostart"]).said.contains("autostart: on") }) {
        note("update: the new app opens in place of the old program")
        print(updateMarker.path)
    }
    exit(0)
}

let app = NSApplication.shared
// A window app of its own (tools/menubar/local_workspace.py) owns only its window. Never join the live keeper election.
if !packaged, let entry = Bundle.main.object(forInfoDictionaryKey: "ViventiumLocalUI") as? String,
   let url = URL(string:entry), MacWorkspace.local(url) {
    MainActor.assumeIsolated {
        app.delegate = MacWorkspace.shared
        app.setActivationPolicy(.regular)
        MacWorkspace.shared.show(url,separate:true)
    }
    app.run()
    exit(0)
}
// The dev copy without its parts runs nothing: it says so when opened, and goes (never his live Light instead).
if instance == "dev" && parts == nil {
    if opened {
        app.setActivationPolicy(.regular)
        app.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "The development copy is not set up"
        alert.informativeText = "Make it first (tools/bench/dev up), then open this app again."
        alert.runModal()
    }
    exit(78)
}
if packaged && opened && !updateRelaunch {
    if let before = ProcessInfo.processInfo.environment[settledMark] {
        for _ in 0..<50 where processStarted(pid_t(before) ?? 0) != nil { usleep(100_000) }
    } else if settle() {
        exit(0)
    }
}
let bar = Bar()
if opened && !updateRelaunch && !(packaged && requiresManualInstall(at: installed)) {
    if packaged && needsRuntimeAdoption(at: installed, source: appSource) {
        let host = Process()
        host.executableURL = Bundle.main.executableURL
        host.arguments = [root, "--adopt-open"]
        try? host.run()
        exit(0)
    }
    // (nothing of hers here, no first conversation yet, no other copy: this is the copy that stays, its window first)
    bar.firstCopy = packaged && !FileManager.default.fileExists(atPath: installed.path) && !here(".first-ready")
        && otherCopies().isEmpty
    if packaged && !bar.firstCopy {
        do { try installPackagedRuntime() } catch { folderFailed(error) }
    }
}
// One app, one mark, for this installation (oneApp): old builds end; otherwise the one running stays, and a person's
// open asks it to open her.
// An update, adoption or page host started by an open waits for that open to go, so the two are never counted as two copies.
if updatesOnOpen || adoptingOpen || pageOnOpen { for _ in 0..<50 where getppid() != 1 { usleep(100_000) } }
let (ending, staying) = oneApp(keeper: keeping, built: builtAt(), others: otherCopies(programs: true))
for pid in ending {
    note("ended an older build of this app (\(pid))")
    endCopy(pid)
}
// A person's open: the window opens her. An update relaunch or a copy outside Applications opens nothing.
let personOpen = opened && !updateRelaunch && !(packaged && requiresManualInstall(at: installed))
let resumed = personOpen && staying && ending.isEmpty && resumeStoppedKeeper()
if !staying || resumed {
    if opened || pageOnOpen {  // (a copy already runs, her start's own: it opens her, her window included)
        DistributedNotificationCenter.default().postNotificationName(openNote, object: openNoteObject,
            userInfo: ["pagePrepared": pageOnOpen], deliverImmediately: true)
    }
    exit(0)
}
#if canImport(Sparkle)
// With her mark turned off nothing hosts the updater, so an open checks for an update in a host of its own.
if personOpen, here("menubar.off"), Bundle.main.object(forInfoDictionaryKey: "SUFeedURL") != nil {
    let host = Process()
    host.executableURL = Bundle.main.executableURL
    host.arguments = [root, "--update-on-open"]
    try? host.run()
    exit(0)
}
#endif
Opening.begins(who: personOpen ? "person" : updateRelaunch ? "update" : "itself")
Opening.heats()
app.delegate = bar
// (opened by a person: its window and its Dock icon while it opens her; else no Dock icon, no window)
app.setActivationPolicy(personOpen ? .regular : .accessory)
app.run()
