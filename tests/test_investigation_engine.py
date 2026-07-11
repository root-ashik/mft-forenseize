"""Phase 7.4: InvestigationEngine facade tests.

Verifies ``create_investigation_engine()`` wiring and a smoke test that
every sub-facade (search/analytics/correlation/evidence_relationships/
timeline_correlation) works against one shared fixture.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.investigation.bootstrap import create_investigation_engine
from core.investigation.engine import InvestigationEngine
from core.system.models import AccountInfo, WifiNetwork
from database.mft_database import MFTDatabase
from database.repositories.account_repository import AccountRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.wifi_repository import WifiRepository


class InvestigationEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "investigation_engine.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-INV-ENGINE"
        self.device_uid = "DEV-INV-ENGINE"
        self.engine = create_investigation_engine(self.db_path)

    def test_create_investigation_engine_returns_fully_wired_facade(self) -> None:
        engine = create_investigation_engine(self.db_path)
        self.assertIsInstance(engine, InvestigationEngine)
        self.assertIsNotNone(engine.search)
        self.assertIsNotNone(engine.analytics)
        self.assertIsNotNone(engine.correlation)
        self.assertIsNotNone(engine.evidence_relationships)
        self.assertIsNotNone(engine.timeline_correlation)

    def test_all_sub_facades_work_against_one_shared_fixture(self) -> None:
        evidence = EvidenceRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "filename": "report.pdf",
                "path": "/sdcard/report.pdf",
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
        evidence_id = evidence["id"]

        conversation = ConversationRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "app_key": "whatsapp",
                "external_conversation_id": "conv-1",
            }
        )
        MessageRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "conversation_id": conversation["conversation_id"],
                "app_key": "whatsapp",
                "external_message_id": "msg-1",
                "timestamp_utc": "2024-01-01 09:00:00",
                "message_type": "text",
                "body": "hello report",
                "evidence_id": evidence_id,
            }
        )
        ParticipantRepository(self.db_path).insert(
            {
                "conversation_id": conversation["conversation_id"],
                "display_name": "Contact",
                "phone": "+15551234567",
                "profile_identifier": "+15551234567",
            }
        )

        source_row = SystemRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "source_key": "android_system",
                "external_source_id": f"android-system-{self.device_uid}",
                "source_name": "Android Device System Artifacts",
                "created_at": "2024-01-01 00:00:00",
            }
        )
        scope = dict(
            case_number=self.case_number,
            device_uid=self.device_uid,
            source_key="android_system",
            source_id=source_row["source_id"],
        )
        WifiRepository(self.db_path).upsert(
            WifiNetwork(external_wifi_id="wifi-1", ssid="HomeWifi", security_type="WPA2").to_fields(**scope)
        )
        AccountRepository(self.db_path).upsert(
            AccountInfo(
                external_account_id="acct-whatsapp",
                account_type="com.whatsapp",
                account_name="+15551234567",
                metadata={"provider": "WhatsApp"},
            ).to_fields(**scope)
        )

        TimelineRepository(self.db_path).insert_event(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "evidence_id": evidence_id,
                "event_timestamp_utc": "2024-01-01 10:00:00",
                "source": "system",
                "event_type": "wifi_connected",
                "title": "Wi-Fi connected",
                "dedup_key": "system:wifi:engine",
                "created_at": "2024-01-01 10:00:00",
            }
        )
        TimelineRepository(self.db_path).insert_event(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "event_timestamp_utc": "2024-01-01 10:02:00",
                "source": "messaging",
                "event_type": "message_sent",
                "title": "Message sent",
                "dedup_key": "messaging:msg:engine",
                "created_at": "2024-01-01 10:02:00",
            }
        )

        search_page = self.engine.search.search(
            {"case_number": self.case_number, "device_uid": self.device_uid, "keyword": "report"},
            limit=50,
        )
        self.assertGreaterEqual(len(search_page.results), 1)

        overview = self.engine.analytics.case_overview(self.case_number, self.device_uid)
        self.assertEqual(overview.evidence_count, 1)
        self.assertGreaterEqual(overview.system_artifact_count, 1)

        correlation = self.engine.correlation.summary(self.case_number, self.device_uid)
        self.assertIn("system", correlation)
        self.assertIn("browser", correlation)
        matches = self.engine.correlation.messaging_contacts_to_accounts(self.case_number, self.device_uid)
        self.assertEqual(len(matches), 1)

        related = self.engine.evidence_relationships.related_artifacts(
            evidence_id, self.case_number, self.device_uid
        )
        self.assertTrue(any(artifact.domain == "messaging" for artifact in related))

        clusters = self.engine.timeline_correlation.find_event_clusters(
            self.case_number, self.device_uid, window_minutes=5
        )
        self.assertEqual(len(clusters), 1)


if __name__ == "__main__":
    unittest.main()
