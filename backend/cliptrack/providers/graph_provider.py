"""Meta Instagram API with Instagram Login provider (official free tier for Development Mode testers)."""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from cliptrack.core.urls import normalize_instagram_url
from cliptrack.models import ConfidenceLevel
from cliptrack.providers.base import (
    ProfileFetchResult,
    ProviderError,
    ProviderErrorCode,
    ReelFetchResult,
)
from cliptrack.secrets_store import (
    KEY_META_APP_ID,
    KEY_META_APP_SECRET,
    SecretsStore,
    clipper_graph_token_key,
)

logger = logging.getLogger(__name__)

IG_AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
IG_TOKEN_URL = "https://api.instagram.com/oauth/access_token"
IG_GRAPH_BASE = "https://graph.instagram.com"
IG_GRAPH_VERSION = "v21.0"
IG_SCOPES = "instagram_business_basic,instagram_business_manage_insights"


class GraphApiProvider:
    """Official Meta Instagram API with Instagram Login provider."""

    name = "graph"
    confidence = ConfidenceLevel.VERIFIED.value

    def __init__(self, secrets_store: SecretsStore) -> None:
        self.secrets = secrets_store
        # Pending OAuth states: state -> {clipper_id, redirect_uri, created_at}
        self._pending_oauth: dict[str, dict[str, Any]] = {}
        # Cache shortcode -> (ig_user_id, ig_media_id)
        self._media_id_cache: dict[str, str] = {}

    def has_app_credentials(self) -> bool:
        return bool(
            self.secrets.get_secret(KEY_META_APP_ID)
            and self.secrets.get_secret(KEY_META_APP_SECRET)
        )

    def create_oauth_url(self, clipper_id: int, redirect_uri: str) -> tuple[str, str]:
        """Build Meta Instagram Login authorization URL and remember state."""
        app_id = self.secrets.get_secret(KEY_META_APP_ID)
        app_secret = self.secrets.get_secret(KEY_META_APP_SECRET)
        if not app_id or not app_secret:
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Meta App ID and App Secret must be configured in Settings first.",
                provider=self.name,
                retryable=False,
            )
        state = secrets.token_urlsafe(24)
        self._pending_oauth[state] = {
            "clipper_id": clipper_id,
            "redirect_uri": redirect_uri,
            "created_at": datetime.now(UTC),
        }
        params = urlencode(
            {
                "enable_fb_login": "0",
                "force_authentication": "1",
                "client_id": app_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": IG_SCOPES,
                "state": state,
            }
        )
        return f"{IG_AUTHORIZE_URL}?{params}", state

    async def complete_oauth_callback(self, code: str, state: str) -> dict[str, Any]:
        """Exchange OAuth code -> short token -> 60-day long-lived token and store in keyring."""
        pending = self._pending_oauth.pop(state, None)
        if not pending:
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Invalid or expired OAuth state.",
                provider=self.name,
                retryable=False,
            )

        clipper_id = int(pending["clipper_id"])
        redirect_uri = str(pending["redirect_uri"])
        app_id = self.secrets.get_secret(KEY_META_APP_ID) or ""
        app_secret = self.secrets.get_secret(KEY_META_APP_SECRET) or ""

        async with httpx.AsyncClient(timeout=20.0) as client:
            short_resp = await client.post(
                IG_TOKEN_URL,
                data={
                    "client_id": app_id,
                    "client_secret": app_secret,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                    "code": code,
                },
            )
            if short_resp.status_code >= 400:
                raise ProviderError(
                    ProviderErrorCode.AUTH_FAILED,
                    f"Meta code exchange failed ({short_resp.status_code}): {short_resp.text[:250]}",
                    provider=self.name,
                    retryable=False,
                )
            short_data = short_resp.json()
            short_token = short_data.get("access_token")
            ig_user_id = str(short_data.get("user_id") or "")
            if not short_token:
                raise ProviderError(
                    ProviderErrorCode.AUTH_FAILED,
                    "Meta token response missing access_token.",
                    provider=self.name,
                    retryable=False,
                )

            long_resp = await client.get(
                f"{IG_GRAPH_BASE}/access_token",
                params={
                    "grant_type": "ig_exchange_token",
                    "client_secret": app_secret,
                    "access_token": short_token,
                },
            )
            if long_resp.status_code >= 400:
                # Fallback: keep short-lived token with 1h expiry if exchange fails
                access_token = short_token
                expires_in = 3600
            else:
                long_data = long_resp.json()
                access_token = str(long_data.get("access_token") or short_token)
                expires_in = int(long_data.get("expires_in") or 5184000)

            # Fetch connected IG username
            me_resp = await client.get(
                f"{IG_GRAPH_BASE}/{IG_GRAPH_VERSION}/me",
                params={"fields": "id,user_id,username,account_type", "access_token": access_token},
            )
            username = ""
            if me_resp.status_code == 200:
                me_data = me_resp.json()
                username = str(me_data.get("username") or "").lower().lstrip("@")
                ig_user_id = str(me_data.get("user_id") or me_data.get("id") or ig_user_id)

        expires_at = (datetime.now(UTC) + timedelta(seconds=expires_in)).isoformat()
        bundle = {
            "access_token": access_token,
            "ig_user_id": ig_user_id,
            "username": username,
            "expires_at": expires_at,
            "reconnect_needed": False,
        }
        self.secrets.set_json(clipper_graph_token_key(clipper_id), bundle)
        return {"clipper_id": clipper_id, "username": username, "ig_user_id": ig_user_id}

    def get_clipper_token_status(self, clipper_id: int) -> dict[str, Any]:
        raw = self.secrets.get_json(clipper_graph_token_key(clipper_id))
        if not isinstance(raw, dict) or not raw.get("access_token"):
            return {"connected": False, "reconnect_needed": False, "username": None, "expires_at": None}
        expires_at = raw.get("expires_at")
        reconnect_needed = bool(raw.get("reconnect_needed", False))
        if isinstance(expires_at, str):
            try:
                exp_dt = datetime.fromisoformat(expires_at)
                if exp_dt <= datetime.now(UTC):
                    reconnect_needed = True
            except ValueError:
                pass
        return {
            "connected": True,
            "reconnect_needed": reconnect_needed,
            "username": raw.get("username"),
            "ig_user_id": raw.get("ig_user_id"),
            "expires_at": expires_at,
        }

    async def ensure_fresh_token(self, clipper_id: int) -> str:
        """Return a valid access token, refreshing long-lived tokens within 10 days of expiry."""
        key = clipper_graph_token_key(clipper_id)
        raw = self.secrets.get_json(key)
        if not isinstance(raw, dict) or not raw.get("access_token"):
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                f"Clipper {clipper_id} is not connected via Instagram Graph API.",
                provider=self.name,
                retryable=False,
            )
        if raw.get("reconnect_needed"):
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Instagram Graph token expired or revoked. Reconnect needed.",
                provider=self.name,
                retryable=False,
            )

        token = str(raw["access_token"])
        expires_at_str = raw.get("expires_at")
        if isinstance(expires_at_str, str):
            try:
                exp_dt = datetime.fromisoformat(expires_at_str)
                now = datetime.now(UTC)
                if exp_dt <= now:
                    raw["reconnect_needed"] = True
                    self.secrets.set_json(key, raw)
                    raise ProviderError(
                        ProviderErrorCode.AUTH_FAILED,
                        "Instagram Graph token expired. Reconnect needed.",
                        provider=self.name,
                        retryable=False,
                    )
                if exp_dt - now < timedelta(days=10):
                    async with httpx.AsyncClient(timeout=15.0) as client:
                        resp = await client.get(
                            f"{IG_GRAPH_BASE}/refresh_access_token",
                            params={"grant_type": "ig_refresh_token", "access_token": token},
                        )
                        if resp.status_code == 200:
                            data = resp.json()
                            token = str(data.get("access_token") or token)
                            expires_in = int(data.get("expires_in") or 5184000)
                            raw["access_token"] = token
                            raw["expires_at"] = (now + timedelta(seconds=expires_in)).isoformat()
                            self.secrets.set_json(key, raw)
                        elif resp.status_code in (400, 401):
                            raw["reconnect_needed"] = True
                            self.secrets.set_json(key, raw)
                            raise ProviderError(
                                ProviderErrorCode.AUTH_FAILED,
                                "Instagram Graph token refresh rejected. Reconnect needed.",
                                provider=self.name,
                                retryable=False,
                            )
            except ValueError:
                pass
        return token

    async def fetch_reel_for_clipper(self, shortcode_or_url: str, clipper_id: int) -> ReelFetchResult:
        """Fetch a Reel owned by a Graph-connected clipper along with reach, saves, shares."""
        link = normalize_instagram_url(shortcode_or_url)
        token = await self.ensure_fresh_token(clipper_id)

        async with httpx.AsyncClient(timeout=20.0) as client:
            media_obj: dict[str, Any] | None = None
            cached_id = self._media_id_cache.get(link.shortcode)
            if cached_id:
                r = await client.get(
                    f"{IG_GRAPH_BASE}/{IG_GRAPH_VERSION}/{cached_id}",
                    params={
                        "fields": "id,shortcode,permalink,caption,media_type,media_product_type,thumbnail_url,timestamp,like_count,comments_count,username",
                        "access_token": token,
                    },
                )
                if r.status_code == 200:
                    media_obj = r.json()

            if media_obj is None:
                next_url: str | None = f"{IG_GRAPH_BASE}/{IG_GRAPH_VERSION}/me/media"
                params: dict[str, Any] | None = {
                    "fields": "id,shortcode,permalink,caption,media_type,media_product_type,thumbnail_url,timestamp,like_count,comments_count,username",
                    "limit": "50",
                    "access_token": token,
                }
                pages_checked = 0
                while next_url and pages_checked < 4:
                    pages_checked += 1
                    resp = await client.get(next_url, params=params)
                    params = None  # pagination next URL already carries query params
                    if resp.status_code in (401, 403):
                        raise ProviderError(
                            ProviderErrorCode.AUTH_FAILED,
                            f"Instagram Graph auth error ({resp.status_code}). Reconnect needed.",
                            provider=self.name,
                            retryable=False,
                        )
                    if resp.status_code == 429:
                        raise ProviderError(
                            ProviderErrorCode.RATE_LIMITED,
                            "Instagram Graph API rate limit reached.",
                            provider=self.name,
                        )
                    if resp.status_code >= 400:
                        raise ProviderError(
                            ProviderErrorCode.PROVIDER_DOWN,
                            f"Instagram Graph API error ({resp.status_code}): {resp.text[:200]}",
                            provider=self.name,
                        )
                    payload = resp.json()
                    for item in payload.get("data", []):
                        item_code = item.get("shortcode")
                        permalink = str(item.get("permalink") or "")
                        if item_code == link.shortcode or f"/{link.shortcode}/" in permalink:
                            media_obj = item
                            self._media_id_cache[link.shortcode] = str(item["id"])
                            break
                    if media_obj is not None:
                        break
                    next_url = payload.get("paging", {}).get("next")

            if media_obj is None:
                raise ProviderError(
                    ProviderErrorCode.NOT_FOUND,
                    f"Shortcode {link.shortcode} was not found in this connected clipper's Instagram account.",
                    provider=self.name,
                    retryable=False,
                )

            media_id = str(media_obj["id"])
            ins_resp = await client.get(
                f"{IG_GRAPH_BASE}/{IG_GRAPH_VERSION}/{media_id}/insights",
                params={
                    "metric": "views,reach,likes,comments,saved,shares",
                    "access_token": token,
                },
            )
            if ins_resp.status_code == 429:
                raise ProviderError(
                    ProviderErrorCode.RATE_LIMITED,
                    "Instagram Graph Insights rate limit reached.",
                    provider=self.name,
                )
            if ins_resp.status_code >= 400:
                raise ProviderError(
                    ProviderErrorCode.PROVIDER_DOWN,
                    f"Insights fetch failed ({ins_resp.status_code}): {ins_resp.text[:200]}",
                    provider=self.name,
                )

            metrics: dict[str, float] = {}
            for entry in ins_resp.json().get("data", []):
                name = str(entry.get("name") or "")
                values = entry.get("values") or []
                if name and values and isinstance(values[0], dict):
                    val = values[0].get("value")
                    if isinstance(val, (int, float)):
                        metrics[name] = float(val)

            views = int(metrics.get("views", 0))
            likes = int(metrics["likes"]) if "likes" in metrics else media_obj.get("like_count")
            comments = int(metrics["comments"]) if "comments" in metrics else media_obj.get("comments_count")

            extra_metrics: dict[str, float] = {}
            if "reach" in metrics:
                extra_metrics["reach"] = metrics["reach"]
            if "saved" in metrics:
                extra_metrics["saves"] = metrics["saved"]
            if "shares" in metrics:
                extra_metrics["shares"] = metrics["shares"]

            posted_at: datetime | None = None
            ts_str = media_obj.get("timestamp")
            if isinstance(ts_str, str):
                try:
                    posted_at = datetime.fromisoformat(ts_str.replace("Z", "+00:00")).astimezone(UTC)
                except ValueError:
                    posted_at = None

            raw_uname = str(media_obj.get("username") or "").strip().lstrip("@").lower()
            owner_uname = raw_uname if raw_uname and not raw_uname.isdigit() else None
            owner_uid = None
            raw_owner = media_obj.get("owner")
            if isinstance(raw_owner, dict) and raw_owner.get("id"):
                owner_uid = str(raw_owner["id"])

            return ReelFetchResult(
                shortcode=link.shortcode,
                owner_id=owner_uid,
                owner_username=owner_uname,
                views=views,
                likes=int(likes) if likes is not None else None,
                comments=int(comments) if comments is not None else None,
                caption=media_obj.get("caption"),
                thumbnail_url=media_obj.get("thumbnail_url"),
                posted_at=posted_at,
                is_available=True,
                fetched_at=datetime.now(UTC),
                source_provider=self.name,
                confidence=self.confidence,
                extra_metrics=extra_metrics,
            )

    async def fetch_reel(self, shortcode_or_url: str) -> ReelFetchResult:
        """Generic fetch_reel checks any connected clippers; returns AUTH_FAILED if none."""
        raise ProviderError(
            ProviderErrorCode.AUTH_FAILED,
            "Graph API provider requires a connected clipper account owning the reel.",
            provider=self.name,
            retryable=False,
        )

    async def fetch_profile_for_clipper(self, clipper_id: int) -> ProfileFetchResult:
        """Fetch official profile metadata for a Graph-connected clipper via /me."""
        token = await self.ensure_fresh_token(clipper_id)
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{IG_GRAPH_BASE}/{IG_GRAPH_VERSION}/me",
                params={
                    "fields": "id,user_id,username,name,profile_picture_url,followers_count,follows_count,media_count,biography",
                    "access_token": token,
                },
            )
            if resp.status_code in (401, 403):
                raise ProviderError(
                    ProviderErrorCode.AUTH_FAILED,
                    f"Instagram Graph auth error ({resp.status_code}). Reconnect needed.",
                    provider=self.name,
                    retryable=False,
                )
            if resp.status_code == 429:
                raise ProviderError(
                    ProviderErrorCode.RATE_LIMITED,
                    "Instagram Graph API rate limit reached.",
                    provider=self.name,
                )
            if resp.status_code >= 400:
                raise ProviderError(
                    ProviderErrorCode.PROVIDER_DOWN,
                    f"Instagram Graph profile fetch failed ({resp.status_code}): {resp.text[:200]}",
                    provider=self.name,
                )
            d = resp.json()
            uname = str(d.get("username") or "").strip().lstrip("@").lower()
            oid = str(d.get("user_id") or d.get("id") or "") or None
            return ProfileFetchResult(
                username=uname,
                owner_id=oid,
                full_name=d.get("name") or None,
                biography=d.get("biography") or None,
                profile_pic_url=d.get("profile_picture_url") or None,
                followers_count=int(d["followers_count"]) if d.get("followers_count") is not None else None,
                following_count=int(d["follows_count"]) if d.get("follows_count") is not None else None,
                posts_count=int(d["media_count"]) if d.get("media_count") is not None else None,
                fetched_at=datetime.now(UTC),
                source_provider=self.name,
            )
