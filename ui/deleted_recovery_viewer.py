"""Deleted data recovery viewer — browse and preview recovered files."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.recovery.recovery_engine import source_label
from core.recovery.recovery_service import FILE_TYPE_FILTERS, DeletedRecoveryService
from core.reporting.tabular_export import export_rows
from core.reporting.evidence_export import export_artifact_file
from core.reporting.view_rows import RECOVERED_COLUMNS, recovered_rows
from database.case_manager import CaseManager
from ui.data_export_actions import _load_case_context
from ui.evidence_export_dialog import DataExportDialog
from ui.evidence_viewer.preview_panel import PreviewPanel
from ui.evidence_viewer.query_builder import format_file_size


class DeletedRecoveryViewer(QMainWindow):
    """Browse recovered/deleted files with type and source filters plus preview."""

    def __init__(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        db_path: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.service = DeletedRecoveryService(db_path=db_path)
        self.records: List[Dict] = []
        self.filtered_records: List[Dict] = []

        self.setWindowTitle(f"Deleted Recovery — {case_number}")
        self.resize(1280, 820)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Deleted Data Recovery")
        title.setObjectName("page-title")
        subtitle = QLabel(f"Case {case_number} · Device {device_uid or 'all'}")
        subtitle.setObjectName("subtitle")
        title_block = QVBoxLayout()
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block)
        header.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)
        export_btn = QPushButton("Export…")
        export_btn.clicked.connect(self._export_data)
        header.addWidget(export_btn)
        root.addLayout(header)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("File Type:"))
        self.type_filter = QComboBox()
        for key, label in FILE_TYPE_FILTERS.items():
            self.type_filter.addItem(label, key)
        self.type_filter.currentIndexChanged.connect(self._apply_filters)
        controls.addWidget(self.type_filter)

        controls.addWidget(QLabel("Source:"))
        self.source_filter = QComboBox()
        self.source_filter.addItem("All Sources", "all")
        self.source_filter.currentIndexChanged.connect(self._apply_filters)
        controls.addWidget(self.source_filter)

        controls.addSpacing(12)
        controls.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filename, path, or recovery source")
        self.search_input.textChanged.connect(self._apply_filters)
        controls.addWidget(self.search_input, stretch=1)
        root.addLayout(controls)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        root.addWidget(self.summary_label)

        splitter = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Filename", "Type", "Source", "Size", "Modified", "Original Path"]
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        splitter.addWidget(self.table)

        self.preview = PreviewPanel()
        splitter.addWidget(self.preview)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

        self.refresh()

    def _reset_preview(self) -> None:
        self.preview.status_label.setText("No file selected")
        self.preview.stack.setCurrentWidget(self.preview.placeholder)

    def _evidence_root(self) -> Optional[Path]:
        if not self.case_number or not self.device_uid:
            return None
        return CaseManager().cases_root / self.case_number / "devices" / self.device_uid / "evidence"

    def refresh(self) -> None:
        self.records = self.service.load_recovered_records(self.case_number, self.device_uid)
        evidence_root = self._evidence_root()
        manifest = self.service.load_manifest(evidence_root) if evidence_root else None
        summary = self.service.summarize(self.records, manifest)

        self._populate_source_filter(summary.get("by_source", {}))
        if not self.records and (manifest is None or manifest.total_files == 0):
            self.summary_label.setText(
                "No recovered files found. Run acquisition with Full Device profile (Deleted Recovery stage)."
            )
            self._render_table([])
            self._reset_preview()
            return

        self.summary_label.setText(
            f"Recovered {summary['total_files']} file(s) · "
            f"{format_file_size(summary['total_bytes'])} · "
            f"Locations scanned {summary.get('locations_scanned', 0)}"
        )
        self._apply_filters()

    def _populate_source_filter(self, by_source: Dict[str, int]) -> None:
        current = self.source_filter.currentData()
        self.source_filter.blockSignals(True)
        self.source_filter.clear()
        self.source_filter.addItem("All Sources", "all")
        for source_key in sorted(by_source):
            count = by_source[source_key]
            self.source_filter.addItem(f"{source_label(source_key)} ({count})", source_key)
        restore_index = max(0, self.source_filter.findData(current))
        self.source_filter.setCurrentIndex(restore_index)
        self.source_filter.blockSignals(False)

    def _apply_filters(self) -> None:
        self.filtered_records = self.service.filter_records(
            self.records,
            file_type=self.type_filter.currentData(),
            source_key=self.source_filter.currentData(),
            query=self.search_input.text(),
        )
        self._render_table(self.filtered_records)

    def _render_table(self, rows: List[Dict]) -> None:
        self.table.setRowCount(len(rows))
        for row_index, record in enumerate(rows):
            values = [
                record.get("filename") or Path(str(record.get("path", ""))).name,
                (record.get("_recovery_kind") or "other").title(),
                record.get("_recovery_source_label") or source_label(record.get("_recovery_source", "other")),
                format_file_size(int(record.get("size") or 0)),
                record.get("modified_time") or "—",
                record.get("source_path") or "—",
            ]
            for column_index, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column_index == 3:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row_index, column_index, item)
        if rows:
            self.table.selectRow(0)
        else:
            self.preview.status_label.setText("No file selected")
            self.preview.stack.setCurrentWidget(self.preview.placeholder)

    def _on_selection_changed(self) -> None:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            self._reset_preview()
            return
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self.filtered_records):
            return
        record = self.filtered_records[row_index]
        path = record.get("path") or record.get("destination_path")
        if not path or not Path(path).exists():
            QMessageBox.information(self, "File Missing", "The recovered file is not available on disk.")
            self._reset_preview()
            return
        self.preview.show_record(record)

    def _selected_record(self) -> Optional[Dict]:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self.filtered_records):
            return None
        return self.filtered_records[row_index]

    def _export_data(self) -> None:
        scopes = [DataExportDialog.SCOPE_CURRENT_VIEW, DataExportDialog.SCOPE_ALL]
        default_scope = DataExportDialog.SCOPE_CURRENT_VIEW
        if self._selected_record() is not None:
            scopes.insert(0, DataExportDialog.SCOPE_SELECTED)
            default_scope = DataExportDialog.SCOPE_SELECTED

        dialog = DataExportDialog(
            available_scopes=scopes,
            default_scope=default_scope,
            title=f"Export Recovered Files — {self.case_number}",
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected file",
                DataExportDialog.SCOPE_CURRENT_VIEW: "Current filtered view",
                DataExportDialog.SCOPE_ALL: "All recovered files",
            },
            include_raw=True,
            parent=self,
        )
        if dialog.exec() != dialog.DialogCode.Accepted:
            return

        scope = dialog.selected_scope()
        fmt = dialog.selected_format()
        if scope == DataExportDialog.SCOPE_SELECTED:
            records = [self._selected_record()] if self._selected_record() else []
        elif scope == DataExportDialog.SCOPE_ALL:
            records = list(self.records)
        else:
            records = list(self.filtered_records)

        if not records:
            QMessageBox.information(self, "Export", "Nothing to export for the selected scope.")
            return

        if fmt == "raw":
            record = records[0] if records else None
            if not record:
                return
            path, _ = QFileDialog.getSaveFileName(self, "Export Original File", record.get("filename") or "recovered_file")
            if not path:
                return
            try:
                device_root = self._evidence_root()
                device_root = device_root.parent if device_root else None
                export_artifact_file(record, Path(path), device_root=device_root)
            except Exception as exc:
                QMessageBox.warning(self, "Export Failed", str(exc))
                return
            QMessageBox.information(self, "Export", f"Exported original file to:\n{path}")
            return

        filter_map = {
            "csv": "CSV Files (*.csv)",
            "excel": "Excel Files (*.xlsx)",
            "pdf": "PDF Files (*.pdf)",
        }
        if fmt not in filter_map:
            QMessageBox.warning(self, "Export", f"Unsupported format: {fmt}")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Recovered Files",
            f"{self.case_number}_recovered.{fmt if fmt != 'excel' else 'xlsx'}",
            filter_map[fmt],
        )
        if not path:
            return
        case_info, integrity = _load_case_context(self.case_number)
        try:
            count = export_rows(
                recovered_rows(records),
                RECOVERED_COLUMNS,
                Path(path),
                fmt,
                title=f"Recovered Files — {self.case_number}",
                case_info=case_info,
                integrity=integrity,
                sheet_name="Recovered",
                pdf_columns=RECOVERED_COLUMNS[:6],
            )
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))
            return
        QMessageBox.information(self, "Export", f"Exported {count:,} row(s) to:\n{path}")
