"""Check for Windows WebView2 Runtime and silently install Evergreen bootstrapper if missing."""

from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

WEBVIEW2_REG_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
EVERGREEN_BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"


def is_webview2_installed() -> bool:
    """Return True if Microsoft Edge WebView2 Runtime is registered on this PC."""
    if sys.platform != "win32":
        return True
    import winreg

    reg_paths = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_REG_CLIENT_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_REG_CLIENT_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_REG_CLIENT_GUID}"),
    ]
    for root, subkey in reg_paths:
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as key:
                pv, _ = winreg.QueryValueEx(key, "pv")
                if pv and str(pv) != "0.0.0.0":
                    return True
        except FileNotFoundError:
            continue
        except OSError:
            continue
    return False


def ensure_webview2_runtime() -> bool:
    """Ensure WebView2 Runtime is available; download and silently install Evergreen if missing."""
    if is_webview2_installed():
        return True

    logger.info("WebView2 Runtime not detected. Downloading Evergreen bootstrapper...")
    tmp_dir = Path(tempfile.gettempdir())
    installer_path = tmp_dir / "MicrosoftEdgeWebview2Setup.exe"

    try:
        with (
            urllib.request.urlopen(EVERGREEN_BOOTSTRAPPER_URL, timeout=60.0) as resp,
            installer_path.open("wb") as fh,
        ):
            while chunk := resp.read(65536):
                fh.write(chunk)

        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [str(installer_path), "/silent", "/install"],
            check=False,
            creationflags=creation_flags,
            timeout=300,
        )
        if proc.returncode != 0:
            logger.error("WebView2 bootstrapper exited with code %s", proc.returncode)
            return is_webview2_installed()
        return is_webview2_installed()
    except Exception as exc:
        logger.error("Failed to install WebView2 Runtime: %s", exc)
        return False
    finally:
        installer_path.unlink(missing_ok=True)
