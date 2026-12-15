"""Tests for Feature Pass: paste dedupe, auto-clipper, concurrency, soft-delete/undo, and cleanup migration."""

from __future__ import annotations

import threading
from datetime import UTC, datetime

from cliptrack.config import AppConfig
from cliptrack.db import Database
from cliptrack.models import (
    Campaign,
    Clipper,
    ClipperAccount,
    Flag,
    FlagType,
    Reel,
    ReelStatus,
    Snapshot,
)
from cliptrack.providers.base import ReelFetchResult
from cliptrack.services.migration_cleanup import run_cleanup_migration
from cliptrack.services.tracking import (
    find_or_create_clipper_for_owner,
    ingest_fetch_result,
    record_fetch_failure,
    submit_reels_batch,
)
from fastapi.testclient import TestClient

AUTH_HEADERS = {"X-ClipTrack-Token": "test-launch-token-123"}


def test_paste_dedupe_restore_and_invalid_lines(api_client: TestClient) -> None:
    r_camp = api_client.post(
        "/api/campaigns",
        headers=AUTH_HEADERS,
        json={
            "name": "Auto Camp",
            "cpm_rate": 2.0,
            "min_views_for_payout": 0,
            "count_mode": "POSTED",
            "start_date": "2026-12-01T00:00:00Z",
            "currency": "USD",
        },
    )
    camp_id = r_camp.json()["id"]

    # First paste: duplicate inside same paste + blank line + invalid line
    r1 = api_client.post(
        "/api/reels/submit",
        headers=AUTH_HEADERS,
        json={
            "links_text": (
                "https://www.instagram.com/reel/CodeAAA111/?igsh=1\n"
                "\n"
                "https://instagram.com/reels/CodeAAA111/\n"
                "https://tiktok.com/@bad/video/1\n"
                "https://www.instagram.com/reel/CodeBBB222/\n"
            ),
            "campaign_id": camp_id,
            "clipper_id": None,
            "fetch_immediately": False,
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert len(d1["created_ids"]) == 2
    assert len(d1["invalid_lines"]) == 1
    assert d1["already_tracked"] == []
    assert "2 added" in d1["summary"]

    reel_a_id = d1["created_ids"][0]
    reel_b_id = d1["created_ids"][1]

    # Soft-delete reel_b
    r_del = api_client.post(
        "/api/reels/bulk-delete",
        headers=AUTH_HEADERS,
        json={"reel_ids": [reel_b_id]},
    )
    assert r_del.status_code == 200
    assert r_del.json()["deleted_count"] == 1

    # Second paste: CodeAAA111 is already tracked, CodeBBB222 is restored (not re-created!)
    r2 = api_client.post(
        "/api/reels/submit",
        headers=AUTH_HEADERS,
        json={
            "links_text": "https://www.instagram.com/reel/CodeAAA111/\nhttps://www.instagram.com/reel/CodeBBB222/",
            "campaign_id": camp_id,
            "clipper_id": None,
            "fetch_immediately": False,
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["created_ids"] == []
    assert d2["restored_ids"] == [reel_b_id]
    assert len(d2["already_tracked"]) == 1
    assert d2["already_tracked"][0]["id"] == reel_a_id
    assert "1 already tracked" in d2["summary"]
    assert "1 restored" in d2["summary"]


def test_find_or_create_owner_id_handle_change_and_numeric_guard(test_db: Database) -> None:
    with test_db.session() as sess:
        camp = Campaign(
            name="C1",
            cpm_rate=1.0,
            min_views_for_payout=0,
            count_mode="POSTED",
            start_date=datetime(2026, 12, 1, tzinfo=UTC),
            currency="USD",
        )
        sess.add(camp)
        sess.flush()

        # Numeric ID alone must NEVER create a profile
        assert find_or_create_clipper_for_owner(sess, owner_id="999888777", owner_username="999888777") is None
        assert find_or_create_clipper_for_owner(sess, owner_id="999888777", owner_username=None) is None

        # Create by username + owner_id
        cid1 = find_or_create_clipper_for_owner(sess, owner_id="999888777", owner_username="@CreatorOne")
        assert cid1 is not None

        # Same handle different case -> same clipper
        cid2 = find_or_create_clipper_for_owner(sess, owner_id=None, owner_username="  creatorone ")
        assert cid2 == cid1

        # Username changed, same owner_id -> updates handle, keeps same clipper!
        cid3 = find_or_create_clipper_for_owner(sess, owner_id="999888777", owner_username="CreatorRenamed")
        assert cid3 == cid1
        acc = sess.query(ClipperAccount).filter(ClipperAccount.clipper_id == cid1).one()
        assert acc.instagram_username == "creatorrenamed"


def test_concurrent_auto_create_produces_single_clipper(tmp_config: AppConfig) -> None:
    db = Database(tmp_config.sqlite_url, db_path=tmp_config.db_path)
    try:
        results: list[int | None] = []
        lock = threading.Lock()
        barrier = threading.Barrier(2)

        def worker() -> None:
            barrier.wait()
            with db.session() as sess:
                cid = find_or_create_clipper_for_owner(
                    sess,
                    owner_id="777666555",
                    owner_username="concurrent_clipper",
                    auto_create=True,
                )
                with lock:
                    results.append(cid)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

        assert len(results) == 2
        assert results[0] is not None
        assert results[0] == results[1]
        with db.session() as sess:
            assert sess.query(Clipper).count() == 1
            assert sess.query(ClipperAccount).count() == 1
    finally:
        db.close()


def test_unassigned_then_auto_assign_and_owner_change_flag(test_db: Database) -> None:
    with test_db.session() as sess:
        camp = Campaign(
            name="C2",
            cpm_rate=1.0,
            min_views_for_payout=0,
            count_mode="POSTED",
            start_date=datetime(2026, 12, 1, tzinfo=UTC),
            currency="USD",
        )
        sess.add(camp)
        sess.flush()

        sub = submit_reels_batch(
            sess,
            links_text="https://www.instagram.com/reel/Unassigned1/",
            campaign_id=camp.id,
            clipper_id=None,
        )
        rid = sub["created_ids"][0]

        # 1) First fetch returns numeric-only owner -> stays Unassigned / needs_owner
        ingest_fetch_result(
            sess,
            rid,
            ReelFetchResult(shortcode="Unassigned1", owner_id="12345", owner_username="12345", views=100),
        )
        reel = sess.get(Reel, rid)
        assert reel is not None
        assert reel.clipper_id is None
        assert reel.status == ReelStatus.NEEDS_OWNER.value

        # 2) Later fetch resolves real username -> auto-assigns clipper!
        ingest_fetch_result(
            sess,
            rid,
            ReelFetchResult(shortcode="Unassigned1", owner_id="12345", owner_username="real_user", views=250),
        )
        sess.refresh(reel)
        assert reel.clipper_id is not None
        assert reel.owner_username == "real_user"
        assert reel.status == ReelStatus.ACTIVE.value
        original_clipper_id = reel.clipper_id

        # 3) Later fetch reports a DIFFERENT owner -> keeps first owner, raises OWNER_CHANGED flag, does NOT move!
        ingest_fetch_result(
            sess,
            rid,
            ReelFetchResult(shortcode="Unassigned1", owner_id="99999", owner_username="other_user", views=400),
        )
        sess.refresh(reel)
        assert reel.clipper_id == original_clipper_id
        assert reel.owner_username == "real_user"
        flags = sess.query(Flag).filter(Flag.reel_id == rid, Flag.type == FlagType.OWNER_CHANGED.value).all()
        assert len(flags) == 1

        # 4) Private / 404 failure sets status unavailable
        record_fetch_failure(sess, rid, error_code="PRIVATE_ACCOUNT", error_message="Private")
        sess.refresh(reel)
        assert reel.status == ReelStatus.UNAVAILABLE.value


def test_soft_delete_undo_purge_and_clipper_delete_options(api_client: TestClient) -> None:
    camp_id = api_client.post(
        "/api/campaigns",
        headers=AUTH_HEADERS,
        json={
            "name": "Del Camp",
            "cpm_rate": 2.0,
            "min_views_for_payout": 0,
            "count_mode": "POSTED",
            "start_date": "2026-12-01T00:00:00Z",
            "currency": "USD",
        },
    ).json()["id"]
    c1_id = api_client.post(
        "/api/clippers",
        headers=AUTH_HEADERS,
        json={"display_name": "ClipperA", "instagram_usernames": ["clippera"]},
    ).json()["id"]
    c2_id = api_client.post(
        "/api/clippers",
        headers=AUTH_HEADERS,
        json={"display_name": "ClipperB", "instagram_usernames": ["clipperb"]},
    ).json()["id"]

    r_sub1 = api_client.post(
        "/api/reels/submit",
        headers=AUTH_HEADERS,
        json={"links_text": "https://www.instagram.com/reel/DelReel1/", "campaign_id": camp_id, "clipper_id": c1_id, "fetch_immediately": False},
    ).json()["created_ids"][0]
    r_sub2 = api_client.post(
        "/api/reels/submit",
        headers=AUTH_HEADERS,
        json={"links_text": "https://www.instagram.com/reel/DelReel2/", "campaign_id": camp_id, "clipper_id": c2_id, "fetch_immediately": False},
    ).json()["created_ids"][0]

    now_iso = datetime.now(UTC).isoformat()
    api_client.post(f"/api/reels/{r_sub1}/manual", headers=AUTH_HEADERS, json={"views": 5000, "captured_at": now_iso})
    api_client.post(f"/api/reels/{r_sub2}/manual", headers=AUTH_HEADERS, json={"views": 3000, "captured_at": now_iso})

    # Before delete: 8000 views
    assert api_client.get("/api/dashboard?range_expr=30D", headers=AUTH_HEADERS).json()["kpis"]["views_gained"] == 8000

    # Soft delete r_sub1
    del_res = api_client.post("/api/reels/bulk-delete", headers=AUTH_HEADERS, json={"reel_ids": [r_sub1]}).json()
    assert del_res["total_views"] == 5000
    assert api_client.get("/api/dashboard?range_expr=30D", headers=AUTH_HEADERS).json()["kpis"]["views_gained"] == 3000

    # Trash lists r_sub1 with its snapshot intact
    trash = api_client.get("/api/trash", headers=AUTH_HEADERS).json()
    assert len(trash) == 1
    assert trash[0]["id"] == r_sub1
    assert trash[0]["snapshot_count"] == 1

    # Undo restore brings back 8000 views
    api_client.post("/api/reels/bulk-restore", headers=AUTH_HEADERS, json={"reel_ids": [r_sub1]})
    assert api_client.get("/api/dashboard?range_expr=30D", headers=AUTH_HEADERS).json()["kpis"]["views_gained"] == 8000

    # Soft delete + permanent purge removes reel & snapshots
    api_client.post("/api/reels/bulk-delete", headers=AUTH_HEADERS, json={"reel_ids": [r_sub1]})
    purge = api_client.post("/api/trash/purge", headers=AUTH_HEADERS, json={"reel_ids": [r_sub1]}).json()
    assert purge["purged_count"] == 1
    assert api_client.get("/api/trash", headers=AUTH_HEADERS).json() == []

    # Delete ClipperB keeping reels as Unassigned
    api_client.post(
        "/api/clippers/bulk-delete",
        headers=AUTH_HEADERS,
        json={"clipper_ids": [c2_id], "delete_reels": False},
    )
    reels = api_client.get("/api/reels?range_expr=30D", headers=AUTH_HEADERS).json()["items"]
    assert len(reels) == 1
    assert reels[0]["clipper_name"] == "Unassigned"


def test_cleanup_migration_merges_duplicates_and_fixes_numeric_owner(tmp_config: AppConfig) -> None:
    # Create DB and drop unique indexes to simulate legacy pre-migration duplicate rows
    tmp_config.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(tmp_config.sqlite_url, db_path=None)
    try:
        from sqlalchemy import text
        with db.engine.begin() as conn:
            conn.execute(text("DROP INDEX IF EXISTS uq_clipper_accounts_owner_id"))
        with db.session() as sess:
            camp = Campaign(
                name="Legacy",
                cpm_rate=1.0,
                min_views_for_payout=0,
                count_mode="POSTED",
                start_date=datetime(2026, 12, 1, tzinfo=UTC),
                currency="USD",
            )
            c_old = Clipper(display_name="OldProfile", created_at=datetime(2026, 12, 1, tzinfo=UTC))
            c_dup = Clipper(display_name="DupProfile", created_at=datetime(2026, 12, 2, tzinfo=UTC))
            sess.add_all([camp, c_old, c_dup])
            sess.flush()

            # Drop unique constraint temporarily isn't needed if we test owner_id collision across two handles
            acc1 = ClipperAccount(clipper_id=c_old.id, instagram_username="same_handle", owner_id="111")
            acc2 = ClipperAccount(clipper_id=c_dup.id, instagram_username="other_handle", owner_id="111")
            sess.add_all([acc1, acc2])
            sess.flush()

            r = Reel(
                shortcode="LegReel1",
                url="https://www.instagram.com/reel/LegReel1/",
                campaign_id=camp.id,
                clipper_id=c_dup.id,
                owner_username="987654321",
                status=ReelStatus.ACTIVE.value,
            )
            sess.add(r)
            sess.flush()
            sess.add(Snapshot(reel_id=r.id, views=420, source_provider="session", confidence="scraped"))

        with db.session() as sess:
            report = run_cleanup_migration(sess, force=True)
            assert len(report.merged_clipper_pairs) == 1
            assert report.moved_reels == 1
            assert report.fixed_numeric_owners == 1
            assert sess.query(Clipper).count() == 1
            assert sess.query(Snapshot).count() == 1
            migrated_reel = sess.query(Reel).one()
            assert migrated_reel.clipper_id == c_old.id
            assert migrated_reel.owner_id == "987654321"
            assert migrated_reel.owner_username is None
    finally:
        db.close()
