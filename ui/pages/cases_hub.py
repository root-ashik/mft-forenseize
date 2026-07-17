"""Cases management — inline workspace page."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class CasesHubPage(QWidget):
    new_case_requested = Signal()
    open_case_requested = Signal()
    close_case_requested = Signal()
    refresh_integrity_requested = Signal(str)
    export_case_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._case_list_provider: Optional[Callable[[], list]] = None
        self._integrity_provider: Optional[Callable[[str], dict]] = None
        self._selected_case_number: Optional[str] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        title = QLabel("Cases")
        title.setObjectName("page-title")
        subtitle = QLabel("Create, open, and manage forensic cases. Each case has a single MD5 and SHA-1 digest over its evidence inventory.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        actions = QHBoxLayout()
        new_btn = QPushButton("New Case")
        new_btn.setObjectName("primary-btn")
        new_btn.clicked.connect(self.new_case_requested.emit)
        open_btn = QPushButton("Open Case")
        open_btn.setObjectName("action-btn")
        open_btn.clicked.connect(self.open_case_requested.emit)
        close_btn = QPushButton("Close Current Case")
        close_btn.clicked.connect(self.close_case_requested.emit)
        actions.addWidget(new_btn)
        actions.addWidget(open_btn)
        actions.addWidget(close_btn)
        actions.addStretch()
        layout.addLayout(actions)

        self.current_case_label = QLabel("No case loaded")
        self.current_case_label.setObjectName("info-value")
        layout.addWidget(self.current_case_label)

        body = QHBoxLayout()
        self.case_list = QListWidget()
        self.case_list.currentItemChanged.connect(self._on_case_selected)
        body.addWidget(self.case_list, stretch=2)

        self.detail_panel = QFrame()
        self.detail_panel.setObjectName("card")
        detail_layout = QVBoxLayout(self.detail_panel)
        detail_layout.setContentsMargins(16, 16, 16, 16)
        detail_layout.setSpacing(10)

        self.detail_title = QLabel("Select a case")
        self.detail_title.setObjectName("hub-card-title")
        detail_layout.addWidget(self.detail_title)

        self.integrity_md5_label = QLabel("Case MD5: —")
        self.integrity_sha1_label = QLabel("Case SHA-1: —")
        self.integrity_count_label = QLabel("Evidence files: —")
        self.integrity_updated_label = QLabel("Integrity computed: —")
        for label in (
            self.integrity_md5_label,
            self.integrity_sha1_label,
            self.integrity_count_label,
            self.integrity_updated_label,
        ):
            label.setObjectName("muted")
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            detail_layout.addWidget(label)

        detail_actions = QHBoxLayout()
        self.refresh_integrity_btn = QPushButton("Refresh Hashes")
        self.refresh_integrity_btn.clicked.connect(self._request_integrity_refresh)
        self.export_case_btn = QPushButton("Export Case…")
        self.export_case_btn.clicked.connect(self._request_case_export)
        detail_actions.addWidget(self.refresh_integrity_btn)
        detail_actions.addWidget(self.export_case_btn)
        detail_actions.addStretch()
        detail_layout.addLayout(detail_actions)
        detail_layout.addStretch()
        body.addWidget(self.detail_panel, stretch=3)
        layout.addLayout(body, stretch=1)

    def set_case_list_provider(self, provider: Callable[[], list]) -> None:
        self._case_list_provider = provider

    def set_integrity_provider(self, provider: Callable[[str], dict]) -> None:
        self._integrity_provider = provider

    def refresh(self, *, current_case: Optional[str] = None) -> None:
        if current_case:
            self.current_case_label.setText(f"Current case: {current_case}")
        else:
            self.current_case_label.setText("No case loaded")

        selected_number = self._selected_case_number
        self.case_list.blockSignals(True)
        self.case_list.clear()
        if self._case_list_provider is None:
            self.case_list.blockSignals(False)
            return

        target_row = 0
        for index, case in enumerate(self._case_list_provider()):
            number = case.get("case_number", "Unknown")
            name = case.get("case_name", "")
            item = QListWidgetItem(f"{number} — {name}")
            item.setData(Qt.ItemDataRole.UserRole, number)
            self.case_list.addItem(item)
            if number == selected_number or (selected_number is None and number == current_case):
                target_row = index
        self.case_list.blockSignals(False)

        if self.case_list.count():
            self.case_list.setCurrentRow(target_row)
        else:
            self._show_integrity({})

    def show_integrity_for_case(self, case_number: str, integrity: dict) -> None:
        if case_number == self._selected_case_number:
            self._show_integrity(integrity)

    def _on_case_selected(self, current: Optional[QListWidgetItem], _previous: Optional[QListWidgetItem]) -> None:
        if current is None:
            self._selected_case_number = None
            self._show_integrity({})
            return
        case_number = str(current.data(Qt.ItemDataRole.UserRole) or "")
        self._selected_case_number = case_number
        self.detail_title.setText(f"Case {case_number}")
        integrity = {}
        if self._integrity_provider is not None:
            try:
                integrity = self._integrity_provider(case_number) or {}
            except Exception:
                integrity = {}
        self._show_integrity(integrity)

    def _show_integrity(self, integrity: dict) -> None:
        self.integrity_md5_label.setText(f"Case MD5: {integrity.get('case_md5') or '—'}")
        self.integrity_sha1_label.setText(f"Case SHA-1: {integrity.get('case_sha1') or '—'}")
        count = integrity.get("evidence_count")
        self.integrity_count_label.setText(
            f"Evidence files: {count:,}" if count is not None else "Evidence files: —"
        )
        self.integrity_updated_label.setText(
            f"Integrity computed: {integrity.get('computed_at') or 'Not computed yet'}"
        )
        enabled = bool(self._selected_case_number)
        self.refresh_integrity_btn.setEnabled(enabled)
        self.export_case_btn.setEnabled(enabled)

    def _request_integrity_refresh(self) -> None:
        if self._selected_case_number:
            self.refresh_integrity_requested.emit(self._selected_case_number)

    def _request_case_export(self) -> None:
        if self._selected_case_number:
            self.export_case_requested.emit(self._selected_case_number)
