// Markierten Text lesen (Bedienungshilfen, notfalls ⌘C) und das Symbol neben der Markierung (#1933).
import AppKit
import ApplicationServices
import Carbon.HIToolbox
import QuartzCore
import os

/// Nur Ergebnisse, nie der markierte Text. Lesen: log show --predicate 'category == "selection"'
private let logger = Logger(subsystem: "eu.danielschreiber.biangbiang.quick", category: "selection")

/// Kleines Fenster, das nie Tastaturfokus annimmt.
private final class IconPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// Ein Knopf der Leiste neben der Markierung; hellt sich unter der Maus auf.
private final class SegmentView: NSView {
    var onClick: (() -> Void)?
    var hovered = false { didSet { paint() } }

    init(frame: NSRect, label: String) {
        super.init(frame: frame)
        wantsLayer = true
        toolTip = label
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(label)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
                                       owner: self, userInfo: nil))
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) wird nicht benutzt") }

    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { onClick?() }
    override func mouseEntered(with event: NSEvent) { hovered = true }
    override func mouseExited(with event: NSEvent) { hovered = false }

    override func accessibilityPerformPress() -> Bool {
        onClick?()
        return true
    }

    private func paint() {
        var color: CGColor?
        if hovered {
            effectiveAppearance.performAsCurrentDrawingAppearance {
                color = NSColor.labelColor.withAlphaComponent(0.1).cgColor
            }
        }
        layer?.backgroundColor = color
    }
}

@MainActor
final class SelectionWatcher {
    enum Selection {
        case text(String)
        case empty
        case unknown
    }

    enum Action { case translate, today, tomorrow }

    /// Höhe der Leiste und Breite des Symbols.
    private static let iconSize: CGFloat = 26

    /// Wird mit dem markierten Text aufgerufen, wenn das Symbol, T oder T+1 angeklickt wurde.
    var onText: (@MainActor (String, Action) -> Void)?

    /// Symbol, T, T+1.
    private var segments: [SegmentView] = []

    private var mouseMonitor: Any?
    private var dismissMonitor: Any?
    private var downAt = NSPoint.zero
    private var check: Task<Void, Never>?
    private var timeout: Task<Void, Never>?
    /// Text zum sichtbaren Symbol; nil = erst beim Klick per ⌘C holen.
    private var iconText: String?
    private lazy var icon: NSPanel = makeIcon()
    private var iconShown = false
    private lazy var fader = PanelFader(icon)

    init() {
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.hideIcon() }
        }
    }

    // MARK: Berechtigung

    static var trusted: Bool { AXIsProcessTrusted() }

    /// Zeigt den System-Hinweis zu den Bedienungshilfen.
    static func requestPermission() {
        _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary)
    }

    // MARK: Markierung lesen

    static func selectedText() -> Selection {
        // Das eigene Fenster nicht über Bedienungshilfen fragen: Die Antwort bräuchte den hier blockierten Hauptthread.
        if NSWorkspace.shared.frontmostApplication?.processIdentifier == ProcessInfo.processInfo.processIdentifier {
            return .unknown
        }
        let system = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(system, 0.3)
        var focused: CFTypeRef?
        guard AXUIElementCopyAttributeValue(system, kAXFocusedUIElementAttribute as CFString, &focused) == .success,
              let focused, CFGetTypeID(focused) == AXUIElementGetTypeID() else { return .unknown }
        let element = focused as! AXUIElement
        AXUIElementSetMessagingTimeout(element, 0.3)
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXSelectedTextAttribute as CFString, &value) == .success,
              let text = value as? String else { return .unknown }
        return text.isEmpty ? .empty : .text(text)
    }

    /// Notlösung: ⌘C schicken, das Ergebnis lesen und die alte Zwischenablage wiederherstellen.
    static func copySelection() async -> String? {
        // Solange ⌥⇧ vom Kurzbefehl noch gedrückt ist, käme in manchen Apps ⌥⇧⌘C an.
        for _ in 0..<30 {
            guard !CGEventSource.flagsState(.combinedSessionState).isDisjoint(with: [.maskAlternate, .maskShift]) else { break }
            try? await Task.sleep(nanoseconds: 30_000_000)
        }
        let pasteboard = NSPasteboard.general
        let backup = (pasteboard.pasteboardItems ?? []).map { item -> NSPasteboardItem in
            let copy = NSPasteboardItem()
            for type in item.types {
                if let data = item.data(forType: type) { copy.setData(data, forType: type) }
            }
            return copy
        }
        let before = pasteboard.changeCount

        let source = CGEventSource(stateID: .privateState)
        for down in [true, false] {
            guard let event = CGEvent(keyboardEventSource: source, virtualKey: CGKeyCode(kVK_ANSI_C), keyDown: down) else {
                return nil
            }
            event.flags = .maskCommand
            event.post(tap: .cghidEventTap)
        }

        var text: String?
        for _ in 0..<20 {
            try? await Task.sleep(nanoseconds: 30_000_000)
            if pasteboard.changeCount != before, let value = pasteboard.string(forType: .string) {
                text = value
                break
            }
        }
        guard pasteboard.changeCount != before else {
            logger.notice("copy: clipboard unchanged")
            return nil
        }
        pasteboard.clearContents()
        if !backup.isEmpty, !pasteboard.writeObjects(backup) {
            NSLog("Zwischenablage konnte nicht wiederhergestellt werden")
        }
        guard let text, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        return text
    }

    // MARK: Symbol neben der Markierung

    /// Installiert oder entfernt die Mausüberwachung gemäß Einstellung.
    func update() {
        if TranslateSettings.selectionIcon {
            guard mouseMonitor == nil else { return }
            mouseMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .leftMouseUp]) { [weak self] event in
                let isDown = event.type == .leftMouseDown
                let clicks = event.clickCount
                MainActor.assumeIsolated { self?.mouse(isDown: isDown, clicks: clicks) }
            }
        } else {
            if let monitor = mouseMonitor { NSEvent.removeMonitor(monitor) }
            mouseMonitor = nil
            check?.cancel()
            hideIcon()
        }
    }

    private func mouse(isDown: Bool, clicks: Int) {
        let location = NSEvent.mouseLocation
        if isDown {
            downAt = location
            check?.cancel()
            return
        }
        guard hypot(location.x - downAt.x, location.y - downAt.y) > 5 || clicks >= 2 else { return }
        let overText = Self.mayBeOverText()
        check?.cancel()
        check = Task { [weak self] in
            // Kurz warten, bis die App ihre Markierung gesetzt hat.
            try? await Task.sleep(nanoseconds: 120_000_000)
            guard !Task.isCancelled else { return }
            guard Self.trusted else {
                logger.notice("icon: no accessibility permission")
                return
            }
            let app = NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? "?"
            switch Self.selectedText() {
            case .text(let text):
                let blank = text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                logger.notice("icon: \(app, privacy: .public) text, blank=\(blank, privacy: .public)")
                if !blank { self?.showIcon(at: location, text: text) }
            case .empty, .unknown:
                // Chromium und Electron (Vivaldi, Claude) melden oft „leer“, obwohl Text markiert ist (#1952).
                // Dann entscheidet der Mauszeiger, und der Text kommt erst beim Klick per ⌘C.
                logger.notice("icon: \(app, privacy: .public) no text, pointer over text=\(overText, privacy: .public)")
                if overText { self?.showIcon(at: location, text: nil) }
            }
        }
    }

    /// false bei Pfeil, Hand und Co. – dann wurde eher ein Fenster, Link oder Rollbalken bewegt.
    private static func mayBeOverText() -> Bool {
        guard let current = NSCursor.currentSystem else { return true }
        let others: [NSCursor] = [.arrow, .pointingHand, .openHand, .closedHand, .crosshair,
                                  .resizeLeftRight, .resizeUpDown, .operationNotAllowed, .dragCopy, .dragLink]
        return !others.contains { $0.image.size == current.image.size && $0.hotSpot == current.hotSpot }
    }

    private func makeIcon() -> NSPanel {
        let frame = NSRect(x: 0, y: 0, width: Self.iconSize, height: Self.iconSize)
        let panel = IconPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel],
                              backing: .buffered, defer: true)
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true

        let view = NSVisualEffectView(frame: frame)
        view.material = .menu
        view.state = .active
        view.wantsLayer = true
        view.layer?.cornerRadius = 7
        view.layer?.masksToBounds = true

        let symbol = SegmentView(frame: frame, label: "Übersetzen")
        let image = NSImageView(frame: frame.insetBy(dx: 4, dy: 4))
        image.image = NSImage(systemSymbolName: "character.bubble", accessibilityDescription: "Übersetzen")
        symbol.addSubview(image)

        let today = SegmentView(frame: NSRect(x: symbol.frame.maxX, y: 0, width: 26, height: Self.iconSize),
                                label: "Zu heute hinzufügen")
        addText("T", to: today)
        let tomorrow = SegmentView(frame: NSRect(x: today.frame.maxX, y: 0, width: 34, height: Self.iconSize),
                                   label: "Zu morgen hinzufügen")
        addText("T+1", to: tomorrow)

        segments = [symbol, today, tomorrow]
        for (segment, action) in zip(segments, [Action.translate, .today, .tomorrow]) {
            segment.onClick = { [weak self] in self?.clicked(action) }
            view.addSubview(segment)
        }
        panel.contentView = view
        return panel
    }

    private func addText(_ text: String, to segment: SegmentView) {
        let label = NSTextField(labelWithString: text)
        label.font = .systemFont(ofSize: 12, weight: .semibold)
        label.sizeToFit()
        label.setFrameOrigin(NSPoint(x: ((segment.bounds.width - label.frame.width) / 2).rounded(),
                                     y: ((segment.bounds.height - label.frame.height) / 2).rounded()))
        segment.addSubview(label)
    }

    private func showIcon(at point: NSPoint, text: String?) {
        hideIcon()
        let screen = NSScreen.screens.first { NSMouseInRect(point, $0.frame, false) } ?? NSScreen.main
        guard let visible = screen?.visibleFrame else { return }
        let panel = icon  // baut beim ersten Mal auch die Segmente
        let withAdd = TranslateSettings.selectionAdd
        for segment in segments.dropFirst() { segment.isHidden = !withAdd }
        let width = withAdd ? segments.last?.frame.maxX ?? Self.iconSize : Self.iconSize
        panel.setContentSize(NSSize(width: width, height: Self.iconSize))
        let x = min(max(point.x + 8, visible.minX), visible.maxX - width)
        // Rechts unter dem Mauszeiger; nur am unteren Bildschirmrand darüber.
        let below = point.y - 8 - Self.iconSize
        let y = min(below >= visible.minY ? below : point.y + 8, visible.maxY - Self.iconSize)
        iconText = text
        // Ein noch ausblendendes Symbol sofort schließen, damit es an neuer Stelle frisch erscheint.
        fader.hide(animated: false, duration: 0)
        icon.setFrameOrigin(NSPoint(x: x, y: y))
        fader.show(animated: true) { icon.orderFrontRegardless() }
        growIcon()
        iconShown = true
        dismissMonitor = NSEvent.addGlobalMonitorForEvents(
            matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown, .scrollWheel]
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.hideIcon() }
        }
        timeout = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            if !Task.isCancelled { self?.hideIcon() }
        }
    }

    /// Von 0,8 auf 1 aus der linken unteren Ecke, also vom Mauszeiger weg (#1951).
    private func growIcon() {
        guard let layer = icon.contentView?.layer else { return }
        let scale: CGFloat = 0.8
        // Verschiebung so, dass die Ecke stehen bleibt, egal wo der Ankerpunkt der Ebene liegt.
        let shiftX = -(1 - scale) * icon.frame.width
        let shiftY = -(1 - scale) * Self.iconSize
        var start = CATransform3DMakeTranslation(shiftX * layer.anchorPoint.x, shiftY * layer.anchorPoint.y, 0)
        start = CATransform3DScale(start, scale, scale, 1)
        Motion.enter(layer, from: start, in: icon)
    }

    private func hideIcon() {
        guard iconShown else { return }
        iconShown = false
        timeout?.cancel()
        if let monitor = dismissMonitor { NSEvent.removeMonitor(monitor) }
        dismissMonitor = nil
        // mouseExited kommt beim Ausblenden nicht unbedingt.
        for segment in segments { segment.hovered = false }
        fader.hide(animated: true, duration: 0.12)
    }

    private func clicked(_ action: Action) {
        let known = iconText
        hideIcon()
        Task { [weak self] in
            var text = known
            if text == nil { text = await Self.copySelection() }
            if let text { self?.onText?(text, action) } else { Toast.show("Kein Text markiert") }
        }
    }
}
