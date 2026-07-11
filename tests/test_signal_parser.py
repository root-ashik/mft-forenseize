"""Phase 6.3: Signal parser validation, parsing, search, and analytics integration tests."""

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
from core.messaging.parsers.signal_parser import SignalParser
from core.messaging.search_engine import UnifiedMessagingSearchEngine
from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_signal_db(
    path: Path,
    *,
    include_group: bool = True,
    include_reply: bool = True,
    include_attachment: bool = True,
    include_location: bool = True,
    include_edited: bool = True,
    include_forwarded: bool = True,
    include_reaction: bool = True,
    include_call: bool = True,
    include_unknown_type: bool = True,
    message_count: int = 0,
) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE thread (
            _id INTEGER PRIMARY KEY,
            recipient_id INTEGER,
            group_id INTEGER,
            title TEXT,
            date INTEGER,
            unread_count INTEGER
        );
        CREATE TABLE recipient (
            _id INTEGER PRIMARY KEY,
            e164 TEXT,
            username TEXT,
            profile_name TEXT,
            group_id INTEGER,
            avatar TEXT
        );
        CREATE TABLE message (
            _id INTEGER PRIMARY KEY,
            thread_id INTEGER,
            recipient_id INTEGER,
            date_sent INTEGER,
            date_received INTEGER,
            body TEXT,
            type INTEGER,
            read INTEGER,
            outgoing INTEGER,
            quote_id INTEGER,
            edit_timestamp INTEGER,
            forward_owner TEXT,
            expires_in INTEGER
        );
        CREATE TABLE attachment (
            _id INTEGER PRIMARY KEY,
            message_id INTEGER,
            content_type TEXT,
            file_name TEXT,
            size INTEGER,
            duration INTEGER
        );
        CREATE TABLE message_reactions (
            message_id INTEGER,
            author_id INTEGER,
            emoji TEXT,
            date_sent INTEGER
        );
        CREATE TABLE message_locations (
            message_id INTEGER,
            latitude REAL,
            longitude REAL,
            address TEXT
        );
        CREATE TABLE group_membership (
            group_id INTEGER,
            recipient_id INTEGER,
            admin INTEGER,
            joined_date INTEGER,
            left_date INTEGER
        );
        CREATE TABLE calls (
            _id INTEGER PRIMARY KEY,
            thread_id INTEGER,
            date INTEGER,
            duration INTEGER,
            video INTEGER,
            missed INTEGER,
            direction INTEGER
        );
        """
    )

    conn.execute(
        "INSERT INTO recipient (_id, e164, username, profile_name, avatar) VALUES (1, '+15551234567', 'alice', 'Alice Signal', 'avatar-1.jpg')"
    )
    conn.execute("INSERT INTO thread (_id, recipient_id, date, unread_count) VALUES (1, 1, 1700000000, 0)")
    conn.execute(
        """
        INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, read, outgoing)
        VALUES (1, 1, 1, 1700001000, 'Hello Signal', 10485780, 1, 0)
        """
    )

    if include_reply:
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, quote_id, outgoing, read)
            VALUES (2, 1, 1, 1700001100, 'Replying on Signal', 10485780, 1, 1, 1)
            """
        )

    if include_attachment:
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, outgoing, read)
            VALUES (3, 1, 1, 1700001200, NULL, 4, 1, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO attachment (message_id, content_type, file_name, size)
            VALUES (3, 'image/jpeg', 'signal-photo.jpg', 4096)
            """
        )

    if include_location:
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, outgoing, read)
            VALUES (4, 1, 1, 1700001300, NULL, 5, 0, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO message_locations (message_id, latitude, longitude, address)
            VALUES (4, 40.7128, -74.0060, 'New York')
            """
        )

    if include_edited:
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, edit_timestamp, outgoing, read)
            VALUES (5, 1, 1, 1700001400, 'Edited Signal text', 10485780, 1700001450, 1, 1)
            """
        )

    if include_forwarded:
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, forward_owner, outgoing, read)
            VALUES (6, 1, 1, 1700001500, 'Forwarded Signal note', 10485780, 'bob', 0, 1)
            """
        )

    if include_reaction:
        conn.execute(
            """
            INSERT INTO message_reactions (message_id, author_id, emoji, date_sent)
            VALUES (1, 1, '❤️', 1700001600)
            """
        )

    if include_unknown_type:
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, outgoing, read)
            VALUES (7, 1, 1, 1700001700, NULL, 99999, 0, 1)
            """
        )

    if include_group:
        conn.execute("INSERT INTO recipient (_id, profile_name, group_id) VALUES (100, 'Ops Group', 100)")
        conn.execute("INSERT INTO thread (_id, group_id, title, date) VALUES (2, 100, 'Ops Group', 1700000100)")
        conn.execute("INSERT INTO recipient (_id, profile_name) VALUES (2, 'Bob')")
        conn.execute(
            """
            INSERT INTO group_membership (group_id, recipient_id, admin, joined_date)
            VALUES (100, 1, 1, 1700000100)
            """
        )
        conn.execute(
            """
            INSERT INTO group_membership (group_id, recipient_id, admin, joined_date)
            VALUES (100, 2, 0, 1700000150)
            """
        )
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, outgoing)
            VALUES (8, 2, 2, 1700002000, 'Group hello', 10485780, 0)
            """
        )

    if include_call:
        conn.execute(
            """
            INSERT INTO calls (_id, thread_id, date, duration, video, missed, direction)
            VALUES (1, 1, 1700002200, 55, 0, 0, 1)
            """
        )

    next_id = 1000
    for index in range(message_count):
        conn.execute(
            """
            INSERT INTO message (_id, thread_id, recipient_id, date_sent, body, type, outgoing, read)
            VALUES (?, 1, 1, ?, ?, 10485780, ?, 1)
            """,
            (next_id + index, 1700100000 + index, f"bulk-signal-{index}", index % 2),
        )

    conn.commit()
    conn.close()


class SignalParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "messaging.db")
        self.case_number = "CASE-SIG-PARSER"
        self.device_uid = "DEV-SIG-PARSER"
        self.evidence_root = self.tmp_dir / "evidence"
        self.db_dir = self.evidence_root / "signal_databases"
        self.media_dir = self.evidence_root / "signal_media"
        self.db_dir.mkdir(parents=True)
        self.media_dir.mkdir(parents=True)

        self.parser = SignalParser()
        self.engine = create_messaging_engine(self.db_path)
        self.search = UnifiedMessagingSearchEngine(self.db_path)
        self.analytics = MessagingAnalytics(self.db_path)
        self.message_repository = MessageRepository(self.db_path)
        self.participant_repository = ParticipantRepository(self.db_path)
        self.attachment_repository = AttachmentRepository(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)
        self.conversation_repository = ConversationRepository(self.db_path)

    def _context(self) -> ParserContext:
        return ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.evidence_root),
        )

    def _prepare_db(self, name: str = "signal.db", **kwargs) -> Path:
        db_path = self.db_dir / name
        _create_signal_db(db_path, **kwargs)
        return db_path

    def test_parser_validation_accepts_supported_schema(self) -> None:
        self._prepare_db()
        source = self.parser.discover(self._context())[0]
        result = self.parser.validate_source(self._context(), source)
        self.assertTrue(result.is_valid)

    def test_parser_rejects_corrupted_database(self) -> None:
        corrupt = self.db_dir / "signal.db"
        corrupt.write_bytes(b"not-a-sqlite-file")
        source = self.parser.discover(self._context())[0]
        result = self.parser.validate_source(self._context(), source)
        self.assertFalse(result.is_valid)

    def test_parser_rejects_unsupported_schema(self) -> None:
        unsupported = self.db_dir / "signal.db"
        conn = sqlite3.connect(unsupported)
        conn.execute("CREATE TABLE unrelated (_id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        source = self.parser.discover(self._context())[0]
        result = self.parser.validate_source(self._context(), source)
        self.assertFalse(result.is_valid)

    def test_parser_rejects_encrypted_database(self) -> None:
        encrypted = self.db_dir / "signal.db"
        encrypted.write_bytes(b"not sqlite encrypted payload")
        sources = self.parser.discover(self._context())
        encrypted_source = next(source for source in sources if source.metadata.get("encrypted"))
        result = self.parser.validate_source(self._context(), encrypted_source)
        self.assertFalse(result.is_valid)

    def test_conversation_participant_and_message_parsing(self) -> None:
        self._prepare_db()
        result = self.engine.execute_parser("signal", self._context(), publish_timeline=False)
        self.assertEqual(result["sources_processed"], 1)
        self.assertGreater(result["new_messages"], 0)

        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        bodies = {message["body"] for message in messages if message.get("body")}
        self.assertIn("Hello Signal", bodies)

        conversations = self.conversation_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        types = {conversation["conversation_type"] for conversation in conversations}
        self.assertIn("private", types)
        self.assertIn("group", types)

    def test_reply_relationships_are_linked(self) -> None:
        self._prepare_db()
        self.engine.execute_parser("signal", self._context(), publish_timeline=False)
        messages = {
            message["external_message_id"]: message
            for message in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        }
        self.assertEqual(messages["sig-msg-2"]["reply_to_message_id"], messages["sig-msg-1"]["message_id"])

    def test_attachment_linking_uses_existing_evidence(self) -> None:
        self._prepare_db()
        media_path = self.media_dir / "signal-photo.jpg"
        media_path.write_bytes(b"fake-image")
        evidence_row = EvidenceManager(self.db_path).register_file(
            self.case_number,
            self.device_uid,
            media_path,
            category="Signal Images",
            collector_name="signal_media",
        )
        self.engine.execute_parser("signal", self._context(), publish_timeline=False)
        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        attachment_message = next(message for message in messages if message.get("attachment_id"))
        attachments = self.attachment_repository.list_by_message(attachment_message["message_id"])
        self.assertEqual(attachments[0]["evidence_id"], evidence_row["id"])

    def test_timeline_publishing_and_duplicate_prevention(self) -> None:
        self._prepare_db()
        context = self._context()
        first = self.engine.execute_parser("signal", context, publish_timeline=True)
        second = self.engine.execute_parser("signal", context, publish_timeline=True)
        self.assertGreater(first["timeline_events"], 0)
        self.assertEqual(second["timeline_events"], 0)
        self.assertEqual(second["new_messages"], 0)

    def test_unified_search_and_analytics_integration(self) -> None:
        self._prepare_db()
        self.engine.execute_parser("signal", self._context(), publish_timeline=True)
        page = self.search.search({"case_number": self.case_number, "keyword": "Hello Signal", "app_key": "signal"})
        self.assertGreater(page.total, 0)
        self.assertEqual(page.results[0].app_key, "signal")

        usage = self.analytics.application_usage(self.case_number, self.device_uid)
        self.assertTrue(any(row["app_key"] == "signal" for row in usage))
        graph = self.analytics.build_communication_graph(self.case_number, self.device_uid)
        self.assertGreater(len(graph.nodes), 0)

    def test_unknown_message_types_are_preserved(self) -> None:
        self._prepare_db()
        self.engine.execute_parser("signal", self._context(), publish_timeline=False)
        unknown = next(
            message
            for message in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
            if message["external_message_id"] == "sig-msg-7"
        )
        self.assertEqual(unknown["message_type"], "unknown")

    def test_parser_warnings_do_not_abort_other_conversations(self) -> None:
        db_path = self._prepare_db()
        conn = sqlite3.connect(db_path)
        conn.execute("INSERT INTO thread (_id, recipient_id, date) VALUES (99, NULL, 1700000200)")
        conn.commit()
        conn.close()
        parsed = self.parser.parse(self._context(), self.parser.discover(self._context())[0])
        thread_ids = {item.conversation.external_conversation_id for item in parsed.conversations}
        self.assertIn("sig-thread-1", thread_ids)

    def test_large_conversation_performance(self) -> None:
        self._prepare_db(message_count=500)
        start = time.perf_counter()
        result = self.engine.execute_parser("signal", self._context(), publish_timeline=False)
        elapsed = time.perf_counter() - start
        self.assertEqual(result["sources_processed"], 1)
        self.assertGreater(result["new_messages"], 500)
        self.assertLess(elapsed, 15.0)


if __name__ == "__main__":
    unittest.main()
