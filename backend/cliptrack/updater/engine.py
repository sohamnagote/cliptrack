"""Update policy state machine, downloader with Range resume, verifier, and detached handoff."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import random
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx

from cliptrack.updater.manifest import (
    ManifestError,
    UpdateManifest,
    validate_update_url,
    verify_and_parse_manifest,
)
from cliptrack.updater.semver import compare_semver, parse_semver
from cliptrack.version import read_app_version

DEFAULT_MANIFEST_URL = "https://sohamnagote.github.io/cliptrack-releases/update.json"
DEFAULT_SIG_URL = "https://sohamnagote.github.io/cliptrack-releases/update.json.sig"
OFFLINE_GRACE_DAYS = 7
AUTO_COUNTDOWN_SECONDS = 15
CHECK_INTERVAL_HOURS = 6
REQUEST_TIMEOUT_SEC = 10.0
MAX_REDIRECTS = 5
MAX_PRE_UPDATE_BACKUPS = 5

logger = logging.getLogger(__name__)


class UpdatePolicyState(StrEnum):
    UP_TO_DATE = "UP_TO_DATE"
    UPDATE_REQUIRED = "UPDATE_REQUIRED"
    OFFLINE_GRACE = "OFFLINE_GRACE"
    OFFLINE_EXPIRED = "OFFLINE_EXPIRED"


@dataclass(slots=True)
class UpdateStatus:
    state: UpdatePolicyState = UpdatePolicyState.UP_TO_DATE
    current_version: str = field(default_factory=read_app_version)
    latest_version: str | None = None
    min_supported_version: str | None = None
    mandatory: bool = False
    revoked: bool = False
    notes_markdown: str = ""
    installer_filename: str | None = None
    installer_size_bytes: int | None = None
    installer_sha256: str | None = None
    published_at: str | None = None
    last_success_utc: str | None = None
    last_check_utc: str | None = None
    grace_days_left: int | None = None
    error: str | None = None
    technical_detail: str | None = None
    countdown_seconds: int = AUTO_COUNTDOWN_SECONDS
    discovered_while_running: bool = False
    downloading: bool = False
    downloaded_bytes: int = 0
    total_bytes: int = 0
    download_percent: float = 0.0
    installing: bool = False
    post_update_notes: str | None = None
    update_log_path: str = ""

    @property
    def is_locked(self) -> bool:
        return self.state in (UpdatePolicyState.UPDATE_REQUIRED, UpdatePolicyState.OFFLINE_EXPIRED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "is_locked": self.is_locked,
            "current_version": self.current_version,
            "latest_version": self.latest_version,
            "min_supported_version": self.min_supported_version,
            "mandatory": self.mandatory,
            "revoked": self.revoked,
            "notes_markdown": self.notes_markdown,
            "installer_filename": self.installer_filename,
            "installer_size_bytes": self.installer_size_bytes,
            "installer_sha256": self.installer_sha256,
            "published_at": self.published_at,
            "last_success_utc": self.last_success_utc,
            "last_check_utc": self.last_check_utc,
            "grace_days_left": self.grace_days_left,
            "error": self.error,
            "technical_detail": self.technical_detail,
            "countdown_seconds": self.countdown_seconds,
            "discovered_while_running": self.discovered_while_running,
            "downloading": self.downloading,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "download_percent": round(self.download_percent, 1),
            "installing": self.installing,
            "post_update_notes": self.post_update_notes,
            "update_log_path": self.update_log_path,
        }


def get_updates_dir() -> Path:
    override = os.environ.get("CLIPTRACK_UPDATES_DIR")
    if override:
        path = Path(override)
    else:
        local = os.environ.get("LOCALAPPDATA")
        path = Path(local) / "ClipTrack" / "updates" if local else Path.home() / ".cliptrack" / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _sanitize_ui_error(exc: Exception) -> str:
    """Return a concise error reason for the UI without exposing update URLs or repo hostnames."""
    import re

    text = str(exc)
    text = re.sub(r"https?://\S+", "[update server]", text)
    for token in ("sohamnagote", "cliptrack-releases", "github.io", "githubusercontent.com", "github.com"):
        text = re.sub(re.escape(token), "[update server]", text, flags=re.IGNORECASE)
    return text[:200]
def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except ValueError:
        return None


def evaluate_policy(
    *,
    current_version: str,
    manifest: UpdateManifest | None,
    last_success_utc: datetime | None,
    now_utc: datetime,
    check_failed: bool,
    grace_days: int = OFFLINE_GRACE_DAYS,
) -> tuple[UpdatePolicyState, int | None, bool]:
    """Pure policy state machine. Returns (state, grace_days_left, is_revoked)."""
    cur_sv = parse_semver(current_version)
    revoked = False

    if manifest is not None:
        revoked = any(compare_semver(current_version, rv) == 0 for rv in manifest.revoked_versions)
        min_sv = parse_semver(manifest.min_supported_version)
        latest_sv = parse_semver(manifest.version)
        if revoked or cur_sv < min_sv or (manifest.mandatory and cur_sv < latest_sv):
            return UpdatePolicyState.UPDATE_REQUIRED, 0, revoked

    # Clock rollback check: if system clock moved backwards past last_success_utc, expire grace immediately.
    if last_success_utc is not None and now_utc < last_success_utc - timedelta(minutes=2):
        return UpdatePolicyState.OFFLINE_EXPIRED, 0, revoked

    if check_failed or manifest is None:
        if last_success_utc is None:
            return UpdatePolicyState.OFFLINE_GRACE, grace_days, revoked
        elapsed = now_utc - last_success_utc
        grace_window = timedelta(days=grace_days)
        if elapsed >= grace_window:
            return UpdatePolicyState.OFFLINE_EXPIRED, 0, revoked
        remaining_sec = (grace_window - elapsed).total_seconds()
        days_left = max(1, int((remaining_sec + 86399) // 86400))
        return UpdatePolicyState.OFFLINE_GRACE, days_left, revoked

    return UpdatePolicyState.UP_TO_DATE, None, revoked


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def create_pre_update_backup(
    db_path: Path,
    backups_dir: Path,
    target_version: str,
    keep_last: int = MAX_PRE_UPDATE_BACKUPS,
) -> Path | None:
    """Create a verified SQLite backup copy before updating; keep last N pre-update backups."""
    if not db_path.is_file():
        return None
    backups_dir.mkdir(parents=True, exist_ok=True)
    safe_ver = "".join(c for c in target_version if c.isalnum() or c in ".-_") or "unknown"
    dest = backups_dir / f"pre-update-{safe_ver}.db"

    src_conn = sqlite3.connect(str(db_path))
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
        check = dst_conn.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError(f"Pre-update backup integrity check failed: {check!r}")
    finally:
        dst_conn.close()
        src_conn.close()

    # Keep only the last `keep_last` pre-update backups
    existing = sorted(
        backups_dir.glob("pre-update-*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in existing[keep_last:]:
        old.unlink(missing_ok=True)
    return dest


def _safe_follow_get(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    allow_insecure_dev: bool = False,
) -> httpx.Response:
    """GET with manual redirect handling verifying every hop against the allow-list."""
    current = validate_update_url(url, allow_insecure_dev=allow_insecure_dev)
    for _ in range(MAX_REDIRECTS + 1):
        resp = client.get(current, headers=headers, follow_redirects=False)
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("location")
            if not loc:
                raise ManifestError("Redirect response missing Location header.")
            next_url = str(httpx.URL(current).join(loc))
            current = validate_update_url(next_url, allow_insecure_dev=allow_insecure_dev)
            continue
        return resp
    raise ManifestError("Too many redirects while checking for updates.")


def write_apply_update_script(updates_dir: Path) -> Path:
    """Write the detached PowerShell updater script that waits for exit, installs, and relaunches."""
    script_path = updates_dir / "apply_update.ps1"
    content = """param(
    [Parameter(Mandatory=$true)][int]$TargetPid,
    [Parameter(Mandatory=$true)][string]$InstallerPath,
    [Parameter(Mandatory=$true)][string]$AppExePath,
    [Parameter(Mandatory=$true)][string]$LogPath,
    [string]$TargetVersion = ""
)
$ErrorActionPreference = "Continue"
function Write-Log($msg) {
    $ts = (Get-Date).ToUniversalTime().ToString("o")
    Add-Content -Path $LogPath -Value "$ts [updater] $msg" -Encoding UTF8
}
$logDir = Split-Path -Parent $LogPath
if ($logDir -and -not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
Write-Log "Waiting for ClipTrack PID $TargetPid to exit..."
$deadline = (Get-Date).AddSeconds(45)
while ((Get-Date) -lt $deadline) {
    $p = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if (-not $p) { break }
    Start-Sleep -Milliseconds 300
}
Start-Sleep -Milliseconds 500
Write-Log "Running installer silently: $InstallerPath"
$installArgs = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS")
$proc = Start-Process -FilePath $InstallerPath -ArgumentList $installArgs -Wait -PassThru
$code = $proc.ExitCode
Write-Log "Installer exit code: $code"
if ($code -eq 0) {
    if (Test-Path $AppExePath) {
        $relaunchArgs = @("--post-update")
        if ($TargetVersion) { $relaunchArgs += @("--updated-to", $TargetVersion) }
        Start-Process -FilePath $AppExePath -ArgumentList $relaunchArgs
        Write-Log "Relaunched $AppExePath with --post-update"
    } else {
        Write-Log "ERROR: App exe not found after install: $AppExePath"
    }
} else {
    if (Test-Path $AppExePath) {
        Start-Process -FilePath $AppExePath -ArgumentList @("--update-failed", "$code")
        Write-Log "Relaunched previous app with --update-failed $code"
    }
}
"""
    script_path.write_text(content, encoding="utf-8")
    return script_path


def launch_detached_updater(
    *,
    installer_path: Path,
    app_exe_path: Path,
    log_path: Path,
    target_version: str,
    updates_dir: Path,
    target_pid: int | None = None,
) -> subprocess.Popen[bytes]:
    """Launch detached PowerShell updater using strict argument list (no shell string concat)."""
    script_path = write_apply_update_script(updates_dir)
    pid = target_pid if target_pid is not None else os.getpid()
    args = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path),
        "-TargetPid",
        str(pid),
        "-InstallerPath",
        str(installer_path),
        "-AppExePath",
        str(app_exe_path),
        "-LogPath",
        str(log_path),
        "-TargetVersion",
        target_version,
    ]
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen(
        args,
        close_fds=True,
        creationflags=creationflags,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class UpdateEngine:
    """Manages update checks, signature verification, policy state, downloads, and handoff."""

    def __init__(
        self,
        *,
        data_dir: Path,
        backups_dir: Path,
        logs_dir: Path,
        db_path: Path,
        current_version: str | None = None,
        dev_mode: bool = False,
        updates_dir: Path | None = None,
        override_keys: dict[str, str] | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        on_notify: Callable[[str, str], None] | None = None,
        on_before_exit: Callable[[], None] | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.backups_dir = backups_dir
        self.logs_dir = logs_dir
        self.db_path = db_path
        self.updates_dir = updates_dir or get_updates_dir()
        self.dev_mode = dev_mode
        self.override_keys = override_keys
        self.on_event = on_event
        self.on_notify = on_notify
        self.on_before_exit = on_before_exit

        self.state_path = data_dir / "update_state.json"
        self.lock_path = self.updates_dir / "update.lock"
        self.update_log_path = logs_dir / "update.log"

        # Only honor CLIPTRACK_UPDATE_URL in explicit dev mode (never in packaged release builds).
        env_url = os.environ.get("CLIPTRACK_UPDATE_URL", "").strip()
        is_packaged = bool(getattr(sys, "frozen", False))
        if env_url and dev_mode and not is_packaged:
            self.manifest_url = env_url
            self.sig_url = f"{env_url}.sig"
            self.allow_insecure_dev = True
        else:
            self.manifest_url = DEFAULT_MANIFEST_URL
            self.sig_url = DEFAULT_SIG_URL
            self.allow_insecure_dev = False

        self.current_version = current_version or read_app_version()
        self._etag: str | None = None
        self._last_success_utc: datetime | None = None
        self._highest_seen_version: str | None = None
        self._verified_manifest: UpdateManifest | None = None
        self._verified_manifest_bytes: bytes | None = None
        self._verified_manifest_sig: str | None = None
        self._notified_version: str | None = None
        self._check_lock = asyncio.Lock()
        self._install_lock = asyncio.Lock()

        self.status = UpdateStatus(
            current_version=self.current_version,
            update_log_path=str(self.update_log_path),
        )
        self._load_persisted_state()

    def _log_update(self, msg: str) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).isoformat()
        try:
            with self.update_log_path.open("a", encoding="utf-8") as fh:
                fh.write(f"{ts} {msg}\n")
        except OSError:
            pass
        logger.info("[updater] %s", msg)

    def _load_persisted_state(self) -> None:
        if not self.state_path.is_file():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception as exc:
            self._log_update(f"Failed to read update_state.json: {exc}")
            return
        self._etag = raw.get("etag") if isinstance(raw.get("etag"), str) else None
        self._last_success_utc = _parse_iso_utc(raw.get("last_success_utc"))
        hs = raw.get("highest_seen_version")
        if isinstance(hs, str) and hs.strip():
            try:
                parse_semver(hs)
                self._highest_seen_version = hs.strip()
            except ValueError:
                pass

        # Re-verify stored manifest signature on every startup.
        mb64 = raw.get("manifest_bytes_b64")
        sig = raw.get("manifest_sig")
        if isinstance(mb64, str) and isinstance(sig, str) and mb64 and sig:
            try:
                mbytes = base64.b64decode(mb64, validate=True)
                manifest = verify_and_parse_manifest(
                    mbytes,
                    sig,
                    override_keys=self.override_keys,
                    allow_insecure_dev=self.allow_insecure_dev,
                )
                self._verified_manifest = manifest
                self._verified_manifest_bytes = mbytes
                self._verified_manifest_sig = sig
                self._apply_manifest_to_status(manifest, check_failed=False, discovered_while_running=False)
            except Exception as exc:
                self._log_update(f"Stored manifest failed startup re-verification: {exc}")
                self.status.technical_detail = f"Stored manifest rejected: {exc}"
                self._verified_manifest = None
                self._verified_manifest_bytes = None
                self._verified_manifest_sig = None

        # Always check clock rollback even if no manifest was stored.
        state, days_left, revoked = evaluate_policy(
            current_version=self.current_version,
            manifest=self._verified_manifest,
            last_success_utc=self._last_success_utc,
            now_utc=datetime.now(UTC),
            check_failed=self._verified_manifest is None,
        )
        self.status.state = state
        self.status.grace_days_left = days_left
        self.status.revoked = revoked
        if self._last_success_utc:
            self.status.last_success_utc = self._last_success_utc.isoformat()

    def _save_persisted_state(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "etag": self._etag,
            "last_success_utc": self._last_success_utc.isoformat() if self._last_success_utc else None,
            "highest_seen_version": self._highest_seen_version,
            "manifest_bytes_b64": (
                base64.b64encode(self._verified_manifest_bytes).decode("ascii")
                if self._verified_manifest_bytes
                else None
            ),
            "manifest_sig": self._verified_manifest_sig,
        }
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    def _apply_manifest_to_status(
        self,
        manifest: UpdateManifest,
        *,
        check_failed: bool,
        discovered_while_running: bool,
    ) -> None:
        now = datetime.now(UTC)
        state, days_left, revoked = evaluate_policy(
            current_version=self.current_version,
            manifest=manifest,
            last_success_utc=self._last_success_utc,
            now_utc=now,
            check_failed=check_failed,
        )
        self.status.state = state
        self.status.latest_version = manifest.version
        self.status.min_supported_version = manifest.min_supported_version
        self.status.mandatory = manifest.mandatory
        self.status.revoked = revoked
        self.status.notes_markdown = manifest.notes_markdown
        self.status.installer_filename = manifest.installer.filename
        self.status.installer_size_bytes = manifest.installer.size_bytes
        self.status.installer_sha256 = manifest.installer.sha256
        self.status.published_at = manifest.published_at.isoformat()
        self.status.grace_days_left = days_left
        if self._last_success_utc:
            self.status.last_success_utc = self._last_success_utc.isoformat()
        if state == UpdatePolicyState.UPDATE_REQUIRED:
            self.status.discovered_while_running = discovered_while_running
            if self._notified_version != manifest.version and self.on_notify is not None:
                self._notified_version = manifest.version
                self.on_notify(
                    "ClipTrack Update Required",
                    f"Version {manifest.version} is available and must be installed.",
                )

    def set_post_update_info(self, updated_to: str | None) -> None:
        if not updated_to:
            return
        if self._verified_manifest and compare_semver(self._verified_manifest.version, updated_to) == 0:
            self.status.post_update_notes = self._verified_manifest.notes_markdown or f"Updated to {updated_to}."
        else:
            self.status.post_update_notes = f"Updated to {updated_to}."
        # Clean up downloaded installers after a successful update.
        self.cleanup_old_installers()

    def set_update_failed_info(self, exit_code: str) -> None:
        self.status.error = f"Previous update installer failed (exit code {exit_code})."
        self.status.technical_detail = f"Check log: {self.update_log_path}"

    def cleanup_old_installers(self) -> None:
        for path in self.updates_dir.glob("*.exe"):
            path.unlink(missing_ok=True)
        for path in self.updates_dir.glob("*.part"):
            path.unlink(missing_ok=True)
        self.lock_path.unlink(missing_ok=True)

    def _emit_status(self) -> None:
        if self.on_event is not None:
            self.on_event("update_status", self.status.to_dict())

    def _fetch_manifest_sync(self, *, use_etag: bool) -> tuple[bool, bytes | None, str | None, str | None]:
        """Return (not_modified, manifest_bytes, sig_text, new_etag)."""
        headers: dict[str, str] = {"Accept": "application/json"}
        if use_etag and self._etag:
            headers["If-None-Match"] = self._etag

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                with httpx.Client(timeout=REQUEST_TIMEOUT_SEC) as client:
                    m_resp = _safe_follow_get(
                        client,
                        self.manifest_url,
                        headers=headers,
                        allow_insecure_dev=self.allow_insecure_dev,
                    )
                    if m_resp.status_code == 304:
                        return True, None, None, self._etag
                    if m_resp.status_code != 200:
                        raise ManifestError(f"Manifest HTTP {m_resp.status_code}")
                    m_bytes = m_resp.content
                    new_etag = m_resp.headers.get("etag")

                    s_resp = _safe_follow_get(
                        client,
                        self.sig_url,
                        headers={"Accept": "text/plain"},
                        allow_insecure_dev=self.allow_insecure_dev,
                    )
                    if s_resp.status_code != 200:
                        raise ManifestError(f"Manifest signature HTTP {s_resp.status_code}")
                    return False, m_bytes, s_resp.text, new_etag
            except (httpx.HTTPError, ManifestError, OSError) as exc:
                last_exc = exc
                if isinstance(exc, ManifestError) and "allow-listed" in str(exc):
                    break
                if isinstance(exc, ManifestError) and "HTTPS required" in str(exc):
                    break
                if attempt < 2:
                    delay = (0.5 * (2**attempt)) + random.uniform(0.0, 0.25)
                    import time

                    time.sleep(delay)
        raise last_exc or RuntimeError("Update check failed.")

    async def check_now(self, *, is_startup: bool = False) -> UpdateStatus:
        """Fetch, verify, and evaluate update manifest."""
        async with self._check_lock:
            now = datetime.now(UTC)
            self.status.last_check_utc = now.isoformat()
            self.status.error = None
            self.status.technical_detail = None

            try:
                not_modified, m_bytes, sig_text, new_etag = await asyncio.to_thread(
                    self._fetch_manifest_sync,
                    use_etag=not is_startup,
                )
                if not_modified and self._verified_manifest is not None:
                    self._last_success_utc = now
                    self._apply_manifest_to_status(
                        self._verified_manifest,
                        check_failed=False,
                        discovered_while_running=not is_startup,
                    )
                    self._save_persisted_state()
                    self._emit_status()
                    return self.status

                if m_bytes is None or sig_text is None:
                    raise ManifestError("Empty manifest or signature response.")

                manifest = verify_and_parse_manifest(
                    m_bytes,
                    sig_text,
                    override_keys=self.override_keys,
                    allow_insecure_dev=self.allow_insecure_dev,
                )

                # Anti-rollback: reject any manifest older than highest_seen_version.
                if (
                    self._highest_seen_version is not None
                    and compare_semver(manifest.version, self._highest_seen_version) < 0
                ):
                    raise ManifestError(
                        f"Anti-rollback: manifest version {manifest.version} is older than "
                        f"highest seen version {self._highest_seen_version}."
                    )

                self._verified_manifest = manifest
                self._verified_manifest_bytes = m_bytes
                self._verified_manifest_sig = sig_text.strip()
                self._etag = new_etag
                self._last_success_utc = now
                if (
                    self._highest_seen_version is None
                    or compare_semver(manifest.version, self._highest_seen_version) > 0
                ):
                    self._highest_seen_version = manifest.version

                self._apply_manifest_to_status(
                    manifest,
                    check_failed=False,
                    discovered_while_running=not is_startup,
                )
                self._save_persisted_state()
                self._log_update(f"Verified manifest {manifest.version} -> {self.status.state.value}")
            except Exception as exc:
                self._log_update(f"Update check failed: {exc}")
                state, days_left, revoked = evaluate_policy(
                    current_version=self.current_version,
                    manifest=self._verified_manifest,
                    last_success_utc=self._last_success_utc,
                    now_utc=now,
                    check_failed=True,
                )
                self.status.state = state
                self.status.grace_days_left = days_left
                self.status.revoked = revoked
                self.status.error = "Unable to verify updates."
                self.status.technical_detail = _sanitize_ui_error(exc)

            self._emit_status()
            return self.status

    def _download_installer_sync(self, manifest: UpdateManifest) -> Path:
        """Download installer with HTTP Range resume, then verify size and SHA-256."""
        self.updates_dir.mkdir(parents=True, exist_ok=True)
        dest = self.updates_dir / manifest.installer.filename
        part = self.updates_dir / f"{manifest.installer.filename}.part"
        expected_size = manifest.installer.size_bytes
        expected_hash = manifest.installer.sha256

        # If final file already exists and matches hash, reuse it.
        if dest.is_file() and dest.stat().st_size == expected_size and compute_sha256(dest) == expected_hash:
            self.status.downloaded_bytes = expected_size
            self.status.total_bytes = expected_size
            self.status.download_percent = 100.0
            self._emit_status()
            return dest

        start_byte = part.stat().st_size if part.is_file() else 0
        if start_byte > expected_size:
            part.unlink(missing_ok=True)
            start_byte = 0

        headers: dict[str, str] = {}
        if start_byte > 0:
            headers["Range"] = f"bytes={start_byte}-"

        url = validate_update_url(manifest.installer.url, allow_insecure_dev=self.allow_insecure_dev)
        self.status.downloading = True
        self.status.downloaded_bytes = start_byte
        self.status.total_bytes = expected_size
        self.status.download_percent = (start_byte / expected_size) * 100.0
        self._emit_status()

        try:
            with httpx.Client(timeout=httpx.Timeout(REQUEST_TIMEOUT_SEC, read=60.0)) as client:
                # Resolve redirects safely against allow-list before streaming.
                current = url
                for _ in range(MAX_REDIRECTS + 1):
                    with client.stream("GET", current, headers=headers, follow_redirects=False) as resp:
                        if resp.status_code in (301, 302, 303, 307, 308):
                            loc = resp.headers.get("location")
                            if not loc:
                                raise ManifestError("Installer redirect missing Location header.")
                            current = validate_update_url(
                                str(httpx.URL(current).join(loc)),
                                allow_insecure_dev=self.allow_insecure_dev,
                            )
                            continue
                        if resp.status_code == 206 and start_byte > 0:
                            mode = "ab"
                            written = start_byte
                        elif resp.status_code == 200:
                            mode = "wb"
                            written = 0
                        else:
                            raise ManifestError(f"Installer download HTTP {resp.status_code}")

                        with part.open(mode) as fh:
                            for chunk in resp.iter_bytes(chunk_size=128 * 1024):
                                fh.write(chunk)
                                written += len(chunk)
                                self.status.downloaded_bytes = written
                                self.status.download_percent = min(100.0, (written / expected_size) * 100.0)
                                self._emit_status()
                        break
                else:
                    raise ManifestError("Too many redirects downloading installer.")

            if not part.is_file() or part.stat().st_size != expected_size:
                actual_sz = part.stat().st_size if part.is_file() else 0
                part.unlink(missing_ok=True)
                raise ManifestError(f"Installer size mismatch: expected {expected_size}, got {actual_sz}.")

            actual_hash = compute_sha256(part)
            if actual_hash != expected_hash:
                part.unlink(missing_ok=True)
                raise ManifestError(f"Installer SHA-256 mismatch: expected {expected_hash}, got {actual_hash}.")

            part.replace(dest)
            return dest
        finally:
            self.status.downloading = False
            self._emit_status()

    async def start_update_install(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Download, re-verify signature + hash + size, backup DB, and launch detached updater."""
        async with self._install_lock:
            if self._verified_manifest is None or self._verified_manifest_bytes is None or not self._verified_manifest_sig:
                raise ManifestError("No verified update manifest available.")

            manifest = self._verified_manifest
            # Never install downgrade or same version.
            if compare_semver(manifest.version, self.current_version) <= 0:
                raise ManifestError(
                    f"Refusing to install version {manifest.version} (current is {self.current_version})."
                )

            if self.lock_path.exists():
                raise ManifestError("Another update is already in progress.")
            self.lock_path.write_text(str(os.getpid()), encoding="utf-8")

            try:
                # Re-verify manifest signature before download.
                verify_and_parse_manifest(
                    self._verified_manifest_bytes,
                    self._verified_manifest_sig,
                    override_keys=self.override_keys,
                    allow_insecure_dev=self.allow_insecure_dev,
                )

                installer_path = await asyncio.to_thread(self._download_installer_sync, manifest)

                # Re-verify signature and hash again just before running installer.
                verify_and_parse_manifest(
                    self._verified_manifest_bytes,
                    self._verified_manifest_sig,
                    override_keys=self.override_keys,
                    allow_insecure_dev=self.allow_insecure_dev,
                )
                if installer_path.stat().st_size != manifest.installer.size_bytes:
                    installer_path.unlink(missing_ok=True)
                    raise ManifestError("Installer size changed before execution.")
                if compute_sha256(installer_path) != manifest.installer.sha256:
                    installer_path.unlink(missing_ok=True)
                    raise ManifestError("Installer SHA-256 verification failed before execution.")

                backup_path = create_pre_update_backup(
                    self.db_path,
                    self.backups_dir,
                    manifest.version,
                )
                self._log_update(f"Pre-update backup created: {backup_path}")
                self.status.installing = True
                self._emit_status()

                if dry_run:
                    return {
                        "ok": True,
                        "dry_run": True,
                        "installer_path": str(installer_path),
                        "backup_path": str(backup_path) if backup_path else None,
                    }

                app_exe = Path(sys.executable) if getattr(sys, "frozen", False) else Path(sys.executable)
                launch_detached_updater(
                    installer_path=installer_path,
                    app_exe_path=app_exe,
                    log_path=self.update_log_path,
                    target_version=manifest.version,
                    updates_dir=self.updates_dir,
                )
                self._log_update(f"Detached updater launched for {manifest.version}; preparing exit.")
                if self.on_before_exit is not None:
                    self.on_before_exit()
                return {
                    "ok": True,
                    "installer_path": str(installer_path),
                    "version": manifest.version,
                }
            except Exception as exc:
                self.lock_path.unlink(missing_ok=True)
                self.status.error = str(exc)
                self.status.technical_detail = f"Log: {self.update_log_path}"
                self.status.installing = False
                self._emit_status()
                self._log_update(f"Update install failed: {exc}")
                raise
