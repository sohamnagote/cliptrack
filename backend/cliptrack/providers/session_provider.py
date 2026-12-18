"""SessionProvider: Burner Instagram cookie login, live session validation, and TLS-impersonated fetching."""

from __future__ import annotations

import asyncio
import html
import importlib.util
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from cliptrack.core.urls import normalize_instagram_url, shortcode_to_media_id
from cliptrack.models import ConfidenceLevel
from cliptrack.providers.base import (
    ProfileFetchResult,
    ProviderError,
    ProviderErrorCode,
    ReelFetchResult,
)
from cliptrack.secrets_store import (
    KEY_IG_SESSION_COOKIES,
    KEY_IG_SESSION_META,
    SecretsStore,
)

logger = logging.getLogger(__name__)

IG_WEB_APP_ID = "936619743392459"
IG_ASBD_ID = "359341"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_ESSENTIAL_COOKIE_FIELDS = ("name", "value", "domain", "path", "expires", "secure", "httpOnly")


def _slim_cookies(cookies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip bloated Chromium metadata so stored cookies stay compact and portable."""
    slimmed: list[dict[str, Any]] = []
    for c in cookies:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "")
        value = str(c.get("value") or "")
        domain = str(c.get("domain") or ".instagram.com")
        if not name or not value or "instagram.com" not in domain:
            continue
        entry: dict[str, Any] = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": str(c.get("path") or "/"),
            "secure": bool(c.get("secure", True)),
            "httpOnly": bool(c.get("httpOnly", False)),
        }
        exp = c.get("expires")
        if isinstance(exp, (int, float)) and exp > 0:
            entry["expires"] = int(exp)
        slimmed.append(entry)
    return slimmed


def _find_edge_executable() -> Path | None:
    """Locate Microsoft Edge on Windows for packaged login fallback."""
    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path
    which = shutil.which("msedge")
    return Path(which) if which else None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _extract_views_from_media_dict(item: dict[str, Any]) -> int | None:
    """Extract Reel play/view count in priority order from Instagram API media item."""
    for key in ("play_count", "ig_play_count", "video_play_count", "video_view_count", "view_count"):
        val = item.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return max(0, int(val))
    return None


def _parse_media_item(item: dict[str, Any], shortcode: str) -> ReelFetchResult | None:
    """Parse an Instagram API v1 media dict or GraphQL media dict into ReelFetchResult."""
    views = _extract_views_from_media_dict(item)
    if views is None:
        return None

    user_obj = item.get("user") or item.get("owner") or {}
    owner_id: str | None = None
    owner_username: str | None = None
    if isinstance(user_obj, dict):
        raw_pk = user_obj.get("pk") or user_obj.get("id")
        if raw_pk is not None and str(raw_pk).strip():
            owner_id = str(raw_pk).strip()
        raw_uname = user_obj.get("username")
        if isinstance(raw_uname, str):
            cleaned_uname = raw_uname.strip().lstrip("@").lower()
            if cleaned_uname and not cleaned_uname.isdigit():
                owner_username = cleaned_uname

    caption_obj = item.get("caption")
    caption: str | None = None
    if isinstance(caption_obj, dict):
        caption = caption_obj.get("text")
    elif isinstance(caption_obj, str):
        caption = caption_obj
    elif isinstance(item.get("edge_media_to_caption"), dict):
        edges = item["edge_media_to_caption"].get("edges") or []
        if edges and isinstance(edges[0], dict):
            caption = edges[0].get("node", {}).get("text")

    thumbnail_url: str | None = None
    candidates = (item.get("image_versions2") or {}).get("candidates")
    if isinstance(candidates, list) and candidates:
        first_cand = candidates[0]
        if isinstance(first_cand, dict):
            thumbnail_url = first_cand.get("url")
    if not thumbnail_url:
        thumbnail_url = item.get("display_uri") or item.get("display_url") or item.get("thumbnail_src")

    taken_at = item.get("taken_at") or item.get("taken_at_timestamp")
    posted_at: datetime | None = None
    if isinstance(taken_at, (int, float)) and taken_at > 0:
        posted_at = datetime.fromtimestamp(float(taken_at), tz=UTC)

    likes = item.get("like_count")
    if likes is None and isinstance(item.get("edge_media_preview_like"), dict):
        likes = item["edge_media_preview_like"].get("count")

    comments = item.get("comment_count")
    if comments is None and isinstance(item.get("edge_media_to_parent_comment"), dict):
        comments = item["edge_media_to_parent_comment"].get("count")

    duration = item.get("video_duration")

    return ReelFetchResult(
        shortcode=shortcode,
        owner_id=owner_id,
        owner_username=owner_username,
        views=views,
        likes=int(likes) if isinstance(likes, (int, float)) else None,
        comments=int(comments) if isinstance(comments, (int, float)) else None,
        caption=str(caption) if caption is not None else None,
        thumbnail_url=str(thumbnail_url) if thumbnail_url else None,
        duration_sec=float(duration) if isinstance(duration, (int, float)) else None,
        posted_at=posted_at,
        is_available=True,
        fetched_at=datetime.now(UTC),
        source_provider="session",
        confidence=ConfidenceLevel.SCRAPED.value,
    )


def parse_compact_count(raw: str | None) -> int | None:
    """Parse compact Instagram counts like '1,155', '12.4K', '1.5M', '2B' into int."""
    if not raw:
        return None
    cleaned = raw.strip().replace(",", "").upper()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([KMB])?$", cleaned)
    if not m:
        return None
    val = float(m.group(1))
    suffix = m.group(2)
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suffix or "", 1)
    return int(round(val * mult))


def _extract_meta_content(page_html: str, *keys: str) -> str | None:
    """Extract meta tag content attribute matching any of the given name/property keys."""
    for key in keys:
        patterns = [
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(key)}["\'][^>]+content=["\']([^"\']*)["\']',
            rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(key)}["\']',
        ]
        for pat in patterns:
            m = re.search(pat, page_html, flags=re.IGNORECASE)
            if m:
                return html.unescape(m.group(1)).strip()
    return None


def _parse_exact_integer(raw: str) -> int | None:
    """Parse exact integer strings like '1,151' or '30'; reject abbreviated values like '1.2M'."""
    cleaned = raw.strip().replace(",", "")
    if not cleaned or not cleaned.isdigit():
        return None
    return int(cleaned)


def parse_ig_profile_html(page_html: str, username: str) -> ProfileFetchResult | None:
    """Parse public Instagram profile HTML meta tags using exact integer counts only."""
    clean_handle = username.strip().lstrip("@").lower()
    og_desc = _extract_meta_content(page_html, "og:description", "description")
    desc = _extract_meta_content(page_html, "description")
    og_title = _extract_meta_content(page_html, "og:title")
    og_image = _extract_meta_content(page_html, "og:image")

    followers: int | None = None
    following: int | None = None
    posts: int | None = None
    for candidate in (og_desc, desc):
        if not candidate:
            continue
        m_counts = re.search(
            r"([\d.,]+\s*[KMB]?)\s+Followers,\s+([\d.,]+\s*[KMB]?)\s+Following,\s+([\d.,]+\s*[KMB]?)\s+Posts",
            candidate,
            flags=re.IGNORECASE,
        )
        if m_counts:
            followers = _parse_exact_integer(m_counts.group(1))
            following = _parse_exact_integer(m_counts.group(2))
            posts = _parse_exact_integer(m_counts.group(3))
            break

    if followers is None and og_title is None:
        return None

    full_name: str | None = None
    if og_title:
        m_title = re.match(r"^(.*?)\s*\(@[A-Za-z0-9._]+\)", og_title)
        if m_title:
            candidate_name = m_title.group(1).strip()
            if candidate_name:
                full_name = candidate_name

    biography: str | None = None
    if desc:
        m_bio = re.search(r'on Instagram:\s*"(.*)"\s*$', desc, flags=re.DOTALL)
        if m_bio:
            bio_text = m_bio.group(1).strip()
            if bio_text:
                biography = bio_text

    return ProfileFetchResult(
        username=clean_handle,
        full_name=full_name,
        biography=biography,
        profile_pic_url=og_image or None,
        followers_count=followers,
        following_count=following,
        posts_count=posts,
        fetched_at=datetime.now(UTC),
        source_provider="session",
    )


def _deep_find_media_dict(obj: Any) -> dict[str, Any] | None:
    """Recursively search JSON tree for an Instagram media object with play/view count."""
    if isinstance(obj, dict):
        if _extract_views_from_media_dict(obj) is not None and (
            "pk" in obj or "id" in obj or "shortcode" in obj or "code" in obj
        ):
            return obj
        for v in obj.values():
            found = _deep_find_media_dict(v)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for elem in obj:
            found = _deep_find_media_dict(elem)
            if found is not None:
                return found
    return None


class SessionProvider:
    """Primary scraping provider using burner Instagram session cookies + TLS-impersonated HTTP."""

    name = "session"
    confidence = ConfidenceLevel.SCRAPED.value

    def __init__(self, secrets_store: SecretsStore, data_dir: Path) -> None:
        self.secrets = secrets_store
        self.data_dir = data_dir

    def get_session_status(self) -> dict[str, Any]:
        cookies = self.secrets.get_json(KEY_IG_SESSION_COOKIES)
        meta = self.secrets.get_json(KEY_IG_SESSION_META)
        if not isinstance(cookies, list):
            return {
                "logged_in": False,
                "validated": False,
                "cookie_count": 0,
                "ds_user_id": None,
                "username": None,
                "validated_at": None,
            }
        names = {str(c.get("name")): str(c.get("value")) for c in cookies if isinstance(c, dict)}
        has_session = bool(names.get("sessionid"))
        meta_dict = meta if isinstance(meta, dict) else {}
        return {
            "logged_in": has_session,
            "validated": bool(has_session and meta_dict.get("validated")),
            "cookie_count": len(cookies),
            "ds_user_id": names.get("ds_user_id") or meta_dict.get("ds_user_id"),
            "username": meta_dict.get("username"),
            "validated_at": meta_dict.get("validated_at"),
        }

    def clear_session(self) -> None:
        self.secrets.delete_secret(KEY_IG_SESSION_COOKIES)
        self.secrets.delete_secret(KEY_IG_SESSION_META)

    def mark_session_expired(self, reason: str = "Session expired") -> None:
        """Mark cached session metadata as unvalidated so Settings reflects expired cookies."""
        meta = self.secrets.get_json(KEY_IG_SESSION_META)
        updated: dict[str, Any] = dict(meta) if isinstance(meta, dict) else {}
        updated["validated"] = False
        updated["expired_reason"] = reason
        self.secrets.set_json(KEY_IG_SESSION_META, updated)

    def _build_headers(self, csrf: str, referer: str = "https://www.instagram.com/") -> dict[str, str]:
        return {
            "User-Agent": USER_AGENT,
            "X-IG-App-ID": IG_WEB_APP_ID,
            "X-ASBD-ID": IG_ASBD_ID,
            "X-IG-WWW-Claim": "0",
            "X-CSRFToken": csrf,
            "Origin": "https://www.instagram.com",
            "Referer": referer,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
        }

    async def _http_get(
        self,
        url: str,
        *,
        cookies: dict[str, str],
        headers: dict[str, str],
        follow_redirects: bool = False,
    ) -> tuple[int, str, dict[str, str], str]:
        """Execute GET with curl_cffi Chrome TLS impersonation (fallback to httpx)."""
        try:
            from curl_cffi.requests import Session as CurlSession

            def _sync_curl_get() -> tuple[int, str, dict[str, str], str]:
                client = getattr(self, "_thread_local", None)
                if client is None:
                    import threading
                    self._thread_local = threading.local()
                    client = self._thread_local
                sess = getattr(client, "curl_session", None)
                if sess is None:
                    sess = CurlSession(impersonate="chrome", timeout=8)
                    client.curl_session = sess
                resp = sess.get(
                    url,
                    cookies=cookies,
                    headers=headers,
                    allow_redirects=follow_redirects,
                )
                resp_headers = {str(k).lower(): str(v) for k, v in resp.headers.items()}
                return int(resp.status_code), resp.text, resp_headers, str(resp.url)

            return await asyncio.to_thread(_sync_curl_get)
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("curl_cffi GET failed (%s), falling back to httpx: %s", url, exc)

        try:
            async with httpx.AsyncClient(
                cookies=cookies,
                headers=headers,
                follow_redirects=follow_redirects,
                timeout=12.0,
            ) as client:
                resp2 = await client.get(url)
                resp_headers2 = {str(k).lower(): str(v) for k, v in resp2.headers.items()}
                return int(resp2.status_code), resp2.text, resp_headers2, str(resp2.url)
        except (httpx.HTTPError, OSError) as exc:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                f"Network/DNS request failed: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc

    async def validate_session(self) -> dict[str, Any]:
        """Verify stored cookies against live Instagram API and persist validated username."""
        cookies, csrf = self._build_cookie_jar()
        headers = self._build_headers(csrf)

        # 1) Check web_form_data for exact logged-in username
        status_code, body, resp_headers, _ = await self._http_get(
            "https://www.instagram.com/api/v1/accounts/edit/web_form_data/",
            cookies=cookies,
            headers=headers,
            follow_redirects=False,
        )
        if status_code == 429:
            raise ProviderError(
                ProviderErrorCode.RATE_LIMITED,
                "Instagram rate-limited session validation (HTTP 429). Wait a few minutes.",
                provider=self.name,
            )
        if status_code in (301, 302, 303, 307, 308):
            loc = resp_headers.get("location", "").lower()
            if "challenge" in loc or "checkpoint" in loc:
                raise ProviderError(
                    ProviderErrorCode.CHECKPOINT_REQUIRED,
                    "Instagram requires checkpoint verification on this burner account.",
                    provider=self.name,
                    retryable=False,
                )
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Burner session rejected (redirected to login). Please log in again.",
                provider=self.name,
                retryable=False,
            )

        username: str | None = None
        if status_code == 200 and body.lstrip().startswith("{"):
            try:
                data = json.loads(body)
                if data.get("require_login") or data.get("message") == "login_required":
                    raise ProviderError(
                        ProviderErrorCode.AUTH_FAILED,
                        "Instagram returned login_required during session validation.",
                        provider=self.name,
                        retryable=False,
                    )
                if data.get("challenge") or data.get("checkpoint_url"):
                    raise ProviderError(
                        ProviderErrorCode.CHECKPOINT_REQUIRED,
                        "Instagram checkpoint required on this burner account.",
                        provider=self.name,
                        retryable=False,
                    )
                form = data.get("form_data")
                if isinstance(form, dict) and isinstance(form.get("username"), str):
                    username = form["username"].strip().lstrip("@").lower() or None
            except json.JSONDecodeError:
                pass

        if not username:
            edit_code, edit_body, _, edit_url = await self._http_get(
                "https://www.instagram.com/accounts/edit/",
                cookies=cookies,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
            )
            if "/accounts/login" in edit_url:
                raise ProviderError(
                    ProviderErrorCode.AUTH_FAILED,
                    "Burner session redirected to login. Please log in again.",
                    provider=self.name,
                    retryable=False,
                )
            if edit_code == 200:
                m_user = re.search(r'"username":"([A-Za-z0-9._]+)"', edit_body)
                if m_user:
                    username = m_user.group(1).lower()

        # 2) Confirm authenticated Reel play_count access works on a known public reel
        reel_res = await self._fetch_via_http("Chunk8-jurw", "https://www.instagram.com/reel/Chunk8-jurw/")
        if reel_res.views <= 0:
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Session cookies did not return Reel play counts.",
                provider=self.name,
                retryable=False,
            )

        meta = {
            "validated": True,
            "username": username,
            "ds_user_id": cookies.get("ds_user_id"),
            "validated_at": datetime.now(UTC).isoformat(),
        }
        self.secrets.set_json(KEY_IG_SESSION_META, meta)
        return self.get_session_status()

    def _run_interactive_login_sync(self, timeout_sec: int = 300) -> list[dict[str, Any]]:
        """Launch headed browser for one-time burner login, capture cookies, never touch password."""
        try:
            from playwright.sync_api import sync_playwright

            profile_dir = Path(tempfile.mkdtemp(prefix="ct_ig_login_"))
            try:
                with sync_playwright() as p:
                    context = p.chromium.launch_persistent_context(
                        str(profile_dir),
                        headless=False,
                        viewport={"width": 480, "height": 740},
                        args=["--disable-blink-features=AutomationControlled"],
                    )
                    page = context.pages[0] if context.pages else context.new_page()
                    page.goto("https://www.instagram.com/accounts/login/", wait_until="domcontentloaded")
                    deadline = time.monotonic() + timeout_sec
                    captured: list[dict[str, Any]] = []
                    while time.monotonic() < deadline:
                        if not context.pages:
                            break
                        cookies = context.cookies(["https://www.instagram.com"])
                        if any(c.get("name") == "sessionid" and c.get("value") for c in cookies) and any(
                            c.get("name") == "ds_user_id" and c.get("value") for c in cookies
                        ):
                            time.sleep(1.5)
                            captured = _slim_cookies([dict(c) for c in context.cookies(["https://www.instagram.com"])])
                            break
                        time.sleep(1.0)
                    context.close()
                if not captured:
                    raise ProviderError(
                        ProviderErrorCode.AUTH_FAILED,
                        "Login window closed or timed out before a burner session was detected.",
                        provider=self.name,
                        retryable=False,
                    )
                self.secrets.set_json(KEY_IG_SESSION_COOKIES, captured)
                return captured
            finally:
                shutil.rmtree(profile_dir, ignore_errors=True)
        except ImportError:
            pass

        # Fallback for packaged app (no Playwright): launch system Microsoft Edge with CDP
        edge_exe = _find_edge_executable()
        if edge_exe is None:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                "Neither Playwright nor Microsoft Edge was found to open the login window.",
                provider=self.name,
                retryable=False,
            )

        import websockets.sync.client as ws_sync

        port = _pick_free_port()
        profile_dir = Path(tempfile.mkdtemp(prefix="ct_edge_login_"))
        proc = subprocess.Popen(
            [
                str(edge_exe),
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--new-window",
                "--window-size=480,740",
                "https://www.instagram.com/accounts/login/",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        ws_url: str | None = None
        try:
            deadline = time.monotonic() + timeout_sec
            captured_edge: list[dict[str, Any]] = []
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                if ws_url is None:
                    try:
                        resp = httpx.get(f"http://127.0.0.1:{port}/json/version", timeout=2.0)
                        if resp.status_code == 200:
                            ws_url = resp.json().get("webSocketDebuggerUrl")
                    except Exception:
                        pass
                if ws_url:
                    try:
                        with ws_sync.connect(ws_url, open_timeout=2.0) as ws:
                            ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
                            data = json.loads(ws.recv(timeout=2.0))
                            ig_cookies = _slim_cookies(data.get("result", {}).get("cookies", []))
                            names = {c["name"]: c["value"] for c in ig_cookies}
                            if names.get("sessionid") and names.get("ds_user_id"):
                                time.sleep(1.5)
                                ws.send(json.dumps({"id": 2, "method": "Storage.getCookies"}))
                                data2 = json.loads(ws.recv(timeout=2.0))
                                captured_edge = _slim_cookies(data2.get("result", {}).get("cookies", []))
                                break
                    except Exception as exc:
                        logger.debug("Edge CDP cookie poll note: %s", exc)
                time.sleep(1.0)

            if not captured_edge:
                raise ProviderError(
                    ProviderErrorCode.AUTH_FAILED,
                    "Edge login window closed or timed out before sessionid cookie was captured.",
                    provider=self.name,
                    retryable=False,
                )
            self.secrets.set_json(KEY_IG_SESSION_COOKIES, captured_edge)
            return captured_edge
        finally:
            if ws_url:
                try:
                    with ws_sync.connect(ws_url, open_timeout=1.5) as ws:
                        ws.send(json.dumps({"id": 99, "method": "Browser.close"}))
                except Exception:
                    pass
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            shutil.rmtree(profile_dir, ignore_errors=True)

    async def interactive_login(self, timeout_sec: int = 300) -> dict[str, Any]:
        """Run interactive burner login helper, store cookies, and immediately validate live session."""
        await asyncio.to_thread(self._run_interactive_login_sync, timeout_sec)
        return await self.validate_session()

    def _build_cookie_jar(self) -> tuple[dict[str, str], str]:
        raw = self.secrets.get_json(KEY_IG_SESSION_COOKIES)
        if not isinstance(raw, list):
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Burner Instagram account is not logged in. Connect a burner account in Settings.",
                provider=self.name,
                retryable=False,
            )
        cookie_map: dict[str, str] = {}
        for c in raw:
            if isinstance(c, dict) and c.get("name") and c.get("value"):
                cookie_map[str(c["name"])] = str(c["value"])
        if not cookie_map.get("sessionid"):
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Burner session missing sessionid cookie. Please re-login in Settings.",
                provider=self.name,
                retryable=False,
            )
        return cookie_map, cookie_map.get("csrftoken", "")

    async def _fetch_via_http(self, shortcode: str, canonical_url: str) -> ReelFetchResult:
        cookies, csrf = self._build_cookie_jar()
        media_id = str(shortcode_to_media_id(shortcode))
        headers = self._build_headers(csrf, referer=canonical_url)

        api_url = f"https://www.instagram.com/api/v1/media/{media_id}/info/"
        status_code, body, resp_headers, final_url = await self._http_get(
            api_url,
            cookies=cookies,
            headers=headers,
            follow_redirects=False,
        )

        if status_code == 429:
            raise ProviderError(
                ProviderErrorCode.RATE_LIMITED,
                "Instagram returned HTTP 429 Too Many Requests.",
                provider=self.name,
            )
        if status_code in (301, 302, 303, 307, 308):
            loc = resp_headers.get("location", "").lower()
            if "challenge" in loc or "checkpoint" in loc:
                raise ProviderError(
                    ProviderErrorCode.CHECKPOINT_REQUIRED,
                    "Instagram requires a checkpoint/challenge verification on the burner account.",
                    provider=self.name,
                    retryable=False,
                )
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Instagram redirected to login; burner session expired.",
                provider=self.name,
                retryable=False,
            )
        if status_code == 404:
            raise ProviderError(
                ProviderErrorCode.NOT_FOUND,
                "Reel not found or deleted (HTTP 404).",
                provider=self.name,
                retryable=False,
            )
        if status_code in (401, 403):
            body_lower = body.lower()
            if "checkpoint" in body_lower or "challenge" in body_lower:
                raise ProviderError(
                    ProviderErrorCode.CHECKPOINT_REQUIRED,
                    "Instagram checkpoint required on burner account.",
                    provider=self.name,
                    retryable=False,
                )
            if "private" in body_lower:
                raise ProviderError(
                    ProviderErrorCode.PRIVATE_ACCOUNT,
                    "Reel belongs to a private account.",
                    provider=self.name,
                    retryable=False,
                )
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                f"Burner session rejected (HTTP {status_code}). Re-login required.",
                provider=self.name,
                retryable=False,
            )
        if status_code == 400:
            body_lower = body.lower()
            if "challenge" in body_lower or "checkpoint" in body_lower:
                raise ProviderError(
                    ProviderErrorCode.CHECKPOINT_REQUIRED,
                    "Instagram checkpoint required on burner account.",
                    provider=self.name,
                    retryable=False,
                )
            if "login" in body_lower or "require_login" in body_lower:
                raise ProviderError(
                    ProviderErrorCode.AUTH_FAILED,
                    "Instagram login required on burner session.",
                    provider=self.name,
                    retryable=False,
                )
            if "private" in body_lower:
                raise ProviderError(
                    ProviderErrorCode.PRIVATE_ACCOUNT,
                    "Reel belongs to a private account.",
                    provider=self.name,
                    retryable=False,
                )
            if "not found" in body_lower or "unavailable" in body_lower or "deleted" in body_lower:
                raise ProviderError(
                    ProviderErrorCode.NOT_FOUND,
                    "Reel not found or unavailable on Instagram.",
                    provider=self.name,
                    retryable=False,
                )
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                "Instagram API returned HTTP 400 for this reel.",
                provider=self.name,
                retryable=False,
            )
        if status_code >= 400:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                f"Instagram API returned HTTP {status_code}.",
                provider=self.name,
            )

        data: dict[str, Any] | None = None
        if body.lstrip().startswith("{"):
            try:
                parsed_json = json.loads(body)
                if isinstance(parsed_json, dict):
                    data = parsed_json
            except ValueError:
                data = None

        if isinstance(data, dict):
            if data.get("challenge") or data.get("checkpoint_url") or data.get("message") == "checkpoint_required":
                raise ProviderError(
                    ProviderErrorCode.CHECKPOINT_REQUIRED,
                    "Instagram checkpoint_required on burner session.",
                    provider=self.name,
                    retryable=False,
                )
            if data.get("require_login") or data.get("message") == "login_required":
                raise ProviderError(
                    ProviderErrorCode.AUTH_FAILED,
                    "Instagram login_required on burner session.",
                    provider=self.name,
                    retryable=False,
                )
            items = data.get("items")
            if isinstance(items, list) and items and isinstance(items[0], dict):
                parsed = _parse_media_item(items[0], shortcode)
                if parsed is not None:
                    return parsed

        # Secondary HTTP check: logged-in web page data-sjs
        page_status, page_body, _, page_url = await self._http_get(
            canonical_url,
            cookies=cookies,
            headers=headers,
            follow_redirects=True,
        )
        if "/accounts/login" in page_url:
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Reel page redirected to login.",
                provider=self.name,
                retryable=False,
            )
        if page_status == 404:
            raise ProviderError(
                ProviderErrorCode.NOT_FOUND,
                "Reel page returned 404.",
                provider=self.name,
                retryable=False,
            )
        for match in re.findall(r"<script\b[^>]+\bdata-sjs>(\{.+?\})</script>", page_body):
            try:
                blob = json.loads(match)
            except json.JSONDecodeError:
                continue
            found = _deep_find_media_dict(blob)
            if found is not None:
                parsed = _parse_media_item(found, shortcode)
                if parsed is not None:
                    return parsed

        raise ProviderError(
            ProviderErrorCode.PROVIDER_DOWN,
            "HTTP response did not contain Reel view/play count.",
            provider=self.name,
        )

    def _fetch_via_hidden_browser_sync(self, shortcode: str, canonical_url: str) -> ReelFetchResult:
        """Fallback: load reel page in headless Playwright with burner cookies and intercept API/page JSON."""
        cookies_raw, _ = self._build_cookie_jar()
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                "HTTP extraction failed and Playwright browser fallback is not installed.",
                provider=self.name,
            ) from exc

        captured_items: list[dict[str, Any]] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(user_agent=USER_AGENT)
            context.add_cookies(
                [
                    {
                        "name": k,
                        "value": v,
                        "domain": ".instagram.com",
                        "path": "/",
                        "secure": True,
                    }
                    for k, v in cookies_raw.items()
                ]
            )
            page = context.new_page()

            def _on_response(res: Any) -> None:
                try:
                    if "/api/v1/media/" in res.url or "/graphql" in res.url:
                        body = res.json()
                        found = _deep_find_media_dict(body)
                        if found is not None:
                            captured_items.append(found)
                except Exception:
                    pass

            page.on("response", _on_response)
            page.goto(canonical_url, wait_until="networkidle", timeout=25000)
            html = page.content()
            cur_url = page.url
            browser.close()

        if "/accounts/login" in cur_url:
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "Browser fallback redirected to Instagram login.",
                provider=self.name,
                retryable=False,
            )
        if "/challenge" in cur_url:
            raise ProviderError(
                ProviderErrorCode.CHECKPOINT_REQUIRED,
                "Browser fallback hit Instagram checkpoint.",
                provider=self.name,
                retryable=False,
            )

        for item in captured_items:
            parsed = _parse_media_item(item, shortcode)
            if parsed is not None:
                return parsed

        for match in re.findall(r"<script\b[^>]+\bdata-sjs>(\{.+?\})</script>", html):
            try:
                blob = json.loads(match)
            except json.JSONDecodeError:
                continue
            found = _deep_find_media_dict(blob)
            if found is not None:
                parsed = _parse_media_item(found, shortcode)
                if parsed is not None:
                    return parsed

        raise ProviderError(
            ProviderErrorCode.PROVIDER_DOWN,
            "Hidden browser fallback could not find play/view count on Reel page.",
            provider=self.name,
        )

    async def fetch_reel(self, shortcode_or_url: str) -> ReelFetchResult:
        link = normalize_instagram_url(shortcode_or_url)
        try:
            return await self._fetch_via_http(link.shortcode, link.canonical_url)
        except ProviderError as exc:
            if exc.code in (
                ProviderErrorCode.AUTH_FAILED,
                ProviderErrorCode.CHECKPOINT_REQUIRED,
                ProviderErrorCode.RATE_LIMITED,
                ProviderErrorCode.NOT_FOUND,
                ProviderErrorCode.PRIVATE_ACCOUNT,
            ):
                raise
            if importlib.util.find_spec("playwright") is None:
                raise
            logger.info("SessionProvider HTTP fallback to hidden browser for %s: %s", link.shortcode, exc.message)
            return await asyncio.to_thread(
                self._fetch_via_hidden_browser_sync, link.shortcode, link.canonical_url
            )

    async def fetch_profile(self, username: str, *, owner_id: str | None = None) -> ProfileFetchResult:
        """Fetch Instagram profile summary with raw integer counts (never abbreviated text)."""
        clean = username.strip().lstrip("@").lower()
        if not clean or clean.isdigit():
            raise ProviderError(
                ProviderErrorCode.NOT_FOUND,
                "Invalid Instagram username for profile lookup.",
                provider=self.name,
                retryable=False,
            )

        # 1) Try authenticated raw-integer endpoint by owner_id when available
        if owner_id and owner_id.isdigit():
            try:
                cookies, csrf = self._build_cookie_jar()
                headers = self._build_headers(csrf, referer="https://www.instagram.com/")
                info_url = f"https://www.instagram.com/api/v1/users/{owner_id}/info/"
                code_api, body_api, _, _ = await self._http_get(info_url, cookies=cookies, headers=headers)
                if code_api == 200:
                    payload = json.loads(body_api)
                    u = payload.get("user") if isinstance(payload, dict) else None
                    if isinstance(u, dict) and isinstance(u.get("follower_count"), int):
                        resolved_handle = str(u.get("username") or clean).strip().lstrip("@").lower()
                        return ProfileFetchResult(
                            username=resolved_handle,
                            owner_id=str(u.get("pk") or u.get("id") or owner_id),
                            full_name=u.get("full_name") or None,
                            biography=u.get("biography") or None,
                            profile_pic_url=u.get("profile_pic_url") or None,
                            followers_count=int(u["follower_count"]),
                            following_count=int(u["following_count"]) if isinstance(u.get("following_count"), int) else None,
                            posts_count=int(u["media_count"]) if isinstance(u.get("media_count"), int) else None,
                            is_private=bool(u.get("is_private", False)),
                            is_verified=bool(u.get("is_verified", False)),
                            fetched_at=datetime.now(UTC),
                            source_provider=self.name,
                        )
            except ProviderError as exc:
                if exc.code == ProviderErrorCode.RATE_LIMITED:
                    raise
            except Exception:
                pass

        profile_url = f"https://www.instagram.com/{clean}/"
        # 2) Public profile page HTML (accepts exact integers only; rejects abbreviated counts)
        status_code, body, _, final_url = await self._http_get(
            profile_url,
            cookies={},
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
            follow_redirects=True,
        )
        if status_code == 429:
            raise ProviderError(
                ProviderErrorCode.RATE_LIMITED,
                "Instagram rate-limited profile lookup (HTTP 429).",
                provider=self.name,
            )
        if status_code == 404:
            raise ProviderError(
                ProviderErrorCode.NOT_FOUND,
                f"Instagram profile @{clean} not found.",
                provider=self.name,
                retryable=False,
            )
        if "checkpoint_required" in body or "/challenge/" in final_url:
            raise ProviderError(
                ProviderErrorCode.AUTH_FAILED,
                "CHECKPOINT_REQUIRED: Instagram requested verification challenge.",
                provider=self.name,
                retryable=False,
            )
        if status_code == 200 and "/accounts/login" not in final_url:
            parsed = parse_ig_profile_html(body, clean)
            if parsed is not None and parsed.followers_count is not None:
                return parsed

        # Secondary check with burner cookies if anonymous response lacked metrics
        try:
            cookies, csrf = self._build_cookie_jar()
        except ProviderError:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_DOWN,
                f"Could not extract followers/posts for @{clean} from public page.",
                provider=self.name,
            ) from None

        headers = self._build_headers(csrf, referer="https://www.instagram.com/")
        code2, body2, _, url2 = await self._http_get(
            profile_url,
            cookies=cookies,
            headers=headers,
            follow_redirects=True,
        )
        if code2 == 429:
            raise ProviderError(
                ProviderErrorCode.RATE_LIMITED,
                "Instagram rate-limited authenticated profile lookup (HTTP 429).",
                provider=self.name,
            )
        if code2 == 200 and "/accounts/login" not in url2:
            parsed2 = parse_ig_profile_html(body2, clean)
            if parsed2 is not None:
                return parsed2
        raise ProviderError(
            ProviderErrorCode.PROVIDER_DOWN,
            f"Instagram profile lookup returned HTTP {code2} without profile metadata.",
            provider=self.name,
        )
