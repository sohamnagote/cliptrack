"""Explicit demo data loader — triggered ONLY via Settings 'Load demo data' button."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from cliptrack.models import (
    Campaign,
    CampaignStatus,
    Clipper,
    ClipperAccount,
    ConfidenceLevel,
    CountMode,
    Flag,
    FlagType,
    Reel,
    ReelStatus,
    Snapshot,
    SnapshotMetric,
)


def load_demo_data(session: Session) -> dict[str, int]:
    """Populate realistic sample campaigns, clippers, reels, and snapshots on user request."""
    existing = session.scalar(select(Campaign.id).limit(1))
    if existing is not None:
        # Avoid duplicating demo campaigns if already seeded
        demo_exists = session.scalar(
            select(Campaign.id).where(Campaign.name == "Creator Shorts Launch (Demo)").limit(1)
        )
        if demo_exists is not None:
            return {"campaigns": 0, "clippers": 0, "reels": 0, "snapshots": 0}

    now = datetime.now(UTC)

    c1 = Campaign(
        name="Creator Shorts Launch (Demo)",
        cpm_rate=2.50,
        min_views_for_payout=1000,
        max_payout_per_reel=250.0,
        count_mode=CountMode.POSTED.value,
        start_date=now - timedelta(days=20),
        end_date=now + timedelta(days=10),
        status=CampaignStatus.ACTIVE.value,
        currency="USD",
    )
    c2 = Campaign(
        name="Podcast Highlights Sprint (Demo)",
        cpm_rate=1.80,
        min_views_for_payout=5000,
        max_payout_per_reel=180.0,
        count_mode=CountMode.SINCE_SUBMISSION.value,
        start_date=now - timedelta(days=14),
        end_date=None,
        status=CampaignStatus.ACTIVE.value,
        currency="USD",
    )
    session.add_all([c1, c2])
    session.flush()

    clippers_spec = [
        ("Aarav Edits", None, ["aarav.clips", "aarav.backup"], True),
        ("Maya Cuts", 3.00, ["mayacuts.ig"], False),
        ("Dev Motion", None, ["devmotion.reels", "dev.archive"], False),
        ("Zara Clips", 2.25, ["zaraclips"], False),
    ]
    clipper_objs: list[Clipper] = []
    for name, rate, handles, graph_conn in clippers_spec:
        cl = Clipper(display_name=name, notes="Demo clipper profile", custom_cpm_rate=rate)
        session.add(cl)
        session.flush()
        for h in handles:
            session.add(
                ClipperAccount(
                    clipper_id=cl.id,
                    instagram_username=h.lower(),
                    graph_connected=graph_conn,
                )
            )
        clipper_objs.append(cl)
    session.flush()

    reels_spec = [
        ("DemoReel01A", c1.id, clipper_objs[0].id, "aarav.clips", 12, "Hook edit — viral cold open", [4200, 18900, 41200, 68500, 89400], "graph", ConfidenceLevel.VERIFIED.value),
        ("DemoReel02B", c1.id, clipper_objs[0].id, "aarav.backup", 9, "Founder story 30s cut", [1800, 7400, 15200, 22400, 28100], "graph", ConfidenceLevel.VERIFIED.value),
        ("DemoReel03C", c1.id, clipper_objs[1].id, "mayacuts.ig", 10, "Fast caption retention edit", [3100, 12800, 29400, 51200, 73800], "session", ConfidenceLevel.SCRAPED.value),
        ("DemoReel04D", c1.id, clipper_objs[1].id, "mayacuts.ig", 5, "Product teardown teaser", [950, 4100, 4100, 4100, 4100], "session", ConfidenceLevel.SCRAPED.value),
        ("DemoReel05E", c1.id, clipper_objs[2].id, "devmotion.reels", 7, "Motion typography hook", [2200, 9600, 18400, 27900, 34600], "ytdlp", ConfidenceLevel.SCRAPED.value),
        ("DemoReel06F", c2.id, clipper_objs[2].id, "dev.archive", 6, "Clip #14 — deep dive take", [11000, 13400, 17900, 24100, 31500], "manual", ConfidenceLevel.MANUAL.value),
        ("DemoReel07G", c2.id, clipper_objs[3].id, "zaraclips", 4, "Debate reaction clip", [1400, 5800, 11900, 19800, 26700], "session", ConfidenceLevel.SCRAPED.value),
        ("DemoReel08H", c2.id, clipper_objs[3].id, "unlinked.handle", 3, "Unverified handle test clip", [800, 2900, 6400, 9200, 12100], "session", ConfidenceLevel.SCRAPED.value),
    ]

    snap_count = 0
    for code, camp_id, clip_id, owner, age_days, caption, curve, prov, conf in reels_spec:
        posted_at = now - timedelta(days=age_days)
        submitted_at = posted_at + timedelta(hours=2)
        reel = Reel(
            shortcode=code,
            url=f"https://www.instagram.com/reel/{code}/",
            campaign_id=camp_id,
            clipper_id=clip_id,
            owner_username=owner,
            caption=caption,
            duration_sec=28.5,
            posted_at=posted_at,
            submitted_at=submitted_at,
            status=ReelStatus.FLAGGED.value if owner == "unlinked.handle" else ReelStatus.ACTIVE.value,
            tracking_ends_at=posted_at + timedelta(days=30),
            last_checked_at=now - timedelta(hours=1),
            needs_manual_check=False,
        )
        session.add(reel)
        session.flush()

        n = len(curve)
        for idx, views in enumerate(curve):
            frac = idx / max(1, n - 1)
            cap_at = posted_at + timedelta(hours=4) + (now - timedelta(hours=1) - (posted_at + timedelta(hours=4))) * frac
            likes = max(12, int(views * 0.042))
            comments = max(1, int(views * 0.0028))
            snap = Snapshot(
                reel_id=reel.id,
                captured_at=cap_at,
                views=views,
                likes=likes,
                comments=comments,
                source_provider=prov,
                confidence=conf,
            )
            session.add(snap)
            session.flush()
            snap_count += 1
            if prov == "graph":
                session.add_all(
                    [
                        SnapshotMetric(snapshot_id=snap.id, metric="reach", value=float(int(views * 0.84))),
                        SnapshotMetric(snapshot_id=snap.id, metric="saves", value=float(int(views * 0.011))),
                        SnapshotMetric(snapshot_id=snap.id, metric="shares", value=float(int(views * 0.008))),
                    ]
                )

        if owner == "unlinked.handle":
            session.add(
                Flag(
                    reel_id=reel.id,
                    type=FlagType.OWNER_MISMATCH.value,
                    message="Reel owner @unlinked.handle does not match Zara Clips's registered handles (@zaraclips).",
                    resolved=False,
                )
            )

    session.flush()
    return {
        "campaigns": 2,
        "clippers": len(clipper_objs),
        "reels": len(reels_spec),
        "snapshots": snap_count,
    }
