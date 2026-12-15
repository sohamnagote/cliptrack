"""Pytest fixtures for ClipTrack core and API test suites."""

from __future__ import annotations

from pathlib import Path

import pytest
from cliptrack.api.app import create_app
from cliptrack.config import AppConfig
from cliptrack.db import Database
from cliptrack.secrets_store import SecretsStore
from fastapi.testclient import TestClient


class MemorySecretsStore(SecretsStore):
    """In-memory SecretsStore replacement for isolated unit tests."""

    def __init__(self) -> None:
        super().__init__(service_name="ClipTrackTest")
        self._data: dict[str, str] = {}

    def set_secret(self, key: str, value: str) -> None:
        self._data[key] = value

    def get_secret(self, key: str) -> str | None:
        return self._data.get(key)

    def delete_secret(self, key: str) -> None:
        self._data.pop(key, None)


@pytest.fixture()
def tmp_config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        data_dir=tmp_path / "data",
        resource_root=Path(__file__).resolve().parents[1],
        launch_token="test-launch-token-123",
    )


@pytest.fixture()
def test_db(tmp_config: AppConfig) -> Database:
    db = Database(tmp_config.sqlite_url, db_path=tmp_config.db_path)
    yield db
    db.close()


@pytest.fixture()
def api_client(tmp_config: AppConfig, test_db: Database) -> TestClient:
    app = create_app(
        config=tmp_config,
        db=test_db,
        secrets=MemorySecretsStore(),
        start_scheduler=False,
    )
    with TestClient(app) as client:
        yield client
