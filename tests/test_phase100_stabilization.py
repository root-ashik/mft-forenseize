"""Phase 10.0 — Production Stabilization tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.acquisition.adb_safety import PRODUCTION_MAX_ADB_TIMEOUT, cap_adb_timeout, run_adb_with_safety
from core.acquisition.debug_report import build_acquisition_debug_report, write_acquisition_debug_report
from core.acquisition.estimate import estimate_acquisition
from core.acquisition.pipeline_audit import STAGE_DURATION_WARNINGS, pipeline_audit
from core.acquisition.weighted_progress import WeightedProgressCalculator
from core.utils.adb_config import DEFAULT_PULL_TIMEOUT, DEFAULT_SHORT_TIMEOUT
from core.utils.exceptions import ADBTimeoutError


class ADBSafetyTests(unittest.TestCase):
    def test_cap_timeout_never_exceeds_production_max(self) -> None:
        self.assertEqual(cap_adb_timeout(120), PRODUCTION_MAX_ADB_TIMEOUT)
        self.assertEqual(cap_adb_timeout(None), PRODUCTION_MAX_ADB_TIMEOUT)

    def test_timeout_is_logged_and_reraised(self) -> None:
        adb = MagicMock()
        adb.run_adb.side_effect = ADBTimeoutError("adb pull", 15)
        with self.assertRaises(ADBTimeoutError):
            run_adb_with_safety(adb, ["pull", "/sdcard/x", "local"], timeout=15)
        self.assertEqual(adb.run_adb.call_count, 1)

    def test_production_defaults_are_15_seconds(self) -> None:
        self.assertEqual(DEFAULT_SHORT_TIMEOUT, 15)
        self.assertEqual(DEFAULT_PULL_TIMEOUT, 15)


class PipelineAuditTests(unittest.TestCase):
    def test_stage_start_end_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline_audit.bind(root)
            pipeline_audit.stage_start("Case Preparation", collector="device_information")
            pipeline_audit.stage_end("Case Preparation", status="success")
            snapshot = pipeline_audit.snapshot()
            self.assertEqual(snapshot["last_completed_stage"], "Case Preparation")
            self.assertTrue((root / "logs" / "pipeline_audit.json").exists())

    def test_duration_warnings_defined_for_key_stages(self) -> None:
        for stage in ("Case Preparation", "WhatsApp Discovery", "WhatsApp Acquisition", "Reports"):
            self.assertIn(stage, STAGE_DURATION_WARNINGS)


class DebugReportTests(unittest.TestCase):
    def test_write_debug_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline_audit.bind(root)
            pipeline_audit.stage_start("Device Validation")
            path = write_acquisition_debug_report(root)
            self.assertTrue(path.exists())
            payload = build_acquisition_debug_report(root)
            self.assertIn("current_stage", payload)
            self.assertIn("recent_adb_commands", payload)


class EstimateTests(unittest.TestCase):
    def test_unknown_when_no_scan_data(self) -> None:
        est = estimate_acquisition({"total_estimated_files": 0, "total_estimated_bytes": 0})
        self.assertEqual(est["estimated_duration"], "Pending inventory")
        self.assertTrue(est.get("inventory_pending"))


class ProgressBandTests(unittest.TestCase):
    def test_weighted_progress_uses_production_bands(self) -> None:
        calc = WeightedProgressCalculator({"whatsapp_media": {"estimated_size_bytes": 100}})
        self.assertEqual(calc.EXECUTE_START, 15)
        self.assertEqual(calc.EXECUTE_END, 75)


if __name__ == "__main__":
    unittest.main()
