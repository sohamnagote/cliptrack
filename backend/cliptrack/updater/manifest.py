"""Signed update manifest schema and Ed25519 verification."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from cliptrack.updater.keys import load_public_key
from cliptrack.updater.semver import parse_semver

ALLOWED_UPDATE_HOSTS: frozenset[str] = frozenset(
    {
        "sohamnagote.github.io",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)


class ManifestError(ValueError):
    """Raised when an update manifest fails signature, schema, or security validation."""


@dataclass(frozen=True, slots=True)
class ManifestInstaller:
    url: str
    filename: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class UpdateManifest:
    schema_version: int
    key_id: str
    version: str
    min_supported_version: str
    mandatory: bool
    revoked_versions: tuple[str, ...]
    published_at: datetime
    notes_markdown: str
    installer: ManifestInstaller


def validate_update_url(url: str, *, allow_insecure_dev: bool = False) -> str:
    """Enforce HTTPS-only and allow-listed hosts (relaxed only in explicit dev mode)."""
    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if not host:
        raise ManifestError(f"Update URL has no host: {url!r}")
    if allow_insecure_dev:
        if scheme not in ("http", "https"):
            raise ManifestError(f"Unsupported URL scheme in dev mode: {scheme!r}")
        return url.strip()
    if scheme != "https":
        raise ManifestError(f"Insecure update URL rejected (HTTPS required): {url!r}")
    if host not in ALLOWED_UPDATE_HOSTS:
        raise ManifestError(f"Update URL host is not allow-listed: {host!r}")
    return url.strip()


def sign_manifest_bytes(raw_bytes: bytes, private_key_b64: str) -> str:
    """Sign exact manifest bytes with a base64 raw 32-byte Ed25519 private key."""
    raw_priv = base64.b64decode(private_key_b64.strip(), validate=True)
    if len(raw_priv) != 32:
        raise ValueError("Ed25519 private key must decode to 32 raw bytes.")
    key = Ed25519PrivateKey.from_private_bytes(raw_priv)
    sig = key.sign(raw_bytes)
    return base64.b64encode(sig).decode("ascii")


def _extract_sig_bytes(sig_raw: bytes | str) -> bytes:
    if isinstance(sig_raw, bytes):
        text = sig_raw.decode("utf-8", errors="strict").strip()
    else:
        text = sig_raw.strip()
    try:
        decoded = base64.b64decode(text, validate=True)
    except Exception as exc:
        raise ManifestError("Manifest signature is not valid base64.") from exc
    if len(decoded) != 64:
        raise ManifestError("Ed25519 signature must be 64 bytes.")
    return decoded


def verify_and_parse_manifest(
    raw_bytes: bytes,
    sig_raw: bytes | str,
    *,
    override_keys: dict[str, str] | None = None,
    allow_insecure_dev: bool = False,
) -> UpdateManifest:
    """Verify Ed25519 detached signature BEFORE trusting/parsing manifest fields."""
    sig_bytes = _extract_sig_bytes(sig_raw)

    # First read ONLY key_id so we can look up the public key slot.
    try:
        preview = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise ManifestError(f"Manifest JSON is malformed: {exc}") from exc
    if not isinstance(preview, dict):
        raise ManifestError("Manifest root must be a JSON object.")

    key_id = preview.get("key_id")
    if not isinstance(key_id, str) or not key_id.strip():
        raise ManifestError("Manifest is missing key_id.")

    pub = load_public_key(key_id.strip(), override_keys=override_keys)
    if pub is None:
        raise ManifestError(f"Unknown or unconfigured signing key_id: {key_id!r}")

    try:
        pub.verify(sig_bytes, raw_bytes)
    except InvalidSignature as exc:
        raise ManifestError("Manifest signature verification failed (invalid or tampered).") from exc

    # Signature verified — now strictly validate all fields.
    return _parse_verified_dict(preview, allow_insecure_dev=allow_insecure_dev)


def _parse_verified_dict(data: dict[str, Any], *, allow_insecure_dev: bool) -> UpdateManifest:
    schema_version = data.get("schema_version")
    if schema_version != 1:
        raise ManifestError(f"Unsupported manifest schema_version: {schema_version!r}")

    key_id = str(data["key_id"]).strip()
    version = str(data.get("version") or "").strip()
    min_supported = str(data.get("min_supported_version") or "").strip()
    parse_semver(version)
    parse_semver(min_supported)

    mandatory = bool(data.get("mandatory", True))
    revoked_raw = data.get("revoked_versions", [])
    if not isinstance(revoked_raw, list):
        raise ManifestError("revoked_versions must be a list.")
    revoked_versions = tuple(str(v).strip() for v in revoked_raw if str(v).strip())
    for rv in revoked_versions:
        parse_semver(rv)

    pub_str = str(data.get("published_at") or "").strip()
    if not pub_str:
        raise ManifestError("published_at is required.")
    try:
        published_at = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ManifestError(f"Invalid published_at timestamp: {pub_str!r}") from exc

    notes_markdown = str(data.get("notes_markdown") or "")
    inst = data.get("installer")
    if not isinstance(inst, dict):
        raise ManifestError("installer object is required.")

    url = validate_update_url(str(inst.get("url") or ""), allow_insecure_dev=allow_insecure_dev)
    filename = str(inst.get("filename") or "").strip()
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise ManifestError(f"Invalid installer filename: {filename!r}")
    size_bytes = inst.get("size_bytes")
    if not isinstance(size_bytes, int) or size_bytes <= 0:
        raise ManifestError("installer.size_bytes must be a positive integer.")
    sha256 = str(inst.get("sha256") or "").strip().lower()
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise ManifestError("installer.sha256 must be a 64-character lowercase hex digest.")

    return UpdateManifest(
        schema_version=schema_version,
        key_id=key_id,
        version=version,
        min_supported_version=min_supported,
        mandatory=mandatory,
        revoked_versions=revoked_versions,
        published_at=published_at,
        notes_markdown=notes_markdown,
        installer=ManifestInstaller(
            url=url,
            filename=filename,
            size_bytes=size_bytes,
            sha256=sha256,
        ),
    )
