"""ClipTrack forced auto-update engine."""

from __future__ import annotations

from cliptrack.updater.engine import UpdateEngine, UpdatePolicyState, UpdateStatus
from cliptrack.updater.manifest import (
    ManifestError,
    ManifestInstaller,
    UpdateManifest,
    verify_and_parse_manifest,
)
from cliptrack.updater.semver import SemVer, compare_semver, parse_semver

__all__ = [
    "ManifestError",
    "ManifestInstaller",
    "SemVer",
    "UpdateEngine",
    "UpdateManifest",
    "UpdatePolicyState",
    "UpdateStatus",
    "compare_semver",
    "parse_semver",
    "verify_and_parse_manifest",
]
