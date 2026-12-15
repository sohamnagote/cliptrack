"""Secure credential and token storage backed by Windows Credential Locker (DPAPI)."""

from __future__ import annotations

import base64
import json
import logging
import zlib
from typing import Any

import keyring
from keyring.errors import KeyringError

logger = logging.getLogger(__name__)

SERVICE_NAME = "ClipTrack"
# Windows Credential Manager enforces a 2560-byte blob limit (1280 UTF-16 chars).
# Keep every keyring value <= 900 ASCII chars using zlib+base64 and chunking when needed.
_CHUNK_SIZE = 900
_COMPRESSED_PREFIX = "ctz1:"
_CHUNK_MANIFEST_PREFIX = "ctchunks1:"


class SecretsStore:
    """Wrapper around keyring for storing burner session cookies and Graph API secrets."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self.service_name = service_name

    def _clear_chunks(self, key: str) -> None:
        try:
            manifest = keyring.get_password(self.service_name, key)
            if manifest and manifest.startswith(_CHUNK_MANIFEST_PREFIX):
                count = int(manifest[len(_CHUNK_MANIFEST_PREFIX) :])
                for idx in range(count):
                    part_key = f"{key}__part_{idx}"
                    if keyring.get_password(self.service_name, part_key) is not None:
                        keyring.delete_password(self.service_name, part_key)
        except (KeyringError, ValueError) as exc:
            logger.debug("Chunk cleanup note for '%s': %s", key, exc)

    def set_secret(self, key: str, value: str) -> None:
        """Persist a secret string in Windows Credential Locker (auto-compressed & chunked)."""
        try:
            self._clear_chunks(key)
            compressed = _COMPRESSED_PREFIX + base64.urlsafe_b64encode(
                zlib.compress(value.encode("utf-8"), level=9)
            ).decode("ascii")
            payload = compressed if len(compressed) < len(value) else value

            if len(payload) <= _CHUNK_SIZE:
                keyring.set_password(self.service_name, key, payload)
                return

            chunks = [
                payload[i : i + _CHUNK_SIZE] for i in range(0, len(payload), _CHUNK_SIZE)
            ]
            for idx, chunk in enumerate(chunks):
                keyring.set_password(self.service_name, f"{key}__part_{idx}", chunk)
            keyring.set_password(
                self.service_name, key, f"{_CHUNK_MANIFEST_PREFIX}{len(chunks)}"
            )
        except Exception as exc:
            logger.error("Failed to store secret '%s' in keyring: %s", key, exc)
            raise

    def get_secret(self, key: str) -> str | None:
        """Retrieve a secret string from Windows Credential Locker."""
        try:
            raw = keyring.get_password(self.service_name, key)
        except Exception as exc:
            logger.warning("Failed to read secret '%s' from keyring: %s", key, exc)
            return None

        if raw is None:
            return None

        if raw.startswith(_CHUNK_MANIFEST_PREFIX):
            try:
                count = int(raw[len(_CHUNK_MANIFEST_PREFIX) :])
                parts: list[str] = []
                for idx in range(count):
                    part = keyring.get_password(self.service_name, f"{key}__part_{idx}")
                    if part is None:
                        logger.warning("Missing chunk %d for secret '%s'", idx, key)
                        return None
                    parts.append(part)
                raw = "".join(parts)
            except Exception as exc:
                logger.warning("Failed to reassemble chunked secret '%s': %s", key, exc)
                return None

        if raw.startswith(_COMPRESSED_PREFIX):
            try:
                encoded = raw[len(_COMPRESSED_PREFIX) :]
                return zlib.decompress(base64.urlsafe_b64decode(encoded.encode("ascii"))).decode(
                    "utf-8"
                )
            except Exception as exc:
                logger.warning("Failed to decompress secret '%s': %s", key, exc)
                return None

        return raw

    def delete_secret(self, key: str) -> None:
        """Delete a secret (and any chunks) if present."""
        try:
            self._clear_chunks(key)
            existing = keyring.get_password(self.service_name, key)
            if existing is not None:
                keyring.delete_password(self.service_name, key)
        except Exception as exc:
            logger.warning("Failed to delete secret '%s' from keyring: %s", key, exc)

    def set_json(self, key: str, payload: dict[str, Any] | list[Any]) -> None:
        """Serialize JSON payload and store via keyring."""
        self.set_secret(key, json.dumps(payload, separators=(",", ":")))

    def get_json(self, key: str) -> dict[str, Any] | list[Any] | None:
        """Load JSON payload from keyring."""
        raw = self.get_secret(key)
        if not raw:
            return None
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, (dict, list)):
            return parsed
        return None


# Canonical secret keys (never stored in SQLite)
KEY_IG_SESSION_COOKIES = "ig_burner_session_cookies"
KEY_IG_SESSION_META = "ig_burner_session_meta"
KEY_META_APP_ID = "meta_app_id"
KEY_META_APP_SECRET = "meta_app_secret"


def clipper_graph_token_key(clipper_id: int) -> str:
    """Keyring entry name for a clipper's Instagram Graph API token bundle."""
    return f"clipper_graph_token_{clipper_id}"
