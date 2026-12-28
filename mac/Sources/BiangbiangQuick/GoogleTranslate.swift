// Direkte Anfrage an Google Translate vom Mac aus (#1933). Schlägt sie fehl, geht die Seite über den Server.
import Foundation

enum GoogleTranslate {
    struct Failure: LocalizedError {
        let errorDescription: String?
    }

    /// Derselbe User-Agent wie _BROWSER_UA in translator.py.
    private static let userAgent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        + "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.timeoutIntervalForResource = 8
        // Ohne System-Proxy: Antwortet die automatische Proxy-Suche (WPAD) im WLAN nicht, hinge sonst jede
        // Anfrage daran (#1965). Braucht ein Netz den Proxy, geht die Seite über den Server.
        config.connectionProxyDictionary = [:]
        return URLSession(configuration: config)
    }()

    /// Nach „429“ fragt die App Google eine Weile nicht mehr: Die Antwort bliebe dieselbe (#1991).
    @MainActor private static var blockedUntil = Date.distantPast

    @MainActor
    static func translate(_ text: String, source: String, target: String) async throws -> (text: String, detected: String?) {
        guard Date() > blockedUntil else { throw Failure(errorDescription: "Google lehnt Anfragen gerade ab") }
        func code(_ value: String) -> String { value == "zh" ? "zh-CN" : value }
        var components = URLComponents(string: "https://translate.googleapis.com/translate_a/single")
        components?.queryItems = [
            URLQueryItem(name: "client", value: "gtx"),
            URLQueryItem(name: "sl", value: code(source)),
            URLQueryItem(name: "tl", value: code(target)),
            URLQueryItem(name: "dt", value: "t"),
        ]
        let allowed = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        guard let url = components?.url, let encoded = text.addingPercentEncoding(withAllowedCharacters: allowed) else {
            throw Failure(errorDescription: "Anfrage an Google ließ sich nicht bauen")
        }
        var request = URLRequest(url: url, timeoutInterval: 8)
        request.httpMethod = "POST"
        request.httpBody = Data("q=\(encoded)".utf8)
        request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        request.setValue(userAgent, forHTTPHeaderField: "User-Agent")

        let (data, response) = try await session.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        if status == 429 || status == 403 { blockedUntil = Date().addingTimeInterval(900) }
        guard status == 200 else { throw Failure(errorDescription: "Google antwortet mit HTTP \(status)") }
        guard let root = try JSONSerialization.jsonObject(with: data) as? [Any], let segments = root.first as? [Any] else {
            throw Failure(errorDescription: "Unerwartete Antwort von Google")
        }
        let translated = segments.compactMap { ($0 as? [Any])?.first as? String }.joined()
        guard !translated.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw Failure(errorDescription: "Leere Übersetzung von Google")
        }
        return (translated, root.count > 2 ? root[2] as? String : nil)
    }
}
