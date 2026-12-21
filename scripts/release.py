"""Cut a new ClipTrack SemVer release tag (triggers GitHub Actions release.yml).

Usage:
  python scripts/release.py 1.0.5
  python scripts/release.py 1.0.5 --notes-file notes.md
  python scripts/release.py 1.0.5 --dry-run
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from cliptrack.updater.semver import compare_semver, parse_semver  # noqa: E402


def _git(*args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=check,
    )
    return proc.stdout.strip()


def _latest_tag() -> str | None:
    tags = [t.strip() for t in _git("tag", "--list", "v*").splitlines() if t.strip()]
    valid: list[str] = []
    for t in tags:
        try:
            parse_semver(t)
            valid.append(t)
        except ValueError:
            continue
    if not valid:
        return None
    valid.sort(key=lambda t: parse_semver(t))
    return valid[-1]


def _build_notes(last_tag: str | None) -> str:
    rng = f"{last_tag}..HEAD" if last_tag else "HEAD"
    log = _git("log", rng, "--pretty=format:- %s")
    return log or "- Maintenance release."


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare, tag, and push a ClipTrack release.")
    parser.add_argument("version", help="New SemVer version (e.g. 1.0.5)")
    parser.add_argument("--notes-file", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    new_ver = str(parse_semver(args.version))
    status = _git("status", "--porcelain")
    if status and not args.dry_run:
        print("ERROR: Working tree is not clean. Commit or stash changes first.")
        return 1

    last_tag = _latest_tag()
    if last_tag and compare_semver(new_ver, last_tag) <= 0:
        print(f"ERROR: New version {new_ver} must be greater than latest tag {last_tag}.")
        return 1

    notes = (
        args.notes_file.read_text(encoding="utf-8").strip()
        if args.notes_file is not None
        else _build_notes(last_tag)
    )
    date_str = datetime.now(UTC).strftime("%Y-%m-%d")
    entry = f"## v{new_ver} ({date_str})\n\n{notes}\n\n"

    print(f"Release version: {new_ver} (previous: {last_tag or 'none'})")
    print(f"Release notes:\n{notes}\n")

    if args.dry_run:
        print("Dry run complete — no files written, no tests run, no git tag pushed.")
        return 0

    # Run tests locally before committing/tagging.
    print("Running backend pytest...")
    subprocess.run([sys.executable, "-m", "pytest", "tests", "-q"], cwd=ROOT, check=True)
    print("Running frontend vitest...")
    subprocess.run(["npm.cmd", "test", "--", "--run"], cwd=ROOT / "frontend", check=True)

    (ROOT / "VERSION").write_text(f"{new_ver}\n", encoding="utf-8")
    cl_path = ROOT / "CHANGELOG.md"
    existing = cl_path.read_text(encoding="utf-8") if cl_path.is_file() else "# Changelog\n\n"
    if existing.startswith("# Changelog"):
        head, _, rest = existing.partition("\n")
        cl_path.write_text(f"{head}\n\n{entry}{rest.lstrip()}", encoding="utf-8")
    else:
        cl_path.write_text(f"# Changelog\n\n{entry}{existing}", encoding="utf-8")

    _git("add", "VERSION", "CHANGELOG.md")
    _git("commit", "-m", f"chore(release): v{new_ver}")
    _git("tag", f"v{new_ver}")
    _git("push", "origin", "HEAD")
    _git("push", "origin", f"v{new_ver}")
    print(f"Pushed tag v{new_ver}. GitHub Actions will build, sign, and publish it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
