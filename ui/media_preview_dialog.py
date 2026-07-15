"""Fullscreen media preview dialog for conversation evidence."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
)

from ui.message_media_preview import _detect_media_kind


class MediaPreviewDialog(QDialog):
    """Large preview for image, audio, or video attachments."""

    def __init__(
        self,
        *,
        attachment: Dict[str, Any],
        evidence: Dict[str, Any],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(attachment.get("filename") or "Media Preview")
        self.resize(960, 720)
        self.setMinimumSize(640, 480)
        self.setModal(True)

        path = Path(evidence.get("destination_path") or evidence.get("path") or "")
        mime_type = attachment.get("mime_type") or evidence.get("mime_type")
        filename = attachment.get("filename") or path.name
        kind = _detect_media_kind(path, mime_type=mime_type, filename=filename)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        caption = QLabel(f"{filename}\n{path}")
        caption.setWordWrap(True)
        caption.setObjectName("muted")
        layout.addWidget(caption)

        if kind == "image" and path.is_file():
            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            image_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            pixmap = QPixmap(str(path))
            if pixmap.isNull():
                image_label.setText("Image file could not be loaded.")
            else:
                screen = self.screen().availableGeometry() if self.screen() else None
                max_width = max(480, (screen.width() - 80) if screen else 900)
                max_height = max(360, (screen.height() - 160) if screen else 700)
                scaled = pixmap.scaled(
                    max_width,
                    max_height,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                image_label.setPixmap(scaled)
            scroll.setWidget(image_label)
            layout.addWidget(scroll, stretch=1)
        elif kind in {"audio", "video"} and path.is_file():
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
            if kind == "video":
                self._video = QVideoWidget(self)
                self._player.setVideoOutput(self._video)
                layout.addWidget(self._video, stretch=1)
            else:
                placeholder = QLabel("Playing audio…")
                placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
                layout.addWidget(placeholder, stretch=1)
            controls = QHBoxLayout()
            play_btn = QPushButton("Play")
            pause_btn = QPushButton("Pause")
            play_btn.clicked.connect(self._player.play)
            pause_btn.clicked.connect(self._player.pause)
            controls.addWidget(play_btn)
            controls.addWidget(pause_btn)
            controls.addStretch()
            layout.addLayout(controls)
            self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            if kind == "audio":
                self._player.play()
        else:
            layout.addWidget(QLabel("Preview is not supported for this file type."), stretch=1)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

    @classmethod
    def open_if_available(
        cls,
        *,
        attachment: Optional[Dict[str, Any]],
        evidence: Optional[Dict[str, Any]],
        parent=None,
    ) -> bool:
        if not attachment or not evidence:
            return False
        path = Path(evidence.get("destination_path") or evidence.get("path") or "")
        if not path.is_file():
            return False
        dialog = cls(attachment=attachment, evidence=evidence, parent=parent)
        dialog.exec()
        return True
