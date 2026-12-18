"""Pydantic v2 API request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ViewTierSchema(BaseModel):
    from_views: int = Field(ge=0)
    counted_views: int = Field(ge=0)


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    cpm_rate: float = Field(gt=0.0)
    min_views_for_payout: int = Field(default=0, ge=0)
    max_payout_per_reel: float | None = Field(default=None, gt=0.0)
    count_mode: Literal["POSTED", "SINCE_SUBMISSION"] = "POSTED"
    payout_mode: Literal["PER_REEL", "CAMPAIGN_TOTAL"] = "PER_REEL"
    count_partial_thousands: bool = True
    min_total_views: int | None = Field(default=None, gt=0)
    budget_cap: float | None = Field(default=None, gt=0.0)
    view_counting_mode: Literal["EXACT", "STEP", "TIERS"] = "EXACT"
    view_step: int | None = Field(default=None, gt=0)
    view_tiers: list[ViewTierSchema] = Field(default_factory=list)
    start_date: datetime
    end_date: datetime | None = None
    status: Literal["active", "paused", "completed"] = "active"
    currency: str = Field(default="USD", min_length=1, max_length=10)


class CampaignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    cpm_rate: float | None = Field(default=None, gt=0.0)
    min_views_for_payout: int | None = Field(default=None, ge=0)
    max_payout_per_reel: float | None = Field(default=None, gt=0.0)
    clear_max_payout: bool = False
    count_mode: Literal["POSTED", "SINCE_SUBMISSION"] | None = None
    payout_mode: Literal["PER_REEL", "CAMPAIGN_TOTAL"] | None = None
    count_partial_thousands: bool | None = None
    min_total_views: int | None = Field(default=None, gt=0)
    clear_min_total_views: bool = False
    budget_cap: float | None = Field(default=None, gt=0.0)
    clear_budget_cap: bool = False
    view_counting_mode: Literal["EXACT", "STEP", "TIERS"] | None = None
    view_step: int | None = Field(default=None, gt=0)
    clear_view_step: bool = False
    view_tiers: list[ViewTierSchema] | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None
    clear_end_date: bool = False
    status: Literal["active", "paused", "completed"] | None = None
    currency: str | None = Field(default=None, min_length=1, max_length=10)


class ClipperCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    notes: str = ""
    custom_cpm_rate: float | None = Field(default=None, ge=0.0)
    instagram_usernames: list[str] = Field(default_factory=list)


class ClipperUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = None
    custom_cpm_rate: float | None = Field(default=None, ge=0.0)
    clear_custom_cpm_rate: bool = False
    instagram_usernames: list[str] | None = None


class ReelsSubmitRequest(BaseModel):
    links_text: str = Field(min_length=1)
    campaign_id: int
    clipper_id: int | None = None
    fetch_immediately: bool = True


class BulkReelIdsRequest(BaseModel):
    reel_ids: list[int] = Field(min_length=1)


class BulkReassignRequest(BaseModel):
    reel_ids: list[int] = Field(min_length=1)
    clipper_id: int | None = None


class BulkClipperDeleteRequest(BaseModel):
    clipper_ids: list[int] = Field(min_length=1)
    delete_reels: bool = False


class ManualSnapshotRequest(BaseModel):
    views: int = Field(ge=0)
    likes: int | None = Field(default=None, ge=0)
    comments: int | None = Field(default=None, ge=0)
    captured_at: datetime | None = None


class BulkManualRequest(BaseModel):
    raw_text: str = Field(min_length=1)
    campaign_id: int | None = None
    clipper_id: int | None = None


class CrossCheckRequest(BaseModel):
    provider_a: Literal["session", "ytdlp", "graph"]
    provider_b: Literal["session", "ytdlp", "graph"]


class ProviderTestRequest(BaseModel):
    provider: Literal["session", "ytdlp", "graph"]
    test_url: str = "https://www.instagram.com/reel/Chunk8-jurw/"
    clipper_id: int | None = None


class MetaCredentialsRequest(BaseModel):
    app_id: str = Field(min_length=1)
    app_secret: str = Field(min_length=1)


class SettingsUpdateRequest(BaseModel):
    timezone: str | None = None
    currency: str | None = None
    theme: Literal["dark", "light"] | None = None
    tracking_days: int | None = Field(default=None, ge=1, le=365)
    refresh_young_hours: float | None = Field(default=None, ge=0.5, le=48.0)
    refresh_mid_hours: float | None = Field(default=None, ge=1.0, le=72.0)
    refresh_old_hours: float | None = Field(default=None, ge=1.0, le=168.0)
    unavailable_days: int | None = Field(default=None, ge=1, le=30)
    min_delay_sec: float | None = Field(default=None, ge=1.0, le=120.0)
    max_delay_sec: float | None = Field(default=None, ge=1.0, le=180.0)
    max_per_hour: int | None = Field(default=None, ge=1, le=500)
    max_per_day: int | None = Field(default=None, ge=1, le=5000)
    pause_on_block_minutes: int | None = Field(default=None, ge=5, le=1440)
    provider_order: list[Literal["session", "ytdlp", "graph"]] | None = None
    start_with_windows: bool | None = None
    tracking_paused: bool | None = None
    auto_create_clippers: bool | None = None
    copy_format: Literal["blank_line", "no_gap", "numbered"] | None = None


class CopyLinksRequest(BaseModel):
    reel_ids: list[int] = Field(default_factory=list)
    select_all_matching: bool = False
    range_expr: str = "7D"
    campaign_id: int | None = None
    clipper_id: int | None = None
    status: str | None = None
    needs_manual_only: bool = False
    verified_only: bool = False
    format: Literal["blank_line", "no_gap", "numbered"] = "blank_line"


class TimeParseRequest(BaseModel):
    expr: str = Field(min_length=1)
    campaign_id: int | None = None
