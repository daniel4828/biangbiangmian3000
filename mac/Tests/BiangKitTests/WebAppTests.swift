import XCTest
@testable import BiangKit

final class WebAppTests: XCTestCase {
    func testFindsInstalledWebApp() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? fm.removeItem(at: root) }
        for (name, url) in [("Other", "https://other.example/"), ("Biang", "https://biang.example/")] {
            let contents = root.appendingPathComponent("Vivaldi Apps.localized/\(name).app/Contents")
            try fm.createDirectory(at: contents, withIntermediateDirectories: true)
            try PropertyListSerialization.data(fromPropertyList: ["CrAppModeShortcutURL": url], format: .xml, options: 0)
                .write(to: contents.appendingPathComponent("Info.plist"))
        }
        XCTAssertEqual(installedWebApp(base: URL(string: "https://biang.example")!, folder: root)?.lastPathComponent, "Biang.app")
        XCTAssertNil(installedWebApp(base: URL(string: "http://127.0.0.1:8000")!, folder: root))
    }
}
