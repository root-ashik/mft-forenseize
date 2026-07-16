"""Virtual evidence table for large result sets."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QSize, Signal, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHeaderView, QTableView

from ui.evidence_viewer.constants import CHUNK_SIZE, TABLE_COLUMNS, THUMBNAIL_SIZE
from ui.evidence_viewer.query_builder import (
    classify_evidence_category,
    format_file_size,
    format_status_text,
    infer_parser_ready,
    resolve_application_label,
    resolve_evidence_file_path,
    short_hash,
)
from ui.evidence_viewer.thumbnail_cache import ThumbnailCache
from core.utils.logger import get_logger

logger = get_logger(__name__)


class EvidenceTableModel(QAbstractTableModel):
    """Virtual model — row count equals filtered IDs; rows fetched in chunks."""

    def __init__(self, repository: Any, thumbnail_cache: ThumbnailCache, parent=None, *, device_root: Optional[Path] = None) -> None:
        super().__init__(parent)
        self.repository = repository
        self.thumbnail_cache = thumbnail_cache
        self._device_root = device_root
        self._ids: List[int] = []
        self._rows: Dict[int, Dict[str, Any]] = {}
        self._loading_chunks: set[int] = set()

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(TABLE_COLUMNS)

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._ids)

    def headerData(self, section: int, orientation: Qt.Orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole or orientation != Qt.Horizontal:
            return None
        return TABLE_COLUMNS[section][1]

    def set_evidence_ids(self, evidence_ids: List[int]) -> None:
        self.beginResetModel()
        self._ids = list(evidence_ids)
        self._rows.clear()
        self._loading_chunks.clear()
        self.endResetModel()
        if self._ids:
            self.prefetch_range(0, min(CHUNK_SIZE, len(self._ids)))

    def evidence_id_at(self, row: int) -> Optional[int]:
        if 0 <= row < len(self._ids):
            return self._ids[row]
        return None

    def record_at(self, row: int) -> Optional[Dict[str, Any]]:
        evidence_id = self.evidence_id_at(row)
        if evidence_id is None:
            return None
        return self._rows.get(evidence_id)

    def all_loaded_records(self) -> List[Dict[str, Any]]:
        return [self._rows[eid] for eid in self._ids if eid in self._rows]

    def prefetch_range(self, start_row: int, end_row: int) -> None:
        if not self._ids:
            return
        start_row = max(0, start_row)
        end_row = min(len(self._ids), end_row)
        chunk_start = (start_row // CHUNK_SIZE) * CHUNK_SIZE
        while chunk_start < end_row:
            self._ensure_chunk(chunk_start)
            chunk_start += CHUNK_SIZE

    def _ensure_chunk(self, chunk_start: int) -> None:
        if chunk_start in self._loading_chunks:
            return
        chunk_ids = self._ids[chunk_start : chunk_start + CHUNK_SIZE]
        missing = [eid for eid in chunk_ids if eid not in self._rows]
        if not missing:
            return
        self._loading_chunks.add(chunk_start)
        QTimer.singleShot(0, lambda: self._load_chunk(chunk_start, chunk_ids, missing))

    def _load_chunk(self, chunk_start: int, chunk_ids: List[int], missing: List[int]) -> None:
        try:
            rows = self.repository.find_many_by_ids(missing)
            if not rows:
                return
            top_left = self.index(chunk_start, 0)
            bottom_right = self.index(
                min(chunk_start + len(chunk_ids) - 1, len(self._ids) - 1),
                self.columnCount() - 1,
            )
            self._rows.update(rows)
            self.dataChanged.emit(top_left, bottom_right)
            for record in rows.values():
                path = str(resolve_evidence_file_path(record, device_root=self._device_root))
                self.thumbnail_cache.request(int(record["id"]), path, record.get("sha256", ""))
        except Exception as exc:
            logger.exception("Evidence chunk load failed for chunk %s: %s", chunk_start, exc)
        finally:
            self._loading_chunks.discard(chunk_start)

    def update_thumbnail(self, evidence_id: int, icon: QIcon) -> None:
        try:
            row = self._ids.index(evidence_id)
        except ValueError:
            return
        self._rows.setdefault(evidence_id, self.repository.find_by_id(evidence_id) or {})
        self._rows[evidence_id]["_thumbnail_icon"] = icon
        index = self.index(row, 0)
        self.dataChanged.emit(index, index, [Qt.DecorationRole])

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        col_key = TABLE_COLUMNS[index.column()][0]
        evidence_id = self.evidence_id_at(row)
        if evidence_id is None:
            return None

        if evidence_id not in self._rows:
            self._ensure_chunk((row // CHUNK_SIZE) * CHUNK_SIZE)

        record = self._rows.get(evidence_id)
        if record is None:
            if role == Qt.DisplayRole and col_key != "thumbnail":
                return "…"
            return None

        if role == Qt.DecorationRole and col_key == "thumbnail":
            icon = record.get("_thumbnail_icon") or self.thumbnail_cache.get_icon(evidence_id)
            return icon

        if role != Qt.DisplayRole:
            if role == Qt.UserRole and col_key == "filename":
                return record
            return None

        if col_key == "thumbnail":
            return ""
        if col_key == "filename":
            return record.get("filename", "")
        if col_key == "application":
            category = record.get("category") or classify_evidence_category(record.get("path", ""), record.get("extension", ""))
            return resolve_application_label(category)
        if col_key == "category":
            return record.get("category") or classify_evidence_category(record.get("path", ""), record.get("extension", ""))
        if col_key == "size":
            return format_file_size(int(record.get("size", 0) or 0))
        if col_key == "created":
            return str(record.get("created_time", "") or "")
        if col_key == "modified":
            return str(record.get("modified_time", "") or "")
        if col_key == "evidence_id":
            return str(record.get("id", ""))
        if col_key == "sha256":
            return short_hash(record.get("sha256", ""))
        if col_key == "status":
            return format_status_text(record)
        if col_key == "parser_ready":
            return "Yes" if infer_parser_ready(record) else "No"
        return ""


class EvidenceTableView(QTableView):
    """Center pane evidence table with virtual scrolling."""

    selection_changed = Signal(dict)
    open_requested = Signal(dict)

    def __init__(self, repository: Any, thumbnail_cache: ThumbnailCache, parent=None, *, device_root: Optional[Path] = None) -> None:
        super().__init__(parent)
        self._model = EvidenceTableModel(repository, thumbnail_cache, self, device_root=device_root)
        self.setModel(self._model)
        self.setSelectionBehavior(QTableView.SelectRows)
        self.setSelectionMode(QTableView.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setSortingEnabled(False)
        self.setWordWrap(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setIconSize(QSize(THUMBNAIL_SIZE, THUMBNAIL_SIZE))
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(52)
        header = self.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionsMovable(True)
        self.setColumnWidth(0, 56)
        self.setColumnWidth(1, 220)
        self.selectionModel().selectionChanged.connect(self._on_selection)
        self.doubleClicked.connect(self._on_double_click)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

    @property
    def evidence_model(self) -> EvidenceTableModel:
        return self._model

    def set_device_root(self, device_root: Optional[Path]) -> None:
        self._model._device_root = device_root

    def set_evidence_ids(self, evidence_ids: List[int]) -> None:
        self._model.set_evidence_ids(evidence_ids)

    def _on_scroll(self, value: int) -> None:
        if not self._model.rowCount():
            return
        row_height = max(1, self.verticalHeader().defaultSectionSize())
        first = self.rowAt(0)
        if first < 0:
            first = value // row_height
        visible = self.viewport().height() // row_height + 2
        self._model.prefetch_range(max(0, first - 20), min(self._model.rowCount(), first + visible + 40))

    def _on_selection(self) -> None:
        indexes = self.selectionModel().selectedRows()
        if not indexes:
            return
        record = self._model.record_at(indexes[0].row())
        if record:
            self.selection_changed.emit(record)

    def _on_double_click(self, index: QModelIndex) -> None:
        record = self._model.record_at(index.row())
        if record:
            self.open_requested.emit(record)

    def selected_records(self) -> List[Dict[str, Any]]:
        rows = sorted({index.row() for index in self.selectionModel().selectedRows()})
        return [record for row in rows if (record := self._model.record_at(row))]
