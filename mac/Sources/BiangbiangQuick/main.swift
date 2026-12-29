// Biangbiang: Mac-App mit der Web-App im Hauptfenster (#1947) und Menüleisten-Symbol. ⌥⇧K öffnet in
// jeder App das schwebende Wörterbuch-Fenster, ⌥⇧D / ⌥⇧S / ⌥⇧O übersetzen Markierungen und
// Bildschirmbereiche (#1933).
import AppKit
import BiangKit
import Carbon.HIToolbox
import ServiceManagement

/// Der Carbon-Callback ist ein C-Funktionszeiger und kann nichts einfangen: Ziele liegen global,
/// Schlüssel ist EventHotKeyID.id.
nonisolated(unsafe) var hotKeyActions: [UInt32: @MainActor () -> Void] = [:]

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var statusItem: NSStatusItem?
    private var panel: QuickPanelController?
    private var translator: TranslatePanelController?
    private var watcher: SelectionWatcher?
    private var readingSelection = false
    private var hotKeyRefs: [EventHotKeyRef] = []
    private var failedHotKeys: [String] = []
    private var opacityLabel: NSTextField?
    private let accessItem = NSMenuItem(title: "Für markierten Text: Bedienungshilfen erlauben…",
                                        action: #selector(allowAccess), keyEquivalent: "")
    private let languagesItem = NSMenuItem(title: "Sprachen für schnelles Übersetzen laden…",
                                           action: #selector(loadLanguages), keyEquivalent: "")
    private let loginItem = NSMenuItem(title: "Beim Login starten", action: #selector(toggleLogin), keyEquivalent: "")
    private let mainWindowItem = NSMenuItem(title: "Eigenes Hauptfenster", action: #selector(toggleMainWindow), keyEquivalent: "")
    private let newChatItem = NSMenuItem(title: "Beim Öffnen neuer Chat", action: #selector(toggleNewChat), keyEquivalent: "")
    private let countItem = NSMenuItem(title: "Fällige Karten anzeigen", action: #selector(toggleCount), keyEquivalent: "")
    private let remindItem = NSMenuItem(title: "An fällige Karten erinnern", action: #selector(toggleRemind), keyEquivalent: "")
    private var mainWindow: MainWindowController?
    private var mainMenu: MainMenu?
    private var monitor: DueMonitor?

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Vor allem anderen lesen: Das Start-Ereignis ist nur jetzt aktuell.
        let event = NSAppleEventManager.shared().currentAppleEvent
        let asLoginItem = event?.eventID == AEEventID(kAEOpenApplication)
            && event?.paramDescriptor(forKeyword: AEKeyword(keyAEPropData))?.enumCodeValue
                == OSType(keyAELaunchedAsLogInItem)

        let mainWindow = MainWindowController()
        self.mainWindow = mainWindow
        let monitor = DueMonitor()
        self.monitor = monitor
        let mainMenu = MainMenu(main: mainWindow)
        mainMenu.install()
        self.mainMenu = mainMenu

        let panel = QuickPanelController()
        self.panel = panel
        let translator = TranslatePanelController()
        self.translator = translator
        let watcher = SelectionWatcher()
        watcher.onText = { [weak translator] text, action in
            switch action {
            case .translate: translator?.start(text: text, copy: false)
            case .today: translator?.add(text: text, day: "today")
            case .tomorrow: translator?.add(text: text, day: "tomorrow")
            }
        }
        watcher.update()
        self.watcher = watcher
        registerHotKeys()
        setupStatusItem()

        monitor.onChange = { [weak self] _ in self?.updateCount() }
        monitor.onOpen = { [weak self] in self?.mainWindow?.show() }
        mainWindow.onVisibilityChange = { [weak self] visible in
            guard visible else { return }
            self?.updateCount()
            self?.monitor?.refresh()
        }
        mainWindow.onLoad = { [weak self] in self?.monitor?.refresh() }
        monitor.start()
        languagesItem.isHidden = true
        ScreenOCR.prewarm()
        translator.prepare()
        if !asLoginItem && MainWindowSettings.enabled { mainWindow.show() }
        // Für Tests und CI: -startScript "openStats()"
        if let script = UserDefaults.standard.string(forKey: "startScript"), !script.isEmpty {
            mainWindow.run("void (\(script))")
        }
        // Für CI: -translateText "Hola"; erst wenn das Hauptfenster den Fokus schon hatte.
        if let text = UserDefaults.standard.string(forKey: "translateText"), !text.isEmpty {
            DispatchQueue.main.asyncAfter(deadline: .now() + 4) { translator.start(text: text, copy: false) }
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        guard let mainWindow, !mainWindow.isVisible else { return true }
        mainWindow.show()
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }

    func applicationDidBecomeActive(_ notification: Notification) { monitor?.clearNotifications() }

    func applicationDidResignActive(_ notification: Notification) { monitor?.refresh() }

    // MARK: Fällige Karten

    private func updateCount() {
        var count = ""
        if DueSettings.showCount, let total = monitor?.status?.total, total > 0 { count = String(total) }
        if let button = statusItem?.button {
            if button.image != nil {
                button.imagePosition = .imageLeading
                button.title = count.isEmpty ? "" : " \(count)"
            } else {
                button.title = count.isEmpty ? "辞" : "辞 \(count)"
            }
        }
        NSApp.dockTile.badgeLabel = count.isEmpty ? nil : count
    }

    @objc private func toggleCount() {
        DueSettings.showCount.toggle()
        updateCount()
    }

    @objc private func toggleRemind() {
        DueSettings.remind.toggle()
        if DueSettings.remind { monitor?.refresh() } else { monitor?.clearNotifications() }
    }

    // MARK: Kurzbefehle

    private func registerHotKeys() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, event, _ in
            var hotKey = EventHotKeyID()
            let status = GetEventParameter(event, EventParamName(kEventParamDirectObject),
                                           EventParamType(typeEventHotKeyID), nil,
                                           MemoryLayout<EventHotKeyID>.size, nil, &hotKey)
            guard status == noErr else { return status }
            let number = hotKey.id
            Task { @MainActor in hotKeyActions[number]?() }
            return noErr
        }, 1, &spec, nil, nil)
        register(1, kVK_ANSI_K, "⌥⇧K") { [weak self] in self?.panel?.toggle() }
        register(2, kVK_ANSI_D, "⌥⇧D") { [weak self] in self?.translateSelection() }
        register(3, kVK_ANSI_S, "⌥⇧S") { [weak self] in self?.recognizeRegion(translate: true) }
        register(4, kVK_ANSI_O, "⌥⇧O") { [weak self] in self?.recognizeRegion(translate: false) }
    }

    private func register(_ number: UInt32, _ key: Int, _ name: String, action: @escaping @MainActor () -> Void) {
        hotKeyActions[number] = action
        let id = EventHotKeyID(signature: OSType(0x42514B31), id: number)
        var ref: EventHotKeyRef?
        let status = RegisterEventHotKey(UInt32(key), UInt32(optionKey | shiftKey), id,
                                         GetApplicationEventTarget(), 0, &ref)
        if status == noErr, let ref { hotKeyRefs.append(ref) } else { failedHotKeys.append(name) }
    }

    // MARK: Übersetzen und Texterkennung

    private func translateSelection() {
        guard SelectionWatcher.trusted else {
            SelectionWatcher.requestPermission()
            return
        }
        guard !readingSelection else { return }
        readingSelection = true
        translator?.prepare()
        Task {
            defer { readingSelection = false }
            var text: String?
            if case .text(let selected) = SelectionWatcher.selectedText() {
                text = selected
            } else {
                text = await SelectionWatcher.copySelection()
            }
            guard let text, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                Toast.show("Kein Text markiert")
                return
            }
            translator?.start(text: text, copy: false)
        }
    }

    /// translate: übersetzen (und die Übersetzung kopieren), sonst nur den erkannten Text kopieren.
    private func recognizeRegion(translate: Bool) {
        // Läuft, während der Nutzer den Bereich aufzieht.
        ScreenOCR.prewarm()
        if translate { translator?.prepare() }
        Task {
            do {
                switch try await ScreenOCR.captureRegion() {
                case .cancelled, .busy:
                    return
                case .noPermission:
                    showAlert("Bildschirmaufnahme nicht erlaubt",
                              "Systemeinstellungen → Datenschutz & Sicherheit → Bildschirmaufnahme: „Biangbiang“ erlauben. Danach die App eventuell neu starten.")
                case .image(let image):
                    let text = try await Task.detached(priority: .userInitiated) { try ScreenOCR.recognize(image) }.value
                    if text.isEmpty {
                        Toast.show("Kein Text erkannt")
                    } else if translate {
                        translator?.start(text: text, copy: true)
                    } else {
                        NSPasteboard.general.clearContents()
                        if NSPasteboard.general.setString(text, forType: .string) {
                            Toast.show("Text kopiert", detail: text)
                        } else {
                            showAlert("Kopieren fehlgeschlagen", "Die Zwischenablage ließ sich nicht beschreiben.")
                        }
                    }
                }
            } catch {
                showAlert("Texterkennung fehlgeschlagen", error.localizedDescription)
            }
        }
    }

    private func showAlert(_ title: String, _ text: String) {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        alert.runModal()
    }

    // MARK: Menü

    private func setupStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let image = NSImage(systemSymbolName: "character.book.closed", accessibilityDescription: "Biangbiang") {
            item.button?.image = image
        } else {
            item.button?.title = "辞"
        }
        let menu = NSMenu()
        menu.delegate = self
        for name in failedHotKeys {
            let warning = NSMenuItem(title: "⚠ \(name) belegt", action: nil, keyEquivalent: "")
            warning.isEnabled = false
            menu.addItem(warning)
        }
        menu.addItem(withTitle: "Biangbiang öffnen", action: #selector(openMain), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Wörterbuch (⌥⇧K)", action: #selector(openPanel), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Markierten Text übersetzen (⌥⇧D)", action: #selector(menuSelection), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Bildschirmbereich übersetzen (⌥⇧S)", action: #selector(menuTranslateRegion), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Text aus Bildschirmbereich kopieren (⌥⇧O)", action: #selector(menuCopyRegion), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Übersetzer öffnen", action: #selector(openTranslator), keyEquivalent: "").target = self
        accessItem.target = self
        menu.addItem(accessItem)
        languagesItem.target = self
        menu.addItem(languagesItem)
        menu.addItem(.separator())
        loginItem.target = self
        menu.addItem(loginItem)
        mainWindowItem.target = self
        menu.addItem(mainWindowItem)
        newChatItem.target = self
        menu.addItem(newChatItem)
        countItem.target = self
        menu.addItem(countItem)
        remindItem.target = self
        menu.addItem(remindItem)
        menu.addItem(.separator())
        menu.addItem(withTitle: "Wörterbuch-Fenster…", action: #selector(editPanel), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Transparenz…", action: #selector(editOpacity), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Übersetzung…", action: #selector(editTranslation), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Server-Adresse…", action: #selector(editServer), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Neu laden", action: #selector(reloadPanel), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Beenden", action: #selector(quit), keyEquivalent: "q").target = self
        item.menu = menu
        statusItem = item
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        loginItem.state = SMAppService.mainApp.status == .enabled ? .on : .off
        mainWindowItem.state = MainWindowSettings.enabled ? .on : .off
        newChatItem.state = ChatSettings.newChatOnOpen ? .on : .off
        countItem.state = DueSettings.showCount ? .on : .off
        remindItem.state = DueSettings.remind ? .on : .off
        accessItem.isHidden = SelectionWatcher.trusted
        Task { languagesItem.isHidden = !(await LocalTranslate.missingLanguages()) }
    }

    // Erst nach dem Schließen des Menüs ausführen, damit der Fokus wieder bei der vorderen App liegt.
    @objc private func menuSelection() {
        DispatchQueue.main.async { [weak self] in self?.translateSelection() }
    }

    @objc private func menuTranslateRegion() {
        DispatchQueue.main.async { [weak self] in self?.recognizeRegion(translate: true) }
    }

    @objc private func menuCopyRegion() {
        DispatchQueue.main.async { [weak self] in self?.recognizeRegion(translate: false) }
    }

    @objc private func openTranslator() {
        DispatchQueue.main.async { [weak self] in self?.translator?.open() }
    }

    @objc private func allowAccess() { SelectionWatcher.requestPermission() }

    /// Systemeinstellungen → Allgemein → Sprache & Region, dort „Übersetzungssprachen…“.
    @objc private func loadLanguages() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.Localization-Settings.extension") {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func editTranslation() {
        NSApp.activate(ignoringOtherApps: true)
        let languages = TranslateSettings.languages
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        func popup(_ label: String, _ value: String) -> NSPopUpButton {
            let button = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 260, height: 26), pullsDown: false)
            button.addItems(withTitles: languages.map(\.name))
            button.selectItem(at: languages.firstIndex { $0.code == value } ?? 0)
            button.widthAnchor.constraint(equalToConstant: 260).isActive = true
            stack.addArrangedSubview(NSTextField(wrappingLabelWithString: label))
            stack.addArrangedSubview(button)
            return button
        }
        let target = popup("Zielsprache", TranslateSettings.target)
        let second = popup("Falls der Text schon in der Zielsprache ist, übersetzen nach", TranslateSettings.second)
        let icon = NSButton(checkboxWithTitle: "Symbol neben markiertem Text zeigen", target: nil, action: nil)
        icon.state = TranslateSettings.selectionIcon ? .on : .off
        stack.addArrangedSubview(icon)
        let add = NSButton(checkboxWithTitle: "Dort auch T und T+1 zeigen", target: nil, action: nil)
        add.state = TranslateSettings.selectionAdd ? .on : .off
        stack.addArrangedSubview(add)
        let local = NSButton(checkboxWithTitle: "Auf dem Mac übersetzen", target: nil, action: nil)
        local.state = LocalTranslate.enabled ? .on : .off
        stack.addArrangedSubview(local)
        stack.frame = NSRect(x: 0, y: 0, width: 260, height: 198)
        let alert = NSAlert()
        alert.messageText = "Übersetzung"
        alert.accessoryView = stack
        alert.addButton(withTitle: "Speichern")
        alert.addButton(withTitle: "Abbrechen")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        let defaults = UserDefaults.standard
        defaults.set(languages[target.indexOfSelectedItem].code, forKey: TranslateSettings.targetKey)
        defaults.set(languages[second.indexOfSelectedItem].code, forKey: TranslateSettings.secondKey)
        defaults.set(icon.state == .on, forKey: TranslateSettings.iconKey)
        defaults.set(add.state == .on, forKey: TranslateSettings.addKey)
        defaults.set(local.state == .on, forKey: LocalTranslate.enabledKey)
        watcher?.update()
    }

    @objc private func toggleMainWindow() {
        MainWindowSettings.enabled.toggle()
        if !MainWindowSettings.enabled { mainWindow?.close() }
    }

    @objc private func toggleNewChat() { ChatSettings.newChatOnOpen.toggle() }

    @objc private func openMain() {
        DispatchQueue.main.async { [weak self] in self?.mainWindow?.show() }
    }

    @objc private func openPanel() {
        // Das Menü schließt sich erst nach der Aktion; danach Fokus an das Fenster geben.
        DispatchQueue.main.async { [weak self] in
            guard let panel = self?.panel, !panel.isVisible else { return }
            panel.show()
        }
    }

    @objc private func reloadPanel() {
        panel?.reload()
        translator?.reload()
        mainWindow?.reload()
        monitor?.refresh()
    }

    @objc private func quit() { NSApp.terminate(nil) }

    @objc private func toggleLogin() {
        let service = SMAppService.mainApp
        do {
            if service.status == .enabled { try service.unregister() } else { try service.register() }
        } catch {
            NSApp.activate(ignoringOtherApps: true)
            let alert = NSAlert()
            alert.messageText = "Login-Start konnte nicht geändert werden"
            alert.informativeText = error.localizedDescription
            alert.runModal()
        }
    }

    /// Position und Größe des Fensters. Leeres Feld = Standard; gilt beim nächsten Öffnen.
    @objc private func editPanel() {
        NSApp.activate(ignoringOtherApps: true)
        let defaults = UserDefaults.standard
        func number(_ key: String) -> String {
            guard let value = defaults.object(forKey: key) as? NSNumber, value.doubleValue > 0 else { return "" }
            return String(format: "%g", value.doubleValue.rounded())
        }
        func percent(_ key: String) -> String {
            guard let value = defaults.object(forKey: key) as? NSNumber else { return "" }
            return String(format: "%g", value.doubleValue)
        }
        let rows: [(String, String, String)] = [
            ("Abstand unten (% der Bildschirmhöhe)", percent(PanelSettings.bottomKey), String(format: "%g", PanelSettings.defaultPercent)),
            ("Abstand oben beim Wachsen (%)", percent(PanelSettings.topKey), String(format: "%g", PanelSettings.defaultPercent)),
            ("Breite (px)", number(PanelSettings.widthKey), String(format: "%g", PanelSettings.defaultWidth)),
            ("Höchste Höhe (px)", number(PanelSettings.heightKey), "bis zum oberen Abstand"),
        ]
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        var fields: [NSTextField] = []
        for (label, value, placeholder) in rows {
            stack.addArrangedSubview(NSTextField(labelWithString: label))
            let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
            field.stringValue = value
            field.placeholderString = "Standard: \(placeholder)"
            field.widthAnchor.constraint(equalToConstant: 260).isActive = true
            stack.addArrangedSubview(field)
            fields.append(field)
        }
        stack.frame = NSRect(x: 0, y: 0, width: 260, height: 4 * 50)
        let alert = NSAlert()
        alert.messageText = "Wörterbuch-Fenster"
        alert.informativeText = "Leeres Feld = Standard. Gilt beim nächsten Öffnen (⌥⇧K). Ziehen am oberen Rand ändert Breite und Höhe ebenfalls."
        alert.accessoryView = stack
        alert.addButton(withTitle: "Speichern")
        alert.addButton(withTitle: "Abbrechen")
        alert.addButton(withTitle: "Alles zurücksetzen")
        alert.window.initialFirstResponder = fields[0]
        let keys = [PanelSettings.bottomKey, PanelSettings.topKey, PanelSettings.widthKey, PanelSettings.heightKey]
        switch alert.runModal() {
        case .alertThirdButtonReturn:
            keys.forEach { defaults.removeObject(forKey: $0) }
        case .alertFirstButtonReturn:
            var values: [Double?] = []
            for field in fields {
                let text = field.stringValue.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
                if text.isEmpty { values.append(nil); continue }
                guard let value = Double(text), value >= 0 else {
                    let error = NSAlert()
                    error.messageText = "Ungültige Zahl: \(field.stringValue)"
                    error.runModal()
                    return
                }
                values.append(value)
            }
            if let bottom = values[0], let top = values[1], bottom + top > 90 {
                let error = NSAlert()
                error.messageText = "Abstand unten + oben ist zu groß"
                error.informativeText = "Zusammen höchstens 90 %."
                error.runModal()
                return
            }
            for (key, value) in zip(keys, values) {
                if let value { defaults.set(value, forKey: key) } else { defaults.removeObject(forKey: key) }
            }
        default:
            return
        }
    }

    /// Deckkraft des Hintergrunds (#1744). Der Regler wirkt sofort als Vorschau; Abbrechen stellt den alten Wert wieder her.
    @objc private func editOpacity() {
        NSApp.activate(ignoringOtherApps: true)
        let oldValue = LookSettings.opacity
        let slider = NSSlider(value: oldValue, minValue: 0, maxValue: 100, target: self, action: #selector(opacitySliderChanged(_:)))
        slider.isContinuous = true
        slider.widthAnchor.constraint(equalToConstant: 260).isActive = true
        let label = NSTextField(labelWithString: "\(Int(oldValue)) %")
        opacityLabel = label
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.addArrangedSubview(slider)
        stack.addArrangedSubview(label)
        stack.frame = NSRect(x: 0, y: 0, width: 260, height: 50)
        let alert = NSAlert()
        alert.messageText = "Transparenz"
        alert.informativeText = "Deckkraft des Hintergrunds. 100 % = undurchsichtig, 0 % = ganz durchsichtig. Text bleibt lesbar."
        alert.accessoryView = stack
        alert.addButton(withTitle: "Speichern")
        alert.addButton(withTitle: "Abbrechen")
        alert.addButton(withTitle: "Zurücksetzen")
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            LookSettings.opacity = slider.doubleValue
        case .alertThirdButtonReturn:
            UserDefaults.standard.removeObject(forKey: LookSettings.opacityKey)
        default:
            LookSettings.opacity = oldValue
        }
        panel?.applyOpacity()
        opacityLabel = nil
    }

    @objc private func opacitySliderChanged(_ sender: NSSlider) {
        opacityLabel?.stringValue = "\(Int(sender.doubleValue)) %"
        LookSettings.opacity = sender.doubleValue
        panel?.applyOpacity()
    }

    @objc private func editServer() {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = "Server-Adresse"
        alert.informativeText = "Standard: \(ServerSettings.defaultURL)"
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        field.stringValue = ServerSettings.base
        alert.accessoryView = field
        alert.addButton(withTitle: "Speichern")
        alert.addButton(withTitle: "Abbrechen")
        alert.window.initialFirstResponder = field
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        var text = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        while text.hasSuffix("/") { text.removeLast() }
        guard let url = URL(string: text), ["http", "https"].contains(url.scheme ?? ""), url.host != nil else {
            let error = NSAlert()
            error.messageText = "Ungültige Adresse"
            error.informativeText = "Beispiel: https://example.com"
            error.runModal()
            return
        }
        UserDefaults.standard.set(text, forKey: ServerSettings.key)
        panel?.reload()
        translator?.reload()
        mainWindow?.serverChanged()
        monitor?.serverChanged()
    }
}

// Kommandozeile für CI: `biangbiang-quick --ocr <Bilddatei>` druckt den erkannten Text.
if let index = CommandLine.arguments.firstIndex(of: "--ocr") {
    func fail(_ message: String) -> Never {
        FileHandle.standardError.write(Data((message + "\n").utf8))
        exit(1)
    }
    guard index + 1 < CommandLine.arguments.count else { fail("Aufruf: biangbiang-quick --ocr <Bilddatei>") }
    do {
        let url = URL(fileURLWithPath: CommandLine.arguments[index + 1])
        let text = try ScreenOCR.recognize(ScreenOCR.loadImage(url))
        guard !text.isEmpty else { fail("Kein Text erkannt") }
        print(text)
        exit(0)
    } catch {
        fail(error.localizedDescription)
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    app.setActivationPolicy(.accessory)
    withExtendedLifetime(delegate) { app.run() }
}
