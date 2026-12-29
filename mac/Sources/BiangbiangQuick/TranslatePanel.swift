// Übersetzungsfenster mit WKWebView (#1933). Die Seite static/translate.html liegt im App-Bündel und läuft
// unter der Adresse <Server>/translate, damit das Fenster nicht aufs Netz wartet (#1965). Sie übersetzt
// über den Message-Handler "translate" direkt vom Mac aus: erst mit den Sprachen von macOS, dann über Google.
import AppKit
import WebKit

/// Einstellungen der Übersetzung; im Menü „Übersetzung…“ änderbar.
enum TranslateSettings {
    static let targetKey = "translateTarget"
    static let secondKey = "translateSecond"
    static let iconKey = "selectionIcon"
    static let addKey = "selectionAdd"
    static let languages: [(code: String, name: String)] = [
        ("de", "Deutsch"), ("en", "Englisch"), ("zh", "Chinesisch"), ("es", "Spanisch"),
        ("fr", "Französisch"), ("it", "Italienisch"), ("pt", "Portugiesisch"), ("nl", "Niederländisch"),
        ("pl", "Polnisch"), ("ru", "Russisch"), ("tr", "Türkisch"), ("ar", "Arabisch"),
    ]

    static var target: String { UserDefaults.standard.string(forKey: targetKey) ?? "de" }
    static var second: String { UserDefaults.standard.string(forKey: secondKey) ?? "zh" }
    static var selectionIcon: Bool { UserDefaults.standard.object(forKey: iconKey) as? Bool ?? true }
    /// T und T+1 neben dem Symbol.
    static var selectionAdd: Bool { UserDefaults.standard.object(forKey: addKey) as? Bool ?? true }
}

/// Die Seite aus dem App-Bündel (bundle.sh kopiert sie aus static/), Skripte und Stile eingebettet.
enum TranslatePage {
    /// nil ohne Bündel (z. B. .build/biangbiang-quick direkt gestartet): dann vom Server laden.
    static let html: String? = {
        guard let folder = Bundle.main.resourceURL?.appendingPathComponent("web"),
              var page = try? String(contentsOf: folder.appendingPathComponent("translate.html"), encoding: .utf8)
        else { return nil }
        let pattern = #"<(script src|link rel="stylesheet" href)="/static/[^"]+">(</script>)?"#
        while let range = page.range(of: pattern, options: .regularExpression) {
            let tag = page[range]
            guard let path = tag.split(separator: "\"").first(where: { $0.hasPrefix("/static/") }),
                  let content = try? String(contentsOf: folder.appendingPathComponent(String(path.dropFirst(8))),
                                            encoding: .utf8) else { return nil }
            let name = tag.hasPrefix("<script") ? "script" : "style"
            page.replaceSubrange(range, with: "<\(name)>\n\(content)\n</\(name)>")
        }
        return page
    }()
}

@MainActor
final class TranslatePanelController: NSObject, NSWindowDelegate, WKScriptMessageHandlerWithReply,
    WKNavigationDelegate, WKUIDelegate {
    private static let frameKey = "translateFrame"
    private static let defaultSize = NSSize(width: 420, height: 460)

    private let panel: KeyPanel
    /// Bleibt nach dem Start geladen, damit das Fenster sofort übersetzt (#1991).
    private var webView: WKWebView?
    private var ready = false
    private var loadFailed = false
    /// Argumente für translateStart, solange die Seite noch nicht bereit ist.
    private var pending: [String: Any]?
    /// Zuletzt geschickte Argumente: nach einer Anmeldung noch einmal schicken.
    private var sent: [String: Any]?
    /// Wort von T / T+1, solange die Seite noch nicht bereit ist.
    private var pendingAdd: (text: String, day: String)?
    /// Eigenes setFrame zählt nicht als Verschieben durch den Nutzer.
    private var placing = false
    private lazy var fader = PanelFader(panel)

    override init() {
        panel = KeyPanel(contentRect: NSRect(origin: .zero, size: Self.defaultSize),
                         styleMask: [.titled, .closable, .resizable, .nonactivatingPanel],
                         backing: .buffered, defer: true)
        super.init()
        panel.title = "Übersetzen"
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.animationBehavior = .none  // eingeblendet wird selbst, geschlossen sofort (#1951)
        panel.minSize = NSSize(width: 320, height: 300)
        panel.delegate = self
        panel.onCancel = { [weak self] in self?.hide() }
    }

    // MARK: Anzeigen

    /// Lädt die Seite schon vor dem ersten Öffnen und wärmt die Übersetzung vor.
    func prepare() {
        LocalTranslate.prewarm()
        if webView == nil || loadFailed {
            load()
        } else if ready {
            warmServer()
        }
    }

    /// Nur ohne geladene Sprachen: Dann übersetzt meist der Server, und der braucht kalt 4 s statt 1 s.
    private func warmServer() {
        Task { [weak self] in
            guard await LocalTranslate.missingLanguages() || !LocalTranslate.enabled else { return }
            _ = try? await self?.webView?.evaluateJavaScript("window.translateWarm && window.translateWarm(); true")
        }
    }

    /// Zeigt das Fenster und übersetzt den Text; leerer Text = leeres Fenster.
    func start(text: String, copy: Bool) {
        pending = payload(text: text, copy: copy)
        show()
        if webView == nil || loadFailed {
            load()
        } else if ready {
            send()
        }
        if let webView { panel.makeFirstResponder(webView) }
    }

    /// Aus dem Menü: zeigt den letzten Text wieder, solange die Seite noch geladen ist.
    func open() {
        guard ready, let webView else { return start(text: "", copy: false) }
        show()
        panel.makeFirstResponder(webView)
    }

    /// Fügt das Wort hinzu, ohne das Fenster zu zeigen; `day` ist "today" oder "tomorrow".
    func add(text: String, day: String) {
        pendingAdd = (text: text, day: day)
        if webView == nil || loadFailed {
            load()
        } else if ready {
            sendAdd()
        } else if webView?.url?.path == "/login" {
            show()
        }
    }

    private func payload(text: String, copy: Bool) -> [String: Any] {
        ["text": text, "target": TranslateSettings.target, "second": TranslateSettings.second, "copy": copy]
    }

    private func show() {
        if !panel.isVisible { place() }
        fader.show(animated: true) { panel.makeKeyAndOrderFront(nil) }
    }

    /// Zuletzt benutzte Position, sonst oben rechts auf dem Bildschirm mit dem Mauszeiger.
    private func place() {
        var frame = NSRectFromString(UserDefaults.standard.string(forKey: Self.frameKey) ?? "")
        if frame.isEmpty || !NSScreen.screens.contains(where: { $0.visibleFrame.contains(frame) }) {
            let mouse = NSEvent.mouseLocation
            let screen = NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) } ?? NSScreen.main
            guard let visible = screen?.visibleFrame else { return }
            let size = Self.defaultSize
            frame = NSRect(x: visible.maxX - size.width - 16, y: visible.maxY - size.height - 16,
                           width: size.width, height: size.height)
        }
        placing = true
        panel.setFrame(frame, display: true)
        placing = false
    }

    func hide() {
        // Ohne Ausblenden: Der Tastaturfokus muss sofort zurück an die vordere App.
        fader.hide(animated: false, duration: 0)
    }

    /// Klick in eine andere App: Fenster ausblenden wie beim Wörterbuch (#1936).
    func windowDidResignKey(_ notification: Notification) {
        if panel.isVisible { hide() }
    }

    func windowDidMove(_ notification: Notification) { saveFrame() }

    func windowDidEndLiveResize(_ notification: Notification) { saveFrame() }

    private func saveFrame() {
        guard !placing, panel.isVisible else { return }
        UserDefaults.standard.set(NSStringFromRect(panel.frame), forKey: Self.frameKey)
    }

    // MARK: Laden

    private func dropWebView() {
        guard let webView else { return }
        webView.configuration.userContentController.removeAllScriptMessageHandlers()
        webView.navigationDelegate = nil
        webView.uiDelegate = nil
        webView.stopLoading()
        panel.contentView = NSView()
        self.webView = nil
        ready = false
        loadFailed = false
    }

    /// Nach „Neu laden“ oder neuer Server-Adresse.
    func reload() {
        dropWebView()
        if pending == nil, panel.isVisible { pending = payload(text: "", copy: false) }  // Zielsprachen wieder setzen
        load()
    }

    private func makeWebView() -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = WKWebsiteDataStore.default()  // Login-Cookie wie beim Wörterbuch
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "translate")
        let view = WKWebView(frame: panel.contentView?.bounds ?? .zero, configuration: config)
        view.autoresizingMask = [.width, .height]
        view.navigationDelegate = self
        view.uiDelegate = self
        panel.contentView = view
        webView = view
        return view
    }

    private func load() {
        let view = webView ?? makeWebView()
        ready = false
        loadFailed = false
        guard let url = URL(string: ServerSettings.base + "/translate") else {
            loadFailed = true
            view.loadHTMLString("<body style='font:14px -apple-system;padding:20px'>Ungültige Server-Adresse.</body>", baseURL: nil)
            return
        }
        if let html = TranslatePage.html {
            view.loadHTMLString(html, baseURL: url)
        } else {
            view.load(URLRequest(url: url))
        }
    }

    private func send() {
        guard let webView, let arguments = pending else { return }
        pending = nil
        sent = arguments
        webView.callAsyncJavaScript("window.translateStart(p); return true", arguments: ["p": arguments],
                                    in: nil, in: .page, completionHandler: { [weak self] result in
            if case .failure(let error) = result { self?.showError(error.localizedDescription) }
        })
    }

    private func sendAdd() {
        guard let webView, let add = pendingAdd else { return }
        pendingAdd = nil
        webView.callAsyncJavaScript("return await window.translateAdd(p)",
                                    arguments: ["p": ["text": add.text, "day": add.day]],
                                    in: nil, in: .page, completionHandler: { [weak self] result in
            switch result {
            case .success(let value):
                // false: Sprache unklar, dann mit dem Text ins Fenster.
                if value as? Bool == false { self?.start(text: add.text, copy: false) }
            case .failure(let error):
                Toast.show("Hinzufügen fehlgeschlagen", detail: error.localizedDescription)
            }
        })
    }

    private func showError(_ text: String) {
        ready = false
        loadFailed = true
        if pendingAdd != nil {
            pendingAdd = nil
            Toast.show("Hinzufügen fehlgeschlagen", detail: text)
        }
        let message = text
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
        webView?.loadHTMLString("<body style='font:14px -apple-system;padding:20px;color:gray'>Laden fehlgeschlagen: \(message)<br><br>Menü → „Neu laden“ oder „Server-Adresse…“.</body>", baseURL: nil)
    }

    // MARK: Navigation

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        ready = false
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        // Auf /login meldet sich der Nutzer im Fenster an; pending bleibt stehen.
        switch webView.url?.path {
        case "/translate":
            ready = true
            send()
            sendAdd()
            warmServer()
        case "/login":
            if pending == nil { pending = sent }
            if pendingAdd != nil { show() }
        case "/":
            // Nach der Anmeldung leitet der Server auf die ganze App weiter.
            load()
        default:
            break
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        showLoadError(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        showLoadError(error)
    }

    private func showLoadError(_ error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        showError(error.localizedDescription)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        load()
    }

    // Links mit target=_blank im Standardbrowser öffnen.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    // MARK: Nachrichten der Seite

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) async -> (Any?, String?) {
        guard let body = message.body as? [String: Any], let type = body["type"] as? String else {
            return (nil, "Ungültige Nachricht")
        }
        switch type {
        case "translate":
            guard let text = body["text"] as? String, let source = body["source"] as? String,
                  let target = body["target"] as? String else { return (nil, "Ungültige Nachricht") }
            // Ist der Text schon in der Zielsprache, wählt die Seite die andere Sprache und fragt noch einmal.
            let detected = source == "auto" ? LocalTranslate.detect(text) : source
            if source == "auto", let detected, detected.prefix(2) == target.prefix(2) {
                return (["text": text, "detected": detected], nil)
            }
            if let detected {
                do {
                    if let result = try await LocalTranslate.translate(text, source: detected, target: target) {
                        return (["text": result, "detected": detected], nil)
                    }
                } catch {
                    NSLog("Übersetzen auf dem Mac fehlgeschlagen: \(error)")
                }
            }
            do {
                let result = try await GoogleTranslate.translate(text, source: source, target: target)
                var reply: [String: Any] = ["text": result.text, "detected": NSNull()]
                if let detected = result.detected { reply["detected"] = detected }
                return (reply, nil)
            } catch {
                // Ohne Text geht die Seite über den Server, mit der erkannten Sprache.
                if let detected { return (["text": "", "detected": detected], nil) }
                return (nil, error.localizedDescription)
            }
        case "copy":
            guard let text = body["text"] as? String else { return (nil, "Ungültige Nachricht") }
            NSPasteboard.general.clearContents()
            guard NSPasteboard.general.setString(text, forType: .string) else {
                return (nil, "Zwischenablage nicht beschreibbar")
            }
            return (true, nil)
        case "close":
            hide()
            return (true, nil)
        case "toast":
            guard let title = body["title"] as? String else { return (nil, "Ungültige Nachricht") }
            Toast.show(title, detail: body["detail"] as? String)
            return (true, nil)
        case "detect":
            guard let text = body["text"] as? String, let langs = body["langs"] as? [String] else {
                return (nil, "Ungültige Nachricht")
            }
            let language: Any = LocalTranslate.detect(text, among: langs).map { $0 as Any } ?? NSNull()
            return (language, nil)
        case "show":
            // true nur, wenn das Fenster vorher zu war: Dann schließt die Seite es wieder.
            let hidden = !panel.isVisible
            show()
            if let webView { panel.makeFirstResponder(webView) }
            return (hidden, nil)
        default:
            return (nil, "Unbekannte Nachricht: \(type)")
        }
    }
}
