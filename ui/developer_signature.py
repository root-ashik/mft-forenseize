"""Hidden developer Easter egg — UI-only; never written to evidence, logs, or exports."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.branding import apply_brand_title

_CLICKS_REQUIRED = 7
_CLICK_RESET_MS = 4000

_DEVELOPER_NAME = "Ashik Kunjumon"
_DEVELOPER_ROLE = "Digital Forensic Software Developer"
_DEVELOPER_LINKEDIN = "https://www.linkedin.com/in/ashik-kunjumon-0392261b3"


class _EasterEggClickTracker:
    """Shared consecutive click counter across all brand title labels."""

    _count = 0
    _timer: QTimer | None = None

    @classmethod
    def _ensure_timer(cls) -> None:
        if cls._timer is None:
            cls._timer = QTimer()
            cls._timer.setSingleShot(True)
            cls._timer.timeout.connect(cls._reset)

    @classmethod
    def register(cls, parent: QWidget) -> None:
        cls._ensure_timer()
        cls._count += 1
        cls._timer.stop()
        if cls._count >= _CLICKS_REQUIRED:
            cls._count = 0
            DeveloperInformationDialog(parent).exec()
            return
        cls._timer.start(_CLICK_RESET_MS)

    @classmethod
    def _reset(cls) -> None:
        cls._count = 0


class BrandTitleLabel(QLabel):
    """ONE4ALL brand mark — secretly counts consecutive clicks for the Easter egg."""

    def __init__(self, parent: QWidget | None = None, *, size_pt: int = 26) -> None:
        super().__init__(parent)
        apply_brand_title(self, size_pt=size_pt)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            _EasterEggClickTracker.register(self)


class DeveloperInformationDialog(QDialog):
    """Premium popup shown only after seven consecutive logo clicks."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Developer Information")
        self.setModal(True)
        self.setMinimumWidth(420)
        self.setObjectName("developer-easter-egg-dialog")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        card = QFrame(self)
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)

        created_by = QLabel("Created by")
        created_by.setObjectName("muted")
        created_by.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(created_by)

        name = QLabel(_DEVELOPER_NAME)
        name.setObjectName("page-title")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(name)

        role = QLabel(_DEVELOPER_ROLE)
        role.setObjectName("subtitle")
        role.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(role)

        layout.addSpacing(8)

        linkedin_label = QLabel("LinkedIn:")
        linkedin_label.setObjectName("muted")
        linkedin_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(linkedin_label)

        link = QLabel(_DEVELOPER_LINKEDIN)
        link.setObjectName("muted")
        link.setAlignment(Qt.AlignmentFlag.AlignCenter)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        link.setOpenExternalLinks(False)
        layout.addWidget(link)

        layout.addSpacing(12)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        open_btn = QPushButton("Open LinkedIn")
        open_btn.setObjectName("primary-btn")
        open_btn.clicked.connect(self._open_linkedin)
        copy_btn = QPushButton("Copy LinkedIn")
        copy_btn.setObjectName("action-btn")
        copy_btn.clicked.connect(self._copy_linkedin)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(open_btn)
        buttons.addWidget(copy_btn)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        root.addWidget(card)

    def _open_linkedin(self) -> None:
        QDesktopServices.openUrl(QUrl(_DEVELOPER_LINKEDIN))

    def _copy_linkedin(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(_DEVELOPER_LINKEDIN)
