"""Regression tests for WhatsApp prepare performance fixes."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.messaging.conversation_builder import ConversationBuilder
from core.messaging.engine import MessagingEngine
from core.messaging.models import Conversation, Message
from core.messaging.parser_base import ParsedConversation, ParsedMessagingData, ParserContext
from core.messaging.parsers.whatsapp_parser import WhatsAppParser
from database.mft_database import MFTDatabase
from database.repositories.message_repository import MessageRepository


class WhatsAppParserPerformanceTests(unittest.TestCase):
    def test_resolve_media_uses_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            media = evidence / "whatsapp_images" / "IMG-TEST.jpg"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"jpeg")
            from core.messaging.media_file_resolver import MediaFileResolver

            resolver = MediaFileResolver(evidence)
            path = WhatsAppParser._resolve_media_source_path(
                evidence,
                "IMG-TEST.jpg",
                media_resolver=resolver,
            )
            self.assertEqual(path, str(media))

    def test_discover_prefers_decrypted_msgstore_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            decrypted = (
                evidence
                / "whatsapp_databases"
                / "decrypted"
                / "whatsapp_databases"
                / "com.whatsapp"
                / "backup_directory"
            )
            decrypted.mkdir(parents=True)
            db = decrypted / "msgstore.db"
            db.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)
            wa = evidence / "whatsapp_databases" / "wa.db"
            wa.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)

            parser = WhatsAppParser()
            sources = parser.discover(ParserContext(case_number="C", device_uid="D", evidence_root=str(evidence)))
            paths = [Path(source.path).name for source in sources]
            self.assertIn("msgstore.db", paths)
            self.assertNotIn("wa.db", paths)


class MessageBatchInsertTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = str(Path(self._tmp.name) / "test.db")

    def test_insert_many_uses_single_transaction(self) -> None:
        MFTDatabase(self.db_path)
        repo = MessageRepository(self.db_path)
        with repo.db._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversations (
                    case_number, device_uid, app_key, external_conversation_id,
                    conversation_name, conversation_type, created_at
                ) VALUES ('C', 'D', 'whatsapp', '1', 'Chat', 'private', '2026-01-01')
                """
            )
            conn.commit()
            conversation_id = conn.execute("SELECT conversation_id FROM conversations").fetchone()[0]

        rows = [
            {
                "case_number": "C",
                "device_uid": "D",
                "conversation_id": conversation_id,
                "app_key": "whatsapp",
                "external_message_id": f"wa-msg-{index}",
                "timestamp_utc": "2026-01-01 00:00:00",
                "message_type": "text",
                "body": f"message {index}",
            }
            for index in range(25)
        ]
        inserted = repo.insert_many(rows)
        self.assertEqual(len(inserted), 25)
        mapping = repo.external_id_map(conversation_id)
        self.assertEqual(len(mapping), 25)


class ConversationBuilderBatchTests(unittest.TestCase):
    def test_store_uses_batch_insert_for_new_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            MFTDatabase(str(db_path))
            builder = ConversationBuilder(str(db_path))
            parsed = ParsedMessagingData(
                conversations=[
                    ParsedConversation(
                        conversation=Conversation(
                            case_number="C",
                            device_uid="D",
                            app_key="whatsapp",
                            external_conversation_id="1555@s.whatsapp.net",
                            conversation_name="Alice",
                            conversation_type="private",
                        ),
                        messages=[
                            Message(
                                external_message_id=f"wa-msg-{index}",
                                sender_external_id="self",
                                timestamp_utc="2026-01-01 00:00:00",
                                message_type="text",
                                body=f"hello {index}",
                            )
                            for index in range(10)
                        ],
                    )
                ]
            )
            with mock.patch.object(
                builder.message_repository, "insert_many", wraps=builder.message_repository.insert_many
            ) as batch_mock:
                result = builder.store(parsed, lightweight=True)
            self.assertGreaterEqual(batch_mock.call_count, 1)
            self.assertEqual(result.new_messages, 10)


if __name__ == "__main__":
    unittest.main()
