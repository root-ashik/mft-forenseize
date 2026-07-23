"""Cancellable background tasks with stall detection — no restart required."""

from __future__ import annotations

from time import perf_counter
from typing import Callable, Optional, TypeVar

from PySide6.QtCore import QThread, QTimer, Qt, Signal, SignalInstance
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.qt_helpers import connect_queued

STALL_HINT_SECONDS = 45
STALL_PROMPT_SECONDS = 180
THREAD_JOIN_MS = 3000
CANCEL_FORCE_CLOSE_MS = 1500

T = TypeVar("T", bound=QThread)


def _safe_request_interruption(thread: QThread) -> None:
    try:
        if thread.isRunning():
            thread.requestInterruption()
    except RuntimeError:
        pass


def _safe_wait_for_thread(thread: QThread, timeout_ms: int) -> None:
    try:
        if thread.isRunning():
            thread.wait(timeout_ms)
    except RuntimeError:
        pass


def _safe_delete_thread(thread: QThread) -> None:
    try:
        thread.deleteLater()
    except RuntimeError:
        pass


class CancellableProgressDialog(QDialog):
    """Progress UI the user can cancel when a background task appears stuck."""

    cancel_confirmed = Signal()

    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setMinimumWidth(480)
        flags = self.windowFlags()
        self.setWindowFlags(flags & ~Qt.WindowType.WindowCloseButtonHint)
        self._cancel_requested = False

        layout = QVBoxLayout(self)
        self._status_label = QLabel("Starting…", self)
        self._status_label.setWordWrap(True)
        self._detail_label = QLabel("Working in the background — you can cancel if this stops updating.", self)
        self._detail_label.setWordWrap(True)
        self._detail_label.setStyleSheet("color: #666;")
        self._bar = QProgressBar(self)
        self._bar.setRange(0, 100)
        self._bar.setValue(0)

        button_row = QHBoxLayout()
        self._cancel_btn = QPushButton("Cancel", self)
        self._cancel_btn.clicked.connect(self._request_cancel)
        button_row.addStretch()
        button_row.addWidget(self._cancel_btn)

        layout.addWidget(self._status_label)
        layout.addWidget(self._detail_label)
        layout.addWidget(self._bar)
        layout.addLayout(button_row)

        self._started_at = perf_counter()
        self._last_progress_at = self._started_at
        self._last_percent = 0
        self._last_detail = ""

    @property
    def cancel_requested(self) -> bool:
        return self._cancel_requested

    def _request_cancel(self) -> None:
        if self._cancel_requested:
            return
        self._cancel_requested = True
        self._cancel_btn.setEnabled(False)
        self._status_label.setText("Cancelling…")
        self._detail_label.setText("Stopping background work. The app will stay open.")
        self.cancel_confirmed.emit()

    def update_progress(self, percent: int, status: str, detail: str = "") -> None:
        value = max(0, min(100, int(percent)))
        self._bar.setValue(value)
        self._status_label.setText(status or "Working…")
        if detail:
            self._last_detail = detail
        self._detail_label.setText(self._format_detail())
        self._last_percent = value
        self._last_progress_at = perf_counter()

    def seconds_since_progress(self) -> float:
        return perf_counter() - self._last_progress_at

    def tick_elapsed(self) -> None:
        if self._last_percent >= 100:
            return
        elapsed = int(perf_counter() - self._started_at)
        stalled = int(self.seconds_since_progress())
        base = self._last_detail or "Working in the background."
        if stalled >= STALL_HINT_SECONDS:
            if self._last_percent >= 75:
                detail = self._last_detail or ""
                if "mbox" in detail.lower() or "indexed" in detail.lower() or "mail" in detail.lower():
                    self._detail_label.setText(
                        f"{base}\nLarge mail archives can take several minutes ({elapsed}s elapsed)"
                    )
                else:
                    self._detail_label.setText(
                        f"{base}\nStill saving — large databases can take several minutes "
                        f"({elapsed}s elapsed)"
                    )
            else:
                self._detail_label.setText(
                    f"{base}\nElapsed: {elapsed}s — no update for {stalled}s (click Cancel to stop)"
                )
        elif self._last_percent > 0:
            self._detail_label.setText(f"{base}\nElapsed: {elapsed}s")

    def _format_detail(self) -> str:
        elapsed = int(perf_counter() - self._started_at)
        base = self._last_detail or "Working in the background — you can cancel if this stops updating."
        if self._last_percent > 0:
            return f"{base}\nElapsed: {elapsed}s"
        return base

    def closeEvent(self, event) -> None:  # noqa: ANN001
        if self._cancel_requested or self._last_percent >= 100:
            event.accept()
            return
        event.ignore()


def run_cancellable_background_task(
    parent: QWidget,
    *,
    title: str,
    thread: T,
    progress_signal: SignalInstance,
    completed_signal: SignalInstance,
    on_complete: Callable[[bool, str, bool], None],
    stall_prompt_seconds: int = STALL_PROMPT_SECONDS,
    show_success_dialog: bool = False,
    success_title: Optional[str] = None,
) -> CancellableProgressDialog:
    """Run a worker thread with cancel + stall recovery. ``on_complete`` is always called."""
    dialog = CancellableProgressDialog(title, parent)
    dialog.show()

    timers: list[QTimer] = []

    def _stop_timers() -> None:
        for timer in timers:
            timer.stop()

    elapsed_timer = QTimer(dialog)
    elapsed_timer.setInterval(1000)
    elapsed_timer.timeout.connect(dialog.tick_elapsed)
    elapsed_timer.start()
    timers.append(elapsed_timer)

    stall_prompted = {"value": False}

    def _check_stall() -> None:
        if dialog.cancel_requested or dialog._last_percent >= 100:
            return
        if dialog.seconds_since_progress() < stall_prompt_seconds:
            return
        if stall_prompted["value"]:
            return
        stall_prompted["value"] = True
        answer = QMessageBox.question(
            parent,
            title,
            (
                f"No progress update for {int(dialog.seconds_since_progress())} seconds.\n\n"
                "The task may still be working, or the UI may be stuck.\n\n"
                "Keep waiting, or cancel and try again?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.No:
            dialog._request_cancel()
            _safe_request_interruption(thread)

    stall_timer = QTimer(dialog)
    stall_timer.setInterval(5000)
    stall_timer.timeout.connect(_check_stall)
    stall_timer.start()
    timers.append(stall_timer)

    cancel_timer = QTimer(dialog)
    cancel_timer.setInterval(250)
    cancel_timer.timeout.connect(
        lambda: _safe_request_interruption(thread) if dialog.cancel_requested and not finished["value"] else None
    )
    cancel_timer.start()
    timers.append(cancel_timer)

    finished = {"value": False}
    cancel_force_timer: Optional[QTimer] = None

    def _finish(success: bool, message: str) -> None:
        if finished["value"]:
            return
        finished["value"] = True
        _stop_timers()
        if cancel_force_timer is not None:
            cancel_force_timer.stop()
        cancelled = dialog.cancel_requested
        _safe_request_interruption(thread)
        _safe_wait_for_thread(thread, THREAD_JOIN_MS)
        if dialog.isVisible():
            dialog.close()
        _safe_delete_thread(thread)

        if cancelled:
            on_complete(False, message or "Task cancelled.", True)
            return
        if success:
            if show_success_dialog and message:
                QMessageBox.information(parent, success_title or title, message)
        elif message:
            QMessageBox.warning(parent, title, message)
        on_complete(success, message, cancelled)

    def _schedule_force_cancel_finish() -> None:
        nonlocal cancel_force_timer
        if finished["value"] or not dialog.cancel_requested:
            return
        if cancel_force_timer is None:
            cancel_force_timer = QTimer(dialog)
            cancel_force_timer.setSingleShot(True)
            cancel_force_timer.timeout.connect(lambda: _finish(False, "Task cancelled."))
        if not cancel_force_timer.isActive():
            cancel_force_timer.start(CANCEL_FORCE_CLOSE_MS)

    def _on_cancel_confirmed() -> None:
        if finished["value"]:
            return
        _safe_request_interruption(thread)
        _schedule_force_cancel_finish()

    connect_queued(dialog.cancel_confirmed, _on_cancel_confirmed)

    def _on_progress(percent: int, status: str, detail: str = "") -> None:
        if finished["value"]:
            return
        if dialog.cancel_requested:
            _safe_request_interruption(thread)
            return
        dialog.update_progress(percent, status, detail)

    connect_queued(progress_signal, _on_progress)
    connect_queued(completed_signal, _finish)
    thread.start()
    return dialog
