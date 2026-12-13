import AppKit

func drawIcon(_ size: Int, bold: Bool = false) -> NSImage {
    let s = CGFloat(size)
    let img = NSImage(size: NSSize(width: s, height: s))
    img.lockFocus()
    // rounded background
    let bg = NSBezierPath(roundedRect: NSRect(x: 0, y: 0, width: s, height: s),
                          xRadius: s * 0.22, yRadius: s * 0.22)
    NSColor(calibratedRed: 0.10, green: 0.13, blue: 0.20, alpha: 1).setFill()
    bg.fill()
    // switch arrows in white
    NSColor.white.setStroke()
    let p = NSBezierPath()
    p.lineWidth = s * (bold ? 0.075 : 0.062)
    p.lineCapStyle = .round
    p.lineJoinStyle = .round
    let m: CGFloat = s * 0.26
    // top arrow pointing right
    p.move(to: NSPoint(x: m, y: s * 0.63))
    p.line(to: NSPoint(x: s - m, y: s * 0.63))
    p.move(to: NSPoint(x: s - m - s * 0.12, y: s * 0.63 + s * 0.10))
    p.line(to: NSPoint(x: s - m, y: s * 0.63))
    p.line(to: NSPoint(x: s - m - s * 0.12, y: s * 0.63 - s * 0.10))
    // bottom arrow pointing left
    p.move(to: NSPoint(x: s - m, y: s * 0.37))
    p.line(to: NSPoint(x: m, y: s * 0.37))
    p.move(to: NSPoint(x: m + s * 0.12, y: s * 0.37 + s * 0.10))
    p.line(to: NSPoint(x: m, y: s * 0.37))
    p.line(to: NSPoint(x: m + s * 0.12, y: s * 0.37 - s * 0.10))
    p.stroke()
    img.unlockFocus()
    return img
}

let sizes = [16, 32, 128, 256, 512]
let dir = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "/tmp/ghswitcher.iconset"
try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
for n in sizes {
    let png = drawIcon(n).tiffRepresentation.flatMap { NSBitmapImageRep(data: $0) }?
        .representation(using: .png, properties: [:])
    try? png?.write(to: URL(fileURLWithPath: "\(dir)/icon_\(n)x\(n).png"))
    let png2 = drawIcon(n * 2, bold: true).tiffRepresentation.flatMap { NSBitmapImageRep(data: $0) }?
        .representation(using: .png, properties: [:])
    try? png2?.write(to: URL(fileURLWithPath: "\(dir)/icon_\(n)x\(n)@2x.png"))
}
print("iconset created at \(dir)")
