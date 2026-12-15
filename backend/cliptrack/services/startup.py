"""Windows auto-start registration via HKCU Run key."""

from __future__ import annotations

import contextlib
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "ClipTrack"


def get_launch_command() -> str:
    """Return the executable command string for Windows Run registry entry."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    project_root = Path(__file__).resolve().parents[3]
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" -m cliptrack.main' if not project_root else f'"{exe}" "{project_root / "backend" / "run_desktop.py"}"'


def is_start_with_windows_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, APP_VALUE_NAME)
            return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("Unable to read startup registry key: %s", exc)
        return False


def set_start_with_windows(enabled: bool) -> bool:
    """Enable or disable ClipTrack auto-launch on Windows sign-in."""
    if sys.platform != "win32":
        return False
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, get_launch_command())
            return True
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteValue(key, APP_VALUE_NAME)
        return False
