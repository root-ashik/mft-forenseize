"""Lazy thumbnail generation and disk cache for the Evidence Viewer."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable, Dict, Optional

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap

from core.evidence.classifier import EvidenceClassifier
from ui.evidence_viewer.constants import THUMBNAIL_SIZE


def _looks_like_image(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 12:
            return False
        header = path.read_bytes()[:12]
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return True
        if header[:3] == b"\xff\xd8\xff":
            return True
        if header[:6] in {b"GIF87a", b"GIF89a"}:
            return True
        if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            return True
        return False
    except OSError:
        return False


def _load_image(path: Path) -> QImage:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    return reader.read()


class ThumbnailSignals(QObject):
    ready = Signal(int, QIcon)


class ThumbnailTask(QRunnable):
    def __init__(
        self,
        evidence_id: int,
        file_path: Path,
        cache_path: Path,
        signals: ThumbnailSignals,
    ) -> None:
        super().__init__()
        self.evidence_id = evidence_id
        self.file_path = file_path
        self.cache_path = cache_path
        self.signals = signals

    def run(self) -> None:
        try:
            if self.cache_path.exists() and self.cache_path.stat().st_size > 0:
                image = _load_image(self.cache_path)
                if not image.isNull():
                    pixmap = QPixmap.fromImage(image).scaled(
                        THUMBNAIL_SIZE,
                        THUMBNAIL_SIZE,
                        Qt.KeepAspectRatio,
                        Qt.SmoothTransformation,
                    )
                    if not pixmap.isNull():
                        self.signals.ready.emit(self.evidence_id, QIcon(pixmap))
                        return

            if not self.file_path.exists() or not _looks_like_image(self.file_path):
                return

            image = _load_image(self.file_path)
            if image.isNull():
                return

            pixmap = QPixmap.fromImage(image).scaled(
                THUMBNAIL_SIZE,
                THUMBNAIL_SIZE,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            pixmap.save(str(self.cache_path), "PNG")
            self.signals.ready.emit(self.evidence_id, QIcon(pixmap))
        except Exception:
            return


class ThumbnailCache:
    """Background thumbnail loader with on-disk cache."""

    def __init__(self, cache_root: Path) -> None:
        self.cache_root = Path(cache_root)
        self._pool = QThreadPool.globalInstance()
        self._pool.setMaxThreadCount(max(2, self._pool.maxThreadCount()))
        self._signals = ThumbnailSignals()
        self._memory: Dict[int, QIcon] = {}
        self._pending: set[int] = set()
        self._subscribers: list[Callable[[int, QIcon], None]] = []
        self._signals.ready.connect(self._on_ready)

    def subscribe(self, callback: Callable[[int, QIcon], None]) -> None:
        self._subscribers.append(callback)

    def _on_ready(self, evidence_id: int, icon: QIcon) -> None:
        self._memory[evidence_id] = icon
        self._pending.discard(evidence_id)
        for callback in self._subscribers:
            callback(evidence_id, icon)

    def cache_path_for(self, evidence_id: int, sha256: str) -> Path:
        digest = (sha256 or str(evidence_id)).strip() or str(evidence_id)
        name = hashlib.sha1(digest.encode("utf-8")).hexdigest()[:16]
        return self.cache_root / f"{name}.png"

    def get_icon(self, evidence_id: int) -> Optional[QIcon]:
        return self._memory.get(evidence_id)

    def request(self, evidence_id: int, file_path: str, sha256: str = "") -> None:
        if evidence_id in self._memory or evidence_id in self._pending:
            return
        path = Path(file_path)
        if not path.exists():
            return
        if EvidenceClassifier.detect_file_kind(path).lower() != "image":
            return
        self._pending.add(evidence_id)
        task = ThumbnailTask(
            evidence_id,
            path,
            self.cache_path_for(evidence_id, sha256),
            self._signals,
        )
        self._pool.start(task)

    def clear(self) -> None:
        self._memory.clear()
        self._pending.clear()
