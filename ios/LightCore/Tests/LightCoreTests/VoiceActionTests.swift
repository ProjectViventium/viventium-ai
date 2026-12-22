import XCTest
@testable import LightCore

final class VoiceActionTests: XCTestCase {
    func testImmutableModeRequiresActualAgentSupport() {
        let capable = ["viv.initial_mode.v1": "1"]
        for choice in ["talk", "wing", "listen"] {
            let signed = ["viv.initial_mode": choice, "viv.leg_of": "page", "viv.replies_for": "trial"]
            XCTAssertEqual(VoiceAction.startMode(choice, leg: signed, agent: capable, competing: false), .signed)
            XCTAssertEqual(VoiceAction.startMode(choice, leg: signed, agent: [:], competing: false), .askAgent)
            XCTAssertEqual(VoiceAction.startMode(choice, leg: [:], agent: capable, competing: false), .askAgent)
            XCTAssertEqual(VoiceAction.startMode(choice, leg: signed, agent: capable, competing: true), .refuse)
            for key in ["viv.leg_of", "viv.replies_for"] {
                var invalid = signed
                invalid[key] = ""
                XCTAssertEqual(VoiceAction.startMode(choice, leg: invalid, agent: capable, competing: false), .refuse)
            }
            let other = choice == "talk" ? "listen" : "talk"
            XCTAssertEqual(VoiceAction.startMode(other, leg: signed, agent: capable, competing: false), .refuse)
        }
    }

    func testDelayedActivationRequiresSameSoleAgent() {
        let original = NSObject(), replacement = NSObject()
        XCTAssertTrue(VoiceAction.stillPresent(original, among: [original]))
        XCTAssertFalse(VoiceAction.stillPresent(original, among: []))
        XCTAssertFalse(VoiceAction.stillPresent(original, among: [replacement]))
        XCTAssertFalse(VoiceAction.stillPresent(original, among: [original, replacement]))
        XCTAssertFalse(VoiceAction.stillPresent(nil, among: [replacement]))
    }

    func testEachModeStartsSwitchesAndStopsFromOneControl() {
        for mode in ["talk", "wing", "listen"] {
            XCTAssertEqual(VoiceAction.tap(mode, current: nil, busy: false), .start(mode))
            XCTAssertEqual(VoiceAction.tap(mode, current: mode, busy: false), .stop)
            XCTAssertEqual(VoiceAction.tap(mode, current: mode, busy: true), .stop)
            let other = mode == "talk" ? "wing" : "talk"
            XCTAssertEqual(VoiceAction.tap(mode, current: other, busy: false), .change(mode))
            XCTAssertEqual(VoiceAction.tap(mode, current: other, busy: true), .ignore)
        }
        XCTAssertEqual(VoiceAction.tap("invalid", current: nil, busy: false), .ignore)
    }

    @MainActor func testAbsentActionAndReplacement() async throws {
        let timer = VoiceDeadline()
        var events: [String] = []
        let expired = expectation(description: "missing end action is recovered")
        timer.arm(after: .zero) { events.append("old start") }
        timer.arm(after: .milliseconds(1)) { events.append("end"); expired.fulfill() }
        await fulfillment(of: [expired], timeout: 2)
        XCTAssertEqual(events, ["end"])
    }

    @MainActor func testTimelyActionAndRapidRedial() async throws {
        let timer = VoiceDeadline()
        var events: [String] = []
        for _ in 0..<32 {
            timer.arm(after: .zero) { events.append("stale") }
            timer.cancel()
        }
        timer.arm(after: .zero) { events.append("new") }
        try await Task.sleep(for: .milliseconds(60))
        XCTAssertEqual(events, ["new"])
    }
}
