import Darwin
import os
import XCTest

/// Use a test iPhone over Wi-Fi with an isolated Mac. Start with a fresh install.
/// Record the time of each permission prompt and choose Allow.
/// the link the code on the Mac carries is opened as the Camera opens it; the page pairs itself; its Voice call button
/// hands the call to the app; connected; End. Kept quiet: the volume is pressed all the way down before the call and
/// again on the call screen, and the call is ended a few seconds after it connects.
/// With TEST_RUNNER_VIV_ROAM=1 (a home with two routers under one Wi-Fi name): first the phone's own Wi-Fi is turned off
/// and on in Settings until it joins the router the Mac is on; after the call, onto the other router (the app says it is
/// waiting, and its (i) is opened), then back, where the page must come back with no tap in the app. With
/// TEST_RUNNER_VIV_SECOND_CALL=1 too, a second call on the same pairing once the page is back (the Mac's own switches may
/// change while the phone is away: the run's script says which).
/// Skipped unless the code's link is given (TEST_RUNNER_VIV_LINK). Its notes print as "VIV +<seconds>s <what>".
final class RealPhoneTests: XCTestCase {
    private let given = ProcessInfo.processInfo.environment
    private let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
    private var start = Date()

    /// Use a wireless test device with Mirroring disconnected and a dedicated test Mac. Set
    /// TEST_RUNNER_VIV_VOICE_PROOF=1. Omit TEST_RUNNER_VIV_LINK for a retained pairing. The operator speaks
    /// during the three windows. This test proves the UI path. Match the phone receipt with the bench turns
    /// and the independently heard words before crediting voice, interruption or speaker playback.
    func testWirelessVoice() throws {
        #if DEBUG && !targetEnvironment(simulator)
        guard given["VIV_VOICE_PROOF"] == "1" else { throw XCTSkip("wireless voice proof was not requested") }
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchEnvironment["VIV_VOICE_PROOF"] = "1"
        if given["VIV_AGENT_CLIPS"] == "1" { app.launchEnvironment["VIV_AGENT_CLIPS"] = "1" }
        let mic = app.descendants(matching: .any)["Voice call"].firstMatch
        let end = app.buttons["End the call"].firstMatch
        let connected = app.descendants(matching: .any)["How Viventium AI is on this call"].firstMatch
        let alert = springboard.alerts.firstMatch
        start = Date()
        app.launch()
        if let link = given["VIV_LINK"] {
            guard let url = URL(string: link), url.scheme == "viventium" else {
                return XCTFail("expected the app's pairing link")
            }
            app.open(url)
            note("opened the pairing link")
        }
        XCTAssertTrue(mic.waitForExistence(timeout: 60), "waiting for the conversation")
        XCTAssertFalse(alert.exists, "unexpected system alert before the call")
        shot("voice-01-page")
        for attempt in 1 ... 2 {
            // Register cleanup before the tap. Even a failed assertion or a background failure must release the mic.
            let ended = OSAllocatedUnfairLock(initialState: false)
            addTeardownBlock {
                guard !ended.withLock({ $0 }), app.state != .notRunning else { return }
                if app.state != .runningForeground { app.activate() }
                if !alert.exists, end.exists, end.isHittable {
                    end.tap()
                    if end.waitForNonExistence(timeout: 8) { return }
                }
                app.terminate()  // Last resort when the app's own End is inaccessible.
            }
            XCTAssertTrue(mic.isHittable, "Voice call must be reachable with one tap")
            mic.tap()
            note("call \(attempt) Voice call tapped")
            let limit = Date().addingTimeInterval(45)
            var allowed = false
            while !connected.exists, Date() < limit {
                if alert.exists {
                    let title = alert.label
                    guard attempt == 1, !allowed, title.contains("Viventium AI"),
                          title.localizedCaseInsensitiveContains("microphone") else {
                        return XCTFail("unexpected system alert during the call")
                    }
                    let allow = alert.buttons["Allow"].firstMatch
                    let button = allow.exists ? allow : alert.buttons["OK"].firstMatch
                    XCTAssertTrue(button.exists && button.isHittable, "no microphone approval button")
                    button.tap()
                    allowed = true
                    note("approved the Viventium AI microphone")
                    XCTAssertTrue(alert.waitForNonExistence(timeout: 5))
                }
                usleep(250_000)
            }
            XCTAssertTrue(connected.exists && end.exists, "native call did not connect")
            note(attempt == 1 ? "foreground 45s" : "redial 35s")
            shot("voice-\(attempt)-connected")
            sleep(attempt == 1 ? 45 : 35)
            XCTAssertTrue(connected.exists, "call ended unexpectedly")
            if attempt == 1 {
                XCUIDevice.shared.press(.home)
                XCTAssertTrue(app.wait(for: .runningBackground, timeout: 5), "app did not enter the background")
                note("background 35s")
                sleep(35)
                XCTAssertEqual(app.state, .runningBackground, "app stopped running in the background")
                app.activate()
                XCTAssertTrue(connected.waitForExistence(timeout: 10), "no active call on return")
                shot("voice-return")
            }
            XCTAssertTrue(end.isHittable)
            end.tap()
            XCTAssertTrue(end.waitForNonExistence(timeout: 15), "End did not dismiss the call")
            ended.withLock { $0 = true }
            XCTAssertTrue(mic.waitForExistence(timeout: 15), "conversation did not return")
            note("call \(attempt) ended, conversation visible")
            shot("voice-\(attempt)-after-end")
            sleep(2)  // Allow CallKit deactivation to arrive before redial or test teardown.
        }
        #else
        throw XCTSkip("requires a debug build on a physical iPhone")
        #endif
    }

    func testARealPhoneCall() throws {
        guard given["VIV_VOICE_PROOF"] != "1" else { throw XCTSkip("using the dedicated wireless voice test") }
        guard let link = given["VIV_LINK"], let url = URL(string: link) else { throw XCTSkip("no test copy given") }
        quiet()
        let roams = given["VIV_ROAM"] == "1"
        start = Date()
        if roams, !roam(toMac: true) { note("the phone stayed on another router than his Mac's") }
        let app = XCUIApplication()
        app.launch()
        note("app opened (fresh install)")
        shot("01-first-screen")
        answer(for: 10)  // (the first screen asks: the camera, then Local Network)
        shot("02-first-screen-after-asks")

        if let door = given["VIV_MACNET"], !door.isEmpty {  // (the phone's own read of its network: same or different only)
            let mine = wifiNetwork()
            note("the phone's Wi-Fi: " + (mine == nil ? "no IPv4 address" : mine == door ? "the same network as the Mac's door" : "a different network from the Mac's door"))
        }
        app.open(url)  // (as the iPhone's Camera opens the code's link)
        note("the code's link opened")
        sleep(2)
        shot("03-after-the-link")
        let mic = app.descendants(matching: .any)["Voice call"].firstMatch  // (the web view can show as Other)
        let until = Date().addingTimeInterval(60)
        var looked = 0
        let reaching = app.descendants(matching: .any)["viv-reaching"].firstMatch
        var told = ""
        while !mic.exists && Date() < until {
            answer(for: 1)
            if reaching.exists, let said = reaching.value as? String, !said.isEmpty, said != told {
                note("the phone's own error: \(said)")  // (Debug build: the error of its last try)
                told = said
            }
            looked += 1
            if looked % 5 == 0 { shot(String(format: "04-waiting-%02d", looked)) }
        }
        shot("05-page")
        XCTAssertTrue(mic.exists, "his Mac reached and paired: the conversation with its call button")
        note("the page with its call button")
        sleep(2)
        mic.tap()
        note("call button tapped")
        let end = app.buttons["End the call"]
        let shown = Date().addingTimeInterval(30)
        while !end.exists && Date() < shown { answer(for: 1) }  // (the microphone question, noted)
        XCTAssertTrue(end.exists, "the app's own call screen")
        quiet()  // (the call's own volume: pressed down on the call screen)
        let connected = app.descendants(matching: .any)["How Viventium AI is on this call"].firstMatch
        XCTAssertTrue(connected.waitForExistence(timeout: 30), "the call connected, not left joining")
        note("call connected")
        shot("06-connected")
        sleep(3)
        end.tap()
        XCTAssertTrue(end.waitForNonExistence(timeout: 15), "End closes the call screen")
        note("call ended")
        sleep(2)
        shot("07-after-end")
        guard roams else { return }
        guard roam(toMac: false) else { return note("the phone found no other router: away and back not run") }
        app.activate()
        note("app in front on the other router")
        let waiting = app.staticTexts["Waiting for your Mac"]
        XCTAssertTrue(waiting.waitForExistence(timeout: 60), "on the other router, the app says it waits for his Mac")
        note("the app says: Waiting for your Mac" + (reaching.exists ? "" : " (no reaching screen?)"))
        shot("08-other-router-waiting")
        let info = app.buttons["How it connects"]
        if info.waitForExistence(timeout: 5) {
            info.tap()
            sleep(2)
            shot("09-the-i")
            note("the (i): " + app.staticTexts.allElementsBoundByIndex.prefix(14).map(\.label).joined(separator: " | "))
            app.buttons["Done"].firstMatch.tap()
        }
        guard roam(toMac: true) else { return note("the phone did not come back to his Mac's router") }
        app.activate()
        note("app in front on his Mac's router again: no tap in the app from here")
        XCTAssertTrue(mic.waitForExistence(timeout: 90), "back on his Mac's router, the page came back by itself")
        note("the page is back by itself")
        shot("10-back-by-itself")
        guard given["VIV_SECOND_CALL"] == "1" else { return }
        sleep(2)
        mic.tap()
        note("second call: call button tapped")
        let shownAgain = Date().addingTimeInterval(30)
        while !end.exists && Date() < shownAgain { answer(for: 1) }
        XCTAssertTrue(end.exists, "the app's own call screen, again")
        quiet()
        XCTAssertTrue(connected.waitForExistence(timeout: 30), "the second call connected, not left joining")
        note("second call connected")
        shot("11-second-call-connected")
        sleep(3)
        end.tap()
        XCTAssertTrue(end.waitForNonExistence(timeout: 15), "End closes the call screen again")
        note("second call ended")
        shot("12-after-second-end")
    }

    /// Whatever the test's end (a failure or an early return included), a roaming run leaves the phone on Wi-Fi, back on
    /// the Mac's router if it is reachable.
    override func tearDownWithError() throws {
        guard given["VIV_VOICE_PROOF"] != "1" else { return }
        guard given["VIV_LINK"] != nil, given["VIV_ROAM"] == "1", let mac = given["VIV_MACNET"] else { return }
        if wifiNetwork() == mac { return note("left on his Mac's router") }
        note(roam(toMac: true) ? "left on his Mac's router" : "left on Wi-Fi: " + (wifiNetwork() == nil ? "no address" : "another router"))
    }

    /// Settings' own Wi-Fi switch, off and on, until the phone joins the router the Mac is on (`toMac`) or another;
    /// at most 6 times. Notes each try's network as same or different.
    private func roam(toMac: Bool) -> Bool {
        guard let mac = given["VIV_MACNET"] else { return false }
        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        for go in 0 ... 6 {
            let now = wifiNetwork()
            note("Wi-Fi now: \(now == nil ? "none" : now == mac ? "his Mac's router" : "another router")")
            if let now, (now == mac) == toMac { return true }
            if go == 6 { break }
            settings.launch()
            let row = settings.staticTexts["Wi-Fi"].firstMatch
            guard row.waitForExistence(timeout: 10) else { note("Settings: no Wi-Fi row"); return false }
            row.tap()
            let switch_ = settings.switches["Wi-Fi"].firstMatch
            guard switch_.waitForExistence(timeout: 10) else { note("Settings: no Wi-Fi switch"); return false }
            if (switch_.value as? String) == "1" { switch_.tap() }
            sleep(3)
            switch_.tap()
            let joined = Date().addingTimeInterval(40)
            while wifiNetwork() == nil && Date() < joined { sleep(1) }
            sleep(2)
        }
        return false
    }

    /// The first three numbers of the phone's own Wi-Fi IPv4 address (en0), or nil.
    private func wifiNetwork() -> String? {
        var head: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&head) == 0, let first = head else { return nil }
        defer { freeifaddrs(head) }
        for item in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let entry = item.pointee
            guard String(cString: entry.ifa_name) == "en0", let addr = entry.ifa_addr, addr.pointee.sa_family == UInt8(AF_INET) else { continue }
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            guard getnameinfo(addr, socklen_t(addr.pointee.sa_len), &host, socklen_t(host.count), nil, 0, NI_NUMERICHOST) == 0 else { continue }
            return String(cString: host).split(separator: ".").prefix(3).joined(separator: ".")
        }
        return nil
    }

    private func quiet() {
        #if !targetEnvironment(simulator)
        for _ in 0 ..< 16 { XCUIDevice.shared.press(.volumeDown) }
        #endif
    }

    /// Every alert iPhone shows in this time: noted, then answered Allow (or OK).
    private func answer(for seconds: TimeInterval) {
        let until = Date().addingTimeInterval(seconds)
        while Date() < until {
            let alert = springboard.alerts.firstMatch
            if alert.exists {
                note("asked: \(alert.label)")
                shot(String(format: "asked-%03d", Int(Date().timeIntervalSince(start))))
                // (iPhone's own alerts can show a button twice, one inside the other, with one name: the first is it)
                for name in ["Allow", "Allow While Using App", "OK"] where alert.buttons[name].firstMatch.exists {
                    alert.buttons[name].firstMatch.tap()
                    note("answered: \(name)")
                    break
                }
            }
            usleep(300_000)
        }
    }

    private func note(_ what: String) {
        let clock = DateFormatter()
        clock.dateFormat = "HH:mm:ss"  // (the phone's own clock: the run's script orders it against the Mac's)
        print(String(format: "VIV +%.1fs [%@] %@", Date().timeIntervalSince(start), clock.string(from: Date()), what))
    }

    private func shot(_ name: String) {
        let kept = XCTAttachment(data: XCUIScreen.main.screenshot().pngRepresentation, uniformTypeIdentifier: "public.png")
        kept.name = name
        kept.lifetime = .keepAlways
        add(kept)
    }
}
