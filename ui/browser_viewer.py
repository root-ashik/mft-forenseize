"""Browser forensics viewer — history, downloads, bookmarks, cookies, cache, and more."""

from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.browser.search_engine import UnifiedBrowserSearchEngine
from core.reporting.view_rows import BROWSER_COLUMNS, browser_rows
from ui.data_export_actions import prompt_and_export_rows
from ui.evidence_export_dialog import DataExportDialog

_ARTIFACT_TYPES = (
    ("", "All Types"),
    ("history", "History"),
    ("download", "Downloads"),
    ("bookmark", "Bookmarks"),
    ("search_term", "Search Terms"),
    ("cookie", "Cookies"),
    ("cache", "Cache"),
    ("navigation", "Navigation"),
    ("domain", "Domains"),
    ("extension", "Extensions"),
    ("autofill", "Autofill"),
    ("session", "Sessions"),
    ("tab", "Tabs"),
    ("permission", "Permissions"),
    ("storage", "Storage"),
)

_APP_TITLES = {
    "all": "All Browsers",
    "chrome": "Google Chrome",
    "firefox": "Firefox",
    "edge": "Microsoft Edge",
    "brave": "Brave",
    "samsung": "Samsung Internet",
}

_TYPE_LABELS = {key: label for key, label in _ARTIFACT_TYPES if key}


class BrowserViewer(QWidget):
    """Browse parsed browser artifacts from every supported browser."""

    def __init__(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        app_key: str = "all",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.app_key = app_key
        self.engine = UnifiedBrowserSearchEngine()
        self._rows: List[dict] = []
        self._total = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        title = QLabel(_APP_TITLES.get(app_key, app_key.replace("_", " ").title()))
        title.setObjectName("page-title")
        root.addWidget(title)

        subtitle = QLabel(
            f"Case {case_number} · Device {device_uid or 'all'} · "
            "History, downloads, bookmarks, cookies, cache, search terms, and related browser artifacts."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Type:"))
        self.type_filter = QComboBox()
        for key, label in _ARTIFACT_TYPES:
            self.type_filter.addItem(label, key)
        self.type_filter.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self.type_filter)

        controls.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("URL, title, domain, filename, cookie host…")
        self.search_input.returnPressed.connect(self.refresh)
        controls.addWidget(self.search_input, stretch=1)

        refresh_btn = QFrame()
        refresh_layout = QHBoxLayout(refresh_btn)
        refresh_layout.setContentsMargins(0, 0, 0, 0)
        from PySide6.QtWidgets import QPushButton

        reload = QPushButton("Search")
        reload.setObjectName("action-btn")
        reload.clicked.connect(self.refresh)
        refresh_layout.addWidget(reload)
        export_btn = QPushButton("Export…")
        export_btn.clicked.connect(self._export_data)
        refresh_layout.addWidget(export_btn)
        controls.addWidget(refresh_btn)
        root.addLayout(controls)

        self.summary_label = QLabel("Loading browser artifacts…")
        self.summary_label.setObjectName("muted")
        root.addWidget(self.summary_label)

        self.empty_panel = QFrame()
        self.empty_panel.setObjectName("card")
        empty_layout = QVBoxLayout(self.empty_panel)
        empty_layout.setContentsMargins(24, 20, 24, 20)
        empty_title = QLabel("No browser artifacts found")
        empty_title.setObjectName("section-title")
        empty_body = QLabel(
            "This case has no parsed browser data yet.\n\n"
            "• Re-run Full Device acquisition with Browser Artifacts enabled\n"
            "• The connector app also attempts to export Chrome/Edge/Samsung History when accessible\n"
            "• On non-root phones, browser databases may require root or a debuggable browser build\n"
            "• Parsing runs automatically when you open a browser source here"
        )
        empty_body.setObjectName("muted")
        empty_body.setWordWrap(True)
        empty_layout.addWidget(empty_title)
        empty_layout.addWidget(empty_body)
        self.empty_panel.setVisible(False)
        root.addWidget(self.empty_panel)

        splitter = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Type", "URL / Primary", "Title / Secondary", "Browser", "Date/Time"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        splitter.addWidget(self.table)

        self.detail_view = QTextEdit()
        self.detail_view.setReadOnly(True)
        self.detail_view.setPlaceholderText("Select a browser artifact to inspect details")
        splitter.addWidget(self.detail_view)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, stretch=1)

        self.refresh()

    def _current_filters(self) -> Dict[str, object]:
        filters: Dict[str, object] = {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
        }
        if self.app_key != "all":
            filters["app_key"] = self.app_key
        artifact_type = self.type_filter.currentData()
        if artifact_type:
            filters["artifact_type"] = artifact_type
        keyword = self.search_input.text().strip()
        if keyword:
            filters["keyword"] = keyword
        return filters

    def _fetch_rows(self, *, limit: Optional[int] = 500, offset: int = 0) -> List[dict]:
        page = self.engine.search(self._current_filters(), limit=limit or 500, offset=offset)
        return [result.to_dict() for result in page.results]

    def _fetch_all_rows(self) -> List[dict]:
        batch_size = 1000
        offset = 0
        rows: List[dict] = []
        while True:
            page = self.engine.search(self._current_filters(), limit=batch_size, offset=offset)
            rows.extend(result.to_dict() for result in page.results)
            if len(page.results) < batch_size:
                break
            offset += batch_size
        return rows

    def _selected_row(self) -> Optional[dict]:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            return None
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self._rows):
            return None
        return self._rows[row_index]

    def _export_data(self) -> None:
        scopes = [DataExportDialog.SCOPE_CURRENT_VIEW, DataExportDialog.SCOPE_ALL]
        default_scope = DataExportDialog.SCOPE_CURRENT_VIEW
        if self._selected_row() is not None:
            scopes.insert(0, DataExportDialog.SCOPE_SELECTED)
            default_scope = DataExportDialog.SCOPE_SELECTED

        prompt_and_export_rows(
            self,
            title=f"Export Browser Data — {self.case_number}",
            export_basename=f"{self.case_number}_{self.app_key}_browser",
            columns=BROWSER_COLUMNS,
            scope_providers={
                DataExportDialog.SCOPE_SELECTED: lambda: browser_rows([self._selected_row()] if self._selected_row() else []),
                DataExportDialog.SCOPE_CURRENT_VIEW: lambda: browser_rows(self._rows),
                DataExportDialog.SCOPE_ALL: lambda: browser_rows(self._fetch_all_rows()),
            },
            available_scopes=scopes,
            default_scope=default_scope,
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected artifact",
                DataExportDialog.SCOPE_CURRENT_VIEW: "Current search results",
                DataExportDialog.SCOPE_ALL: "All matching artifacts",
            },
            case_number=self.case_number,
            sheet_name="Browser",
            pdf_columns=BROWSER_COLUMNS[:6],
        )

    def refresh(self) -> None:
        filters = self._current_filters()
        page = self.engine.search(filters, limit=500, offset=0)
        self._rows = [result.to_dict() for result in page.results]
        self._total = page.total
        self._render_table()

    def _render_table(self) -> None:
        show_empty = self._total == 0
        self.empty_panel.setVisible(show_empty)
        self.table.setVisible(not show_empty)
        if show_empty:
            self.summary_label.setText("Showing 0 browser artifacts")
            self.detail_view.clear()
            return

        shown = len(self._rows)
        type_label = self.type_filter.currentText()
        self.summary_label.setText(
            f"Showing {shown} of {self._total:,} artifacts"
            + (f" · filtered to {type_label}" if self.type_filter.currentData() else "")
        )
        self.table.setRowCount(shown)
        for index, row in enumerate(self._rows):
            artifact_type = row.get("artifact_type") or ""
            self.table.setItem(index, 0, QTableWidgetItem(_TYPE_LABELS.get(artifact_type, artifact_type.title())))
            self.table.setItem(index, 1, QTableWidgetItem(row.get("primary_text") or "—"))
            self.table.setItem(index, 2, QTableWidgetItem(row.get("secondary_text") or "—"))
            self.table.setItem(index, 3, QTableWidgetItem(row.get("application") or row.get("app_key") or "—"))
            self.table.setItem(index, 4, QTableWidgetItem(row.get("event_time") or "—"))
        if shown:
            self.table.selectRow(0)
        else:
            self.detail_view.clear()

    def _on_selection_changed(self) -> None:
        selected = self.table.selectionModel().selectedRows()
        if not selected:
            self.detail_view.clear()
            return
        row_index = selected[0].row()
        if row_index < 0 or row_index >= len(self._rows):
            return
        row = self._rows[row_index]
        self.detail_view.setPlainText(
            f"Type: {_TYPE_LABELS.get(row.get('artifact_type', ''), row.get('artifact_type', '—'))}\n"
            f"Browser: {row.get('application') or row.get('app_key') or '—'}\n"
            f"Profile: {row.get('profile_name') or '—'}\n"
            f"Date/Time: {row.get('event_time') or '—'}\n"
            f"Primary: {row.get('primary_text') or '—'}\n"
            f"Secondary: {row.get('secondary_text') or '—'}\n"
            f"Evidence ID: {row.get('evidence_id') or '—'}\n"
            f"Timeline linked: {'Yes' if row.get('timeline_available') else 'No'}"
        )
