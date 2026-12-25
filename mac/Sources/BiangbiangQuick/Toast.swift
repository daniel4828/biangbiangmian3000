// Kurze Meldung oben rechts, ohne den Fokus zu nehmen (#1933).
import AppKit
import QuartzCore

@MainActor
enum Toast {
    private static var window: NSPanel?
    private static var fader: PanelFader?
    private static var timer: Task<Void, Never>?

    static func show(_ title: String, detail: String? = nil) {
        let panel = window ?? makePanel()
        window = panel
        let fader = Self.fader ?? PanelFader(panel)
        Self.fader = fader

        var labels = [NSTextField(labelWithString: title)]
        labels[0].font = .boldSystemFont(ofSize: 13)
        if let detail {
            let line = detail.prefix(80).replacingOccurrences(of: "\n", with: " ")
            let label = NSTextField(labelWithString: line)
            label.textColor = .secondaryLabelColor
            labels.append(label)
        }
        let width = min(labels.map { $0.intrinsicContentSize.width }.max() ?? 0, 300) + 28
        let height = CGFloat(labels.count) * 18 + 20

        let background = NSVisualEffectView(frame: NSRect(x: 0, y: 0, width: width, height: height))
        background.material = .hudWindow
        background.state = .active
        background.wantsLayer = true
        background.layer?.cornerRadius = 10
        background.layer?.masksToBounds = true
        for (index, label) in labels.enumerated() {
            label.lineBreakMode = .byTruncatingTail
            label.frame = NSRect(x: 14, y: height - 10 - CGFloat(index + 1) * 18, width: width - 28, height: 18)
            background.addSubview(label)
        }
        panel.contentView = background

        let mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) } ?? NSScreen.main
        guard let visible = screen?.visibleFrame else { return }
        panel.setFrame(NSRect(x: visible.maxX - width - 16, y: visible.maxY - height - 16, width: width, height: height),
                       display: true)
        // Steht die Meldung noch (oder blendet aus), ist die neue sofort voll da (#1951).
        let appearing = !panel.isVisible
        fader.show(animated: appearing) { panel.orderFrontRegardless() }
        if appearing { Motion.enter(background.layer, from: CATransform3DMakeTranslation(0, 6, 0), in: panel) }

        timer?.cancel()
        timer = Task {
            try? await Task.sleep(nanoseconds: 1_600_000_000)
            if !Task.isCancelled { fader.hide(animated: true, duration: 0.16) }
        }
    }

    private static func makePanel() -> NSPanel {
        let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                            backing: .buffered, defer: true)
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
        panel.ignoresMouseEvents = true
        panel.backgroundColor = .clear
        panel.isOpaque = false
        return panel
    }
}
