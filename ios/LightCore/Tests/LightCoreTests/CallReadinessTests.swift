import Foundation
import XCTest
@testable import LightCore

final class CallReadinessTests: XCTestCase {
    func testJoiningMutedRequiresAudioButForbidsAnOpenMicrophone() {
        let id = UUID()
        var state = CallReadiness(id)
        state.roomConnected(id)
        state.audioActive(true, for: id)
        XCTAssertTrue(state.beginPublishing(id))
        XCTAssertFalse(state.connected(id, engineRunning: true, microphonePublished: true, muted: true))
        XCTAssertTrue(state.connected(id, engineRunning: true, microphonePublished: false, muted: true))
        XCTAssertFalse(state.connected(id, engineRunning: false, microphonePublished: false, muted: true))
        XCTAssertFalse(state.connected(UUID(), engineRunning: true, microphonePublished: false, muted: true))
        state.end()
        XCTAssertFalse(state.connected(id, engineRunning: true, microphonePublished: false, muted: true))
    }

    func testEitherOrderAndOnePublication() {
        let id = UUID()
        for roomFirst in [true, false] {
            var state = CallReadiness(id)
            if roomFirst { state.roomConnected(id) } else { state.audioActive(true, for: id) }
            XCTAssertFalse(state.beginPublishing(id))
            if roomFirst { state.audioActive(true, for: id) } else { state.roomConnected(id) }
            XCTAssertTrue(state.beginPublishing(id))
            XCTAssertFalse(state.beginPublishing(id))
            XCTAssertFalse(state.connected(id, engineRunning: false, microphonePublished: true))
            XCTAssertFalse(state.connected(id, engineRunning: true, microphonePublished: false))
            XCTAssertTrue(state.connected(id, engineRunning: true, microphonePublished: true))
            state.audioActive(false, for: id)
            XCTAssertFalse(state.connected(id, engineRunning: true, microphonePublished: true))
        }
    }

    func testCancelBeforeActivationAndLateCallbacksAfterRedial() {
        let id = UUID(), previous = UUID()
        var state = CallReadiness(id)
        state.roomConnected(id)
        state.audioActive(true, for: previous)
        XCTAssertFalse(state.beginPublishing(id))
        state.end()
        state.audioActive(true, for: id)
        XCTAssertFalse(state.beginPublishing(id))
        state = CallReadiness(UUID())
        state.roomConnected(id)
        state.audioActive(true, for: state.id)
        XCTAssertFalse(state.beginPublishing(state.id))
        state.roomConnected(state.id)
        XCTAssertTrue(state.beginPublishing(state.id))
        XCTAssertFalse(state.connected(id, engineRunning: true, microphonePublished: true))
        state.end()
        XCTAssertFalse(state.connected(state.id, engineRunning: true, microphonePublished: true))
    }
}

final class CallPlayoutTests: XCTestCase {
    func testAudioSessionAndEnd() {
        let id = UUID()
        var call = CallReadiness(id)
        call.roomConnected(id)
        call.audioActive(true, for: id)
        XCTAssertFalse(call.canReceive(id))
        XCTAssertTrue(call.beginPublishing(id))
        XCTAssertTrue(call.canReceive(id))
        XCTAssertFalse(call.canReceive(UUID()))
        call.audioActive(false, for: id)
        XCTAssertFalse(call.canReceive(id))
        call.audioActive(true, for: id)
        call.end()
        XCTAssertFalse(call.canReceive(id))
    }

    func testHandoffNeedsFreshFlatRTPAndRequestsOnlyOneRepair() {
        var p = CallPlayout()
        p.sample(20, now: 0, stream: "a")
        p.beginHandoff(now: 0.1)
        // The last in-flight packet is not proof of a healthy transfer.
        for t in [1.0, 2.0, 3.0, 4.0, 5.0] {
            p.sample(21, now: t, stream: "a")
            XCTAssertEqual(p.takeHandoffStall(now: t), t == 4)
        }
    }

    func testPathNotificationAfterFirstFlatReport() {
        var p = CallPlayout()
        p.sample(10, now: 1, stream: "a")
        p.sample(10, now: 2, stream: "a")
        p.beginHandoff(now: 2.1)
        for t in [3.0, 4.0, 5.0] {
            p.sample(10, now: t, stream: "a")
            XCTAssertEqual(p.takeHandoffStall(now: t), t == 5)
        }
    }

    func testNoHandoffRestartOnHealthyMissingOldOrReplacedMedia() {
        for scenario in ["progress", "missing", "aged", "new", "reset", "pause", "sdk", "expired", "none"] {
            var p = CallPlayout()
            p.sample(30, now: scenario == "aged" ? -4 : 0, stream: "a")
            if scenario != "none" { p.beginHandoff(now: 0.2) }
            if scenario == "pause" { p.invalidateInput() }
            if scenario == "sdk" { p.beginReconnect() }
            if scenario == "reset" { p.restartTrack() }
            let t = scenario == "expired" ? 6.0 : 1.0
            let track = scenario == "new" ? "b" : "a"
            let count: UInt64 = scenario == "progress" ? 44 : 30
            p.sample(scenario == "missing" ? nil : count, now: t, stream: track, lastPacketMS: 900)
            XCTAssertFalse(p.takeHandoffStall(now: t), scenario)
            if scenario == "progress" {
                p.sample(80, now: t + 1, stream: track, lastPacketMS: 1900)
                XCTAssertFalse(p.takeHandoffStall(now: t + 1))
                p.sample(80, now: t + 4, stream: track)
                XCTAssertFalse(p.takeHandoffStall(now: t + 4))
                continue
            }
            p.sample(count, now: t + 3, stream: track)
            XCTAssertFalse(p.takeHandoffStall(now: t + 3), scenario)
        }
    }

    func testUnknownAndStaleSamplesAreNotStalls() {
        var p = CallPlayout()
        XCTAssertFalse(p.stalled(now: 0))
        p.sample(4, now: 1)
        p.sample(4, now: 2)
        XCTAssertFalse(p.stalled(now: 2))
        p.sample(4, now: 4)
        XCTAssertTrue(p.stalled(now: 4))
        XCTAssertFalse(p.stalled(now: 6))
        p.sample(nil, now: 6.1)
        XCTAssertFalse(p.stalled(now: 6.1))
        p.sample(18, now: 7)
        XCTAssertFalse(p.stalled(now: 7))
        p.restartTrack()
        XCTAssertFalse(p.stalled(now: 20))
    }

    func testReadOnlyRecoveryAndOlderCallbacks() {
        var p = CallPlayout()
        let first = #"{"generation":"a","version":2,"delayed":true,"replies":[{"id":"x","text":"One"},{"id":"x","text":"One"},{"id":"y","text":"Two"}]}"#
        XCTAssertFalse(p.apply(first, generation: "b"))
        XCTAssertEqual(p.lines, [])
        XCTAssertTrue(p.apply(first, generation: "a", requireNew: true))
        XCTAssertFalse(p.apply(first, generation: "a", requireNew: true))
        XCTAssertFalse(p.apply(#"{"generation":"a","version":1,"delayed":false,"replies":[]}"#,
                               generation: "a", requireNew: true))
        XCTAssertEqual(p.lines, ["One", "Two"])
        XCTAssertTrue(p.recovering)
        XCTAssertTrue(p.apply(#"{"generation":"a","version":1,"delayed":false,"replies":[]}"#, generation: "a"))
        XCTAssertEqual(p.lines, ["One", "Two"])
        XCTAssertTrue(p.apply(#"{"generation":"a","version":3,"delayed":false,"replies":[{"id":"z","text":"Three"}]}"#, generation: "a"))
        XCTAssertFalse(p.recovering)
        XCTAssertEqual(p.lines, ["Three"])
        XCTAssertTrue(p.apply(#"{"generation":"a","version":4,"delayed":false,"replies":[]}"#, generation: "a"))
        XCTAssertEqual(p.lines, [])
        XCTAssertFalse(p.apply("bad", generation: "a"))
    }
}

extension CallPlayoutTests {
    func testAcknowledgedSnapshotOnEitherSideOfReconnectCompletion() {
        let route = CallPlayout.Route(call: UUID(), leg: "phone", sid: "one", generation: "a")
        let old = #"{"generation":"a","version":1,"delayed":false,"replies":[{"id":"1","text":"Yes"}]}"#
        let fresh = #"{"generation":"a","version":2,"delayed":false,"listening":true,"replies":[{"id":"2","text":"Yes"}]}"#
        for captionFirst in [true, false] {
            var state = CallPlayout()
            XCTAssertTrue(state.apply(old, from: route, current: route))
            XCTAssertEqual(state.captions(on: route, soundOff: true), ["Yes"])
            XCTAssertEqual(state.captions(on: route, soundOff: false), ["Yes"])
            state.beginReconnect()
            XCTAssertEqual(state.captions(on: route, soundOff: true), [])
            if !captionFirst { state.finishReconnect(on: route) }
            XCTAssertTrue(state.apply(fresh, from: route, current: route))
            XCTAssertEqual(state.captions(on: route, soundOff: false), ["Yes"])
            if captionFirst {
                state.finishReconnect(on: route)
                XCTAssertNil(state.listening)
            }
            XCTAssertFalse(state.apply(fresh, from: route, current: route))
            XCTAssertFalse(state.snapshotPending)
            XCTAssertFalse(state.canPlay(now: 0))
            state.sample(nil, now: 3)
            XCTAssertEqual(state.captions(on: route, soundOff: false), ["Yes"])
            for n in 1...3 { state.sample(UInt64(n), now: Double(n + 3)) }
            XCTAssertFalse(state.canPlay(now: 6))
            state.sample(4, now: 7)
            XCTAssertTrue(state.canPlay(now: 7))
            state.beginReconnect()
            state.finishReconnect(on: route)
            XCTAssertTrue(state.snapshotPending)
            XCTAssertEqual(state.captions(on: route, soundOff: true), [])
        }
    }

    func testAcknowledgedDuringStallAndForgottenAfterReconnect() {
        var state = CallPlayout()
        let route = CallPlayout.Route(call: UUID(), leg: "phone", sid: "one", generation: "a")
        state.sample(100, now: 0)
        state.sample(100, now: 3)
        let fresh = #"{"generation":"a","version":1,"delayed":true,"replies":[{"id":"1","text":"Fresh"}]}"#
        XCTAssertTrue(state.apply(fresh, from: route, current: route))
        state.beginReconnect()
        state.finishReconnect(on: route)
        XCTAssertEqual(state.captions(on: route, soundOff: false), ["Fresh"])
        let forgotten = #"{"generation":"a","version":2,"delayed":false,"replies":[]}"#
        XCTAssertTrue(state.apply(forgotten, from: route, current: route))
        XCTAssertFalse(state.apply(fresh, from: route, current: route))
        XCTAssertEqual(state.captions(on: route, soundOff: true), [])
    }

    func testNoCaptionSurvivesChangedCallLegParticipantTrackOrEnd() {
        typealias Route = CallPlayout.Route
        let id = UUID()
        let route = Route(call: id, leg: "phone", sid: "one", generation: "a")
        let replacements: [Route?] = [
            Route(call: UUID(), leg: "phone", sid: "one", generation: "a"),
            Route(call: id, leg: "other", sid: "one", generation: "a"),
            Route(call: id, leg: "phone", sid: "two", generation: "a"),
            Route(call: id, leg: "phone", sid: "one", generation: "b"),
            nil,
        ]
        let first = #"{"generation":"a","version":1,"delayed":true,"replies":[{"id":"1","text":"First"}]}"#
        let late = #"{"generation":"a","version":2,"delayed":true,"replies":[{"id":"2","text":"Late"}]}"#
        for next in replacements {
            var state = CallPlayout()
            state.beginReconnect()
            XCTAssertTrue(state.apply(first, from: route, current: route))
            XCTAssertEqual(state.captions(on: next, soundOff: true), [])
            state.finishReconnect(on: next)
            XCTAssertFalse(state.apply(late, from: route, current: next))
            XCTAssertTrue(state.snapshotPending)
            for n in 1...4 { state.sample(UInt64(n), now: Double(n)) }
            XCTAssertTrue(state.canPlay(now: 4))
            XCTAssertEqual(state.captions(on: next, soundOff: true), [])
            XCTAssertEqual(state.captions(on: route, soundOff: true), [])
        }
    }

    func testQuickRejoinNeedsContinuousMediaOnTheSameRoute() {
        let route = CallPlayout.Route(call: UUID(), leg: "phone", sid: "one", generation: "one")
        let next = CallPlayout.Route(call: route.call, leg: route.leg, sid: "two", generation: "two")
        for (quick, current) in [(true, route), (false, route), (true, next)] {
            var state = CallPlayout()
            state.sample(20, now: 1, stream: "one", lastPacketMS: 1000)
            state.beginReconnect(on: route)
            state.finishReconnect(on: current, quick: quick)
            XCTAssertTrue(state.waitingForMedia)
            state.sample(30, now: 2, stream: "one", lastPacketMS: 2000)
            XCTAssertEqual(state.canPlay(now: 2), quick && current == route)
            XCTAssertNil(state.listening)
        }
    }

    func testFreshBurstAfterFlatReportsOrWhileRejoiningCannotReleaseAudio() {
        var state = CallPlayout()
        state.restartTrack()
        for mark in 1...3 { state.sample(5, now: Double(mark), stream: "new", lastPacketMS: 1000) }
        state.sample(6, now: 4, stream: "new", lastPacketMS: 4000)
        XCTAssertFalse(state.canPlay(now: 4))
        state.beginReconnect()
        for mark in 5...10 { state.sample(UInt64(mark), now: Double(mark), stream: "new") }
        XCTAssertFalse(state.canPlay(now: 10))
        XCTAssertTrue(state.waitingForMedia)
    }

    func testFreshTrackNeedsTwoIndependentReports() {
        var state = CallPlayout()
        state.restartTrack()
        state.sample(1, now: 1, stream: "one", lastPacketMS: 1000)
        XCTAssertFalse(state.canPlay(now: 1))
        state.sample(7, now: 2, stream: "one", lastPacketMS: 2000)
        XCTAssertTrue(state.canPlay(now: 2))
        state.restartTrack()
        state.sample(3, now: 3, stream: "two", received: 5500)
        state.sample(5, now: 4, stream: "two", received: 5700)
        XCTAssertFalse(state.canPlay(now: 4))
        state.sample(21, now: 5, stream: "two", received: 38000)
        XCTAssertTrue(state.canPlay(now: 5))
    }

    func testBurstStaleOrReplacedReportsCannotClaimRecovery() {
        for (count, time, stream, last) in [(8, 2.0, "A", 1010.0), (2, 2.0, "A", 2000),
                                           (8, 1.1, "A", 2000), (8, 3.0, "A", 3000), (8, 2.0, "B", 2000)] {
            var state = CallPlayout()
            state.restartTrack()
            state.sample(4, now: 1, stream: "A", lastPacketMS: 1000)
            state.sample(UInt64(count), now: time, stream: stream, lastPacketMS: last)
            XCTAssertFalse(state.canPlay(now: time))
        }
        var state = CallPlayout()
        state.restartTrack()
        state.sample(4, now: 1, stream: "A", lastPacketMS: 1000)
        state.sample(4, now: 4, stream: "A", lastPacketMS: 1000)
        state.sample(9, now: 5, stream: "A", lastPacketMS: 5000)
        state.sample(14, now: 6, stream: "A", lastPacketMS: 6000)
        XCTAssertTrue(state.waitingForMedia)
    }

    func testSecondStallCannotReleaseAnAnswer() {
        var state = CallPlayout()
        state.sample(100, now: 0)
        state.sample(100, now: 3)
        XCTAssertTrue(state.waitingForMedia)
        state.sample(106, now: 12)
        state.sample(110, now: 13)
        state.sample(116, now: 14)
        XCTAssertTrue(state.waitingForMedia)
        state.sample(116, now: 17)
        state.sample(120, now: 20)
        state.sample(124, now: 21)
        state.sample(128, now: 22)
        XCTAssertTrue(state.waitingForMedia)
        state.sample(132, now: 23)
        XCTAssertFalse(state.waitingForMedia)
        state.restartTrack()
        XCTAssertTrue(state.waitingForMedia)
        state.sample(1, now: 30)
        XCTAssertTrue(state.waitingForMedia)
    }
}

extension CallPlayoutTests {
    func testSameReadinessForOrdinaryAndFallbackRequests() {
        var state = CallPlayout()
        XCTAssertTrue(state.canPlay(now: 0))
        state.sample(120, now: 1)
        state.sample(120, now: 3)
        XCTAssertFalse(state.canPlay(now: 3.6))
        state.sample(120, now: 4)
        state.sample(124, now: 10)
        state.sample(128, now: 11)
        state.sample(132, now: 12)
        XCTAssertFalse(state.canPlay(now: 12))
        state.sample(132, now: 15)
        state.sample(nil, now: 19)
        XCTAssertFalse(state.canPlay(now: 19))
        state.sample(136, now: 20)
        state.sample(140, now: 21)
        state.sample(144, now: 22)
        XCTAssertFalse(state.canPlay(now: 22))
        state.sample(148, now: 23)
        XCTAssertTrue(state.canPlay(now: 23))
        state.restartTrack()
        XCTAssertFalse(state.canPlay(now: 24))
    }

    func testFreshCaptionsRemainVisibleThroughMissingStatistics() {
        var state = CallPlayout()
        let old = #"{"generation":"a","version":1,"delayed":false,"replies":[{"id":"a","text":"One"}]}"#
        XCTAssertTrue(state.apply(old, generation: "a"))
        state.sample(22, now: 1)
        state.sample(22, now: 4)
        XCTAssertFalse(state.captionsCurrent)
        XCTAssertTrue(state.apply(old, generation: "a"))
        XCTAssertFalse(state.captionsCurrent)
        state.sample(nil, now: 5)
        XCTAssertTrue(state.apply(#"{"generation":"a","version":2,"delayed":false,"replies":[{"id":"b","text":"Two"}]}"#, generation: "a"))
        state.sample(22, now: 9)
        XCTAssertTrue(state.captionsCurrent)
        XCTAssertTrue(state.recovering)
        XCTAssertEqual(state.lines, ["Two"])
        XCTAssertFalse(state.canPlay(now: 9))
        state.restartTrack()
        XCTAssertFalse(state.captionsCurrent)
    }
}

extension CallPlayoutTests {
    func testListeningRequiresAnExplicitCurrentReply() {
        var state = CallPlayout()
        let pending = #"{"generation":"one","version":1,"replies":[],"delayed":false,"listening":false}"#
        let ready = #"{"generation":"one","version":2,"replies":[],"delayed":false,"listening":true}"#
        XCTAssertNil(state.listening)
        XCTAssertTrue(state.apply(pending, generation: "one"))
        XCTAssertEqual(state.listening, false)
        XCTAssertFalse(state.apply(ready, generation: "another"))
        XCTAssertEqual(state.listening, false)
        XCTAssertTrue(state.apply(ready, generation: "one"))
        XCTAssertEqual(state.listening, true)
        XCTAssertTrue(state.apply(pending, generation: "one"))
        XCTAssertEqual(state.listening, true)
        state.invalidateInput()
        XCTAssertTrue(state.apply(ready, generation: "one"))
        XCTAssertNil(state.listening)
        XCTAssertTrue(state.apply(#"{"generation":"one","version":3,"replies":[],"delayed":false,"listening":true}"#, generation: "one"))
        state.restartTrack()
        XCTAssertNil(state.listening)
        XCTAssertTrue(state.apply(#"{"generation":"one","version":4,"replies":[],"delayed":false}"#, generation: "one"))
        XCTAssertNil(state.listening)
    }
}

extension CallPlayoutTests {
    func testOnlyNewConfirmedModesForThisCallAreShown() {
        var state = CallPlayout()
        XCTAssertNil(state.mode)
        XCTAssertTrue(state.apply(#"{"generation":"a","version":2,"replies":[],"delayed":false,"mode":"wing"}"#, generation: "a"))
        XCTAssertEqual(state.mode, "wing")
        XCTAssertFalse(state.apply(#"{"generation":"b","version":3,"replies":[],"delayed":false,"mode":"listen"}"#, generation: "a"))
        _ = state.apply(#"{"generation":"a","version":1,"replies":[],"delayed":false,"mode":"listen"}"#, generation: "a")
        _ = state.apply(#"{"generation":"a","version":4,"replies":[],"delayed":false,"mode":"invalid"}"#, generation: "a")
        XCTAssertEqual(state.mode, "wing")
    }
}

extension CallPlayoutTests {
    func testLiveWordsResumeOnlyAfterFreshDataOnTheSameAudioRoute() {
        let route = CallPlayout.Route(call: UUID(), leg: "phone", sid: "s", generation: "a")
        var state = CallPlayout()
        state.beginPreview("one", on: route)
        XCTAssertTrue(state.appendPreview("First", stream: "one", on: route))
        state.beginReconnect()
        XCTAssertNil(state.previewText(on: route))
        XCTAssertTrue(state.appendPreview(" two", stream: "one", on: route))
        XCTAssertNil(state.previewText(on: route))
        state.finishReconnect(on: route)
        XCTAssertNil(state.previewText(on: route))
        XCTAssertFalse(state.appendPreview("", stream: "one", on: route))
        XCTAssertNil(state.previewText(on: route))
        XCTAssertTrue(state.appendPreview(" words", stream: "one", on: route))
        XCTAssertEqual(state.previewText(on: route), "First two words")
        let next = CallPlayout.Route(call: route.call, leg: "phone", sid: "s", generation: "b")
        state.beginReconnect()
        state.finishReconnect(on: next)
        XCTAssertFalse(state.appendPreview(" old", stream: "one", on: route))
        XCTAssertNil(state.previewText(on: next))
    }

    func testLiveWordsAreTransientAndBoundToTheCurrentStreamAndAudioRoute() {
        let route = CallPlayout.Route(call: UUID(), leg: "phone", sid: "s", generation: "a")
        let later = CallPlayout.Route(call: UUID(), leg: "phone", sid: "s", generation: "b")
        var state = CallPlayout()
        state.beginPreview("one", on: route)
        XCTAssertTrue(state.appendPreview("First", stream: "one", on: route))
        XCTAssertTrue(state.appendPreview(" words", stream: "one", on: route))
        XCTAssertEqual(state.previewText(on: route), "First words")
        XCTAssertNil(state.previewText(on: later))
        XCTAssertFalse(state.appendPreview(" stale", stream: "one", on: later))
        state.beginPreview("two", on: route)
        state.endPreview("one")
        XCTAssertFalse(state.appendPreview(" obsolete", stream: "one", on: route))
        XCTAssertTrue(state.appendPreview("New", stream: "two", on: route))
        XCTAssertTrue(state.apply(#"{"generation":"a","version":1,"delayed":false,"replies":[{"id":"x","text":"New reply"}]}"#, from: route, current: route))
        XCTAssertNil(state.previewText(on: route))
        XCTAssertFalse(state.appendPreview(" stale", stream: "two", on: route))
        XCTAssertEqual(state.captions(on: route, soundOff: true), ["New reply"])
        state.beginPreview("three", on: route)
        XCTAssertTrue(state.appendPreview("Private", stream: "three", on: route))
        state.restartTrack()
        XCTAssertNil(state.previewText(on: route))
        XCTAssertFalse(state.appendPreview("late", stream: "three", on: route))
    }
}

extension CallPlayoutTests {
    func testRejoinedWordsBelongToOneFreshReceiverAndClearOnCommit() {
        var state = CallPlayout()
        let route = CallPlayout.Route(call: UUID(), leg: "phone", sid: "new", generation: "b")
        let old = CallPlayout.Route(call: route.call, leg: "phone", sid: "old", generation: "a")
        let words = #"{"generation":"b","version":2,"replies":[],"preview":"One two","delayed":false}"#
        XCTAssertFalse(state.apply(words, from: old, current: route))
        XCTAssertTrue(state.apply(words, from: route, current: route))
        XCTAssertNil(state.previewText(on: old))
        XCTAssertEqual(state.previewText(on: route), "One two")
        XCTAssertTrue(state.lines.isEmpty)
        XCTAssertTrue(state.apply(#"{"generation":"b","version":3,"replies":[{"id":"1","text":"One two."}],"delayed":false}"#, from: route, current: route))
        XCTAssertFalse(state.apply(words, from: route, current: route))
        XCTAssertNil(state.previewText(on: route))
        XCTAssertEqual(state.lines, ["One two."])
    }

    func testRejoinedWordsDoNotReturnOnAnotherInterruption() {
        var state = CallPlayout()
        let route = CallPlayout.Route(call: UUID(), leg: "phone", sid: "new", generation: "b")
        XCTAssertTrue(state.apply(#"{"generation":"b","version":2,"replies":[],"preview":"One","delayed":false}"#, from: route, current: route))
        state.beginReconnect()
        XCTAssertNil(state.previewText(on: route))
        state.finishReconnect(on: route)
        XCTAssertNil(state.previewText(on: route))
    }
}

extension CallPlayoutTests {
    func testReplacementNeedsTwoFreshSamplesOnOneReceiver() {
        var state = CallPlayout()
        func sample(_ count: UInt64, _ time: Double, _ arrival: Double, _ id: String = "A", age: Double = 5) -> Bool {
            state.confirmReplacement(count, stream: id, now: time, lastPacketMS: arrival, reportMS: arrival + age)
        }
        XCTAssertFalse(sample(1, 0, 1000))
        state.restartTrack()
        XCTAssertFalse(sample(1, 0, 1000))
        XCTAssertFalse(sample(1, 0.2, 1000))
        XCTAssertFalse(sample(7, 0.22, 1180, "B"))
        XCTAssertFalse(sample(8, 0.23, 1190, "B"))
        XCTAssertTrue(sample(9, 0.42, 1370, "B"))
        XCTAssertFalse(state.waitingForMedia)
        XCTAssertFalse(sample(11, 0.7, 1600, "B"))
    }

    func testReplacementRejectsStaleStatisticsAndLateReconnectCallbacks() {
        for age in [-1.0, 251.0, Double.infinity, Double.nan] {
            var state = CallPlayout()
            state.restartTrack()
            XCTAssertFalse(state.confirmReplacement(1, stream: "A", now: 0, lastPacketMS: 1000, reportMS: 1010))
            XCTAssertFalse(state.confirmReplacement(2, stream: "A", now: 0.2, lastPacketMS: 1200, reportMS: 1200 + age))
            XCTAssertFalse(state.confirmReplacement(3, stream: "A", now: 0.4, lastPacketMS: 1400, reportMS: 1410))
            state.beginReconnect()
            XCTAssertFalse(state.confirmReplacement(4, stream: "A", now: 0.6, lastPacketMS: 1600, reportMS: 1601))
            XCTAssertTrue(state.waitingForMedia)
        }
    }

    func testNoProofFromPacketBurstResetOrSuspendedReceiver() {
        for (elapsed, arrival, count) in [(0.01, 1200.0, 20), (0.20, 1010, 5), (0.21, 1550, 7),
                                          (0.8, 1780, 8), (0.2, 1200, 2), (0.2, 900, 5)] {
            var state = CallPlayout()
            state.restartTrack()
            XCTAssertFalse(state.confirmReplacement(3, stream: "A", now: 0, lastPacketMS: 1000, reportMS: 1001))
            XCTAssertFalse(state.confirmReplacement(UInt64(count), stream: "A", now: elapsed,
                                                    lastPacketMS: arrival, reportMS: arrival + 5))
            XCTAssertTrue(state.waitingForMedia)
        }
    }

    func testSameWordsStillCommitAndCannotRegressToLive() {
        var state = CallPlayout()
        let route = CallPlayout.Route(call: UUID(), leg: "voice", sid: "track", generation: "b")
        let live = #"{"generation":"b","version":2,"replies":[],"preview":"Same words","delayed":false}"#
        XCTAssertTrue(state.apply(live, from: route, current: route))
        XCTAssertEqual(state.previewText(on: route), "Same words")
        XCTAssertTrue(state.apply(#"{"generation":"b","version":3,"replies":[{"id":"1","text":"Same words"}],"delayed":false}"#, from: route, current: route))
        XCTAssertFalse(state.apply(live, from: route, current: route))
        XCTAssertNil(state.previewText(on: route))
        XCTAssertEqual(state.lines, ["Same words"])
    }
}

extension CallPlayoutTests {
    func testDiscontinuousTransmissionNeedsFreshProofAfterCachedPacket() {
        var state = CallPlayout()
        state.restartTrack()
        XCTAssertFalse(state.confirmReplacement(2, stream: "A", now: 0, lastPacketMS: 1000, reportMS: 1041))
        XCTAssertFalse(state.confirmReplacement(2, stream: "A", now: 0.29, lastPacketMS: 1000, reportMS: 1330))
        XCTAssertTrue(state.waitingForMedia)
        XCTAssertTrue(state.confirmReplacement(3, stream: "A", now: 0.36, lastPacketMS: 1375, reportMS: 1403))
    }
}

extension CallPlayoutTests {
    func testQuickReconnectChecksCurrentReceiverImmediately() {
        let route = CallPlayout.Route(call: UUID(), leg: "native", sid: "a", generation: "x")
        var state = CallPlayout()
        state.sample(20, now: 1, stream: "one", lastPacketMS: 1000)
        state.beginReconnect(on: route)
        state.finishReconnect(on: route, quick: true)
        XCTAssertTrue(state.needsReplacementProof)
        XCTAssertFalse(state.confirmReplacement(20, stream: "one", now: 1.4, lastPacketMS: 1000, reportMS: 1400))
        XCTAssertFalse(state.confirmReplacement(22, stream: "one", now: 1.6, lastPacketMS: 1590, reportMS: 1600))
        XCTAssertTrue(state.confirmReplacement(23, stream: "one", now: 1.8, lastPacketMS: 1790, reportMS: 1800))
        XCTAssertTrue(state.canPlay(now: 1.8))
    }

    func testBurstThenDiscontinuousTransmissionPreservesFreshBaseline() {
        var state = CallPlayout()
        state.restartTrack()
        for (i, last, now) in [(1, 1000, 1020), (2, 1020, 1090), (2, 1020, 1340), (2, 1020, 1400)] {
            XCTAssertFalse(state.confirmReplacement(UInt64(i), stream: "A", now: Double(now)/1000,
                                                   lastPacketMS: Double(last), reportMS: Double(now)))
        }
        XCTAssertTrue(state.confirmReplacement(4, stream: "A", now: 1.45, lastPacketMS: 1440, reportMS: 1450))
    }

    func testCounterRollbackInsideBurstNeedsANewBaseline() {
        var state = CallPlayout()
        state.restartTrack()
        XCTAssertFalse(state.confirmReplacement(1, stream: "A", now: 1, lastPacketMS: 1000, reportMS: 1020))
        XCTAssertFalse(state.confirmReplacement(7, stream: "A", now: 1.05, lastPacketMS: 1040, reportMS: 1050))
        XCTAssertFalse(state.confirmReplacement(3, stream: "A", now: 1.20, lastPacketMS: 1190, reportMS: 1200))
        XCTAssertTrue(state.waitingForMedia)
    }
}

extension CallReadinessTests {
    func testOnlyOneRetryBeforePublicationAndNoneAfterEnd() {
        let id = UUID()
        var first = CallReadiness(id)
        XCTAssertFalse(first.retryTimedOutJoin(UUID()))
        XCTAssertTrue(first.retryTimedOutJoin(id))
        XCTAssertFalse(first.retryTimedOutJoin(id))
        first.roomConnected(id)
        first.audioActive(true, for: id)
        XCTAssertTrue(first.beginPublishing(id))
        XCTAssertFalse(first.beginPublishing(id))
        var connected = CallReadiness(id)
        connected.roomConnected(id)
        XCTAssertFalse(connected.retryTimedOutJoin(id))
        var ended = CallReadiness(id)
        ended.end()
        XCTAssertFalse(ended.retryTimedOutJoin(id))
    }
}
