"""Phase 10.1.2 production validation tests."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.acquisition.estimate import estimate_acquisition
from core.acquisition.stage_resolver import resolve_planned_stages
from core.android.acquisition_planner import AcquisitionPlanner
from core.android.android_profile import AndroidProfile
from core.android.storage_profiles import StorageLayout
from core.utils.subprocess_encoding import SUBPROCESS_TEXT_KWARGS


class SubprocessEncodingTests(unittest.TestCase):
    def test_subprocess_kwargs_use_utf8_replace(self) -> None:
        self.assertEqual(SUBPROCESS_TEXT_KWARGS["encoding"], "utf-8")
        self.assertEqual(SUBPROCESS_TEXT_KWARGS["errors"], "replace")

    def test_adb_manager_passes_utf8_encoding(self) -> None:
        from core.adb_manager import ADBManager

        manager = ADBManager(adb_path="adb")
        with patch.object(subprocess, "run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(
                args=["adb", "devices"],
                returncode=0,
                stdout="List of devices attached\n",
                stderr="",
            )
            with patch.object(type(manager), "adb_path", property(lambda self: "adb")):
                manager.run_adb(["devices"], timeout=5)
            _, kwargs = mock_run.call_args
            self.assertEqual(kwargs.get("encoding"), "utf-8")
            self.assertEqual(kwargs.get("errors"), "replace")


class StageResolverTests(unittest.TestCase):
    def test_telegram_stage_skipped_when_not_installed(self) -> None:
        capability = {
            "messaging": {
                "whatsapp": {"installed": True},
                "telegram": {"installed": False},
                "signal": {"installed": False},
                "messenger": {"installed": False},
                "instagram": {"installed": False},
            }
        }
        stages, skipped = resolve_planned_stages("chat_investigation", capability)
        self.assertIn("whatsapp_media", stages)
        self.assertNotIn("telegram_media", stages)
        self.assertIn("telegram_media", skipped)


class EstimateTests(unittest.TestCase):
    def test_zero_files_shows_pending_not_zero(self) -> None:
        report = {"storage_inventory": {"entries": []}, "messaging": {}}
        est = estimate_acquisition(report)
        self.assertEqual(est["estimated_files_display"], "Pending inventory")
        self.assertTrue(est.get("inventory_pending"))

    def test_uses_inventory_when_present(self) -> None:
        report = {
            "storage_inventory": {
                "total_estimated_files": 25,
                "total_estimated_bytes": 50_000_000,
                "entries": [{"accessible": True, "estimated_bytes": 50_000_000}],
            },
            "messaging": {},
        }
        est = estimate_acquisition(report)
        self.assertEqual(est["estimated_files"], 25)
        self.assertGreater(est["estimated_bytes"], 0)


class PlannerInventoryTests(unittest.TestCase):
    def test_skips_stage_without_inventory(self) -> None:
        profile = AndroidProfile(adb_capabilities={"shell": True, "storage": True})
        layout = StorageLayout()
        planner = AcquisitionPlanner(
            profile,
            layout,
            capability_report={"messaging": {"telegram": {"installed": False}}},
            enabled_stages=["telegram_media"],
        )
        plan = planner.build()
        self.assertEqual(plan.items[0].status, "skipped")


if __name__ == "__main__":
    unittest.main()
