"""Background watcher that detects acquisition completion from disk.

Runs on a worker thread so the UI can recover even when the main thread is
saturated with telemetry updates.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict

from PySide6.QtCore import QThread, Signal


def _load_completion_result(device_root: Path) -> Dict[str, Any] | None:
    summary_path = device_root / "acquisition_summary.json"
    ui_log = device_root / "logs" / "acquisition_ui.log"
    if not summary_path.exists():
        return None
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    files_acquired = int(summary.get("files_acquired") or summary.get("evidence_files") or 0)
    if files_acquired <= 0:
        return None
    if ui_log.exists():
        try:
            tail = ui_log.read_text(encoding="utf-8", errors="replace")[-8192:]
        except OSError:
            tail = ""
        if "Extraction complete" not in tail and "Acquisition Completed" not in tail:
            return None
    return {"status": "success", "summary": summary}


class AcquisitionCompletionWatchThread(QThread):
    """Poll acquisition artifacts until a completed run is detected."""

    completion_detected = Signal(dict)

    def __init__(self, device_root: Path, *, baseline_mtime: float = 0.0, parent=None) -> None:
        super().__init__(parent)
        self._device_root = Path(device_root)
        self._baseline_mtime = baseline_mtime
        self._running = True

    def stop(self) -> None:
        self._running = False
        self.requestInterruption()

    def run(self) -> None:
        summary_path = self._device_root / "acquisition_summary.json"
        while self._running and not self.isInterruptionRequested():
            try:
                if summary_path.exists():
                    mtime = summary_path.stat().st_mtime
                    if mtime >= self._baseline_mtime:
                        result = _load_completion_result(self._device_root)
                        if result is not None:
                            self.completion_detected.emit(result)
                            return
            except OSError:
                pass
            time.sleep(1.5)
