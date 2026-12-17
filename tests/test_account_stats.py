from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cliptrack.api.app import create_app
from cliptrack.api.routes import _distinct_accounts
from cliptrack.config import AppConfig
from cliptrack.db import Database
from cliptrack.models import AccountStat, Base, Clipper, ClipperAccount
from cliptrack.providers.base import ProfileFetchResult
from cliptrack.providers.session_provider import parse_ig_profile_html
from cliptrack.services.tracking import apply_profile_to_account, record_profile_failure


def test_parse_ig_profile_html_rejects_abbreviated_counts() -> None:
    abbr_html = '<meta property="og:description" content="1.2M Followers, 10 Following, 50 Posts - See Instagram photos" />'
    res_abbr = parse_ig_profile_html(abbr_html, "bigacct")
    assert res_abbr is None or res_abbr.followers_count is None

    exact_html = '<meta property="og:description" content="1,234 Followers, 10 Following, 50 Posts - See Instagram photos" />'
    res_exact = parse_ig_profile_html(exact_html, "exactacct")
    assert res_exact is not None
    assert res_exact.followers_count == 1234
    assert res_exact.following_count == 10
    assert res_exact.posts_count == 50


def test_account_stats_rules_zero_failure_rename_and_dedupe(tmp_path: Path) -> None:
    db = Database(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    Base.metadata.create_all(db.engine)

    with db.session() as sess:
        cl = Clipper(display_name="MultiClipper")
        sess.add(cl)
        sess.flush()

        acc1 = ClipperAccount(clipper_id=cl.id, instagram_username="handle_one", owner_id="1001")
        acc2 = ClipperAccount(clipper_id=cl.id, instagram_username="handle_two", owner_id="1002")
        sess.add_all([acc1, acc2])
        sess.flush()

        # Missing followers must never write 0
        apply_profile_to_account(
            acc1,
            ProfileFetchResult(username="handle_one", followers_count=None, source_provider="session"),
            session=sess,
        )
        assert acc1.followers_count is None
        assert sess.scalar(sa.select(sa.func.count(AccountStat.id))) == 0

        # Real 0 followers is stored as 0
        apply_profile_to_account(
            acc1,
            ProfileFetchResult(username="handle_one", followers_count=0, posts_count=0, source_provider="session"),
            session=sess,
        )
        assert acc1.followers_count == 0
        assert sess.scalar(sa.select(sa.func.count(AccountStat.id))) == 1

        # Update with real count + rename handle preserves history
        apply_profile_to_account(
            acc1,
            ProfileFetchResult(
                username="handle_one_renamed",
                owner_id="1001",
                followers_count=1500,
                posts_count=12,
                source_provider="graph",
            ),
            session=sess,
        )
        assert acc1.instagram_username == "handle_one_renamed"
        assert acc1.followers_count == 1500

        # Failure keeps last known followers_count and records stale error
        record_profile_failure(sess, acc1, error_code="RATE_LIMITED", error_message="HTTP 429")
        assert acc1.followers_count == 1500
        assert acc1.last_profile_error_code == "RATE_LIMITED"

        # Multiple handles sum distinct accounts only (1500 + 300, skipping duplicate owner_id=1001)
        apply_profile_to_account(
            acc2,
            ProfileFetchResult(username="handle_two", owner_id="1002", followers_count=300, source_provider="session"),
            session=sess,
        )
        in_mem_dup = ClipperAccount(clipper_id=cl.id, instagram_username="handle_one_alias", owner_id="1001", followers_count=1500)
        distinct = _distinct_accounts([acc1, acc2, in_mem_dup])
        assert len(distinct) == 2
        assert sum(a.followers_count or 0 for a in distinct) == 1800


def test_scheduler_24h_cap_and_owner_id_dedupe(tmp_path: Path, monkeypatch) -> None:
    cfg = AppConfig(data_dir=tmp_path, resource_root=Path(r"D:\GLINT\ClipTrack"))
    app = create_app(config=cfg, start_scheduler=False)
    rt = app.state.runtime

    with rt.db.session() as sess:
        cl = Clipper(display_name="SchedClipper")
        sess.add(cl)
        sess.flush()
        a1 = ClipperAccount(clipper_id=cl.id, instagram_username="alpha", owner_id="777")
        a2 = ClipperAccount(
            clipper_id=cl.id,
            instagram_username="beta",
            owner_id="888",
            followers_count=500,
            profile_fetched_at=datetime.now(UTC) - timedelta(hours=2),
        )
        sess.add_all([a1, a2])

    fetched_users: list[str] = []

    async def fake_fetch_profile(username: str, **_kwargs) -> ProfileFetchResult:
        fetched_users.append(username)
        return ProfileFetchResult(username=username, followers_count=900, posts_count=10, source_provider="session")

    monkeypatch.setattr(rt.providers, "fetch_profile", fake_fetch_profile)

    # First run: only alpha (never fetched) runs; beta was fetched 2h ago (< 24h)
    asyncio.run(rt.scheduler.refresh_due_profiles(force_all=False))
    assert fetched_users == ["alpha"]

    # Force run bypasses 24h interval
    asyncio.run(rt.scheduler.refresh_due_profiles(force_all=True))
    assert set(fetched_users) == {"alpha", "beta"}


def test_migration_0006_clears_bogus_zeros_and_backfills(tmp_path: Path) -> None:
    db_file = tmp_path / "mig.db"
    cfg = Config(str(Path(r"D:\GLINT\ClipTrack\backend\alembic.ini")))
    cfg.set_main_option("script_location", str(Path(r"D:\GLINT\ClipTrack\backend\cliptrack\alembic")))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file.as_posix()}")

    command.upgrade(cfg, "0005_mobile_remote_access")

    eng = sa.create_engine(f"sqlite:///{db_file.as_posix()}")
    with eng.begin() as conn:
        conn.execute(sa.text("INSERT INTO clippers (display_name, notes, auto_created, created_at) VALUES ('C1', '', 1, '2026-12-01T00:00:00Z')"))
        cid = conn.execute(sa.text("SELECT id FROM clippers")).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO clipper_accounts (clipper_id, instagram_username, followers_count, profile_fetched_at, graph_connected, is_verified, is_private) "
                "VALUES (:cid, 'bogus_zero', 0, NULL, 0, 0, 0), (:cid, 'real_acc', 1200, '2026-12-10T00:00:00Z', 0, 0, 0)"
            ),
            {"cid": cid},
        )

    command.upgrade(cfg, "head")

    with eng.connect() as conn:
        bogus = conn.execute(sa.text("SELECT followers_count FROM clipper_accounts WHERE instagram_username='bogus_zero'")).scalar_one()
        assert bogus is None
        stats_rows = conn.execute(sa.text("SELECT followers, confidence FROM account_stats")).fetchall()
        assert len(stats_rows) == 1
        assert stats_rows[0][0] == 1200
        assert stats_rows[0][1] == "scraped"
