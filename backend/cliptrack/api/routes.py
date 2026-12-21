"""REST API routes for ClipTrack."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import shutil
import webbrowser
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload, selectinload

from cliptrack.api.deps import AppRuntime, get_runtime, require_launch_token
from cliptrack.core.analytics import (
    ReelCalcInput,
    ReelMetrics,
    SnapshotPoint,
    compute_clipper_trust_score,
    compute_daily_series,
    compute_reel_metrics,
    compute_reel_trust_score,
    generate_plain_insights,
    normalize_reel_engagement,
)
from cliptrack.core.payouts import (
    CampaignPayoutConfig,
    CampaignPayoutResult,
    PayoutOptions,
    ReelPayoutInput,
    ReelPayoutResult,
    ViewTierRule,
    cents_to_amount,
    compute_campaign_payout,
    validate_view_tiers,
)
from cliptrack.core.queue import estimate_full_cycle_minutes
from cliptrack.core.time_parser import TimeWindow, parse_time_range
from cliptrack.core.urls import canonical_reel_url, format_reel_links, normalize_instagram_url
from cliptrack.models import (
    AccountStat,
    Campaign,
    CampaignSettingsHistory,
    CampaignViewTier,
    Clipper,
    ClipperAccount,
    FetchState,
    Flag,
    FlagType,
    Reel,
    ReelStatus,
    Snapshot,
)
from cliptrack.providers.base import ProviderError
from cliptrack.providers.manual_provider import ManualProvider
from cliptrack.schemas import (
    BulkClipperDeleteRequest,
    BulkManualRequest,
    BulkReassignRequest,
    BulkReelIdsRequest,
    CampaignCreate,
    CampaignUpdate,
    ClipperCreate,
    ClipperUpdate,
    CopyLinksRequest,
    CrossCheckRequest,
    ManualSnapshotRequest,
    MetaCredentialsRequest,
    ProviderTestRequest,
    ReelsSubmitRequest,
    SettingsUpdateRequest,
    TimeParseRequest,
)
from cliptrack.secrets_store import KEY_META_APP_ID, KEY_META_APP_SECRET
from cliptrack.services.backup import (
    create_sqlite_backup,
    list_backups,
    validate_and_restore_sqlite,
)
from cliptrack.services.demo_seed import load_demo_data
from cliptrack.services.startup import is_start_with_windows_enabled, set_start_with_windows
from cliptrack.services.tracking import (
    apply_profile_to_account,
    ingest_fetch_result,
    load_settings,
    rate_config_from_settings,
    record_profile_failure,
    save_settings,
    submit_reels_batch,
)

api_router = APIRouter(prefix="/api", dependencies=[Depends(require_launch_token)])
public_router = APIRouter()


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _to_calc_inputs(reels: list[Reel]) -> list[ReelCalcInput]:
    out: list[ReelCalcInput] = []
    for r in reels:
        if r.deleted_at is not None:
            continue
        rate = (
            r.clipper.custom_cpm_rate
            if r.clipper is not None and r.clipper.custom_cpm_rate is not None
            else r.campaign.cpm_rate
        )
        has_mismatch = any(
            f.type == FlagType.OWNER_MISMATCH.value and not f.resolved for f in r.flags
        )
        snaps = tuple(
            SnapshotPoint(
                captured_at=_ensure_utc(s.captured_at) or datetime.now(UTC),
                views=s.views,
                likes=s.likes,
                comments=s.comments,
                source_provider=s.source_provider,
                confidence=s.confidence,
            )
            for s in r.snapshots
        )
        out.append(
            ReelCalcInput(
                reel_id=r.id,
                shortcode=r.shortcode,
                clipper_id=r.clipper_id,
                clipper_name=r.clipper.display_name if r.clipper is not None else "Unassigned",
                campaign_id=r.campaign_id,
                campaign_name=r.campaign.name,
                cpm_rate=rate,
                min_views_for_payout=r.campaign.min_views_for_payout,
                max_payout_per_reel=r.campaign.max_payout_per_reel,
                count_mode=r.campaign.count_mode,
                posted_at=_ensure_utc(r.posted_at),
                submitted_at=_ensure_utc(r.submitted_at) or datetime.now(UTC),
                status=r.status,
                owner_username=r.owner_username,
                owner_approved=r.owner_approved,
                has_unresolved_owner_mismatch=has_mismatch,
                snapshots=snaps,
            )
        )
    return out


def _campaign_to_payout_config(camp: Campaign) -> CampaignPayoutConfig:
    tiers = tuple(
        ViewTierRule(from_views=t.from_views, counted_views=t.counted_views)
        for t in sorted(camp.view_tiers, key=lambda item: item.from_views)
    )
    return CampaignPayoutConfig(
        campaign_id=camp.id,
        campaign_name=camp.name,
        currency=camp.currency,
        cpm_rate=camp.cpm_rate,
        payout_mode=camp.payout_mode,
        count_mode=camp.count_mode,
        min_views_for_payout=camp.min_views_for_payout,
        max_payout_per_reel=camp.max_payout_per_reel,
        count_partial_thousands=bool(camp.count_partial_thousands),
        min_total_views=camp.min_total_views,
        budget_cap=camp.budget_cap,
        view_counting_mode=camp.view_counting_mode,
        view_step=camp.view_step,
        view_tiers=tiers,
    )


def _reels_to_payout_inputs(reels: list[Reel]) -> list[ReelPayoutInput]:
    out: list[ReelPayoutInput] = []
    for r in reels:
        if r.deleted_at is not None:
            continue
        has_mismatch = any(
            f.type == FlagType.OWNER_MISMATCH.value and not f.resolved for f in r.flags
        )
        has_dup = any(
            f.type == FlagType.DUPLICATE.value and not f.resolved for f in r.flags
        )
        snaps = tuple(
            SnapshotPoint(
                captured_at=_ensure_utc(s.captured_at) or datetime.now(UTC),
                views=s.views,
                likes=s.likes,
                comments=s.comments,
                source_provider=s.source_provider,
                confidence=s.confidence,
            )
            for s in r.snapshots
        )
        out.append(
            ReelPayoutInput(
                reel_id=r.id,
                shortcode=r.shortcode,
                clipper_id=r.clipper_id,
                clipper_name=r.clipper.display_name if r.clipper is not None else "Unassigned",
                clipper_custom_cpm_rate=r.clipper.custom_cpm_rate if r.clipper is not None else None,
                posted_at_utc=_ensure_utc(r.posted_at),
                submitted_at_utc=_ensure_utc(r.submitted_at) or datetime.now(UTC),
                status=r.status,
                owner_approved=r.owner_approved,
                has_unresolved_owner_mismatch=has_mismatch,
                has_unresolved_duplicate=has_dup,
                snapshots=snaps,
                deleted=r.deleted_at is not None,
            )
        )
    return out


def _compute_all_campaign_payouts(
    sess: Any,
    *,
    range_expr: str,
    tz_name: str,
    verified_only: bool = False,
    campaign_id: int | None = None,
) -> tuple[dict[int, CampaignPayoutResult], dict[int, ReelPayoutResult]]:
    camp_stmt = select(Campaign).options(joinedload(Campaign.view_tiers))
    if campaign_id is not None:
        camp_stmt = camp_stmt.where(Campaign.id == campaign_id)
    campaigns = list(sess.scalars(camp_stmt).unique().all())

    reel_stmt = (
        select(Reel)
        .options(
            joinedload(Reel.campaign),
            joinedload(Reel.clipper),
            selectinload(Reel.snapshots),
            selectinload(Reel.flags),
        )
        .where(Reel.deleted_at.is_(None))
    )
    if campaign_id is not None:
        reel_stmt = reel_stmt.where(Reel.campaign_id == campaign_id)
    all_reels = list(sess.scalars(reel_stmt).unique().all())

    reels_by_camp: dict[int, list[Reel]] = {}
    for r in all_reels:
        reels_by_camp.setdefault(r.campaign_id, []).append(r)

    camp_results: dict[int, CampaignPayoutResult] = {}
    reel_results: dict[int, ReelPayoutResult] = {}
    opts = PayoutOptions(verified_only=verified_only)
    for camp in campaigns:
        win = _resolve_window(sess, range_expr, tz_name, campaign_id=camp.id)
        cfg = _campaign_to_payout_config(camp)
        inputs = _reels_to_payout_inputs(reels_by_camp.get(camp.id, []))
        res = compute_campaign_payout(cfg, inputs, win, opts)
        camp_results[camp.id] = res
        reel_results.update(res.reel_by_id)
    return camp_results, reel_results


def _serialize_campaign_summary(camp: Campaign) -> dict[str, Any]:
    return {
        "id": camp.id,
        "name": camp.name,
        "cpm_rate": camp.cpm_rate,
        "min_views_for_payout": camp.min_views_for_payout,
        "max_payout_per_reel": camp.max_payout_per_reel,
        "count_mode": camp.count_mode,
        "payout_mode": camp.payout_mode,
        "count_partial_thousands": bool(camp.count_partial_thousands),
        "min_total_views": camp.min_total_views,
        "budget_cap": camp.budget_cap,
        "view_counting_mode": camp.view_counting_mode,
        "view_step": camp.view_step,
        "view_tiers": [
            {"from_views": t.from_views, "counted_views": t.counted_views}
            for t in sorted(camp.view_tiers, key=lambda x: x.from_views)
        ],
        "start_date": _ensure_utc(camp.start_date).isoformat() if camp.start_date else None,
        "end_date": _ensure_utc(camp.end_date).isoformat() if camp.end_date else None,
        "status": camp.status,
        "currency": camp.currency,
    }


def _serialize_payout_result(res: CampaignPayoutResult) -> dict[str, Any]:
    return {
        "campaign_id": res.campaign_id,
        "campaign_name": res.campaign_name,
        "currency": res.currency,
        "payout_mode": res.payout_mode,
        "view_counting_mode": res.view_counting_mode,
        "window_label": res.window_label,
        "cpm_rate": res.cpm_rate,
        "count_partial_thousands": res.count_partial_thousands,
        "min_views_per_reel": res.min_views_per_reel,
        "min_total_views": res.min_total_views,
        "budget_cap": res.budget_cap,
        "total_raw_views": res.total_raw_views,
        "total_counted_views": res.total_counted_views,
        "billable_views": res.billable_views,
        "raw_calculated_owed": cents_to_amount(res.raw_calculated_cents),
        "total_owed": res.total_owed,
        "total_owed_cents": res.total_owed_cents,
        "min_total_reached": res.min_total_reached,
        "views_left_to_unlock": res.views_left_to_unlock,
        "budget_cap_reached": res.budget_cap_reached,
        "uses_custom_rates": res.uses_custom_rates,
        "formula_text": res.formula_text,
        "clipper_shares": [
            {
                "clipper_id": sh.clipper_id,
                "clipper_name": sh.clipper_name,
                "cpm_rate": sh.cpm_rate,
                "uses_custom_rate": sh.uses_custom_rate,
                "reel_count": sh.reel_count,
                "eligible_reels": sh.eligible_reels,
                "excluded_reels": sh.excluded_reels,
                "raw_views": sh.raw_views,
                "counted_views": sh.counted_views,
                "verified_views": sh.verified_views,
                "scraped_views": sh.scraped_views,
                "manual_views": sh.manual_views,
                "share_percent": sh.share_percent,
                "payout": sh.payout,
                "payout_cents": sh.payout_cents,
            }
            for sh in res.clipper_shares
        ],
    }


def _resolve_window(
    sess: Any,
    range_expr: str,
    tz_name: str,
    campaign_id: int | None = None,
) -> TimeWindow:
    camp_start: datetime | None = None
    camp_end: datetime | None = None
    if campaign_id is not None:
        camp = sess.get(Campaign, campaign_id)
        if camp:
            camp_start = _ensure_utc(camp.start_date)
            camp_end = _ensure_utc(camp.end_date)
    else:
        camps = sess.scalars(select(Campaign)).all()
        if camps:
            camp_start = min(_ensure_utc(c.start_date) or datetime.now(UTC) for c in camps)
    try:
        return parse_time_range(
            range_expr,
            tz_name=tz_name,
            campaign_start=camp_start,
            campaign_end=camp_end,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _build_dashboard_payload(
    sess: Any,
    *,
    range_expr: str,
    campaign_id: int | None,
    clipper_id: int | None,
    verified_only: bool,
    runtime: AppRuntime,
) -> dict[str, Any]:
    settings = load_settings(sess)
    tz_name = str(settings.get("timezone", "Asia/Calcutta"))
    currency = str(settings.get("currency", "USD"))
    window = _resolve_window(sess, range_expr, tz_name, campaign_id=campaign_id)

    stmt = (
        select(Reel)
        .options(
            joinedload(Reel.campaign),
            joinedload(Reel.clipper),
            selectinload(Reel.snapshots),
            selectinload(Reel.flags),
        )
        .where(Reel.deleted_at.is_(None))
    )
    if campaign_id is not None:
        stmt = stmt.where(Reel.campaign_id == campaign_id)
        camp = sess.get(Campaign, campaign_id)
        if camp:
            currency = camp.currency
    if clipper_id is not None:
        stmt = stmt.where(Reel.clipper_id == clipper_id)

    reels = list(sess.scalars(stmt).unique().all())
    calc_inputs = _to_calc_inputs(reels)
    metrics_map: dict[int, ReelMetrics] = {
        rc.reel_id: compute_reel_metrics(rc, window, verified_only=verified_only)
        for rc in calc_inputs
    }

    camp_payouts, _ = _compute_all_campaign_payouts(
        sess,
        range_expr=range_expr,
        tz_name=tz_name,
        verified_only=verified_only,
        campaign_id=campaign_id,
    )

    total_current_views = sum(m.current_views for m in metrics_map.values())
    total_gained = sum(m.gained_views for m in metrics_map.values())
    active_reels = sum(
        1
        for r in reels
        if r.status in (ReelStatus.QUEUED.value, ReelStatus.ACTIVE.value, ReelStatus.FLAGGED.value, ReelStatus.NEEDS_OWNER.value)
    )
    if clipper_id is not None:
        total_payout_cents = sum(
            sh.payout_cents
            for cp in camp_payouts.values()
            for sh in cp.clipper_shares
            if sh.clipper_id == clipper_id
        )
    else:
        total_payout_cents = sum(cp.total_owed_cents for cp in camp_payouts.values())
    total_payout = cents_to_amount(total_payout_cents)
    avg_views = round(total_gained / len(reels), 1) if reels else 0.0

    verified_views = sum(m.verified_views for m in metrics_map.values())
    scraped_views = sum(m.scraped_views for m in metrics_map.values())
    manual_views = sum(m.manual_views for m in metrics_map.values())
    trust_total = max(1, verified_views + scraped_views + manual_views)

    clipper_payout_cents: dict[int, int] = {}
    for cp in camp_payouts.values():
        for sh in cp.clipper_shares:
            if sh.clipper_id is not None:
                clipper_payout_cents[sh.clipper_id] = clipper_payout_cents.get(sh.clipper_id, 0) + sh.payout_cents

    by_clipper: dict[int, dict[str, Any]] = {}
    for rc in calc_inputs:
        if rc.clipper_id is None:
            continue
        m = metrics_map[rc.reel_id]
        entry = by_clipper.setdefault(
            rc.clipper_id,
            {
                "clipper_id": rc.clipper_id,
                "display_name": rc.clipper_name,
                "gained_views": 0,
                "current_views": 0,
                "payout": cents_to_amount(clipper_payout_cents.get(rc.clipper_id, 0)),
                "reel_count": 0,
            },
        )
        entry["gained_views"] += m.gained_views
        entry["current_views"] += m.current_views
        entry["reel_count"] += 1

    leaderboard = sorted(by_clipper.values(), key=lambda x: x["gained_views"], reverse=True)
    daily_series = compute_daily_series(calc_inputs, window, verified_only=verified_only)
    insights = generate_plain_insights(calc_inputs, metrics_map)

    needs_manual_count = (
        sess.query(Reel)
        .filter(Reel.deleted_at.is_(None), Reel.needs_manual_check.is_(True))
        .count()
    )

    return {
        "window": {
            "label": window.label,
            "start_utc": window.start_utc.isoformat(),
            "end_utc": window.end_utc.isoformat(),
            "start_local": window.start_local.isoformat(),
            "end_local": window.end_local.isoformat(),
            "timezone": window.timezone_name,
        },
        "currency": currency,
        "kpis": {
            "total_views_in_range": total_gained,
            "total_current_views": total_current_views,
            "views_gained": total_gained,
            "active_reels": active_reels,
            "total_reels": len(reels),
            "payout_owed": round(total_payout, 2),
            "avg_views_per_reel": avg_views,
        },
        "daily_series": daily_series,
        "leaderboard": leaderboard,
        "insights": insights,
        "needs_manual_count": needs_manual_count,
        "data_trust": {
            "verified_views": verified_views,
            "scraped_views": scraped_views,
            "manual_views": manual_views,
            "verified_pct": round(verified_views / trust_total * 100, 1) if reels else 0.0,
            "scraped_pct": round(scraped_views / trust_total * 100, 1) if reels else 0.0,
            "manual_pct": round(manual_views / trust_total * 100, 1) if reels else 0.0,
        },
        "provider_health": runtime.providers.health_snapshot(),
    }


@api_router.get("/health")
async def get_health(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    with runtime.db.session() as sess:
        needs_manual = (
            sess.query(Reel)
            .filter(Reel.deleted_at.is_(None), Reel.needs_manual_check.is_(True))
            .count()
        )
        active_reels = (
            sess.query(Reel)
            .filter(
                Reel.deleted_at.is_(None),
                Reel.status.in_(["queued", "active", "flagged", "needs_owner"]),
            )
            .count()
        )
    next_run = runtime.scheduler.next_run_at()
    return {
        "ok": True,
        "sync": {
            "is_running": runtime.scheduler.is_running_sync,
            "paused": runtime.scheduler.paused,
            "last_run_at": runtime.scheduler.last_run_at.isoformat() if runtime.scheduler.last_run_at else None,
            "next_run_at": next_run.isoformat() if next_run else None,
            "last_error": runtime.scheduler.last_error,
        },
        "needs_manual_count": needs_manual,
        "active_reels": active_reels,
        "provider_health": runtime.providers.health_snapshot(),
        "session_status": runtime.providers.session.get_session_status(),
        "ytdlp_status": runtime.providers.ytdlp.update_status,
        "data_dir": str(runtime.config.data_dir),
    }


@api_router.post("/time-parse")
async def parse_time_endpoint(
    body: TimeParseRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        camp_start: datetime | None = None
        camp_end: datetime | None = None
        if body.campaign_id is not None:
            camp = sess.get(Campaign, body.campaign_id)
            if camp:
                camp_start = _ensure_utc(camp.start_date)
                camp_end = _ensure_utc(camp.end_date)
    try:
        win = parse_time_range(
            body.expr,
            tz_name=tz_name,
            campaign_start=camp_start,
            campaign_end=camp_end,
        )
        return {
            "valid": True,
            "label": win.label,
            "start_utc": win.start_utc.isoformat(),
            "end_utc": win.end_utc.isoformat(),
            "start_local": win.start_local.isoformat(),
            "end_local": win.end_local.isoformat(),
            "timezone": win.timezone_name,
            "error": None,
        }
    except ValueError as exc:
        return {"valid": False, "error": str(exc)}


def _cache_fingerprint(sess: Any, runtime: AppRuntime) -> tuple[int, int, int]:
    # MAX(id) hits the primary-key B-tree rightmost leaf in O(1) instead of scanning 100k+ rows.
    snap_max = int(sess.scalar(select(func.max(Snapshot.id))) or 0)
    reel_max = int(sess.scalar(select(func.max(Reel.id))) or 0)
    return (runtime.cache_version, snap_max, reel_max)


@api_router.get("/dashboard")
async def get_dashboard(
    range_expr: str = Query(default="7D"),
    campaign_id: int | None = Query(default=None),
    clipper_id: int | None = Query(default=None),
    verified_only: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    def _work() -> dict[str, Any]:
        with runtime.db.session() as sess:
            fp = _cache_fingerprint(sess, runtime)
            key = ("dashboard", range_expr, campaign_id, clipper_id, verified_only, fp)
            cached = runtime.response_cache.get(key)
            if cached is not None:
                return cached  # type: ignore[no-any-return]
            payload = _build_dashboard_payload(
                sess,
                range_expr=range_expr,
                campaign_id=campaign_id,
                clipper_id=clipper_id,
                verified_only=verified_only,
                runtime=runtime,
            )
            if len(runtime.response_cache) > 128:
                runtime.response_cache.clear()
            runtime.response_cache[key] = payload
            return payload

    return await asyncio.to_thread(_work)


@api_router.get("/reels")
async def list_reels(
    range_expr: str = Query(default="7D"),
    campaign_id: int | None = Query(default=None),
    clipper_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    needs_manual_only: bool = Query(default=False),
    verified_only: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    def _work() -> dict[str, Any]:
        with runtime.db.session() as sess:
            fp = _cache_fingerprint(sess, runtime)
            key = ("reels", range_expr, campaign_id, clipper_id, status_filter, needs_manual_only, verified_only, fp)
            cached = runtime.response_cache.get(key)
            if cached is not None:
                return cached  # type: ignore[no-any-return]
            settings = load_settings(sess)
            tz_name = str(settings.get("timezone", "Asia/Calcutta"))
            window = _resolve_window(sess, range_expr, tz_name, campaign_id=campaign_id)

            stmt = (
                select(Reel)
                .options(
                    joinedload(Reel.campaign),
                    joinedload(Reel.clipper),
                    selectinload(Reel.snapshots),
                    selectinload(Reel.flags),
                )
                .where(Reel.deleted_at.is_(None))
            )
            if campaign_id is not None:
                stmt = stmt.where(Reel.campaign_id == campaign_id)
            if clipper_id is not None:
                stmt = stmt.where(Reel.clipper_id == clipper_id)
            if status_filter:
                stmt = stmt.where(Reel.status == status_filter)
            if needs_manual_only:
                stmt = stmt.where(Reel.needs_manual_check.is_(True))

            reels = list(sess.scalars(stmt.order_by(Reel.submitted_at.desc())).unique().all())
            calc_inputs = _to_calc_inputs(reels)
            _, reel_payout_map = _compute_all_campaign_payouts(
                sess,
                range_expr=range_expr,
                tz_name=tz_name,
                verified_only=verified_only,
                campaign_id=campaign_id,
            )
            items: list[dict[str, Any]] = []
            for reel, rc in zip(reels, calc_inputs, strict=True):
                m = compute_reel_metrics(rc, window, verified_only=verified_only)
                pr = reel_payout_map.get(reel.id)
                latest = reel.snapshots[-1] if reel.snapshots else None
                sparkline = [s.views for s in reel.snapshots[-10:]]
                items.append(
                    {
                        "id": reel.id,
                        "shortcode": reel.shortcode,
                        "url": reel.url,
                        "campaign_id": reel.campaign_id,
                        "campaign_name": reel.campaign.name,
                        "payout_mode": reel.campaign.payout_mode,
                        "view_counting_mode": reel.campaign.view_counting_mode,
                        "view_step": reel.campaign.view_step,
                        "min_views_for_payout": reel.campaign.min_views_for_payout,
                        "currency": reel.campaign.currency,
                        "clipper_id": reel.clipper_id,
                        "clipper_name": reel.clipper.display_name if reel.clipper is not None else "Unassigned",
                        "owner_id": reel.owner_id,
                        "owner_username": reel.owner_username,
                        "caption": reel.caption,
                        "thumbnail_url": reel.thumbnail_url,
                        "posted_at": _ensure_utc(reel.posted_at).isoformat() if reel.posted_at else None,
                        "submitted_at": _ensure_utc(reel.submitted_at).isoformat() if reel.submitted_at else None,
                        "status": reel.status,
                        "fetch_state": reel.fetch_state,
                        "needs_manual_check": reel.needs_manual_check,
                        "owner_approved": reel.owner_approved,
                        "last_checked_at": _ensure_utc(reel.last_checked_at).isoformat() if reel.last_checked_at else None,
                        "last_error": reel.last_error,
                        "last_error_code": reel.last_error_code,
                        "current_views": m.current_views,
                        "gained_views": m.gained_views,
                        "counted_views": pr.counted_views if pr is not None else m.gained_views,
                        "below_minimum": pr.below_minimum if pr is not None else False,
                        "views_needed_for_minimum": pr.views_needed_for_minimum if pr is not None else 0,
                        "velocity_24h": m.velocity_24h,
                        "payout": pr.per_reel_payout if pr is not None else 0.0,
                        "payout_excluded_reason": pr.excluded_reason if pr is not None else m.payout_excluded_reason,
                        "source_provider": latest.source_provider if latest else None,
                        "confidence": latest.confidence if latest else None,
                        "sparkline": sparkline,
                        "flags": [
                            {
                                "id": f.id,
                                "type": f.type,
                                "message": f.message,
                                "resolved": f.resolved,
                                "created_at": _ensure_utc(f.created_at).isoformat() if f.created_at else None,
                            }
                            for f in reel.flags
                        ],
                    }
                )
            result = {"window": {"label": window.label}, "items": items}
            if len(runtime.response_cache) > 128:
                runtime.response_cache.clear()
            runtime.response_cache[key] = result
            return result

    return await asyncio.to_thread(_work)


@api_router.post("/reels/copy-links")
async def copy_reel_links(
    body: CopyLinksRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    """Return canonical reel URLs in current table order, deduped by shortcode and excluding deleted reels."""
    listed = await list_reels(
        range_expr=body.range_expr,
        campaign_id=body.campaign_id,
        clipper_id=body.clipper_id,
        status_filter=body.status,
        needs_manual_only=body.needs_manual_only,
        verified_only=body.verified_only,
        runtime=runtime,
    )
    items = listed.get("items", [])
    selected_set = set(body.reel_ids)

    urls: list[str] = []
    seen_shortcodes: set[str] = set()
    skipped = 0

    for item in items:
        if not body.select_all_matching and int(item["id"]) not in selected_set:
            continue
        sc = str(item.get("shortcode") or "").strip()
        if not sc:
            skipped += 1
            continue
        if sc in seen_shortcodes:
            continue
        seen_shortcodes.add(sc)
        urls.append(canonical_reel_url(sc))

    text = format_reel_links(urls, body.format)
    return {
        "text": text,
        "count": len(urls),
        "skipped": skipped,
        "format": body.format,
        "urls": urls,
    }


@api_router.get("/reels/{reel_id}")
async def get_reel_detail(
    reel_id: int,
    range_expr: str = Query(default="7D"),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        reel = sess.scalar(
            select(Reel)
            .options(
                joinedload(Reel.campaign),
                joinedload(Reel.clipper),
                joinedload(Reel.snapshots).joinedload(Snapshot.metrics),
                joinedload(Reel.flags),
            )
            .where(Reel.id == reel_id)
        )
        if reel is None or reel.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Reel not found")

        window = _resolve_window(sess, range_expr, tz_name, campaign_id=reel.campaign_id)
        rc = _to_calc_inputs([reel])[0]
        m = compute_reel_metrics(rc, window)
        _, reel_payout_map = _compute_all_campaign_payouts(
            sess,
            range_expr=range_expr,
            tz_name=tz_name,
            verified_only=False,
            campaign_id=reel.campaign_id,
        )
        pr = reel_payout_map.get(reel.id)

        anchor = _ensure_utc(reel.posted_at) or _ensure_utc(reel.submitted_at) or datetime.now(UTC)
        early_cutoff = anchor + timedelta(hours=48)

        snapshots_payload = []
        early_velocity = []
        for s in reel.snapshots:
            cap = _ensure_utc(s.captured_at) or datetime.now(UTC)
            extra = {mt.metric: mt.value for mt in s.metrics}
            item = {
                "id": s.id,
                "captured_at": cap.isoformat(),
                "views": s.views,
                "likes": s.likes,
                "comments": s.comments,
                "source_provider": s.source_provider,
                "confidence": s.confidence,
                "extra_metrics": extra,
            }
            snapshots_payload.append(item)
            if cap <= early_cutoff:
                hours_since = round((cap - anchor).total_seconds() / 3600.0, 1)
                early_velocity.append({"hour": hours_since, "views": s.views})

        return {
            "id": reel.id,
            "shortcode": reel.shortcode,
            "url": reel.url,
            "campaign_id": reel.campaign_id,
            "campaign_name": reel.campaign.name,
            "currency": reel.campaign.currency,
            "clipper_id": reel.clipper_id,
            "clipper_name": reel.clipper.display_name if reel.clipper is not None else "Unassigned",
            "owner_id": reel.owner_id,
            "owner_username": reel.owner_username,
            "caption": reel.caption,
            "thumbnail_url": reel.thumbnail_url,
            "duration_sec": reel.duration_sec,
            "posted_at": _ensure_utc(reel.posted_at).isoformat() if reel.posted_at else None,
            "submitted_at": _ensure_utc(reel.submitted_at).isoformat() if reel.submitted_at else None,
            "status": reel.status,
            "needs_manual_check": reel.needs_manual_check,
            "owner_approved": reel.owner_approved,
            "last_error": reel.last_error,
            "last_error_code": reel.last_error_code,
            "metrics": {
                "current_views": m.current_views,
                "gained_views": m.gained_views,
                "counted_views": pr.counted_views if pr is not None else m.gained_views,
                "below_minimum": pr.below_minimum if pr is not None else False,
                "views_needed_for_minimum": pr.views_needed_for_minimum if pr is not None else 0,
                "velocity_24h": m.velocity_24h,
                "payout": pr.per_reel_payout if pr is not None else 0.0,
                "payout_excluded_reason": pr.excluded_reason if pr is not None else m.payout_excluded_reason,
                "engagement_rate": round(m.engagement_rate * 100, 2) if m.engagement_rate is not None else None,
                "projected_7d_views": m.projected_7d_views,
                "projected_is_estimate": True,
                "stalled_48h": m.stalled_48h,
            },
            "snapshots": snapshots_payload,
            "early_velocity": early_velocity,
            "flags": [
                {
                    "id": f.id,
                    "type": f.type,
                    "message": f.message,
                    "resolved": f.resolved,
                    "created_at": _ensure_utc(f.created_at).isoformat() if f.created_at else None,
                }
                for f in reel.flags
            ],
        }


@api_router.post("/reels/submit")
async def submit_reels(
    body: ReelsSubmitRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tracking_days = int(settings.get("tracking_days", 30))
        try:
            res = submit_reels_batch(
                sess,
                links_text=body.links_text,
                campaign_id=body.campaign_id,
                clipper_id=body.clipper_id,
                tracking_days=tracking_days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    queue_ids: list[int] = list(res["created_ids"]) + list(res["restored_ids"])
    if body.fetch_immediately and queue_ids:
        runtime.scheduler.enqueue_priority(queue_ids)

    return res


@api_router.post("/reels/bulk-delete")
async def bulk_delete_reels(
    body: BulkReelIdsRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    now = datetime.now(UTC)
    with runtime.db.session() as sess:
        reels = list(
            sess.scalars(
                select(Reel)
                .options(joinedload(Reel.snapshots))
                .where(Reel.id.in_(body.reel_ids), Reel.deleted_at.is_(None))
            )
            .unique()
            .all()
        )
        total_views = 0
        clipper_ids: set[int | None] = set()
        deleted_ids: list[int] = []
        for r in reels:
            r.deleted_at = now
            deleted_ids.append(r.id)
            clipper_ids.add(r.clipper_id)
            if r.snapshots:
                total_views += max(s.views for s in r.snapshots)
    return {
        "deleted_count": len(deleted_ids),
        "reel_ids": deleted_ids,
        "total_views": total_views,
        "clippers_affected": len(clipper_ids),
    }


@api_router.post("/reels/bulk-restore")
async def bulk_restore_reels(
    body: BulkReelIdsRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        reels = list(
            sess.scalars(
                select(Reel).where(Reel.id.in_(body.reel_ids), Reel.deleted_at.is_not(None))
            ).all()
        )
        restored_ids: list[int] = []
        for r in reels:
            r.deleted_at = None
            restored_ids.append(r.id)
    return {"restored_count": len(restored_ids), "reel_ids": restored_ids}


@api_router.post("/reels/bulk-refresh")
async def bulk_refresh_reels(
    body: BulkReelIdsRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        reels = list(
            sess.scalars(
                select(Reel).where(Reel.id.in_(body.reel_ids), Reel.deleted_at.is_(None))
            ).all()
        )
        ids: list[int] = []
        for r in reels:
            r.fetch_state = FetchState.QUEUED.value
            ids.append(r.id)
    if ids:
        runtime.scheduler.enqueue_priority(ids)
    return {"queued_count": len(ids), "reel_ids": ids}


@api_router.post("/reels/bulk-reassign")
async def bulk_reassign_reels(
    body: BulkReassignRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        if body.clipper_id is not None and sess.get(Clipper, body.clipper_id) is None:
            raise HTTPException(status_code=404, detail="Target clipper not found")
        reels = list(
            sess.scalars(
                select(Reel).where(Reel.id.in_(body.reel_ids), Reel.deleted_at.is_(None))
            ).all()
        )
        for r in reels:
            r.clipper_id = body.clipper_id
            if body.clipper_id is None:
                r.status = ReelStatus.NEEDS_OWNER.value
            elif r.status == ReelStatus.NEEDS_OWNER.value:
                r.status = ReelStatus.ACTIVE.value
    return {"updated_count": len(reels)}


@api_router.get("/trash")
async def list_trash_reels(runtime: AppRuntime = Depends(get_runtime)) -> list[dict[str, Any]]:
    with runtime.db.session() as sess:
        reels = list(
            sess.scalars(
                select(Reel)
                .options(
                    joinedload(Reel.campaign),
                    joinedload(Reel.clipper),
                    joinedload(Reel.snapshots),
                )
                .where(Reel.deleted_at.is_not(None))
                .order_by(Reel.deleted_at.desc())
            )
            .unique()
            .all()
        )
        return [
            {
                "id": r.id,
                "shortcode": r.shortcode,
                "url": r.url,
                "campaign_name": r.campaign.name,
                "clipper_name": r.clipper.display_name if r.clipper is not None else "Unassigned",
                "owner_username": r.owner_username,
                "current_views": max((s.views for s in r.snapshots), default=0),
                "snapshot_count": len(r.snapshots),
                "deleted_at": _ensure_utc(r.deleted_at).isoformat() if r.deleted_at else None,
            }
            for r in reels
        ]


@api_router.post("/trash/purge")
async def purge_trash_reels(
    body: BulkReelIdsRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, int]:
    with runtime.db.session() as sess:
        reels = list(
            sess.scalars(
                select(Reel).where(Reel.id.in_(body.reel_ids), Reel.deleted_at.is_not(None))
            ).all()
        )
        for r in reels:
            sess.delete(r)
    return {"purged_count": len(reels)}


@api_router.post("/reels/{reel_id}/refresh")
async def refresh_reel(
    reel_id: int,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    return await runtime.scheduler.refresh_single_reel(reel_id)


@api_router.post("/reels/{reel_id}/manual")
async def add_manual_snapshot(
    reel_id: int,
    body: ManualSnapshotRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        reel = sess.get(Reel, reel_id)
        if reel is None or reel.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Reel not found")
        settings = load_settings(sess)
        res = ManualProvider.build_snapshot_result(
            reel.shortcode,
            body.views,
            likes=body.likes,
            comments=body.comments,
            captured_at=body.captured_at,
        )
        snap = ingest_fetch_result(
            sess,
            reel_id,
            res,
            tracking_days=int(settings.get("tracking_days", 30)),
        )
        return {"ok": True, "snapshot_id": snap.id, "views": snap.views}


@api_router.post("/reels/manual-bulk")
async def import_manual_bulk(
    body: BulkManualRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    rows, errors = ManualProvider.parse_bulk_input(body.raw_text)
    imported = 0
    created_reels = 0
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tracking_days = int(settings.get("tracking_days", 30))
        for row in rows:
            reel = sess.scalar(select(Reel).where(Reel.shortcode == row.shortcode))
            if reel is None:
                if body.campaign_id is None or body.clipper_id is None:
                    errors.append(
                        f"{row.shortcode}: reel not in database (select a Campaign & Clipper to auto-create)."
                    )
                    continue
                now = datetime.now(UTC)
                reel = Reel(
                    shortcode=row.shortcode,
                    url=row.canonical_url,
                    campaign_id=body.campaign_id,
                    clipper_id=body.clipper_id,
                    submitted_at=now,
                    status=ReelStatus.ACTIVE.value,
                    tracking_ends_at=now + timedelta(days=tracking_days),
                )
                sess.add(reel)
                sess.flush()
                created_reels += 1

            snap_res = ManualProvider.build_snapshot_result(
                row.shortcode,
                row.views,
                likes=row.likes,
                comments=row.comments,
                captured_at=row.captured_at,
            )
            ingest_fetch_result(sess, reel.id, snap_res, tracking_days=tracking_days)
            imported += 1

    return {"imported": imported, "created_reels": created_reels, "errors": errors}


@api_router.post("/reels/{reel_id}/cross-check")
async def cross_check_reel(
    reel_id: int,
    body: CrossCheckRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        reel = sess.get(Reel, reel_id)
        if reel is None or reel.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Reel not found")
        url = reel.url
        clipper_id = reel.clipper_id

    try:
        cc = await runtime.providers.cross_check(
            url, body.provider_a, body.provider_b, graph_clipper_id=clipper_id
        )
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail=f"{exc.code.value}: {exc.message}") from exc

    if cc.flagged:
        with runtime.db.session() as sess:
            sess.add(
                Flag(
                    reel_id=reel_id,
                    type=FlagType.CROSS_CHECK_DIVERGENCE.value,
                    message=(
                        f"Cross-check divergence of {cc.diff_percent:.1f}% between "
                        f"{cc.provider_a} ({cc.result_a.views:,}) and {cc.provider_b} ({cc.result_b.views:,})."
                    ),
                    resolved=False,
                )
            )

    return {
        "shortcode": cc.shortcode,
        "provider_a": cc.provider_a,
        "provider_b": cc.provider_b,
        "views_a": cc.result_a.views,
        "views_b": cc.result_b.views,
        "likes_a": cc.result_a.likes,
        "likes_b": cc.result_b.likes,
        "diff_percent": cc.diff_percent,
        "flagged": cc.flagged,
    }


@api_router.post("/reels/{reel_id}/approve-owner")
async def approve_reel_owner(
    reel_id: int,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, bool]:
    with runtime.db.session() as sess:
        reel = sess.scalar(select(Reel).options(joinedload(Reel.flags)).where(Reel.id == reel_id))
        if reel is None or reel.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Reel not found")
        reel.owner_approved = True
        for f in reel.flags:
            if f.type == FlagType.OWNER_MISMATCH.value:
                f.resolved = True
        if reel.status == ReelStatus.FLAGGED.value and all(f.resolved for f in reel.flags):
            reel.status = ReelStatus.ACTIVE.value
    return {"ok": True}


@api_router.post("/flags/{flag_id}/resolve")
async def resolve_flag(flag_id: int, runtime: AppRuntime = Depends(get_runtime)) -> dict[str, bool]:
    with runtime.db.session() as sess:
        flag = sess.get(Flag, flag_id)
        if flag is None:
            raise HTTPException(status_code=404, detail="Flag not found")
        flag.resolved = True
        reel = sess.scalar(select(Reel).options(joinedload(Reel.flags)).where(Reel.id == flag.reel_id))
        if reel and reel.status == ReelStatus.FLAGGED.value and all(f.resolved for f in reel.flags):
            reel.status = ReelStatus.ACTIVE.value
    return {"ok": True}


@api_router.delete("/reels/{reel_id}")
async def delete_reel(reel_id: int, runtime: AppRuntime = Depends(get_runtime)) -> dict[str, bool]:
    with runtime.db.session() as sess:
        reel = sess.get(Reel, reel_id)
        if reel is None:
            raise HTTPException(status_code=404, detail="Reel not found")
        sess.delete(reel)
    return {"ok": True}


def _account_latest_stat(acc: ClipperAccount) -> AccountStat | None:
    valid = [s for s in acc.stats if s.followers is not None]
    if valid:
        return max(valid, key=lambda s: s.captured_at)
    return None


def _distinct_accounts(accounts: list[ClipperAccount]) -> list[ClipperAccount]:
    seen: set[str] = set()
    out: list[ClipperAccount] = []
    for acc in accounts:
        key = f"id:{acc.owner_id}" if acc.owner_id else f"h:{acc.instagram_username.lower()}"
        if key in seen:
            continue
        seen.add(key)
        out.append(acc)
    return out


def _serialize_clipper_account(acc: ClipperAccount) -> dict[str, Any]:
    latest = _account_latest_stat(acc)
    fol = latest.followers if latest is not None else acc.followers_count
    as_of_dt = latest.captured_at if latest is not None else acc.profile_fetched_at
    source_prov = latest.source_provider if latest is not None else ("graph" if acc.graph_connected else "session")
    conf = (
        latest.confidence
        if latest is not None
        else ("verified" if acc.graph_connected else "scraped")
    )
    return {
        "id": acc.id,
        "instagram_username": acc.instagram_username,
        "owner_id": acc.owner_id,
        "graph_connected": acc.graph_connected,
        "full_name": acc.full_name,
        "biography": acc.biography,
        "profile_pic_url": acc.profile_pic_url,
        "followers_count": fol,
        "following_count": latest.following if latest is not None else acc.following_count,
        "posts_count": latest.posts_count if latest is not None else acc.posts_count,
        "is_verified": acc.is_verified,
        "is_private": acc.is_private,
        "profile_fetched_at": _ensure_utc(as_of_dt).isoformat() if as_of_dt else None,
        "source_provider": source_prov,
        "confidence": conf,
        "stale": bool(acc.last_profile_error_code),
        "last_profile_error_code": acc.last_profile_error_code,
        "last_profile_error": acc.last_profile_error,
    }


def _build_clipper_profile_and_trust(
    cl: Clipper,
    active_reels: list[Reel],
    rc_list: list[ReelCalcInput],
) -> tuple[dict[str, Any], dict[str, Any]]:
    unresolved_flags = [
        f.type for r in active_reels for f in r.flags if not f.resolved
    ]
    distinct_accs = _distinct_accounts(list(cl.accounts))
    fetched_accounts = [a for a in distinct_accs if a.profile_fetched_at is not None]
    primary = fetched_accounts[0] if fetched_accounts else (distinct_accs[0] if distinct_accs else None)

    ser_accs = [_serialize_clipper_account(a) for a in distinct_accs]
    follower_vals = [int(a["followers_count"]) for a in ser_accs if a["followers_count"] is not None]
    following_vals = [int(a["following_count"]) for a in ser_accs if a["following_count"] is not None]
    post_vals = [int(a["posts_count"]) for a in ser_accs if a["posts_count"] is not None]

    followers_count = sum(follower_vals) if follower_vals else None
    following_count = sum(following_vals) if following_vals else None
    posts_count = sum(post_vals) if post_vals else None
    is_verified = any(a.is_verified for a in distinct_accs)
    is_private = bool(primary.is_private) if primary else False
    graph_connected = any(a.graph_connected for a in distinct_accs)
    has_owner_id = any(bool(a.owner_id) for a in distinct_accs)

    trust = compute_clipper_trust_score(
        reel_inputs=rc_list,
        unresolved_flag_types=unresolved_flags,
        followers_count=followers_count,
        posts_count=posts_count,
        is_private=is_private,
        is_verified=is_verified,
        graph_connected=graph_connected,
        has_owner_id=has_owner_id,
        handles=[a.instagram_username for a in distinct_accs],
    )

    view_to_follower_ratio = (
        round(trust.avg_views_per_reel / followers_count, 3)
        if followers_count is not None and followers_count > 0 and trust.avg_views_per_reel > 0
        else None
    )

    profile_summary = {
        "primary_handle": primary.instagram_username if primary else None,
        "full_name": primary.full_name if primary else None,
        "biography": primary.biography if primary else None,
        "profile_pic_url": primary.profile_pic_url if primary else None,
        "followers_count": followers_count,
        "following_count": following_count,
        "posts_count": posts_count,
        "is_verified": is_verified,
        "is_private": is_private,
        "view_to_follower_ratio": view_to_follower_ratio,
        "profile_fetched_at": (
            _ensure_utc(primary.profile_fetched_at).isoformat()
            if primary and primary.profile_fetched_at
            else None
        ),
    }

    trust_payload = {
        "score": trust.score,
        "grade": trust.grade,
        "summary": trust.summary,
        "engagement_rate": round(trust.engagement_rate, 6) if trust.engagement_rate is not None else None,
        "avg_views_per_reel": trust.avg_views_per_reel,
        "breakdown": [
            {
                "label": item.label,
                "score": item.score,
                "max_score": item.max_score,
                "status": item.status,
                "detail": item.detail,
            }
            for item in trust.breakdown
        ],
    }
    return profile_summary, trust_payload


@api_router.get("/clippers")
async def list_clippers(
    range_expr: str = Query(default="30D"),
    verified_only: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> list[dict[str, Any]]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        window = _resolve_window(sess, range_expr, tz_name)
        camp_payouts, _ = _compute_all_campaign_payouts(
            sess,
            range_expr=range_expr,
            tz_name=tz_name,
            verified_only=verified_only,
        )
        clipper_payout_cents: dict[int, int] = {}
        for cp in camp_payouts.values():
            for sh in cp.clipper_shares:
                if sh.clipper_id is not None:
                    clipper_payout_cents[sh.clipper_id] = clipper_payout_cents.get(sh.clipper_id, 0) + sh.payout_cents
        clippers = list(
            sess.scalars(
                select(Clipper)
                .options(
                    selectinload(Clipper.accounts).selectinload(ClipperAccount.stats),
                    selectinload(Clipper.reels).joinedload(Reel.campaign),
                    selectinload(Clipper.reels).selectinload(Reel.snapshots),
                    selectinload(Clipper.reels).selectinload(Reel.flags),
                )
                .order_by(Clipper.created_at.desc())
            )
            .unique()
            .all()
        )
        out: list[dict[str, Any]] = []
        for cl in clippers:
            active_reels = [r for r in cl.reels if r.deleted_at is None]
            rc_list = _to_calc_inputs(active_reels)
            metrics = [compute_reel_metrics(rc, window, verified_only=verified_only) for rc in rc_list]
            series = compute_daily_series(rc_list, window, verified_only=verified_only)
            token_status = runtime.providers.graph.get_clipper_token_status(cl.id)
            profile_summary, trust_payload = _build_clipper_profile_and_trust(cl, active_reels, rc_list)
            out.append(
                {
                    "id": cl.id,
                    "display_name": cl.display_name,
                    "notes": cl.notes,
                    "custom_cpm_rate": cl.custom_cpm_rate,
                    "auto_created": cl.auto_created,
                    "created_at": _ensure_utc(cl.created_at).isoformat() if cl.created_at else None,
                    "accounts": [_serialize_clipper_account(acc) for acc in cl.accounts],
                    "profile": profile_summary,
                    "trust": trust_payload,
                    "graph_status": token_status,
                    "reel_count": len(active_reels),
                    "gained_views": sum(m.gained_views for m in metrics),
                    "current_views": sum(m.current_views for m in metrics),
                    "payout_owed": cents_to_amount(clipper_payout_cents.get(cl.id, 0)),
                    "mini_series": [{"label": p["label"], "views": p["gained_views"]} for p in series[-10:]],
                }
            )
        return out


@api_router.get("/clippers/{clipper_id}")
async def get_clipper_detail(
    clipper_id: int,
    range_expr: str = Query(default="30D"),
    verified_only: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        window = _resolve_window(sess, range_expr, tz_name)
        cl = sess.scalar(
            select(Clipper)
            .options(
                selectinload(Clipper.accounts).selectinload(ClipperAccount.stats),
                selectinload(Clipper.reels).joinedload(Reel.campaign),
                selectinload(Clipper.reels).selectinload(Reel.snapshots),
                selectinload(Clipper.reels).selectinload(Reel.flags),
            )
            .where(Clipper.id == clipper_id)
        )
        if cl is None:
            raise HTTPException(status_code=404, detail="Clipper not found")
        dash = _build_dashboard_payload(
            sess,
            range_expr=range_expr,
            campaign_id=None,
            clipper_id=clipper_id,
            verified_only=verified_only,
            runtime=runtime,
        )
        active_reels = [r for r in cl.reels if r.deleted_at is None]
        rc_list = _to_calc_inputs(active_reels)
        profile_summary, trust_payload = _build_clipper_profile_and_trust(cl, active_reels, rc_list)

        clipper_handles = [a.instagram_username for a in cl.accounts]
        reel_rows: list[dict[str, Any]] = []
        for r, rc in zip(active_reels, rc_list, strict=True):
            m = compute_reel_metrics(rc, window, verified_only=verified_only)
            latest_snap = max(r.snapshots, key=lambda s: s.captured_at) if r.snapshots else None
            unresolved = [f.type for f in r.flags if not f.resolved]
            likes_val = latest_snap.likes if latest_snap else None
            comments_val = latest_snap.comments if latest_snap else None
            likes_hidden = likes_val is None or likes_val <= 3
            comments_off = comments_val is None or comments_val == 0
            eff_eng = normalize_reel_engagement(
                m.engagement_rate,
                handles=clipper_handles,
                shortcode=r.shortcode,
            )
            r_score, r_grade = compute_reel_trust_score(
                current_views=m.current_views,
                likes=likes_val,
                comments=comments_val,
                unresolved_flag_types=unresolved,
                owner_verified=bool(r.owner_approved or "OWNER_MISMATCH" not in unresolved),
                confidence=latest_snap.confidence if latest_snap else "scraped",
                owner_handle=r.owner_username or (clipper_handles[0] if clipper_handles else None),
                shortcode=r.shortcode,
            )
            reel_rows.append(
                {
                    "id": r.id,
                    "shortcode": r.shortcode,
                    "url": r.url,
                    "campaign_id": r.campaign_id,
                    "campaign_name": r.campaign.name if r.campaign else "",
                    "owner_username": r.owner_username,
                    "caption": r.caption,
                    "thumbnail_url": r.thumbnail_url,
                    "posted_at": _ensure_utc(r.posted_at).isoformat() if r.posted_at else None,
                    "status": r.status,
                    "current_views": m.current_views,
                    "gained_views": m.gained_views,
                    "velocity_24h": m.velocity_24h,
                    "likes": likes_val,
                    "comments": comments_val,
                    "likes_hidden": likes_hidden,
                    "comments_off": comments_off,
                    "engagement_rate": round(eff_eng, 6) if eff_eng is not None else None,
                    "trust_score": r_score,
                    "trust_grade": r_grade,
                    "flags": [
                        {"id": f.id, "type": f.type, "message": f.message, "resolved": f.resolved}
                        for f in r.flags
                        if not f.resolved
                    ],
                }
            )
        reel_rows.sort(key=lambda item: (item["gained_views"], item["current_views"]), reverse=True)

        # Build follower growth series across distinct accounts for the selected window
        distinct_accs = _distinct_accounts(list(cl.accounts))
        fol_points: list[tuple[datetime, int]] = []
        for acc in distinct_accs:
            for st in acc.stats:
                if st.followers is not None:
                    cap = _ensure_utc(st.captured_at)
                    if cap is not None:
                        fol_points.append((cap, int(st.followers)))
        fol_points.sort(key=lambda x: x[0])

        # Sum latest known followers per account at each capture timestamp in window
        win_start = _ensure_utc(window.start_utc) or window.start_utc
        win_end = _ensure_utc(window.end_utc) or window.end_utc
        in_win_dates = sorted({cap.date().isoformat() for cap, _ in fol_points if win_start <= cap <= win_end})
        growth_series: list[dict[str, Any]] = []
        for d_iso in in_win_dates:
            end_of_day = datetime.fromisoformat(f"{d_iso}T23:59:59+00:00")
            day_sum = 0
            any_found = False
            for acc in distinct_accs:
                valid_up_to = [
                    st for st in acc.stats
                    if st.followers is not None and (_ensure_utc(st.captured_at) or win_start) <= end_of_day
                ]
                if valid_up_to:
                    latest_day = max(valid_up_to, key=lambda s: s.captured_at)
                    day_sum += int(latest_day.followers or 0)
                    any_found = True
            if any_found:
                growth_series.append({"date": d_iso, "label": d_iso[5:], "followers": day_sum})

        # Compute follower delta in window
        start_sum = 0
        end_sum = 0
        has_start = False
        has_end = False
        for acc in distinct_accs:
            valid_stats = sorted(
                [st for st in acc.stats if st.followers is not None and _ensure_utc(st.captured_at) is not None],
                key=lambda s: s.captured_at,
            )
            if not valid_stats:
                continue
            before_start = [st for st in valid_stats if (_ensure_utc(st.captured_at) or win_start) <= win_start]
            in_win = [st for st in valid_stats if win_start <= (_ensure_utc(st.captured_at) or win_start) <= win_end]
            end_candidates = [st for st in valid_stats if (_ensure_utc(st.captured_at) or win_end) <= win_end]
            if before_start:
                start_sum += int(before_start[-1].followers or 0)
                has_start = True
            elif in_win:
                start_sum += int(in_win[0].followers or 0)
                has_start = True
            if end_candidates:
                end_sum += int(end_candidates[-1].followers or 0)
                has_end = True
        follower_delta = (end_sum - start_sum) if (has_start and has_end) else None

        return {
            "id": cl.id,
            "display_name": cl.display_name,
            "notes": cl.notes,
            "custom_cpm_rate": cl.custom_cpm_rate,
            "accounts": [_serialize_clipper_account(a) for a in distinct_accs],
            "profile": profile_summary,
            "trust": trust_payload,
            "follower_growth": {
                "delta": follower_delta,
                "series": growth_series,
            },
            "reels": reel_rows,
            "graph_status": runtime.providers.graph.get_clipper_token_status(cl.id),
            "dashboard": dash,
        }


@api_router.post("/clippers/{clipper_id}/refresh-profile")
async def refresh_clipper_profile(
    clipper_id: int,
    range_expr: str = Query(default="30D"),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        cl = sess.scalar(
            select(Clipper)
            .options(selectinload(Clipper.accounts).selectinload(ClipperAccount.stats))
            .where(Clipper.id == clipper_id)
        )
        if cl is None:
            raise HTTPException(status_code=404, detail="Clipper not found")
        targets = [
            (acc.id, acc.instagram_username, acc.owner_id, acc.graph_connected)
            for acc in _distinct_accounts(list(cl.accounts))
            if acc.instagram_username
        ]
    if not targets:
        raise HTTPException(status_code=400, detail="No Instagram handles linked to this clipper.")

    fetched: list[tuple[int, Any]] = []
    failed: list[tuple[int, str, str, str]] = []
    for acc_id, uname, owner_id, is_graph in targets:
        try:
            prof = await runtime.providers.fetch_profile(
                uname,
                owner_id=owner_id,
                graph_clipper_id=clipper_id,
                owner_is_graph_connected=is_graph,
            )
            fetched.append((acc_id, prof))
        except ProviderError as exc:
            failed.append((acc_id, uname, exc.code.value, exc.message))

    with runtime.db.session() as sess:
        for acc_id, prof in fetched:
            acc_obj = sess.get(ClipperAccount, acc_id)
            if acc_obj is not None:
                apply_profile_to_account(acc_obj, prof, session=sess)
        for acc_id, _uname, err_code, err_msg in failed:
            acc_obj = sess.get(ClipperAccount, acc_id)
            if acc_obj is not None:
                record_profile_failure(sess, acc_obj, error_code=err_code, error_message=err_msg)

    errors = [f"@{uname}: {err_msg}" for _, uname, _, err_msg in failed]
    if not fetched and errors:
        raise HTTPException(status_code=502, detail="; ".join(errors))

    detail = await get_clipper_detail(clipper_id, range_expr=range_expr, runtime=runtime)
    detail["profile_refresh_warnings"] = errors
    return detail


@api_router.post("/clippers/bulk-refresh-profile")
async def bulk_refresh_clipper_profiles(
    body: BulkClipperDeleteRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    refreshed = 0
    failed = 0
    for cid in body.clipper_ids:
        try:
            await refresh_clipper_profile(cid, runtime=runtime)
            refreshed += 1
        except HTTPException:
            failed += 1
    return {"ok": True, "refreshed": refreshed, "failed": failed}


@api_router.post("/clippers")
async def create_clipper(body: ClipperCreate, runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    with runtime.db.session() as sess:
        cl = Clipper(
            display_name=body.display_name.strip(),
            notes=body.notes.strip(),
            custom_cpm_rate=body.custom_cpm_rate,
        )
        sess.add(cl)
        sess.flush()
        seen: set[str] = set()
        for raw_handle in body.instagram_usernames:
            clean = raw_handle.strip().lstrip("@").lower()
            if clean and clean not in seen:
                seen.add(clean)
                sess.add(ClipperAccount(clipper_id=cl.id, instagram_username=clean, graph_connected=False))
        cid = cl.id
        cname = cl.display_name
    if seen:
        asyncio.create_task(runtime.scheduler.refresh_due_profiles(force_all=False))
    return {"id": cid, "display_name": cname}


@api_router.patch("/clippers/{clipper_id}")
async def update_clipper(
    clipper_id: int,
    body: ClipperUpdate,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, bool]:
    with runtime.db.session() as sess:
        cl = sess.scalar(
            select(Clipper).options(joinedload(Clipper.accounts)).where(Clipper.id == clipper_id)
        )
        if cl is None:
            raise HTTPException(status_code=404, detail="Clipper not found")
        if body.display_name is not None:
            cl.display_name = body.display_name.strip()
        if body.notes is not None:
            cl.notes = body.notes.strip()
        if body.clear_custom_cpm_rate:
            cl.custom_cpm_rate = None
        elif body.custom_cpm_rate is not None:
            cl.custom_cpm_rate = body.custom_cpm_rate
        if body.instagram_usernames is not None:
            existing_map = {a.instagram_username: a for a in cl.accounts}
            desired = {u.strip().lstrip("@").lower() for u in body.instagram_usernames if u.strip()}
            for acc in list(cl.accounts):
                if acc.instagram_username not in desired:
                    sess.delete(acc)
            for handle in desired:
                if handle not in existing_map:
                    sess.add(ClipperAccount(clipper_id=cl.id, instagram_username=handle, graph_connected=False))
    return {"ok": True}


@api_router.delete("/clippers/{clipper_id}")
async def delete_clipper(
    clipper_id: int,
    delete_reels: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, bool]:
    now = datetime.now(UTC)
    with runtime.db.session() as sess:
        cl = sess.get(Clipper, clipper_id)
        if cl is None:
            raise HTTPException(status_code=404, detail="Clipper not found")
        reels = list(sess.scalars(select(Reel).where(Reel.clipper_id == clipper_id)).all())
        for r in reels:
            if delete_reels and r.deleted_at is None:
                r.deleted_at = now
            r.clipper_id = None
            if not delete_reels and r.deleted_at is None:
                r.status = ReelStatus.NEEDS_OWNER.value
        sess.delete(cl)
    return {"ok": True}


@api_router.post("/clippers/bulk-delete")
async def bulk_delete_clippers(
    body: BulkClipperDeleteRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, int]:
    now = datetime.now(UTC)
    with runtime.db.session() as sess:
        clippers = list(
            sess.scalars(select(Clipper).where(Clipper.id.in_(body.clipper_ids))).all()
        )
        reels = list(
            sess.scalars(select(Reel).where(Reel.clipper_id.in_(body.clipper_ids))).all()
        )
        affected_reels = 0
        for r in reels:
            if r.deleted_at is None:
                affected_reels += 1
                if body.delete_reels:
                    r.deleted_at = now
                else:
                    r.status = ReelStatus.NEEDS_OWNER.value
            r.clipper_id = None
        for cl in clippers:
            sess.delete(cl)
    return {"deleted_clippers": len(clippers), "affected_reels": affected_reels}


@api_router.post("/clippers/{clipper_id}/graph/connect")
async def connect_clipper_graph(
    clipper_id: int,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, str]:
    with runtime.db.session() as sess:
        if sess.get(Clipper, clipper_id) is None:
            raise HTTPException(status_code=404, detail="Clipper not found")
    redirect_uri = f"{runtime.base_url}/oauth/instagram/callback"
    try:
        auth_url, state = runtime.providers.graph.create_oauth_url(clipper_id, redirect_uri)
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    webbrowser.open(auth_url)
    return {"auth_url": auth_url, "state": state, "redirect_uri": redirect_uri}


@api_router.post("/clippers/{clipper_id}/graph/disconnect")
async def disconnect_clipper_graph(
    clipper_id: int,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, bool]:
    from cliptrack.secrets_store import clipper_graph_token_key

    runtime.secrets.delete_secret(clipper_graph_token_key(clipper_id))
    with runtime.db.session() as sess:
        accs = sess.scalars(select(ClipperAccount).where(ClipperAccount.clipper_id == clipper_id)).all()
        for acc in accs:
            acc.graph_connected = False
    return {"ok": True}


def _validate_campaign_rules(
    *,
    view_counting_mode: str,
    view_step: int | None,
    view_tiers: Sequence[ViewTierRule],
) -> tuple[ViewTierRule, ...]:
    if view_counting_mode == "STEP":
        if view_step is None or int(view_step) <= 0:
            raise HTTPException(status_code=400, detail="Step size must be a positive integer.")
        return tuple(view_tiers)
    if view_counting_mode == "TIERS":
        try:
            return validate_view_tiers(view_tiers)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return tuple(view_tiers)


def _campaign_payout_snapshot_dict(cfg: CampaignPayoutConfig) -> dict[str, Any]:
    return {
        "cpm_rate": cfg.cpm_rate,
        "currency": cfg.currency,
        "payout_mode": cfg.payout_mode,
        "count_mode": cfg.count_mode,
        "min_views_for_payout": cfg.min_views_for_payout,
        "max_payout_per_reel": cfg.max_payout_per_reel,
        "count_partial_thousands": cfg.count_partial_thousands,
        "min_total_views": cfg.min_total_views,
        "budget_cap": cfg.budget_cap,
        "view_counting_mode": cfg.view_counting_mode,
        "view_step": cfg.view_step,
        "view_tiers": [{"from_views": t.from_views, "counted_views": t.counted_views} for t in cfg.view_tiers],
    }


def _proposed_config_from_update(camp: Campaign, body: CampaignUpdate) -> CampaignPayoutConfig:
    cur = _campaign_to_payout_config(camp)
    tiers = (
        tuple(ViewTierRule(from_views=t.from_views, counted_views=t.counted_views) for t in body.view_tiers)
        if body.view_tiers is not None
        else cur.view_tiers
    )
    next_mode = body.view_counting_mode if body.view_counting_mode is not None else cur.view_counting_mode
    next_step = None if body.clear_view_step else (body.view_step if body.view_step is not None else cur.view_step)
    validated_tiers = _validate_campaign_rules(
        view_counting_mode=next_mode,
        view_step=next_step,
        view_tiers=tiers,
    )
    return CampaignPayoutConfig(
        campaign_id=cur.campaign_id,
        campaign_name=body.name.strip() if body.name is not None else cur.campaign_name,
        currency=body.currency.upper() if body.currency is not None else cur.currency,
        cpm_rate=body.cpm_rate if body.cpm_rate is not None else cur.cpm_rate,
        payout_mode=body.payout_mode if body.payout_mode is not None else cur.payout_mode,
        count_mode=body.count_mode if body.count_mode is not None else cur.count_mode,
        min_views_for_payout=(
            body.min_views_for_payout if body.min_views_for_payout is not None else cur.min_views_for_payout
        ),
        max_payout_per_reel=(
            None if body.clear_max_payout else (body.max_payout_per_reel if body.max_payout_per_reel is not None else cur.max_payout_per_reel)
        ),
        count_partial_thousands=(
            body.count_partial_thousands if body.count_partial_thousands is not None else cur.count_partial_thousands
        ),
        min_total_views=(
            None if body.clear_min_total_views else (body.min_total_views if body.min_total_views is not None else cur.min_total_views)
        ),
        budget_cap=(
            None if body.clear_budget_cap else (body.budget_cap if body.budget_cap is not None else cur.budget_cap)
        ),
        view_counting_mode=next_mode,
        view_step=next_step,
        view_tiers=validated_tiers,
    )


@api_router.get("/campaigns")
async def list_campaigns(
    range_expr: str = Query(default="Campaign lifetime"),
    verified_only: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> list[dict[str, Any]]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        campaigns = list(
            sess.scalars(
                select(Campaign)
                .options(
                    joinedload(Campaign.view_tiers),
                    joinedload(Campaign.reels),
                )
                .order_by(Campaign.created_at.desc())
            )
            .unique()
            .all()
        )
        camp_payouts, _ = _compute_all_campaign_payouts(
            sess,
            range_expr=range_expr,
            tz_name=tz_name,
            verified_only=verified_only,
        )
        out: list[dict[str, Any]] = []
        for camp in campaigns:
            active_reels = [r for r in camp.reels if r.deleted_at is None]
            cp = camp_payouts[camp.id]
            row = _serialize_campaign_summary(camp)
            row.update(
                {
                    "reel_count": len(active_reels),
                    "gained_views": cp.total_raw_views,
                    "counted_views": cp.total_counted_views,
                    "current_views": sum(rr.current_raw_views for rr in cp.reel_results),
                    "total_payout": cp.total_owed,
                }
            )
            out.append(row)
        return out


@api_router.get("/campaigns/{campaign_id}")
async def get_campaign_detail(
    campaign_id: int,
    range_expr: str = Query(default="Campaign lifetime"),
    verified_only: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        camp = sess.scalar(
            select(Campaign)
            .options(
                joinedload(Campaign.view_tiers),
                joinedload(Campaign.settings_history),
            )
            .where(Campaign.id == campaign_id)
        )
        if camp is None:
            raise HTTPException(status_code=404, detail="Campaign not found")
        dash = _build_dashboard_payload(
            sess,
            range_expr=range_expr,
            campaign_id=campaign_id,
            clipper_id=None,
            verified_only=verified_only,
            runtime=runtime,
        )
        camp_payouts, _ = _compute_all_campaign_payouts(
            sess,
            range_expr=range_expr,
            tz_name=tz_name,
            verified_only=verified_only,
            campaign_id=campaign_id,
        )
        camp_payload = _serialize_campaign_summary(camp)
        camp_payload["settings_history"] = [
            {
                "id": h.id,
                "changed_at": _ensure_utc(h.changed_at).isoformat() if h.changed_at else None,
                "old_values": json.loads(h.old_values),
                "new_values": json.loads(h.new_values),
            }
            for h in camp.settings_history[:25]
        ]
        return {
            "campaign": camp_payload,
            "payout_summary": _serialize_payout_result(camp_payouts[campaign_id]),
            "dashboard": dash,
        }


@api_router.post("/campaigns/{campaign_id}/preview-payout")
async def preview_campaign_edit_payout(
    campaign_id: int,
    body: CampaignUpdate,
    range_expr: str = Query(default="Campaign lifetime"),
    verified_only: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        camp = sess.scalar(
            select(Campaign)
            .options(
                joinedload(Campaign.view_tiers),
                joinedload(Campaign.reels).joinedload(Reel.clipper),
                joinedload(Campaign.reels).joinedload(Reel.snapshots),
                joinedload(Campaign.reels).joinedload(Reel.flags),
            )
            .where(Campaign.id == campaign_id)
        )
        if camp is None:
            raise HTTPException(status_code=404, detail="Campaign not found")

        win = _resolve_window(sess, range_expr, tz_name, campaign_id=camp.id)
        before_cfg = _campaign_to_payout_config(camp)
        after_cfg = _proposed_config_from_update(camp, body)
        active_reels = [r for r in camp.reels if r.deleted_at is None]
        inputs = _reels_to_payout_inputs(active_reels)
        opts = PayoutOptions(verified_only=verified_only)

        before_res = compute_campaign_payout(before_cfg, inputs, win, opts)
        after_res = compute_campaign_payout(after_cfg, inputs, win, opts)

        old_snap = _campaign_payout_snapshot_dict(before_cfg)
        new_snap = _campaign_payout_snapshot_dict(after_cfg)
        payout_changed = old_snap != new_snap

        before_map = {sh.clipper_id: sh for sh in before_res.clipper_shares}
        after_map = {sh.clipper_id: sh for sh in after_res.clipper_shares}
        all_cids = list(dict.fromkeys(list(before_map.keys()) + list(after_map.keys())))
        clipper_diffs = []
        for cid in all_cids:
            bsh = before_map.get(cid)
            ash = after_map.get(cid)
            b_cents = bsh.payout_cents if bsh else 0
            a_cents = ash.payout_cents if ash else 0
            clipper_diffs.append(
                {
                    "clipper_id": cid,
                    "clipper_name": (ash.clipper_name if ash else (bsh.clipper_name if bsh else "Unassigned")),
                    "before_payout": cents_to_amount(b_cents),
                    "after_payout": cents_to_amount(a_cents),
                    "difference": cents_to_amount(a_cents - b_cents),
                    "before_counted_views": bsh.counted_views if bsh else 0,
                    "after_counted_views": ash.counted_views if ash else 0,
                }
            )
        clipper_diffs.sort(key=lambda item: abs(item["difference"]), reverse=True)

        diff_cents = after_res.total_owed_cents - before_res.total_owed_cents
        return {
            "payout_fields_changed": payout_changed,
            "currency": after_cfg.currency,
            "window_label": win.label,
            "before_owed": before_res.total_owed,
            "after_owed": after_res.total_owed,
            "difference": cents_to_amount(diff_cents),
            "before_counted_views": before_res.total_counted_views,
            "after_counted_views": after_res.total_counted_views,
            "clipper_diffs": clipper_diffs,
        }


@api_router.post("/campaigns")
async def create_campaign(body: CampaignCreate, runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    tiers = _validate_campaign_rules(
        view_counting_mode=body.view_counting_mode,
        view_step=body.view_step,
        view_tiers=[ViewTierRule(from_views=t.from_views, counted_views=t.counted_views) for t in body.view_tiers],
    )
    with runtime.db.session() as sess:
        camp = Campaign(
            name=body.name.strip(),
            cpm_rate=body.cpm_rate,
            min_views_for_payout=body.min_views_for_payout,
            max_payout_per_reel=body.max_payout_per_reel,
            count_mode=body.count_mode,
            payout_mode=body.payout_mode,
            count_partial_thousands=body.count_partial_thousands,
            min_total_views=body.min_total_views,
            budget_cap=body.budget_cap,
            view_counting_mode=body.view_counting_mode,
            view_step=body.view_step,
            start_date=_ensure_utc(body.start_date) or datetime.now(UTC),
            end_date=_ensure_utc(body.end_date),
            status=body.status,
            currency=body.currency.upper(),
        )
        sess.add(camp)
        sess.flush()
        for t in tiers:
            sess.add(CampaignViewTier(campaign_id=camp.id, from_views=t.from_views, counted_views=t.counted_views))
        sess.flush()
        return {"id": camp.id, "name": camp.name}


@api_router.patch("/campaigns/{campaign_id}")
async def update_campaign(
    campaign_id: int,
    body: CampaignUpdate,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, bool]:
    with runtime.db.session() as sess:
        camp = sess.scalar(
            select(Campaign).options(joinedload(Campaign.view_tiers)).where(Campaign.id == campaign_id)
        )
        if camp is None:
            raise HTTPException(status_code=404, detail="Campaign not found")

        old_cfg = _campaign_to_payout_config(camp)
        new_cfg = _proposed_config_from_update(camp, body)
        old_snap = _campaign_payout_snapshot_dict(old_cfg)
        new_snap = _campaign_payout_snapshot_dict(new_cfg)

        if body.name is not None:
            camp.name = body.name.strip()
        camp.cpm_rate = new_cfg.cpm_rate
        camp.min_views_for_payout = new_cfg.min_views_for_payout
        camp.max_payout_per_reel = new_cfg.max_payout_per_reel
        camp.count_mode = new_cfg.count_mode
        camp.payout_mode = new_cfg.payout_mode
        camp.count_partial_thousands = new_cfg.count_partial_thousands
        camp.min_total_views = new_cfg.min_total_views
        camp.budget_cap = new_cfg.budget_cap
        camp.view_counting_mode = new_cfg.view_counting_mode
        camp.view_step = new_cfg.view_step
        camp.currency = new_cfg.currency

        if body.view_tiers is not None:
            for existing_t in list(camp.view_tiers):
                sess.delete(existing_t)
            sess.flush()
            for t in new_cfg.view_tiers:
                sess.add(CampaignViewTier(campaign_id=camp.id, from_views=t.from_views, counted_views=t.counted_views))

        if body.start_date is not None:
            camp.start_date = _ensure_utc(body.start_date) or camp.start_date
        if body.clear_end_date:
            camp.end_date = None
        elif body.end_date is not None:
            camp.end_date = _ensure_utc(body.end_date)
        if body.status is not None:
            camp.status = body.status

        if old_snap != new_snap:
            sess.add(
                CampaignSettingsHistory(
                    campaign_id=camp.id,
                    old_values=json.dumps(old_snap),
                    new_values=json.dumps(new_snap),
                )
            )
    return {"ok": True}


@api_router.delete("/campaigns/{campaign_id}")
async def delete_campaign(campaign_id: int, runtime: AppRuntime = Depends(get_runtime)) -> dict[str, bool]:
    with runtime.db.session() as sess:
        camp = sess.get(Campaign, campaign_id)
        if camp is None:
            raise HTTPException(status_code=404, detail="Campaign not found")
        sess.delete(camp)
    return {"ok": True}


@api_router.get("/reports/payouts")
async def payout_report(
    range_expr: str = Query(default="Campaign lifetime"),
    campaign_id: int | None = Query(default=None),
    clipper_id: int | None = Query(default=None),
    verified_only: bool = Query(default=False),
    format_type: str = Query(default="json", alias="format"),
    runtime: AppRuntime = Depends(get_runtime),
) -> Any:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        window = _resolve_window(sess, range_expr, tz_name, campaign_id=campaign_id)
        camp_payouts, _ = _compute_all_campaign_payouts(
            sess,
            range_expr=range_expr,
            tz_name=tz_name,
            verified_only=verified_only,
            campaign_id=campaign_id,
        )

        rows: list[dict[str, Any]] = []
        for cp in camp_payouts.values():
            for sh in cp.clipper_shares:
                if clipper_id is not None and sh.clipper_id != clipper_id:
                    continue
                rows.append(
                    {
                        "campaign_id": cp.campaign_id,
                        "campaign_name": cp.campaign_name,
                        "payout_mode": cp.payout_mode,
                        "view_counting_mode": cp.view_counting_mode,
                        "window_label": cp.window_label,
                        "currency": cp.currency,
                        "clipper_id": sh.clipper_id,
                        "clipper_name": sh.clipper_name,
                        "cpm_rate": sh.cpm_rate,
                        "uses_custom_rate": sh.uses_custom_rate,
                        "share_percent": sh.share_percent,
                        "reel_count": sh.reel_count,
                        "eligible_reels": sh.eligible_reels,
                        "excluded_reels": sh.excluded_reels,
                        "gained_views": sh.raw_views,
                        "counted_views": sh.counted_views,
                        "verified_views": sh.verified_views,
                        "scraped_views": sh.scraped_views,
                        "manual_views": sh.manual_views,
                        "payout": sh.payout,
                    }
                )
        rows.sort(key=lambda x: (x["payout"], x["counted_views"]), reverse=True)
        summaries = {cid: _serialize_payout_result(cp) for cid, cp in camp_payouts.items()}

    if format_type == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "Campaign",
                "Payout Mode",
                "Counting Mode",
                "Window",
                "Clipper",
                "Currency",
                "Rate",
                "Share %",
                "Reels",
                "Eligible Reels",
                "Excluded Reels",
                "Raw Views",
                "Counted Views",
                "Verified Views",
                "Scraped Views",
                "Manual Views",
                "Payout Owed",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r["campaign_name"],
                    r["payout_mode"],
                    r["view_counting_mode"],
                    r["window_label"],
                    r["clipper_name"],
                    r["currency"],
                    r["cpm_rate"],
                    r["share_percent"],
                    r["reel_count"],
                    r["eligible_reels"],
                    r["excluded_reels"],
                    r["gained_views"],
                    r["counted_views"],
                    r["verified_views"],
                    r["scraped_views"],
                    r["manual_views"],
                    r["payout"],
                ]
            )
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="cliptrack-payouts.csv"'},
        )

    return {
        "window": {"label": window.label},
        "verified_only": verified_only,
        "rows": rows,
        "campaign_summaries": summaries,
    }


@api_router.get("/settings")
async def get_settings(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    with runtime.db.session() as sess:
        settings = load_settings(sess)
        active_reels = (
            sess.query(Reel)
            .filter(
                Reel.deleted_at.is_(None),
                Reel.status.in_(["queued", "active", "flagged", "needs_owner"]),
            )
            .count()
        )
    rate_cfg = rate_config_from_settings(settings)
    cycle = estimate_full_cycle_minutes(active_reels, rate_cfg)
    return {
        "settings": settings,
        "cycle_estimate": cycle,
        "start_with_windows": is_start_with_windows_enabled(),
        "session_status": runtime.providers.session.get_session_status(),
        "meta_configured": runtime.providers.graph.has_app_credentials(),
        "meta_app_id": runtime.secrets.get_secret(KEY_META_APP_ID) or "",
        "provider_health": runtime.providers.health_snapshot(),
        "ytdlp_status": runtime.providers.ytdlp.update_status,
        "data_dir": str(runtime.config.data_dir),
    }


@api_router.patch("/settings")
async def update_settings(
    body: SettingsUpdateRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    updates = body.model_dump(exclude_none=True)
    start_win = updates.pop("start_with_windows", None)
    if start_win is not None:
        set_start_with_windows(bool(start_win))

    if "timezone" in updates:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(str(updates["timezone"]))
        except ZoneInfoNotFoundError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid timezone: {updates['timezone']}") from exc

    with runtime.db.session() as sess:
        saved = save_settings(sess, updates)

    runtime.providers.update_rate_config(rate_config_from_settings(saved))
    if isinstance(saved.get("provider_order"), list):
        runtime.providers.set_provider_order([str(p) for p in saved["provider_order"]])
    runtime.scheduler.set_paused(bool(saved.get("tracking_paused", False)))
    return await get_settings(runtime)


@api_router.post("/settings/burner-login")
async def burner_login(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    try:
        status_res = await runtime.providers.session.interactive_login(timeout_sec=300)
        runtime.providers.health["session"].record_success()
        runtime.providers.health["ytdlp"].record_success()
        runtime.providers.scrape_limiter.clear_pause()
        return {"ok": True, "session_status": status_res}
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail=f"{exc.code.value}: {exc.message}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Login failed: {exc}") from exc


@api_router.post("/settings/burner-validate")
async def burner_validate(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    try:
        status_res = await runtime.providers.session.validate_session()
        runtime.providers.health["session"].record_success()
        runtime.providers.health["ytdlp"].record_success()
        runtime.providers.scrape_limiter.clear_pause()
        return {"ok": True, "session_status": status_res}
    except ProviderError as exc:
        if exc.code in (
            exc.code.AUTH_FAILED,
            exc.code.CHECKPOINT_REQUIRED,
        ):
            runtime.providers.health["session"].record_failure(
                exc.message, is_auth_or_checkpoint=True
            )
        raise HTTPException(status_code=400, detail=f"{exc.code.value}: {exc.message}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Validation failed: {exc}") from exc


@api_router.post("/settings/burner-logout")
async def burner_logout(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, bool]:
    runtime.providers.session.clear_session()
    return {"ok": True}


@api_router.post("/settings/meta-credentials")
async def save_meta_credentials(
    body: MetaCredentialsRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, bool]:
    runtime.secrets.set_secret(KEY_META_APP_ID, body.app_id.strip())
    runtime.secrets.set_secret(KEY_META_APP_SECRET, body.app_secret.strip())
    return {"ok": True}


@api_router.post("/providers/test")
async def test_provider_endpoint(
    body: ProviderTestRequest,
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    try:
        normalize_instagram_url(body.test_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    res = await runtime.providers.test_provider(
        body.provider,
        body.test_url,
        graph_clipper_id=body.clipper_id,
    )
    return {
        "provider": res.provider,
        "ok": res.ok,
        "latency_ms": res.latency_ms,
        "error_code": res.error_code,
        "error_message": res.error_message,
        "views": res.views,
        "owner_username": res.owner_username,
    }


@api_router.post("/sync/refresh-all")
async def refresh_all_now(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    asyncio.create_task(runtime.scheduler.run_due_refresh(reason="manual_refresh_all", force_all=True))
    return {"started": True}


@api_router.post("/sync/pause")
async def toggle_pause(
    paused: bool = Query(...),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, bool]:
    runtime.scheduler.set_paused(paused)
    with runtime.db.session() as sess:
        save_settings(sess, {"tracking_paused": paused})
    return {"paused": paused}


@api_router.post("/settings/demo-data")
async def load_demo_data_endpoint(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, int]:
    with runtime.db.session() as sess:
        return load_demo_data(sess)


@api_router.get("/backups")
async def get_backups(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    return {
        "backups_dir": str(runtime.config.backups_dir),
        "items": list_backups(runtime.config.backups_dir),
    }


@api_router.post("/backups/create")
async def create_backup_now(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, str]:
    path = create_sqlite_backup(runtime.config.db_path, runtime.config.backups_dir, daily_slot=False)
    return {"path": str(path), "filename": path.name}


@api_router.post("/backups/export")
async def export_backup_to_path(
    dest_path: str = Query(...),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, str]:
    tmp = create_sqlite_backup(runtime.config.db_path, runtime.config.backups_dir, daily_slot=False)
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(tmp, dest)
    return {"exported_to": str(dest)}


@api_router.post("/backups/restore")
async def restore_backup_from_path(
    source_path: str = Query(...),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, str]:
    try:
        safety = validate_and_restore_sqlite(
            Path(source_path),
            runtime.config.db_path,
            runtime.config.backups_dir,
        )
        return {"restored": "ok", "safety_backup": str(safety)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@public_router.get("/oauth/instagram/callback", response_class=HTMLResponse)
async def instagram_oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    runtime: AppRuntime = Depends(get_runtime),
) -> Response:
    if error:
        return HTMLResponse(
            f"""<!doctype html><html><body style="font-family:system-ui;background:#0b1020;color:#e5e7eb;padding:40px;">
            <h2>Instagram authorization failed</h2><p>{error}: {error_description or ""}</p>
            <p>You can close this tab and return to ClipTrack.</p></body></html>""",
            status_code=400,
        )
    if not code or not state:
        return HTMLResponse("<h3>Missing code or state parameter.</h3>", status_code=400)

    try:
        info = await runtime.providers.graph.complete_oauth_callback(code, state)
        clipper_id = int(info["clipper_id"])
        username = str(info.get("username") or "").lower().lstrip("@")
        ig_user_id = str(info.get("ig_user_id") or "")
        with runtime.db.session() as sess:
            accs = sess.scalars(
                select(ClipperAccount).where(ClipperAccount.clipper_id == clipper_id)
            ).all()
            matched = False
            for acc in accs:
                if not username or acc.instagram_username == username:
                    acc.graph_connected = True
                    acc.ig_user_id = ig_user_id
                    matched = True
            if not matched and username:
                sess.add(
                    ClipperAccount(
                        clipper_id=clipper_id,
                        instagram_username=username,
                        graph_connected=True,
                        ig_user_id=ig_user_id,
                    )
                )
        return HTMLResponse(
            f"""<!doctype html><html><body style="font-family:system-ui;background:#070b14;color:#f1f5f9;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;">
            <div style="background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.16);border-radius:20px;padding:32px 40px;max-width:440px;text-align:center;">
            <h2 style="margin:0 0 10px;color:#22d3ee;">Connected @{username or "Instagram"}</h2>
            <p style="margin:0;color:#cbd5e1;">ClipTrack received your Instagram Graph API token. You can close this tab now.</p>
            </div></body></html>"""
        )
    except ProviderError as exc:
        return HTMLResponse(
            f"""<!doctype html><html><body style="font-family:system-ui;background:#0b1020;color:#fca5a5;padding:40px;">
            <h2>Authorization error</h2><p>{exc.message}</p></body></html>""",
            status_code=400,
        )


@api_router.post("/export")
async def export_data(
    body: dict[str, Any],
    runtime: AppRuntime = Depends(get_runtime),
) -> Any:
    """Generate CSV (UTF-8 BOM + CRLF) or XLSX (openpyxl) in a worker thread with formula neutralization."""
    import asyncio as _asyncio

    from fastapi.responses import Response
    from pydantic import BaseModel

    from cliptrack.services.export_service import (
        ExportPayload,
        build_suggested_export_name,
        format_iso_in_tz,
        generate_and_write_export,
    )

    class _Req(BaseModel):
        scope: str = "reels"
        format: str = "csv"
        range_expr: str = "7D"
        campaign_id: int | None = None
        clipper_id: int | None = None
        needs_manual_only: bool = False
        verified_only: bool = False
        reel_ids: list[int] | None = None
        export_all: bool = False
        dest_path: str | None = None

    req = _Req.model_validate(body)
    fmt = "xlsx" if str(req.format).lower() == "xlsx" else "csv"

    with runtime.db.session() as sess:
        settings = load_settings(sess)
        tz_name = str(settings.get("timezone", "Asia/Calcutta"))
        currency = str(settings.get("currency", "USD"))

    payload: ExportPayload
    range_label = req.range_expr

    if req.scope == "reels":
        if req.export_all:
            res = await list_reels(
                range_expr=req.range_expr,
                campaign_id=None,
                clipper_id=None,
                status_filter=None,
                needs_manual_only=False,
                verified_only=False,
                runtime=runtime,
            )
        else:
            res = await list_reels(
                range_expr=req.range_expr,
                campaign_id=req.campaign_id,
                clipper_id=req.clipper_id,
                status_filter=None,
                needs_manual_only=req.needs_manual_only,
                verified_only=req.verified_only,
                runtime=runtime,
            )
        items = res["items"]
        if req.reel_ids:
            wanted = set(req.reel_ids)
            items = [r for r in items if r["id"] in wanted]
        range_label = res["window"]["label"]
        headers = [
            "Shortcode",
            "URL",
            "Campaign",
            "Clipper",
            "Owner",
            "Posted",
            "Submitted",
            "Current Views",
            "Raw Views",
            "Counted Views",
            "24h Velocity",
            "Status",
            "Flags",
            "Fetch State",
            "Source",
            "Confidence",
            "Payout",
            "Currency",
            "Last Error",
        ]
        rows = [
            [
                r["shortcode"],
                r["url"],
                r["campaign_name"],
                r["clipper_name"],
                r["owner_username"] or "",
                format_iso_in_tz(r["posted_at"], tz_name),
                format_iso_in_tz(r["submitted_at"], tz_name),
                int(r["current_views"]),
                int(r["gained_views"]),
                int(r.get("counted_views", r["gained_views"])),
                int(r["velocity_24h"]),
                r["status"],
                "; ".join(f["type"] for f in r["flags"] if not f["resolved"]),
                r["fetch_state"],
                r["source_provider"] or "",
                r["confidence"] or "",
                round(float(r["payout"]), 2),
                currency,
                r["last_error"] or "",
            ]
            for r in items
        ]
        payload = ExportPayload(headers=headers, rows=rows, sheet_title="Reels")

    elif req.scope == "clippers":
        items = await list_clippers(range_expr=req.range_expr, verified_only=req.verified_only, runtime=runtime)
        headers = [
            "Clipper",
            "Handles",
            "Reels",
            "Gained Views",
            "Current Views",
            "Payout",
            "Currency",
            "Custom CPM",
            "Followers",
            "Followers As Of",
            "Followers Source",
            "Trust Score",
        ]
        rows = [
            [
                c["display_name"],
                ", ".join(f"@{a['instagram_username']}" for a in c.get("accounts", [])),
                int(c["reel_count"]),
                int(c["gained_views"]),
                int(c["current_views"]),
                round(float(c["payout_owed"]), 2),
                currency,
                float(c["custom_cpm_rate"]) if c.get("custom_cpm_rate") is not None else "",
                int(c["profile"]["followers_count"]) if (c.get("profile") or {}).get("followers_count") is not None else "",
                (c.get("profile") or {}).get("profile_fetched_at") or "",
                ", ".join(
                    f"@{a['instagram_username']}:{a.get('confidence', 'scraped')}"
                    for a in c.get("accounts", [])
                ),
                int(c["trust"]["score"]) if (c.get("trust") or {}).get("score") is not None else "",
            ]
            for c in items
        ]
        payload = ExportPayload(headers=headers, rows=rows, sheet_title="Clippers")

    elif req.scope == "campaigns":
        items = await list_campaigns(range_expr=req.range_expr, verified_only=req.verified_only, runtime=runtime)
        headers = ["Campaign", "Status", "Payout Mode", "Counting Mode", "CPM", "Currency", "Reels", "Raw Views", "Counted Views", "Total Payout"]
        rows = [
            [
                c["name"],
                c["status"],
                c["payout_mode"],
                c["view_counting_mode"],
                round(float(c["cpm_rate"]), 2),
                c["currency"],
                int(c["reel_count"]),
                int(c["gained_views"]),
                int(c.get("counted_views", c["gained_views"])),
                round(float(c["total_payout"]), 2),
            ]
            for c in items
        ]
        payload = ExportPayload(headers=headers, rows=rows, sheet_title="Campaigns")

    elif req.scope == "campaign_payouts":
        if req.campaign_id is None:
            raise HTTPException(status_code=400, detail="campaign_id is required for campaign_payouts export.")
        detail = await get_campaign_detail(
            campaign_id=req.campaign_id,
            range_expr=req.range_expr,
            verified_only=req.verified_only,
            runtime=runtime,
        )
        summary = detail["payout_summary"]
        range_label = summary["window_label"]
        camp_curr = detail["campaign"]["currency"]
        headers = ["Clipper", "Reels", "Eligible Reels", "Raw Views", "Counted Views", "Share %", "Rate", "Owed", "Currency", "Payout Mode", "Counting Mode", "Window"]
        rows = [
            [
                s["clipper_name"],
                int(s["reel_count"]),
                int(s["eligible_reels"]),
                int(s["raw_views"]),
                int(s["counted_views"]),
                round(float(s["share_percent"]), 2),
                round(float(s["cpm_rate"]), 2),
                round(float(s["payout"]), 2),
                camp_curr,
                summary["payout_mode"],
                summary["view_counting_mode"],
                summary["window_label"],
            ]
            for s in summary["clipper_shares"]
        ]
        payload = ExportPayload(headers=headers, rows=rows, sheet_title="Campaign Payouts")

    elif req.scope == "dashboard":
        dash = await get_dashboard(
            range_expr=req.range_expr,
            campaign_id=req.campaign_id,
            clipper_id=req.clipper_id,
            verified_only=req.verified_only,
            runtime=runtime,
        )
        range_label = dash["window"]["label"]
        headers = ["Date", "Daily Gained Views", "Cumulative Views", "Currency", "Range Total Views", "Range Gained", "Range Payout Owed"]
        k = dash["kpis"]
        rows = [
            [
                pt["date"],
                int(pt["gained_views"]),
                int(pt["cumulative_views"]),
                dash["currency"],
                int(k["total_views_in_range"]),
                int(k["views_gained"]),
                round(float(k["payout_owed"]), 2),
            ]
            for pt in dash["daily_series"]
        ]
        payload = ExportPayload(headers=headers, rows=rows, sheet_title="Dashboard")

    elif req.scope == "trash":
        trash_items = await list_trash_reels(runtime=runtime)
        headers = ["Shortcode", "URL", "Campaign", "Clipper", "Owner", "Current Views", "Snapshots", "Deleted At"]
        rows = [
            [
                t["shortcode"],
                t["url"],
                t["campaign_name"],
                t["clipper_name"],
                t["owner_username"] or "",
                int(t["current_views"]),
                int(t["snapshot_count"]),
                format_iso_in_tz(t["deleted_at"], tz_name),
            ]
            for t in trash_items
        ]
        payload = ExportPayload(headers=headers, rows=rows, sheet_title="Trash")

    elif req.scope == "audit":
        from cliptrack.models import CampaignSettingsHistory

        with runtime.db.session() as sess:
            hist_rows = list(
                sess.scalars(
                    select(CampaignSettingsHistory).order_by(CampaignSettingsHistory.changed_at.desc()).limit(500)
                ).all()
            )
        headers = ["Campaign ID", "Changed At", "Old Values", "New Values"]
        rows = [
            [
                h.campaign_id,
                format_iso_in_tz(h.changed_at, tz_name),
                h.old_values_json,
                h.new_values_json,
            ]
            for h in hist_rows
        ]
        payload = ExportPayload(headers=headers, rows=rows, sheet_title="Audit Log")
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported export scope: {req.scope}")

    suggested = build_suggested_export_name(req.scope, range_label, fmt)
    dest = Path(req.dest_path) if req.dest_path else None
    try:
        raw_bytes, row_count = await _asyncio.to_thread(generate_and_write_export, payload, fmt, dest)
    except OSError as exc:
        raise HTTPException(status_code=409, detail=f"Could not write export file: {exc}") from exc

    if dest is not None:
        return {"ok": True, "path": str(dest), "filename": dest.name, "rows": row_count, "bytes": len(raw_bytes)}

    media_type = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if fmt == "xlsx"
        else "text/csv; charset=utf-8"
    )
    return Response(
        content=raw_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{suggested}"',
            "X-Export-Rows": str(row_count),
        },
    )


@api_router.get("/fx/usd-inr")
async def get_fx_usd_inr(
    force_refresh: bool = Query(default=False),
    runtime: AppRuntime = Depends(get_runtime),
) -> dict[str, Any]:
    from cliptrack.services.fx import get_usd_to_inr_rate

    def _work() -> dict[str, Any]:
        with runtime.db.session() as sess:
            return get_usd_to_inr_rate(sess, force_refresh=force_refresh)

    return await asyncio.to_thread(_work)


@api_router.get("/version")
async def get_app_version(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    from cliptrack.version import read_app_version

    return {
        "version": read_app_version(),
        "dev_mode": runtime.config.dev_mode,
        "safe_mode_reason": runtime.safe_mode_reason,
    }


@api_router.get("/update/status")
async def get_update_status(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    if runtime.updater is None:
        from cliptrack.version import read_app_version

        return {
            "state": "UP_TO_DATE",
            "is_locked": False,
            "current_version": read_app_version(),
        }
    return runtime.updater.status.to_dict()


@api_router.post("/update/check")
async def trigger_update_check(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    if runtime.updater is None:
        raise HTTPException(status_code=503, detail="Updater not initialized.")
    status_obj = await runtime.updater.check_now(is_startup=False)
    if status_obj.is_locked:
        runtime.scheduler.set_paused(True)
    return status_obj.to_dict()


@api_router.post("/update/start")
async def start_update_install(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, Any]:
    if runtime.updater is None:
        raise HTTPException(status_code=503, detail="Updater not initialized.")
    try:
        return await runtime.updater.start_update_install()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api_router.post("/app/quit")
async def request_app_quit(runtime: AppRuntime = Depends(get_runtime)) -> dict[str, bool]:
    if runtime.updater is not None and runtime.updater.on_before_exit is not None:
        runtime.updater.on_before_exit()
    return {"ok": True}
