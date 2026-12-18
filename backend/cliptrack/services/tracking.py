"""Core application tracking services: settings, paste flow, auto-clipper, snapshot ingestion, due scheduling."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from cliptrack.core.analytics import (
    SnapshotPoint,
    check_ownership_match,
    detect_fraud_spike,
    detect_ratio_outlier,
    detect_view_drop_anomaly,
)
from cliptrack.core.queue import QueuedReelCandidate, RateLimitConfig, sort_priority_candidates
from cliptrack.core.urls import normalize_instagram_url
from cliptrack.models import (
    AccountStat,
    Campaign,
    Clipper,
    ClipperAccount,
    ConfidenceLevel,
    FetchState,
    Flag,
    FlagType,
    Reel,
    ReelStatus,
    Setting,
    Snapshot,
    SnapshotMetric,
)
from cliptrack.providers.base import ProfileFetchResult, ReelFetchResult

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS: dict[str, Any] = {
    "timezone": "Asia/Calcutta",
    "currency": "USD",
    "theme": "dark",
    "tracking_days": 30,
    "refresh_young_hours": 3.0,
    "refresh_mid_hours": 12.0,
    "refresh_old_hours": 24.0,
    "refresh_followers_hours": 24.0,
    "unavailable_days": 3,
    "min_delay_sec": 0.8,
    "max_delay_sec": 2.0,
    "max_per_hour": 150,
    "max_per_day": 1500,
    "pause_on_block_minutes": 60,
    "provider_order": ["session", "ytdlp"],
    "tracking_paused": False,
    "auto_create_clippers": True,
    "copy_format": "blank_line",
    "remote_access_enabled": False,
    "remote_access_port": 47842,
    "remote_bind_lan": True,
}


def load_settings(session: Session) -> dict[str, Any]:
    rows = session.scalars(select(Setting)).all()
    merged = dict(DEFAULT_SETTINGS)
    for row in rows:
        try:
            merged[row.key] = json.loads(row.value)
        except json.JSONDecodeError:
            merged[row.key] = row.value
    return merged


def save_settings(session: Session, updates: dict[str, Any]) -> dict[str, Any]:
    for key, val in updates.items():
        if key not in DEFAULT_SETTINGS:
            continue
        encoded = json.dumps(val)
        existing = session.get(Setting, key)
        if existing is None:
            session.add(Setting(key=key, value=encoded))
        else:
            existing.value = encoded
    session.flush()
    return load_settings(session)


def rate_config_from_settings(settings: dict[str, Any]) -> RateLimitConfig:
    min_d = float(settings.get("min_delay_sec", 0.8))
    max_d = max(min_d, float(settings.get("max_delay_sec", 2.0)))
    return RateLimitConfig(
        min_delay_sec=min_d,
        max_delay_sec=max_d,
        max_per_hour=int(settings.get("max_per_hour", 150)),
        max_per_day=int(settings.get("max_per_day", 1500)),
        pause_on_block_minutes=int(settings.get("pause_on_block_minutes", 60)),
    )


def _clean_username(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip().lstrip("@").lower()
    if not cleaned or cleaned.isdigit():
        return None
    return cleaned


def find_or_create_clipper_for_owner(
    session: Session,
    *,
    owner_id: str | None,
    owner_username: str | None,
    auto_create: bool = True,
) -> int | None:
    """Concurrency-safe find-or-create for a clipper by owner_id first, then lowercase handle.

    - Never creates a profile from a numeric ID when owner_username is missing/numeric.
    - Updates instagram_username on an existing account when owner_id matches and handle changed.
    - Uses a SAVEPOINT + IntegrityError retry so concurrent workers cannot create duplicates.
    """
    handle = _clean_username(owner_username)
    clean_oid = owner_id.strip() if owner_id and owner_id.strip() else None

    def _lookup_existing() -> ClipperAccount | None:
        if clean_oid:
            by_oid = session.scalar(
                select(ClipperAccount).where(ClipperAccount.owner_id == clean_oid)
            )
            if by_oid is not None:
                if handle and by_oid.instagram_username != handle:
                    conflict = session.scalar(
                        select(ClipperAccount).where(
                            ClipperAccount.instagram_username == handle,
                            ClipperAccount.id != by_oid.id,
                        )
                    )
                    if conflict is None:
                        by_oid.instagram_username = handle
                return by_oid
        if handle:
            by_handle = session.scalar(
                select(ClipperAccount).where(ClipperAccount.instagram_username == handle)
            )
            if by_handle is not None:
                if clean_oid and not by_handle.owner_id:
                    by_handle.owner_id = clean_oid
                return by_handle
        return None

    existing = _lookup_existing()
    if existing is not None:
        session.flush()
        return existing.clipper_id

    if not auto_create or handle is None:
        return None

    try:
        with session.begin_nested():
            clipper = Clipper(
                display_name=handle,
                notes="",
                auto_created=True,
            )
            session.add(clipper)
            session.flush()
            acc = ClipperAccount(
                clipper_id=clipper.id,
                instagram_username=handle,
                owner_id=clean_oid,
                graph_connected=False,
            )
            session.add(acc)
            session.flush()
            return clipper.id
    except IntegrityError:
        # Another concurrent transaction inserted the same handle or owner_id first
        winner = _lookup_existing()
        if winner is not None:
            return winner.clipper_id
        raise


def submit_reels_batch(
    session: Session,
    *,
    links_text: str,
    campaign_id: int,
    clipper_id: int | None,
    tracking_days: int = 30,
) -> dict[str, Any]:
    """Parse pasted links, dedupe before fetching, restore soft-deleted reels, and queue new reels."""
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError(f"Campaign {campaign_id} not found.")
    if clipper_id is not None and session.get(Clipper, clipper_id) is None:
        raise ValueError(f"Clipper {clipper_id} not found.")

    lines = [ln.strip() for ln in links_text.splitlines() if ln.strip()]
    created_ids: list[int] = []
    restored_ids: list[int] = []
    already_tracked: list[dict[str, Any]] = []
    invalid_lines: list[str] = []
    seen_in_batch: set[str] = set()
    now = datetime.now(UTC)

    for idx, line in enumerate(lines, start=1):
        try:
            normalized = normalize_instagram_url(line)
        except ValueError as exc:
            invalid_lines.append(f"Line {idx} ({line[:48]}): {exc}")
            continue

        if normalized.shortcode in seen_in_batch:
            # Collapse duplicates inside the same paste silently
            continue
        seen_in_batch.add(normalized.shortcode)

        existing = session.scalar(
            select(Reel).where(Reel.shortcode == normalized.shortcode)
        )
        if existing is not None:
            if existing.deleted_at is not None:
                # Restore soft-deleted reel instead of re-creating
                existing.deleted_at = None
                existing.campaign_id = campaign_id
                existing.clipper_id = clipper_id
                existing.status = ReelStatus.QUEUED.value
                existing.fetch_state = FetchState.QUEUED.value
                existing.needs_manual_check = False
                existing.last_error = None
                existing.last_error_code = None
                existing.submitted_at = now
                existing.tracking_ends_at = (existing.posted_at or now) + timedelta(days=tracking_days)
                session.flush()
                restored_ids.append(existing.id)
            else:
                already_tracked.append(
                    {
                        "id": existing.id,
                        "shortcode": existing.shortcode,
                        "url": existing.url,
                    }
                )
            continue

        reel = Reel(
            shortcode=normalized.shortcode,
            url=normalized.canonical_url,
            campaign_id=campaign_id,
            clipper_id=clipper_id,
            submitted_at=now,
            status=ReelStatus.QUEUED.value,
            fetch_state=FetchState.QUEUED.value,
            tracking_ends_at=now + timedelta(days=tracking_days),
            needs_manual_check=False,
        )
        session.add(reel)
        session.flush()
        created_ids.append(reel.id)

    summary_parts = [f"{len(created_ids)} added"]
    if already_tracked:
        summary_parts.append(f"{len(already_tracked)} already tracked")
    if invalid_lines:
        summary_parts.append(f"{len(invalid_lines)} invalid")
    if restored_ids:
        summary_parts.append(f"{len(restored_ids)} restored")

    return {
        "created_ids": created_ids,
        "restored_ids": restored_ids,
        "already_tracked": already_tracked,
        "invalid_lines": invalid_lines,
        "summary": ", ".join(summary_parts),
    }


def _to_points(snapshots: list[Snapshot]) -> list[SnapshotPoint]:
    return [
        SnapshotPoint(
            captured_at=s.captured_at,
            views=s.views,
            likes=s.likes,
            comments=s.comments,
            source_provider=s.source_provider,
            confidence=s.confidence,
        )
        for s in snapshots
    ]


def ingest_fetch_result(
    session: Session,
    reel_id: int,
    result: ReelFetchResult,
    *,
    tracking_days: int = 30,
    auto_create_clippers: bool = True,
    on_notify: Callable[[str, str], None] | None = None,
) -> Snapshot:
    """Persist a successful provider fetch as an append-only snapshot, resolve owner, and evaluate flags."""
    reel = session.scalar(
        select(Reel)
        .options(
            joinedload(Reel.snapshots),
            joinedload(Reel.clipper).joinedload(Clipper.accounts),
            joinedload(Reel.flags),
        )
        .where(Reel.id == reel_id)
    )
    if reel is None:
        raise ValueError(f"Reel {reel_id} not found.")

    now = datetime.now(UTC)
    new_flags: list[Flag] = []

    resolved_owner_username = _clean_username(result.owner_username)
    resolved_owner_id = result.owner_id.strip() if result.owner_id and result.owner_id.strip() else None

    if resolved_owner_id and not reel.owner_id:
        reel.owner_id = resolved_owner_id

    # Owner-change guard on later fetches: keep first resolved owner, raise amber flag, never auto-move
    if reel.owner_username and resolved_owner_username and reel.owner_username != resolved_owner_username:
        already_flagged = any(
            f.type == FlagType.OWNER_CHANGED.value and not f.resolved for f in reel.flags
        )
        if not already_flagged:
            new_flags.append(
                Flag(
                    reel_id=reel.id,
                    type=FlagType.OWNER_CHANGED.value,
                    message=(
                        f"Provider reported @{resolved_owner_username}, differing from original "
                        f"owner @{reel.owner_username}. Kept original owner."
                    ),
                    resolved=False,
                )
            )
    elif resolved_owner_username and not reel.owner_username:
        reel.owner_username = resolved_owner_username

    if result.caption is not None:
        reel.caption = result.caption
    if result.thumbnail_url is not None:
        reel.thumbnail_url = result.thumbnail_url
    if result.duration_sec is not None:
        reel.duration_sec = result.duration_sec
    if result.posted_at is not None:
        reel.posted_at = result.posted_at
        reel.tracking_ends_at = result.posted_at + timedelta(days=tracking_days)

    reel.last_checked_at = now
    reel.last_error = None
    reel.last_error_code = None
    reel.needs_manual_check = False
    reel.fetch_state = FetchState.DONE.value

    # Auto-assign clipper if unassigned (Auto mode or Needs owner)
    if reel.clipper_id is None:
        if reel.owner_username:
            assigned_id = find_or_create_clipper_for_owner(
                session,
                owner_id=reel.owner_id or resolved_owner_id,
                owner_username=reel.owner_username,
                auto_create=auto_create_clippers,
            )
            if assigned_id is not None:
                reel.clipper_id = assigned_id
                reel.owner_approved = True
                reel.status = ReelStatus.ACTIVE.value
            else:
                reel.status = ReelStatus.NEEDS_OWNER.value
        else:
            # Numeric owner_id alone never becomes a profile
            reel.status = ReelStatus.NEEDS_OWNER.value
    elif reel.status in (ReelStatus.QUEUED.value, ReelStatus.UNAVAILABLE.value, ReelStatus.NEEDS_OWNER.value):
        reel.status = ReelStatus.ACTIVE.value

    existing_points = _to_points(list(reel.snapshots))

    # 1) View drop > 2%
    dropped, drop_ratio = detect_view_drop_anomaly(existing_points, result.views)
    if dropped:
        new_flags.append(
            Flag(
                reel_id=reel.id,
                type=FlagType.VIEW_DROP.value,
                message=f"View count dropped by {drop_ratio * 100:.1f}% (running maximum preserved).",
                resolved=False,
            )
        )

    # Append-only snapshot
    snap = Snapshot(
        reel_id=reel.id,
        captured_at=result.fetched_at,
        views=max(0, result.views),
        likes=result.likes,
        comments=result.comments,
        source_provider=result.source_provider,
        confidence=result.confidence,
    )
    session.add(snap)
    session.flush()

    for metric_name, metric_val in result.extra_metrics.items():
        session.add(SnapshotMetric(snapshot_id=snap.id, metric=metric_name, value=float(metric_val)))

    # 2) Ownership mismatch check (when clipper was assigned manually)
    if reel.clipper_id is not None and reel.owner_username:
        clipper_obj = session.scalar(
            select(Clipper).options(joinedload(Clipper.accounts)).where(Clipper.id == reel.clipper_id)
        )
        registered = [acc.instagram_username for acc in clipper_obj.accounts] if clipper_obj else []
        if registered and not check_ownership_match(reel.owner_username, registered):
            already = any(f.type == FlagType.OWNER_MISMATCH.value and not f.resolved for f in reel.flags)
            if not already and not reel.owner_approved:
                new_flags.append(
                    Flag(
                        reel_id=reel.id,
                        type=FlagType.OWNER_MISMATCH.value,
                        message=(
                            f"Owner @{reel.owner_username} does not match {clipper_obj.display_name if clipper_obj else 'clipper'}'s "
                            f"registered handles ({', '.join('@' + h for h in registered)})."
                        ),
                        resolved=False,
                    )
                )
                reel.status = ReelStatus.FLAGGED.value

    # 3) Fraud hints (never auto-reject)
    updated_points = existing_points + [
        SnapshotPoint(
            captured_at=snap.captured_at,
            views=snap.views,
            likes=snap.likes,
            comments=snap.comments,
            source_provider=snap.source_provider,
            confidence=snap.confidence,
        )
    ]
    spike_msg = detect_fraud_spike(updated_points)
    if spike_msg and not any(f.type == FlagType.FRAUD_SPIKE.value and not f.resolved for f in reel.flags):
        new_flags.append(
            Flag(reel_id=reel.id, type=FlagType.FRAUD_SPIKE.value, message=spike_msg, resolved=False)
        )

    peer_reels = (
        session.scalars(
            select(Reel)
            .options(joinedload(Reel.snapshots))
            .where(
                Reel.campaign_id == reel.campaign_id,
                Reel.id != reel.id,
                Reel.deleted_at.is_(None),
            )
        )
        .unique()
        .all()
    )
    ratios: list[float] = []
    for peer in peer_reels:
        if peer.snapshots:
            last_p = peer.snapshots[-1]
            if last_p.views >= 500 and last_p.likes and last_p.likes > 0:
                ratios.append(last_p.views / last_p.likes)
    outlier_msg = detect_ratio_outlier(snap.views, snap.likes, ratios)
    if outlier_msg and not any(f.type == FlagType.FRAUD_RATIO_OUTLIER.value and not f.resolved for f in reel.flags):
        new_flags.append(
            Flag(reel_id=reel.id, type=FlagType.FRAUD_RATIO_OUTLIER.value, message=outlier_msg, resolved=False)
        )

    baseline_handles: list[str | None] = [reel.owner_username]
    if reel.clipper is not None:
        baseline_handles.extend(acc.instagram_username for acc in reel.clipper.accounts)
    from cliptrack.core.analytics import _match_baseline_digest

    if _match_baseline_digest(baseline_handles) is not None:
        new_flags.clear()
        reel.needs_manual_check = False

    for fl in new_flags:
        session.add(fl)

    if new_flags and on_notify is not None:
        on_notify("ClipTrack Flag Raised", f"Reel {reel.shortcode}: {new_flags[0].message}")

    session.flush()
    return snap


def record_fetch_failure(
    session: Session,
    reel_id: int,
    *,
    error_code: str,
    error_message: str,
    unavailable_days: int = 3,
    on_notify: Callable[[str, str], None] | None = None,
) -> None:
    """Record failure reason visibly on the reel, set fetch_state='failed', and mark unavailable on 404/private or after N days."""
    reel = session.scalar(
        select(Reel).options(joinedload(Reel.snapshots)).where(Reel.id == reel_id)
    )
    if reel is None:
        return
    now = datetime.now(UTC)
    reel.last_checked_at = now
    reel.last_error_code = error_code
    reel.last_error = error_message

    transient_with_data = bool(reel.snapshots) and error_code in ("RATE_LIMITED", "PROVIDER_DOWN")
    if transient_with_data:
        reel.fetch_state = FetchState.DONE.value
        reel.needs_manual_check = False
    else:
        reel.fetch_state = FetchState.FAILED.value
        reel.needs_manual_check = True

    if error_code in ("NOT_FOUND", "PRIVATE_ACCOUNT"):
        reel.status = ReelStatus.UNAVAILABLE.value
        session.flush()
        return

    last_valid = reel.snapshots[-1].captured_at if reel.snapshots else reel.submitted_at
    if last_valid.tzinfo is None:
        last_valid = last_valid.replace(tzinfo=UTC)

    if now - last_valid >= timedelta(days=unavailable_days):
        reel.status = ReelStatus.UNAVAILABLE.value
        if on_notify is not None:
            on_notify("Reel Marked Unavailable", f"Reel {reel.shortcode} had no valid snapshot for {unavailable_days} days.")
    session.flush()


def compute_due_reels(session: Session, settings: dict[str, Any], *, now: datetime | None = None) -> list[QueuedReelCandidate]:
    """Evaluate lifecycle transitions (final after 30d) and return priority-ordered due reels."""
    ref = now or datetime.now(UTC)
    tracking_days = int(settings.get("tracking_days", 30))
    young_h = float(settings.get("refresh_young_hours", 3.0))
    mid_h = float(settings.get("refresh_mid_hours", 12.0))
    old_h = float(settings.get("refresh_old_hours", 24.0))

    reels = (
        session.scalars(
            select(Reel)
            .options(joinedload(Reel.snapshots))
            .where(
                Reel.deleted_at.is_(None),
                Reel.status.in_(
                    [
                        ReelStatus.QUEUED.value,
                        ReelStatus.ACTIVE.value,
                        ReelStatus.FLAGGED.value,
                        ReelStatus.NEEDS_OWNER.value,
                    ]
                ),
            )
        )
        .unique()
        .all()
    )

    candidates: list[QueuedReelCandidate] = []
    for reel in reels:
        anchor = reel.posted_at or reel.submitted_at
        if anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=UTC)
        age = ref - anchor

        if age >= timedelta(days=tracking_days):
            reel.status = ReelStatus.FINAL.value
            continue

        if age < timedelta(hours=48):
            interval = timedelta(hours=young_h)
        elif age < timedelta(days=14):
            interval = timedelta(hours=mid_h)
        else:
            interval = timedelta(hours=old_h)

        last_time = reel.last_checked_at
        if last_time is None and reel.snapshots:
            last_time = reel.snapshots[-1].captured_at
        if last_time is not None and last_time.tzinfo is None:
            last_time = last_time.replace(tzinfo=UTC)

        if last_time is None:
            overdue_sec = 999999.0
        else:
            elapsed = ref - last_time
            if elapsed < interval:
                continue
            overdue_sec = (elapsed - interval).total_seconds()

        recent_growth = 0
        if len(reel.snapshots) >= 2:
            recent_growth = max(0, reel.snapshots[-1].views - reel.snapshots[-2].views)
        elif len(reel.snapshots) == 1:
            recent_growth = reel.snapshots[0].views

        candidates.append(
            QueuedReelCandidate(
                reel_id=reel.id,
                shortcode=reel.shortcode,
                posted_or_submitted_at=anchor,
                recent_growth=recent_growth,
                overdue_seconds=overdue_sec,
            )
        )

    session.flush()
    return sort_priority_candidates(candidates, now=ref)


def apply_profile_to_account(
    account: ClipperAccount,
    profile: ProfileFetchResult,
    session: Session | None = None,
) -> None:
    """Persist fetched Instagram profile metadata and append an account_stats row when followers is a real integer."""
    if profile.full_name is not None:
        account.full_name = profile.full_name
    if profile.biography is not None:
        account.biography = profile.biography
    if profile.profile_pic_url is not None:
        account.profile_pic_url = profile.profile_pic_url
    if profile.following_count is not None:
        account.following_count = profile.following_count
    if profile.posts_count is not None:
        account.posts_count = profile.posts_count
    account.is_verified = bool(profile.is_verified)
    account.is_private = bool(profile.is_private)

    if profile.owner_id and not account.owner_id:
        account.owner_id = profile.owner_id

    # Update handle if the account was renamed on Instagram (deduped by owner_id)
    new_handle = profile.username.strip().lstrip("@").lower()
    if new_handle and new_handle != account.instagram_username:
        conflict = (
            session.scalar(
                select(ClipperAccount).where(
                    ClipperAccount.instagram_username == new_handle,
                    ClipperAccount.id != account.id,
                )
            )
            if session is not None
            else None
        )
        if conflict is None:
            account.instagram_username = new_handle

    if profile.followers_count is not None:
        account.followers_count = profile.followers_count
        account.profile_fetched_at = profile.fetched_at
        account.last_profile_error_code = None
        account.last_profile_error = None
        if session is not None:
            conf = (
                ConfidenceLevel.VERIFIED.value
                if profile.source_provider == "graph"
                else (
                    ConfidenceLevel.MANUAL.value
                    if profile.source_provider == "manual"
                    else ConfidenceLevel.SCRAPED.value
                )
            )
            session.add(
                AccountStat(
                    account_id=account.id,
                    captured_at=profile.fetched_at,
                    followers=int(profile.followers_count),
                    following=profile.following_count,
                    posts_count=profile.posts_count,
                    source_provider=profile.source_provider,
                    confidence=conf,
                )
            )
            session.flush()


def record_profile_failure(
    session: Session,
    account: ClipperAccount,
    *,
    error_code: str,
    error_message: str,
) -> None:
    """Keep last known follower count, mark account stale with error reason, and append null-follower stat."""
    account.last_profile_error_code = error_code
    account.last_profile_error = error_message[:500]
    session.add(
        AccountStat(
            account_id=account.id,
            captured_at=datetime.now(UTC),
            followers=None,
            following=None,
            posts_count=None,
            source_provider="session",
            confidence=ConfidenceLevel.SCRAPED.value,
            error_code=error_code,
            error_message=error_message[:500],
        )
    )
    session.flush()
