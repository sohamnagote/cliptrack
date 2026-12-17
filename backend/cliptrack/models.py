"""SQLAlchemy 2.0 ORM models for ClipTrack."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class CountMode(StrEnum):
    POSTED = "POSTED"
    SINCE_SUBMISSION = "SINCE_SUBMISSION"


class PayoutMode(StrEnum):
    PER_REEL = "PER_REEL"
    CAMPAIGN_TOTAL = "CAMPAIGN_TOTAL"


class ViewCountingMode(StrEnum):
    EXACT = "EXACT"
    STEP = "STEP"
    TIERS = "TIERS"


class CampaignStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class ReelStatus(StrEnum):
    QUEUED = "queued"
    ACTIVE = "active"
    NEEDS_OWNER = "needs_owner"
    FINAL = "final"
    UNAVAILABLE = "unavailable"
    FLAGGED = "flagged"


class FetchState(StrEnum):
    QUEUED = "queued"
    FETCHING = "fetching"
    DONE = "done"
    FAILED = "failed"


class ConfidenceLevel(StrEnum):
    VERIFIED = "verified"
    SCRAPED = "scraped"
    MANUAL = "manual"


class FlagType(StrEnum):
    OWNER_MISMATCH = "OWNER_MISMATCH"
    OWNER_CHANGED = "OWNER_CHANGED"
    DUPLICATE = "DUPLICATE"
    VIEW_DROP = "VIEW_DROP"
    FRAUD_SPIKE = "FRAUD_SPIKE"
    FRAUD_RATIO_OUTLIER = "FRAUD_RATIO_OUTLIER"
    CROSS_CHECK_DIVERGENCE = "CROSS_CHECK_DIVERGENCE"


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cpm_rate: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    min_views_for_payout: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_payout_per_reel: Mapped[float | None] = mapped_column(Float, nullable=True)
    count_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default=CountMode.POSTED.value
    )
    payout_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default=PayoutMode.PER_REEL.value
    )
    count_partial_thousands: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    min_total_views: Mapped[int | None] = mapped_column(Integer, nullable=True)
    budget_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    view_counting_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ViewCountingMode.EXACT.value
    )
    view_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=CampaignStatus.ACTIVE.value
    )
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="USD")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    reels: Mapped[list[Reel]] = relationship(back_populates="campaign", cascade="all, delete-orphan")
    view_tiers: Mapped[list[CampaignViewTier]] = relationship(
        back_populates="campaign",
        cascade="all, delete-orphan",
        order_by="CampaignViewTier.from_views.asc()",
    )
    settings_history: Mapped[list[CampaignSettingsHistory]] = relationship(
        back_populates="campaign",
        cascade="all, delete-orphan",
        order_by="CampaignSettingsHistory.changed_at.desc()",
    )


class CampaignViewTier(Base):
    """Custom threshold tiers mapping from_views -> counted_views for TIERS counting mode."""

    __tablename__ = "campaign_view_tiers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_views: Mapped[int] = mapped_column(Integer, nullable=False)
    counted_views: Mapped[int] = mapped_column(Integer, nullable=False)

    campaign: Mapped[Campaign] = relationship(back_populates="view_tiers")


class CampaignSettingsHistory(Base):
    """Audit log of payout-affecting changes to campaign configuration."""

    __tablename__ = "campaign_settings_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False, index=True
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    old_values: Mapped[str] = mapped_column(Text, nullable=False)
    new_values: Mapped[str] = mapped_column(Text, nullable=False)

    campaign: Mapped[Campaign] = relationship(back_populates="settings_history")


class Clipper(Base):
    __tablename__ = "clippers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    custom_cpm_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    auto_created: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    accounts: Mapped[list[ClipperAccount]] = relationship(
        back_populates="clipper", cascade="all, delete-orphan"
    )
    reels: Mapped[list[Reel]] = relationship(back_populates="clipper")


class ClipperAccount(Base):
    __tablename__ = "clipper_accounts"
    __table_args__ = (
        UniqueConstraint("instagram_username", name="uq_clipper_accounts_username"),
        Index(
            "uq_clipper_accounts_owner_id",
            "owner_id",
            unique=True,
            sqlite_where=text("owner_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    clipper_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("clippers.id", ondelete="CASCADE"), nullable=False
    )
    instagram_username: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    owner_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    graph_connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ig_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    biography: Mapped[str | None] = mapped_column(Text, nullable=True)
    profile_pic_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    followers_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    following_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    posts_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    profile_fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_profile_error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_profile_error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    clipper: Mapped[Clipper] = relationship(back_populates="accounts")
    stats: Mapped[list[AccountStat]] = relationship(
        back_populates="account", cascade="all, delete-orphan", order_by="AccountStat.captured_at"
    )


class AccountStat(Base):
    """Append-only follower/profile snapshot history per Instagram account."""

    __tablename__ = "account_stats"
    __table_args__ = (
        Index("ix_account_stats_account_captured", "account_id", "captured_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("clipper_accounts.id", ondelete="CASCADE"), nullable=False
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    followers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    following: Mapped[int | None] = mapped_column(Integer, nullable=True)
    posts_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="session")
    confidence: Mapped[str] = mapped_column(String(16), nullable=False, default="scraped")
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)

    account: Mapped[ClipperAccount] = relationship(back_populates="stats")


class Reel(Base):
    __tablename__ = "reels"
    __table_args__ = (
        Index("ix_reels_campaign_clipper", "campaign_id", "clipper_id"),
        Index("ix_reels_deleted_at", "deleted_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shortcode: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    campaign_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False
    )
    clipper_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("clippers.id", ondelete="SET NULL"), nullable=True
    )
    owner_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ReelStatus.ACTIVE.value, index=True
    )
    fetch_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=FetchState.DONE.value
    )
    tracking_ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    needs_manual_check: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    owner_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    campaign: Mapped[Campaign] = relationship(back_populates="reels")
    clipper: Mapped[Clipper | None] = relationship(back_populates="reels")
    snapshots: Mapped[list[Snapshot]] = relationship(
        back_populates="reel",
        cascade="all, delete-orphan",
        order_by="Snapshot.captured_at.asc()",
    )
    flags: Mapped[list[Flag]] = relationship(
        back_populates="reel",
        cascade="all, delete-orphan",
        order_by="Flag.created_at.desc()",
    )


class Snapshot(Base):
    """Append-only metric snapshot. Never updated or deleted in normal operation."""

    __tablename__ = "snapshots"
    __table_args__ = (Index("ix_snapshots_reel_captured", "reel_id", "captured_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reel_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reels.id", ondelete="CASCADE"), nullable=False
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    views: Mapped[int] = mapped_column(Integer, nullable=False)
    likes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comments: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_provider: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), nullable=False)

    reel: Mapped[Reel] = relationship(back_populates="snapshots")
    metrics: Mapped[list[SnapshotMetric]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )


class SnapshotMetric(Base):
    __tablename__ = "snapshot_metrics"
    __table_args__ = (Index("ix_snapshot_metrics_snapshot", "snapshot_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("snapshots.id", ondelete="CASCADE"), nullable=False
    )
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)

    snapshot: Mapped[Snapshot] = relationship(back_populates="metrics")


class Flag(Base):
    __tablename__ = "flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reel_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    reel: Mapped[Reel] = relationship(back_populates="flags")


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class PairedDevice(Base):
    """Paired mobile companion device registered via one-time pairing code."""

    __tablename__ = "paired_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="full")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PairingCode(Base):
    """Short-lived one-time pairing code for mobile onboarding."""

    __tablename__ = "pairing_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="full")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RemoteAuditLog(Base):
    """Audit trail of remote companion API calls and pairing/revocation events."""

    __tablename__ = "remote_audit_log"
    __table_args__ = (Index("ix_remote_audit_log_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("paired_devices.id", ondelete="SET NULL"), nullable=True
    )
    device_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class DeviceAlertCursor(Base):
    """Per-device watermark tracking acknowledged remote notification alert IDs."""

    __tablename__ = "device_alert_cursor"

    device_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("paired_devices.id", ondelete="CASCADE"), primary_key=True
    )
    last_alert_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
