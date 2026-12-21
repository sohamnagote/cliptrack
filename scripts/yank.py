"""Emergency yank script: add a version to revoked_versions in update.json and re-sign it."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from cliptrack.updater.manifest import sign_manifest_bytes  # noqa: E402
from cliptrack.updater.semver import parse_semver  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Revoke a bad ClipTrack release in update.json.")
    parser.add_argument("version", help="Version to add to revoked_versions (e.g. 1.0.5)")
    parser.add_argument("--manifest", type=Path, required=True, help="Path to current update.json")
    parser.add_argument("--out-sig", type=Path, default=None, help="Output signature path")
    args = parser.parse_args()

    bad_ver = str(parse_semver(args.version))
    priv_key = os.environ.get("UPDATE_SIGNING_KEY", "").strip()
    if not priv_key:
        print("ERROR: Set UPDATE_SIGNING_KEY environment variable with the Ed25519 private key.")
        return 1

    data = json.loads(args.manifest.read_text(encoding="utf-8"))
    revoked = list(data.get("revoked_versions") or [])
    if bad_ver not in revoked:
        revoked.append(bad_ver)
    data["revoked_versions"] = revoked

    raw = json.dumps(data, indent=2, sort_keys=True).encode("utf-8")
    sig = sign_manifest_bytes(raw, priv_key)

    args.manifest.write_bytes(raw)
    sig_path = args.out_sig or args.manifest.with_suffix(args.manifest.suffix + ".sig")
    sig_path.write_text(sig + "\n", encoding="utf-8")

    print(f"Revoked {bad_ver} in {args.manifest} and wrote detached signature to {sig_path}.")
    print("Commit and push both files to the gh-pages branch of cliptrack-releases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
