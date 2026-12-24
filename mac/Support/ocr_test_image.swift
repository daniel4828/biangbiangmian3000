// Testbild für die CI-Texterkennung: schwarzer Text (28 pt) auf weißem Grund.
// Aufruf: swift ocr_test_image.swift <ausgabe.png> <text>   ("\n" im Text = neue Zeile)
import AppKit

guard CommandLine.arguments.count == 3 else {
    FileHandle.standardError.write(Data("Aufruf: ocr_test_image.swift <ausgabe.png> <text>\n".utf8))
    exit(2)
}
let out = CommandLine.arguments[1]
let text = NSAttributedString(string: CommandLine.arguments[2].replacingOccurrences(of: "\\n", with: "\n"),
                              attributes: [.font: NSFont.systemFont(ofSize: 28), .foregroundColor: NSColor.black])
let size = text.size()
let width = Int(size.width.rounded(.up)) + 80
let height = Int(size.height.rounded(.up)) + 80

let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
                           bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                           colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
NSColor.white.setFill()
NSRect(x: 0, y: 0, width: width, height: height).fill()
text.draw(in: NSRect(x: 40, y: 40, width: size.width.rounded(.up) + 1, height: size.height.rounded(.up)))
NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
