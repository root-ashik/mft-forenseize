"""Generic CSV / Excel / PDF export for tabular investigation data."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from openpyxl import Workbook
except ImportError:  # pragma: no cover
    Workbook = None  # type: ignore

ColumnDef = Tuple[str, str]


def _format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"


def _safe_text(value: Any, limit: int = 240) -> str:
    text = str(value if value is not None else "").replace("\r", " ").replace("\n", " ").strip()
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def _row_values(record: Dict[str, Any], columns: Sequence[ColumnDef]) -> List[Any]:
    return [record.get(key) for key, _header in columns]


def export_rows_csv(
    rows: Sequence[Dict[str, Any]],
    columns: Sequence[ColumnDef],
    path: Path,
) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([header for _key, header in columns])
        for record in rows:
            writer.writerow(_row_values(record, columns))
    return len(rows)


def _write_case_info_sheet(sheet, case_info: Dict[str, Any], integrity: Optional[Dict[str, Any]] = None) -> None:
    sheet.title = "Case Info"
    rows = [
        ("Case Number", case_info.get("case_number")),
        ("Case Name", case_info.get("case_name")),
        ("Examiner", case_info.get("examiner_name")),
        ("Organization", case_info.get("organization")),
        ("Description", case_info.get("description")),
        ("Created", case_info.get("created_at")),
        ("Updated", case_info.get("updated_at")),
    ]
    integrity = integrity or case_info.get("integrity") or {}
    if integrity:
        rows.extend(
            [
                ("Case MD5", integrity.get("case_md5")),
                ("Case SHA-1", integrity.get("case_sha1")),
                ("Evidence Count", integrity.get("evidence_count")),
                ("Total Size", _format_file_size(int(integrity.get("total_bytes") or 0))),
                ("Integrity Computed", integrity.get("computed_at")),
            ]
        )
    for label, value in rows:
        sheet.append([label, value])


def export_rows_excel(
    rows: Sequence[Dict[str, Any]],
    columns: Sequence[ColumnDef],
    path: Path,
    *,
    sheet_name: str = "Data",
    case_info: Optional[Dict[str, Any]] = None,
    integrity: Optional[Dict[str, Any]] = None,
    extra_sheets: Optional[Sequence[Tuple[str, Sequence[Dict[str, Any]], Sequence[ColumnDef]]]] = None,
) -> int:
    if Workbook is None:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")
    workbook = Workbook()
    data_sheet = workbook.active
    data_sheet.title = sheet_name[:31]
    data_sheet.append([header for _key, header in columns])
    for record in rows:
        data_sheet.append(_row_values(record, columns))

    if case_info:
        info_sheet = workbook.create_sheet("Case Info", 0)
        _write_case_info_sheet(info_sheet, case_info, integrity=integrity)

    for name, sheet_rows, sheet_columns in extra_sheets or ():
        sheet = workbook.create_sheet(name[:31])
        sheet.append([header for _key, header in sheet_columns])
        for record in sheet_rows:
            sheet.append(_row_values(record, sheet_columns))

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return len(rows)


def export_rows_pdf(
    rows: Sequence[Dict[str, Any]],
    columns: Sequence[ColumnDef],
    path: Path,
    *,
    title: str = "Export",
    case_info: Optional[Dict[str, Any]] = None,
    integrity: Optional[Dict[str, Any]] = None,
    max_rows: int = 500,
    pdf_columns: Optional[Sequence[ColumnDef]] = None,
) -> int:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("reportlab is not installed. Run: pip install reportlab") from exc

    display_columns = list(pdf_columns or columns[: min(7, len(columns))])
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(
        str(path),
        pagesize=landscape(A4),
        leftMargin=1.0 * cm,
        rightMargin=1.0 * cm,
        topMargin=1.0 * cm,
        bottomMargin=1.0 * cm,
    )
    story: List[Any] = [Paragraph(f"<b>{_safe_text(title, 120)}</b>", styles["Heading2"]), Spacer(1, 0.2 * cm)]

    if case_info:
        info_lines = [
            f"Case: {_safe_text(case_info.get('case_number'))} — {_safe_text(case_info.get('case_name'))}",
            f"Examiner: {_safe_text(case_info.get('examiner_name'))} ({_safe_text(case_info.get('organization'))})",
        ]
        integrity = integrity or case_info.get("integrity") or {}
        if integrity:
            info_lines.append(
                f"Case MD5: {_safe_text(integrity.get('case_md5'))} | SHA-1: {_safe_text(integrity.get('case_sha1'))}"
            )
        for line in info_lines:
            story.append(Paragraph(line, styles["Normal"]))
        story.append(Spacer(1, 0.25 * cm))

    shown = list(rows[:max_rows])
    table_rows = [[header for _key, header in display_columns]]
    for record in shown:
        table_rows.append([_safe_text(record.get(key), 80) for key, _header in display_columns])

    table = Table(table_rows, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(table)
    if len(rows) > max_rows:
        story.append(Spacer(1, 0.15 * cm))
        story.append(
            Paragraph(
                f"<i>Showing first {max_rows} of {len(rows)} rows. Use Excel or CSV for the full export.</i>",
                styles["Normal"],
            )
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.build(story)
    return len(shown)


def export_rows(
    rows: Sequence[Dict[str, Any]],
    columns: Sequence[ColumnDef],
    path: Path,
    fmt: str,
    *,
    title: str = "Export",
    case_info: Optional[Dict[str, Any]] = None,
    integrity: Optional[Dict[str, Any]] = None,
    sheet_name: str = "Data",
    extra_sheets: Optional[Sequence[Tuple[str, Sequence[Dict[str, Any]], Sequence[ColumnDef]]]] = None,
    pdf_columns: Optional[Sequence[ColumnDef]] = None,
) -> int:
    fmt = (fmt or "csv").lower()
    if fmt == "csv":
        return export_rows_csv(rows, columns, path)
    if fmt in {"excel", "xlsx"}:
        return export_rows_excel(
            rows,
            columns,
            path,
            sheet_name=sheet_name,
            case_info=case_info,
            integrity=integrity,
            extra_sheets=extra_sheets,
        )
    if fmt == "pdf":
        return export_rows_pdf(
            rows,
            columns,
            path,
            title=title,
            case_info=case_info,
            integrity=integrity,
            pdf_columns=pdf_columns,
        )
    raise ValueError(f"Unsupported export format: {fmt}")
