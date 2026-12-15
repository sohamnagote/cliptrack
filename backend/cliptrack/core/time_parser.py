"""Rule-based natural-language and preset time range parser with DST-safe bucketing."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_LAST_N_DAYS_RE = re.compile(r"^last\s+(\d+)\s+days?$")
_LAST_N_HOURS_RE = re.compile(r"^last\s+(\d+)\s+hours?$")
_LAST_N_WEEKS_RE = re.compile(r"^last\s+(\d+)\s+weeks?$")
_ISO_RANGE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})\s*(?:to|-|through|until)\s*(\d{4}-\d{2}-\d{2})$"
)
_MONTH_DAY_RANGE_RE = re.compile(
    r"^([a-z]+)\s+(\d{1,2})(?:,?\s*(\d{4}))?\s*(?:to|-|through|until)\s*([a-z]+)\s+(\d{1,2})(?:,?\s*(\d{4}))?$"
)
_DAY_MONTH_RANGE_RE = re.compile(
    r"^(\d{1,2})\s+([a-z]+)(?:\s+(\d{4}))?\s*(?:to|-|through|until)\s*(\d{1,2})\s+([a-z]+)(?:\s+(\d{4}))?$"
)
_SINGLE_MONTH_DAY_RE = re.compile(r"^([a-z]+)\s+(\d{1,2})(?:,?\s*(\d{4}))?$")
_SINGLE_ISO_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})$")


@dataclass(frozen=True, slots=True)
class TimeWindow:
    """Resolved time window in both UTC and configured local timezone."""

    start_utc: datetime
    end_utc: datetime
    start_local: datetime
    end_local: datetime
    label: str
    timezone_name: str


@dataclass(frozen=True, slots=True)
class DayBucket:
    """One local calendar day mapped to exact UTC boundaries (DST-aware)."""

    day: date
    label: str
    start_utc: datetime
    end_utc: datetime


def _local_day_start(d: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(d, time(0, 0, 0), tzinfo=tz)


def _local_day_end(d: date, tz: ZoneInfo) -> datetime:
    # End of local calendar day is start of next local calendar day minus 1 microsecond,
    # keeping exact 23h/25h lengths across DST transitions.
    next_midnight = datetime.combine(d + timedelta(days=1), time(0, 0, 0), tzinfo=tz)
    return next_midnight - timedelta(microseconds=1)


def _make_window(
    start_local: datetime,
    end_local: datetime,
    label: str,
    tz_name: str,
) -> TimeWindow:
    return TimeWindow(
        start_utc=start_local.astimezone(UTC),
        end_utc=end_local.astimezone(UTC),
        start_local=start_local,
        end_local=end_local,
        label=label,
        timezone_name=tz_name,
    )


def _infer_year(month: int, day: int, ref_date: date, explicit_year: str | None) -> int:
    if explicit_year is not None:
        return int(explicit_year)
    year = ref_date.year
    candidate = date(year, month, day)
    # If month/day lies far in the future relative to ref_date (e.g. querying "dec 1 to dec 10" in Jan),
    # assume the previous calendar year.
    if candidate > ref_date + timedelta(days=30):
        return year - 1
    return year


def parse_time_range(
    expr: str,
    *,
    tz_name: str = "Asia/Calcutta",
    now: datetime | None = None,
    campaign_start: datetime | None = None,
    campaign_end: datetime | None = None,
) -> TimeWindow:
    """Parse preset chips or natural time expressions into a UTC + local TimeWindow.

    Supports:
    - Presets: today, yesterday, 7d, 30d, this month, last month, campaign lifetime
    - Relative: "last 10 days", "last 48 hours", "last 2 weeks", "this week", "last week"
    - Explicit: "dec 1 to dec 10", "dec 1 - dec 10", "1 dec to 10 dec", "2026-12-01 to 2026-12-10"
    """
    tz = ZoneInfo(tz_name)
    ref_utc = (now or datetime.now(UTC)).astimezone(UTC)
    ref_local = ref_utc.astimezone(tz)
    today = ref_local.date()

    cleaned = re.sub(r"\s+", " ", expr.strip().lower())
    if not cleaned:
        raise ValueError("Time range expression cannot be empty.")

    if cleaned in ("today",):
        return _make_window(_local_day_start(today, tz), ref_local, "Today", tz_name)

    if cleaned in ("yesterday",):
        yday = today - timedelta(days=1)
        return _make_window(_local_day_start(yday, tz), _local_day_end(yday, tz), "Yesterday", tz_name)

    if cleaned in ("7d", "7 days", "last 7d"):
        start_d = today - timedelta(days=6)
        return _make_window(_local_day_start(start_d, tz), ref_local, "Last 7 days", tz_name)

    if cleaned in ("30d", "30 days", "last 30d"):
        start_d = today - timedelta(days=29)
        return _make_window(_local_day_start(start_d, tz), ref_local, "Last 30 days", tz_name)

    if cleaned in ("this week",):
        # Monday = 0
        start_d = today - timedelta(days=today.weekday())
        return _make_window(_local_day_start(start_d, tz), ref_local, "This week", tz_name)

    if cleaned in ("last week",):
        this_monday = today - timedelta(days=today.weekday())
        last_monday = this_monday - timedelta(days=7)
        last_sunday = this_monday - timedelta(days=1)
        return _make_window(
            _local_day_start(last_monday, tz),
            _local_day_end(last_sunday, tz),
            "Last week",
            tz_name,
        )

    if cleaned in ("this month",):
        start_d = today.replace(day=1)
        return _make_window(_local_day_start(start_d, tz), ref_local, "This month", tz_name)

    if cleaned in ("last month",):
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return _make_window(
            _local_day_start(first_prev, tz),
            _local_day_end(last_prev, tz),
            "Last month",
            tz_name,
        )

    if cleaned in ("campaign lifetime", "lifetime", "all time", "all"):
        start_local = (
            campaign_start.astimezone(tz)
            if campaign_start is not None
            else _local_day_start(today - timedelta(days=90), tz)
        )
        end_local = campaign_end.astimezone(tz) if campaign_end is not None else ref_local
        return _make_window(start_local, end_local, "Campaign lifetime", tz_name)

    if m := _LAST_N_DAYS_RE.match(cleaned):
        days = int(m.group(1))
        if days < 1 or days > 3650:
            raise ValueError("Day count must be between 1 and 3650.")
        start_d = today - timedelta(days=days - 1)
        return _make_window(_local_day_start(start_d, tz), ref_local, f"Last {days} days", tz_name)

    if m := _LAST_N_HOURS_RE.match(cleaned):
        hours = int(m.group(1))
        if hours < 1 or hours > 8760:
            raise ValueError("Hour count must be between 1 and 8760.")
        start_local = (ref_utc - timedelta(hours=hours)).astimezone(tz)
        return _make_window(start_local, ref_local, f"Last {hours} hours", tz_name)

    if m := _LAST_N_WEEKS_RE.match(cleaned):
        weeks = int(m.group(1))
        if weeks < 1 or weeks > 520:
            raise ValueError("Week count must be between 1 and 520.")
        start_d = today - timedelta(days=weeks * 7 - 1)
        return _make_window(_local_day_start(start_d, tz), ref_local, f"Last {weeks} weeks", tz_name)

    if m := _ISO_RANGE_RE.match(cleaned):
        d1 = date.fromisoformat(m.group(1))
        d2 = date.fromisoformat(m.group(2))
        if d2 < d1:
            raise ValueError("End date must be on or after start date.")
        return _make_window(
            _local_day_start(d1, tz),
            _local_day_end(d2, tz),
            f"{d1.isoformat()} to {d2.isoformat()}",
            tz_name,
        )

    if m := _SINGLE_ISO_RE.match(cleaned):
        d1 = date.fromisoformat(m.group(1))
        return _make_window(
            _local_day_start(d1, tz),
            _local_day_end(d1, tz),
            d1.isoformat(),
            tz_name,
        )

    if m := _MONTH_DAY_RANGE_RE.match(cleaned):
        m1_str, d1_str, y1_str, m2_str, d2_str, y2_str = m.groups()
        if m1_str not in _MONTHS or m2_str not in _MONTHS:
            raise ValueError(f"Unknown month name in {expr!r}.")
        m1, m2 = _MONTHS[m1_str], _MONTHS[m2_str]
        d1_num, d2_num = int(d1_str), int(d2_str)
        y2 = _infer_year(m2, d2_num, today, y2_str or y1_str)
        y1 = int(y1_str) if y1_str else y2
        start_d = date(y1, m1, d1_num)
        end_d = date(y2, m2, d2_num)
        if end_d < start_d and not y1_str:
            start_d = date(y2 - 1, m1, d1_num)
        if end_d < start_d:
            raise ValueError("End date must be on or after start date.")
        return _make_window(
            _local_day_start(start_d, tz),
            _local_day_end(end_d, tz),
            f"{start_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}",
            tz_name,
        )

    if m := _DAY_MONTH_RANGE_RE.match(cleaned):
        d1_str, m1_str, y1_str, d2_str, m2_str, y2_str = m.groups()
        if m1_str not in _MONTHS or m2_str not in _MONTHS:
            raise ValueError(f"Unknown month name in {expr!r}.")
        m1, m2 = _MONTHS[m1_str], _MONTHS[m2_str]
        d1_num, d2_num = int(d1_str), int(d2_str)
        y2 = _infer_year(m2, d2_num, today, y2_str or y1_str)
        y1 = int(y1_str) if y1_str else y2
        start_d = date(y1, m1, d1_num)
        end_d = date(y2, m2, d2_num)
        if end_d < start_d and not y1_str:
            start_d = date(y2 - 1, m1, d1_num)
        if end_d < start_d:
            raise ValueError("End date must be on or after start date.")
        return _make_window(
            _local_day_start(start_d, tz),
            _local_day_end(end_d, tz),
            f"{start_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}",
            tz_name,
        )

    if m := _SINGLE_MONTH_DAY_RE.match(cleaned):
        m_str, d_str, y_str = m.groups()
        if m_str in _MONTHS:
            month_num = _MONTHS[m_str]
            day_num = int(d_str)
            year_num = _infer_year(month_num, day_num, today, y_str)
            max_day = calendar.monthrange(year_num, month_num)[1]
            if day_num < 1 or day_num > max_day:
                raise ValueError(f"Invalid day {day_num} for month {m_str}.")
            d1 = date(year_num, month_num, day_num)
            return _make_window(
                _local_day_start(d1, tz),
                _local_day_end(d1, tz),
                d1.strftime("%b %d, %Y"),
                tz_name,
            )

    raise ValueError(
        f"Could not parse time range {expr!r}. Try 'last 10 days', 'this week', 'dec 1 to dec 10', or 'YYYY-MM-DD to YYYY-MM-DD'."
    )


def build_daily_buckets(window: TimeWindow) -> list[DayBucket]:
    """Generate DST-safe local-timezone daily buckets covering [start_local, end_local]."""
    tz = ZoneInfo(window.timezone_name)
    start_day = window.start_local.astimezone(tz).date()
    end_day = window.end_local.astimezone(tz).date()
    buckets: list[DayBucket] = []
    cur = start_day
    while cur <= end_day:
        day_start = max(_local_day_start(cur, tz), window.start_local.astimezone(tz))
        day_end = min(_local_day_end(cur, tz), window.end_local.astimezone(tz))
        buckets.append(
            DayBucket(
                day=cur,
                label=cur.strftime("%b %d"),
                start_utc=day_start.astimezone(UTC),
                end_utc=day_end.astimezone(UTC),
            )
        )
        cur += timedelta(days=1)
    return buckets
