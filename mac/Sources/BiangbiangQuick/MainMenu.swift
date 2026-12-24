// Menüleiste der App. Die meisten Einträge rufen Funktionen der Web-App auf.
import AppKit

@MainActor
final class MainMenu: NSObject {
    /// Wie ⌘K in static/js/misc.js.
    private static let searchScript = """
    (() => { setSearchComposerHidden(false); const i = _headerSearchInput(); if (i) { i.focus(); i.select(); } })()
    """

    private let main: MainWindowController

    init(main: MainWindowController) {
        self.main = main
        super.init()
    }

    func install() {
        let bar = NSMenu()

        let app = submenu(bar, "Biangbiang")
        add(app, "Über Biangbiang", #selector(NSApplication.orderFrontStandardAboutPanel(_:)))
        app.addItem(.separator())
        script(app, "Einstellungen…", "void openSettings()", ",")
        app.addItem(.separator())
        let services = submenu(app, "Dienste")
        NSApp.servicesMenu = services
        app.addItem(.separator())
        add(app, "Ausblenden", #selector(NSApplication.hide(_:)), "h")
        add(app, "Andere ausblenden", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option])
        add(app, "Alle einblenden", #selector(NSApplication.unhideAllApplications(_:)))
        app.addItem(.separator())
        add(app, "Biangbiang beenden", #selector(NSApplication.terminate(_:)), "q")

        let file = submenu(bar, "Ablage")
        script(file, "Wort hinzufügen", "void openAddWordModal()", "n")
        script(file, "Importieren…", "void openImportModal()", "i")
        file.addItem(.separator())
        add(file, "Fenster schließen", #selector(NSWindow.performClose(_:)), "w")

        let edit = submenu(bar, "Bearbeiten")
        add(edit, "Widerrufen", Selector(("undo:")), "z")
        add(edit, "Wiederholen", Selector(("redo:")), "z", [.command, .shift])
        edit.addItem(.separator())
        add(edit, "Ausschneiden", #selector(NSText.cut(_:)), "x")
        add(edit, "Kopieren", #selector(NSText.copy(_:)), "c")
        add(edit, "Einsetzen", #selector(NSText.paste(_:)), "v")
        add(edit, "Einsetzen ohne Formatierung", #selector(NSTextView.pasteAsPlainText(_:)), "v",
            [.command, .option, .shift])
        add(edit, "Alles auswählen", #selector(NSText.selectAll(_:)), "a")
        edit.addItem(.separator())
        script(edit, "Suchen", Self.searchScript, "k")

        let view = submenu(bar, "Darstellung")
        own(view, "Neu laden", #selector(reloadPage), "r")
        view.addItem(.separator())
        own(view, "Vergrößern", #selector(zoomIn), "+")
        own(view, "Verkleinern", #selector(zoomOut), "-")
        own(view, "Originalgröße", #selector(zoomReset), "0")
        view.addItem(.separator())
        script(view, "Seitenleiste", "void toggleSideMenuCollapsed()", "b")
        add(view, "Vollbild", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])

        let go = submenu(bar, "Gehe zu")
        script(go, "Startseite", "void goHome()", "1")
        script(go, "Wörter", "void openBrowse()", "2")
        script(go, "Statistik", "void openStats()", "3")
        script(go, "Archiv", "void openArchive()", "4")
        script(go, "Fragen", "void openAsk()", "5")

        let window = submenu(bar, "Fenster")
        add(window, "Im Dock ablegen", #selector(NSWindow.performMiniaturize(_:)), "m")
        add(window, "Zoomen", #selector(NSWindow.performZoom(_:)))
        window.addItem(.separator())
        own(window, "Biangbiang", #selector(showMain), "")
        add(window, "Alle nach vorne bringen", #selector(NSApplication.arrangeInFront(_:)))
        NSApp.windowsMenu = window

        NSApp.mainMenu = bar
    }

    // MARK: Aufbau

    private func submenu(_ parent: NSMenu, _ title: String) -> NSMenu {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        let menu = NSMenu(title: title)
        item.submenu = menu
        parent.addItem(item)
        return menu
    }

    /// Ziel nil: Die Aktion läuft über die Responder-Kette.
    @discardableResult
    private func add(_ menu: NSMenu, _ title: String, _ action: Selector, _ key: String = "",
                     _ modifiers: NSEvent.ModifierFlags = .command) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.keyEquivalentModifierMask = modifiers
        menu.addItem(item)
        return item
    }

    private func own(_ menu: NSMenu, _ title: String, _ action: Selector, _ key: String) {
        add(menu, title, action, key).target = self
    }

    private func script(_ menu: NSMenu, _ title: String, _ source: String, _ key: String) {
        let item = add(menu, title, #selector(runScript(_:)), key)
        item.target = self
        item.representedObject = source
    }

    // MARK: Aktionen

    @objc private func runScript(_ sender: NSMenuItem) {
        guard let source = sender.representedObject as? String else { return }
        main.run(source)
    }

    @objc private func reloadPage() { main.reload() }

    @objc private func zoomIn() { main.zoomIn() }

    @objc private func zoomOut() { main.zoomOut() }

    @objc private func zoomReset() { main.zoomReset() }

    @objc private func showMain() { main.show() }
}
