"""Automatic daily local SQLite backups (keeping last 7) and restore helpers."""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def create_sqlite_backup(db_path: Path, backups_dir: Path, *, keep_last: int = 7, daily_slot: bool = False) -> Path:
    """Create a consistent SQLite backup using sqlite3.Connection.backup()."""
    backups_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    if daily_slot:
        target = backups_dir / f"cliptrack-daily-{now.strftime('%Y%m%d')}.db"
    else:
        target = backups_dir / f"cliptrack-backup-{now.strftime('%Y%m%d-%H%M%S')}.db"

    tmp_target = backups_dir / f".{target.name}.tmp"
    src_conn = sqlite3.connect(str(db_path))
    dst_conn = sqlite3.connect(str(tmp_target))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    if target.exists():
        target.unlink()
    tmp_target.replace(target)

    # Prune old daily backups beyond keep_last
    daily_files = sorted(backups_dir.glob("cliptrack-daily-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in daily_files[keep_last:]:
        try:
            stale.unlink()
        except OSError as exc:
            logger.warning("Could not prune stale backup %s: %s", stale, exc)

    return target


def list_backups(backups_dir: Path) -> list[dict[str, str | int]]:
    """List available backup files newest-first."""
    if not backups_dir.exists():
        return []
    files = sorted(backups_dir.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "filename": f.name,
            "path": str(f),
            "size_bytes": f.stat().st_size,
            "modified_at": datetime.fromtimestamp(f.stat().st_mtime, tz=UTC).isoformat(),
        }
        for f in files
    ]


def validate_and_restore_sqlite(backup_path: Path, db_path: Path, backups_dir: Path) -> Path:
    """Validate an incoming SQLite backup file, safety-backup current DB, and restore."""
    if not backup_path.is_file():
        raise ValueError(f"Backup file not found: {backup_path}")

    # Verify it is a valid ClipTrack SQLite DB with expected tables
    check_conn = sqlite3.connect(str(backup_path))
    try:
        tables = {
            row[0]
            for row in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        required = {"campaigns", "clippers", "reels", "snapshots"}
        missing = required - tables
        if missing:
            raise ValueError(f"Selected file is not a valid ClipTrack backup (missing tables: {', '.join(sorted(missing))}).")
    finally:
        check_conn.close()

    # Safety snapshot before overwriting
    safety = create_sqlite_backup(db_path, backups_dir, daily_slot=False)

    src_conn = sqlite3.connect(str(backup_path))
    dst_conn = sqlite3.connect(str(db_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    return safety
