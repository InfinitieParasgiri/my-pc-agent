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

final class OverlayView: NSView {
    var labelText: String = ""

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        let borderColor = NSColor(calibratedRed: 0.0, green: 0.65, blue: 1.0, alpha: 0.9)
        let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 2, dy: 2), xRadius: 8, yRadius: 8)
        path.lineWidth = 4
        borderColor.setStroke()
        path.stroke()

        if !labelText.isEmpty {
            let attrs: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 12, weight: .semibold),
                .foregroundColor: NSColor.white,
            ]
            let size = (labelText as NSString).size(withAttributes: attrs)
            let pillRect = NSRect(x: 10, y: bounds.height - size.height - 18, width: size.width + 16, height: size.height + 8)
            let pill = NSBezierPath(roundedRect: pillRect, xRadius: 6, yRadius: 6)
            NSColor(calibratedRed: 0.0, green: 0.45, blue: 0.85, alpha: 0.92).setFill()
            pill.fill()
            (labelText as NSString).draw(at: NSPoint(x: pillRect.minX + 8, y: pillRect.minY + 4), withAttributes: attrs)
        }
    }
}

func cmdOverlay(x: Double, y: Double, w: Double, h: Double, label: String, seconds: Double) {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)

    guard let primaryScreen = NSScreen.screens.first else {
        exit(0)
    }
    // Convert top-left screen coordinates to AppKit bottom-left coordinates.
    let flippedY = primaryScreen.frame.height - y - h
    let rect = NSRect(x: x, y: flippedY, width: max(w, 120), height: max(h, 48))

    let window = NSWindow(
        contentRect: rect,
        styleMask: .borderless,
        backing: .buffered,
        defer: false
    )
    window.isOpaque = false
    window.backgroundColor = .clear
    window.ignoresMouseEvents = true
    window.level = .floating
    window.collectionBehavior = [.canJoinAllSpaces, .transient, .ignoresCycle]
    window.hasShadow = false

    let view = OverlayView(frame: NSRect(origin: .zero, size: rect.size))
    view.labelText = label
    window.contentView = view
    window.orderFrontRegardless()

    let timeout = max(0.3, min(seconds, 60.0))
    DispatchQueue.main.asyncAfter(deadline: .now() + timeout) {
        app.terminate(nil)
    }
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
case "watch-esc":
    guard args.count >= 2 else {
        failJSON("usage: watch-esc <cancel_file>")
    }
    cmdWatchEsc(cancelFile: args[1])
default:
    failJSON("unknown_command: \(cmd)")
}
