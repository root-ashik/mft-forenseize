"""Inline media preview for selected conversation messages."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.evidence.classifier import EvidenceClassifier


class _PreviewImageLabel(QLabel):
    double_clicked = Signal()

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)


def _detect_media_kind(path: Path, *, mime_type: Optional[str] = None, filename: Optional[str] = None) -> str:
    kind = EvidenceClassifier.detect_file_kind(path)
    normalized = kind.lower() if isinstance(kind, str) else kind
    if normalized in {"image", "audio", "video"}:
        return normalized
    if mime_type:
        lowered = mime_type.lower()
        if lowered.startswith("image/"):
            return "image"
        if lowered.startswith("video/"):
            return "video"
        if lowered.startswith("audio/"):
            return "audio"
    name = (filename or path.name).lower()
    if any(token in name for token in ("voice", "ptt", "audio")):
        return "audio"
    if any(token in name for token in ("video", "vid", ".mp4")):
        return "video"
    if any(token in name for token in ("image", "img", "photo", "sticker")):
        return "image"
    if not path.is_file():
        return kind
    try:
        header = path.read_bytes()[:16]
    except OSError:
        return kind
    if header.startswith(b"\xff\xd8\xff") or header.startswith(b"\x89PNG"):
        return "image"
    if header[4:8] == b"ftyp" or header.startswith(b"\x00\x00\x00"):
        return "video"
    if header.startswith(b"OggS") or header.startswith(b"ID3"):
        return "audio"
    return kind


class MessageMediaPreview(QWidget):
    """Preview image / play audio / video for a selected message attachment."""

    expand_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.caption = QLabel("Select a message with media to preview.")
        self.caption.setObjectName("muted")
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)

        self.stack = QStackedWidget(self)
        self.placeholder = QLabel("No media preview available.")
        self.placeholder.setWordWrap(True)
        self.placeholder.setObjectName("muted")

        self.image_scroll = QScrollArea()
        self.image_scroll.setWidgetResizable(True)
        self.image_label = _PreviewImageLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.image_label.setObjectName("preview-surface")
        self.image_label.setMinimumHeight(140)
        self.image_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.image_label.double_clicked.connect(self.expand_requested.emit)
        self.image_scroll.setWidget(self.image_label)

        self.video_widget = QVideoWidget(self)
        self._player.setVideoOutput(self.video_widget)

        controls = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.pause_btn = QPushButton("Pause")
        self.open_btn = QPushButton("Open File")
        controls.addWidget(self.play_btn)
        controls.addWidget(self.pause_btn)
        controls.addWidget(self.open_btn)
        controls.addStretch()

        self.media_controls = QWidget(self)
        media_layout = QVBoxLayout(self.media_controls)
        media_layout.setContentsMargins(0, 0, 0, 0)
        media_layout.addWidget(self.video_widget)
        media_layout.addLayout(controls)

        self.stack.addWidget(self.placeholder)
        self.stack.addWidget(self.image_scroll)
        self.stack.addWidget(self.media_controls)
        layout.addWidget(self.stack)

        self.play_btn.clicked.connect(self._player.play)
        self.pause_btn.clicked.connect(self._player.pause)
        self.open_btn.clicked.connect(self._open_current_file)
        self._current_path: Optional[Path] = None

    def clear(self) -> None:
        self._player.stop()
        self._current_path = None
        self.caption.setText("Select a message with media to preview.")
        self.image_label.clear()
        self.placeholder.setText("No media preview available.")
        self.stack.setCurrentWidget(self.placeholder)

    def show_attachment(self, attachment: Dict[str, Any], evidence: Optional[Dict[str, Any]]) -> None:
        self._player.stop()
        filename = attachment.get("filename") or "Attachment"
        mime_type = attachment.get("mime_type") or (evidence or {}).get("mime_type")

        if not evidence:
            self._current_path = None
            self.caption.setText(f"{filename} — media file was not acquired on this device.")
            self.placeholder.setText(
                "This message references media, but the file was not found in acquired evidence.\n"
                "Re-run acquisition including WhatsApp Images / Video / Voice Notes folders."
            )
            self.stack.setCurrentWidget(self.placeholder)
            return

        path = Path(evidence.get("destination_path") or evidence.get("path") or "")
        self._current_path = path
        kind = _detect_media_kind(path, mime_type=mime_type, filename=filename)
        self.caption.setText(f"{filename}\n{path}")

        if kind == "image" and path.is_file():
            pixmap = QPixmap(str(path))
            if pixmap.isNull():
                self.placeholder.setText("Image file could not be loaded.")
                self.stack.setCurrentWidget(self.placeholder)
                return
            scaled = pixmap.scaledToWidth(320, Qt.TransformationMode.SmoothTransformation)
            self.image_label.setPixmap(scaled)
            self.stack.setCurrentWidget(self.image_scroll)
            return

        if kind in {"audio", "video"} and path.is_file():
            self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            self.video_widget.setVisible(kind == "video")
            self.stack.setCurrentWidget(self.media_controls)
            if kind == "audio":
                self._player.play()
            return

        self.placeholder.setText(f"Preview is not supported for this file type.\n{path}")
        self.stack.setCurrentWidget(self.placeholder)

    def _open_current_file(self) -> None:
        if self._current_path and self._current_path.is_file():
            import os
            import subprocess
            import sys

            if sys.platform.startswith("win"):
                os.startfile(self._current_path)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(self._current_path)])
