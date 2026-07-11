"""Phase 6.4: Messenger parser and integration tests."""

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
from core.messaging.parsers.messenger_parser import MessengerParser
from core.messaging.search_engine import UnifiedMessagingSearchEngine
from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_messenger_db(path: Path, *, message_count: int = 0) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE threads (_id INTEGER PRIMARY KEY, title TEXT, date INTEGER, is_group INTEGER, unread_count INTEGER);
        CREATE TABLE messages (_id INTEGER PRIMARY KEY, thread_id INTEGER, sender_id INTEGER, timestamp INTEGER, body TEXT, type INTEGER, from_me INTEGER, read_state INTEGER, quote_id INTEGER, edit_timestamp INTEGER, forward_owner TEXT);
        CREATE TABLE participants (thread_id INTEGER, participant_id INTEGER, display_name TEXT, username TEXT, admin INTEGER, joined_date INTEGER, left_date INTEGER);
        CREATE TABLE attachments (message_id INTEGER, file_name TEXT, mime_type TEXT, size INTEGER, duration INTEGER);
        CREATE TABLE message_reactions (message_id INTEGER, participant_id INTEGER, reaction TEXT, date INTEGER);
        CREATE TABLE message_locations (message_id INTEGER, latitude REAL, longitude REAL, address TEXT);
        CREATE TABLE calls (_id INTEGER PRIMARY KEY, thread_id INTEGER, date INTEGER, duration INTEGER, video INTEGER, missed INTEGER, outgoing INTEGER);
        """
    )
    conn.execute("INSERT INTO threads (_id, title, date, is_group) VALUES (1, 'Alice Chat', 1700000000, 0)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me, read_state) VALUES (1, 1, 10, 1700001000, 'Hello Messenger', 0, 0, 1)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, quote_id, from_me, read_state) VALUES (2, 1, 10, 1700001100, 'Reply', 0, 1, 1, 1)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (3, 1, 10, 1700001200, NULL, 1, 1)")
    conn.execute("INSERT INTO attachments (message_id, file_name, mime_type, size) VALUES (3, 'photo.jpg', 'image/jpeg', 100)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, edit_timestamp, from_me) VALUES (4, 1, 10, 1700001300, 'Edited', 0, 1700001350, 1)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, forward_owner, from_me) VALUES (5, 1, 10, 1700001400, 'Fwd', 0, 'bob', 0)")
    conn.execute("INSERT INTO message_reactions (message_id, participant_id, reaction, date) VALUES (1, 10, '👍', 1700001500)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (6, 1, 10, 1700001600, NULL, 999, 0)")
    conn.execute("INSERT INTO threads (_id, title, date, is_group) VALUES (2, 'Group', 1700000100, 1)")
    conn.execute("INSERT INTO participants (thread_id, participant_id, display_name, admin, joined_date) VALUES (2, 10, 'Alice', 1, 1700000100)")
    conn.execute("INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (7, 2, 10, 1700002000, 'Group msg', 0, 0)")
    conn.execute("INSERT INTO calls (_id, thread_id, date, duration, video, missed, outgoing) VALUES (1, 1, 1700002100, 30, 0, 0, 1)")
    next_id = 1000
    for i in range(message_count):
        conn.execute(
            "INSERT INTO messages (_id, thread_id, sender_id, timestamp, body, type, from_me) VALUES (?, 1, 10, ?, ?, 0, ?)",
            (next_id + i, 1700100000 + i, f"bulk-{i}", i % 2),
        )
    conn.commit()
    conn.close()


class MessengerParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "messaging.db")
        self.case_number = "CASE-MSG-P"
        self.device_uid = "DEV-MSG-P"
        self.evidence_root = Path(self._tmp.name) / "evidence"
        self.db_dir = self.evidence_root / "messenger_databases"
        self.media_dir = self.evidence_root / "messenger_media"
        self.db_dir.mkdir(parents=True)
        self.media_dir.mkdir(parents=True)
        self.parser = MessengerParser()
        self.engine = create_messaging_engine(self.db_path)
        self.search = UnifiedMessagingSearchEngine(self.db_path)
        self.analytics = MessagingAnalytics(self.db_path)
        self.message_repository = MessageRepository(self.db_path)
        self.attachment_repository = AttachmentRepository(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)

    def _context(self) -> ParserContext:
        return ParserContext(case_number=self.case_number, device_uid=self.device_uid, evidence_root=str(self.evidence_root))

    def test_parser_validation_and_parsing(self) -> None:
        _create_messenger_db(self.db_dir / "threads_db2")
        source = self.parser.discover(self._context())[0]
        self.assertTrue(self.parser.validate_source(self._context(), source).is_valid)
        result = self.engine.execute_parser("messenger", self._context(), publish_timeline=False)
        self.assertEqual(result["sources_processed"], 1)
        self.assertGreater(result["new_messages"], 0)
        bodies = {m["body"] for m in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid) if m.get("body")}
        self.assertIn("Hello Messenger", bodies)

    def test_reply_and_attachment_and_timeline(self) -> None:
        _create_messenger_db(self.db_dir / "threads_db2")
        (self.media_dir / "photo.jpg").write_bytes(b"jpeg")
        EvidenceManager(self.db_path).register_file(self.case_number, self.device_uid, self.media_dir / "photo.jpg", category="Messenger Images", collector_name="messenger_media")
        first = self.engine.execute_parser("messenger", self._context(), publish_timeline=True)
        second = self.engine.execute_parser("messenger", self._context(), publish_timeline=True)
        self.assertGreater(first["timeline_events"], 0)
        self.assertEqual(second["new_messages"], 0)
        messages = {m["external_message_id"]: m for m in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)}
        self.assertEqual(messages["fb-msg-2"]["reply_to_message_id"], messages["fb-msg-1"]["message_id"])

    def test_search_and_analytics_integration(self) -> None:
        _create_messenger_db(self.db_dir / "threads_db2")
        self.engine.execute_parser("messenger", self._context(), publish_timeline=True)
        page = self.search.search({"case_number": self.case_number, "keyword": "Hello Messenger", "app_key": "messenger"})
        self.assertGreater(page.total, 0)
        usage = self.analytics.application_usage(self.case_number, self.device_uid)
        self.assertTrue(any(row["app_key"] == "messenger" for row in usage))

    def test_corrupted_unsupported_unknown_and_performance(self) -> None:
        corrupt = self.db_dir / "inbox.db"
        corrupt.write_bytes(b"not sqlite")
        corrupt_source = next(s for s in self.parser.discover(self._context()) if s.path.endswith("inbox.db"))
        self.assertFalse(self.parser.validate_source(self._context(), corrupt_source).is_valid)

        unsupported = self.db_dir / "messenger.db"
        conn = sqlite3.connect(unsupported)
        conn.execute("CREATE TABLE unrelated (_id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        unsupported_source = next(s for s in self.parser.discover(self._context()) if s.path.endswith("messenger.db"))
        self.assertFalse(self.parser.validate_source(self._context(), unsupported_source).is_valid)

        _create_messenger_db(self.db_dir / "threads_db2", message_count=500)
        start = time.perf_counter()
        result = self.engine.execute_parser("messenger", self._context(), publish_timeline=False)
        self.assertLess(time.perf_counter() - start, 15.0)
        self.assertGreater(result["new_messages"], 500)

        (self.db_dir / "threads_db2").unlink(missing_ok=True)
        _create_messenger_db(self.db_dir / "threads_db2")
        self.engine.execute_parser("messenger", self._context(), publish_timeline=False)
        unknown = next(m for m in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid) if m["external_message_id"] == "fb-msg-6")
        self.assertEqual(unknown["message_type"], "unknown")


if __name__ == "__main__":
    unittest.main()
