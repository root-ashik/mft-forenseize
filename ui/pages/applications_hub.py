"""Installed applications workspace — app cards with launcher icons."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QThread, Signal, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.acquisition.app_inventory import AppInventoryEntry, AppListCategory, load_inventory_from_evidence
from core.applications.app_classifier import category_label, classify_package
from core.applications.app_icons import default_android_icon_path, icon_cache_path, resolve_icon_path
from core.applications.app_labels import load_label_sources, resolve_app_label
from database.case_manager import case_manager
from database.repositories.installed_application_repository import InstalledApplicationRepository


def load_applications_entries(case_number: str, device_uid: Optional[str]) -> tuple[Optional[Path], List[AppInventoryEntry]]:
    """Load installed application inventory off the UI thread."""
    if not case_number or not device_uid:
        return None, []
    evidence_root = case_manager.cases_root / case_number / "devices" / device_uid / "evidence"
    if not evidence_root.exists():
        return None, []
    entries = [
        entry
        for entry in load_inventory_from_evidence(evidence_root)
        if not entry.removed
        and entry.category
        in {
            AppListCategory.INSTALLED_USER.value,
            AppListCategory.INSTALLED_SYSTEM.value,
            AppListCategory.DISABLED_HIDDEN.value,
            AppListCategory.LAUNCHER_HIDDEN.value,
        }
    ]
    return evidence_root, entries


class _IconLoaderWorker(QThread):
    ready = Signal(int, str)

    def __init__(self, evidence_root: Path, entries: List[AppInventoryEntry]) -> None:
        super().__init__()
        self.evidence_root = evidence_root
        self.entries = entries

    def run(self) -> None:
        for index, entry in enumerate(self.entries):
            if self.isInterruptionRequested():
                return
            icon_path = resolve_icon_path(
                self.evidence_root,
                entry.package_name,
                local_apk_path=entry.local_apk_path,
            )
            if icon_path:
                self.ready.emit(index, str(icon_path))


class _AppCard(QFrame):
    def __init__(
        self,
        *,
        display_name: str,
        package_name: str,
        subtitle: str,
        icon: QIcon,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.package_name = package_name
        self.setObjectName("hub-card")
        self.setMinimumSize(180, 150)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        icon_label = QLabel()
        icon_label.setObjectName("hub-card-icon")
        icon_label.setPixmap(icon.pixmap(QSize(48, 48)))
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon_label)

        name_label = QLabel(display_name)
        name_label.setObjectName("hub-card-title")
        name_label.setWordWrap(True)
        name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(name_label)

        package_label = QLabel(package_name)
        package_label.setObjectName("muted")
        package_label.setWordWrap(True)
        package_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(package_label)

        meta_label = QLabel(subtitle)
        meta_label.setObjectName("muted")
        meta_label.setWordWrap(True)
        meta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(meta_label)


class ApplicationsHubPage(QWidget):
    """Grid of installed apps with original launcher icons (Android fallback)."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._case_number: Optional[str] = None
        self._device_uid: Optional[str] = None
        self._entries: List[AppInventoryEntry] = []
        self._cards: List[_AppCard] = []
        self._evidence_root_path: Optional[Path] = None
        self._default_icon = QIcon(str(default_android_icon_path()))
        self._icon_worker: Optional[_IconLoaderWorker] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        header = QVBoxLayout()
        title = QLabel("Applications")
        title.setObjectName("page-title")
        subtitle = QLabel("Installed applications acquired from the device — with launcher icons when available.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        header.addWidget(title)
        header.addWidget(subtitle)
        outer.addLayout(header)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search app name or package…")
        self.search_input.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search_input, stretch=1)
        outer.addLayout(search_row)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        outer.addWidget(self.summary_label)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(16)
        self.scroll.setWidget(self.grid_host)
        outer.addWidget(self.scroll, stretch=1)

        self.empty_label = QLabel("No applications found. Run acquisition with the Apps stage enabled.")
        self.empty_label.setObjectName("muted")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        outer.addWidget(self.empty_label)

    def apply_entries(self, evidence_root: Optional[Path], entries: List[AppInventoryEntry]) -> None:
        self._stop_icon_worker()
        self._evidence_root_path = evidence_root
        self._entries = list(entries)
        if evidence_root is None:
            self._render_cards([])
            self.summary_label.setText("Open a case with completed acquisition to view applications.")
            return
        self._apply_filter()
        if self._entries:
            self._start_icon_loader(evidence_root)

    def refresh(self, *, case_number: str, device_uid: Optional[str], db_path: Optional[str] = None) -> None:
        self._case_number = case_number
        self._device_uid = device_uid
        evidence_root, entries = load_applications_entries(case_number, device_uid)
        self.apply_entries(evidence_root, entries)

    def _evidence_root(self) -> Optional[Path]:
        if not self._case_number or not self._device_uid:
            return None
        path = case_manager.cases_root / self._case_number / "devices" / self._device_uid / "evidence"
        return path if path.exists() else None

    def _label_lookup(self, evidence_root: Path, db_path: Optional[str]) -> Dict[str, str]:
        repo = InstalledApplicationRepository(db_path=db_path)
        rows = repo.filter(case_number=self._case_number, device_uid=self._device_uid)
        lookup = {row["package_name"]: row["app_label"] for row in rows if row.get("package_name") and row.get("app_label")}
        lookup.update(load_label_sources(evidence_root))
        return lookup

    def _apply_filter(self) -> None:
        query = self.search_input.text().strip().lower()
        filtered = []
        evidence_root = self._evidence_root()
        labels = self._label_lookup(evidence_root, None) if evidence_root else {}

        for entry in self._entries:
            functional = entry.metadata.get("functional_category") or classify_package(
                entry.package_name,
                system_app=entry.system_app,
            )
            display_name = resolve_app_label(
                entry.package_name,
                label_lookup=labels,
                inventory_label=entry.app_label,
            )
            searchable = " ".join([display_name.lower(), entry.package_name.lower(), category_label(functional).lower()])
            if query and query not in searchable:
                continue
            filtered.append((entry, display_name, functional))

        self._render_cards(filtered)
        self.summary_label.setText(f"Showing {len(filtered)} of {len(self._entries)} installed applications")

    def _render_cards(self, rows: List[tuple]) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards.clear()

        if not rows:
            self.empty_label.setVisible(True)
            self.scroll.setVisible(False)
            return

        self.empty_label.setVisible(False)
        self.scroll.setVisible(True)

        for index, (entry, display_name, functional) in enumerate(rows):
            subtitle = category_label(functional)
            if entry.version_name:
                subtitle = f"{subtitle} · v{entry.version_name}"
            icon = self._default_icon
            if self._evidence_root_path is not None:
                cached = icon_cache_path(self._evidence_root_path, entry.package_name)
                if cached.exists():
                    icon = QIcon(str(cached))
            card = _AppCard(
                display_name=display_name,
                package_name=entry.package_name,
                subtitle=subtitle,
                icon=icon,
                parent=self.grid_host,
            )
            card.setProperty("package_name", entry.package_name)
            self._cards.append(card)
            row, col = divmod(index, 4)
            self.grid.addWidget(card, row, col)

    def _start_icon_loader(self, evidence_root: Path) -> None:
        self._icon_worker = _IconLoaderWorker(evidence_root, self._entries)
        self._icon_worker.ready.connect(self._on_icon_ready)
        self._icon_worker.start()

    def _on_icon_ready(self, entry_index: int, icon_path: str) -> None:
        if entry_index >= len(self._entries):
            return
        package_name = self._entries[entry_index].package_name
        icon = QIcon(icon_path)
        for card in self._cards:
            if card.property("package_name") == package_name:
                for child in card.findChildren(QLabel):
                    if child.objectName() == "hub-card-icon":
                        child.setPixmap(icon.pixmap(QSize(48, 48)))
                break

    def _stop_icon_worker(self) -> None:
        if self._icon_worker is not None and self._icon_worker.isRunning():
            self._icon_worker.requestInterruption()
            self._icon_worker.wait(1000)
        self._icon_worker = None
