"""Daily USD -> INR exchange rate fetcher with SQLite caching."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy.orm import Session

from cliptrack.models import Setting

logger = logging.getLogger(__name__)

_FX_RATE_KEY = "fx_usd_inr_rate"
_FX_TIME_KEY = "fx_usd_inr_updated_at"
_FX_SOURCE_KEY = "fx_usd_inr_source"
_DEFAULT_USD_INR = 84.50
_TTL_HOURS = 24


def _read_cached_fx(sess: Session) -> tuple[float, datetime | None, str]:
    rows = {
        s.key: s.value
        for s in sess.query(Setting)
        .filter(Setting.key.in_([_FX_RATE_KEY, _FX_TIME_KEY, _FX_SOURCE_KEY]))
        .all()
    }
    rate = _DEFAULT_USD_INR
    if _FX_RATE_KEY in rows:
        try:
            parsed = float(rows[_FX_RATE_KEY])
            if 40.0 <= parsed <= 200.0:
                rate = parsed
        except (TypeError, ValueError):
            pass
    updated_at: datetime | None = None
    if _FX_TIME_KEY in rows:
        try:
            updated_at = datetime.fromisoformat(rows[_FX_TIME_KEY].strip('"'))
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
        except ValueError:
            updated_at = None
    source = rows.get(_FX_SOURCE_KEY, "default").strip('"')
    return rate, updated_at, source


def _save_cached_fx(sess: Session, rate: float, source: str) -> datetime:
    now = datetime.now(UTC)
    pairs = {
        _FX_RATE_KEY: f"{rate:.4f}",
        _FX_TIME_KEY: now.isoformat(),
        _FX_SOURCE_KEY: source,
    }
    for key, value in pairs.items():
        row = sess.get(Setting, key)
        if row is None:
            sess.add(Setting(key=key, value=value))
        else:
            row.value = value
    sess.commit()
    return now


def _fetch_live_usd_inr() -> tuple[float, str] | None:
    endpoints = [
        ("open.er-api.com", "https://open.er-api.com/v6/latest/USD", ("rates", "INR")),
        (
            "jsdelivr-currency-api",
            "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json",
            ("usd", "inr"),
        ),
    ]
    for source_name, url, path in endpoints:
        try:
            resp = httpx.get(url, timeout=4.0)
            if resp.status_code != 200:
                continue
            data: Any = resp.json()
            cur: Any = data
            for key in path:
                cur = cur[key]
            val = float(cur)
            if 40.0 <= val <= 200.0:
                return round(val, 4), source_name
        except Exception as exc:
            logger.debug("FX fetch failed (%s): %s", source_name, exc)
    return None


def get_usd_to_inr_rate(sess: Session, *, force_refresh: bool = False) -> dict[str, Any]:
    """Return cached daily USD->INR rate, refreshing from live API if older than 24h."""
    rate, updated_at, source = _read_cached_fx(sess)
    now = datetime.now(UTC)
    stale = updated_at is None or (now - updated_at) >= timedelta(hours=_TTL_HOURS)
    if force_refresh or stale:
        live = _fetch_live_usd_inr()
        if live is not None:
            rate, source = live
            updated_at = _save_cached_fx(sess, rate, source)
    return {
        "base": "USD",
        "target": "INR",
        "rate": round(rate, 4),
        "updated_at": updated_at.isoformat() if updated_at else None,
        "source": source,
    }
