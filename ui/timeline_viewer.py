"""Forensic Timeline Viewer (Phase 4.2).

Presents the normalized event log the Timeline Engine (``core.timeline``)
has already built for a case/device: header context (case, device, event
count, last build time), search/filter controls, a chronological table,
and a details panel for the selected event with an "Open Evidence" link
into the existing Evidence Viewer.

This window is a pure consumer of :class:`~database.repositories.timeline_repository.TimelineRepository`
(via :class:`~core.timeline.engine.TimelineEngine`) -- it never builds or
rebuilds the timeline itself (see ``AcquisitionEngine._build_timeline_after_acquisition``
for where that happens) and never touches the filesystem. Every search,
filter, sort, and page of results is a single repository query; CSV/JSON
export streams through :meth:`TimelineEngine.iter_events` in bounded
batches instead of loading the whole case into memory.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.reporting.tabular_export import export_rows
from core.reporting.view_rows import TIMELINE_COLUMNS, timeline_to_row
from core.timeline.engine import TimelineEngine
from core.utils.logger import get_logger
from database.case_manager import load_case
from database.repositories.evidence_repository import EvidenceRepository
from ui.data_export_actions import _load_case_context
from ui.evidence_export_dialog import DataExportDialog
from ui.evidence_viewer import EvidenceViewer, resolve_date_range

logger = get_logger(__name__)

#: How many rows one page of the timeline table loads at once -- large
#: investigations are never loaded into memory in full.
DEFAULT_PAGE_SIZE = 200

#: Export batches through ``TimelineEngine.iter_events`` this many rows at
#: a time regardless of ``DEFAULT_PAGE_SIZE`` (export is a separate, larger
#: streaming operation, not a viewer page).
EXPORT_BATCH_SIZE = 500

_EVENT_TYPE_ALL = "All Event Types"
_CATEGORY_ALL = "All Categories"
_COLLECTOR_ALL = "All Collectors"
_SEVERITY_ALL = "All Severities"
_EVIDENCE_ANY = "Any"
_EVIDENCE_YES = "Yes"
_EVIDENCE_NO = "No"

CSV_COLUMNS = (
    "timeline_id",
    "event_timestamp_utc",
    "event_type",
    "title",
    "category",
    "collector_name",
    "artifact_type",
    "severity",
    "evidence_id",
    "evidence_reference",
    "source_file",
    "description",
)


# -- pure, Qt-free helpers (unit-testable without PySide6) -----------------


def build_timeline_query_kwargs(
    search_text: str = "",
    event_type_filter: str = _EVENT_TYPE_ALL,
    category_filter: str = _CATEGORY_ALL,
    collector_filter: str = _COLLECTOR_ALL,
    severity_filter: str = _SEVERITY_ALL,
    date_filter: str = "All Dates",
    evidence_filter: str = _EVIDENCE_ANY,
    bookmarks_only: bool = False,
    now: Optional[Any] = None,
) -> Dict[str, Any]:
    """Translate the Timeline Viewer's filter widgets into ``TimelineRepository`` kwargs.

    Pure and Qt-free, mirroring
    ``ui.evidence_viewer.build_evidence_query_kwargs`` -- the same
    search+filter combination discipline, applied to the timeline's own
    filter dimensions (event type, collector, severity, evidence
    availability, bookmarks) instead of evidence-specific ones.
    """
    kwargs: Dict[str, Any] = {}

    search_text = (search_text or "").strip()
    if search_text:
        kwargs["keyword"] = search_text

    if event_type_filter and event_type_filter != _EVENT_TYPE_ALL:
        kwargs["event_type"] = event_type_filter

    if category_filter and category_filter != _CATEGORY_ALL:
        kwargs["category"] = category_filter

    if collector_filter and collector_filter != _COLLECTOR_ALL:
        kwargs["collector_name"] = collector_filter

    if severity_filter and severity_filter != _SEVERITY_ALL:
        kwargs["severity"] = severity_filter

    if evidence_filter == _EVIDENCE_YES:
        kwargs["has_evidence"] = True
    elif evidence_filter == _EVIDENCE_NO:
        kwargs["has_evidence"] = False

    if bookmarks_only:
        kwargs["bookmarked"] = True

    date_from, date_to = resolve_date_range(date_filter, now=now)
    if date_from is not None:
        kwargs["date_from"] = date_from
    if date_to is not None:
        kwargs["date_to"] = date_to

    return kwargs


def resolve_timeline_order_by(newest_first: bool) -> str:
    """Map the Newest/Oldest toggle to a validated SQL ``ORDER BY`` fragment."""
    return "event_timestamp_utc DESC" if newest_first else "event_timestamp_utc ASC"


def format_timeline_results_summary(shown: int, matching_total: int, page_number: int, page_count: int) -> str:
    """Build the "N of M, page X of Y" results label without needing the actual row list."""
    noun = "event" if matching_total == 1 else "events"
    if matching_total == 0:
        return "0 events"
    return f"{matching_total} {noun} matched \u00b7 page {page_number} of {page_count} (showing {shown})"


def format_metadata_json(metadata_json_text: Optional[str]) -> str:
    """Pretty-print an event's ``metadata_json`` column, or say there is none."""
    if not metadata_json_text:
        return "No additional metadata."
    try:
        payload = json.loads(metadata_json_text)
    except (TypeError, ValueError):
        return str(metadata_json_text)
    return json.dumps(payload, indent=2)


def compute_page_count(total: int, page_size: int) -> int:
    if total <= 0 or page_size <= 0:
        return 1
    return max(1, (total + page_size - 1) // page_size)


def export_events_to_csv(events: Iterable[Dict[str, Any]], path: Path) -> int:
    """Write ``events`` (any iterable, e.g. a generator) to ``path`` as CSV. Returns row count."""
    count = 0
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for event in events:
            writer.writerow({column: event.get(column, "") for column in CSV_COLUMNS})
            count += 1
    return count


def export_events_to_json(events: Iterable[Dict[str, Any]], path: Path) -> int:
    """Write ``events`` to ``path`` as a JSON array, streaming so the full list is never held in memory."""
    count = 0
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("[\n")
        first = True
        for event in events:
            if not first:
                handle.write(",\n")
            handle.write(json.dumps({column: event.get(column) for column in CSV_COLUMNS}, indent=2))
            first = False
            count += 1
        handle.write("\n]" if not first else "]")
    return count


class TimelineViewer(QMainWindow):
    """Repository-driven forensic timeline browser for one case (optionally one device)."""

    def __init__(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        db_path: Optional[str] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        focus_dedup_key: Optional[str] = None,
    ):
        super().__init__()
        self.case_number = case_number
        self.device_uid = device_uid
        self._db_path = db_path
        self.page_size = page_size
        self._pending_focus_dedup_key = focus_dedup_key

        self.timeline_engine = TimelineEngine(db_path)
        self.evidence_repository = EvidenceRepository(db_path)

        self.total_event_count = 0
        self.filtered_total_count = 0
        self.filtered_records: list[Dict[str, Any]] = []
        self.current_page = 0
        self._evidence_viewer: Optional[EvidenceViewer] = None

        self._build_ui()
        self.refresh()

    def detach_workspace_widget(self) -> QWidget:
        """Return the central widget for embedding in the main workspace."""
        central = self.takeCentralWidget()
        return central or QWidget()

    # -- UI construction ---------------------------------------------------

    def _build_ui(self) -> None:
        self.setWindowTitle("MFT-Pro Timeline Viewer")
        self.resize(1420, 880)

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        layout.addWidget(self._build_header())
        layout.addWidget(self._build_filters())

        self.results_summary_label = QLabel("0 events")
        self.results_summary_label.setObjectName("muted")
        layout.addWidget(self.results_summary_label)

        splitter = QSplitter(Qt.Horizontal, central)
        splitter.addWidget(self._build_table())
        splitter.addWidget(self._build_details_panel())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, stretch=1)

        layout.addLayout(self._build_pagination_row())

    def _build_header(self) -> QFrame:
        header = QFrame(self)
        header.setObjectName("card")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(20, 18, 20, 18)
        header_layout.setSpacing(14)

        title_row = QHBoxLayout()
        title_block = QVBoxLayout()
        title = QLabel("Timeline Viewer")
        title.setObjectName("page-title")
        subtitle = QLabel("Chronological, database-backed reconstruction of acquired forensic events")
        subtitle.setObjectName("subtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        title_row.addLayout(title_block)
        title_row.addStretch()

        self.export_btn = QPushButton("Export…")
        self.export_btn.clicked.connect(self._export_data)
        title_row.addWidget(self.export_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh)
        title_row.addWidget(self.refresh_btn)
        header_layout.addLayout(title_row)

        info_grid = QGridLayout()
        info_grid.setHorizontalSpacing(28)
        info_grid.setVerticalSpacing(6)

        self.header_case_number_value = QLabel("-")
        self.header_case_number_value.setObjectName("info-value")
        self.header_case_name_value = QLabel("-")
        self.header_case_name_value.setObjectName("info-value")
        self.header_device_value = QLabel("-")
        self.header_device_value.setObjectName("info-value")
        self.header_device_value.setWordWrap(True)
        self.header_event_count_value = QLabel("0")
        self.header_event_count_value.setObjectName("info-value")
        self.header_generated_value = QLabel("Never built")
        self.header_generated_value.setObjectName("info-value")

        fields = [
            ("Case Number", self.header_case_number_value),
            ("Case Name", self.header_case_name_value),
            ("Device", self.header_device_value),
            ("Total Timeline Events", self.header_event_count_value),
            ("Timeline Generated", self.header_generated_value),
        ]
        for column, (label_text, value_widget) in enumerate(fields):
            label = QLabel(label_text)
            label.setObjectName("info-label")
            info_grid.addWidget(label, 0, column)
            info_grid.addWidget(value_widget, 1, column)
        header_layout.addLayout(info_grid)

        return header

    def _build_filters(self) -> QFrame:
        card = QFrame(self)
        card.setObjectName("card")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(8)

        header = QHBoxLayout()
        self.search_box = QLineEdit(card)
        self.search_box.setPlaceholderText("Search title, description, source file, or evidence reference")
        self.search_box.textChanged.connect(self._on_filters_changed)
        header.addWidget(self.search_box, stretch=2)

        self.filters_toggle_btn = QPushButton("Filters")
        self.filters_toggle_btn.setCheckable(True)
        self.filters_toggle_btn.toggled.connect(self._toggle_filters_panel)
        header.addWidget(self.filters_toggle_btn)
        outer.addLayout(header)

        self.filters_panel = QWidget(card)
        self.filters_panel.setVisible(False)
        filters_layout = QGridLayout(self.filters_panel)
        filters_layout.setHorizontalSpacing(10)
        filters_layout.setVerticalSpacing(8)

        self.date_filter_box = QComboBox(card)
        self.date_filter_box.addItems(["All Dates", "Today", "Last 7 Days", "Last 30 Days"])
        self.date_filter_box.currentTextChanged.connect(self._on_filters_changed)
        filters_layout.addWidget(QLabel("Date"), 0, 0)
        filters_layout.addWidget(self.date_filter_box, 0, 1)

        self.event_type_filter_box = QComboBox(card)
        self.event_type_filter_box.addItem(_EVENT_TYPE_ALL)
        self.event_type_filter_box.currentTextChanged.connect(self._on_filters_changed)
        filters_layout.addWidget(QLabel("Event Type"), 0, 2)
        filters_layout.addWidget(self.event_type_filter_box, 0, 3)

        self.category_filter_box = QComboBox(card)
        self.category_filter_box.addItem(_CATEGORY_ALL)
        self.category_filter_box.currentTextChanged.connect(self._on_filters_changed)
        filters_layout.addWidget(QLabel("Category"), 1, 0)
        filters_layout.addWidget(self.category_filter_box, 1, 1)

        self.collector_filter_box = QComboBox(card)
        self.collector_filter_box.addItem(_COLLECTOR_ALL)
        self.collector_filter_box.currentTextChanged.connect(self._on_filters_changed)
        filters_layout.addWidget(QLabel("Collector"), 1, 2)
        filters_layout.addWidget(self.collector_filter_box, 1, 3)

        self.severity_filter_box = QComboBox(card)
        self.severity_filter_box.addItems([_SEVERITY_ALL, "Info", "Warning", "Error"])
        self.severity_filter_box.currentTextChanged.connect(self._on_filters_changed)
        filters_layout.addWidget(QLabel("Severity"), 2, 0)
        filters_layout.addWidget(self.severity_filter_box, 2, 1)

        self.evidence_filter_box = QComboBox(card)
        self.evidence_filter_box.addItems([_EVIDENCE_ANY, _EVIDENCE_YES, _EVIDENCE_NO])
        self.evidence_filter_box.currentTextChanged.connect(self._on_filters_changed)
        filters_layout.addWidget(QLabel("Evidence"), 2, 2)
        filters_layout.addWidget(self.evidence_filter_box, 2, 3)

        self.bookmarks_only_checkbox = QCheckBox("Bookmarks only", card)
        self.bookmarks_only_checkbox.toggled.connect(self._on_filters_changed)
        filters_layout.addWidget(self.bookmarks_only_checkbox, 3, 0, 1, 2)

        self.sort_order_box = QComboBox(card)
        self.sort_order_box.addItems(["Newest First", "Oldest First"])
        self.sort_order_box.currentTextChanged.connect(self._on_filters_changed)
        filters_layout.addWidget(QLabel("Sort"), 3, 2)
        filters_layout.addWidget(self.sort_order_box, 3, 3)

        outer.addWidget(self.filters_panel)
        return card

    def _toggle_filters_panel(self, visible: bool) -> None:
        self.filters_panel.setVisible(visible)
        self.filters_toggle_btn.setText("Hide Filters" if visible else "Filters")

    def _build_table(self) -> QWidget:
        self.table = QTableWidget(self)
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels(
            ["Timestamp", "Event", "Category", "Collector", "Artifact", "Severity", "Evidence", "Source"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._show_selected_details)
        return self.table

    def _build_details_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("card")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        title = QLabel("Event Details")
        title.setObjectName("section-title")
        layout.addWidget(title)

        details_box = QGroupBox("Details")
        details_layout = QVBoxLayout(details_box)
        self.detail_title = QLabel("Select an event to inspect.")
        self.detail_title.setObjectName("info-value")
        self.detail_title.setWordWrap(True)
        self.detail_description = QLabel("Description: -")
        self.detail_description.setWordWrap(True)
        self.detail_source_file = QLabel("Source File: -")
        self.detail_source_file.setWordWrap(True)
        self.detail_collector = QLabel("Collector: -")
        self.detail_sha256 = QLabel("Evidence SHA256: -")
        self.detail_sha256.setWordWrap(True)
        self.detail_evidence_id = QLabel("Evidence ID: -")
        self.detail_device = QLabel("Associated Device: -")
        self.detail_case = QLabel("Associated Case: -")
        for label in [
            self.detail_title,
            self.detail_description,
            self.detail_source_file,
            self.detail_collector,
            self.detail_sha256,
            self.detail_evidence_id,
            self.detail_device,
            self.detail_case,
        ]:
            details_layout.addWidget(label)
        layout.addWidget(details_box)

        self.open_evidence_btn = QPushButton("Open Evidence")
        self.open_evidence_btn.setObjectName("action-btn")
        self.open_evidence_btn.setEnabled(False)
        self.open_evidence_btn.clicked.connect(self._open_selected_evidence)
        layout.addWidget(self.open_evidence_btn)

        metadata_box = QGroupBox("Metadata JSON")
        metadata_layout = QVBoxLayout(metadata_box)
        self.metadata_text_edit = QTextEdit(metadata_box)
        self.metadata_text_edit.setReadOnly(True)
        self.metadata_text_edit.setPlaceholderText("No event selected.")
        metadata_layout.addWidget(self.metadata_text_edit)
        layout.addWidget(metadata_box, stretch=1)

        self._selected_evidence_id: Optional[int] = None
        return panel

    def _build_pagination_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.prev_page_btn = QPushButton("\u25c0 Previous")
        self.prev_page_btn.clicked.connect(self._go_to_previous_page)
        self.page_label = QLabel("Page 1 of 1")
        self.page_label.setObjectName("muted")
        self.next_page_btn = QPushButton("Next \u25b6")
        self.next_page_btn.clicked.connect(self._go_to_next_page)
        row.addWidget(self.prev_page_btn)
        row.addWidget(self.page_label)
        row.addWidget(self.next_page_btn)
        row.addStretch()
        return row

    # -- header / filter metadata -------------------------------------------

    def _refresh_header(self) -> None:
        case_data = load_case(self.case_number) if self.case_number else None
        self.header_case_number_value.setText(self.case_number or "-")
        self.header_case_name_value.setText((case_data or {}).get("case_name") or "-")

        device_label = "No Device Linked"
        if self.device_uid:
            device_label = self.device_uid
        elif self.case_number:
            device_uids = self.evidence_repository.list_distinct_device_uids(self.case_number)
            if len(device_uids) == 1:
                device_label = device_uids[0]
            elif len(device_uids) > 1:
                device_label = f"All Devices ({len(device_uids)})"
        self.header_device_value.setText(device_label)

        if self.case_number:
            self.total_event_count = self.timeline_engine.count(case_number=self.case_number, device_uid=self.device_uid)
            last_built_at = self.timeline_engine.get_last_built_at(self.case_number, device_uid=self.device_uid)
        else:
            self.total_event_count = 0
            last_built_at = None
        self.header_event_count_value.setText(str(self.total_event_count))
        self.header_generated_value.setText(last_built_at or "Never built")

    def _refresh_filter_options(self) -> None:
        """Populate the Event Type/Category/Collector dropdowns from distinct values already in the timeline.

        A single lightweight aggregation query per dropdown, run only on
        refresh -- never on every keystroke -- and never a full scan of
        every event's fields.
        """
        if not self.case_number:
            return

        def _repopulate(combo: QComboBox, values: list[str], placeholder: str) -> None:
            current = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(placeholder)
            combo.addItems(values)
            index = combo.findText(current)
            combo.setCurrentIndex(index if index >= 0 else 0)
            combo.blockSignals(False)

        _repopulate(
            self.event_type_filter_box,
            self.timeline_engine.repository.list_distinct_event_types(self.case_number, self.device_uid),
            _EVENT_TYPE_ALL,
        )
        _repopulate(
            self.category_filter_box,
            self.timeline_engine.repository.list_distinct_categories(self.case_number, self.device_uid),
            _CATEGORY_ALL,
        )
        _repopulate(
            self.collector_filter_box,
            self.timeline_engine.repository.list_distinct_collectors(self.case_number, self.device_uid),
            _COLLECTOR_ALL,
        )

    # -- data loading / filtering --------------------------------------------

    def refresh(self) -> None:
        """Reload header stats, filter dropdown values, and the current page of results.

        Never builds or rebuilds the timeline -- this window is a
        read-only consumer of whatever ``TimelineRepository`` already
        contains (see module docstring).
        """
        self._refresh_header()
        self._refresh_filter_options()
        self.current_page = 0
        self._apply_filter()

    def _current_query_kwargs(self) -> Dict[str, Any]:
        return build_timeline_query_kwargs(
            search_text=self.search_box.text(),
            event_type_filter=self.event_type_filter_box.currentText(),
            category_filter=self.category_filter_box.currentText(),
            collector_filter=self.collector_filter_box.currentText(),
            severity_filter=self.severity_filter_box.currentText(),
            date_filter=self.date_filter_box.currentText(),
            evidence_filter=self.evidence_filter_box.currentText(),
            bookmarks_only=self.bookmarks_only_checkbox.isChecked(),
        )

    def _on_filters_changed(self, *_args: Any) -> None:
        self.current_page = 0
        self._apply_filter()

    def _apply_filter(self) -> None:
        if not self.case_number or not self.total_event_count:
            self.filtered_records = []
            self.filtered_total_count = 0
            self._refresh_table()
            self._refresh_pagination_controls()
            self._clear_details()
            return

        query_kwargs = self._current_query_kwargs()
        order_by = resolve_timeline_order_by(self.sort_order_box.currentText() == "Newest First")

        self.filtered_total_count = self.timeline_engine.count(
            case_number=self.case_number, device_uid=self.device_uid, **query_kwargs
        )
        offset = self.current_page * self.page_size
        self.filtered_records = self.timeline_engine.search(
            case_number=self.case_number,
            device_uid=self.device_uid,
            order_by=order_by,
            limit=self.page_size,
            offset=offset,
            **query_kwargs,
        )
        self._refresh_table()
        self._refresh_pagination_controls()
        self._clear_details()
        self._apply_pending_timeline_focus()

    def _apply_pending_timeline_focus(self) -> None:
        if not self._pending_focus_dedup_key:
            return
        dedup_key = self._pending_focus_dedup_key
        self._pending_focus_dedup_key = None
        event = self.timeline_engine.repository.find_by_dedup_key(dedup_key)
        if not event:
            return
        for row_index in range(self.table.rowCount()):
            item = self.table.item(row_index, 0)
            record = item.data(Qt.UserRole) if item else None
            if record and record.get("timeline_id") == event.get("timeline_id"):
                self.table.selectRow(row_index)
                self._show_event_record(record)
                return
        self._show_event_record(event)

    def _refresh_table(self) -> None:
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.filtered_records))
        for row_index, record in enumerate(self.filtered_records):
            timestamp_item = QTableWidgetItem(str(record.get("event_timestamp_utc", "") or ""))
            timestamp_item.setData(Qt.UserRole, record)
            self.table.setItem(row_index, 0, timestamp_item)
            self.table.setItem(row_index, 1, QTableWidgetItem(str(record.get("title", "") or "")))
            self.table.setItem(row_index, 2, QTableWidgetItem(str(record.get("category", "") or "")))
            self.table.setItem(row_index, 3, QTableWidgetItem(str(record.get("collector_name", "") or "")))
            self.table.setItem(row_index, 4, QTableWidgetItem(str(record.get("artifact_type", "") or "")))
            self.table.setItem(row_index, 5, QTableWidgetItem(str(record.get("severity", "") or "")))
            self.table.setItem(row_index, 6, QTableWidgetItem(_EVIDENCE_YES if record.get("evidence_id") else _EVIDENCE_NO))
            self.table.setItem(row_index, 7, QTableWidgetItem(str(record.get("source_file", "") or record.get("source", "") or "")))

    def _refresh_pagination_controls(self) -> None:
        page_count = compute_page_count(self.filtered_total_count, self.page_size)
        self.current_page = min(self.current_page, page_count - 1)
        self.page_label.setText(f"Page {self.current_page + 1} of {page_count}")
        self.prev_page_btn.setEnabled(self.current_page > 0)
        self.next_page_btn.setEnabled(self.current_page + 1 < page_count)
        self.results_summary_label.setText(
            format_timeline_results_summary(
                shown=len(self.filtered_records),
                matching_total=self.filtered_total_count,
                page_number=self.current_page + 1,
                page_count=page_count,
            )
        )

    def _go_to_previous_page(self) -> None:
        if self.current_page > 0:
            self.current_page -= 1
            self._apply_filter()

    def _go_to_next_page(self) -> None:
        page_count = compute_page_count(self.filtered_total_count, self.page_size)
        if self.current_page + 1 < page_count:
            self.current_page += 1
            self._apply_filter()

    # -- details panel --------------------------------------------------------

    def _clear_details(self) -> None:
        self.detail_title.setText("Select an event to inspect.")
        self.detail_description.setText("Description: -")
        self.detail_source_file.setText("Source File: -")
        self.detail_collector.setText("Collector: -")
        self.detail_sha256.setText("Evidence SHA256: -")
        self.detail_evidence_id.setText("Evidence ID: -")
        self.detail_device.setText("Associated Device: -")
        self.detail_case.setText("Associated Case: -")
        self.metadata_text_edit.setPlainText("")
        self.open_evidence_btn.setEnabled(False)
        self._selected_evidence_id = None

    def _show_selected_details(self) -> None:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            self._clear_details()
            return

        row_index = selected_rows[0].row()
        timestamp_item = self.table.item(row_index, 0)
        record = timestamp_item.data(Qt.UserRole) if timestamp_item else None
        if not record:
            self._clear_details()
            return
        self._show_event_record(record)

    def _show_event_record(self, record: Dict[str, Any]) -> None:
        self.detail_title.setText(f"{record.get('title', '-')} \u00b7 {record.get('event_timestamp_utc', '-')}")
        self.detail_description.setText(f"Description: {record.get('description') or '-'}")
        self.detail_source_file.setText(f"Source File: {record.get('source_file') or '-'}")
        self.detail_collector.setText(f"Collector: {record.get('collector_name') or '-'}")
        self.detail_sha256.setText(f"Evidence SHA256: {record.get('evidence_reference') or '-'}")
        self.detail_evidence_id.setText(f"Evidence ID: {record.get('evidence_id') if record.get('evidence_id') is not None else '-'}")
        self.detail_device.setText(f"Associated Device: {record.get('device_uid') or '-'}")
        self.detail_case.setText(f"Associated Case: {record.get('case_number') or '-'}")
        self.metadata_text_edit.setPlainText(format_metadata_json(record.get("metadata_json")))

        self._selected_evidence_id = record.get("evidence_id")
        self.open_evidence_btn.setEnabled(self._selected_evidence_id is not None)

    def _open_selected_evidence(self) -> None:
        """Open the existing Evidence Viewer, focused on this event's evidence item.

        Reuses ``EvidenceViewer`` as-is (via ``focus_evidence_id``) --
        this window never renders evidence content or metadata itself.
        """
        if self._selected_evidence_id is None:
            return
        selected_rows = self.table.selectionModel().selectedRows()
        record = self.table.item(selected_rows[0].row(), 0).data(Qt.UserRole) if selected_rows else {}
        device_uid = record.get("device_uid") or self.device_uid

        self._evidence_viewer = EvidenceViewer(
            case_number=self.case_number,
            device_uid=device_uid,
            db_path=self._db_path,
            focus_evidence_id=self._selected_evidence_id,
        )
        self._evidence_viewer.show()
        self._evidence_viewer.raise_()
        self._evidence_viewer.activateWindow()

    # -- export -----------------------------------------------------------

    def _selected_event(self) -> Optional[Dict[str, Any]]:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            return None
        row_index = selected_rows[0].row()
        if row_index < 0 or row_index >= len(self.filtered_records):
            return None
        return self.filtered_records[row_index]

    def _collect_events(self, *, filtered: bool) -> List[Dict[str, Any]]:
        if filtered:
            query_kwargs = self._current_query_kwargs()
        else:
            query_kwargs = {}
        events = self.timeline_engine.iter_events(
            case_number=self.case_number,
            device_uid=self.device_uid,
            batch_size=EXPORT_BATCH_SIZE,
            **query_kwargs,
        )
        return [timeline_to_row(event) for event in events]

    def _export_data(self) -> None:
        if not self.case_number:
            QMessageBox.warning(self, "No Case Selected", "Open a case before exporting the timeline.")
            return

        scopes = [DataExportDialog.SCOPE_CURRENT_VIEW, DataExportDialog.SCOPE_ALL]
        default_scope = DataExportDialog.SCOPE_CURRENT_VIEW
        if self._selected_event() is not None:
            scopes.insert(0, DataExportDialog.SCOPE_SELECTED)
            default_scope = DataExportDialog.SCOPE_SELECTED

        dialog = DataExportDialog(
            available_scopes=scopes,
            default_scope=default_scope,
            title="Export Timeline",
            scope_labels={
                DataExportDialog.SCOPE_SELECTED: "Selected event",
                DataExportDialog.SCOPE_CURRENT_VIEW: "Current filtered view",
                DataExportDialog.SCOPE_ALL: "All timeline events",
            },
            include_raw=False,
            extra_formats=[("json", "json")],
            parent=self,
        )
        if dialog.exec() != dialog.DialogCode.Accepted:
            return

        scope = dialog.selected_scope()
        fmt = dialog.selected_format()
        if scope == DataExportDialog.SCOPE_SELECTED:
            rows = [timeline_to_row(self._selected_event())] if self._selected_event() else []
        elif scope == DataExportDialog.SCOPE_CURRENT_VIEW:
            rows = self._collect_events(filtered=True)
        else:
            rows = self._collect_events(filtered=False)

        if not rows:
            QMessageBox.information(self, "Export", "Nothing to export for the selected scope.")
            return

        default_name = f"{self.case_number}_timeline.{fmt if fmt != 'excel' else 'xlsx'}"
        filter_map = {
            "csv": "CSV Files (*.csv)",
            "excel": "Excel Files (*.xlsx)",
            "pdf": "PDF Files (*.pdf)",
            "json": "JSON Files (*.json)",
        }
        path_text, _selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Timeline",
            default_name,
            filter_map.get(fmt, "All Files (*.*)"),
        )
        if not path_text:
            return

        path = Path(path_text)
        try:
            if fmt == "json":
                if scope == DataExportDialog.SCOPE_SELECTED and self._selected_event():
                    events: Iterable[Dict[str, Any]] = [self._selected_event()]
                else:
                    query_kwargs = self._current_query_kwargs() if scope == DataExportDialog.SCOPE_CURRENT_VIEW else {}
                    events = self.timeline_engine.iter_events(
                        case_number=self.case_number,
                        device_uid=self.device_uid,
                        batch_size=EXPORT_BATCH_SIZE,
                        **query_kwargs,
                    )
                count = export_events_to_json(events, path)
            else:
                case_info, integrity = _load_case_context(self.case_number)
                count = export_rows(
                    rows,
                    TIMELINE_COLUMNS,
                    path,
                    fmt,
                    title=f"Timeline Export — {self.case_number}",
                    case_info=case_info,
                    integrity=integrity,
                    sheet_name="Timeline",
                    pdf_columns=TIMELINE_COLUMNS[:7],
                )
        except OSError as exc:
            logger.exception("Timeline export failed")
            QMessageBox.critical(self, "Export Failed", f"Could not write export file: {exc}")
            return
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))
            return

        QMessageBox.information(self, "Export Complete", f"Exported {count:,} event(s) to {path_text}.")
