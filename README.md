# my-pc-agent

Cross-platform Antigravity **Computer Use** plugin (macOS, Windows, Linux) with native OS accessibility trees, per-window capture, token-efficient UI diffs, safety guardrails, global **Esc** kill-switch, click-through overlay, and batched actions.

**Warning:** the agent can control your desktop. Keep approval prompts on, remember screenshots go to the AI model, and press **Esc** (or push the mouse into a screen corner) to stop immediately.

## Features
- **Backward-compatible pixel tools:** `screenshot`, `zoom`, `open_app`, `click`, `type_at`, `press_keys`, `press_at`, `scroll`, `wait`
- **Native windows:** `list_windows`, `focus_window`, `capture_window` (captures occluded windows on macOS & Windows)
- **Accessibility + Diffing:** `get_ui_tree` (returns compact `[e1]` refs + diffs), `click_element`, `set_element_value`
- **Batched runner:** `run_steps` (multi-step sequences with safety & kill-switch checks between every step)
- **Safety & Kill-Switch:** blocks password managers, sensitive window titles, and dangerous hotkeys; global **Esc** cancel watcher + `cancel_actions` / `reset_cancel` / `safety_status`
- **Visual indicator:** `set_overlay` (click-through border on macOS/Windows)

## Platform Setup

### macOS (13+)
- Permissions: **Accessibility** and **Screen Recording** for your agent/terminal app.
- Build native Swift helper (optional but recommended for AX tree, overlay, and Esc watcher):
  ```bash
  bash helpers/macos/build.sh
  ```

### Windows (10 / 11 x64)
- Works immediately with `pyautogui` + Win32 `ctypes` window listing & Esc watcher.
- Build native .NET 8 UI Automation helper (optional for AX tree, `PrintWindow` occluded capture, overlay):
  ```powershell
  .\helpers\windows\build.ps1
  ```

### Linux (X11 / Wayland)
- See [helpers/linux/README.md](helpers/linux/README.md) for optional packages (`wmctrl`, `xdotool`, `imagemagick`, `grim`, `gir1.2-atspi-2.0`).

## Install in Antigravity
```bash
agy plugin install https://github.com/YOUR_USERNAME/my-pc-agent
```
Or point `mcp_config.json` to your local folder for testing.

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

Actions are logged in `~/my-pc-agent.log`. Use `sensitive=True` on `type_at` / `set_element_value` to avoid logging character counts/details.
