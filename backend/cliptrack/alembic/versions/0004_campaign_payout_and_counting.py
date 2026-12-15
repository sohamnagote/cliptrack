"""Campaign payout modes, view counting rules, view tiers, and audit history.

Revision ID: 0004_campaign_payout_and_counting
Revises: 0003_clipper_profile_and_trust
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_campaign_payout_and_counting"
down_revision = "0003_clipper_profile_and_trust"
branch_labels = None
depends_on = None


def _col_names(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(c["name"]) for c in insp.get_columns(table)}


def _table_names() -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(t) for t in insp.get_table_names()}


def upgrade() -> None:
    cols = _col_names("campaigns")
    additions: list[tuple[str, sa.Column[object]]] = [
        (
            "payout_mode",
            sa.Column("payout_mode", sa.String(length=32), nullable=False, server_default="PER_REEL"),
        ),
        (
            "count_partial_thousands",
            sa.Column("count_partial_thousands", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        ),
        ("min_total_views", sa.Column("min_total_views", sa.Integer(), nullable=True)),
        ("budget_cap", sa.Column("budget_cap", sa.Float(), nullable=True)),
        (
            "view_counting_mode",
            sa.Column("view_counting_mode", sa.String(length=32), nullable=False, server_default="EXACT"),
        ),
        ("view_step", sa.Column("view_step", sa.Integer(), nullable=True)),
    ]
    with op.batch_alter_table("campaigns") as batch_op:
        for name, col in additions:
            if name not in cols:
                batch_op.add_column(col)

    tables = _table_names()
    if "campaign_view_tiers" not in tables:
        op.create_table(
            "campaign_view_tiers",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False),
            sa.Column("from_views", sa.Integer(), nullable=False),
            sa.Column("counted_views", sa.Integer(), nullable=False),
        )
        op.create_index("ix_campaign_view_tiers_campaign_id", "campaign_view_tiers", ["campaign_id"])

    if "campaign_settings_history" not in tables:
        op.create_table(
            "campaign_settings_history",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False),
            sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("old_values", sa.Text(), nullable=False),
            sa.Column("new_values", sa.Text(), nullable=False),
        )
        op.create_index("ix_campaign_settings_history_campaign_id", "campaign_settings_history", ["campaign_id"])


def downgrade() -> None:
    tables = _table_names()
    if "campaign_settings_history" in tables:
        op.drop_index("ix_campaign_settings_history_campaign_id", table_name="campaign_settings_history")
        op.drop_table("campaign_settings_history")
    if "campaign_view_tiers" in tables:
        op.drop_index("ix_campaign_view_tiers_campaign_id", table_name="campaign_view_tiers")
        op.drop_table("campaign_view_tiers")

    cols = _col_names("campaigns")
    drop_names = [
        "view_step",
        "view_counting_mode",
        "budget_cap",
        "min_total_views",
        "count_partial_thousands",
        "payout_mode",
    ]
    with op.batch_alter_table("campaigns") as batch_op:
        for name in drop_names:
            if name in cols:
                batch_op.drop_column(name)
