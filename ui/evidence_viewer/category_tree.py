"""Category tree panel for the Evidence Viewer."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from ui.evidence_viewer.constants import (
    GENERIC_CATEGORIES,
    MESSAGING_APPLICATIONS,
    MESSAGING_SUBCATEGORIES,
)


class CategoryTreePanel(QFrame):
    """Left pane — hierarchical evidence categories with counts."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self._on_scope_changed: Optional[Callable[[Dict[str, Any]], None]] = None
        self._refreshing = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        title = QLabel("Evidence Categories")
        title.setObjectName("section-title")
        layout.addWidget(title)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self._handle_selection)
        layout.addWidget(self.tree, stretch=1)

    def set_scope_handler(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        self._on_scope_changed = callback

    def _handle_selection(self) -> None:
        if self._refreshing or not self._on_scope_changed:
            return
        item = self.tree.currentItem()
        if item is None:
            return
        scope = item.data(0, Qt.UserRole) or {"scope": "all"}
        self._on_scope_changed(scope)

    def rebuild(
        self,
        *,
        case_number: str,
        device_label: str,
        total_count: int,
        bookmarked_count: int,
        category_counts: Dict[str, int],
    ) -> None:
        self._refreshing = True
        self.tree.clear()

        case_item = QTreeWidgetItem([case_number])
        case_item.setData(0, Qt.UserRole, {"scope": "all"})
        self.tree.addTopLevelItem(case_item)

        device_item = QTreeWidgetItem([device_label])
        device_item.setData(0, Qt.UserRole, {"scope": "all"})
        case_item.addChild(device_item)

        all_item = QTreeWidgetItem([f"All Evidence ({total_count:,})"])
        all_item.setData(0, Qt.UserRole, {"scope": "all"})
        device_item.addChild(all_item)

        if bookmarked_count:
            bookmark_item = QTreeWidgetItem([f"Bookmarked ({bookmarked_count:,})"])
            bookmark_item.setData(0, Qt.UserRole, {"scope": "bookmarked"})
            device_item.addChild(bookmark_item)

        for app in MESSAGING_APPLICATIONS:
            app_total = sum(
                count
                for category, count in category_counts.items()
                if category.startswith(app)
            )
            if app_total == 0:
                continue
            app_item = QTreeWidgetItem([f"{app} ({app_total:,})"])
            app_item.setData(0, Qt.UserRole, {"scope": "category", "category_prefix": app})
            device_item.addChild(app_item)
            for sub in MESSAGING_SUBCATEGORIES:
                if sub == "Chats":
                    count = category_counts.get(f"{app} Chats", 0) + category_counts.get(f"{app} Databases", 0)
                    if app_total == 0:
                        continue
                    child = QTreeWidgetItem([f"{sub} ({count:,})"])
                    child.setData(
                        0,
                        Qt.UserRole,
                        {"scope": "category", "category_in": [f"{app} Chats", f"{app} Databases"]},
                    )
                    app_item.addChild(child)
                    continue

                category_name = f"{app} {sub}"
                count = category_counts.get(category_name, 0)
                if count == 0 and sub not in {"Images", "Videos", "Audio", "Documents", "Databases"}:
                    continue
                if count == 0:
                    continue
                child = QTreeWidgetItem([f"{sub} ({count:,})"])
                child.setData(0, Qt.UserRole, {"scope": "category", "category": category_name})
                app_item.addChild(child)
            app_item.setExpanded(True)

        for category in GENERIC_CATEGORIES:
            count = category_counts.get(category, 0)
            if count == 0:
                continue
            item = QTreeWidgetItem([f"{category} ({count:,})"])
            item.setData(0, Qt.UserRole, {"scope": "category", "category": category})
            device_item.addChild(item)

        # Uncategorized / other categories present in DB but not in tree template
        known = set(GENERIC_CATEGORIES)
        for app in MESSAGING_APPLICATIONS:
            for sub in MESSAGING_SUBCATEGORIES:
                if sub == "Chats":
                    known.add(f"{app} Chats")
                    known.add(f"{app} Databases")
                else:
                    known.add(f"{app} {sub}")
        for category, count in sorted(category_counts.items()):
            if count == 0 or category in known:
                continue
            item = QTreeWidgetItem([f"{category} ({count:,})"])
            item.setData(0, Qt.UserRole, {"scope": "category", "category": category})
            device_item.addChild(item)

        case_item.setExpanded(True)
        device_item.setExpanded(True)
        self.tree.setCurrentItem(all_item)
        self._refreshing = False
