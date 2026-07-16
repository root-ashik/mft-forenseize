"""Phase 6.1: Telegram parser validation, parsing, and MessagingEngine integration tests."""

from __future__ import annotations

import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from core.evidence.manager import EvidenceManager
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext
from core.messaging.parsers.telegram_parser import TelegramParser
from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_telegram_db(
    path: Path,
    *,
    include_group: bool = True,
    include_channel: bool = True,
    include_reply: bool = True,
    include_attachment: bool = True,
    include_location: bool = True,
    include_edited: bool = True,
    include_pinned: bool = True,
    include_forwarded: bool = True,
    include_poll: bool = True,
    include_reaction: bool = True,
    include_call: bool = True,
    include_unknown_type: bool = True,
    message_count: int = 0,
) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE dialogs (
            did INTEGER PRIMARY KEY,
            uid INTEGER,
            date INTEGER,
            unread_count INTEGER,
            pinned INTEGER DEFAULT 0
        );
        CREATE TABLE users (
            uid INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            phone TEXT,
            bot INTEGER DEFAULT 0
        );
        CREATE TABLE chats (
            uid INTEGER PRIMARY KEY,
            title TEXT,
            participants_count INTEGER,
            creator_uid INTEGER,
            date INTEGER,
            broadcast INTEGER DEFAULT 0,
            megagroup INTEGER DEFAULT 0
        );
        CREATE TABLE messages (
            mid INTEGER PRIMARY KEY,
            uid INTEGER,
            from_uid INTEGER,
            date INTEGER,
            message TEXT,
            media INTEGER DEFAULT 0,
            reply_to_mid INTEGER,
            fwd_from_uid INTEGER,
            edit_date INTEGER,
            pinned INTEGER DEFAULT 0,
            read_state INTEGER,
            out INTEGER DEFAULT 0
        );
        CREATE TABLE message_media (
            mid INTEGER,
            file_name TEXT,
            mime_type TEXT,
            size INTEGER,
            duration INTEGER
        );
        CREATE TABLE message_reactions (
            mid INTEGER,
            uid INTEGER,
            reaction TEXT,
            date INTEGER
        );
        CREATE TABLE message_polls (
            mid INTEGER PRIMARY KEY,
            question TEXT
        );
        CREATE TABLE poll_options (
            mid INTEGER,
            option_text TEXT,
            vote_count INTEGER
        );
        CREATE TABLE message_locations (
            mid INTEGER,
            latitude REAL,
            longitude REAL,
            title TEXT,
            address TEXT
        );
        CREATE TABLE chat_participants (
            chat_uid INTEGER,
            user_uid INTEGER,
            admin INTEGER DEFAULT 0,
            joined_date INTEGER,
            left_date INTEGER
        );
        CREATE TABLE calls (
            call_id INTEGER PRIMARY KEY,
            uid INTEGER,
            date INTEGER,
            duration INTEGER,
            video INTEGER DEFAULT 0,
            missed INTEGER DEFAULT 0,
            outgoing INTEGER DEFAULT 0
        );
        """
    )

    conn.execute(
        "INSERT INTO users (uid, username, first_name, last_name, phone) VALUES (1001, 'alice', 'Alice', 'Smith', '+15551234567')"
    )
    conn.execute(
        "INSERT INTO dialogs (did, uid, date, unread_count) VALUES (1, 1001, 1700000000, 0)"
    )
    conn.execute(
        """
        INSERT INTO messages (mid, uid, from_uid, date, message, media, out, read_state)
        VALUES (1, 1001, 1001, 1700001000, 'Hello Telegram', 0, 0, 1)
        """
    )

    if include_reply:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, reply_to_mid, out, read_state)
            VALUES (2, 1001, 1001, 1700001100, 'Replying now', 0, 1, 1, 1)
            """
        )

    if include_attachment:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, out, read_state)
            VALUES (3, 1001, 1001, 1700001200, NULL, 1, 1, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO message_media (mid, file_name, mime_type, size)
            VALUES (3, 'photo-001.jpg', 'image/jpeg', 2048)
            """
        )

    if include_location:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, out, read_state)
            VALUES (4, 1001, 1001, 1700001300, NULL, 5, 0, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO message_locations (mid, latitude, longitude, title, address)
            VALUES (4, 37.7749, -122.4194, 'HQ', 'San Francisco')
            """
        )

    if include_edited:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, edit_date, out, read_state)
            VALUES (5, 1001, 1001, 1700001400, 'Edited text', 0, 1700001450, 1, 1)
            """
        )

    if include_pinned:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, pinned, out, read_state)
            VALUES (6, 1001, 1001, 1700001500, 'Pinned note', 0, 1, 0, 1)
            """
        )

    if include_forwarded:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, fwd_from_uid, out, read_state)
            VALUES (7, 1001, 1001, 1700001600, 'Forwarded note', 0, 2002, 0, 1)
            """
        )

    if include_poll:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, out, read_state)
            VALUES (8, 1001, 1001, 1700001700, NULL, 7, 1, 1)
            """
        )
        conn.execute("INSERT INTO message_polls (mid, question) VALUES (8, 'Lunch spot?')")
        conn.execute("INSERT INTO poll_options (mid, option_text, vote_count) VALUES (8, 'Pizza', 3)")
        conn.execute("INSERT INTO poll_options (mid, option_text, vote_count) VALUES (8, 'Sushi', 2)")

    if include_reaction:
        conn.execute(
            """
            INSERT INTO message_reactions (mid, uid, reaction, date)
            VALUES (1, 1001, '👍', 1700001800)
            """
        )

    if include_unknown_type:
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, out, read_state)
            VALUES (9, 1001, 1001, 1700001900, NULL, 999, 0, 1)
            """
        )

    if include_group:
        conn.execute(
            """
            INSERT INTO chats (uid, title, participants_count, creator_uid, date, broadcast, megagroup)
            VALUES (-2001, 'Ops Team', 3, 1001, 1700000100, 0, 1)
            """
        )
        conn.execute("INSERT INTO dialogs (did, uid, date) VALUES (2, -2001, 1700000100)")
        conn.execute(
            """
            INSERT INTO chat_participants (chat_uid, user_uid, admin, joined_date)
            VALUES (-2001, 1001, 1, 1700000100)
            """
        )
        conn.execute(
            """
            INSERT INTO chat_participants (chat_uid, user_uid, admin, joined_date)
            VALUES (-2001, 1002, 0, 1700000150)
            """
        )
        conn.execute("INSERT INTO users (uid, username, first_name) VALUES (1002, 'bob', 'Bob')")
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, out)
            VALUES (10, -2001, 1002, 1700002000, 'Group hello', 0, 0)
            """
        )

    if include_channel:
        conn.execute(
            """
            INSERT INTO chats (uid, title, participants_count, creator_uid, date, broadcast, megagroup)
            VALUES (-3001, 'News Channel', 1000, 1001, 1700000200, 1, 0)
            """
        )
        conn.execute("INSERT INTO dialogs (did, uid, date) VALUES (3, -3001, 1700000200)")
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, out)
            VALUES (11, -3001, 1001, 1700002100, 'Channel update', 0, 1)
            """
        )

    if include_call:
        conn.execute(
            """
            INSERT INTO calls (call_id, uid, date, duration, video, missed, outgoing)
            VALUES (1, 1001, 1700002200, 42, 0, 0, 1)
            """
        )

    next_mid = 100
    for index in range(message_count):
        conn.execute(
            """
            INSERT INTO messages (mid, uid, from_uid, date, message, media, out, read_state)
            VALUES (?, 1001, 1001, ?, ?, 0, ?, 1)
            """,
            (next_mid + index, 1700100000 + index, f"bulk-{index}", index % 2),
        )

    conn.commit()
    conn.close()


class TelegramParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "messaging.db")
        self.case_number = "CASE-TG-PARSER"
        self.device_uid = "DEV-TG-PARSER"
        self.evidence_root = self.tmp_dir / "evidence"
        self.db_dir = self.evidence_root / "telegram_databases"
        self.db_dir.mkdir(parents=True)
        self.images_dir = self.evidence_root / "telegram_images"
        self.images_dir.mkdir(parents=True)

        self.parser = TelegramParser()
        self.engine = create_messaging_engine(self.db_path)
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

    def _prepare_db(self, name: str = "cache4.db", **kwargs) -> Path:
        db_path = self.db_dir / name
        _create_telegram_db(db_path, **kwargs)
        return db_path

    def test_parser_validation_accepts_supported_schema(self) -> None:
        db_path = self._prepare_db()
        source = self.parser.discover(self._context())[0]
        self.assertEqual(source.path, str(db_path.resolve()))
        result = self.parser.validate_source(self._context(), source)
        self.assertTrue(result.is_valid)

    def test_parser_rejects_corrupted_database(self) -> None:
        corrupt = self.db_dir / "cache4.db"
        corrupt.write_bytes(b"not-a-sqlite-file")
        source = self.parser.discover(self._context())[0]
        result = self.parser.validate_source(self._context(), source)
        self.assertFalse(result.is_valid)

    def test_parser_rejects_unsupported_schema(self) -> None:
        unsupported = self.db_dir / "cache4.db"
        conn = sqlite3.connect(unsupported)
        conn.execute("CREATE TABLE unrelated (_id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        source = self.parser.discover(self._context())[0]
        result = self.parser.validate_source(self._context(), source)
        self.assertFalse(result.is_valid)
        self.assertTrue(any("messages" in err.lower() for err in result.errors))

    def test_conversation_participant_and_message_parsing(self) -> None:
        self._prepare_db()
        result = self.engine.execute_parser("telegram", self._context(), publish_timeline=False)
        self.assertEqual(result["sources_processed"], 1)
        self.assertGreater(result["new_messages"], 0)

        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertGreaterEqual(len(messages), 4)
        bodies = {message["body"] for message in messages if message.get("body")}
        self.assertIn("Hello Telegram", bodies)
        self.assertIn("Replying now", bodies)

        conversations = self.conversation_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid
        )
        types = {conversation["conversation_type"] for conversation in conversations}
        self.assertIn("private", types)
        self.assertIn("group", types)
        self.assertIn("channel", types)

        participants = []
        for conversation in conversations:
            participants.extend(self.participant_repository.list_by_conversation(conversation["conversation_id"]))
        self.assertGreaterEqual(len(participants), 1)

    def test_reply_relationships_are_linked(self) -> None:
        self._prepare_db()
        self.engine.execute_parser("telegram", self._context(), publish_timeline=False)
        messages = {
            message["external_message_id"]: message
            for message in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        }
        reply = messages["tg-msg-2"]
        original = messages["tg-msg-1"]
        self.assertEqual(reply["reply_to_message_id"], original["message_id"])

    def test_attachment_linking_uses_existing_evidence(self) -> None:
        self._prepare_db()
        media_path = self.images_dir / "photo-001.jpg"
        media_path.write_bytes(b"fake-image")
        evidence_manager = EvidenceManager(self.db_path)
        evidence_row = evidence_manager.register_file(
            self.case_number,
            self.device_uid,
            media_path,
            category="Telegram Images",
            collector_name="telegram_media",
        )

        self.engine.execute_parser("telegram", self._context(), publish_timeline=False)
        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        attachment_message = next(message for message in messages if message.get("attachment_id"))
        attachments = self.attachment_repository.list_by_message(attachment_message["message_id"])
        self.assertGreaterEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["evidence_id"], evidence_row["id"])

    def test_timeline_publishing_and_rerun_deduplication(self) -> None:
        self._prepare_db()
        context = self._context()
        first = self.engine.execute_parser("telegram", context, publish_timeline=True)
        second = self.engine.execute_parser("telegram", context, publish_timeline=True)

        self.assertGreater(first["timeline_events"], 0)
        self.assertEqual(second["timeline_events"], 0)
        self.assertEqual(second["new_messages"], 0)

        edited = self.timeline_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            event_type="message_edited",
        )
        reactions = self.timeline_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            event_type="reaction_added",
        )
        self.assertGreaterEqual(len(edited), 1)
        self.assertGreaterEqual(len(reactions), 1)

    def test_unknown_message_types_are_preserved(self) -> None:
        self._prepare_db()
        self.engine.execute_parser("telegram", self._context(), publish_timeline=False)
        unknown = next(
            message
            for message in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
            if message["external_message_id"] == "tg-msg-9"
        )
        self.assertEqual(unknown["message_type"], "unknown")

    def test_parser_warnings_do_not_abort_other_conversations(self) -> None:
        db_path = self._prepare_db()
        conn = sqlite3.connect(db_path)
        conn.execute("INSERT INTO dialogs (did, uid, date) VALUES (99, NULL, 1700000200)")
        conn.commit()
        conn.close()

        parsed = self.parser.parse(self._context(), self.parser.discover(self._context())[0])
        uids = {item.conversation.external_conversation_id for item in parsed.conversations}
        self.assertIn("tg-1001", uids)
        self.assertGreater(sum(len(item.messages) for item in parsed.conversations), 0)

    def test_call_log_is_stored_as_call_messages(self) -> None:
        self._prepare_db()
        self.engine.execute_parser("telegram", self._context(), publish_timeline=False)
        calls = [
            message
            for message in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
            if message.get("message_type") == "call"
        ]
        self.assertGreaterEqual(len(calls), 1)
        self.assertTrue(any("call" in (message.get("body") or "").lower() for message in calls))

    def test_large_conversation_performance(self) -> None:
        self._prepare_db(message_count=500)
        start = time.perf_counter()
        result = self.engine.execute_parser("telegram", self._context(), publish_timeline=False)
        elapsed = time.perf_counter() - start

        self.assertEqual(result["sources_processed"], 1)
        self.assertGreater(result["new_messages"], 500)
        self.assertLess(elapsed, 15.0, f"Parsing 500+ messages took too long: {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
