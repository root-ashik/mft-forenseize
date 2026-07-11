"""Phase 7.3.3: SystemSearchRepository / SystemAnalytics / SystemCorrelationEngine tests.

Covers repository-driven search & filtering across the seven Phase 7.3.3
artifact types, real (non-hardcoded) analytics aggregations, and the four
new cross-framework correlations (Downloads<->Messaging Attachments,
Media<->Browser Downloads, Accounts<->Messaging Applications,
Wi-Fi<->Browser Timeline).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.system.analytics import SystemAnalytics
from core.system.correlation import SystemCorrelationEngine
from core.system.models import (
    AccountInfo,
    BluetoothDevice,
    DownloadArtifact,
    MediaArtifact,
    RecentDocument,
    SimInfo,
    WifiNetwork,
)
from database.mft_database import MFTDatabase
from database.repositories.account_repository import AccountRepository
from database.repositories.bluetooth_repository import BluetoothRepository
from database.repositories.download_repository import DownloadRepository
from database.repositories.media_repository import DocumentRepository, MediaRepository
from database.repositories.sim_repository import SimRepository
from database.repositories.system_search_repository import SystemSearchFilters, SystemSearchRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.wifi_repository import WifiRepository


class _SystemFixtureTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "phase733_search.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-733-SEARCH"
        self.device_uid = "DEV-733-SEARCH"
        source_row = SystemRepository(self.db_path).insert(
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

    def _raw_connection(self):
        return MFTDatabase(self.db_path)._connect()


class SystemSearchPhase733Tests(_SystemFixtureTestCase):
    def setUp(self) -> None:
        super().setUp()
        WifiRepository(self.db_path).upsert(
            WifiNetwork(external_wifi_id="wifi-1", ssid="HomeWifi", security_type="WPA2").to_fields(**self.scope)
        )
        BluetoothRepository(self.db_path).upsert(
            BluetoothDevice(external_bluetooth_id="bt-1", device_name="Car Stereo", device_address="AA:BB:CC:DD:EE:FF").to_fields(
                **self.scope
            )
        )
        AccountRepository(self.db_path).upsert(
            AccountInfo(external_account_id="acct-1", account_type="com.google", account_name="alice@gmail.com").to_fields(
                **self.scope
            )
        )
        SimRepository(self.db_path).upsert(
            SimInfo(external_sim_id="sim-1", carrier_name="Test Carrier", phone_number="+15551234567").to_fields(**self.scope)
        )
        DownloadRepository(self.db_path).upsert(
            DownloadArtifact(external_download_id="dl-1", file_name="invoice.pdf", file_path="/sdcard/Download/invoice.pdf").to_fields(
                **self.scope
            )
        )
        DocumentRepository(self.db_path).upsert(
            RecentDocument(external_document_id="doc-1", file_name="report.docx").to_fields(**self.scope)
        )
        MediaRepository(self.db_path).upsert(
            MediaArtifact(external_media_id="media-1", file_name="beach.jpg", media_type="image").to_fields(**self.scope)
        )
        self.repo = SystemSearchRepository(self.db_path)

    def test_each_artifact_type_is_individually_searchable(self) -> None:
        for artifact_type, expected_primary_text in (
            ("wifi", "HomeWifi"),
            ("bluetooth", "Car Stereo"),
            ("account", "alice@gmail.com"),
            ("sim", "Test Carrier"),
            ("download", "invoice.pdf"),
            ("document", "report.docx"),
            ("media", "beach.jpg"),
        ):
            filters = SystemSearchFilters(case_number=self.case_number, artifact_type=artifact_type)
            results = self.repo.search(filters)
            self.assertEqual(len(results), 1, f"expected exactly one {artifact_type} hit")
            self.assertEqual(results[0]["primary_text"], expected_primary_text)
            self.assertEqual(self.repo.count(filters), 1)

    def test_keyword_search_matches_across_all_artifact_types(self) -> None:
        filters = SystemSearchFilters(case_number=self.case_number, keyword="Car Stereo")
        results = self.repo.search(filters)
        self.assertEqual({row["artifact_type"] for row in results}, {"bluetooth"})

    def test_unscoped_search_returns_all_seven_new_artifact_types(self) -> None:
        filters = SystemSearchFilters(case_number=self.case_number)
        results = self.repo.search(filters, limit=100)
        found_types = {row["artifact_type"] for row in results}
        self.assertEqual(found_types, {"wifi", "bluetooth", "account", "sim", "download", "document", "media"})

    def test_device_uid_filter_excludes_other_devices(self) -> None:
        filters = SystemSearchFilters(case_number=self.case_number, device_uid="some-other-device")
        self.assertEqual(self.repo.search(filters), [])

    def test_never_returns_rows_outside_requested_case(self) -> None:
        filters = SystemSearchFilters(case_number="UNRELATED-CASE")
        self.assertEqual(self.repo.search(filters), [])
        self.assertEqual(self.repo.count(filters), 0)


class SystemAnalyticsPhase733Tests(_SystemFixtureTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.analytics = SystemAnalytics(self.db_path)

    def test_wifi_summary_counts_configured_and_connected_networks(self) -> None:
        WifiRepository(self.db_path).upsert(
            WifiNetwork(
                external_wifi_id="wifi-1",
                ssid="HomeWifi",
                security_type="WPA2",
                metadata={"configured": True, "is_connected": True, "priority": 5},
            ).to_fields(**self.scope)
        )
        WifiRepository(self.db_path).upsert(
            WifiNetwork(
                external_wifi_id="wifi-2", ssid="CafeWifi", security_type="OPEN", metadata={"configured": False, "is_connected": False}
            ).to_fields(**self.scope)
        )
        summary = self.analytics.wifi_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["wifi_network_count"], 2)
        self.assertEqual(summary["configured_network_count"], 1)
        self.assertEqual(summary["currently_connected_count"], 1)
        self.assertEqual(summary["by_security_type"], {"WPA2": 1, "OPEN": 1})

    def test_bluetooth_summary_counts_paired_and_by_manufacturer(self) -> None:
        BluetoothRepository(self.db_path).upsert(
            BluetoothDevice(
                external_bluetooth_id="bt-1",
                device_name="Car Stereo",
                device_address="3C:5A:B4:11:22:33",
                metadata={"bond_state": "BONDED", "manufacturer": "Google", "is_connected": True},
            ).to_fields(**self.scope)
        )
        summary = self.analytics.bluetooth_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["bluetooth_device_count"], 1)
        self.assertEqual(summary["paired_device_count"], 1)
        self.assertEqual(summary["currently_connected_count"], 1)
        self.assertEqual(summary["by_manufacturer"], {"Google": 1})

    def test_account_summary_groups_by_provider(self) -> None:
        AccountRepository(self.db_path).upsert(
            AccountInfo(
                external_account_id="acct-1", account_type="com.google", account_name="alice@gmail.com", metadata={"provider": "Google"}
            ).to_fields(**self.scope)
        )
        AccountRepository(self.db_path).upsert(
            AccountInfo(
                external_account_id="acct-2", account_type="com.whatsapp", account_name="+1555", metadata={"provider": "WhatsApp"}
            ).to_fields(**self.scope)
        )
        summary = self.analytics.account_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["total_accounts"], 2)
        self.assertEqual(summary["by_provider"], {"Google": 1, "WhatsApp": 1})

    def test_sim_summary_counts_active_and_roaming(self) -> None:
        SimRepository(self.db_path).upsert(
            SimInfo(
                external_sim_id="sim-1",
                carrier_name="Carrier A",
                metadata={"active_state": True, "roaming_state": True, "slot": 0},
            ).to_fields(**self.scope)
        )
        SimRepository(self.db_path).upsert(
            SimInfo(external_sim_id="sim-2", carrier_name=None, metadata={"active_state": False, "slot": 1}).to_fields(**self.scope)
        )
        summary = self.analytics.sim_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["sim_count"], 2)
        self.assertEqual(summary["active_sim_count"], 1)
        self.assertEqual(summary["roaming_sim_count"], 1)

    def test_download_summary_counts_completion_states_and_bytes(self) -> None:
        DownloadRepository(self.db_path).upsert(
            DownloadArtifact(
                external_download_id="dl-1", file_name="a.pdf", file_size=100, metadata={"completion_state": "completed", "mime_type": "application/pdf"}
            ).to_fields(**self.scope)
        )
        DownloadRepository(self.db_path).upsert(
            DownloadArtifact(
                external_download_id="dl-2", file_name="b.mp4.part", file_size=50, metadata={"completion_state": "interrupted"}
            ).to_fields(**self.scope)
        )
        summary = self.analytics.download_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["file_count"], 2)
        self.assertEqual(summary["total_bytes"], 150)
        self.assertEqual(summary["completed_count"], 1)
        self.assertEqual(summary["interrupted_count"], 1)

    def test_recent_document_summary_groups_by_extension(self) -> None:
        DocumentRepository(self.db_path).upsert(
            RecentDocument(external_document_id="doc-1", file_name="report.pdf", metadata={"extension": "pdf"}).to_fields(**self.scope)
        )
        DocumentRepository(self.db_path).upsert(
            RecentDocument(external_document_id="doc-2", file_name="notes.docx", metadata={"extension": "docx"}).to_fields(**self.scope)
        )
        summary = self.analytics.recent_document_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["document_count"], 2)
        self.assertEqual(summary["by_extension"], {"pdf": 1, "docx": 1})

    def test_media_summary_counts_gps_tagged_media(self) -> None:
        MediaRepository(self.db_path).upsert(
            MediaArtifact(
                external_media_id="media-1",
                file_name="beach.jpg",
                media_type="image",
                metadata={"gps": {"latitude": 1.0, "longitude": 2.0}},
            ).to_fields(**self.scope)
        )
        MediaRepository(self.db_path).upsert(
            MediaArtifact(external_media_id="media-2", file_name="clip.mp4", media_type="video", metadata={}).to_fields(**self.scope)
        )
        summary = self.analytics.media_summary(self.case_number, self.device_uid)
        self.assertEqual(summary["media_count"], 2)
        self.assertEqual(summary["with_gps_count"], 1)
        self.assertEqual(summary["by_media_type"], {"image": 1, "video": 1})

    def test_overall_summary_contains_every_section_with_no_hardcoded_counts(self) -> None:
        summary = self.analytics.overall_summary(self.case_number, self.device_uid)
        for key in (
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
        ):
            self.assertIn(key, summary)
        # Genuinely empty case -> every count must be zero, not a placeholder.
        self.assertEqual(summary["wifi_summary"]["wifi_network_count"], 0)
        self.assertEqual(summary["download_summary"]["file_count"], 0)


class SystemCorrelationPhase733Tests(_SystemFixtureTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.correlation = SystemCorrelationEngine(self.db_path)

    def _insert_conversation(self, app_key: str, conversation_name: str = "Conv") -> int:
        conn = self._raw_connection()
        try:
            cursor = conn.execute(
                """
                INSERT INTO conversations (case_number, device_uid, app_key, external_conversation_id, conversation_name,
                                            conversation_type, created_time, evidence_id, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, 'private', NULL, NULL, NULL, '2024-01-01 00:00:00')
                """,
                (self.case_number, self.device_uid, app_key, f"ext-{app_key}", conversation_name),
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    def _insert_message_with_attachment(self, conversation_id: int, app_key: str, filename: str, timestamp: str) -> None:
        conn = self._raw_connection()
        try:
            cursor = conn.execute(
                """
                INSERT INTO messages (case_number, device_uid, conversation_id, app_key, external_message_id,
                                       timestamp_utc, message_type, body, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'media', NULL, '2024-01-01 00:00:00')
                """,
                (self.case_number, self.device_uid, conversation_id, app_key, "ext-msg-1", timestamp),
            )
            message_id = cursor.lastrowid
            conn.execute(
                """
                INSERT INTO attachments (message_id, filename, mime_type, size, created_at)
                VALUES (?, ?, ?, ?, '2024-01-01 00:00:00')
                """,
                (message_id, filename, "application/octet-stream", 2048),
            )
            conn.commit()
        finally:
            conn.close()

    def _insert_browser_download(self, target_path: str) -> None:
        conn = self._raw_connection()
        try:
            conn.execute(
                """
                INSERT INTO browser_downloads (case_number, device_uid, app_key, profile_id, external_download_id,
                                                url, target_path, start_time, end_time, received_bytes, total_bytes, state,
                                                evidence_id, metadata_json, created_at)
                VALUES (?, ?, 'chrome', 1, 'dl-ext-1', 'https://example.com/file', ?, '2024-01-01 09:00:00', NULL, NULL, NULL,
                        'COMPLETE', NULL, NULL, '2024-01-01 09:00:00')
                """,
                (self.case_number, self.device_uid, target_path),
            )
            conn.commit()
        finally:
            conn.close()

    def _insert_browser_timeline_event(self, timestamp: str) -> None:
        conn = self._raw_connection()
        try:
            conn.execute(
                """
                INSERT INTO timeline_events (case_number, device_uid, event_timestamp_utc, source, collector_name,
                                              artifact_type, category, event_type, title, description, severity,
                                              metadata_json, dedup_key, created_at)
                VALUES (?, ?, ?, 'browser', 'chrome', 'history', 'Browser', 'page_visited', 'Visited example.com', NULL,
                        'info', NULL, ?, '2024-01-01 00:00:00')
                """,
                (self.case_number, self.device_uid, timestamp, f"browser-visit-{timestamp}"),
            )
            conn.commit()
        finally:
            conn.close()

    def test_downloads_to_messaging_attachments(self) -> None:
        DownloadRepository(self.db_path).upsert(
            DownloadArtifact(external_download_id="dl-1", file_name="shared_photo.jpg").to_fields(**self.scope)
        )
        conversation_id = self._insert_conversation("whatsapp")
        self._insert_message_with_attachment(conversation_id, "whatsapp", "shared_photo.jpg", "2024-01-02 10:00:00")

        results = self.correlation.downloads_to_messaging_attachments(self.case_number, self.device_uid)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["file_name"], "shared_photo.jpg")
        self.assertEqual(results[0]["app_key"], "whatsapp")

    def test_media_to_browser_downloads(self) -> None:
        MediaRepository(self.db_path).upsert(
            MediaArtifact(external_media_id="media-1", file_name="saved_video.mp4", media_type="video").to_fields(**self.scope)
        )
        self._insert_browser_download("/storage/emulated/0/Download/saved_video.mp4")

        results = self.correlation.media_to_browser_downloads(self.case_number, self.device_uid)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["file_name"], "saved_video.mp4")
        self.assertEqual(results[0]["app_key"], "chrome")

    def test_accounts_to_messaging_applications(self) -> None:
        AccountRepository(self.db_path).upsert(
            AccountInfo(external_account_id="acct-1", account_type="com.whatsapp", account_name="+15551234567").to_fields(**self.scope)
        )
        conversation_id = self._insert_conversation("whatsapp", "Family Group")
        self._insert_message_with_attachment(conversation_id, "whatsapp", "unrelated.jpg", "2024-01-03 10:00:00")

        results = self.correlation.accounts_to_messaging_applications(self.case_number, self.device_uid)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["app_key"], "whatsapp")
        self.assertEqual(results[0]["message_count"], 1)

    def test_accounts_to_messaging_applications_does_not_match_unrelated_provider(self) -> None:
        AccountRepository(self.db_path).upsert(
            AccountInfo(external_account_id="acct-1", account_type="com.google", account_name="alice@gmail.com").to_fields(**self.scope)
        )
        self._insert_conversation("whatsapp")

        results = self.correlation.accounts_to_messaging_applications(self.case_number, self.device_uid)
        self.assertEqual(results, [])

    def test_wifi_to_browser_timeline_same_day_correlation(self) -> None:
        WifiRepository(self.db_path).upsert(
            WifiNetwork(external_wifi_id="wifi-1", ssid="HomeWifi", last_connected="2024-05-01 08:00:00").to_fields(**self.scope)
        )
        self._insert_browser_timeline_event("2024-05-01 20:15:00")
        self._insert_browser_timeline_event("2024-05-02 08:00:00")  # different day -> must not match

        results = self.correlation.wifi_to_browser_timeline(self.case_number, self.device_uid)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["ssid"], "HomeWifi")

    def test_summary_includes_every_new_correlation(self) -> None:
        summary = self.correlation.summary(self.case_number, self.device_uid)
        for key in (
            "downloads_to_browser_downloads",
            "downloads_to_messaging_attachments",
            "media_to_messaging_attachments",
            "media_to_browser_downloads",
            "media_to_gallery_evidence",
            "accounts_to_installed_applications",
            "accounts_to_messaging_applications",
            "wifi_to_browser_timeline",
            "sim_to_device_profile",
        ):
            self.assertIn(key, summary)


if __name__ == "__main__":
    unittest.main()
