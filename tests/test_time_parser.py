"""Tests for rule-based time range parser and DST-aware bucket boundaries."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from cliptrack.core.time_parser import build_daily_buckets, parse_time_range


def test_presets_in_asia_calcutta() -> None:
    # 2026-12-15 10:00 UTC = 2026-12-15 15:30 IST (+05:30)
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

    w_today = parse_time_range("Today", tz_name="Asia/Calcutta", now=now)
    assert w_today.start_local.hour == 0
    assert w_today.start_local.date().isoformat() == "2026-12-15"
    # Midnight IST = 18:30 UTC previous day
    assert w_today.start_utc == datetime(2026, 12, 14, 18, 30, tzinfo=UTC)

    w_yday = parse_time_range("Yesterday", tz_name="Asia/Calcutta", now=now)
    assert w_yday.start_local.date().isoformat() == "2026-12-14"
    assert w_yday.end_local.date().isoformat() == "2026-12-14"

    w_7d = parse_time_range("7D", tz_name="Asia/Calcutta", now=now)
    buckets = build_daily_buckets(w_7d)
    assert len(buckets) == 7
    assert buckets[0].day.isoformat() == "2026-12-09"
    assert buckets[-1].day.isoformat() == "2026-12-15"


def test_natural_language_expressions() -> None:
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

    w_last10 = parse_time_range("last 10 days", tz_name="Asia/Calcutta", now=now)
    assert len(build_daily_buckets(w_last10)) == 10

    w_week = parse_time_range("this week", tz_name="Asia/Calcutta", now=now)
    # 2026-12-15 is Tuesday -> Monday is Dec 14
    assert w_week.start_local.date().isoformat() == "2026-12-14"

    w_dec = parse_time_range("dec 1 to dec 10", tz_name="Asia/Calcutta", now=now)
    assert w_dec.start_local.date().isoformat() == "2026-12-01"
    assert w_dec.end_local.date().isoformat() == "2026-12-10"
    assert len(build_daily_buckets(w_dec)) == 10

    w_last_month = parse_time_range("last month", tz_name="Asia/Calcutta", now=now)
    assert w_last_month.start_local.date().isoformat() == "2026-11-01"
    assert w_last_month.end_local.date().isoformat() == "2026-11-30"


def test_dst_bucket_boundaries_america_new_york() -> None:
    # Spring forward in America/New_York on 2026-03-08 (23-hour day)
    now = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
    win = parse_time_range("2026-03-07 to 2026-03-09", tz_name="America/New_York", now=now)
    buckets = build_daily_buckets(win)
    assert len(buckets) == 3

    mar7, mar8, mar9 = buckets
    # Mar 7 is EST (-5): 24 hours
    assert round((mar7.end_utc - mar7.start_utc).total_seconds() / 3600) == 24
    # Mar 8 springs forward EST -> EDT: 23 hours
    assert round((mar8.end_utc - mar8.start_utc).total_seconds() / 3600) == 23
    # Mar 9 is EDT (-4): 24 hours
    assert round((mar9.end_utc - mar9.start_utc).total_seconds() / 3600) == 24
    assert mar8.start_utc.astimezone(ZoneInfo("America/New_York")).hour == 0


def test_invalid_time_expression_raises() -> None:
    with pytest.raises(ValueError):
        parse_time_range("sometime next year")
    with pytest.raises(ValueError):
        parse_time_range("2026-12-10 to 2026-12-01")
