# Project History — my-pc-agent

## 2026-12-24 — Cross-Platform Computer Use Architecture (v0.2.0)
- **Feature:** Upgraded `my-pc-agent` from a basic `pyautogui` MCP server to a cross-platform (macOS, Windows, Linux) Computer Use plugin inspired by `WebisityStudio/antigravity-computer-use`, with zero new Python dependencies.
- **Files added:**
  - `safety.py` — `SafetyPolicy` (blocked apps, sensitive title keywords, dangerous hotkeys, optional `~/.my-pc-agent-policy.json`), `CancellationController` (thread + flag-file kill-switch), and logging setup.
  - `ax_diff.py` — `UiElement` model, compact `[e1]` ref serializer, and `AxStateTracker` for token-efficient UI diffs (`+`, `~`, `-`).
  - `backends/__init__.py`, `backends/base.py`, `backends/fallback.py` — shared backend factory & `DesktopBackend` interface with `pyautogui` fallbacks.
  - `backends/macos.py`, `helpers/macos/MacHelper.swift`, `helpers/macos/build.sh` — native macOS Swift helper (`permissions`, `list-windows`, `ax-tree`, `ax-press`, `ax-set-value`, `focus-window`, click-through `overlay`, global Esc `watch-esc`) + `screencapture -l` occluded window capture.
  - `backends/windows.py`, `helpers/windows/WinCuaHelper.csproj`, `helpers/windows/WinCuaHelper.cs`, `helpers/windows/build.ps1` — Windows backend with built-in Win32 `ctypes` window listing & Esc watcher plus optional .NET 8 UI Automation / `PrintWindow` / overlay helper.
  - `backends/linux.py`, `helpers/linux/README.md` — Linux backend for X11 (`wmctrl`, `xdotool`, `import`) & Wayland (`grim`, `ydotool`) plus AT-SPI2 accessibility tree support.
  - `tests/test_core.py` — unit tests for safety gates, cancellation, AX diffing, and backend selection.
- **Files modified:**
  - `my_pc_agent.py` — kept all 9 original tools and added `list_windows`, `focus_window`, `capture_window`, `get_ui_tree`, `click_element`, `set_element_value`, `run_steps`, `set_overlay`, `cancel_actions`, `reset_cancel`, `safety_status`, `capabilities`.
  - `plugin.json` — bumped to `0.2.0` with updated description.
  - `pyproject.toml` — bumped to `0.2.0`, added `py-modules = ["my_pc_agent", "safety", "ax_diff"]` and `packages = ["backends"]` (no new dependencies).
  - `README.md` — documented cross-platform setup, new tools, safety policy, and kill-switch.
- **Verification:**
  - `python3 -m py_compile` passed on all Python modules.
  - `python3 -m unittest discover -s tests -v`: 12/12 passed.
  - Compiled `helpers/macos/my_pc_agent_macos` with Swift 6.4.2; live-verified `permissions` and `list-windows`.
- **Pending tasks:**
  - Grant macOS **Accessibility** and **Screen Recording** permissions to test `get_ui_tree`, `click_element`, and `capture_window` live.
  - Build/verify `helpers/windows/WinCuaHelper.exe` on a Windows 10/11 machine and test Linux backend on X11/Wayland.
  - Update `YOUR_USERNAME` in `mcp_config.json` when publishing/installing via GitHub, or install locally.

## 2026-12-24 — Global Plugin Installation
- **Feature:** Updated `mcp_config.json` and `plugin.json` with GitHub repo `https://github.com/InfinitieParasgiri/my-pc-agent`, and installed the plugin globally into `~/.gemini/config/plugins/my-pc-agent/`.
- **Files modified:** `mcp_config.json`, `plugin.json`, `PROJECT_HISTORY.md`.
- **Pending tasks:**
  - Commit & push the updated `mcp_config.json` and `plugin.json` to GitHub.
  - Install `uv` (`uvx`) so the MCP server launches cleanly, and grant macOS Accessibility + Screen Recording permissions.

## 2026-12-24 — Fix Helper Discovery for uvx Installs
- **Root cause:** When launched via `uvx --from git+...`, `site-packages` does not contain `helpers/macos/my_pc_agent_macos`, so `capabilities` reported `helper_built: false` and `list_windows` returned empty.
- **Fix:** Updated `backends/macos.py` and `backends/windows.py` to also search `~/.gemini/config/plugins/my-pc-agent/helpers/...` and `~/.local/share/my-pc-agent/helpers/...`.
- **Files modified:** `backends/macos.py`, `backends/windows.py`, `PROJECT_HISTORY.md`.
- **Pending tasks:** Commit & push to GitHub and restart Antigravity so `uvx` picks up the updated commit (and ensure `~/.gemini/config/plugins/my-pc-agent/mcp_config.json` uses the latest version).

## 2026-12-24 — Dark Blur Border Overlay & Smooth Animated AI Arrow
- **Feature:** Upgraded the click-through overlay on macOS (`MacHelper.swift`) to a dark grey blurred vignette border (`NSVisualEffectView` + layered soft dark rim), centered frosted status pill (`✦ <action> · Esc to stop`), and a persistent 60 FPS `overlay-daemon` with a smooth easing custom AI arrow + expanding click ripple ring. Updated `WinCuaHelper.cs` overlay styling to match.
- **Files modified:** `helpers/macos/MacHelper.swift`, `backends/base.py`, `backends/macos.py`, `helpers/windows/WinCuaHelper.cs`, `PROJECT_HISTORY.md`.
- **Verification:** Recompiled `my_pc_agent_macos` with 0 warnings; `python3 -m py_compile` passed; `unittest` 12/12 passed; synced to `~/.gemini/config/plugins/my-pc-agent/`.
- **Pending tasks:** Commit & push updates to GitHub and restart Antigravity so `uvx` loads the updated backends.

## 2026-12-24 — Fix macOS Helper Code Signature & Verify Live 25s Demo
- **Root cause:** Overwriting `my_pc_agent_macos` in place invalidated macOS arm64 ad-hoc code signature (`EXIT=137`), causing `capabilities` to show `permissions: null`.
- **Fix:** Replaced & re-signed the binary with `codesign --force --sign -`, and updated `helpers/macos/build.sh` to always ad-hoc sign after compiling.
- **Verification:** `capabilities` returned all `true`; live 25s `run_steps` batch (10/10 steps: `focus_window`, `wait`, `scroll`, `click`) opened **"Change Your Brain: Neuroscientist Dr. Andrew Huberman"** in Brave with dark blur overlay & smooth AI arrow, then cleanly hid overlay.

## 2026-12-24 — Hide macOS Python Dock Icon
- **Feature:** Added `_hide_dock_icon()` in `backends/macos.py` using `ctypes` (`NSApplication.setActivationPolicy_(2)` / `.prohibited`) at startup and after `pyautogui` initializes so the Python rocket icon no longer appears in the macOS Dock.
- **Files modified:** `backends/macos.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile`, `_hide_dock_icon()` smoke test, and `unittest` 12/12 passed; synced to global plugin.

## 2026-12-24 — Native CGEvent, Persistent Daemon, & Polished Overlay UI
- **Speed:** Added persistent stdin/stdout JSON-RPC `daemon` mode in `helpers/macos/MacHelper.swift` and `_rpc()` client in `backends/macos.py`, routing `permissions`, `list-windows`, `focus-window`, `ax-tree`, `ax-press`, `ax-set-value`, and native `CGEvent` input (`click`, `scroll`, `type` with Unicode support) through one warm helper process (no `pyautogui` Dock icon).
- **UI Polish:** Upgraded `OverlayView` in `MacHelper.swift` with subtle breathing edge glow, target element highlight box (`highlight_rect`), click-press bounce scale animation, auto-fade after 3s idle, file-mtime skip check to save CPU, and live `Step X/Y · <action>` pill updates + auto-refocus guard inside `run_steps`.
- **Files modified:** `helpers/macos/MacHelper.swift`, `backends/base.py`, `backends/macos.py`, `my_pc_agent.py`, `PROJECT_HISTORY.md`.
- **Verification:** Recompiled & ad-hoc signed `my_pc_agent_macos` (0 warnings); `py_compile` passed; `unittest` 12/12 passed; synced to global plugin.

## 2026-12-24 — White Blur Border, No Auto-Hide, Mini PiP Preview, Faster `_done()`
- **UI:** Switched `BlurBorderView` & `OverlayView` in `helpers/macos/MacHelper.swift` to a **white frosted blur glow** border around the full screen with a frosted white status pill (`✦ <action> · Esc to stop`). **Removed 3s auto-hide** so the overlay stays visible continuously until `visible=false` or `stop=true`.
- **Background PiP Preview:** Added `PipPreviewView` floating click-through mini preview card (bottom-right, 290x190) showing a live thumbnail of the target window (captured asynchronously via `screencapture -l` on a background queue), pulsing green active dot, app name, and current status.
- **Speed:** Reduced `_done()` post-action sleep in `my_pc_agent.py` from `0.8s` to `0.15s`.
- **Files modified:** `helpers/macos/MacHelper.swift`, `backends/macos.py`, `my_pc_agent.py`, `PROJECT_HISTORY.md`.
- **Verification:** Recompiled & ad-hoc signed `my_pc_agent_macos` (0 warnings); `py_compile` passed; `unittest` 12/12 passed; synced to global plugin.
