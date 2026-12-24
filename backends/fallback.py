"""Fallback pyautogui-only backend."""
from .base import DesktopBackend


class FallbackBackend(DesktopBackend):
    name = "fallback"
