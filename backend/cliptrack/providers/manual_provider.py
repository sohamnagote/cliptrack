"""Manual data provider for single-reel view entry and bulk CSV/text paste."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime

from cliptrack.core.urls import normalize_instagram_url
from cliptrack.models import ConfidenceLevel
from cliptrack.providers.base import ProviderError, ProviderErrorCode, ReelFetchResult


@dataclass(frozen=True, slots=True)
class BulkManualRow:
    """Parsed manual import row."""

    shortcode: str
    canonical_url: str
    views: int
    likes: int | None
    comments: int | None
    captured_at: datetime


class ManualProvider:
    """Always-available manual snapshot builder and bulk CSV/line parser."""

    name = "manual"
    confidence = ConfidenceLevel.MANUAL.value

    async def fetch_reel(self, shortcode_or_url: str) -> ReelFetchResult:
        raise ProviderError(
            ProviderErrorCode.PROVIDER_DOWN,
            "Manual provider requires explicit user input rather than automated fetching.",
            provider=self.name,
            retryable=False,
        )

    @staticmethod
    def build_snapshot_result(
        shortcode_or_url: str,
        views: int,
        *,
        likes: int | None = None,
        comments: int | None = None,
        captured_at: datetime | None = None,
    ) -> ReelFetchResult:
        link = normalize_instagram_url(shortcode_or_url)
        ts = captured_at or datetime.now(UTC)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return ReelFetchResult(
            shortcode=link.shortcode,
            views=max(0, views),
            likes=likes,
            comments=comments,
            is_available=True,
            fetched_at=ts.astimezone(UTC),
            source_provider="manual",
            confidence=ConfidenceLevel.MANUAL.value,
        )

    @staticmethod
    def parse_bulk_input(raw_text: str, *, default_captured_at: datetime | None = None) -> tuple[list[BulkManualRow], list[str]]:
        """Parse 'link, views[, likes, comments, iso_timestamp]' lines or CSV."""
        rows: list[BulkManualRow] = []
        errors: list[str] = []
        ts_default = default_captured_at or datetime.now(UTC)
        if ts_default.tzinfo is None:
            ts_default = ts_default.replace(tzinfo=UTC)

        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        if not lines:
            return rows, errors

        reader = csv.reader(io.StringIO("\n".join(lines)))
        for idx, parts in enumerate(reader, start=1):
            if not parts:
                continue
            # Skip CSV header row if present
            if idx == 1 and parts[0].strip().lower() in ("url", "link", "shortcode", "reel"):
                continue
            if len(parts) < 2:
                errors.append(f"Line {idx}: expected 'link, views', got {parts!r}")
                continue
            raw_link = parts[0].strip()
            raw_views = parts[1].strip().replace(",", "")
            try:
                normalized = normalize_instagram_url(raw_link)
            except ValueError as exc:
                errors.append(f"Line {idx}: {exc}")
                continue
            try:
                views = int(raw_views)
                if views < 0:
                    raise ValueError("Views must be >= 0")
            except ValueError:
                errors.append(f"Line {idx}: invalid view count {parts[1]!r}")
                continue

            likes: int | None = None
            comments: int | None = None
            captured_at = ts_default

            if len(parts) >= 3 and parts[2].strip():
                try:
                    likes = max(0, int(parts[2].strip().replace(",", "")))
                except ValueError:
                    errors.append(f"Line {idx}: invalid likes value {parts[2]!r}")
                    continue
            if len(parts) >= 4 and parts[3].strip():
                try:
                    comments = max(0, int(parts[3].strip().replace(",", "")))
                except ValueError:
                    errors.append(f"Line {idx}: invalid comments value {parts[3]!r}")
                    continue
            if len(parts) >= 5 and parts[4].strip():
                try:
                    parsed_dt = datetime.fromisoformat(parts[4].strip().replace("Z", "+00:00"))
                    captured_at = (
                        parsed_dt.replace(tzinfo=UTC)
                        if parsed_dt.tzinfo is None
                        else parsed_dt.astimezone(UTC)
                    )
                except ValueError:
                    errors.append(f"Line {idx}: invalid ISO timestamp {parts[4]!r}")
                    continue

            rows.append(
                BulkManualRow(
                    shortcode=normalized.shortcode,
                    canonical_url=normalized.canonical_url,
                    views=views,
                    likes=likes,
                    comments=comments,
                    captured_at=captured_at,
                )
            )
        return rows, errors
