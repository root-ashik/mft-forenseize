"""Validation Lab dashboard (Phase 7.8)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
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

from core.utils.logger import get_logger
from core.validation.analytics import ValidationAnalytics
from core.validation.export import export_validation_csv, export_validation_json
from core.validation.validation_engine import ValidationEngine

logger = get_logger(__name__)


class ValidationViewer(QMainWindow):
    """Investigator-friendly validation and acquisition intelligence dashboard."""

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
        self.engine = ValidationEngine(db_path=db_path)
        self.analytics = ValidationAnalytics(db_path=db_path)
        self.report = None

        self.setWindowTitle(f"Validation Lab — {case_number}")
        self.resize(1200, 820)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Android Validation Lab")
        title.setObjectName("page-title")
        subtitle = QLabel(f"Case {case_number} · Device {device_uid or 'all'}")
        subtitle.setObjectName("subtitle")
        title_block = QVBoxLayout()
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block)
        header.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_report)
        export_json_btn = QPushButton("Export JSON")
        export_json_btn.clicked.connect(self._export_json)
        export_csv_btn = QPushButton("Export CSV")
        export_csv_btn.clicked.connect(self._export_csv)
        header.addWidget(refresh_btn)
        header.addWidget(export_json_btn)
        header.addWidget(export_csv_btn)
        root.addLayout(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setSpacing(16)
        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)

        self.coverage_grid = QGridLayout()
        coverage_group = QGroupBox("Coverage")
        coverage_group.setLayout(self.coverage_grid)
        self.content_layout.addWidget(coverage_group)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        self.content_layout.addWidget(self.summary_label)

        self.missing_table = self._make_table(
            ["Application", "Artifact", "Status", "Reason", "Method", "Next Step"]
        )
        self.content_layout.addWidget(self._wrap_group("Missing Artifacts", self.missing_table))

        self.recover_table = self._make_table(
            [
                "Application",
                "Database",
                "Backup",
                "Media",
                "Parser Ready",
                "Recoverability",
                "Workflow",
                "Reason",
            ]
        )
        self.content_layout.addWidget(self._wrap_group("Chat Recoverability", self.recover_table))

        self.parser_table = self._make_table(
            ["Parser", "Status", "Evidence", "Parsed", "Missing Dependencies"]
        )
        self.content_layout.addWidget(self._wrap_group("Parser Readiness", self.parser_table))

        self.quality_label = QLabel("")
        self.quality_label.setWordWrap(True)
        self.content_layout.addWidget(self._wrap_group("Acquisition Quality", self.quality_label))

        self.timeline_label = QLabel("")
        self.timeline_label.setWordWrap(True)
        self.content_layout.addWidget(self._wrap_group("Timeline Completeness", self.timeline_label))

        self.evidence_label = QLabel("")
        self.evidence_label.setWordWrap(True)
        self.content_layout.addWidget(self._wrap_group("Evidence Counts", self.evidence_label))

        self.content_layout.addStretch()
        self.refresh_report()

    def _make_table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers), self)
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        return table

    def _wrap_group(self, title: str, widget: QWidget) -> QGroupBox:
        group = QGroupBox(title)
        layout = QVBoxLayout(group)
        layout.addWidget(widget)
        return group

    def refresh_report(self) -> None:
        if not self.device_uid:
            QMessageBox.warning(self, "Device Required", "Select a device to run validation.")
            return
        try:
            self.report = self.engine.build_report(self.case_number, self.device_uid)
            self.analytics.record_report(self.report)
            self._render_report()
        except Exception as exc:
            logger.exception("Validation report failed")
            QMessageBox.critical(self, "Validation Error", str(exc))

    def _render_report(self) -> None:
        report = self.report
        if report is None:
            return

        while self.coverage_grid.count():
            item = self.coverage_grid.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        self.coverage_grid.addWidget(self._coverage_card("Overall", report.overall_coverage_percent), 0, 0)
        for index, score in enumerate(report.coverage_scores):
            row = (index + 1) // 4
            col = (index + 1) % 4
            self.coverage_grid.addWidget(
                self._coverage_card(score.domain, score.percentage, score.acquired, score.discovered),
                row,
                col,
            )

        missing_count = sum(1 for item in report.missing_artifacts if item.status == "Missing")
        self.summary_label.setText(
            f"Generated {report.generated_at} · {missing_count} missing artifacts · "
            f"{report.evidence_counts.get('total', 0)} evidence files"
        )

        self._fill_table(
            self.missing_table,
            [
                [
                    item.application,
                    item.artifact_name,
                    item.status,
                    item.reason,
                    item.acquisition_method_attempted,
                    item.recommended_next_step,
                ]
                for item in report.missing_artifacts
                if item.status in ("Missing", "Not Discovered")
            ],
        )

        self._fill_table(
            self.recover_table,
            [
                [
                    chat.display_name,
                    "Yes" if chat.database_available else "No",
                    "Yes" if chat.backup_available else "No",
                    "Yes" if chat.media_available else "No",
                    "Yes" if chat.parser_ready else "No",
                    chat.recoverability,
                    chat.recommended_workflow,
                    chat.reason,
                ]
                for chat in report.chat_recoverability
            ],
        )

        self._fill_table(
            self.parser_table,
            [
                [
                    parser.display_name,
                    parser.status,
                    str(parser.evidence_count),
                    str(parser.parsed_count),
                    "; ".join(parser.missing_dependencies),
                ]
                for parser in report.parser_readiness
            ],
        )

        quality = report.acquisition_quality.get("quality_score") or {}
        self.quality_label.setText(
            f"Quality Score: {quality.get('score', 'n/a')} ({quality.get('grade', 'n/a')})\n"
            f"Chat Readiness: {quality.get('chat_readiness', {})}"
        )

        timeline = report.timeline_completeness
        self.timeline_label.setText(
            f"Events: {timeline.get('timeline_events', 0)} · "
            f"Collectors: {timeline.get('distinct_collectors', 0)} · "
            f"Categories: {timeline.get('distinct_categories', 0)} · "
            f"Trails: {timeline.get('trail_count', 0)} · "
            f"Complete: {'Yes' if timeline.get('complete') else 'No'}"
        )

        counts = report.evidence_counts
        by_category = counts.get("by_category") or {}
        integrity = counts.get("integrity") or {}
        category_lines = ", ".join(f"{key}: {value}" for key, value in sorted(by_category.items()))
        self.evidence_label.setText(
            f"Total: {counts.get('total', 0)}\n"
            f"By category: {category_lines or 'none'}\n"
            f"Integrity — verified: {integrity.get('verified', 0)}, "
            f"mismatched: {integrity.get('mismatched', 0)}, missing: {integrity.get('missing', 0)}"
        )

    def _coverage_card(
        self, title: str, percent: float, acquired: Optional[int] = None, discovered: Optional[int] = None
    ) -> QFrame:
        frame = QFrame(self)
        frame.setObjectName("stat-card")
        layout = QVBoxLayout(frame)
        layout.addWidget(QLabel(title))
        value = QLabel(f"{percent:.1f}%")
        value.setObjectName("stat-value")
        layout.addWidget(value)
        if acquired is not None and discovered is not None:
            layout.addWidget(QLabel(f"{acquired}/{discovered} acquired"))
        return frame

    def _fill_table(self, table: QTableWidget, rows: list[list[str]]) -> None:
        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for col_index, value in enumerate(row):
                table.setItem(row_index, col_index, QTableWidgetItem(str(value)))

    def _export_json(self) -> None:
        if not self.report:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Validation JSON", "validation_report.json", "JSON (*.json)")
        if path:
            export_validation_json(self.report, Path(path))
            QMessageBox.information(self, "Export Complete", f"Saved to {path}")

    def _export_csv(self) -> None:
        if not self.report:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Validation CSV", "validation_report.csv", "CSV (*.csv)")
        if path:
            export_validation_csv(self.report, Path(path))
            QMessageBox.information(self, "Export Complete", f"Saved to {path}")
