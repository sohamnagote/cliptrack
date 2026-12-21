"""Strict SemVer 2.0 parsing and comparison (including prerelease tags)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

_SEMVER_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


@total_ordering
@dataclass(frozen=True, slots=True)
class SemVer:
    """Parsed SemVer 2.0 version."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()
    build: str = ""

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            base += f"-{'.'.join(self.prerelease)}"
        if self.build:
            base += f"+{self.build}"
        return base

    def _compare_prerelease(self, other: SemVer) -> int:
        if not self.prerelease and not other.prerelease:
            return 0
        if not self.prerelease:
            return 1  # release > prerelease
        if not other.prerelease:
            return -1
        for a, b in zip(self.prerelease, other.prerelease, strict=False):
            if a == b:
                continue
            a_num = a.isdigit()
            b_num = b.isdigit()
            if a_num and b_num:
                return -1 if int(a) < int(b) else 1
            if a_num:
                return -1  # numeric < alphanumeric
            if b_num:
                return 1
            return -1 if a < b else 1
        if len(self.prerelease) == len(other.prerelease):
            return 0
        return -1 if len(self.prerelease) < len(other.prerelease) else 1

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return (
            self.major == other.major
            and self.minor == other.minor
            and self.patch == other.patch
            and self.prerelease == other.prerelease
        )

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        core_self = (self.major, self.minor, self.patch)
        core_other = (other.major, other.minor, other.patch)
        if core_self != core_other:
            return core_self < core_other
        return self._compare_prerelease(other) < 0


def parse_semver(raw: str) -> SemVer:
    """Parse a SemVer string (with optional leading 'v'). Raises ValueError on invalid input."""
    cleaned = raw.strip()
    match = _SEMVER_RE.match(cleaned)
    if not match:
        raise ValueError(f"Invalid SemVer version: {raw!r}")
    pre_raw = match.group("prerelease")
    prerelease = tuple(pre_raw.split(".")) if pre_raw else ()
    for ident in prerelease:
        if ident.isdigit() and len(ident) > 1 and ident.startswith("0"):
            raise ValueError(f"Invalid SemVer prerelease identifier with leading zero: {raw!r}")
    return SemVer(
        major=int(match.group("major")),
        minor=int(match.group("minor")),
        patch=int(match.group("patch")),
        prerelease=prerelease,
        build=match.group("build") or "",
    )


def compare_semver(left: str, right: str) -> int:
    """Return -1 if left < right, 0 if equal, 1 if left > right."""
    lv = parse_semver(left)
    rv = parse_semver(right)
    if lv < rv:
        return -1
    if lv > rv:
        return 1
    return 0
