"""Tests for Phase 10.1.5 UI telemetry queue."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from core.ui.acquisition_telemetry_queue import AcquisitionTelemetryQueue


class _FakeTelemetry:
    def __init__(self, percent: int, collector: str = "", current_file: str = "") -> None:
        self.percent = percent
        self.collector = collector
        self.current_file = current_file
        self.current_artifact = ""
        self.current_application = collector
        self.last_completed_collector = ""
        self.elapsed_seconds = 0
        self.files_done = 0
        self.files_total = 0
        self.bytes_done = 0
        self.bytes_total = 0
        self.speed_bytes_per_sec = 0
        self.eta_seconds = None
        self.transferred_files = 0
        self.overall_stage = "adb_acquisition"
        self.stage_percent = 0
        self.phase = "execute_acquisition"


def test_queue_coalesces_progress_and_telemetry():
    queue = AcquisitionTelemetryQueue()
    queue.push_progress(10, "Starting")
    queue.push_progress(22, "Collecting WhatsApp")
    queue.push_telemetry(_FakeTelemetry(22, collector="WhatsApp"))

    batch = queue.drain()
    assert batch.progress == (22, "Collecting WhatsApp")
    assert batch.telemetry.percent == 22

    empty = queue.drain()
    assert empty.progress is None
    assert empty.telemetry is None
    assert empty.logs == []


def test_queue_backend_timestamp_updates():
    queue = AcquisitionTelemetryQueue()
    first = queue.backend_timestamp
    time.sleep(0.01)
    queue.push_log("[INFO] test")
    assert queue.backend_timestamp > first


def test_queue_writes_logs_to_disk():
    tmp = Path(tempfile.mkdtemp())
    log_path = tmp / "acquisition_ui.log"
    queue = AcquisitionTelemetryQueue()
    queue.bind_log_file(log_path)
    queue.push_log("[INFO] line one")
    queue.push_log("[INFO] line two")

    content = log_path.read_text(encoding="utf-8")
    assert "line one" in content
    assert "line two" in content


def test_queue_active_flag():
    queue = AcquisitionTelemetryQueue()
    assert not queue.is_active()
    queue.set_active(True)
    assert queue.is_active()
    queue.set_active(False)
    assert not queue.is_active()
