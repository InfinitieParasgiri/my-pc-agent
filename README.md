# my-pc-agent (v0.3.0)

Cross-platform dual-mode Antigravity **Computer Use** plugin for **macOS, Windows, and Linux** — combining a **zero-dependency CDP Browser Engine** (for websites) and **native OS helpers** (for desktop apps).

**Warning:** the agent can control your desktop and browser. Keep approval prompts on when unsure, remember screenshots go to the AI model, and **double-tap `Esc`** (or push the mouse into a screen corner) to stop immediately.

## Features
- **CDP Browser Engine (15 `browser_*` tools, zero extra packages):**
  - Single-tab visible control with full `1440×900` desktop layout, white 4-edge glow & live mini PiP card
  - DOM refs (`[b1]`, `[b2]`, ...): `browser_open`, `browser_tabs`, `browser_goto`, `browser_snapshot`, `browser_click`, `browser_fill` *(React/Vue-safe)*, `browser_select`, `browser_hover`, `browser_wait_for`, `browser_scroll`, `browser_eval`
  - Built-in QA & API inspection: `browser_console`, `browser_network(errors_only=False, url_contains="/api/")`, `browser_screenshot`, `browser_close`
- **Native Desktop Engine (macOS & Windows 1:1 parity + Linux):**
  - Fast persistent JSON-RPC daemon (~2ms warm calls) + native `CGEvent` / `SendInput` input
  - Windows & Accessibility: `list_windows`, `focus_window`, `capture_window` *(occluded)*, `get_ui_tree` *(diffed `[e1]` refs)*, `click_element`, `set_element_value`, `run_steps`
  - Visual indicator: smooth **4-edge white gradient glow** + frosted status pill + **60 FPS custom AI arrow** + **floating mini PiP preview card**
  - Safety & Kill-Switch: blocks password managers, sensitive titles & dangerous hotkeys; **double-tap `Esc`** instantly stops actions and hides the overlay (never conflicts with single `Esc` in VS Code!)
- **Backward-compatible pixel tools:** `screenshot`, `zoom`, `open_app`, `click`, `type_at`, `press_keys`, `press_at`, `scroll`, `wait`

## Zero-Manual-Build Setup
Native helpers (`WinCuaHelper.exe` for Windows x64, universal `my_pc_agent_macos` for macOS) are built automatically by **GitHub Actions** and published to `helpers-latest`.
- `my-pc-agent` checks for updates **once every 24h** (0ms on normal restarts) and downloads **only** when a newer build exists — **no `.NET 8 SDK`, no `build.ps1`, no `swiftc` needed**.

### Install in Antigravity
```bash
agy plugin install https://github.com/InfinitieParasgiri/my-pc-agent
```
- **macOS (one-time):** Enable **Accessibility / Device Control** and **Screen Recording** for Antigravity in **System Settings → Privacy & Security**.
- **Linux (optional packages):** See [helpers/linux/README.md](helpers/linux/README.md).

## Custom Safety Policy (Optional)
Create `~/.my-pc-agent-policy.json`:
```json
{
  "blocked_apps": ["1password", "bitwarden", "keychain access"],
  "blocked_title_keywords": ["password", "banking", "wallet"],
  "max_steps_per_batch": 30,
  "allow_override": false
}
```

Actions are logged in `~/my-pc-agent.log`. Use `sensitive=True` on `type_at`, `set_element_value`, or `browser_fill` to avoid logging details.

## Skydive Live Mode (Optional Standalone Companion)
Run real-time multimodal screen-watching control (with **Gemini** or **100% local offline Ollama** — zero extra required dependencies):

```bash
# Gemini (cloud, fast)
GEMINI_API_KEY=YOUR_KEY python3 skydive_live.py --task "Show me where the New Tab button is"

# Interactive mode (double-tap Esc anytime to stop; add SKYDIVE_VOICE=1 on macOS for spoken replies)
GEMINI_API_KEY=YOUR_KEY python3 skydive_live.py

# 100% free & offline with local Ollama
python3 skydive_live.py --provider ollama --model qwen2.5vl --task "List open windows"
```
