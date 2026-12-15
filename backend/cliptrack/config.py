"""Application configuration, paths, and per-launch security settings."""

from __future__ import annotations

import os
import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path


def get_app_data_dir() -> Path:
    """Return the persistent ClipTrack data directory under %APPDATA%\\ClipTrack."""
    override = os.environ.get("CLIPTRACK_DATA_DIR")
    if override:
        base = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) / "ClipTrack" if appdata else Path.home() / ".cliptrack"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_resource_root() -> Path:
    """Return the root folder containing bundled assets and built frontend files."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[2]


@dataclass(slots=True)
class AppConfig:
    """Runtime configuration for a single ClipTrack process launch."""

    data_dir: Path = field(default_factory=get_app_data_dir)
    resource_root: Path = field(default_factory=get_resource_root)
    launch_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    host: str = "127.0.0.1"
    port: int = 0
    dev_mode: bool = field(
        default_factory=lambda: os.environ.get("CLIPTRACK_DEV") == "1"
    )
    vite_dev_url: str = field(
        default_factory=lambda: os.environ.get("CLIPTRACK_VITE_URL", "http://127.0.0.1:5173")
    )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "cliptrack.db"

    @property
    def backups_dir(self) -> Path:
        path = self.data_dir / "backups"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def logs_dir(self) -> Path:
        path = self.data_dir / "logs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def frontend_dist_dir(self) -> Path:
        return self.resource_root / "frontend" / "dist"

    @property
    def assets_dir(self) -> Path:
        return self.resource_root / "assets"

    @property
    def icon_path(self) -> Path:
        return self.assets_dir / "icon.ico"

    @property
    def sqlite_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"
