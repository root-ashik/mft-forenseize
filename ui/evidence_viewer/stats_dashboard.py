"""Top statistic cards for the Evidence Explorer dashboard."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ui.evidence_viewer.artifact_categories import dashboard_stat_cards


class StatCard(QFrame):
    """Compact clickable statistic card."""

    clicked = Signal(str)

    def __init__(self, *, card_key: str, label: str, icon: str, count: int, parent=None) -> None:
        super().__init__(parent)
        self.card_key = card_key
        self.setObjectName("stat-card")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(118)
        self.setMaximumWidth(150)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        header = QHBoxLayout()
        icon_label = QLabel(icon)
        icon_label.setObjectName("stat-card-icon")
        title = QLabel(label)
        title.setObjectName("stat-card-title")
        header.addWidget(icon_label)
        header.addWidget(title, stretch=1)
        layout.addLayout(header)

        self.value_label = QLabel(f"{count:,}")
        self.value_label.setObjectName("metric-value")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.value_label)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.card_key)
        super().mousePressEvent(event)

    def set_count(self, count: int) -> None:
        self.value_label.setText(f"{count:,}")


class StatsDashboard(QFrame):
    """Horizontal scrollable row of investigation statistic cards."""

    category_selected = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("stats-dashboard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        title = QLabel("Investigation Overview")
        title.setObjectName("section-title")
        layout.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMaximumHeight(92)

        self._cards_host = QWidget()
        self._cards_row = QHBoxLayout(self._cards_host)
        self._cards_row.setContentsMargins(0, 0, 0, 0)
        self._cards_row.setSpacing(8)
        self._cards_row.addStretch()
        scroll.setWidget(self._cards_host)
        layout.addWidget(scroll)

        self._cards: Dict[str, StatCard] = {}

    def rebuild(
        self,
        *,
        category_counts: Dict[str, int],
        total_count: int,
        bookmarked_count: int,
        deleted_count: int = 0,
        recovered_count: int = 0,
    ) -> None:
        while self._cards_row.count() > 1:
            item = self._cards_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards.clear()

        cards = dashboard_stat_cards(
            category_counts=category_counts,
            total_count=total_count,
            bookmarked_count=bookmarked_count,
            deleted_count=deleted_count,
            recovered_count=recovered_count,
        )
        for card in cards:
            if card["count"] == 0 and card["key"] not in {"bookmarks", "deleted"}:
                continue
            widget = StatCard(
                card_key=card["key"],
                label=card["label"],
                icon=card["icon"],
                count=card["count"],
            )
            widget.clicked.connect(self.category_selected.emit)
            self._cards[card["key"]] = widget
            self._cards_row.insertWidget(self._cards_row.count() - 1, widget)

    def highlight(self, card_key: Optional[str]) -> None:
        for key, card in self._cards.items():
            card.setProperty("active", key == card_key)
            card.style().unpolish(card)
            card.style().polish(card)
