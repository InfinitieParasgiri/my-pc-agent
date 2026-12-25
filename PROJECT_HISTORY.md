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

## 2026-12-24 — Instant Overlay Hide on Esc & Cleanup Orphaned Daemons
- **Root cause:** `watch-esc` did catch `Esc` (wrote `~/.my-pc-agent.cancel`), but `overlay-daemon` never watched the cancel file so the white blur border & PiP stayed visible. Also found an orphaned `overlay-daemon` left over from a previous restart.
- **Fix:** `overlay-daemon` now watches `~/.my-pc-agent.cancel` and hides the overlay + PiP in `0.12s` on `Esc`; `backends/macos.py` cleans up any stale `overlay-daemon` before starting a new one; `my_pc_agent.py` hides the overlay when `run_steps` catches `ActionCancelled`.
- **Files modified:** `helpers/macos/MacHelper.swift`, `backends/macos.py`, `my_pc_agent.py`, `PROJECT_HISTORY.md`.
- **Verification:** Compiled & ad-hoc signed (0 warnings), `py_compile` + `unittest` 12/12 passed, cleared orphaned daemons and synced to global plugin.

## 2026-12-24 — Smooth 4-Edge White Gradient Glow (macOS + Windows)
- **UI:** Replaced the rounded corner border with a smooth **4-edge white linear gradient fade** + crisp `1.5px` screen-edge hairline on macOS (`MacHelper.swift`) and matching 4-edge white gradient fade + frosted light pill on Windows (`WinCuaHelper.cs`). Zero awkward corner radius.
- **Files modified:** `helpers/macos/MacHelper.swift`, `helpers/windows/WinCuaHelper.cs`, `PROJECT_HISTORY.md`.
- **Verification:** Compiled & ad-hoc signed `my_pc_agent_macos` (0 warnings); `unittest` 12/12 passed; cleared stale overlay daemons and synced to global plugin.

## 2026-12-24 — Full Windows 1:1 Feature Parity (`WinCuaHelper.cs` + `backends/windows.py`)
- **Feature:** Brought Windows helper and backend to full 1:1 parity with macOS:
  - Persistent stdin/stdout JSON-RPC `daemon` mode in `WinCuaHelper.cs` and `_rpc()` client in `backends/windows.py`.
  - Native Win32/Unicode input (`SendInput` `KEYEVENTF_UNICODE`, `mouse_event` click/double/scroll).
  - Persistent click-through `overlay-daemon` (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW`) with smooth 4-edge white gradient fade, breathing glow, frosted light status pill, smooth 60 FPS custom AI arrow + click-press bounce + ripple, target element highlight box, no 3s auto-hide, instant hide on `Esc` (watches `%USERPROFILE%\.my-pc-agent.cancel`).
  - Floating bottom-right mini PiP preview card (`290x190`) with live background `PrintWindow` thumbnail, pulsing green dot, app name, and status.
- **Files modified:** `helpers/windows/WinCuaHelper.cs`, `backends/windows.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed on all Python files; `unittest` 12/12 passed; synced to global plugin.
- **Pending tasks:** Compile `WinCuaHelper.exe` via `.\helpers\windows\build.ps1` (.NET 8 SDK) and live-verify on Windows 10/11 (cannot compile/run WinForms/UIA on macOS).

## 2026-12-24 — Fix Windows Console Popups, Auto-Build Helper, and True Per-Pixel Alpha Overlay
- **Root causes found auditing Windows backend:**
  1. `TransparencyKey = Color.Magenta` is 1-bit binary transparency in WinForms, causing ugly pink fringes instead of smooth 4-edge white gradient fades.
  2. `backends/windows.py` did not pass `CREATE_NO_WINDOW`, causing black console popups when spawning `WinCuaHelper.exe`.
  3. `backends/windows.py` lacked `ensure_helper()` auto-build when `dotnet` SDK is installed.
- **Fixes:**
  - Replaced `TransparencyKey` in `WinCuaHelper.cs` with a true 32-bit per-pixel alpha layered window (`UpdateLayeredWindow` + `WS_EX_NOACTIVATE` + `Format32bppPArgb` canvas) for silky-smooth anti-aliased white glow, AI arrow, and mini PiP card with zero magenta fringes and zero focus stealing.
  - Added `CREATE_NO_WINDOW` to all Windows helper spawns and `ensure_helper()` auto-build in `backends/windows.py`.
- **Files modified:** `helpers/windows/WinCuaHelper.cs`, `backends/windows.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` 12/12 passed; synced to global plugin.

## 2026-12-25 — Dual-Mode Pure-Python CDP Browser Engine (`browser_cdp.py`)
- **Feature:** Added a zero-dependency pure-Python Chrome DevTools Protocol (CDP) WebSocket browser engine so `my-pc-agent` operates web pages like Antigravity's built-in browser, Claude, and Codex:
  - Dedicated single-tab background navigation (`browser_open`, `browser_tabs`, `browser_goto`) — no new tab spam, no focus stealing, no mouse hijack.
  - Structured DOM element snapshots with clickable `[b1]..[bN]` refs (`browser_snapshot`, `browser_click`, `browser_fill` React/Vue-safe value setter, `browser_scroll`, `browser_eval`).
  - Automatic JS console error & HTTP 4xx/5xx network tracking (`browser_console`, `browser_network`).
  - Background PNG capture via `Page.captureScreenshot` (`browser_screenshot`) and clean shutdown (`browser_close`).
  - Cross-platform Chromium/Brave/Edge discovery (macOS, Windows, Linux) using `CREATE_NO_WINDOW` on Windows.
- **Files added:** `browser_cdp.py`, `tests/test_browser_cdp.py`.
- **Files modified:** `my_pc_agent.py`, `pyproject.toml`, `PROJECT_HISTORY.md`.
- **Verification:**
  - `python3 -m py_compile` passed on all modules.
  - `python3 -m unittest discover -s tests -v`: **18/18 passed** (including RFC-6455 framing tests).
  - Live-verified headless CDP against `https://newsunitedmedia.com/`: connected, extracted **61 real DOM refs**, reported `0` console errors / `0` network errors, and captured a `78052`-byte PNG completely in the background.
  - Synced to `~/.gemini/config/plugins/my-pc-agent/`.

## 2026-12-25 — Always Show White Glow Overlay + Mini PiP During CDP Browser Actions
- **Fix:** Wired `_show_browser_overlay()` into `browser_open`, `browser_goto`, `browser_click`, `browser_fill`, `browser_scroll`, and auto-hide into `browser_close()` so the **4-edge white gradient glow + live bottom-right mini PiP card** stay visible automatically whenever `browser_*` runs (and default `--window-size=1440,900` for desktop layout).
- **Files modified:** `browser_cdp.py`, `my_pc_agent.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` 18/18 passed; synced to global plugin.

## 2026-12-25 — Pin Mini PiP Preview to Exact CDP Browser PID
- **Fix:** Updated `_show_browser_overlay()` in `my_pc_agent.py` to match the launched CDP browser's exact `browser._proc.pid` first so the mini PiP card always previews the AI's browser window instead of the user's personal Brave window.
- **Files modified:** `my_pc_agent.py`, `PROJECT_HISTORY.md`.

## 2026-12-25 — Fix Windows Magenta Fringe (Rebuild + GDI+ Text Alpha) & Stuck Overlay Cleanup
- **Root cause (from user screenshot):**
  1. Bright pink/magenta border & cursor outline proved the Windows PC was still running the old `TransparencyKey = Color.Magenta` build of `WinCuaHelper.exe`.
  2. `TextRenderer.DrawText` (GDI) zeroes out alpha on `Format32bppPArgb` bitmaps, which would hide text under `UpdateLayeredWindow`.
  3. `backends/windows.py` lacked stale overlay PID cleanup and `stop: true` signal on shutdown, leaving the overlay open after tasks finished.
- **Fixes:**
  - Replaced `TextRenderer.DrawText` with GDI+ `g.DrawString` (`AntiAliasGridFit`) + rounded pill/card paths in `WinCuaHelper.cs`.
  - Added `my_pc_agent_overlay.pid` tracking, `_kill_stale_overlay()`, auto-rebuild when `WinCuaHelper.cs` is newer than `.exe`, and `stop: true` shutdown cleanup in `backends/windows.py`.
  - Updated `helpers/windows/build.ps1` to stop any running `WinCuaHelper` before `dotnet publish`.
- **Files modified:** `helpers/windows/WinCuaHelper.cs`, `helpers/windows/build.ps1`, `backends/windows.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` 18/18 passed; synced to global plugin.

## 2026-12-25 — Zero-Manual-Build CI & Cached Auto-Updater
- **Feature:** Eliminated manual native builds for new Windows & macOS users with zero runtime speed or feature impact:
  - Added `.github/workflows/build-helpers.yml` to automatically compile self-contained `WinCuaHelper.exe` (Windows x64 — no .NET SDK required) and universal ad-hoc signed `my_pc_agent_macos` (macOS arm64 + x86_64) on every push to `helpers/**` or manual dispatch, publishing to the rolling `helpers-latest` GitHub Release with `release-meta.json` & `SHA256SUMS.txt`.
  - Added `backends/helper_updater.py` (stdlib only, 24h local cache so normal restarts stay 0ms) to auto-download & safely replace outdated/missing helpers.
  - Wired into `backends/macos.py` and `backends/windows.py` (`ensure_helper()`).
- **Files added:** `.github/workflows/build-helpers.yml`, `backends/helper_updater.py`, `tests/test_helper_updater.py`.
- **Files modified:** `backends/macos.py`, `backends/windows.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` **21/21 passed**; synced to global plugin.

## 2026-12-25 — Fix Missing `using System.IO;` in `WinCuaHelper.cs`
- **Root cause:** GitHub Actions `build-windows` failed with `CS0103` (`Path` / `File` not found) because `System.IO` wasn't imported explicitly in `WinCuaHelper.cs`.
- **Fix:** Added `using System.IO;` to `helpers/windows/WinCuaHelper.cs`.

## 2026-12-25 — Prioritize Auto-Updated Helper Path in `_SEARCH_DIRS`
- **Root cause:** Auto-updater downloaded the latest native binary to `~/.local/share/my-pc-agent/helpers/<os>/`, but that path was listed last in `_SEARCH_DIRS` — so an older local binary in `~/.gemini/config/plugins/...` could still win.
- **Fix:** Moved `~/.local/share/my-pc-agent/helpers/<os>/` to index 0 in both `backends/windows.py` and `backends/macos.py`.

## 2026-12-25 — v0.3.0 Polish: Double-Esc Kill-Switch, Full Network Logging, Browser Helpers, Docs
- **Kill-switch:** Switched macOS (`MacHelper.swift`) and Windows (`backends/windows.py`) to **double-tap `Esc`** (within `450ms`, ignoring key repeat) so single `Esc` in VS Code never accidentally cancels actions.
- **Browser CDP Engine (`browser_cdp.py` & `my_pc_agent.py`):**
  - Added full HTTP request/response tracking (`method`, `url`, `status`, `post_data`, `mime_type`, skipping static assets) via `Network.requestWillBeSent` + `browser_network(errors_only=False, url_contains="/api/")`.
  - Added `browser_select(ref, value)`, `browser_hover(ref)`, and `browser_wait_for(text, selector, timeout)`.
- **Auto-updater:** Confirmed `helper_updater.py` already checks `release-meta.json` (`installed_sha == remote_sha`) with a 24h cache so it **never** re-downloads on every restart. Skipped SHA-256 check per user choice.
- **Docs & Versioning:** Bumped `plugin.json` and `pyproject.toml` to `0.3.0`; updated `README.md` with full v0.3.0 CDP, native helper, and auto-updater docs.
- **Verification:** Recompiled & ad-hoc signed `my_pc_agent_macos` (0 warnings); `py_compile` passed; `unittest` **21/21 passed**; synced to global plugin.

## 2026-12-25 — Fix Auto-Updater Startup Trigger, Timeout & Failure Caching
- **Root causes found auditing Windows auto-update:**
  1. `my_pc_agent.py main()` never called `backend.ensure_helper(auto_build=True)` on startup, so Windows never downloaded `WinCuaHelper.exe` until `set_overlay`/`click` ran.
  2. `_download_file` had a `25s` timeout — too short for the self-contained Windows `.exe` (~150MB+ with WPF+WinForms).
  3. Failed update checks/downloads still stamped `checked_at = now`, blocking retries for 24 hours.
  4. Zero logging on updater failures made Windows debugging blind.
- **Fixes:**
  - Start `backend.ensure_helper(auto_build=True)` in a non-blocking daemon thread in `my_pc_agent.py main()`.
  - Raised `_download_file` timeout to `90s` (`_fetch_json` to `6s`), stopped caching failed checks/downloads, and added logging to `~/my-pc-agent.log` in `backends/helper_updater.py`.
- **Files modified:** `backends/helper_updater.py`, `my_pc_agent.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` **21/21 passed**; checked live GitHub Release asset URLs.

## 2026-12-25 — Deep Windows Performance, DPI, Layered-Window & Compression Fixes
- **Root causes fixed:**
  1. `WinCuaHelper.cs` ran `GetHbitmap()` + `UpdateLayeredWindow()` on a full-screen 8MB bitmap at 60 FPS **even when hidden** (~480MB/s CPU copy). Switched to `33ms` (~30 FPS) when visible, dirty-flag redraw for PiP, and **0% CPU** (renders transparent frame once) when hidden.
  2. Removed invalid `overlay.Opacity = 0.0` / `pip.Opacity = 0.0` mixed with `UpdateLayeredWindow` (now clears cleanly via `RenderOverlayFrame()` / `RenderPipFrame()` with `masterAlpha = 0`).
  3. Added `Application.SetHighDpiMode(HighDpiMode.PerMonitorV2)` so coordinates, border edges, cursor arrow, and PiP match 100% on Windows `125%`/`150%`/`200%` display scaling.
  4. Added `-p:EnableCompressionInSingleFile=true` in `.github/workflows/build-helpers.yml` to shrink `WinCuaHelper.exe` download size dramatically.
- **Files modified:** `helpers/windows/WinCuaHelper.cs`, `.github/workflows/build-helpers.yml`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` **21/21 passed**; synced to global plugin.

## 2026-12-25 — Skydive Guide Mode (macOS + Windows + CDP Browser) & Auto-Yield
- **Feature:** Added Skydive-style interactive guidance, screen annotations, and instant human takeover across macOS, Windows, and CDP browsers (zero extra dependencies):
  - Native `OverlayView` (macOS `MacHelper.swift`) & `RunOverlayDaemon` (Windows `WinCuaHelper.cs`) now render pulsing spotlight rings, floating tooltip callout bubbles, highlight boxes, and numbered step badges (`1`, `2`, `3`, ...).
  - Added 6 new MCP tools in `my_pc_agent.py`: `guide_point`, `guide_element`, `browser_guide`, `annotate_screen`, `clear_annotations`, and `guide_walkthrough`.
  - Added `guide_ref()` in `browser_cdp.py` for zero-drift in-DOM spotlight ring + tooltip over any web element (`[b1]`).
  - Added **Auto-Yield** inside `run_steps`: pauses cleanly and hides the overlay if the user physically moves their mouse `> 120px`.
- **Files modified:** `helpers/macos/MacHelper.swift`, `helpers/windows/WinCuaHelper.cs`, `backends/base.py`, `backends/macos.py`, `backends/windows.py`, `browser_cdp.py`, `my_pc_agent.py`, `PROJECT_HISTORY.md`.
- **Verification:** Compiled & ad-hoc signed `my_pc_agent_macos` (0 warnings); `py_compile` passed; `unittest` **21/21 passed**; synced to global plugin.

## 2026-12-25 — Added `skydive_live.py` Companion Mode (Gemini + Offline Ollama)
- **Feature:** Added zero-extra-dependency standalone `skydive_live.py` companion (Opensky/Skydive-style live vision loop) reusing all `my-pc-agent` desktop, overlay, safety, double-`Esc`, Auto-Yield, and CDP browser engines:
  - Supports **Gemini** (`GEMINI_API_KEY`, default `gemini-2.5-flash`) and **100% local offline Ollama** (`--provider ollama --model qwen2.5vl`).
  - Optional spoken replies on macOS via built-in `say` (`SKYDIVE_VOICE=1`).
  - Exposes `guide_point`, `annotate_screen`, `clear_annotations`, `click`, `type_at`, `press_keys`, `scroll`, `open_app`, `focus_window`, `list_windows`, `browser_open`, `browser_goto`, `browser_click`, `browser_guide`, and `done`.
- **Files added:** `skydive_live.py`, `tests/test_skydive_live.py`.
- **Files modified:** `pyproject.toml`, `README.md`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` **24/24 passed**; synced to global plugin.

## 2026-12-25 — Skydive Signature UI Upgrades (macOS + Windows)
- **Feature:** Added all 4 signature Skydive UI/motion upgrades with 1:1 parity across `MacHelper.swift` (macOS) and `WinCuaHelper.cs` (Windows):
  1. **True Spotlight Dim Mask** — softly dims background (~28% alpha) with a bright rounded cutout around the guided target (or circular cutout at cursor tip).
  2. **Critically-Damped Spring Cursor Physics + Fading Glow Trail** — smooth natural glide & settle plus a 7-point fading blue glow trail.
  3. **Animated Status Pill** — 3-dot wave equalizer animation + `2×Esc stop` hint, turning green `✓ Done` when finished.
  4. **Live Progress Bar in Mini PiP Card** — parses `X/Y` automatically from status text and renders a rounded green progress bar along the bottom edge.
- **Files modified:** `helpers/macos/MacHelper.swift`, `helpers/windows/WinCuaHelper.cs`, `PROJECT_HISTORY.md`.
- **Verification:** Compiled & ad-hoc signed `my_pc_agent_macos` (0 warnings); `unittest` **24/24 passed**; synced to global plugin.

## 2026-12-25 — Hands-Free Earbud Auto-Send (`voice_trigger.py`) & Persistent Done Pill
- **Feature:**
  - Added optional `voice_trigger.py` (no new required deps) that listens to earbuds continuously, waits for silence (~1.4s), pastes into Antigravity, and presses `Enter` automatically so AI starts driving `my-pc-agent` immediately. Supports wake phrase (`--wake "hey sky"` or `--no-wake`) plus voice `"close overlay"` / `"stop agent"`.
  - Updated `browser_close(keep_overlay=True)` in `my_pc_agent.py` to keep the top-center status pill open (`✓ Done · Ready for next task`) until the user says **"close"** or **double-taps `Esc`**.
- **Files added:** `voice_trigger.py`.
- **Files modified:** `my_pc_agent.py`, `pyproject.toml`, `tests/test_skydive_live.py`, `PROJECT_HISTORY.md`.
- **Verification:** `py_compile` passed; `unittest` **25/25 passed**; synced to global plugin.

## 2026-12-25 — Fix `voice_trigger.py` Chat Box Focus & macOS Electron Paste
- **Root cause:** Focusing Antigravity window didn't focus the chat input box, and `pyautogui.hotkey('command', 'v')` could miss paste in Electron.
- **Fix:** Updated `_send_to_antigravity()` in `voice_trigger.py` to click the bottom-center chat box (`x + 0.55*w, y + h - 85`) before pasting, and use native `osascript` `System Events` `Cmd+V` + `Return` on macOS.
- **Verification:** `py_compile` passed; `unittest` **25/25 passed**; synced to global plugin.

## 2026-12-25 — Zero-Terminal Voice Trigger MCP Tools & Native Type Fix
- **Fix:** Replaced flaky `osascript` `Cmd+V` paste in `voice_trigger.py` with native `CGEvent`/`SendInput` `backend.type_text(text)` + `Enter`.
- **Feature:** Added `start_voice_trigger(wake="hey sky", no_wake=False)` and `stop_voice_trigger()` MCP tools in `my_pc_agent.py` so users can toggle hands-free earbud listening straight from Antigravity with zero Terminal needed.
- **Verification:** `py_compile` passed; `unittest` **25/25 passed**; synced to global plugin.

## 2026-12-25 — Fix `start_voice_trigger` Finding System Python & Health Check
- **Root cause:** Under `uvx`, `sys.executable` points to an isolated venv without `SpeechRecognition`/`pyaudio`, so `voice_trigger.py` exited immediately (`<defunct>`).
- **Fix:** Added `_find_voice_python()` in `my_pc_agent.py` to locate the Python interpreter with `speech_recognition` + `pyaudio` installed, and check `poll()` after `0.6s` to report real errors instead of silently returning `running: true`.
- **Verification:** `py_compile` passed; `unittest` **25/25 passed**; synced to global plugin.

## 2026-12-25 — Fix `voice_trigger.py` Input Coordinates & Add `~/voice-trigger.log`
- **Root cause (from user screenshot):** `voice_trigger.py` DID hear speech and DID click Antigravity, but `y + h - 85` clicked slightly below the `"Ask anything..."` text line, leaving `"Clicking element..."` visible with nothing typed.
- **Fix:** Adjusted click target to `x + 0.52*w, y + h - 108`, added `0.22s` focus delay, wrapped `type_text`/`press_keys` errors into `~/voice-trigger.log`, and updated overlay label to `Voice sent: ...`.
- **Verification:** `py_compile` passed; synced to global plugin and restarted listener cleanly.

## 2026-12-25 — Voice Trigger Fuzzy Wake Aliases & 30s Follow-Up Window
- **Root cause (from `~/voice-trigger.log`):** Google Speech heard `"Hey Sky"` as `"hairstyle"`/`"a sky"`/`"best car"` and `"Slack"` as `"snake"`, and follow-up phrases lacked the wake phrase.
- **Fix:** Added fuzzy wake aliases (including `"sky"`) and a **30-second follow-up conversation window** in `voice_trigger.py` so users don't need to repeat `"Hey Sky"` between back-to-back commands.
- **Verification:** `py_compile` passed; `unittest` **25/25 passed**; synced & restarted live.
