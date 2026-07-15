"""Phase 10.1 — Universal Android Acquisition Engine tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.android.acquisition_planner import AcquisitionPlanner
from core.android.android_profile import AndroidProfile
from core.android.capability_matrix import evaluate_collector_support
from core.android.compatibility_engine import CompatibilityEngine
from core.android.compatibility_report import build_compatibility_report, write_compatibility_report
from core.android.manufacturer_profiles import resolve_manufacturer_profile
from core.android.path_providers import BrowserPathProvider, WhatsAppPathProvider
from core.android.plan_progress import PlanProgressCalculator
from core.android.storage_discovery import StorageDiscovery
from core.android.storage_profiles import StorageLayout, StorageVolume
from core.android.version_profiles import VERSION_TEST_MATRIX, resolve_version_profile
from core.acquisition.discovery_inventory import discovery_paths_from_layout
from core.messaging.whatsapp_config import WHATSAPP_PACKAGES, artifact_targets


class ManufacturerProfileTests(unittest.TestCase):
    def test_resolve_samsung(self) -> None:
        profile = resolve_manufacturer_profile("samsung", "samsung")
        self.assertEqual(profile.key, "samsung")

    def test_resolve_motorola(self) -> None:
        profile = resolve_manufacturer_profile("motorola", "moto")
        self.assertEqual(profile.key, "motorola")

    def test_resolve_generic_fallback(self) -> None:
        profile = resolve_manufacturer_profile("unknown_oem", "")
        self.assertEqual(profile.key, "generic")


class VersionProfileTests(unittest.TestCase):
    def test_android_14_sdk(self) -> None:
        profile = resolve_version_profile(34)
        self.assertEqual(profile.key, "android_14")
        self.assertTrue(profile.scoped_storage_enforced)

    def test_test_matrix_covers_android_10_to_15(self) -> None:
        for key in ("android_10", "android_11", "android_12", "android_13", "android_14", "android_15"):
            self.assertIn(key, VERSION_TEST_MATRIX)


class StorageDiscoveryTests(unittest.TestCase):
    def test_discovers_primary_root_from_external_storage(self) -> None:
        def run_adb(command, timeout=None):
            if command == ["shell", "echo", "$EXTERNAL_STORAGE"]:
                return "/storage/emulated/0"
            if command[:3] == ["shell", "test", "-d"]:
                return "OK"
            if command == ["shell", "mount"]:
                return "/dev/fuse /storage/emulated/0 fuse rw"
            if command == ["shell", "ls", "/storage"]:
                return "emulated"
            return ""

        profile = AndroidProfile(manufacturer="motorola", brand="motorola", sdk=33)
        manufacturer = resolve_manufacturer_profile("motorola", "motorola")
        layout = StorageDiscovery(run_adb, profile, manufacturer, timeout=5).discover()
        self.assertEqual(layout.primary_root, "/storage/emulated/0")

    def test_discovery_paths_from_layout(self) -> None:
        layout = StorageLayout(
            primary_root="/storage/emulated/0",
            volumes=[StorageVolume(path="/storage/ABCD-1234", accessible=True, volume_type="removable")],
        )
        paths = discovery_paths_from_layout(layout)
        self.assertIn("/storage/emulated/0/Download", paths)
        self.assertIn("/storage/ABCD-1234/DCIM", paths)


class PathProviderTests(unittest.TestCase):
    def test_whatsapp_paths_use_all_storage_roots(self) -> None:
        profile = AndroidProfile(manufacturer="samsung", brand="samsung", sdk=33)
        layout = StorageLayout(
            primary_root="/storage/emulated/0",
            volumes=[StorageVolume(path="/storage/ABCD-1234", accessible=True, volume_type="removable")],
        )
        manufacturer = resolve_manufacturer_profile("samsung", "samsung")
        provider = WhatsAppPathProvider(profile, layout, manufacturer)
        package = WHATSAPP_PACKAGES["com.whatsapp"]
        targets = provider.artifact_targets(package)
        media_target = next(t for t in targets if t.key.endswith(".media"))
        self.assertTrue(any("/storage/ABCD-1234/" in path for path in media_target.remote_paths))

    def test_config_delegates_to_provider_when_profile_present(self) -> None:
        profile = AndroidProfile(manufacturer="motorola", brand="motorola", sdk=30)
        layout = StorageLayout(primary_root="/storage/emulated/0")
        package = WHATSAPP_PACKAGES["com.whatsapp"]
        legacy = artifact_targets("/storage/emulated/0", package)
        dynamic = artifact_targets(
            "/storage/emulated/0",
            package,
            android_profile=profile,
            storage_layout=layout,
        )
        self.assertEqual(len(dynamic), len(legacy))

    def test_browser_provider_includes_manufacturer_browser(self) -> None:
        profile = AndroidProfile(manufacturer="samsung", brand="samsung", sdk=33)
        layout = StorageLayout(primary_root="/storage/emulated/0")
        manufacturer = resolve_manufacturer_profile("samsung", "samsung")
        paths = BrowserPathProvider(profile, layout, manufacturer).candidate_paths()
        self.assertIn("com.sec.android.app.sbrowser", paths)


class CapabilityMatrixTests(unittest.TestCase):
    def test_whatsapp_supported_with_storage_capability(self) -> None:
        profile = AndroidProfile(
            sdk=33,
            adb_capabilities={"shell": True, "storage": True, "packages": True},
        )
        result = evaluate_collector_support(profile, "whatsapp_media")
        self.assertTrue(result["supported"])

    def test_collector_skipped_without_shell(self) -> None:
        profile = AndroidProfile(adb_capabilities={"shell": False})
        result = evaluate_collector_support(profile, "whatsapp_media")
        self.assertFalse(result["supported"])


class AcquisitionPlannerTests(unittest.TestCase):
    def test_builds_plan_for_enabled_stages(self) -> None:
        profile = AndroidProfile(manufacturer="motorola", sdk=33, adb_capabilities={"shell": True, "storage": True})
        layout = StorageLayout(primary_root="/storage/emulated/0")
        capability = {
            "messaging": {
                "whatsapp": {
                    "installed": True,
                    "packages": {
                        "whatsapp": {
                            "installed": True,
                            "targets": {
                                "com.whatsapp.media": {
                                    "available": True,
                                    "estimated_files": 5,
                                    "paths": [{"path": "/storage/emulated/0/WhatsApp", "accessible": True}],
                                }
                            },
                        }
                    },
                }
            }
        }
        planner = AcquisitionPlanner(
            profile,
            layout,
            capability_report=capability,
            discovery_summary={"whatsapp_media": {"file_count": 5, "roots": ["/storage/emulated/0/WhatsApp"]}},
            enabled_stages=["whatsapp_media", "downloads"],
        )
        plan = planner.build()
        self.assertEqual(len(plan.items), 2)
        self.assertEqual(plan.items[0].status, "planned")

    def test_builds_plan_from_discovery_inventory(self) -> None:
        profile = AndroidProfile(adb_capabilities={"shell": True, "storage": True})
        layout = StorageLayout(primary_root="/storage/emulated/0")
        inventory = {
            "entries": [
                {
                    "path": "/storage/emulated/0/Download",
                    "accessible": True,
                    "estimated_files": 42,
                    "estimated_bytes": 9000,
                }
            ]
        }
        planner = AcquisitionPlanner(
            profile,
            layout,
            discovery_inventory=inventory,
            enabled_stages=["downloads"],
        )
        plan = planner.build()
        self.assertEqual(plan.items[0].estimated_files, 42)
        self.assertEqual(plan.items[0].estimated_bytes, 9000)
        self.assertEqual(plan.items[0].status, "planned")


class PlanProgressTests(unittest.TestCase):
    def test_progress_from_planned_bytes(self) -> None:
        profile = AndroidProfile(adb_capabilities={"shell": True, "storage": True})
        layout = StorageLayout()
        inventory = {
            "entries": [
                {"path": "/storage/emulated/0/Download", "accessible": True, "estimated_files": 10, "estimated_bytes": 1000}
            ]
        }
        planner = AcquisitionPlanner(
            profile,
            layout,
            discovery_inventory=inventory,
            enabled_stages=["downloads"],
        )
        plan = planner.build()
        calc = PlanProgressCalculator(plan)
        percent_mid = calc.update(bytes_done=500, files_done=5)
        self.assertGreater(percent_mid, calc._execute_start)
        self.assertLessEqual(percent_mid, calc._execute_end)
        self.assertEqual(calc.stage_percent(), 50)


class CompatibilityReportTests(unittest.TestCase):
    def test_write_compatibility_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = AndroidProfile(manufacturer="motorola", android_version="13", sdk=33)
            layout = StorageLayout(primary_root="/storage/emulated/0")
            payload = build_compatibility_report(
                profile,
                layout,
                enabled_stages=["whatsapp_media", "downloads"],
            )
            path = write_compatibility_report(root, payload)
            self.assertTrue(path.exists())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["manufacturer"], "motorola")
            self.assertIn("supported_collectors", data)
            self.assertIn("recommendations", data)


class CompatibilityEngineTests(unittest.TestCase):
    def test_build_profile_from_getprop(self) -> None:
        def run_adb(command, timeout=None):
            mapping = {
                "ro.product.manufacturer": "motorola",
                "ro.product.brand": "motorola",
                "ro.product.model": "moto g",
                "ro.product.device": "fogo",
                "ro.build.version.release": "14",
                "ro.build.version.sdk": "34",
                "ro.build.fingerprint": "motorola/fogo",
                "ro.build.version.security_patch": "2024-01-01",
                "ro.product.cpu.abi": "arm64-v8a",
            }
            if command == ["shell", "echo", "OK"]:
                return "OK"
            if command == ["shell", "pm", "list", "packages"]:
                return "package:com.whatsapp"
            if command == ["shell", "echo", "$EXTERNAL_STORAGE"]:
                return "/storage/emulated/0"
            if command == ["shell", "ls", "/sdcard"]:
                return "Download"
            if len(command) >= 3 and command[0] == "shell" and command[1] == "getprop":
                return mapping.get(command[2], "")
            if command == ["shell", "pm", "list", "users"]:
                return "UserInfo{0:Owner:13} running"
            return ""

        engine = CompatibilityEngine(run_adb, timeout=5)
        profile = engine.build()
        self.assertEqual(profile.manufacturer_key, "motorola")
        self.assertEqual(profile.sdk, 34)
        self.assertTrue(profile.adb_capabilities.get("shell"))


if __name__ == "__main__":
    unittest.main()
