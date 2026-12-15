"""Feature pass schema: auto_created clippers, unique owner_id/username, soft delete, fetch_state.

Revision ID: 0002_feature_pass
Revises: 0001_initial
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_feature_pass"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _col_names(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(c["name"]) for c in insp.get_columns(table)}


def _idx_names(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(i["name"]) for i in insp.get_indexes(table)}


def upgrade() -> None:
    if "auto_created" not in _col_names("clippers"):
        op.add_column(
            "clippers",
            sa.Column("auto_created", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        )

    ca_cols = _col_names("clipper_accounts")
    if "owner_id" not in ca_cols:
        op.add_column(
            "clipper_accounts",
            sa.Column("owner_id", sa.String(length=64), nullable=True),
        )

    if "uq_clipper_accounts_username" not in _idx_names("clipper_accounts"):
        with op.batch_alter_table("clipper_accounts") as batch_op:
            batch_op.create_unique_constraint("uq_clipper_accounts_username", ["instagram_username"])
    if "uq_clipper_accounts_owner_id" not in _idx_names("clipper_accounts"):
        op.create_index(
            "uq_clipper_accounts_owner_id",
            "clipper_accounts",
            ["owner_id"],
            unique=True,
            sqlite_where=sa.text("owner_id IS NOT NULL"),
        )

    reel_cols = _col_names("reels")
    with op.batch_alter_table("reels") as batch_op:
        batch_op.alter_column("clipper_id", existing_type=sa.Integer(), nullable=True)
        if "owner_id" not in reel_cols:
            batch_op.add_column(sa.Column("owner_id", sa.String(length=64), nullable=True))
        if "fetch_state" not in reel_cols:
            batch_op.add_column(
                sa.Column("fetch_state", sa.String(length=32), nullable=False, server_default="done")
            )
        if "deleted_at" not in reel_cols:
            batch_op.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))

    if "ix_reels_deleted_at" not in _idx_names("reels"):
        op.create_index("ix_reels_deleted_at", "reels", ["deleted_at"])


def downgrade() -> None:
    op.drop_index("ix_reels_deleted_at", table_name="reels")
    with op.batch_alter_table("reels") as batch_op:
        batch_op.drop_column("deleted_at")
        batch_op.drop_column("fetch_state")
        batch_op.drop_column("owner_id")
        batch_op.alter_column("clipper_id", existing_type=sa.Integer(), nullable=False)

    op.drop_index("uq_clipper_accounts_owner_id", table_name="clipper_accounts")
    with op.batch_alter_table("clipper_accounts") as batch_op:
        batch_op.drop_constraint("uq_clipper_accounts_username", type_="unique")
    op.drop_column("clipper_accounts", "owner_id")
    op.drop_column("clippers", "auto_created")
