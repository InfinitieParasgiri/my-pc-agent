"""Zero-dependency auto-downloader for pre-built native helpers from GitHub Releases.

Caches the last version check for 24 hours so normal restarts stay instant (0ms network overhead).
"""
import json
import os
import logging
import shutil
import stat
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

logger = logging.getLogger("my_pc_agent")

RELEASE_BASE_URL = "https://github.com/InfinitieParasgiri/my-pc-agent/releases/download/helpers-latest"
LOCAL_HELPERS_ROOT = Path.home() / ".local" / "share" / "my-pc-agent" / "helpers"
CACHE_TTL_SECONDS = 24 * 60 * 60  # 24 hours


def _cache_file(os_dir: str) -> Path:
    return LOCAL_HELPERS_ROOT / os_dir / "update_cache.json"


def _read_cache(os_dir: str) -> dict:
    path = _cache_file(os_dir)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_cache(os_dir: str, data: dict) -> None:
    path = _cache_file(os_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def _fetch_json(url: str, timeout: float = 6.0) -> Optional[dict]:
    req = urllib.request.Request(url, headers={"User-Agent": "my-pc-agent-updater"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "ignore"))
    except Exception as exc:
        logger.warning("Helper update check failed (%s): %s", url, exc)
        return None


def _download_file(url: str, dest: Path, timeout: float = 90.0) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": "my-pc-agent-updater"})
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Downloading native helper from %s", url)
        with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        if tmp.stat().st_size < 1024:
            logger.warning("Downloaded helper too small (%d bytes), discarding", tmp.stat().st_size)
            tmp.unlink(missing_ok=True)
            return False
        os.replace(tmp, dest)
        logger.info("Installed native helper to %s (%d bytes)", dest, dest.stat().st_size)
        return True
    except Exception as exc:
        logger.warning("Helper download failed (%s): %s", url, exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def _stop_old_binary(os_dir: str) -> None:
    if os_dir == "windows" and os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "WinCuaHelper.exe"],
                capture_output=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            time.sleep(0.25)
        except Exception:
            pass
    elif os_dir == "macos":
        try:
            subprocess.run(["pkill", "-f", "my_pc_agent_macos overlay-daemon"], capture_output=True, timeout=2)
        except Exception:
            pass


def _finalize_binary(os_dir: str, path: Path) -> None:
    if os_dir != "windows":
        try:
            mode = path.stat().st_mode
            path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except OSError:
            pass
    if os_dir == "macos" and shutil.which("codesign"):
        try:
            subprocess.run(["codesign", "--force", "--sign", "-", str(path)], capture_output=True, timeout=10)
        except Exception:
            pass


def should_check_update(cache: dict, binary_exists: bool, now: Optional[float] = None, ttl: int = CACHE_TTL_SECONDS) -> bool:
    """Return True if binary is missing or cache TTL has expired."""
    if not binary_exists:
        return True
    ts = float(cache.get("checked_at", 0) or 0)
    current = now if now is not None else time.time()
    return (current - ts) >= ttl


def ensure_latest_helper(
    os_dir: str,
    binary_name: str,
    existing_path: Optional[Path] = None,
    force: bool = False,
) -> Optional[Path]:
    """Download the latest pre-built native helper if missing or outdated.

    Returns the local Path to the helper binary (or existing_path on network errors).
    """
    target_path = LOCAL_HELPERS_ROOT / os_dir / binary_name
    active_existing = existing_path if (existing_path and existing_path.exists()) else (
        target_path if target_path.exists() else None
    )
    cache = _read_cache(os_dir)

    if not force and not should_check_update(cache, active_existing is not None):
        return active_existing

    meta = _fetch_json(f"{RELEASE_BASE_URL}/release-meta.json")
    now = time.time()
    if not meta or not meta.get("sha"):
        # Do not cache failed checks so the next restart retries immediately.
        return active_existing

    remote_sha = str(meta["sha"])
    installed_sha = str(cache.get("installed_sha", ""))
    if not force and active_existing is not None and installed_sha == remote_sha:
        _write_cache(os_dir, {**cache, "checked_at": now})
        return active_existing

    _stop_old_binary(os_dir)
    if _download_file(f"{RELEASE_BASE_URL}/{binary_name}", target_path):
        _finalize_binary(os_dir, target_path)
        _write_cache(os_dir, {"checked_at": now, "installed_sha": remote_sha})
        return target_path

    # Do not cache failed downloads so the next restart retries automatically.
    return active_existing
