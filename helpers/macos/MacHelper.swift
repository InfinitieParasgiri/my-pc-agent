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
    var borderThickness: CGFloat = 12
    var cornerRadius: CGFloat = 14

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        material = .hudWindow
        blendingMode = .behindWindow
        state = .active
        appearance = NSAppearance(named: .darkAqua)
        wantsLayer = true
    }

    required init?(coder: NSCoder) {
        super.init(coder: coder)
    }

    func updateMask() {
        let maskLayer = CAShapeLayer()
        maskLayer.frame = bounds
        let outer = CGMutablePath()
        outer.addRect(bounds)
        let innerRect = bounds.insetBy(dx: borderThickness, dy: borderThickness)
        if innerRect.width > 0 && innerRect.height > 0 {
            outer.addRoundedRect(in: innerRect, cornerWidth: cornerRadius, cornerHeight: cornerRadius)
        }
        maskLayer.path = outer
        maskLayer.fillRule = .evenOdd
        layer?.mask = maskLayer
    }

    override func layout() {
        super.layout()
        updateMask()
    }
}

final class OverlayView: NSView {
    var labelText: String = "my-pc-agent"
    var borderThickness: CGFloat = 12
    var showCursor: Bool = false
    var cursorPos: CGPoint = .zero
    var targetCursorPos: CGPoint = .zero
    var rippleProgress: CGFloat = 1.0  // 0..1 expanding click ripple
    var clickScale: CGFloat = 1.0      // brief press-down animation
    var breathPhase: CGFloat = 0.0     // subtle breathing edge glow
    var highlightRect: NSRect? = nil   // target element highlight box
    var highlightAlpha: CGFloat = 0.0

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)

        // Subtle breathing glow factor (0.82 .. 1.08)
        let pulse = 0.95 + 0.13 * sin(breathPhase)

        // Layered dark grey vignette glow around the border (soft blur illusion)
        let layers: [(CGFloat, CGFloat)] = [
            (26, 0.09),
            (18, 0.17),
            (12, 0.28),
            (6, 0.44),
        ]
        for (inset, alpha) in layers {
            let rect = bounds.insetBy(dx: inset / 2, dy: inset / 2)
            guard rect.width > 4 && rect.height > 4 else { continue }
            let path = NSBezierPath(roundedRect: rect, xRadius: 14, yRadius: 14)
            path.lineWidth = inset
            NSColor(calibratedWhite: 0.07, alpha: min(0.85, alpha * pulse)).setStroke()
            path.stroke()
        }

        // Crisp subtle grey/white inner rim
        let rimPath = NSBezierPath(roundedRect: bounds.insetBy(dx: borderThickness, dy: borderThickness), xRadius: 12, yRadius: 12)
        rimPath.lineWidth = 1.8
        NSColor(calibratedWhite: 0.80, alpha: min(0.9, 0.58 * pulse)).setStroke()
        rimPath.stroke()

        // Optional target element highlight box (fades out cleanly)
        if let hRect = highlightRect, highlightAlpha > 0.02 {
            let box = NSBezierPath(roundedRect: hRect.insetBy(dx: -3, dy: -3), xRadius: 8, yRadius: 8)
            NSColor(calibratedRed: 0.65, green: 0.82, blue: 1.0, alpha: 0.14 * highlightAlpha).setFill()
            box.fill()
            box.lineWidth = 2.0
            NSColor(calibratedRed: 0.78, green: 0.90, blue: 1.0, alpha: 0.82 * highlightAlpha).setStroke()
            box.stroke()
        }

        // Frosted dark status pill centered at the top
        if !labelText.isEmpty {
            let displayText = "✦  \(labelText)  ·  Esc to stop"
            let attrs: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 12, weight: .semibold),
                .foregroundColor: NSColor(calibratedWhite: 0.96, alpha: 0.96),
            ]
            let size = (displayText as NSString).size(withAttributes: attrs)
            let pillW = size.width + 26
            let pillH = size.height + 12
            let pillX = max(16, (bounds.width - pillW) / 2)
            let pillY = bounds.height - borderThickness - pillH - 10
            let pillRect = NSRect(x: pillX, y: pillY, width: pillW, height: pillH)
            let pill = NSBezierPath(roundedRect: pillRect, xRadius: pillH / 2, yRadius: pillH / 2)

            NSGraphicsContext.saveGraphicsState()
            let shadow = NSShadow()
            shadow.shadowColor = NSColor(calibratedWhite: 0.0, alpha: 0.55)
            shadow.shadowBlurRadius = 10
            shadow.shadowOffset = NSSize(width: 0, height: -2)
            shadow.set()
            NSColor(calibratedWhite: 0.11, alpha: 0.88).setFill()
            pill.fill()
            NSGraphicsContext.restoreGraphicsState()

            NSColor(calibratedWhite: 0.68, alpha: 0.45).setStroke()
            pill.lineWidth = 1.0
            pill.stroke()

            (displayText as NSString).draw(at: NSPoint(x: pillRect.minX + 13, y: pillRect.minY + 6), withAttributes: attrs)
        }

        // Smooth custom AI arrow + click ripple + subtle press scale
        if showCursor {
            let tip = cursorPos
            if rippleProgress < 1.0 {
                let r = 8 + rippleProgress * 30
                let alpha = (1.0 - rippleProgress) * 0.78
                let ring = NSBezierPath(ovalIn: NSRect(x: tip.x - r, y: tip.y - r, width: r * 2, height: r * 2))
                ring.lineWidth = 2.4
                NSColor(calibratedWhite: 0.94, alpha: alpha).setStroke()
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
            arrowShadow.shadowColor = NSColor(calibratedWhite: 0.0, alpha: 0.65)
            arrowShadow.shadowBlurRadius = 7
            arrowShadow.shadowOffset = NSSize(width: 1, height: -2)
            arrowShadow.set()
            NSColor(calibratedWhite: 0.09, alpha: 0.97).setFill()
            arrow.fill()
            NSGraphicsContext.restoreGraphicsState()

            NSColor(calibratedWhite: 0.99, alpha: 0.96).setStroke()
            arrow.lineWidth = 1.6
            arrow.stroke()
        }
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

    var lastClickSeq = 0
    var lastActivityAt = Date()
    var lastStateMod = Date.distantPast
    var lastFrame = screenFrame
    var isVisible = false
    var autoFaded = false
    let stateURL = URL(fileURLWithPath: stateFile)

    let pollTimer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { _ in
        if let attrs = try? FileManager.default.attributesOfItem(atPath: stateFile),
           let modDate = attrs[.modificationDate] as? Date,
           modDate > lastStateMod,
           let data = try? Data(contentsOf: stateURL),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            lastStateMod = modDate
            lastActivityAt = Date()
            autoFaded = false

            if let stop = obj["stop"] as? Bool, stop {
                app.terminate(nil)
                return
            }

            let visible = (obj["visible"] as? Bool) ?? true
            if let label = obj["label"] as? String {
                view.labelText = label
            }

            if let x = obj["x"] as? Double,
               let y = obj["y"] as? Double,
               let w = obj["w"] as? Double,
               let h = obj["h"] as? Double,
               w > 40, h > 40 {
                let flippedY = screenFrame.height - y - h
                let targetRect = NSRect(x: x, y: flippedY, width: w, height: h)
                if abs(targetRect.origin.x - lastFrame.origin.x) > 1 ||
                   abs(targetRect.origin.y - lastFrame.origin.y) > 1 ||
                   abs(targetRect.size.width - lastFrame.size.width) > 1 ||
                   abs(targetRect.size.height - lastFrame.size.height) > 1 {
                    lastFrame = targetRect
                    window.setFrame(targetRect, display: true)
                    blur.updateMask()
                }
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

            if visible != isVisible || autoFaded {
                isVisible = visible
                NSAnimationContext.runAnimationGroup { ctx in
                    ctx.duration = 0.18
                    window.animator().alphaValue = visible ? 1.0 : 0.0
                }
            } else if visible && window.alphaValue < 0.99 {
                NSAnimationContext.runAnimationGroup { ctx in
                    ctx.duration = 0.18
                    window.animator().alphaValue = 1.0
                }
            }
        }

        // Auto-fade softly when idle for >3.0s so overlay never lingers distractingly
        if isVisible && !autoFaded && Date().timeIntervalSince(lastActivityAt) > 3.0 {
            autoFaded = true
            NSAnimationContext.runAnimationGroup { ctx in
                ctx.duration = 0.45
                window.animator().alphaValue = 0.0
            }
        }

        // Smooth breathing glow, ease-out cursor glide, click press bounce, ripple & highlight fade
        if isVisible && !autoFaded {
            view.breathPhase += 0.06
            if view.showCursor {
                let dx = view.targetCursorPos.x - view.cursorPos.x
                let dy = view.targetCursorPos.y - view.cursorPos.y
                view.cursorPos = CGPoint(x: view.cursorPos.x + dx * 0.22, y: view.cursorPos.y + dy * 0.22)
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
        }
    }
    RunLoop.main.add(pollTimer, forMode: .common)
    app.run()
}

func cmdWatchEsc(cancelFile: String) {
    let mask = CGEventMask(1 << CGEventType.keyDown.rawValue)
    let cancelURL = URL(fileURLWithPath: cancelFile)
    let callback: CGEventTapCallBack = { _, type, event, refcon in
        if type == .keyDown {
            let keyCode = event.getIntegerValueField(.keyboardEventKeycode)
            if keyCode == 53 { // Escape key
                if let ptr = refcon {
                    let url = Unmanaged<NSURL>.fromOpaque(ptr).takeUnretainedValue() as URL
                    let msg = "\(Date().timeIntervalSince1970):Esc key pressed\n"
                    try? msg.write(to: url, atomically: true, encoding: .utf8)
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
