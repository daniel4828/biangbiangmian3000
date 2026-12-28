// Zeichnet das App-Symbol von "Biangbiang" (1024×1024 PNG): dasselbe 𰻞 wie Web-App und Android-App,
// auf dem Himmelblau aller Menüleisten-Apps (app-standards/design.md).
// Aufruf: swift make_icon.swift <ausgabe.png> <app-icon.svg>
import AppKit

let white = "fill=\"#ffffff\""
guard CommandLine.arguments.count == 3,
      let svg = try? String(contentsOfFile: CommandLine.arguments[2], encoding: .utf8), svg.contains(white),
      let logo = NSImage(data: Data(svg.replacingOccurrences(of: white, with: "fill=\"#BFE4FB\"").utf8)) else {
    FileHandle.standardError.write(Data("Aufruf: swift make_icon.swift <ausgabe.png> <app-icon.svg>\n".utf8))
    exit(1)
}

let size = 1024
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
                           bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                           colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let ctx = NSGraphicsContext.current!.cgContext

// macOS-Raster: Symbolkörper 824×824 mittig, Eckenradius ~185.
let body = CGRect(x: 100, y: 100, width: 824, height: 824)
let shape = NSBezierPath(roundedRect: body, xRadius: 185, yRadius: 185)

ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: NSColor(white: 0, alpha: 0.35).cgColor)
NSColor(srgbRed: 0xBF / 255, green: 0xE4 / 255, blue: 0xFB / 255, alpha: 1).setFill()
shape.fill()
ctx.restoreGState()

// Die SVG bringt Grund (weiß, oben ersetzt) und Rand um das Zeichen schon mit.
ctx.saveGState()
shape.addClip()
logo.draw(in: body)
ctx.restoreGState()

NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
