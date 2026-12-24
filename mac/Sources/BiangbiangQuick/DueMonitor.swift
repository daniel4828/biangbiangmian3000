// Fragt regelmäßig die fälligen Karten ab (Zähler und Erinnerung) mit dem Login-Cookie der Web-Ansichten.
import AppKit
import BiangKit
@preconcurrency import UserNotifications
import WebKit

/// Im Statusmenü umschaltbar. Standard: beides an.
enum DueSettings {
    static let showCountKey = "showDueCount"
    static let remindKey = "dueReminder"

    static var showCount: Bool {
        get { UserDefaults.standard.object(forKey: showCountKey) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: showCountKey) }
    }
    static var remind: Bool {
        get { UserDefaults.standard.object(forKey: remindKey) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: remindKey) }
    }
}

@MainActor
final class DueMonitor: NSObject, UNUserNotificationCenterDelegate {
    private static let notificationID = "due"
    private static let leftoverDayKey = "leftoverDay"
    private static let dailyDayKey = "dailyDay"

    /// nil = unbekannt oder nicht angemeldet.
    private(set) var status: DueStatus?
    var onChange: ((DueStatus?) -> Void)?
    /// Klick auf eine Mitteilung.
    var onOpen: (() -> Void)?

    private var running = false
    private var askedPermission = false
    private var timer: Timer?

    private let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.timeoutIntervalForResource = 15
        return URLSession(configuration: config)
    }()

    /// Ohne App-Bündel (CI startet das bloße Programm) stürzt UNUserNotificationCenter ab.
    private var center: UNUserNotificationCenter? {
        Bundle.main.bundleIdentifier == nil ? nil : UNUserNotificationCenter.current()
    }

    func start() {
        center?.delegate = self
        timer = Timer.scheduledTimer(withTimeInterval: 15 * 60, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        }
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                // Nach dem Aufwachen braucht das Netz einen Moment.
                _ = Task { [weak self] in
                    try? await Task.sleep(nanoseconds: 10_000_000_000)
                    self?.refresh()
                }
            }
        }
        refresh()
    }

    func refresh() {
        guard !running else { return }
        running = true
        Task {
            defer { running = false }
            await fetch()
        }
    }

    /// Alter Zählerstand gehört zum alten Server.
    func serverChanged() {
        status = nil
        onChange?(nil)
        refresh()
    }

    func clearNotifications() {
        center?.removeDeliveredNotifications(withIdentifiers: [Self.notificationID])
    }

    private func fetch() async {
        let base = ServerSettings.base
        guard let url = URL(string: base + "/api/review/due-status") else {
            NSLog("Fällige Karten: ungültige Server-Adresse")
            return
        }
        var request = URLRequest(url: url, timeoutInterval: 15)
        request.httpShouldHandleCookies = false
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies()
        let matching = cookies.filter { Self.matches($0, url) }
        if let header = HTTPCookie.requestHeaderFields(with: matching)["Cookie"] {
            request.setValue(header, forHTTPHeaderField: "Cookie")
        }
        do {
            let (data, response) = try await session.data(for: request)
            // Inzwischen andere Adresse eingestellt: Antwort verwerfen.
            guard base == ServerSettings.base else { return }
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            if code == 401 {
                status = nil
                onChange?(nil)
                return
            }
            guard code == 200 else {
                NSLog("Fällige Karten: HTTP %ld", code)
                return
            }
            let decoded = try JSONDecoder().decode(DueStatus.self, from: data)
            status = decoded
            onChange?(decoded)
            askPermission()
            await remind(decoded)
        } catch {
            NSLog("Fällige Karten: %@", error.localizedDescription)
        }
    }

    private static func matches(_ cookie: HTTPCookie, _ url: URL) -> Bool {
        guard let host = url.host?.lowercased(), cookie.path == "/" else { return false }
        if cookie.isSecure && url.scheme?.lowercased() != "https" { return false }
        if let expires = cookie.expiresDate, expires < Date() { return false }
        let domain = cookie.domain.lowercased()
        if domain.hasPrefix(".") {
            return host == String(domain.dropFirst()) || host.hasSuffix(domain)
        }
        return host == domain
    }

    // MARK: Mitteilungen

    private func askPermission() {
        guard !askedPermission, let center else { return }
        askedPermission = true
        // Eigener Task: Die Antwort kann lange auf sich warten lassen.
        Task {
            guard await center.notificationSettings().authorizationStatus == .notDetermined else { return }
            do {
                _ = try await center.requestAuthorization(options: [.alert, .sound, .badge])
                // Das Dock zeigt die Zahl erst mit Erlaubnis; danach neu setzen.
                onChange?(status)
            } catch {
                NSLog("Mitteilungen nicht erlaubt: %@", error.localizedDescription)
            }
        }
    }

    private func remind(_ status: DueStatus) async {
        guard DueSettings.remind, !NSApp.isActive, let center else { return }
        var calendar = Calendar(identifier: .gregorian)
        if let berlin = TimeZone(identifier: "Europe/Berlin") { calendar.timeZone = berlin }
        let defaults = UserDefaults.standard
        let notified = Notified(leftoverDay: defaults.string(forKey: Self.leftoverDayKey),
                                dailyDay: defaults.string(forKey: Self.dailyDayKey))
        let content = UNMutableNotificationContent()
        let dayKey: String
        switch decide(status, hour: calendar.component(.hour, from: Date()), notified: notified) {
        case .leftover:
            dayKey = Self.leftoverDayKey
            content.title = "Letzte Karten für heute"
            content.body = status.dueNow == 1 ? "1 Karte ist jetzt fällig" : "\(status.dueNow) Karten sind jetzt fällig"
        case .daily:
            dayKey = Self.dailyDayKey
            content.title = "Fällige Karten"
            content.body = status.total == 1 ? "1 Karte wartet" : "\(status.total) Karten warten"
        case .clear:
            clearNotifications()
            return
        case .nothing:
            return
        }
        content.sound = .default
        // Ohne Erlaubnis bleibt der Tag unmarkiert.
        let permission = await center.notificationSettings().authorizationStatus
        guard permission == .authorized || permission == .provisional else { return }
        do {
            try await center.add(UNNotificationRequest(identifier: Self.notificationID, content: content, trigger: nil))
            defaults.set(status.day, forKey: dayKey)
        } catch {
            NSLog("Mitteilung fehlgeschlagen: %@", error.localizedDescription)
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            willPresent notification: UNNotification,
                                            withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            didReceive response: UNNotificationResponse,
                                            withCompletionHandler completionHandler: @escaping () -> Void) {
        Task { @MainActor in self.onOpen?() }
        completionHandler()
    }
}
