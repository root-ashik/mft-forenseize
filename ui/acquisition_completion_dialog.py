"""Post-acquisition completion dialog (Phase 10.1.6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)


class CompletionAction(Enum):
    NONE = "none"
    OPEN_EVIDENCE_VIEWER = "open_evidence_viewer"
    OPEN_REPORTS = "open_reports"
    START_NEW_ACQUISITION = "start_new_acquisition"
    EXIT_APPLICATION = "exit_application"


@dataclass
class CompletionDialogData:
    case_number: str
    device_uid: str
    device_root: Path
    summary: Dict[str, Any] = field(default_factory=dict)
    evidence_count: int = 0
    report_paths: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class AcquisitionCompletionDialog(QDialog):
    """Let the examiner choose next steps after acquisition completes."""

    def __init__(
        self,
        *,
        data: CompletionDialogData,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._action = CompletionAction.NONE
        self._data = data
        self.setWindowTitle("Acquisition Complete")
        self.setMinimumWidth(520)
        self._build_ui()

    def chosen_action(self) -> CompletionAction:
        return self._action

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(14)

        title = QLabel("Acquisition Complete")
        title.setObjectName("page-title")
        layout.addWidget(title)

        summary = self._data.summary or {}
        lines = [
            f"Case: {self._data.case_number}",
            f"Device: {self._data.device_uid or '—'}",
            f"Files acquired: {summary.get('files_acquired', 0)}",
            f"Evidence records: {self._data.evidence_count}",
            f"Reports available: {len(self._data.report_paths)}",
        ]
        quality = summary.get("quality_score") or {}
        if quality:
            lines.append(f"Quality score: {quality.get('score', 0)}/100 ({quality.get('grade', '-')})")

        message = QLabel("\n".join(lines))
        message.setObjectName("subtitle")
        message.setWordWrap(True)
        layout.addWidget(message)

        if self._data.warnings:
            warning_card = QFrame(self)
            warning_card.setObjectName("card")
            warning_layout = QVBoxLayout(warning_card)
            warning_title = QLabel("Warnings")
            warning_title.setObjectName("section-title")
            warning_layout.addWidget(warning_title)
            for warning in self._data.warnings:
                warning_layout.addWidget(QLabel(f"• {warning}"))
            layout.addWidget(warning_card)

        button_row = QHBoxLayout()
        button_row.setSpacing(10)

        viewer_btn = QPushButton("Open Evidence Viewer")
        viewer_btn.setObjectName("primary-btn")
        viewer_btn.clicked.connect(lambda: self._choose(CompletionAction.OPEN_EVIDENCE_VIEWER))
        button_row.addWidget(viewer_btn)

        reports_btn = QPushButton("Open Reports")
        reports_btn.clicked.connect(lambda: self._choose(CompletionAction.OPEN_REPORTS))
        button_row.addWidget(reports_btn)

        new_btn = QPushButton("Start New Acquisition")
        new_btn.clicked.connect(lambda: self._choose(CompletionAction.START_NEW_ACQUISITION))
        button_row.addWidget(new_btn)

        exit_btn = QPushButton("Exit")
        exit_btn.clicked.connect(lambda: self._choose(CompletionAction.EXIT_APPLICATION))
        button_row.addWidget(exit_btn)

        layout.addLayout(button_row)

    def _choose(self, action: CompletionAction) -> None:
        self._action = action
        self.accept()
