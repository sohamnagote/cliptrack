"""Tests for SecretsStore compression, chunking (>2560 byte CredWrite safety), and cookie slimming."""

from __future__ import annotations

import json

from cliptrack.providers.session_provider import _slim_cookies
from cliptrack.secrets_store import SecretsStore


def test_secrets_store_handles_large_cookie_payload_via_real_keyring() -> None:
    store = SecretsStore(service_name="ClipTrackUnitTest")
    key = "test_large_cookies"
    # Build >3500-byte payload that would overflow Windows CredWrite's 2560-byte limit without compression/chunking
    big_cookies = [
        {
            "name": f"cookie_{i}",
            "value": f"val_{i}_" + ("x" * 180),
            "domain": ".instagram.com",
            "path": "/",
            "secure": True,
            "httpOnly": True,
        }
        for i in range(18)
    ]
    assert len(json.dumps(big_cookies)) > 3500

    try:
        store.set_json(key, big_cookies)
        loaded = store.get_json(key)
        assert loaded == big_cookies
    finally:
        store.delete_secret(key)
        assert store.get_json(key) is None


def test_slim_cookies_filters_to_essential_instagram_fields() -> None:
    raw = [
        {
            "name": "sessionid",
            "value": "abc123",
            "domain": ".instagram.com",
            "path": "/",
            "expires": 1800000000.5,
            "secure": True,
            "httpOnly": True,
            "partitionKey": {"topLevelSite": "https://instagram.com"},
            "sameSite": "None",
            "priority": "High",
        },
        {
            "name": "other",
            "value": "ignored",
            "domain": ".example.com",
        },
    ]
    slim = _slim_cookies(raw)
    assert len(slim) == 1
    assert slim[0] == {
        "name": "sessionid",
        "value": "abc123",
        "domain": ".instagram.com",
        "path": "/",
        "secure": True,
        "httpOnly": True,
        "expires": 1800000000,
    }
