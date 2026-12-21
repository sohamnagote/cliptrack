"""Unit, security, and local mock-server tests for ClipTrack forced auto-update."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cliptrack.api.app import UPDATE_LOCK_WHITELIST, create_app
from cliptrack.config import AppConfig
from cliptrack.db import NewerSchemaError, check_schema_not_newer, restore_latest_pre_update_backup
from cliptrack.updater.engine import (
    UpdateEngine,
    UpdatePolicyState,
    create_pre_update_backup,
    evaluate_policy,
)
from cliptrack.updater.manifest import (
    ManifestError,
    sign_manifest_bytes,
    validate_update_url,
    verify_and_parse_manifest,
)
from cliptrack.updater.semver import compare_semver, parse_semver
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from fastapi.testclient import TestClient

from tests.mock_update_server import MockUpdateServer, write_fixture_db


def _gen_keypair() -> tuple[str, str]:
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_b64 = base64.b64encode(priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode("ascii")
    pub_b64 = base64.b64encode(pub.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
    return priv_b64, pub_b64


def test_semver_comparison_and_prereleases() -> None:
    assert compare_semver("1.0.0", "1.0.0") == 0
    assert compare_semver("v1.0.1", "1.0.0") == 1
    assert compare_semver("1.0.0-alpha", "1.0.0") == -1
    assert compare_semver("1.0.0-alpha.1", "1.0.0-alpha.2") == -1
    assert compare_semver("1.0.0-alpha.1", "1.0.0-alpha.beta") == -1
    assert compare_semver("1.0.0+build.1", "1.0.0+build.2") == 0
    assert compare_semver("1.2.0", "1.10.0") == -1
    with pytest.raises(ValueError):
        parse_semver("1.0.0-01")
    with pytest.raises(ValueError):
        parse_semver("not-a-version")


def test_signature_verification_and_second_key_slot() -> None:
    priv1, pub1 = _gen_keypair()
    priv2, pub2 = _gen_keypair()
    keys = {"key-1": pub1, "key-2": pub2}

    manifest_dict = {
        "schema_version": 1,
        "key_id": "key-2",
        "version": "1.2.0",
        "min_supported_version": "1.2.0",
        "mandatory": True,
        "revoked_versions": [],
        "published_at": "2026-12-21T00:00:00Z",
        "notes_markdown": "Key rotation release",
        "installer": {
            "url": "https://github.com/sohamnagote/cliptrack-releases/releases/download/v1.2.0/ClipTrack-Setup-1.2.0.exe",
            "filename": "ClipTrack-Setup-1.2.0.exe",
            "size_bytes": 1234,
            "sha256": "a" * 64,
        },
    }
    raw = json.dumps(manifest_dict).encode("utf-8")
    sig2 = sign_manifest_bytes(raw, priv2)
    parsed = verify_and_parse_manifest(raw, sig2, override_keys=keys)
    assert parsed.version == "1.2.0"
    assert parsed.key_id == "key-2"

    # Wrong key fails
    sig1 = sign_manifest_bytes(raw, priv1)
    with pytest.raises(ManifestError):
        verify_and_parse_manifest(raw, sig1, override_keys=keys)

    # Tampered manifest fails
    with pytest.raises(ManifestError):
        verify_and_parse_manifest(raw.replace(b"1.2.0", b"1.2.1"), sig2, override_keys=keys)


def test_url_allowlist_and_http_downgrade_rejected() -> None:
    assert validate_update_url("https://sohamnagote.github.io/cliptrack-releases/update.json")
    assert validate_update_url("https://github.com/sohamnagote/cliptrack-releases/releases/download/v1/a.exe")
    with pytest.raises(ManifestError):
        validate_update_url("http://sohamnagote.github.io/cliptrack-releases/update.json")
    with pytest.raises(ManifestError):
        validate_update_url("https://evil.example.com/update.json")


def test_policy_state_machine_all_combinations() -> None:
    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    priv, pub = _gen_keypair()
    keys = {"key-1": pub}

    def _make(ver: str, min_sup: str, mandatory: bool = True, revoked: list[str] | None = None):
        raw = json.dumps(
            {
                "schema_version": 1,
                "key_id": "key-1",
                "version": ver,
                "min_supported_version": min_sup,
                "mandatory": mandatory,
                "revoked_versions": revoked or [],
                "published_at": "2026-12-21T00:00:00Z",
                "notes_markdown": "",
                "installer": {
                    "url": "https://github.com/sohamnagote/cliptrack-releases/releases/download/v/a.exe",
                    "filename": "a.exe",
                    "size_bytes": 100,
                    "sha256": "0" * 64,
                },
            }
        ).encode("utf-8")
        return verify_and_parse_manifest(raw, sign_manifest_bytes(raw, priv), override_keys=keys)

    # Up to date
    m = _make("1.0.4", "1.0.4")
    state, _, rev = evaluate_policy(
        current_version="1.0.4", manifest=m, last_success_utc=now, now_utc=now, check_failed=False
    )
    assert state == UpdatePolicyState.UP_TO_DATE and not rev

    # Newer mandatory
    m = _make("1.0.5", "1.0.5", mandatory=True)
    state, _, _ = evaluate_policy(
        current_version="1.0.4", manifest=m, last_success_utc=now, now_utc=now, check_failed=False
    )
    assert state == UpdatePolicyState.UPDATE_REQUIRED

    # Newer optional (still below min_supported? no, min_supported=1.0.4)
    m = _make("1.0.5", "1.0.4", mandatory=False)
    state, _, _ = evaluate_policy(
        current_version="1.0.4", manifest=m, last_success_utc=now, now_utc=now, check_failed=False
    )
    assert state == UpdatePolicyState.UP_TO_DATE

    # Revoked
    m = _make("1.0.4", "1.0.0", revoked=["1.0.4"])
    state, _, rev = evaluate_policy(
        current_version="1.0.4", manifest=m, last_success_utc=now, now_utc=now, check_failed=False
    )
    assert state == UpdatePolicyState.UPDATE_REQUIRED and rev

    # Offline within grace
    state, days_left, _ = evaluate_policy(
        current_version="1.0.4",
        manifest=None,
        last_success_utc=now - timedelta(days=3),
        now_utc=now,
        check_failed=True,
    )
    assert state == UpdatePolicyState.OFFLINE_GRACE and days_left == 4

    # Offline expired
    state, days_left, _ = evaluate_policy(
        current_version="1.0.4",
        manifest=None,
        last_success_utc=now - timedelta(days=7, seconds=1),
        now_utc=now,
        check_failed=True,
    )
    assert state == UpdatePolicyState.OFFLINE_EXPIRED and days_left == 0

    # Clock moved backwards past last_success_utc
    state, days_left, _ = evaluate_policy(
        current_version="1.0.4",
        manifest=None,
        last_success_utc=now + timedelta(hours=1),
        now_utc=now,
        check_failed=False,
    )
    assert state == UpdatePolicyState.OFFLINE_EXPIRED and days_left == 0


def test_mock_server_resume_tamper_and_anti_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    priv, pub = _gen_keypair()
    keys = {"key-1": pub}
    installer_payload = b"MZ" + b"X" * (300 * 1024)

    with MockUpdateServer() as srv:
        monkeypatch.setenv("CLIPTRACK_UPDATE_URL", f"{srv.base_url}/update.json")
        eng = UpdateEngine(
            data_dir=tmp_path / "data",
            backups_dir=tmp_path / "backups",
            logs_dir=tmp_path / "logs",
            db_path=tmp_path / "cliptrack.db",
            current_version="1.0.4",
            dev_mode=True,
            updates_dir=tmp_path / "updates",
            override_keys=keys,
        )

        # 1. Valid mandatory v1.0.5 + Range resume download
        srv.set_release(version="1.0.5", priv_key_b64=priv, installer_bytes=installer_payload)
        st = asyncio.run(eng.check_now(is_startup=True))
        assert st.state == UpdatePolicyState.UPDATE_REQUIRED

        # Seed a partial download (.part) and verify Range resume completes and hashes match
        part = (tmp_path / "updates") / "ClipTrack-Setup-1.0.5.exe.part"
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(installer_payload[:100_000])
        res = asyncio.run(eng.start_update_install(dry_run=True))
        assert res["ok"] is True
        downloaded = Path(res["installer_path"])
        assert hashlib.sha256(downloaded.read_bytes()).hexdigest() == hashlib.sha256(installer_payload).hexdigest()

        # 2. Anti-rollback: older valid v1.0.4 rejected after seeing v1.0.5
        srv.set_release(version="1.0.4", priv_key_b64=priv, installer_bytes=installer_payload)
        st2 = asyncio.run(eng.check_now(is_startup=False))
        assert st2.technical_detail and "Anti-rollback" in st2.technical_detail

        # 3. Tampered manifest rejected
        srv.set_release(
            version="1.0.6",
            priv_key_b64=priv,
            installer_bytes=installer_payload,
            tamper_after_sign=True,
        )
        st3 = asyncio.run(eng.check_now(is_startup=False))
        assert st3.technical_detail and "signature verification failed" in st3.technical_detail.lower()

        # 4. Bad installer hash deletes file and errors
        eng.cleanup_old_installers()
        srv.set_release(
            version="1.0.7",
            priv_key_b64=priv,
            installer_bytes=installer_payload,
            override_sha256="b" * 64,
        )
        asyncio.run(eng.check_now(is_startup=False))
        with pytest.raises(ManifestError, match="SHA-256"):
            asyncio.run(eng.start_update_install(dry_run=True))
        assert not (tmp_path / "updates" / "ClipTrack-Setup-1.0.7.exe.part").exists()


def test_426_middleware_whitelist_blocks_other_routes(tmp_path: Path) -> None:
    cfg = AppConfig(data_dir=tmp_path, resource_root=Path(r"D:\GLINT\ClipTrack"), launch_token="tok")
    app = create_app(config=cfg, start_scheduler=False)
    app.state.runtime.updater.status.state = UpdatePolicyState.UPDATE_REQUIRED

    client = TestClient(app)
    headers = {"X-ClipTrack-Token": "tok"}

    for route in ("/api/dashboard", "/api/reels", "/api/clippers", "/api/campaigns", "/api/settings"):
        r = client.get(route, headers=headers)
        assert r.status_code == 426, f"Expected 426 on {route}, got {r.status_code}"

    for allowed in ("/api/health", "/api/version", "/api/update/status"):
        r = client.get(allowed, headers=headers)
        assert r.status_code == 200, f"Expected 200 on whitelisted {allowed}, got {r.status_code}"
    assert "/api/backup/export" in UPDATE_LOCK_WHITELIST
    assert "/api/app/quit" in UPDATE_LOCK_WHITELIST


def test_pre_update_backup_retention_and_newer_schema_refusal(tmp_path: Path) -> None:
    db_path = tmp_path / "cliptrack.db"
    backups = tmp_path / "backups"
    write_fixture_db(db_path)

    for i in range(7):
        create_pre_update_backup(db_path, backups, f"1.0.{i}", keep_last=5)
    assert len(list(backups.glob("pre-update-*.db"))) == 5

    # Restore test
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM items")
    conn.commit()
    conn.close()
    restored = restore_latest_pre_update_backup(db_path, backups)
    assert restored is not None
    conn = sqlite3.connect(str(db_path))
    rows = conn.execute("SELECT name FROM items").fetchall()
    conn.close()
    assert rows == [("kept",)]

    # Newer schema refusal
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
    conn.execute("INSERT INTO alembic_version (version_num) VALUES ('9999_future_schema')")
    conn.commit()
    conn.close()
    with pytest.raises(NewerSchemaError, match="newer version"):
        check_schema_not_newer(db_path)


def test_selftest_cli_flag() -> None:
    import sys

    sys.path.insert(0, str(Path(r"D:\GLINT\ClipTrack\backend")))
    from run_desktop import main as desktop_main

    assert desktop_main(["--selftest"]) == 0
