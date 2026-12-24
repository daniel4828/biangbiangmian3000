// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "BiangbiangQuick",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "biangbiang-quick", targets: ["BiangbiangQuick"]),
    ],
    targets: [
        // Reine Regeln ohne Oberfläche, damit sie sich testen lassen.
        .target(name: "BiangKit", path: "Sources/BiangKit"),
        .executableTarget(name: "BiangbiangQuick", dependencies: ["BiangKit"], path: "Sources/BiangbiangQuick"),
        .testTarget(name: "BiangKitTests", dependencies: ["BiangKit"], path: "Tests/BiangKitTests"),
    ]
)
