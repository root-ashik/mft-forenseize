"""Unified contacts workspace — single contacts investigation page."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class ContactsHubPage(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._factory: Optional[Callable[[], QWidget]] = None
        self._content_widget: Optional[QWidget] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.host = QWidget(self)
        self.host_layout = QVBoxLayout(self.host)
        self.host_layout.setContentsMargins(0, 0, 0, 0)
        self.placeholder = QLabel("Open a case with acquired contacts to begin.")
        self.placeholder.setObjectName("muted")
        self.host_layout.addWidget(self.placeholder)
        layout.addWidget(self.host, stretch=1)

    def set_view_factory(self, factory: Callable[[], QWidget]) -> None:
        self._factory = factory
        self.ensure_loaded()

    def ensure_loaded(self, *, force: bool = False) -> None:
        if self._factory is None:
            return
        if self._content_widget is not None and not force:
            return
        while self.host_layout.count():
            item = self.host_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._content_widget = self._factory()
        self.host_layout.addWidget(self._content_widget)

    def reset(self) -> None:
        self._content_widget = None
        while self.host_layout.count():
            item = self.host_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.host_layout.addWidget(self.placeholder)
