"""Windows native backend supporting Win32 APIs, PrintWindow, UI Automation helper, and Esc hook."""
import ctypes
import ctypes.wintypes
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import List, Optional, Tuple

from ax_diff import UiElement

from .base import DesktopBackend, WindowInfo

HELPER_DIR = Path(__file__).resolve().parent.parent / "helpers" / "windows"
HELPER_BIN = HELPER_DIR / "WinCuaHelper.exe"
_SEARCH_BINS = [
    HELPER_BIN,
    Path.home() / ".gemini" / "config" / "plugins" / "my-pc-agent" / "helpers" / "windows" / "WinCuaHelper.exe",
    Path.home() / ".local" / "share" / "my-pc-agent" / "helpers" / "windows" / "WinCuaHelper.exe",
]


def _find_helper_bin() -> Optional[Path]:
    for candidate in _SEARCH_BINS:
        if candidate.exists():
            return candidate
    return None

_VK_ESCAPE = 0x1B


class WindowsBackend(DesktopBackend):
    name = "windows"

    def __init__(self):
        super().__init__()
        self._esc_thread: Optional[threading.Thread] = None
        self._esc_stop = threading.Event()
        self._last_hwnd: Optional[int] = None

    def _run_helper(self, args: List[str], timeout: int = 12):
        helper = _find_helper_bin()
        if not helper:
            return None
        try:
            res = subprocess.run(
                [str(helper), *args],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if not res.stdout.strip():
            return None
        try:
            return json.loads(res.stdout.strip())
        except json.JSONDecodeError:
            return None

    def list_windows(self) -> List[WindowInfo]:
        data = self._run_helper(["list-windows"])
        if isinstance(data, list):
            return [
                WindowInfo(
                    window_id=str(item.get("window_id", "")),
                    app_name=str(item.get("app_name", "")),
                    title=str(item.get("title", "")),
                    pid=int(item.get("pid", 0)),
                    bounds=tuple(int(v) for v in (item.get("bounds") or [0, 0, 0, 0])[:4]),
                    is_active=bool(item.get("is_active", False)),
                )
                for item in data
            ]
        return self._list_windows_ctypes()

    def _list_windows_ctypes(self) -> List[WindowInfo]:
        if os.name != "nt":
            return []
        user32 = ctypes.windll.user32
        active = user32.GetForegroundWindow()
        results: List[WindowInfo] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
        def enum_cb(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            rect = ctypes.wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w < 20 or h < 20:
                return True
            pid = ctypes.wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            results.append(
                WindowInfo(
                    window_id=str(int(hwnd)),
                    app_name="",
                    title=title,
                    pid=int(pid.value),
                    bounds=(int(rect.left), int(rect.top), int(w), int(h)),
                    is_active=hwnd == active,
                )
            )
            return True

        user32.EnumWindows(enum_cb, 0)
        return results

    def focus_window(self, window_id: str) -> bool:
        res = self._run_helper(["focus-window", str(window_id)])
        if isinstance(res, dict) and "ok" in res:
            return bool(res["ok"])
        if os.name != "nt" or not str(window_id).isdigit():
            return False
        user32 = ctypes.windll.user32
        hwnd = int(window_id)
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(hwnd))

    def capture_window_png(self, window_id: str) -> Tuple[bytes, str]:
        if _find_helper_bin() and str(window_id).isdigit():
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                res = self._run_helper(["capture-window", str(window_id), str(tmp_path)], timeout=12)
                if isinstance(res, dict) and res.get("ok") and tmp_path.exists() and tmp_path.stat().st_size > 0:
                    return tmp_path.read_bytes(), "native_window"
            finally:
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        return super().capture_window_png(window_id)

    def get_ui_tree(
        self, window_id: Optional[str] = None, max_depth: int = 5, max_nodes: int = 120
    ) -> Tuple[str, List[UiElement]]:
        win = self.find_window(window_id) if window_id else self.get_active_window()
        if not win:
            return ("unknown", [])
        if str(win.window_id).isdigit():
            self._last_hwnd = int(win.window_id)
        data = self._run_helper(
            ["ax-tree", str(win.window_id), str(max_depth), str(max_nodes)], timeout=15
        )
        if not isinstance(data, list):
            return (f"win:{win.window_id}", [])
        elements = [
            UiElement(
                ref="",
                role=str(item.get("role", "Element")),
                title=str(item.get("title", "")),
                value=str(item.get("value", "")),
                bounds=tuple(int(v) for v in (item.get("bounds") or [0, 0, 0, 0])[:4]),
                enabled=bool(item.get("enabled", True)),
                focused=bool(item.get("focused", False)),
                depth=int(item.get("depth", 0)),
                actions=list(item.get("actions") or []),
            )
            for item in data
        ]
        return (f"win:{win.window_id}", elements)

    def click_element(self, element: UiElement, double: bool = False) -> str:
        x, y = element.center
        if not double and _find_helper_bin():
            res = self._run_helper(["ax-press", str(x), str(y)])
            if isinstance(res, dict) and res.get("ok"):
                return "uia_invoke"
        return super().click_element(element, double=double)

    def set_element_value(self, element: UiElement, text: str) -> str:
        x, y = element.center
        if _find_helper_bin():
            res = self._run_helper(["ax-set-value", str(x), str(y), text])
            if isinstance(res, dict) and res.get("ok"):
                return "uia_set_value"
        return super().set_element_value(element, text)

    def set_overlay(self, window_id: Optional[str] = None, label: str = "", visible: bool = True) -> bool:
        helper = _find_helper_bin()
        if not helper or not visible:
            return False
        win = self.find_window(window_id) if window_id else self.get_active_window()
        if not win:
            return False
        x, y, w, h = win.bounds
        try:
            subprocess.Popen(
                [str(helper), "overlay", str(x), str(y), str(w), str(h), label or "my-pc-agent", "3"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False

    def start_esc_watcher(self, cancel_file: str) -> bool:
        if os.name != "nt":
            return False
        if self._esc_thread and self._esc_thread.is_alive():
            return True
        self._esc_stop.clear()

        def _watch():
            user32 = ctypes.windll.user32
            while not self._esc_stop.is_set():
                if user32.GetAsyncKeyState(_VK_ESCAPE) & 0x8000:
                    try:
                        Path(cancel_file).write_text(f"{time.time()}:Esc key pressed\n", encoding="utf-8")
                    except OSError:
                        pass
                time.sleep(0.05)

        self._esc_thread = threading.Thread(target=_watch, daemon=True)
        self._esc_thread.start()
        return True

    def stop_esc_watcher(self) -> None:
        self._esc_stop.set()

    def capabilities(self) -> dict:
        helper_bin = _find_helper_bin()
        helper_ready = helper_bin is not None
        return {
            "backend": self.name,
            "platform": "win32",
            "helper_built": helper_ready,
            "helper_path": str(helper_bin) if helper_bin else None,
            "dotnet_available": bool(shutil.which("dotnet")),
            "native_window_list": helper_ready or os.name == "nt",
            "native_window_capture": helper_ready,
            "native_ax_tree": helper_ready,
            "native_overlay": helper_ready,
            "native_esc_watcher": os.name == "nt",
        }
