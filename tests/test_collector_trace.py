"""Tests for Phase 10.1.4 collector execution trace."""

from __future__ import annotations

import json
import tempfile
import threading
import time
from pathlib import Path

from core.acquisition.collector_trace import (
    STALL_THRESHOLD_SECONDS,
    CollectorExecutionTracer,
    collector_trace,
)


def _tmp_dir() -> Path:
    return Path(tempfile.mkdtemp())


def test_enter_exit_collector_records_trace():
    tmp_path = _tmp_dir()
    tracer = CollectorExecutionTracer()
    tracer.bind(tmp_path)

    tracer.enter_collector("whatsapp_media", "WhatsApp")
    tracer.exit_collector("whatsapp_media", status="success")

    snapshot = tracer.snapshot()
    assert len(snapshot["collectors"]) == 1
    assert snapshot["collectors"][0]["name"] == "whatsapp_media"
    assert snapshot["collectors"][0]["status"] == "success"
    assert snapshot["last_completed_collector"] == "WhatsApp"


def test_adb_start_end_logged():
    tmp_path = _tmp_dir()
    tracer = CollectorExecutionTracer()
    tracer.bind(tmp_path)
    tracer.enter_collector("media_files", "Media")

    tracer.record_adb_start("shell ls /sdcard")
    tracer.record_adb_end("shell ls /sdcard", duration_seconds=0.5)

    snapshot = tracer.snapshot()
    assert snapshot["collectors"][0]["adb_command_count"] == 1
    events = [e for e in snapshot["recent_adb_commands"] if e["event"] == "start"]
    assert events[0]["command"] == "shell ls /sdcard"


def test_write_collector_trace_json():
    tmp_path = _tmp_dir()
    tracer = CollectorExecutionTracer()
    tracer.bind(tmp_path)
    tracer.enter_collector("contacts", "Contacts")
    tracer.exit_collector("contacts")

    path = tracer.write(tmp_path)
    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["collectors"][0]["name"] == "contacts"
    assert "stall_events" in payload


def test_stall_detection_records_stack():
    tmp_path = _tmp_dir()
    tracer = CollectorExecutionTracer()
    tracer.bind(tmp_path)
    thread = threading.current_thread()
    tracer.enter_collector("telegram_media", "Telegram")

    tracer._last_activity_time = time.perf_counter() - STALL_THRESHOLD_SECONDS - 1
    tracer._record_stall()

    snapshot = tracer.snapshot()
    assert len(snapshot["stall_events"]) == 1
    stall = snapshot["stall_events"][0]
    assert stall["collector"] == "telegram_media"
    assert stall["thread_id"] == (thread.ident or 0)
    assert stall["stack"]
    assert (tmp_path / "collector_trace.json").exists()


def test_singleton_collector_trace_reset_between_tests():
    collector_trace._collectors.clear()
    collector_trace._stall_events.clear()
    collector_trace._adb_log.clear()
    collector_trace._current = None
    collector_trace._active_collectors = 0
