/// Where Viventium's voice plays on the phone during a call, and when to ask for the loud speaker.
///
/// A call's own default is the small speaker at the ear. Nobody holds this phone to an ear while the conversation is on
/// its screen, so the voice plays aloud, unless headphones or a car are connected (iOS takes those by itself) or the
/// person chose the iPhone in Apple's list. That choice is kept for the next call; headphones never change it.
public struct SoundOutput: Equatable, Sendable {
    public enum Place: String, Sendable { case ear, loud, headphones, car, other }

    public private(set) var place: Place = .loud
    /// The device's own name, as iOS gives it ("AirPods Pro"): read out by VoiceOver.
    public private(set) var name = ""
    /// The person's last choice between the phone's own two.
    public private(set) var atEar: Bool

    public init(atEar: Bool = false) { self.atEar = atEar }

    /// The sound moved. `chosen`: by a person's choice in a list, not by a start or by a device that went away.
    /// Answers whether to ask for the loud speaker now.
    public mutating func moved(to place: Place, name: String, chosen: Bool) -> Bool {
        self.place = place
        self.name = name
        guard place == .ear || place == .loud else { return false }
        if chosen { atEar = place == .ear }
        return place == .ear && !atEar
    }
}
