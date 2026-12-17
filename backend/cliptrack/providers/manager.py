"""Provider orchestrator: priority fallback order, health tracking, rate limits, and cross-checks."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from cliptrack.core.queue import (
    GlobalRequestQueue,
    HealthColor,
    ProviderHealthState,
    RateLimitConfig,
    SlidingRateLimiter,
)
from cliptrack.providers.base import (
    ProfileFetchResult,
    ProviderError,
    ProviderErrorCode,
    ReelFetchResult,
)
from cliptrack.providers.graph_provider import GraphApiProvider
from cliptrack.providers.manual_provider import ManualProvider
from cliptrack.providers.session_provider import SessionProvider
from cliptrack.providers.ytdlp_provider import YtDlpProvider

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER_ORDER = ["session", "ytdlp"]
TEST_PUBLIC_REEL_URL = "https://www.instagram.com/reel/Chunk8-jurw/"


@dataclass(slots=True)
class ProviderTestResult:
    provider: str
    ok: bool
    latency_ms: int
    error_code: str | None = None
    error_message: str | None = None
    views: int | None = None
    owner_username: str | None = None


@dataclass(slots=True)
class CrossCheckResult:
    shortcode: str
    provider_a: str
    provider_b: str
    result_a: ReelFetchResult
    result_b: ReelFetchResult
    diff_percent: float
    flagged: bool


class ProviderManager:
    """Coordinates SessionProvider, YtDlpProvider, GraphApiProvider, and ManualProvider."""

    def __init__(
        self,
        session_provider: SessionProvider,
        ytdlp_provider: YtDlpProvider,
        graph_provider: GraphApiProvider,
        manual_provider: ManualProvider,
        *,
        on_notify: Callable[[str, str], None] | None = None,
    ) -> None:
        self.session = session_provider
        self.ytdlp = ytdlp_provider
        self.graph = graph_provider
        self.manual = manual_provider
        self.on_notify = on_notify

        self.provider_order: list[str] = list(DEFAULT_PROVIDER_ORDER)
        self.rate_config = RateLimitConfig()
        # Shared scraping queue and rate limiter (Session + YtDlp share the same IG safety budget)
        self.scrape_queue = GlobalRequestQueue()
        self.scrape_limiter = SlidingRateLimiter(self.rate_config)
        self.graph_limiter = SlidingRateLimiter(
            RateLimitConfig(min_delay_sec=0.5, max_delay_sec=1.5, max_per_hour=180, max_per_day=3000)
        )

        self.health: dict[str, ProviderHealthState] = {
            "session": ProviderHealthState(name="session"),
            "ytdlp": ProviderHealthState(name="ytdlp"),
            "graph": ProviderHealthState(name="graph"),
        }

    def update_rate_config(self, config: RateLimitConfig) -> None:
        self.rate_config = config
        self.scrape_limiter.update_config(config)

    def set_provider_order(self, order: list[str]) -> None:
        valid = [p for p in order if p in ("session", "ytdlp", "graph")]
        if valid:
            self.provider_order = valid

    def health_snapshot(self) -> dict[str, dict[str, str | int | bool | None]]:
        now = datetime.now(UTC)
        hour_reqs, day_reqs = self.scrape_limiter.counts(now)
        result: dict[str, dict[str, str | int | bool | None]] = {}
        for name, state in self.health.items():
            color = state.color(now)
            result[name] = {
                "name": name,
                "color": color.value,
                "consecutive_failures": state.consecutive_failures,
                "degraded_until": state.degraded_until.isoformat() if state.degraded_until else None,
                "throttled_until": state.throttled_until.isoformat() if state.throttled_until else None,
                "session_dead": state.session_dead,
                "last_error": state.last_error,
                "last_success_at": state.last_success_at.isoformat() if state.last_success_at else None,
                "hour_requests": hour_reqs if name in ("session", "ytdlp") else 0,
                "day_requests": day_reqs if name in ("session", "ytdlp") else 0,
            }
        return result

    def _handle_provider_error(self, provider_name: str, exc: ProviderError) -> None:
        state = self.health[provider_name]
        now = datetime.now(UTC)
        is_auth_block = exc.code in (
            ProviderErrorCode.AUTH_FAILED,
            ProviderErrorCode.CHECKPOINT_REQUIRED,
        )
        is_rate_limit = exc.code == ProviderErrorCode.RATE_LIMITED

        # Do not penalize provider health for reel-specific 404/private or non-retryable missing-field responses
        if exc.code in (ProviderErrorCode.NOT_FOUND, ProviderErrorCode.PRIVATE_ACCOUNT):
            return
        if exc.code == ProviderErrorCode.PROVIDER_DOWN and not exc.retryable:
            return

        if provider_name in ("session", "ytdlp") and (is_auth_block or is_rate_limit):
            if provider_name == "session" and is_auth_block:
                self.session.mark_session_expired(exc.message)
            self.scrape_limiter.pause_for(self.rate_config.pause_on_block_minutes, now)
            if self.on_notify is not None:
                title = "Instagram Session Paused" if is_auth_block else "Instagram Rate Limited"
                msg = (
                    f"{provider_name} triggered {exc.code.value}. Tracking paused for "
                    f"{self.rate_config.pause_on_block_minutes}m — please re-login with your burner account."
                )
                self.on_notify(title, msg)

        state.record_failure(
            exc.message,
            is_auth_or_checkpoint=is_auth_block,
            is_rate_limited=is_rate_limit,
            degrade_after=self.rate_config.degrade_after_failures,
            degrade_hours=self.rate_config.degrade_hours,
            pause_minutes=self.rate_config.pause_on_block_minutes,
            now=now,
        )

    async def _invoke_provider(
        self,
        provider_name: str,
        shortcode_or_url: str,
        *,
        graph_clipper_id: int | None = None,
        respect_rate_limit: bool = True,
    ) -> ReelFetchResult:
        async def _call() -> ReelFetchResult:
            if provider_name == "graph":
                if graph_clipper_id is None:
                    raise ProviderError(
                        ProviderErrorCode.AUTH_FAILED,
                        "Clipper is not connected via Instagram Graph API.",
                        provider="graph",
                        retryable=False,
                    )
                return await self.graph.fetch_reel_for_clipper(shortcode_or_url, graph_clipper_id)
            if provider_name == "session":
                return await self.session.fetch_reel(shortcode_or_url)
            if provider_name == "ytdlp":
                return await self.ytdlp.fetch_reel(shortcode_or_url)
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                f"Unknown provider {provider_name!r}",
                provider=provider_name,
                retryable=False,
            )

        if provider_name == "graph":
            limiter = self.graph_limiter if respect_rate_limit else None
            if limiter is not None:
                delay = limiter.next_available_delay(jitter=False)
                if delay > 0:
                    import asyncio
                    await asyncio.sleep(delay)
                limiter.record_request()
            return await _call()

        limiter = self.scrape_limiter if respect_rate_limit else None
        return await self.scrape_queue.run(_call, limiter=limiter, max_attempts=1)

    async def fetch_with_fallback(
        self,
        shortcode_or_url: str,
        *,
        graph_clipper_id: int | None = None,
        owner_is_graph_connected: bool = False,
    ) -> ReelFetchResult:
        """Try eligible providers in priority order, skipping RED/degraded providers."""
        now = datetime.now(UTC)
        order: list[str] = []
        if owner_is_graph_connected and graph_clipper_id is not None:
            order.append("graph")
        for p in self.provider_order:
            if p not in order and (p != "graph" or (owner_is_graph_connected and graph_clipper_id is not None)):
                order.append(p)

        errors: list[ProviderError] = []
        for pname in order:
            state = self.health[pname]
            color = state.color(now)
            if color == HealthColor.RED or state.is_degraded(now):
                logger.info("Skipping %s (color=%s, degraded=%s)", pname, color.value, state.is_degraded(now))
                continue
            if pname in ("session", "ytdlp") and self.scrape_limiter.is_paused(now):
                errors.append(
                    ProviderError(
                        ProviderErrorCode.RATE_LIMITED,
                        "Scraping paused due to recent 429/checkpoint cooldown.",
                        provider=pname,
                    )
                )
                continue

            try:
                res = await self._invoke_provider(
                    pname,
                    shortcode_or_url,
                    graph_clipper_id=graph_clipper_id,
                    respect_rate_limit=True,
                )
                state.record_success(now)
                return res
            except ProviderError as exc:
                errors.append(exc)
                self._handle_provider_error(pname, exc)
                # If reel itself is deleted or private, stop immediately rather than burning other providers
                if exc.code in (ProviderErrorCode.NOT_FOUND, ProviderErrorCode.PRIVATE_ACCOUNT):
                    raise exc

        if errors:
            summary = "; ".join(f"{e.provider or '?'}: {e.code.value} ({e.message})" for e in errors)
            raise ProviderError(
                errors[-1].code,
                summary,
                provider=",".join(e.provider for e in errors if e.provider),
            )

        raise ProviderError(
            ProviderErrorCode.PROVIDER_DOWN,
            "All automated providers are currently disabled, degraded, or red.",
            provider="none",
        )

    async def test_provider(
        self,
        provider_name: str,
        test_url: str = TEST_PUBLIC_REEL_URL,
        *,
        graph_clipper_id: int | None = None,
    ) -> ProviderTestResult:
        """Execute a single unthrottled diagnostic fetch for the Settings 'Provider test' button."""
        t0 = time.perf_counter()
        try:
            res = await self._invoke_provider(
                provider_name,
                test_url,
                graph_clipper_id=graph_clipper_id,
                respect_rate_limit=False,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            self.health[provider_name].record_success()
            return ProviderTestResult(
                provider=provider_name,
                ok=True,
                latency_ms=ms,
                views=res.views,
                owner_username=res.owner_username,
            )
        except ProviderError as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            if provider_name == "session" and exc.code in (
                ProviderErrorCode.AUTH_FAILED,
                ProviderErrorCode.CHECKPOINT_REQUIRED,
            ):
                self.session.mark_session_expired(exc.message)
            return ProviderTestResult(
                provider=provider_name,
                ok=False,
                latency_ms=ms,
                error_code=exc.code.value,
                error_message=exc.message,
            )
        except Exception as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            return ProviderTestResult(
                provider=provider_name,
                ok=False,
                latency_ms=ms,
                error_code=ProviderErrorCode.PROVIDER_DOWN.value,
                error_message=str(exc),
            )

    async def cross_check(
        self,
        shortcode_or_url: str,
        provider_a: str,
        provider_b: str,
        *,
        graph_clipper_id: int | None = None,
    ) -> CrossCheckResult:
        """Fetch one reel from two providers and flag divergence > 5%."""
        res_a = await self._invoke_provider(
            provider_a, shortcode_or_url, graph_clipper_id=graph_clipper_id, respect_rate_limit=False
        )
        res_b = await self._invoke_provider(
            provider_b, shortcode_or_url, graph_clipper_id=graph_clipper_id, respect_rate_limit=False
        )
        denom = max(res_a.views, res_b.views, 1)
        diff_pct = abs(res_a.views - res_b.views) / denom * 100.0
        return CrossCheckResult(
            shortcode=res_a.shortcode,
            provider_a=provider_a,
            provider_b=provider_b,
            result_a=res_a,
            result_b=res_b,
            diff_percent=round(diff_pct, 2),
            flagged=diff_pct > 5.0,
        )

    async def fetch_profile(
        self,
        username: str,
        *,
        owner_id: str | None = None,
        graph_clipper_id: int | None = None,
        owner_is_graph_connected: bool = False,
    ) -> ProfileFetchResult:
        """Fetch profile metadata for a clipper handle (Graph if connected, else Session HTTP)."""
        if owner_is_graph_connected and graph_clipper_id is not None:
            try:
                res = await self.graph.fetch_profile_for_clipper(graph_clipper_id)
                self.health["graph"].record_success()
                return res
            except ProviderError as exc:
                logger.info("Graph profile fallback to public fetch for %s: %s", username, exc.message)

        return await self.scrape_queue.run(
            lambda: self.session.fetch_profile(username, owner_id=owner_id),
            limiter=self.scrape_limiter,
            max_attempts=1,
        )
