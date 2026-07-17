"""Unified call logs viewer — phone and messaging-app VoIP calls."""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.reporting.view_rows import CALL_COLUMNS, calls_to_rows
from ui.data_export_actions import prompt_and_export_rows
from ui.evidence_export_dialog import DataExportDialog

from core.device.calls_loader import DeviceCall, duration_label, summarize_calls

_APP_TITLES = {
    "phone": "Phone Call Logs",
    "whatsapp": "WhatsApp Calls",
    "telegram": "Telegram Calls",
    "signal": "Signal Calls",
    "messenger": "Messenger Calls",
    "instagram": "Instagram Calls",
    "all": "All Call Logs",
}

_APP_DESCRIPTIONS = {
    "phone": "Native cellular call history from the device dialer.",
    "whatsapp": "Voice and video calls parsed from WhatsApp chat databases.",
    "telegram": "Voice calls parsed from Telegram chat databases.",
    "signal": "Voice calls parsed from Signal chat databases.",
    "messenger": "Voice and video calls parsed from Messenger chat databases.",
    "instagram": "Call history parsed from Instagram Direct databases.",
    "all": "Phone and app VoIP calls combined.",
}


def _format_phone_number(value: str) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if len(digits) == 10:
        return f"+91 {digits[:5]} {digits[5:]}"
    if len(digits) == 12 and digits.startswith("91"):
        local = digits[2:]
        return f"+91 {local[:5]} {local[5:]}"
    if len(digits) > 15:
        return "App contact ID"
    return value or "—"


def _app_label(call: DeviceCall) -> str:
    if call.source == "device":
        return "Phone"
    return (call.app_key or "App").replace("_", " ").title()


class CallsViewer(QWidget):
    """Browse phone and messaging-app call logs."""

    def __init__(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        app_key: str = "phone",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.app_key = app_key
        self.calls: List[DeviceCall] = []
        self._filtered_calls: List[DeviceCall] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        self.title_label = QLabel(_APP_TITLES.get(app_key, "Call Logs"))
        self.title_label.setObjectName("page-title")
        root.addWidget(self.title_label)

        self.subtitle_label = QLabel(self._build_subtitle())
        self.subtitle_label.setObjectName("subtitle")
        self.subtitle_label.setWordWrap(True)
        root.addWidget(self.subtitle_label)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Name, phone number, direction, or app")
        self.search_input.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search_input, stretch=1)
        export_btn = QPushButton("Export…")
        export_btn.clicked.connect(self._export_data)
        search_row.addWidget(export_btn)
        root.addLayout(search_row)

        self.summary_label = QLabel("Loading call logs…")
        self.summary_label.setObjectName("muted")
        root.addWidget(self.summary_label)

        self.empty_panel = QFrame()
        self.empty_panel.setObjectName("card")
        empty_layout = QVBoxLayout(self.empty_panel)
        empty_layout.setContentsMargins(24, 20, 24, 20)
        self.empty_title = QLabel("No call logs found")
        self.empty_title.setObjectName("section-title")
        self.empty_body = QLabel("")
        self.empty_body.setObjectName("muted")
        self.empty_body.setWordWrap(True)
        empty_layout.addWidget(self.empty_title)
        empty_layout.addWidget(self.empty_body)
        self.empty_panel.setVisible(False)
        root.addWidget(self.empty_panel)

        columns = ["Contact", "Phone Number", "Direction", "Date/Time", "Duration"]
        if app_key == "all":
            columns.insert(2, "App")
        self.calls_table = QTableWidget(0, len(columns))
        self.calls_table.setHorizontalHeaderLabels(columns)
        self.calls_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.calls_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        date_col = 4 if app_key == "all" else 3
        self.calls_table.horizontalHeader().setSectionResizeMode(date_col, QHeaderView.Stretch)
        self.calls_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.calls_table.setEditTriggers(QTableWidget.NoEditTriggers)
        root.addWidget(self.calls_table, stretch=1)

    def _selected_call(self) -> Optional[DeviceCall]:
        selected = self.calls_table.selectionModel().selectedRows()
        if not selected:
            return None
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self._filtered_calls):
            return None
        return self._filtered_calls[row_index]

    def _export_data(self) -> None:
        scopes = [DataExportDialog.SCOPE_CURRENT_VIEW, DataExportDialog.SCOPE_ALL]
        default_scope = DataExportDialog.SCOPE_CURRENT_VIEW
        if self._selected_call() is not None:
            scopes.insert(0, DataExportDialog.SCOPE_SELECTED)
            default_scope = DataExportDialog.SCOPE_SELECTED

        prompt_and_export_rows(
            self,
            title=f"Export Calls — {self.case_number}",
            export_basename=f"{self.case_number}_{self.app_key}_calls",
            columns=CALL_COLUMNS,
            scope_providers={
                DataExportDialog.SCOPE_SELECTED: lambda: calls_to_rows([self._selected_call()] if self._selected_call() else []),
                DataExportDialog.SCOPE_CURRENT_VIEW: lambda: calls_to_rows(self._filtered_calls),
                DataExportDialog.SCOPE_ALL: lambda: calls_to_rows(self.calls),
            },
            available_scopes=scopes,
            default_scope=default_scope,
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected call",
                DataExportDialog.SCOPE_CURRENT_VIEW: "Current filtered view",
                DataExportDialog.SCOPE_ALL: "All calls",
            },
            case_number=self.case_number,
            sheet_name="Calls",
            pdf_columns=CALL_COLUMNS[:7],
        )

    def _build_subtitle(self) -> str:
        desc = _APP_DESCRIPTIONS.get(self.app_key, "Call history for this source.")
        return f"Case {self.case_number} · Device {self.device_uid or 'all'} · {desc}"

    def apply_loaded_data(self, calls: List[DeviceCall]) -> None:
        self.calls = list(calls)
        self._apply_filter()

    def _empty_message(self) -> str:
        if self.app_key == "phone":
            return (
                "This case has no native phone call history yet.\n\n"
                "• Open the MFT-Pro Connector app on the phone → Grant Permissions → allow Call logs\n"
                "• Re-run Full Device acquisition (connector export runs after permissions)\n"
                "• Direct ADB call log queries are blocked on Android 10+ without the connector"
            )
        if self.app_key in {"whatsapp", "telegram", "signal", "messenger", "instagram"}:
            title = _APP_TITLES.get(self.app_key, self.app_key.title())
            return (
                f"No {title.lower()} were found in the parsed chat database.\n\n"
                "• Re-run acquisition to collect the app's chat databases\n"
                "• Open Messages → {app} first if chats have not been parsed yet"
            ).replace("{app}", self.app_key.title())
        return "No call logs matched this filter."

    def _apply_filter(self) -> None:
        query = self.search_input.text().strip().lower()
        rows = [call for call in self.calls if not query or query in call.search_text()]
        self._filtered_calls = rows
        summary = summarize_calls(rows)
        app_calls = summary.get("app_calls", 0)
        phone_calls = len(rows) - app_calls
        if self.app_key == "all":
            self.summary_label.setText(
                f"Showing {len(rows)} calls · {phone_calls} phone · {app_calls} app · "
                f"{summary['incoming']} incoming · {summary['outgoing']} outgoing · "
                f"{summary['missed']} missed"
            )
        else:
            self.summary_label.setText(
                f"Showing {len(rows)} calls · "
                f"{summary['incoming']} incoming · {summary['outgoing']} outgoing · "
                f"{summary['missed']} missed"
            )

        show_empty = len(self.calls) == 0
        self.empty_panel.setVisible(show_empty)
        self.empty_body.setText(self._empty_message())
        self.calls_table.setVisible(not show_empty)
        self.calls_table.setRowCount(len(rows))

        for index, call in enumerate(rows):
            col = 0
            self.calls_table.setItem(index, col, QTableWidgetItem(call.display_name or "—"))
            col += 1
            self.calls_table.setItem(index, col, QTableWidgetItem(_format_phone_number(call.number)))
            col += 1
            if self.app_key == "all":
                self.calls_table.setItem(index, col, QTableWidgetItem(_app_label(call)))
                col += 1
            self.calls_table.setItem(index, col, QTableWidgetItem(call.direction.title()))
            col += 1
            self.calls_table.setItem(index, col, QTableWidgetItem(call.timestamp))
            col += 1
            self.calls_table.setItem(index, col, QTableWidgetItem(duration_label(call.duration_seconds)))
