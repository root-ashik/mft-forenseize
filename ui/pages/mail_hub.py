"""Mail workspace hub — import and open forensic mail viewer."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.mail.source_profiles import supported_import_labels


class MailHubPage(QWidget):
    import_requested = Signal()
    import_path_requested = Signal(str)
    viewer_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._viewer_factory: Optional[Callable[[], QWidget]] = None
        self.setAcceptDrops(True)
        self.stack = QStackedWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

        picker = QWidget()
        picker_layout = QVBoxLayout(picker)
        picker_layout.setSpacing(14)
        title = QLabel("Mail Investigation")
        title.setObjectName("page-title")
        subtitle = QLabel(
            "Drag and drop mail evidence, or use Import Mail. "
            "Formats are detected automatically — no manual parser selection."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        picker_layout.addWidget(title)
        picker_layout.addWidget(subtitle)

        formats = QFrame()
        formats.setObjectName("card")
        formats_layout = QVBoxLayout(formats)
        formats_layout.setContentsMargins(24, 18, 24, 18)
        formats_layout.addWidget(QLabel("Supported imports"))
        for label in supported_import_labels():
            row = QLabel(f"✓ {label}")
            row.setObjectName("muted")
            formats_layout.addWidget(row)
        picker_layout.addWidget(formats)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        card_layout.setSpacing(12)
        card_layout.addWidget(QLabel("Forensic email evidence — read-only, hashed, timeline-integrated."))
        drop_hint = QLabel("Drop MBOX, EML, MSG, Maildir folders, or ZIP archives here.")
        drop_hint.setObjectName("muted")
        drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(drop_hint)
        row = QHBoxLayout()
        import_btn = QPushButton("Import Mail")
        import_btn.setObjectName("primary-btn")
        import_btn.clicked.connect(self.import_requested.emit)
        open_btn = QPushButton("Open Mail Viewer")
        open_btn.setObjectName("action-btn")
        open_btn.clicked.connect(self.viewer_requested.emit)
        row.addWidget(import_btn)
        row.addWidget(open_btn)
        row.addStretch()
        card_layout.addLayout(row)
        self.indexed_label = QLabel("")
        self.indexed_label.setObjectName("muted")
        self.indexed_label.setWordWrap(True)
        card_layout.addWidget(self.indexed_label)
        picker_layout.addWidget(card)
        picker_layout.addStretch()
        self.stack.addWidget(picker)

        self.viewer_host = QWidget()
        self.viewer_layout = QVBoxLayout(self.viewer_host)
        self.viewer_layout.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.viewer_host)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.import_path_requested.emit(path)
                event.acceptProposedAction()
                return

    def set_viewer_factory(self, factory: Callable[[], QWidget]) -> None:
        self._viewer_factory = factory

    def show_picker(self) -> None:
        self.stack.setCurrentIndex(0)

    def set_indexed_count(self, count: int) -> None:
        if count > 0:
            self.indexed_label.setText(
                f"{count:,} message(s) indexed for this case — click Open Mail Viewer to browse."
            )
        else:
            self.indexed_label.setText("No mail indexed yet — import MBOX, EML, MSG, or a mail folder.")

    def show_viewer(self) -> None:
        if self._viewer_factory is None:
            return
        while self.viewer_layout.count():
            item = self.viewer_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self.viewer_layout.addWidget(self._viewer_factory())
        self.stack.setCurrentIndex(1)
