"""Collapsible artifact-category sidebar for the Evidence Explorer."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ui.evidence_viewer.artifact_categories import INVESTIGATION_CATEGORIES, count_for_investigation_category


class CategoryButton(QPushButton):
    """Single investigation category entry."""

    def __init__(self, *, category_key: str, icon: str, label: str, count: int, collapsed: bool, parent=None) -> None:
        text = icon if collapsed else f"{icon}  {label}"
        super().__init__(text, parent)
        self.category_key = category_key
        self._icon = icon
        self._label = label
        self._collapsed = collapsed
        self.setObjectName("category-nav-btn")
        self.setCheckable(True)
        self.setToolTip(f"{label} ({count:,})" if count else label)
        if not collapsed:
            self.setText(f"{icon}  {label}  ({count:,})" if count else f"{icon}  {label}")

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        count_text = self.toolTip().split("(")[-1].rstrip(")") if "(" in self.toolTip() else ""
        if collapsed:
            self.setText(self._icon)
        else:
            suffix = f"  ({count_text})" if count_text and count_text.isdigit() else ""
            self.setText(f"{self._icon}  {self._label}{suffix}")


class ArtifactSidebar(QFrame):
    """Left panel — artifact-centric investigation categories."""

    category_changed = Signal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("artifact-sidebar")
        self._collapsed = False
        self._buttons: Dict[str, CategoryButton] = {}
        self._active_key = "all"
        self._counts: Dict[str, int] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(4)

        header = QHBoxLayout()
        self.title_label = QLabel("Artifacts")
        self.title_label.setObjectName("section-title")
        header.addWidget(self.title_label)
        self.collapse_btn = QPushButton("«")
        self.collapse_btn.setObjectName("icon-btn")
        self.collapse_btn.setFixedWidth(28)
        self.collapse_btn.setToolTip("Collapse sidebar")
        self.collapse_btn.clicked.connect(self._toggle_collapsed)
        header.addWidget(self.collapse_btn)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._host = QWidget()
        self._list = QVBoxLayout(self._host)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(2)
        self._list.addStretch()
        scroll.setWidget(self._host)
        root.addWidget(scroll, stretch=1)

    def _toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        self.collapse_btn.setText("»" if self._collapsed else "«")
        self.collapse_btn.setToolTip("Expand sidebar" if self._collapsed else "Collapse sidebar")
        self.title_label.setVisible(not self._collapsed)
        self.setMinimumWidth(56 if self._collapsed else 180)
        self.setMaximumWidth(72 if self._collapsed else 260)
        for button in self._buttons.values():
            button.set_collapsed(self._collapsed)

    def rebuild(
        self,
        *,
        category_counts: Dict[str, int],
        total_count: int,
        bookmarked_count: int,
        deleted_count: int = 0,
        recovered_count: int = 0,
        timeline_count: int = 0,
    ) -> None:
        while self._list.count() > 1:
            item = self._list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._buttons.clear()

        for category in INVESTIGATION_CATEGORIES:
            count = count_for_investigation_category(
                category.key,
                category_counts=category_counts,
                total_count=total_count,
                bookmarked_count=bookmarked_count,
                deleted_count=deleted_count,
                recovered_count=recovered_count,
                timeline_count=timeline_count,
            )
            if count == 0 and category.key not in {"all", "bookmarks", "messages", "images"}:
                continue
            self._counts[category.key] = count
            button = CategoryButton(
                category_key=category.key,
                icon=category.icon,
                label=category.label,
                count=count,
                collapsed=self._collapsed,
            )
            button.clicked.connect(lambda checked=False, key=category.key: self._select(key))
            self._buttons[category.key] = button
            self._list.insertWidget(self._list.count() - 1, button)

        self.set_active(self._active_key or "all")

    def set_active(self, category_key: str) -> None:
        self._active_key = category_key
        for key, button in self._buttons.items():
            button.setChecked(key == category_key)
        from ui.evidence_viewer.artifact_categories import scope_for_investigation_category

        self.category_changed.emit(scope_for_investigation_category(category_key))

    def _select(self, category_key: str) -> None:
        self.set_active(category_key)
