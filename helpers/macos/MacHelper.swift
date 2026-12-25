import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

// MARK: - JSON Output Helpers

func printJSON(_ object: Any) {
    do {
        let data = try JSONSerialization.data(withJSONObject: object, options: [])
        if let str = String(data: data, encoding: .utf8) {
            print(str)
        }
    } catch {
        print("{\"error\":\"serialization_failed\"}")
    }
}

func failJSON(_ message: String, code: Int32 = 1) -> Never {
    printJSON(["error": message])
    exit(code)
}

// MARK: - AX Attribute Helpers

func axCopyValue(_ element: AXUIElement, _ attr: String) -> CFTypeRef? {
    var value: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(element, attr as CFString, &value)
    return err == .success ? value : nil
}

func axString(_ element: AXUIElement, _ attr: String) -> String {
    guard let ref = axCopyValue(element, attr) else { return "" }
    if let s = ref as? String { return s }
    if let n = ref as? NSNumber { return n.stringValue }
    return ""
}

func axBool(_ element: AXUIElement, _ attr: String, defaultValue: Bool = false) -> Bool {
    guard let ref = axCopyValue(element, attr) else { return defaultValue }
    if let b = ref as? Bool { return b }
    if let n = ref as? NSNumber { return n.boolValue }
    return defaultValue
}

func axBounds(_ element: AXUIElement) -> [Int] {
    var pos = CGPoint.zero
    var size = CGSize.zero
    if let posRef = axCopyValue(element, kAXPositionAttribute) {
        AXValueGetValue(posRef as! AXValue, .cgPoint, &pos)
    }
    if let sizeRef = axCopyValue(element, kAXSizeAttribute) {
        AXValueGetValue(sizeRef as! AXValue, .cgSize, &size)
    }
    return [Int(pos.x.rounded()), Int(pos.y.rounded()), Int(size.width.rounded()), Int(size.height.rounded())]
}

func axActions(_ element: AXUIElement) -> [String] {
    var names: CFArray?
    guard AXUIElementCopyActionNames(element, &names) == .success,
          let list = names as? [String] else {
        return []
    }
    return list
}

// MARK: - Native CGEvent Input Helpers

func cgClick(x: Double, y: Double, doubleClick: Bool) -> Bool {
    let pt = CGPoint(x: x, y: y)
    guard let src = CGEventSource(stateID: .hidSystemState) else { return false }
    let clicks = doubleClick ? 2 : 1
    for i in 1...clicks {
        guard let down = CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: pt, mouseButton: .left),
              let up = CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: pt, mouseButton: .left) else {
            return false
        }
        down.setIntegerValueField(.mouseEventClickState, value: Int64(i))
        up.setIntegerValueField(.mouseEventClickState, value: Int64(i))
        down.post(tap: .cghidEventTap)
        usleep(35_000)
        up.post(tap: .cghidEventTap)
        if i < clicks { usleep(50_000) }
    }
    return true
}

func cgScroll(x: Double, y: Double, notches: Int32) -> Bool {
    let pt = CGPoint(x: x, y: y)
    guard let src = CGEventSource(stateID: .hidSystemState) else { return false }
    if let move = CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: pt, mouseButton: .left) {
        move.post(tap: .cghidEventTap)
    }
    let steps = 4
    let perStep = notches * 3
    for _ in 0..<steps {
        guard let ev = CGEvent(scrollWheelEvent2Source: src, units: .line, wheelCount: 1, wheel1: perStep, wheel2: 0, wheel3: 0) else {
            return false
        }
        ev.post(tap: .cghidEventTap)
        usleep(18_000)
    }
    return true
}

func cgTypeText(_ text: String) -> Bool {
    guard let src = CGEventSource(stateID: .hidSystemState) else { return false }
    let utf16 = Array(text.utf16)
    var index = 0
    while index < utf16.count {
        let chunkEnd = min(index + 16, utf16.count)
        let chunk = Array(utf16[index..<chunkEnd])
        guard let down = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: true),
              let up = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: false) else {
            return false
        }
        down.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: chunk)
        up.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: chunk)
        down.post(tap: .cghidEventTap)
        up.post(tap: .cghidEventTap)
        usleep(12_000)
        index = chunkEnd
    }
    return true
}

// MARK: - Commands

func cmdPermissions() {
    let ax = AXIsProcessTrusted()
    let screen = CGPreflightScreenCaptureAccess()
    printJSON([
        "accessibility": ax,
        "screen_recording": screen,
    ])
}

func cmdListWindows() {
    let activePid = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    guard let infoList = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
        printJSON([])
        return
    }

    var results: [[String: Any]] = []
    for info in infoList {
        guard let layer = info[kCGWindowLayer as String] as? Int, layer == 0 else { continue }
        guard let wid = info[kCGWindowNumber as String] as? Int else { continue }
        guard let pid = info[kCGWindowOwnerPID as String] as? Int else { continue }
        let owner = (info[kCGWindowOwnerName as String] as? String) ?? ""
        let title = (info[kCGWindowName as String] as? String) ?? ""
        let boundsDict = (info[kCGWindowBounds as String] as? [String: Any]) ?? [:]
        let x = Int(((boundsDict["X"] as? Double) ?? 0).rounded())
        let y = Int(((boundsDict["Y"] as? Double) ?? 0).rounded())
        let w = Int(((boundsDict["Width"] as? Double) ?? 0).rounded())
        let h = Int(((boundsDict["Height"] as? Double) ?? 0).rounded())
        if w < 20 || h < 20 { continue }

        let bundleId = NSRunningApplication(processIdentifier: pid_t(pid))?.bundleIdentifier ?? ""
        results.append([
            "window_id": String(wid),
            "app_name": owner,
            "title": title,
            "pid": pid,
            "bundle_id": bundleId,
            "bounds": [x, y, w, h],
            "is_active": pid == Int(activePid),
        ])
    }
    printJSON(results)
}

func cmdAxTree(pid: Int32, maxDepth: Int, maxNodes: Int) {
    guard AXIsProcessTrusted() else {
        failJSON("accessibility_permission_required", code: 2)
    }

    let appEl = AXUIElementCreateApplication(pid)
    let root: AXUIElement
    if let focusedWin = axCopyValue(appEl, kAXFocusedWindowAttribute) {
        root = focusedWin as! AXUIElement
    } else if let mainWin = axCopyValue(appEl, kAXMainWindowAttribute) {
        root = mainWin as! AXUIElement
    } else if let windows = axCopyValue(appEl, kAXWindowsAttribute) as? [AXUIElement], let first = windows.first {
        root = first
    } else {
        root = appEl
    }

    var nodes: [[String: Any]] = []
    func walk(_ el: AXUIElement, depth: Int) {
        if nodes.count >= maxNodes || depth > maxDepth { return }
        let role = axString(el, kAXRoleAttribute)
        let title = axString(el, kAXTitleAttribute)
        let desc = axString(el, kAXDescriptionAttribute)
        let label = !title.isEmpty ? title : desc
        let value = axString(el, kAXValueAttribute)
        let enabled = axBool(el, kAXEnabledAttribute, defaultValue: true)
        let focused = axBool(el, kAXFocusedAttribute, defaultValue: false)
        let bounds = axBounds(el)
        let actions = axActions(el)

        let isInteresting = !label.isEmpty || !value.isEmpty || !actions.isEmpty || role.contains("Button") || role.contains("Field") || role.contains("Text") || role.contains("Check") || role.contains("Menu") || role.contains("Tab") || role.contains("Link")
        if isInteresting && bounds[2] > 0 && bounds[3] > 0 {
            nodes.append([
                "role": role.replacingOccurrences(of: "AX", with: ""),
                "title": label,
                "value": value,
                "bounds": bounds,
                "enabled": enabled,
                "focused": focused,
                "depth": depth,
                "actions": actions,
            ])
        }

        if let children = axCopyValue(el, kAXChildrenAttribute) as? [AXUIElement] {
            for child in children {
                if nodes.count >= maxNodes { break }
                walk(child, depth: depth + 1)
            }
        }
    }

    walk(root, depth: 0)
    printJSON(nodes)
}

func cmdAxPress(pid: Int32, x: Double, y: Double) {
    guard AXIsProcessTrusted() else {
        failJSON("accessibility_permission_required", code: 2)
    }
    let appEl = AXUIElementCreateApplication(pid)
    var hit: AXUIElement?
    let err = AXUIElementCopyElementAtPosition(appEl, Float(x), Float(y), &hit)
    if err == .success, let target = hit {
        let pressErr = AXUIElementPerformAction(target, kAXPressAction as CFString)
        if pressErr == .success {
            printJSON(["ok": true, "method": "ax_press"])
            return
        }
    }
    printJSON(["ok": false, "method": "none"])
}

func cmdAxSetValue(pid: Int32, x: Double, y: Double, text: String) {
    guard AXIsProcessTrusted() else {
        failJSON("accessibility_permission_required", code: 2)
    }
    let appEl = AXUIElementCreateApplication(pid)
    var hit: AXUIElement?
    let err = AXUIElementCopyElementAtPosition(appEl, Float(x), Float(y), &hit)
    if err == .success, let target = hit {
        let setErr = AXUIElementSetAttributeValue(target, kAXValueAttribute as CFString, text as CFTypeRef)
        if setErr == .success {
            printJSON(["ok": true, "method": "ax_set_value"])
            return
        }
    }
    printJSON(["ok": false, "method": "none"])
}

func cmdFocusWindow(pid: Int32) {
    guard let app = NSRunningApplication(processIdentifier: pid) else {
        failJSON("app_not_found", code: 1)
    }
    let ok: Bool
    if #available(macOS 14.0, *) {
        ok = app.activate()
    } else {
        ok = app.activate(options: [.activateIgnoringOtherApps])
    }
    printJSON(["ok": ok])
}

final class BlurBorderView: NSVisualEffectView {
    var borderThickness: CGFloat = 0
    var cornerRadius: CGFloat = 0

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        material = .hudWindow
        blendingMode = .behindWindow
        state = .active
        appearance = NSAppearance(named: .aqua)
        wantsLayer = true
        isHidden = true
    }

    required init?(coder: NSCoder) {
        super.init(coder: coder)
    }

    func updateMask() {
        // Gradient fade edge renders cleanly in OverlayView with zero corner radius artifacts.
    }

    override func layout() {
        super.layout()
    }
}

final class OverlayView: NSView {
    var labelText: String = "my-pc-agent"
    var borderThickness: CGFloat = 14
    var showCursor: Bool = false
    var cursorPos: CGPoint = .zero
    var targetCursorPos: CGPoint = .zero
    var rippleProgress: CGFloat = 1.0  // 0..1 expanding click ripple
    var clickScale: CGFloat = 1.0      // brief press-down animation
    var breathPhase: CGFloat = 0.0     // subtle breathing edge glow
    var highlightRect: NSRect? = nil   // target element highlight box
    var highlightAlpha: CGFloat = 0.0
    var tooltipText: String = ""       // floating Skydive callout next to arrow
    var spotlightMode: Bool = false    // pulsing spotlight ring at cursor tip
    var annotations: [[String: Any]] = []  // numbered badges + boxes + callouts
    var cursorVel: CGPoint = .zero     // spring physics velocity
    var cursorTrail: [CGPoint] = []    // subtle fading glow trail

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)

        // Subtle breathing white glow (0.82 .. 1.08)
        let pulse = 0.95 + 0.13 * sin(breathPhase)

        // 1) True Skydive Spotlight Dim Mask (cuts a bright hole around the guided target)
        if spotlightMode && showCursor {
            let dimPath = NSBezierPath(rect: bounds)
            let holeRect: NSRect
            if let hr = highlightRect, hr.width > 6, hr.height > 6 {
                holeRect = hr.insetBy(dx: -8, dy: -8)
                dimPath.append(NSBezierPath(roundedRect: holeRect, xRadius: 12, yRadius: 12))
            } else {
                let rad: CGFloat = 46
                holeRect = NSRect(x: cursorPos.x - rad, y: cursorPos.y - rad, width: rad * 2, height: rad * 2)
                dimPath.append(NSBezierPath(ovalIn: holeRect))
            }
            dimPath.windingRule = .evenOdd
            NSColor(calibratedWhite: 0.04, alpha: 0.28).setFill()
            dimPath.fill()
        }

        // Smooth 4-edge white gradient fade (zero chunky corner radius, Apple Intelligence-style glow)
        let glowSize: CGFloat = 34
        let edgeColor = NSColor(calibratedWhite: 1.0, alpha: min(0.70, 0.44 * pulse))
        let midColor = NSColor(calibratedWhite: 1.0, alpha: min(0.32, 0.16 * pulse))
        let clearColor = NSColor(calibratedWhite: 1.0, alpha: 0.0)
        if let gradient = NSGradient(colorsAndLocations: (edgeColor, 0.0), (midColor, 0.35), (clearColor, 1.0)) {
            // Top edge (downward)
            let topRect = NSRect(x: 0, y: bounds.height - glowSize, width: bounds.width, height: glowSize)
            gradient.draw(in: topRect, angle: -90)
            // Bottom edge (upward)
            let bottomRect = NSRect(x: 0, y: 0, width: bounds.width, height: glowSize)
            gradient.draw(in: bottomRect, angle: 90)
            // Left edge (rightward)
            let leftRect = NSRect(x: 0, y: 0, width: glowSize, height: bounds.height)
            gradient.draw(in: leftRect, angle: 0)
            // Right edge (leftward)
            let rightRect = NSRect(x: bounds.width - glowSize, y: 0, width: glowSize, height: bounds.height)
            gradient.draw(in: rightRect, angle: 180)
        }

        // Ultra-crisp 1.5px bright white edge hairline flush with the screen edges
        let edgeLine = NSBezierPath(rect: bounds.insetBy(dx: 0.75, dy: 0.75))
        edgeLine.lineWidth = 1.5
        NSColor(calibratedWhite: 1.0, alpha: min(0.95, 0.78 * pulse)).setStroke()
        edgeLine.stroke()

        // Optional target element highlight box
        if let hRect = highlightRect, highlightAlpha > 0.02 {
            let box = NSBezierPath(roundedRect: hRect.insetBy(dx: -3, dy: -3), xRadius: 8, yRadius: 8)
            NSColor(calibratedWhite: 1.0, alpha: 0.16 * highlightAlpha).setFill()
            box.fill()
            box.lineWidth = 2.2
            NSColor(calibratedWhite: 1.0, alpha: 0.90 * highlightAlpha).setStroke()
            box.stroke()
        }

        // Frosted white-tinted status pill with 3-dot animated wave (green checkmark on Done)
        if !labelText.isEmpty {
            let isDone = labelText.lowercased().hasPrefix("done")
            let displayText = isDone ? "✓  \(labelText)" : "\(labelText)  ·  2×Esc stop"
            let attrs: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 12, weight: .semibold),
                .foregroundColor: NSColor(calibratedWhite: 0.10, alpha: 0.95),
            ]
            let size = (displayText as NSString).size(withAttributes: attrs)
            let leadW: CGFloat = isDone ? 0 : 28
            let pillW = size.width + 26 + leadW
            let pillH = size.height + 12
            let pillX = max(16, (bounds.width - pillW) / 2)
            let pillY = bounds.height - borderThickness - pillH - 10
            let pillRect = NSRect(x: pillX, y: pillY, width: pillW, height: pillH)
            let pill = NSBezierPath(roundedRect: pillRect, xRadius: pillH / 2, yRadius: pillH / 2)

            NSGraphicsContext.saveGraphicsState()
            let shadow = NSShadow()
            shadow.shadowColor = NSColor(calibratedWhite: 0.0, alpha: 0.25)
            shadow.shadowBlurRadius = 12
            shadow.shadowOffset = NSSize(width: 0, height: -2)
            shadow.set()
            NSColor(calibratedWhite: 0.97, alpha: 0.90).setFill()
            pill.fill()
            NSGraphicsContext.restoreGraphicsState()

            if isDone {
                NSColor(calibratedRed: 0.18, green: 0.78, blue: 0.45, alpha: 0.95).setStroke()
            } else {
                NSColor(calibratedWhite: 1.0, alpha: 0.92).setStroke()
            }
            pill.lineWidth = 1.4
            pill.stroke()

            if !isDone {
                for i in 0..<3 {
                    let wave = sin(breathPhase * 2.4 - CGFloat(i) * 0.9)
                    let dotR: CGFloat = 2.6 + max(0, wave) * 1.1
                    let dotX = pillRect.minX + 14 + CGFloat(i) * 8.5
                    let dotY = pillRect.midY + wave * 2.2
                    let dot = NSBezierPath(ovalIn: NSRect(x: dotX - dotR, y: dotY - dotR, width: dotR * 2, height: dotR * 2))
                    NSColor(calibratedRed: 0.18, green: 0.56, blue: 0.98, alpha: 0.65 + max(0, wave) * 0.35).setFill()
                    dot.fill()
                }
            }

            (displayText as NSString).draw(at: NSPoint(x: pillRect.minX + 13 + leadW, y: pillRect.minY + 6), withAttributes: attrs)
        }

        // Skydive screen annotations (numbered step badges + highlight boxes + callouts)
        for item in annotations {
            let ax = CGFloat((item["x"] as? Double) ?? 0)
            let ay = CGFloat((item["y"] as? Double) ?? 0)
            let aw = CGFloat((item["w"] as? Double) ?? 0)
            let ah = CGFloat((item["h"] as? Double) ?? 0)
            let alabel = (item["label"] as? String) ?? ""
            let badge = (item["badge"] as? String) ?? ""

            if aw > 4 && ah > 4 {
                let aRect = NSRect(x: ax, y: ay, width: aw, height: ah)
                let box = NSBezierPath(roundedRect: aRect.insetBy(dx: -3, dy: -3), xRadius: 8, yRadius: 8)
                NSColor(calibratedRed: 0.25, green: 0.65, blue: 1.0, alpha: 0.14).setFill()
                box.fill()
                box.lineWidth = 2.2
                NSColor(calibratedWhite: 1.0, alpha: 0.92).setStroke()
                box.stroke()
            }

            if !badge.isEmpty {
                let bRect = NSRect(x: ax - 12, y: ay + ah - 12, width: 26, height: 26)
                let circle = NSBezierPath(ovalIn: bRect)
                NSColor(calibratedRed: 0.10, green: 0.12, blue: 0.16, alpha: 0.95).setFill()
                circle.fill()
                circle.lineWidth = 1.8
                NSColor(calibratedWhite: 1.0, alpha: 0.95).setStroke()
                circle.stroke()
                let bAttrs: [NSAttributedString.Key: Any] = [
                    .font: NSFont.systemFont(ofSize: 12, weight: .bold),
                    .foregroundColor: NSColor.white,
                ]
                let bSz = (badge as NSString).size(withAttributes: bAttrs)
                (badge as NSString).draw(
                    at: NSPoint(x: bRect.midX - bSz.width / 2, y: bRect.midY - bSz.height / 2),
                    withAttributes: bAttrs
                )
            }

            if !alabel.isEmpty {
                let tAttrs: [NSAttributedString.Key: Any] = [
                    .font: NSFont.systemFont(ofSize: 11.5, weight: .semibold),
                    .foregroundColor: NSColor(calibratedWhite: 0.10, alpha: 0.96),
                ]
                let tSz = (alabel as NSString).size(withAttributes: tAttrs)
                let cW = tSz.width + 20
                let cH = tSz.height + 10
                let cX = min(bounds.width - cW - 12, max(12, ax + 18))
                let cY = min(bounds.height - cH - 12, max(12, ay + ah + 6))
                let cRect = NSRect(x: cX, y: cY, width: cW, height: cH)
                let bubble = NSBezierPath(roundedRect: cRect, xRadius: 8, yRadius: 8)
                NSColor(calibratedWhite: 0.98, alpha: 0.94).setFill()
                bubble.fill()
                NSColor(calibratedWhite: 1.0, alpha: 0.98).setStroke()
                bubble.lineWidth = 1.2
                bubble.stroke()
                (alabel as NSString).draw(at: NSPoint(x: cRect.minX + 10, y: cRect.minY + 5), withAttributes: tAttrs)
            }
        }

        // Soft fading cursor trail
        if showCursor && cursorTrail.count > 1 {
            for (idx, pt) in cursorTrail.enumerated() {
                let frac = CGFloat(idx + 1) / CGFloat(cursorTrail.count + 1)
                let r = 3.0 + frac * 5.0
                let dot = NSBezierPath(ovalIn: NSRect(x: pt.x - r, y: pt.y - r, width: r * 2, height: r * 2))
                NSColor(calibratedRed: 0.35, green: 0.72, blue: 1.0, alpha: frac * 0.28).setFill()
                dot.fill()
            }
        }

        // Smooth custom AI arrow + click ripple + spotlight ring + tooltip callout
        if showCursor {
            let tip = cursorPos
            if spotlightMode {
                let sRad = 18 + 7 * abs(sin(breathPhase * 1.4))
                let sRing = NSBezierPath(ovalIn: NSRect(x: tip.x - sRad, y: tip.y - sRad, width: sRad * 2, height: sRad * 2))
                NSColor(calibratedRed: 0.30, green: 0.72, blue: 1.0, alpha: 0.18).setFill()
                sRing.fill()
                sRing.lineWidth = 2.4
                NSColor(calibratedWhite: 1.0, alpha: 0.88).setStroke()
                sRing.stroke()
            }
            if !tooltipText.isEmpty {
                let ttAttrs: [NSAttributedString.Key: Any] = [
                    .font: NSFont.systemFont(ofSize: 12, weight: .semibold),
                    .foregroundColor: NSColor(calibratedWhite: 0.10, alpha: 0.96),
                ]
                let ttSz = (tooltipText as NSString).size(withAttributes: ttAttrs)
                let ttW = ttSz.width + 22
                let ttH = ttSz.height + 12
                let ttX = min(bounds.width - ttW - 14, max(14, tip.x + 22))
                let ttY = min(bounds.height - ttH - 14, max(14, tip.y - ttH / 2))
                let ttRect = NSRect(x: ttX, y: ttY, width: ttW, height: ttH)
                let bubble = NSBezierPath(roundedRect: ttRect, xRadius: ttH / 2, yRadius: ttH / 2)
                NSColor(calibratedWhite: 0.98, alpha: 0.95).setFill()
                bubble.fill()
                NSColor(calibratedWhite: 1.0, alpha: 1.0).setStroke()
                bubble.lineWidth = 1.4
                bubble.stroke()
                (tooltipText as NSString).draw(at: NSPoint(x: ttRect.minX + 11, y: ttRect.minY + 6), withAttributes: ttAttrs)
            }
            if rippleProgress < 1.0 {
                let r = 8 + rippleProgress * 30
                let alpha = (1.0 - rippleProgress) * 0.85
                let ring = NSBezierPath(ovalIn: NSRect(x: tip.x - r, y: tip.y - r, width: r * 2, height: r * 2))
                ring.lineWidth = 2.6
                NSColor(calibratedWhite: 1.0, alpha: alpha).setStroke()
                ring.stroke()
            }

            let s = clickScale
            let arrow = NSBezierPath()
            arrow.move(to: tip)
            arrow.line(to: NSPoint(x: tip.x + 2 * s, y: tip.y - 22 * s))
            arrow.line(to: NSPoint(x: tip.x + 8 * s, y: tip.y - 16 * s))
            arrow.line(to: NSPoint(x: tip.x + 12.5 * s, y: tip.y - 24.5 * s))
            arrow.line(to: NSPoint(x: tip.x + 16 * s, y: tip.y - 22.8 * s))
            arrow.line(to: NSPoint(x: tip.x + 11.5 * s, y: tip.y - 14.5 * s))
            arrow.line(to: NSPoint(x: tip.x + 19 * s, y: tip.y - 14.2 * s))
            arrow.close()

            NSGraphicsContext.saveGraphicsState()
            let arrowShadow = NSShadow()
            arrowShadow.shadowColor = NSColor(calibratedWhite: 0.0, alpha: 0.55)
            arrowShadow.shadowBlurRadius = 7
            arrowShadow.shadowOffset = NSSize(width: 1, height: -2)
            arrowShadow.set()
            NSColor(calibratedWhite: 0.09, alpha: 0.97).setFill()
            arrow.fill()
            NSGraphicsContext.restoreGraphicsState()

            NSColor(calibratedWhite: 1.0, alpha: 0.98).setStroke()
            arrow.lineWidth = 1.8
            arrow.stroke()
        }
    }
}

final class PipPreviewView: NSView {
    var previewImage: NSImage? = nil
    var appTitle: String = "AI Working"
    var statusText: String = "Running..."
    var pulsePhase: CGFloat = 0.0

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        let card = NSBezierPath(roundedRect: bounds.insetBy(dx: 2, dy: 2), xRadius: 14, yRadius: 14)

        NSGraphicsContext.saveGraphicsState()
        let shadow = NSShadow()
        shadow.shadowColor = NSColor(calibratedWhite: 0.0, alpha: 0.35)
        shadow.shadowBlurRadius = 14
        shadow.shadowOffset = NSSize(width: 0, height: -3)
        shadow.set()
        NSColor(calibratedWhite: 0.97, alpha: 0.92).setFill()
        card.fill()
        NSGraphicsContext.restoreGraphicsState()

        NSColor(calibratedWhite: 1.0, alpha: 0.95).setStroke()
        card.lineWidth = 1.5
        card.stroke()

        // Thumbnail preview area
        let thumbRect = NSRect(x: 8, y: 8, width: bounds.width - 16, height: bounds.height - 44)
        let thumbPath = NSBezierPath(roundedRect: thumbRect, xRadius: 8, yRadius: 8)
        NSGraphicsContext.saveGraphicsState()
        thumbPath.addClip()
        NSColor(calibratedWhite: 0.12, alpha: 0.92).setFill()
        thumbRect.fill()
        if let img = previewImage {
            img.draw(in: thumbRect, from: .zero, operation: .sourceOver, fraction: 1.0)
        }
        NSGraphicsContext.restoreGraphicsState()

        // Header pulsing dot + title
        let dotAlpha = 0.55 + 0.45 * sin(pulsePhase)
        let dot = NSBezierPath(ovalIn: NSRect(x: 12, y: bounds.height - 24, width: 9, height: 9))
        NSColor(calibratedRed: 0.16, green: 0.72, blue: 0.42, alpha: dotAlpha).setFill()
        dot.fill()

        let titleAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 11, weight: .bold),
            .foregroundColor: NSColor(calibratedWhite: 0.10, alpha: 0.95),
        ]
        let shortTitle = String(appTitle.prefix(26))
        (shortTitle as NSString).draw(at: NSPoint(x: 26, y: bounds.height - 26), withAttributes: titleAttrs)

        let subAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 10, weight: .medium),
            .foregroundColor: NSColor(calibratedWhite: 0.35, alpha: 0.92),
        ]
        let shortStatus = String(statusText.prefix(20))
        let subSize = (shortStatus as NSString).size(withAttributes: subAttrs)
        (shortStatus as NSString).draw(at: NSPoint(x: bounds.width - subSize.width - 12, y: bounds.height - 25), withAttributes: subAttrs)

        // Subtle live progress bar when status contains "X/Y"
        if let regex = try? NSRegularExpression(pattern: #"(\d+)\s*/\s*(\d+)"#),
           let match = regex.firstMatch(in: statusText, range: NSRange(statusText.startIndex..., in: statusText)),
           let r1 = Range(match.range(at: 1), in: statusText),
           let r2 = Range(match.range(at: 2), in: statusText),
           let cur = Double(statusText[r1]),
           let tot = Double(statusText[r2]), tot > 0 {
            let pct = max(0.05, min(1.0, cur / tot))
            let track = NSRect(x: 10, y: 3, width: bounds.width - 20, height: 3)
            NSColor(calibratedWhite: 0.78, alpha: 0.6).setFill()
            NSBezierPath(roundedRect: track, xRadius: 1.5, yRadius: 1.5).fill()
            let fillRect = NSRect(x: 10, y: 3, width: track.width * CGFloat(pct), height: 3)
            NSColor(calibratedRed: 0.16, green: 0.72, blue: 0.42, alpha: 0.95).setFill()
            NSBezierPath(roundedRect: fillRect, xRadius: 1.5, yRadius: 1.5).fill()
        }
    }
}

private func buildPipWindow(screenFrame: NSRect) -> (NSWindow, PipPreviewView) {
    let w: CGFloat = 290
    let h: CGFloat = 190
    let rect = NSRect(x: screenFrame.width - w - 24, y: 24, width: w, height: h)
    let window = NSWindow(
        contentRect: rect,
        styleMask: .borderless,
        backing: .buffered,
        defer: false
    )
    window.isOpaque = false
    window.backgroundColor = .clear
    window.ignoresMouseEvents = true
    window.level = .screenSaver
    window.collectionBehavior = [.canJoinAllSpaces, .transient, .ignoresCycle]
    window.hasShadow = false

    let pipView = PipPreviewView(frame: NSRect(origin: .zero, size: rect.size))
    window.contentView = pipView
    return (window, pipView)
}

private func captureWindowThumbnail(_ windowId: UInt32, completion: @escaping (NSImage?) -> Void) {
    guard windowId > 0 else {
        completion(nil)
        return
    }
    DispatchQueue.global(qos: .utility).async {
        let tmpPath = "/tmp/my_pc_agent_pip.png"
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        proc.arguments = ["-l", String(windowId), "-x", "-o", "-t", "jpg", tmpPath]
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice
        do {
            try proc.run()
            proc.waitUntilExit()
            if proc.terminationStatus == 0, let img = NSImage(contentsOfFile: tmpPath) {
                DispatchQueue.main.async { completion(img) }
                return
            }
        } catch {}
        DispatchQueue.main.async { completion(nil) }
    }
}

private func buildOverlayWindow(rect: NSRect, label: String) -> (NSWindow, BlurBorderView, OverlayView) {
    let window = NSWindow(
        contentRect: rect,
        styleMask: .borderless,
        backing: .buffered,
        defer: false
    )
    window.isOpaque = false
    window.backgroundColor = .clear
    window.ignoresMouseEvents = true
    window.level = .screenSaver
    window.collectionBehavior = [.canJoinAllSpaces, .transient, .ignoresCycle]
    window.hasShadow = false

    let container = NSView(frame: NSRect(origin: .zero, size: rect.size))
    let blur = BlurBorderView(frame: container.bounds)
    blur.autoresizingMask = [.width, .height]
    blur.updateMask()
    container.addSubview(blur)

    let view = OverlayView(frame: container.bounds)
    view.autoresizingMask = [.width, .height]
    view.labelText = label
    container.addSubview(view)

    window.contentView = container
    return (window, blur, view)
}

func cmdOverlay(x: Double, y: Double, w: Double, h: Double, label: String, seconds: Double) {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)

    guard let primaryScreen = NSScreen.screens.first else {
        exit(0)
    }
    let flippedY = primaryScreen.frame.height - y - h
    let rect = NSRect(x: x, y: flippedY, width: max(w, 160), height: max(h, 80))

    let (window, _, _) = buildOverlayWindow(rect: rect, label: label)
    window.alphaValue = 0.0
    window.orderFrontRegardless()
    NSAnimationContext.runAnimationGroup { ctx in
        ctx.duration = 0.22
        window.animator().alphaValue = 1.0
    }

    let timeout = max(0.4, min(seconds, 60.0))
    DispatchQueue.main.asyncAfter(deadline: .now() + timeout) {
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.25
            window.animator().alphaValue = 0.0
        }, completionHandler: {
            app.terminate(nil)
        })
    }
    app.run()
}

func cmdOverlayDaemon(stateFile: String) {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)

    guard let primaryScreen = NSScreen.screens.first else {
        exit(0)
    }
    let screenFrame = primaryScreen.frame
    let (window, blur, view) = buildOverlayWindow(rect: screenFrame, label: "my-pc-agent")
    window.alphaValue = 0.0
    window.orderFrontRegardless()

    let (pipWindow, pipView) = buildPipWindow(screenFrame: screenFrame)
    pipWindow.alphaValue = 0.0
    pipWindow.orderFrontRegardless()

    var lastClickSeq = 0
    var lastStateMod = Date.distantPast
    var lastPreviewAt = Date.distantPast
    var targetWindowId: UInt32 = 0
    var isVisible = false
    let stateURL = URL(fileURLWithPath: stateFile)

    let cancelURL = URL(fileURLWithPath: NSHomeDirectory() + "/.my-pc-agent.cancel")
    var lastCancelMtime = Date.distantPast
    // Always cover the full screen with the white frosted blur border.
    blur.updateMask()

    let pollTimer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { _ in
        // Instant kill-switch reaction: hide overlay + PiP immediately when Esc writes the cancel file.
        if let cAttrs = try? FileManager.default.attributesOfItem(atPath: cancelURL.path),
           let cMod = cAttrs[.modificationDate] as? Date,
           cMod > lastCancelMtime {
            lastCancelMtime = cMod
            if isVisible {
                isVisible = false
                NSAnimationContext.runAnimationGroup { ctx in
                    ctx.duration = 0.12
                    window.animator().alphaValue = 0.0
                    pipWindow.animator().alphaValue = 0.0
                }
            }
        }
        if let attrs = try? FileManager.default.attributesOfItem(atPath: stateFile),
           let modDate = attrs[.modificationDate] as? Date,
           modDate > lastStateMod,
           let data = try? Data(contentsOf: stateURL),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            lastStateMod = modDate

            if let stop = obj["stop"] as? Bool, stop {
                app.terminate(nil)
                return
            }

            let visible = (obj["visible"] as? Bool) ?? true
            if let label = obj["label"] as? String {
                view.labelText = label
                pipView.statusText = label
            }
            if let appName = obj["app_name"] as? String, !appName.isEmpty {
                pipView.appTitle = appName
            }
            if let widStr = obj["window_id"] as? String, let wid = UInt32(widStr) {
                targetWindowId = wid
            } else if let widInt = obj["window_id"] as? Int, widInt > 0 {
                targetWindowId = UInt32(widInt)
            }

            if let hr = obj["highlight_rect"] as? [Double], hr.count == 4, hr[2] > 0, hr[3] > 0 {
                let flippedHY = screenFrame.height - hr[1] - hr[3]
                let localRect = NSRect(
                    x: hr[0] - window.frame.origin.x,
                    y: flippedHY - window.frame.origin.y,
                    width: hr[2],
                    height: hr[3]
                )
                view.highlightRect = localRect
                view.highlightAlpha = 1.0
            }

            view.tooltipText = (obj["tooltip"] as? String) ?? ""
            view.spotlightMode = (obj["spotlight"] as? Bool) ?? false

            if let annRaw = obj["annotations"] as? [[String: Any]] {
                view.annotations = annRaw.map { item in
                    var copy = item
                    let ay = (item["y"] as? Double) ?? 0
                    let ah = (item["h"] as? Double) ?? 0
                    copy["y"] = Double(screenFrame.height) - ay - ah - Double(window.frame.origin.y)
                    copy["x"] = ((item["x"] as? Double) ?? 0) - Double(window.frame.origin.x)
                    return copy
                }
            }

            if let cx = obj["cursor_x"] as? Double, let cy = obj["cursor_y"] as? Double {
                let flippedCY = screenFrame.height - cy
                let localX = cx - window.frame.origin.x
                let localY = flippedCY - window.frame.origin.y
                let nextTarget = CGPoint(x: localX, y: localY)
                if !view.showCursor {
                    view.cursorPos = nextTarget
                    view.showCursor = true
                }
                view.targetCursorPos = nextTarget
            }

            if let seq = obj["click_seq"] as? Int, seq > lastClickSeq {
                lastClickSeq = seq
                view.rippleProgress = 0.0
                view.clickScale = 0.84
            }

            // No auto-hide: stays visible continuously until visible=false is sent.
            if visible != isVisible {
                isVisible = visible
                NSAnimationContext.runAnimationGroup { ctx in
                    ctx.duration = 0.18
                    window.animator().alphaValue = visible ? 1.0 : 0.0
                    pipWindow.animator().alphaValue = (visible && targetWindowId > 0) ? 1.0 : 0.0
                }
            }
        }

        if isVisible {
            view.breathPhase += 0.055
            pipView.pulsePhase += 0.09
            if view.showCursor {
                // Critically-damped spring cursor physics (natural glide + subtle settle)
                let stiffness: CGFloat = 0.19
                let damping: CGFloat = 0.72
                let dx = view.targetCursorPos.x - view.cursorPos.x
                let dy = view.targetCursorPos.y - view.cursorPos.y
                view.cursorVel = CGPoint(
                    x: (view.cursorVel.x + dx * stiffness) * damping,
                    y: (view.cursorVel.y + dy * stiffness) * damping
                )
                view.cursorPos = CGPoint(x: view.cursorPos.x + view.cursorVel.x, y: view.cursorPos.y + view.cursorVel.y)
                if hypot(view.cursorVel.x, view.cursorVel.y) > 1.2 {
                    view.cursorTrail.append(view.cursorPos)
                    if view.cursorTrail.count > 7 {
                        view.cursorTrail.removeFirst()
                    }
                } else if !view.cursorTrail.isEmpty {
                    view.cursorTrail.removeFirst()
                }
            }
            if view.rippleProgress < 1.0 {
                view.rippleProgress = min(1.0, view.rippleProgress + 0.042)
            }
            if view.clickScale < 1.0 {
                view.clickScale = min(1.0, view.clickScale + 0.03)
            }
            if view.highlightAlpha > 0.0 {
                view.highlightAlpha = max(0.0, view.highlightAlpha - 0.025)
            }
            view.needsDisplay = true

            // Update mini PiP thumbnail asynchronously every ~0.55s without blocking UI
            if targetWindowId > 0 && Date().timeIntervalSince(lastPreviewAt) > 0.55 {
                lastPreviewAt = Date()
                captureWindowThumbnail(targetWindowId) { thumb in
                    if let img = thumb {
                        pipView.previewImage = img
                        pipView.needsDisplay = true
                    }
                    if isVisible && pipWindow.alphaValue < 0.99 {
                        pipWindow.alphaValue = 1.0
                    }
                }
            }
        }
    }
    RunLoop.main.add(pollTimer, forMode: .common)
    app.run()
}

private var lastEscTapTime: TimeInterval = 0

func cmdWatchEsc(cancelFile: String) {
    let mask = CGEventMask(1 << CGEventType.keyDown.rawValue)
    let cancelURL = URL(fileURLWithPath: cancelFile)
    let callback: CGEventTapCallBack = { _, type, event, refcon in
        if type == .keyDown {
            let keyCode = event.getIntegerValueField(.keyboardEventKeycode)
            let isRepeat = event.getIntegerValueField(.keyboardEventAutorepeat)
            if keyCode == 53 && isRepeat == 0 { // Escape key (ignore held key repeat)
                let now = Date().timeIntervalSince1970
                if now - lastEscTapTime <= 0.45 {
                    lastEscTapTime = 0
                    if let ptr = refcon {
                        let url = Unmanaged<NSURL>.fromOpaque(ptr).takeUnretainedValue() as URL
                        let msg = "\(now):Double-Esc pressed\n"
                        try? msg.write(to: url, atomically: true, encoding: .utf8)
                    }
                } else {
                    lastEscTapTime = now
                }
            }
        }
        return Unmanaged.passUnretained(event)
    }

    let retained = Unmanaged.passRetained(cancelURL as NSURL)
    guard let tap = CGEvent.tapCreate(
        tap: .cgSessionEventTap,
        place: .headInsertEventTap,
        options: .listenOnly,
        eventsOfInterest: mask,
        callback: callback,
        userInfo: retained.toOpaque()
    ) else {
        failJSON("event_tap_failed", code: 3)
    }

    let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
    CFRunLoopAddSource(CFRunLoopGetCurrent(), source, .commonModes)
    CGEvent.tapEnable(tap: tap, enable: true)
    CFRunLoopRun()
}

// MARK: - Entry Point

let args = Array(CommandLine.arguments.dropFirst())
guard let cmd = args.first else {
    failJSON("missing_command", code: 1)
}

switch cmd {
case "permissions":
    cmdPermissions()
case "list-windows":
    cmdListWindows()
case "ax-tree":
    guard args.count >= 2, let pid = Int32(args[1]) else {
        failJSON("usage: ax-tree <pid> [maxDepth] [maxNodes]")
    }
    let maxDepth = args.count >= 3 ? (Int(args[2]) ?? 5) : 5
    let maxNodes = args.count >= 4 ? (Int(args[3]) ?? 120) : 120
    cmdAxTree(pid: pid, maxDepth: maxDepth, maxNodes: maxNodes)
case "ax-press":
    guard args.count >= 4, let pid = Int32(args[1]), let x = Double(args[2]), let y = Double(args[3]) else {
        failJSON("usage: ax-press <pid> <x> <y>")
    }
    cmdAxPress(pid: pid, x: x, y: y)
case "ax-set-value":
    guard args.count >= 5, let pid = Int32(args[1]), let x = Double(args[2]), let y = Double(args[3]) else {
        failJSON("usage: ax-set-value <pid> <x> <y> <text>")
    }
    cmdAxSetValue(pid: pid, x: x, y: y, text: args[4])
case "focus-window":
    guard args.count >= 2, let pid = Int32(args[1]) else {
        failJSON("usage: focus-window <pid>")
    }
    cmdFocusWindow(pid: pid)
case "overlay":
    guard args.count >= 5,
          let x = Double(args[1]), let y = Double(args[2]),
          let w = Double(args[3]), let h = Double(args[4]) else {
        failJSON("usage: overlay <x> <y> <w> <h> [label] [seconds]")
    }
    let label = args.count >= 6 ? args[5] : "my-pc-agent"
    let seconds = args.count >= 7 ? (Double(args[6]) ?? 2.5) : 2.5
    cmdOverlay(x: x, y: y, w: w, h: h, label: label, seconds: seconds)
case "overlay-daemon":
    guard args.count >= 2 else {
        failJSON("usage: overlay-daemon <state_file>")
    }
    cmdOverlayDaemon(stateFile: args[1])
case "click":
    guard args.count >= 3, let x = Double(args[1]), let y = Double(args[2]) else {
        failJSON("usage: click <x> <y> [double]")
    }
    let isDouble = args.count >= 4 && (args[3] == "1" || args[3].lowercased() == "true")
    printJSON(["ok": cgClick(x: x, y: y, doubleClick: isDouble)])
case "scroll":
    guard args.count >= 4, let x = Double(args[1]), let y = Double(args[2]), let notches = Int32(args[3]) else {
        failJSON("usage: scroll <x> <y> <notches>")
    }
    printJSON(["ok": cgScroll(x: x, y: y, notches: notches)])
case "type":
    guard args.count >= 2 else {
        failJSON("usage: type <text>")
    }
    printJSON(["ok": cgTypeText(args[1])])
case "daemon":
    while let line = readLine() {
        guard let data = line.data(using: .utf8),
              let req = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let cmdName = req["cmd"] as? String else {
            printJSON(["error": "invalid_request"])
            fflush(stdout)
            continue
        }
        switch cmdName {
        case "permissions":
            cmdPermissions()
        case "list-windows":
            cmdListWindows()
        case "focus-window":
            if let pid = req["pid"] as? Int {
                cmdFocusWindow(pid: Int32(pid))
            } else {
                printJSON(["ok": false])
            }
        case "ax-tree":
            if let pid = req["pid"] as? Int {
                let d = (req["max_depth"] as? Int) ?? 5
                let n = (req["max_nodes"] as? Int) ?? 120
                cmdAxTree(pid: Int32(pid), maxDepth: d, maxNodes: n)
            } else {
                printJSON([])
            }
        case "ax-press":
            if let pid = req["pid"] as? Int,
               let x = req["x"] as? Double,
               let y = req["y"] as? Double {
                cmdAxPress(pid: Int32(pid), x: x, y: y)
            } else {
                printJSON(["ok": false])
            }
        case "ax-set-value":
            if let pid = req["pid"] as? Int,
               let x = req["x"] as? Double,
               let y = req["y"] as? Double,
               let text = req["text"] as? String {
                cmdAxSetValue(pid: Int32(pid), x: x, y: y, text: text)
            } else {
                printJSON(["ok": false])
            }
        case "click":
            let x = (req["x"] as? Double) ?? 0
            let y = (req["y"] as? Double) ?? 0
            let dbl = (req["double"] as? Bool) ?? false
            printJSON(["ok": cgClick(x: x, y: y, doubleClick: dbl)])
        case "scroll":
            let x = (req["x"] as? Double) ?? 0
            let y = (req["y"] as? Double) ?? 0
            let n = Int32((req["notches"] as? Int) ?? 0)
            printJSON(["ok": cgScroll(x: x, y: y, notches: n)])
        case "type":
            let text = (req["text"] as? String) ?? ""
            printJSON(["ok": cgTypeText(text)])
        case "quit":
            printJSON(["ok": true])
            fflush(stdout)
            exit(0)
        default:
            printJSON(["error": "unknown_command: \(cmdName)"])
        }
        fflush(stdout)
    }
case "watch-esc":
    guard args.count >= 2 else {
        failJSON("usage: watch-esc <cancel_file>")
    }
    cmdWatchEsc(cancelFile: args[1])
default:
    failJSON("unknown_command: \(cmd)")
}
