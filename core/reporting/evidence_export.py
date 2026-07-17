"""Export evidence metadata and artifacts to CSV, Excel, PDF, or raw files."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from openpyxl import Workbook
except ImportError:  # pragma: no cover
    Workbook = None  # type: ignore


def _format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"


def _resolve_evidence_file_path(
    record: Dict[str, Any],
    *,
    device_root: Optional[Path] = None,
) -> Path:
    candidates: List[Path] = []
    for key in ("destination_path", "path"):
        raw = str(record.get(key) or "").strip()
        if not raw:
            continue
        path = Path(raw)
        candidates.append(path)
        if device_root is not None:
            if not path.is_absolute():
                candidates.append(device_root / raw)
                candidates.append(device_root / "evidence" / raw.lstrip("/\\"))
            else:
                try:
                    rel = path.relative_to(device_root)
                    candidates.append(device_root / rel)
                except ValueError:
                    pass
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0] if candidates else Path()


EVIDENCE_EXPORT_FIELDS: Tuple[str, ...] = (
    "id",
    "filename",
    "category",
    "extension",
    "size",
    "sha256",
    "md5",
    "path",
    "destination_path",
    "created_time",
    "modified_time",
    "acquired_time",
    "collector_name",
    "integrity_status",
    "deleted_flag",
    "recovered_flag",
    "bookmark_flag",
    "device_uid",
    "case_number",
)

EVIDENCE_EXPORT_HEADERS: Tuple[str, ...] = (
    "Evidence ID",
    "Filename",
    "Category",
    "Extension",
    "Size (bytes)",
    "SHA-256",
    "MD5",
    "Path",
    "Destination Path",
    "Created",
    "Modified",
    "Acquired",
    "Collector",
    "Integrity",
    "Deleted",
    "Recovered",
    "Bookmarked",
    "Device UID",
    "Case Number",
)


def _safe_text(value: Any, limit: int = 240) -> str:
    text = str(value if value is not None else "").replace("\r", " ").replace("\n", " ").strip()
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def _record_row(record: Dict[str, Any]) -> List[Any]:
    return [
        record.get("id"),
        record.get("filename"),
        record.get("category"),
        record.get("extension"),
        record.get("size"),
        record.get("sha256"),
        record.get("md5"),
        record.get("path"),
        record.get("destination_path"),
        record.get("created_time"),
        record.get("modified_time"),
        record.get("acquired_time"),
        record.get("collector_name"),
        record.get("integrity_status"),
        bool(record.get("deleted_flag")),
        bool(record.get("recovered_flag")),
        bool(record.get("bookmark_flag")),
        record.get("device_uid"),
        record.get("case_number"),
    ]


def export_evidence_csv(records: Sequence[Dict[str, Any]], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(EVIDENCE_EXPORT_HEADERS)
        for record in records:
            writer.writerow(_record_row(record))
    return len(records)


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


def export_evidence_excel(
    records: Sequence[Dict[str, Any]],
    path: Path,
    *,
    case_info: Optional[Dict[str, Any]] = None,
    integrity: Optional[Dict[str, Any]] = None,
    custody_events: Optional[Iterable[Dict[str, Any]]] = None,
) -> int:
    if Workbook is None:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")
    workbook = Workbook()
    evidence_sheet = workbook.active
    evidence_sheet.title = "Evidence"
    evidence_sheet.append(list(EVIDENCE_EXPORT_HEADERS))
    for record in records:
        evidence_sheet.append(_record_row(record))

    if case_info:
        info_sheet = workbook.create_sheet("Case Info", 0)
        _write_case_info_sheet(info_sheet, case_info, integrity=integrity)

    if custody_events:
        custody_sheet = workbook.create_sheet("Custody")
        custody_sheet.append(["Timestamp", "Event Type", "Message"])
        for event in custody_events:
            custody_sheet.append(
                [
                    event.get("timestamp"),
                    event.get("event_type"),
                    event.get("event_message"),
                ]
            )

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return len(records)


def export_evidence_pdf(
    records: Sequence[Dict[str, Any]],
    path: Path,
    *,
    title: str = "Evidence Export",
    case_info: Optional[Dict[str, Any]] = None,
    integrity: Optional[Dict[str, Any]] = None,
    max_rows: int = 500,
) -> int:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("reportlab is not installed. Run: pip install reportlab") from exc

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
            info_lines.append(
                f"Evidence: {integrity.get('evidence_count', len(records))} file(s), "
                f"{_format_file_size(int(integrity.get('total_bytes') or 0))}"
            )
        for line in info_lines:
            story.append(Paragraph(line, styles["Normal"]))
        story.append(Spacer(1, 0.25 * cm))

    shown = list(records[:max_rows])
    table_rows = [["ID", "Filename", "Category", "Size", "SHA-256", "MD5", "Acquired"]]
    for record in shown:
        table_rows.append(
            [
                _safe_text(record.get("id"), 12),
                _safe_text(record.get("filename"), 40),
                _safe_text(record.get("category"), 24),
                _safe_text(record.get("size"), 12),
                _safe_text(record.get("sha256"), 24),
                _safe_text(record.get("md5"), 20),
                _safe_text(record.get("acquired_time"), 20),
            ]
        )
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
    if len(records) > max_rows:
        story.append(Spacer(1, 0.15 * cm))
        story.append(
            Paragraph(
                f"<i>Showing first {max_rows} of {len(records)} records. Use Excel or CSV for the full inventory.</i>",
                styles["Normal"],
            )
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.build(story)
    return len(shown)


def export_artifact_file(
    record: Dict[str, Any],
    path: Path,
    *,
    device_root: Optional[Path] = None,
) -> None:
    source = _resolve_evidence_file_path(record, device_root=device_root)
    if not source.is_file():
        raise FileNotFoundError(f"Artifact file is not available: {source}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.read_bytes())
