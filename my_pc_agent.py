"""My PC agent: an MCP server for Windows, macOS and Linux (X11). Main screen only.

Install:  see README.md
Stop:     push the mouse into a corner of the screen.
"""
import io
import logging
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pyautogui
from mcp.server.fastmcp import FastMCP, Image

mcp = FastMCP("my-pc-agent")
pyautogui.PAUSE = 0.3
logging.basicConfig(filename=Path.home() / "my-pc-agent.log",
                    level=logging.INFO, format="%(asctime)s %(message)s")

MAX_WIDTH = 1280


def scale():
    return max(pyautogui.size()[0] / MAX_WIDTH, 1)


def real(x, y):
    """Screenshot coordinates -> screen coordinates."""
    point = round(x * scale()), round(y * scale())
    width, height = pyautogui.size()
    if not (0 <= point[0] < width and 0 <= point[1] < height):
        raise ValueError("Point is outside the screen")
    return point


def png(picture):
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return Image(data=buffer.getvalue(), format="png")


def look():
    width, height = pyautogui.size()
    # Resize from real pixels (Retina has more) to one fixed coordinate space.
    size = round(width / scale()), round(height / scale())
    return png(pyautogui.screenshot().resize(size))


def done(message):
    """Log the action and return a fresh screenshot."""
    logging.info(message)
    time.sleep(1)
    return [message, look()]


@mcp.tool()
def screenshot():
    """See the screen. Use these coordinates in other tools."""
    return look()


@mcp.tool()
def zoom(left: int, top: int, right: int, bottom: int):
    """Read small text. Click coordinates still come from screenshot()."""
    shot = pyautogui.screenshot()
    ratio = shot.width / pyautogui.size()[0]
    corners = (*real(left, top), *real(right, bottom))
    return png(shot.crop(tuple(round(value * ratio) for value in corners)))


def search_and_enter(key, name):
    pyautogui.hotkey(*key)
    time.sleep(1)
    pyautogui.write(name, interval=0.05)
    time.sleep(1.5)
    pyautogui.press("enter")


@mcp.tool()
def open_app(name: str):
    """Open any installed app by name."""
    if sys.platform == "darwin":
        result = subprocess.run(["open", "-a", name], capture_output=True, text=True)
        if result.returncode != 0:
            raise ValueError(result.stderr.strip())
    elif sys.platform == "win32":
        search_and_enter(["win"], name)
    elif shutil.which(name):
        subprocess.Popen([name], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        search_and_enter(["win"], name)  # Super key menu (GNOME, KDE)
    time.sleep(2)
    return done(f"Tried to open {name}; check the screen")


def check(keys):
    keys = [key.lower() for key in keys]
    if not keys or any(key not in pyautogui.KEYBOARD_KEYS for key in keys):
        raise ValueError("Unknown key name")
    return keys


@mcp.tool()
def press_keys(keys: list[str]):
    """Press any key or shortcut. On macOS use "command" where others use "ctrl"."""
    keys = check(keys)
    pyautogui.hotkey(*keys)
    return done(f"Pressed {'+'.join(keys)}")


@mcp.tool()
def click(x: int, y: int, double: bool = False):
    """Click a point."""
    pyautogui.click(*real(x, y), clicks=2 if double else 1, interval=0.1)
    return done(f"Clicked {x},{y}")


@mcp.tool()
def type_at(x: int, y: int, text: str):
    """Click a box and type English text."""
    pyautogui.click(*real(x, y))
    pyautogui.write(text, interval=0.02)
    return done(f"Typed {len(text)} characters")


@mcp.tool()
def press_at(x: int, y: int, keys: list[str]):
    """Click a window, then press a key or shortcut."""
    keys = check(keys)
    pyautogui.click(*real(x, y))
    pyautogui.hotkey(*keys)
    return done(f"Pressed {'+'.join(keys)}")


@mcp.tool()
def scroll(x: int, y: int, notches: int):
    """Scroll at a point. Negative goes down."""
    pyautogui.moveTo(*real(x, y))
    step = {"win32": 120, "darwin": 5}.get(sys.platform, 1)
    pyautogui.scroll(notches * step)
    return done(f"Scrolled {notches}")


@mcp.tool()
def wait(seconds: float):
    """Wait up to 10 seconds for something to load."""
    time.sleep(min(max(seconds, 0), 10))
    return done("Waited")


def main():
    mcp.run()


if __name__ == "__main__":
    main()
