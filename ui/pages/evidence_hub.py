"""Evidence Explorer landing — large category cards."""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ui.evidence_viewer.artifact_categories import INVESTIGATION_CATEGORIES


# Cards shown on the Evidence Explorer hub (investigation categories).
EVIDENCE_HUB_CARDS: Tuple[Tuple[str, str, str, str], ...] = (
    ("images", "Images", "🖼", "Photos, screenshots, and image attachments"),
    ("videos", "Videos", "🎥", "Video files and screen recordings"),
    ("audio", "Audio", "🎵", "Voice notes, music, and audio files"),
    ("documents", "Documents", "📄", "PDFs, office files, and archives"),
    ("messages", "Messages", "💬", "Chat databases and messaging artifacts"),
    ("calls", "Calls", "📞", "Phone and app call logs"),
    ("contacts", "Contacts", "👥", "Device contacts with call history"),
    ("browser", "Browser", "🌐", "History, cookies, and downloads"),
    ("mail", "Mail", "📧", "Imported email archives and MIME evidence"),
    ("locations", "Locations", "📍", "GPS and map artifacts"),
    ("applications", "Applications", "📱", "Installed apps and APKs"),
    ("deleted", "Deleted & Recovered", "🗑", "Deleted and carved files"),
    ("timeline", "Timeline", "🧠", "Chronological investigation view"),
    ("bookmarks", "Bookmarks", "⭐", "Flagged evidence items"),
)


class _EvidenceCard(QFrame):
    clicked = Signal(str)

    def __init__(
        self,
        *,
        category_key: str,
        title: str,
        icon: str,
        description: str,
        count: int = 0,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.category_key = category_key
        self.setObjectName("hub-card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(220, 140)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)

        top = QHBoxLayout()
        icon_label = QLabel(icon)
        icon_label.setObjectName("hub-card-icon")
        count_label = QLabel(f"{count:,}" if count else "—")
        count_label.setObjectName("hub-card-count")
        self._count_label = count_label
        top.addWidget(icon_label)
        top.addStretch()
        top.addWidget(count_label)
        layout.addLayout(top)

        title_label = QLabel(title)
        title_label.setObjectName("hub-card-title")
        title_label.setWordWrap(True)
        layout.addWidget(title_label)

        desc = QLabel(description)
        desc.setObjectName("muted")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addStretch()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.category_key)
        super().mouseReleaseEvent(event)


class EvidenceHubPage(QWidget):
    """Card grid — selecting a card opens that evidence section in-workspace."""

    category_selected = Signal(str, object)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cards: Dict[str, _EvidenceCard] = {}
        self._count_provider: Optional[Callable[[], Dict[str, int]]] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)

        header = QVBoxLayout()
        title = QLabel("Evidence Explorer")
        title.setObjectName("page-title")
        subtitle = QLabel("Select an evidence category to investigate. Everything stays in this workspace.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        header.addWidget(title)
        header.addWidget(subtitle)
        outer.addLayout(header)

        all_btn_row = QHBoxLayout()
        self.all_evidence_btn = QPushButton("Browse All Evidence")
        self.all_evidence_btn.setObjectName("primary-btn")
        self.all_evidence_btn.clicked.connect(lambda: self.category_selected.emit("all", None))
        all_btn_row.addWidget(self.all_evidence_btn)
        self._counts_status = QLabel("")
        self._counts_status.setObjectName("muted")
        all_btn_row.addWidget(self._counts_status)
        all_btn_row.addStretch()
        outer.addLayout(all_btn_row)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(4, 4, 4, 4)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(18)

        labels = {item.key: item.label for item in INVESTIGATION_CATEGORIES}
        for index, (key, title_text, icon, desc) in enumerate(EVIDENCE_HUB_CARDS):
            card = _EvidenceCard(
                category_key=key,
                title=labels.get(key, title_text),
                icon=icon,
                description=desc,
                parent=host,
            )
            card.clicked.connect(self._on_card)
            self._cards[key] = card
            row, col = divmod(index, 3)
            grid.addWidget(card, row, col)

        scroll.setWidget(host)
        outer.addWidget(scroll, stretch=1)

    def set_count_provider(self, provider: Callable[[], Dict[str, int]]) -> None:
        self._count_provider = provider

    def set_counts_status(self, text: str) -> None:
        self._counts_status.setText(text)
        if text.lower().startswith("updating"):
            for card in self._cards.values():
                card._count_label.setText("…")

    def apply_counts(self, counts: Dict[str, int]) -> None:
        self._counts_status.setText("")
        total = sum(counts.values())
        for key, card in self._cards.items():
            count = counts.get(key, 0)
            if key == "deleted":
                count = counts.get("deleted", 0) + counts.get("recovered", 0)
            card._count_label.setText(f"{count:,}" if count else "—")
        self.all_evidence_btn.setText(f"Browse All Evidence ({total:,})")

    def refresh_counts(self) -> None:
        if self._count_provider is None:
            return
        try:
            counts = self._count_provider()
        except Exception:
            return
        self.apply_counts(counts)

    def _on_card(self, category_key: str) -> None:
        if category_key == "messages":
            self.category_selected.emit("messages_hub", None)
            return
        if category_key == "calls":
            self.category_selected.emit("calls_hub", None)
            return
        if category_key == "contacts":
            self.category_selected.emit("contacts_hub", None)
            return
        if category_key == "browser":
            self.category_selected.emit("browser_hub", None)
            return
        if category_key == "mail":
            self.category_selected.emit("mail_hub", None)
            return
        self.category_selected.emit(category_key, None)
