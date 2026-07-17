"""Acquisition workspace — tabbed extraction controls (no popups)."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QTabWidget, QTextEdit, QVBoxLayout, QWidget


class AcquisitionHubPage(QWidget):
    logical_requested = Signal()
    filesystem_requested = Signal()
    physical_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._log_provider: Optional[Callable[[], str]] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Acquisition")
        title.setObjectName("page-title")
        subtitle = QLabel("Run extractions and review history without leaving the workspace.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("workspace-tabs")

        self.tabs.addTab(self._build_logical_tab(), "Logical")
        self.tabs.addTab(self._build_logical_tab(filesystem=True), "File System")
        self.tabs.addTab(self._build_physical_tab(), "Physical")
        self.tabs.addTab(self._build_live_tab(), "Live Acquisition")
        self.tabs.addTab(self._build_history_tab(), "History")
        self.tabs.addTab(self._build_logs_tab(), "Logs")

        layout.addWidget(self.tabs, stretch=1)

    def _build_logical_tab(self, *, filesystem: bool = False) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setSpacing(14)
        if filesystem:
            lay.addWidget(QLabel("Start a file system extraction from this workspace."))
            btn = QPushButton("Start File System Extraction")
            btn.setObjectName("primary-btn")
            btn.clicked.connect(self.filesystem_requested.emit)
        else:
            lay.addWidget(QLabel("Full Device Acquisition collects everything supported on the device:"))
            details = QLabel(
                "• Contacts, SMS, and phone call logs\n"
                "• WhatsApp, Telegram, Signal, Messenger, Instagram\n"
                "• Browser history, downloads, bookmarks, cookies, and cache\n"
                "• Media, downloads, documents, system artifacts\n"
                "• Full storage sweep and deleted-file recovery"
            )
            details.setObjectName("muted")
            details.setWordWrap(True)
            lay.addWidget(details)
            btn = QPushButton("Start Full Device Acquisition")
            btn.setObjectName("primary-btn")
            btn.clicked.connect(self.logical_requested.emit)
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)
        lay.addStretch()
        return tab

    def _build_physical_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.addWidget(QLabel("Physical extraction requires dedicated hardware support."))
        btn = QPushButton("Physical Extraction (Coming Soon)")
        btn.setObjectName("action-btn")
        btn.clicked.connect(self.physical_requested.emit)
        lay.addWidget(btn)
        lay.addStretch()
        return tab

    def _build_live_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.addWidget(QLabel("Live acquisition captures volatile data while the device remains powered on."))
        btn = QPushButton("Start Live Acquisition")
        btn.setObjectName("action-btn")
        btn.clicked.connect(self.logical_requested.emit)
        lay.addWidget(btn)
        lay.addStretch()
        return tab

    def _build_history_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        self.history_text = QTextEdit()
        self.history_text.setReadOnly(True)
        self.history_text.setPlaceholderText("Acquisition history for this case will appear here.")
        lay.addWidget(self.history_text)
        return tab

    def _build_logs_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        self.log_view = QTextEdit()
        self.log_view.setObjectName("log-viewer")
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Acquisition logs stream here during extraction.")
        lay.addWidget(self.log_view)
        return tab

    def set_log_provider(self, provider: Callable[[], str]) -> None:
        self._log_provider = provider

    def refresh_logs(self) -> None:
        if self._log_provider is not None:
            self.log_view.setPlainText(self._log_provider())

    def set_history_text(self, text: str) -> None:
        self.history_text.setPlainText(text)

    def append_log(self, line: str) -> None:
        self.log_view.append(line)
