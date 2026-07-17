"""Native device SMS / Messages app viewer."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.device.sms_loader import DeviceMessage, load_device_messages
from core.reporting.view_rows import MESSAGE_COLUMNS, messages_to_rows
from database.case_manager import CaseManager
from ui.data_export_actions import prompt_and_export_rows
from ui.evidence_export_dialog import DataExportDialog


class MessagesViewer(QMainWindow):
    """Browse SMS messages acquired from the device Messages app."""

    def __init__(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.messages: List[DeviceMessage] = []
        self.filtered_messages: List[DeviceMessage] = []

        self.setWindowTitle(f"Messages — {case_number}")
        self.resize(1100, 760)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)

        header = QHBoxLayout()
        title = QLabel("Device Messages (SMS)")
        title.setObjectName("page-title")
        header.addWidget(title)
        header.addStretch()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)
        export_btn = QPushButton("Export…")
        export_btn.clicked.connect(self._export_data)
        header.addWidget(export_btn)
        root.addLayout(header)

        subtitle = QLabel(f"Case {case_number} · Device {device_uid or 'all'}")
        subtitle.setObjectName("subtitle")
        root.addWidget(subtitle)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Type:"))
        self.type_filter = QComboBox()
        self.type_filter.addItem("All", "all")
        self.type_filter.currentIndexChanged.connect(self._apply_filters)
        controls.addWidget(self.type_filter)

        controls.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Phone number or message text")
        self.search_input.textChanged.connect(self._apply_filters)
        controls.addWidget(self.search_input, stretch=1)
        root.addLayout(controls)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        root.addWidget(self.summary_label)

        splitter = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["From / To", "Type", "Date", "Preview"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        splitter.addWidget(self.table)

        self.body_view = QTextEdit()
        self.body_view.setReadOnly(True)
        self.body_view.setPlaceholderText("Select a message to read full content")
        splitter.addWidget(self.body_view)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

        self.refresh()

    def _evidence_root(self) -> Optional[Path]:
        if not self.case_number or not self.device_uid:
            return None
        return CaseManager().cases_root / self.case_number / "devices" / self.device_uid / "evidence"

    def refresh(self) -> None:
        evidence_root = self._evidence_root()
        if evidence_root is None or not evidence_root.exists():
            QMessageBox.warning(self, "No Evidence", "Open a case with completed acquisition first.")
            self.messages = []
            self._render_table([])
            return
        self.messages = load_device_messages(evidence_root)
        self._populate_type_filter()
        if not self.messages:
            self.summary_label.setText(
                "No messages found. Re-run acquisition with the Contacts stage (includes SMS)."
            )
        self._apply_filters()

    def _populate_type_filter(self) -> None:
        current = self.type_filter.currentData()
        types = sorted({message.message_type for message in self.messages if message.message_type})
        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItem("All", "all")
        for label in types:
            self.type_filter.addItem(label, label)
        index = max(0, self.type_filter.findData(current))
        self.type_filter.setCurrentIndex(index)
        self.type_filter.blockSignals(False)

    def _apply_filters(self) -> None:
        type_key = self.type_filter.currentData()
        query = self.search_input.text().strip().lower()
        self.filtered_messages = []
        for message in self.messages:
            if type_key != "all" and message.message_type != type_key:
                continue
            if query and query not in message.search_text():
                continue
            self.filtered_messages.append(message)
        self.summary_label.setText(f"Showing {len(self.filtered_messages)} of {len(self.messages)} messages")
        self._render_table(self.filtered_messages)

    def _render_table(self, rows: List[DeviceMessage]) -> None:
        self.table.setRowCount(len(rows))
        for index, message in enumerate(rows):
            preview = message.body.replace("\n", " ")
            if len(preview) > 80:
                preview = preview[:77] + "..."
            self.table.setItem(index, 0, QTableWidgetItem(message.address))
            self.table.setItem(index, 1, QTableWidgetItem(message.message_type))
            self.table.setItem(index, 2, QTableWidgetItem(message.timestamp))
            self.table.setItem(index, 3, QTableWidgetItem(preview))
        if rows:
            self.table.selectRow(0)
        else:
            self.body_view.clear()

    def _on_selection_changed(self) -> None:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            self.body_view.clear()
            return
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self.filtered_messages):
            return
        message = self.filtered_messages[row_index]
        self.body_view.setPlainText(
            f"From/To: {message.address}\n"
            f"Type: {message.message_type}\n"
            f"Date: {message.timestamp}\n"
            f"Thread: {message.thread_id or '—'}\n"
            f"Source: {message.source}\n\n"
            f"{message.body}"
        )

    def _selected_message(self) -> Optional[DeviceMessage]:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self.filtered_messages):
            return None
        return self.filtered_messages[row_index]

    def _export_data(self) -> None:
        scopes = [DataExportDialog.SCOPE_CURRENT_VIEW, DataExportDialog.SCOPE_ALL]
        default_scope = DataExportDialog.SCOPE_CURRENT_VIEW
        if self._selected_message() is not None:
            scopes.insert(0, DataExportDialog.SCOPE_SELECTED)
            default_scope = DataExportDialog.SCOPE_SELECTED

        prompt_and_export_rows(
            self,
            title=f"Export Messages — {self.case_number}",
            export_basename=f"{self.case_number}_sms_messages",
            columns=MESSAGE_COLUMNS,
            scope_providers={
                DataExportDialog.SCOPE_SELECTED: lambda: messages_to_rows([self._selected_message()] if self._selected_message() else []),
                DataExportDialog.SCOPE_CURRENT_VIEW: lambda: messages_to_rows(self.filtered_messages),
                DataExportDialog.SCOPE_ALL: lambda: messages_to_rows(self.messages),
            },
            available_scopes=scopes,
            default_scope=default_scope,
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected message",
                DataExportDialog.SCOPE_CURRENT_VIEW: "Current filtered view",
                DataExportDialog.SCOPE_ALL: "All messages",
            },
            case_number=self.case_number,
            sheet_name="Messages",
            pdf_columns=MESSAGE_COLUMNS[:5],
        )
