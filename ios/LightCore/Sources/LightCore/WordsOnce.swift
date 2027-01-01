/// Her words stand once on the phone. The page's conversation shows them. While the page is cut off from the call (it can
/// be, after a lock), the call itself goes on: words the page cannot have received stand on the phone's own bar instead.
///
/// One reply comes twice: its live words under a stream's name, then the saved reply under a name of its own. Until a saved
/// one arrives the live reply is still owed it, so both count as one. An interrupted reply is never saved: the last saved
/// one comes back then, and an old answer is not shown again.
public struct WordsOnce: Equatable, Sendable {
    public private(set) var away = false
    private var live = false
    private var owed = false
    private var seen = true  // (all of it came with the app in front and the page in the room)
    private var missed = false
    private var old = false
    private var stream: String?
    private var saved: String?
    private var known = Set<String>()

    public init() {}

    /// The page lost the room, or is back in it. It misses the rest of a reply that is running, and one that came behind a
    /// lock, where nobody knows when it was cut off. What it missed stays on the bar until her next words, which it gets.
    public mutating func page(away: Bool) {
        if away && !self.away && (live || !seen) { missed = true }
        self.away = away
    }

    /// The reply that shows now (CallPlayout.Caption).
    public mutating func reply(_ id: String?, live: Bool, inFront: Bool) {
        guard live || id != nil else { return }  // (nothing shows while the phone itself is cut off)
        defer { self.live = live }
        if live {
            if owed && (id == nil || stream == nil || id == stream) {
                missed = missed || away
                seen = seen && inFront && !away  // (the screen locked while she spoke)
            } else {
                begins(inFront)
            }
            stream = id  // (none: its words so far, after the phone's own reconnect; its stream then has a new name)
            owed = true
            old = false
        } else if let id {
            old = known.contains(id) && (owed || id != saved)
            guard known.insert(id).inserted else { return }
            if !owed { begins(inFront) }
            owed = false
            saved = id
        }
    }

    private mutating func begins(_ inFront: Bool) {
        missed = away
        seen = inFront && !away
    }

    public var standHere: Bool { missed && !old }
}
