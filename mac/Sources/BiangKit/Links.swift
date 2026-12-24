// Wohin ein Link führt: in der App bleiben, in einer anderen App öffnen oder verwerfen.
import Foundation

public enum LinkAction: Equatable, Sendable {
    case inApp, external, block
}

private let externalSchemes: Set<String> = ["mailto", "tel", "sms", "spotify"]

public func classify(_ url: URL, base: URL) -> LinkAction {
    guard let scheme = url.scheme?.lowercased() else { return .block }
    switch scheme {
    case "http", "https":
        guard scheme == base.scheme?.lowercased(),
              let host = url.host?.lowercased(), host == base.host?.lowercased(),
              port(url, scheme) == port(base, scheme) else { return .external }
        return .inApp
    case "about", "blob", "data":
        return .inApp
    default:
        return externalSchemes.contains(scheme) ? .external : .block
    }
}

private func port(_ url: URL, _ scheme: String) -> Int {
    url.port ?? (scheme == "https" ? 443 : 80)
}
