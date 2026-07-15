"""Phase 7.7 — Intelligent Acquisition Manager tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.acquisition.acquisition_queue import build_acquisition_queue
from core.acquisition.capability_scan import _probe_artifact_path
from core.acquisition.shell_utils import FAILURE_SANDBOX_RESTRICTED
from core.acquisition.device_probe import probe_device_details
from core.acquisition.estimate import estimate_acquisition
from core.acquisition.investigation_types import DEFAULT_INVESTIGATION_TYPE, resolve_investigation_type
from core.acquisition.plugins.registry import AcquisitionPluginRegistry
from core.acquisition.quality_score import build_chat_readiness_report, build_quality_score


class InvestigationTypeTests(unittest.TestCase):
    def test_default_is_full_device(self) -> None:
        resolved = resolve_investigation_type(None)
        self.assertEqual(resolved.key, DEFAULT_INVESTIGATION_TYPE)
        self.assertEqual(resolved.key, "full_device")
        self.assertTrue(resolved.is_default)


class EstimateTests(unittest.TestCase):
    def test_estimate_from_capability_report(self) -> None:
        report = {
            "total_estimated_files": 100,
            "total_estimated_bytes": 10 * 1024 * 1024,
            "messaging": {},
        }
        est = estimate_acquisition(report, bytes_per_second=1024 * 1024)
        self.assertEqual(est["estimated_files"], 100)
        self.assertGreater(est["estimated_seconds"], 0)


class QueueTests(unittest.TestCase):
    def test_build_queue_from_capability(self) -> None:
        report = {
            "investigation_type": "chat_investigation",
            "total_estimated_files": 10,
            "total_estimated_bytes": 1024,
            "messaging": {
                "whatsapp": {
                    "packages": {
                        "whatsapp": {
                            "installed": True,
                            "targets": {
                                "com.whatsapp.media": {"available": True, "estimated_files": 5, "label": "Media"},
                            },
                        }
                    }
                }
            },
        }
        queue = build_acquisition_queue(report)
        self.assertEqual(queue["investigation_type"], "chat_investigation")
        self.assertGreater(queue["stage_count"], 0)


class QualityScoreTests(unittest.TestCase):
    def test_quality_score_and_chat_readiness(self) -> None:
        coverage = {
            "messaging": {
                "whatsapp": {"media": True, "database": False, "reason": "Android sandbox"},
            }
        }
        capability = {
            "messaging": {
                "whatsapp": {
                    "packages": {
                        "whatsapp": {
                            "installed": True,
                            "targets": {"com.whatsapp.media": {"available": True}},
                        }
                    }
                }
            }
        }
        readiness = build_chat_readiness_report(capability, coverage)
        self.assertIn("whatsapp", readiness["applications"])
        score = build_quality_score(coverage_report=coverage, capability_report=capability)
        self.assertGreaterEqual(score["score"], 0)
        self.assertLessEqual(score["score"], 100)


class DeviceProbeTests(unittest.TestCase):
    def test_probe_device_details(self) -> None:
        def fake_adb(command, timeout=None):
            cmd = str(command)
            if "ro.build.version.sdk" in cmd:
                return "36"
            if "adb_enabled" in cmd:
                return "1"
            if "which su" in cmd:
                return ""
            return "Unknown"

        details = probe_device_details(fake_adb, base_info={"model": "Edge"})
        self.assertEqual(details["model"], "Edge")
        self.assertEqual(details["api_level"], "36")
        self.assertEqual(details["usb_debugging"], "ENABLED")


class PluginRegistryTests(unittest.TestCase):
    def test_plugins_registered(self) -> None:
        keys = {plugin.key for plugin in AcquisitionPluginRegistry.list_plugins()}
        self.assertIn("root_plugin", keys)
        self.assertIn("cloud_import", keys)


class ProbePathTests(unittest.TestCase):
    def test_sandbox_path_marked(self) -> None:
        def fake_adb(command, timeout=None):
            if "echo OK" in str(command) or "[ -e" in str(command):
                return "OK"
            return ""

        result = _probe_artifact_path(fake_adb, "/data/data/com.whatsapp/databases", 5)
        self.assertEqual(result["reason_unavailable"], FAILURE_SANDBOX_RESTRICTED)


class ExtractionManagerIntelligentTests(unittest.TestCase):
    def test_run_full_acquisition_unchanged(self) -> None:
        from core.extraction_manager import ExtractionManager

        class FakeADB:
            def run_adb(self, command, timeout=None):
                return ""

            def get_device_info(self):
                return {"model": "T", "serial": "S", "manufacturer": "M", "android_version": "13", "battery": "100%", "storage": "1GB"}

        with tempfile.TemporaryDirectory() as tmp:
            manager = ExtractionManager(
                adb_manager=FakeADB(),
                case_path=str(Path(tmp)),
                device_id="device_1",
                case_number="CASE-7",
                db_path=str(Path(tmp) / "evidence.db"),
            )
            result = manager.run_full_acquisition()
            self.assertEqual(result["status"], "success")


if __name__ == "__main__":
    unittest.main()
