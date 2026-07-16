"""Phase 5.2: WhatsApp parser validation, parsing, and MessagingEngine integration tests."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.evidence.manager import EvidenceManager
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.errors import ParserValidationResult
from core.messaging.parser_base import ParserContext
from core.messaging.parsers.whatsapp_parser import WhatsAppParser
from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_msgstore_db(
    path: Path,
    *,
    include_group: bool = True,
    include_reply: bool = True,
    include_attachment: bool = True,
    include_location: bool = True,
) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE chat (
            _id INTEGER PRIMARY KEY,
            jid TEXT,
            subject TEXT,
            created_timestamp INTEGER
        );
        CREATE TABLE message (
            _id INTEGER PRIMARY KEY,
            chat_row_id INTEGER,
            key_remote_jid TEXT,
            key_from_me INTEGER,
            data TEXT,
            timestamp INTEGER,
            media_wa_type INTEGER,
            media_name TEXT,
            media_mime_type TEXT,
            media_caption TEXT,
            latitude REAL,
            longitude REAL,
            quoted_row_id INTEGER,
            forwarded INTEGER,
            status INTEGER,
            remote_resource TEXT
        );
        CREATE TABLE group_participants (
            _id INTEGER PRIMARY KEY,
            gjid TEXT,
            jid TEXT,
            admin INTEGER
        );
        CREATE TABLE call_log (
            _id INTEGER PRIMARY KEY,
            jid TEXT,
            from_me INTEGER,
            timestamp INTEGER,
            video_call INTEGER,
            duration INTEGER
        );
        """
    )
    conn.execute(
        "INSERT INTO chat (_id, jid, subject, created_timestamp) VALUES (1, '15551234567@s.whatsapp.net', 'Alice', 1700000000)"
    )
    if include_group:
        conn.execute(
            "INSERT INTO chat (_id, jid, subject, created_timestamp) VALUES (2, '120363001@g.us', 'Ops Team', 1700000100)"
        )
        conn.execute(
            "INSERT INTO group_participants (gjid, jid, admin) VALUES ('120363001@g.us', '15551234567@s.whatsapp.net', 1)"
        )
        conn.execute(
            "INSERT INTO group_participants (gjid, jid, admin) VALUES ('120363001@g.us', '15559876543@s.whatsapp.net', 0)"
        )

    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, status
        ) VALUES (1, 1, '15551234567@s.whatsapp.net', 0, 'Hello there', 1700001000, 0, 4)
        """
    )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, quoted_row_id, status
        ) VALUES (2, 1, '15551234567@s.whatsapp.net', 1, 'Replying now', 1700001100, 0, 1, 5)
        """
    )
    if include_attachment:
        conn.execute(
            """
            INSERT INTO message (
                _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type,
                media_name, media_mime_type, status
            ) VALUES (3, 1, '15551234567@s.whatsapp.net', 1, NULL, 1700001200, 1, 'IMG-001.jpg', 'image/jpeg', 5)
            """
        )
    if include_location:
        conn.execute(
            """
            INSERT INTO message (
                _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type,
                latitude, longitude, status
            ) VALUES (4, 1, '15551234567@s.whatsapp.net', 0, NULL, 1700001300, 5, 37.7749, -122.4194, 4)
            """
        )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, forwarded, status
        ) VALUES (5, 1, '15551234567@s.whatsapp.net', 0, 'Forwarded note', 1700001400, 0, 1, 4)
        """
    )
    conn.execute(
        "INSERT INTO call_log (jid, from_me, timestamp, video_call, duration) VALUES ('15551234567@s.whatsapp.net', 1, 1700001500, 0, 42)"
    )
    conn.commit()
    conn.close()


class WhatsAppParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "messaging.db")
        self.case_number = "CASE-WA-PARSER"
        self.device_uid = "DEV-WA-PARSER"
        self.evidence_root = self.tmp_dir / "evidence"
        self.db_dir = self.evidence_root / "whatsapp_databases"
        self.db_dir.mkdir(parents=True)
        self.images_dir = self.evidence_root / "whatsapp_images"
        self.images_dir.mkdir(parents=True)

        self.parser = WhatsAppParser()
        self.engine = create_messaging_engine(self.db_path)
        self.message_repository = MessageRepository(self.db_path)
        self.participant_repository = ParticipantRepository(self.db_path)
        self.attachment_repository = AttachmentRepository(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)

    def _context(self) -> ParserContext:
        return ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.evidence_root),
        )

    def _prepare_db(self, name: str = "msgstore.db") -> Path:
        db_path = self.db_dir / name
        _create_msgstore_db(db_path)
        return db_path

    def test_parser_validation_accepts_supported_schema(self) -> None:
        db_path = self._prepare_db()
        source = self.parser.discover(self._context())[0]
        self.assertEqual(source.path, str(db_path.resolve()))
        result = self.parser.validate_source(self._context(), source)
        self.assertTrue(result.is_valid)

    def test_parser_rejects_corrupted_database(self) -> None:
        corrupt = self.db_dir / "msgstore.db"
        corrupt.write_bytes(b"not-a-sqlite-file")
        source = self.parser.discover(self._context())[0]
        result = self.parser.validate_source(self._context(), source)
        self.assertFalse(result.is_valid)
        self.assertTrue(any("open" in err.lower() or "integrity" in err.lower() or "encrypted" in err.lower() for err in result.errors))

    def test_parser_rejects_unsupported_schema(self) -> None:
        unsupported = self.db_dir / "msgstore.db"
        conn = sqlite3.connect(unsupported)
        conn.execute("CREATE TABLE unrelated (_id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        source = self.parser.discover(self._context())[0]
        result = self.parser.validate_source(self._context(), source)
        self.assertFalse(result.is_valid)
        self.assertTrue(any("message" in err.lower() for err in result.errors))

    def test_parser_rejects_encrypted_database(self) -> None:
        encrypted = self.db_dir / "msgstore.db.crypt14"
        encrypted.write_bytes(b"SQLite encrypt")
        sources = self.parser.discover(self._context())
        encrypted_source = next(source for source in sources if "crypt14" in source.path)
        result = self.parser.validate_source(self._context(), encrypted_source)
        self.assertFalse(result.is_valid)
        self.assertTrue(any("backup key" in err.lower() for err in result.errors))

    def test_conversation_participant_and_message_parsing(self) -> None:
        self._prepare_db()
        result = self.engine.execute_parser("whatsapp", self._context(), publish_timeline=False)
        self.assertEqual(result["sources_processed"], 1)
        self.assertGreater(result["new_messages"], 0)

        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        self.assertGreaterEqual(len(messages), 4)
        bodies = {message["body"] for message in messages if message.get("body")}
        self.assertIn("Hello there", bodies)
        self.assertIn("Replying now", bodies)

        participants = []
        from database.repositories.conversation_repository import ConversationRepository

        conversations = ConversationRepository(self.db_path).filter(
            case_number=self.case_number, device_uid=self.device_uid
        )
        for conversation in conversations:
            participants.extend(self.participant_repository.list_by_conversation(conversation["conversation_id"]))
        self.assertGreaterEqual(len(participants), 1)

    def test_reply_relationships_are_linked(self) -> None:
        self._prepare_db()
        self.engine.execute_parser("whatsapp", self._context(), publish_timeline=False)
        messages = {
            message["external_message_id"]: message
            for message in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        }
        reply = messages["wa-msg-2"]
        original = messages["wa-msg-1"]
        self.assertEqual(reply["reply_to_message_id"], original["message_id"])

    def test_attachment_linking_uses_existing_evidence(self) -> None:
        self._prepare_db()
        media_path = self.images_dir / "IMG-001.jpg"
        media_path.write_bytes(b"fake-image")
        evidence_manager = EvidenceManager(self.db_path)
        evidence_row = evidence_manager.register_file(
            self.case_number,
            self.device_uid,
            media_path,
            category="WhatsApp Images",
            collector_name="whatsapp_media",
        )

        self.engine.execute_parser("whatsapp", self._context(), publish_timeline=False)
        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        attachment_message = next(
            message for message in messages if message.get("external_message_id") == "wa-msg-3"
        )
        attachments = self.attachment_repository.list_by_message(attachment_message["message_id"])
        self.assertGreaterEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["evidence_id"], evidence_row["id"])

    def test_timeline_publishing_and_rerun_deduplication(self) -> None:
        self._prepare_db()
        context = self._context()
        first = self.engine.execute_parser("whatsapp", context, publish_timeline=True)
        second = self.engine.execute_parser("whatsapp", context, publish_timeline=True)

        self.assertGreater(first["timeline_events"], 0)
        self.assertEqual(second["timeline_events"], 0)
        self.assertEqual(second["new_messages"], 0)

        sent = self.timeline_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            event_type="message_sent",
        )
        received = self.timeline_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            event_type="message_received",
        )
        self.assertGreater(len(sent), 0)
        self.assertGreater(len(received), 0)

        supplements = self.timeline_repository.filter(
            case_number=self.case_number,
            device_uid=self.device_uid,
            event_type="location_shared",
        )
        self.assertGreaterEqual(len(supplements), 1)

    def test_parser_warnings_do_not_abort_other_conversations(self) -> None:
        db_path = self._prepare_db()
        conn = sqlite3.connect(db_path)
        conn.execute(
            "INSERT INTO chat (_id, jid, subject, created_timestamp) VALUES (99, NULL, 'Broken', 1700000200)"
        )
        conn.commit()
        conn.close()

        parsed = self.parser.parse(self._context(), self.parser.discover(self._context())[0])
        jids = {item.conversation.external_conversation_id for item in parsed.conversations}
        self.assertIn("15551234567@s.whatsapp.net", jids)
        self.assertGreater(
            sum(len(item.messages) for item in parsed.conversations),
            0,
        )


if __name__ == "__main__":
    unittest.main()
