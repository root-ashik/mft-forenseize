"""Phase 7.3.1: System Artifact Framework foundation tests.

No concrete :class:`~core.system.parser_base.SystemParser` exists yet --
these tests exercise the reusable framework itself: schema creation and
migration, repository CRUD/dedup, engine registration/execution plumbing,
the artifact builder, timeline preparation, and the bootstrap factory.
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import List

from core.system.analytics import SystemAnalytics
from core.system.bootstrap import create_system_engine
from core.system.engine import SystemEngine
from core.system.models import (
    AccountInfo,
    ApplicationPermission,
    BluetoothDevice,
    DeviceInfo,
    DownloadArtifact,
    InstalledApplication,
    MediaArtifact,
    ParsedSystemSource,
    RecentDocument,
    SimInfo,
    StorageVolume,
    SystemSource,
    SystemTimelineEvent,
    WifiNetwork,
)
from core.system.parser_base import ParsedSystemData, ParserContext, ParserSource, SystemParser
from core.system.registry import SystemRegistry
from core.system.search import SystemSearch
from database.mft_database import MFTDatabase
from database.repositories.account_repository import AccountRepository
from database.repositories.bluetooth_repository import BluetoothRepository
from database.repositories.device_repository import DeviceRepository
from database.repositories.download_repository import DownloadRepository
from database.repositories.installed_application_repository import InstalledApplicationRepository
from database.repositories.media_repository import DocumentRepository, MediaRepository
from database.repositories.permission_repository import PermissionRepository
from database.repositories.sim_repository import SimRepository
from database.repositories.storage_repository import StorageRepository
from database.repositories.system_event_repository import SystemEventRepository
from database.repositories.system_search_repository import SystemSearchFilters, SystemSearchRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.wifi_repository import WifiRepository


class _StubSystemParser(SystemParser):
    """Minimal concrete parser used only to exercise engine plumbing in tests."""

    source_key = "stub_source"
    display_name = "Stub System Source"

    def __init__(self, sources: List[ParserSource] | None = None, data: ParsedSystemData | None = None) -> None:
        self._sources = sources or []
        self._data = data or ParsedSystemData()

    def discover(self, context: ParserContext) -> List[ParserSource]:
        return self._sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return True

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedSystemData:
        return self._data


class SystemFrameworkSchemaTests(unittest.TestCase):
    """Schema creation and migration."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "system_schema.db")

    def test_fresh_database_creates_all_system_tables(self) -> None:
        MFTDatabase(self.db_path)
        conn = sqlite3.connect(self.db_path)
        try:
            existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        finally:
            conn.close()
        expected_tables = {
            "system_sources",
            "installed_applications",
            "application_permissions",
            "device_information",
            "storage_information",
            "wifi_networks",
            "bluetooth_devices",
            "accounts",
            "sim_information",
            "downloads_metadata",
            "recent_documents",
            "media_metadata",
            "system_events",
        }
        missing = expected_tables - existing
        self.assertFalse(missing, f"Missing system framework tables: {missing}")

    def test_migration_adds_system_tables_to_existing_database_missing_them(self) -> None:
        db_path = str(Path(self._tmp.name) / "legacy.db")
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE cases (case_id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()

        db = MFTDatabase(db_path)
        conn = sqlite3.connect(db_path)
        try:
            existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        finally:
            conn.close()
        self.assertIn("system_sources", existing)
        self.assertIn("installed_applications", existing)

    def test_migration_is_idempotent(self) -> None:
        db = MFTDatabase(self.db_path)
        conn = db._connect()
        try:
            db._migrate_system_phase731_schema(conn)
            db._migrate_system_phase731_schema(conn)
        finally:
            conn.close()

    def test_system_sources_unique_constraint(self) -> None:
        MFTDatabase(self.db_path)
        repo = SystemRepository(self.db_path)
        fields = {
            "case_number": "CASE-SYS-1",
            "device_uid": "DEV-SYS-1",
            "source_key": "stub_source",
            "external_source_id": "ext-1",
            "source_name": "Stub",
            "source_path": None,
            "evidence_id": None,
            "metadata_json": None,
            "created_at": "2024-01-01 00:00:00",
        }
        repo.insert(fields)
        with self.assertRaises(sqlite3.IntegrityError):
            repo.insert(fields)


class SystemRepositoryTests(unittest.TestCase):
    """Repository creation, CRUD, and dedup upsert."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "system_repos.db")
        MFTDatabase(self.db_path)
        self.source_repository = SystemRepository(self.db_path)
        self.case_number = "CASE-SYS-REPO"
        self.device_uid = "DEV-SYS-REPO"
        self.source_row = self.source_repository.insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "source_key": "stub_source",
                "external_source_id": "ext-source-1",
                "source_name": "Stub Source",
                "source_path": None,
                "evidence_id": None,
                "metadata_json": None,
                "created_at": "2024-01-01 00:00:00",
            }
        )
        self.scope = dict(
            case_number=self.case_number,
            device_uid=self.device_uid,
            source_key="stub_source",
            source_id=self.source_row["source_id"],
        )

    def test_installed_application_repository_upsert_and_dedup(self) -> None:
        repo = InstalledApplicationRepository(self.db_path)
        entry = InstalledApplication(external_application_id="pkg-1", package_name="com.example.app")
        _, created_first = repo.upsert(entry.to_fields(**self.scope))
        _, created_second = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(repo.count(self.case_number, self.device_uid), 1)

    def test_permission_repository_upsert(self) -> None:
        repo = PermissionRepository(self.db_path)
        entry = ApplicationPermission(external_permission_id="perm-1", package_name="com.example.app", permission_name="CAMERA")
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["permission_name"], "CAMERA")

    def test_device_repository_upsert(self) -> None:
        repo = DeviceRepository(self.db_path)
        entry = DeviceInfo(external_device_info_id="dev-1", info_key="model", info_value="Pixel")
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["info_value"], "Pixel")

    def test_storage_repository_upsert(self) -> None:
        repo = StorageRepository(self.db_path)
        entry = StorageVolume(external_storage_id="vol-1", mount_path="/storage/emulated/0", total_bytes=1000, free_bytes=500)
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["total_bytes"], 1000)

    def test_wifi_repository_upsert(self) -> None:
        repo = WifiRepository(self.db_path)
        entry = WifiNetwork(external_wifi_id="wifi-1", ssid="HomeNetwork")
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["ssid"], "HomeNetwork")

    def test_bluetooth_repository_upsert(self) -> None:
        repo = BluetoothRepository(self.db_path)
        entry = BluetoothDevice(external_bluetooth_id="bt-1", device_name="Headset", device_address="AA:BB:CC:DD:EE:FF")
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["device_address"], "AA:BB:CC:DD:EE:FF")

    def test_account_repository_upsert(self) -> None:
        repo = AccountRepository(self.db_path)
        entry = AccountInfo(external_account_id="acct-1", account_type="google.com", account_name="user@example.com")
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["account_name"], "user@example.com")

    def test_sim_repository_upsert(self) -> None:
        repo = SimRepository(self.db_path)
        entry = SimInfo(external_sim_id="sim-1", carrier_name="Carrier", sim_serial="12345")
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["carrier_name"], "Carrier")

    def test_download_repository_upsert(self) -> None:
        repo = DownloadRepository(self.db_path)
        entry = DownloadArtifact(external_download_id="dl-1", file_name="file.zip")
        row, created = repo.upsert(entry.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["file_name"], "file.zip")

    def test_document_and_media_repository_upsert(self) -> None:
        document_repo = DocumentRepository(self.db_path)
        media_repo = MediaRepository(self.db_path)
        doc_entry = RecentDocument(external_document_id="doc-1", file_name="report.pdf")
        media_entry = MediaArtifact(external_media_id="media-1", file_name="photo.jpg", media_type="jpg")
        doc_row, doc_created = document_repo.upsert(doc_entry.to_fields(**self.scope))
        media_row, media_created = media_repo.upsert(media_entry.to_fields(**self.scope))
        self.assertTrue(doc_created)
        self.assertTrue(media_created)
        self.assertEqual(doc_row["file_name"], "report.pdf")
        self.assertEqual(media_row["media_type"], "jpg")

    def test_system_event_repository_upsert(self) -> None:
        repo = SystemEventRepository(self.db_path)
        event = SystemTimelineEvent(
            external_event_id="evt-1",
            event_type="application_installed",
            title="Application Installed",
            event_timestamp_utc="2024-01-01 00:00:00",
            dedup_key="system:stub_source:application_installed:pkg-1",
        )
        row, created = repo.upsert(event.to_fields(**self.scope))
        self.assertTrue(created)
        self.assertEqual(row["event_type"], "application_installed")

    def test_system_search_repository_scaffolding_returns_empty_when_no_data(self) -> None:
        repo = SystemSearchRepository(self.db_path)
        filters = SystemSearchFilters(case_number=self.case_number)
        self.assertEqual(repo.search(filters), [])
        self.assertEqual(repo.count(filters), 0)

    def test_system_search_repository_finds_inserted_application(self) -> None:
        app_repo = InstalledApplicationRepository(self.db_path)
        app_repo.upsert(
            InstalledApplication(external_application_id="pkg-2", package_name="com.example.two").to_fields(**self.scope)
        )
        repo = SystemSearchRepository(self.db_path)
        filters = SystemSearchFilters(case_number=self.case_number, artifact_type="application")
        results = repo.search(filters)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["primary_text"], "com.example.two")
        self.assertEqual(repo.count(filters), 1)


class SystemEngineTests(unittest.TestCase):
    """Engine initialization, parser registration, artifact builder, timeline preparation."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "system_engine.db")
        self.case_number = "CASE-SYS-ENGINE"
        self.device_uid = "DEV-SYS-ENGINE"

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self._tmp.name))

    def test_engine_initializes_with_search_and_analytics(self) -> None:
        engine = SystemEngine(self.db_path)
        self.assertIsInstance(engine.registry, SystemRegistry)
        self.assertIsInstance(engine.search, SystemSearch)
        self.assertIsInstance(engine.analytics, SystemAnalytics)
        self.assertEqual(engine.list_registered_parsers(), [])

    def test_register_parser_and_lookup(self) -> None:
        engine = SystemEngine(self.db_path)
        parser = engine.register_parser(_StubSystemParser())
        self.assertIs(engine.registry.get("stub_source"), parser)
        self.assertEqual([p.source_key for p in engine.list_registered_parsers()], ["stub_source"])

    def test_execute_parser_with_no_sources_returns_zero_counts(self) -> None:
        engine = SystemEngine(self.db_path)
        engine.register_parser(_StubSystemParser(sources=[]))
        result = engine.execute_parser("stub_source", self._context())
        self.assertEqual(result["sources_processed"], 0)
        self.assertEqual(result["new_artifacts"], 0)
        self.assertEqual(result["timeline_events"], 0)

    def test_execute_parser_unregistered_source_key_raises(self) -> None:
        engine = SystemEngine(self.db_path)
        with self.assertRaises(KeyError):
            engine.execute_parser("does_not_exist", self._context())

    def test_execute_parser_stores_artifacts_via_builder(self) -> None:
        source = SystemSource(
            case_number=self.case_number,
            device_uid=self.device_uid,
            source_key="stub_source",
            external_source_id="stub-src-1",
            source_name="Stub Source",
        )
        parsed_source = ParsedSystemSource(
            source=source,
            applications=[InstalledApplication(external_application_id="pkg-1", package_name="com.example.app")],
            wifi_networks=[WifiNetwork(external_wifi_id="wifi-1", ssid="TestSSID")],
        )
        data = ParsedSystemData(sources=[parsed_source])
        engine = SystemEngine(self.db_path)
        engine.register_parser(_StubSystemParser(sources=[ParserSource(path="stub://one")], data=data))

        result = engine.execute_parser("stub_source", self._context(), publish_timeline=False)
        self.assertEqual(result["sources_processed"], 1)
        self.assertEqual(result["new_artifacts"], 2)

        sources = engine.list_sources(self.case_number, self.device_uid)
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["external_source_id"], "stub-src-1")

    def test_execute_parser_is_idempotent_on_rerun(self) -> None:
        source = SystemSource(
            case_number=self.case_number,
            device_uid=self.device_uid,
            source_key="stub_source",
            external_source_id="stub-src-2",
        )
        parsed_source = ParsedSystemSource(
            source=source,
            applications=[InstalledApplication(external_application_id="pkg-dedup", package_name="com.example.dedup")],
        )
        data = ParsedSystemData(sources=[parsed_source])
        engine = SystemEngine(self.db_path)
        engine.register_parser(_StubSystemParser(sources=[ParserSource(path="stub://one")], data=data))

        first = engine.execute_parser("stub_source", self._context(), publish_timeline=False)
        second = engine.execute_parser("stub_source", self._context(), publish_timeline=False)
        self.assertEqual(first["new_artifacts"], 1)
        self.assertEqual(second["new_artifacts"], 0)

    def test_publish_timeline_events_prepares_shared_timeline_and_system_events(self) -> None:
        source = SystemSource(
            case_number=self.case_number,
            device_uid=self.device_uid,
            source_key="stub_source",
            external_source_id="stub-src-3",
        )
        timeline_event = SystemTimelineEvent(
            external_event_id="evt-install-1",
            event_type="application_installed",
            title="Application Installed",
            event_timestamp_utc="2024-01-01 00:00:00",
            dedup_key="system:stub_source:application_installed:pkg-timeline",
            metadata={"source_key": "stub_source"},
        )
        parsed_source = ParsedSystemSource(
            source=source,
            applications=[InstalledApplication(external_application_id="pkg-timeline", package_name="com.example.timeline")],
        )
        data = ParsedSystemData(sources=[parsed_source], timeline_events=[timeline_event])
        engine = SystemEngine(self.db_path)
        engine.register_parser(_StubSystemParser(sources=[ParserSource(path="stub://one")], data=data))

        result = engine.execute_parser("stub_source", self._context(), publish_timeline=True)
        self.assertEqual(result["timeline_events"], 1)

        timeline_rows = engine.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, source="system"
        )
        self.assertEqual(len(timeline_rows), 1)
        self.assertEqual(timeline_rows[0]["event_type"], "application_installed")

        event_rows = engine.event_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertEqual(len(event_rows), 1)

    def test_publish_timeline_events_with_no_events_returns_zero(self) -> None:
        engine = SystemEngine(self.db_path)
        result = engine.publish_timeline_events(
            stored=engine.artifact_builder.store(ParsedSystemData()),
            context=self._context(),
            parsed_data=ParsedSystemData(),
        )
        self.assertEqual(result, 0)


class SystemBootstrapTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "system_bootstrap.db")

    def test_create_system_engine_registers_android_parser(self) -> None:
        engine = create_system_engine(self.db_path)
        self.assertIsInstance(engine, SystemEngine)
        self.assertEqual([p.source_key for p in engine.list_registered_parsers()], ["android_system"])

    def test_create_system_engine_can_register_additional_parser_afterwards(self) -> None:
        engine = create_system_engine(self.db_path)
        engine.register_parser(_StubSystemParser())
        self.assertEqual(len(engine.list_registered_parsers()), 2)


class SystemAnalyticsStubTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "system_analytics.db")
        MFTDatabase(self.db_path)
        self.analytics = SystemAnalytics(self.db_path)

    def test_stub_methods_return_default_empty_shapes(self) -> None:
        self.assertEqual(self.analytics.application_summary("CASE-A")["total_applications"], 0)
        self.assertEqual(self.analytics.device_summary("CASE-A")["snapshot_count"], 0)
        self.assertEqual(self.analytics.storage_summary("CASE-A")["volume_count"], 0)
        self.assertEqual(self.analytics.wifi_summary("CASE-A")["wifi_network_count"], 0)
        self.assertEqual(self.analytics.bluetooth_summary("CASE-A")["bluetooth_device_count"], 0)
        self.assertEqual(self.analytics.account_summary("CASE-A")["total_accounts"], 0)
        self.assertEqual(self.analytics.sim_summary("CASE-A")["sim_count"], 0)
        self.assertEqual(self.analytics.download_summary("CASE-A")["file_count"], 0)
        self.assertEqual(self.analytics.recent_document_summary("CASE-A")["document_count"], 0)
        self.assertEqual(self.analytics.media_summary("CASE-A")["media_count"], 0)

    def test_summary_aggregates_all_sections(self) -> None:
        summary = self.analytics.summary("CASE-A", "DEV-A")
        self.assertEqual(
            set(summary.keys()),
            {
                "case_number",
                "device_uid",
                "application_summary",
                "device_summary",
                "storage_summary",
                "wifi_summary",
                "bluetooth_summary",
                "account_summary",
                "sim_summary",
                "download_summary",
                "recent_document_summary",
                "media_summary",
            },
        )

    def test_overall_summary_is_an_alias_of_summary(self) -> None:
        self.assertEqual(
            set(self.analytics.overall_summary("CASE-A", "DEV-A").keys()),
            set(self.analytics.summary("CASE-A", "DEV-A").keys()),
        )


class SystemAnalyticsPhase732RealDataTests(unittest.TestCase):
    """Application/Device/Storage summaries are real aggregations once data exists."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "system_analytics_real.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-ANALYTICS-REAL"
        self.device_uid = "DEV-ANALYTICS-REAL"
        source_repository = SystemRepository(self.db_path)
        source_row = source_repository.insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "source_key": "android_system",
                "external_source_id": f"android-system-{self.device_uid}",
                "source_name": "Android Device System Artifacts",
                "source_path": None,
                "evidence_id": None,
                "metadata_json": None,
                "created_at": "2024-01-01 00:00:00",
            }
        )
        self.scope = dict(
            case_number=self.case_number,
            device_uid=self.device_uid,
            source_key="android_system",
            source_id=source_row["source_id"],
        )
        self.analytics = SystemAnalytics(self.db_path)

    def test_application_summary_reflects_installed_and_removed_applications(self) -> None:
        repo = InstalledApplicationRepository(self.db_path)
        repo.upsert(InstalledApplication(external_application_id="pkg-a", package_name="com.example.a").to_fields(**self.scope))
        repo.upsert(
            InstalledApplication(
                external_application_id="pkg-b", package_name="com.example.b", removed_flag=1
            ).to_fields(**self.scope)
        )

        summary = self.analytics.application_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["total_applications"], 1)
        self.assertEqual(summary["removed_applications"], 1)
        self.assertEqual({app["package_name"] for app in summary["applications"]}, {"com.example.a", "com.example.b"})

    def test_device_summary_reflects_device_info_rows(self) -> None:
        repo = DeviceRepository(self.db_path)
        repo.upsert(DeviceInfo(external_device_info_id="model", info_key="model", info_value="Pixel 7").to_fields(**self.scope))

        summary = self.analytics.device_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["snapshot_count"], 1)
        self.assertEqual(summary["device_info"][0]["info_value"], "Pixel 7")

    def test_storage_summary_aggregates_bytes_across_volumes(self) -> None:
        repo = StorageRepository(self.db_path)
        repo.upsert(
            StorageVolume(
                external_storage_id="vol-1", mount_path="/storage/emulated/0", total_bytes=1000, free_bytes=400
            ).to_fields(**self.scope)
        )
        repo.upsert(
            StorageVolume(
                external_storage_id="vol-2", mount_path="/storage/sdcard1", total_bytes=2000, free_bytes=100
            ).to_fields(**self.scope)
        )

        summary = self.analytics.storage_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["volume_count"], 2)
        self.assertEqual(summary["total_bytes"], 3000)
        self.assertEqual(summary["free_bytes"], 500)


if __name__ == "__main__":
    unittest.main()
