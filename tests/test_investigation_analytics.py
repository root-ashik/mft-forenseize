"""Phase 7.4: CaseAnalytics tests.

Covers ``case_overview()``'s cross-framework header counts, the
``overall_summary()``/``summary()`` alias, and multi-device (``device_uid=None``)
aggregation across every framework.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.investigation.analytics import CaseAnalytics
from core.system.models import WifiNetwork
from database.mft_database import MFTDatabase
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.wifi_repository import WifiRepository


class CaseAnalyticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "investigation_analytics.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-INV-ANALYTICS"
        self.device_a = "DEV-A"
        self.device_b = "DEV-B"
        self.analytics = CaseAnalytics(self.db_path)

    def _seed_device(self, device_uid: str) -> None:
        evidence = EvidenceRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": device_uid,
                "filename": f"{device_uid}.pdf",
                "path": f"/sdcard/{device_uid}.pdf",
                "category": "document",
                "sha256": "a" * 64,
                "md5": "b" * 32,
                "size": 100,
                "created_time": "2024-01-01 08:00:00",
                "modified_time": "2024-01-01 08:00:00",
                "acquired_time": "2024-01-01 08:00:00",
                "file_type": "document",
            }
        )
        conversation = ConversationRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": device_uid,
                "app_key": "whatsapp",
                "external_conversation_id": f"conv-{device_uid}",
            }
        )
        MessageRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": device_uid,
                "conversation_id": conversation["conversation_id"],
                "app_key": "whatsapp",
                "external_message_id": f"msg-{device_uid}",
                "timestamp_utc": "2024-01-01 09:00:00",
                "message_type": "text",
                "body": "hello",
            }
        )
        source_row = SystemRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": device_uid,
                "source_key": "android_system",
                "external_source_id": f"android-system-{device_uid}",
                "source_name": "Android Device System Artifacts",
                "created_at": "2024-01-01 00:00:00",
            }
        )
        WifiRepository(self.db_path).upsert(
            WifiNetwork(external_wifi_id=f"wifi-{device_uid}", ssid="HomeWifi", security_type="WPA2").to_fields(
                case_number=self.case_number,
                device_uid=device_uid,
                source_key="android_system",
                source_id=source_row["source_id"],
            )
        )
        TimelineRepository(self.db_path).insert_event(
            {
                "case_number": self.case_number,
                "device_uid": device_uid,
                "evidence_id": evidence["id"],
                "event_timestamp_utc": "2024-01-01 10:00:00",
                "source": "acquisition",
                "event_type": "evidence_acquired",
                "title": "Evidence acquired",
                "dedup_key": f"acquisition:{device_uid}",
                "created_at": "2024-01-01 10:00:00",
            }
        )
        TimelineRepository(self.db_path).insert_event(
            {
                "case_number": self.case_number,
                "device_uid": device_uid,
                "event_timestamp_utc": "2024-01-01 12:00:00",
                "source": "system",
                "event_type": "wifi_saved",
                "title": "Wi-Fi saved",
                "dedup_key": f"system:wifi_saved:{device_uid}",
                "created_at": "2024-01-01 12:00:00",
            }
        )

    def test_case_overview_counts_every_framework_for_one_device(self) -> None:
        self._seed_device(self.device_a)
        overview = self.analytics.case_overview(self.case_number, self.device_a)
        self.assertEqual(overview.device_uids, [self.device_a])
        self.assertEqual(overview.evidence_count, 1)
        self.assertEqual(overview.messaging_message_count, 1)
        self.assertGreaterEqual(overview.system_artifact_count, 1)
        self.assertEqual(overview.timeline_event_count, 2)
        self.assertEqual(overview.earliest_event_time, "2024-01-01 10:00:00")
        self.assertEqual(overview.latest_event_time, "2024-01-01 12:00:00")

    def test_case_overview_aggregates_across_every_device_when_unscoped(self) -> None:
        self._seed_device(self.device_a)
        self._seed_device(self.device_b)
        overview = self.analytics.case_overview(self.case_number)
        self.assertEqual(set(overview.device_uids), {self.device_a, self.device_b})
        self.assertEqual(overview.evidence_count, 2)
        self.assertEqual(overview.messaging_message_count, 2)
        self.assertEqual(overview.timeline_event_count, 4)

    def test_overall_summary_bundles_every_framework_summary(self) -> None:
        self._seed_device(self.device_a)
        summary = self.analytics.overall_summary(self.case_number, self.device_a)
        for key in ("overview", "messaging_summary", "browser_summary", "system_summary"):
            self.assertIn(key, summary)
        self.assertEqual(summary["overview"]["evidence_count"], 1)

    def test_summary_is_an_alias_for_overall_summary(self) -> None:
        self._seed_device(self.device_a)
        self.assertEqual(
            self.analytics.summary(self.case_number, self.device_a),
            self.analytics.overall_summary(self.case_number, self.device_a),
        )

    def test_empty_case_yields_zeroed_overview_not_an_error(self) -> None:
        overview = self.analytics.case_overview("NO-SUCH-CASE")
        self.assertEqual(overview.device_uids, [])
        self.assertEqual(overview.evidence_count, 0)
        self.assertEqual(overview.messaging_message_count, 0)
        self.assertEqual(overview.system_artifact_count, 0)
        self.assertEqual(overview.timeline_event_count, 0)
        self.assertIsNone(overview.earliest_event_time)
        self.assertIsNone(overview.latest_event_time)


if __name__ == "__main__":
    unittest.main()
