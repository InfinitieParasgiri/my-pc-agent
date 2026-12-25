"""macOS native backend powered by Swift helper (AXUIElement, CGWindow, overlay, Esc tap)."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import List, Optional, Tuple

from ax_diff import UiElement

from .base import DesktopBackend, WindowInfo

HELPER_DIR = Path(__file__).resolve().parent.parent / "helpers" / "macos"
HELPER_SRC = HELPER_DIR / "MacHelper.swift"
HELPER_BIN = HELPER_DIR / "my_pc_agent_macos"
_SEARCH_DIRS = [
    Path.home() / ".local" / "share" / "my-pc-agent" / "helpers" / "macos",
    HELPER_DIR,
    Path.home() / ".gemini" / "config" / "plugins" / "my-pc-agent" / "helpers" / "macos",
]


def _find_helper_bin() -> Optional[Path]:
    for directory in _SEARCH_DIRS:
        candidate = directory / "my_pc_agent_macos"
        if candidate.exists() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _find_helper_src() -> Optional[Path]:
    for directory in _SEARCH_DIRS:
        candidate = directory / "MacHelper.swift"
        if candidate.exists():
            return candidate
    return None


def _hide_dock_icon() -> None:
    """Prevent macOS from showing the Python rocket icon in the Dock."""
    try:
        import ctypes
        import ctypes.util

        objc_path = ctypes.util.find_library("objc")
        appkit_path = ctypes.util.find_library("AppKit")
        if not objc_path or not appkit_path:
            return
        ctypes.cdll.LoadLibrary(appkit_path)
        objc = ctypes.cdll.LoadLibrary(objc_path)
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        objc.objc_msgSend.restype = ctypes.c_void_p
        objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        ns_app_cls = objc.objc_getClass(b"NSApplication")
        shared_app = objc.objc_msgSend(ns_app_cls, objc.sel_registerName(b"sharedApplication"))
        if shared_app:
            msg_send_long = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(
                ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
            )
            # NSApplicationActivationPolicyProhibited = 2 (no Dock icon, no menu bar)
            msg_send_long(shared_app, objc.sel_registerName(b"setActivationPolicy:"), 2)
    except Exception:
        pass


class MacOSBackend(DesktopBackend):
    name = "macos"

    def __init__(self):
        super().__init__()
        _hide_dock_icon()
        self._esc_proc: Optional[subprocess.Popen] = None
        self._overlay_proc: Optional[subprocess.Popen] = None
        self._daemon_proc: Optional[subprocess.Popen] = None
        self._daemon_lock = threading.Lock()
        self._overlay_state_file = Path(tempfile.gettempdir()) / "my_pc_agent_overlay.json"
        self._overlay_state: dict = {
            "visible": False,
            "label": "my-pc-agent",
            "click_seq": 0,
        }
        self._last_pid: Optional[int] = None

    @property
    def pag(self):
        module = super().pag
        _hide_dock_icon()
        return module

    def ensure_helper(self, auto_build: bool = True) -> Optional[Path]:
        existing = _find_helper_bin()
        if existing:
            return existing
        if auto_build:
            try:
                from .helper_updater import ensure_latest_helper

                downloaded = ensure_latest_helper("macos", "my_pc_agent_macos", existing_path=existing)
                if downloaded and downloaded.exists():
                    return downloaded
            except Exception:
                pass
        src = _find_helper_src()
        if not auto_build or not src or not shutil.which("swiftc"):
            return None
        out = src.parent / "my_pc_agent_macos"
        try:
            subprocess.run(
                [
                    "swiftc",
                    "-O",
                    str(src),
                    "-framework",
                    "AppKit",
                    "-framework",
                    "ApplicationServices",
                    "-framework",
                    "CoreGraphics",
                    "-o",
                    str(out),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=90,
            )
            return out
        except (OSError, subprocess.SubprocessError):
            return None

    def _ensure_daemon(self) -> Optional[subprocess.Popen]:
        if self._daemon_proc and self._daemon_proc.poll() is None:
            return self._daemon_proc
        helper = self.ensure_helper(auto_build=False)
        if not helper:
            return None
        try:
            self._daemon_proc = subprocess.Popen(
                [str(helper), "daemon"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            return self._daemon_proc
        except OSError:
            return None

    def _rpc(self, payload: dict):
        with self._daemon_lock:
            proc = self._ensure_daemon()
            if proc and proc.stdin and proc.stdout:
                try:
                    proc.stdin.write(json.dumps(payload) + "\n")
                    proc.stdin.flush()
                    line = proc.stdout.readline()
                    if line:
                        return json.loads(line.strip())
                except (OSError, json.JSONDecodeError):
                    try:
                        proc.terminate()
                    except OSError:
                        pass
                    self._daemon_proc = None
        return None

    def _run_helper(self, args: List[str], timeout: int = 10):
        # Fast-path common commands through the persistent JSON-RPC daemon.
        if args:
            cmd = args[0]
            if cmd in {"permissions", "list-windows"}:
                res = self._rpc({"cmd": cmd})
                if res is not None:
                    return res
            elif cmd == "focus-window" and len(args) >= 2 and args[1].isdigit():
                res = self._rpc({"cmd": cmd, "pid": int(args[1])})
                if res is not None:
                    return res
            elif cmd == "ax-tree" and len(args) >= 2 and args[1].isdigit():
                req = {
                    "cmd": cmd,
                    "pid": int(args[1]),
                    "max_depth": int(args[2]) if len(args) >= 3 else 5,
                    "max_nodes": int(args[3]) if len(args) >= 4 else 120,
                }
                res = self._rpc(req)
                if res is not None:
                    return res
            elif cmd == "ax-press" and len(args) >= 4:
                res = self._rpc({"cmd": cmd, "pid": int(args[1]), "x": float(args[2]), "y": float(args[3])})
                if res is not None:
                    return res
            elif cmd == "ax-set-value" and len(args) >= 5:
                res = self._rpc(
                    {"cmd": cmd, "pid": int(args[1]), "x": float(args[2]), "y": float(args[3]), "text": args[4]}
                )
                if res is not None:
                    return res

        helper = self.ensure_helper(auto_build=False)
        if not helper:
            return None
        try:
            result = subprocess.run(
                [str(helper), *args],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if not result.stdout.strip():
            return None
        try:
            return json.loads(result.stdout.strip())
        except json.JSONDecodeError:
            return None

    def list_windows(self) -> List[WindowInfo]:
        data = self._run_helper(["list-windows"])
        if not isinstance(data, list):
            return []
        windows: List[WindowInfo] = []
        for item in data:
            bounds = item.get("bounds") or [0, 0, 0, 0]
            if len(bounds) != 4:
                bounds = [0, 0, 0, 0]
            windows.append(
                WindowInfo(
                    window_id=str(item.get("window_id", "")),
                    app_name=str(item.get("app_name", "")),
                    title=str(item.get("title", "")),
                    pid=int(item.get("pid", 0)),
                    bundle_id=str(item.get("bundle_id", "")),
                    bounds=tuple(int(v) for v in bounds),
                    is_active=bool(item.get("is_active", False)),
                )
            )
        return windows

    def focus_window(self, window_id: str) -> bool:
        win = self.find_window(window_id)
        if not win or win.pid <= 0:
            return False
        res = self._run_helper(["focus-window", str(win.pid)])
        return isinstance(res, dict) and bool(res.get("ok"))

    def capture_window_png(self, window_id: str) -> Tuple[bytes, str]:
        if shutil.which("screencapture") and str(window_id).isdigit():
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                res = subprocess.run(
                    ["screencapture", "-l", str(window_id), "-x", "-o", str(tmp_path)],
                    capture_output=True,
                    timeout=10,
                )
                if res.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
                    return tmp_path.read_bytes(), "native_window"
            except (OSError, subprocess.SubprocessError):
                pass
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
        if not win or win.pid <= 0:
            return ("unknown", [])
        self._last_pid = win.pid
        data = self._run_helper(["ax-tree", str(win.pid), str(max_depth), str(max_nodes)], timeout=15)
        if not isinstance(data, list):
            return (f"win:{win.window_id}", [])
        elements: List[UiElement] = []
        for item in data:
            bounds = item.get("bounds") or [0, 0, 0, 0]
            elements.append(
                UiElement(
                    ref="",
                    role=str(item.get("role", "Element")),
                    title=str(item.get("title", "")),
                    value=str(item.get("value", "")),
                    bounds=tuple(int(v) for v in bounds[:4]),
                    enabled=bool(item.get("enabled", True)),
                    focused=bool(item.get("focused", False)),
                    depth=int(item.get("depth", 0)),
                    actions=list(item.get("actions") or []),
                )
            )
        return (f"win:{win.window_id}", elements)

    def click_element(self, element: UiElement, double: bool = False) -> str:
        x, y = element.center
        if not double and self._last_pid:
            res = self._run_helper(["ax-press", str(self._last_pid), str(x), str(y)])
            if isinstance(res, dict) and res.get("ok"):
                return "ax_press"
        return super().click_element(element, double=double)

    def set_element_value(self, element: UiElement, text: str) -> str:
        x, y = element.center
        if self._last_pid:
            res = self._run_helper(["ax-set-value", str(self._last_pid), str(x), str(y), text])
            if isinstance(res, dict) and res.get("ok"):
                return "ax_set_value"
        return super().set_element_value(element, text)

    def _write_overlay_state(self) -> None:
        try:
            self._overlay_state_file.write_text(json.dumps(self._overlay_state), encoding="utf-8")
        except OSError:
            pass

    def _ensure_overlay_daemon(self) -> bool:
        if self._overlay_proc and self._overlay_proc.poll() is None:
            return True
        helper = self.ensure_helper(auto_build=False)
        if not helper:
            return False
        # Prevent orphaned overlay daemons from stacking across restarts.
        try:
            subprocess.run(["pkill", "-f", "my_pc_agent_macos overlay-daemon"], capture_output=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            pass
        self._write_overlay_state()
        try:
            self._overlay_proc = subprocess.Popen(
                [str(helper), "overlay-daemon", str(self._overlay_state_file)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False

    def set_overlay(self, window_id: Optional[str] = None, label: str = "", visible: bool = True) -> bool:
        if not self._ensure_overlay_daemon():
            return False
        self._overlay_state["visible"] = bool(visible)
        if label:
            self._overlay_state["label"] = label
        if visible:
            win = self.find_window(window_id) if window_id else self.get_active_window()
            if win:
                x, y, w, h = win.bounds
                self._overlay_state.update({
                    "x": x,
                    "y": y,
                    "w": w,
                    "h": h,
                    "window_id": str(win.window_id),
                    "app_name": win.app_name or win.title or "Working...",
                })
        else:
            self._overlay_state.pop("window_id", None)
        self._write_overlay_state()
        return True

    def show_agent_cursor(
        self,
        x: int,
        y: int,
        label: str = "",
        is_click: bool = False,
        highlight_bounds: Optional[Tuple[int, int, int, int]] = None,
    ) -> None:
        if not self._ensure_overlay_daemon():
            return
        self._overlay_state["visible"] = True
        self._overlay_state["cursor_x"] = float(x)
        self._overlay_state["cursor_y"] = float(y)
        if label:
            self._overlay_state["label"] = label
        if highlight_bounds and highlight_bounds[2] > 0 and highlight_bounds[3] > 0:
            self._overlay_state["highlight_rect"] = [float(v) for v in highlight_bounds]
        else:
            self._overlay_state.pop("highlight_rect", None)
        if is_click:
            self._overlay_state["click_seq"] = int(self._overlay_state.get("click_seq", 0)) + 1
        self._write_overlay_state()

    def update_overlay_label(self, label: str) -> None:
        if not self._ensure_overlay_daemon():
            return
        self._overlay_state["visible"] = True
        self._overlay_state["label"] = label
        self._write_overlay_state()

    def guide_point(
        self,
        x: int,
        y: int,
        label: str = "",
        bounds: Optional[Tuple[int, int, int, int]] = None,
    ) -> bool:
        if not self._ensure_overlay_daemon():
            return False
        self._overlay_state["visible"] = True
        self._overlay_state["cursor_x"] = float(x)
        self._overlay_state["cursor_y"] = float(y)
        self._overlay_state["spotlight"] = True
        self._overlay_state["tooltip"] = label or "Look here"
        self._overlay_state["label"] = label or "Guiding..."
        if bounds and bounds[2] > 0 and bounds[3] > 0:
            self._overlay_state["highlight_rect"] = [float(v) for v in bounds]
        else:
            self._overlay_state.pop("highlight_rect", None)
        self._write_overlay_state()
        return True

    def set_annotations(self, items: List[dict], label: str = "Guide") -> bool:
        if not self._ensure_overlay_daemon():
            return False
        self._overlay_state["visible"] = True
        self._overlay_state["label"] = label
        self._overlay_state["annotations"] = items
        self._write_overlay_state()
        return True

    def clear_annotations(self) -> bool:
        self._overlay_state["annotations"] = []
        self._overlay_state["tooltip"] = ""
        self._overlay_state["spotlight"] = False
        self._overlay_state.pop("highlight_rect", None)
        self._write_overlay_state()
        return True

    def click(self, x: int, y: int, double: bool = False) -> None:
        rx, ry = self.real_point(x, y)
        self.show_agent_cursor(rx, ry, label="Clicking...", is_click=True)
        res = self._rpc({"cmd": "click", "x": float(rx), "y": float(ry), "double": bool(double)})
        if isinstance(res, dict) and res.get("ok"):
            return
        super().click(x, y, double=double)

    def click_screen_point(self, x: int, y: int, double: bool = False) -> None:
        self.show_agent_cursor(x, y, label="Clicking element...", is_click=True)
        res = self._rpc({"cmd": "click", "x": float(x), "y": float(y), "double": bool(double)})
        if isinstance(res, dict) and res.get("ok"):
            return
        super().click_screen_point(x, y, double=double)

    def type_text(self, text: str) -> None:
        res = self._rpc({"cmd": "type", "text": text})
        if isinstance(res, dict) and res.get("ok"):
            return
        super().type_text(text)

    def type_at(self, x: int, y: int, text: str) -> None:
        rx, ry = self.real_point(x, y)
        self.show_agent_cursor(rx, ry, label="Typing...", is_click=True)
        click_res = self._rpc({"cmd": "click", "x": float(rx), "y": float(ry), "double": False})
        if isinstance(click_res, dict) and click_res.get("ok"):
            type_res = self._rpc({"cmd": "type", "text": text})
            if isinstance(type_res, dict) and type_res.get("ok"):
                return
        super().type_at(x, y, text)

    def scroll(self, x: int, y: int, notches: int) -> None:
        rx, ry = self.real_point(x, y)
        self.show_agent_cursor(rx, ry, label="Scrolling...", is_click=False)
        res = self._rpc({"cmd": "scroll", "x": float(rx), "y": float(ry), "notches": int(notches)})
        if isinstance(res, dict) and res.get("ok"):
            return
        super().scroll(x, y, notches)

    def start_esc_watcher(self, cancel_file: str) -> bool:
        if self._esc_proc and self._esc_proc.poll() is None:
            return True
        helper = self.ensure_helper(auto_build=False)
        if not helper:
            return False
        try:
            self._esc_proc = subprocess.Popen(
                [str(helper), "watch-esc", cancel_file],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False

    def stop_esc_watcher(self) -> None:
        if self._esc_proc and self._esc_proc.poll() is None:
            self._esc_proc.terminate()
            self._esc_proc = None
        if self._daemon_proc and self._daemon_proc.poll() is None:
            try:
                self._daemon_proc.terminate()
            except OSError:
                pass
            self._daemon_proc = None

    def capabilities(self) -> dict:
        helper_bin = _find_helper_bin()
        helper_ready = helper_bin is not None
        perms = self._run_helper(["permissions"]) if helper_ready else None
        return {
            "backend": self.name,
            "platform": "darwin",
            "helper_built": helper_ready,
            "helper_path": str(helper_bin) if helper_bin else None,
            "swiftc_available": bool(shutil.which("swiftc")),
            "permissions": perms or {"accessibility": None, "screen_recording": None},
            "native_window_list": helper_ready,
            "native_window_capture": bool(shutil.which("screencapture")),
            "native_ax_tree": helper_ready and bool(perms and perms.get("accessibility")),
            "native_overlay": helper_ready,
            "native_esc_watcher": helper_ready,
        }
