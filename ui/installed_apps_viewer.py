"""Installed applications viewer with icons, readable names, and category filters."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QThread, Signal, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.acquisition.app_inventory import AppInventoryEntry, AppListCategory, load_inventory_from_evidence
from core.applications.app_classifier import FUNCTIONAL_CATEGORIES, category_label, classify_package
from core.applications.app_icons import default_android_icon_path, icon_cache_path, resolve_icon_path
from core.applications.app_labels import load_label_sources, resolve_app_label
from core.reporting.view_rows import APPLICATION_COLUMNS, applications_to_rows
from database.case_manager import CaseManager
from database.repositories.installed_application_repository import InstalledApplicationRepository
from ui.data_export_actions import prompt_and_export_rows
from ui.evidence_export_dialog import DataExportDialog


_INSTALL_CATEGORY_LABELS = {
    AppListCategory.INSTALLED_USER.value: "Installed (User)",
    AppListCategory.INSTALLED_SYSTEM.value: "Installed (System)",
    AppListCategory.DOWNLOADED_REMOVED.value: "Downloaded (Removed)",
    AppListCategory.DISABLED_HIDDEN.value: "Hidden (Disabled)",
    AppListCategory.LAUNCHER_HIDDEN.value: "Hidden (No Launcher)",
}

_LIST_FILTERS = {
    "all": "All Applications",
    "installed": "Installed",
    "downloaded": "Downloaded",
    "system": "System",
    "user": "User Apps Only",
}


@dataclass
class AppDisplayRow:
    entry: AppInventoryEntry
    display_name: str
    functional_category: str
    icon_path: Optional[Path] = None


class _IconLoaderWorker(QThread):
    row_ready = Signal(int, str)
    finished = Signal()

    def __init__(self, evidence_root: Path, rows: List[AppDisplayRow]) -> None:
        super().__init__()
        self.evidence_root = evidence_root
        self.rows = rows

    def run(self) -> None:
        for index, row in enumerate(self.rows):
            icon_path = resolve_icon_path(
                self.evidence_root,
                row.entry.package_name,
                local_apk_path=row.entry.local_apk_path,
            )
            if icon_path:
                self.row_ready.emit(index, str(icon_path))
        self.finished.emit()


class InstalledAppsViewer(QMainWindow):
    """Browse acquired applications with icons, names, and forensic categories."""

    def __init__(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        db_path: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.repo = InstalledApplicationRepository(db_path=db_path)
        self.entries: List[AppInventoryEntry] = []
        self.display_rows: List[AppDisplayRow] = []
        self._filtered_rows: List[AppDisplayRow] = []
        self.label_lookup: Dict[str, str] = {}
        self.default_icon = QIcon(str(default_android_icon_path()))
        self._icon_worker: Optional[_IconLoaderWorker] = None

        self.setWindowTitle(f"Installed Apps — {case_number}")
        self.resize(1280, 820)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Installed Applications")
        title.setObjectName("page-title")
        subtitle = QLabel(f"Case {case_number} · Device {device_uid or 'all'}")
        subtitle.setObjectName("subtitle")
        title_block = QVBoxLayout()
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block)
        header.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(refresh_btn)
        export_btn = QPushButton("Export…")
        export_btn.clicked.connect(self._export_data)
        header.addWidget(export_btn)
        root.addLayout(header)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Show:"))
        self.list_filter = QComboBox()
        for key, label in _LIST_FILTERS.items():
            self.list_filter.addItem(label, key)
        self.list_filter.currentIndexChanged.connect(self._apply_filters)
        controls.addWidget(self.list_filter)

        controls.addWidget(QLabel("Type:"))
        self.type_filter = QComboBox()
        self.type_filter.addItem("All Types", "all")
        for key, label in sorted(FUNCTIONAL_CATEGORIES.items(), key=lambda item: item[1]):
            self.type_filter.addItem(label, key)
        self.type_filter.currentIndexChanged.connect(self._apply_filters)
        controls.addWidget(self.type_filter)

        self.show_hidden_checkbox = QCheckBox("Show hidden")
        self.show_hidden_checkbox.stateChanged.connect(self._apply_filters)
        controls.addWidget(self.show_hidden_checkbox)

        self.apk_only_checkbox = QCheckBox("APK acquired")
        self.apk_only_checkbox.stateChanged.connect(self._apply_filters)
        controls.addWidget(self.apk_only_checkbox)
        root.addLayout(controls)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("App name, package, or category")
        self.search_input.textChanged.connect(self._apply_filters)
        search_row.addWidget(self.search_input, stretch=1)
        root.addLayout(search_row)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("muted")
        root.addWidget(self.summary_label)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["", "App Name", "Package", "Version", "App Type", "Install Status", "APK"]
        )
        self.table.setColumnWidth(0, 44)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setIconSize(QSize(36, 36))
        root.addWidget(self.table, stretch=1)

        self.refresh()

    def _evidence_root(self) -> Optional[Path]:
        if not self.case_number or not self.device_uid:
            return None
        return CaseManager().cases_root / self.case_number / "devices" / self.device_uid / "evidence"

    def _load_db_label_lookup(self) -> Dict[str, str]:
        rows = self.repo.filter(case_number=self.case_number, device_uid=self.device_uid)
        lookup: Dict[str, str] = {}
        for row in rows:
            package = row.get("package_name")
            label = row.get("app_label")
            if package and label:
                lookup[package] = label
        return lookup

    def _build_display_rows(self, evidence_root: Path) -> List[AppDisplayRow]:
        file_labels = load_label_sources(evidence_root)
        merged_labels = {**file_labels, **self.label_lookup}
        rows: List[AppDisplayRow] = []
        for entry in self.entries:
            functional_category = entry.metadata.get("functional_category") or classify_package(
                entry.package_name,
                system_app=entry.system_app,
            )
            display_name = resolve_app_label(
                entry.package_name,
                label_lookup=merged_labels,
                inventory_label=entry.app_label,
            )
            cached_icon = icon_cache_path(evidence_root, entry.package_name)
            rows.append(
                AppDisplayRow(
                    entry=entry,
                    display_name=display_name,
                    functional_category=functional_category,
                    icon_path=cached_icon if cached_icon.exists() else None,
                )
            )
        return rows

    def refresh(self) -> None:
        if self._icon_worker is not None and self._icon_worker.isRunning():
            self._icon_worker.requestInterruption()
            self._icon_worker.wait(1000)

        evidence_root = self._evidence_root()
        if evidence_root is None or not evidence_root.exists():
            QMessageBox.warning(
                self,
                "No Evidence",
                "Select a case and device with completed acquisition to view applications.",
            )
            self.entries = []
            self.display_rows = []
            self._render_table([])
            return

        self.entries = load_inventory_from_evidence(evidence_root)
        self.label_lookup = self._load_db_label_lookup()
        if not self.entries:
            self.summary_label.setText(
                "No application inventory found. Run acquisition with the Apps stage enabled."
            )
            self.display_rows = []
            self._render_table([])
            return

        self.display_rows = self._build_display_rows(evidence_root)
        self._apply_filters()
        self._start_icon_loader(evidence_root)

    def _start_icon_loader(self, evidence_root: Path) -> None:
        self._icon_worker = _IconLoaderWorker(evidence_root, self.display_rows)
        self._icon_worker.row_ready.connect(self._update_row_icon)
        self._icon_worker.finished.connect(self._on_icons_loaded)
        self._icon_worker.start()

    def _update_row_icon(self, row_index: int, icon_path: str) -> None:
        if row_index >= len(self.display_rows):
            return
        self.display_rows[row_index].icon_path = Path(icon_path)
        package_name = self.display_rows[row_index].entry.package_name
        for table_row in range(self.table.rowCount()):
            package_item = self.table.item(table_row, 2)
            if package_item and package_item.text() == package_name:
                icon_item = self.table.item(table_row, 0)
                if icon_item is not None:
                    icon_item.setIcon(QIcon(icon_path))
                break

    def _on_icons_loaded(self) -> None:
        self.summary_label.setText(self.summary_label.text() + " · Icons loaded")

    def _apply_filters(self) -> None:
        list_key = self.list_filter.currentData()
        type_key = self.type_filter.currentData()
        show_hidden = self.show_hidden_checkbox.isChecked()
        apk_only = self.apk_only_checkbox.isChecked()
        query = self.search_input.text().strip().lower()

        filtered: List[AppDisplayRow] = []
        for row in self.display_rows:
            entry = row.entry
            if not show_hidden and entry.hidden:
                continue
            if apk_only and not entry.apk_acquired:
                continue
            if type_key != "all" and row.functional_category != type_key:
                continue

            if list_key == "installed":
                if entry.removed or entry.category not in {
                    AppListCategory.INSTALLED_USER.value,
                    AppListCategory.INSTALLED_SYSTEM.value,
                    AppListCategory.DISABLED_HIDDEN.value,
                    AppListCategory.LAUNCHER_HIDDEN.value,
                }:
                    continue
            elif list_key == "downloaded":
                if entry.category != AppListCategory.DOWNLOADED_REMOVED.value:
                    continue
            elif list_key == "system":
                if entry.category != AppListCategory.INSTALLED_SYSTEM.value:
                    continue
            elif list_key == "user":
                if entry.system_app or entry.removed:
                    continue

            install_label = _INSTALL_CATEGORY_LABELS.get(entry.category, entry.category)
            searchable = " ".join(
                [
                    row.display_name.lower(),
                    entry.package_name.lower(),
                    category_label(row.functional_category).lower(),
                    install_label.lower(),
                ]
            )
            if query and query not in searchable:
                continue
            filtered.append(row)

        self._filtered_rows = filtered
        self._render_table(filtered)

    def _render_table(self, rows: List[AppDisplayRow]) -> None:
        installed_count = sum(
            1
            for row in self.display_rows
            if not row.entry.removed
            and row.entry.category
            in {
                AppListCategory.INSTALLED_USER.value,
                AppListCategory.INSTALLED_SYSTEM.value,
                AppListCategory.DISABLED_HIDDEN.value,
                AppListCategory.LAUNCHER_HIDDEN.value,
            }
        )
        downloaded_count = sum(
            1
            for row in self.display_rows
            if row.entry.category == AppListCategory.DOWNLOADED_REMOVED.value
        )
        hidden_count = sum(1 for row in self.display_rows if row.entry.hidden)
        apk_count = sum(1 for row in self.display_rows if row.entry.apk_acquired)
        self.summary_label.setText(
            f"Showing {len(rows)} of {len(self.display_rows)} · "
            f"Installed {installed_count} · Downloaded {downloaded_count} · "
            f"Hidden {hidden_count} · APKs acquired {apk_count}"
        )

        self.table.setRowCount(len(rows))
        for table_row, display_row in enumerate(rows):
            entry = display_row.entry
            install_label = _INSTALL_CATEGORY_LABELS.get(entry.category, entry.category)
            apk_status = "Yes" if entry.apk_acquired else "No"
            icon = QIcon(str(display_row.icon_path)) if display_row.icon_path else self.default_icon

            icon_item = QTableWidgetItem()
            icon_item.setIcon(icon)
            icon_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(table_row, 0, icon_item)

            name_item = QTableWidgetItem(display_row.display_name)
            self.table.setItem(table_row, 1, name_item)

            package_item = QTableWidgetItem(entry.package_name)
            self.table.setItem(table_row, 2, package_item)

            self.table.setItem(table_row, 3, QTableWidgetItem(entry.version_name or "—"))
            self.table.setItem(table_row, 4, QTableWidgetItem(category_label(display_row.functional_category)))
            self.table.setItem(table_row, 5, QTableWidgetItem(install_label))

            apk_item = QTableWidgetItem(apk_status)
            apk_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(table_row, 6, apk_item)

    def _selected_app(self) -> Optional[AppDisplayRow]:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self._filtered_rows):
            return None
        return self._filtered_rows[row_index]

    def _export_data(self) -> None:
        scopes = [DataExportDialog.SCOPE_CURRENT_VIEW, DataExportDialog.SCOPE_ALL]
        default_scope = DataExportDialog.SCOPE_CURRENT_VIEW
        if self._selected_app() is not None:
            scopes.insert(0, DataExportDialog.SCOPE_SELECTED)
            default_scope = DataExportDialog.SCOPE_SELECTED

        prompt_and_export_rows(
            self,
            title=f"Export Applications — {self.case_number}",
            export_basename=f"{self.case_number}_applications",
            columns=APPLICATION_COLUMNS,
            scope_providers={
                DataExportDialog.SCOPE_SELECTED: lambda: applications_to_rows([self._selected_app()] if self._selected_app() else []),
                DataExportDialog.SCOPE_CURRENT_VIEW: lambda: applications_to_rows(self._filtered_rows),
                DataExportDialog.SCOPE_ALL: lambda: applications_to_rows(self.display_rows),
            },
            available_scopes=scopes,
            default_scope=default_scope,
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected application",
                DataExportDialog.SCOPE_CURRENT_VIEW: "Current filtered view",
                DataExportDialog.SCOPE_ALL: "All applications",
            },
            case_number=self.case_number,
            sheet_name="Applications",
            pdf_columns=APPLICATION_COLUMNS,
        )
