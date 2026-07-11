"""Phase 7.3.2: end-to-end acquisition -> System Framework wiring tests.

Runs a real ``ExtractionManager.run_acquisition(custom_stages=["system_artifacts"])``
against a fake ADB device and asserts that the raw ``dumpsys``/``getprop``/``df``
dumps are collected *and* automatically parsed into the framework tables
(``installed_applications``, ``device_information``, ``storage_information``)
via ``AcquisitionEngine._parse_system_after_acquisition`` -- the same
post-acquisition hook pattern already used for messaging and browser
artifacts. Every test uses an isolated, temp-file-backed database.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.extraction_manager import ExtractionManager
from database.repositories.device_repository import DeviceRepository
from database.repositories.installed_application_repository import InstalledApplicationRepository
from database.repositories.storage_repository import StorageRepository
from database.repositories.timeline_repository import TimelineRepository

_PACKAGES_DUMP = (
    "Packages:\n"
    "  Package [com.example.app] (abcd123):\n"
    "    versionName=1.0.0\n"
    "    firstInstallTime=2024-01-01 09:00:00\n"
    "    lastUpdateTime=2024-01-01 09:00:00\n"
)
_DF_DUMP = (
    "Filesystem     1K-blocks    Used Available Use% Mounted on\n"
    "/dev/block/dm-1 100000000 40000000  60000000  40% /storage/emulated/0\n"
)
_GETPROP_DUMP = "[ro.product.model]: [Pixel Test]\n[ro.product.manufacturer]: [Google]\n"


class _SystemArtifactsADBManager:
    """Fake device: resolvable storage root + canned dumpsys/getprop/df output."""

    def __init__(self) -> None:
        self.calls = []

    def run_adb(self, command, timeout=None):
        self.calls.append(list(command) if isinstance(command, list) else command.split())
        args = command if isinstance(command, list) else command.split()
        text = " ".join(str(a) for a in args)

        if "echo $EXTERNAL_STORAGE" in text:
            return "/storage/emulated/0"
        if args[:2] == ["shell", "dumpsys"] and args[2:3] == ["package"]:
            return _PACKAGES_DUMP
        if args == ["shell", "df"]:
            return _DF_DUMP
        if args == ["shell", "getprop"]:
            return _GETPROP_DUMP
        if args[:2] == ["shell", "dumpsys"]:
            return ""
        return ""


def _make_manager(tmp_dir: str, adb, case_number: str, db_path: str) -> ExtractionManager:
    return ExtractionManager(
        adb_manager=adb,
        case_path=str(Path(tmp_dir) / case_number),
        device_id="device_1",
        case_number=case_number,
        db_path=db_path,
    )


class SystemArtifactsAcquisitionIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = self._tmp_dir.name
        self.db_path = str(Path(self.tmp_dir) / "evidence.db")

    def test_system_artifacts_stage_writes_raw_dumps(self) -> None:
        adb = _SystemArtifactsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-SYS-ACQ-1", self.db_path)

        result = manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["results"]["system_artifacts"]["status"], "success")
        metadata_dir = manager.evidence_root / "system_metadata"
        self.assertTrue((metadata_dir / "packages.txt").exists())
        self.assertTrue((metadata_dir / "storage.txt").exists())
        self.assertTrue((metadata_dir / "properties.txt").exists())

    def test_full_pipeline_populates_application_device_storage_tables(self) -> None:
        adb = _SystemArtifactsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-SYS-ACQ-2", self.db_path)

        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        applications = InstalledApplicationRepository(self.db_path).filter(case_number="CASE-SYS-ACQ-2", device_uid="device_1")
        self.assertEqual({row["package_name"] for row in applications}, {"com.example.app"})

        device_info = DeviceRepository(self.db_path).filter(case_number="CASE-SYS-ACQ-2", device_uid="device_1")
        self.assertTrue(any(row["info_key"] == "model" and row["info_value"] == "Pixel Test" for row in device_info))

        volumes = StorageRepository(self.db_path).filter(case_number="CASE-SYS-ACQ-2", device_uid="device_1")
        self.assertEqual(len(volumes), 1)
        self.assertEqual(volumes[0]["mount_path"], "/storage/emulated/0")

    def test_full_pipeline_publishes_system_timeline_events(self) -> None:
        adb = _SystemArtifactsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-SYS-ACQ-3", self.db_path)

        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        timeline_repository = TimelineRepository(self.db_path)
        events = timeline_repository.filter(case_number="CASE-SYS-ACQ-3", device_uid="device_1", source="system")
        self.assertTrue(any(event["event_type"] == "application_installed" for event in events))

    def test_rerunning_acquisition_does_not_duplicate_application_rows(self) -> None:
        adb = _SystemArtifactsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-SYS-ACQ-4", self.db_path)

        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])
        manager.run_acquisition(profile="custom", custom_stages=["system_artifacts"])

        applications = InstalledApplicationRepository(self.db_path).filter(case_number="CASE-SYS-ACQ-4", device_uid="device_1")
        self.assertEqual(len(applications), 1)

    def test_quick_and_standard_profiles_include_system_artifacts_stage(self) -> None:
        from core.acquisition.profiles import resolve_stages

        quick_names = [stage.name for stage in resolve_stages("quick")]
        standard_names = [stage.name for stage in resolve_stages("standard")]
        self.assertIn("system_artifacts", quick_names)
        self.assertIn("system_artifacts", standard_names)


if __name__ == "__main__":
    unittest.main()
