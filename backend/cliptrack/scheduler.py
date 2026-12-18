"""Background APScheduler service for automated refreshes, priority paste queue, catch-up, and daily backups."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from cliptrack.config import AppConfig
from cliptrack.db import Database
from cliptrack.models import Clipper, ClipperAccount, FetchState, Reel, ReelStatus
from cliptrack.providers.base import ProviderError
from cliptrack.providers.manager import ProviderManager
from cliptrack.services.backup import create_sqlite_backup
from cliptrack.services.migration_cleanup import run_cleanup_migration
from cliptrack.services.tracking import (
    apply_profile_to_account,
    compute_due_reels,
    ingest_fetch_result,
    load_settings,
    rate_config_from_settings,
    record_fetch_failure,
    record_profile_failure,
)

logger = logging.getLogger(__name__)


class TrackingScheduler:
    """Manages periodic tracking ticks, priority paste queue, catch-up, and daily backups."""

    def __init__(
        self,
        db: Database,
        config: AppConfig,
        providers: ProviderManager,
        *,
        on_notify: Callable[[str, str], None] | None = None,
        on_event: Callable[[str, dict[str, object]], None] | None = None,
    ) -> None:
        self.db = db
        self.config = config
        self.providers = providers
        self.on_notify = on_notify
        self.on_event = on_event
        self.scheduler = AsyncIOScheduler(timezone=UTC)
        self._tick_lock = asyncio.Lock()
        self._priority_queue: deque[int] = deque()
        self._in_flight_ids: set[int] = set()
        self._priority_task: asyncio.Task[None] | None = None

        self.is_running_sync: bool = False
        self.paused: bool = False
        self.last_run_at: datetime | None = None
        self.last_error: str | None = None
        self._last_heartbeat: datetime = datetime.now(UTC)

    def next_run_at(self) -> datetime | None:
        job = self.scheduler.get_job("tracking_tick")
        return job.next_run_time if job else None

    def start(self) -> None:
        startup_queued_ids: list[int] = []
        with self.db.session() as sess:
            run_cleanup_migration(sess)
            settings = load_settings(sess)
            self.paused = bool(settings.get("tracking_paused", False))
            self.providers.update_rate_config(rate_config_from_settings(settings))
            order = settings.get("provider_order")
            if isinstance(order, list):
                self.providers.set_provider_order([str(x) for x in order])

            # Recover any reels left in FETCHING from an unclean shutdown and resume queued items
            stale_fetching = sess.scalars(
                select(Reel).where(
                    Reel.deleted_at.is_(None),
                    Reel.fetch_state == FetchState.FETCHING.value,
                )
            ).all()
            for r in stale_fetching:
                r.fetch_state = FetchState.QUEUED.value
            stale_timeout_failed = sess.scalars(
                select(Reel)
                .options(joinedload(Reel.snapshots))
                .where(
                    Reel.deleted_at.is_(None),
                    Reel.fetch_state == FetchState.FAILED.value,
                    Reel.last_error_code.in_(["PROVIDER_DOWN", "RATE_LIMITED"]),
                )
            ).unique().all()
            for r in stale_timeout_failed:
                if r.snapshots:
                    r.fetch_state = FetchState.DONE.value
                    r.needs_manual_check = False
            sess.flush()

            queued_reels = sess.scalars(
                select(Reel).where(
                    Reel.deleted_at.is_(None),
                    (Reel.fetch_state == FetchState.QUEUED.value) | (Reel.status == ReelStatus.QUEUED.value),
                )
            ).all()
            startup_queued_ids = [r.id for r in queued_reels]

        self.scheduler.add_job(
            self._periodic_tick,
            "interval",
            minutes=5,
            id="tracking_tick",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.add_job(
            self._wake_detector,
            "interval",
            seconds=30,
            id="wake_detector",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.add_job(
            self._run_daily_backup,
            "interval",
            hours=24,
            id="daily_backup",
            replace_existing=True,
            next_run_time=datetime.now(UTC) + timedelta(seconds=15),
        )
        self.scheduler.start()

        asyncio.create_task(self.providers.ytdlp.check_and_auto_update())
        if startup_queued_ids:
            self.enqueue_priority(startup_queued_ids)
        asyncio.create_task(self.run_due_refresh(reason="startup_catchup"))

    def shutdown(self) -> None:
        if self._priority_task and not self._priority_task.done():
            self._priority_task.cancel()
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def enqueue_priority(self, reel_ids: list[int]) -> None:
        """Push newly pasted/retried reels to the front of the priority queue."""
        for rid in reversed(reel_ids):
            if rid not in self._priority_queue and rid not in self._in_flight_ids:
                self._priority_queue.appendleft(rid)
        if self._priority_task is None or self._priority_task.done():
            self._priority_task = asyncio.create_task(self._drain_priority_queue())

    async def _drain_priority_queue(self) -> None:
        self.is_running_sync = True
        try:
            async def _worker() -> None:
                while self._priority_queue:
                    rid = self._priority_queue.popleft()
                    if rid in self._in_flight_ids:
                        continue
                    self._in_flight_ids.add(rid)
                    try:
                        await self.refresh_single_reel(rid)
                    finally:
                        self._in_flight_ids.discard(rid)

            while self._priority_queue:
                worker_count = min(5, max(1, len(self._priority_queue)))
                await asyncio.gather(*(_worker() for _ in range(worker_count)))
        finally:
            self.is_running_sync = False

    async def _wake_detector(self) -> None:
        now = datetime.now(UTC)
        gap = (now - self._last_heartbeat).total_seconds()
        self._last_heartbeat = now
        if gap > 180:
            logger.info("System resume detected (clock jump %.0fs); triggering catch-up refresh.", gap)
            await self.run_due_refresh(reason="resume_catchup")

    async def _periodic_tick(self) -> None:
        self._last_heartbeat = datetime.now(UTC)
        if not self.paused:
            await self.run_due_refresh(reason="scheduled")

    def _run_daily_backup(self) -> None:
        if self.config.db_path.exists():
            try:
                path = create_sqlite_backup(self.config.db_path, self.config.backups_dir, keep_last=7, daily_slot=True)
                logger.info("Daily DB backup completed: %s", path)
            except Exception as exc:
                logger.warning("Daily DB backup failed: %s", exc)

    async def refresh_single_reel(self, reel_id: int) -> dict[str, str | int | bool | None]:
        """Refresh one reel immediately through ProviderManager fallback chain."""
        with self.db.session() as sess:
            settings = load_settings(sess)
            reel = sess.scalar(
                select(Reel)
                .options(joinedload(Reel.clipper).joinedload(Clipper.accounts))
                .where(Reel.id == reel_id, Reel.deleted_at.is_(None))
            )
            if reel is None:
                return {"ok": False, "error": "Reel not found"}
            reel.fetch_state = FetchState.FETCHING.value
            url = reel.url
            clipper_id = reel.clipper_id
            graph_connected = (
                any(acc.graph_connected for acc in reel.clipper.accounts)
                if reel.clipper is not None
                else False
            )
            tracking_days = int(settings.get("tracking_days", 30))
            unavailable_days = int(settings.get("unavailable_days", 3))
            auto_create_clippers = bool(settings.get("auto_create_clippers", True))

        try:
            res = await asyncio.wait_for(
                self.providers.fetch_with_fallback(
                    url,
                    graph_clipper_id=clipper_id,
                    owner_is_graph_connected=graph_connected,
                ),
                timeout=35.0,
            )
            with self.db.session() as sess:
                snap = ingest_fetch_result(
                    sess,
                    reel_id,
                    res,
                    tracking_days=tracking_days,
                    auto_create_clippers=auto_create_clippers,
                    on_notify=self.on_notify,
                )
            self.last_run_at = datetime.now(UTC)
            self.last_error = None
            if self.on_event is not None:
                self.on_event(
                    "reel_updated",
                    {
                        "reel_id": reel_id,
                        "ok": True,
                        "views": snap.views,
                        "provider": snap.source_provider,
                    },
                )
            return {
                "ok": True,
                "reel_id": reel_id,
                "views": snap.views,
                "provider": snap.source_provider,
                "confidence": snap.confidence,
            }
        except ProviderError as exc:
            with self.db.session() as sess:
                record_fetch_failure(
                    sess,
                    reel_id,
                    error_code=exc.code.value,
                    error_message=exc.message,
                    unavailable_days=unavailable_days,
                    on_notify=self.on_notify,
                )
            self.last_run_at = datetime.now(UTC)
            self.last_error = f"{exc.code.value}: {exc.message}"
            if self.on_event is not None:
                self.on_event(
                    "reel_updated",
                    {
                        "reel_id": reel_id,
                        "ok": False,
                        "error_code": exc.code.value,
                        "error": exc.message,
                    },
                )
            return {
                "ok": False,
                "reel_id": reel_id,
                "error_code": exc.code.value,
                "error": exc.message,
            }
        except TimeoutError:
            msg = "Fetch timed out after 35s."
            logger.warning("Timeout refreshing reel %s", reel_id)
            with self.db.session() as sess:
                record_fetch_failure(
                    sess,
                    reel_id,
                    error_code="PROVIDER_DOWN",
                    error_message=msg,
                    unavailable_days=unavailable_days,
                    on_notify=self.on_notify,
                )
            self.last_run_at = datetime.now(UTC)
            self.last_error = f"PROVIDER_DOWN: {msg}"
            return {
                "ok": False,
                "reel_id": reel_id,
                "error_code": "PROVIDER_DOWN",
                "error": msg,
            }
        except Exception as exc:
            msg = f"Unexpected fetch error: {exc}"
            logger.exception("Unexpected error refreshing reel %s", reel_id)
            with self.db.session() as sess:
                record_fetch_failure(
                    sess,
                    reel_id,
                    error_code="PROVIDER_DOWN",
                    error_message=msg,
                    unavailable_days=unavailable_days,
                    on_notify=self.on_notify,
                )
            self.last_run_at = datetime.now(UTC)
            self.last_error = f"PROVIDER_DOWN: {msg}"
            return {
                "ok": False,
                "reel_id": reel_id,
                "error_code": "PROVIDER_DOWN",
                "error": msg,
            }

    async def run_due_refresh(self, *, reason: str = "manual", force_all: bool = False) -> dict[str, int]:
        """Refresh all due reels (or all active reels when force_all=True)."""
        if self._tick_lock.locked():
            if force_all:
                with self.db.session() as sess:
                    reels = sess.scalars(
                        select(Reel).where(
                            Reel.deleted_at.is_(None),
                            Reel.status.in_(["queued", "active", "flagged", "needs_owner"]),
                        )
                    ).all()
                    self.enqueue_priority([r.id for r in reels])
            return {"refreshed": 0, "failed": 0, "skipped": 1}

        async with self._tick_lock:
            self.is_running_sync = True
            refreshed = 0
            failed = 0
            try:
                with self.db.session() as sess:
                    settings = load_settings(sess)
                    if self.paused and not force_all:
                        return {"refreshed": 0, "failed": 0, "skipped": 1}
                    if force_all:
                        reels = sess.scalars(
                            select(Reel).where(
                                Reel.deleted_at.is_(None),
                                Reel.status.in_(["queued", "active", "flagged", "needs_owner"]),
                            )
                        ).all()
                        reel_ids = [r.id for r in reels]
                    else:
                        due = compute_due_reels(sess, settings)
                        reel_ids = [c.reel_id for c in due]

                pending = deque(rid for rid in reel_ids if rid not in self._in_flight_ids)

                async def _due_worker() -> None:
                    nonlocal refreshed, failed
                    while True:
                        if self.paused and not force_all:
                            return
                        if self._priority_queue:
                            rid = self._priority_queue.popleft()
                            is_priority = True
                        elif pending:
                            rid = pending.popleft()
                            is_priority = False
                        else:
                            return
                        if rid in self._in_flight_ids:
                            continue
                        self._in_flight_ids.add(rid)
                        try:
                            outcome = await self.refresh_single_reel(rid)
                        finally:
                            self._in_flight_ids.discard(rid)
                        if not is_priority:
                            if outcome.get("ok"):
                                refreshed += 1
                            else:
                                failed += 1

                if pending or self._priority_queue:
                    await asyncio.gather(*[_due_worker() for _ in range(5)])
                await self.refresh_due_profiles(force_all=force_all)
                self.last_run_at = datetime.now(UTC)
                return {"refreshed": refreshed, "failed": failed, "skipped": 0}
            finally:
                self.is_running_sync = False

    async def refresh_due_profiles(self, *, force_all: bool = False) -> int:
        """Automatically refresh Instagram followers/posts for clipper accounts at most once per 24h (deduped by owner_id)."""
        with self.db.session() as sess:
            settings = load_settings(sess)
            interval_h = float(settings.get("refresh_followers_hours", 24.0))
            cutoff = datetime.now(UTC) - timedelta(hours=max(1.0, interval_h))
            accs = sess.scalars(
                select(ClipperAccount).where(ClipperAccount.instagram_username != "")
            ).all()
            targets: list[tuple[int, int, str, str | None, bool]] = []
            seen_keys: set[str] = set()
            for acc in accs:
                dedupe_key = f"id:{acc.owner_id}" if acc.owner_id else f"h:{acc.instagram_username.lower()}"
                if dedupe_key in seen_keys:
                    continue
                fetched_at = acc.profile_fetched_at
                if fetched_at is not None and fetched_at.tzinfo is None:
                    fetched_at = fetched_at.replace(tzinfo=UTC)
                if force_all or fetched_at is None or fetched_at <= cutoff:
                    seen_keys.add(dedupe_key)
                    targets.append(
                        (acc.id, acc.clipper_id, acc.instagram_username, acc.owner_id, bool(acc.graph_connected))
                    )

        updated = 0
        for acc_id, clipper_id, uname, owner_id, is_graph in targets:
            if self.paused and not force_all:
                break
            try:
                prof = await asyncio.wait_for(
                    self.providers.fetch_profile(
                        uname,
                        owner_id=owner_id,
                        graph_clipper_id=clipper_id,
                        owner_is_graph_connected=is_graph,
                    ),
                    timeout=45.0,
                )
                with self.db.session() as sess:
                    acc_obj = sess.get(ClipperAccount, acc_id)
                    if acc_obj is not None:
                        apply_profile_to_account(acc_obj, prof, session=sess)
                        updated += 1
                if self.on_event is not None:
                    self.on_event("profile_updated", {"clipper_id": clipper_id, "username": uname})
            except ProviderError as exc:
                with self.db.session() as sess:
                    acc_obj = sess.get(ClipperAccount, acc_id)
                    if acc_obj is not None:
                        record_profile_failure(
                            sess,
                            acc_obj,
                            error_code=exc.code.value,
                            error_message=exc.message,
                        )
            except Exception as exc:
                logger.debug("Background profile refresh skipped for @%s: %s", uname, exc)
        return updated
