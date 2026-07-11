"""Acquisition Diagnostics viewer (Phase 7.9)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.acquisition.diagnostics_export import export_diagnostics_csv, export_diagnostics_json
from core.acquisition.diagnostics_report import build_acquisition_diagnostics_report
from core.acquisition.diagnostics import AcquisitionDiagnosticsCollector
from database.case_manager import CaseManager


class AcquisitionDiagnosticsViewer(QMainWindow):
    """Display transfer metrics, artifact status, failures, and chat acquisition diagnostics."""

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
        self.db_path = db_path
        self.report: Dict[str, Any] = {}

        self.setWindowTitle(f"Acquisition Diagnostics — {case_number}")
        self.resize(1200, 820)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        header = QHBoxLayout()
        title = QLabel("Acquisition Diagnostics")
        title.setObjectName("page-title")
        header.addWidget(title)
        header.addStretch()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.load_report)
        export_json_btn = QPushButton("Export JSON")
        export_json_btn.clicked.connect(self._export_json)
        export_csv_btn = QPushButton("Export CSV")
        export_csv_btn.clicked.connect(self._export_csv)
        header.addWidget(refresh_btn)
        header.addWidget(export_json_btn)
        header.addWidget(export_csv_btn)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.layout = QVBoxLayout(content)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.layout.addWidget(self.summary_label)

        self.performance_label = QLabel("")
        self.performance_label.setWordWrap(True)
        self.layout.addWidget(self._wrap("Performance Metrics", self.performance_label))

        self.artifact_table = self._table(["Application", "Path", "Discovery", "Attempted", "Success", "Bytes", "Time", "Reason"])
        self.layout.addWidget(self._wrap("Artifact Status", self.artifact_table))

        self.failure_table = self._table(["Path", "Reason", "Collector"])
        self.layout.addWidget(self._wrap("Failures", self.failure_table))

        self.chat_table = self._table(
            ["App", "DB", "WAL", "Backup", "Media", "Parser", "Result", "Action", "Reason"]
        )
        self.layout.addWidget(self._wrap("Chat Acquisition Status", self.chat_table))

        self.suggestions_label = QLabel("")
        self.suggestions_label.setWordWrap(True)
        self.layout.addWidget(self._wrap("Optimization Suggestions", self.suggestions_label))

        self.integrity_label = QLabel("")
        self.integrity_label.setWordWrap(True)
        self.layout.addWidget(self._wrap("Evidence Integrity", self.integrity_label))

        scroll.setWidget(content)
        root.addWidget(scroll)
        self.load_report()

    def _wrap(self, title: str, widget: QWidget) -> QGroupBox:
        group = QGroupBox(title)
        layout = QVBoxLayout(group)
        layout.addWidget(widget)
        return group

    def _table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        return table

    def _device_root(self) -> Optional[Path]:
        if not self.device_uid:
            return None
        case_manager = CaseManager()
        device_root = case_manager._case_dir(self.case_number) / "devices" / self.device_uid
        return device_root if device_root.exists() else None

    def load_report(self) -> None:
        device_root = self._device_root()
        if not device_root:
            QMessageBox.warning(self, "Device Required", "Device diagnostics path not found.")
            return

        diag_path = device_root / "acquisition_diagnostics.json"
        if diag_path.exists():
            self.report = json.loads(diag_path.read_text(encoding="utf-8"))
        else:
            summary_path = device_root / "acquisition_summary.json"
            summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
            collector = AcquisitionDiagnosticsCollector(self.case_number, self.device_uid or "")
            collector.stage_timings = summary.get("stage_results", {})
            self.report = build_acquisition_diagnostics_report(
                collector,
                evidence_index=[],
                skip_log=summary.get("skip_log") or (summary.get("coverage_report") or {}).get("skip_log") or [],
                capability_report=summary.get("capability_report"),
                coverage_report=summary.get("coverage_report"),
                messaging_result=summary.get("messaging_status"),
                integrity_verification=summary.get("integrity_verification"),
                db_path=self.db_path,
            )
        self._render()

    def _render(self) -> None:
        report = self.report
        perf = report.get("performance_metrics") or {}
        self.summary_label.setText(
            f"Artifacts: {report.get('artifact_count', 0)} · "
            f"Success: {report.get('success_count', 0)} · "
            f"Failures: {report.get('failure_count', 0)} · "
            f"Elapsed: {report.get('elapsed_seconds', perf.get('elapsed_seconds', 0))}s"
        )
        self.performance_label.setText(
            f"Throughput: {perf.get('acquisition_throughput_mbps', 0)} MB/s · "
            f"Files/s: {perf.get('files_per_second', 0)} · "
            f"Evidence registration: {perf.get('evidence_registration_speed', 0)}/s · "
            f"Timeline: {perf.get('timeline_events_per_second', 0)} events/s · "
            f"Trails: {perf.get('trails_per_second', 0)}/s · "
            f"Parser: {perf.get('parser_messages_per_second', 0)} msg/s"
        )

        artifacts = report.get("artifacts") or []
        self._fill(
            self.artifact_table,
            [
                [
                    a.get("application", ""),
                    a.get("artifact_path", ""),
                    a.get("discovery_result", ""),
                    "Yes" if a.get("acquisition_attempted") else "No",
                    "Yes" if a.get("success") else "No",
                    str(a.get("bytes_transferred", 0)),
                    str(a.get("elapsed_seconds", 0)),
                    a.get("failure_reason") or "",
                ]
                for a in artifacts[:500]
            ],
        )

        analysis = report.get("analysis") or {}
        self._fill(
            self.failure_table,
            [[f.get("path", ""), f.get("reason", ""), f.get("collector", "")] for f in analysis.get("failed_paths", [])],
        )

        self._fill(
            self.chat_table,
            [
                [
                    c.get("display_name", ""),
                    "Yes" if c.get("database_found") else "No",
                    "Yes" if c.get("wal_found") else "No",
                    "Yes" if c.get("backup_found") else "No",
                    "Yes" if c.get("media_found") else "No",
                    "Yes" if c.get("parser_executed") else "No",
                    c.get("parser_result", ""),
                    c.get("recommended_next_action", ""),
                    c.get("failure_reason", ""),
                ]
                for c in report.get("chat_diagnostics") or []
            ],
        )

        suggestions = report.get("optimization_suggestions") or []
        self.suggestions_label.setText(
            "\n".join(f"• [{s.get('category', '')}] {s.get('finding', '')} — {s.get('suggestion', '')}" for s in suggestions)
            or "No suggestions."
        )

        integrity = report.get("integrity_validation") or {}
        self.integrity_label.setText(
            f"Integrity score: {integrity.get('integrity_score', 'n/a')} · "
            f"Duplicates (hash): {len(integrity.get('duplicate_by_hash', []))} · "
            f"Timeline orphans: {integrity.get('timeline_linkage', {}).get('orphan_count', 0)} · "
            f"Parser orphans: {integrity.get('parser_linkage', {}).get('orphan_count', 0)} · "
            f"Hash verified: {integrity.get('hash_verification', {}).get('verified', 0)}"
        )

    def _fill(self, table: QTableWidget, rows: list[list[str]]) -> None:
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                table.setItem(r, c, QTableWidgetItem(str(value)))

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Diagnostics JSON", "acquisition_diagnostics.json", "JSON (*.json)")
        if path:
            export_diagnostics_json(self.report, path)
            QMessageBox.information(self, "Export Complete", f"Saved to {path}")

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Diagnostics CSV", "acquisition_diagnostics.csv", "CSV (*.csv)")
        if path:
            export_diagnostics_csv(self.report, path)
            QMessageBox.information(self, "Export Complete", f"Saved to {path}")
