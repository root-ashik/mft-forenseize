"""Center-panel source browser — apps and sources within a category."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ui.evidence_viewer.artifact_categories import ArtifactSource, sources_for_category


class SourceCard(QPushButton):
    """One artifact source entry (e.g. WhatsApp under Messages)."""

    def __init__(self, source: ArtifactSource, parent=None) -> None:
        super().__init__(parent)
        self.source = source
        self.setObjectName("source-card")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_text()

    def _refresh_text(self) -> None:
        activity = f"\n{self.source.last_activity}" if self.source.last_activity else ""
        self.setText(f"{self.source.icon}  {self.source.label}\n{self.source.count:,} items{activity}")


class SourceBrowser(QFrame):
    """Grid of sources for the active investigation category."""

    source_selected = Signal(dict)
    show_all_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("source-browser")
        self._active_key: Optional[str] = None
        self._category_key = "all"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        header = QHBoxLayout()
        self.title_label = QLabel("Sources")
        self.title_label.setObjectName("section-title")
        header.addWidget(self.title_label)
        self.all_btn = QPushButton("Show All")
        self.all_btn.setObjectName("icon-btn")
        self.all_btn.clicked.connect(self.show_all_requested.emit)
        header.addStretch()
        header.addWidget(self.all_btn)
        layout.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMaximumHeight(120)
        self._host = QWidget()
        self._grid = QGridLayout(self._host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(6)
        scroll.setWidget(self._host)
        layout.addWidget(scroll)

        self._cards: Dict[str, SourceCard] = {}

    def rebuild(self, category_key: str, *, category_counts: Dict[str, int]) -> None:
        self._category_key = category_key
        self._clear_cards()
        sources = sources_for_category(category_key, category_counts=category_counts)
        if not sources:
            self.setVisible(False)
            return
        self.setVisible(True)
        self.title_label.setText(f"{category_key.replace('_', ' ').title()} Sources")
        columns = 4
        for index, source in enumerate(sources):
            card = SourceCard(source)
            card.clicked.connect(lambda checked=False, src=source: self._select(src.key, src.scope))
            self._cards[source.key] = card
            row, col = divmod(index, columns)
            self._grid.addWidget(card, row, col)

    def _clear_cards(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards.clear()

    def _select(self, source_key: str, scope: Dict[str, Any]) -> None:
        self._active_key = source_key
        for key, card in self._cards.items():
            card.setChecked(key == source_key)
        self.source_selected.emit(scope)

    def clear_selection(self) -> None:
        self._active_key = None
        for card in self._cards.values():
            card.setChecked(False)

    def select_source(self, source_key: str) -> bool:
        card = self._cards.get(source_key)
        if card is None:
            return False
        self._select(source_key, card.source.scope)
        return True
