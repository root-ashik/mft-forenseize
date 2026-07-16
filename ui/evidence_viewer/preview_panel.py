"""Evidence preview panel — image, video, audio, sqlite, json, text."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, QTimer, QUrl, QEvent
from PySide6.QtGui import QImage, QPixmap, QTransform
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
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
from ui.evidence_viewer.query_builder import (
    detect_file_kind,
    format_file_size,
    format_json_text,
    preview_kind_for_record,
    resolve_evidence_file_path,
)


class ImagePreviewWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._records: List[Dict[str, Any]] = []
        self._index = 0
        self._scale = 1.0
        self._rotation = 0
        self._original: Optional[QPixmap] = None
        self._fit_mode = True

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
        self.scroll.viewport().installEventFilter(self)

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

    def load(self, record: Dict[str, Any], *, file_path: Optional[Path] = None) -> None:
        path = file_path or Path(record.get("destination_path") or record.get("path") or "")
        self._original = None
        if path.is_file():
            image = QImage(str(path))
            if not image.isNull():
                self._original = QPixmap.fromImage(image)
            if self._original is None or self._original.isNull():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    self._original = pixmap

        self._scale = 1.0
        self._rotation = 0
        self._fit_mode = True
        self.fit_btn.setProperty("active", True)
        self._render()
        if self._original is not None:
            QTimer.singleShot(0, self.fit_to_window)
            QTimer.singleShot(120, self.fit_to_window)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.scroll.viewport() and event.type() == QEvent.Type.Resize:
            if self._original is not None and self._fit_mode:
                QTimer.singleShot(0, self._render)
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._original is not None and self._fit_mode:
            QTimer.singleShot(0, self._render)

    def _render(self) -> None:
        if self._original is None or self._original.isNull():
            self.image_label.setText("Image unavailable")
            self.image_label.setPixmap(QPixmap())
            return
        self.image_label.setText("")
        transform = QTransform().rotate(self._rotation)
        pixmap = self._original.transformed(transform, Qt.SmoothTransformation)
        if self._fit_mode:
            viewport = self.scroll.viewport().size()
            if viewport.width() > 40 and viewport.height() > 40:
                pixmap = pixmap.scaled(viewport, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            else:
                pixmap = pixmap.scaled(320, 240, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            target = max(1, int(max(pixmap.width(), pixmap.height()) * self._scale))
            pixmap = pixmap.scaled(target, target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.image_label.setPixmap(pixmap)
        self.image_label.setMinimumSize(pixmap.size())
        self.image_label.adjustSize()

    def fit_to_window(self) -> None:
        self._fit_mode = True
        self.fit_btn.setProperty("active", True)
        self._render()

    def show_original(self) -> None:
        self._fit_mode = False
        self.fit_btn.setProperty("active", False)
        self._scale = 1.0
        self._render()

    def _adjust_zoom(self, factor: float) -> None:
        self._fit_mode = False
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


class MediaPreviewWidget(QWidget):
    """Inline audio/video playback for evidence artifacts."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        self._video = QVideoWidget(self)
        self._player.setVideoOutput(self._video)

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.pause_btn = QPushButton("Pause")
        self.stop_btn = QPushButton("Stop")
        for btn in (self.play_btn, self.pause_btn, self.stop_btn):
            controls.addWidget(btn)
        controls.addStretch()
        layout.addLayout(controls)
        layout.addWidget(self._video, stretch=1)
        self.status_label = QLabel("Select a media file to preview.")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.play_btn.clicked.connect(self._player.play)
        self.pause_btn.clicked.connect(self._player.pause)
        self.stop_btn.clicked.connect(self._player.stop)

    def load(self, path: Path, *, kind: str) -> None:
        self._player.stop()
        if not path.is_file():
            self.status_label.setText(f"Media file not found:\n{path}")
            return
        self._video.setVisible(kind == "video")
        self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
        self.status_label.setText(f"{kind.title()} ready — press Play to preview.\n{path.name}")
        if kind == "audio":
            self._player.play()


class PreviewPanel(QFrame):
    """Right pane — metadata + content preview with adjustable split."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumWidth(260)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        title = QLabel("Artifact Preview")
        title.setObjectName("section-title")
        layout.addWidget(title)

        self.status_label = QLabel("Select an evidence item.")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("muted")
        layout.addWidget(self.status_label)

        action_row = QHBoxLayout()
        self.bookmark_btn = QPushButton("Bookmark")
        self.export_btn = QPushButton("Export")
        self.open_folder_btn = QPushButton("Open Folder")
        for btn in (self.bookmark_btn, self.export_btn, self.open_folder_btn):
            btn.setObjectName("icon-btn")
            action_row.addWidget(btn)
        action_row.addStretch()
        layout.addLayout(action_row)

        self._current_record: Optional[Dict[str, Any]] = None
        self._device_root: Optional[Path] = None
        self._bookmark_handler = None
        self._export_handler = None
        self._open_folder_handler = None
        self.bookmark_btn.clicked.connect(self._toggle_bookmark)
        self.export_btn.clicked.connect(self._export_record)
        self.open_folder_btn.clicked.connect(self._open_folder)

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
            for key in (
                "Filename",
                "Application",
                "Category",
                "Size",
                "SHA-256",
                "MD5",
                "File Path",
                "Source Path",
                "Acquired",
                "Modified",
                "Status",
                "Recovered",
                "Deleted",
                "Collector",
                "Parser Ready",
            )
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
        self.media_preview = MediaPreviewWidget()
        self.text_preview = QTextEdit()
        self.text_preview.setReadOnly(True)
        self.sqlite_table = QTableWidget()
        self.sqlite_table.setAlternatingRowColors(True)

        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.image_preview)
        self.stack.addWidget(self.media_preview)
        self.stack.addWidget(self.text_preview)
        self.stack.addWidget(self.sqlite_table)

        self._preview_splitter = QSplitter(Qt.Orientation.Vertical)
        self._preview_splitter.setChildrenCollapsible(False)
        self._preview_splitter.setHandleWidth(6)
        self._preview_splitter.addWidget(self.stack)
        self._preview_splitter.addWidget(meta_box)
        self._preview_splitter.setStretchFactor(0, 1)
        self._preview_splitter.setStretchFactor(1, 0)
        self._preview_splitter.setSizes([360, 240])
        layout.addWidget(self._preview_splitter, stretch=1)

    def set_device_root(self, device_root: Optional[Path]) -> None:
        self._device_root = Path(device_root) if device_root else None

    def set_action_handlers(
        self,
        *,
        bookmark_handler=None,
        export_handler=None,
        open_folder_handler=None,
    ) -> None:
        self._bookmark_handler = bookmark_handler
        self._export_handler = export_handler
        self._open_folder_handler = open_folder_handler

    def _toggle_bookmark(self) -> None:
        if self._bookmark_handler and self._current_record:
            self._bookmark_handler(self._current_record)

    def _export_record(self) -> None:
        if self._export_handler and self._current_record:
            self._export_handler(self._current_record)

    def _open_folder(self) -> None:
        if self._open_folder_handler and self._current_record:
            self._open_folder_handler(self._current_record)

    def show_record(self, record: Dict[str, Any], *, image_neighbors: Optional[List[Dict[str, Any]]] = None) -> None:
        self._current_record = record
        path = resolve_evidence_file_path(record, device_root=self._device_root)
        kind = preview_kind_for_record(record, path)
        self.status_label.setText(path.name or record.get("filename") or "Unknown file")
        self._fill_metadata(record, resolved_path=path)

        if kind == "image":
            if path.is_file():
                if image_neighbors:
                    self.image_preview.set_navigation_records(image_neighbors, record)
                self.image_preview.load(record, file_path=path)
                self.stack.setCurrentWidget(self.image_preview)
                return
            self.placeholder.setText(f"Image file not found on disk:\n{path}")
            self.stack.setCurrentWidget(self.placeholder)
            return

        if kind in {"video", "audio"}:
            if path.is_file():
                self.media_preview.load(path, kind=kind)
                self.stack.setCurrentWidget(self.media_preview)
                return
            self.placeholder.setText(f"Media file not found on disk:\n{path}")
            self.stack.setCurrentWidget(self.placeholder)
            return

        if kind in {"text", "document"} and path.is_file():
            text = self._read_text(path)
            self.text_preview.setPlainText(text)
            self.stack.setCurrentWidget(self.text_preview)
            return

        if kind == "database" and path.is_file():
            self._show_sqlite(path)
            self.stack.setCurrentWidget(self.sqlite_table)
            return

        self.placeholder.setText(self._metadata_only_text(record, resolved_path=path))
        self.stack.setCurrentWidget(self.placeholder)

    def show_info_message(self, message: str) -> None:
        self.status_label.setText("Information")
        for label in self.meta_labels.values():
            label.setText("—")
        self.placeholder.setText(message)
        self.stack.setCurrentWidget(self.placeholder)

    def _fill_metadata(self, record: Dict[str, Any], *, resolved_path: Optional[Path] = None) -> None:
        from ui.evidence_viewer.query_builder import format_status_text, infer_parser_ready, resolve_application_label

        category = record.get("category", "")
        path = resolved_path or resolve_evidence_file_path(record, device_root=self._device_root)
        path_text = str(path) if str(path) else "—"
        self.meta_labels["Filename"].setText(f"Filename: {record.get('filename', '—')}")
        self.meta_labels["Application"].setText(f"Application: {resolve_application_label(category)}")
        self.meta_labels["Category"].setText(f"Category: {category or '—'}")
        self.meta_labels["Size"].setText(f"Size: {format_file_size(int(record.get('size', 0) or 0))}")
        self.meta_labels["SHA-256"].setText(f"SHA-256: {record.get('sha256', '—')}")
        self.meta_labels["MD5"].setText(f"MD5: {record.get('md5', '—')}")
        self.meta_labels["File Path"].setText(f"File Path: {path_text}")
        self.meta_labels["Source Path"].setText(f"Source Path: {record.get('source_path', '—')}")
        self.meta_labels["Acquired"].setText(f"Acquired: {record.get('acquired_time', '—')}")
        self.meta_labels["Modified"].setText(f"Modified: {record.get('modified_time', '—')}")
        self.meta_labels["Status"].setText(f"Status: {format_status_text(record)}")
        self.meta_labels["Recovered"].setText(
            f"Recovered: {'Yes' if record.get('recovered_flag') else 'No'}"
        )
        self.meta_labels["Deleted"].setText(
            f"Deleted: {'Yes' if record.get('deleted_flag') else 'No'}"
        )
        self.meta_labels["Collector"].setText(f"Collector: {record.get('collector_name', '—')}")
        self.meta_labels["Parser Ready"].setText(
            f"Parser Ready: {'Yes' if infer_parser_ready(record) else 'No'}"
        )
        bookmarked = bool(record.get("bookmark_flag"))
        self.bookmark_btn.setText("Remove Bookmark" if bookmarked else "Bookmark")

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
    def _metadata_only_text(record: Dict[str, Any], *, resolved_path: Optional[Path] = None) -> str:
        path = resolved_path or Path(record.get("destination_path") or record.get("path") or "")
        lines = [
            f"Filename: {record.get('filename', '—')}",
            f"Path: {path or '—'}",
            f"Category: {record.get('category', '—')}",
            f"Collector: {record.get('collector_name', '—')}",
            f"Acquired: {record.get('acquired_time', '—')}",
        ]
        if path and not path.is_file():
            lines.append("\nFile is not available on disk for preview.")
        return "\n".join(lines)
