"""Forensic evidence review workspace.

Presents the evidence acquired for a case/device: case context in the
header, a category tree built only from categories that actually contain
evidence, and a filterable table with metadata/content preview. When no
evidence has been acquired yet, an informative empty state replaces the
browser (and its search/filter controls) with a single "Start
Acquisition" action instead of a blank table.

Phase 3.3 -- database-driven data layer
------------------------------------------------------------------------
The Evidence Database (via :class:`EvidenceRepository` and friends) is the
only source of forensic metadata here. Search, filter, sort, and category
counts are all expressed as SQL through the repository layer; the
filesystem is touched only to render an actual file's preview (image/
text/SQLite), never to discover or describe evidence. The one exception
is :meth:`EvidenceViewer._run_legacy_migration_if_needed`, which performs
a bounded, one-time backfill of pre-Phase-3.2 cases (see
``core.evidence.legacy_migration``) so older cases keep working without
the viewer ever falling back to scanning ``evidence_index.json`` itself.
"""

import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt, QThread, QObject, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.evidence.classifier import EVIDENCE_CATEGORIES, EvidenceClassifier
from core.evidence.legacy_migration import migrate_legacy_evidence_index
from core.evidence.manager import EvidenceManager
from core.utils.logger import get_logger
from database.case_manager import get_device_record, load_case
from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.bookmark_repository import BookmarkRepository
from database.repositories.note_repository import NoteRepository

logger = get_logger(__name__)

#: How many rows a single page of the evidence table loads at once. Large
#: cases are never loaded into memory in full -- see EvidenceRepository's
#: ``limit``/``offset`` support.
DEFAULT_PAGE_SIZE = 500

#: Combo-box label -> column mapping for SQL sorting. Keeping the mapping
#: (rather than lower-casing the label) means the whitelist EvidenceRepository
#: validates against never sees anything but a known-good column name.
_SORT_FIELD_COLUMNS = {
    "Filename": "filename",
    "Size": "size",
    "Created": "created_time",
    "Modified": "modified_time",
    "Acquired": "acquired_time",
    "Category": "category",
}


def classify_evidence_category(path: str, file_type: str) -> str:
    """Thin wrapper kept for call-site compatibility; see :class:`EvidenceClassifier`."""
    return EvidenceClassifier.classify_display_category(path, file_type)


def detect_file_kind(file_name_or_path: str | Path) -> str:
    """Thin wrapper kept for call-site compatibility; see :class:`EvidenceClassifier`."""
    return EvidenceClassifier.detect_file_kind(file_name_or_path)


def format_json_text(text: str) -> str:
    try:
        payload = json.loads(text)
        return json.dumps(payload, indent=2)
    except Exception:
        return text


def format_file_size(size_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(size_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def resolve_date_range(date_filter: str, now: Optional[datetime] = None) -> Tuple[Optional[str], Optional[str]]:
    """Map a date-filter combo-box label to an inclusive ``(from, to)`` timestamp range.

    Returns ``(None, None)`` for "All Dates". Timestamps are formatted to
    match the ``YYYY-MM-DD HH:MM:SS`` strings the database stores so they
    compare correctly as plain SQL string comparisons.
    """
    now = now or datetime.now()
    if date_filter == "Today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif date_filter == "Last 7 Days":
        start = now - timedelta(days=7)
    elif date_filter == "Last 30 Days":
        start = now - timedelta(days=30)
    else:
        return None, None
    return start.strftime("%Y-%m-%d %H:%M:%S"), None


def resolve_sort_order_by(sort_field: str, sort_order: str) -> str:
    """Map the Sort/Order combo-box selections to a validated SQL ``ORDER BY`` fragment."""
    column = _SORT_FIELD_COLUMNS.get(sort_field, "acquired_time")
    direction = "DESC" if sort_order == "Descending" else "ASC"
    return f"{column} {direction}"


def build_evidence_query_kwargs(
    search_text: str = "",
    category_filter: str = "All Categories",
    scope: Optional[Dict[str, Any]] = None,
    extension_filter: str = "All Extensions",
    hash_filter: str = "",
    date_filter: str = "All Dates",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Translate the Evidence Viewer's search/filter widgets into ``EvidenceRepository`` kwargs.

    Pure and Qt-free so the search+filter+scope combination logic is unit
    testable on its own; the viewer only supplies the current widget
    values (plus case/device scope, added by the caller) on top of this.
    """
    kwargs: Dict[str, Any] = {}

    search_text = (search_text or "").strip()
    if search_text:
        kwargs["query"] = search_text

    if category_filter and category_filter != "All Categories":
        kwargs["category"] = category_filter

    scope = scope or {"scope": "all"}
    if scope.get("scope") == "category" and scope.get("category"):
        kwargs["category"] = scope["category"]
    elif scope.get("scope") == "bookmarked":
        kwargs["bookmark_flag"] = True

    if extension_filter and extension_filter != "All Extensions":
        kwargs["extension"] = extension_filter

    hash_filter = (hash_filter or "").strip()
    if hash_filter:
        kwargs["hash_query"] = hash_filter

    date_from, date_to = resolve_date_range(date_filter, now=now)
    if date_from is not None or date_to is not None:
        kwargs["date_column"] = "acquired_time"
        if date_from is not None:
            kwargs["date_from"] = date_from
        if date_to is not None:
            kwargs["date_to"] = date_to

    return kwargs


def scope_label(scope: Optional[Dict[str, Any]]) -> str:
    scope = scope or {"scope": "all"}
    if scope.get("scope") == "category":
        return f" in {scope.get('category')}"
    if scope.get("scope") == "bookmarked":
        return " (bookmarked)"
    return ""


def format_results_summary(
    shown: int,
    matching_total: int,
    overall_total: int,
    scope_text: str,
    page_size: int,
    page_index: int = 0,
) -> str:
    """Build the "N of M" results label without needing the actual row list."""
    noun = "item" if matching_total == 1 else "items"
    if shown < matching_total:
        total_pages = max(1, (matching_total + page_size - 1) // page_size)
        if total_pages > 1:
            page_num = page_index + 1
            return (
                f"Page {page_num}/{total_pages}: showing {shown} of {matching_total} {noun}"
                f"{scope_text} (page size {page_size})"
            )
        return f"Showing {shown} of {matching_total} {noun}{scope_text} (page size {page_size})"
    return f"{matching_total} {noun}{scope_text} of {overall_total} total"


def filter_evidence_records(records: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    """In-memory substring filter kept for backward compatibility.

    The Evidence Viewer itself no longer filters this way -- search now
    happens in SQL via ``EvidenceRepository.filter(query=...)`` -- but this
    small pure helper remains for any external/test callers that still
    need to filter an already-fetched, small list of record dicts.
    """
    normalized_query = (query or "").strip().lower()
    if not normalized_query:
        return records

    return [
        record
        for record in records
        if normalized_query in (record.get("filename", "") or "").lower()
        or normalized_query in (record.get("path", "") or "").lower()
        or normalized_query in (record.get("sha256", "") or "").lower()
        or normalized_query in (record.get("md5", "") or "").lower()
        or normalized_query in (record.get("file_type", "") or "").lower()
        or normalized_query in (record.get("category", "") or "").lower()
    ]


def _status_chip(initial_text: str = "Unknown") -> tuple[QWidget, QLabel, QLabel]:
    """Build a small dot + label status indicator (matches the dashboard's device status rows)."""
    chip = QWidget()
    layout = QHBoxLayout(chip)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    dot = QLabel(chip)
    dot.setObjectName("status-dot")
    dot.setProperty("status", "idle")
    text = QLabel(initial_text, chip)
    text.setObjectName("info-value")
    layout.addWidget(dot)
    layout.addWidget(text)
    layout.addStretch()
    return chip, dot, text


class EvidenceQueryWorker(QObject):
    """Load one paginated evidence page off the UI thread (Phase 7.6)."""

    finished = Signal(list, int)
    failed = Signal(str)

    def __init__(
        self,
        repository: Any,
        *,
        case_number: str,
        device_uid: Optional[str],
        query_kwargs: Dict[str, Any],
        order_by: str,
        limit: int,
        offset: int,
    ) -> None:
        super().__init__()
        self.repository = repository
        self.case_number = case_number
        self.device_uid = device_uid
        self.query_kwargs = query_kwargs
        self.order_by = order_by
        self.limit = limit
        self.offset = offset

    def run(self) -> None:
        try:
            total = self.repository.count(
                case_number=self.case_number, device_uid=self.device_uid, **self.query_kwargs
            )
            rows = self.repository.filter(
                case_number=self.case_number,
                device_uid=self.device_uid,
                order_by=self.order_by,
                limit=self.limit,
                offset=self.offset,
                **self.query_kwargs,
            )
            self.finished.emit(rows, total)
        except Exception as exc:
            self.failed.emit(str(exc))


class EvidenceViewer(QMainWindow):
    """Case-aware evidence browser: header context, tree, table, and preview."""

    #: Emitted when the user requests acquisition from the empty state.
    #: The dashboard owns the actual acquisition flow; this window only asks for it.
    start_acquisition_requested = Signal()

    def __init__(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        db_path: Optional[str] = None,
        page_size: int = DEFAULT_PAGE_SIZE,
        focus_evidence_id: Optional[int] = None,
    ):
        super().__init__()
        self.case_number = case_number
        self.device_uid = device_uid
        self._db_path = db_path
        self.page_size = page_size
        #: Set by callers (e.g. the Timeline Viewer's "Open Evidence"
        #: action) that want this window to open already narrowed down to
        #: one evidence item, via the existing hash search filter -- see
        #: ``_focus_on_evidence`` below. Never a second, parallel lookup
        #: path into the evidence table.
        self._pending_focus_evidence_id = focus_evidence_id

        self.evidence_manager = EvidenceManager(db_path)
        self.evidence_repository = self.evidence_manager.repository
        self.bookmark_repository = BookmarkRepository(db_path)
        self.note_repository = NoteRepository(db_path)
        self.acquisition_repository = AcquisitionRepository(db_path)

        self.total_evidence_count = 0
        self.filtered_total_count = 0
        self.filtered_records: List[Dict[str, Any]] = []
        self.selected_scope: Dict[str, Any] = {"scope": "all"}
        self.acquisition_status = "pending"
        self.last_acquired_at: Optional[datetime] = None
        self._refreshing_tree = False
        self.current_page = 0
        self._filter_debounce = QTimer(self)
        self._filter_debounce.setSingleShot(True)
        self._filter_debounce.setInterval(300)
        self._filter_debounce.timeout.connect(lambda: self._apply_filter_now(background=True))
        self._query_thread: Optional[QThread] = None
        self._query_worker: Optional[EvidenceQueryWorker] = None
        self._build_ui()
        self._load_data()

    # -- UI construction ---------------------------------------------------

    def _build_ui(self) -> None:
        self.setWindowTitle("MFT-Pro Evidence Viewer")
        self.resize(1360, 860)

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)

        layout.addWidget(self._build_header())

        self.content_stack = QStackedWidget(self)
        self.content_stack.addWidget(self._build_empty_state())
        self.content_stack.addWidget(self._build_browser())
        layout.addWidget(self.content_stack, stretch=1)

    def _build_header(self) -> QFrame:
        header = QFrame(self)
        header.setObjectName("card")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(20, 18, 20, 18)
        header_layout.setSpacing(14)

        title_row = QHBoxLayout()
        title_block = QVBoxLayout()
        title = QLabel("Evidence Viewer")
        title.setObjectName("page-title")
        subtitle = QLabel("Case forensic evidence review workspace")
        subtitle.setObjectName("subtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        title_row.addLayout(title_block)
        title_row.addStretch()

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self._load_data)
        title_row.addWidget(self.refresh_btn)
        header_layout.addLayout(title_row)

        info_grid = QGridLayout()
        info_grid.setHorizontalSpacing(28)
        info_grid.setVerticalSpacing(6)

        self.header_case_number_value = QLabel("-")
        self.header_case_number_value.setObjectName("info-value")
        self.header_investigator_value = QLabel("-")
        self.header_investigator_value.setObjectName("info-value")
        self.header_device_value = QLabel("-")
        self.header_device_value.setObjectName("info-value")
        self.header_device_value.setWordWrap(True)
        status_chip, self.header_status_dot, self.header_status_text = _status_chip("Unknown")

        fields = [
            ("Case Number", self.header_case_number_value),
            ("Investigator", self.header_investigator_value),
            ("Device", self.header_device_value),
            ("Acquisition Status", status_chip),
        ]
        for column, (label_text, value_widget) in enumerate(fields):
            label = QLabel(label_text)
            label.setObjectName("info-label")
            info_grid.addWidget(label, 0, column)
            info_grid.addWidget(value_widget, 1, column)
        header_layout.addLayout(info_grid)

        return header

    def _build_empty_state(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch()

        card = QFrame(page)
        card.setObjectName("card")
        card.setMaximumWidth(520)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(32, 32, 32, 32)
        card_layout.setSpacing(12)
        card_layout.setAlignment(Qt.AlignCenter)

        title = QLabel("No Evidence Acquired Yet")
        title.setObjectName("section-title")
        title.setAlignment(Qt.AlignCenter)

        self.empty_state_message = QLabel(
            "This case does not have any acquired evidence yet. "
            "Connect a device and run an acquisition to populate the evidence viewer."
        )
        self.empty_state_message.setObjectName("muted")
        self.empty_state_message.setWordWrap(True)
        self.empty_state_message.setAlignment(Qt.AlignCenter)

        start_btn = QPushButton("Start Acquisition")
        start_btn.setObjectName("action-btn")
        start_btn.setMinimumHeight(42)
        start_btn.clicked.connect(self.start_acquisition_requested.emit)

        card_layout.addWidget(title)
        card_layout.addWidget(self.empty_state_message)
        card_layout.addSpacing(8)
        card_layout.addWidget(start_btn, alignment=Qt.AlignCenter)

        centering_row = QHBoxLayout()
        centering_row.addStretch()
        centering_row.addWidget(card)
        centering_row.addStretch()
        layout.addLayout(centering_row)
        layout.addStretch()
        return page

    def _build_browser(self) -> QWidget:
        page = QWidget(self)
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(14)

        splitter = QSplitter(Qt.Horizontal, page)

        left_panel = QFrame(page)
        left_panel.setObjectName("card")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(16, 16, 16, 16)
        left_layout.setSpacing(8)
        category_title = QLabel("Categories")
        category_title.setObjectName("section-title")
        left_layout.addWidget(category_title)
        self.tree = QTreeWidget(page)
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        left_layout.addWidget(self.tree)
        splitter.addWidget(left_panel)

        center_panel = QFrame(page)
        center_panel.setObjectName("card")
        center_layout = QVBoxLayout(center_panel)
        center_layout.setContentsMargins(16, 16, 16, 16)
        center_layout.setSpacing(10)

        search_layout = QHBoxLayout()
        self.search_box = QLineEdit(page)
        self.search_box.setPlaceholderText("Search filename, path, extension, or hash")
        self.search_box.textChanged.connect(self._schedule_filter)
        search_layout.addWidget(self.search_box)

        self.category_filter_box = QComboBox(page)
        self.category_filter_box.addItem("All Categories")
        self.category_filter_box.addItems(EVIDENCE_CATEGORIES)
        self.category_filter_box.currentTextChanged.connect(self._schedule_filter)
        search_layout.addWidget(QLabel("Category"))
        search_layout.addWidget(self.category_filter_box)

        self.date_filter_box = QComboBox(page)
        self.date_filter_box.addItem("All Dates")
        self.date_filter_box.addItems(["Today", "Last 7 Days", "Last 30 Days"])
        self.date_filter_box.currentTextChanged.connect(self._schedule_filter)
        search_layout.addWidget(QLabel("Date"))
        search_layout.addWidget(self.date_filter_box)

        self.extension_filter_box = QComboBox(page)
        self.extension_filter_box.addItem("All Extensions")
        self.extension_filter_box.addItems(["jpg", "png", "pdf", "db", "apk", "txt"])
        self.extension_filter_box.currentTextChanged.connect(self._schedule_filter)
        search_layout.addWidget(QLabel("Extension"))
        search_layout.addWidget(self.extension_filter_box)

        self.hash_filter_box = QLineEdit(page)
        self.hash_filter_box.setPlaceholderText("Hash")
        self.hash_filter_box.textChanged.connect(self._schedule_filter)
        search_layout.addWidget(self.hash_filter_box)

        search_layout.addWidget(QLabel("Sort"))
        self.sort_box = QComboBox(page)
        self.sort_box.addItems(["Acquired", "Filename", "Size", "Created", "Modified", "Category"])
        self.sort_box.currentTextChanged.connect(self._schedule_filter)
        search_layout.addWidget(self.sort_box)

        self.sort_order_box = QComboBox(page)
        self.sort_order_box.addItems(["Descending", "Ascending"])
        self.sort_order_box.currentTextChanged.connect(self._schedule_filter)
        search_layout.addWidget(self.sort_order_box)
        center_layout.addLayout(search_layout)

        self.results_summary_label = QLabel("0 items")
        self.results_summary_label.setObjectName("muted")
        center_layout.addWidget(self.results_summary_label)

        pagination_row = QHBoxLayout()
        self.prev_page_btn = QPushButton("Previous")
        self.prev_page_btn.clicked.connect(self._go_previous_page)
        self.next_page_btn = QPushButton("Next")
        self.next_page_btn.clicked.connect(self._go_next_page)
        pagination_row.addWidget(self.prev_page_btn)
        pagination_row.addWidget(self.next_page_btn)
        pagination_row.addStretch()
        center_layout.addLayout(pagination_row)

        self.table = QTableWidget(page)
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels(["Filename", "Category", "Size", "Created", "Modified", "SHA256", "Source"])
        self.table.setAlternatingRowColors(True)
        self.table.setIconSize(QSize(64, 64))
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        # Sorting is done in SQL (see _apply_filter); the table only ever
        # displays one already-ordered page, so in-view re-sorting is off.
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._show_selected_preview)
        center_layout.addWidget(self.table, stretch=1)
        splitter.addWidget(center_panel)

        preview_panel = QFrame(page)
        preview_panel.setObjectName("card")
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(16, 16, 16, 16)
        preview_layout.setSpacing(10)

        metadata_box = QGroupBox("Metadata")
        metadata_layout = QVBoxLayout(metadata_box)
        self.metadata_filename = QLabel("Filename: -")
        self.metadata_path = QLabel("Path: -")
        self.metadata_size = QLabel("Size: -")
        self.metadata_sha256 = QLabel("SHA256: -")
        self.metadata_md5 = QLabel("MD5: -")
        self.metadata_created = QLabel("Created: -")
        self.metadata_modified = QLabel("Modified: -")
        self.metadata_bookmark = QLabel("Bookmarked: -")
        for label in [
            self.metadata_filename,
            self.metadata_path,
            self.metadata_size,
            self.metadata_sha256,
            self.metadata_md5,
            self.metadata_created,
            self.metadata_modified,
            self.metadata_bookmark,
        ]:
            label.setWordWrap(True)
            metadata_layout.addWidget(label)
        preview_layout.addWidget(metadata_box)

        notes_box = QGroupBox("Investigator Notes")
        notes_layout = QVBoxLayout(notes_box)
        self.notes_text_edit = QTextEdit(page)
        self.notes_text_edit.setReadOnly(True)
        self.notes_text_edit.setPlaceholderText("No notes recorded.")
        self.notes_text_edit.setMaximumHeight(90)
        notes_layout.addWidget(self.notes_text_edit)
        preview_layout.addWidget(notes_box)

        preview_box = QGroupBox("Content Preview")
        preview_layout = QVBoxLayout(preview_box)
        self.preview_status = QLabel("Select an evidence item to inspect.")
        self.preview_status.setWordWrap(True)
        self.preview_image_label = QLabel()
        self.preview_image_label.setAlignment(Qt.AlignCenter)
        self.preview_image_label.setMinimumSize(240, 180)
        self.preview_image_label.setObjectName("preview-surface")
        self.preview_text_edit = QTextEdit(page)
        self.preview_text_edit.setReadOnly(True)
        self.preview_text_edit.setPlaceholderText("Preview will appear here")
        self.sqlite_table = QTableWidget(page)
        self.sqlite_table.setAlternatingRowColors(True)
        self.sqlite_table.setVisible(False)
        self.image_scroll = QScrollArea(page)
        self.image_scroll.setWidget(self.preview_image_label)
        self.image_scroll.setWidgetResizable(True)
        self.image_scroll.setVisible(False)
        self.preview_text_edit.setVisible(False)
        preview_layout.addWidget(self.preview_status)
        preview_layout.addWidget(self.image_scroll)
        preview_layout.addWidget(self.preview_text_edit)
        preview_layout.addWidget(self.sqlite_table)
        preview_layout.addStretch()
        preview_panel.layout().addWidget(preview_box)

        splitter.addWidget(preview_panel)
        splitter.setSizes([240, 760, 360])
        page_layout.addWidget(splitter, stretch=1)
        return page

    # -- case/device context -------------------------------------------------

    def _cases_root(self) -> Path:
        return Path(__file__).resolve().parent.parent / "cases"

    def _case_root(self) -> Optional[Path]:
        if not self.case_number:
            return None
        return self._cases_root() / self.case_number

    def _refresh_header_context(self) -> None:
        case_data = load_case(self.case_number) if self.case_number else None
        self.header_case_number_value.setText(self.case_number or "-")
        self.header_investigator_value.setText((case_data or {}).get("examiner_name") or "Unassigned")

        device_label = "No Device Linked"
        if self.device_uid:
            device_record = get_device_record(self.case_number, self.device_uid) if self.case_number else None
            if device_record and device_record.get("model"):
                manufacturer = device_record.get("manufacturer") or ""
                device_label = f"{device_record['model']} ({manufacturer})" if manufacturer else device_record["model"]
            else:
                device_label = self.device_uid
        elif self.case_number:
            device_uids = self.evidence_repository.list_distinct_device_uids(self.case_number)
            if len(device_uids) == 1:
                device_label = device_uids[0]
            elif len(device_uids) > 1:
                device_label = f"All Devices ({len(device_uids)})"
        self.header_device_value.setText(device_label)

        if self.acquisition_status == "acquired":
            status_text = "Acquired"
            if self.last_acquired_at:
                status_text += f" \u00b7 {self.last_acquired_at.strftime('%Y-%m-%d %H:%M')}"
            self.header_status_dot.setProperty("status", "ok")
            self.header_status_text.setText(status_text)
        else:
            self.header_status_dot.setProperty("status", "warning")
            self.header_status_text.setText("Acquisition Pending")
        self.header_status_dot.style().unpolish(self.header_status_dot)
        self.header_status_dot.style().polish(self.header_status_dot)

    @staticmethod
    def _parse_timestamp(value: Any) -> Optional[datetime]:
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        text = str(value)
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None

    def _latest_completed_acquisition_run(self) -> Optional[Dict[str, Any]]:
        if self.device_uid:
            run = self.acquisition_repository.latest_for_device(self.case_number, self.device_uid)
            runs = [run] if run else []
        else:
            runs = self.acquisition_repository.list_by_case(self.case_number)
        for run in runs:
            if run and str(run.get("status", "")).startswith("completed"):
                return run
        return None

    def _refresh_acquisition_status(self) -> None:
        """Determine acquisition status/time entirely from the database.

        Prefers the ``acquisitions`` table (Phase 3.2+ runs); falls back
        to the most recent evidence row's ``acquired_time`` for cases that
        only ever went through the legacy-index migration and never had a
        first-class acquisition-run record.
        """
        if not self.case_number:
            self.acquisition_status = "pending"
            self.last_acquired_at = None
            return

        latest_run = self._latest_completed_acquisition_run()
        if latest_run:
            self.acquisition_status = "acquired"
            self.last_acquired_at = self._parse_timestamp(latest_run.get("completed_at") or latest_run.get("started_at"))
            return

        latest_records = self.evidence_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            order_by="acquired_time DESC",
            limit=1,
        )
        if latest_records:
            self.acquisition_status = "acquired"
            self.last_acquired_at = self._parse_timestamp(latest_records[0].get("acquired_time"))
        else:
            self.acquisition_status = "pending"
            self.last_acquired_at = None

    # -- legacy migration -----------------------------------------------------

    def _run_legacy_migration_if_needed(self) -> None:
        """Bridge pre-Phase-3.2 cases forward, once, before any database reads.

        This is the only place the viewer still looks at the filesystem
        for anything metadata-related: a single, shallow listing of
        ``cases/<case>/devices/`` to discover which device folders exist,
        purely so ``evidence_index.json`` (if any) can be imported. Each
        (case, device) pair is only ever considered once -- see
        ``core.evidence.legacy_migration`` for the persistent guard --
        after which this loop is a no-op for that pair on every future
        open.
        """
        case_root = self._case_root()
        if not case_root or not case_root.exists():
            return
        devices_root = case_root / "devices"
        if not devices_root.exists():
            return

        if self.device_uid:
            candidates = [(self.device_uid, devices_root / self.device_uid)]
        else:
            candidates = [(path.name, path) for path in sorted(devices_root.iterdir()) if path.is_dir()]

        for candidate_device_uid, device_root in candidates:
            if not device_root.exists():
                continue
            try:
                migrate_legacy_evidence_index(self.case_number, candidate_device_uid, device_root, db_path=self._db_path)
            except Exception:
                logger.exception("Legacy evidence migration failed for device %s", candidate_device_uid)

    # -- data loading ---------------------------------------------------------

    def _load_data(self) -> None:
        if self.case_number:
            self._run_legacy_migration_if_needed()
            self.total_evidence_count = self.evidence_repository.count(
                case_number=self.case_number, device_uid=self.device_uid
            )
        else:
            self.total_evidence_count = 0

        self._refresh_acquisition_status()
        self._refresh_header_context()

        if self.total_evidence_count:
            self.content_stack.setCurrentIndex(1)
            self.selected_scope = {"scope": "all"}
            self._refresh_tree()
            self._apply_filter_now()
            self._apply_pending_focus()
        else:
            self.content_stack.setCurrentIndex(0)

    def _apply_pending_focus(self) -> None:
        """Narrow the browser to one evidence item requested at construction time.

        Reuses the existing hash search filter (SHA-256 is unique per
        acquired file) instead of adding a second, parallel lookup path
        into the evidence table -- the same SQL query building, table
        rendering, and preview code every other search already uses.
        """
        evidence_id = self._pending_focus_evidence_id
        if evidence_id is None:
            return
        self._pending_focus_evidence_id = None

        record = self.evidence_repository.find_by_id(evidence_id)
        if not record or not record.get("sha256"):
            return

        self.selected_scope = {"scope": "all"}
        self.search_box.blockSignals(True)
        self.hash_filter_box.blockSignals(True)
        self.search_box.clear()
        self.hash_filter_box.setText(record["sha256"])
        self.search_box.blockSignals(False)
        self.hash_filter_box.blockSignals(False)
        self._apply_filter_now()

        if self.table.rowCount() > 0:
            self.table.selectRow(0)

    # -- tree / table / filtering ------------------------------------------

    def _refresh_tree(self) -> None:
        """Rebuild the category tree from a single SQL aggregation query.

        Only called when the case/device scope changes (or on manual
        Refresh) -- not on every search/filter keystroke -- since category
        counts describe the whole evidence set, not the current search.
        """
        self._refreshing_tree = True
        self.tree.clear()
        if not self.case_number:
            self._refreshing_tree = False
            return

        case_item = QTreeWidgetItem([self.case_number])
        case_item.setData(0, Qt.UserRole, {"scope": "all"})
        case_item.setExpanded(True)
        self.tree.addTopLevelItem(case_item)

        device_name = self.device_uid or "All Devices"
        device_item = QTreeWidgetItem([device_name])
        device_item.setData(0, Qt.UserRole, {"scope": "all"})
        case_item.addChild(device_item)
        device_item.setExpanded(True)

        all_item = QTreeWidgetItem([f"All Evidence ({self.total_evidence_count})"])
        all_item.setData(0, Qt.UserRole, {"scope": "all"})
        device_item.addChild(all_item)

        bookmarked_count = self.evidence_repository.count(
            case_number=self.case_number, device_uid=self.device_uid, bookmark_flag=True
        )
        if bookmarked_count:
            bookmarked_item = QTreeWidgetItem([f"Bookmarked ({bookmarked_count})"])
            bookmarked_item.setData(0, Qt.UserRole, {"scope": "bookmarked"})
            device_item.addChild(bookmarked_item)

        # Only categories that actually contain evidence are shown -- an
        # empty forensic workspace should not present 20 zero-count rows.
        category_counts = self.evidence_repository.count_by_category(
            case_number=self.case_number, device_uid=self.device_uid
        )
        for category_name in EVIDENCE_CATEGORIES:
            count = category_counts.get(category_name, 0)
            if count == 0:
                continue
            category_item = QTreeWidgetItem([f"{category_name} ({count})"])
            category_item.setData(0, Qt.UserRole, {"scope": "category", "category": category_name})
            device_item.addChild(category_item)

        self.tree.expandAll()
        self._refreshing_tree = False

    def _refresh_table(self) -> None:
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.filtered_records))
        for row_index, record in enumerate(self.filtered_records):
            filename_item = QTableWidgetItem(str(record.get("filename", "")))
            filename_item.setData(Qt.UserRole, record)
            category = record.get("category") or classify_evidence_category(record.get("path", ""), record.get("extension", ""))
            source = record.get("source_path") or record.get("source") or ""
            self.table.setItem(row_index, 0, filename_item)
            self.table.setItem(row_index, 1, QTableWidgetItem(category))
            self.table.setItem(row_index, 2, QTableWidgetItem(format_file_size(int(record.get("size", 0) or 0))))
            self.table.setItem(row_index, 3, QTableWidgetItem(str(record.get("created_time", "") or "")))
            self.table.setItem(row_index, 4, QTableWidgetItem(str(record.get("modified_time", "") or "")))
            self.table.setItem(row_index, 5, QTableWidgetItem(str(record.get("sha256", "") or "")))
            self.table.setItem(row_index, 6, QTableWidgetItem(str(source)))

    def _refresh_stats(self) -> None:
        self.results_summary_label.setText(
            format_results_summary(
                shown=len(self.filtered_records),
                matching_total=self.filtered_total_count,
                overall_total=self.total_evidence_count,
                scope_text=scope_label(self.selected_scope),
                page_size=self.page_size,
                page_index=self.current_page,
            )
        )
        total_pages = max(1, (self.filtered_total_count + self.page_size - 1) // self.page_size)
        self.prev_page_btn.setEnabled(self.current_page > 0)
        self.next_page_btn.setEnabled(self.current_page + 1 < total_pages)

    def _schedule_filter(self, *_args: Any) -> None:
        self.current_page = 0
        self._filter_debounce.start()

    def _go_previous_page(self) -> None:
        if self.current_page > 0:
            self.current_page -= 1
            self._apply_filter_now(background=True)

    def _go_next_page(self) -> None:
        total_pages = max(1, (self.filtered_total_count + self.page_size - 1) // self.page_size)
        if self.current_page + 1 < total_pages:
            self.current_page += 1
            self._apply_filter_now(background=True)

    def _apply_filter(self, *_args: Any) -> None:
        self._schedule_filter()

    def _apply_filter_now(self, *, background: bool = False) -> None:
        """Re-run the current search/filter/sort as a single SQL query (one page)."""
        if not self.case_number or not self.total_evidence_count:
            self.filtered_records = []
            self.filtered_total_count = 0
            if hasattr(self, "table"):
                self._refresh_table()
                self._refresh_stats()
            return

        query_kwargs = build_evidence_query_kwargs(
            search_text=self.search_box.text(),
            category_filter=self.category_filter_box.currentText(),
            scope=self.selected_scope,
            extension_filter=self.extension_filter_box.currentText(),
            hash_filter=self.hash_filter_box.text(),
            date_filter=self.date_filter_box.currentText(),
        )
        order_by = resolve_sort_order_by(self.sort_box.currentText(), self.sort_order_box.currentText())
        offset = self.current_page * self.page_size

        if background:
            if self._query_thread is not None and self._query_thread.isRunning():
                return

            self._query_thread = QThread(self)
            self._query_worker = EvidenceQueryWorker(
                self.evidence_repository,
                case_number=self.case_number,
                device_uid=self.device_uid,
                query_kwargs=query_kwargs,
                order_by=order_by,
                limit=self.page_size,
                offset=offset,
            )
            self._query_worker.moveToThread(self._query_thread)
            self._query_thread.started.connect(self._query_worker.run)
            self._query_worker.finished.connect(self._on_query_finished)
            self._query_worker.failed.connect(self._on_query_failed)
            self._query_worker.finished.connect(self._query_thread.quit)
            self._query_worker.failed.connect(self._query_thread.quit)
            self._query_thread.finished.connect(self._cleanup_query_thread)
            self._query_thread.start()
            return

        self.filtered_total_count = self.evidence_repository.count(
            case_number=self.case_number, device_uid=self.device_uid, **query_kwargs
        )
        self.filtered_records = self.evidence_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            order_by=order_by,
            limit=self.page_size,
            offset=offset,
            **query_kwargs,
        )
        self._refresh_table()
        self._refresh_stats()
        self._clear_preview()

    def _cleanup_query_thread(self) -> None:
        if self._query_worker is not None:
            self._query_worker.deleteLater()
            self._query_worker = None
        if self._query_thread is not None:
            self._query_thread.deleteLater()
            self._query_thread = None

    def _on_query_finished(self, rows: List[Dict[str, Any]], total: int) -> None:
        self.filtered_records = rows
        self.filtered_total_count = total
        self._refresh_table()
        self._refresh_stats()
        self._clear_preview()

    def _on_query_failed(self, message: str) -> None:
        logger.error("Evidence query failed: %s", message)

    def _on_tree_selection_changed(self) -> None:
        if self._refreshing_tree:
            return
        selected_item = self.tree.currentItem()
        if not selected_item:
            return
        scope = selected_item.data(0, Qt.UserRole)
        self.selected_scope = scope or {"scope": "all"}
        self.current_page = 0
        self._apply_filter_now()

    # -- preview --------------------------------------------------------------

    def _clear_preview(self) -> None:
        self.preview_status.setText("Select an evidence item to inspect.")
        self.image_scroll.setVisible(False)
        self.preview_text_edit.setVisible(False)
        self.sqlite_table.setVisible(False)
        self.sqlite_table.setRowCount(0)
        self.sqlite_table.setColumnCount(0)
        self.preview_image_label.clear()
        self.preview_text_edit.setPlainText("")
        self.notes_text_edit.setPlainText("")
        self.metadata_filename.setText("Filename: -")
        self.metadata_path.setText("Path: -")
        self.metadata_size.setText("Size: -")
        self.metadata_sha256.setText("SHA256: -")
        self.metadata_md5.setText("MD5: -")
        self.metadata_created.setText("Created: -")
        self.metadata_modified.setText("Modified: -")
        self.metadata_bookmark.setText("Bookmarked: -")

    def _show_selected_preview(self) -> None:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            self._clear_preview()
            return

        row_index = selected_rows[0].row()
        filename_item = self.table.item(row_index, 0)
        if not filename_item:
            return
        record = filename_item.data(Qt.UserRole)
        if not record:
            return
        self.metadata_filename.setText(f"Filename: {record.get('filename', '-')}")
        self.metadata_path.setText(f"Path: {record.get('path', '-')}")
        self.metadata_size.setText(f"Size: {record.get('size', 0)}")
        self.metadata_sha256.setText(f"SHA256: {record.get('sha256', '-')}")
        self.metadata_md5.setText(f"MD5: {record.get('md5', '-')}")
        self.metadata_created.setText(f"Created: {record.get('created_time', '-')}")
        self.metadata_modified.setText(f"Modified: {record.get('modified_time', '-')}")
        self.metadata_bookmark.setText(f"Bookmarked: {'Yes' if record.get('bookmark_flag') else 'No'}")

        self.notes_text_edit.setPlainText(self._format_notes(record.get("id")))

        file_path = Path(record.get("path", "") or record.get("destination_path", ""))
        kind = detect_file_kind(file_path)
        self.preview_status.setText(f"Preview type: {kind}")

        if kind == "Image" and file_path.exists():
            pixmap = QPixmap(str(file_path))
            if not pixmap.isNull():
                self.preview_image_label.setPixmap(pixmap.scaled(640, 480, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.image_scroll.setVisible(True)
                self.preview_text_edit.setVisible(False)
                self.sqlite_table.setVisible(False)
                return

        if kind in {"Text", "Document"} and file_path.exists():
            try:
                text = file_path.read_text(encoding="utf-8", errors="ignore")
                if kind == "Text" and file_path.suffix.lower() == ".json":
                    text = format_json_text(text)
                self.preview_text_edit.setPlainText(text[:20000])
                self.preview_text_edit.setVisible(True)
                self.image_scroll.setVisible(False)
                self.sqlite_table.setVisible(False)
                return
            except Exception:
                self.preview_text_edit.setPlainText("Unable to read file contents.")
                self.preview_text_edit.setVisible(True)
                self.image_scroll.setVisible(False)
                self.sqlite_table.setVisible(False)
                return

        if kind == "Database" and file_path.exists():
            self._show_sqlite_database(file_path)
            return

        self.preview_text_edit.setPlainText("No preview available for this evidence item.")
        self.preview_text_edit.setVisible(True)
        self.image_scroll.setVisible(False)
        self.sqlite_table.setVisible(False)

    def _format_notes(self, evidence_id: Optional[int]) -> str:
        if evidence_id is None:
            return ""
        try:
            notes = self.note_repository.list_notes(evidence_id)
        except Exception:
            logger.exception("Failed to load notes for evidence_id=%s", evidence_id)
            return ""
        if not notes:
            return ""
        return "\n".join(f"[{note.get('created_at', '')}] {note.get('note_text', '')}" for note in notes)

    def _quote_identifier(self, value: str) -> str:
        return '"' + value.replace('"', '""') + '"'

    def _show_sqlite_database(self, path: Path) -> None:
        preview_text = self._preview_sqlite_database(path)
        self.preview_text_edit.setPlainText(preview_text)
        self.preview_text_edit.setVisible(True)
        self.image_scroll.setVisible(False)

        self.sqlite_table.setRowCount(0)
        self.sqlite_table.setColumnCount(0)
        try:
            with sqlite3.connect(path) as conn:
                tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
                if not tables:
                    self.sqlite_table.setVisible(False)
                    return

                table_name = tables[0][0]
                quoted_table = self._quote_identifier(table_name)
                columns = [row[1] for row in conn.execute(f"PRAGMA table_info({quoted_table})").fetchall()]
                preview_rows = conn.execute(f"SELECT * FROM {quoted_table} LIMIT 50").fetchall()

                self.sqlite_table.setColumnCount(len(columns))
                self.sqlite_table.setHorizontalHeaderLabels(columns)
                self.sqlite_table.setRowCount(len(preview_rows))
                for row_index, row in enumerate(preview_rows):
                    for column_index, value in enumerate(row):
                        self.sqlite_table.setItem(row_index, column_index, QTableWidgetItem(str(value)))
                self.sqlite_table.resizeColumnsToContents()
                self.sqlite_table.setVisible(True)
        except Exception:
            self.sqlite_table.setVisible(False)

    def _preview_sqlite_database(self, path: Path) -> str:
        try:
            with sqlite3.connect(path) as conn:
                tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
                if not tables:
                    return "No tables found in the database."

                lines = [f"Database: {path.name}", f"Tables: {len(tables)}", ""]
                for (table_name,) in tables:
                    quoted_table = self._quote_identifier(table_name)
                    row_count = conn.execute(f"SELECT COUNT(*) FROM {quoted_table}").fetchone()[0]
                    preview_rows = conn.execute(f"SELECT * FROM {quoted_table} LIMIT 3").fetchall()
                    lines.append(f"Table: {table_name}")
                    lines.append(f"Row Count: {row_count}")
                    if preview_rows:
                        lines.append("Preview:")
                        for row in preview_rows:
                            lines.append(str(row))
                    else:
                        lines.append("Preview: <empty>")
                    lines.append("")
                return "\n".join(lines)
        except Exception as exc:
            return f"Unable to inspect SQLite database: {exc}"

    def _format_timestamp(self, timestamp: float) -> str:
        return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")


def main() -> None:
    app = QApplication(sys.argv)
    window = EvidenceViewer(case_number="CASE-1", device_uid="DEVICE-1")
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
