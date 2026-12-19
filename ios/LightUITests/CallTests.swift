import AVFoundation
import XCTest

/// Exercise the Simulator with an isolated test Mac. Pair with a scan or enter the address and code.
/// Start the call from the page, send synthetic speech through TestVoice without opening a microphone
/// or speaker, receive a reply, then end the call.
/// Supply one pairing method. Set TEST_RUNNER_VIV_RETAINED=1 for cold reopen on a previously paired test copy.
/// Otherwise use TEST_RUNNER_VIV_SCAN or both TEST_RUNNER_VIV_ADDRESS and TEST_RUNNER_VIV_CODE.
/// TEST_RUNNER_VIV_VOICE, TEST_RUNNER_VIV_HEARD, TEST_RUNNER_VIV_SHOTS select the voice and output paths.
final class CallTests: XCTestCase {
    private let given = ProcessInfo.processInfo.environment
    private var duringReply: Bool { given["VIV_RECONNECT"] == "speaking" || given["VIV_RECONNECT"] == "speakingFull" }

    func testACallFromThePage() throws {
        continueAfterFailure = false
        // (VIV_SCAN: the link the code on the Mac carries, handed to the first screen as the camera would; else the
        // address typed and the code typed into the page)
        let scan = given["VIV_SCAN"]
        let retained = given["VIV_RETAINED"] == "1"
        if retained && (scan != nil || given["VIV_ADDRESS"] != nil || given["VIV_CODE"] != nil || given["VIV_RENEW"] == "1") {
            return XCTFail("A saved pairing must work without a scan, address or code")
        }
        guard retained || scan != nil || (given["VIV_ADDRESS"] != nil && given["VIV_CODE"] != nil) else {
            throw XCTSkip("no test copy given")
        }
        let code = given["VIV_CODE"] ?? ""
        let app = XCUIApplication()
        app.launchEnvironment["VIV_TEST_VOICE"] = given["VIV_VOICE"]
        app.launchEnvironment["VIV_TEST_RECONNECT"] = given["VIV_RECONNECT"]
        app.launchEnvironment["VIV_TEST_SPEAK_MS"] = given["VIV_SPEAK_MS"]
        app.launchEnvironment["VIV_TEST_HEARD"] = given["VIV_HEARD"]
        if let folder = given["VIV_SHOTS"] {
            app.launchEnvironment["VIV_TEST_TIMING"] = folder + "/reconnect-seconds.txt"
        }
        app.launchEnvironment["VIV_TEST_SCAN"] = scan
        if !retained && scan == nil { app.launchEnvironment["VIV_TEST_TYPED"] = "1" }  // (the typed address: for this test only)
        app.launch()

        // A deliberately changed test root should refuse the old pairing until a fresh scan.
        if given["VIV_RENEW"] == "1" {
            _ = try XCTUnwrap(scan)
            let again = app.buttons["Scan again"]
            XCTAssertTrue(again.waitForExistence(timeout: 25))
            shot("01-new-root")
            again.tap()
        }

        if !retained, scan == nil, let address = given["VIV_ADDRESS"] {
            let field = app.textFields.firstMatch
            XCTAssertTrue(field.waitForExistence(timeout: 15), "the first screen asks for the Mac's address")
            shot("01-first-screen")
            field.tap()
            field.typeText(address)
            app.buttons["Open"].tap()
        }

        // (a phone paired before goes straight to the conversation; a new one is asked for the code once)
        let codeField = app.webViews.textFields["The code your Mac shows"]
        let mic = app.webViews.descendants(matching: .any)["Voice call"].firstMatch
        let deadline = Date().addingTimeInterval(40)
        while !codeField.exists && !mic.exists && Date() < deadline { sleep(1) }
        if retained && codeField.exists { return XCTFail("Cold reopen asked to pair again") }
        if codeField.exists {
            shot("02-pair")
            codeField.tap()
            codeField.typeText(code)
            app.webViews.buttons["Pair"].firstMatch.tap()
        }
        XCTAssertTrue(mic.waitForExistence(timeout: 60), "paired: the conversation with its call button")
        sleep(2)
        shot("03-conversation")
        #if targetEnvironment(simulator)
        if given["VIV_VOICE"] != nil {
            let path = try XCTUnwrap(given["VIV_HEARD"])
            guard !FileManager.default.fileExists(atPath: path) else {
                return XCTFail("Choose a fresh received-audio path for this call")
            }
            _ = try XCTUnwrap(given["VIV_TURNS"])
        }
        #endif
        let began = Date.now.timeIntervalSince1970
        mic.tap()

        let end = app.buttons["End the call"]
        XCTAssertTrue(end.waitForExistence(timeout: 30), "the app's own call screen")
        let connected = app.descendants(matching: .any)["How Viventium AI is on this call"].firstMatch  // (only while on)
        XCTAssertTrue(connected.waitForExistence(timeout: 30), "the call connected, not left joining")
        if given["VIV_CHAT_RETURN"] == "1" {
            app.buttons["Back to the conversation"].tap()
            let back = app.buttons["Return to call"]
            XCTAssertTrue(back.waitForExistence(timeout: 10))
            let settings = app.webViews.descendants(matching: .any)["Settings"].firstMatch
            XCTAssertFalse(settings.exists, "Mac-only settings must not offer a dead end on the phone")
            XCTAssertFalse(mic.exists, "A live call must not offer a second call")
            shot("04-chat-during-call")
            back.tap()
            XCTAssertTrue(connected.waitForExistence(timeout: 10))
            shot("04-back-on-call")
        }
        if let expected = given["VIV_EXPECT"] {
            let active = app.descendants(matching: .any).matching(
                NSPredicate(format: "label == %@ AND value == %@", "Soulface", "Active")).firstMatch
            XCTAssertTrue(active.waitForExistence(timeout: 8), "The same live Soulface must be visible during voice")
            shot("04-soulface")
            // A greeting may mention an earlier topic. Match only the completed
            // answer after this run's fresh spoken input, then check its UI.
            let log = try XCTUnwrap(given["VIV_TURNS"])
            let deadline = Date().addingTimeInterval(60)
            var actual: String?
            var early: String?
            let live = app.staticTexts["Live reply"]
            let muteDuringReply = given["VIV_MID_MUTE"] == "1"
            let mute = app.buttons["Mute"]
            let postRecovery = duringReply
            let timing = given["VIV_SHOTS"].map { URL(fileURLWithPath: $0).appendingPathComponent("reconnect-seconds.txt") }
            repeat {
                let list = try events(log, since: began)
                let room = list.first(where: { $0["kind"] as? String == "voice_on" })?["room"] as? String
                let turns = list.filter { $0["room"] as? String == room && $0["kind"] as? String == "turn" &&
                    ($0["channel"] as? String == "call" || muteDuringReply) && $0["interrupted"] as? Bool == false }
                if let question = turns.firstIndex(where: { $0["role"] as? String == "user" }) {
                    actual = turns.dropFirst(question + 1).first { $0["role"] as? String == "assistant" }?["text"] as? String
                }
                if actual == nil, early == nil, turns.contains(where: { $0["role"] as? String == "user" }),
                   !postRecovery || timing.map({ FileManager.default.fileExists(atPath: $0.path) }) == true,
                   let label = try? live.snapshot().label {
                    let words = label.trimmingCharacters(in: .whitespacesAndNewlines)
                    if !words.isEmpty && (given["VIV_LIVE"] != "1" || words.split(separator: " ").count >= 2) {
                        early = words
                        shot("04-live-words")
                        if muteDuringReply {
                            mute.tap()
                            XCTAssertTrue(mute.wait(for: \.isSelected, toEqual: true, timeout: 5))
                            shot("04-speaking-muted")
                        }
                    }
                }
                if actual == nil { Thread.sleep(forTimeInterval: 0.25) }
            } while actual == nil && Date() < deadline
            let reply = try XCTUnwrap(actual, "No fresh spoken exchange")
            XCTAssertTrue(reply.localizedCaseInsensitiveContains(expected))
            if given["VIV_LIVE"] == "1" {
                let words = try XCTUnwrap(early, "No visible words during incoming speech")
                XCTAssertTrue(reply.hasPrefix(words) && reply.count > words.count,
                              "A live caption must precede the completed answer")
            }
            if let kind = given["VIV_RECONNECT"], !kind.isEmpty, let timing {
                let until = Date().addingTimeInterval(25)
                while !FileManager.default.fileExists(atPath: timing.path) && Date() < until { sleep(1) }
                let seconds = try XCTUnwrap(Double(try String(contentsOf: timing, encoding: .utf8)))
                XCTAssertGreaterThan(seconds, 0, "The SDK must reconnect and the host must acknowledge listening again")
            }
            let answer = app.staticTexts.matching(NSPredicate(
                format: "identifier == %@ AND label == %@", "Current reply", reply)).firstMatch
            let seen = answer.waitForExistence(timeout: 12)
            shot("04-caption")
            XCTAssertTrue(app.buttons["Talk"].isSelected, "The confirmed call mode must survive reconnect")
            XCTAssertTrue(seen, "The new spoken answer must reach the visible native captions")
            sleep(2)
            if muteDuringReply {
                XCTAssertTrue(mute.isSelected && answer.exists, "The caption must outlast the stream with the mic muted")
                try assertMutedDelivery(log, since: began)
                shot("04-still-muted")
                mute.tap()
                XCTAssertTrue(mute.wait(for: \.isSelected, toEqual: false, timeout: 5))
                sleep(1)
            }
        } else {
            for second in stride(from: 0, to: 48, by: 4) {
                sleep(4)
                shot(String(format: "04-call-%02d", second + 4))
            }
        }
        end.tap()
        XCTAssertTrue(end.waitForNonExistence(timeout: 15), "End closes the call screen")
        XCTAssertTrue(mic.waitForExistence(timeout: 15), "back in the conversation")
        sleep(2)
        shot("05-after-end")
        #if targetEnvironment(simulator)
        if given["VIV_VOICE"] != nil {
            let heard = try XCTUnwrap(given["VIV_HEARD"], "Supply the received sound for a voice check")
            let log = try XCTUnwrap(given["VIV_TURNS"], "Supply the test copy's turns.jsonl for a voice check")
            try checkExchange(log: log, heard: heard, since: began)
            if duringReply {
                let folder = try XCTUnwrap(given["VIV_SHOTS"])
                let input = URL(fileURLWithPath: folder)
                func timing(_ name: String) throws -> Double {
                    let url = input.appendingPathComponent(name)
                    return try XCTUnwrap(Double(try String(contentsOf: url, encoding: .utf8)))
                }
                let ready = try timing("reconnect-seconds.txt")
                let heard = try timing("reconnect-audio-seconds.txt")
                XCTAssertGreaterThan(heard, ready, "No fresh delivered speech after the listening acknowledgement")
            }
        }
        #endif
    }

    // A tap and a successful End can both pass on a silent call. Match the native leg, question,
    // completed spoken answer and actual received audio. A listener must still check the words.
    private func events(_ log: String, since: TimeInterval) throws -> [[String: Any]] {
        try String(contentsOfFile: log, encoding: .utf8).split(separator: "\n").compactMap {
            try JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]
        }.filter { ($0["t"] as? Double ?? 0) >= since }
    }

    private func assertMutedDelivery(_ log: String, since: TimeInterval) throws {
        let list = try events(log, since: since)
        let room = try XCTUnwrap(list.first(where: { $0["kind"] as? String == "voice_on" })?["room"] as? String)
        let same = list.filter { $0["room"] as? String == room }
        let asked = try XCTUnwrap(same.lastIndex { $0["kind"] as? String == "turn" && $0["role"] as? String == "user" })
        let muted = try XCTUnwrap(same.indices.first { $0 > asked && same[$0]["kind"] as? String == "voice_off" })
        let reply = try XCTUnwrap(same.lastIndex { $0["kind"] as? String == "turn" && $0["role"] as? String == "assistant" })
        XCTAssertLessThan(muted, reply)
        XCTAssertEqual(same[reply]["channel"] as? String, "call")
        XCTAssertFalse(same.dropFirst(muted + 1).contains { $0["kind"] as? String == "voice_on" })
    }

    private func checkExchange(log: String, heard: String, since: TimeInterval) throws {
        let events = try events(log, since: since)
        let start = try XCTUnwrap(events.first { $0["kind"] as? String == "voice_on" })
        let room = try XCTUnwrap(start["room"] as? String)
        let joined = try XCTUnwrap(start["t"] as? Double)
        let same = events.filter { $0["room"] as? String == room }
        // A full SDK reconnect briefly unpublishes, then republishes in this
        // same room. Require the final release after the current native leg.
        let ended = try XCTUnwrap(same.last { $0["kind"] as? String == "voice_off" }?["t"] as? Double)
        let caller = try XCTUnwrap(same.last { $0["kind"] as? String == "ears" && $0["leg"] as? Bool == true }?["t"] as? Double)
        XCTAssertGreaterThan(ended, caller)
        if let kind = given["VIV_RECONNECT"], !kind.isEmpty {
            XCTAssertGreaterThanOrEqual(same.filter { $0["kind"] as? String == "playout_open" }.count, 2)
        }
        XCTAssertTrue(same.contains { $0["kind"] as? String == "ears" && $0["leg"] as? Bool == false &&
            ($0["t"] as? Double ?? 0) > caller }, "End did not release the native leg")
        // A mid-answer full reconnect must straddle the same question and
        // answer. Verify the distinct hold and resume and forbid a second send.
        let rebuilt = given["VIV_RECONNECT"] == "speakingFull"
        let turns = same.filter {
            let time = $0["t"] as? Double ?? 0
            return $0["kind"] as? String == "turn" && $0["channel"] as? String == "call" &&
                $0["interrupted"] as? Bool == false && !($0["text"] as? String ?? "").isEmpty &&
                time >= (rebuilt ? joined : max(joined, caller)) && time < ended
        }
        let question = try XCTUnwrap(turns.first { $0["role"] as? String == "user" },
                                     "No spoken question reached this room")
        let asked = try XCTUnwrap(question["t"] as? Double)
        if rebuilt {
            let hold = try XCTUnwrap(same.first { $0["kind"] as? String == "playout_hold" }?["t"] as? Double)
            let resumed = try XCTUnwrap(same.first { $0["kind"] as? String == "playout_resume" }?["t"] as? Double)
            XCTAssertLessThan(asked, hold)
            XCTAssertLessThanOrEqual(hold, caller)
            XCTAssertLessThan(caller, resumed)
            XCTAssertEqual(turns.filter { $0["role"] as? String == "user" }.count, 1)
            XCTAssertTrue(turns.contains { $0["role"] as? String == "assistant" && ($0["t"] as? Double ?? 0) > resumed })
        }
        if let phrase = given["VIV_QUESTION"], !phrase.isEmpty {
            let text = try XCTUnwrap(question["text"] as? String)
            XCTAssertTrue(text.localizedCaseInsensitiveContains(phrase),
                          "The caller's words changed in transcription")
        }
        XCTAssertTrue(turns.contains { $0["role"] as? String == "assistant" && ($0["t"] as? Double ?? 0) > asked },
                      "No completed spoken answer before End")
        let file = try AVAudioFile(forReading: URL(fileURLWithPath: heard), commonFormat: .pcmFormatFloat32, interleaved: false)
        let rate = file.processingFormat.sampleRate
        let offset = AVAudioFramePosition((asked - joined) * rate)
        guard file.length > offset else { return XCTFail("Missing received audio after the question") }
        file.framePosition = offset
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(rate / 50)))
        var audible = 0
        while file.framePosition < file.length && audible < 6 {
            try file.read(into: buffer)
            let count = Int(buffer.frameLength)
            guard count > 0, let samples = buffer.floatChannelData?[0] else { break }
            var sum: Float = 0
            for i in 0 ..< count { sum += samples[i] * samples[i] }
            if sum / Float(count) > 0.00005 { audible += 1 }  // 20 ms above approximately -43 dBFS
        }
        XCTAssertGreaterThanOrEqual(audible, 6, "No sustained answer audio after the question")
    }

    private func shot(_ name: String) {
        let png = XCUIScreen.main.screenshot().pngRepresentation
        let kept = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
        kept.name = name
        kept.lifetime = .keepAlways
        add(kept)
        if let folder = given["VIV_SHOTS"] {
            try? png.write(to: URL(fileURLWithPath: folder).appendingPathComponent("\(name).png"))
        }
    }
}
