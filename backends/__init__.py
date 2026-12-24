"""Cross-platform backend selection factory."""
import sys
from typing import Optional

from .base import DesktopBackend


def get_backend(platform_name: Optional[str] = None) -> DesktopBackend:
    plat = platform_name or sys.platform
    if plat == "darwin":
        from .macos import MacOSBackend

        return MacOSBackend()
    if plat == "win32":
        from .windows import WindowsBackend

        return WindowsBackend()
    if plat.startswith("linux"):
        from .linux import LinuxBackend

        return LinuxBackend()
    from .fallback import FallbackBackend

    return FallbackBackend()
