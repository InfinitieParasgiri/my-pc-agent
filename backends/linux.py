"""Linux backend supporting X11 (wmctrl/xdotool/scrot), Wayland (grim/swaymsg/ydotool), and AT-SPI2."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from ax_diff import UiElement

from .base import DesktopBackend, WindowInfo


def _is_wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"


class LinuxBackend(DesktopBackend):
    name = "linux"

    def _has_atspi(self) -> bool:
        try:
            import gi  # type: ignore

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi  # type: ignore  # noqa: F401

            return True
        except Exception:
            return False

    def list_windows(self) -> List[WindowInfo]:
        if shutil.which("wmctrl") and not _is_wayland():
            return self._list_windows_wmctrl()
        return []

    def _list_windows_wmctrl(self) -> List[WindowInfo]:
        active_id = ""
        if shutil.which("xdotool"):
            try:
                res = subprocess.run(["xdotool", "getactivewindow"], capture_output=True, text=True, timeout=3)
                if res.returncode == 0 and res.stdout.strip().isdigit():
                    active_id = hex(int(res.stdout.strip()))
            except (OSError, subprocess.SubprocessError):
                pass
        try:
            res = subprocess.run(["wmctrl", "-lGp"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return []
        windows: List[WindowInfo] = []
        for line in res.stdout.splitlines():
            parts = line.split(None, 8)
            if len(parts) < 8:
                continue
            wid, _desk, pid, x, y, w, h, _host = parts[:8]
            title = parts[8] if len(parts) >= 9 else ""
            try:
                bounds = (int(x), int(y), int(w), int(h))
                pid_int = int(pid)
            except ValueError:
                continue
            windows.append(
                WindowInfo(
                    window_id=wid,
                    app_name="",
                    title=title,
                    pid=pid_int,
                    bounds=bounds,
                    is_active=bool(active_id and wid.lower() == active_id.lower()),
                )
            )
        return windows

    def focus_window(self, window_id: str) -> bool:
        if shutil.which("wmctrl"):
            try:
                res = subprocess.run(["wmctrl", "-ia", str(window_id)], capture_output=True, timeout=5)
                return res.returncode == 0
            except (OSError, subprocess.SubprocessError):
                return False
        if shutil.which("xdotool"):
            try:
                res = subprocess.run(["xdotool", "windowactivate", str(window_id)], capture_output=True, timeout=5)
                return res.returncode == 0
            except (OSError, subprocess.SubprocessError):
                return False
        return False

    def capture_window_png(self, window_id: str) -> Tuple[bytes, str]:
        if shutil.which("import") and not _is_wayland():
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                res = subprocess.run(
                    ["import", "-window", str(window_id), str(tmp_path)],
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
        if shutil.which("grim") and _is_wayland():
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                res = subprocess.run(["grim", str(tmp_path)], capture_output=True, timeout=10)
                if res.returncode == 0 and tmp_path.exists() and tmp_path.stat().st_size > 0:
                    return tmp_path.read_bytes(), "wayland_fullscreen"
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
        if not self._has_atspi():
            return ("unknown", [])
        try:
            import gi  # type: ignore

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi  # type: ignore

            desktop = Atspi.get_desktop(0)
            target_win = self.find_window(window_id) if window_id else self.get_active_window()
            target_title = (target_win.title if target_win else "").lower()
            elements: List[UiElement] = []

            def walk(node, depth: int):
                if node is None or len(elements) >= max_nodes or depth > max_depth:
                    return
                try:
                    role = node.get_role_name() or "Element"
                    name = node.get_name() or ""
                    comp = node.get_component_iface()
                    bounds = (0, 0, 0, 0)
                    if comp is not None:
                        ext = comp.get_extents(Atspi.CoordType.SCREEN)
                        bounds = (int(ext.x), int(ext.y), int(ext.width), int(ext.height))
                    if name or (bounds[2] > 0 and bounds[3] > 0 and role in {"push button", "entry", "text"}):
                        elements.append(
                            UiElement(
                                ref="",
                                role=role,
                                title=name,
                                bounds=bounds,
                                depth=depth,
                            )
                        )
                    count = node.get_child_count()
                    for i in range(count):
                        if len(elements) >= max_nodes:
                            break
                        walk(node.get_child_at_index(i), depth + 1)
                except Exception:
                    return

            for i in range(desktop.get_child_count()):
                app = desktop.get_child_at_index(i)
                if app is None:
                    continue
                for j in range(app.get_child_count()):
                    win_node = app.get_child_at_index(j)
                    if win_node is None:
                        continue
                    node_name = (win_node.get_name() or "").lower()
                    if not target_title or target_title in node_name:
                        walk(win_node, 0)
                        return (f"win:{target_win.window_id if target_win else i}", elements)
            return ("unknown", elements)
        except Exception:
            return ("unknown", [])

    def capabilities(self) -> dict:
        wayland = _is_wayland()
        return {
            "backend": self.name,
            "platform": "linux",
            "session": "wayland" if wayland else "x11",
            "native_window_list": bool(shutil.which("wmctrl")) and not wayland,
            "native_window_capture": bool(shutil.which("import")) if not wayland else bool(shutil.which("grim")),
            "native_ax_tree": self._has_atspi(),
            "native_overlay": False,
            "native_esc_watcher": False,
            "tools": {
                "wmctrl": bool(shutil.which("wmctrl")),
                "xdotool": bool(shutil.which("xdotool")),
                "ydotool": bool(shutil.which("ydotool")),
                "scrot": bool(shutil.which("scrot")),
                "import": bool(shutil.which("import")),
                "grim": bool(shutil.which("grim")),
            },
        }
