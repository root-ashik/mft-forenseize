"""Phase 7.9.2 — Crash Diagnostics & Stability Framework tests."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.acquisition.base import BaseCollector, CollectorContext
from core.acquisition.state import AcquisitionState, STATE_FILENAME
from core.debug.context import runtime_context
from core.debug.crash_handler import (
    build_crash_payload,
    install_crash_handlers,
    write_crash_report,
)
from core.debug.emergency_save import write_emergency_state
from core.debug.memory_monitor import MemoryMonitor
from core.debug.resume_info import build_resume_information
from core.debug.safe_process import FailureResult, safe_call, safe_subprocess_run
from core.debug.safe_ui import safe_callback
from core.debug.watchdog import acquisition_watchdog


class CrashReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        device_root = Path(self._tmp.name) / "devices" / "dev1"
        (device_root / "logs").mkdir(parents=True)
        runtime_context.bind_acquisition(
            case_number="CASE-792",
            device_id="dev1",
            case_path=Path(self._tmp.name),
            device_root=device_root,
            profile="quick",
        )
        runtime_context.update(current_stage="Acquisition", current_collector="whatsapp_media")

    def test_crash_report_written(self) -> None:
        try:
            raise RuntimeError("simulated crash")
        except RuntimeError as exc:
            payload = build_crash_payload(type(exc), exc, exc.__traceback__, origin="test")
            json_path, txt_path = write_crash_report(payload)
        self.assertIsNotNone(json_path)
        self.assertTrue(json_path.exists())
        self.assertTrue(txt_path.exists())
        data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(data["exception_type"], "RuntimeError")
        self.assertIn("current_acquisition_stage", data)
        self.assertEqual(data["current_collector"], "whatsapp_media")


class WatchdogTests(unittest.TestCase):
    def test_stage_start_end_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            acquisition_watchdog.bind(root)
            acquisition_watchdog.stage_start("Discovery", detail="scan")
            acquisition_watchdog.stage_end("Discovery", detail="done")
            path = root / "logs" / "acquisition_watchdog.json"
            self.assertTrue(path.exists())
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["events"][-1]["event"], "END")


class EmergencySaveTests(unittest.TestCase):
    def test_emergency_checkpoint_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / STATE_FILENAME
            state = AcquisitionState.start_new("quick")
            write_emergency_state(
                state,
                state_path,
                current_stage="media_files",
                evidence_count=5,
                bytes_transferred=1024,
                current_collector="media_files",
                current_file="/remote/photo.jpg",
            )
            payload = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertIn("emergency", payload)
            self.assertEqual(payload["emergency"]["current_stage"], "media_files")
            self.assertEqual(payload["emergency"]["evidence_count"], 5)


class ResumeInfoTests(unittest.TestCase):
    def test_resume_detects_crash_and_running_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp)
            (device_root / "logs").mkdir(parents=True)
            (device_root / "logs" / "crash_report.json").write_text("{}", encoding="utf-8")
            state = AcquisitionState.start_new("quick")
            state.mark_stage("downloads", "running")
            state.save(device_root / STATE_FILENAME)
            (device_root / "evidence_index.json").write_text(
                json.dumps([{"path": "evidence/documents/a.pdf"}]),
                encoding="utf-8",
            )
            info = build_resume_information(device_root)
            self.assertIsNotNone(info)
            self.assertTrue(info["terminated_unexpectedly"])
            self.assertTrue(info["resume_available"])
            self.assertEqual(info["evidence_recovered"], 1)


class SafeProcessTests(unittest.TestCase):
    def test_subprocess_failure_becomes_failure_result(self) -> None:
        result = safe_subprocess_run([sys.executable, "-c", "import sys; sys.exit(3)"], timeout=5)
        self.assertFalse(result.success)
        self.assertEqual(result.returncode, 3)

    def test_safe_call_captures_exception(self) -> None:
        def boom():
            raise ValueError("boom")

        result = safe_call(boom)
        self.assertFalse(result.success)
        self.assertEqual(result.error_type, "ValueError")


class CollectorIsolationTests(unittest.TestCase):
    def test_collector_crash_returns_collector_failed(self) -> None:
        class BrokenCollector(BaseCollector):
            name = "broken"
            label = "Broken"

            def collect(self):
                raise RuntimeError("collector exploded")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = CollectorContext(
                adb_manager=None,
                case_number="CASE",
                device_id="dev",
                device_root=root,
                evidence_root=root / "evidence",
                run_adb=lambda *a, **k: "",
                log=lambda *a: "",
                diagnostic=lambda *a, **k: "",
                write_log=lambda *a: None,
                evidence_index=[],
                discovery_timeout=1,
                pull_timeout=1,
            )
            result = BrokenCollector(ctx).safe_collect()
            self.assertEqual(result["status"], "partial")
            self.assertTrue(result.get("collector_failed"))


class SafeUICallbackTests(unittest.TestCase):
    def test_ui_callback_exception_is_swallowed(self) -> None:
        @safe_callback("test")
        def bad_callback():
            raise RuntimeError("ui broke")

        self.assertIsNone(bad_callback())


class MemoryMonitorTests(unittest.TestCase):
    def test_sample_once_returns_metrics(self) -> None:
        monitor = MemoryMonitor(interval=60)
        with tempfile.TemporaryDirectory() as tmp:
            monitor.start(device_root=Path(tmp))
            sample = monitor.sample_once()
            self.assertIn("timestamp", sample)
            monitor.stop()


class GlobalHandlerTests(unittest.TestCase):
    def test_install_crash_handlers_is_idempotent(self) -> None:
        install_crash_handlers()
        install_crash_handlers()
        self.assertIsNotNone(sys.excepthook)


class WorkerExceptionTests(unittest.TestCase):
    def test_threading_excepthook_installed(self) -> None:
        install_crash_handlers()
        self.assertIsNotNone(getattr(threading, "excepthook", None))


if __name__ == "__main__":
    unittest.main()
