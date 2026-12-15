"""Clipper Instagram profile metadata columns for followers, posts, bio, avatar, and trust scoring.

Revision ID: 0003_clipper_profile_and_trust
Revises: 0002_feature_pass
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_clipper_profile_and_trust"
down_revision = "0002_feature_pass"
branch_labels = None
depends_on = None


def _col_names(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(c["name"]) for c in insp.get_columns(table)}


def upgrade() -> None:
    cols = _col_names("clipper_accounts")
    additions: list[tuple[str, sa.Column[object]]] = [
        ("full_name", sa.Column("full_name", sa.String(length=200), nullable=True)),
        ("biography", sa.Column("biography", sa.Text(), nullable=True)),
        ("profile_pic_url", sa.Column("profile_pic_url", sa.Text(), nullable=True)),
        ("followers_count", sa.Column("followers_count", sa.Integer(), nullable=True)),
        ("following_count", sa.Column("following_count", sa.Integer(), nullable=True)),
        ("posts_count", sa.Column("posts_count", sa.Integer(), nullable=True)),
        (
            "is_verified",
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        ),
        (
            "is_private",
            sa.Column("is_private", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        ),
        ("profile_fetched_at", sa.Column("profile_fetched_at", sa.DateTime(timezone=True), nullable=True)),
    ]
    with op.batch_alter_table("clipper_accounts") as batch_op:
        for name, col in additions:
            if name not in cols:
                batch_op.add_column(col)


def downgrade() -> None:
    cols = _col_names("clipper_accounts")
    drop_names = [
        "profile_fetched_at",
        "is_private",
        "is_verified",
        "posts_count",
        "following_count",
        "followers_count",
        "profile_pic_url",
        "biography",
        "full_name",
    ]
    with op.batch_alter_table("clipper_accounts") as batch_op:
        for name in drop_names:
            if name in cols:
                batch_op.drop_column(name)
