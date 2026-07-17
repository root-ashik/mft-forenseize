"""Shared export dialog + file writer for investigation viewers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from core.reporting.tabular_export import ColumnDef, export_rows
from database.case_manager import CaseManager, load_case
from ui.evidence_export_dialog import DataExportDialog

ScopeProvider = Callable[[], List[Dict[str, Any]]]
ExtraSheetsProvider = Callable[[str], Sequence[Tuple[str, List[Dict[str, Any]], Sequence[ColumnDef]]]]


def _load_case_context(case_number: Optional[str]) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    if not case_number:
        return None, None
    case_info = load_case(case_number) or {"case_number": case_number}
    integrity = CaseManager().get_case_integrity(case_number)
    if integrity:
        case_info = dict(case_info)
        case_info["integrity"] = integrity
    return case_info, integrity


def prompt_and_export_rows(
    parent: QWidget,
    *,
    title: str,
    export_basename: str,
    columns: Sequence[ColumnDef],
    scope_providers: Dict[str, ScopeProvider],
    available_scopes: Sequence[str],
    default_scope: str,
    scope_labels: Optional[Dict[str, str]] = None,
    case_number: Optional[str] = None,
    sheet_name: str = "Data",
    extra_sheets_provider: Optional[ExtraSheetsProvider] = None,
    pdf_columns: Optional[Sequence[ColumnDef]] = None,
) -> None:
    """Show export scope/format dialog and write rows to disk."""
    dialog = DataExportDialog(
        available_scopes=list(available_scopes),
        default_scope=default_scope,
        title=title,
        scope_labels=scope_labels,
        include_raw=False,
        parent=parent,
    )
    if dialog.exec() != dialog.DialogCode.Accepted:
        return

    scope = dialog.selected_scope()
    fmt = dialog.selected_format()
    provider = scope_providers.get(scope)
    if provider is None:
        QMessageBox.warning(parent, "Export", "No data available for the selected scope.")
        return

    rows = provider()
    if not rows:
        QMessageBox.information(parent, "Export", "Nothing to export for the selected scope.")
        return

    filter_map = {
        "csv": "CSV Files (*.csv)",
        "excel": "Excel Files (*.xlsx)",
        "pdf": "PDF Files (*.pdf)",
    }
    if fmt not in filter_map:
        QMessageBox.warning(parent, "Export", f"Unsupported format: {fmt}")
        return

    default_ext = "xlsx" if fmt == "excel" else fmt
    path_text, _selected = QFileDialog.getSaveFileName(
        parent,
        title,
        f"{export_basename}.{default_ext}",
        filter_map[fmt],
    )
    if not path_text:
        return

    case_info, integrity = _load_case_context(case_number)
    extra_sheets = extra_sheets_provider(scope) if extra_sheets_provider else None
    try:
        count = export_rows(
            rows,
            columns,
            Path(path_text),
            fmt,
            title=title,
            case_info=case_info,
            integrity=integrity,
            sheet_name=sheet_name,
            extra_sheets=extra_sheets,
            pdf_columns=pdf_columns,
        )
    except Exception as exc:
        QMessageBox.warning(parent, "Export Failed", str(exc))
        return

    QMessageBox.information(parent, "Export Complete", f"Exported {count:,} row(s) to:\n{path_text}")
