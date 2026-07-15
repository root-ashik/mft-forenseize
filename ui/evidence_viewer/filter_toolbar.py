"""Compact filter toolbar for the Evidence Viewer."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui.evidence_viewer.constants import (
    ACQUISITION_SOURCE_OPTIONS,
    CATEGORY_FILTER_OPTIONS,
    WHATSAPP_FILTER_OPTIONS,
)


class FilterToolbar(QFrame):
    """Top toolbar — search, quick filters, reset, export."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self._change_handler: Optional[Callable[[], None]] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(4)

        row1 = QHBoxLayout()
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search filename, path, hash, category…")
        self.search_box.textChanged.connect(self._emit_change)
        row1.addWidget(self.search_box, stretch=3)

        self.application_box = self._combo("Application", ["All Applications", "WhatsApp", "Telegram", "Signal", "Messenger", "Instagram", "Browser", "System"])
        self.category_box = self._combo("Category", list(CATEGORY_FILTER_OPTIONS))
        self.file_type_box = self._combo("File Type", ["All File Types", "Images", "Video", "Audio", "Document", "Database", "Log"])
        self.extension_box = self._combo("Extension", ["All Extensions"])
        row1.addWidget(self.application_box[0])
        row1.addWidget(self.application_box[1])
        row1.addWidget(self.category_box[0])
        row1.addWidget(self.category_box[1])
        row1.addWidget(self.file_type_box[0])
        row1.addWidget(self.file_type_box[1])
        row1.addWidget(self.extension_box[0])
        row1.addWidget(self.extension_box[1])
        outer.addLayout(row1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMaximumHeight(72)
        quick_host = QWidget()
        quick_layout = QGridLayout(quick_host)
        quick_layout.setContentsMargins(0, 0, 0, 0)
        quick_layout.setHorizontalSpacing(8)
        quick_layout.setVerticalSpacing(4)

        self.date_box = self._combo("Date", ["All Dates", "Today", "Last 7 Days", "Last 30 Days", "Last 90 Days"])
        self.status_box = self._combo("Status", ["All Status", "Bookmarked", "Recovered", "Deleted", "Parser Ready", "Hash Verified"])
        self.source_box = self._combo("Source", list(ACQUISITION_SOURCE_OPTIONS))
        self.whatsapp_box = self._combo("WhatsApp", list(WHATSAPP_FILTER_OPTIONS))
        self.sort_box = self._combo("Sort", ["Acquired", "Filename", "Size", "Created", "Modified", "Category", "Evidence ID"])
        self.sort_order_box = self._combo("Order", ["Descending", "Ascending"])

        self.hash_box = QLineEdit()
        self.hash_box.setPlaceholderText("SHA256 / MD5")
        self.hash_box.textChanged.connect(self._emit_change)

        self.size_box = self._combo("Size", ["All Sizes", "< 1 MB", "1–10 MB", "10–100 MB", "> 100 MB"])

        quick_layout.addWidget(QLabel("Quick Filters"), 0, 0)
        quick_layout.addWidget(self.date_box[1], 0, 1)
        quick_layout.addWidget(self.status_box[1], 0, 2)
        quick_layout.addWidget(self.source_box[1], 0, 3)
        quick_layout.addWidget(self.whatsapp_box[1], 0, 4)
        quick_layout.addWidget(self.hash_box, 0, 5)
        quick_layout.addWidget(self.size_box[1], 0, 6)
        quick_layout.addWidget(self.sort_box[1], 0, 7)
        quick_layout.addWidget(self.sort_order_box[1], 0, 8)

        self.chk_bookmarked = QCheckBox("Bookmarked")
        self.chk_recovered = QCheckBox("Recovered")
        self.chk_deleted = QCheckBox("Deleted")
        self.chk_parser_ready = QCheckBox("Parser Ready")
        self.chk_hash_verified = QCheckBox("Hash Verified")
        self.chk_timeline = QCheckBox("Timeline Linked")
        self.chk_conversation = QCheckBox("Conversation Linked")
        for idx, checkbox in enumerate(
            [
                self.chk_bookmarked,
                self.chk_recovered,
                self.chk_deleted,
                self.chk_parser_ready,
                self.chk_hash_verified,
                self.chk_timeline,
                self.chk_conversation,
            ]
        ):
            checkbox.toggled.connect(self._emit_change)
            quick_layout.addWidget(checkbox, 1, idx)

        scroll.setWidget(quick_host)
        outer.addWidget(scroll)

        actions = QHBoxLayout()
        self.reset_btn = QPushButton("Reset Filters")
        self.reset_btn.clicked.connect(self.reset_filters)
        self.export_btn = QPushButton("Export Current View")
        self.export_btn.clicked.connect(self._export_clicked)
        actions.addWidget(self.reset_btn)
        actions.addWidget(self.export_btn)
        actions.addStretch()
        outer.addLayout(actions)

        self._export_handler: Optional[Callable[[], None]] = None

    def _combo(self, label: str, items: list) -> tuple[QLabel, QComboBox]:
        combo = QComboBox()
        combo.addItems(items)
        combo.currentTextChanged.connect(self._emit_change)
        return QLabel(label), combo

    def set_change_handler(self, callback: Callable[[], None]) -> None:
        self._change_handler = callback

    def set_export_handler(self, callback: Callable[[], None]) -> None:
        self._export_handler = callback

    def _export_clicked(self) -> None:
        if self._export_handler:
            self._export_handler()

    def _emit_change(self, *_args) -> None:
        if self._change_handler:
            self._change_handler()

    def set_extensions(self, extensions: list[str]) -> None:
        current = self.extension_box[1].currentText()
        self.extension_box[1].blockSignals(True)
        self.extension_box[1].clear()
        self.extension_box[1].addItem("All Extensions")
        for ext in extensions:
            self.extension_box[1].addItem(ext)
        index = self.extension_box[1].findText(current)
        if index >= 0:
            self.extension_box[1].setCurrentIndex(index)
        self.extension_box[1].blockSignals(False)

    def filter_state(self) -> Dict[str, Any]:
        size_map = {
            "< 1 MB": (None, 1024 * 1024),
            "1–10 MB": (1024 * 1024, 10 * 1024 * 1024),
            "10–100 MB": (10 * 1024 * 1024, 100 * 1024 * 1024),
            "> 100 MB": (100 * 1024 * 1024, None),
        }
        min_size = max_size = None
        size_choice = self.size_box[1].currentText()
        if size_choice in size_map:
            min_size, max_size = size_map[size_choice]

        return {
            "search_text": self.search_box.text(),
            "application_filter": self.application_box[1].currentText(),
            "category_filter": self.category_box[1].currentText(),
            "file_type_filter": self.file_type_box[1].currentText(),
            "extension_filter": self.extension_box[1].currentText(),
            "hash_filter": self.hash_box.text(),
            "date_filter": self.date_box[1].currentText(),
            "status_filter": self.status_box[1].currentText(),
            "acquisition_source": self.source_box[1].currentText(),
            "whatsapp_filter": self.whatsapp_box[1].currentText(),
            "sort_field": self.sort_box[1].currentText(),
            "sort_order": self.sort_order_box[1].currentText(),
            "bookmarked": self.chk_bookmarked.isChecked() or None,
            "recovered": self.chk_recovered.isChecked() or None,
            "deleted": self.chk_deleted.isChecked() or None,
            "parser_ready": self.chk_parser_ready.isChecked() or None,
            "hash_verified": self.chk_hash_verified.isChecked() or None,
            "timeline_linked": self.chk_timeline.isChecked() or None,
            "conversation_linked": self.chk_conversation.isChecked() or None,
            "min_size": min_size,
            "max_size": max_size,
        }

    def reset_filters(self) -> None:
        widgets = [
            self.search_box,
            self.hash_box,
            self.application_box[1],
            self.category_box[1],
            self.file_type_box[1],
            self.extension_box[1],
            self.date_box[1],
            self.status_box[1],
            self.source_box[1],
            self.whatsapp_box[1],
            self.size_box[1],
            self.sort_box[1],
            self.sort_order_box[1],
        ]
        for widget in widgets:
            widget.blockSignals(True)
        self.search_box.clear()
        self.hash_box.clear()
        for combo in widgets[2:]:
            combo.setCurrentIndex(0)
        for checkbox in [
            self.chk_bookmarked,
            self.chk_recovered,
            self.chk_deleted,
            self.chk_parser_ready,
            self.chk_hash_verified,
            self.chk_timeline,
            self.chk_conversation,
        ]:
            checkbox.blockSignals(True)
            checkbox.setChecked(False)
            checkbox.blockSignals(False)
        for widget in widgets:
            widget.blockSignals(False)
        self._emit_change()
