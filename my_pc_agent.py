"""My PC agent: cross-platform Computer Use MCP server for macOS, Windows, and Linux.

Features:
- Backward-compatible pixel tools (screenshot, zoom, click, type_at, press_keys, press_at, scroll, wait, open_app)
- Native OS window management & occluded window capture (list_windows, focus_window, capture_window)
- Accessibility tree snapshots & token-efficient diffs (get_ui_tree, click_element, set_element_value)
- Batched multi-step runner with kill-switch checks between steps (run_steps)
- Click-through visual focus overlay (set_overlay)
- Safety guardrails (blocked apps/titles/hotkeys) + Esc kill-switch + audit log
"""
import threading
import time
from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP, Image

from ax_diff import AxStateTracker
from backends import get_backend
from browser_cdp import BrowserCdpEngine, format_snapshot
from safety import (
    ActionCancelled,
    CANCEL_FILE,
    CancellationController,
    SafetyPolicy,
    SafetyViolation,
    configure_logging,
)

mcp = FastMCP("my-pc-agent")
logger = configure_logging()
policy = SafetyPolicy.load()
canceller = CancellationController(CANCEL_FILE)
ax_tracker = AxStateTracker()
backend = get_backend()
browser = BrowserCdpEngine()


def _png_image(data: bytes) -> Image:
    return Image(data=data, format="png")


def _look() -> Image:
    return _png_image(backend.capture_screen_png())


def _done(message: str, include_screenshot: bool = True):
    logger.info(message)
    if include_screenshot:
        time.sleep(0.15)
        return [message, _look()]
    return message


def _guard_active_window() -> None:
    """Check if the currently focused window is on the safety blocklist."""
    try:
        active = backend.get_active_window()
    except Exception:
        active = None
    if active:
        policy.check_app(active.app_name, active.title, active.bundle_id)


def _before_action(check_window: bool = True) -> None:
    canceller.check()
    if check_window:
        _guard_active_window()


# ---------------------------------------------------------------------------
# Original backward-compatible tools
# ---------------------------------------------------------------------------

@mcp.tool()
def screenshot():
    """See the screen. Use these coordinates in other tools."""
    canceller.check()
    return _look()


@mcp.tool()
def zoom(left: int, top: int, right: int, bottom: int):
    """Read small text. Click coordinates still come from screenshot()."""
    canceller.check()
    return _png_image(backend.capture_zoom_png(left, top, right, bottom))


@mcp.tool()
def open_app(name: str):
    """Open any installed app by name."""
    canceller.check()
    policy.check_app(app_name=name)
    backend.open_app(name)
    return _done(f"Tried to open {name}; check the screen")


@mcp.tool()
def press_keys(keys: List[str]):
    """Press any key or shortcut. On macOS use 'command' where others use 'ctrl'."""
    _before_action(check_window=True)
    policy.check_hotkey(keys)
    checked = backend.press_keys(keys)
    return _done(f"Pressed {'+'.join(checked)}")


@mcp.tool()
def click(x: int, y: int, double: bool = False):
    """Click a point using screenshot() coordinates."""
    _before_action(check_window=True)
    backend.click(x, y, double=double)
    return _done(f"Clicked {x},{y}" + (" (double)" if double else ""))


@mcp.tool()
def type_at(x: int, y: int, text: str, sensitive: bool = False):
    """Click a box and type English text. Set sensitive=True to avoid logging details."""
    _before_action(check_window=True)
    backend.type_at(x, y, text)
    msg = "Typed sensitive text" if sensitive else f"Typed {len(text)} characters at {x},{y}"
    return _done(msg)


@mcp.tool()
def press_at(x: int, y: int, keys: List[str]):
    """Click a window, then press a key or shortcut."""
    _before_action(check_window=True)
    policy.check_hotkey(keys)
    checked = backend.press_at(x, y, keys)
    return _done(f"Pressed {'+'.join(checked)} at {x},{y}")


@mcp.tool()
def scroll(x: int, y: int, notches: int):
    """Scroll at a point. Negative goes down."""
    _before_action(check_window=True)
    backend.scroll(x, y, notches)
    return _done(f"Scrolled {notches} at {x},{y}")


@mcp.tool()
def wait(seconds: float):
    """Wait up to 10 seconds for something to load."""
    clamped = min(max(seconds, 0.0), 10.0)
    end = time.time() + clamped
    while time.time() < end:
        canceller.check()
        time.sleep(min(0.1, max(0.0, end - time.time())))
    return _done(f"Waited {clamped:.1f}s")


# ---------------------------------------------------------------------------
# Native window & accessibility tools
# ---------------------------------------------------------------------------

@mcp.tool()
def list_windows():
    """List visible desktop windows with IDs, titles, bounds, and active state."""
    canceller.check()
    return [w.to_dict() for w in backend.list_windows()]


@mcp.tool()
def focus_window(window_id: str):
    """Bring a window to the front by window_id from list_windows()."""
    canceller.check()
    win = backend.find_window(window_id)
    if win:
        policy.check_app(win.app_name, win.title, win.bundle_id)
    ok = backend.focus_window(window_id)
    if not ok:
        raise RuntimeError(f"Could not focus window {window_id}")
    return _done(f"Focused window {window_id}", include_screenshot=False)


@mcp.tool()
def capture_window(window_id: str):
    """Capture a specific window (supports occluded windows on macOS/Windows)."""
    canceller.check()
    win = backend.find_window(window_id)
    if win:
        policy.check_app(win.app_name, win.title, win.bundle_id)
    data, mode = backend.capture_window_png(window_id)
    logger.info("Captured window %s via %s", window_id, mode)
    return [f"Captured window {window_id} ({mode})", _png_image(data)]


@mcp.tool()
def get_ui_tree(
    window_id: Optional[str] = None,
    max_depth: int = 5,
    max_nodes: int = 120,
    diff_only: bool = True,
):
    """Get a token-efficient accessibility tree snapshot (or diff vs previous snapshot).

    Returns clickable element refs like [e1], [e2] usable with click_element / set_element_value.
    """
    canceller.check()
    win = backend.find_window(window_id) if window_id else backend.get_active_window()
    if win:
        policy.check_app(win.app_name, win.title, win.bundle_id)
    window_key, elements = backend.get_ui_tree(
        window_id=window_id,
        max_depth=max(1, min(max_depth, 10)),
        max_nodes=max(10, min(max_nodes, 400)),
    )
    if not elements:
        return {
            "mode": "empty",
            "window_key": window_key,
            "count": 0,
            "tree": "(no accessibility elements available — check OS permissions or use screenshot())",
        }
    return ax_tracker.record(window_key, elements, diff_only=diff_only)


@mcp.tool()
def click_element(ref: str, double: bool = False):
    """Click/press an element ref (e.g. 'e3') from the latest get_ui_tree() snapshot."""
    _before_action(check_window=True)
    elem = ax_tracker.get_element(ref)
    if elem is None:
        raise ValueError(f"Unknown element ref '{ref}'. Call get_ui_tree() first.")
    method = backend.click_element(elem, double=double)
    return _done(f"Activated {ref} ({elem.role} {elem.title!r}) via {method}")


@mcp.tool()
def set_element_value(ref: str, text: str, sensitive: bool = False):
    """Set text on an element ref from get_ui_tree() via native AX/UIA or click+type."""
    _before_action(check_window=True)
    elem = ax_tracker.get_element(ref)
    if elem is None:
        raise ValueError(f"Unknown element ref '{ref}'. Call get_ui_tree() first.")
    method = backend.set_element_value(elem, text)
    label = "sensitive text" if sensitive else f"{len(text)} chars"
    return _done(f"Set {label} on {ref} via {method}")


# ---------------------------------------------------------------------------
# Batched multi-step runner
# ---------------------------------------------------------------------------

def _execute_step(step: Dict[str, Any]) -> str:
    action = str(step.get("action", "")).strip().lower()
    if not action:
        raise ValueError("Step is missing 'action'")

    if action == "click":
        _before_action(check_window=True)
        backend.click(int(step["x"]), int(step["y"]), double=bool(step.get("double", False)))
        return f"click({step['x']},{step['y']})"
    if action == "type_at":
        _before_action(check_window=True)
        backend.type_at(int(step["x"]), int(step["y"]), str(step["text"]))
        return "type_at(sensitive)" if step.get("sensitive") else f"type_at({len(str(step['text']))} chars)"
    if action == "press_keys":
        _before_action(check_window=True)
        keys = list(step["keys"])
        policy.check_hotkey(keys)
        checked = backend.press_keys(keys)
        return f"press_keys({'+'.join(checked)})"
    if action == "scroll":
        _before_action(check_window=True)
        backend.scroll(int(step["x"]), int(step["y"]), int(step["notches"]))
        return f"scroll({step['notches']})"
    if action == "wait":
        secs = min(max(float(step.get("seconds", 0.5)), 0.0), 10.0)
        end = time.time() + secs
        while time.time() < end:
            canceller.check()
            time.sleep(min(0.1, max(0.0, end - time.time())))
        return f"wait({secs:.1f}s)"
    if action == "click_element":
        _before_action(check_window=True)
        elem = ax_tracker.get_element(str(step["ref"]))
        if elem is None:
            raise ValueError(f"Unknown element ref '{step['ref']}'")
        method = backend.click_element(elem, double=bool(step.get("double", False)))
        return f"click_element({step['ref']},{method})"
    if action == "set_element_value":
        _before_action(check_window=True)
        elem = ax_tracker.get_element(str(step["ref"]))
        if elem is None:
            raise ValueError(f"Unknown element ref '{step['ref']}'")
        method = backend.set_element_value(elem, str(step["text"]))
        return f"set_element_value({step['ref']},{method})"
    if action == "focus_window":
        canceller.check()
        wid = str(step["window_id"])
        win = backend.find_window(wid)
        if win:
            policy.check_app(win.app_name, win.title, win.bundle_id)
        if not backend.focus_window(wid):
            raise RuntimeError(f"Could not focus window {wid}")
        return f"focus_window({wid})"
    if action == "open_app":
        canceller.check()
        name = str(step["name"])
        policy.check_app(app_name=name)
        backend.open_app(name)
        return f"open_app({name})"

    raise ValueError(f"Unsupported step action: {action}")


@mcp.tool()
def run_steps(steps: List[Dict[str, Any]], stop_on_error: bool = True, return_diff: bool = True):
    """Run a batch of desktop actions in sequence with safety gates and kill-switch checks.

    Supported step actions: click, type_at, press_keys, scroll, wait,
    click_element, set_element_value, focus_window, open_app.
    """
    if len(steps) > policy.max_steps_per_batch:
        raise ValueError(f"Too many steps ({len(steps)} > max {policy.max_steps_per_batch})")

    results: List[Dict[str, Any]] = []
    pinned_window_id: Optional[str] = None
    last_mouse = backend.mouse_position()
    for idx, step in enumerate(steps, start=1):
        try:
            canceller.check()
            action_name = str(step.get("action", "")).strip().lower()
            # Skydive Auto-Yield: if user physically moves mouse > 120px before next step, pause cleanly.
            if idx > 1 and last_mouse is not None and action_name not in {"wait", "focus_window"}:
                cur_mouse = backend.mouse_position()
                if cur_mouse is not None:
                    dist = ((cur_mouse[0] - last_mouse[0]) ** 2 + (cur_mouse[1] - last_mouse[1]) ** 2) ** 0.5
                    if dist > 120:
                        logger.info("Auto-yield: user moved mouse %.0fpx", dist)
                        backend.set_overlay(visible=False)
                        results.append({
                            "step": idx,
                            "ok": False,
                            "stopped": True,
                            "error": "Auto-yield: user moved the mouse",
                        })
                        break
            backend.update_overlay_label(f"Step {idx}/{len(steps)} · {action_name}")
            if action_name == "focus_window":
                pinned_window_id = str(step["window_id"])
            elif pinned_window_id and action_name in {"click", "type_at", "scroll", "press_keys"}:
                active = backend.get_active_window()
                if active and str(active.window_id) != pinned_window_id:
                    backend.focus_window(pinned_window_id)
            if action_name in {"click_element", "set_element_value"}:
                elem = ax_tracker.get_element(str(step.get("ref", "")))
                if elem is not None:
                    cx, cy = elem.center
                    backend.show_agent_cursor(
                        cx,
                        cy,
                        label=f"Step {idx}/{len(steps)} · {action_name}",
                        is_click=True,
                        highlight_bounds=elem.bounds,
                    )
            summary = _execute_step(step)
            last_mouse = backend.mouse_position()
            logger.info("Batch step %d/%d ok: %s", idx, len(steps), summary)
            results.append({"step": idx, "ok": True, "summary": summary})
        except (ActionCancelled, SafetyViolation) as exc:
            logger.warning("Batch step %d/%d stopped: %s", idx, len(steps), exc)
            try:
                backend.set_overlay(visible=False)
            except Exception:
                pass
            results.append({"step": idx, "ok": False, "error": str(exc), "stopped": True})
            break
        except Exception as exc:
            logger.warning("Batch step %d/%d error: %s", idx, len(steps), exc)
            results.append({"step": idx, "ok": False, "error": str(exc)})
            if stop_on_error:
                break

    backend.update_overlay_label(f"Done · {sum(1 for r in results if r.get('ok'))}/{len(steps)}")

    payload: Dict[str, Any] = {
        "completed": sum(1 for r in results if r.get("ok")),
        "total": len(steps),
        "results": results,
    }
    if return_diff:
        try:
            window_key, elements = backend.get_ui_tree()
            if elements:
                payload["ui_diff"] = ax_tracker.record(window_key, elements, diff_only=True)
        except Exception:
            pass
    return payload


# ---------------------------------------------------------------------------
# Dual-mode CDP Browser Engine (single-tab, background, DOM refs, console/network)
# ---------------------------------------------------------------------------

def _show_browser_overlay(label: str) -> None:
    """Keep the 4-edge white gradient glow + mini PiP card synced to the exact CDP browser window."""
    try:
        cdp_pid = browser._proc.pid if getattr(browser, "_proc", None) else None
        win_id = None
        fallback_id = None
        for w in backend.list_windows():
            if cdp_pid and w.pid == cdp_pid:
                win_id = w.window_id
                break
            app_l = (w.app_name or "").lower()
            if fallback_id is None and any(b in app_l for b in ("brave", "chrome", "edge", "chromium")):
                fallback_id = w.window_id
        backend.set_overlay(window_id=win_id or fallback_id, label=label, visible=True)
    except Exception:
        pass


@mcp.tool()
def browser_open(url: Optional[str] = None, headless: bool = False):
    """Connect to (or launch) a visible Chromium browser over CDP in one dedicated tab."""
    canceller.check()
    info = browser.ensure_connected(headless=headless)
    if not headless:
        _show_browser_overlay("Browser · Opening...")
    if url:
        res = browser.goto(url)
        if not headless:
            _show_browser_overlay(f"Browser · {res.get('title', 'Ready')[:28]}")
        return res
    return info


@mcp.tool()
def browser_tabs():
    """List open tabs in the CDP browser session."""
    canceller.check()
    return browser.list_tabs()


@mcp.tool()
def browser_goto(url: str, wait_ms: int = 1200):
    """Navigate inside the SAME single tab (no new tabs, overlay + PiP stay visible)."""
    canceller.check()
    _show_browser_overlay("Browser · Loading page...")
    result = browser.goto(url, wait_ms=wait_ms)
    _show_browser_overlay(f"Browser · {result.get('title', 'Loaded')[:28]}")
    logger.info("browser_goto %s (console_errs=%d, net_errs=%d)", url, result["console_errors"], result["network_errors"])
    return result


@mcp.tool()
def browser_snapshot(max_items: int = 80):
    """Read visible interactive DOM elements with clickable [b1], [b2] refs."""
    canceller.check()
    return format_snapshot(browser.snapshot(max_items=max_items))


@mcp.tool()
def browser_click(ref: str):
    """Click a DOM element ref (e.g. 'b3') directly inside the page DOM."""
    canceller.check()
    _show_browser_overlay(f"Browser · Clicking {ref}")
    result = browser.click_ref(ref)
    _show_browser_overlay(f"Browser · {result.get('title', 'Done')[:28]}")
    logger.info("browser_click %s -> %s", ref, result.get("url"))
    return result


@mcp.tool()
def browser_fill(ref: str, text: str, submit: bool = False, sensitive: bool = False):
    """Fill an input/textarea ref (React/Vue-safe); optionally submit."""
    canceller.check()
    _show_browser_overlay(f"Browser · Typing into {ref}")
    result = browser.fill_ref(ref, text, submit=submit)
    logger.info("browser_fill %s (%s)", ref, "sensitive" if sensitive else f"{len(text)} chars")
    return result


@mcp.tool()
def browser_select(ref: str, value: str):
    """Select an option by value or visible label in a <select> dropdown ref."""
    canceller.check()
    _show_browser_overlay(f"Browser · Selecting {value[:18]}")
    result = browser.select_ref(ref, value)
    logger.info("browser_select %s -> %s", ref, value)
    return result


@mcp.tool()
def browser_hover(ref: str):
    """Hover over a DOM element ref (for dropdown menus, tooltips, etc.)."""
    canceller.check()
    _show_browser_overlay(f"Browser · Hovering {ref}")
    result = browser.hover_ref(ref)
    logger.info("browser_hover %s", ref)
    return result


@mcp.tool()
def browser_wait_for(text: Optional[str] = None, selector: Optional[str] = None, timeout: float = 10.0):
    """Wait only until the given text or CSS selector appears on the page."""
    canceller.check()
    return browser.wait_for(text=text, selector=selector, timeout=timeout)


@mcp.tool()
def browser_scroll(direction: str = "down", pixels: int = 650):
    """Scroll inside the active CDP browser tab."""
    canceller.check()
    _show_browser_overlay(f"Browser · Scrolling {direction}")
    return browser.scroll(direction=direction, pixels=pixels)


@mcp.tool()
def browser_eval(js: str):
    """Run targeted JavaScript in the active CDP browser tab and return its JSON value."""
    canceller.check()
    return browser.eval_js(js)


@mcp.tool()
def browser_console(errors_only: bool = False):
    """Return captured browser console logs and uncaught JavaScript exceptions."""
    canceller.check()
    return browser.get_console(errors_only=errors_only)


@mcp.tool()
def browser_network(errors_only: bool = True, url_contains: str = ""):
    """Return captured HTTP requests (method, URL, status, POST body). Set errors_only=False for all APIs."""
    canceller.check()
    return browser.get_network(errors_only=errors_only, url_contains=url_contains)


@mcp.tool()
def browser_screenshot():
    """Capture a crisp PNG screenshot of the CDP tab (works even behind other windows)."""
    canceller.check()
    return _png_image(browser.screenshot_png())


@mcp.tool()
def browser_close(keep_overlay: bool = True):
    """Close the CDP browser session. By default keeps top-center status pill open as 'Done' until close/double-Esc."""
    browser.close()
    try:
        if keep_overlay:
            backend.update_overlay_label("Done · Ready for next task")
        else:
            backend.set_overlay(visible=False)
    except Exception:
        pass
    logger.info("Closed CDP browser session (keep_overlay=%s)", keep_overlay)
    return {"closed": True, "overlay_kept": keep_overlay}


@mcp.tool()
def browser_guide(ref: str, label: str = "Look here", duration: float = 4.0):
    """Highlight a DOM element inside the active CDP browser tab with a spotlight ring and tooltip."""
    canceller.check()
    _show_browser_overlay(f"Guide · {label[:24]}")
    return browser.guide_ref(ref, label=label, duration=duration)


# ---------------------------------------------------------------------------
# Skydive Guide Mode (point, highlight, annotate, walkthrough — no clicking!)
# ---------------------------------------------------------------------------

@mcp.tool()
def guide_point(x: int, y: int, label: str = "Look here", duration: float = 4.0):
    """Glide the custom AI arrow to a screen point with a pulsing spotlight ring & tooltip (does not click)."""
    canceller.check()
    rx, ry = backend.real_point(x, y)
    ok = backend.guide_point(rx, ry, label=label)
    logger.info("guide_point %d,%d %r", x, y, label)
    if duration > 0:
        time.sleep(min(float(duration), 10.0))
    return {"ok": ok, "guided": [x, y], "label": label}


@mcp.tool()
def guide_element(ref: str, label: str = "", duration: float = 4.0):
    """Highlight and point at an accessibility element ref from get_ui_tree() without clicking."""
    canceller.check()
    elem = ax_tracker.get_element(ref)
    if elem is None:
        raise ValueError(f"Unknown element ref '{ref}'. Call get_ui_tree() first.")
    cx, cy = elem.center
    tip = label or f"{elem.role}: {elem.title}"
    ok = backend.guide_point(cx, cy, label=tip, bounds=elem.bounds)
    logger.info("guide_element %s %r", ref, tip)
    if duration > 0:
        time.sleep(min(float(duration), 10.0))
    return {"ok": ok, "ref": ref, "label": tip, "bounds": list(elem.bounds)}


@mcp.tool()
def annotate_screen(items: List[Dict[str, Any]], label: str = "Guide"):
    """Draw temporary click-through numbered badges, boxes, and callouts on screen.

    Each item accepts: {"x": int, "y": int, "w": int, "h": int, "label": str, "badge": str}.
    """
    canceller.check()
    normalized = []
    for idx, item in enumerate(items, start=1):
        normalized.append({
            "x": float(item.get("x", 0)),
            "y": float(item.get("y", 0)),
            "w": float(item.get("w", 0)),
            "h": float(item.get("h", 0)),
            "label": str(item.get("label", "")),
            "badge": str(item.get("badge", idx)),
        })
    ok = backend.set_annotations(normalized, label=label)
    logger.info("annotate_screen count=%d", len(normalized))
    return {"ok": ok, "count": len(normalized)}


@mcp.tool()
def clear_annotations():
    """Clear all on-screen Skydive annotations, tooltip callouts, and spotlight ring."""
    ok = backend.clear_annotations()
    return {"ok": ok, "cleared": True}


@mcp.tool()
def guide_walkthrough(steps: List[Dict[str, Any]], delay: float = 2.0):
    """Play a multi-step visual guide over the screen (each step: {x, y, label, w?, h?})."""
    shown = 0
    clamped_delay = min(max(float(delay), 0.5), 8.0)
    for idx, step in enumerate(steps, start=1):
        canceller.check()
        x = int(step.get("x", 0))
        y = int(step.get("y", 0))
        w = int(step.get("w", 0))
        h = int(step.get("h", 0))
        tip = str(step.get("label", f"Step {idx}/{len(steps)}"))
        bounds = (x, y, w, h) if w > 0 and h > 0 else None
        backend.guide_point(x, y, label=f"{idx}/{len(steps)} · {tip}", bounds=bounds)
        shown += 1
        end = time.time() + clamped_delay
        while time.time() < end:
            canceller.check()
            time.sleep(0.1)
    return {"ok": True, "steps_shown": shown}


# ---------------------------------------------------------------------------
# Optional hands-free earbud voice trigger (no Terminal needed)
# ---------------------------------------------------------------------------

_voice_proc = None


def _find_voice_python() -> str:
    import shutil
    import subprocess
    import sys

    candidates = [sys.executable]
    for path in (shutil.which("python3"), "/usr/bin/python3", "/opt/homebrew/bin/python3", shutil.which("python")):
        if path and path not in candidates:
            candidates.append(path)
    for py in candidates:
        try:
            chk = subprocess.run(
                [py, "-c", "import speech_recognition, pyaudio"],
                capture_output=True,
                timeout=3,
            )
            if chk.returncode == 0:
                return py
        except Exception:
            continue
    return sys.executable


@mcp.tool()
def start_voice_trigger(wake: str = "hey sky", no_wake: bool = False):
    """Start hands-free earbud listening in the background (auto-types into Antigravity)."""
    global _voice_proc
    import subprocess
    from pathlib import Path

    if _voice_proc and _voice_proc.poll() is None:
        return {"running": True, "already_running": True}
    script = Path(__file__).resolve().parent / "voice_trigger.py"
    if not script.exists():
        raise FileNotFoundError("voice_trigger.py not found")
    py_exe = _find_voice_python()
    args = [py_exe, str(script)]
    if no_wake:
        args.append("--no-wake")
    else:
        args.extend(["--wake", wake])
    _voice_proc = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.6)
    if _voice_proc.poll() is not None:
        err = (_voice_proc.stderr.read() if _voice_proc.stderr else "").strip()
        raise RuntimeError(f"Voice trigger exited immediately ({py_exe}): {err or 'missing SpeechRecognition/pyaudio'}")
    logger.info("Started voice_trigger.py (pid=%s, py=%s, wake=%r)", _voice_proc.pid, py_exe, "" if no_wake else wake)
    return {"running": True, "pid": _voice_proc.pid, "python": py_exe, "wake": "" if no_wake else wake}


@mcp.tool()
def stop_voice_trigger():
    """Stop the background hands-free earbud listener."""
    global _voice_proc
    if _voice_proc and _voice_proc.poll() is None:
        _voice_proc.terminate()
        _voice_proc = None
        logger.info("Stopped voice_trigger.py")
        return {"running": False, "stopped": True}
    return {"running": False, "stopped": False}


# ---------------------------------------------------------------------------
# Overlay, kill-switch, and diagnostics
# ---------------------------------------------------------------------------

@mcp.tool()
def set_overlay(window_id: Optional[str] = None, label: str = "my-pc-agent", visible: bool = True):
    """Show or hide the click-through visual indicator border over a window."""
    ok = backend.set_overlay(window_id=window_id, label=label, visible=visible)
    return {"ok": ok, "visible": visible}


@mcp.tool()
def cancel_actions(reason: str = "Cancelled by tool call"):
    """Trigger the global kill-switch to stop pending or batched actions."""
    canceller.trigger(reason)
    logger.warning("Kill-switch triggered: %s", reason)
    return {"cancelled": True, "reason": reason}


@mcp.tool()
def reset_cancel():
    """Clear the kill-switch flag so actions can resume."""
    canceller.reset()
    logger.info("Kill-switch reset")
    return {"cancelled": False}


@mcp.tool()
def safety_status():
    """Inspect active safety policy, kill-switch state, and backend capabilities."""
    return {
        "cancelled": canceller.is_cancelled(),
        "last_cancel_reason": canceller.last_reason,
        "policy": policy.to_dict(),
        "capabilities": backend.capabilities(),
    }


@mcp.tool()
def capabilities():
    """Report which native OS features are available on this machine."""
    return backend.capabilities()


def main():
    def _bg_update_helper():
        try:
            if hasattr(backend, "ensure_helper"):
                backend.ensure_helper(auto_build=True)
        except Exception as exc:
            logger.warning("Background helper check failed: %s", exc)

    threading.Thread(target=_bg_update_helper, daemon=True).start()
    try:
        backend.start_esc_watcher(str(CANCEL_FILE))
    except Exception:
        pass
    try:
        mcp.run()
    finally:
        try:
            browser.close()
        except Exception:
            pass
        try:
            backend.stop_esc_watcher()
        except Exception:
            pass


if __name__ == "__main__":
    main()
