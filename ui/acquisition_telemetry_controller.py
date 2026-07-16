"""Acquisition UI telemetry controller (Phase 10.1.5).

Polls :class:`~core.ui.acquisition_telemetry_queue.AcquisitionTelemetryQueue`
every 200 ms, applies throttled widget updates, trims the log view, and
runs a UI watchdog that detects stalled refreshes.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path
from time import perf_counter
from typing import Optional

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QLabel, QProgressBar, QTextEdit

from core.ui.acquisition_telemetry_queue import AcquisitionTelemetryQueue
from core.utils.logger import get_logger

logger = get_logger(__name__)

POLL_INTERVAL_MS = 250
WATCHDOG_INTERVAL_MS = 1000
PROGRESS_MIN_INTERVAL_SEC = 0.25  # max 4 updates/sec
LOG_MIN_INTERVAL_SEC = 0.35  # max ~3 log batches/sec
MAX_LOG_LINES = 300
MAX_LOG_LINES_PER_FLUSH = 5


class AcquisitionTelemetryController(QObject):
    """Poll telemetry queue and update widgets on the main thread only."""

    def __init__(
        self,
        queue: AcquisitionTelemetryQueue,
        *,
        progress_bar: QProgressBar,
        status_label: QLabel,
        log_edit: Optional[QTextEdit] = None,
        log_file_path: Optional[Path] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._queue = queue
        self._progress_bar = progress_bar
        self._status_label = status_label
        self._log_edit = log_edit
        self._log_file_path = Path(log_file_path) if log_file_path else None

        self._last_progress_apply = 0.0
        self._last_log_apply = 0.0
        self._last_file_displayed = ""
        self._ui_timestamp = perf_counter()
        self._last_backend_timestamp = 0.0
        self._log_line_count = 0
        self._pending_logs: deque[str] = deque()

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self._poll)

        self._watchdog_timer = QTimer(self)
        self._watchdog_timer.setInterval(WATCHDOG_INTERVAL_MS)
        self._watchdog_timer.timeout.connect(self._watchdog)

    def start(self) -> None:
        if self._log_file_path is not None:
            self._queue.bind_log_file(self._log_file_path)
        self._queue.set_active(True)
        self._ui_timestamp = perf_counter()
        self._last_backend_timestamp = self._queue.backend_timestamp
        self._poll_timer.start()
        self._watchdog_timer.start()

    def stop(self) -> None:
        self._poll_timer.stop()
        self._watchdog_timer.stop()
        self._queue.set_active(False)
        self._flush_pending_logs(force=True)
        self._poll()

    def _poll(self) -> None:
        batch = self._queue.drain()
        now = perf_counter()
        self._last_backend_timestamp = batch.backend_timestamp

        if batch.progress is not None and now - self._last_progress_apply >= PROGRESS_MIN_INTERVAL_SEC:
            percent, detail = batch.progress
            self._progress_bar.setValue(max(0, min(100, int(percent))))
            if detail:
                self._status_label.setText(detail)
            self._mark_ui_updated(now)
            self._last_progress_apply = now

        if batch.telemetry is not None and now - self._last_progress_apply >= PROGRESS_MIN_INTERVAL_SEC:
            self._apply_telemetry(batch.telemetry)
            self._mark_ui_updated(now)
            self._last_progress_apply = now

        if batch.logs:
            self._pending_logs.extend(line for line in batch.logs if self._should_display_log(line))
        self._flush_pending_logs()

    def _apply_telemetry(self, telemetry: object) -> None:
        percent = int(getattr(telemetry, "percent", 0) or 0)
        self._progress_bar.setValue(max(0, min(100, percent)))

        current_file = str(getattr(telemetry, "current_file", "") or "")
        if current_file:
            if current_file != self._last_file_displayed:
                self._last_file_displayed = current_file
            file_line = self._last_file_displayed
        else:
            file_line = ""

        bytes_done = int(getattr(telemetry, "bytes_done", 0) or 0)
        bytes_total = int(getattr(telemetry, "bytes_total", 0) or 0)
        remaining_bytes = max(bytes_total - bytes_done, 0)

        overall_stage = getattr(telemetry, "overall_stage", "") or getattr(telemetry, "phase", "acquisition")
        stage_percent = getattr(telemetry, "stage_percent", None)
        speed = float(getattr(telemetry, "speed_bytes_per_sec", 0) or 0)
        eta = getattr(telemetry, "eta_seconds", None)
        files_done = int(getattr(telemetry, "files_done", 0) or 0)
        files_total = int(getattr(telemetry, "files_total", 0) or 0)
        transferred = int(getattr(telemetry, "transferred_files", files_done) or files_done)

        lines = [
            f"Overall progress: {percent}%",
            f"Current stage: {overall_stage}" + (f" ({stage_percent}%)" if stage_percent is not None else ""),
            f"Current collector: {getattr(telemetry, 'collector', '') or getattr(telemetry, 'current_application', '') or '—'}",
            f"Current artifact: {getattr(telemetry, 'current_artifact', '') or '—'}",
            f"Current file: {file_line or '—'}",
            f"Last completed: {getattr(telemetry, 'last_completed_collector', '') or '—'}",
            f"Elapsed: {float(getattr(telemetry, 'elapsed_seconds', 0) or 0):.0f}s",
            f"Transferred files: {transferred}/{files_total or '—'}",
            f"Transferred bytes: {bytes_done / (1024 * 1024):.1f} MB"
            + (f" / {bytes_total / (1024 * 1024):.1f} MB" if bytes_total else ""),
            f"Speed: {speed / (1024 * 1024):.2f} MB/s" if speed else "Speed: —",
            f"ETA: {int(eta)}s" if eta else "ETA: —",
            f"Remaining: {remaining_bytes / (1024 * 1024):.1f} MB",
        ]
        self._status_label.setText("\n".join(lines))

    def _should_display_log(self, line: str) -> bool:
        upper = line.upper()
        if "ADB START" in upper or "ADB ERROR" in upper or "ADB END" in upper or "ADB TIMEOUT" in upper:
            return False
        if "DISCOVERY INVENTORY START" in upper or "DISCOVERY INVENTORY END" in upper:
            return False
        return True

    def _flush_pending_logs(self, *, force: bool = False) -> None:
        if not self._pending_logs:
            return
        now = perf_counter()
        if not force and now - self._last_log_apply < LOG_MIN_INTERVAL_SEC:
            return

        lines_to_apply: list[str] = []
        while self._pending_logs and len(lines_to_apply) < (MAX_LOG_LINES_PER_FLUSH if not force else 50):
            lines_to_apply.append(self._pending_logs.popleft())
            if not force and len(lines_to_apply) >= MAX_LOG_LINES_PER_FLUSH:
                break

        for line in lines_to_apply:
            if self._log_edit is not None and self._log_line_count < MAX_LOG_LINES:
                self._log_edit.append(line)
                self._log_line_count += 1
            elif self._log_edit is not None and self._log_line_count >= MAX_LOG_LINES:
                self._trim_log_view()
                self._log_edit.append(line)

        if lines_to_apply:
            self._mark_ui_updated(now)
            self._last_log_apply = now

    def _trim_log_view(self) -> None:
        if self._log_edit is None:
            return
        document = self._log_edit.document()
        while document.blockCount() > MAX_LOG_LINES:
            cursor = QTextCursor(document.firstBlock())
            cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deletePreviousChar()
        self._log_line_count = min(document.blockCount(), MAX_LOG_LINES)

    def _mark_ui_updated(self, timestamp: float) -> None:
        self._ui_timestamp = timestamp

    def _watchdog(self) -> None:
        if not self._queue.is_active():
            return
        backend = self._queue.backend_timestamp
        if backend <= self._last_backend_timestamp:
            return
        if backend > self._ui_timestamp + 1.0:
            logger.warning(
                "UI UPDATE STALL backend_ts=%.3f ui_ts=%.3f lag=%.3fs",
                backend,
                self._ui_timestamp,
                backend - self._ui_timestamp,
            )
