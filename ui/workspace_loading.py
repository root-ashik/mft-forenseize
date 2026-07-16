"""Non-blocking workspace loading overlay and background task runner."""

from __future__ import annotations

from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QProgressBar, QVBoxLayout, QWidget


class _BackgroundWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.finished.emit(self._fn())
        except Exception as exc:
            self.failed.emit(str(exc))


class WorkspaceLoadingOverlay(QFrame):
    """In-workspace loading veil — keeps the UI responsive while data loads."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("workspace-loading-overlay")
        self.setVisible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addStretch()

        panel = QFrame(self)
        panel.setObjectName("card")
        panel.setMaximumWidth(420)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(24, 22, 24, 22)
        panel_layout.setSpacing(12)

        self.message_label = QLabel("Loading…")
        self.message_label.setObjectName("section-title")
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        panel_layout.addWidget(self.message_label)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        panel_layout.addWidget(self.progress)

        hint = QLabel("Please wait — large cases may take a few seconds.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        panel_layout.addWidget(hint)

        row = QVBoxLayout()
        row.addStretch()
        row.addWidget(panel, alignment=Qt.AlignmentFlag.AlignCenter)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()

        if parent is not None:
            self.setParent(parent)
            self.raise_()

    def resize_to_parent(self) -> None:
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())

    def show_loading(self, message: str) -> None:
        self.message_label.setText(message)
        self.resize_to_parent()
        self.setVisible(True)
        self.raise_()
        QApplication.processEvents()

    def update_message(self, message: str) -> None:
        self.message_label.setText(message)
        QApplication.processEvents()

    def hide_loading(self) -> None:
        self.setVisible(False)


class WorkspaceLoadController:
    """Coordinates loading overlays for dashboard navigation."""

    def __init__(self, overlay: WorkspaceLoadingOverlay) -> None:
        self._overlay = overlay
        self._active = False
        self._thread: Optional[QThread] = None

    @property
    def is_active(self) -> bool:
        return self._active

    def show(self, message: str) -> None:
        self._active = True
        self._overlay.show_loading(message)

    def update(self, message: str) -> None:
        self._overlay.update_message(message)

    def hide(self) -> None:
        self._active = False
        self._overlay.hide_loading()

    def run_deferred(self, message: str, fn: Callable[[], None], *, delay_ms: int = 30) -> None:
        """Show loading, then run UI work on the next event-loop tick."""
        if self._active:
            return
        self.show(message)

        def _execute() -> None:
            try:
                fn()
            finally:
                self.hide()

        QTimer.singleShot(delay_ms, _execute)

    def run_background(
        self,
        message: str,
        worker_fn: Callable[[], Any],
        on_success: Callable[[Any], None],
        *,
        on_error: Optional[Callable[[str], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        """Run heavy work off the UI thread, then apply results on the main thread."""
        if self._active or (self._thread is not None and self._thread.isRunning()):
            return
        self.show(message)

        thread = QThread(parent)
        worker = _BackgroundWorker(worker_fn)
        worker.moveToThread(thread)

        def _finish(result: object = None, error: Optional[str] = None) -> None:
            try:
                if error is not None:
                    if on_error is not None:
                        on_error(error)
                else:
                    on_success(result)
            finally:
                self.hide()
                self._thread = None

        thread.started.connect(worker.run)
        worker.finished.connect(lambda result: _finish(result=result))
        worker.failed.connect(lambda err: _finish(error=err))
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.start()
        self._thread = thread
