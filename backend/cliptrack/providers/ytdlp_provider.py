"""yt-dlp backup provider using temporary burner cookie file deleted after each call."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from cliptrack.core.urls import normalize_instagram_url
from cliptrack.models import ConfidenceLevel
from cliptrack.providers.base import ProviderError, ProviderErrorCode, ReelFetchResult
from cliptrack.secrets_store import KEY_IG_SESSION_COOKIES, SecretsStore

logger = logging.getLogger(__name__)


def _write_netscape_cookies(cookies: list[dict[str, Any]]) -> Path:
    """Write cookies list into a temporary Netscape-format cookie file."""
    fd, tmp_name = tempfile.mkstemp(prefix="ct_cookies_", suffix=".txt")
    path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("# Netscape HTTP Cookie File\n")
            for c in cookies:
                domain = str(c.get("domain") or ".instagram.com")
                if not domain.startswith("."):
                    domain = f".{domain}"
                include_subdomains = "TRUE"
                cookie_path = str(c.get("path") or "/")
                secure = "TRUE" if c.get("secure", True) else "FALSE"
                expires = int(c.get("expires") or 0)
                if expires < 0:
                    expires = 0
                name = str(c.get("name") or "")
                value = str(c.get("value") or "")
                if name and value:
                    fh.write(f"{domain}\t{include_subdomains}\t{cookie_path}\t{secure}\t{expires}\t{name}\t{value}\n")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return path


class YtDlpProvider:
    """Backup provider backed by yt-dlp Python package."""

    name = "ytdlp"
    confidence = ConfidenceLevel.SCRAPED.value

    def __init__(self, secrets_store: SecretsStore) -> None:
        self.secrets = secrets_store
        self.update_status: str = "yt-dlp ready"

    async def check_and_auto_update(self) -> str:
        """Check PyPI for newer yt-dlp and update in non-frozen environments."""
        import yt_dlp

        current = str(yt_dlp.version.__version__)
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get("https://pypi.org/pypi/yt-dlp/json")
                if resp.status_code != 200:
                    return self.update_status
                latest = str(resp.json().get("info", {}).get("version") or current)
        except Exception as exc:
            logger.debug("yt-dlp update check skipped: %s", exc)
            return self.update_status

        if latest == current:
            self.update_status = f"yt-dlp {current} (up to date)"
            return self.update_status

        if getattr(sys, "frozen", False):
            self.update_status = f"yt-dlp {current} (latest {latest}; frozen build)"
            return self.update_status

        # Attempt in-place pip upgrade in venv
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "pip",
                "install",
                "--quiet",
                "--upgrade",
                "yt-dlp",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.wait_for(proc.communicate(), timeout=60)
            if proc.returncode == 0:
                self.update_status = f"yt-dlp updated to {latest}"
                return self.update_status
        except Exception as exc:
            logger.warning("yt-dlp auto-update failed: %s", exc)

        self.update_status = f"yt-dlp {current} (latest {latest})"
        return self.update_status

    def _extract_sync(self, canonical_url: str, cookie_path: Path | None) -> dict[str, Any]:
        import yt_dlp

        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "socket_timeout": 20,
        }
        if cookie_path is not None:
            opts["cookiefile"] = str(cookie_path)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(canonical_url, download=False)
            if not isinstance(info, dict):
                raise ProviderError(
                    ProviderErrorCode.PROVIDER_DOWN,
                    "yt-dlp returned empty metadata.",
                    provider=self.name,
                )
            return info

    async def fetch_reel(self, shortcode_or_url: str) -> ReelFetchResult:
        from yt_dlp.utils import DownloadError

        link = normalize_instagram_url(shortcode_or_url)
        cookies = self.secrets.get_json(KEY_IG_SESSION_COOKIES)
        cookie_list = cookies if isinstance(cookies, list) else []
        cookie_path: Path | None = None
        if cookie_list:
            cookie_path = _write_netscape_cookies(cookie_list)

        try:
            try:
                info = await asyncio.to_thread(self._extract_sync, link.canonical_url, cookie_path)
            except DownloadError as exc:
                msg = str(exc).lower()
                if "<!doctype" in msg or "failed to parse json" in msg:
                    raise ProviderError(
                        ProviderErrorCode.AUTH_FAILED,
                        "Instagram returned an HTML login/challenge page instead of JSON (burner session expired or blocked).",
                        provider=self.name,
                    ) from exc
                if "empty media response" in msg:
                    if not cookie_list:
                        raise ProviderError(
                            ProviderErrorCode.AUTH_FAILED,
                            "Instagram sent an empty media response (burner login required).",
                            provider=self.name,
                            retryable=False,
                        ) from exc
                    raise ProviderError(
                        ProviderErrorCode.NOT_FOUND,
                        "Reel unavailable or deleted (empty media response).",
                        provider=self.name,
                        retryable=False,
                    ) from exc
                if "login" in msg or "cookies" in msg or "session" in msg:
                    raise ProviderError(
                        ProviderErrorCode.AUTH_FAILED,
                        f"yt-dlp requires valid burner session cookies: {exc}",
                        provider=self.name,
                    ) from exc
                if "checkpoint" in msg or "challenge" in msg:
                    raise ProviderError(
                        ProviderErrorCode.CHECKPOINT_REQUIRED,
                        f"Instagram checkpoint triggered: {exc}",
                        provider=self.name,
                    ) from exc
                if "rate-limit" in msg or "429" in msg or "wait a few minutes" in msg:
                    raise ProviderError(
                        ProviderErrorCode.RATE_LIMITED,
                        f"Instagram rate limit hit via yt-dlp: {exc}",
                        provider=self.name,
                    ) from exc
                if "private" in msg:
                    raise ProviderError(
                        ProviderErrorCode.PRIVATE_ACCOUNT,
                        f"Account is private: {exc}",
                        provider=self.name,
                        retryable=False,
                    ) from exc
                if "not found" in msg or "404" in msg or "unavailable" in msg or "http error 400" in msg:
                    raise ProviderError(
                        ProviderErrorCode.NOT_FOUND,
                        f"Reel not found or unavailable: {exc}",
                        provider=self.name,
                        retryable=False,
                    ) from exc
                raise ProviderError(
                    ProviderErrorCode.PROVIDER_DOWN,
                    f"yt-dlp failed: {exc}",
                    provider=self.name,
                ) from exc
        finally:
            if cookie_path is not None:
                cookie_path.unlink(missing_ok=True)

        views_raw = info.get("view_count")
        if views_raw is None:
            views_raw = info.get("play_count")
        if views_raw is None:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                "yt-dlp did not return view_count or play_count (burner login likely needed for Reel plays).",
                provider=self.name,
                retryable=False,
            )

        posted_at: datetime | None = None
        ts = info.get("timestamp")
        if isinstance(ts, (int, float)) and ts > 0:
            posted_at = datetime.fromtimestamp(float(ts), tz=UTC)

        raw_owner_id = info.get("uploader_id")
        owner_id = str(raw_owner_id).strip() if raw_owner_id is not None and str(raw_owner_id).strip() else None

        owner: str | None = None
        for cand in (info.get("channel"), info.get("uploader")):
            if isinstance(cand, str):
                cleaned = cand.strip().lstrip("@").lower()
                if cleaned and not cleaned.isdigit():
                    owner = cleaned
                    break

        return ReelFetchResult(
            shortcode=link.shortcode,
            owner_id=owner_id,
            owner_username=owner,
            views=max(0, int(views_raw)),
            likes=int(info["like_count"]) if info.get("like_count") is not None else None,
            comments=int(info["comment_count"]) if info.get("comment_count") is not None else None,
            caption=str(info["description"]) if info.get("description") else None,
            thumbnail_url=str(info["thumbnail"]) if info.get("thumbnail") else None,
            duration_sec=float(info["duration"]) if info.get("duration") is not None else None,
            posted_at=posted_at,
            is_available=True,
            fetched_at=datetime.now(UTC),
            source_provider=self.name,
            confidence=self.confidence,
        )
