"""Messages workspace — one page, app tabs, in-workspace drill-down."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

_MESSAGING_APPS = (
    ("whatsapp", "WhatsApp", "WA"),
    ("telegram", "Telegram", "TG"),
    ("signal", "Signal", "SG"),
    ("messenger", "Messenger", "MSG"),
    ("instagram", "Instagram", "IG"),
    ("sms", "SMS / MMS", "SMS"),
)


class _AppCard(QFrame):
    selected = Signal(str)

    def __init__(self, app_key: str, title: str, badge: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.app_key = app_key
        self.setObjectName("hub-card")
        self.setMinimumHeight(100)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        icon = QLabel(badge)
        icon.setObjectName("hub-card-icon")
        name = QLabel(title)
        name.setObjectName("hub-card-title")
        layout.addWidget(icon)
        layout.addWidget(name, stretch=1)
        open_btn = QPushButton("Open")
        open_btn.setObjectName("action-btn")
        open_btn.clicked.connect(lambda: self.selected.emit(self.app_key))
        layout.addWidget(open_btn)


class MessagesHubPage(QWidget):
    app_open_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._conversation_host_factory: Optional[Callable[[str], QWidget]] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.stack = QStackedWidget(self)

        picker = QWidget()
        picker_layout = QVBoxLayout(picker)
        picker_layout.setSpacing(12)
        title = QLabel("Messages")
        title.setObjectName("page-title")
        subtitle = QLabel("Select a messaging application. Conversations open inside this workspace.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        picker_layout.addWidget(title)
        picker_layout.addWidget(subtitle)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("workspace-tabs")
        for tab_name in ("All Apps", "WhatsApp", "Telegram", "Signal", "Messenger", "Instagram", "SMS"):
            tab = QWidget()
            tab_layout = QVBoxLayout(tab)
            grid_host = QWidget()
            grid = QGridLayout(grid_host)
            grid.setSpacing(12)
            apps = _MESSAGING_APPS if tab_name == "All Apps" else tuple(a for a in _MESSAGING_APPS if a[0] == tab_name.lower().replace(" / mms", "").replace(" ", ""))
            if tab_name == "SMS":
                apps = (("sms", "SMS / MMS", "SMS"),)
            for index, (key, label, badge) in enumerate(apps):
                card = _AppCard(key, label, badge, grid_host)
                card.selected.connect(self._on_card_selected)
                grid.addWidget(card, index // 2, index % 2)
            tab_layout.addWidget(grid_host)
            tab_layout.addStretch()
            self.tabs.addTab(tab, tab_name)
        picker_layout.addWidget(self.tabs, stretch=1)

        self.conversation_page = QWidget()
        self.conversation_layout = QVBoxLayout(self.conversation_page)
        self.conversation_layout.setContentsMargins(0, 0, 0, 0)
        self.conversation_placeholder = QLabel("Loading conversations…")
        self.conversation_placeholder.setObjectName("muted")
        self.conversation_layout.addWidget(self.conversation_placeholder)

        self.stack.addWidget(picker)
        self.stack.addWidget(self.conversation_page)
        layout.addWidget(self.stack, stretch=1)

    def set_conversation_host_factory(self, factory: Callable[[str], QWidget]) -> None:
        self._conversation_host_factory = factory

    def _on_card_selected(self, app_key: str) -> None:
        """User clicked an app card — request preparation from the dashboard."""
        self.app_open_requested.emit(app_key)

    def show_conversation(self, app_key: str) -> None:
        """Load conversation UI without re-triggering preparation."""
        if self._conversation_host_factory is not None:
            while self.conversation_layout.count():
                item = self.conversation_layout.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
            host = self._conversation_host_factory(app_key)
            self.conversation_layout.addWidget(host)
            self.stack.setCurrentIndex(1)

    def show_app_picker(self) -> None:
        self.stack.setCurrentIndex(0)
