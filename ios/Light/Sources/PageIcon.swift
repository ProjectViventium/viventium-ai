import LightCore
import SwiftUI

/// The icons of the page's own bar, drawn from the same set's 24-point outlines (Lucide, ISC licence, as the page's:
/// docs/dependencies.csv), so nothing changes shape when the native bar takes the page bar's place.
enum PageIcon: Shape {
    case settings, microphone, microphoneOff, speaker, speakerOff, waiting, clip, smile
    case iphone, loudspeaker, headphones, car, elsewhere

    init(_ place: SoundOutput.Place) {
        self = switch place {
        case .ear: .iphone
        case .loud: .loudspeaker
        case .headphones: .headphones
        case .car: .car
        case .other: .elsewhere
        }
    }

    @MainActor var shown: some View {
        drawn(20).frame(width: 44, height: 44).contentShape(Rectangle())
    }

    @MainActor func drawn(_ side: CGFloat) -> some View {
        stroke(style: StrokeStyle(lineWidth: side / 12, lineCap: .round, lineJoin: .round))
            .frame(width: side, height: side).accessibilityHidden(true)
    }

    func path(in rect: CGRect) -> Path {
        var p = Path()
        func line(_ x: CGFloat, _ y: CGFloat, _ x2: CGFloat, _ y2: CGFloat) {
            p.move(to: CGPoint(x: x, y: y))
            p.addLine(to: CGPoint(x: x2, y: y2))
        }
        // (angles grow clockwise on screen; a turn from a larger to a smaller one goes the other way)
        func turn(_ x: CGFloat, _ y: CGFloat, _ radius: CGFloat, _ from: Double, _ to: Double) {
            p.addArc(center: CGPoint(x: x, y: y), radius: radius, startAngle: .degrees(from), endAngle: .degrees(to), clockwise: to < from)
        }
        func corner(_ x: CGFloat, _ y: CGFloat, _ x2: CGFloat, _ y2: CGFloat, _ radius: CGFloat) {
            p.addArc(tangent1End: CGPoint(x: x, y: y), tangent2End: CGPoint(x: x2, y: y2), radius: radius)
        }
        switch self {
        case .settings:
            line(14, 17, 5, 17)
            line(19, 7, 10, 7)
            p.addEllipse(in: CGRect(x: 14, y: 14, width: 6, height: 6))
            p.addEllipse(in: CGRect(x: 4, y: 4, width: 6, height: 6))
        case .clip:
            line(16, 6, 7.586, 14.586)
            turn(9, 16, 2, 225, 45)
            p.addLine(to: CGPoint(x: 18.829, y: 8.829))
            turn(16, 6, 4, 45, -135)
            p.addLine(to: CGPoint(x: 4.793, y: 11.723))
            turn(9.035, 15.965, 6, 225, 45)
            p.addLine(to: CGPoint(x: 21.657, y: 11.657))
        case .smile:
            p.addEllipse(in: CGRect(x: 2, y: 2, width: 20, height: 20))
            p.move(to: CGPoint(x: 8, y: 14))
            p.addCurve(to: CGPoint(x: 12, y: 16), control1: CGPoint(x: 8, y: 14), control2: CGPoint(x: 9.5, y: 16))
            p.addCurve(to: CGPoint(x: 16, y: 14), control1: CGPoint(x: 14.5, y: 16), control2: CGPoint(x: 16, y: 14))
            line(9, 9, 9.01, 9)
            line(15, 9, 15.01, 9)
        case .microphone:
            line(12, 19, 12, 22)
            line(19, 10, 19, 12)
            turn(12, 12, 7, 0, 180)
            p.addLine(to: CGPoint(x: 5, y: 10))
            p.addRoundedRect(in: CGRect(x: 9, y: 2, width: 6, height: 13), cornerSize: CGSize(width: 3, height: 3))
        case .microphoneOff:
            line(12, 19, 12, 22)
            line(15, 9.34, 15, 5)
            turn(12, 5, 3, 0, -153.7)
            p.move(to: CGPoint(x: 16.95, y: 16.95))
            turn(12, 12, 7, 45, 180)
            p.addLine(to: CGPoint(x: 5, y: 10))
            p.move(to: CGPoint(x: 18.89, y: 13.23))
            turn(12, 12, 7, 10.1, 0)
            p.addLine(to: CGPoint(x: 19, y: 10))
            line(2, 2, 22, 22)
            line(9, 9, 9, 12)
            turn(12, 12, 3, 180, 45)
        case .speaker, .speakerOff:
            p.move(to: CGPoint(x: 11, y: 12))
            corner(11, 3, 6, 8, 0.705)
            corner(6, 8, 2, 8, 1.4)
            corner(2, 8, 2, 16, 1)
            corner(2, 16, 6, 16, 1)
            corner(6, 16, 11, 21, 1.4)
            corner(11, 21, 11, 12, 0.705)
            p.closeSubpath()
            if self == .speaker {
                p.move(to: CGPoint(x: 16, y: 9))
                turn(12, 12, 5, -36.87, 36.87)
                p.move(to: CGPoint(x: 19.364, y: 5.636))
                turn(13, 12, 9, -45, 45)
            } else {
                line(22, 9, 16, 15)
                line(16, 9, 22, 15)
            }
        case .waiting:
            line(12, 2, 12, 6)
            line(16.2, 7.8, 19.1, 4.9)
            line(18, 12, 22, 12)
            line(16.2, 16.2, 19.1, 19.1)
            line(12, 18, 12, 22)
            line(4.9, 19.1, 7.8, 16.2)
            line(2, 12, 6, 12)
            line(4.9, 4.9, 7.8, 7.8)
        case .iphone:
            p.addRoundedRect(in: CGRect(x: 5, y: 2, width: 14, height: 20), cornerSize: CGSize(width: 2, height: 2))
            line(12, 18, 12.01, 18)
        case .loudspeaker:
            p.addRoundedRect(in: CGRect(x: 4, y: 2, width: 16, height: 20), cornerSize: CGSize(width: 2, height: 2))
            line(12, 6, 12.01, 6)
            p.addEllipse(in: CGRect(x: 8, y: 10, width: 8, height: 8))
            line(12, 14, 12.01, 14)
        case .headphones:
            p.move(to: CGPoint(x: 3, y: 14))
            corner(8, 14, 8, 21, 2)
            corner(8, 21, 3, 21, 2)
            corner(3, 21, 3, 12, 2)
            p.addLine(to: CGPoint(x: 3, y: 12))
            turn(12, 12, 9, 180, 360)
            corner(21, 21, 16, 21, 2)
            corner(16, 21, 16, 14, 2)
            corner(16, 14, 21, 14, 2)
            p.addLine(to: CGPoint(x: 21, y: 14))
        case .car:
            p.move(to: CGPoint(x: 19, y: 17))
            corner(22, 17, 22, 13, 1)
            corner(22, 11.3, 18.5, 10, 2)
            p.addLine(to: CGPoint(x: 16, y: 10))
            corner(13.4, 6, 11, 6, 2.2)
            corner(5.6, 6, 3.4, 10, 2)
            corner(2, 12, 2, 17, 3)
            corner(2, 17, 5, 17, 1)
            p.addLine(to: CGPoint(x: 5, y: 17))
            p.addEllipse(in: CGRect(x: 5, y: 15, width: 4, height: 4))
            line(9, 17, 15, 17)
            p.addEllipse(in: CGRect(x: 15, y: 15, width: 4, height: 4))
        case .elsewhere:
            p.move(to: CGPoint(x: 5, y: 17))
            corner(2, 17, 2, 3, 2)
            corner(2, 3, 22, 3, 2)
            corner(22, 3, 22, 17, 2)
            corner(22, 17, 19, 17, 2)
            p.addLine(to: CGPoint(x: 19, y: 17))
            p.move(to: CGPoint(x: 12, y: 15))
            p.addLine(to: CGPoint(x: 17, y: 21))
            p.addLine(to: CGPoint(x: 7, y: 21))
            p.closeSubpath()
        }
        return p.applying(CGAffineTransform(scaleX: rect.width / 24, y: rect.height / 24).concatenating(.init(translationX: rect.minX, y: rect.minY)))
    }
}
