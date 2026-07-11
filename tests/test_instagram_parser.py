"""Phase 6.4: Instagram Direct parser and integration tests."""

from __future__ import annotations

import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from core.evidence.manager import EvidenceManager
from core.messaging.analytics import MessagingAnalytics
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext
from core.messaging.parsers.instagram_parser import InstagramParser
from core.messaging.search_engine import UnifiedMessagingSearchEngine
from core.messaging.parsers.instagram_schema import TYPE_SHARED_POST, TYPE_SHARED_REEL
from database.repositories.message_repository import MessageRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_instagram_db(path: Path, *, message_count: int = 0) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE threads (_id INTEGER PRIMARY KEY, title TEXT, date INTEGER, is_group INTEGER, unread_count INTEGER);
        CREATE TABLE recipients (_id INTEGER PRIMARY KEY, username TEXT, profile_name TEXT, avatar TEXT);
        CREATE TABLE messages (_id INTEGER PRIMARY KEY, thread_id INTEGER, sender_id INTEGER, timestamp INTEGER, body TEXT, type INTEGER, from_me INTEGER, read_state INTEGER, quote_id INTEGER, edit_timestamp INTEGER, shared_url TEXT, shared_title TEXT);
        CREATE TABLE participants (thread_id INTEGER, recipient_id INTEGER, joined_date INTEGER, left_date INTEGER);
        CREATE TABLE attachments (message_id INTEGER, file_name TEXT, mime_type TEXT, size INTEGER);
        CREATE TABLE message_reactions (message_id INTEGER, recipient_id INTEGER, reaction TEXT, date INTEGER);
        CREATE TABLE message_locations (message_id INTEGER, latitude REAL, longitude REAL, address TEXT);
        """
    )
    conn.execute("INSERT INTO recipients (_id, username, profile_name) VALUES (1, 'alice_ig', 'Alice IG')")
    conn.execute("INSERT INTO threads (_id, title, date, is_group) VALUES (1, 'Alice IG', 1700000000, 0)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me, read_state) VALUES (1, 1, 1, 1700001000, 'Hello Instagram', 0, 0, 1)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, quote_id, from_me) VALUES (2, 1, 1, 1700001100, 'Reply IG', 0, 1, 1)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (3, 1, 1, 1700001200, NULL, 1, 1)")
    conn.execute("INSERT INTO attachments (message_id, file_name, mime_type, size) VALUES (3, 'ig-photo.jpg', 'image/jpeg', 100)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, shared_url, shared_title, from_me) VALUES (4, 1, 1, 1700001300, NULL, ?, 'https://ig/post/1', 'Shared Post', 0)", (TYPE_SHARED_POST,))
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, shared_url, shared_title, from_me) VALUES (5, 1, 1, 1700001400, NULL, ?, 'https://ig/reel/1', 'Shared Reel', 0)", (TYPE_SHARED_REEL,))
    conn.execute("INSERT INTO message_reactions (message_id, recipient_id, reaction, date) VALUES (1, 1, '🔥', 1700001500)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (6, 1, 1, 1700001600, NULL, 99999, 0)")
    conn.execute("INSERT INTO threads (_id, title, date, is_group) VALUES (2, 'IG Group', 1700000100, 1)")
    conn.execute("INSERT INTO recipients (_id, username, profile_name) VALUES (2, 'bob_ig', 'Bob IG')")
    conn.execute("INSERT INTO participants (thread_id, recipient_id, joined_date) VALUES (2, 1, 1700000100)")
    conn.execute("INSERT INTO participants (thread_id, recipient_id, joined_date) VALUES (2, 2, 1700000150)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (7, 2, 2, 1700002000, 'Group IG', 0, 0)")
    next_id = 1000
    for i in range(message_count):
        conn.execute(
            "INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (?, 1, 1, ?, ?, 0, ?)",
            (next_id + i, 1700100000 + i, f"bulk-ig-{i}", i % 2),
        )
    conn.commit()
    conn.close()


class InstagramParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "messaging.db")
        self.case_number = "CASE-IG-P"
        self.device_uid = "DEV-IG-P"
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.db_dir = self.evidence_root / "instagram_databases"
        self.media_dir = self.evidence_root / "instagram_media"
        self.db_dir.mkdir(parents=True)
        self.media_dir.mkdir(parents=True)
        self.parser = InstagramParser()
        self.engine = create_messaging_engine(self.db_path)
        self.search = UnifiedMessagingSearchEngine(self.db_path)
        self.analytics = MessagingAnalytics(self.db_path)
        self.message_repository = MessageRepository(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self.evidence_root))

    def test_parser_validation_and_parsing(self) -> None:
        _create_instagram_db(self.db_dir / "direct.db")
        self.assertTrue(self.parser.validate_source(self._context(), self.parser.discover(self._context())[0]).is_valid)
        result = self.engine.execute_parser("instagram", self._context(), publish_timeline=False)
        self.assertGreater(result["new_messages"], 0)

    def test_replies_attachments_timeline_dedup(self) -> None:
        _create_instagram_db(self.db_dir / "direct.db")
        (self.media_dir / "ig-photo.jpg").write_bytes(b"jpeg")
        EvidenceManager(self.db_path).register_file(self.case_number, self.device_uid, self.media_dir / "ig-photo.jpg", category="Instagram Images", collector_name="instagram_media")
        first = self.engine.execute_parser("instagram", self._context(), publish_timeline=True)
        second = self.engine.execute_parser("instagram", self._context(), publish_timeline=True)
        self.assertGreater(first["timeline_events"], 0)
        self.assertEqual(second["new_messages"], 0)
        shared = self.timeline_repository.filter(case_number=self.case_number, device_uid=self.device_uid, event_type="shared_post")
        self.assertGreaterEqual(len(shared), 1)

    def test_search_and_analytics_integration(self) -> None:
        _create_instagram_db(self.db_dir / "direct.db")
        self.engine.execute_parser("instagram", self._context(), publish_timeline=True)
        page = self.search.search({"case_number": self.case_number, "keyword": "Hello Instagram", "app_key": "instagram"})
        self.assertGreater(page.total, 0)
        graph = self.analytics.build_communication_graph(self.case_number, self.device_uid)
        self.assertGreater(len(graph.nodes), 0)

    def test_corrupted_unsupported_unknown_and_performance(self) -> None:
        corrupt = self.db_dir / "direct.db"
        corrupt.write_bytes(b"bad")
        corrupt_source = next(s for s in self.parser.discover(self._context()) if s.path.endswith("direct.db"))
        self.assertFalse(self.parser.validate_source(self._context(), corrupt_source).is_valid)

        unsupported = self.db_dir / "instagram.db"
        conn = sqlite3.connect(unsupported)
        conn.execute("CREATE TABLE unrelated (_id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        unsupported_source = next(s for s in self.parser.discover(self._context()) if s.path.endswith("instagram.db"))
        self.assertFalse(self.parser.validate_source(self._context(), unsupported_source).is_valid)

        _create_instagram_db(self.db_dir / "database.db", message_count=500)
        start = time.perf_counter()
        result = self.engine.execute_parser("instagram", self._context(), publish_timeline=False)
        self.assertLess(time.perf_counter() - start, 15.0)
        self.assertGreater(result["new_messages"], 500)

        (self.db_dir / "direct.db").unlink(missing_ok=True)
        _create_instagram_db(self.db_dir / "direct.db")
        self.engine.execute_parser("instagram", self._context(), publish_timeline=False)
        unknown = next(m for m in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid) if m["external_message_id"] == "ig-msg-6")
        self.assertEqual(unknown["message_type"], "unknown")


if __name__ == "__main__":
    unittest.main()
