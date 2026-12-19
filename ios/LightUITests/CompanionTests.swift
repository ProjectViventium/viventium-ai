import XCTest

#if targetEnvironment(simulator)
/// Real WKWebView interactions on a private simulator. Camera and mic use explicit simulator fixtures.
final class CompanionTests: XCTestCase {
    private let given = ProcessInfo.processInfo.environment
    private let app = XCUIApplication()

    override func setUpWithError() throws {
        continueAfterFailure = false
        guard given["VIV_RETAINED"] == "1" || given["VIV_SCAN"] != nil else {
            throw XCTSkip("Use a paired simulator or supply the test Mac's fresh code")
        }
        app.launchEnvironment["VIV_TEST_SCAN"] = given["VIV_SCAN"]
        app.launchEnvironment["VIV_TEST_VOICE"] = given["VIV_SILENT"]
        app.launch()
    }

    private func shot(_ name: String) throws {
        let png = XCUIScreen.main.screenshot().pngRepresentation
        let kept = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
        kept.name = name
        kept.lifetime = .keepAlways
        add(kept)
        if let folder = given["VIV_SHOTS"] {
            try png.write(to: URL(fileURLWithPath: folder).appendingPathComponent(name + ".png"))
        }
    }

    private var web: XCUIElement { app.webViews.firstMatch }
    private var editor: XCUIElement { web.textViews.firstMatch }
    private var voice: XCUIElement { web.buttons["Voice call"].firstMatch }
    private func openChat() throws {
        XCTAssertTrue(voice.waitForExistence(timeout: 35))
        XCTAssertTrue(voice.wait(for: \.isEnabled, toEqual: true, timeout: 24))
        XCTAssertFalse(web.descendants(matching: .any)["Settings"].exists)
        XCTAssertTrue(web.buttons["Attach files"].exists)
        XCTAssertTrue(editor.exists)
    }

    private func confirmedAnswer(_ question: String, expecting word: String, since began: TimeInterval) throws -> XCUIElement {
        // A message can occupy more than one accessibility node. Use the fresh
        // room events for delivery counts, then require the actual answer on screen.
        let log = try XCTUnwrap(given["VIV_TURNS"], "Provide the private host's turn log.")
        let until = Date().addingTimeInterval(45)
        var reply: String?
        while reply == nil && Date() < until {
            let rows = (try? String(contentsOfFile: log, encoding: .utf8)) ?? ""
            var room: String?
            var sends = 0
            for row in rows.split(separator: "\n") {
                guard let item = try? JSONSerialization.jsonObject(with: Data(row.utf8)) as? [String: Any],
                      (item["t"] as? Double ?? 0) >= began, item["kind"] as? String == "turn",
                      item["channel"] as? String == "typed", item["interrupted"] as? Bool == false,
                      let current = item["room"] as? String, let text = item["text"] as? String else { continue }
                if item["role"] as? String == "user", text == question {
                    sends += 1
                    room = current
                }
                if room == current, item["role"] as? String == "assistant" { reply = text }
            }
            XCTAssertLessThanOrEqual(sends, 1, "The same typed request went to the host twice")
            if reply == nil { Thread.sleep(forTimeInterval: 0.25) }
        }
        let answer = try XCTUnwrap(reply, "No new completed answer to this question")
        XCTAssertTrue(answer.localizedCaseInsensitiveContains(word))
        // WebKit may expose each paragraph as its own accessibility node.
        // Keep the full answer check for a single node, otherwise verify every paragraph.
        func text(_ value: String) -> XCUIElement {
            web.staticTexts.matching(NSPredicate(format: "label ==[cd] %@", value)).firstMatch
        }
        var shown = text(answer)
        if answer.contains("\n\n"), !shown.waitForExistence(timeout: 2) {
            let paragraphs = answer.components(separatedBy: "\n\n")
                .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
                .filter { !$0.isEmpty }
            for paragraph in paragraphs { XCTAssertTrue(text(paragraph).waitForExistence(timeout: 8)) }
            shown = text(try XCTUnwrap(paragraphs.first))
        }
        let visible = shown.waitForExistence(timeout: 10)
        if !visible { try shot("missing-answer") }
        XCTAssertTrue(visible)
        XCTAssertTrue(web.buttons["Stop"].firstMatch.waitForNonExistence(timeout: 15))
        return shown
    }

    /// Exercise both the Mac toolbar on older hosts and the phone button on current hosts.
    func testPhoneSettings() throws {
        XCTAssertTrue(editor.waitForExistence(timeout: 40))
        let draft = given["VIV_CHAT"] ?? "My sailboat is called Marigold. What is its name?"
        let word = given["VIV_WORD"] ?? "Marigold"
        editor.tap()
        editor.typeText(draft)
        let oldButton = web.buttons["Settings"].firstMatch
        let button = oldButton.exists ? oldButton : web.buttons["iPhone settings"].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 8))
        try shot("01-draft")
        button.tap()
        let size = app.switches["Larger captions"].firstMatch
        let opened = size.waitForExistence(timeout: 6)
        try shot("02-settings")
        XCTAssertTrue(opened)
        XCTAssertTrue(app.buttons["Open iOS Settings"].firstMatch.exists)
        let before = try XCTUnwrap(size.value as? String)
        func change(to value: String) {
            // SwiftUI exposes the full row and its actual switch separately.
            let control = size.switches.firstMatch
            if control.exists { control.tap() }
            else { size.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)).tap() }
            let changed = expectation(for: NSPredicate(format: "value == %@", value), evaluatedWith: size)
            wait(for: [changed], timeout: 5)
        }
        change(to: before == "0" ? "1" : "0")
        try shot("03-changed")
        let done = app.buttons["Done"].firstMatch
        done.tap()
        XCTAssertTrue(size.waitForNonExistence(timeout: 5))
        XCTAssertEqual(editor.value as? String, draft)
        XCTAssertFalse(web.buttons["Find a setting"].exists)
        try shot("04-return")
        button.tap()
        XCTAssertTrue(size.waitForExistence(timeout: 6))
        XCTAssertNotEqual(size.value as? String, before)
        change(to: before)
        done.tap()
        XCTAssertTrue(size.waitForNonExistence(timeout: 5))
        XCTAssertEqual(editor.value as? String, draft)
        let send = web.buttons["Send"].firstMatch
        XCTAssertTrue(send.isEnabled)
        let started = Date().timeIntervalSince1970
        send.tap()
        _ = try confirmedAnswer(draft, expecting: word, since: started)
        try shot("05-answer")
    }

    func testCaptionSizeAfterRelaunch() throws {
        try openChat()
        let button = web.buttons["iPhone settings"].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 8))
        button.tap()
        let size = app.switches["Larger captions"].firstMatch
        XCTAssertTrue(size.waitForExistence(timeout: 6))
        let before = try XCTUnwrap(size.value as? String)
        let changed = before == "0" ? "1" : "0"
        size.switches.firstMatch.tap()
        XCTAssertEqual(size.value as? String, changed)
        try shot("01-choice")
        app.buttons["Done"].firstMatch.tap()
        XCTAssertTrue(size.waitForNonExistence(timeout: 5))
        app.terminate()
        app.launchEnvironment.removeValue(forKey: "VIV_TEST_SCAN")
        app.launch()
        try openChat()
        button.tap()
        XCTAssertTrue(size.waitForExistence(timeout: 6))
        XCTAssertEqual(size.value as? String, changed)
        try shot("02-saved")
        size.switches.firstMatch.tap()
        XCTAssertEqual(size.value as? String, before)
        app.buttons["Done"].firstMatch.tap()
        try openChat()
    }

    func testPhonePermissions() throws {
        try openChat()
        let button = web.buttons["iPhone settings"].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 8))
        button.tap()
        let open = app.buttons["Open iOS Settings"].firstMatch
        XCTAssertTrue(open.waitForExistence(timeout: 6))
        open.tap()
        let preferences = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        XCTAssertTrue(preferences.wait(for: .runningForeground, timeout: 10))
        let systemSize = preferences.switches["Larger captions"].firstMatch
        let opened = systemSize.waitForExistence(timeout: 45)
        try shot("01-ios")
        XCTAssertTrue(opened, "iOS should open this app’s preferences")
        let original = try XCTUnwrap(systemSize.value as? String)
        let changed = original == "0" ? "1" : "0"
        systemSize.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)).tap()
        let change = expectation(for: NSPredicate(format: "value == %@", changed), evaluatedWith: systemSize)
        wait(for: [change], timeout: 5)
        app.activate()
        XCTAssertTrue(open.waitForExistence(timeout: 8))
        let localSize = app.switches["Larger captions"].firstMatch
        XCTAssertEqual(localSize.value as? String, changed)
        try shot("02-return")
        app.terminate()
        app.launchEnvironment.removeValue(forKey: "VIV_TEST_SCAN")
        app.launch()
        try openChat()
        button.tap()
        XCTAssertTrue(localSize.waitForExistence(timeout: 6))
        XCTAssertEqual(localSize.value as? String, changed)
        try shot("03-saved")
        localSize.switches.firstMatch.tap()
        XCTAssertEqual(localSize.value as? String, original)
        app.buttons["Done"].firstMatch.tap()
        try openChat()
        try shot("04-chat")
    }

    func testChat() throws {
        try openChat()
        try shot("01-ready")
        let question = given["VIV_CHAT"] ?? "My sailboat is called Marigold. What is its name?"
        let word = given["VIV_WORD"] ?? "Marigold"
        editor.tap()
        editor.typeText(question)
        try shot("02-draft")
        let send = web.buttons["Send"].firstMatch
        XCTAssertTrue(send.isEnabled)
        let began = Date().timeIntervalSince1970
        send.tap()

        let shown = try confirmedAnswer(question, expecting: word, since: began)
        try shot("03-reply")
        app.terminate()
        app.launchEnvironment.removeValue(forKey: "VIV_TEST_SCAN")
        app.launch()
        try openChat()
        XCTAssertTrue(shown.waitForExistence(timeout: 15))
        try shot("04-return")
    }

    /// A fresh, unusable QR must never erase the last working Mac.
    func testReplacement() throws {
        guard let badLink = given["VIV_BAD_SCAN"], let url = URL(string: badLink),
              url.scheme == "viventium" else { throw XCTSkip("Supply an isolated, unavailable test Mac") }
        try openChat()
        app.open(url)
        let cancel = app.buttons["Return to paired Mac"]
        XCTAssertTrue(cancel.waitForExistence(timeout: 16))
        sleep(2)
        try shot("01-replacement")
        cancel.tap()
        try openChat()
        app.terminate()
        app.launch()
        try openChat()
        try shot("02-saved")
    }

    /// Capture every built-in phone body in the actual WebKit renderer. A
    /// label alone cannot establish that the corresponding scene drew.
    func testPhoneFaces() throws {
        try openChat()
        let picker = web.descendants(matching: .any)["Soulface"].firstMatch
        let size = web.descendants(matching: .any)["Soulface size"].firstMatch
        func choose(_ control: XCUIElement, _ option: String) {
            XCTAssertTrue(control.waitForExistence(timeout: 8))
            control.tap()
            let item = app.descendants(matching: .any)[option].firstMatch
            XCTAssertTrue(item.waitForExistence(timeout: 6))
            item.tap()
        }
        choose(size, "Large")
        for name in ["Filament", "Dot", "Face", "Tree", "Brain", "Brie", "Field"] {
            choose(picker, name)
            let body = web.images.matching(NSPredicate(format: "label CONTAINS[c] %@", "· " + name + " ·")).firstMatch
            XCTAssertTrue(body.waitForExistence(timeout: 8))
            sleep(2)
            XCTAssertTrue(body.exists)
            XCTAssertTrue(voice.isEnabled)
            try shot("face-" + name.lowercased())
        }
        choose(size, "Small")
        let expand = web.buttons["Keep Soulface large"].firstMatch
        XCTAssertTrue(expand.waitForExistence(timeout: 6))
        try shot("size-small")
        expand.tap()
        XCTAssertTrue(expand.waitForNonExistence(timeout: 6))
        choose(size, "Auto")
        try openChat()
        try shot("size-auto")
    }

    func testPersonalize() throws {
        try openChat()
        let picker = web.descendants(matching: .any)["Soulface"].firstMatch
        XCTAssertTrue(picker.waitForExistence(timeout: 12))
        picker.tap()
        sleep(1)
        try shot("01-choices")
        app.descendants(matching: .any)["Filament"].firstMatch.tap()
        let selected = web.images.matching(NSPredicate(format: "label CONTAINS[c] %@", "filament")).firstMatch
        XCTAssertTrue(selected.waitForExistence(timeout: 8))
        sleep(2)
        try shot("02-filament")
        app.terminate()
        app.launchEnvironment.removeValue(forKey: "VIV_TEST_SCAN")
        app.launch()
        try openChat()
        XCTAssertTrue(selected.waitForExistence(timeout: 12))
        try shot("03-remembered")
        if given["VIV_SILENT"] != nil {
            voice.tap()
            let end = app.buttons["End the call"]
            XCTAssertTrue(end.waitForExistence(timeout: 15))
            let active = app.descendants(matching: .any).matching(
                NSPredicate(format: "label == %@ AND value == %@", "Soulface", "Active")).firstMatch
            XCTAssertTrue(active.waitForExistence(timeout: 10))
            XCTAssertTrue(app.buttons["Talk"].wait(for: \.isSelected, toEqual: true, timeout: 12))
            try shot("03-call-filament")
            app.buttons["Back to the conversation"].tap()
            XCTAssertTrue(selected.waitForExistence(timeout: 10))
            try shot("03-chat-filament")
            app.buttons["Return to call"].tap()
            end.tap()
            XCTAssertTrue(end.waitForNonExistence(timeout: 12))
            try openChat()
            XCTAssertTrue(selected.exists)
        }
        picker.tap()
        app.descendants(matching: .any)["Field"].firstMatch.tap()
        XCTAssertTrue(web.images.matching(NSPredicate(format: "label CONTAINS[c] %@", "field"))
            .firstMatch.waitForExistence(timeout: 8))
        sleep(1)
        try shot("04-field")
    }

    func testFailedCall() throws {
        guard let missing = given["VIV_SILENT"], !FileManager.default.fileExists(atPath: missing)
        else { throw XCTSkip("Requires an unavailable QA audio file") }
        try openChat()
        for action in ["Back to the conversation", "Close"] {
            voice.tap()
            XCTAssertTrue(app.staticTexts["Call status"].waitForExistence(timeout: 10))
            XCTAssertTrue(app.buttons["Close"].waitForExistence(timeout: 8))
            try shot(action == "Close" ? "03-second-failure" : "01-failure")
            app.buttons[action].tap()
            try openChat()
            XCTAssertFalse(app.buttons["Return to call"].exists)
            XCTAssertFalse(app.buttons["End the call"].exists)
            try shot(action == "Close" ? "04-closed" : "02-return")
        }
    }

    func testPhoneToolbar() throws {
        let old = web.buttons["Settings"].firstMatch
        let settings = web.buttons["iPhone settings"].firstMatch
        let speak = web.switches.matching(NSPredicate(format: "label BEGINSWITH %@", "Turn Viventium's sound")).firstMatch
        let legacyMic = web.descendants(matching: .any)["Toggle microphone"].firstMatch
        XCTAssertTrue(editor.waitForExistence(timeout: 25))
        let previous = old.exists
        let button = previous ? old : settings
        let dial = previous ? legacyMic : voice
        XCTAssertTrue(dial.waitForExistence(timeout: 10))
        XCTAssertTrue(dial.wait(for: \.isEnabled, toEqual: true, timeout: 18))
        XCTAssertTrue(speak.waitForExistence(timeout: 4))
        sleep(2)
        try shot("01-top")
        for item in [button, speak, dial] {
            XCTAssertTrue(item.isHittable)
            XCTAssertLessThan(item.frame.midY, app.frame.height * 0.22)
            XCTAssertGreaterThanOrEqual(item.frame.height, 43)
        }
        XCTAssertFalse(web.buttons["Dark"].exists)
        let label = speak.label
        speak.tap()
        XCTAssertTrue(speak.wait(for: \.label, toEqual: label.hasSuffix("off")
            ? "Turn Viventium's sound on" : "Turn Viventium's sound off", timeout: 4))
        speak.tap()
        XCTAssertTrue(speak.wait(for: \.label, toEqual: label, timeout: 4))
        let draft = "Keep my place"
        editor.tap()
        editor.typeText(draft)
        button.tap()
        let dark = app.buttons["Dark"].firstMatch
        XCTAssertTrue(dark.waitForExistence(timeout: 6))
        dark.tap()
        XCTAssertTrue(dark.wait(for: \.isSelected, toEqual: true, timeout: 4))
        try shot("02-dark-settings")
        app.buttons["Done"].tap()
        XCTAssertEqual(editor.value as? String, draft)
        sleep(1)
        try shot("03-dark-chat")
        app.terminate()
        app.launchEnvironment.removeValue(forKey: "VIV_TEST_SCAN")
        app.launch()
        XCTAssertTrue(button.waitForExistence(timeout: 25))
        XCTAssertTrue(dial.waitForExistence(timeout: 15))
        sleep(2)
        try shot("04-dark-relaunch")
        button.tap()
        XCTAssertTrue(dark.wait(for: \.isSelected, toEqual: true, timeout: 5))
        app.buttons["Light"].firstMatch.tap()
        app.buttons["Done"].tap()
        sleep(1)
        try shot("05-light-chat")
        button.tap()
        app.buttons["System"].firstMatch.tap()
        app.buttons["Done"].tap()
        XCTAssertTrue(editor.exists)
        try shot("06-system")
    }

    func testCallInChat() throws {
        guard given["VIV_SILENT"] != nil else { throw XCTSkip("Requires silent audio") }
        try openChat()
        voice.tap()
        XCTAssertTrue(app.buttons["Talk"].wait(for: \.isSelected, toEqual: true, timeout: 16))
        app.buttons["Back to the conversation"].tap()
        let back = app.buttons["Return to call"]
        let mute = app.buttons["Mute"]
        let mode = app.buttons["Call mode"]
        let end = app.buttons["End the call"]
        XCTAssertTrue(back.waitForExistence(timeout: 5))
        XCTAssertTrue(mode.waitForExistence(timeout: 5))
        XCTAssertTrue(end.isHittable && mute.isHittable)
        XCTAssertFalse(voice.exists)
        try shot("01-chat")
        let text = "An unsent draft"
        editor.tap()
        editor.typeText(text)
        XCTAssertGreaterThanOrEqual(mute.frame.width, 44)
        XCTAssertGreaterThanOrEqual(app.buttons["Sound off"].frame.width, 44)
        XCTAssertEqual(editor.value as? String, text)
        sleep(1)
        try shot("01-keyboard")
        mute.tap()
        try shot("01-tap")
        XCTAssertTrue(mute.wait(for: \.isSelected, toEqual: true, timeout: 6))
        func choose(_ label: String) throws {
            mode.tap()
            let control = app.buttons[label].firstMatch
            XCTAssertTrue(control.waitForExistence(timeout: 5))
            if label == "Wing" { try shot("02-menu") }
            control.tap()
            let confirmed = expectation(for: NSPredicate(format: "value == %@", label), evaluatedWith: mode)
            wait(for: [confirmed], timeout: 10)
            XCTAssertTrue(mode.wait(for: \.isEnabled, toEqual: true, timeout: 6))
        }
        try choose("Wing")
        XCTAssertEqual(editor.value as? String, text)
        try shot("03-wing")
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 6))
        sleep(8)
        app.activate()
        XCTAssertTrue(back.waitForExistence(timeout: 8))
        XCTAssertTrue(mute.isSelected)
        XCTAssertEqual(mode.value as? String, "Wing")
        XCTAssertEqual(editor.value as? String, text)
        try shot("04-background-return")
        try choose("Listen only")
        back.tap()
        XCTAssertTrue(app.buttons["Listen only"].wait(for: \.isSelected, toEqual: true, timeout: 6))
        app.buttons["Back to the conversation"].tap()
        try choose("Talk")
        mute.tap()
        XCTAssertTrue(mute.wait(for: \.isSelected, toEqual: false, timeout: 6))
        try shot("05-restored")
        end.tap()
        XCTAssertTrue(end.waitForNonExistence(timeout: 12))
        XCTAssertFalse(back.exists)
        try openChat()
        XCTAssertEqual(editor.value as? String, text)
        try shot("06-ended")
    }

    func testModes() throws {
        guard given["VIV_SILENT"] != nil else { throw XCTSkip("Requires a silent QA audio file") }
        try openChat()
        let end = app.buttons["End the call"]
        func check(_ mode: String) {
            let control = app.buttons[mode]
            XCTAssertTrue(control.wait(for: \.isSelected, toEqual: true, timeout: 16))
            XCTAssertTrue(control.wait(for: \.isEnabled, toEqual: true, timeout: 6))
            if mode != "Talk" {
                let help = app.staticTexts["Call status"]
                let expected = mode == "Wing" ? "I’ll answer when you talk to me." : "I’ll listen without speaking."
                XCTAssertTrue(help.wait(for: \.label, toEqual: expected, timeout: 10))
            }
        }
        voice.tap()
        check("Talk")
        let mute = app.buttons["Mute"]
        XCTAssertFalse(mute.isSelected)
        mute.tap()
        XCTAssertTrue(mute.wait(for: \.isSelected, toEqual: true, timeout: 6))
        try shot("01-muted")
        app.buttons["Back to the conversation"].tap()
        let back = app.buttons["Return to call"]
        XCTAssertTrue(back.waitForExistence(timeout: 5))
        XCTAssertEqual(back.value as? String, "Muted")
        try shot("01-chat-muted")
        back.tap()
        XCTAssertTrue(mute.isSelected)
        mute.tap()
        XCTAssertTrue(mute.wait(for: \.isSelected, toEqual: false, timeout: 6))
        app.buttons["Wing"].tap()
        check("Wing")
        try shot("02-wing")
        app.buttons["Listen only"].tap()
        check("Listen only")
        try shot("03-listen")
        end.tap()
        XCTAssertTrue(end.waitForNonExistence(timeout: 15))
        try openChat()
        voice.tap()
        check("Listen only")
        try shot("04-redial")
        app.buttons["Talk"].tap()
        check("Talk")
        try shot("05-talk")
        end.tap()
        XCTAssertTrue(end.waitForNonExistence(timeout: 15))
    }

    /// The isolated test host stops after the first shot, then starts again.
    func testDraftReconnect() throws {
        guard given["VIV_DROP_HOST"] == "1" else { throw XCTSkip("Requires an isolated, controlled host restart") }
        try openChat()
        let question = given["VIV_CHAT"] ?? "My bicycle is named Cobalt. What is its name?"
        let word = given["VIV_WORD"] ?? "Cobalt"
        let drafted = Date().timeIntervalSince1970
        editor.tap()
        editor.typeText(question)
        let send = web.buttons["Send"].firstMatch
        XCTAssertTrue(send.isEnabled)
        try shot("01-ready-to-drop")
        XCTAssertTrue(send.wait(for: \.isEnabled, toEqual: false, timeout: 45))
        XCTAssertEqual(editor.value as? String, question)
        try shot("02-offline")
        if given["VIV_ERASE"] == "1" {
            editor.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: question.count))
            XCTAssertFalse(voice.isEnabled, "Clearing a draft is not a restored connection")
            try shot("02-empty-offline")
            editor.typeText(question)
            XCTAssertEqual(editor.value as? String, question)
        }
        XCTAssertTrue(send.wait(for: \.isEnabled, toEqual: true, timeout: 75))
        XCTAssertEqual(editor.value as? String, question)
        try shot("03-restored")
        let tapped = Date().timeIntervalSince1970
        send.tap()
        try shot("03-sending")
        _ = try confirmedAnswer(question, expecting: word, since: tapped)
        let log = try XCTUnwrap(given["VIV_TURNS"])
        let rows = try String(contentsOfFile: log, encoding: .utf8).split(separator: "\n")
        let sends = rows.compactMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any] }
            .filter { ($0["t"] as? Double ?? 0) >= drafted && $0["kind"] as? String == "turn" &&
                $0["channel"] as? String == "typed" && $0["role"] as? String == "user" && $0["text"] as? String == question }
        XCTAssertEqual(sends.count, 1, "Draft must only be sent once")
        XCTAssertGreaterThanOrEqual(try XCTUnwrap(sends.first?["t"] as? Double), tapped, "Draft sent before tapping Send")
        try shot("04-sent")
    }

    func testWaiting() throws {
        guard given["VIV_DROP_HOST"] == "1" else { throw XCTSkip("Requires an isolated host starting offline") }
        let waiting = app.staticTexts["Waiting for your Mac"]
        XCTAssertTrue(waiting.waitForExistence(timeout: 30))
        try shot("01-offline")
        let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.23, dy: 0.55))
        let finish = app.coordinate(withNormalizedOffset: CGVector(dx: 0.71, dy: 0.43))
        start.tap()
        try shot("02-tap")
        start.press(forDuration: 0.08, thenDragTo: finish, withVelocity: .slow, thenHoldForDuration: 0.05)
        try shot("03-drag")
        try openChat()
        try shot("04-online")
    }
}
#endif
