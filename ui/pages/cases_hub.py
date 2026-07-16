"""Cases management — inline workspace page."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget


class CasesHubPage(QWidget):
    new_case_requested = Signal()
    open_case_requested = Signal()
    close_case_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._case_list_provider: Optional[Callable[[], list]] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        title = QLabel("Cases")
        title.setObjectName("page-title")
        subtitle = QLabel("Create, open, and manage forensic cases without leaving the workspace.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        actions = QHBoxLayout()
        new_btn = QPushButton("New Case")
        new_btn.setObjectName("primary-btn")
        new_btn.clicked.connect(self.new_case_requested.emit)
        open_btn = QPushButton("Open Case")
        open_btn.setObjectName("action-btn")
        open_btn.clicked.connect(self.open_case_requested.emit)
        close_btn = QPushButton("Close Current Case")
        close_btn.clicked.connect(self.close_case_requested.emit)
        actions.addWidget(new_btn)
        actions.addWidget(open_btn)
        actions.addWidget(close_btn)
        actions.addStretch()
        layout.addLayout(actions)

        self.current_case_label = QLabel("No case loaded")
        self.current_case_label.setObjectName("info-value")
        layout.addWidget(self.current_case_label)

        self.case_list = QListWidget()
        layout.addWidget(self.case_list, stretch=1)

    def set_case_list_provider(self, provider: Callable[[], list]) -> None:
        self._case_list_provider = provider

    def refresh(self, *, current_case: Optional[str] = None) -> None:
        if current_case:
            self.current_case_label.setText(f"Current case: {current_case}")
        else:
            self.current_case_label.setText("No case loaded")
        self.case_list.clear()
        if self._case_list_provider is None:
            return
        for case in self._case_list_provider():
            number = case.get("case_number", "Unknown")
            name = case.get("case_name", "")
            self.case_list.addItem(f"{number} — {name}")
