"""Skydive Live: optional real-time vision/text/voice companion for my-pc-agent.

Runs standalone alongside the MCP server — zero extra required dependencies.
Supports:
  - Gemini multimodal/live backend (set GEMINI_API_KEY env var)
  - Local offline Ollama vision backend (http://127.0.0.1:11434)

Reuses ALL my-pc-agent engines:
  - Native macOS/Windows/Linux backend (4-edge white glow, smooth AI arrow, mini PiP,
    spotlight ring, tooltips, numbered annotations, double-Esc kill-switch)
  - SafetyPolicy (blocks password managers, sensitive titles, dangerous hotkeys)
  - CDP Browser Engine (single-tab DOM refs, browser_guide)

Usage:
  GEMINI_API_KEY=YOUR_KEY python3 skydive_live.py
  GEMINI_API_KEY=YOUR_KEY python3 skydive_live.py --task "Show me the Brave New Tab button"
  python3 skydive_live.py --provider ollama --model qwen2.5vl --task "List open windows"
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from backends import get_backend
from browser_cdp import BrowserCdpEngine
from safety import (
    ActionCancelled,
    CANCEL_FILE,
    CancellationController,
    SafetyPolicy,
    SafetyViolation,
)

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
OLLAMA_API_URL = "http://127.0.0.1:11434/api/chat"

SYSTEM_PROMPT = """You are Skydive Live, an interactive desktop & web assistant running via my-pc-agent.
You receive a screenshot of the user's screen and their goal.
Respond with EXACTLY ONE JSON object (no markdown fences) choosing the next action:
{"action": "...", "args": {...}, "say": "short message to user"}

Available actions:
- guide_point: {"x": int, "y": int, "label": str}  (point/highlight WITHOUT clicking)
- annotate_screen: {"items": [{"x": int, "y": int, "w": int, "h": int, "label": str, "badge": str}]}
- clear_annotations: {}
- click: {"x": int, "y": int, "double": bool}
- type_at: {"x": int, "y": int, "text": str}
- press_keys: {"keys": [str]}
- scroll: {"x": int, "y": int, "notches": int}
- open_app: {"name": str}
- focus_window: {"window_id": str}
- list_windows: {}
- browser_open: {"url": str}
- browser_goto: {"url": str}
- browser_click: {"ref": str}
- browser_guide: {"ref": str, "label": str}
- done: {"summary": str}  (call when goal is complete)

Coordinates use the 1280px-wide screenshot space. Keep "say" short and helpful.
Prefer guide_point when the user says "show me" or "where is". Always call done when finished.
"""


def parse_action_json(raw: str) -> dict:
    """Extract a single JSON action object from a model response."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and "action" in obj:
            return obj
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.S)
    if match:
        obj = json.loads(match.group(0))
        if isinstance(obj, dict) and "action" in obj:
            return obj
    return {"action": "done", "args": {"summary": text[:200]}, "say": text[:200]}


def _speak(text: str) -> None:
    """Optional zero-dep spoken feedback on macOS using built-in `say`."""
    if not text:
        return
    print(f"[Skydive] {text}", flush=True)
    if sys.platform == "darwin" and os.environ.get("SKYDIVE_VOICE", "0") == "1":
        try:
            import subprocess

            subprocess.Popen(["say", text], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


class SkydiveLiveRunner:
    """Runs the live vision/text -> action -> verify loop using my-pc-agent backends."""

    def __init__(
        self,
        provider: str = "auto",
        model: Optional[str] = None,
        max_steps: int = 12,
    ):
        self.backend = get_backend()
        self.browser = BrowserCdpEngine()
        self.policy = SafetyPolicy.load()
        self.canceller = CancellationController(CANCEL_FILE)
        self.max_steps = max(1, min(int(max_steps), 40))

        if provider == "auto":
            self.provider = "gemini" if os.environ.get("GEMINI_API_KEY") else "ollama"
        else:
            self.provider = provider.lower()

        if model:
            self.model = model
        elif self.provider == "gemini":
            self.model = os.environ.get("SKYDIVE_GEMINI_MODEL", "gemini-2.5-flash")
        else:
            self.model = os.environ.get("SKYDIVE_OLLAMA_MODEL", "qwen2.5vl")

    def _call_gemini(self, prompt: str, png_bytes: bytes) -> str:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set. Export it or pass --provider ollama.")
        url = GEMINI_API_URL.format(model=self.model, key=api_key)
        payload = {
            "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {
                            "inline_data": {
                                "mime_type": "image/png",
                                "data": base64.b64encode(png_bytes).decode("ascii"),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Empty Gemini response: {data}")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(str(p.get("text", "")) for p in parts)

    def _call_ollama(self, prompt: str, png_bytes: bytes) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": prompt,
                    "images": [base64.b64encode(png_bytes).decode("ascii")],
                },
            ],
        }
        req = urllib.request.Request(
            OLLAMA_API_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
        return str((data.get("message") or {}).get("content", ""))

    def _ask_model(self, prompt: str, png_bytes: bytes) -> dict:
        if self.provider == "gemini":
            raw = self._call_gemini(prompt, png_bytes)
        elif self.provider == "ollama":
            raw = self._call_ollama(prompt, png_bytes)
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")
        return parse_action_json(raw)

    def execute_action(self, action: str, args: Dict[str, Any]) -> str:
        self.canceller.check()
        act = action.strip().lower()
        if act == "guide_point":
            rx, ry = self.backend.real_point(int(args["x"]), int(args["y"]))
            label = str(args.get("label", "Look here"))
            self.backend.guide_point(rx, ry, label=label)
            time.sleep(1.8)
            return f"guided ({args['x']},{args['y']}): {label}"
        if act == "annotate_screen":
            items = list(args.get("items") or [])
            self.backend.set_annotations(items, label=str(args.get("label", "Guide")))
            return f"annotated {len(items)} items"
        if act == "clear_annotations":
            self.backend.clear_annotations()
            return "cleared annotations"
        if act == "click":
            self.backend.click(int(args["x"]), int(args["y"]), double=bool(args.get("double", False)))
            return f"clicked ({args['x']},{args['y']})"
        if act == "type_at":
            self.backend.type_at(int(args["x"]), int(args["y"]), str(args["text"]))
            return f"typed {len(str(args['text']))} chars"
        if act == "press_keys":
            keys = list(args["keys"])
            self.policy.check_hotkey(keys)
            self.backend.press_keys(keys)
            return f"pressed {'+'.join(keys)}"
        if act == "scroll":
            self.backend.scroll(int(args["x"]), int(args["y"]), int(args["notches"]))
            return f"scrolled {args['notches']}"
        if act == "open_app":
            name = str(args["name"])
            self.policy.check_app(app_name=name)
            self.backend.open_app(name)
            return f"opened {name}"
        if act == "focus_window":
            wid = str(args["window_id"])
            win = self.backend.find_window(wid)
            if win:
                self.policy.check_app(win.app_name, win.title, win.bundle_id)
            self.backend.focus_window(wid)
            return f"focused window {wid}"
        if act == "list_windows":
            wins = self.backend.list_windows()
            return "windows: " + ", ".join(f"{w.window_id}:{w.app_name}" for w in wins[:10])
        if act == "browser_open":
            res = self.browser.goto(str(args["url"]))
            return f"browser opened {res.get('url')}"
        if act == "browser_goto":
            res = self.browser.goto(str(args["url"]))
            return f"browser navigated to {res.get('url')}"
        if act == "browser_click":
            res = self.browser.click_ref(str(args["ref"]))
            return f"browser clicked {args['ref']} -> {res.get('url')}"
        if act == "browser_guide":
            self.browser.guide_ref(str(args["ref"]), label=str(args.get("label", "Look here")))
            return f"browser guided {args['ref']}"
        if act == "done":
            return f"done: {args.get('summary', '')}"
        return f"unknown action: {act}"

    def run_task(self, task: str) -> List[str]:
        self.canceller.reset()
        history: List[str] = []
        last_mouse = self.backend.mouse_position()
        self.backend.set_overlay(label=f"Skydive Live · {task[:28]}", visible=True)

        try:
            for step in range(1, self.max_steps + 1):
                self.canceller.check()
                # Auto-yield if user physically moves mouse significantly
                if step > 1 and last_mouse is not None:
                    cur = self.backend.mouse_position()
                    if cur is not None:
                        dist = ((cur[0] - last_mouse[0]) ** 2 + (cur[1] - last_mouse[1]) ** 2) ** 0.5
                        if dist > 120:
                            _speak("Paused because you moved the mouse.")
                            history.append("auto_yield")
                            break

                shot = self.backend.capture_screen_png()
                prompt = (
                    f"User task: {task}\n"
                    f"Step: {step}/{self.max_steps}\n"
                    f"Previous steps: {history[-5:] if history else 'none'}"
                )
                self.backend.update_overlay_label(f"Skydive {step}/{self.max_steps} · Thinking...")
                decision = self._ask_model(prompt, shot)
                action = str(decision.get("action", "done"))
                args = decision.get("args") or {}
                say = str(decision.get("say", ""))
                if say:
                    _speak(say)

                result = self.execute_action(action, args)
                history.append(result)
                last_mouse = self.backend.mouse_position()
                print(f"  [{step}/{self.max_steps}] {action} -> {result}", flush=True)

                if action.strip().lower() == "done":
                    break
                time.sleep(0.3)
        except (ActionCancelled, SafetyViolation) as exc:
            _speak(f"Stopped: {exc}")
            history.append(f"stopped: {exc}")
        finally:
            self.backend.set_overlay(visible=False)
        return history

    def close(self) -> None:
        self.browser.close()
        self.backend.set_overlay(visible=False)
        self.backend.stop_esc_watcher()


def main() -> None:
    parser = argparse.ArgumentParser(description="Skydive Live companion for my-pc-agent")
    parser.add_argument("--provider", choices=["auto", "gemini", "ollama"], default="auto")
    parser.add_argument("--model", default=None, help="Model name (e.g. gemini-2.5-flash, qwen2.5vl)")
    parser.add_argument("--task", default=None, help="Run a single task and exit")
    parser.add_argument("--max-steps", type=int, default=12)
    args = parser.parse_args()

    runner = SkydiveLiveRunner(provider=args.provider, model=args.model, max_steps=args.max_steps)
    try:
        runner.backend.start_esc_watcher(str(CANCEL_FILE))
        print(f"Skydive Live ready (provider={runner.provider}, model={runner.model}, double-Esc to stop)")
        if args.task:
            runner.run_task(args.task)
            return
        while True:
            try:
                task = input("\nTask (or 'exit'): ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not task or task.lower() in {"exit", "quit", "q"}:
                break
            runner.run_task(task)
    finally:
        runner.close()


if __name__ == "__main__":
    main()
