import SwiftUI
import UIKit

/// The conversation as it last stood on this iPhone, as one picture: an opening shows it in its first frame, and the page
/// of last time takes its place once it has drawn itself. (WebKit needs a moment to begin and to lay the page out: an empty
/// screen until then.) Kept as the page is (Paired.swift KeptPage): only on this iPhone, unreadable while it is locked, in no
/// backup, and gone with the Mac it belongs to.
@MainActor
enum LastLook {
    struct Look { let picture: UIImage, dark: Bool, round: Int }

    /// What this start of the app begins with; let go once the page stands.
    static var first: Look? = read()

    /// The picture, while it is what this opening shows.
    static func stands(_ paired: Paired, dark: Bool) -> Look? {
        guard paired.fromKept, paired.problem == nil, let first, first.dark == dark else { return nil }
        return first
    }

    private static func file(dark: Bool) -> URL {
        URL.applicationSupportDirectory.appending(path: dark ? "last-look-dark.heic" : "last-look-light.heic")
    }

    static func read() -> Look? {
        for dark in [false, true] {
            guard let data = try? Data(contentsOf: file(dark: dark)),
                  let picture = UIImage(data: data, scale: UIScreen.main.scale)?.preparingForDisplay(),
                  picture.size == UIScreen.main.bounds.size else { continue }  // (the display's zoom changed: FirstLook stands)
            return Look(picture: picture, dark: dark, round: round)
        }
        return nil
    }

    /// The window as it stands this moment, not kept yet.
    static func take(_ window: UIWindow, dark: Bool) -> Look? {
        let format = UIGraphicsImageRendererFormat.preferred()
        format.opaque = true
        format.preferredRange = .standard
        var drawn = false
        let picture = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            drawn = window.drawHierarchy(in: window.bounds, afterScreenUpdates: false)
        }
        if drawn { mayExist = true }
        return drawn ? Look(picture: picture, dark: dark, round: round) : nil
    }

    /// `done`: written, or not to be.
    static func keep(_ look: Look, done: @escaping @MainActor () -> Void) {
        var mine = file(dark: look.dark)
        let picture = look.picture
        Task.detached(priority: .userInitiated) {
            let data = picture.heicData()
            await MainActor.run {
                defer { done() }
                guard let data else { return }
                guard look.round == round,  // (it went on since the picture was taken, or its Mac is gone)
                      (try? data.write(to: mine, options: [.atomic, .completeFileProtection])) != nil else { return }
                var alone = URLResourceValues()
                alone.isExcludedFromBackup = true
                try? mine.setResourceValues(alone)
                try? FileManager.default.removeItem(at: file(dark: !look.dark))  // (one picture, of the look it was left in)
            }
        }
    }
    private static var round = 0
    // A previous launch may have left a picture. Once removed, there is no picture
    // to compare against or delete on subsequent changes until the next capture.
    private(set) static var mayExist = true

    /// Nothing the next opening shows has changed since it was taken.
    static func holds(_ look: Look) -> Bool { look.round == round }

    /// The next opening shows something else (Paired.keepPage): it begins without a picture sooner than with that one.
    static func forget() {
        round += 1
        guard mayExist else { return }
        mayExist = false
        for dark in [false, true] {
            do { try FileManager.default.removeItem(at: file(dark: dark)) }
            catch CocoaError.fileNoSuchFile { continue }
            catch { mayExist = true }  // (retry once the phone unlocks)
        }
    }

    static func remove() {
        forget()
        first = nil
    }

    /// No answer half written, the newest words in sight.
    private static let calm = """
    const calm = () => !document.querySelector('.vx-expressions, .vx-actions, button[aria-label="Stop"]:not(.invisible)')
      && Array.from(document.querySelectorAll('.vx-thread, .vx-thread *')).every((one) =>
        one.scrollHeight - one.clientHeight < 8 || !/auto|scroll/.test(getComputedStyle(one).overflowY) ||
        one.scrollHeight - one.clientHeight - one.scrollTop < 8);

    """

    /// The message box as the next opening has it: empty, or with words alone that are kept for it by now (call/ui
    /// conversation-draft.tsx: vivHolds is false then; a page before that one never says so). A file is not there again.
    private static let box = """
    const box = document.querySelector('.vx-composer textarea');
    const again = () => !window.vivHolds && (box.value ? !!window.vivKeeps && window.vivHolds === false : !window.vivDraft);
    const kept = async () => {
      for (let i = 0; i < 10 && !again(); i++) await new Promise((go) => setTimeout(go, 20));
      return again();
    };

    """

    /// Closes the keyboard over the message box, as it stands after a line sent with Return or with half a line in it; false: the
    /// next opening would not have it so, or there is no picture to take.
    static let leaves = calm + box + """
    if (!box || document.activeElement !== box || !calm() || !await kept()) return false;
    box.blur();
    return true;
    """

    /// Whether what the page shows now is what its next opening will show: no keyboard, calm, and the box as it will be.
    static let rests = calm + box + """
    return !!(location.pathname === '/' && box && await kept() && document.activeElement !== box && calm());
    """
}

/// The picture above over the app, for the eye: a touch goes to what stands under it. Before the page's bar stands there, a
/// mode, Settings or the message box tapped on it is kept for the page (Shell.handTaps). As the bar comes the places stay in the
/// view and take no new touch.
struct OpeningLook: View {
    let paired: Paired
    let dark: Bool
    @State private var gone = false
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        ZStack {
            if !gone, let look = LastLook.stands(paired, dark: dark) {
                GeometryReader { place in
                    if look.picture.size == place.size { Image(uiImage: look.picture) }
                }
                .ignoresSafeArea()
                .allowsHitTesting(false)
                .transition(.opacity)
                FirstLook(paired: paired, seen: false).allowsHitTesting(!paired.barStands)
            }
        }
        .ignoresSafeArea(.keyboard)
        .accessibilityHidden(true)
        // (over for this opening: the Mac no longer knows this iPhone, or the waiting screen had to come)
        .onChange(of: paired.fromKept) { _, now in if !now { drop() } }
        .onChange(of: paired.problem != nil) { _, now in if now { drop() } }
        // (a mode tapped on it, or on the bar under it: the page shows it lit)
        .onChange(of: paired.tapped) { old, now in if old != nil, now == nil, !paired.reaching { lift() } }
        .onChange(of: paired.bar?.waits) { _, now in if now != nil { lift() } }
        .onChange(of: paired.scrolls) { lift() }
        .task(id: paired.reaching) {
            // (the page fades in, goes to its newest words and draws the face: under the picture, not seen)
            try? await Task.sleep(for: paired.reaching ? .seconds(12) : .milliseconds(700))
            guard !Task.isCancelled else { return }
            lift()
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in lift() }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)) { _ in lift() }
    }

    private func drop() {
        gone = true
        LastLook.first = nil
    }

    private func lift() {
        withAnimation(still ? nil : .easeOut(duration: 0.2)) { gone = true } completion: { LastLook.first = nil }
    }
}
