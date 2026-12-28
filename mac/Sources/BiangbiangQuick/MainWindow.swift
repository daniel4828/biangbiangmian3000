// Hauptfenster mit der ganzen Web-App. Fachliches bleibt im Web; hier nur Fenster, Links, Dialoge und
// die Anzeige, wenn der Server nicht erreichbar ist (#1947).
import AppKit
import BiangKit
import QuartzCore
import WebKit

/// Fehlerseite, die beim Ausblenden Klicks an die Web-Ansicht darunter durchlässt (#1951).
private final class ErrorBox: NSBox {
    var passesClicks = false
    override func hitTest(_ point: NSPoint) -> NSView? { passesClicks ? nil : super.hitTest(point) }
}

/// Eigenes Hauptfenster; aus = nur Menüleiste, die Web-App öffnet im Browser.
enum MainWindowSettings {
    static let key = "mainWindow"

    static var enabled: Bool {
        get { UserDefaults.standard.bool(forKey: key) }
        set { UserDefaults.standard.set(newValue, forKey: key) }
    }
}

@MainActor
final class MainWindowController: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {
    private static let zoomKey = "mainZoom"
    private static let frameName = "main"

    /// Zusatzfenster aus window.open.
    private struct Popup {
        let window: NSWindow
        let webView: WKWebView
        let titleObservation: NSKeyValueObservation
    }

    /// true beim Anzeigen, false beim Schließen des Hauptfensters.
    var onVisibilityChange: ((Bool) -> Void)?
    /// Seite geladen, z. B. nach der Anmeldung oder wenn der Server wieder erreichbar ist.
    var onLoad: (() -> Void)?

    private let window: NSWindow
    /// Erst beim ersten Anzeigen erzeugt; bleibt nach dem Schließen am Leben (Audio läuft weiter).
    private var webView: WKWebView?
    private var observations: [NSKeyValueObservation] = []
    private var popups: [Popup] = []
    /// JavaScript, das läuft, sobald die Startseite geladen ist.
    private var pending: String?
    private var errorView: ErrorBox?
    /// Schon während des Ausblendens false; die Generation verwirft überholtes Ausblenden.
    private var errorShown = false
    private var errorGeneration = 0
    private var errorDetail: NSTextField?
    private var retry: Task<Void, Never>?

    var isVisible: Bool { window.isVisible }

    private var base: URL {
        URL(string: ServerSettings.base) ?? URL(string: ServerSettings.defaultURL)!
    }

    override init() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1180, height: 800),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: true)
        super.init()
        window.isReleasedWhenClosed = false
        window.title = "Biangbiang"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.tabbingMode = .disallowed
        window.collectionBehavior = [.fullScreenPrimary]
        window.contentMinSize = NSSize(width: 420, height: 520)
        window.contentView = NSView(frame: NSRect(x: 0, y: 0, width: 1180, height: 800))
        window.delegate = self
        if !window.setFrameUsingName(Self.frameName) { window.center() }
        window.setFrameAutosaveName(Self.frameName)
    }

    // MARK: Anzeigen und Laden

    func show() {
        guard MainWindowSettings.enabled else {
            openWebsite()
            return
        }
        if webView == nil {
            makeWebView()
            loadRoot()
        }
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        if let webView, !errorShown { window.makeFirstResponder(webView) }
        onVisibilityChange?(true)
    }

    func close() { window.close() }

    func reload() {
        guard let webView else { return }
        if errorShown || webView.url == nil {
            loadRoot()
        } else {
            webView.reload()
        }
    }

    func serverChanged() {
        guard webView != nil else { return }
        pending = nil
        loadRoot()
    }

    /// Führt JavaScript in der Web-App aus, notfalls nach dem Laden der Startseite.
    func run(_ script: String) {
        show()
        guard MainWindowSettings.enabled, let webView else { return }
        let path = webView.url?.path
        let atRoot = path == "/" || path == ""
        if atRoot && !webView.isLoading && !errorShown {
            evaluate(script)
            return
        }
        pending = script
        // Auf /login nicht neu laden (Eingaben blieben sonst nicht stehen); ein laufendes Laden abwarten.
        if !errorShown && (path == "/login" || (atRoot && webView.isLoading)) { return }
        loadRoot()
    }

    private func evaluate(_ script: String) {
        webView?.evaluateJavaScript(script) { _, error in
            if let error { NSLog("JavaScript fehlgeschlagen: %@", error.localizedDescription) }
        }
    }

    private func loadRoot() {
        guard let webView else { return }
        guard let url = URL(string: ServerSettings.base + "/") else {
            showError("Ungültige Server-Adresse")
            return
        }
        webView.load(URLRequest(url: url))
    }

    private func makeWebView() {
        guard let container = window.contentView else { return }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = WKWebsiteDataStore.default()  // Login-Cookie wie bei den Panels
        config.mediaTypesRequiringUserActionForPlayback = []
        config.preferences.isElementFullscreenEnabled = true
        config.preferences.inactiveSchedulingPolicy = WKPreferences.InactiveSchedulingPolicy.none
        config.applicationNameForUserAgent = "BiangMac/2.0"

        let view = WKWebView(frame: container.bounds, configuration: config)
        view.autoresizingMask = [.width, .height]
        view.navigationDelegate = self
        view.uiDelegate = self
        view.allowsBackForwardNavigationGestures = true
        view.isInspectable = true
        view.pageZoom = CGFloat(zoom)
        container.addSubview(view)
        webView = view

        // Fensterfarbe folgt der Seite; window.appearance bleibt frei für das Thema „System“.
        observations = [
            view.observe(\.themeColor, options: [.initial, .new]) { [weak self] _, _ in
                MainActor.assumeIsolated { self?.applyThemeColor() }
            },
        ]
    }

    private func applyThemeColor() {
        guard let webView else { return }
        let color = webView.themeColor ?? NSColor.windowBackgroundColor
        window.backgroundColor = color
        webView.underPageBackgroundColor = color
    }

    // MARK: Zoom

    private var zoom: Double {
        let stored = UserDefaults.standard.double(forKey: Self.zoomKey)
        return stored > 0 ? min(max(stored, 0.6), 2.0) : 1.0
    }

    func zoomIn() { setZoom(zoom + 0.1) }

    func zoomOut() { setZoom(zoom - 0.1) }

    func zoomReset() { setZoom(1.0) }

    private func setZoom(_ value: Double) {
        let rounded = min(max((value * 10).rounded() / 10, 0.6), 2.0)
        UserDefaults.standard.set(rounded, forKey: Self.zoomKey)
        webView?.pageZoom = CGFloat(rounded)
    }

    // MARK: Fehleranzeige

    private func showError(_ text: String) {
        if errorView == nil { makeErrorView() }
        errorDetail?.stringValue = text
        if !errorShown, let box = errorView {
            errorShown = true
            errorGeneration += 1
            box.passesClicks = false
            if box.isHidden {
                box.alphaValue = 0
                box.isHidden = false
            }
            NSAnimationContext.runAnimationGroup { context in
                context.duration = Motion.reduced ? 0 : 0.2
                context.timingFunction = CAMediaTimingFunction(name: .easeOut)
                box.animator().alphaValue = 1
            }
        }
        guard retry == nil else { return }
        retry = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 10_000_000_000)
                guard !Task.isCancelled, let self else { return }
                // Einen noch laufenden Versuch nicht abbrechen.
                if self.webView?.isLoading == false { self.loadRoot() }
            }
        }
    }

    private func hideError() {
        retry?.cancel()
        retry = nil
        guard errorShown, let box = errorView else { return }
        errorShown = false
        errorGeneration += 1
        let current = errorGeneration
        box.passesClicks = true
        NSAnimationContext.runAnimationGroup({ context in
            context.duration = Motion.reduced ? 0 : 0.16
            context.timingFunction = CAMediaTimingFunction(name: .easeIn)
            box.animator().alphaValue = 0
        }, completionHandler: { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.errorGeneration == current else { return }
                self.errorView?.isHidden = true
            }
        })
    }

    private func makeErrorView() {
        guard let container = window.contentView else { return }
        let box = ErrorBox(frame: container.bounds)
        box.wantsLayer = true
        box.isHidden = true
        box.boxType = .custom
        box.titlePosition = .noTitle
        box.borderWidth = 0
        box.cornerRadius = 0
        box.contentViewMargins = .zero
        box.fillColor = .windowBackgroundColor
        box.autoresizingMask = [.width, .height]

        let headline = NSTextField(labelWithString: "Keine Verbindung")
        headline.font = .boldSystemFont(ofSize: 17)
        let detail = NSTextField(wrappingLabelWithString: "")
        detail.textColor = .secondaryLabelColor
        detail.alignment = .center
        let button = NSButton(title: "Erneut versuchen", target: self, action: #selector(retryNow))
        let stack = NSStackView(views: [headline, detail, button])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 10
        stack.translatesAutoresizingMaskIntoConstraints = false

        if let content = box.contentView {
            content.addSubview(stack)
            NSLayoutConstraint.activate([
                stack.centerXAnchor.constraint(equalTo: content.centerXAnchor),
                stack.centerYAnchor.constraint(equalTo: content.centerYAnchor),
                detail.widthAnchor.constraint(equalToConstant: 340),
            ])
        }
        container.addSubview(box)
        errorView = box
        errorDetail = detail
    }

    @objc private func retryNow() { loadRoot() }

    // MARK: Fenster

    func windowWillClose(_ notification: Notification) {
        guard let closing = notification.object as? NSWindow else { return }
        if closing === window {
            pending = nil
            NSApp.setActivationPolicy(.accessory)
            onVisibilityChange?(false)
            return
        }
        // Erst nach dem Schließen freigeben.
        DispatchQueue.main.async { [weak self] in self?.dropPopup(closing) }
    }

    private func dropPopup(_ closing: NSWindow) {
        guard let index = popups.firstIndex(where: { $0.window === closing }) else { return }
        let popup = popups.remove(at: index)
        popup.titleObservation.invalidate()
        popup.webView.navigationDelegate = nil
        popup.webView.uiDelegate = nil
        popup.webView.stopLoading()
    }

    /// In der installierten Web-App (#1996), ohne sie im Browser.
    private func openWebsite() {
        let base = base
        guard let app = installedWebApp(base: base) else {
            NSWorkspace.shared.open(base)
            return
        }
        NSWorkspace.shared.openApplication(at: app, configuration: NSWorkspace.OpenConfiguration()) { _, error in
            guard let error else { return }
            NSLog("Web-App nicht geöffnet: \(error)")
            NSWorkspace.shared.open(base)
        }
    }

    // MARK: Navigation

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        // Ohne Zielframe folgt createWebViewWith.
        guard let url = action.request.url, let frame = action.targetFrame else { return decisionHandler(.allow) }
        let scheme = url.scheme?.lowercased() ?? ""
        if !frame.isMainFrame && (scheme == "http" || scheme == "https") { return decisionHandler(.allow) }
        switch classify(url, base: base) {
        case .inApp:
            decisionHandler(.allow)
        case .external:
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
        case .block:
            decisionHandler(.cancel)
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        if webView === self.webView, navigationResponse.isForMainFrame,
           let response = navigationResponse.response as? HTTPURLResponse, response.statusCode >= 500 {
            showError("HTTP \(response.statusCode)")
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        if webView === self.webView { hideError() }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard webView === self.webView else { return }
        hideError()
        onLoad?()
        let path = webView.url?.path
        if (path == "/" || path == ""), let script = pending {
            pending = nil
            evaluate(script)
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadFailed(webView, error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loadFailed(webView, error)
    }

    private func loadFailed(_ failed: WKWebView, _ error: Error) {
        let ns = error as NSError
        // Abgebrochen bzw. selbst verworfen (HTTP 5xx, externer Link).
        if ns.domain == NSURLErrorDomain && ns.code == NSURLErrorCancelled { return }
        if ns.domain == "WebKitErrorDomain" && ns.code == 102 { return }
        guard failed === webView else {
            NSLog("Zusatzfenster: Laden fehlgeschlagen: %@", error.localizedDescription)
            return
        }
        showError(error.localizedDescription)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }

    // MARK: Zusatzfenster

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard let url = navigationAction.request.url,
              !url.absoluteString.isEmpty, url.absoluteString != "about:blank" else { return nil }
        switch classify(url, base: base) {
        case .external:
            NSWorkspace.shared.open(url)
            return nil
        case .block:
            return nil
        case .inApp:
            break
        }

        let size = NSSize(width: windowFeatures.width?.doubleValue ?? 460,
                          height: windowFeatures.height?.doubleValue ?? 680)
        let popupWindow = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                                   styleMask: [.titled, .closable, .miniaturizable, .resizable],
                                   backing: .buffered, defer: true)
        popupWindow.isReleasedWhenClosed = false
        popupWindow.tabbingMode = .disallowed
        popupWindow.delegate = self

        let view = WKWebView(frame: NSRect(origin: .zero, size: size), configuration: configuration)
        view.navigationDelegate = self
        view.uiDelegate = self
        view.isInspectable = true
        popupWindow.contentView = view

        let observation = view.observe(\.title, options: [.initial, .new]) { [weak popupWindow] observed, _ in
            MainActor.assumeIsolated {
                let title = observed.title ?? ""
                popupWindow?.title = title.isEmpty ? "Biangbiang" : title
            }
        }
        popups.append(Popup(window: popupWindow, webView: view, titleObservation: observation))
        popupWindow.center()
        popupWindow.makeKeyAndOrderFront(nil)
        return view
    }

    func webViewDidClose(_ webView: WKWebView) {
        popups.first { $0.webView === webView }?.window.close()
    }

    // MARK: Dialoge der Seite

    /// Als Blatt am Fenster der Seite; ohne sichtbares Fenster kommt nil zurück.
    private func present(_ alert: NSAlert, on webView: WKWebView,
                         completion: @escaping (NSApplication.ModalResponse?) -> Void) {
        guard let window = webView.window, window.isVisible || window.isMiniaturized else { return completion(nil) }
        alert.beginSheetModal(for: window) { completion($0) }
    }

    private func makeAlert(_ message: String, cancel: Bool) -> NSAlert {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        if cancel { alert.addButton(withTitle: "Abbrechen") }
        return alert
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor () -> Void) {
        present(makeAlert(message, cancel: false), on: webView) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor (Bool) -> Void) {
        present(makeAlert(message, cancel: true), on: webView) { response in
            completionHandler(response == .alertFirstButtonReturn)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor (String?) -> Void) {
        let alert = makeAlert(prompt, cancel: true)
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.window.initialFirstResponder = field
        present(alert, on: webView) { response in
            completionHandler(response == .alertFirstButtonReturn ? field.stringValue : nil)
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor ([URL]?) -> Void) {
        guard let window = webView.window else { return completionHandler(nil) }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    // Mikrofon für die Spracheingabe: auf dem eigenen Server ohne Rückfrage.
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping @MainActor (WKPermissionDecision) -> Void) {
        decisionHandler(origin.host == base.host ? .grant : .prompt)
    }
}
