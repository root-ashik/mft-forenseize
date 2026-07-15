"""Thread-safe acquisition telemetry queue (Phase 10.1.5).

Collectors and the acquisition worker push progress, telemetry, and log
lines here. The Qt UI polls this queue on a timer instead of receiving
per-update signals that can flood the main event loop.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any, List, Optional, Tuple


@dataclass
class TelemetryBatch:
    """Pending UI updates drained by the main-thread poller."""

    progress: Optional[Tuple[int, str]] = None
    telemetry: Any = None
    logs: List[str] = field(default_factory=list)
    backend_timestamp: float = 0.0


class AcquisitionTelemetryQueue:
    """Lock-protected queue between acquisition worker and Qt UI."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._progress_pending: Optional[Tuple[int, str]] = None
        self._telemetry_pending: Any = None
        self._log_pending: List[str] = []
        self._backend_timestamp = perf_counter()
        self._active = False
        self._log_file_path: Optional[Path] = None

    def bind_log_file(self, path: Any = None) -> None:
        self._log_file_path = Path(path) if path is not None else None
        if self._log_file_path is not None:
            self._log_file_path.parent.mkdir(parents=True, exist_ok=True)

    def set_active(self, active: bool) -> None:
        with self._lock:
            self._active = active
            if active:
                self._touch()

    def is_active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def backend_timestamp(self) -> float:
        with self._lock:
            return self._backend_timestamp

    def push_progress(self, percent: int, detail: Optional[str] = None) -> None:
        with self._lock:
            self._progress_pending = (int(percent), detail or "")
            self._touch()

    def push_telemetry(self, telemetry: Any) -> None:
        with self._lock:
            self._telemetry_pending = telemetry
            self._touch()

    def push_log(self, message: str) -> None:
        if not message:
            return
        with self._lock:
            self._log_pending.append(message)
            self._touch()
        self._persist_log_line(message)

    def drain(self) -> TelemetryBatch:
        with self._lock:
            batch = TelemetryBatch(
                progress=self._progress_pending,
                telemetry=self._telemetry_pending,
                logs=list(self._log_pending),
                backend_timestamp=self._backend_timestamp,
            )
            self._progress_pending = None
            self._telemetry_pending = None
            self._log_pending.clear()
            return batch

    def _touch(self) -> None:
        self._backend_timestamp = perf_counter()

    def _persist_log_line(self, line: str) -> None:
        if self._log_file_path is None:
            return
        try:
            with self._log_file_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except Exception:
            pass
