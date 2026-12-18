"""Instagram URL normalization, shortcode extraction, and media ID conversion."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

_ENCODING_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_VALID_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com",
    "l.instagram.com",
    "instagr.am",
    "www.instagr.am",
}
_URL_PATH_RE = re.compile(
    r"^/(?:(?P<username>[A-Za-z0-9._]{1,30})/)?(?P<kind>reel|reels|p|tv)/(?P<shortcode>[A-Za-z0-9_-]{5,64})(?:/.*)?$"
)
_BARE_SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{5,64}$")


@dataclass(frozen=True, slots=True)
class NormalizedReelLink:
    """Normalized Instagram reel/post identifier."""

    shortcode: str
    canonical_url: str
    kind: str


def canonical_reel_url(shortcode: str) -> str:
    """Return the clean canonical Instagram Reel URL for a shortcode."""
    clean = shortcode.strip().strip("/")
    if not clean:
        raise ValueError("Empty shortcode.")
    return f"https://www.instagram.com/reel/{clean}/"


def format_reel_links(urls: Sequence[str], fmt: str = "blank_line") -> str:
    """Format canonical reel URLs vertically according to the requested copy format."""
    cleaned = [u.strip() for u in urls if u and u.strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1 and fmt != "numbered":
        return cleaned[0]
    if fmt == "no_gap":
        return "\n".join(cleaned)
    if fmt == "numbered":
        return "\n".join(f"{idx}. {u}" for idx, u in enumerate(cleaned, start=1))
    return "\n\n".join(cleaned)


def normalize_instagram_url(raw: str) -> NormalizedReelLink:
    """Normalize an Instagram reel/post URL or shortcode and extract its unique shortcode.

    Accepts /reel/, /reels/, /p/, /tv/ URLs with optional username prefix, query params,
    trailing slashes, and www/mobile hosts. Raises ValueError on invalid inputs.
    """
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty Instagram URL or shortcode.")

    if "://" not in cleaned and not cleaned.startswith("instagram.com") and not cleaned.startswith("www.instagram.com") and not cleaned.startswith("m.instagram.com"):
        if _BARE_SHORTCODE_RE.match(cleaned):
            return NormalizedReelLink(
                shortcode=cleaned,
                canonical_url=canonical_reel_url(cleaned),
                kind="reel",
            )
        raise ValueError(f"Unrecognized Instagram URL or shortcode: {raw!r}")

    candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if host not in _VALID_HOSTS:
        raise ValueError(f"Unsupported host {host!r}; expected an Instagram URL.")

    match = _URL_PATH_RE.match(parsed.path)
    if not match:
        raise ValueError(f"URL path {parsed.path!r} does not contain a /reel/, /reels/, /p/, or /tv/ shortcode.")

    shortcode = match.group("shortcode")
    kind = match.group("kind")
    canonical_kind = "reel" if kind in ("reel", "reels") else kind
    return NormalizedReelLink(
        shortcode=shortcode,
        canonical_url=f"https://www.instagram.com/{canonical_kind}/{shortcode}/",
        kind=canonical_kind,
    )


def shortcode_to_media_id(shortcode: str) -> int:
    """Convert an Instagram shortcode to its numeric media ID (pk)."""
    code = shortcode[:-28] if len(shortcode) > 28 else shortcode
    media_id = 0
    for ch in code:
        idx = _ENCODING_CHARS.find(ch)
        if idx == -1:
            raise ValueError(f"Invalid character {ch!r} in shortcode {shortcode!r}")
        media_id = media_id * 64 + idx
    return media_id


def media_id_to_shortcode(media_id: int | str) -> str:
    """Convert a numeric Instagram media ID (pk) to a shortcode."""
    pk = int(str(media_id).split("_", 1)[0])
    if pk == 0:
        return _ENCODING_CHARS[0]
    chars: list[str] = []
    while pk > 0:
        pk, rem = divmod(pk, 64)
        chars.append(_ENCODING_CHARS[rem])
    return "".join(reversed(chars))
