import LightCore
import XCTest

final class SoundOutputTests: XCTestCase {
    func testACallStartsAloud() {
        var sound = SoundOutput()
        XCTAssertTrue(sound.moved(to: .ear, name: "Receiver", chosen: false))
        XCTAssertFalse(sound.moved(to: .loud, name: "Speaker", chosen: true))
        XCTAssertEqual(sound.place, .loud)
    }

    func testTheIPhoneChosenInTheListStaysChosen() {
        var sound = SoundOutput()
        XCTAssertFalse(sound.moved(to: .ear, name: "Receiver", chosen: true))
        XCTAssertTrue(sound.atEar)
        var next = SoundOutput(atEar: sound.atEar)  // (the next call)
        XCTAssertFalse(next.moved(to: .ear, name: "Receiver", chosen: false))
        XCTAssertFalse(next.moved(to: .loud, name: "Speaker", chosen: true))
        XCTAssertFalse(next.atEar)
    }

    func testHeadphonesAreLeftAloneAndTheSpeakerComesBackWithoutThem() {
        var sound = SoundOutput()
        XCTAssertFalse(sound.moved(to: .headphones, name: "AirPods Pro", chosen: false))
        XCTAssertEqual(sound.name, "AirPods Pro")
        XCTAssertFalse(sound.moved(to: .headphones, name: "AirPods Pro", chosen: true))
        XCTAssertFalse(sound.atEar)
        XCTAssertTrue(sound.moved(to: .ear, name: "Receiver", chosen: false))
    }

    func testHeadphonesGoneAfterTheIPhoneWasChosen() {
        var sound = SoundOutput(atEar: true)
        XCTAssertFalse(sound.moved(to: .car, name: "Car", chosen: false))
        XCTAssertFalse(sound.moved(to: .ear, name: "Receiver", chosen: false))
    }
}
