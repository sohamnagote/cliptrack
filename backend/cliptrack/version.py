"""Single source of truth for ClipTrack version reading."""

from __future__ import annotations

import sys
from pathlib import Path


def _version_file_candidates() -> list[Path]:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "VERSION")
    # Source checkout: backend/cliptrack/version.py -> repo root VERSION
    candidates.append(Path(__file__).resolve().parents[2] / "VERSION")
    candidates.append(Path.cwd() / "VERSION")
    return candidates


def read_app_version() -> str:
    """Read the SemVer version string from the VERSION file."""
    for path in _version_file_candidates():
        if path.is_file():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text
    return "0.0.0"


__version__ = read_app_version()
