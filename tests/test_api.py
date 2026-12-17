"""Integration tests for FastAPI token protection, submission, duplicates, manual entry, and payout report."""

from __future__ import annotations

from datetime import UTC, datetime

from cliptrack.providers.base import ProfileFetchResult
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

    # 7. Refresh Clipper IG Profile (followers, posts, bio, avatar) & verify View Profile + Trust Score
    runtime = api_client.app.state.runtime  # type: ignore[attr-defined]

    async def _fake_fetch_profile(
        username: str,
        *,
        owner_id: str | None = None,
        graph_clipper_id: int | None = None,
        owner_is_graph_connected: bool = False,
    ) -> ProfileFetchResult:
        return ProfileFetchResult(
            username=username,
            owner_id="987654321",
            full_name="Alex Clips Official",
            biography="Top clipping edits",
            profile_pic_url="https://cdn.example.com/alex.jpg",
            followers_count=18400,
            following_count=312,
            posts_count=64,
            is_verified=True,
            is_private=False,
        )

    runtime.providers.fetch_profile = _fake_fetch_profile

    r_ref = api_client.post(f"/api/clippers/{clip_id}/refresh-profile?range_expr=30D", headers=AUTH_HEADERS)
    assert r_ref.status_code == 200
    detail = r_ref.json()
    assert detail["profile"]["followers_count"] == 18400
    assert detail["profile"]["following_count"] == 312
    assert detail["profile"]["posts_count"] == 64
    assert detail["profile"]["biography"] == "Top clipping edits"
    assert detail["profile"]["is_verified"] is True
    assert detail["trust"]["score"] >= 80
    assert detail["trust"]["grade"] == "High Trust"
    assert len(detail["reels"]) == 2
    assert detail["reels"][0]["shortcode"] == "TestCode111"
    assert detail["reels"][0]["current_views"] == 12500

    # 8. Clippers list also surfaces profile counts & trust score
    r_list = api_client.get("/api/clippers?range_expr=30D", headers=AUTH_HEADERS)
    assert r_list.status_code == 200
    item = r_list.json()[0]
    assert item["profile"]["followers_count"] == 18400
    assert item["profile"]["posts_count"] == 64
    assert item["trust"]["score"] == detail["trust"]["score"]
