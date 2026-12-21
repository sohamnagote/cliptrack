"""Database engine, WAL setup, Alembic migrations, and transaction helpers."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from cliptrack.models import Base

logger = logging.getLogger(__name__)


def _configure_sqlite_connection(dbapi_connection: Any, _connection_record: Any) -> None:
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()


def create_db_engine(sqlite_url: str) -> Engine:
    """Create SQLAlchemy engine with WAL mode and foreign keys enabled."""
    engine = create_engine(
        sqlite_url,
        connect_args={"check_same_thread": False},
        future=True,
    )
    event.listen(engine, "connect", _configure_sqlite_connection)
    return engine


def _reconcile_legacy_schema(engine: Engine) -> None:
    """Non-destructively add any missing columns/indexes if upgrading an older database."""
    add_columns: dict[str, list[tuple[str, str]]] = {
        "campaigns": [
            ("payout_mode", "VARCHAR(32) NOT NULL DEFAULT 'PER_REEL'"),
            ("count_partial_thousands", "BOOLEAN NOT NULL DEFAULT 1"),
            ("min_total_views", "INTEGER"),
            ("budget_cap", "FLOAT"),
            ("view_counting_mode", "VARCHAR(32) NOT NULL DEFAULT 'EXACT'"),
            ("view_step", "INTEGER"),
        ],
        "clippers": [
            ("auto_created", "BOOLEAN NOT NULL DEFAULT 0"),
        ],
        "clipper_accounts": [
            ("graph_connected", "BOOLEAN NOT NULL DEFAULT 0"),
            ("ig_user_id", "VARCHAR(64)"),
            ("owner_id", "VARCHAR(64)"),
            ("full_name", "VARCHAR(200)"),
            ("biography", "TEXT"),
            ("profile_pic_url", "TEXT"),
            ("followers_count", "INTEGER"),
            ("following_count", "INTEGER"),
            ("posts_count", "INTEGER"),
            ("is_verified", "BOOLEAN NOT NULL DEFAULT 0"),
            ("is_private", "BOOLEAN NOT NULL DEFAULT 0"),
            ("profile_fetched_at", "DATETIME"),
        ],
        "reels": [
            ("owner_id", "VARCHAR(64)"),
            ("fetch_state", "VARCHAR(32) NOT NULL DEFAULT 'done'"),
            ("last_checked_at", "DATETIME"),
            ("last_error", "TEXT"),
            ("last_error_code", "VARCHAR(64)"),
            ("needs_manual_check", "BOOLEAN NOT NULL DEFAULT 0"),
            ("owner_approved", "BOOLEAN NOT NULL DEFAULT 0"),
            ("deleted_at", "DATETIME"),
        ],
        "snapshots": [
            ("confidence", "VARCHAR(32) NOT NULL DEFAULT 'scraped'"),
        ],
    }
    with engine.begin() as conn:
        for table, cols in add_columns.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            if not existing:
                continue
            for col_name, col_ddl in cols:
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_ddl}"))
            if table == "reels":
                if "last_error_message" in existing:
                    conn.execute(
                        text("UPDATE reels SET last_error = COALESCE(last_error, last_error_message)")
                    )
                if "last_fetched_at" in existing:
                    conn.execute(
                        text("UPDATE reels SET last_checked_at = COALESCE(last_checked_at, last_fetched_at)")
                    )
            if table == "snapshots" and "confidence" not in existing:
                conn.execute(
                    text(
                        "UPDATE snapshots SET confidence = CASE "
                        "WHEN source_provider = 'manual' THEN 'manual' "
                        "WHEN source_provider = 'graph' THEN 'verified' "
                        "ELSE 'scraped' END"
                    )
                )

    # Run duplicate-clipper cleanup before enforcing unique indexes
    from sqlalchemy.orm import sessionmaker as _sm

    from cliptrack.services.migration_cleanup import run_cleanup_migration

    sess_factory = _sm(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with sess_factory() as sess:
        run_cleanup_migration(sess)
        sess.commit()

    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_clipper_accounts_username "
                "ON clipper_accounts (instagram_username)"
            )
        )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_clipper_accounts_owner_id "
                "ON clipper_accounts (owner_id) WHERE owner_id IS NOT NULL"
            )
        )
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_reels_deleted_at ON reels (deleted_at)")
        )
        conn.execute(
            text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        conn.execute(text("DELETE FROM alembic_version"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('0005_mobile_remote_access')"))


KNOWN_REVISIONS: frozenset[str] = frozenset(
    {
        "0001_initial",
        "0002_feature_pass",
        "0003_clipper_profile_and_trust",
        "0004_campaign_payout_and_counting",
        "0005_mobile_remote_access",
        "0006_account_stats",
    }
)


class NewerSchemaError(RuntimeError):
    """Raised when the database was created by a newer version of ClipTrack."""


def check_schema_not_newer(db_path: Path) -> None:
    """Refuse to open or modify a database whose alembic_version is unknown/newer."""
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
    except sqlite3.Error:
        return
    finally:
        conn.close()
    if row and row[0] and str(row[0]) not in KNOWN_REVISIONS:
        raise NewerSchemaError(
            "This data was created by a newer version, update ClipTrack."
        )


def restore_latest_pre_update_backup(db_path: Path, backups_dir: Path) -> Path | None:
    """Restore the most recent pre-update backup over db_path if present."""
    candidates = sorted(
        backups_dir.glob("pre-update-*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        return None
    src = candidates[0]
    src_conn = sqlite3.connect(str(src))
    dst_conn = sqlite3.connect(str(db_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return src


def _is_db_at_head(db_path: Path, head_rev: str = "0006_account_stats") -> bool:
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return False
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
        return bool(row and row[0] == head_rev)
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def run_migrations(db_path: Path, sqlite_url: str) -> None:
    """Run Alembic migrations up to head, skipping heavy Alembic import when already at head."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    check_schema_not_newer(db_path)
    if _is_db_at_head(db_path):
        return

    from alembic import command
    from alembic.config import Config as AlembicConfig

    alembic_dir = Path(__file__).resolve().parent / "alembic"
    alembic_ini = Path(__file__).resolve().parent / "alembic.ini"
    cfg = AlembicConfig(str(alembic_ini))
    cfg.set_main_option("path_separator", "os")
    cfg.set_main_option("script_location", str(alembic_dir))
    cfg.set_main_option("sqlalchemy.url", sqlite_url)

    try:
        command.upgrade(cfg, "head")
    except Exception as exc:
        logger.warning("Alembic upgrade failed (%s); falling back to metadata create_all + schema reconcile", exc)
        engine = create_db_engine(sqlite_url)
        Base.metadata.create_all(bind=engine)
        _reconcile_legacy_schema(engine)
        engine.dispose()


class Database:
    """Database session manager."""

    def __init__(self, sqlite_url: str, db_path: Path | None = None) -> None:
        self.sqlite_url = sqlite_url
        self.db_path = db_path
        if db_path is not None:
            run_migrations(db_path, sqlite_url)
        self.engine = create_db_engine(sqlite_url)
        if db_path is None:
            Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    @contextmanager
    def session(self) -> Generator[Session, None, None]:
        """Provide a transactional SQLAlchemy session."""
        sess = self.SessionLocal()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    def close(self) -> None:
        self.engine.dispose()
