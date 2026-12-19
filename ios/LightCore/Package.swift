// swift-tools-version: 5.9
// The app's own rules that need no phone (which root it trusts, which call it takes from the page): a package of its
// own so its tests run on a Mac with `swift test`, with no Simulator. The app (ios/Light) links it.
import PackageDescription

let package = Package(
    name: "LightCore",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [.library(name: "LightCore", targets: ["LightCore"])],
    targets: [
        .target(name: "LightCore"),
        .testTarget(name: "LightCoreTests", dependencies: ["LightCore"]),
    ]
)
