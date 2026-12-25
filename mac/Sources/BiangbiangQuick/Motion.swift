// Bewegung an einer Stelle (#1951): Dauern, „Bewegung reduzieren“, Ein- und Ausblenden der Fenster.
import AppKit
import QuartzCore

@MainActor
enum Motion {
    static let popover = 0.18, exit = 0.14, press = 0.10
    static var reduced: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    /// Lässt die Ebene aus `transform` in ihre Ruhelage gleiten (ease-out); der Frame bleibt unberührt.
    static func enter(_ layer: CALayer?, from transform: CATransform3D, in window: NSWindow) {
        guard !reduced, let layer else { return }
        let animation = CABasicAnimation(keyPath: "transform")
        animation.fromValue = NSValue(caTransform3D: transform)
        animation.toValue = NSValue(caTransform3D: CATransform3DIdentity)
        animation.duration = popover
        animation.timingFunction = CAMediaTimingFunction(name: .easeOut)
        layer.add(animation, forKey: "enter")
        // Der Fensterschatten folgt sonst der Ausgangslage.
        Task { [weak window] in
            try? await Task.sleep(nanoseconds: UInt64((popover + 0.02) * 1_000_000_000))
            window?.invalidateShadow()
        }
    }
}

/// Blendet ein Fenster ein und aus. Jeder Aufruf erhöht die Generation, damit ein überholtes
/// Ausblenden das Fenster nicht mehr schließt.
/// Fenster mit Tastaturfokus nur mit `animated: false` schließen, sonst gehen Tastendrücke verloren.
@MainActor
final class PanelFader {
    private let window: NSWindow
    private let ignoresMouse: Bool
    private var generation = 0
    /// Während des Ausblendens ist `window.isVisible` noch true.
    private(set) var isClosing = false

    init(_ window: NSWindow) {
        self.window = window
        ignoresMouse = window.ignoresMouseEvents
    }

    /// `order` holt das Fenster nach vorn. Ein laufendes Ausblenden kehrt vom aktuellen Wert um.
    func show(animated: Bool, order: () -> Void) {
        generation += 1
        isClosing = false
        window.ignoresMouseEvents = ignoresMouse
        let animate = animated && !Motion.reduced
        if !window.isVisible { window.alphaValue = animate ? 0 : 1 }
        order()
        // Auch ohne Animation über den Animator: das ersetzt ein laufendes Ausblenden.
        NSAnimationContext.runAnimationGroup { context in
            context.duration = animate ? Motion.popover : 0
            context.timingFunction = CAMediaTimingFunction(name: .easeOut)
            self.window.animator().alphaValue = 1
        }
    }

    func hide(animated: Bool, duration: TimeInterval, then: (@MainActor @Sendable () -> Void)? = nil) {
        generation += 1
        let current = generation
        guard animated, !Motion.reduced, window.isVisible else {
            finish()
            then?()
            return
        }
        isClosing = true
        window.ignoresMouseEvents = true
        NSAnimationContext.runAnimationGroup({ context in
            context.duration = duration
            context.timingFunction = CAMediaTimingFunction(name: .easeIn)
            self.window.animator().alphaValue = 0
        }, completionHandler: { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.generation == current else { return }
                self.finish()
                then?()
            }
        })
    }

    private func finish() {
        isClosing = false
        window.orderOut(nil)
        window.alphaValue = 1
    }
}
