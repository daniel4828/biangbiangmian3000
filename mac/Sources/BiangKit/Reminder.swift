// Erinnerung an fällige Karten; dieselben Regeln wie Reminder.kt der Android-App.
import Foundation

/// Antwort von GET /api/review/due-status.
public struct DueStatus: Decodable, Equatable, Sendable {
    public let dueNow: Int
    public let laterToday: Int
    public let otherDue: Int
    public let ready: Bool
    public let day: String

    public var total: Int { dueNow + otherDue }

    enum CodingKeys: String, CodingKey {
        case dueNow = "due_now"
        case laterToday = "later_today"
        case otherDue = "other_due"
        case ready
        case day
    }

    public init(dueNow: Int, laterToday: Int, otherDue: Int, ready: Bool, day: String) {
        self.dueNow = dueNow
        self.laterToday = laterToday
        self.otherDue = otherDue
        self.ready = ready
        self.day = day
    }
}

/// Anki-Tage, an denen die jeweilige Erinnerung schon gezeigt wurde.
public struct Notified: Equatable, Sendable {
    public let leftoverDay: String?
    public let dailyDay: String?

    public init(leftoverDay: String?, dailyDay: String?) {
        self.leftoverDay = leftoverDay
        self.dailyDay = dailyDay
    }
}

/// clear entfernt eine gezeigte Erinnerung: Es ist nichts mehr zu tun.
public enum Decision: Equatable, Sendable {
    case nothing, leftover, daily, clear
}

public func decide(_ status: DueStatus, hour: Int, notified: Notified) -> Decision {
    if status.total == 0 { return .clear }
    if status.ready && notified.leftoverDay != status.day && (8...22).contains(hour) { return .leftover }
    if !status.ready && status.otherDue > 0 && notified.dailyDay != status.day && (17...22).contains(hour) {
        return .daily
    }
    return .nothing
}
