"""Generate an Ed25519 keypair for signing ClipTrack update manifests.

Writes ONLY the public key into backend/cliptrack/updater/keys.py.
Prints the base64 private key ONCE — store it in GitHub Actions secret
UPDATE_SIGNING_KEY and keep an offline backup.
"""

from __future__ import annotations

import argparse
import base64
import re
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

KEYS_FILE = Path(__file__).resolve().parents[1] / "backend" / "cliptrack" / "updater" / "keys.py"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Ed25519 release signing keypair.")
    parser.add_argument("--slot", choices=["key-1", "key-2"], default="key-1")
    args = parser.parse_args()

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_b64 = base64.b64encode(
        priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    ).decode("ascii")
    pub_b64 = base64.b64encode(
        pub.public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")

    text = KEYS_FILE.read_text(encoding="utf-8")
    pattern = rf'("{re.escape(args.slot)}":\s*")[^"]*(")'
    new_text, count = re.subn(pattern, rf'\1{pub_b64}\2', text, count=1)
    if count != 1:
        raise SystemExit(f"Could not find slot {args.slot!r} in {KEYS_FILE}")
    KEYS_FILE.write_text(new_text, encoding="utf-8")

    print(f"Updated public key slot {args.slot!r} in {KEYS_FILE}")
    print(f"Public key ({args.slot}): {pub_b64}")
    print("")
    print("=== SAVE THIS PRIVATE KEY NOW (SHOWN ONCE, NEVER COMMIT IT) ===")
    print(f"UPDATE_SIGNING_KEY={priv_b64}")
    print("===============================================================")
    print("If you lose this key, existing installs cannot verify future updates")
    print("without a manual reinstall. Keep an offline encrypted backup.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
