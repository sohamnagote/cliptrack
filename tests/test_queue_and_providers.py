"""Tests for rate limiter, priority queue, provider fallback order, and degraded state."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cliptrack.config import AppConfig
from cliptrack.core.queue import (
    GlobalRequestQueue,
    HealthColor,
    ProviderHealthState,
    QueuedReelCandidate,
    RateLimitConfig,
    SlidingRateLimiter,
    sort_priority_candidates,
)
from cliptrack.db import Database
from cliptrack.models import Campaign, CountMode, FetchState, Reel, Setting
from cliptrack.providers.base import (
    ProfileFetchResult,
    ProviderError,
    ProviderErrorCode,
    ReelFetchResult,
)
from cliptrack.providers.manager import ProviderManager
from cliptrack.providers.manual_provider import ManualProvider
from cliptrack.providers.session_provider import parse_compact_count, parse_ig_profile_html
from cliptrack.scheduler import TrackingScheduler
from cliptrack.services.migration_cleanup import run_cleanup_migration


def test_sliding_rate_limiter_caps_and_pause() -> None:
    cfg = RateLimitConfig(min_delay_sec=10.0, max_delay_sec=10.0, max_per_hour=2, max_per_day=5)
    limiter = SlidingRateLimiter(cfg)
    t0 = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

    assert limiter.next_available_delay(t0, jitter=False) == 0.0
    limiter.record_request(t0)
    # Within 10s min delay
    assert limiter.next_available_delay(t0 + timedelta(seconds=3), jitter=False) == 7.0
    limiter.record_request(t0 + timedelta(seconds=15))
    # Hourly cap of 2 hit -> must wait until t0 + 1h
    wait = limiter.next_available_delay(t0 + timedelta(seconds=30), jitter=False)
    assert wait == 3570.0

    # Pause for 60 min
    limiter.pause_for(60, t0 + timedelta(hours=2))
    assert limiter.is_paused(t0 + timedelta(hours=2, minutes=30)) is True
    assert limiter.is_paused(t0 + timedelta(hours=3, minutes=1)) is False


def test_priority_queue_orders_newest_then_growth() -> None:
    now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    items = [
        QueuedReelCandidate(1, "OLD_LOW", now - timedelta(days=5), recent_growth=100, overdue_seconds=500),
        QueuedReelCandidate(2, "OLD_HIGH", now - timedelta(days=4), recent_growth=9000, overdue_seconds=100),
        QueuedReelCandidate(3, "NEW_1", now - timedelta(hours=6), recent_growth=200, overdue_seconds=10),
        QueuedReelCandidate(4, "NEW_2", now - timedelta(hours=2), recent_growth=50, overdue_seconds=5),
    ]
    ordered = [c.shortcode for c in sort_priority_candidates(items, now=now)]
    assert ordered == ["NEW_2", "NEW_1", "OLD_HIGH", "OLD_LOW"]


def test_provider_health_degraded_and_red() -> None:
    state = ProviderHealthState(name="session")
    t0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
    assert state.color(t0) == HealthColor.GREEN

    # 3 failures -> yellow degraded for 2h
    assert state.record_failure("err1", now=t0) is False
    assert state.record_failure("err2", now=t0) is False
    assert state.record_failure("err3", now=t0) is True
    assert state.is_degraded(t0 + timedelta(minutes=30)) is True
    assert state.color(t0 + timedelta(minutes=30)) == HealthColor.YELLOW
    assert state.is_degraded(t0 + timedelta(hours=2, minutes=1)) is False

    # Auth failure -> RED
    state.record_failure("expired", is_auth_or_checkpoint=True, now=t0)
    assert state.color(t0) == HealthColor.RED


class _StubSession:
    name = "session"
    confidence = "scraped"

    def __init__(self, fail_with: ProviderError | None = None) -> None:
        self.fail_with = fail_with
        self.calls = 0

    async def fetch_reel(self, shortcode_or_url: str) -> ReelFetchResult:
        self.calls += 1
        if self.fail_with:
            raise self.fail_with
        return ReelFetchResult(shortcode="ABC123", views=1000, source_provider="session", confidence="scraped")


class _StubYtDlp:
    name = "ytdlp"
    confidence = "scraped"

    def __init__(self, views: int = 2222) -> None:
        self.views = views
        self.calls = 0

    async def fetch_reel(self, shortcode_or_url: str) -> ReelFetchResult:
        self.calls += 1
        return ReelFetchResult(shortcode="ABC123", views=self.views, source_provider="ytdlp", confidence="scraped")


class _StubGraph:
    name = "graph"
    confidence = "verified"

    def __init__(self) -> None:
        self.calls = 0

    async def fetch_reel_for_clipper(self, shortcode_or_url: str, clipper_id: int) -> ReelFetchResult:
        self.calls += 1
        return ReelFetchResult(shortcode="ABC123", views=3333, source_provider="graph", confidence="verified")


@pytest.mark.asyncio
async def test_provider_fallback_order_and_graph_priority() -> None:
    notifications: list[tuple[str, str]] = []
    sess = _StubSession(fail_with=ProviderError(ProviderErrorCode.AUTH_FAILED, "expired", provider="session"))
    ytdlp = _StubYtDlp(views=2500)
    graph = _StubGraph()

    mgr = ProviderManager(sess, ytdlp, graph, ManualProvider(), on_notify=lambda t, m: notifications.append((t, m)))  # type: ignore[arg-type]
    mgr.update_rate_config(RateLimitConfig(min_delay_sec=0.0, max_delay_sec=0.0, max_per_hour=100, max_per_day=1000))

    # 1) Connected clipper prioritizes Graph API first
    res_graph = await mgr.fetch_with_fallback("https://www.instagram.com/reel/ABC123/", graph_clipper_id=7, owner_is_graph_connected=True)
    assert res_graph.source_provider == "graph"
    assert res_graph.confidence == "verified"
    assert graph.calls == 1

    # 2) Non-graph reel tries session -> auth fails -> marks RED & pauses scraping -> wait: pause blocks ytdlp if same scraper budget!
    # When session fails with PROVIDER_DOWN, ytdlp backup runs immediately:
    sess2 = _StubSession(fail_with=ProviderError(ProviderErrorCode.PROVIDER_DOWN, "timeout", provider="session"))
    mgr2 = ProviderManager(sess2, ytdlp, graph, ManualProvider())  # type: ignore[arg-type]
    mgr2.update_rate_config(RateLimitConfig(min_delay_sec=0.0, max_delay_sec=0.0, max_per_hour=100, max_per_day=1000))
    res_fallback = await mgr2.fetch_with_fallback("https://www.instagram.com/reel/ABC123/")
    assert res_fallback.source_provider == "ytdlp"
    assert res_fallback.views == 2500

    # After 3 consecutive failures, session is skipped (degraded) without calling it
    await mgr2.fetch_with_fallback("https://www.instagram.com/reel/ABC123/")
    await mgr2.fetch_with_fallback("https://www.instagram.com/reel/ABC123/")
    assert sess2.calls == 3
    await mgr2.fetch_with_fallback("https://www.instagram.com/reel/ABC123/")
    assert sess2.calls == 3  # skipped while degraded


@pytest.mark.asyncio
async def test_global_request_queue_allows_bounded_concurrency() -> None:
    queue = GlobalRequestQueue(concurrency=3)
    limiter = SlidingRateLimiter(RateLimitConfig(min_delay_sec=0.0, max_delay_sec=0.0, max_per_hour=100, max_per_day=1000))
    active = 0
    peak = 0

    async def _job() -> int:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.05)
        active -= 1
        return 1

    results = await asyncio.gather(*(queue.run(_job, limiter=limiter) for _ in range(4)))
    assert sum(results) == 4
    assert peak >= 2
    assert peak <= 3


@pytest.mark.asyncio
async def test_scheduler_priority_queue_survives_unexpected_exception(tmp_path: Path) -> None:
    cfg = AppConfig(data_dir=tmp_path)
    db = Database(f"sqlite:///{cfg.db_path}", cfg.db_path)

    with db.session() as sess:
        camp = Campaign(
            name="Test",
            cpm_rate=10.0,
            min_views_for_payout=0,
            count_mode=CountMode.POSTED.value,
            start_date=datetime(2026, 12, 1, tzinfo=UTC),
            currency="USD",
        )
        sess.add(camp)
        sess.flush()
        r1 = Reel(
            shortcode="ERR001",
            url="https://www.instagram.com/reel/ERR001/",
            campaign_id=camp.id,
            submitted_at=datetime.now(UTC),
            status="queued",
            fetch_state=FetchState.QUEUED.value,
        )
        r2 = Reel(
            shortcode="OK0002",
            url="https://www.instagram.com/reel/OK0002/",
            campaign_id=camp.id,
            submitted_at=datetime.now(UTC),
            status="queued",
            fetch_state=FetchState.QUEUED.value,
        )
        sess.add_all([r1, r2])
        sess.flush()
        r1_id, r2_id = r1.id, r2.id

    class _DummyProviderMgr:
        def __init__(self) -> None:
            self.calls = 0

        def update_rate_config(self, _cfg: RateLimitConfig) -> None:
            return None

        def set_provider_order(self, _order: list[str]) -> None:
            return None

        async def fetch_with_fallback(
            self,
            url: str,
            *,
            graph_clipper_id: int | None = None,
            owner_is_graph_connected: bool = False,
        ) -> ReelFetchResult:
            self.calls += 1
            if "ERR001" in url:
                raise RuntimeError("curl: (28) Resolving timed out")
            return ReelFetchResult(
                shortcode="OK0002",
                owner_username="okclipper",
                views=5432,
                likes=120,
                comments=5,
                source_provider="session",
                confidence="scraped",
            )

    sched = TrackingScheduler(db, cfg, _DummyProviderMgr())  # type: ignore[arg-type]
    sched.enqueue_priority([r1_id, r2_id])
    assert sched._priority_task is not None
    await sched._priority_task
    assert not sched.is_running_sync

    with db.session() as sess:
        db_r1 = sess.get(Reel, r1_id)
        db_r2 = sess.get(Reel, r2_id)
        assert db_r1 is not None and db_r2 is not None
        assert db_r1.fetch_state != FetchState.FETCHING.value
        assert db_r1.last_error is not None
        assert "timed out" in db_r1.last_error
        assert db_r2.fetch_state == FetchState.DONE.value
        assert len(db_r2.snapshots) == 1
        assert db_r2.snapshots[0].views == 5432


def test_legacy_rate_defaults_upgraded_by_cleanup_migration(tmp_path: Path) -> None:
    cfg = AppConfig(data_dir=tmp_path)
    db = Database(f"sqlite:///{cfg.db_path}", cfg.db_path)

    with db.session() as sess:
        sess.add_all(
            [
                Setting(key="min_delay_sec", value=json.dumps(6.0)),
                Setting(key="max_delay_sec", value=json.dumps(18.0)),
                Setting(key="max_per_hour", value=json.dumps(40)),
                Setting(key="max_per_day", value=json.dumps(400)),
            ]
        )
        sess.flush()
        run_cleanup_migration(sess)
        assert json.loads(sess.get(Setting, "min_delay_sec").value) == 0.8  # type: ignore[union-attr]
        assert json.loads(sess.get(Setting, "max_delay_sec").value) == 2.0  # type: ignore[union-attr]
        assert json.loads(sess.get(Setting, "max_per_hour").value) == 150  # type: ignore[union-attr]
        assert json.loads(sess.get(Setting, "max_per_day").value) == 1500  # type: ignore[union-attr]


def test_parse_ig_profile_html_and_compact_counts() -> None:
    assert parse_compact_count("1,155") == 1155
    assert parse_compact_count("12.4K") == 12400
    assert parse_compact_count("1.5M") == 1500000
    assert parse_compact_count("not-a-num") is None

    sample_html = """
    <html><head>
      <meta property="og:image" content="https://cdn.example.com/pic.jpg" />
      <meta property="og:title" content="Quickest Cut (&#064;quickestcut) &#x2022; Instagram photos and videos" />
      <meta property="og:description" content="12.4K Followers, 410 Following, 85 Posts - See Instagram photos and videos from Quickest Cut (&#064;quickestcut)" />
      <meta content="12.4K Followers, 410 Following, 85 Posts - Quickest Cut (&#064;quickestcut) on Instagram: &quot;Daily viral edits &amp; clips&quot;" name="description" />
    </head></html>
    """
    prof = parse_ig_profile_html(sample_html, "@QuickestCut")
    assert isinstance(prof, ProfileFetchResult)
    assert prof.username == "quickestcut"
    assert prof.full_name == "Quickest Cut"
    # Abbreviated '12.4K' followers must NOT be parsed as a raw integer
    assert prof.followers_count is None
    assert prof.following_count == 410
    assert prof.posts_count == 85
    assert prof.biography == "Daily viral edits & clips"
    assert prof.profile_pic_url == "https://cdn.example.com/pic.jpg"


@pytest.mark.asyncio
async def test_session_http_400_unavailable_maps_to_not_found_without_degrading(tmp_path: Path) -> None:
    from cliptrack.providers.graph_provider import GraphApiProvider
    from cliptrack.providers.manager import ProviderManager
    from cliptrack.providers.manual_provider import ManualProvider
    from cliptrack.providers.session_provider import SessionProvider
    from cliptrack.providers.ytdlp_provider import YtDlpProvider
    from cliptrack.secrets_store import KEY_IG_SESSION_COOKIES, SecretsStore

    secrets = SecretsStore(service_name="ClipTrackTest_Unused")

    class _MemSecrets(SecretsStore):
        def __init__(self) -> None:
            super().__init__("mem")
            self._data: dict[str, str] = {}

        def set_secret(self, key: str, value: str) -> None:
            self._data[key] = value

        def get_secret(self, key: str) -> str | None:
            return self._data.get(key)

    mem = _MemSecrets()
    mem.set_json(KEY_IG_SESSION_COOKIES, [{"name": "sessionid", "value": "abc", "domain": ".instagram.com"}])
    sp = SessionProvider(mem, tmp_path)

    async def _fake_get(*_args: object, **_kwargs: object) -> tuple[int, str, dict[str, str], str]:
        return 400, '{"message":"Media not found or unavailable","status":"fail"}', {}, "https://www.instagram.com/"

    sp._http_get = _fake_get  # type: ignore[method-assign]
    mgr = ProviderManager(sp, YtDlpProvider(mem), GraphApiProvider(mem), ManualProvider())

    with pytest.raises(ProviderError) as exc_info:
        await mgr.fetch_with_fallback("https://www.instagram.com/reel/Dg-hBzwgSZo/")
    assert exc_info.value.code == ProviderErrorCode.NOT_FOUND
    assert mgr.health["session"].consecutive_failures == 0

    # Non-retryable PROVIDER_DOWN (e.g., yt-dlp missing view_count) also does not poison provider health
    mgr._handle_provider_error(
        "ytdlp",
        ProviderError(ProviderErrorCode.PROVIDER_DOWN, "missing play_count", provider="ytdlp", retryable=False),
    )
    assert mgr.health["ytdlp"].consecutive_failures == 0
    _ = secrets
