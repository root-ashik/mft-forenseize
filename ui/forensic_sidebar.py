"""Professional forensic workflow sidebar with collapsible tree navigation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui.branding import VISIBLE_APP_TAGLINE, apply_brand_title

EXPANDED_WIDTH = 228
COLLAPSED_WIDTH = 58
ANIMATION_MS = 160


@dataclass(frozen=True)
class NavNode:
    """One sidebar entry; ``children`` defines an expandable branch."""

    id: str
    label: str
    icon: str
    children: Tuple["NavNode", ...] = ()
    enabled: bool = True
    placeholder: bool = False


FORENSIC_NAV: Tuple[NavNode, ...] = (
    NavNode("dashboard", "Dashboard", "🏠"),
    NavNode("device", "Device", "📱"),
    NavNode("acquisition", "Acquisition", "📥"),
    NavNode("evidence", "Evidence Explorer", "🔍"),
    NavNode("cases", "Cases", "📁"),
    NavNode("settings", "Settings", "⚙"),
)


class _NavButton(QPushButton):
    """Compact sidebar row."""

    def __init__(
        self,
        *,
        node: NavNode,
        depth: int,
        collapsed: bool,
        is_branch: bool,
        parent: Optional[QWidget] = None,
    ) -> None:
        self.node = node
        self.depth = depth
        self._collapsed = collapsed
        self._is_branch = is_branch
        super().__init__(parent)
        self.setObjectName("nav-tree-btn")
        self.setProperty("depth", depth)
        self.setProperty("branch", is_branch)
        self.setCheckable(not is_branch)
        self.setEnabled(node.enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_text(expanded=True)
        self.setToolTip(node.label + (" (coming soon)" if node.placeholder else ""))

    def set_collapsed_mode(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self._refresh_text(expanded=not collapsed)

    def _refresh_text(self, *, expanded: bool) -> None:
        if self._collapsed or not expanded:
            self.setText(self.node.icon)
            return
        prefix = "▾ " if self._is_branch else "  "
        indent = " " * max(0, self.depth - 1)
        self.setText(f"{indent}{prefix if self._is_branch else '• '}{self.node.label}")


class _NavBranch(QWidget):
    """Expandable branch with animated child panel."""

    def __init__(
        self,
        node: NavNode,
        *,
        depth: int,
        collapsed_sidebar: bool,
        on_leaf: Callable[[str], None],
        leaf_registry: Dict[str, _NavButton],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.node = node
        self._collapsed_sidebar = collapsed_sidebar
        self._expanded = False
        self._on_leaf = on_leaf
        self._child_buttons: Dict[str, _NavButton] = {}
        self._leaf_registry = leaf_registry

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)

        self.header = _NavButton(
            node=node,
            depth=depth,
            collapsed=collapsed_sidebar,
            is_branch=True,
            parent=self,
        )
        self.header.clicked.connect(self._toggle)
        layout.addWidget(self.header)

        self.body = QWidget(self)
        self.body.setObjectName("nav-branch-body")
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(1)

        for child in node.children:
            if child.children:
                branch = _NavBranch(
                    child,
                    depth=depth + 1,
                    collapsed_sidebar=collapsed_sidebar,
                    on_leaf=on_leaf,
                    leaf_registry=leaf_registry,
                    parent=self.body,
                )
                body_layout.addWidget(branch)
            else:
                button = _NavButton(
                    node=child,
                    depth=depth + 1,
                    collapsed=collapsed_sidebar,
                    is_branch=False,
                    parent=self.body,
                )
                button.clicked.connect(lambda _checked=False, nid=child.id: on_leaf(nid))
                self._child_buttons[child.id] = button
                self._leaf_registry[child.id] = button
                body_layout.addWidget(button)

        layout.addWidget(self.body)
        self._animation = QPropertyAnimation(self.body, b"maximumHeight", self)
        self._animation.setDuration(ANIMATION_MS)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._apply_expanded_state(animate=False)

    def set_collapsed_sidebar(self, collapsed: bool) -> None:
        self._collapsed_sidebar = collapsed
        self.header.set_collapsed_mode(collapsed)
        for button in self._child_buttons.values():
            button.set_collapsed_mode(collapsed)
        self.body.setVisible(not collapsed)
        if collapsed:
            self.body.setMaximumHeight(0)

    def _toggle(self) -> None:
        if self._collapsed_sidebar:
            self._on_leaf(self.node.id)
            return
        self._expanded = not self._expanded
        self._apply_expanded_state(animate=True)

    def _apply_expanded_state(self, *, animate: bool) -> None:
        target = self.body.sizeHint().height() if self._expanded and not self._collapsed_sidebar else 0
        self.body.setVisible(not self._collapsed_sidebar)
        if not animate:
            self.body.setMaximumHeight(target)
            return
        self._animation.stop()
        self._animation.setStartValue(self.body.maximumHeight())
        self._animation.setEndValue(target)
        self._animation.start()


class ForensicSidebar(QFrame):
    """Collapsible tree sidebar for the main forensic workspace."""

    navigation_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self._collapsed = False
        self._active_id = "dashboard"
        self._leaf_buttons: Dict[str, _NavButton] = {}
        self._branches: List[_NavBranch] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 14, 10, 12)
        root.setSpacing(6)

        header = QHBoxLayout()
        self.title_label = QLabel()
        apply_brand_title(self.title_label, size_pt=22)
        self.subtitle_label = QLabel(VISIBLE_APP_TAGLINE)
        self.subtitle_label.setObjectName("subtitle")
        title_block = QVBoxLayout()
        title_block.setSpacing(0)
        title_block.addWidget(self.title_label)
        title_block.addWidget(self.subtitle_label)
        header.addLayout(title_block, stretch=1)

        self.collapse_btn = QPushButton("«")
        self.collapse_btn.setObjectName("nav-collapse-btn")
        self.collapse_btn.setFixedSize(28, 28)
        self.collapse_btn.setToolTip("Collapse sidebar")
        self.collapse_btn.clicked.connect(self._toggle_collapsed)
        header.addWidget(self.collapse_btn)
        root.addLayout(header)
        root.addSpacing(4)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._nav_host = QWidget()
        self._nav_layout = QVBoxLayout(self._nav_host)
        self._nav_layout.setContentsMargins(0, 0, 0, 0)
        self._nav_layout.setSpacing(2)
        scroll.setWidget(self._nav_host)
        root.addWidget(scroll, stretch=1)

        self.footer_label = QLabel("Investigation workspace")
        self.footer_label.setObjectName("muted")
        root.addWidget(self.footer_label)

        self._build_nav()
        self.setFixedWidth(EXPANDED_WIDTH)
        self._set_active("dashboard")

    def _build_nav(self) -> None:
        for node in FORENSIC_NAV:
            if node.children:
                branch = _NavBranch(
                    node,
                    depth=0,
                    collapsed_sidebar=self._collapsed,
                    on_leaf=self._emit_navigation,
                    leaf_registry=self._leaf_buttons,
                    parent=self._nav_host,
                )
                self._branches.append(branch)
                self._nav_layout.addWidget(branch)
            else:
                button = _NavButton(
                    node=node,
                    depth=0,
                    collapsed=self._collapsed,
                    is_branch=False,
                    parent=self._nav_host,
                )
                button.clicked.connect(lambda _checked=False, nid=node.id: self._emit_navigation(nid))
                self._leaf_buttons[node.id] = button
                self._nav_layout.addWidget(button)
        self._nav_layout.addStretch()

    def _emit_navigation(self, nav_id: str) -> None:
        self._set_active(nav_id)
        self.navigation_requested.emit(nav_id)

    def _set_active(self, nav_id: str) -> None:
        self._active_id = nav_id
        for key, button in self._leaf_buttons.items():
            button.setChecked(key == nav_id)
        for branch in self._branches:
            branch.header.setChecked(False)

    def set_footer(self, text: str) -> None:
        self.footer_label.setText(text)

    def _toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        self.collapse_btn.setText("»" if self._collapsed else "«")
        self.collapse_btn.setToolTip("Expand sidebar" if self._collapsed else "Collapse sidebar")
        self.title_label.setVisible(not self._collapsed)
        self.subtitle_label.setVisible(not self._collapsed)
        self.footer_label.setVisible(not self._collapsed)
        self.setFixedWidth(COLLAPSED_WIDTH if self._collapsed else EXPANDED_WIDTH)

        for button in self._leaf_buttons.values():
            button.set_collapsed_mode(self._collapsed)
        for branch in self._branches:
            branch.set_collapsed_sidebar(self._collapsed)
