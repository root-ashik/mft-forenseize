"""Calls workspace — app picker and in-workspace drill-down (like Messages)."""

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

_CALL_SOURCES = (
    ("phone", "Phone", "PH", "Native cellular call history from the device dialer"),
    ("whatsapp", "WhatsApp", "WA", "WhatsApp voice and video calls"),
    ("telegram", "Telegram", "TG", "Telegram voice calls"),
    ("signal", "Signal", "SG", "Signal voice calls"),
    ("messenger", "Messenger", "MSG", "Messenger voice/video calls"),
    ("instagram", "Instagram", "IG", "Instagram call history"),
)


class _CallSourceCard(QFrame):
    selected = Signal(str)

    def __init__(
        self,
        app_key: str,
        title: str,
        badge: str,
        description: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.app_key = app_key
        self.setObjectName("hub-card")
        self.setMinimumHeight(110)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        top = QHBoxLayout()
        icon = QLabel(badge)
        icon.setObjectName("hub-card-icon")
        name = QLabel(title)
        name.setObjectName("hub-card-title")
        top.addWidget(icon)
        top.addWidget(name, stretch=1)
        open_btn = QPushButton("Open")
        open_btn.setObjectName("action-btn")
        open_btn.clicked.connect(lambda: self.selected.emit(self.app_key))
        top.addWidget(open_btn)
        layout.addLayout(top)

        desc = QLabel(description)
        desc.setObjectName("muted")
        desc.setWordWrap(True)
        layout.addWidget(desc)


class CallsHubPage(QWidget):
    app_open_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._calls_host_factory: Optional[Callable[[str], QWidget]] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.stack = QStackedWidget(self)

        picker = QWidget()
        picker_layout = QVBoxLayout(picker)
        picker_layout.setSpacing(12)
        title = QLabel("Calls")
        title.setObjectName("page-title")
        subtitle = QLabel(
            "Select a call source. Phone shows native dialer logs; other apps show VoIP call history parsed from chat databases."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        picker_layout.addWidget(title)
        picker_layout.addWidget(subtitle)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("workspace-tabs")
        tab_names = ("All Sources", "Phone", "WhatsApp", "Telegram", "Signal", "Messenger", "Instagram")
        for tab_name in tab_names:
            tab = QWidget()
            tab_layout = QVBoxLayout(tab)
            grid_host = QWidget()
            grid = QGridLayout(grid_host)
            grid.setSpacing(12)
            if tab_name == "All Sources":
                apps = _CALL_SOURCES
            elif tab_name == "Phone":
                apps = (("phone", "Phone", "PH", "Native cellular call history from the device dialer"),)
            else:
                key = tab_name.lower()
                apps = tuple(item for item in _CALL_SOURCES if item[0] == key)
            for index, (key, label, badge, desc) in enumerate(apps):
                card = _CallSourceCard(key, label, badge, desc, grid_host)
                card.selected.connect(self._on_card_selected)
                grid.addWidget(card, index // 2, index % 2)
            tab_layout.addWidget(grid_host)
            tab_layout.addStretch()
            self.tabs.addTab(tab, tab_name)
        picker_layout.addWidget(self.tabs, stretch=1)

        self.calls_page = QWidget()
        self.calls_layout = QVBoxLayout(self.calls_page)
        self.calls_layout.setContentsMargins(0, 0, 0, 0)
        self.calls_placeholder = QLabel("Loading call logs…")
        self.calls_placeholder.setObjectName("muted")
        self.calls_layout.addWidget(self.calls_placeholder)

        self.stack.addWidget(picker)
        self.stack.addWidget(self.calls_page)
        layout.addWidget(self.stack, stretch=1)

    def set_calls_host_factory(self, factory: Callable[[str], QWidget]) -> None:
        self._calls_host_factory = factory

    def _on_card_selected(self, app_key: str) -> None:
        self.app_open_requested.emit(app_key)

    def show_calls(self, app_key: str) -> None:
        if self._calls_host_factory is None:
            return
        while self.calls_layout.count():
            item = self.calls_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        host = self._calls_host_factory(app_key)
        self.calls_layout.addWidget(host)
        self.stack.setCurrentIndex(1)

    def show_app_picker(self) -> None:
        self.stack.setCurrentIndex(0)
