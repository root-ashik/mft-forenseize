"""Phase 6.2: Unified messaging search, analytics, and communication graph tests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.evidence.manager import EvidenceManager
from core.messaging.analytics import MessagingAnalytics
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext
from core.messaging.search_engine import UnifiedMessagingSearchEngine
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_repository import TimelineRepository
from tests.test_telegram_parser import _create_telegram_db
from tests.test_whatsapp_parser import _create_msgstore_db


class MessagingSearchAnalyticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "messaging.db")
        self.case_number = "CASE-SEARCH-1"
        self.device_uid = "DEV-SEARCH-1"
        self.evidence_root = self.tmp_dir / "evidence"
        self.evidence_root.mkdir(parents=True)

        self.engine = create_messaging_engine(self.db_path)
        self.search = UnifiedMessagingSearchEngine(self.db_path)
        self.analytics = MessagingAnalytics(self.db_path)
        self.context = ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.evidence_root),
        )

        wa_dir = self.evidence_root / "whatsapp_databases"
        tg_dir = self.evidence_root / "telegram_databases"
        wa_dir.mkdir(parents=True)
        tg_dir.mkdir(parents=True)
        _create_msgstore_db(wa_dir / "msgstore.db")
        _create_telegram_db(tg_dir / "cache4.db", message_count=0)

        self.engine.execute_parser("whatsapp", self.context, publish_timeline=True)
        self.engine.execute_parser("telegram", self.context, publish_timeline=True)

    def test_keyword_search_finds_cross_app_messages(self) -> None:
        page = self.search.search({"case_number": self.case_number, "keyword": "Hello"}, limit=100)
        self.assertGreater(page.total, 0)
        app_keys = {result.app_key for result in page.results}
        self.assertIn("whatsapp", app_keys)
        self.assertIn("telegram", app_keys)
        for result in page.results:
            self.assertTrue(result.message_preview or result.message_type)
            self.assertIn("open_conversation", result.navigation)

    def test_conversation_name_filter(self) -> None:
        page = self.search.search({"case_number": self.case_number, "conversation_name": "Alice"}, limit=50)
        self.assertGreater(page.total, 0)
        self.assertTrue(all("Alice" in (row.conversation_name or "") for row in page.results))

    def test_participant_search(self) -> None:
        participants = self.search.search_participants(
            {"case_number": self.case_number, "participant_name": "Alice"},
            limit=20,
        )
        self.assertGreater(len(participants), 0)

    def test_date_filtering(self) -> None:
        page = self.search.search(
            {
                "case_number": self.case_number,
                "date_from": "2023-01-01 00:00:00",
                "date_to": "2030-01-01 00:00:00",
            },
            limit=200,
        )
        self.assertGreater(page.total, 0)

    def test_attachment_filtering(self) -> None:
        images_dir = self.evidence_root / "whatsapp_images"
        images_dir.mkdir(parents=True, exist_ok=True)
        media_path = images_dir / "IMG-001.jpg"
        media_path.write_bytes(b"jpeg")
        evidence_manager = EvidenceManager(self.db_path)
        evidence_manager.register_file(
            self.case_number,
            self.device_uid,
            media_path,
            category="WhatsApp Images",
            collector_name="whatsapp_media",
        )
        self.engine.execute_parser("whatsapp", self.context, publish_timeline=False)

        page = self.search.search(
            {"case_number": self.case_number, "has_attachment": True, "attachment_type": "image"},
            limit=50,
        )
        self.assertGreater(page.total, 0)
        self.assertTrue(any(row.message_type == "image" or row.raw.get("attachment_mime_type") for row in page.results))

    def test_edited_and_forwarded_filters(self) -> None:
        edited = self.search.search({"case_number": self.case_number, "edited_only": True}, limit=50)
        forwarded = self.search.search({"case_number": self.case_number, "forwarded_only": True}, limit=50)
        self.assertGreater(edited.total, 0)
        self.assertGreater(forwarded.total, 0)

    def test_pagination(self) -> None:
        first = self.search.search({"case_number": self.case_number}, limit=2, offset=0)
        second = self.search.search({"case_number": self.case_number}, limit=2, offset=2)
        self.assertLessEqual(len(first.results), 2)
        if first.total > 2:
            first_ids = {row.message_id for row in first.results}
            second_ids = {row.message_id for row in second.results}
            self.assertFalse(first_ids & second_ids)

    def test_navigation_hints_for_timeline_and_evidence(self) -> None:
        page = self.search.search({"case_number": self.case_number, "keyword": "Hello"}, limit=5)
        self.assertGreater(len(page.results), 0)
        sample = page.results[0]
        self.assertIn("open_conversation", sample.navigation)
        if sample.timeline_available:
            self.assertIn("open_timeline_event", sample.navigation)
            self.assertTrue(sample.navigation["open_timeline_event"]["dedup_key"].startswith("messaging:"))

    def test_analytics_top_contacts_and_application_usage(self) -> None:
        top = self.analytics.top_contacts(self.case_number, self.device_uid, limit=10)
        usage = self.analytics.application_usage(self.case_number, self.device_uid)
        self.assertGreater(len(top), 0)
        self.assertGreaterEqual(len(usage), 2)
        app_keys = {row["app_key"] for row in usage}
        self.assertIn("whatsapp", app_keys)
        self.assertIn("telegram", app_keys)

    def test_analytics_messages_per_day_and_media_counts(self) -> None:
        per_day = self.analytics.messages_per_day(self.case_number, self.device_uid)
        media = self.analytics.media_counts(self.case_number, self.device_uid)
        self.assertGreater(len(per_day), 0)
        self.assertGreater(len(media), 0)

    def test_communication_graph_generation(self) -> None:
        graph = self.analytics.build_communication_graph(self.case_number, self.device_uid)
        self.assertGreater(len(graph.nodes), 0)
        self.assertGreater(len(graph.participant_to_conversation), 0)
        node_types = {node.node_type for node in graph.nodes}
        self.assertIn("participant", node_types)
        self.assertIn("conversation", node_types)

        connected = self.analytics.most_connected_contacts(self.case_number, self.device_uid, limit=5)
        self.assertGreater(len(connected), 0)

    def test_exports(self) -> None:
        json_path = self.tmp_dir / "search.json"
        csv_path = self.tmp_dir / "search.csv"
        summary_json = self.tmp_dir / "summary.json"
        summary_csv = self.tmp_dir / "summary.csv"

        search_json = self.search.export_results_json(json_path, {"case_number": self.case_number}, batch_size=100)
        search_csv = self.search.export_results_csv(csv_path, {"case_number": self.case_number}, batch_size=100)
        analytics_json = self.analytics.export_summary_json(summary_json, self.case_number, self.device_uid)
        analytics_csv = self.analytics.export_summary_csv(summary_csv, self.case_number, self.device_uid)

        self.assertGreater(search_json["exported"], 0)
        self.assertGreater(search_csv["exported"], 0)
        self.assertTrue(json.loads(json_path.read_text(encoding="utf-8")))
        self.assertTrue(summary_json.exists())
        self.assertTrue(summary_csv.exists())
        self.assertTrue(analytics_json["path"])
        self.assertTrue(analytics_csv["path"])

    def test_large_dataset_search_uses_pagination_without_loading_all(self) -> None:
        conversation_repo = ConversationRepository(self.db_path)
        participant_repo = ParticipantRepository(self.db_path)
        message_repo = MessageRepository(self.db_path)

        conversation = conversation_repo.insert(
            {
                "case_number": self.case_number,
                "device_uid": self.device_uid,
                "app_key": "whatsapp",
                "external_conversation_id": "bulk-chat",
                "conversation_name": "Bulk Chat",
                "conversation_type": "private",
            }
        )
        participant = participant_repo.insert(
            {
                "conversation_id": conversation["conversation_id"],
                "display_name": "Bulk Sender",
                "profile_identifier": "bulk-sender",
            }
        )

        base_time = datetime(2024, 6, 1, tzinfo=timezone.utc)
        conn = sqlite3.connect(self.db_path)
        batch = []
        for index in range(100_000):
            timestamp = (base_time + timedelta(seconds=index)).strftime("%Y-%m-%d %H:%M:%S")
            batch.append(
                (
                    self.case_number,
                    self.device_uid,
                    conversation["conversation_id"],
                    "whatsapp",
                    f"bulk-{index}",
                    participant["participant_id"],
                    None,
                    timestamp,
                    "text",
                    f"bulk keyword {index}",
                    0,
                    0,
                    0,
                    0,
                    None,
                    None,
                    None,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
            )
            if len(batch) >= 5000:
                conn.executemany(
                    """
                    INSERT INTO messages (
                        case_number, device_uid, conversation_id, app_key, external_message_id,
                        sender_participant_id, receiver_participant_id, timestamp_utc, message_type, body,
                        forwarded_flag, edited_flag, deleted_flag, recovered_flag,
                        attachment_id, evidence_id, metadata_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                batch.clear()
        if batch:
            conn.executemany(
                """
                INSERT INTO messages (
                    case_number, device_uid, conversation_id, app_key, external_message_id,
                    sender_participant_id, receiver_participant_id, timestamp_utc, message_type, body,
                    forwarded_flag, edited_flag, deleted_flag, recovered_flag,
                    attachment_id, evidence_id, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
        conn.commit()
        conn.close()

        start = time.perf_counter()
        page = self.search.search(
            {"case_number": self.case_number, "keyword": "bulk keyword 99999"},
            limit=25,
            offset=0,
        )
        elapsed = time.perf_counter() - start
        self.assertEqual(page.total, 1)
        self.assertEqual(len(page.results), 1)
        self.assertLess(elapsed, 30.0, f"Large dataset search too slow: {elapsed:.2f}s")

        streamed = 0
        for batch_results in self.search.repository.iter_messages(
            self.search.build_filters(case_number=self.case_number, keyword="bulk keyword"),
            batch_size=5000,
        ):
            streamed += len(batch_results)
            if streamed >= 10000:
                break
        self.assertGreaterEqual(streamed, 10000)


if __name__ == "__main__":
    unittest.main()
