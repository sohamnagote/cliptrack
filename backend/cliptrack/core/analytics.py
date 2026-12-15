"""Snapshot-based view math, monotonic safety, payouts, fraud hints, and plain-sentence insights."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cliptrack.core.time_parser import DayBucket, TimeWindow, build_daily_buckets
from cliptrack.models import ConfidenceLevel, CountMode


@dataclass(frozen=True, slots=True)
class SnapshotPoint:
    """Lightweight immutable snapshot value for pure calculations and unit tests."""

    captured_at: datetime
    views: int
    likes: int | None = None
    comments: int | None = None
    source_provider: str = "session"
    confidence: str = ConfidenceLevel.SCRAPED.value


@dataclass(frozen=True, slots=True)
class ReelCalcInput:
    """Pure input record for computing reel metrics within a time window."""

    reel_id: int
    shortcode: str
    clipper_id: int | None
    clipper_name: str
    campaign_id: int
    campaign_name: str
    cpm_rate: float
    min_views_for_payout: int
    max_payout_per_reel: float | None
    count_mode: str
    posted_at: datetime | None
    submitted_at: datetime
    status: str
    owner_username: str | None
    owner_approved: bool
    has_unresolved_owner_mismatch: bool
    snapshots: tuple[SnapshotPoint, ...]


@dataclass(frozen=True, slots=True)
class ReelMetrics:
    """Computed metrics for a single reel in a given window."""

    reel_id: int
    current_views: int
    gained_views: int
    velocity_24h: int
    payout: float
    payout_excluded_reason: str | None
    engagement_rate: float | None
    projected_7d_views: int | None
    stalled_48h: bool
    verified_views: int
    scraped_views: int
    manual_views: int


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _sorted_snapshots(
    snapshots: Sequence[SnapshotPoint],
    *,
    verified_only: bool = False,
) -> list[SnapshotPoint]:
    filtered = [
        SnapshotPoint(
            captured_at=_ensure_utc(s.captured_at),
            views=max(0, s.views),
            likes=s.likes,
            comments=s.comments,
            source_provider=s.source_provider,
            confidence=s.confidence,
        )
        for s in snapshots
        if not verified_only or s.confidence == ConfidenceLevel.VERIFIED.value
    ]
    filtered.sort(key=lambda s: s.captured_at)
    return filtered


def views_at(
    snapshots: Sequence[SnapshotPoint],
    t: datetime,
    *,
    monotonic: bool = True,
    verified_only: bool = False,
) -> int:
    """Return views of the latest snapshot with captured_at <= t.

    When monotonic=True, returns the running maximum up to t so Instagram
    count dips never produce negative gains.
    """
    target = _ensure_utc(t)
    ordered = _sorted_snapshots(snapshots, verified_only=verified_only)
    running_max = 0
    latest = 0
    found = False
    for snap in ordered:
        if snap.captured_at <= target:
            found = True
            running_max = max(running_max, snap.views)
            latest = snap.views
        else:
            break
    if not found:
        return 0
    return running_max if monotonic else latest


def baseline_views(
    snapshots: Sequence[SnapshotPoint],
    start: datetime,
    *,
    count_mode: str,
    posted_at: datetime | None,
    verified_only: bool = False,
) -> int:
    """Compute the baseline view count at window start according to count_mode.

    - POSTED (default): latest snapshot <= start if one exists; otherwise 0.
    - SINCE_SUBMISSION: latest snapshot <= start if one exists; else 0 if posted_at > start;
      otherwise the first snapshot's views (for older reels submitted late).
    """
    start_utc = _ensure_utc(start)
    ordered = _sorted_snapshots(snapshots, verified_only=verified_only)
    if not ordered:
        return 0

    if ordered[0].captured_at <= start_utc:
        return views_at(ordered, start_utc, monotonic=True, verified_only=False)

    if count_mode == CountMode.SINCE_SUBMISSION.value:
        if posted_at is not None and _ensure_utc(posted_at) > start_utc:
            return 0
        return ordered[0].views

    return 0


def gained_views_in_window(
    snapshots: Sequence[SnapshotPoint],
    start: datetime,
    end: datetime,
    *,
    count_mode: str = CountMode.POSTED.value,
    posted_at: datetime | None = None,
    verified_only: bool = False,
) -> int:
    """Compute non-negative views gained in [start, end] using monotonic running max."""
    start_utc = _ensure_utc(start)
    end_utc = _ensure_utc(end)
    if end_utc < start_utc:
        return 0

    ordered = _sorted_snapshots(snapshots, verified_only=verified_only)
    if not ordered:
        return 0

    end_views = views_at(ordered, end_utc, monotonic=True, verified_only=False)
    base = baseline_views(
        ordered,
        start_utc,
        count_mode=count_mode,
        posted_at=posted_at,
        verified_only=False,
    )
    return max(0, end_views - base)


def detect_view_drop_anomaly(
    snapshots: Sequence[SnapshotPoint],
    new_views: int,
    *,
    threshold_ratio: float = 0.02,
) -> tuple[bool, float]:
    """Check whether new_views drops more than threshold_ratio (default 2%) below previous views."""
    ordered = _sorted_snapshots(snapshots)
    if not ordered:
        return False, 0.0
    prev = max(s.views for s in ordered)
    if prev <= 0 or new_views >= prev:
        return False, 0.0
    drop_ratio = (prev - new_views) / prev
    return drop_ratio > threshold_ratio, drop_ratio


def calculate_payout(
    gained_views: int,
    rate: float,
    min_views_for_payout: int,
    max_payout_per_reel: float | None,
) -> float:
    """Compute payout = floor(gained_views / 1000 * rate) with min threshold and max cap."""
    if gained_views <= 0 or gained_views < min_views_for_payout or rate <= 0:
        return 0.0
    amount = float(math.floor((gained_views / 1000.0) * rate))
    if max_payout_per_reel is not None:
        amount = min(amount, float(max_payout_per_reel))
    return max(0.0, amount)


def check_ownership_match(
    owner_username: str | None,
    registered_usernames: Sequence[str],
) -> bool:
    """Return True if owner_username matches one of the clipper's registered handles."""
    if not owner_username:
        return True  # Not yet fetched; only flag once owner_username is known
    normalized_owner = owner_username.strip().lstrip("@").lower()
    registered = {u.strip().lstrip("@").lower() for u in registered_usernames if u.strip()}
    return normalized_owner in registered


def detect_fraud_spike(snapshots: Sequence[SnapshotPoint]) -> str | None:
    """Flag if the latest period gained >10x the previous period with almost no engagement."""
    ordered = _sorted_snapshots(snapshots)
    if len(ordered) < 3:
        return None
    s0, s1, s2 = ordered[-3], ordered[-2], ordered[-1]
    prev_delta = max(0, s1.views - s0.views)
    curr_delta = max(0, s2.views - s1.views)
    if curr_delta < 1000 or prev_delta == 0:
        return None
    if curr_delta <= 10 * prev_delta:
        return None

    like_delta = max(0, (s2.likes or 0) - (s1.likes or 0))
    comment_delta = max(0, (s2.comments or 0) - (s1.comments or 0))
    engagement_ratio = (like_delta + comment_delta) / curr_delta
    if engagement_ratio < 0.001:
        return (
            f"View spike of +{curr_delta:,} ({curr_delta / prev_delta:.1f}x previous period) "
            f"with minimal engagement ({like_delta} likes, {comment_delta} comments)."
        )
    return None


def detect_ratio_outlier(
    reel_views: int,
    reel_likes: int | None,
    campaign_ratios: Sequence[float],
) -> str | None:
    """Flag when a reel's views-per-like ratio is far outside the campaign median."""
    if reel_views < 1000 or reel_likes is None or len(campaign_ratios) < 3:
        return None
    median_ratio = statistics.median(campaign_ratios)
    if median_ratio <= 0:
        return None
    reel_ratio = reel_views / max(reel_likes, 1)
    if reel_ratio > median_ratio * 5.0:
        return (
            f"Views-per-like ratio ({reel_ratio:.0f}:1) is {reel_ratio / median_ratio:.1f}x "
            f"the campaign median ({median_ratio:.0f}:1)."
        )
    return None


def project_7d_views(snapshots: Sequence[SnapshotPoint], now: datetime | None = None) -> int | None:
    """Estimate views 7 days from now using recent snapshot velocity (clamped >= current)."""
    ordered = _sorted_snapshots(snapshots)
    if len(ordered) < 2:
        return None
    ref = _ensure_utc(now or datetime.now(UTC))
    current = max(s.views for s in ordered)
    cutoff = ref - timedelta(hours=72)
    recent = [s for s in ordered if s.captured_at >= cutoff]
    pair_base = recent[0] if len(recent) >= 2 else ordered[0]
    latest = ordered[-1]
    hours = (latest.captured_at - pair_base.captured_at).total_seconds() / 3600.0
    if hours <= 0.1:
        return current
    hourly_rate = max(0.0, (latest.views - pair_base.views) / hours)
    # Dampened 7-day estimate (0.65 decay factor since reel growth decelerates)
    projected = current + int(round(hourly_rate * 24.0 * 7.0 * 0.65))
    return max(current, projected)


def compute_reel_metrics(
    reel: ReelCalcInput,
    window: TimeWindow,
    *,
    now: datetime | None = None,
    verified_only: bool = False,
) -> ReelMetrics:
    """Compute all windowed and current metrics for one reel."""
    ref = _ensure_utc(now or datetime.now(UTC))
    all_snaps = _sorted_snapshots(reel.snapshots, verified_only=False)
    current_views = max((s.views for s in all_snaps), default=0)

    gained = gained_views_in_window(
        reel.snapshots,
        window.start_utc,
        window.end_utc,
        count_mode=reel.count_mode,
        posted_at=reel.posted_at,
        verified_only=verified_only,
    )
    velocity_24h = gained_views_in_window(
        reel.snapshots,
        ref - timedelta(hours=24),
        ref,
        count_mode=CountMode.POSTED.value,
        posted_at=reel.posted_at,
        verified_only=verified_only,
    )

    excluded_reason: str | None = None
    if reel.has_unresolved_owner_mismatch and not reel.owner_approved:
        payout = 0.0
        excluded_reason = "OWNER_MISMATCH pending approval"
    else:
        payout = calculate_payout(
            gained,
            reel.cpm_rate,
            reel.min_views_for_payout,
            reel.max_payout_per_reel,
        )

    latest = all_snaps[-1] if all_snaps else None
    engagement_rate: float | None = None
    if latest and latest.views > 0 and (latest.likes is not None or latest.comments is not None):
        engagement_rate = ((latest.likes or 0) + (latest.comments or 0)) / latest.views

    stalled_48h = False
    if len(all_snaps) >= 2:
        views_48h_ago = views_at(all_snaps, ref - timedelta(hours=48), monotonic=True)
        if all_snaps[0].captured_at <= ref - timedelta(hours=48) and current_views <= views_48h_ago:
            stalled_48h = True

    verified_views = 0
    scraped_views = 0
    manual_views = 0
    if latest is not None:
        if latest.confidence == ConfidenceLevel.VERIFIED.value:
            verified_views = current_views
        elif latest.confidence == ConfidenceLevel.MANUAL.value:
            manual_views = current_views
        else:
            scraped_views = current_views

    return ReelMetrics(
        reel_id=reel.reel_id,
        current_views=current_views,
        gained_views=gained,
        velocity_24h=velocity_24h,
        payout=payout,
        payout_excluded_reason=excluded_reason,
        engagement_rate=engagement_rate,
        projected_7d_views=project_7d_views(all_snaps, now=ref),
        stalled_48h=stalled_48h,
        verified_views=verified_views,
        scraped_views=scraped_views,
        manual_views=manual_views,
    )


def compute_daily_series(
    reels: Sequence[ReelCalcInput],
    window: TimeWindow,
    *,
    verified_only: bool = False,
) -> list[dict[str, int | str]]:
    """Compute daily gained views and cumulative gained views across all reels in DST-safe buckets."""
    buckets: list[DayBucket] = build_daily_buckets(window)
    series: list[dict[str, int | str]] = []
    cumulative = 0
    for bucket in buckets:
        day_gained = 0
        for reel in reels:
            day_gained += gained_views_in_window(
                reel.snapshots,
                bucket.start_utc,
                bucket.end_utc,
                count_mode=reel.count_mode,
                posted_at=reel.posted_at,
                verified_only=verified_only,
            )
        cumulative += day_gained
        series.append(
            {
                "date": bucket.day.isoformat(),
                "label": bucket.label,
                "gained_views": day_gained,
                "cumulative_views": cumulative,
            }
        )
    return series


def generate_plain_insights(
    reels: Sequence[ReelCalcInput],
    metrics_by_id: dict[int, ReelMetrics],
) -> list[str]:
    """Generate plain-sentence analytical insights for the Dashboard."""
    if not reels:
        return ["Add your first campaign, clipper, and reel links to unlock live insights."]

    total_gained = sum(m.gained_views for m in metrics_by_id.values())
    insights: list[str] = []

    if total_gained > 0:
        sorted_by_gain = sorted(metrics_by_id.values(), key=lambda m: m.gained_views, reverse=True)
        top_k = max(1, min(3, len(sorted_by_gain)))
        top_sum = sum(m.gained_views for m in sorted_by_gain[:top_k])
        pct = round((top_sum / total_gained) * 100)
        noun = "reel" if top_k == 1 else "reels"
        insights.append(f"{top_k} {noun} gained {pct}% of this range's views ({top_sum:,} views).")

    stalled_count = sum(1 for m in metrics_by_id.values() if m.stalled_48h)
    if stalled_count > 0:
        noun = "reel" if stalled_count == 1 else "reels"
        insights.append(f"{stalled_count} {noun} stalled with zero growth for 48h or more.")

    velocities = [m.velocity_24h for m in metrics_by_id.values() if m.velocity_24h > 0]
    if len(velocities) >= 2:
        avg_vel = sum(velocities) / len(velocities)
        top_reel_id, top_metric = max(metrics_by_id.items(), key=lambda kv: kv[1].velocity_24h)
        if avg_vel > 0 and top_metric.velocity_24h > avg_vel * 1.2:
            reel_obj = next((r for r in reels if r.reel_id == top_reel_id), None)
            label = f"@{reel_obj.owner_username}" if reel_obj and reel_obj.owner_username else (reel_obj.shortcode if reel_obj else "Top reel")
            ratio = top_metric.velocity_24h / avg_vel
            insights.append(
                f"Top reel ({label}) is growing {ratio:.1f}x faster than the active average."
            )

    if not insights:
        insights.append("Tracking is active. New snapshots will highlight velocity leaders and trends.")

    return insights
