"""Shared safety gates, kill-switch cancellation, and audit logging."""
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Iterable, Optional

POLICY_PATH = Path.home() / ".my-pc-agent-policy.json"
CANCEL_FILE = Path.home() / ".my-pc-agent.cancel"
LOG_FILE = Path.home() / "my-pc-agent.log"

DEFAULT_BLOCKED_APPS = [
    # Password managers & secret vaults
    "1password",
    "bitwarden",
    "keepass",
    "keepassxc",
    "lastpass",
    "dashlane",
    "enpass",
    "nordpass",
    "proton pass",
    "keychain access",
    "seahorse",
    "gnome-keyring",
    # Elevated / admin / credential dialogs
    "securityagent",
    "uac",
    "consent.exe",
    "polkit",
    "gksu",
    "pkexec",
]

DEFAULT_BLOCKED_TITLE_KEYWORDS = [
    "password",
    "passcode",
    "one-time code",
    "2fa",
    "two-factor",
    "bank",
    "banking",
    "credit card",
    "wire transfer",
    "checkout",
    "payment method",
    "wallet",
    "seed phrase",
    "recovery key",
]

# Dangerous shortcut combinations (lowercase, normalized order-independently).
DEFAULT_BLOCKED_HOTKEYS = [
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"ctrl", "alt", "del"}),
    frozenset({"command", "option", "shift", "q"}),  # macOS force log out
    frozenset({"command", "ctrl", "q"}),             # macOS lock screen
    frozenset({"win", "l"}),                         # Windows lock screen
    frozenset({"super", "l"}),                       # Linux lock screen
    frozenset({"alt", "ctrl", "l"}),                 # Linux lock screen
    frozenset({"command", "shift", "delete"}),       # Empty Trash
]

_KEY_ALIASES = {
    "cmd": "command",
    "meta": "command",
    "opt": "option",
    "control": "ctrl",
    "windows": "win",
    "del": "delete",
}


class SafetyViolation(PermissionError):
    """Raised when an action is blocked by the safety policy."""


class ActionCancelled(RuntimeError):
    """Raised when the user triggers the kill-switch (Esc or cancel tool)."""


def configure_logging() -> logging.Logger:
    logger = logging.getLogger("my_pc_agent")
    if not logger.handlers:
        handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def normalize_key(key: str) -> str:
    lower = key.strip().lower()
    return _KEY_ALIASES.get(lower, lower)


class SafetyPolicy:
    """Evaluates whether an app, window title, or hotkey is permitted."""

    def __init__(
        self,
        blocked_apps: Optional[Iterable[str]] = None,
        blocked_title_keywords: Optional[Iterable[str]] = None,
        blocked_hotkeys: Optional[Iterable[Iterable[str]]] = None,
        allow_override: bool = False,
        max_steps_per_batch: int = 30,
    ):
        self.blocked_apps = [a.lower() for a in (blocked_apps if blocked_apps is not None else DEFAULT_BLOCKED_APPS)]
        self.blocked_title_keywords = [
            k.lower() for k in (blocked_title_keywords if blocked_title_keywords is not None else DEFAULT_BLOCKED_TITLE_KEYWORDS)
        ]
        if blocked_hotkeys is not None:
            self.blocked_hotkeys = [frozenset(normalize_key(k) for k in combo) for combo in blocked_hotkeys]
        else:
            self.blocked_hotkeys = list(DEFAULT_BLOCKED_HOTKEYS)
        self.allow_override = allow_override
        self.max_steps_per_batch = max_steps_per_batch

    @classmethod
    def load(cls, path: Path = POLICY_PATH) -> "SafetyPolicy":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        return cls(
            blocked_apps=data.get("blocked_apps"),
            blocked_title_keywords=data.get("blocked_title_keywords"),
            blocked_hotkeys=data.get("blocked_hotkeys"),
            allow_override=bool(data.get("allow_override", False)),
            max_steps_per_batch=int(data.get("max_steps_per_batch", 30)),
        )

    def check_app(self, app_name: str = "", window_title: str = "", bundle_id: str = "") -> None:
        if self.allow_override:
            return
        haystack = " ".join(part for part in (app_name, bundle_id) if part).lower()
        for blocked in self.blocked_apps:
            if blocked and blocked in haystack:
                raise SafetyViolation(f"Blocked sensitive app matching '{blocked}': {app_name or bundle_id}")
        title_lower = (window_title or "").lower()
        for keyword in self.blocked_title_keywords:
            if keyword and re.search(rf"\b{re.escape(keyword)}\b", title_lower):
                raise SafetyViolation(f"Blocked sensitive window title containing '{keyword}': {window_title}")

    def check_hotkey(self, keys: Iterable[str]) -> None:
        if self.allow_override:
            return
        normalized = frozenset(normalize_key(k) for k in keys)
        for combo in self.blocked_hotkeys:
            if combo and combo.issubset(normalized):
                combo_str = "+".join(sorted(combo))
                raise SafetyViolation(f"Blocked dangerous hotkey: {combo_str}")

    def to_dict(self) -> dict:
        return {
            "policy_file": str(POLICY_PATH),
            "policy_file_exists": POLICY_PATH.exists(),
            "allow_override": self.allow_override,
            "blocked_apps_count": len(self.blocked_apps),
            "blocked_title_keywords_count": len(self.blocked_title_keywords),
            "blocked_hotkeys_count": len(self.blocked_hotkeys),
            "max_steps_per_batch": self.max_steps_per_batch,
        }


class CancellationController:
    """Thread-safe and cross-process kill-switch using an Event + flag file."""

    def __init__(self, cancel_file: Path = CANCEL_FILE):
        self._event = threading.Event()
        self.cancel_file = cancel_file
        self.last_reason = ""
        self.last_cancelled_at = 0.0

    def trigger(self, reason: str = "User cancelled") -> None:
        self.last_reason = reason
        self.last_cancelled_at = time.time()
        self._event.set()
        try:
            self.cancel_file.write_text(f"{self.last_cancelled_at}:{reason}\n", encoding="utf-8")
        except OSError:
            pass

    def reset(self) -> None:
        self._event.clear()
        self.last_reason = ""
        try:
            if self.cancel_file.exists():
                self.cancel_file.unlink()
        except OSError:
            pass

    def is_cancelled(self) -> bool:
        if self._event.is_set():
            return True
        if self.cancel_file.exists():
            try:
                content = self.cancel_file.read_text(encoding="utf-8").strip()
                self.last_reason = content.split(":", 1)[1] if ":" in content else "Kill-switch triggered"
            except OSError:
                self.last_reason = "Kill-switch triggered"
            self._event.set()
            return True
        return False

    def check(self) -> None:
        if self.is_cancelled():
            raise ActionCancelled(self.last_reason or "Action cancelled by kill-switch")


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}
