"""Hands-free earbud voice trigger for Antigravity + my-pc-agent.

Listens continuously to your mic/earbuds, waits for natural silence,
then pastes your command straight into Antigravity's chat box and presses Enter
so the AI starts driving my-pc-agent immediately.

Optional voice dependencies (NOT required by the MCP server):
  pip install SpeechRecognition pyaudio

Usage:
  # Continuous mode with wake phrase (recommended so normal talking is ignored)
  python3 voice_trigger.py --wake "hey sky"

  # Direct mode (every spoken phrase auto-sends to Antigravity)
  python3 voice_trigger.py --no-wake

  # Voice shortcuts:
  #   "close overlay" / "close"  -> hides my-pc-agent's white glow & pill immediately
  #   "stop agent"               -> triggers my-pc-agent kill-switch
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

from backends import get_backend
from safety import CANCEL_FILE

OVERLAY_STATE_FILE = Path(tempfile.gettempdir()) / "my_pc_agent_overlay.json"


def _copy_to_clipboard(text: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
    elif sys.platform == "win32":
        subprocess.run(["clip"], input=text.encode("utf-16le"), check=True)
    else:
        for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"], ["wl-copy"]):
            try:
                subprocess.run(cmd, input=text.encode("utf-8"), check=True)
                return
            except FileNotFoundError:
                continue


VOICE_LOG = Path.home() / "voice-trigger.log"


def _vlog(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(VOICE_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _focus_antigravity(backend):
    for win in backend.list_windows():
        if "antigravity" in (win.app_name or "").lower() or "antigravity" in (win.bundle_id or "").lower():
            backend.focus_window(win.window_id)
            time.sleep(0.25)
            return win
    return None


def _send_to_antigravity(text: str, backend) -> None:
    win = _focus_antigravity(backend)
    if win:
        # Click dead-center inside Antigravity's "Ask anything..." input line.
        x, y, w, h = win.bounds
        chat_x = int(x + w * 0.52)
        chat_y = int(y + h - 108)
        try:
            backend.click_screen_point(chat_x, chat_y, double=False)
            time.sleep(0.22)
        except Exception as exc:
            _vlog(f"Click warning: {exc}")
    try:
        backend.type_text(text)
    except Exception as exc:
        _vlog(f"type_text error: {exc}")
    time.sleep(0.18)
    try:
        backend.press_keys(["enter"])
    except Exception as exc:
        _vlog(f"enter error: {exc}")
    try:
        backend.update_overlay_label(f"Voice sent: {text[:26]}")
    except Exception:
        pass


def _hide_overlay() -> None:
    try:
        state = {"visible": False, "label": "Closed"}
        if OVERLAY_STATE_FILE.exists():
            old = json.loads(OVERLAY_STATE_FILE.read_text(encoding="utf-8"))
            old.update(state)
            state = old
        OVERLAY_STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


_DEFAULT_WAKE_ALIASES = (
    "hey sky",
    "hey skydive",
    "hey skai",
    "hay sky",
    "a sky",
    "hi sky",
    "ok sky",
    "hairstyle",
    "hey style",
    "hey guy",
    "sky",
)

FOLLOWUP_WINDOW_SECONDS = 30.0


def strip_wake_phrase(text: str, wake: str) -> Optional[str]:
    """Return command after wake phrase (with fuzzy aliases for 'hey sky'), or None."""
    raw = (text or "").strip()
    if not wake:
        return raw or None
    low = raw.lower()
    w = wake.strip().lower()
    candidates = [w]
    if w == "hey sky":
        candidates.extend(a for a in _DEFAULT_WAKE_ALIASES if a != w)
    for phrase in candidates:
        if phrase in low:
            idx = low.index(phrase) + len(phrase)
            cmd = raw[idx:].lstrip(" ,.:;!?")
            return cmd or None
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Hands-free earbud voice trigger for Antigravity + my-pc-agent")
    parser.add_argument("--wake", default="hey sky", help="Wake phrase (default: 'hey sky')")
    parser.add_argument("--no-wake", action="store_true", help="Send every spoken phrase without a wake phrase")
    parser.add_argument("--pause", type=float, default=1.4, help="Seconds of silence before sending (default: 1.4)")
    args = parser.parse_args()

    try:
        import speech_recognition as sr  # type: ignore
    except ImportError:
        print(
            "Optional voice packages not installed yet.\n"
            "Install once with:\n"
            "  pip install SpeechRecognition pyaudio\n"
            "(On macOS if pyaudio fails: brew install portaudio && pip install pyaudio)"
        )
        sys.exit(1)

    backend = get_backend()
    wake = "" if args.no_wake else args.wake
    recognizer = sr.Recognizer()
    recognizer.pause_threshold = max(0.6, float(args.pause))
    recognizer.dynamic_energy_threshold = True

    with sr.Microphone() as source:
        _vlog("Calibrating earbud mic (1s)...")
        recognizer.adjust_for_ambient_noise(source, duration=1.0)
        mode_msg = "any phrase" if not wake else f"wake phrase '{wake}' (+{int(FOLLOWUP_WINDOW_SECONDS)}s follow-up window)"
        _vlog(f"Listening on earbuds ({mode_msg}). Press Ctrl+C to quit.")
        last_sent_at = 0.0
        while True:
            try:
                audio = recognizer.listen(source, timeout=None, phrase_time_limit=20)
                text = recognizer.recognize_google(audio)
                _vlog(f"[Heard] {text}")
            except sr.UnknownValueError:
                continue
            except sr.RequestError as exc:
                _vlog(f"[Speech error] {exc}")
                time.sleep(1.0)
                continue
            except KeyboardInterrupt:
                _vlog("Stopped voice trigger.")
                break

            cmd = strip_wake_phrase(text, wake)
            if not cmd:
                # Follow-up window: no need to repeat "Hey Sky" for 30s after last command!
                if wake and (time.time() - last_sent_at) <= FOLLOWUP_WINDOW_SECONDS:
                    cmd = text.strip()
                else:
                    continue

            low = cmd.lower().strip(" .!")
            if low in {"close overlay", "close", "hide overlay"}:
                _hide_overlay()
                last_sent_at = 0.0
                _vlog("[Action] Closed overlay.")
                continue
            if low in {"stop agent", "stop", "cancel"}:
                CANCEL_FILE.write_text(f"{time.time()}:Voice stop\n", encoding="utf-8")
                _hide_overlay()
                last_sent_at = 0.0
                _vlog("[Action] Triggered kill-switch.")
                continue

            last_sent_at = time.time()
            _vlog(f"[Sending to Antigravity] {cmd}")
            _send_to_antigravity(cmd, backend)


if __name__ == "__main__":
    main()
