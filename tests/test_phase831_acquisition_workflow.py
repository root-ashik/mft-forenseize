"""Phase 8.3.1 — Acquisition Workflow Optimization tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from time import perf_counter
from unittest.mock import MagicMock, patch

from core.acquisition.scheduler import (
    CHAT_INVESTIGATION_ENABLED_STAGES,
    AcquisitionScheduler,
)
from core.acquisition.workflow.chat_investigation_workflow import run_chat_investigation_workflow
from core.connector.apk_check import connector_apk_status, is_connector_apk_available
from core.connector.install_workflow import HANDSHAKE_TIMEOUT_SECONDS, run_connector_install_workflow
from core.connector.verification import verify_connector_export
from core.extraction_manager import ExtractionManager


class ConnectorApkCheckTests(unittest.TestCase):
    def test_apk_status_returns_shape(self) -> None:
        status = connector_apk_status()
        self.assertIn("available", status)
        self.assertIn("path", status)
        self.assertIn("message", status)
        self.assertIsInstance(is_connector_apk_available(), bool)


class ConnectorInstallWorkflowTests(unittest.TestCase):
    def test_missing_apk_returns_immediately(self) -> None:
        with patch("core.connector.install_workflow.is_connector_apk_available", return_value=False):
            result = run_connector_install_workflow(
                MagicMock(),
                Path("."),
                case_number="CASE",
                device_id="dev1",
            )
        self.assertEqual(result["status"], "error")
        self.assertFalse(result.get("apk_available"))

    def test_handshake_timeout_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device_root = Path(tmp)
            with patch("core.connector.install_workflow.is_connector_apk_available", return_value=True):
                with patch("core.connector.install_workflow.is_connector_installed", return_value=True):
                    with patch(
                        "core.connector.install_workflow.wait_for_handshake",
                        return_value={"status": "timeout", "handshake_seconds": HANDSHAKE_TIMEOUT_SECONDS},
                    ):
                        result = run_connector_install_workflow(
                            MagicMock(),
                            device_root,
                            case_number="CASE",
                            device_id="dev1",
                        )
            self.assertEqual(result["status"], "already_installed")
            self.assertEqual(result["handshake"]["status"], "timeout")


class ConnectorExportVerificationTests(unittest.TestCase):
    def test_verified_when_files_pulled(self) -> None:
        result = verify_connector_export(
            {"status": "success", "pulled_files": ["/evidence/a.db"], "session_id": "sess-1"}
        )
        self.assertTrue(result["export_verified"])
        self.assertEqual(result["status"], "verified")

    def test_unverified_when_empty(self) -> None:
        result = verify_connector_export({"status": "partial", "pulled_files": []})
        self.assertFalse(result["export_verified"])


class ChatInvestigationSchedulerTests(unittest.TestCase):
    def test_whitelist_only_enabled_stages(self) -> None:
        schedule = AcquisitionScheduler(investigation_type="chat_investigation").build()
        enabled = set(schedule.enabled_stage_names)
        self.assertEqual(enabled, set(CHAT_INVESTIGATION_ENABLED_STAGES))

    def test_browser_and_system_disabled(self) -> None:
        schedule = AcquisitionScheduler(investigation_type="chat_investigation").build()
        disabled = set(schedule.disabled_collectors)
        for stage in (
            "browser_artifacts",
            "system_artifacts",
            "file_system_inventory",
            "documents",
            "music",
            "device_information",
            "installed_apps",
        ):
            self.assertIn(stage, disabled)


class ChatInvestigationWorkflowTests(unittest.TestCase):
    def test_workflow_order(self) -> None:
        calls: list[str] = []
        engine = MagicMock()

        def track(name):
            def _fn(*args, **kwargs):
                calls.append(name)
                return {"new_events": 1} if name == "timeline" else {"trails_total": 0}

            return _fn

        engine._run_chat_source_intelligence = track("intel")
        engine._parse_messaging_after_acquisition = track("messaging")
        engine._build_timeline_after_acquisition = track("timeline")
        engine._build_trails_after_acquisition = track("trails")
        engine.device_root = Path(".")
        engine.evidence_root = Path(".")
        engine.case_number = "CASE"
        engine.device_id = "dev1"
        engine.run_adb = MagicMock()
        engine._log = MagicMock()
        engine.db_path = None
        engine._diagnostic = MagicMock()

        with patch(
            "core.acquisition.workflow.chat_investigation_workflow._run_whatsapp_recovery",
            return_value={"status": "success"},
        ) as recovery:
            result = run_chat_investigation_workflow(engine)

        self.assertEqual(calls, ["intel", "messaging", "timeline", "trails"])
        recovery.assert_called_once()
        self.assertEqual(result["browser"]["status"], "skipped")
        self.assertEqual(result["system"]["status"], "skipped")


class ConnectorSkipPerformanceTests(unittest.TestCase):
    def test_skip_completes_under_one_second(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            case_path = Path(tmp) / "CASE-831"
            case_path.mkdir(parents=True)
            adb = MagicMock()
            manager = ExtractionManager(adb, str(case_path), device_id="dev1", case_number="CASE-831")
            start = perf_counter()
            result = manager.prepare_connector("skip")
            elapsed = perf_counter() - start
            self.assertEqual(result["status"], "skipped")
            self.assertLess(elapsed, 1.0)


class ExtractionManagerApkCheckTests(unittest.TestCase):
    def test_check_connector_apk_delegates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            case_path = Path(tmp) / "CASE-831B"
            case_path.mkdir(parents=True)
            adb = MagicMock()
            manager = ExtractionManager(adb, str(case_path), device_id="dev1", case_number="CASE-831B")
            status = manager.check_connector_apk()
            self.assertIn("available", status)


if __name__ == "__main__":
    unittest.main()
