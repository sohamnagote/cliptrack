"""Tests for Instagram URL normalization, shortcode extraction, and media ID conversion."""

from __future__ import annotations

import pytest
from cliptrack.core.urls import (
    media_id_to_shortcode,
    normalize_instagram_url,
    shortcode_to_media_id,
)


@pytest.mark.parametrize(
    ("raw", "expected_code", "expected_kind"),
    [
        ("https://www.instagram.com/reel/Chunk8-jurw/", "Chunk8-jurw", "reel"),
        ("https://instagram.com/reels/Cop84x6u7CP?igsh=MzRlODBiNWFlZA==", "Cop84x6u7CP", "reel"),
        ("http://m.instagram.com/p/aye83DjauH/?utm_source=ig_web_copy_link", "aye83DjauH", "p"),
        ("https://www.instagram.com/tv/BkfuX9UB-eK", "BkfuX9UB-eK", "tv"),
        ("https://www.instagram.com/marvelskies.fc/reel/CWqAgUZgCku/?foo=bar", "CWqAgUZgCku", "reel"),
        ("https://l.instagram.com/reel/ABC_123-xyZ/", "ABC_123-xyZ", "reel"),
        ("instagram.com/reel/ShortCode99/", "ShortCode99", "reel"),
        ("Chunk8-jurw", "Chunk8-jurw", "reel"),
    ],
)
def test_normalize_instagram_url_valid(raw: str, expected_code: str, expected_kind: str) -> None:
    res = normalize_instagram_url(raw)
    assert res.shortcode == expected_code
    assert res.kind == expected_kind
    assert res.canonical_url == f"https://www.instagram.com/{expected_kind}/{expected_code}/"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "https://tiktok.com/@user/video/123",
        "https://www.instagram.com/explore/tags/fun/",
        "https://www.instagram.com/reel/",
        "not a url with spaces",
    ],
)
def test_normalize_instagram_url_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        normalize_instagram_url(bad)


def test_shortcode_media_id_roundtrip() -> None:
    shortcode = "Chunk8-jurw"
    pk = shortcode_to_media_id(shortcode)
    assert pk == 2913440072144448240
    assert media_id_to_shortcode(pk) == shortcode
