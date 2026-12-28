// Gemeinsame Hintergrundfarbe aller Menüleisten-Apps (#1991, app-standards/design.md).
import AppKit

enum Look {
    /// Helles Himmelblau, nachts dunkelblau. Dieselben Werte wie --bg in translate.html und quick.html.
    static let sky = NSColor(name: nil) { appearance in
        appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            ? NSColor(srgbRed: 0x14 / 255, green: 0x28 / 255, blue: 0x3A / 255, alpha: 1)
            : NSColor(srgbRed: 0xDC / 255, green: 0xF0 / 255, blue: 0xFD / 255, alpha: 1)
    }
}
