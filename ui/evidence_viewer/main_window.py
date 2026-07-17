"""Evidence Viewer main window — three-pane professional layout."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.evidence.legacy_migration import migrate_legacy_evidence_index
from core.evidence.manager import EvidenceManager
from core.reporting.case_export import CaseExportService
from core.reporting.evidence_export import export_artifact_file
from core.utils.logger import get_logger
from database.case_manager import get_device_record, load_case
from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.bookmark_repository import BookmarkRepository
from database.repositories.note_repository import NoteRepository
from ui.branding import window_title
from ui.evidence_viewer.artifact_sidebar import ArtifactSidebar
from ui.evidence_viewer.source_browser import SourceBrowser
from ui.evidence_viewer.stats_dashboard import StatsDashboard
from ui.evidence_viewer.constants import DEBOUNCE_MS
from ui.evidence_viewer.evidence_table import EvidenceTableView
from ui.evidence_viewer.filter_toolbar import FilterToolbar
from ui.evidence_viewer.preview_panel import PreviewPanel
from ui.evidence_viewer.query_builder import build_evidence_query_kwargs, resolve_evidence_file_path, resolve_sort_order_by
from ui.evidence_viewer.status_bar import EvidenceStatusBar
from ui.evidence_viewer.thumbnail_cache import ThumbnailCache
from ui.evidence_viewer.workers import EvidenceQueryWorker
from ui.evidence_export_dialog import EvidenceExportDialog

logger = get_logger(__name__)


def _status_chip(initial_text: str = "Unknown"):
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

    chip = QWidget()
    layout = QHBoxLayout(chip)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    dot = QLabel(chip)
    dot.setObjectName("status-dot")
    dot.setProperty("status", "idle")
    text = QLabel(initial_text, chip)
    text.setObjectName("info-value")
    layout.addWidget(dot)
    layout.addWidget(text)
    layout.addStretch()
    return chip, dot, text


class EvidenceViewer(QMainWindow):
    """Three-pane evidence browser optimized for large cases."""

    start_acquisition_requested = Signal()
    open_fullscreen_requested = Signal(dict, object)

    def __init__(
        self,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
        db_path: Optional[str] = None,
        focus_evidence_id: Optional[int] = None,
        *,
        embedded: bool = False,
    ):
        super().__init__()
        self.case_number = case_number
        self.device_uid = device_uid
        self._db_path = db_path
        self._pending_focus_evidence_id = focus_evidence_id
        self._embedded = embedded
        self._hide_category_nav = False

        self.evidence_manager = EvidenceManager(db_path)
        self.evidence_repository = self.evidence_manager.repository
        self.bookmark_repository = BookmarkRepository(db_path)
        self.note_repository = NoteRepository(db_path)
        self.acquisition_repository = AcquisitionRepository(db_path)

        self.total_evidence_count = 0
        self.filtered_total_count = 0
        self.filtered_ids: List[int] = []
        self.filtered_stats: Dict[str, Any] = {}
        self.selected_scope: Dict[str, Any] = {"scope": "all"}
        self.acquisition_status = "pending"
        self.last_acquired_at: Optional[datetime] = None

        cache_root = self._thumbnail_cache_root()
        self.thumbnail_cache = ThumbnailCache(cache_root)
        self.thumbnail_cache.subscribe(self._on_thumbnail_ready)

        self._filter_debounce = QTimer(self)
        self._filter_debounce.setSingleShot(True)
        self._filter_debounce.setInterval(DEBOUNCE_MS)
        self._filter_debounce.timeout.connect(self._apply_filter_now)

        self._query_thread: Optional[QThread] = None
        self._query_worker: Optional[EvidenceQueryWorker] = None
        self._conversation_viewer = None

        self._build_ui()
        self._load_data()

    def reload_evidence(self) -> None:
        """Reload evidence database state without restarting the application."""
        self._load_data()

    def set_workspace_mode(self, *, hide_category_nav: bool = False, hide_stats: bool = False) -> None:
        """Tune layout when embedded in the main investigation workspace."""
        self._hide_category_nav = hide_category_nav
        if hasattr(self, "category_panel"):
            self.category_panel.setVisible(not hide_category_nav)
        if hasattr(self, "stats_dashboard"):
            self.stats_dashboard.setVisible(not hide_stats)

    def detach_workspace_widget(self) -> tuple[QWidget, QWidget]:
        """Return (central, status_bar) for embedding in Dashboard workspace."""
        central = self.takeCentralWidget()
        status = self.statusBar()
        status.setParent(None)
        return central, status

    def _thumbnail_cache_root(self) -> Path:
        if self.case_number:
            return Path(__file__).resolve().parents[2] / "cases" / self.case_number / ".thumbnails"
        return Path(__file__).resolve().parents[2] / "cases" / ".thumbnails"

    def _build_ui(self) -> None:
        self.setWindowTitle(window_title("Evidence Explorer"))
        self.resize(1400, 820)
        self.setMinimumSize(1100, 680)

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 4)
        root.setSpacing(6)

        root.addWidget(self._build_compact_header())

        self.content_stack = QStackedWidget(self)
        self.content_stack.addWidget(self._build_empty_state())
        self.content_stack.addWidget(self._build_workspace())
        root.addWidget(self.content_stack, stretch=1)

        self.status_bar = EvidenceStatusBar(self)
        self.setStatusBar(self.status_bar)

    def _build_compact_header(self) -> QFrame:
        header = QFrame(self)
        header.setObjectName("card")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(12, 8, 12, 8)

        title_block = QVBoxLayout()
        title = QLabel("Evidence Explorer")
        title.setObjectName("page-title")
        subtitle = QLabel("Artifact-centric forensic investigation workspace")
        subtitle.setObjectName("subtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        layout.addLayout(title_block)

        info = QGridLayout()
        self.header_case_number_value = QLabel("-")
        self.header_investigator_value = QLabel("-")
        self.header_device_value = QLabel("-")
        self.header_device_value.setWordWrap(True)
        status_chip, self.header_status_dot, self.header_status_text = _status_chip("Unknown")
        for col, (label_text, value) in enumerate(
            [
                ("Case", self.header_case_number_value),
                ("Investigator", self.header_investigator_value),
                ("Device", self.header_device_value),
                ("Acquisition", status_chip),
            ]
        ):
            label = QLabel(label_text)
            label.setObjectName("info-label")
            info.addWidget(label, 0, col)
            info.addWidget(value, 1, col)
        layout.addLayout(info, stretch=1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self._load_data)
        self.conversations_btn = QPushButton("Conversations")
        self.conversations_btn.clicked.connect(self._open_conversations)
        self.whatsapp_key_btn = QPushButton("WhatsApp Key")
        self.whatsapp_key_btn.clicked.connect(self._enter_whatsapp_key)
        layout.addWidget(self.whatsapp_key_btn)
        layout.addWidget(self.conversations_btn)
        layout.addWidget(self.refresh_btn)
        return header

    def _build_empty_state(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.addStretch()
        card = QFrame(page)
        card.setObjectName("card")
        card.setMaximumWidth(480)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 24, 24, 24)
        title = QLabel("No Evidence Acquired Yet")
        title.setObjectName("section-title")
        title.setAlignment(Qt.AlignCenter)
        message = QLabel(
            "Connect a device and run an acquisition to populate the evidence viewer."
        )
        message.setObjectName("muted")
        message.setWordWrap(True)
        message.setAlignment(Qt.AlignCenter)
        start_btn = QPushButton("Start Acquisition")
        start_btn.setObjectName("action-btn")
        start_btn.clicked.connect(self.start_acquisition_requested.emit)
        card_layout.addWidget(title)
        card_layout.addWidget(message)
        card_layout.addWidget(start_btn, alignment=Qt.AlignCenter)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(card)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()
        return page

    def _build_workspace(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.stats_dashboard = StatsDashboard(page)
        self.stats_dashboard.category_selected.connect(self._on_dashboard_card_selected)
        layout.addWidget(self.stats_dashboard)

        self.filter_toolbar = FilterToolbar(page)
        self.filter_toolbar.set_change_handler(self._schedule_filter)
        self.filter_toolbar.set_export_handler(self._export_current_view)
        layout.addWidget(self.filter_toolbar)

        splitter = QSplitter(Qt.Horizontal, page)
        splitter.setHandleWidth(6)
        splitter.setChildrenCollapsible(False)
        self.category_panel = ArtifactSidebar(page)
        self.category_panel.category_changed.connect(self._on_scope_changed)
        splitter.addWidget(self.category_panel)

        center_panel = QWidget(page)
        center_layout = QVBoxLayout(center_panel)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(4)
        self.source_browser = SourceBrowser(center_panel)
        self.source_browser.source_selected.connect(self._on_source_selected)
        self.source_browser.show_all_requested.connect(self._on_show_all_sources)
        center_layout.addWidget(self.source_browser)
        self.evidence_table = EvidenceTableView(
            self.evidence_repository,
            self.thumbnail_cache,
            center_panel,
            device_root=self._device_root(),
        )
        self.evidence_table.selection_changed.connect(self._on_record_selected)
        self.evidence_table.open_requested.connect(self._on_record_open)
        center_layout.addWidget(self.evidence_table, stretch=1)
        splitter.addWidget(center_panel)

        self.preview_panel = PreviewPanel(page)
        self.preview_panel.set_device_root(self._device_root())
        self.preview_panel.set_action_handlers(
            bookmark_handler=self._toggle_bookmark,
            export_handler=self._export_single_record,
            open_folder_handler=self._open_record_folder,
        )
        splitter.addWidget(self.preview_panel)

        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 7)
        splitter.setStretchFactor(2, 3)
        splitter.setSizes([200, 760, 340])
        layout.addWidget(splitter, stretch=1)
        return page

    # -- data lifecycle -----------------------------------------------------

    def _cases_root(self) -> Path:
        return Path(__file__).resolve().parents[2] / "cases"

    def _case_root(self) -> Optional[Path]:
        if not self.case_number:
            return None
        return self._cases_root() / self.case_number

    def _device_root(self) -> Optional[Path]:
        if not self.case_number or not self.device_uid:
            return None
        root = self._cases_root() / self.case_number / "devices" / self.device_uid
        return root if root.exists() else None

    def _run_legacy_migration_if_needed(self) -> None:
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
            if device_root.exists():
                try:
                    migrate_legacy_evidence_index(
                        self.case_number, candidate_device_uid, device_root, db_path=self._db_path
                    )
                except Exception:
                    logger.exception("Legacy evidence migration failed for device %s", candidate_device_uid)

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
        device_root = self._device_root()
        self.preview_panel.set_device_root(device_root)
        self.evidence_table.set_device_root(device_root)

        if self.total_evidence_count:
            self.content_stack.setCurrentIndex(1)
            self.selected_scope = {"scope": "all"}
            self._refresh_tree()
            extensions = self.evidence_repository.list_distinct_extensions(
                case_number=self.case_number, device_uid=self.device_uid
            )
            self.filter_toolbar.set_extensions(extensions)
            self._apply_filter_now()
            self._apply_pending_focus()
        else:
            self.content_stack.setCurrentIndex(0)

    def _category_counts_with_flags(self) -> Dict[str, int]:
        counts = dict(
            self.evidence_repository.count_by_category(
                case_number=self.case_number,
                device_uid=self.device_uid,
            )
        )
        counts["_deleted_flag_count"] = self.evidence_repository.count(
            case_number=self.case_number,
            device_uid=self.device_uid,
            deleted_flag=True,
        )
        counts["_recovered_flag_count"] = self.evidence_repository.count(
            case_number=self.case_number,
            device_uid=self.device_uid,
            recovered_flag=True,
        )
        counts["_deleted_or_recovered_count"] = self.evidence_repository.count(
            case_number=self.case_number,
            device_uid=self.device_uid,
            deleted_or_recovered=True,
        )
        from ui.evidence_viewer.artifact_categories import deleted_type_extension_groups

        for key, extensions in deleted_type_extension_groups().items():
            counts[f"_deleted_{key}_count"] = self.evidence_repository.count(
                case_number=self.case_number,
                device_uid=self.device_uid,
                deleted_or_recovered=True,
                extension_in=list(extensions),
            )
        return counts

    def _refresh_tree(self) -> None:
        category_counts = self._category_counts_with_flags()
        bookmarked_count = self.evidence_repository.count(
            case_number=self.case_number, device_uid=self.device_uid, bookmark_flag=True
        )
        deleted_count = self.evidence_repository.count(
            case_number=self.case_number, device_uid=self.device_uid, deleted_flag=True
        )
        recovered_count = self.evidence_repository.count(
            case_number=self.case_number, device_uid=self.device_uid, recovered_flag=True
        )
        timeline_count = self.evidence_repository.count(
            case_number=self.case_number, device_uid=self.device_uid, timeline_linked=True
        )
        self.category_panel.rebuild(
            category_counts=category_counts,
            total_count=self.total_evidence_count,
            bookmarked_count=bookmarked_count,
            deleted_count=deleted_count,
            recovered_count=recovered_count,
            timeline_count=timeline_count,
        )
        self.stats_dashboard.rebuild(
            category_counts=category_counts,
            total_count=self.total_evidence_count,
            bookmarked_count=bookmarked_count,
            deleted_count=deleted_count,
            recovered_count=recovered_count,
        )
        artifact_key = (self.selected_scope or {}).get("artifact_category", "all")
        self.stats_dashboard.highlight(artifact_key if artifact_key != "all" else None)
        self.source_browser.rebuild(artifact_key, category_counts=category_counts)

    def _current_query(self) -> tuple[Dict[str, Any], str]:
        state = dict(self.filter_toolbar.filter_state())
        sort_field = state.pop("sort_field")
        sort_order = state.pop("sort_order")
        kwargs = build_evidence_query_kwargs(scope=self.selected_scope, **state)
        order_by = resolve_sort_order_by(sort_field, sort_order)
        return kwargs, order_by

    def _schedule_filter(self) -> None:
        self._filter_debounce.start()

    def _apply_filter_now(self) -> None:
        if not self.case_number or not self.total_evidence_count:
            self.filtered_ids = []
            self.filtered_total_count = 0
            self.evidence_table.set_evidence_ids([])
            self._update_status_bar(selected_count=0)
            return

        if self._query_thread is not None and self._query_thread.isRunning():
            return

        query_kwargs, order_by = self._current_query()
        self._query_thread = QThread(self)
        self._query_worker = EvidenceQueryWorker(
            self.evidence_repository,
            case_number=self.case_number,
            device_uid=self.device_uid,
            query_kwargs=query_kwargs,
            order_by=order_by,
        )
        self._query_worker.moveToThread(self._query_thread)
        self._query_thread.started.connect(self._query_worker.run)
        self._query_worker.finished.connect(self._on_query_finished)
        self._query_worker.failed.connect(self._on_query_failed)
        self._query_worker.finished.connect(self._query_thread.quit)
        self._query_worker.failed.connect(self._query_thread.quit)
        self._query_thread.finished.connect(self._cleanup_query_thread)
        self._query_thread.start()

    def _on_query_finished(self, ids: List[int], total: int, stats: Dict[str, Any]) -> None:
        self.filtered_ids = ids
        self.filtered_total_count = total
        self.filtered_stats = stats
        self.thumbnail_cache.clear()
        self.evidence_table.set_evidence_ids(ids)
        self._update_status_bar(selected_count=len(self.evidence_table.selected_records()))
        scope = self.selected_scope or {}
        if total == 0 and scope.get("category_in"):
            categories = scope.get("category_in") or []
            if any("Chats" in category for category in categories):
                self.preview_panel.show_info_message(
                    "No WhatsApp chat data was acquired for this device.\n\n"
                    "For Option A (local backup) on a non-root device:\n"
                    "1. WhatsApp → Settings → Chats → Chat backup → Back Up\n"
                    "2. Save the 64-character E2E backup key from WhatsApp settings\n"
                    "3. Re-run acquisition, then open Conversations and enter the key\n\n"
                    "MFT-Pro will decrypt the backup and load all chats. Root is not required."
                )

    def _enter_whatsapp_key(self) -> None:
        from ui.whatsapp_backup_prepare import prompt_whatsapp_backup_key, save_hex_key, device_root_from_evidence, evidence_root_for_device
        from ui.whatsapp_prepare_worker import run_whatsapp_prepare_async
        from ui.widget_guard import WidgetGuard

        if not self.case_number:
            QMessageBox.warning(self, "WhatsApp Key", "No case is loaded.")
            return

        evidence_root = evidence_root_for_device(self.case_number, self.device_uid or "")
        if evidence_root is None:
            QMessageBox.warning(self, "WhatsApp Key", "Evidence folder not found for this device.")
            return

        hex_key = prompt_whatsapp_backup_key(self)
        if not hex_key:
            return

        save_hex_key(device_root_from_evidence(evidence_root), hex_key)
        guard = WidgetGuard(self.conversations_btn, self.whatsapp_key_btn)
        guard.__enter__()

        def _on_done(ready: bool, message: str) -> None:
            guard.restore()
            if not ready:
                return
            if ready and not message:
                QMessageBox.information(
                    self,
                    "WhatsApp Backup",
                    "Backup key saved and chats prepared.\n\nClick Conversations to view chats.",
                )

        run_whatsapp_prepare_async(
            self,
            case_number=self.case_number,
            device_uid=self.device_uid or "",
            db_path=self._db_path,
            on_complete=_on_done,
            progress_title="WhatsApp Backup",
            force_parse=True,
        )

    def _open_conversations(self) -> None:
        from ui.whatsapp_prepare_worker import run_whatsapp_prepare_async
        from ui.widget_guard import WidgetGuard

        if not self.case_number:
            QMessageBox.warning(self, "Conversations", "No case is loaded.")
            return

        guard = WidgetGuard(self.conversations_btn, self.whatsapp_key_btn)
        guard.__enter__()

        def _on_prepared(ready: bool, message: str) -> None:
            guard.restore()
            if not ready:
                return
            self._show_conversation_viewer()

        if not run_whatsapp_prepare_async(
            self,
            case_number=self.case_number,
            device_uid=self.device_uid or "",
            db_path=self._db_path,
            on_complete=_on_prepared,
            progress_title="Loading Conversations",
        ):
            guard.restore()

    def _show_conversation_viewer(self) -> None:
        from ui.conversation_viewer import ConversationViewer

        if self._conversation_viewer is not None and self._conversation_viewer.isVisible():
            self._conversation_viewer.raise_()
            self._conversation_viewer.activateWindow()
            return
        self._conversation_viewer = ConversationViewer(
            case_number=self.case_number,
            device_uid=self.device_uid,
            db_path=self._db_path,
        )
        self._conversation_viewer.show()
        self._conversation_viewer.raise_()
        self._conversation_viewer.activateWindow()

    def _on_query_failed(self, message: str) -> None:
        QMessageBox.warning(self, "Evidence Query Failed", message)

    def _cleanup_query_thread(self) -> None:
        self._query_thread = None
        self._query_worker = None

    def _on_scope_changed(self, scope: Dict[str, Any]) -> None:
        self.selected_scope = scope
        category_counts = self._category_counts_with_flags()
        artifact_key = scope.get("artifact_category", "all")
        self.stats_dashboard.highlight(artifact_key if artifact_key != "all" else None)
        self.source_browser.rebuild(artifact_key, category_counts=category_counts)
        self.source_browser.clear_selection()
        self._schedule_filter()

    def focus_investigation(self, category_key: str, source_key: Optional[str] = None) -> None:
        """Jump to an artifact category (and optional source) from the main app sidebar."""
        from ui.evidence_viewer.artifact_categories import scope_for_investigation_category, scope_for_source

        if category_key == "deleted":
            self.filter_toolbar.reset_filters()

        category_counts = self._category_counts_with_flags()
        if source_key:
            self.selected_scope = scope_for_source(category_key, source_key)
        else:
            self.selected_scope = scope_for_investigation_category(category_key)

        if category_key in getattr(self.category_panel, "_buttons", {}):
            self.category_panel._active_key = category_key
            for key, button in self.category_panel._buttons.items():
                button.setChecked(key == category_key)

        self.stats_dashboard.highlight(category_key if category_key != "all" else None)
        self.source_browser.rebuild(category_key, category_counts=category_counts)
        if source_key:
            if not self.source_browser.select_source(source_key):
                self.source_browser.clear_selection()
        else:
            self.source_browser.clear_selection()
        self._schedule_filter()

    def _on_dashboard_card_selected(self, card_key: str) -> None:
        self.category_panel.set_active(card_key)

    def _on_source_selected(self, scope: Dict[str, Any]) -> None:
        self.selected_scope = scope
        self._schedule_filter()

    def _on_show_all_sources(self) -> None:
        from ui.evidence_viewer.artifact_categories import scope_for_investigation_category

        artifact_key = (self.selected_scope or {}).get("artifact_category", "all")
        self.selected_scope = scope_for_investigation_category(artifact_key)
        self.source_browser.clear_selection()
        self._schedule_filter()

    def _on_thumbnail_ready(self, evidence_id: int, icon) -> None:
        self.evidence_table.evidence_model.update_thumbnail(evidence_id, icon)

    def _on_record_selected(self, record: Dict[str, Any]) -> None:
        neighbors = self.evidence_table.evidence_model.all_loaded_records()
        self.preview_panel.show_record(record, image_neighbors=neighbors)
        self._update_status_bar(selected_count=len(self.evidence_table.selected_records()))

    def _on_record_open(self, record: Dict[str, Any]) -> None:
        neighbors = self.evidence_table.evidence_model.all_loaded_records()
        self.preview_panel.show_record(record, image_neighbors=neighbors)
        self.open_fullscreen_requested.emit(record, neighbors)

    def _toggle_bookmark(self, record: Dict[str, Any]) -> None:
        evidence_id = int(record.get("id") or 0)
        if not evidence_id:
            return
        currently = bool(record.get("bookmark_flag"))
        self.bookmark_repository.bookmark(evidence_id, flag=not currently)
        updated = self.evidence_repository.find_by_id(evidence_id)
        if updated:
            self.preview_panel.show_record(updated, image_neighbors=self.evidence_table.evidence_model.all_loaded_records())
        self._refresh_tree()
        self._schedule_filter()

    def _export_single_record(self, record: Dict[str, Any]) -> None:
        self._open_export_dialog(default_scope=EvidenceExportDialog.SCOPE_SELECTED, selected_record=record)

    def _open_export_dialog(
        self,
        *,
        default_scope: str = EvidenceExportDialog.SCOPE_CURRENT_VIEW,
        selected_record: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not self.case_number:
            QMessageBox.warning(self, "Export", "No case is loaded.")
            return

        selected = selected_record or (self.evidence_table.selected_records()[:1] or [None])[0]
        scopes = [EvidenceExportDialog.SCOPE_CURRENT_VIEW, EvidenceExportDialog.SCOPE_ENTIRE_CASE]
        if selected:
            scopes.insert(0, EvidenceExportDialog.SCOPE_SELECTED)
            if default_scope not in scopes:
                default_scope = EvidenceExportDialog.SCOPE_SELECTED

        dialog = EvidenceExportDialog(
            available_scopes=scopes,
            default_scope=default_scope,
            title="Export Evidence",
            parent=self,
        )
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        self._perform_export(
            scope=dialog.selected_scope(),
            fmt=dialog.selected_format(),
            selected_record=selected if dialog.selected_scope() == EvidenceExportDialog.SCOPE_SELECTED else None,
        )

    def _perform_export(
        self,
        *,
        scope: str,
        fmt: str,
        selected_record: Optional[Dict[str, Any]] = None,
    ) -> None:
        fmt = (fmt or "csv").lower()
        default_name = f"{self.case_number}_export"
        if scope == EvidenceExportDialog.SCOPE_SELECTED and selected_record:
            default_name = selected_record.get("filename") or default_name

        if fmt == "raw":
            if not selected_record:
                QMessageBox.warning(self, "Export", "Select a file to export the original artifact.")
                return
            path, _ = QFileDialog.getSaveFileName(self, "Export Original File", default_name)
            if not path:
                return
            try:
                export_artifact_file(selected_record, Path(path), device_root=self._device_root())
            except Exception as exc:
                QMessageBox.warning(self, "Export Failed", str(exc))
                return
            QMessageBox.information(self, "Export", f"Exported original file to:\n{path}")
            return

        filter_map = {
            "csv": "CSV Files (*.csv)",
            "excel": "Excel Files (*.xlsx)",
            "pdf": "PDF Files (*.pdf)",
        }
        if fmt not in filter_map:
            QMessageBox.warning(self, "Export", f"Unsupported format: {fmt}")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Evidence", f"{default_name}.{fmt if fmt != 'excel' else 'xlsx'}", filter_map[fmt])
        if not path:
            return

        service = CaseExportService()
        try:
            if scope == EvidenceExportDialog.SCOPE_SELECTED:
                if not selected_record:
                    QMessageBox.warning(self, "Export", "Select a file to export.")
                    return
                evidence_id = int(selected_record.get("id") or 0)
                count = service.export(
                    self.case_number,
                    Path(path),
                    fmt,
                    device_uid=self.device_uid,
                    evidence_ids=[evidence_id] if evidence_id else None,
                    title=f"Evidence Export — {selected_record.get('filename') or evidence_id}",
                )
            elif scope == EvidenceExportDialog.SCOPE_ENTIRE_CASE:
                count = service.export(
                    self.case_number,
                    Path(path),
                    fmt,
                    device_uid=None,
                    title=f"Case Export — {self.case_number}",
                )
            else:
                if not self.filtered_ids:
                    QMessageBox.information(self, "Export", "No evidence rows to export.")
                    return
                count = service.export(
                    self.case_number,
                    Path(path),
                    fmt,
                    device_uid=self.device_uid,
                    evidence_ids=self.filtered_ids[:5000],
                    title=f"Filtered Evidence — {self.case_number}",
                )
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))
            return
        QMessageBox.information(self, "Export", f"Exported {count:,} record(s) to:\n{path}")

    def _export_current_view(self) -> None:
        self._open_export_dialog(default_scope=EvidenceExportDialog.SCOPE_CURRENT_VIEW)

    def _open_record_folder(self, record: Dict[str, Any]) -> None:
        import os
        import subprocess
        import sys

        source = resolve_evidence_file_path(record, device_root=self._device_root())
        folder = source.parent if source.is_file() else None
        if folder is None or not folder.exists():
            QMessageBox.warning(self, "Open Folder", "File location is not available.")
            return
        if sys.platform.startswith("win"):
            os.startfile(folder)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(folder)], check=False)
        else:
            subprocess.run(["xdg-open", str(folder)], check=False)

    def _update_status_bar(self, *, selected_count: int) -> None:
        self.status_bar.update_stats(
            selected_count=selected_count,
            displayed_count=len(self.filtered_ids),
            filtered_count=self.filtered_total_count,
            stats=self.filtered_stats,
        )

    def _apply_pending_focus(self) -> None:
        evidence_id = self._pending_focus_evidence_id
        if evidence_id is None:
            return
        self._pending_focus_evidence_id = None
        record = self.evidence_repository.find_by_id(evidence_id)
        if not record or not record.get("sha256"):
            return
        self.selected_scope = {"scope": "all"}
        self.filter_toolbar.hash_box.setText(record["sha256"])
        self._apply_filter_now()

    # -- header / acquisition status ----------------------------------------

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
                status_text += f" · {self.last_acquired_at.strftime('%Y-%m-%d %H:%M')}"
            self.header_status_dot.setProperty("status", "ok")
            self.header_status_text.setText(status_text)
        else:
            self.header_status_dot.setProperty("status", "warning")
            self.header_status_text.setText("Pending")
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


def main() -> None:
    app = QApplication(sys.argv)
    viewer = EvidenceViewer(case_number="DEMO-CASE")
    viewer.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
