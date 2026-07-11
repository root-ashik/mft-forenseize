"""Phase 7.3.2: AndroidSystemParser Applications/Device Info/Storage tests.

Covers the pure ``readers.py`` text-parsing helpers and the
:class:`~core.system.parsers.android_system_parser.AndroidSystemParser`
discover/validate/parse contract for the three Phase 7.3.2 artifact
kinds -- installed applications (+ permissions), storage volumes, and
device information -- end-to-end through :class:`~core.system.engine.SystemEngine`
so the framework tables are actually populated, not just the in-memory
dataclasses.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.system.bootstrap import create_system_engine
from core.system.parser_base import ParserContext
from core.system.parsers import readers
from core.system.parsers.android_system_parser import AndroidSystemParser
from database.repositories.device_repository import DeviceRepository
from database.repositories.installed_application_repository import InstalledApplicationRepository
from database.repositories.permission_repository import PermissionRepository
from database.repositories.storage_repository import StorageRepository
from database.repositories.timeline_repository import TimelineRepository

_PACKAGES_DUMP = """\
Packages:
  Package [com.example.one] (abcd123):
    versionName=1.2.3
    firstInstallTime=2024-01-01 10:00:00
    lastUpdateTime=2024-02-01 10:00:00
    requested permissions:
      android.permission.CAMERA
      android.permission.INTERNET
    runtime permissions:
      android.permission.CAMERA: granted=true
  Package [com.example.two] (efgh456):
    versionName=4.5.6
    firstInstallTime=2023-05-05 08:00:00
    lastUpdateTime=2023-05-05 08:00:00
"""

_DF_DUMP = """\
Filesystem     1K-blocks    Used Available Use% Mounted on
/dev/block/dm-1 100000000 40000000  60000000  40% /storage/emulated/0
/dev/fuse        5000000   1000000   4000000  20% /storage/self/primary
"""

_GETPROP_DUMP = """\
[ro.product.model]: [Pixel 7]
[ro.product.manufacturer]: [Google]
[ro.product.brand]: [google]
[ro.build.version.release]: [14]
[ro.build.version.sdk]: [34]
[ro.serialno]: [SERIAL123]
[gsm.sim.state]: [READY]
[gsm.operator.alpha]: [Test Carrier]
[gsm.sim.operator.numeric]: [310260]
"""


class ReadersUnitTests(unittest.TestCase):
    """Pure parsing helpers -- no database, no filesystem."""

    def test_parse_dumpsys_packages_extracts_applications_and_permissions(self) -> None:
        apps, permissions = readers.parse_dumpsys_packages(_PACKAGES_DUMP)
        self.assertEqual(len(apps), 2)
        by_name = {app["package_name"]: app for app in apps}
        self.assertEqual(by_name["com.example.one"]["version_name"], "1.2.3")
        self.assertEqual(by_name["com.example.one"]["install_time"], "2024-01-01 10:00:00")
        self.assertEqual(by_name["com.example.one"]["update_time"], "2024-02-01 10:00:00")
        self.assertEqual(by_name["com.example.two"]["version_name"], "4.5.6")

        perm_names = {(perm["package_name"], perm["permission_name"]) for perm in permissions}
        self.assertIn(("com.example.one", "android.permission.CAMERA"), perm_names)
        granted = {perm["permission_name"]: perm["granted_flag"] for perm in permissions if perm["package_name"] == "com.example.one"}
        self.assertEqual(granted["android.permission.CAMERA"], 1)

    def test_parse_dumpsys_packages_handles_empty_input(self) -> None:
        apps, permissions = readers.parse_dumpsys_packages("")
        self.assertEqual(apps, [])
        self.assertEqual(permissions, [])

    def test_parse_df_output_converts_1k_blocks_to_bytes(self) -> None:
        volumes = readers.parse_df_output(_DF_DUMP)
        self.assertEqual(len(volumes), 2)
        primary = next(v for v in volumes if v["mount_path"] == "/storage/emulated/0")
        self.assertEqual(primary["total_bytes"], 100000000 * 1024)
        self.assertEqual(primary["free_bytes"], 60000000 * 1024)

    def test_parse_df_output_skips_header_and_malformed_lines(self) -> None:
        volumes = readers.parse_df_output("Filesystem 1K-blocks Used Available Use% Mounted\nnot-enough-columns\n")
        self.assertEqual(volumes, [])

    def test_parse_getprop_builds_property_dict(self) -> None:
        properties = readers.parse_getprop(_GETPROP_DUMP)
        self.assertEqual(properties["ro.product.model"], "Pixel 7")
        self.assertEqual(properties["ro.build.version.sdk"], "34")

    def test_device_info_from_properties_maps_known_keys_only(self) -> None:
        properties = readers.parse_getprop(_GETPROP_DUMP)
        entries = readers.device_info_from_properties(properties)
        by_key = {entry["info_key"]: entry["info_value"] for entry in entries}
        self.assertEqual(by_key["model"], "Pixel 7")
        self.assertEqual(by_key["manufacturer"], "Google")
        self.assertEqual(by_key["android_version"], "14")
        self.assertEqual(by_key["serial_number"], "SERIAL123")
        # gsm.* SIM properties are handled by parse_sim_properties, not surfaced here.
        self.assertNotIn("sim_state", by_key)


class AndroidSystemParserPhase732Tests(unittest.TestCase):
    """Discover/validate/parse for Applications, Device Info, and Storage."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.case_number = "CASE-ANDROID-SYS"
        self.device_uid = "DEV-ANDROID-SYS"
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.metadata_dir = self.evidence_root / "system_metadata"
        self.metadata_dir.mkdir(parents=True)
        self.parser = AndroidSystemParser()

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self.evidence_root))

    def _write(self, filename: str, content: str) -> None:
        (self.metadata_dir / filename).write_text(content, encoding="utf-8")

    def test_discover_only_returns_sources_for_files_that_exist(self) -> None:
        self._write("packages.txt", _PACKAGES_DUMP)
        sources = self.parser.discover(self._context())
        kinds = {source.metadata.get("kind") for source in sources}
        self.assertIn("packages", kinds)
        self.assertNotIn("storage", kinds)
        self.assertNotIn("wifi", kinds)

    def test_validate_rejects_missing_path(self) -> None:
        from core.system.parser_base import ParserSource

        context = self._context()
        self.assertFalse(self.parser.validate(context, ParserSource(path=str(self.metadata_dir / "missing.txt"))))

    def test_parse_unknown_kind_returns_warning(self) -> None:
        from core.system.parser_base import ParserSource

        self._write("packages.txt", _PACKAGES_DUMP)
        source = ParserSource(path=str(self.metadata_dir / "packages.txt"), metadata={"kind": "not_a_real_kind"})
        result = self.parser.parse(self._context(), source)
        self.assertEqual(len(result.sources), 0)
        self.assertTrue(result.warnings)

    def test_parse_packages_produces_applications_and_permissions(self) -> None:
        self._write("packages.txt", _PACKAGES_DUMP)
        sources = self.parser.discover(self._context())
        packages_source = next(s for s in sources if s.metadata["kind"] == "packages")
        parsed = self.parser.parse(self._context(), packages_source)
        self.assertEqual(len(parsed.sources), 1)
        applications = parsed.sources[0].applications
        self.assertEqual({app.package_name for app in applications}, {"com.example.one", "com.example.two"})
        self.assertTrue(parsed.sources[0].permissions)

    def test_parse_storage_produces_volumes(self) -> None:
        self._write("storage.txt", _DF_DUMP)
        sources = self.parser.discover(self._context())
        storage_source = next(s for s in sources if s.metadata["kind"] == "storage")
        parsed = self.parser.parse(self._context(), storage_source)
        volumes = parsed.sources[0].storage_volumes
        self.assertEqual(len(volumes), 2)
        self.assertIn("/storage/emulated/0", {v.mount_path for v in volumes})

    def test_parse_device_profile_produces_device_info(self) -> None:
        self._write("properties.txt", _GETPROP_DUMP)
        sources = self.parser.discover(self._context())
        profile_source = next(s for s in sources if s.metadata["kind"] == "device_profile")
        parsed = self.parser.parse(self._context(), profile_source)
        info_by_key = {entry.info_key: entry.info_value for entry in parsed.sources[0].device_info}
        self.assertEqual(info_by_key["model"], "Pixel 7")
        self.assertEqual(info_by_key["android_version"], "14")

    def test_every_artifact_shares_one_android_system_source_identity(self) -> None:
        self._write("packages.txt", _PACKAGES_DUMP)
        self._write("storage.txt", _DF_DUMP)
        sources = self.parser.discover(self._context())
        external_ids = set()
        for source in sources:
            parsed = self.parser.parse(self._context(), source)
            for parsed_source in parsed.sources:
                external_ids.add(parsed_source.source.external_source_id)
        self.assertEqual(external_ids, {f"android-system-{self.device_uid}"})


class SystemPipelineEndToEndTests(unittest.TestCase):
    """Full discover -> parse -> store -> timeline flow via SystemEngine/bootstrap."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "system_e2e.db")
        self.case_number = "CASE-SYS-E2E"
        self.device_uid = "DEV-SYS-E2E"
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.metadata_dir = self.evidence_root / "system_metadata"
        self.metadata_dir.mkdir(parents=True)
        (self.metadata_dir / "packages.txt").write_text(_PACKAGES_DUMP, encoding="utf-8")
        (self.metadata_dir / "storage.txt").write_text(_DF_DUMP, encoding="utf-8")
        (self.metadata_dir / "properties.txt").write_text(_GETPROP_DUMP, encoding="utf-8")

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self.evidence_root))

    def test_execute_parser_populates_all_phase_732_tables(self) -> None:
        engine = create_system_engine(self.db_path)
        result = engine.execute_parser("android_system", self._context(), publish_timeline=True)
        # packages.txt + storage.txt + properties.txt (which yields both a
        # "device_profile" and a "sim" source, since gsm.sim.state is present).
        self.assertEqual(result["sources_processed"], 4)
        self.assertGreater(result["new_artifacts"], 0)

        app_repo = InstalledApplicationRepository(self.db_path)
        device_repo = DeviceRepository(self.db_path)
        storage_repo = StorageRepository(self.db_path)
        permission_repo = PermissionRepository(self.db_path)

        applications = app_repo.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual({row["package_name"] for row in applications}, {"com.example.one", "com.example.two"})

        device_info = device_repo.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertTrue(any(row["info_key"] == "model" and row["info_value"] == "Pixel 7" for row in device_info))

        volumes = storage_repo.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(volumes), 2)

        permissions = permission_repo.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertTrue(permissions)

    def test_rerunning_parser_does_not_duplicate_rows(self) -> None:
        engine = create_system_engine(self.db_path)
        engine.execute_parser("android_system", self._context(), publish_timeline=True)
        first_count = InstalledApplicationRepository(self.db_path).count(self.case_number, self.device_uid)

        second_engine = create_system_engine(self.db_path)
        second_engine.execute_parser("android_system", self._context(), publish_timeline=True)
        second_count = InstalledApplicationRepository(self.db_path).count(self.case_number, self.device_uid)

        self.assertEqual(first_count, 2)
        self.assertEqual(second_count, 2)

    def test_application_installed_timeline_events_published(self) -> None:
        engine = create_system_engine(self.db_path)
        engine.execute_parser("android_system", self._context(), publish_timeline=True)

        timeline_repository = TimelineRepository(self.db_path)
        events = timeline_repository.filter(case_number=self.case_number, device_uid=self.device_uid, source="system")
        event_types = {event["event_type"] for event in events}
        self.assertIn("application_installed", event_types)


if __name__ == "__main__":
    unittest.main()
