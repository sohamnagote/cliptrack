"""Standalone entrypoint for ClipTrack desktop application (source & PyInstaller)."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

if not getattr(sys, "frozen", False):
    backend_dir = Path(__file__).resolve().parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))


def _run_selftest() -> int:
    """Headless smoke test: run Alembic migrations on a temp DB, hit /api/health, check updater."""
    from cliptrack.api.app import create_app
    from cliptrack.config import AppConfig
    from cliptrack.updater import UpdateEngine, parse_semver
    from cliptrack.version import read_app_version
    from fastapi.testclient import TestClient

    ver = read_app_version()
    parse_semver(ver)

    with tempfile.TemporaryDirectory(prefix="cliptrack_selftest_") as td:
        cfg = AppConfig(
            data_dir=Path(td),
            launch_token="selftest-token",
            dev_mode=True,
        )
        app = create_app(config=cfg, start_scheduler=False)
        client = TestClient(app)
        resp = client.get("/api/health", headers={"X-ClipTrack-Token": "selftest-token"})
        if resp.status_code != 200:
            print(f"SELFTEST FAILED: /api/health returned {resp.status_code}: {resp.text}")
            return 1
        v_resp = client.get("/api/version", headers={"X-ClipTrack-Token": "selftest-token"})
        if v_resp.status_code != 200 or v_resp.json().get("version") != ver:
            print(f"SELFTEST FAILED: /api/version mismatch: {v_resp.status_code} {v_resp.text}")
            return 1
        if not isinstance(app.state.runtime.updater, UpdateEngine):
            print("SELFTEST FAILED: updater module not initialized")
            return 1
        app.state.runtime.db.close()

    print(f"SELFTEST OK: ClipTrack {ver}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--post-update", action="store_true")
    parser.add_argument("--updated-to", default="")
    parser.add_argument("--update-failed", default="")
    args, _unknown = parser.parse_known_args(argv)

    if args.dev:
        os.environ["CLIPTRACK_DEV"] = "1"
    if args.selftest:
        return _run_selftest()
    if args.post_update:
        os.environ["CLIPTRACK_UPDATED_TO"] = args.updated_to or ""
    if args.update_failed:
        os.environ["CLIPTRACK_UPDATE_FAILED_CODE"] = args.update_failed

    from cliptrack.desktop.app import launch_desktop

    return launch_desktop()


if __name__ == "__main__":
    raise SystemExit(main())
