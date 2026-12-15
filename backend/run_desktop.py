"""Standalone entrypoint for ClipTrack desktop application (source & PyInstaller)."""

from __future__ import annotations

import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    backend_dir = Path(__file__).resolve().parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

from cliptrack.desktop.app import launch_desktop


def main() -> int:
    # Ensure multiprocessing / PyInstaller frozen safe startup
    return launch_desktop()


if __name__ == "__main__":
    raise SystemExit(main())
