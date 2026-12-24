import BiangKit
import XCTest

final class LinksTests: XCTestCase {
    private let base = URL(string: "https://example.com")!
    private let local = URL(string: "http://localhost:8000")!

    private func action(_ text: String, _ base: URL) -> LinkAction {
        classify(URL(string: text)!, base: base)
    }

    func testSameOrigin() {
        XCTAssertEqual(action("https://example.com/", base), .inApp)
        XCTAssertEqual(action("https://EXAMPLE.com/login?x=1", base), .inApp)
        XCTAssertEqual(action("https://example.com:443/a", base), .inApp)
    }

    func testOtherOrigin() {
        XCTAssertEqual(action("https://other.com/", base), .external)
        XCTAssertEqual(action("https://sub.example.com/", base), .external)
        XCTAssertEqual(action("http://example.com/", base), .external)
        XCTAssertEqual(action("https://example.com:8443/", base), .external)
    }

    func testLocalhost() {
        XCTAssertEqual(action("http://localhost:8000/quick", local), .inApp)
        XCTAssertEqual(action("http://localhost:8001/", local), .external)
        XCTAssertEqual(action("http://localhost/", local), .external)
        XCTAssertEqual(action("http://127.0.0.1:8000/", local), .external)
    }

    func testSchemes() {
        XCTAssertEqual(action("about:blank", base), .inApp)
        XCTAssertEqual(action("blob:https://example.com/abc", base), .inApp)
        XCTAssertEqual(action("data:text/plain,hi", base), .inApp)
        for link in ["mailto:a@example.com", "tel:+491", "sms:+491", "spotify:track:1"] {
            XCTAssertEqual(action(link, base), .external, link)
        }
        for link in ["file:///etc/hosts", "javascript:alert(1)", "foo:bar", "/relative"] {
            XCTAssertEqual(action(link, base), .block, link)
        }
    }
}
