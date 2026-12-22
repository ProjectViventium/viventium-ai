import LightCore
import XCTest

final class WordsOnceTests: XCTestCase {
    private var words = WordsOnce()

    private func live(_ stream: String?, inFront: Bool = true) { words.reply(stream, live: true, inFront: inFront) }
    private func saved(_ id: String?, inFront: Bool = true) { words.reply(id, live: false, inFront: inFront) }

    func testTheConversationHasThem() {
        XCTAssertFalse(words.standHere)
        live("s1")
        saved("a")
        XCTAssertFalse(words.standHere)
        words.page(away: true)  // (what already stands there is not said twice)
        XCTAssertFalse(words.standHere)
        words.page(away: false)
        live("s2")
        saved("b")
        XCTAssertFalse(words.standHere)
    }

    func testAReplyThePageMissedStaysUntilTheNext() {
        words.page(away: true)
        live("s1")
        XCTAssertTrue(words.standHere)
        words.page(away: false)  // (the page is back without them)
        XCTAssertTrue(words.standHere)
        saved("a")
        XCTAssertTrue(words.standHere, "the saved reply is the same one")
        live("s2")
        XCTAssertFalse(words.standHere)
        saved("b")
        XCTAssertFalse(words.standHere)
    }

    func testCutInTheMiddleOfAReply() {
        live("s1")
        words.page(away: true)
        XCTAssertTrue(words.standHere, "the page has only its beginning")
        words.page(away: false)
        saved("a")
        XCTAssertTrue(words.standHere)
    }

    func testBehindALock() {
        live("s1", inFront: false)
        saved("a", inFront: false)
        XCTAssertFalse(words.standHere, "the page may have them")
        words.page(away: true)
        XCTAssertTrue(words.standHere, "it was cut off meanwhile")
        words.page(away: false)
        XCTAssertTrue(words.standHere)
    }

    func testTheScreenLocksWhileSheSpeaks() {
        live("s1")
        live("s1", inFront: false)
        saved("a", inFront: false)
        words.page(away: true)
        XCTAssertTrue(words.standHere)
    }

    func testBothLoseTheNetworkInTheMiddle() {
        live("s1")
        saved(nil)
        words.page(away: true)
        words.page(away: false)
        saved("a")
        XCTAssertTrue(words.standHere)
    }

    func testAnOldAnswerDoesNotComeBack() {
        live("s1")
        saved("a")
        live("s2")
        words.page(away: true)
        XCTAssertTrue(words.standHere)
        saved("a")  // (interrupted: never saved, so the last saved one shows again)
        XCTAssertFalse(words.standHere)
    }

    func testTheSavedReplyMayComeLate() {
        live("s1")
        saved("a")
        words.page(away: true)
        live("s2")
        saved("a")  // (its live words ended, its saved ones are on the way)
        XCTAssertFalse(words.standHere)
        words.page(away: false)
        saved("b")
        XCTAssertTrue(words.standHere)
    }

    func testThePhonesOwnReconnect() {
        words.page(away: true)
        live("s1")
        saved(nil)  // (nothing shows while the phone itself is cut off)
        words.page(away: false)
        live(nil)  // (its words so far, from the Mac)
        XCTAssertTrue(words.standHere)
        live("s1b")
        saved("a")
        XCTAssertTrue(words.standHere)
    }

    func testAForgottenReplyLeavesNoOldOne() {
        live("s1")
        saved("a")
        words.page(away: true)
        live("s2")
        saved("b")
        XCTAssertTrue(words.standHere)
        saved("a")
        XCTAssertFalse(words.standHere)
    }

    func testAnOlderMacSendsOnlySavedReplies() {
        saved("a")
        XCTAssertFalse(words.standHere)
        words.page(away: true)
        saved("b")
        XCTAssertTrue(words.standHere)
        words.page(away: false)
        saved("c")
        XCTAssertFalse(words.standHere)
    }
}
