from __future__ import annotations

from pathlib import Path

from cliptrack.api.app import create_app
from cliptrack.config import AppConfig
from fastapi.testclient import TestClient


def test_fx_usd_inr_endpoint_caches_daily_rate(tmp_path: Path, monkeypatch) -> None:
    calls = 0

    def fake_live() -> tuple[float, str]:
        nonlocal calls
        calls += 1
        return 85.25, "test-fx"

    monkeypatch.setattr("cliptrack.services.fx._fetch_live_usd_inr", fake_live)

    cfg = AppConfig(data_dir=tmp_path, resource_root=Path(r"D:\GLINT\ClipTrack"), launch_token="fx-tok")
    app = create_app(config=cfg, start_scheduler=False)
    client = TestClient(app)
    headers = {"X-ClipTrack-Token": "fx-tok"}

    r1 = client.get("/api/fx/usd-inr", headers=headers)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["base"] == "USD"
    assert d1["target"] == "INR"
    assert d1["rate"] == 85.25
    assert d1["source"] == "test-fx"
    assert calls == 1

    # Second call within 24h uses cached rate without hitting network again
    r2 = client.get("/api/fx/usd-inr", headers=headers)
    assert r2.status_code == 200
    assert r2.json()["rate"] == 85.25
    assert calls == 1
