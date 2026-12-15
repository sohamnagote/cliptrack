"""Integration tests for FastAPI token protection, submission, duplicates, manual entry, and payout report."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

AUTH_HEADERS = {"X-ClipTrack-Token": "test-launch-token-123"}


def test_backend_rejects_requests_without_launch_token(api_client: TestClient) -> None:
    r_no_token = api_client.get("/api/health")
    assert r_no_token.status_code == 401

    r_wrong = api_client.get("/api/health", headers={"X-ClipTrack-Token": "wrong"})
    assert r_wrong.status_code == 401

    r_ok = api_client.get("/api/health", headers=AUTH_HEADERS)
    assert r_ok.status_code == 200
    assert r_ok.json()["ok"] is True


def test_end_to_end_campaign_clipper_duplicate_and_manual_payout(api_client: TestClient) -> None:
    # 1. Create campaign
    r_camp = api_client.post(
        "/api/campaigns",
        headers=AUTH_HEADERS,
        json={
            "name": "Q4 Launch",
            "cpm_rate": 2.0,
            "min_views_for_payout": 1000,
            "max_payout_per_reel": 50.0,
            "count_mode": "POSTED",
            "start_date": "2026-12-01T00:00:00Z",
            "currency": "USD",
        },
    )
    assert r_camp.status_code == 200
    camp_id = r_camp.json()["id"]

    # 2. Create clipper
    r_clip = api_client.post(
        "/api/clippers",
        headers=AUTH_HEADERS,
        json={"display_name": "Alex", "instagram_usernames": ["alex.clips"]},
    )
    assert r_clip.status_code == 200
    clip_id = r_clip.json()["id"]

    # 3. Submit two links where one is duplicate across submissions
    r_sub1 = api_client.post(
        "/api/reels/submit",
        headers=AUTH_HEADERS,
        json={
            "links_text": "https://www.instagram.com/reel/TestCode111/?igsh=abc\nhttps://instagram.com/reels/TestCode222/",
            "campaign_id": camp_id,
            "clipper_id": clip_id,
            "fetch_immediately": False,
        },
    )
    assert r_sub1.status_code == 200
    assert len(r_sub1.json()["created_ids"]) == 2
    reel1_id = r_sub1.json()["created_ids"][0]

    # Duplicate submission is skipped and listed in already_tracked
    r_sub2 = api_client.post(
        "/api/reels/submit",
        headers=AUTH_HEADERS,
        json={
            "links_text": "https://m.instagram.com/p/TestCode111/",
            "campaign_id": camp_id,
            "clipper_id": clip_id,
            "fetch_immediately": False,
        },
    )
    assert r_sub2.status_code == 200
    assert r_sub2.json()["created_ids"] == []
    assert r_sub2.json()["already_tracked"][0]["shortcode"] == "TestCode111"

    # 4. Enter manual views on reel1
    now_iso = datetime.now(UTC).isoformat()
    r_man = api_client.post(
        f"/api/reels/{reel1_id}/manual",
        headers=AUTH_HEADERS,
        json={"views": 12500, "likes": 400, "comments": 20, "captured_at": now_iso},
    )
    assert r_man.status_code == 200
    assert r_man.json()["views"] == 12500

    # 5. Dashboard & Payouts reflect 12,500 views -> floor(12.5 * 2.0) = $25
    r_dash = api_client.get("/api/dashboard?range_expr=30D", headers=AUTH_HEADERS)
    assert r_dash.status_code == 200
    dash = r_dash.json()
    assert dash["kpis"]["views_gained"] == 12500
    assert dash["kpis"]["payout_owed"] == 25.0
    assert dash["data_trust"]["manual_pct"] == 100.0

    # 6. Verified-only filter excludes manual views from payout
    r_pay_ver = api_client.get("/api/reports/payouts?range_expr=30D&verified_only=true", headers=AUTH_HEADERS)
    assert r_pay_ver.status_code == 200
    assert r_pay_ver.json()["rows"][0]["payout"] == 0.0
