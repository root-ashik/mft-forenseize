"""Fullscreen in-workspace media viewer — ESC to close, no popup window."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage, QKeyEvent, QPixmap, QTransform
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui.evidence_viewer.query_builder import format_file_size, preview_kind_for_record, resolve_evidence_file_path


class FullscreenMediaOverlay(QFrame):
    """Modal overlay inside the main window — not a separate QDialog/QMainWindow."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("fullscreen-overlay")
        self.setVisible(False)
        self._records: List[Dict[str, Any]] = []
        self._index = 0
        self._device_root: Optional[Path] = None
        self._rotation = 0
        self._original: Optional[QPixmap] = None
        self._player: Optional[QMediaPlayer] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        self.title_label = QLabel("Preview")
        self.title_label.setObjectName("section-title")
        toolbar.addWidget(self.title_label)
        toolbar.addStretch()
        for label, slot in (
            ("Fit", self._fit_image),
            ("100%", self._original_size),
            ("Rotate", self._rotate),
            ("Previous", lambda: self._step(-1)),
            ("Next", lambda: self._step(1)),
            ("Bookmark", self._bookmark),
            ("Close", self.close_viewer),
        ):
            btn = QPushButton(label)
            btn.setObjectName("icon-btn")
            btn.clicked.connect(slot)
            toolbar.addWidget(btn)
        layout.addLayout(toolbar)

        self.stack_host = QWidget(self)
        self.stack_layout = QVBoxLayout(self.stack_host)
        self.stack_layout.setContentsMargins(0, 0, 0, 0)

        self.image_scroll = QScrollArea()
        self.image_scroll.setWidgetResizable(True)
        self.image_label = QLabel(alignment=Qt.AlignCenter)
        self.image_label.setObjectName("preview-surface")
        self.image_scroll.setWidget(self.image_label)
        self.stack_layout.addWidget(self.image_scroll, stretch=1)

        self.video_widget = QVideoWidget()
        self.video_widget.setVisible(False)
        self.stack_layout.addWidget(self.video_widget)

        layout.addWidget(self.stack_host, stretch=1)

        self.meta_label = QLabel()
        self.meta_label.setWordWrap(True)
        self.meta_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.meta_label)

        if parent is not None:
            self.setParent(parent)
            self.raise_()

    def resize_to_parent(self) -> None:
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())

    def show_record(
        self,
        record: Dict[str, Any],
        *,
        neighbors: Optional[List[Dict[str, Any]]] = None,
        device_root: Optional[Path] = None,
    ) -> None:
        self._device_root = device_root
        self._records = list(neighbors or [record])
        try:
            self._index = next(i for i, r in enumerate(self._records) if r.get("id") == record.get("id"))
        except StopIteration:
            self._index = 0
        self._render_current()
        self.resize_to_parent()
        self.setVisible(True)
        self.raise_()
        self.setFocus()

    def close_viewer(self) -> None:
        if self._player is not None:
            self._player.stop()
        self.setVisible(False)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_viewer()
            event.accept()
            return
        if event.key() == Qt.Key_Left:
            self._step(-1)
            return
        if event.key() == Qt.Key_Right:
            self._step(1)
            return
        super().keyPressEvent(event)

    def _current(self) -> Dict[str, Any]:
        return self._records[self._index]

    def _render_current(self) -> None:
        record = self._current()
        path = resolve_evidence_file_path(record, device_root=self._device_root)
        kind = preview_kind_for_record(record, path)
        self.title_label.setText(record.get("filename") or path.name or "Artifact")
        self.meta_label.setText(self._meta_text(record, path))
        self.image_scroll.setVisible(kind == "image")
        self.video_widget.setVisible(kind in {"video", "audio"})
        if kind == "image":
            self._show_image(path)
        elif kind in {"video", "audio"}:
            self._show_media(path, kind)
        else:
            self.image_label.setText("Preview not available for this file type.")
            self.image_label.setPixmap(QPixmap())

    def _show_image(self, path: Path) -> None:
        self._original = None
        if path.is_file():
            image = QImage(str(path))
            if not image.isNull():
                self._original = QPixmap.fromImage(image)
        self._rotation = 0
        self._fit_image()

    def _fit_image(self) -> None:
        if self._original is None or self._original.isNull():
            self.image_label.setText("Image unavailable")
            self.image_label.setPixmap(QPixmap())
            return
        transform = QTransform().rotate(self._rotation)
        pixmap = self._original.transformed(transform, Qt.SmoothTransformation)
        viewport = self.image_scroll.viewport().size()
        if viewport.width() > 40 and viewport.height() > 40:
            pixmap = pixmap.scaled(viewport, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.image_label.setPixmap(pixmap)

    def _original_size(self) -> None:
        if self._original is None:
            return
        transform = QTransform().rotate(self._rotation)
        self.image_label.setPixmap(self._original.transformed(transform, Qt.SmoothTransformation))

    def _rotate(self) -> None:
        self._rotation = (self._rotation + 90) % 360
        self._fit_image()

    def _show_media(self, path: Path, kind: str) -> None:
        if self._player is None:
            self._player = QMediaPlayer(self)
            audio = QAudioOutput(self)
            self._player.setAudioOutput(audio)
            self._player.setVideoOutput(self.video_widget)
        self._player.stop()
        if path.is_file():
            self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            if kind == "video":
                self._player.play()

    def _step(self, delta: int) -> None:
        if not self._records:
            return
        self._index = (self._index + delta) % len(self._records)
        self._render_current()

    def _bookmark(self) -> None:
        pass

    @staticmethod
    def _meta_text(record: Dict[str, Any], path: Path) -> str:
        lines = [
            f"Filename: {record.get('filename', '—')}",
            f"Category: {record.get('category', '—')}",
            f"Size: {format_file_size(int(record.get('size') or 0))}",
            f"SHA-256: {record.get('sha256', '—')}",
            f"MD5: {record.get('md5', '—')}",
            f"Path: {path}",
            f"Deleted: {'Yes' if record.get('deleted_flag') else 'No'}",
            f"Recovered: {'Yes' if record.get('recovered_flag') else 'No'}",
        ]
        return "\n".join(lines)
