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
_SEARCH_DIRS = [
    Path.home() / ".local" / "share" / "my-pc-agent" / "helpers" / "windows",
    HELPER_DIR,
    Path.home() / ".gemini" / "config" / "plugins" / "my-pc-agent" / "helpers" / "windows",
]

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0


def _find_helper_bin() -> Optional[Path]:
    for directory in _SEARCH_DIRS:
        candidate = directory / "WinCuaHelper.exe"
        if candidate.exists():
            return candidate
    return None


def _find_helper_csproj() -> Optional[Path]:
    for directory in _SEARCH_DIRS:
        candidate = directory / "WinCuaHelper.csproj"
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
        self._daemon_proc: Optional[subprocess.Popen] = None
        self._daemon_lock = threading.Lock()
        self._overlay_proc: Optional[subprocess.Popen] = None
        self._overlay_state_file = Path(tempfile.gettempdir()) / "my_pc_agent_overlay.json"
        self._overlay_pid_file = Path(tempfile.gettempdir()) / "my_pc_agent_overlay.pid"
        self._overlay_state: dict = {
            "visible": False,
            "label": "my-pc-agent",
            "click_seq": 0,
        }
        self._last_hwnd: Optional[int] = None

    def ensure_helper(self, auto_build: bool = True) -> Optional[Path]:
        existing = _find_helper_bin()
        if auto_build:
            try:
                from .helper_updater import ensure_latest_helper

                downloaded = ensure_latest_helper("windows", "WinCuaHelper.exe", existing_path=existing)
                if downloaded and downloaded.exists():
                    return downloaded
            except Exception:
                pass
        csproj = _find_helper_csproj()
        needs_rebuild = False
        if existing and csproj:
            cs_file = csproj.parent / "WinCuaHelper.cs"
            try:
                if cs_file.exists() and cs_file.stat().st_mtime > existing.stat().st_mtime:
                    needs_rebuild = True
            except OSError:
                pass
        if existing and not needs_rebuild:
            return existing
        if not auto_build or not csproj or not shutil.which("dotnet"):
            return existing
        self._kill_stale_overlay()
        try:
            subprocess.run(
                [
                    "dotnet",
                    "publish",
                    str(csproj),
                    "-c",
                    "Release",
                    "-r",
                    "win-x64",
                    "--self-contained",
                    "false",
                    "-p:PublishSingleFile=true",
                    "-o",
                    str(csproj.parent),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
                creationflags=_CREATE_NO_WINDOW,
            )
            return _find_helper_bin()
        except (OSError, subprocess.SubprocessError):
            return existing

    def _kill_stale_overlay(self) -> None:
        try:
            if self._overlay_pid_file.exists():
                old_pid = self._overlay_pid_file.read_text(encoding="utf-8").strip()
                if old_pid.isdigit() and os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/PID", old_pid],
                        capture_output=True,
                        timeout=3,
                        creationflags=_CREATE_NO_WINDOW,
                    )
                self._overlay_pid_file.unlink(missing_ok=True)
        except (OSError, subprocess.SubprocessError):
            pass

    def _ensure_daemon(self) -> Optional[subprocess.Popen]:
        helper = self.ensure_helper(auto_build=False)
        if not helper:
            return None
        if self._daemon_proc and self._daemon_proc.poll() is None:
            return self._daemon_proc
        try:
            self._daemon_proc = subprocess.Popen(
                [str(helper), "daemon"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                creationflags=_CREATE_NO_WINDOW,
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

    def _run_helper(self, args: List[str], timeout: int = 12):
        # Fast-path common commands through the persistent JSON-RPC daemon.
        if args:
            cmd = args[0]
            if cmd == "list-windows":
                res = self._rpc({"cmd": cmd})
                if res is not None:
                    return res
            elif cmd == "focus-window" and len(args) >= 2:
                res = self._rpc({"cmd": cmd, "window_id": args[1]})
                if res is not None:
                    return res
            elif cmd == "ax-tree" and len(args) >= 2:
                res = self._rpc({
                    "cmd": cmd,
                    "window_id": args[1],
                    "max_depth": int(args[2]) if len(args) >= 3 else 5,
                    "max_nodes": int(args[3]) if len(args) >= 4 else 120,
                })
                if res is not None:
                    return res
            elif cmd == "ax-press" and len(args) >= 3:
                res = self._rpc({"cmd": cmd, "x": float(args[1]), "y": float(args[2])})
                if res is not None:
                    return res
            elif cmd == "ax-set-value" and len(args) >= 4:
                res = self._rpc({"cmd": cmd, "x": float(args[1]), "y": float(args[2]), "text": args[3]})
                if res is not None:
                    return res

        helper = _find_helper_bin()
        if not helper:
            return None
        try:
            res = subprocess.run(
                [str(helper), *args],
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=_CREATE_NO_WINDOW,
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

    def _write_overlay_state(self) -> None:
        try:
            self._overlay_state_file.write_text(json.dumps(self._overlay_state), encoding="utf-8")
        except OSError:
            pass

    def _ensure_overlay_daemon(self) -> bool:
        if self._overlay_proc and self._overlay_proc.poll() is None:
            return True
        helper = self.ensure_helper(auto_build=True)
        if not helper:
            return False
        self._kill_stale_overlay()
        self._write_overlay_state()
        try:
            self._overlay_proc = subprocess.Popen(
                [str(helper), "overlay-daemon", str(self._overlay_state_file)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
            )
            try:
                self._overlay_pid_file.write_text(str(self._overlay_proc.pid), encoding="utf-8")
            except OSError:
                pass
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
        if os.name != "nt":
            return False
        if self._esc_thread and self._esc_thread.is_alive():
            return True
        self._esc_stop.clear()

        def _watch():
            user32 = ctypes.windll.user32
            last_tap = 0.0
            was_down = False
            while not self._esc_stop.is_set():
                is_down = bool(user32.GetAsyncKeyState(_VK_ESCAPE) & 0x8000)
                if is_down and not was_down:
                    now = time.time()
                    if now - last_tap <= 0.45:
                        last_tap = 0.0
                        try:
                            Path(cancel_file).write_text(f"{now}:Double-Esc pressed\n", encoding="utf-8")
                        except OSError:
                            pass
                    else:
                        last_tap = now
                was_down = is_down
                time.sleep(0.03)

        self._esc_thread = threading.Thread(target=_watch, daemon=True)
        self._esc_thread.start()
        return True

    def stop_esc_watcher(self) -> None:
        self._esc_stop.set()
        try:
            self._overlay_state["visible"] = False
            self._overlay_state["stop"] = True
            self._write_overlay_state()
        except Exception:
            pass
        if self._daemon_proc and self._daemon_proc.poll() is None:
            try:
                self._daemon_proc.terminate()
            except OSError:
                pass
            self._daemon_proc = None
        if self._overlay_proc and self._overlay_proc.poll() is None:
            try:
                self._overlay_proc.terminate()
            except OSError:
                pass
            self._overlay_proc = None
        self._kill_stale_overlay()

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
