"""Non-blocking workspace loading overlay and background task runner."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional, Union

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QProgressBar, QVBoxLayout, QWidget

from ui.qt_helpers import connect_queued

ProgressCallback = Callable[[int, int, str], None]
WorkerFn = Union[Callable[[], Any], Callable[[ProgressCallback], Any]]


class _ThreadBridge(QObject):
    """Deliver background-thread results to the Qt main thread."""

    progress_changed = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)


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
        panel.setObjectName("loading-panel")
        panel.setMinimumWidth(360)
        panel.setMaximumWidth(460)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(28, 26, 28, 26)
        panel_layout.setSpacing(16)

        self.message_label = QLabel("Loading…")
        self.message_label.setObjectName("loading-title")
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setMinimumHeight(32)
        panel_layout.addWidget(self.message_label)

        self.progress = QProgressBar(self)
        self.progress.setObjectName("loading-progress")
        self.progress.setMinimumHeight(22)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 0)
        panel_layout.addWidget(self.progress)

        self.hint_label = QLabel("Please wait — large cases may take a few seconds.")
        self.hint_label.setObjectName("loading-hint")
        self.hint_label.setWordWrap(True)
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setMinimumHeight(44)
        panel_layout.addWidget(self.hint_label)

        row = QVBoxLayout()
        row.addStretch()
        row.addWidget(panel, alignment=Qt.AlignmentFlag.AlignCenter)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()

        if parent is not None:
            self.setParent(parent)
            self.raise_()

    def reset_hint(self) -> None:
        self.hint_label.setText("Please wait — large cases may take a few seconds.")

    def resize_to_parent(self) -> None:
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())

    def show_loading(self, message: str, *, determinate: bool = False) -> None:
        self.reset_hint()
        self.message_label.setText(message)
        if determinate:
            self.progress.setRange(0, 100)
            self.progress.setValue(0)
            self.progress.setFormat("%p%")
            self.progress.setTextVisible(True)
        else:
            self.progress.setRange(0, 0)
            self.progress.setValue(0)
            self.progress.setFormat("")
            self.progress.setTextVisible(False)
        self.resize_to_parent()
        self.setVisible(True)
        self.raise_()

    def update_message(self, message: str) -> None:
        self.message_label.setText(message)

    def set_progress(self, value: int, maximum: int, message: str = "") -> None:
        if maximum > 0:
            self.progress.setRange(0, maximum)
            self.progress.setValue(max(0, min(value, maximum)))
            self.progress.setFormat("%p%")
            self.progress.setTextVisible(True)
        else:
            self.progress.setRange(0, 0)
            self.progress.setTextVisible(False)
            self.progress.setFormat("")
        if message:
            self.message_label.setText(message)

    def hide_loading(self) -> None:
        self.setVisible(False)


class WorkspaceLoadController:
    """Coordinates loading overlays for dashboard navigation."""

    def __init__(self, overlay: WorkspaceLoadingOverlay) -> None:
        self._overlay = overlay
        self._overlay_visible = False
        self._worker_running = False
        self._py_thread: Optional[threading.Thread] = None
        self._timeout_timer: Optional[QTimer] = None
        self._active_bridge: Optional[_ThreadBridge] = None

    @property
    def is_active(self) -> bool:
        """True when a blocking overlay is visible."""
        return self._overlay_visible

    @property
    def is_busy(self) -> bool:
        """True when any background worker is running."""
        return self._worker_running

    def show(self, message: str, *, determinate: bool = False) -> None:
        self._overlay_visible = True
        self._overlay.show_loading(message, determinate=determinate)

    def update(self, message: str) -> None:
        self._overlay.update_message(message)

    def set_progress(self, value: int, maximum: int, message: str = "") -> None:
        self._overlay.set_progress(value, maximum, message)

    def hide(self) -> None:
        self._overlay_visible = False
        self._overlay.hide_loading()
        if self._timeout_timer is not None:
            self._timeout_timer.stop()
            self._timeout_timer = None

    def run_deferred(self, message: str, fn: Callable[[], None], *, delay_ms: int = 30) -> None:
        """Show loading, then run UI work on the next event-loop tick."""
        if self._worker_running:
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
        worker_fn: WorkerFn,
        on_success: Callable[[Any], None],
        *,
        on_error: Optional[Callable[[str], None]] = None,
        show_overlay: bool = True,
        track_progress: bool = False,
        timeout_ms: int = 60_000,
    ) -> None:
        """Run heavy work off the UI thread, then apply results on the main thread."""
        if self._worker_running:
            return

        self._worker_running = True
        bridge = _ThreadBridge(self._overlay)
        self._active_bridge = bridge

        if show_overlay:
            self.show(message, determinate=track_progress)
            if track_progress:
                self._overlay.set_progress(0, 4, message)

        connect_queued(bridge.progress_changed, self.set_progress)

        def _cleanup(error: Optional[str] = None, result: object = None) -> None:
            if not self._worker_running:
                return
            self._worker_running = False
            self._py_thread = None
            self._active_bridge = None
            try:
                if error is not None:
                    if on_error is not None:
                        on_error(error)
                else:
                    on_success(result)
            finally:
                self.hide()

        def _on_finished(result: object) -> None:
            _cleanup(result=result)

        def _on_failed(error: str) -> None:
            _cleanup(error=error)

        connect_queued(bridge.finished, _on_finished)
        connect_queued(bridge.failed, _on_failed)

        if timeout_ms > 0:
            self._timeout_timer = QTimer()
            self._timeout_timer.setSingleShot(True)

            def _abort_timeout() -> None:
                if not self._worker_running:
                    return
                if show_overlay:
                    self._overlay.update_message("Loading timed out")
                    self._overlay.hint_label.setText(
                        "The operation took too long and was stopped. You can continue using the app."
                    )
                _cleanup(error="Loading timed out")

            self._timeout_timer.timeout.connect(_abort_timeout)
            self._timeout_timer.start(timeout_ms)

        def _target() -> None:
            try:
                if track_progress:
                    result = worker_fn(bridge.progress_changed.emit)
                else:
                    result = worker_fn()
                bridge.finished.emit(result)
            except Exception as exc:
                bridge.failed.emit(str(exc))

        thread = threading.Thread(target=_target, daemon=True, name="workspace-loader")
        self._py_thread = thread
        thread.start()
