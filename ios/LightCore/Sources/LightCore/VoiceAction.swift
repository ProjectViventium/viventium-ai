import Foundation

/// Exactly one outstanding system action per voice session. Cancellation and
/// delivery both run on the main actor. A late timer cannot end a new call.
@MainActor
public final class VoiceDeadline {
    private var task: Task<Void, Never>?
    public init() {}

    public func arm(after delay: Duration, perform: @escaping @MainActor () async -> Void) {
        cancel()
        task = Task {
            do { try await Task.sleep(for: delay) } catch { return }
            guard !Task.isCancelled else { return }
            await perform()
        }
    }

    public func cancel() {
        task?.cancel()
        task = nil
    }
}

/// A pending selection is cancellable, but isn't confirmation that the Mac is listening.
public enum VoiceAction: Equatable {
    case start(String), stop, change(String), ignore

    public enum Start { case signed, askAgent, refuse }

    /// LiveKit supplies these attributes at join. Only the paired Mac can
    /// sign the leg. Neither a page message nor an agent flag alone suffices.
    public static func startMode(_ requested: String, leg: [String: String],
                                 agent: [String: String], competing: Bool) -> Start {
        guard !competing, ["talk", "wing", "listen"].contains(requested) else { return .refuse }
        guard let selected = leg["viv.initial_mode"] else { return .askAgent }
        guard selected == requested, leg["viv.leg_of"]?.isEmpty == false,
              leg["viv.replies_for"]?.isEmpty == false else { return .refuse }
        return agent["viv.initial_mode.v1"] == "1" ? .signed : .askAgent
    }

    /// The approving agent must still be the only one when system audio activates.
    public static func stillPresent<T: AnyObject>(_ confirmed: T?, among agents: [T]) -> Bool {
        guard let confirmed, agents.count == 1 else { return false }
        return agents.first === confirmed
    }

    public static func tap(_ mode: String, current: String?, busy: Bool) -> Self {
        guard ["talk", "wing", "listen"].contains(mode) else { return .ignore }
        if mode == current { return .stop }
        guard !busy else { return .ignore }
        return current == nil ? .start(mode) : .change(mode)
    }
}
