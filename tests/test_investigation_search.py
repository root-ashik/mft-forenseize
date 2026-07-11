"""Phase 7.4: UnifiedSearch tests.

Verifies the federated merge across Messaging/Browser/System/Evidence/
Timeline correctly normalizes and sorts hits, that ``evidence_id``/
``keyword``/date filters pass through to each domain, that ``domains=``
scoping restricts the search surface, and that pagination slices the
merged (not per-domain) result set.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.investigation.search import ALL_DOMAINS, UnifiedSearch
from core.system.models import WifiNetwork
from database.mft_database import MFTDatabase
from database.repositories.browser_artifact_repository import BrowserArtifactRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.system_source_repository import SystemRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.wifi_repository import WifiRepository


class _InvestigationFixtureTestCase(unittest.TestCase):
    """Seeds one artifact per domain (messaging/browser/system/evidence/timeline) for one case."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "investigation.db")
        MFTDatabase(self.db_path)
        self.case_number = "CASE-INV-1"
        self.device_uid = "DEV-INV-1"

        self.evidence = EvidenceRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "filename": "report.pdf",
                "path": "/sdcard/Download/report.pdf",
                "category": "document",
                "sha256": "a" * 64,
                "md5": "b" * 32,
                "size": 4096,
                "created_time": "2024-01-01 08:00:00",
                "modified_time": "2024-01-01 08:00:00",
                "acquired_time": "2024-01-01 08:00:00",
                "file_type": "document",
            }
        )
        self.evidence_id = self.evidence["id"]

        conversation = ConversationRepository(self.db_path).insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "app_key": "whatsapp",
                "external_conversation_id": "conv-1",
                "conversation_name": "Alice",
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
                "body": "let's meet at the report deadline",
                "evidence_id": self.evidence_id,
            }
        )

        BrowserArtifactRepository(self.db_path).upsert_download(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "app_key": "chrome",
                "profile_id": 1,
                "external_download_id": "dl-1",
                "url": "https://example.com/report.pdf",
                "target_path": "/sdcard/Download/report.pdf",
                "start_time": "2024-01-01 07:00:00",
                "end_time": "2024-01-01 07:00:05",
                "received_bytes": 4096,
                "total_bytes": 4096,
                "state": "COMPLETE",
                "evidence_id": self.evidence_id,
                "metadata_json": None,
                "created_at": "2024-01-01 07:00:00",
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
        WifiRepository(self.db_path).upsert(
            WifiNetwork(external_wifi_id="wifi-1", ssid="HomeWifi", security_type="WPA2").to_fields(
                case_number=self.case_number,
                device_uid=self.device_uid,
                source_key="android_system",
                source_id=source_row["source_id"],
            )
        )

        TimelineRepository(self.db_path).insert_event(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "evidence_id": self.evidence_id,
                "event_timestamp_utc": "2024-01-01 10:00:00",
                "source": "acquisition",
                "event_type": "evidence_acquired",
                "title": "Evidence acquired: report.pdf",
                "dedup_key": "acquisition:report.pdf",
                "created_at": "2024-01-01 10:00:00",
            }
        )

        self.search = UnifiedSearch(self.db_path)


class UnifiedSearchTests(_InvestigationFixtureTestCase):
    def test_unscoped_search_returns_hits_from_every_domain(self) -> None:
        page = self.search.search({"case_number": self.case_number, "device_uid": self.device_uid}, limit=50)
        domains_seen = {result.domain for result in page.results}
        self.assertEqual(domains_seen, set(ALL_DOMAINS))
        self.assertEqual(set(page.total_by_domain.keys()), set(ALL_DOMAINS))
        for domain in ALL_DOMAINS:
            self.assertGreaterEqual(page.total_by_domain[domain], 1)

    def test_results_are_sorted_by_event_time_descending(self) -> None:
        page = self.search.search({"case_number": self.case_number, "device_uid": self.device_uid}, limit=50)
        event_times = [result.event_time or "" for result in page.results]
        self.assertEqual(event_times, sorted(event_times, reverse=True))

    def test_evidence_id_filter_scopes_every_domain_to_that_evidence_item(self) -> None:
        page = self.search.search(
            {"case_number": self.case_number, "device_uid": self.device_uid, "evidence_id": self.evidence_id},
            limit=50,
        )
        self.assertGreaterEqual(len(page.results), 3)  # messaging + browser + evidence itself (+ timeline)
        for result in page.results:
            if result.domain == "evidence":
                self.assertEqual(result.evidence_id, self.evidence_id)
            else:
                self.assertTrue(result.evidence_id is None or result.evidence_id == self.evidence_id)

    def test_keyword_filter_passes_through_to_messaging_domain(self) -> None:
        page = self.search.search(
            {"case_number": self.case_number, "device_uid": self.device_uid, "keyword": "deadline"},
            domains=("messaging",),
            limit=50,
        )
        self.assertEqual(len(page.results), 1)
        self.assertEqual(page.results[0].domain, "messaging")

    def test_domains_scoping_restricts_search_surface(self) -> None:
        page = self.search.search(
            {"case_number": self.case_number, "device_uid": self.device_uid}, domains=("system",), limit=50
        )
        self.assertTrue(all(result.domain == "system" for result in page.results))
        self.assertEqual(set(page.total_by_domain.keys()), {"system"})

    def test_pagination_slices_the_merged_result_set(self) -> None:
        full_page = self.search.search({"case_number": self.case_number, "device_uid": self.device_uid}, limit=50)
        total_hits = len(full_page.results)
        self.assertGreater(total_hits, 1)

        first = self.search.search({"case_number": self.case_number, "device_uid": self.device_uid}, limit=1, offset=0)
        second = self.search.search({"case_number": self.case_number, "device_uid": self.device_uid}, limit=1, offset=1)
        self.assertEqual(len(first.results), 1)
        self.assertEqual(len(second.results), 1)
        self.assertNotEqual(first.results[0].raw, second.results[0].raw)

    def test_unknown_domain_names_are_ignored(self) -> None:
        page = self.search.search(
            {"case_number": self.case_number, "device_uid": self.device_uid}, domains=("not_a_real_domain",), limit=50
        )
        self.assertEqual(page.results, [])
        self.assertEqual(page.total_by_domain, {})

    def test_empty_case_returns_empty_page_not_an_error(self) -> None:
        page = self.search.search({"case_number": "NO-SUCH-CASE"}, limit=50)
        self.assertEqual(page.results, [])
        self.assertEqual(page.total, 0)


if __name__ == "__main__":
    unittest.main()
