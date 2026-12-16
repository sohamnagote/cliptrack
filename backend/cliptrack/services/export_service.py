"""Worker-thread CSV (UTF-8 BOM + CRLF) and XLSX (openpyxl) export service with formula-injection protection."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_spreadsheet_cell(value: object) -> object:
    """Neutralize spreadsheet formula injection in text cells while preserving numbers."""
    if value is None or isinstance(value, (int, float, bool)):
        return value
    text = str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def format_iso_in_tz(dt: datetime | str | None, tz_name: str) -> str:
    """Format a UTC datetime or ISO string as ISO 8601 in the configured timezone."""
    if dt is None:
        return ""
    if isinstance(dt, str):
        if not dt.strip():
            return ""
        parsed = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    else:
        parsed = dt
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")
    return parsed.astimezone(tz).isoformat(timespec="seconds")


@dataclass(slots=True)
class ExportPayload:
    headers: list[str]
    rows: list[list[object]]
    sheet_title: str = "ClipTrack Export"


def build_csv_bytes(payload: ExportPayload) -> bytes:
    """Render UTF-8 with BOM + CRLF CSV bytes with formula-injection protection."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow([sanitize_spreadsheet_cell(h) for h in payload.headers])
    for row in payload.rows:
        writer.writerow([sanitize_spreadsheet_cell(cell) for cell in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def build_xlsx_bytes(payload: ExportPayload) -> bytes:
    """Render styled XLSX workbook with typed numeric cells, frozen header, and auto widths."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = payload.sheet_title[:31] or "Export"
    ws.freeze_panes = "A2"

    header_font = Font(bold=True)
    sanitized_headers = [str(sanitize_spreadsheet_cell(h)) for h in payload.headers]
    ws.append(sanitized_headers)
    for col_idx in range(1, len(sanitized_headers) + 1):
        ws.cell(row=1, column=col_idx).font = header_font

    max_widths = [len(h) for h in sanitized_headers]
    for row in payload.rows:
        cleaned = [sanitize_spreadsheet_cell(cell) for cell in row]
        ws.append(cleaned)
        for idx, val in enumerate(cleaned):
            val_len = len(str(val)) if val is not None else 0
            if val_len > max_widths[idx]:
                max_widths[idx] = val_len

    for idx, width in enumerate(max_widths, start=1):
        col_letter = get_column_letter(idx)
        ws.column_dimensions[col_letter].width = min(48, max(10, width + 3))

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def generate_and_write_export(
    payload: ExportPayload,
    fmt: Literal["csv", "xlsx"],
    dest_path: Path | None = None,
) -> tuple[bytes, int]:
    """Generate CSV/XLSX bytes and optionally write them to dest_path."""
    raw = build_xlsx_bytes(payload) if fmt == "xlsx" else build_csv_bytes(payload)
    if dest_path is not None:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(raw)
    return raw, len(payload.rows)


def build_suggested_export_name(scope: str, range_label: str, fmt: Literal["csv", "xlsx"]) -> str:
    """Build deterministic filename like ClipTrack_Reels_2026-12-16_Last-7-days.csv."""
    today = datetime.now().strftime("%Y-%m-%d")
    safe_scope = scope.replace("_", "-").title().replace("-", "")
    safe_range = "".join(c if c.isalnum() or c in "-_" else "-" for c in range_label.strip()).strip("-")
    while "--" in safe_range:
        safe_range = safe_range.replace("--", "-")
    safe_range = safe_range or "Export"
    return f"ClipTrack_{safe_scope}_{today}_{safe_range}.{fmt}"
