from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cliptrack.api.app import create_app
from cliptrack.config import AppConfig
from cliptrack.core.urls import canonical_reel_url, format_reel_links, normalize_instagram_url
from cliptrack.desktop.app import read_win32_clipboard, write_win32_clipboard
from cliptrack.models import Campaign, Clipper, Reel, Snapshot
from fastapi.testclient import TestClient


def test_canonical_url_and_format_exactness() -> None:
    for raw in (
        "https://www.instagram.com/reel/AbCd123/?igsh=xyz&utm_source=ig_web_copy_link",
        "https://m.instagram.com/reels/AbCd123/",
        "https://instagram.com/p/AbCd123?taken-by=user",
        "https://www.instagram.com/tv/AbCd123/",
    ):
        norm = normalize_instagram_url(raw)
        assert canonical_reel_url(norm.shortcode) == "https://www.instagram.com/reel/AbCd123/"

    u1 = canonical_reel_url("AAA")
    u2 = canonical_reel_url("BBB")
    u3 = canonical_reel_url("CCC")
    u4 = canonical_reel_url("DDD")
    u5 = canonical_reel_url("EEE")

    assert format_reel_links([u1], "blank_line") == "https://www.instagram.com/reel/AAA/"
    assert format_reel_links([u1, u2], "blank_line") == (
        "https://www.instagram.com/reel/AAA/\n\nhttps://www.instagram.com/reel/BBB/"
    )
    assert format_reel_links([u1, u2, u3, u4, u5], "blank_line") == (
        "https://www.instagram.com/reel/AAA/\n\n"
        "https://www.instagram.com/reel/BBB/\n\n"
        "https://www.instagram.com/reel/CCC/\n\n"
        "https://www.instagram.com/reel/DDD/\n\n"
        "https://www.instagram.com/reel/EEE/"
    )
    assert format_reel_links([u1, u2], "no_gap") == (
        "https://www.instagram.com/reel/AAA/\nhttps://www.instagram.com/reel/BBB/"
    )
    assert format_reel_links([u1, u2], "numbered") == (
        "1. https://www.instagram.com/reel/AAA/\n2. https://www.instagram.com/reel/BBB/"
    )


def test_copy_links_endpoint_order_deleted_and_550_reels(tmp_path: Path) -> None:
    cfg = AppConfig(data_dir=tmp_path, resource_root=Path(r"D:\GLINT\ClipTrack"), launch_token="cp-tok")
    app = create_app(config=cfg, start_scheduler=False)
    rt = app.state.runtime
    now = datetime.now(UTC)

    with rt.db.session() as sess:
        camp = Campaign(name="CopyCamp", cpm_rate=1.0, start_date=now - timedelta(days=10), currency="USD")
        clip = Clipper(display_name="CopyClipper")
        sess.add_all([camp, clip])
        sess.flush()

        # Seed 550 active reels + 1 soft-deleted reel
        reels = []
        for i in range(550):
            r = Reel(
                shortcode=f"Cp{i:04d}",
                url=f"https://m.instagram.com/reels/Cp{i:04d}/?utm_source=test",
                campaign_id=camp.id,
                clipper_id=clip.id,
                posted_at=now - timedelta(days=2),
                submitted_at=now - timedelta(days=2) + timedelta(seconds=i),
                status="active",
                fetch_state="done",
            )
            reels.append(r)
        deleted_reel = Reel(
            shortcode="Del9999",
            url="https://www.instagram.com/reel/Del9999/",
            campaign_id=camp.id,
            clipper_id=clip.id,
            posted_at=now - timedelta(days=2),
            submitted_at=now - timedelta(days=2),
            status="active",
            fetch_state="done",
            deleted_at=now,
        )
        sess.add_all(reels + [deleted_reel])
        sess.flush()

        sess.bulk_insert_mappings(
            Snapshot,
            [
                {
                    "reel_id": r.id,
                    "captured_at": now - timedelta(hours=1),
                    "views": 100 + idx * 10,
                    "source_provider": "session",
                    "confidence": "scraped",
                }
                for idx, r in enumerate(reels)
            ],
        )
        selected_ids = [reels[0].id, reels[549].id, deleted_reel.id]

    client = TestClient(app)
    headers = {"X-ClipTrack-Token": "cp-tok"}

    # Selected IDs: returned in table sort order (highest gained views first), deleted excluded
    r_sel = client.post(
        "/api/reels/copy-links",
        headers=headers,
        json={"reel_ids": selected_ids, "range_expr": "7D", "format": "blank_line"},
    )
    assert r_sel.status_code == 200
    d_sel = r_sel.json()
    assert d_sel["count"] == 2
    assert d_sel["text"] == (
        "https://www.instagram.com/reel/Cp0549/\n\nhttps://www.instagram.com/reel/Cp0000/"
    )

    # Select all matching across 550 reels
    r_all = client.post(
        "/api/reels/copy-links",
        headers=headers,
        json={"select_all_matching": True, "range_expr": "7D", "format": "no_gap"},
    )
    assert r_all.status_code == 200
    d_all = r_all.json()
    assert d_all["count"] == 550
    lines = d_all["text"].split("\n")
    assert len(lines) == 550
    assert lines[0] == "https://www.instagram.com/reel/Cp0549/"
    assert lines[-1] == "https://www.instagram.com/reel/Cp0000/"


def test_win32_clipboard_crlf_and_utf8() -> None:
    if sys.platform != "win32":
        return
    prev = read_win32_clipboard()
    sample = "https://www.instagram.com/reel/AAA/\n\nhttps://www.instagram.com/reel/BBB/\n✓"
    try:
        ok = write_win32_clipboard(sample)
        assert ok is True
        raw = read_win32_clipboard()
        assert raw == "https://www.instagram.com/reel/AAA/\r\n\r\nhttps://www.instagram.com/reel/BBB/\r\n✓"
    finally:
        if prev:
            write_win32_clipboard(prev)
