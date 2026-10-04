"""Filesystem locations. Everything here works without administrator rights."""

from __future__ import annotations

import os
import sys
import uuid
from functools import lru_cache
from pathlib import Path

from maintenance_tool import APP_NAME

PACKAGE_DIR = Path(__file__).resolve().parent.parent


def is_frozen() -> bool:
    """True when running from the PyInstaller-built executable."""
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder that contains the executable (or the project root when running from source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return PACKAGE_DIR.parent.parent


def is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write_test_{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


@lru_cache(maxsize=1)
def data_dir() -> Path:
    """Settings/state folder: ``<app>\\data`` when writable (portable), else ``%LOCALAPPDATA%\\MaintenanceTool``."""
    portable = app_dir() / "data"
    if is_writable_dir(portable):
        return portable
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    fallback = Path(base) / APP_NAME
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def external_drivers_dir() -> Path:
    """Drop-in driver folder next to the executable (see docs/ADDING_A_DEVICE.md)."""
    return app_dir() / "drivers"


def portable_browser_dir() -> Path:
    """Optional portable Chromium used when Edge/Chrome cannot be automated (company policy)."""
    return app_dir() / "browser"


def documents_dir() -> Path:
    """The user's Documents folder (follows OneDrive/folder redirection)."""
    if sys.platform == "win32":
        try:
            import winreg

            key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _ = winreg.QueryValueEx(key, "Personal")
            path = Path(os.path.expandvars(value))
            if path.is_dir():
                return path
        except OSError:
            pass
    return Path.home() / "Documents"


def default_output_dir() -> Path:
    return documents_dir() / "Maintenance"
