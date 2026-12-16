from __future__ import annotations

import io
from pathlib import Path

from cliptrack.api.app import create_app
from cliptrack.config import AppConfig
from cliptrack.db import Database
from cliptrack.services.demo_seed import load_demo_data
from cliptrack.services.export_service import sanitize_spreadsheet_cell
from fastapi.testclient import TestClient
from openpyxl import load_workbook


def test_formula_injection_neutralization() -> None:
    assert sanitize_spreadsheet_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_spreadsheet_cell("+1+1") == "'+1+1"
    assert sanitize_spreadsheet_cell("-100") == "'-100"
    assert sanitize_spreadsheet_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert sanitize_spreadsheet_cell("\tcmd") == "'\tcmd"
    assert sanitize_spreadsheet_cell("\rcmd") == "'\rcmd"
    assert sanitize_spreadsheet_cell(12345) == 12345
    assert sanitize_spreadsheet_cell("normal_handle") == "normal_handle"


def test_export_all_scopes_csv_and_xlsx_and_locked_error(tmp_path: Path) -> None:
    cfg = AppConfig(data_dir=tmp_path, launch_token="exp-tok")
    db = Database(cfg.sqlite_url, db_path=cfg.db_path)
    app = create_app(config=cfg, start_scheduler=False)
    with app.state.runtime.db.session() as sess:
        load_demo_data(sess)
    headers = {"X-ClipTrack-Token": "exp-tok"}
    client = TestClient(app)

    # 1. CSV direct export: UTF-8 BOM + CRLF + emoji/comma resilience
    csv_path = tmp_path / "reels_export.csv"
    res = client.post(
        "/api/export",
        headers=headers,
        json={"scope": "reels", "format": "csv", "range_expr": "7D", "dest_path": str(csv_path)},
    )
    assert res.status_code == 200
    assert res.json()["rows"] >= 8
    raw = csv_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    assert "\r\n" in text
    assert "Raw Views" in text and "Counted Views" in text

    # 2. XLSX export: valid openpyxl workbook with frozen header & numeric cells
    xlsx_path = tmp_path / "reels_export.xlsx"
    res_x = client.post(
        "/api/export",
        headers=headers,
        json={"scope": "reels", "format": "xlsx", "range_expr": "7D", "dest_path": str(xlsx_path)},
    )
    assert res_x.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_path.read_bytes()))
    ws = wb.active
    assert ws is not None
    assert ws.freeze_panes == "A2"
    assert isinstance(ws["H2"].value, int)  # Current Views numeric

    # 3. Every other scope succeeds
    camps = client.get("/api/campaigns", headers=headers).json()
    cid = camps[0]["id"]
    for scope, extra in [
        ("clippers", {}),
        ("campaigns", {}),
        ("campaign_payouts", {"campaign_id": cid}),
        ("dashboard", {}),
        ("trash", {}),
        ("audit", {}),
    ]:
        out = tmp_path / f"{scope}.csv"
        r = client.post(
            "/api/export",
            headers=headers,
            json={"scope": scope, "format": "csv", "range_expr": "7D", "dest_path": str(out), **extra},
        )
        assert r.status_code == 200, f"Export failed for scope {scope}: {r.text}"
        assert out.is_file()

    # 4. Writing to an existing directory as dest_path simulates locked/unwritable path -> 409 error
    locked_res = client.post(
        "/api/export",
        headers=headers,
        json={"scope": "reels", "format": "csv", "range_expr": "7D", "dest_path": str(tmp_path)},
    )
    assert locked_res.status_code == 409
    db.close()
