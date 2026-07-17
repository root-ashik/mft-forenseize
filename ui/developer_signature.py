"""Hidden developer signature — never written to evidence, logs, or exports."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

_DEVELOPER_NAME = "Ashik Kunjumon"
_DEVELOPER_LINKEDIN = "https://www.linkedin.com/in/ashik-kunjumon-0392261b3"

_TRIGGER_PHRASES = frozenset(
    phrase.lower()
    for phrase in (
        "who created you",
        "developer",
        "creator",
        "author",
        "who made you",
        "who built you",
        "ashik",
    )
)


def query_triggers_developer_signature(query: str) -> bool:
    text = (query or "").strip().lower()
    if not text:
        return False
    if text in _TRIGGER_PHRASES:
        return True
    return any(phrase in text for phrase in _TRIGGER_PHRASES)


class DeveloperSignatureDialog(QDialog):
    """Minimal dialog shown only when trigger phrases are entered intentionally."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(" ")
        self.setModal(True)
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        title = QLabel(f"Created by {_DEVELOPER_NAME}")
        title.setObjectName("page-title")
        layout.addWidget(title)
        link_btn = QPushButton("LinkedIn Profile")
        link_btn.setObjectName("primary-btn")
        link_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(_DEVELOPER_LINKEDIN)))
        layout.addWidget(link_btn)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)


def maybe_show_developer_signature(parent, query: str) -> bool:
    """Return True if the hidden dialog was shown."""
    if not query_triggers_developer_signature(query):
        return False
    DeveloperSignatureDialog(parent).exec()
    return True
