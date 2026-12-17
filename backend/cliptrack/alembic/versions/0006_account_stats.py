"""Append-only account_stats table and clipper_accounts error metadata.

Revision ID: 0006_account_stats
Revises: 0005_mobile_remote_access
Create Date: 2026-12-17
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

logger = logging.getLogger(__name__)

revision = "0006_account_stats"
down_revision = "0005_mobile_remote_access"
branch_labels = None
depends_on = None


def _table_names() -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(t) for t in insp.get_table_names()}


def _column_names(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(c["name"]) for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    tables = _table_names()

    if "clipper_accounts" in tables:
        cols = _column_names("clipper_accounts")
        if "last_profile_error_code" not in cols:
            op.add_column("clipper_accounts", sa.Column("last_profile_error_code", sa.String(32), nullable=True))
        if "last_profile_error" not in cols:
            op.add_column("clipper_accounts", sa.Column("last_profile_error", sa.String(500), nullable=True))

        # Remove bogus 0 follower counts that have no fetched timestamp
        res = bind.execute(
            sa.text(
                "UPDATE clipper_accounts SET followers_count = NULL "
                "WHERE followers_count = 0 AND profile_fetched_at IS NULL"
            )
        )
        if res.rowcount:
            logger.info("Migration 0006: cleared %s bogus followers_count=0 rows.", res.rowcount)

    if "account_stats" not in tables:
        op.create_table(
            "account_stats",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "account_id",
                sa.Integer(),
                sa.ForeignKey("clipper_accounts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("followers", sa.Integer(), nullable=True),
            sa.Column("following", sa.Integer(), nullable=True),
            sa.Column("posts_count", sa.Integer(), nullable=True),
            sa.Column("source_provider", sa.String(32), nullable=False, server_default="session"),
            sa.Column("confidence", sa.String(16), nullable=False, server_default="scraped"),
            sa.Column("error_code", sa.String(32), nullable=True),
            sa.Column("error_message", sa.String(500), nullable=True),
        )
        op.create_index("ix_account_stats_account_captured", "account_stats", ["account_id", "captured_at"])

        # Backfill from existing clipper_accounts with real non-null followers
        rows = bind.execute(
            sa.text(
                "SELECT id, followers_count, following_count, posts_count, profile_fetched_at, graph_connected "
                "FROM clipper_accounts WHERE followers_count IS NOT NULL AND followers_count > 0"
            )
        ).fetchall()
        now_iso = datetime.now(UTC).isoformat()
        for row in rows:
            acc_id, fol, flg, posts, fetched_at, graph_conn = row
            bind.execute(
                sa.text(
                    "INSERT INTO account_stats "
                    "(account_id, captured_at, followers, following, posts_count, source_provider, confidence) "
                    "VALUES (:aid, :cat, :fol, :flg, :posts, :prov, :conf)"
                ),
                {
                    "aid": acc_id,
                    "cat": fetched_at or now_iso,
                    "fol": fol,
                    "flg": flg,
                    "posts": posts,
                    "prov": "graph" if graph_conn else "session",
                    "conf": "scraped",  # Backfilled values marked unverified until freshly confirmed
                },
            )


def downgrade() -> None:
    tables = _table_names()
    if "account_stats" in tables:
        op.drop_index("ix_account_stats_account_captured", table_name="account_stats")
        op.drop_table("account_stats")
