"""Single-workspace navigation with back button and breadcrumb trail."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget


@dataclass
class NavFrame:
    page_id: str
    title: str
    params: Dict[str, Any] = field(default_factory=dict)


class WorkspaceNavigator(QWidget):
    """Header (back + breadcrumb) above a page stack — no separate windows."""

    navigated = Signal(str, dict)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._pages: Dict[str, QWidget] = {}
        self._history: List[NavFrame] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self._chrome = QFrame(self)
        self._chrome.setObjectName("workspace-chrome")
        chrome_layout = QHBoxLayout(self._chrome)
        chrome_layout.setContentsMargins(0, 0, 0, 0)
        chrome_layout.setSpacing(12)

        self.back_btn = QPushButton("← Back")
        self.back_btn.setObjectName("nav-back-btn")
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(self.go_back)
        self.back_btn.setVisible(False)

        self.breadcrumb = QLabel("Dashboard")
        self.breadcrumb.setObjectName("breadcrumb")
        self.breadcrumb.setWordWrap(True)

        chrome_layout.addWidget(self.back_btn)
        chrome_layout.addWidget(self.breadcrumb, stretch=1)
        layout.addWidget(self._chrome)

        self.stack = QStackedWidget(self)
        layout.addWidget(self.stack, stretch=1)

    def register_page(self, page_id: str, widget: QWidget) -> None:
        self._pages[page_id] = widget
        self.stack.addWidget(widget)

    def push(self, page_id: str, title: str, *, params: Optional[Dict[str, Any]] = None, reset: bool = False) -> None:
        if page_id not in self._pages:
            return
        frame = NavFrame(page_id=page_id, title=title, params=dict(params or {}))
        if reset:
            self._history = [frame]
        else:
            if self._history and self._history[-1].page_id == page_id:
                self._history[-1] = frame
            else:
                self._history.append(frame)
        self._show_current()

    def replace_root(self, page_id: str, title: str, *, params: Optional[Dict[str, Any]] = None) -> None:
        self.push(page_id, title, params=params, reset=True)

    def go_back(self) -> None:
        if len(self._history) <= 1:
            return
        self._history.pop()
        self._show_current()

    def current_frame(self) -> Optional[NavFrame]:
        return self._history[-1] if self._history else None

    def _show_current(self) -> None:
        frame = self.current_frame()
        if frame is None:
            return
        widget = self._pages.get(frame.page_id)
        if widget is None:
            return
        self.stack.setCurrentWidget(widget)
        self.back_btn.setVisible(len(self._history) > 1)
        trail = "  →  ".join(item.title for item in self._history)
        self.breadcrumb.setText(trail)
        self.navigated.emit(frame.page_id, frame.params)
