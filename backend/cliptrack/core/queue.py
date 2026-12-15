"""Rate limiter, provider health state machine, priority queue, and cycle time estimator."""

from __future__ import annotations

import asyncio
import random
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TypeVar

T = TypeVar("T")


class HealthColor(StrEnum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


@dataclass(slots=True)
class RateLimitConfig:
    """Configurable safety caps for scraping providers."""

    min_delay_sec: float = 0.8
    max_delay_sec: float = 2.0
    max_per_hour: int = 150
    max_per_day: int = 1500
    pause_on_block_minutes: int = 60
    degrade_after_failures: int = 3
    degrade_hours: int = 2


class SlidingRateLimiter:
    """Per-provider sliding window rate limiter with random jitter and pause support."""

    def __init__(self, config: RateLimitConfig | None = None) -> None:
        self.config = config or RateLimitConfig()
        self._timestamps: deque[datetime] = deque()
        self._last_request_at: datetime | None = None
        self._paused_until: datetime | None = None

    def update_config(self, config: RateLimitConfig) -> None:
        self.config = config

    def pause_for(self, minutes: int, now: datetime | None = None) -> datetime:
        ref = now or datetime.now(UTC)
        self._paused_until = ref + timedelta(minutes=minutes)
        return self._paused_until

    def clear_pause(self) -> None:
        self._paused_until = None

    def is_paused(self, now: datetime | None = None) -> bool:
        ref = now or datetime.now(UTC)
        return self._paused_until is not None and ref < self._paused_until

    @property
    def paused_until(self) -> datetime | None:
        return self._paused_until

    def _prune(self, now: datetime) -> None:
        day_cutoff = now - timedelta(hours=24)
        while self._timestamps and self._timestamps[0] < day_cutoff:
            self._timestamps.popleft()

    def counts(self, now: datetime | None = None) -> tuple[int, int]:
        """Return (requests_in_last_hour, requests_in_last_24h)."""
        ref = now or datetime.now(UTC)
        self._prune(ref)
        hour_cutoff = ref - timedelta(hours=1)
        hour_count = sum(1 for ts in self._timestamps if ts >= hour_cutoff)
        return hour_count, len(self._timestamps)

    def next_available_delay(self, now: datetime | None = None, *, jitter: bool = True) -> float:
        """Compute seconds to wait before the next request is permitted."""
        ref = now or datetime.now(UTC)
        self._prune(ref)

        wait_sec = 0.0
        if self._paused_until is not None and ref < self._paused_until:
            wait_sec = max(wait_sec, (self._paused_until - ref).total_seconds())

        hour_cutoff = ref - timedelta(hours=1)
        hour_stamps = [ts for ts in self._timestamps if ts >= hour_cutoff]
        if len(hour_stamps) >= self.config.max_per_hour:
            oldest_hour = hour_stamps[0]
            wait_sec = max(wait_sec, (oldest_hour + timedelta(hours=1) - ref).total_seconds())

        if len(self._timestamps) >= self.config.max_per_day:
            oldest_day = self._timestamps[0]
            wait_sec = max(wait_sec, (oldest_day + timedelta(hours=24) - ref).total_seconds())

        if self._last_request_at is not None:
            gap = (
                random.uniform(self.config.min_delay_sec, self.config.max_delay_sec)
                if jitter
                else (self.config.min_delay_sec + self.config.max_delay_sec) / 2.0
            )
            elapsed = (ref - self._last_request_at).total_seconds()
            if elapsed < gap:
                wait_sec = max(wait_sec, gap - elapsed)

        return max(0.0, wait_sec)

    def record_request(self, now: datetime | None = None) -> None:
        ref = now or datetime.now(UTC)
        self._prune(ref)
        self._timestamps.append(ref)
        self._last_request_at = ref


@dataclass(slots=True)
class ProviderHealthState:
    """Tracks consecutive failures, degraded window, and traffic-light health."""

    name: str
    consecutive_failures: int = 0
    degraded_until: datetime | None = None
    session_dead: bool = False
    throttled_until: datetime | None = None
    last_error: str | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None

    def is_degraded(self, now: datetime | None = None) -> bool:
        ref = now or datetime.now(UTC)
        return self.degraded_until is not None and ref < self.degraded_until

    def color(self, now: datetime | None = None) -> HealthColor:
        ref = now or datetime.now(UTC)
        if self.session_dead:
            return HealthColor.RED
        if (self.throttled_until and ref < self.throttled_until) or self.is_degraded(ref):
            return HealthColor.YELLOW
        return HealthColor.GREEN

    def record_success(self, now: datetime | None = None) -> None:
        ref = now or datetime.now(UTC)
        self.consecutive_failures = 0
        self.degraded_until = None
        self.session_dead = False
        self.throttled_until = None
        self.last_error = None
        self.last_success_at = ref

    def record_failure(
        self,
        error_msg: str,
        *,
        is_auth_or_checkpoint: bool = False,
        is_rate_limited: bool = False,
        degrade_after: int = 3,
        degrade_hours: int = 2,
        pause_minutes: int = 60,
        now: datetime | None = None,
    ) -> bool:
        """Record failure. Returns True if provider just entered degraded/dead state."""
        ref = now or datetime.now(UTC)
        self.consecutive_failures += 1
        self.last_error = error_msg
        self.last_failure_at = ref

        if is_auth_or_checkpoint:
            self.session_dead = True
            self.throttled_until = ref + timedelta(minutes=pause_minutes)
            return True

        if is_rate_limited:
            self.throttled_until = ref + timedelta(minutes=pause_minutes)

        if self.consecutive_failures >= degrade_after:
            self.degraded_until = ref + timedelta(hours=degrade_hours)
            return True

        return False


@dataclass(frozen=True, slots=True)
class QueuedReelCandidate:
    """Priority-queue candidate for scheduling the next refresh."""

    reel_id: int
    shortcode: str
    posted_or_submitted_at: datetime
    recent_growth: int
    overdue_seconds: float


def sort_priority_candidates(candidates: list[QueuedReelCandidate], *, now: datetime | None = None) -> list[QueuedReelCandidate]:
    """Order reels by: 1) newest reels (<48h or newest posted), 2) highest recent growth, 3) overdue."""
    ref = now or datetime.now(UTC)
    recent_cutoff = ref - timedelta(hours=48)

    def sort_key(item: QueuedReelCandidate) -> tuple[int, float, int, float]:
        posted = item.posted_or_submitted_at
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=UTC)
        is_new = 1 if posted >= recent_cutoff else 0
        return (
            -is_new,
            -posted.timestamp() if is_new else 0.0,
            -item.recent_growth,
            -item.overdue_seconds,
        )

    return sorted(candidates, key=sort_key)


def estimate_full_cycle_minutes(
    active_reel_count: int,
    config: RateLimitConfig,
) -> dict[str, float | bool | str]:
    """Estimate how long one full refresh pass over active_reel_count reels takes."""
    if active_reel_count <= 0:
        return {
            "active_reels": 0,
            "estimated_minutes": 0.0,
            "exceeds_hourly_cap": False,
            "exceeds_daily_cap": False,
            "summary": "No active reels queued.",
        }

    avg_delay = (config.min_delay_sec + config.max_delay_sec) / 2.0
    # Average ~1.5s network latency per request + jitter delay
    base_minutes = (active_reel_count * (avg_delay + 1.5)) / 60.0
    # If exceeding hourly cap, include wait windows
    if active_reel_count > config.max_per_hour and config.max_per_hour > 0:
        hours_needed = active_reel_count / config.max_per_hour
        estimated_minutes = max(base_minutes, hours_needed * 60.0)
    else:
        estimated_minutes = base_minutes

    exceeds_hourly = active_reel_count > config.max_per_hour
    exceeds_daily = active_reel_count > config.max_per_day
    summary = f"~{estimated_minutes:.1f} min for {active_reel_count} active reels"
    if exceeds_daily:
        summary += " (exceeds daily cap — increase cap or reduce active reels)"
    elif exceeds_hourly:
        summary += " (spans multiple hourly rate-limit windows)"

    return {
        "active_reels": float(active_reel_count),
        "estimated_minutes": round(estimated_minutes, 1),
        "exceeds_hourly_cap": exceeds_hourly,
        "exceeds_daily_cap": exceeds_daily,
        "summary": summary,
    }


class GlobalRequestQueue:
    """Bounded-concurrency async queue with rate-limit staggering and exponential backoff."""

    def __init__(self, concurrency: int = 3) -> None:
        self._sem = asyncio.Semaphore(max(1, concurrency))
        self._rate_lock = asyncio.Lock()
        self._in_flight: int = 0

    @property
    def is_busy(self) -> bool:
        return self._in_flight > 0

    async def run(
        self,
        fn: Callable[[], Awaitable[T]],
        *,
        limiter: SlidingRateLimiter | None = None,
        max_attempts: int = 1,
        base_backoff_sec: float = 2.0,
    ) -> T:
        async with self._sem:
            self._in_flight += 1
            try:
                attempt = 0
                while True:
                    attempt += 1
                    if limiter is not None:
                        async with self._rate_lock:
                            delay = limiter.next_available_delay()
                            if delay > 0:
                                await asyncio.sleep(delay)
                            limiter.record_request()
                    try:
                        return await fn()
                    except Exception:
                        if attempt >= max_attempts:
                            raise
                        backoff = base_backoff_sec * (2 ** (attempt - 1)) + random.uniform(0.2, 1.0)
                        await asyncio.sleep(backoff)
            finally:
                self._in_flight -= 1
