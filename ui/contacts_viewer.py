"""Unified contacts workspace with call history."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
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

from core.device.calls_loader import (
    DeviceCall,
    calls_for_contact,
    duration_label,
    load_contact_calls,
    summarize_calls,
)
from core.device.contacts_loader import DeviceContact, load_device_contacts
from core.reporting.view_rows import CALL_COLUMNS, CONTACT_COLUMNS, calls_to_rows, contacts_to_rows
from database.case_manager import CaseManager
from ui.data_export_actions import prompt_and_export_rows
from ui.evidence_export_dialog import DataExportDialog


def load_contacts_payload(
    case_number: str,
    device_uid: Optional[str],
) -> tuple[List[DeviceContact], List[DeviceCall]]:
    """Load contacts and calls off the UI thread."""
    if not case_number or not device_uid:
        return [], []
    evidence_root = CaseManager().cases_root / case_number / "devices" / device_uid / "evidence"
    if not evidence_root.exists():
        return [], []
    contacts = load_device_contacts(evidence_root)
    calls = load_contact_calls(evidence_root, case_number=case_number, device_uid=device_uid)
    return contacts, calls


class ContactsViewer(QMainWindow):
    """Browse contacts and linked call history inside one workspace."""

    def __init__(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        embedded: bool = False,
        load_on_init: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self._embedded = embedded
        self.contacts: List[DeviceContact] = []
        self.calls: List[DeviceCall] = []
        self._filtered_contacts: List[DeviceContact] = []
        self._selected_contact: Optional[DeviceContact] = None
        self._calls_by_phone: Dict[str, List[DeviceCall]] = {}

        if not embedded:
            self.setWindowTitle(f"Contacts — {case_number}")
            self.resize(1200, 760)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Contacts")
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

        subtitle = QLabel(
            f"Case {case_number} · Device {device_uid or 'all'} · "
            "Select a contact to view call history."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Name, phone, email, or company")
        self.search_input.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search_input, stretch=1)
        root.addLayout(search_row)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        root.addWidget(self.summary_label)

        splitter = QSplitter(Qt.Horizontal, central)
        splitter.setChildrenCollapsible(False)

        left_host = QWidget()
        left_layout = QVBoxLayout(left_host)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.contacts_table = QTableWidget(0, 4)
        self.contacts_table.setHorizontalHeaderLabels(["Name", "Phone", "Email", "Calls"])
        self.contacts_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.contacts_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.contacts_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.contacts_table.setSelectionMode(QTableWidget.SingleSelection)
        self.contacts_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.contacts_table.itemSelectionChanged.connect(self._on_contact_selected)
        left_layout.addWidget(self.contacts_table)
        splitter.addWidget(left_host)

        right_host = QWidget()
        right_layout = QVBoxLayout(right_host)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)

        self.profile_card = QFrame()
        self.profile_card.setObjectName("card")
        profile_layout = QVBoxLayout(self.profile_card)
        profile_layout.setContentsMargins(18, 16, 18, 16)
        profile_layout.setSpacing(10)
        self.profile_title = QLabel("Select a contact")
        self.profile_title.setObjectName("section-title")
        profile_layout.addWidget(self.profile_title)

        stats_grid = QGridLayout()
        self.stat_labels = {
            "incoming": QLabel("Incoming: —"),
            "outgoing": QLabel("Outgoing: —"),
            "missed": QLabel("Missed: —"),
            "total": QLabel("Total Calls: —"),
        }
        for index, key in enumerate(("incoming", "outgoing", "missed", "total")):
            self.stat_labels[key].setObjectName("muted")
            stats_grid.addWidget(self.stat_labels[key], index // 2, index % 2)
        profile_layout.addLayout(stats_grid)
        right_layout.addWidget(self.profile_card)

        calls_title = QLabel("Call History")
        calls_title.setObjectName("card-title")
        right_layout.addWidget(calls_title)

        self.calls_table = QTableWidget(0, 6)
        self.calls_table.setHorizontalHeaderLabels(
            ["Direction", "Type", "Date/Time", "Duration", "App", "Source"]
        )
        self.calls_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.calls_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.calls_table.setEditTriggers(QTableWidget.NoEditTriggers)
        right_layout.addWidget(self.calls_table, stretch=1)

        splitter.addWidget(right_host)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        root.addWidget(splitter, stretch=1)

        if load_on_init:
            self.refresh()
        else:
            self.summary_label.setText("Loading contacts and call history…")

    def apply_loaded_data(self, contacts: List[DeviceContact], calls: List[DeviceCall]) -> None:
        self.contacts = list(contacts)
        self.calls = list(calls)
        self._calls_by_phone = {}
        for contact in self.contacts:
            self._calls_by_phone[contact.phone_number] = calls_for_contact(contact, self.calls)
        self._apply_filter()

    def _evidence_root(self) -> Optional[Path]:
        if not self.case_number or not self.device_uid:
            return None
        return CaseManager().cases_root / self.case_number / "devices" / self.device_uid / "evidence"

    def refresh(self) -> None:
        evidence_root = self._evidence_root()
        if evidence_root is None or not evidence_root.exists():
            if not self._embedded:
                QMessageBox.warning(self, "No Evidence", "Open a case with completed acquisition first.")
            self.contacts = []
            self.calls = []
            self._calls_by_phone = {}
            self._render_contacts([])
            self._show_contact_detail(None)
            self.summary_label.setText("No acquired contacts evidence found for this device.")
            return

        self.contacts = load_device_contacts(evidence_root)
        self.calls = load_contact_calls(
            evidence_root,
            case_number=self.case_number,
            device_uid=self.device_uid,
        )
        self._calls_by_phone = {}
        for contact in self.contacts:
            matched = calls_for_contact(contact, self.calls)
            self._calls_by_phone[contact.phone_number] = matched

        if not self.contacts:
            self.summary_label.setText(
                "No contacts found. Re-run acquisition with the Contacts stage enabled."
            )
        self._apply_filter()

    def _apply_filter(self) -> None:
        query = self.search_input.text().strip().lower()
        rows = [
            contact
            for contact in self.contacts
            if not query or query in contact.search_text()
        ]
        self._filtered_contacts = rows
        self.summary_label.setText(
            f"Showing {len(rows)} unique contacts · {len(self.calls)} total calls loaded"
        )
        self._render_contacts(rows)

    def _render_contacts(self, rows: List[DeviceContact]) -> None:
        self.contacts_table.setRowCount(len(rows))
        for index, contact in enumerate(rows):
            call_count = len(self._calls_by_phone.get(contact.phone_number, []))
            self.contacts_table.setItem(index, 0, QTableWidgetItem(contact.display_name))
            self.contacts_table.setItem(index, 1, QTableWidgetItem(contact.phone_number))
            self.contacts_table.setItem(index, 2, QTableWidgetItem(contact.email or "—"))
            self.contacts_table.setItem(index, 3, QTableWidgetItem(str(call_count)))
            self.contacts_table.item(index, 0).setData(Qt.ItemDataRole.UserRole, contact)

        if rows:
            self.contacts_table.selectRow(0)
        else:
            self._show_contact_detail(None)

    def _on_contact_selected(self) -> None:
        items = self.contacts_table.selectedItems()
        if not items:
            self._show_contact_detail(None)
            return
        contact = items[0].data(Qt.ItemDataRole.UserRole)
        if isinstance(contact, DeviceContact):
            self._selected_contact = contact
            self._show_contact_detail(contact)

    def _calls_for_scope(self, scope: str) -> List[DeviceCall]:
        if scope == DataExportDialog.SCOPE_SELECTED and self._selected_contact:
            return calls_for_contact(self._selected_contact, self.calls)
        if scope == DataExportDialog.SCOPE_CURRENT_VIEW:
            matched: List[DeviceCall] = []
            seen: set[tuple] = set()
            for contact in self._filtered_contacts:
                for call in calls_for_contact(contact, self.calls):
                    key = (call.number, call.timestamp, call.direction, call.app_key)
                    if key not in seen:
                        seen.add(key)
                        matched.append(call)
            return matched
        return list(self.calls)

    def _export_data(self) -> None:
        scopes = [DataExportDialog.SCOPE_CURRENT_VIEW, DataExportDialog.SCOPE_ALL]
        default_scope = DataExportDialog.SCOPE_CURRENT_VIEW
        if self._selected_contact is not None:
            scopes.insert(0, DataExportDialog.SCOPE_SELECTED)
            default_scope = DataExportDialog.SCOPE_SELECTED

        def _extra_sheets(scope: str):
            call_rows = calls_to_rows(self._calls_for_scope(scope))
            if not call_rows:
                return []
            return [("Calls", call_rows, CALL_COLUMNS)]

        prompt_and_export_rows(
            self,
            title=f"Export Contacts — {self.case_number}",
            export_basename=f"{self.case_number}_contacts",
            columns=CONTACT_COLUMNS,
            scope_providers={
                DataExportDialog.SCOPE_SELECTED: lambda: contacts_to_rows(
                    [self._selected_contact] if self._selected_contact else [],
                    calls_by_phone=self._calls_by_phone,
                ),
                DataExportDialog.SCOPE_CURRENT_VIEW: lambda: contacts_to_rows(
                    self._filtered_contacts,
                    calls_by_phone=self._calls_by_phone,
                ),
                DataExportDialog.SCOPE_ALL: lambda: contacts_to_rows(self.contacts, calls_by_phone=self._calls_by_phone),
            },
            available_scopes=scopes,
            default_scope=default_scope,
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected contact",
                DataExportDialog.SCOPE_CURRENT_VIEW: "Current filtered view",
                DataExportDialog.SCOPE_ALL: "All contacts",
            },
            case_number=self.case_number,
            sheet_name="Contacts",
            extra_sheets_provider=_extra_sheets,
            pdf_columns=CONTACT_COLUMNS,
        )

    def _show_contact_detail(self, contact: Optional[DeviceContact]) -> None:
        if contact is None:
            self._selected_contact = None
            self.profile_title.setText("Select a contact")
            for label in self.stat_labels.values():
                label.setText(label.text().split(":")[0] + ": —")
            self.calls_table.setRowCount(0)
            return

        matched = self._calls_by_phone.get(contact.phone_number, [])
        summary = summarize_calls(matched)
        lines = [contact.display_name, contact.phone_number]
        if contact.email:
            lines.append(contact.email)
        if contact.company:
            lines.append(contact.company)
        self.profile_title.setText("\n".join(lines))

        self.stat_labels["incoming"].setText(f"Incoming: {summary['incoming']}")
        self.stat_labels["outgoing"].setText(f"Outgoing: {summary['outgoing']}")
        self.stat_labels["missed"].setText(f"Missed: {summary['missed']}")
        self.stat_labels["total"].setText(f"Total Calls: {summary['total']}")

        self.calls_table.setRowCount(len(matched))
        for row_index, call in enumerate(matched):
            self.calls_table.setItem(row_index, 0, QTableWidgetItem(call.direction.title()))
            self.calls_table.setItem(row_index, 1, QTableWidgetItem(call.call_type.title()))
            self.calls_table.setItem(row_index, 2, QTableWidgetItem(call.timestamp))
            self.calls_table.setItem(row_index, 3, QTableWidgetItem(duration_label(call.duration_seconds)))
            self.calls_table.setItem(row_index, 4, QTableWidgetItem(call.app_key.title() if call.app_key else "Phone"))
            self.calls_table.setItem(row_index, 5, QTableWidgetItem(call.source.title()))
