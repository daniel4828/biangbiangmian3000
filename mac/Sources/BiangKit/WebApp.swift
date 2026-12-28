import Foundation

/// Web-App, die ein Chromium-Browser (Vivaldi, Chrome …) unter `~/Applications` für diesen Server installiert hat (#1996).
public func installedWebApp(base: URL, folder: URL? = nil) -> URL? {
    let fm = FileManager.default
    let root = folder ?? fm.homeDirectoryForCurrentUser.appendingPathComponent("Applications")
    let entries = (try? fm.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []
    // Die Browser legen je einen Ordner an („Vivaldi Apps.localized“).
    let apps = entries.flatMap { $0.pathExtension == "app" ? [$0]
        : (try? fm.contentsOfDirectory(at: $0, includingPropertiesForKeys: nil)) ?? [] }
    for app in apps where app.pathExtension == "app" {
        guard let data = try? Data(contentsOf: app.appendingPathComponent("Contents/Info.plist")),
              let info = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any],
              let start = (info["CrAppModeShortcutURL"] as? String).flatMap(URL.init(string:)),
              start.scheme == base.scheme, start.host() == base.host(), start.port == base.port else { continue }
        return app
    }
    return nil
}
