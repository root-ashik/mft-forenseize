"""Forensic Conversation Viewer (Phase 5.3).

Read-only browser for parsed messaging conversations stored in the
Messaging Framework database. Every query goes through
:class:`~core.messaging.conversation_viewer_service.ConversationViewerService`
and repository objects -- this module never parses databases or scans the
filesystem.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.messaging.conversation_viewer_service import ConversationViewerService
from core.utils.logger import get_logger
from database.case_manager import load_case
from ui.evidence_viewer import EvidenceViewer, resolve_date_range
from ui.timeline_viewer import TimelineViewer

logger = get_logger(__name__)

DEFAULT_MESSAGE_PAGE_SIZE = 100
DEFAULT_CONVERSATION_PAGE_SIZE = 200

_APP_ALL = "All Applications"
_TYPE_ALL = "All Types"
_DATE_ALL = "All Dates"
_PARTICIPANT_ALL = "All Participants"

CONVERSATION_SECTIONS = (
    ("private", "Private Chats"),
    ("group", "Groups"),
    ("community", "Communities"),
    ("archived", "Archived"),
)

MESSAGE_TYPE_LABELS = {
    "text": "Text",
    "image": "Image",
    "video": "Video",
    "audio": "Audio",
    "document": "Document",
    "location": "Location",
    "call": "Call",
    "contact": "Contact Card",
    "system": "System",
}

APP_ICONS = {
    "whatsapp": "WA",
    "whatsapp_business": "WAB",
    "stub_chat": "SC",
}

MESSAGE_EXPORT_COLUMNS = (
    "message_id",
    "external_message_id",
    "timestamp_utc",
    "sender_display_name",
    "message_type",
    "body",
    "forwarded_flag",
    "edited_flag",
    "reply_to_external_message_id",
    "reply_to_body",
    "attachment_evidence_ids",
)


# -- pure helpers (unit-testable without Qt) --------------------------------


def build_conversation_query_kwargs(
    app_filter: str = _APP_ALL,
    search_text: str = "",
    conversation_type: Optional[str] = None,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}
    if app_filter and app_filter != _APP_ALL:
        kwargs["app_key"] = app_filter
    if conversation_type and conversation_type not in {"community", "archived"}:
        kwargs["conversation_type"] = conversation_type
    search_text = (search_text or "").strip()
    if search_text:
        kwargs["query"] = search_text
    return kwargs


def build_message_query_kwargs(
    search_text: str = "",
    participant_id: Optional[int] = None,
    message_type_filter: str = _TYPE_ALL,
    date_filter: str = _DATE_ALL,
    has_attachment: Optional[bool] = None,
    has_reply: Optional[bool] = None,
    forwarded_only: bool = False,
    now: Optional[Any] = None,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}
    search_text = (search_text or "").strip()
    if search_text:
        kwargs["query"] = search_text
    if participant_id is not None:
        kwargs["sender_participant_id"] = participant_id
    if message_type_filter and message_type_filter != _TYPE_ALL:
        kwargs["message_type"] = message_type_filter.lower()
    if has_attachment is not None:
        kwargs["has_attachment"] = has_attachment
    if has_reply is not None:
        kwargs["has_reply"] = has_reply
    if forwarded_only:
        kwargs["forwarded_flag"] = True
    date_from, date_to = resolve_date_range(date_filter, now=now)
    if date_from is not None:
        kwargs["date_from"] = date_from
    if date_to is not None:
        kwargs["date_to"] = date_to
    return kwargs


def resolve_display_message_type(message: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None) -> str:
    metadata = metadata or {}
    media_wa_type = metadata.get("media_wa_type")
    base = (message.get("message_type") or "text").lower()
    if media_wa_type == 2:
        return "Voice Note"
    if media_wa_type == 8:
        return "GIF"
    if media_wa_type == 13:
        return "Sticker"
    if base == "audio":
        return "Voice Note" if metadata.get("voice_note") else "Audio"
    return MESSAGE_TYPE_LABELS.get(base, base.replace("_", " ").title() or "Unknown")


def format_forwarded_label(message: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None) -> str:
    if not message.get("forwarded_flag"):
        return ""
    metadata = metadata or {}
    if metadata.get("frequently_forwarded"):
        return "Frequently Forwarded"
    return "Forwarded"


def format_message_status(message: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None) -> str:
    metadata = metadata or {}
    status = metadata.get("status")
    if status is None:
        return "-"
    status_map = {0: "Pending", 4: "Delivered", 5: "Read", 13: "Played"}
    return status_map.get(status, str(status))


def format_reply_block(
    sender_name: str,
    quoted_body: Optional[str],
    reply_sender_name: str,
    reply_body: Optional[str],
) -> str:
    lines = [sender_name or "Unknown", quoted_body or "(no text)", "↓", f"{reply_sender_name or 'Unknown'} replied", reply_body or "(no text)"]
    return "\n".join(lines)


def format_message_cell(
    message: Dict[str, Any],
    sender_name: str,
    reply_target: Optional[Dict[str, Any]] = None,
    reply_sender_name: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    metadata = metadata or {}
    if message.get("reply_to_message_id") and reply_target:
        body = format_reply_block(
            reply_sender_name or "Unknown",
            reply_target.get("body"),
            sender_name,
            message.get("body"),
        )
    else:
        body = message.get("body") or f"[{resolve_display_message_type(message, metadata)}]"
    flags: List[str] = []
    forwarded = format_forwarded_label(message, metadata)
    if forwarded:
        flags.append(forwarded)
    if message.get("edited_flag"):
        flags.append("Edited")
    if message.get("deleted_flag"):
        flags.append("Deleted")
    if flags:
        body = f"{body}\n({' · '.join(flags)})"
    return body


def build_message_timeline_dedup_key(app_key: str, conversation_id: int, external_message_id: str) -> str:
    return f"messaging:{app_key}:{conversation_id}:{external_message_id}"


def compute_page_count(total: int, page_size: int) -> int:
    if total <= 0 or page_size <= 0:
        return 1
    return max(1, (total + page_size - 1) // page_size)


def format_conversation_list_label(summary: Dict[str, Any]) -> str:
    name = summary.get("conversation_name") or summary.get("external_conversation_id") or "Conversation"
    preview = (summary.get("last_message_body") or "").strip()
    if len(preview) > 48:
        preview = preview[:45] + "..."
    activity = summary.get("last_activity") or summary.get("created_time") or "-"
    app_key = summary.get("app_key") or "messaging"
    icon = APP_ICONS.get(app_key, "MSG")
    unread = summary.get("unread_count")
    unread_text = f" · {unread} unread" if unread else ""
    second_line = preview or "(no messages)"
    return f"{icon}  {name}\n{second_line}\nLast activity: {activity}{unread_text}"


def export_conversation_to_csv(payload: Dict[str, Any], path: Path) -> int:
    count = 0
    participants = {row["participant_id"]: row for row in payload.get("participants", [])}
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=MESSAGE_EXPORT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for message in payload.get("messages", []):
            sender = participants.get(message.get("sender_participant_id"), {})
            attachment_ids = ",".join(
                str(item.get("evidence_id"))
                for item in message.get("attachments", [])
                if item.get("evidence_id") is not None
            )
            writer.writerow(
                {
                    "message_id": message.get("message_id"),
                    "external_message_id": message.get("external_message_id"),
                    "timestamp_utc": message.get("timestamp_utc"),
                    "sender_display_name": sender.get("display_name"),
                    "message_type": message.get("message_type"),
                    "body": message.get("body"),
                    "forwarded_flag": message.get("forwarded_flag"),
                    "edited_flag": message.get("edited_flag"),
                    "reply_to_external_message_id": message.get("reply_to_external_message_id"),
                    "reply_to_body": message.get("reply_to_body"),
                    "attachment_evidence_ids": attachment_ids,
                }
            )
            count += 1
    return count


def export_conversation_to_json(payload: Dict[str, Any], path: Path) -> int:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return len(payload.get("messages", []))


class ConversationViewer(QMainWindow):
    """Repository-driven read-only conversation browser."""

    conversation_selected = Signal(int)

    def __init__(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        db_path: Optional[str] = None,
        conversation_page_size: int = DEFAULT_CONVERSATION_PAGE_SIZE,
        message_page_size: int = DEFAULT_MESSAGE_PAGE_SIZE,
        focus_conversation_id: Optional[int] = None,
    ) -> None:
        super().__init__()
        self.case_number = case_number
        self.device_uid = device_uid
        self._db_path = db_path
        self.conversation_page_size = conversation_page_size
        self.message_page_size = message_page_size
        self._pending_focus_conversation_id = focus_conversation_id

        self.service = ConversationViewerService(db_path)
        self._conversation_summaries: List[Dict[str, Any]] = []
        self._messages: List[Dict[str, Any]] = []
        self._participants: List[Dict[str, Any]] = []
        self._participant_map: Dict[int, Dict[str, Any]] = {}
        self._selected_conversation: Optional[Dict[str, Any]] = None
        self._selected_message: Optional[Dict[str, Any]] = None
        self._message_page = 0
        self._message_total = 0
        self._evidence_viewer: Optional[EvidenceViewer] = None
        self._timeline_viewer: Optional[TimelineViewer] = None

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self.setWindowTitle("MFT-Pro Conversation Viewer")
        self.resize(1480, 900)

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        layout.addWidget(self._build_header())
        layout.addWidget(self._build_filters())

        splitter = QSplitter(Qt.Horizontal, central)
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_center_panel())
        splitter.addWidget(self._build_right_panel())
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 4)
        splitter.setStretchFactor(2, 2)
        layout.addWidget(splitter, stretch=1)

    def _build_header(self) -> QFrame:
        header = QFrame(self)
        header.setObjectName("card")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(20, 18, 20, 18)
        header_layout.setSpacing(14)

        title_row = QHBoxLayout()
        title_block = QVBoxLayout()
        title = QLabel("Conversation Viewer")
        title.setObjectName("page-title")
        subtitle = QLabel("Read-only review of parsed messaging conversations from the forensic database")
        subtitle.setObjectName("subtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        title_row.addLayout(title_block)
        title_row.addStretch()

        self.export_json_btn = QPushButton("Export JSON")
        self.export_json_btn.clicked.connect(lambda: self._export_conversation("json"))
        title_row.addWidget(self.export_json_btn)

        self.export_csv_btn = QPushButton("Export CSV")
        self.export_csv_btn.clicked.connect(lambda: self._export_conversation("csv"))
        title_row.addWidget(self.export_csv_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh)
        title_row.addWidget(self.refresh_btn)
        header_layout.addLayout(title_row)

        info_grid = QGridLayout()
        self.header_case_value = QLabel("-")
        self.header_case_value.setObjectName("info-value")
        self.header_device_value = QLabel("-")
        self.header_device_value.setObjectName("info-value")
        self.header_conversation_count_value = QLabel("0")
        self.header_conversation_count_value.setObjectName("info-value")
        self.header_message_count_value = QLabel("0")
        self.header_message_count_value.setObjectName("info-value")

        for column, (label_text, widget) in enumerate(
            [
                ("Case Number", self.header_case_value),
                ("Device", self.header_device_value),
                ("Conversations", self.header_conversation_count_value),
                ("Messages (selected)", self.header_message_count_value),
            ]
        ):
            label = QLabel(label_text)
            label.setObjectName("info-label")
            info_grid.addWidget(label, 0, column)
            info_grid.addWidget(widget, 1, column)
        header_layout.addLayout(info_grid)
        return header

    def _build_filters(self) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("card")
        grid = QGridLayout(panel)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        self.app_filter_combo = QComboBox(panel)
        self.conversation_search_input = QLineEdit(panel)
        self.conversation_search_input.setPlaceholderText("Search conversations...")
        self.message_search_input = QLineEdit(panel)
        self.message_search_input.setPlaceholderText("Search messages in selected conversation...")
        self.participant_filter_combo = QComboBox(panel)
        self.message_type_combo = QComboBox(panel)
        self.date_filter_combo = QComboBox(panel)
        self.date_filter_combo.addItems(["All Dates", "Today", "Last 7 Days", "Last 30 Days", "Last 90 Days"])
        self.has_attachment_check = QCheckBox("Has Attachment", panel)
        self.has_reply_check = QCheckBox("Has Reply", panel)
        self.forwarded_only_check = QCheckBox("Forwarded", panel)

        for label_text, widget, row, col in (
            ("Application", self.app_filter_combo, 0, 0),
            ("Conversation Search", self.conversation_search_input, 0, 1),
            ("Message Search", self.message_search_input, 0, 2),
            ("Participant", self.participant_filter_combo, 1, 0),
            ("Message Type", self.message_type_combo, 1, 1),
            ("Date", self.date_filter_combo, 1, 2),
        ):
            grid.addWidget(QLabel(label_text), row, col * 2)
            grid.addWidget(widget, row, col * 2 + 1)

        flags_row = QHBoxLayout()
        flags_row.addWidget(self.has_attachment_check)
        flags_row.addWidget(self.has_reply_check)
        flags_row.addWidget(self.forwarded_only_check)
        flags_row.addStretch()
        apply_btn = QPushButton("Apply Filters")
        apply_btn.clicked.connect(self._apply_filters)
        flags_row.addWidget(apply_btn)
        grid.addLayout(flags_row, 2, 0, 1, 6)
        return panel

    def _build_left_panel(self) -> QGroupBox:
        box = QGroupBox("Conversations", self)
        layout = QVBoxLayout(box)
        self.conversation_tree = QTreeWidget(box)
        self.conversation_tree.setHeaderHidden(True)
        self.conversation_tree.itemSelectionChanged.connect(self._on_conversation_selected)
        layout.addWidget(self.conversation_tree)
        return box

    def _build_center_panel(self) -> QGroupBox:
        box = QGroupBox("Conversation Messages", self)
        layout = QVBoxLayout(box)

        self.messages_summary_label = QLabel("Select a conversation")
        self.messages_summary_label.setObjectName("muted")
        layout.addWidget(self.messages_summary_label)

        self.messages_table = QTableWidget(box)
        self.messages_table.setColumnCount(5)
        self.messages_table.setHorizontalHeaderLabels(["Timestamp", "Sender", "Message", "Type", "Status"])
        self.messages_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.messages_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.messages_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.messages_table.itemSelectionChanged.connect(self._on_message_selected)
        layout.addWidget(self.messages_table)

        pager = QHBoxLayout()
        self.load_older_btn = QPushButton("Load Older Messages")
        self.load_older_btn.clicked.connect(self._load_older_messages)
        self.load_older_btn.setEnabled(False)
        pager.addWidget(self.load_older_btn)
        pager.addStretch()
        self.message_page_label = QLabel("")
        self.message_page_label.setObjectName("muted")
        pager.addWidget(self.message_page_label)
        layout.addLayout(pager)
        return box

    def _build_right_panel(self) -> QGroupBox:
        box = QGroupBox("Details", self)
        layout = QVBoxLayout(box)
        scroll = QScrollArea(box)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        content_layout = QVBoxLayout(content)

        self.detail_conversation_label = QLabel("No conversation selected.")
        self.detail_conversation_label.setWordWrap(True)
        self.detail_participants_text = QTextEdit()
        self.detail_participants_text.setReadOnly(True)
        self.detail_counts_label = QLabel("-")
        self.detail_attachments_text = QTextEdit()
        self.detail_attachments_text.setReadOnly(True)
        self.detail_calls_text = QTextEdit()
        self.detail_calls_text.setReadOnly(True)
        self.detail_locations_text = QTextEdit()
        self.detail_locations_text.setReadOnly(True)
        self.detail_timeline_text = QTextEdit()
        self.detail_timeline_text.setReadOnly(True)
        self.detail_message_label = QLabel("Select a message to inspect.")
        self.detail_message_label.setWordWrap(True)

        self.open_evidence_btn = QPushButton("Open Evidence")
        self.open_evidence_btn.clicked.connect(self._open_selected_evidence)
        self.open_evidence_btn.setEnabled(False)
        self.view_timeline_btn = QPushButton("View Timeline Event")
        self.view_timeline_btn.clicked.connect(self._open_selected_timeline_event)
        self.view_timeline_btn.setEnabled(False)

        for title, widget in (
            ("Conversation", self.detail_conversation_label),
            ("Participants", self.detail_participants_text),
            ("Counts", self.detail_counts_label),
            ("Attachments", self.detail_attachments_text),
            ("Calls", self.detail_calls_text),
            ("Shared Locations", self.detail_locations_text),
            ("Timeline Events", self.detail_timeline_text),
            ("Selected Message", self.detail_message_label),
        ):
            heading = QLabel(title)
            heading.setObjectName("info-label")
            content_layout.addWidget(heading)
            content_layout.addWidget(widget)

        actions = QHBoxLayout()
        actions.addWidget(self.open_evidence_btn)
        actions.addWidget(self.view_timeline_btn)
        content_layout.addLayout(actions)
        content_layout.addStretch()

        scroll.setWidget(content)
        layout.addWidget(scroll)
        return box

    def refresh(self) -> None:
        if not self.case_number:
            return
        case = load_case(self.case_number) or {}
        self.header_case_value.setText(self.case_number)
        self.header_device_value.setText(self.device_uid or "All devices")

        self._populate_app_filter()
        self._populate_message_type_filter()
        self._reload_conversations()
        if self._pending_focus_conversation_id is not None:
            self._select_conversation_by_id(self._pending_focus_conversation_id)
            self._pending_focus_conversation_id = None

    def _populate_app_filter(self) -> None:
        current = self.app_filter_combo.currentText()
        self.app_filter_combo.blockSignals(True)
        self.app_filter_combo.clear()
        self.app_filter_combo.addItem(_APP_ALL)
        for app in self.service.list_apps():
            label = app.get("display_name") or app.get("app_key")
            self.app_filter_combo.addItem(label, app.get("app_key"))
        index = self.app_filter_combo.findText(current)
        self.app_filter_combo.setCurrentIndex(index if index >= 0 else 0)
        self.app_filter_combo.blockSignals(False)

    def _populate_message_type_filter(self) -> None:
        self.message_type_combo.clear()
        self.message_type_combo.addItem(_TYPE_ALL)
        for key, label in MESSAGE_TYPE_LABELS.items():
            self.message_type_combo.addItem(label, key)

    def _current_app_key(self) -> Optional[str]:
        data = self.app_filter_combo.currentData()
        return data if data else None

    def _reload_conversations(self) -> None:
        if not self.case_number:
            return
        kwargs: Dict[str, Any] = {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "limit": self.conversation_page_size,
        }
        if self._current_app_key():
            kwargs["app_key"] = self._current_app_key()
        search_text = self.conversation_search_input.text().strip()
        if search_text:
            kwargs["query"] = search_text

        self._conversation_summaries = self.service.list_conversation_summaries(**kwargs)
        total = self.service.count_conversations(
            case_number=self.case_number,
            device_uid=self.device_uid,
            app_key=kwargs.get("app_key"),
            query=kwargs.get("query"),
        )
        self.header_conversation_count_value.setText(str(total))
        self._render_conversation_tree()

    def _render_conversation_tree(self) -> None:
        self.conversation_tree.clear()
        section_items: Dict[str, QTreeWidgetItem] = {}
        for section_key, section_label in CONVERSATION_SECTIONS:
            if section_key in {"community", "archived"}:
                parent = QTreeWidgetItem([f"{section_label} (future)"])
                parent.setDisabled(True)
            else:
                parent = QTreeWidgetItem([section_label])
            section_items[section_key] = parent
            self.conversation_tree.addTopLevelItem(parent)
            parent.setExpanded(True)

        for summary in self._conversation_summaries:
            section_key = summary.get("conversation_type") or "private"
            if section_key not in section_items or section_key in {"community", "archived"}:
                section_key = "private"
            item = QTreeWidgetItem([format_conversation_list_label(summary)])
            item.setData(0, Qt.UserRole, summary)
            section_items[section_key].addChild(item)

    def _select_conversation_by_id(self, conversation_id: int) -> None:
        iterator = self._walk_conversation_items()
        for item in iterator:
            summary = item.data(0, Qt.UserRole) or {}
            if summary.get("conversation_id") == conversation_id:
                self.conversation_tree.setCurrentItem(item)
                return

    def _walk_conversation_items(self):
        for index in range(self.conversation_tree.topLevelItemCount()):
            parent = self.conversation_tree.topLevelItem(index)
            for child_index in range(parent.childCount()):
                yield parent.child(child_index)

    def _on_conversation_selected(self) -> None:
        items = self.conversation_tree.selectedItems()
        if not items:
            return
        summary = items[0].data(0, Qt.UserRole)
        if not summary:
            return
        self._selected_conversation = self.service.get_conversation(summary["conversation_id"])
        self._message_page = 0
        self._reload_participant_filter()
        self._reload_messages(initial=True)
        self._reload_conversation_details()

    def _reload_participant_filter(self) -> None:
        self.participant_filter_combo.blockSignals(True)
        self.participant_filter_combo.clear()
        self.participant_filter_combo.addItem(_PARTICIPANT_ALL)
        if not self._selected_conversation:
            self.participant_filter_combo.blockSignals(False)
            return
        self._participants = self.service.list_participants(self._selected_conversation["conversation_id"])
        self._participant_map = {row["participant_id"]: row for row in self._participants}
        for participant in self._participants:
            label = participant.get("display_name") or participant.get("profile_identifier") or f"Participant {participant['participant_id']}"
            self.participant_filter_combo.addItem(label, participant["participant_id"])
        self.participant_filter_combo.blockSignals(False)

    def _message_filter_kwargs(self) -> Dict[str, Any]:
        participant_id = self.participant_filter_combo.currentData()
        kwargs = build_message_query_kwargs(
            search_text=self.message_search_input.text(),
            participant_id=participant_id,
            message_type_filter=self.message_type_combo.currentText(),
            date_filter=self.date_filter_combo.currentText(),
            has_attachment=True if self.has_attachment_check.isChecked() else None,
            has_reply=True if self.has_reply_check.isChecked() else None,
            forwarded_only=self.forwarded_only_check.isChecked(),
        )
        if self.has_attachment_check.isChecked() is False:
            kwargs.pop("has_attachment", None)
        if self.has_reply_check.isChecked() is False:
            kwargs.pop("has_reply", None)
        return kwargs

    def _reload_messages(self, initial: bool = False) -> None:
        if not self._selected_conversation:
            return
        conversation_id = self._selected_conversation["conversation_id"]
        filters = self._message_filter_kwargs()
        self._message_total = self.service.count_messages(conversation_id, **filters)

        if initial:
            offset = max(0, self._message_total - self.message_page_size)
            self._messages = self.service.list_messages(
                conversation_id,
                limit=self.message_page_size,
                offset=offset,
                order_by="timestamp_utc ASC",
                **filters,
            )
            self._message_page = compute_page_count(self._message_total, self.message_page_size)
        else:
            self._messages = self.service.list_messages(
                conversation_id,
                limit=self.message_page_size,
                offset=0,
                order_by="timestamp_utc ASC",
                **filters,
            )
            self._message_page = 1

        self._render_messages_table()
        self.header_message_count_value.setText(str(self._message_total))
        name = self._selected_conversation.get("conversation_name") or "Conversation"
        self.messages_summary_label.setText(f"{name} · showing {len(self._messages)} of {self._message_total} messages")

    def _render_messages_table(self) -> None:
        self.messages_table.setRowCount(0)
        reply_cache: Dict[int, Dict[str, Any]] = {}
        for row_index, message in enumerate(self._messages):
            metadata = self.service.parse_metadata_json(message.get("metadata_json"))
            sender = self._participant_map.get(message.get("sender_participant_id"), {})
            sender_name = sender.get("display_name") or sender.get("profile_identifier") or "Unknown"
            reply_target = None
            reply_sender_name = None
            if message.get("reply_to_message_id"):
                reply_id = int(message["reply_to_message_id"])
                if reply_id not in reply_cache:
                    reply_cache[reply_id] = self.service.get_message(reply_id) or {}
                reply_target = reply_cache[reply_id]
                reply_sender = self._participant_map.get((reply_target or {}).get("sender_participant_id"), {})
                reply_sender_name = reply_sender.get("display_name") or reply_sender.get("profile_identifier")

            self.messages_table.insertRow(row_index)
            timestamp_item = QTableWidgetItem(message.get("timestamp_utc") or "-")
            timestamp_item.setData(Qt.UserRole, message)
            self.messages_table.setItem(row_index, 0, timestamp_item)
            self.messages_table.setItem(row_index, 1, QTableWidgetItem(sender_name))
            self.messages_table.setItem(
                row_index,
                2,
                QTableWidgetItem(format_message_cell(message, sender_name, reply_target, reply_sender_name, metadata)),
            )
            self.messages_table.setItem(row_index, 3, QTableWidgetItem(resolve_display_message_type(message, metadata)))
            self.messages_table.setItem(row_index, 4, QTableWidgetItem(format_message_status(message, metadata)))

        loaded = len(self._messages)
        can_load_older = self._message_total > loaded and self._message_page > 1
        self.load_older_btn.setEnabled(can_load_older)
        self.message_page_label.setText(
            f"Page {self._message_page} of {compute_page_count(self._message_total, self.message_page_size)}"
        )

    def _load_older_messages(self) -> None:
        if not self._selected_conversation:
            return
        conversation_id = self._selected_conversation["conversation_id"]
        filters = self._message_filter_kwargs()
        loaded_count = len(self._messages)
        remaining = self._message_total - loaded_count
        if remaining <= 0:
            self.load_older_btn.setEnabled(False)
            return
        fetch = min(self.message_page_size, remaining)
        offset = max(0, self._message_total - loaded_count - fetch)
        older = self.service.list_messages(
            conversation_id,
            limit=fetch,
            offset=offset,
            order_by="timestamp_utc ASC",
            **filters,
        )
        self._messages = older + self._messages
        self._message_page = max(1, self._message_page - 1)
        self._render_messages_table()

    def _reload_conversation_details(self) -> None:
        if not self._selected_conversation:
            return
        conversation = self._selected_conversation
        conversation_id = conversation["conversation_id"]
        participants = self.service.list_participants(conversation_id)
        members = self.service.list_members(conversation_id)
        attachments = self.service.list_attachments_for_conversation(conversation_id)
        calls = self.service.list_calls_for_conversation(conversation_id)
        locations = self.service.list_locations_for_conversation(conversation_id)
        timeline_events = self.service.list_timeline_events_for_conversation(
            self.case_number,
            self.device_uid,
            conversation_id,
            conversation.get("app_key") or "whatsapp",
        )

        self.detail_conversation_label.setText(
            f"{conversation.get('conversation_name') or 'Conversation'}\n"
            f"Type: {conversation.get('conversation_type')}\n"
            f"App: {conversation.get('app_key')}\n"
            f"External ID: {conversation.get('external_conversation_id') or '-'}"
        )

        participant_lines = []
        for participant in participants:
            participant_lines.append(
                f"- {participant.get('display_name') or participant.get('profile_identifier') or 'Unknown'}"
                f" ({participant.get('phone') or 'no phone'})"
            )
        self.detail_participants_text.setPlainText("\n".join(participant_lines) or "No participants")

        member_lines = []
        for member in members:
            participant = member.get("participant") or {}
            name = participant.get("display_name") or participant.get("profile_identifier") or "Unknown"
            role = member.get("role") or "member"
            joined = member.get("joined_time") or "-"
            left = member.get("left_time")
            event = f"Joined {joined}" if not left else f"Left {left}"
            member_lines.append(f"- {name}: {role} · {event}")
        if member_lines:
            self.detail_participants_text.append("\n\nGroup membership:\n" + "\n".join(member_lines))

        self.detail_counts_label.setText(
            f"Messages: {self._message_total}\n"
            f"Attachments: {len(attachments)}\n"
            f"Calls: {len(calls)}\n"
            f"Locations: {len(locations)}"
        )

        attachment_lines = []
        for attachment in attachments:
            evidence_id = attachment.get("evidence_id")
            attachment_lines.append(
                f"- {attachment.get('filename') or 'Attachment'} · evidence #{evidence_id or 'unlinked'}"
            )
        self.detail_attachments_text.setPlainText("\n".join(attachment_lines) or "No attachments")

        call_lines = [
            f"- {call.get('call_direction') or 'call'} {call.get('call_type') or ''} "
            f"({call.get('duration_seconds') or 0}s)"
            for call in calls
        ]
        self.detail_calls_text.setPlainText("\n".join(call_lines) or "No calls")

        location_lines = [
            f"- {loc.get('latitude')}, {loc.get('longitude')} · {loc.get('address') or 'no address'}"
            for loc in locations
        ]
        self.detail_locations_text.setPlainText("\n".join(location_lines) or "No shared locations")

        timeline_lines = [
            f"- {event.get('event_timestamp_utc')} · {event.get('event_type')} · {event.get('title')}"
            for event in timeline_events
        ]
        self.detail_timeline_text.setPlainText("\n".join(timeline_lines) or "No timeline events")

    def _on_message_selected(self) -> None:
        selected = self.messages_table.selectionModel().selectedRows()
        if not selected or not self._selected_conversation:
            self._selected_message = None
            self.open_evidence_btn.setEnabled(False)
            self.view_timeline_btn.setEnabled(False)
            self.detail_message_label.setText("Select a message to inspect.")
            return

        message = self.messages_table.item(selected[0].row(), 0).data(Qt.UserRole)
        self._selected_message = message
        metadata = self.service.parse_metadata_json(message.get("metadata_json"))
        attachments = self.service.list_attachments_for_message(message["message_id"])
        evidence_ids = [row.get("evidence_id") for row in attachments if row.get("evidence_id") is not None]
        self.detail_message_label.setText(
            f"Message #{message.get('message_id')} · {message.get('timestamp_utc')}\n"
            f"Type: {resolve_display_message_type(message, metadata)}\n"
            f"Forwarded: {'Yes' if message.get('forwarded_flag') else 'No'}\n"
            f"Edited: {'Yes' if message.get('edited_flag') else 'No'}\n"
            f"Status: {format_message_status(message, metadata)}\n"
            f"Evidence IDs: {', '.join(str(item) for item in evidence_ids) or '-'}"
        )
        self.open_evidence_btn.setEnabled(bool(evidence_ids))
        self.view_timeline_btn.setEnabled(bool(message.get("external_message_id")))

    def _open_selected_evidence(self) -> None:
        if not self._selected_message or not self._selected_conversation:
            return
        attachments = self.service.list_attachments_for_message(self._selected_message["message_id"])
        evidence_id = next((row.get("evidence_id") for row in attachments if row.get("evidence_id") is not None), None)
        if evidence_id is None:
            return
        self._evidence_viewer = EvidenceViewer(
            case_number=self.case_number,
            device_uid=self.device_uid or self._selected_conversation.get("device_uid"),
            db_path=self._db_path,
            focus_evidence_id=evidence_id,
        )
        self._evidence_viewer.show()
        self._evidence_viewer.raise_()
        self._evidence_viewer.activateWindow()

    def _open_selected_timeline_event(self) -> None:
        if not self._selected_message or not self._selected_conversation:
            return
        app_key = self._selected_conversation.get("app_key") or "whatsapp"
        external_id = self._selected_message.get("external_message_id")
        if not external_id:
            return
        dedup_key = build_message_timeline_dedup_key(
            app_key,
            self._selected_conversation["conversation_id"],
            external_id,
        )
        self._timeline_viewer = TimelineViewer(
            case_number=self.case_number,
            device_uid=self.device_uid or self._selected_conversation.get("device_uid"),
            db_path=self._db_path,
            focus_dedup_key=dedup_key,
        )
        self._timeline_viewer.show()
        self._timeline_viewer.raise_()
        self._timeline_viewer.activateWindow()

    def _apply_filters(self) -> None:
        self._reload_conversations()
        if self._selected_conversation:
            self._reload_messages(initial=True)
            self._reload_conversation_details()

    def _export_conversation(self, fmt: str) -> None:
        if not self._selected_conversation:
            QMessageBox.warning(self, "No Conversation Selected", "Select a conversation before exporting.")
            return
        default_name = f"{self.case_number}_conversation_{self._selected_conversation['conversation_id']}.{fmt}"
        file_filter = "JSON Files (*.json)" if fmt == "json" else "CSV Files (*.csv)"
        path_text, _ = QFileDialog.getSaveFileName(self, f"Export Conversation as {fmt.upper()}", default_name, file_filter)
        if not path_text:
            return
        payload = self.service.build_conversation_export_payload(self._selected_conversation["conversation_id"])
        path = Path(path_text)
        try:
            if fmt == "json":
                count = export_conversation_to_json(payload, path)
            else:
                count = export_conversation_to_csv(payload, path)
            QMessageBox.information(self, "Export Complete", f"Exported {count} messages to {path}")
        except OSError as exc:
            QMessageBox.critical(self, "Export Failed", str(exc))
