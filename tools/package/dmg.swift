// Installer art and Finder's one-window disk layout. Build tool only. No Finder or accessibility access.
import AppKit
import ImageIO
import UniformTypeIdentifiers

let width = 640, height = 380, left = 158, right = 482, row = 178, icon = 120
let title = "Viventium AI", folder = ".background", file = "Install.tiff"

func paint(_ layout: URL, over picture: URL) throws {
    guard let art = NSImage(contentsOf: picture) else { throw CocoaError(.fileReadNoSuchFile) }
    let directory = layout.appendingPathComponent(folder)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
    let url = directory.appendingPathComponent(file)
    let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.tiff.identifier as CFString, 2, nil)!
    let space = CGColorSpace(name: CGColorSpace.sRGB)!
    func color(_ rgb: Int) -> NSColor {
        NSColor(srgbRed: CGFloat(rgb >> 16) / 255, green: CGFloat((rgb >> 8) & 255) / 255,
                blue: CGFloat(rgb & 255) / 255, alpha: 1)
    }
    // Inter Tight ships in the app for this picture alone: the app itself is set in the system's face.
    let font = layout.appendingPathComponent(
        "\(title).app/Contents/Resources/Light/call/ui/fonts/InterTight-Variable.woff2")
    // (no other face: art in a stand-in font is a different design, so a layout without the app's font stops here)
    guard let descriptor = (try? Data(contentsOf: font)).flatMap({ CTFontManagerCreateFontDescriptorFromData($0 as CFData) }),
          (CTFontDescriptorCopyAttribute(descriptor, kCTFontFamilyNameAttribute) as? String) == "Inter Tight" else {
        FileHandle.standardError.write("Installer art needs Inter Tight from the app: \(font.path)\n".data(using: .utf8)!)
        exit(1)
    }
    func inter(_ size: CGFloat, _ weight: Int) -> NSFont {
        let weighted = CTFontDescriptorCreateCopyWithVariation(descriptor, 0x77676874 as CFNumber, CGFloat(weight)) // wght
        return CTFontCreateWithFontDescriptor(weighted, size, nil)
    }
    let face = inter(26, 620)
    let instruction = NSMutableAttributedString(string: "Drag \(title) to Applications",
        attributes: [.font: face, .kern: -0.6, .foregroundColor: color(0x1d1d1f)])
    instruction.addAttribute(.foregroundColor, value: color(0x7f6c58),
                             range: (instruction.string as NSString).range(of: title))
    // Until Apple has checked the app, macOS stops its first open, with Move to Trash in blue. The way on, where the
    // person still looks: under the drag (Done, then System Settings, Privacy & Security, its blocked line and Open Anyway).
    let hint = NSAttributedString(string: "If the first open is stopped: Done, then System Settings › Privacy & Security",
        attributes: [.font: inter(12, 520), .foregroundColor: color(0x1d1d1f)])
    let blocked = NSAttributedString(string: "“\(title)” was blocked to protect your Mac.",
        attributes: [.font: inter(12, 480), .foregroundColor: color(0x1d1d1f)])
    let anyway = NSAttributedString(string: "Open Anyway",
        attributes: [.font: inter(12, 620), .foregroundColor: color(0xffffff)])
    for scale in [1, 2] {
        let context = CGContext(data: nil, width: scale * width, height: scale * height, bitsPerComponent: 8,
                                bytesPerRow: 0, space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        context.scaleBy(x: CGFloat(scale), y: CGFloat(scale))
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: false)
        let canvas = CGRect(x: 0, y: 0, width: width, height: height)
        // The picture (drag-window.webp, 1280 by 760, no words on it): a ribbon of glass leaves the app, loops once and
        // lands in Applications, so no arrow is drawn. Finder writes its own labels under the icons in black: that part
        // is bare pearl.
        art.draw(in: canvas)
        // The Open Anyway picture: a white pill with Settings' own line and its button in ink, as on the site's light page.
        // No outlines.
        // (Finder takes its title bar, 32 pt, from the window's height: nothing of ours there, and 13 pt clear above it)
        hint.draw(at: NSPoint(x: (CGFloat(width) - hint.size().width) / 2, y: 88))
        let pad: CGFloat = 16, end: CGFloat = 6, gap: CGFloat = 16, buttonWidth = anyway.size().width + 28
        let cardWidth = pad + blocked.size().width + gap + buttonWidth + end
        let card = NSRect(x: (CGFloat(width) - cardWidth) / 2, y: 45, width: cardWidth, height: 34)
        NSGraphicsContext.saveGraphicsState()
        let lift = NSShadow()  // (a shadow is in pixels, not in the context's points)
        lift.shadowColor = NSColor(white: 0, alpha: 0.12)
        lift.shadowBlurRadius = 6 * CGFloat(scale)
        lift.shadowOffset = NSSize(width: 0, height: -scale)
        lift.set()
        color(0xffffff).setFill()
        NSBezierPath(roundedRect: card, xRadius: 17, yRadius: 17).fill()
        NSGraphicsContext.restoreGraphicsState()
        blocked.draw(at: NSPoint(x: card.minX + pad, y: card.midY - blocked.size().height / 2))
        let button = NSRect(x: card.maxX - end - buttonWidth, y: card.midY - 11, width: buttonWidth, height: 22)
        color(0x1d1d1f).setFill()
        NSBezierPath(roundedRect: button, xRadius: 11, yRadius: 11).fill()
        anyway.draw(at: NSPoint(x: button.midX - anyway.size().width / 2, y: button.midY - anyway.size().height / 2))

        instruction.draw(at: NSPoint(x: (CGFloat(width) - instruction.size().width) / 2, y: 300))

        NSGraphicsContext.restoreGraphicsState()
        let dpi = scale * 72
        let options: [CFString: Any] = [kCGImagePropertyDPIWidth: dpi, kCGImagePropertyDPIHeight: dpi,
            kCGImagePropertyTIFFDictionary: [kCGImagePropertyTIFFCompression: 5]]
        CGImageDestinationAddImage(dest, context.makeImage()!, options as CFDictionary)
    }
    guard CGImageDestinationFinalize(dest) else { throw CocoaError(.fileWriteUnknown) }
}

// Finder stores its icon-view background as an AliasRecord, not a path to the build directory.
// Bind the two catalog IDs and creation dates after copying into the actual HFS+ volume.
func be<T: FixedWidthInteger>(_ number: T) -> Data {
    withUnsafeBytes(of: number.bigEndian) { Data($0) }
}
func words(_ numbers: UInt32...) -> Data { numbers.reduce(into: Data()) { $0 += be($1) } }
func text(_ string: String) -> Data { Data(string.utf8) }

func backgroundAlias(volume: URL, parent: URL, image: URL) throws -> Data {
    func info(_ url: URL) throws -> (id: UInt32, created: UInt32) {
        let a = try FileManager.default.attributesOfItem(atPath: url.path)
        guard let ino = a[.systemFileNumber] as? NSNumber, let id = UInt32(exactly: ino.uint64Value),
              let date = a[.creationDate] as? Date else { throw CocoaError(.fileReadCorruptFile) }
        // HFS+ uses seconds since January 1904.
        return (id, UInt32(date.timeIntervalSince1970 + 2_082_844_800))
    }
    func fixed(_ s: String, _ count: Int) -> Data {
        Data([UInt8(s.utf8.count)]) + text(s) + Data(count: count - s.utf8.count - 1)
    }
    let disk = try info(volume), directory = try info(parent), target = try info(image)
    var record = words(0, 2) + be(UInt16(0)) + fixed(title, 28)
    record += words(disk.created) + text("H+") + be(UInt16(0)) + words(directory.id)
    record += fixed(file, 64) + words(target.id, target.created, 0, 0, UInt32.max) + Data(count: 16)
    func tag(_ code: UInt16, _ data: Data) {
        record += be(code) + be(UInt16(data.count)) + data
        if data.count % 2 != 0 { record.append(0) }
    }
    tag(0, text(folder))
    tag(16, be(UInt64(disk.created) << 16))
    tag(17, be(UInt64(target.created) << 16))
    tag(1, words(directory.id))
    tag(2, text(title + ":" + folder + ":\0" + file))
    tag(14, be(UInt16(file.utf16.count)) + file.data(using: .utf16BigEndian)!)
    tag(15, be(UInt16(title.utf16.count)) + title.data(using: .utf16BigEndian)!)
    tag(18, text("/" + folder + "/" + file))
    tag(19, text("/Volumes/" + title))
    tag(UInt16.max, Data())
    record.replaceSubrange(4..<6, with: be(UInt16(record.count)))
    return record
}

// A single DSDB leaf with four view records, then the two real drag targets in Finder sort order.
// See the DS_Store format notes at https://ds-store.readthedocs.io/en/latest/reverse.html
func finderStore(_ alias: Data) throws -> Data {
    var page = words(0, 6)
    func entry(_ name: String, _ code: String, _ value: Data) {
        page += words(UInt32(name.utf16.count)) + name.data(using: .utf16BigEndian)! + text(code)
        if code.hasSuffix("blob") { page += words(UInt32(value.count)) }
        page += value
    }
    func plist(_ dictionary: [String: Any]) throws -> Data {
        try PropertyListSerialization.data(fromPropertyList: dictionary, format: .binary, options: 0)
    }
    entry(".", "bwspblob", try plist([
        // (counted from the screen's bottom: high up, so that the Applications window, which opens a little below this
        // one, leaves the site's step on Open Anyway in sight)
        "WindowBounds": "{{340, 450}, {\(width), \(height)}}", "ShowToolbar": false, "ShowSidebar": false,
        "ContainerShowSidebar": false, "ShowTabView": false, "ShowPathbar": false, "ShowStatusBar": false,
        "SidebarWidth": 0, "PreviewPaneVisibility": false]))
    entry(".", "icvltype", text("icnv"))
    entry(".", "icvpblob", try plist([
        "viewOptionsVersion": 1, "backgroundType": 2, "backgroundImageAlias": alias,
        // Use a complete icon view palette even when an image is selected.
        "backgroundColorRed": 1.0, "backgroundColorGreen": 1.0, "backgroundColorBlue": 1.0,
        "arrangeBy": "none", "gridOffsetX": 0.0, "gridOffsetY": 0.0, "gridSpacing": 100.0,
        "showIconPreview": true, "showItemInfo": false, "labelOnBottom": true, "textSize": 14.0,
        "iconSize": Double(icon), "scrollPositionX": 0.0, "scrollPositionY": 0.0]))
    entry(".", "vSrnlong", words(1))
    entry("Applications", "Ilocblob", words(UInt32(right), UInt32(row), UInt32.max, 0xffff0000))
    entry(title + ".app", "Ilocblob", words(UInt32(left), UInt32(row), UInt32.max, 0xffff0000))
    guard page.count <= 4096 else { throw CocoaError(.fileWriteOutOfSpace) }
    // Buddy block addresses (relative to byte 4) store log2(size) in the low five bits.
    // Header, superblock, allocator and leaf occupy [0,32), [32,64), [2048,4096), [4096,8192).
    var store = words(1) + text("Bud1") + words(2048, 2048, 2048, 0x100c, 0x87, 0x200b, 0)
    store += words(2, 0, 6, 1, 4096)
    store.count = 2052
    store += words(3, 0, 2048 | 11, 32 | 5, 4096 | 12)
    store.count = 3084
    store += words(1) + Data([4]) + text("DSDB") + words(1)
    for i in 0..<32 {
        store += (6...10).contains(i) || (13...30).contains(i) ? words(1, 1 << i) : words(0)
    }
    store.count = 4100
    store += page
    store.count = 8196
    return store
}

func layout(_ volume: URL) throws {
    let parent = volume.appendingPathComponent(folder)
    let image = parent.appendingPathComponent(file)
    let alias = try backgroundAlias(volume: volume, parent: parent, image: image)
    try finderStore(alias).write(to: volume.appendingPathComponent(".DS_Store"), options: .withoutOverwriting)
}
let step = CommandLine.arguments.dropFirst().first
guard CommandLine.arguments.count == (step == "art" ? 4 : 3) else { exit(2) }
let root = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
switch step {
case "art": try paint(root, over: URL(fileURLWithPath: CommandLine.arguments[3]))
case "layout": try layout(root)
default: exit(2)
}
