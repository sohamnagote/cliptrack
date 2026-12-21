"""Local HTTP mock update server with ETag and HTTP Range resume support for tests."""

from __future__ import annotations

import hashlib
import json
import socket
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn
from cliptrack.updater.manifest import sign_manifest_bytes
from fastapi import FastAPI, Request, Response
from fastapi.responses import RedirectResponse


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class MockUpdateServer:
    """In-process mock GitHub Pages + Releases server."""

    def __init__(self) -> None:
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.manifest_bytes: bytes = b"{}"
        self.manifest_sig: str = ""
        self.etag: str = '"v1"'
        self.installer_bytes: bytes = b""
        self.installer_filename: str = "ClipTrack-Setup-1.0.5.exe"
        self.status_code: int = 200
        self.redirect_to: str | None = None

        app = FastAPI()

        @app.get("/update.json")
        def get_manifest(request: Request) -> Response:
            if self.redirect_to:
                return RedirectResponse(self.redirect_to, status_code=302)
            if self.status_code != 200:
                return Response(status_code=self.status_code)
            if request.headers.get("if-none-match") == self.etag:
                return Response(status_code=304)
            return Response(
                content=self.manifest_bytes,
                media_type="application/json",
                headers={"ETag": self.etag},
            )

        @app.get("/update.json.sig")
        def get_sig() -> Response:
            if self.status_code != 200:
                return Response(status_code=self.status_code)
            return Response(content=self.manifest_sig, media_type="text/plain")

        @app.get("/installer/{name}")
        def get_installer(name: str, request: Request) -> Response:
            if name != self.installer_filename:
                return Response(status_code=404)
            rng = request.headers.get("range")
            total = len(self.installer_bytes)
            if rng and rng.startswith("bytes="):
                start_str = rng[6:].split("-", 1)[0]
                start = int(start_str) if start_str else 0
                if 0 <= start < total:
                    chunk = self.installer_bytes[start:]
                    return Response(
                        content=chunk,
                        status_code=206,
                        headers={
                            "Content-Range": f"bytes {start}-{total - 1}/{total}",
                            "Content-Length": str(len(chunk)),
                        },
                    )
            return Response(content=self.installer_bytes, media_type="application/octet-stream")

        self._server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def set_release(
        self,
        *,
        version: str,
        priv_key_b64: str,
        installer_bytes: bytes,
        key_id: str = "key-1",
        min_supported_version: str | None = None,
        mandatory: bool = True,
        revoked_versions: list[str] | None = None,
        notes_markdown: str = "Test release",
        tamper_after_sign: bool = False,
        override_sha256: str | None = None,
    ) -> dict[str, Any]:
        self.installer_bytes = installer_bytes
        self.installer_filename = f"ClipTrack-Setup-{version}.exe"
        sha = override_sha256 or hashlib.sha256(installer_bytes).hexdigest().lower()
        manifest: dict[str, Any] = {
            "schema_version": 1,
            "key_id": key_id,
            "version": version,
            "min_supported_version": min_supported_version or version,
            "mandatory": mandatory,
            "revoked_versions": revoked_versions or [],
            "published_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "notes_markdown": notes_markdown,
            "installer": {
                "url": f"{self.base_url}/installer/{self.installer_filename}",
                "filename": self.installer_filename,
                "size_bytes": len(installer_bytes),
                "sha256": sha,
            },
        }
        raw = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
        self.manifest_sig = sign_manifest_bytes(raw, priv_key_b64)
        self.manifest_bytes = raw.replace(b"Test release", b"Evil release") if tamper_after_sign else raw
        self.etag = f'"{version}-{sha[:8]}"'
        return manifest

    def __enter__(self) -> MockUpdateServer:
        import time

        self._thread.start()
        deadline = time.monotonic() + 5.0
        while not self._server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        return self

    def __exit__(self, *args: object) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=3)


def write_fixture_db(path: Path) -> None:
    import sqlite3

    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO items (name) VALUES ('kept')")
    conn.commit()
    conn.close()
