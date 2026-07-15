"""Evidence preview panel — image, video, audio, sqlite, json, text."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QTransform
from PySide6.QtWidgets import (
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.evidence.classifier import EvidenceClassifier
from ui.evidence_viewer.query_builder import detect_file_kind, format_file_size, format_json_text


class ImagePreviewWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._records: List[Dict[str, Any]] = []
        self._index = 0
        self._scale = 1.0
        self._rotation = 0
        self._original: Optional[QPixmap] = None

        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.fit_btn = QPushButton("Fit")
        self.original_btn = QPushButton("100%")
        self.zoom_in_btn = QPushButton("+")
        self.zoom_out_btn = QPushButton("−")
        self.rotate_btn = QPushButton("Rotate")
        self.prev_btn = QPushButton("Previous")
        self.next_btn = QPushButton("Next")
        self.fullscreen_btn = QPushButton("Full Screen")
        for btn in [self.fit_btn, self.original_btn, self.zoom_in_btn, self.zoom_out_btn, self.rotate_btn, self.prev_btn, self.next_btn, self.fullscreen_btn]:
            toolbar.addWidget(btn)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.image_label = QLabel(alignment=Qt.AlignCenter)
        self.image_label.setObjectName("preview-surface")
        self.image_label.setMinimumSize(180, 140)
        self.scroll.setWidget(self.image_label)
        layout.addWidget(self.scroll, stretch=1)

        self.fit_btn.clicked.connect(self.fit_to_window)
        self.original_btn.clicked.connect(self.show_original)
        self.zoom_in_btn.clicked.connect(lambda: self._adjust_zoom(1.2))
        self.zoom_out_btn.clicked.connect(lambda: self._adjust_zoom(0.8))
        self.rotate_btn.clicked.connect(self.rotate)
        self.prev_btn.clicked.connect(lambda: self.step(-1))
        self.next_btn.clicked.connect(lambda: self.step(1))
        self.fullscreen_btn.clicked.connect(self._toggle_fullscreen)

    def set_navigation_records(self, records: List[Dict[str, Any]], current: Dict[str, Any]) -> None:
        self._records = [
            r
            for r in records
            if EvidenceClassifier.detect_file_kind(r.get("path", "")).lower() == "image"
        ]
        try:
            self._index = next(i for i, r in enumerate(self._records) if r.get("id") == current.get("id"))
        except StopIteration:
            self._index = 0

    def load(self, record: Dict[str, Any]) -> None:
        path = Path(record.get("destination_path") or record.get("path") or "")
        self._original = QPixmap(str(path)) if path.exists() else None
        self._scale = 1.0
        self._rotation = 0
        self._render()

    def _render(self) -> None:
        if self._original is None or self._original.isNull():
            self.image_label.setText("Image unavailable")
            self.image_label.setPixmap(QPixmap())
            return
        transform = QTransform().rotate(self._rotation)
        pixmap = self._original.transformed(transform, Qt.SmoothTransformation)
        if self.fit_btn.property("active"):
            viewport = self.scroll.viewport().size()
            pixmap = pixmap.scaled(viewport, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            target = max(1, int(max(pixmap.width(), pixmap.height()) * self._scale))
            pixmap = pixmap.scaled(target, target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.image_label.setPixmap(pixmap)

    def fit_to_window(self) -> None:
        self.fit_btn.setProperty("active", True)
        self._render()

    def show_original(self) -> None:
        self.fit_btn.setProperty("active", False)
        self._scale = 1.0
        self._render()

    def _adjust_zoom(self, factor: float) -> None:
        self.fit_btn.setProperty("active", False)
        self._scale = max(0.1, min(8.0, self._scale * factor))
        self._render()

    def rotate(self) -> None:
        self._rotation = (self._rotation + 90) % 360
        self._render()

    def step(self, delta: int) -> None:
        if not self._records:
            return
        self._index = (self._index + delta) % len(self._records)
        self.load(self._records[self._index])

    def _toggle_fullscreen(self) -> None:
        window = self.window()
        if window is None:
            return
        if window.isFullScreen():
            window.showNormal()
        else:
            window.showFullScreen()

    def wheelEvent(self, event) -> None:
        if event.angleDelta().y() > 0:
            self._adjust_zoom(1.1)
        else:
            self._adjust_zoom(0.9)
        event.accept()


class PreviewPanel(QFrame):
    """Right pane — metadata + content preview with adjustable split."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumWidth(260)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        title = QLabel("Evidence Preview")
        title.setObjectName("section-title")
        layout.addWidget(title)

        self.status_label = QLabel("Select an evidence item.")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("muted")
        layout.addWidget(self.status_label)

        meta_box = QGroupBox("Metadata")
        meta_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        meta_scroll = QScrollArea()
        meta_scroll.setWidgetResizable(True)
        meta_scroll.setFrameShape(QFrame.Shape.NoFrame)
        meta_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        meta_inner = QWidget()
        meta_layout = QVBoxLayout(meta_inner)
        meta_layout.setContentsMargins(0, 0, 0, 0)
        self.meta_labels = {
            key: QLabel(f"{key}: —")
            for key in ("Filename", "Application", "Category", "Size", "SHA256", "Status", "Parser Ready")
        }
        for label in self.meta_labels.values():
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            meta_layout.addWidget(label)
        meta_scroll.setWidget(meta_inner)
        meta_box_layout = QVBoxLayout(meta_box)
        meta_box_layout.setContentsMargins(8, 8, 8, 8)
        meta_box_layout.addWidget(meta_scroll)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.stack.setMinimumHeight(120)
        self.placeholder = QLabel("Preview not available for this file type.")
        self.placeholder.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.placeholder.setWordWrap(True)
        self.placeholder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.image_preview = ImagePreviewWidget()
        self.text_preview = QTextEdit()
        self.text_preview.setReadOnly(True)
        self.sqlite_table = QTableWidget()
        self.sqlite_table.setAlternatingRowColors(True)

        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.image_preview)
        self.stack.addWidget(self.text_preview)
        self.stack.addWidget(self.sqlite_table)

        self._preview_splitter = QSplitter(Qt.Orientation.Vertical)
        self._preview_splitter.setChildrenCollapsible(False)
        self._preview_splitter.setHandleWidth(6)
        self._preview_splitter.addWidget(meta_box)
        self._preview_splitter.addWidget(self.stack)
        self._preview_splitter.setStretchFactor(0, 0)
        self._preview_splitter.setStretchFactor(1, 1)
        self._preview_splitter.setSizes([240, 360])
        layout.addWidget(self._preview_splitter, stretch=1)

    def show_record(self, record: Dict[str, Any], *, image_neighbors: Optional[List[Dict[str, Any]]] = None) -> None:
        path = Path(record.get("destination_path") or record.get("path") or "")
        kind = detect_file_kind(path).lower()
        self.status_label.setText(path.name or "Unknown file")
        self._fill_metadata(record)

        if kind == "image" and path.exists():
            if image_neighbors:
                self.image_preview.set_navigation_records(image_neighbors, record)
            self.image_preview.load(record)
            self.stack.setCurrentWidget(self.image_preview)
            return

        if kind in {"text", "document"} and path.exists():
            text = self._read_text(path)
            self.text_preview.setPlainText(text)
            self.stack.setCurrentWidget(self.text_preview)
            return

        if kind == "database" and path.exists():
            self._show_sqlite(path)
            self.stack.setCurrentWidget(self.sqlite_table)
            return

        if kind in {"video", "audio"}:
            self.placeholder.setText(
                f"{kind.title()} file — open externally:\n{path}"
            )
            self.stack.setCurrentWidget(self.placeholder)
            return

        self.placeholder.setText(self._metadata_only_text(record))
        self.stack.setCurrentWidget(self.placeholder)

    def show_info_message(self, message: str) -> None:
        self.status_label.setText("Information")
        for label in self.meta_labels.values():
            label.setText("—")
        self.placeholder.setText(message)
        self.stack.setCurrentWidget(self.placeholder)

    def _fill_metadata(self, record: Dict[str, Any]) -> None:
        from ui.evidence_viewer.query_builder import format_status_text, infer_parser_ready, resolve_application_label

        category = record.get("category", "")
        self.meta_labels["Filename"].setText(f"Filename: {record.get('filename', '—')}")
        self.meta_labels["Application"].setText(f"Application: {resolve_application_label(category)}")
        self.meta_labels["Category"].setText(f"Category: {category or '—'}")
        self.meta_labels["Size"].setText(f"Size: {format_file_size(int(record.get('size', 0) or 0))}")
        self.meta_labels["SHA256"].setText(f"SHA256: {record.get('sha256', '—')}")
        self.meta_labels["Status"].setText(f"Status: {format_status_text(record)}")
        self.meta_labels["Parser Ready"].setText(
            f"Parser Ready: {'Yes' if infer_parser_ready(record) else 'No'}"
        )

    @staticmethod
    def _read_text(path: Path, limit: int = 20000) -> str:
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")[:limit]
            if path.suffix.lower() == ".json":
                return format_json_text(raw)
            return raw
        except Exception as exc:
            return f"Unable to read file: {exc}"

    def _show_sqlite(self, path: Path) -> None:
        self.sqlite_table.clear()
        try:
            conn = sqlite3.connect(str(path))
            cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
            tables = [row[0] for row in cursor.fetchall()]
            if not tables:
                self.sqlite_table.setRowCount(0)
                self.sqlite_table.setColumnCount(1)
                self.sqlite_table.setHorizontalHeaderLabels(["Info"])
                self.sqlite_table.setRowCount(1)
                self.sqlite_table.setItem(0, 0, QTableWidgetItem("No tables"))
                conn.close()
                return
            table = tables[0]
            rows = conn.execute(f"SELECT * FROM '{table}' LIMIT 50").fetchall()
            columns = [desc[0] for desc in conn.execute(f"SELECT * FROM '{table}' LIMIT 1").description]
            self.sqlite_table.setColumnCount(len(columns))
            self.sqlite_table.setHorizontalHeaderLabels(columns)
            self.sqlite_table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    self.sqlite_table.setItem(r, c, QTableWidgetItem(str(value)))
            conn.close()
        except Exception as exc:
            self.sqlite_table.setColumnCount(1)
            self.sqlite_table.setHorizontalHeaderLabels(["Error"])
            self.sqlite_table.setRowCount(1)
            self.sqlite_table.setItem(0, 0, QTableWidgetItem(str(exc)))

    @staticmethod
    def _metadata_only_text(record: Dict[str, Any]) -> str:
        lines = [
            f"Filename: {record.get('filename', '—')}",
            f"Path: {record.get('path', '—')}",
            f"Category: {record.get('category', '—')}",
            f"Collector: {record.get('collector_name', '—')}",
            f"Acquired: {record.get('acquired_time', '—')}",
        ]
        return "\n".join(lines)
