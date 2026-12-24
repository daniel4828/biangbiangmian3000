import BiangKit
import XCTest

final class ReminderTests: XCTestCase {
    private let none = Notified(leftoverDay: nil, dailyDay: nil)
    private let today = "2026-12-24"

    private func status(dueNow: Int = 0, otherDue: Int = 0, ready: Bool = false) -> DueStatus {
        DueStatus(dueNow: dueNow, laterToday: 0, otherDue: otherDue, ready: ready, day: today)
    }

    func testTotal() {
        XCTAssertEqual(status(dueNow: 2, otherDue: 3).total, 5)
    }

    func testNothingDueClears() {
        XCTAssertEqual(decide(status(), hour: 12, notified: none), .clear)
        XCTAssertEqual(decide(status(ready: true), hour: 3, notified: none), .clear)
    }

    func testLeftoverHours() {
        let ready = status(dueNow: 3, ready: true)
        XCTAssertEqual(decide(ready, hour: 7, notified: none), .nothing)
        XCTAssertEqual(decide(ready, hour: 8, notified: none), .leftover)
        XCTAssertEqual(decide(ready, hour: 22, notified: none), .leftover)
        XCTAssertEqual(decide(ready, hour: 23, notified: none), .nothing)
    }

    func testDailyHours() {
        let other = status(otherDue: 4)
        XCTAssertEqual(decide(other, hour: 16, notified: none), .nothing)
        XCTAssertEqual(decide(other, hour: 17, notified: none), .daily)
        XCTAssertEqual(decide(other, hour: 22, notified: none), .daily)
        XCTAssertEqual(decide(other, hour: 23, notified: none), .nothing)
    }

    func testDailyNeedsOtherDueAndNotReady() {
        XCTAssertEqual(decide(status(dueNow: 2), hour: 18, notified: none), .nothing)
        XCTAssertEqual(decide(status(otherDue: 2, ready: true), hour: 18, notified: Notified(leftoverDay: today, dailyDay: nil)), .nothing)
    }

    func testOncePerDay() {
        let ready = status(dueNow: 3, ready: true)
        XCTAssertEqual(decide(ready, hour: 12, notified: Notified(leftoverDay: today, dailyDay: nil)), .nothing)
        XCTAssertEqual(decide(ready, hour: 12, notified: Notified(leftoverDay: "2026-12-23", dailyDay: today)), .leftover)
        let other = status(otherDue: 4)
        XCTAssertEqual(decide(other, hour: 18, notified: Notified(leftoverDay: nil, dailyDay: today)), .nothing)
        XCTAssertEqual(decide(other, hour: 18, notified: Notified(leftoverDay: today, dailyDay: "2026-12-23")), .daily)
    }

    func testDecoding() throws {
        let json = #"{"due_now": 1, "later_today": 2, "other_due": 3, "ready": true, "day": "2026-12-24"}"#
        let decoded = try JSONDecoder().decode(DueStatus.self, from: Data(json.utf8))
        XCTAssertEqual(decoded, DueStatus(dueNow: 1, laterToday: 2, otherDue: 3, ready: true, day: today))
    }

    func testDecodingMissingFieldFails() {
        let json = #"{"due_now": 1}"#
        XCTAssertThrowsError(try JSONDecoder().decode(DueStatus.self, from: Data(json.utf8)))
    }
}
