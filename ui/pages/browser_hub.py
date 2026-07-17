"""Browser workspace — pick a browser, then browse parsed artifacts."""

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

_BROWSER_APPS = (
    ("all", "All Browsers", "ALL", "Combined history, downloads, bookmarks, cookies, and cache"),
    ("chrome", "Google Chrome", "CH", "Chrome history, downloads, bookmarks, cookies, and cache"),
    ("firefox", "Firefox", "FF", "Firefox history, downloads, bookmarks, cookies, and cache"),
    ("edge", "Microsoft Edge", "ED", "Edge history, downloads, bookmarks, cookies, and cache"),
    ("brave", "Brave", "BR", "Brave history, downloads, bookmarks, cookies, and cache"),
    ("samsung_internet", "Samsung Internet", "SM", "Samsung Internet browser artifacts"),
)


class _BrowserCard(QFrame):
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


class BrowserHubPage(QWidget):
    app_open_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._viewer_factory: Optional[Callable[[str], QWidget]] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.stack = QStackedWidget(self)

        picker = QWidget()
        picker_layout = QVBoxLayout(picker)
        picker_layout.setSpacing(12)
        title = QLabel("Browser")
        title.setObjectName("page-title")
        subtitle = QLabel(
            "Select a browser. Parsed history, downloads, bookmarks, cookies, cache, search terms, and links open inside this workspace."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        picker_layout.addWidget(title)
        picker_layout.addWidget(subtitle)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("workspace-tabs")
        for tab_name in ("All Browsers", "Chrome", "Firefox", "Edge", "Brave", "Samsung"):
            tab = QWidget()
            tab_layout = QVBoxLayout(tab)
            grid_host = QWidget()
            grid = QGridLayout(grid_host)
            grid.setSpacing(12)
            if tab_name == "All Browsers":
                apps = (_BROWSER_APPS[0],)
            else:
                key = {
                    "Chrome": "chrome",
                    "Firefox": "firefox",
                    "Edge": "edge",
                    "Brave": "brave",
                    "Samsung": "samsung_internet",
                }[tab_name]
                apps = tuple(item for item in _BROWSER_APPS if item[0] == key)
            for index, (key, label, badge, desc) in enumerate(apps):
                card = _BrowserCard(key, label, badge, desc, grid_host)
                card.selected.connect(self._on_card_selected)
                grid.addWidget(card, index // 2, index % 2)
            tab_layout.addWidget(grid_host)
            tab_layout.addStretch()
            self.tabs.addTab(tab, tab_name)
        picker_layout.addWidget(self.tabs, stretch=1)

        self.viewer_page = QWidget()
        self.viewer_layout = QVBoxLayout(self.viewer_page)
        self.viewer_layout.setContentsMargins(0, 0, 0, 0)
        self.viewer_placeholder = QLabel("Loading browser data…")
        self.viewer_placeholder.setObjectName("muted")
        self.viewer_layout.addWidget(self.viewer_placeholder)

        self.stack.addWidget(picker)
        self.stack.addWidget(self.viewer_page)
        layout.addWidget(self.stack, stretch=1)

    def set_viewer_factory(self, factory: Callable[[str], QWidget]) -> None:
        self._viewer_factory = factory

    def _on_card_selected(self, app_key: str) -> None:
        self.app_open_requested.emit(app_key)

    def show_browser(self, app_key: str) -> None:
        if self._viewer_factory is None:
            return
        while self.viewer_layout.count():
            item = self.viewer_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        host = self._viewer_factory(app_key)
        self.viewer_layout.addWidget(host)
        self.stack.setCurrentIndex(1)

    def show_app_picker(self) -> None:
        self.stack.setCurrentIndex(0)
