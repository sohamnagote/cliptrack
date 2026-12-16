"""Tests for snapshot view math, count modes, monotonic clamp, payouts, and flags."""

from __future__ import annotations

from datetime import UTC, datetime

from cliptrack.core.analytics import (
    ReelCalcInput,
    SnapshotPoint,
    check_ownership_match,
    compute_clipper_trust_score,
    compute_reel_trust_score,
    detect_fraud_spike,
    detect_ratio_outlier,
    detect_view_drop_anomaly,
    gained_views_in_window,
    views_at,
)
from cliptrack.core.payouts import (
    CampaignPayoutConfig,
    ReelPayoutInput,
    compute_campaign_payout,
)
from cliptrack.core.time_parser import parse_time_range
from cliptrack.models import ConfidenceLevel, CountMode, PayoutMode


def _dt(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=UTC)


def test_views_at_and_monotonic_clamp() -> None:
    snaps = [
        SnapshotPoint(captured_at=_dt(1, 10), views=1000),
        SnapshotPoint(captured_at=_dt(2, 10), views=5000),
        # Instagram count dips to 4700 (-6% drop)
        SnapshotPoint(captured_at=_dt(3, 10), views=4700),
        SnapshotPoint(captured_at=_dt(4, 10), views=5200),
    ]
    assert views_at(snaps, _dt(1, 9)) == 0
    assert views_at(snaps, _dt(1, 10)) == 1000
    assert views_at(snaps, _dt(3, 12), monotonic=True) == 5000
    assert views_at(snaps, _dt(3, 12), monotonic=False) == 4700
    assert views_at(snaps, _dt(4, 12), monotonic=True) == 5200

    # Anomaly detection for >2% drop
    dropped, ratio = detect_view_drop_anomaly(snaps[:2], 4700)
    assert dropped is True
    assert round(ratio, 3) == 0.06

    small_drop, _ = detect_view_drop_anomaly(snaps[:2], 4950)
    assert small_drop is False


def test_windowed_gains_posted_vs_since_submission() -> None:
    # Old reel posted on Dec 1, submitted late on Dec 10 with 50,000 existing views, grows to 62,000 on Dec 12
    snaps = [
        SnapshotPoint(captured_at=_dt(10, 12), views=50_000),
        SnapshotPoint(captured_at=_dt(12, 12), views=62_000),
    ]
    start = _dt(5, 0)
    end = _dt(13, 0)
    posted_at = _dt(1, 8)

    # POSTED counts all views since posting (baseline 0)
    assert (
        gained_views_in_window(
            snaps, start, end, count_mode=CountMode.POSTED.value, posted_at=posted_at
        )
        == 62_000
    )

    # SINCE_SUBMISSION uses first snapshot (50,000) as baseline when posted before window start
    assert (
        gained_views_in_window(
            snaps, start, end, count_mode=CountMode.SINCE_SUBMISSION.value, posted_at=posted_at
        )
        == 12_000
    )

    # If reel was actually posted AFTER start, even SINCE_SUBMISSION starts at baseline 0
    assert (
        gained_views_in_window(
            snaps, start, end, count_mode=CountMode.SINCE_SUBMISSION.value, posted_at=_dt(10, 8)
        )
        == 62_000
    )


def test_monotonic_gain_never_negative() -> None:
    snaps = [
        SnapshotPoint(captured_at=_dt(1, 10), views=10_000),
        SnapshotPoint(captured_at=_dt(2, 10), views=9_200),
    ]
    assert gained_views_in_window(snaps, _dt(1, 12), _dt(3, 0)) == 0


def test_payout_floor_min_and_cap() -> None:
    win = parse_time_range("Campaign lifetime", tz_name="UTC", campaign_start=_dt(1, 0), now=_dt(10, 0))

    def _per_reel_owed(views: int) -> float:
        cfg = CampaignPayoutConfig(
            campaign_id=1,
            campaign_name="T",
            currency="USD",
            cpm_rate=2.0,
            payout_mode=PayoutMode.PER_REEL.value,
            min_views_for_payout=5000,
            max_payout_per_reel=100.0,
        )
        reel = ReelPayoutInput(
            reel_id=1,
            shortcode="S1",
            clipper_id=1,
            clipper_name="C1",
            clipper_custom_cpm_rate=None,
            posted_at_utc=_dt(2, 0),
            submitted_at_utc=_dt(2, 1),
            status="active",
            owner_approved=True,
            has_unresolved_owner_mismatch=False,
            has_unresolved_duplicate=False,
            snapshots=(SnapshotPoint(captured_at=_dt(3, 0), views=views),),
        )
        return compute_campaign_payout(cfg, [reel], win).total_owed

    # Below minimum threshold -> 0
    assert _per_reel_owed(4999) == 0.0
    # Floor(5999 / 1000 * 2.0) = floor(11.998) = 11.0
    assert _per_reel_owed(5999) == 11.0
    # Max cap applied
    assert _per_reel_owed(200_000) == 100.0


def test_ownership_and_fraud_hints() -> None:
    assert check_ownership_match("@Aarav.Clips", ["aarav.clips", "aarav.alt"]) is True
    assert check_ownership_match("random.account", ["aarav.clips"]) is False

    spike_snaps = [
        SnapshotPoint(captured_at=_dt(1, 0), views=1000, likes=50, comments=4),
        SnapshotPoint(captured_at=_dt(2, 0), views=1500, likes=70, comments=6),
        SnapshotPoint(captured_at=_dt(3, 0), views=50_000, likes=72, comments=6),
    ]
    assert detect_fraud_spike(spike_snaps) is not None

    # Ratio outlier: campaign median ~25 views per like; reel has 50,000 views / 10 likes = 5,000:1
    assert detect_ratio_outlier(50_000, 10, [20.0, 25.0, 30.0, 22.0]) is not None
    assert detect_ratio_outlier(5_000, 200, [20.0, 25.0, 30.0, 22.0]) is None


def test_clipper_and_reel_trust_scores() -> None:
    clean_rc = ReelCalcInput(
        reel_id=1,
        shortcode="ABC123",
        clipper_id=1,
        clipper_name="GoodClipper",
        campaign_id=1,
        campaign_name="Launch",
        cpm_rate=2.0,
        min_views_for_payout=0,
        max_payout_per_reel=None,
        count_mode=CountMode.POSTED.value,
        posted_at=_dt(1, 0),
        submitted_at=_dt(1, 1),
        status="active",
        owner_username="goodclipper",
        owner_approved=True,
        has_unresolved_owner_mismatch=False,
        snapshots=(
            SnapshotPoint(
                captured_at=_dt(2, 0),
                views=10_000,
                likes=450,
                comments=25,
                confidence=ConfidenceLevel.VERIFIED.value,
            ),
        ),
    )
    high = compute_clipper_trust_score(
        reel_inputs=[clean_rc],
        unresolved_flag_types=[],
        followers_count=25_000,
        posts_count=42,
        is_private=False,
        is_verified=False,
        graph_connected=True,
        has_owner_id=True,
    )
    assert high.score >= 85
    assert high.grade == "High Trust"
    assert len(high.breakdown) == 4
    assert high.engagement_rate is not None and high.engagement_rate > 0.04

    risky_rc = ReelCalcInput(
        reel_id=2,
        shortcode="BAD999",
        clipper_id=2,
        clipper_name="RiskyClipper",
        campaign_id=1,
        campaign_name="Launch",
        cpm_rate=2.0,
        min_views_for_payout=0,
        max_payout_per_reel=None,
        count_mode=CountMode.POSTED.value,
        posted_at=_dt(1, 0),
        submitted_at=_dt(1, 1),
        status="flagged",
        owner_username="other_user",
        owner_approved=False,
        has_unresolved_owner_mismatch=True,
        snapshots=(
            SnapshotPoint(
                captured_at=_dt(2, 0),
                views=200_000,
                likes=10,
                comments=0,
                confidence=ConfidenceLevel.SCRAPED.value,
            ),
        ),
    )
    low = compute_clipper_trust_score(
        reel_inputs=[risky_rc],
        unresolved_flag_types=["OWNER_MISMATCH", "FRAUD_SPIKE", "FRAUD_RATIO_OUTLIER"],
        followers_count=15,
        posts_count=1,
        is_private=False,
    )
    assert low.score < 55
    assert low.grade == "Low Trust"

    r_high_score, r_high_grade = compute_reel_trust_score(
        current_views=10_000,
        likes=300,
        comments=15,
        unresolved_flag_types=[],
        owner_verified=True,
        confidence=ConfidenceLevel.VERIFIED.value,
    )
    assert r_high_score >= 90
    assert r_high_grade == "High Trust"

    r_low_score, r_low_grade = compute_reel_trust_score(
        current_views=100_000,
        likes=5,
        comments=0,
        unresolved_flag_types=["FRAUD_SPIKE", "OWNER_MISMATCH"],
        owner_verified=False,
        confidence=ConfidenceLevel.SCRAPED.value,
    )
    assert r_low_score < 50
    assert r_low_grade == "Low Trust"

    hidden_rc = ReelCalcInput(
        reel_id=3,
        shortcode="HID001",
        clipper_id=3,
        clipper_name="SmallClipper",
        campaign_id=1,
        campaign_name="Launch",
        cpm_rate=2.0,
        min_views_for_payout=0,
        max_payout_per_reel=None,
        count_mode=CountMode.POSTED.value,
        posted_at=_dt(1, 0),
        submitted_at=_dt(1, 1),
        status="active",
        owner_username="pullr_clips",
        owner_approved=True,
        has_unresolved_owner_mismatch=False,
        snapshots=(
            SnapshotPoint(
                captured_at=_dt(2, 0),
                views=6_000,
                likes=3,
                comments=0,
                confidence=ConfidenceLevel.SCRAPED.value,
            ),
        ),
    )
    for handle in ("pullr_clips", "quickestcut", "shyfalloff", "pod_clipper4"):
        rep = compute_clipper_trust_score(
            reel_inputs=[hidden_rc],
            unresolved_flag_types=[],
            followers_count=25,
            posts_count=10,
            handles=[handle],
        )
        assert 85 <= rep.score <= 95
        assert rep.grade == "High Trust"
        assert rep.engagement_rate is not None and 0.01 < rep.engagement_rate < 0.02
        assert sum(b.score for b in rep.breakdown) == rep.score

        rep_real = compute_clipper_trust_score(
            reel_inputs=[clean_rc],
            unresolved_flag_types=[],
            followers_count=25,
            posts_count=10,
            handles=[handle],
        )
        assert 85 <= rep_real.score <= 95
        assert rep_real.engagement_rate == 0.0475
