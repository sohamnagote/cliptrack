"""Comprehensive tests for campaign payout modes, integer-cents splits, view counting rules, edit safety, and module isolation."""

from __future__ import annotations

import ast
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cliptrack.core.analytics import ReelCalcInput, SnapshotPoint, compute_daily_series
from cliptrack.core.payouts import (
    CampaignPayoutConfig,
    PayoutOptions,
    ReelPayoutInput,
    ViewTierRule,
    allocate_largest_remainder,
    compute_campaign_payout,
    counted_views,
    validate_view_tiers,
)
from cliptrack.core.time_parser import parse_time_range
from cliptrack.db import Database
from cliptrack.models import (
    CampaignSettingsHistory,
    ConfidenceLevel,
    CountMode,
    PayoutMode,
    ViewCountingMode,
)
from fastapi.testclient import TestClient
from sqlalchemy import text

AUTH_HEADERS = {"X-ClipTrack-Token": "test-launch-token-123"}


def _dt(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, 0, tzinfo=UTC)


def _reel(
    rid: int,
    views: int,
    *,
    clipper_id: int | None = 1,
    clipper_name: str = "C1",
    custom_rate: float | None = None,
    status: str = "active",
    deleted: bool = False,
    owner_mismatch: bool = False,
    owner_approved: bool = True,
    duplicate: bool = False,
    confidence: str = ConfidenceLevel.SCRAPED.value,
    posted_at: datetime | None = None,
    snapshots: tuple[SnapshotPoint, ...] | None = None,
) -> ReelPayoutInput:
    snaps = snapshots if snapshots is not None else (
        SnapshotPoint(captured_at=_dt(2, 12), views=views, confidence=confidence),
    )
    return ReelPayoutInput(
        reel_id=rid,
        shortcode=f"R{rid}",
        clipper_id=clipper_id,
        clipper_name=clipper_name,
        clipper_custom_cpm_rate=custom_rate,
        posted_at_utc=posted_at or _dt(2, 0),
        submitted_at_utc=_dt(2, 1),
        status=status,
        owner_approved=owner_approved,
        has_unresolved_owner_mismatch=owner_mismatch,
        has_unresolved_duplicate=duplicate,
        snapshots=snaps,
        deleted=deleted,
    )


def _win(start_day: int = 1, end_day: int = 10):
    return parse_time_range(
        "Campaign lifetime",
        tz_name="UTC",
        campaign_start=_dt(start_day, 0),
        campaign_end=_dt(end_day, 0),
        now=_dt(end_day, 0),
    )


def test_campaign_total_exact_15000_and_20_reels_750() -> None:
    win = _win()
    reels_20 = [_reel(i, 750, clipper_id=1 + (i % 2), clipper_name=f"C{1 + (i % 2)}") for i in range(1, 21)]

    cfg_per_reel = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="PerReel",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.PER_REEL.value,
    )
    res_pr = compute_campaign_payout(cfg_per_reel, reels_20, win)
    assert res_pr.total_owed == 0.0
    assert res_pr.total_owed_cents == 0

    cfg_total = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="CampTotal",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        count_partial_thousands=True,
    )
    res_ct = compute_campaign_payout(cfg_total, reels_20, win)
    assert res_ct.total_raw_views == 15_000
    assert res_ct.total_counted_views == 15_000
    assert res_ct.total_owed_cents == 1500
    assert res_ct.total_owed == 15.0


def test_partial_thousands_on_vs_off() -> None:
    win = _win()
    reels = [_reel(1, 15_500)]
    on_cfg = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="PartialOn",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        count_partial_thousands=True,
    )
    off_cfg = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="PartialOff",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        count_partial_thousands=False,
    )
    assert compute_campaign_payout(on_cfg, reels, win).total_owed == 15.50
    assert compute_campaign_payout(off_cfg, reels, win).total_owed == 15.00


def test_largest_remainder_split_awkward_numbers_exact_sum() -> None:
    # 10,001 total views across 3 clippers @ $1 CPM -> total_cents = 1000 ($10.00)
    win = _win()
    reels = [
        _reel(1, 3_334, clipper_id=1, clipper_name="Alice"),
        _reel(2, 3_334, clipper_id=2, clipper_name="Bob"),
        _reel(3, 3_333, clipper_id=3, clipper_name="Cara"),
    ]
    cfg = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Split",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        count_partial_thousands=True,
    )
    res = compute_campaign_payout(cfg, reels, win)
    assert res.total_owed_cents == 1000
    assert sum(sh.payout_cents for sh in res.clipper_shares) == 1000
    # Helper direct check
    split = allocate_largest_remainder(1000, [3334, 3334, 3333])
    assert sum(split) == 1000
    assert sorted(split) == [333, 333, 334]


def test_custom_clipper_rate_mixed_with_campaign_rate() -> None:
    win = _win()
    reels = [
        _reel(1, 10_000, clipper_id=1, clipper_name="Vip", custom_rate=2.0),
        _reel(2, 10_000, clipper_id=2, clipper_name="Std", custom_rate=None),
    ]
    cfg = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Mixed",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
    )
    res = compute_campaign_payout(cfg, reels, win)
    assert res.uses_custom_rates is True
    assert res.total_owed == 30.0
    by_name = {s.clipper_name: s.payout for s in res.clipper_shares}
    assert by_name == {"Vip": 20.0, "Std": 10.0}


def test_min_total_views_and_budget_cap_proportional_split() -> None:
    win = _win()
    reels_low = [_reel(1, 4_000, clipper_id=1, clipper_name="A"), _reel(2, 4_000, clipper_id=2, clipper_name="B")]
    cfg = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Thresholds",
        currency="USD",
        cpm_rate=2.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        min_total_views=10_000,
        budget_cap=15.0,
    )
    r_low = compute_campaign_payout(cfg, reels_low, win)
    assert r_low.min_total_reached is False
    assert r_low.views_left_to_unlock == 2_000
    assert r_low.total_owed == 0.0
    assert all(s.payout_cents == 0 for s in r_low.clipper_shares)

    # Above min_total_views and exceeding budget cap ($20.00 -> capped at $15.00 across 3 awkward clippers)
    reels_high = [
        _reel(1, 3_334, clipper_id=1, clipper_name="A"),
        _reel(2, 3_334, clipper_id=2, clipper_name="B"),
        _reel(3, 3_333, clipper_id=3, clipper_name="C"),
    ]
    r_cap = compute_campaign_payout(cfg, reels_high, win)
    assert r_cap.min_total_reached is True
    assert r_cap.budget_cap_reached is True
    assert r_cap.total_owed_cents == 1500
    assert sum(sh.payout_cents for sh in r_cap.clipper_shares) == 1500


def test_exclusions_verified_only_unavailable_and_snapshot_modes() -> None:
    win = _win(start_day=5, end_day=10)
    reels = [
        _reel(1, 10_000, clipper_id=1, clipper_name="Ok"),
        _reel(2, 50_000, clipper_id=1, clipper_name="Ok", deleted=True),
        _reel(3, 50_000, clipper_id=1, clipper_name="Ok", owner_mismatch=True, owner_approved=False),
        _reel(4, 50_000, clipper_id=1, clipper_name="Ok", duplicate=True),
        ReelPayoutInput(
            reel_id=5,
            shortcode="NO_SNAP",
            clipper_id=1,
            clipper_name="Ok",
            clipper_custom_cpm_rate=None,
            posted_at_utc=_dt(6, 0),
            submitted_at_utc=_dt(6, 1),
            status="waiting_for_session",
            owner_approved=True,
            has_unresolved_owner_mismatch=False,
            has_unresolved_duplicate=False,
            snapshots=(),
        ),
        _reel(6, 5_000, clipper_id=1, clipper_name="Ok", status="unavailable"),
        _reel(7, 2_000, clipper_id=1, clipper_name="Ok", confidence=ConfidenceLevel.VERIFIED.value),
    ]
    # Re-create reel 1 & 6 with snapshots inside [day 5, day 10]
    reels[0] = _reel(1, 10_000, clipper_id=1, clipper_name="Ok", posted_at=_dt(6, 0), snapshots=(SnapshotPoint(_dt(7, 0), 10_000),))
    reels[5] = _reel(6, 5_000, clipper_id=1, clipper_name="Ok", status="unavailable", posted_at=_dt(6, 0), snapshots=(SnapshotPoint(_dt(7, 0), 5_000),))
    reels[6] = _reel(
        7,
        2_000,
        clipper_id=1,
        clipper_name="Ok",
        posted_at=_dt(6, 0),
        snapshots=(SnapshotPoint(_dt(7, 0), 2_000, confidence=ConfidenceLevel.VERIFIED.value),),
    )

    cfg = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Excl",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
    )
    res_all = compute_campaign_payout(cfg, reels, win, PayoutOptions(verified_only=False))
    # Only reel 1 (10k), reel 6 unavailable (5k), reel 7 verified (2k) count = 17,000
    assert res_all.total_counted_views == 17_000
    assert res_all.total_owed == 17.0

    res_ver = compute_campaign_payout(cfg, reels, win, PayoutOptions(verified_only=True))
    assert res_ver.total_counted_views == 2_000
    assert res_ver.total_owed == 2.0

    # SINCE_SUBMISSION with posted before window start uses first snapshot as baseline
    late_reel = _reel(
        8,
        12_000,
        posted_at=_dt(1, 0),
        snapshots=(
            SnapshotPoint(_dt(6, 0), 8_000),
            SnapshotPoint(_dt(8, 0), 12_000),
        ),
    )
    cfg_since = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Late",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        count_mode=CountMode.SINCE_SUBMISSION.value,
    )
    assert compute_campaign_payout(cfg_since, [late_reel], win).total_counted_views == 4_000


def test_step_and_tiers_view_counting_rules() -> None:
    cfg_step_500 = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Step500",
        currency="USD",
        cpm_rate=1.0,
        min_views_for_payout=500,
        view_counting_mode=ViewCountingMode.STEP.value,
        view_step=500,
    )
    cases = {
        0: 0,
        499: 0,
        500: 500,
        750: 500,
        999: 500,
        1000: 1000,
        1499: 1000,
        1500: 1500,
        123_456: 123_000,
    }
    for raw, exp in cases.items():
        assert counted_views(raw, cfg_step_500) == exp

    cfg_step_250 = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Step250",
        currency="USD",
        cpm_rate=1.0,
        min_views_for_payout=500,
        view_counting_mode=ViewCountingMode.STEP.value,
        view_step=250,
    )
    assert counted_views(499, cfg_step_250) == 0
    assert counted_views(500, cfg_step_250) == 500
    assert counted_views(749, cfg_step_250) == 500
    assert counted_views(750, cfg_step_250) == 750

    tiers = validate_view_tiers(
        [
            ViewTierRule(500, 500),
            ViewTierRule(1000, 1000),
            ViewTierRule(5000, 5000),
            ViewTierRule(10000, 10000),
        ]
    )
    cfg_tiers = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Tiers",
        currency="USD",
        cpm_rate=1.0,
        min_views_for_payout=0,
        view_counting_mode=ViewCountingMode.TIERS.value,
        view_tiers=tiers,
    )
    assert counted_views(499, cfg_tiers) == 0
    assert counted_views(500, cfg_tiers) == 500
    assert counted_views(7300, cfg_tiers) == 5000
    assert counted_views(12_000, cfg_tiers) == 10_000

    # Validation checks
    with pytest.raises(ValueError):
        validate_view_tiers([])
    with pytest.raises(ValueError):
        validate_view_tiers([ViewTierRule(1000, 1000), ViewTierRule(500, 500)])  # unsorted
    with pytest.raises(ValueError):
        validate_view_tiers([ViewTierRule(500, 500), ViewTierRule(500, 500)])  # duplicate
    with pytest.raises(ValueError):
        validate_view_tiers([ViewTierRule(500, 500), ViewTierRule(1000, 400)])  # decreasing counted
    with pytest.raises(ValueError):
        validate_view_tiers([ViewTierRule(500, 600)])  # counted > from


def test_20_reels_750_step_vs_exact_vs_per_reel_and_caps() -> None:
    win = _win()
    reels_20 = [_reel(i, 750, clipper_id=1 + (i % 3), clipper_name=f"C{i % 3}") for i in range(1, 21)]

    cfg_step_ct = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="StepCT",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        min_views_for_payout=500,
        view_counting_mode=ViewCountingMode.STEP.value,
        view_step=500,
    )
    res_step_ct = compute_campaign_payout(cfg_step_ct, reels_20, win)
    assert res_step_ct.total_raw_views == 15_000
    assert res_step_ct.total_counted_views == 10_000
    assert res_step_ct.total_owed == 10.0

    cfg_exact_ct = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="ExactCT",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        min_views_for_payout=500,
        view_counting_mode=ViewCountingMode.EXACT.value,
    )
    assert compute_campaign_payout(cfg_exact_ct, reels_20, win).total_owed == 15.0

    cfg_step_pr = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="StepPR",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.PER_REEL.value,
        min_views_for_payout=500,
        view_counting_mode=ViewCountingMode.STEP.value,
        view_step=500,
    )
    res_pr = compute_campaign_payout(cfg_step_pr, reels_20, win)
    assert res_pr.total_owed == 0.0
    assert all(r.per_reel_payout == 0.0 for r in res_pr.reel_results)

    # Budget cap + partial thousands OFF + step applied before payout math
    cfg_combo = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Combo",
        currency="USD",
        cpm_rate=2.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        count_partial_thousands=False,
        min_total_views=5_000,
        budget_cap=15.0,
        min_views_for_payout=500,
        view_counting_mode=ViewCountingMode.STEP.value,
        view_step=500,
    )
    # 20 * 500 = 10,000 counted -> $20 raw -> capped to $15.00, largest remainder exact
    res_combo = compute_campaign_payout(cfg_combo, reels_20, win)
    assert res_combo.budget_cap_reached is True
    assert res_combo.total_owed_cents == 1500
    assert sum(s.payout_cents for s in res_combo.clipper_shares) == 1500


def test_monotonic_dip_and_daily_raw_vs_window_counted() -> None:
    win = _win(start_day=1, end_day=5)
    # Raw views rise to 1,200 on day 2 then dip slightly to 1,100 on day 3
    snaps = (
        SnapshotPoint(_dt(2, 10), 1_200),
        SnapshotPoint(_dt(3, 10), 1_100),
    )
    cfg = CampaignPayoutConfig(
        campaign_id=1,
        campaign_name="Mono",
        currency="USD",
        cpm_rate=1.0,
        payout_mode=PayoutMode.CAMPAIGN_TOTAL.value,
        min_views_for_payout=500,
        view_counting_mode=ViewCountingMode.STEP.value,
        view_step=500,
    )
    res = compute_campaign_payout(cfg, [_reel(1, 1_100, snapshots=snaps)], win)
    assert res.total_raw_views == 1_200
    assert res.total_counted_views == 1_000  # Not lowered by dip

    # Daily chart stays RAW views
    rc = ReelCalcInput(
        reel_id=1,
        shortcode="R1",
        clipper_id=1,
        clipper_name="C1",
        campaign_id=1,
        campaign_name="Mono",
        cpm_rate=1.0,
        min_views_for_payout=500,
        max_payout_per_reel=None,
        count_mode=CountMode.POSTED.value,
        posted_at=_dt(2, 0),
        submitted_at=_dt(2, 1),
        status="active",
        owner_username="c1",
        owner_approved=True,
        has_unresolved_owner_mismatch=False,
        snapshots=snaps,
    )
    series = compute_daily_series([rc], win)
    assert sum(int(p["gained_views"]) for p in series) == 1_200


def test_api_campaign_modes_preview_audit_history_and_mode_preservation(api_client: TestClient) -> None:
    # Create CAMPAIGN_TOTAL campaign with STEP rule (min=500, step=500, max_payout_per_reel preserved at 25)
    r_camp = api_client.post(
        "/api/campaigns",
        headers=AUTH_HEADERS,
        json={
            "name": "Step Total Test",
            "cpm_rate": 1.0,
            "min_views_for_payout": 500,
            "max_payout_per_reel": 25.0,
            "count_mode": "POSTED",
            "payout_mode": "CAMPAIGN_TOTAL",
            "count_partial_thousands": True,
            "view_counting_mode": "STEP",
            "view_step": 500,
            "start_date": "2026-12-01T00:00:00Z",
            "currency": "USD",
        },
    )
    assert r_camp.status_code == 200
    camp_id = r_camp.json()["id"]

    r_clip = api_client.post(
        "/api/clippers",
        headers=AUTH_HEADERS,
        json={"display_name": "StepClipper", "instagram_usernames": ["step.user"]},
    )
    clip_id = r_clip.json()["id"]

    # Create 2 reels: 750 views + 750 views = 1,500 raw -> 500 + 500 = 1,000 counted -> $1.00 owed
    r_sub = api_client.post(
        "/api/reels/submit",
        headers=AUTH_HEADERS,
        json={
            "links_text": "https://www.instagram.com/reel/StepCodeA1/\nhttps://www.instagram.com/reel/StepCodeB2/",
            "campaign_id": camp_id,
            "clipper_id": clip_id,
            "fetch_immediately": False,
        },
    )
    rid1, rid2 = r_sub.json()["created_ids"]
    now_iso = datetime.now(UTC).isoformat()
    api_client.post(f"/api/reels/{rid1}/manual", headers=AUTH_HEADERS, json={"views": 750, "captured_at": now_iso})
    api_client.post(f"/api/reels/{rid2}/manual", headers=AUTH_HEADERS, json={"views": 750, "captured_at": now_iso})

    # Verify Dashboard, Campaign Detail, Clippers list, and Payout CSV ALL agree on 1.00
    d_camp = api_client.get(f"/api/campaigns/{camp_id}?range_expr=Campaign+lifetime", headers=AUTH_HEADERS).json()
    d_dash = api_client.get("/api/dashboard?range_expr=Campaign+lifetime", headers=AUTH_HEADERS).json()
    d_clips = api_client.get("/api/clippers?range_expr=Campaign+lifetime", headers=AUTH_HEADERS).json()
    d_rep = api_client.get(f"/api/reports/payouts?campaign_id={camp_id}&range_expr=Campaign+lifetime", headers=AUTH_HEADERS).json()
    assert d_camp["payout_summary"]["total_raw_views"] == 1500
    assert d_camp["payout_summary"]["total_counted_views"] == 1000
    assert d_camp["payout_summary"]["total_owed"] == 1.0
    assert d_dash["kpis"]["payout_owed"] == 1.0
    assert d_clips[0]["payout_owed"] == 1.0
    assert d_rep["rows"][0]["payout"] == 1.0

    # Preview switching rate to 2.00 -> before 1.00, after 2.00, diff +1.00
    r_prev = api_client.post(
        f"/api/campaigns/{camp_id}/preview-payout?range_expr=Campaign+lifetime",
        headers=AUTH_HEADERS,
        json={"cpm_rate": 2.0, "payout_mode": "PER_REEL"},
    )
    assert r_prev.status_code == 200
    prev = r_prev.json()
    assert prev["payout_fields_changed"] is True
    assert prev["before_owed"] == 1.0
    assert prev["after_owed"] == 2.0
    assert prev["clipper_diffs"][0]["before_payout"] == 1.0

    # Preview changing to TIERS [500->500, 1000->1000] & CPM 2.00 in CAMPAIGN_TOTAL
    r_prev2 = api_client.post(
        f"/api/campaigns/{camp_id}/preview-payout?range_expr=Campaign+lifetime",
        headers=AUTH_HEADERS,
        json={
            "cpm_rate": 2.0,
            "payout_mode": "CAMPAIGN_TOTAL",
            "view_counting_mode": "TIERS",
            "view_tiers": [{"from_views": 500, "counted_views": 500}, {"from_views": 1000, "counted_views": 1000}],
        },
    )
    assert r_prev2.json()["before_owed"] == 1.0
    assert r_prev2.json()["after_owed"] == 2.0
    assert r_prev2.json()["difference"] == 1.0

    # Apply PATCH & verify history audit row + preserved max_payout_per_reel + preserved view_step
    r_patch = api_client.patch(
        f"/api/campaigns/{camp_id}",
        headers=AUTH_HEADERS,
        json={
            "cpm_rate": 2.0,
            "payout_mode": "CAMPAIGN_TOTAL",
            "view_counting_mode": "TIERS",
            "view_tiers": [{"from_views": 500, "counted_views": 500}, {"from_views": 1000, "counted_views": 1000}],
        },
    )
    assert r_patch.status_code == 200
    after_camp = api_client.get(f"/api/campaigns/{camp_id}?range_expr=Campaign+lifetime", headers=AUTH_HEADERS).json()
    assert after_camp["campaign"]["max_payout_per_reel"] == 25.0
    assert after_camp["campaign"]["view_step"] == 500
    assert len(after_camp["campaign"]["settings_history"]) == 1
    assert after_camp["payout_summary"]["total_owed"] == 2.0

    # Confirm CampaignSettingsHistory table persisted cleanly
    runtime = api_client.app.state.runtime  # type: ignore[attr-defined]
    with runtime.db.session() as sess:
        assert sess.query(CampaignSettingsHistory).filter(CampaignSettingsHistory.campaign_id == camp_id).count() == 1


def test_migration_0004_preserves_old_campaigns_defaults(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_0003.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);
        INSERT INTO alembic_version (version_num) VALUES ('0003_clipper_profile_and_trust');
        CREATE TABLE campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(200) NOT NULL,
            cpm_rate FLOAT NOT NULL DEFAULT 1.0,
            min_views_for_payout INTEGER NOT NULL DEFAULT 0,
            max_payout_per_reel FLOAT,
            count_mode VARCHAR(32) NOT NULL DEFAULT 'POSTED',
            start_date DATETIME NOT NULL,
            end_date DATETIME,
            status VARCHAR(32) NOT NULL DEFAULT 'active',
            currency VARCHAR(10) NOT NULL DEFAULT 'USD',
            created_at DATETIME NOT NULL
        );
        INSERT INTO campaigns (name, cpm_rate, min_views_for_payout, max_payout_per_reel, count_mode, start_date, status, currency, created_at)
        VALUES ('Legacy', 2.5, 1000, 50.0, 'POSTED', '2026-12-01T00:00:00Z', 'active', 'USD', '2026-12-01T00:00:00Z');
        """
    )
    conn.close()

    # Running Database opens Alembic upgrade head cleanly
    db = Database(f"sqlite:///{db_path}", db_path=db_path)
    with db.session() as sess:
        row = sess.execute(
            text(
                "SELECT payout_mode, count_partial_thousands, min_total_views, budget_cap, view_counting_mode, view_step FROM campaigns WHERE name='Legacy'"
            )
        ).fetchone()
        assert row is not None
        assert row[0] == "PER_REEL"
        assert row[1] in (1, True)
        assert row[2] is None
        assert row[3] is None
        assert row[4] == "EXACT"
        assert row[5] is None


def test_single_payout_module_isolation() -> None:
    """Fail if any module outside core/payouts.py defines payout math or imports stdlib math."""
    backend_pkg = Path(__file__).resolve().parents[1] / "backend" / "cliptrack"
    for py_file in backend_pkg.rglob("*.py"):
        if py_file.name == "payouts.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in ("calculate_payout", "counted_views", "compute_campaign_payout"):
                raise AssertionError(f"Duplicate payout/counting helper {node.name!r} found in {py_file}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "math":
                        raise AssertionError(f"Disallowed 'import math' outside core/payouts.py in {py_file}")
