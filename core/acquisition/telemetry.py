"""Rich, per-file acquisition progress telemetry.

This is deliberately a separate, additive channel from
``ExtractionManager``'s existing ``progress_callback(percent, detail)`` /
``log_callback(str)`` contracts (which ``ui/dashboard.py`` depends on
today). Nothing currently subscribes to it; it exists so a future UI (or
a script/test) can get stage number, current collector, file counts,
bytes processed, transfer speed, and an ETA without any change to the
existing dashboard wiring.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from time import perf_counter
from typing import Any, Callable, Dict, Optional


@dataclass
class ProgressTelemetry:
    stage_number: int
    stage_count: int
    collector: str
    files_done: int
    files_total: int
    bytes_done: int
    bytes_total: int
    speed_bytes_per_sec: float
    eta_seconds: Optional[float]
    percent: int
    message: str
    phase: str = "execute_acquisition"
    current_file: str = ""
    folders_discovered: int = 0
    current_stage: str = ""
    current_application: str = ""
    current_artifact: str = ""
    elapsed_seconds: float = 0.0
    transferred_files: int = 0
    stage_files_done: int = 0
    stage_files_total: int = 0
    overall_stage: str = ""
    stage_percent: int = 0
    last_completed_collector: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TelemetryTracker:
    """Aggregates per-file acquisition progress and throttles callback emission."""

    def __init__(
        self,
        stage_count: int,
        telemetry_callback: Optional[Callable[[ProgressTelemetry], None]] = None,
        min_interval_seconds: float = 0.5,
    ) -> None:
        self.stage_count = stage_count
        self.telemetry_callback = telemetry_callback
        self.min_interval_seconds = min_interval_seconds

        self._start_time = perf_counter()
        self._last_emit_time = 0.0

        self.bytes_total = 0
        self.bytes_done = 0
        self.files_total = 0
        self.files_done = 0
        self.stage_files_total = 0
        self.stage_files_done = 0
        self.current_stage_number = 0
        self.current_stage_label = ""
        self.current_file = ""
        self.folders_discovered = 0
        self.pipeline_percent: Optional[int] = None
        self.current_stage = ""
        self.current_application = ""
        self.current_artifact = ""

    def set_context(self, stage: str = "", application: str = "", artifact: str = "") -> None:
        if stage:
            self.current_stage = stage
        if application:
            self.current_application = application
        if artifact:
            self.current_artifact = artifact

    def set_totals(self, files_total: int, bytes_total: int) -> None:
        """Set expected totals, typically from the discovery pass."""
        self.files_total = files_total
        self.bytes_total = bytes_total

    def begin_stage(self, stage_number: int, stage_label: str, application: str = "") -> None:
        self.current_stage_number = stage_number
        self.current_stage_label = stage_label
        self.current_stage = stage_label
        self.current_application = application or stage_label
        self.stage_files_done = 0
        self.stage_files_total = 0
        self._emit(force=True, message=f"Starting {stage_label}")

    def set_stage_files_total(self, files_total: int) -> None:
        n = max(int(files_total or 0), 0)
        if n != self.stage_files_total:
            self.stage_files_done = 0
        self.stage_files_total = n

    def report_file(self, file_size_bytes: int, current_file: str = "") -> None:
        self.files_done += 1
        self.stage_files_done += 1
        self.bytes_done += max(file_size_bytes, 0)
        if current_file:
            self.current_file = current_file
        self._emit()

    def set_pipeline_percent(self, percent: int) -> None:
        """Use pipeline-mapped percent instead of byte-only fraction (Phase 7.6)."""
        self.pipeline_percent = max(0, min(100, percent))

    def finish(self) -> None:
        self._emit(force=True, message="Acquisition complete")

    def _emit(self, force: bool = False, message: Optional[str] = None) -> None:
        if self.telemetry_callback is None:
            return

        now = perf_counter()
        if not force and (now - self._last_emit_time) < self.min_interval_seconds:
            return
        self._last_emit_time = now

        elapsed = max(now - self._start_time, 1e-6)
        speed = self.bytes_done / elapsed
        eta_seconds: Optional[float] = None
        if speed > 0 and self.bytes_total > self.bytes_done:
            eta_seconds = (self.bytes_total - self.bytes_done) / speed

        if self.pipeline_percent is not None:
            percent = self.pipeline_percent
        else:
            percent = int((self.bytes_done / self.bytes_total) * 100) if self.bytes_total else 0
            percent = max(0, min(percent, 100))

        stage_total = self.stage_files_total or self.files_total
        stage_done = self.stage_files_done if self.stage_files_total else self.files_done
        progress_message = (
            f"{self.current_stage_label}: {stage_done}/{stage_total} files"
            if stage_total
            else f"{self.current_stage_label}: {self.files_done} files"
        )

        telemetry = ProgressTelemetry(
            stage_number=self.current_stage_number,
            stage_count=self.stage_count,
            collector=self.current_stage_label,
            files_done=self.files_done,
            files_total=max(self.files_total, stage_total),
            bytes_done=self.bytes_done,
            bytes_total=self.bytes_total,
            speed_bytes_per_sec=speed,
            eta_seconds=eta_seconds,
            percent=percent,
            message=message or progress_message,
            phase="execute_acquisition",
            current_file=self.current_file,
            folders_discovered=self.folders_discovered,
            current_stage=self.current_stage,
            current_application=self.current_application,
            current_artifact=self.current_artifact,
            elapsed_seconds=round(elapsed, 2),
            transferred_files=self.files_done,
            stage_files_done=self.stage_files_done,
            stage_files_total=self.stage_files_total,
        )

        try:
            self.telemetry_callback(telemetry)
        except Exception:
            # Telemetry is best-effort instrumentation; a broken listener
            # must never interrupt an acquisition in progress.
            pass
