// Bildschirmbereich aufnehmen und den Text darin mit Vision erkennen (#1933).
import AppKit
import ImageIO
import Vision

enum ScreenOCR {
    struct Failure: LocalizedError {
        let errorDescription: String?
    }

    enum Capture {
        case image(CGImage)
        case cancelled
        case noPermission
        case busy
    }

    /// Eine erkannte Zeile; box in Pixeln, Ursprung unten links.
    struct Line {
        let text: String
        let box: CGRect
    }

    @MainActor private static var capturing = false

    @MainActor
    static func captureRegion() async throws -> Capture {
        guard !capturing else { return .busy }
        guard CGPreflightScreenCaptureAccess() else {
            _ = CGRequestScreenCaptureAccess()
            return .noPermission
        }
        capturing = true
        defer { capturing = false }

        let url = FileManager.default.temporaryDirectory.appendingPathComponent("biang-ocr-\(UUID().uuidString).png")
        defer { try? FileManager.default.removeItem(at: url) }  // fehlt nach Abbruch
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        process.arguments = ["-i", "-s", "-x", url.path]
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            process.terminationHandler = { _ in continuation.resume() }
            do {
                try process.run()
            } catch {
                process.terminationHandler = nil
                continuation.resume(throwing: error)
            }
        }
        // Keine Datei: Der Nutzer hat mit Esc abgebrochen.
        guard FileManager.default.fileExists(atPath: url.path) else { return .cancelled }
        return .image(try loadImage(url))
    }

    static func loadImage(_ url: URL) throws -> CGImage {
        let data = try Data(contentsOf: url)
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
            throw Failure(errorDescription: "Bild nicht lesbar: \(url.path)")
        }
        return image
    }

    @MainActor private static var warming = false

    /// Lädt die Erkennungsmodelle. Nach jeder Installation übersetzt macOS sie neu, für kleine und große
    /// Bilder getrennt je etwa 27 s; ohne Vorwärmen fiel das in die erste Aufnahme (#1991).
    @MainActor
    static func prewarm() {
        guard !warming else { return }
        warming = true
        Task {
            await Task.detached(priority: .userInitiated) {
                for (width, height) in [(300, 60), (1200, 900)] {
                    guard let image = sample(width: width, height: height) else { continue }
                    do { _ = try recognize(image) } catch { NSLog("Texterkennung nicht vorgewärmt: \(error)") }
                }
            }.value
            warming = false
        }
    }

    /// Weißes Bild mit etwas Text: Ohne Text lädt Vision nur einen Teil der Modelle.
    private static func sample(width: Int, height: Int) -> CGImage? {
        guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        context.setFillColor(.white)
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        let line = CTLineCreateWithAttributedString(NSAttributedString(
            string: "今天天气很好 Hallo", attributes: [.font: NSFont.systemFont(ofSize: 26)]))
        for y in stride(from: 20, to: height - 20, by: 60) {
            context.textPosition = CGPoint(x: 12, y: y)
            CTLineDraw(line, context)
        }
        return context.makeImage()
    }

    /// Blockiert: nicht im Hauptthread der laufenden App aufrufen.
    static func recognize(_ image: CGImage) throws -> String {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = true
        request.automaticallyDetectsLanguage = true
        request.recognitionLanguages = ["zh-Hans", "de-DE", "es-ES", "fr-FR", "en-US"]
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        let width = CGFloat(image.width)
        let height = CGFloat(image.height)
        let lines = (request.results ?? []).compactMap { observation -> Line? in
            guard let candidate = observation.topCandidates(1).first else { return nil }
            let box = observation.boundingBox
            return Line(text: candidate.string,
                        box: CGRect(x: box.minX * width, y: box.minY * height,
                                    width: box.width * width, height: box.height * height))
        }
        return joinLines(lines)
    }

    /// Fügt Zeilen eines Absatzes zusammen, Absätze werden durch "\n" getrennt.
    static func joinLines(_ lines: [Line]) -> String {
        // Erst Blöcke nach Lage bilden, dann innerhalb eines Blocks an kurzen Zeilen trennen.
        var blocks: [[Line]] = []
        for line in lines {
            if let previous = blocks.last?.last, adjacent(previous.box, line.box) {
                blocks[blocks.count - 1].append(line)
            } else {
                blocks.append([line])
            }
        }
        var result = ""
        for block in blocks {
            let left = block.map(\.box.minX).min() ?? 0
            let right = block.map(\.box.maxX).max() ?? 0
            for (index, line) in block.enumerated() {
                if index > 0, block[index - 1].box.maxX - left >= 0.85 * (right - left) {
                    result = join(result, line.text)
                } else {
                    if !result.isEmpty { result += "\n" }
                    result += line.text
                }
            }
        }
        return result
    }

    private static func adjacent(_ upper: CGRect, _ lower: CGRect) -> Bool {
        let height = (upper.height + lower.height) / 2
        let gap = upper.minY - lower.maxY
        return abs(upper.minX - lower.minX) < 1.5 * height
            && gap < 0.8 * height && gap > -0.5 * height
            && min(upper.height, lower.height) > 0.7 * max(upper.height, lower.height)
    }

    private static func join(_ first: String, _ second: String) -> String {
        if first.hasSuffix("-"), second.first?.isLowercase == true { return String(first.dropLast()) + second }
        if isCJK(first.unicodeScalars.last) || isCJK(second.unicodeScalars.first) { return first + second }
        return first + " " + second
    }

    /// Hanzi und Zeichen voller Breite: dazwischen steht kein Leerzeichen.
    private static func isCJK(_ scalar: Unicode.Scalar?) -> Bool {
        guard let value = scalar?.value else { return false }
        return (0x2E80...0x9FFF).contains(value) || (0xF900...0xFAFF).contains(value)
            || (0xFF00...0xFFEF).contains(value) || (0x20000...0x3FFFF).contains(value)
    }
}
