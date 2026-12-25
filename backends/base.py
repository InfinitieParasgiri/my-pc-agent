"""Shared backend interface and dataclasses for OS desktop control."""
import io
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

from ax_diff import UiElement

MAX_WIDTH = 1280


@dataclass
class WindowInfo:
    window_id: str
    app_name: str
    title: str
    pid: int = 0
    bundle_id: str = ""
    bounds: Tuple[int, int, int, int] = (0, 0, 0, 0)  # x, y, width, height
    is_active: bool = False

    def to_dict(self) -> dict:
        x, y, w, h = self.bounds
        return {
            "window_id": self.window_id,
            "app_name": self.app_name,
            "title": self.title,
            "pid": self.pid,
            "bundle_id": self.bundle_id,
            "bounds": {"x": x, "y": y, "width": w, "height": h},
            "is_active": self.is_active,
        }


def _import_pyautogui():
    import pyautogui

    pyautogui.PAUSE = 0.3
    return pyautogui


def pil_to_png_bytes(picture) -> bytes:
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


class DesktopBackend:
    """Base backend providing pyautogui-backed defaults plus native extension hooks."""

    name = "base"

    def __init__(self):
        self._pyautogui = None

    @property
    def pag(self):
        if self._pyautogui is None:
            self._pyautogui = _import_pyautogui()
        return self._pyautogui

    def scale(self) -> float:
        return max(self.pag.size()[0] / MAX_WIDTH, 1)

    def real_point(self, x: int, y: int) -> Tuple[int, int]:
        point = (round(x * self.scale()), round(y * self.scale()))
        width, height = self.pag.size()
        if not (0 <= point[0] < width and 0 <= point[1] < height):
            raise ValueError(f"Point ({x}, {y}) is outside the screen")
        return point

    def capture_screen_png(self) -> bytes:
        width, height = self.pag.size()
        size = (round(width / self.scale()), round(height / self.scale()))
        return pil_to_png_bytes(self.pag.screenshot().resize(size))

    def capture_zoom_png(self, left: int, top: int, right: int, bottom: int) -> bytes:
        shot = self.pag.screenshot()
        ratio = shot.width / self.pag.size()[0]
        corners = (*self.real_point(left, top), *self.real_point(right, bottom))
        return pil_to_png_bytes(shot.crop(tuple(round(v * ratio) for v in corners)))

    def capture_window_png(self, window_id: str) -> Tuple[bytes, str]:
        """Return (png_bytes, mode) where mode is 'native_window' or 'fullscreen_fallback'."""
        return self.capture_screen_png(), "fullscreen_fallback"

    def search_and_enter(self, key: List[str], name: str) -> None:
        self.pag.hotkey(*key)
        time.sleep(1)
        self.pag.write(name, interval=0.05)
        time.sleep(1.5)
        self.pag.press("enter")

    def open_app(self, name: str) -> None:
        if sys.platform == "darwin":
            result = subprocess.run(["open", "-a", name], capture_output=True, text=True)
            if result.returncode != 0:
                raise ValueError(result.stderr.strip() or f"Could not open app: {name}")
        elif sys.platform == "win32":
            self.search_and_enter(["win"], name)
        elif shutil.which(name):
            subprocess.Popen(
                [name],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            self.search_and_enter(["win"], name)
        time.sleep(2)

    def check_keys(self, keys: List[str]) -> List[str]:
        normalized = [k.lower() for k in keys]
        if not normalized or any(k not in self.pag.KEYBOARD_KEYS for k in normalized):
            raise ValueError(f"Unknown key name in {keys}")
        return normalized

    def press_keys(self, keys: List[str]) -> List[str]:
        checked = self.check_keys(keys)
        self.pag.hotkey(*checked)
        return checked

    def click(self, x: int, y: int, double: bool = False) -> None:
        self.pag.click(*self.real_point(x, y), clicks=2 if double else 1, interval=0.1)

    def click_screen_point(self, x: int, y: int, double: bool = False) -> None:
        """Click using absolute OS screen coordinates (used for AX element bounds)."""
        self.pag.click(x, y, clicks=2 if double else 1, interval=0.1)

    def type_at(self, x: int, y: int, text: str) -> None:
        self.pag.click(*self.real_point(x, y))
        self.pag.write(text, interval=0.02)

    def type_text(self, text: str) -> None:
        self.pag.write(text, interval=0.02)

    def press_at(self, x: int, y: int, keys: List[str]) -> List[str]:
        checked = self.check_keys(keys)
        self.pag.click(*self.real_point(x, y))
        self.pag.hotkey(*checked)
        return checked

    def scroll(self, x: int, y: int, notches: int) -> None:
        self.pag.moveTo(*self.real_point(x, y))
        step = {"win32": 120, "darwin": 5}.get(sys.platform, 1)
        self.pag.scroll(notches * step)

    def list_windows(self) -> List[WindowInfo]:
        return []

    def get_active_window(self) -> Optional[WindowInfo]:
        for win in self.list_windows():
            if win.is_active:
                return win
        return None

    def find_window(self, window_id: str) -> Optional[WindowInfo]:
        target = str(window_id)
        for win in self.list_windows():
            if str(win.window_id) == target or str(win.pid) == target:
                return win
        return None

    def focus_window(self, window_id: str) -> bool:
        return False

    def get_ui_tree(
        self, window_id: Optional[str] = None, max_depth: int = 5, max_nodes: int = 120
    ) -> Tuple[str, List[UiElement]]:
        """Return (window_key, elements)."""
        return ("unknown", [])

    def click_element(self, element: UiElement, double: bool = False) -> str:
        x, y = element.center
        if x == 0 and y == 0:
            raise ValueError(f"Element {element.ref} has no clickable bounds")
        self.click_screen_point(x, y, double=double)
        return "click_bounds"

    def set_element_value(self, element: UiElement, text: str) -> str:
        x, y = element.center
        if x == 0 and y == 0:
            raise ValueError(f"Element {element.ref} has no clickable bounds")
        self.click_screen_point(x, y, double=False)
        self.type_text(text)
        return "click_and_type"

    def set_overlay(self, window_id: Optional[str] = None, label: str = "", visible: bool = True) -> bool:
        return False

    def show_agent_cursor(
        self,
        x: int,
        y: int,
        label: str = "",
        is_click: bool = False,
        highlight_bounds: Optional[Tuple[int, int, int, int]] = None,
    ) -> None:
        return None

    def update_overlay_label(self, label: str) -> None:
        return None

    def guide_point(
        self,
        x: int,
        y: int,
        label: str = "",
        bounds: Optional[Tuple[int, int, int, int]] = None,
    ) -> bool:
        return False

    def set_annotations(self, items: List[dict], label: str = "Guide") -> bool:
        return False

    def clear_annotations(self) -> bool:
        return False

    def mouse_position(self) -> Optional[Tuple[int, int]]:
        try:
            pos = self.pag.position()
            return (int(pos[0]), int(pos[1]))
        except Exception:
            return None

    def start_esc_watcher(self, cancel_file: str) -> bool:
        return False

    def stop_esc_watcher(self) -> None:
        return None

    def capabilities(self) -> dict:
        return {
            "backend": self.name,
            "platform": sys.platform,
            "native_window_list": False,
            "native_window_capture": False,
            "native_ax_tree": False,
            "native_overlay": False,
            "native_esc_watcher": False,
        }
