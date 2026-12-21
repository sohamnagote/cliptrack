"""Embedded Ed25519 public keys for verifying signed update manifests.

Supports TWO key slots (primary + rotation backup) so signing keys can be rotated
without stranding installed copies. Never embed or commit private keys here.
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Base64-encoded raw 32-byte Ed25519 public keys keyed by key_id.
# Run `python scripts/gen_keys.py` to generate and populate your release key.
EMBEDDED_PUBLIC_KEYS: dict[str, str] = {
    "key-1": "",
    "key-2": "",
}


def load_public_key(key_id: str, override_keys: dict[str, str] | None = None) -> Ed25519PublicKey | None:
    """Return the Ed25519PublicKey for the given key_id, or None if unknown/empty."""
    registry = override_keys if override_keys is not None else EMBEDDED_PUBLIC_KEYS
    b64 = registry.get(key_id, "").strip()
    if not b64:
        return None
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception:
        return None
    if len(raw) != 32:
        return None
    return Ed25519PublicKey.from_public_bytes(raw)
