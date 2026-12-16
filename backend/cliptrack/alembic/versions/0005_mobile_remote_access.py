"""Mobile remote access tables (paired_devices, pairing_codes, remote_audit_log, device_alert_cursor).

Revision ID: 0005_mobile_remote_access
Revises: 0004_campaign_payout_and_counting
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_mobile_remote_access"
down_revision = "0004_campaign_payout_and_counting"
branch_labels = None
depends_on = None


def _table_names() -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {str(t) for t in insp.get_table_names()}


def upgrade() -> None:
    tables = _table_names()

    if "paired_devices" not in tables:
        op.create_table(
            "paired_devices",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("scope", sa.String(length=16), nullable=False, server_default="full"),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("token_prefix", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_paired_devices_token_hash", "paired_devices", ["token_hash"], unique=True)

    if "pairing_codes" not in tables:
        op.create_table(
            "pairing_codes",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("code_hash", sa.String(length=64), nullable=False),
            sa.Column("scope", sa.String(length=16), nullable=False, server_default="full"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_pairing_codes_code_hash", "pairing_codes", ["code_hash"], unique=True)

    if "remote_audit_log" not in tables:
        op.create_table(
            "remote_audit_log",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "device_id",
                sa.Integer(),
                sa.ForeignKey("paired_devices.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("device_name", sa.String(length=120), nullable=True),
            sa.Column("action", sa.String(length=64), nullable=False),
            sa.Column("detail", sa.Text(), nullable=True),
            sa.Column("client_ip", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_remote_audit_log_created_at", "remote_audit_log", ["created_at"])

    if "device_alert_cursor" not in tables:
        op.create_table(
            "device_alert_cursor",
            sa.Column(
                "device_id",
                sa.Integer(),
                sa.ForeignKey("paired_devices.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("last_alert_id", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    tables = _table_names()
    if "device_alert_cursor" in tables:
        op.drop_table("device_alert_cursor")
    if "remote_audit_log" in tables:
        op.drop_index("ix_remote_audit_log_created_at", table_name="remote_audit_log")
        op.drop_table("remote_audit_log")
    if "pairing_codes" in tables:
        op.drop_index("ix_pairing_codes_code_hash", table_name="pairing_codes")
        op.drop_table("pairing_codes")
    if "paired_devices" in tables:
        op.drop_index("ix_paired_devices_token_hash", table_name="paired_devices")
        op.drop_table("paired_devices")
