"""Phase 8.2 — WhatsApp Conversation Recovery Engine tests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.chat_parser.attachment_builder import AttachmentBuilder
from core.chat_parser.conversation_builder import WhatsAppConversationBuilder
from core.chat_parser.conversation_engine import WhatsAppConversationEngine
from core.chat_parser.evidence_mapper import EvidenceMapper
from core.chat_parser.models import RecoveryArtifact, RecoveryContext
from core.chat_parser.normalizer import load_recovery_artifacts
from core.chat_parser.search import ChatRecoverySearch
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext


MESSAGE_DDL = """
CREATE TABLE message (
    _id INTEGER PRIMARY KEY, chat_row_id INTEGER, key_remote_jid TEXT, key_from_me INTEGER,
    data TEXT, timestamp INTEGER, media_wa_type INTEGER, media_name TEXT, media_mime_type TEXT,
    media_caption TEXT, latitude REAL, longitude REAL, quoted_row_id INTEGER, forwarded INTEGER,
    status INTEGER, remote_resource TEXT
);
"""


def _build_msgstore(db_path: Path, *, message_count: int = 2, group: bool = False) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE chat (_id INTEGER PRIMARY KEY, jid TEXT, subject TEXT, created_timestamp INTEGER);
        """
        + MESSAGE_DDL
        + """
        CREATE TABLE group_participants (_id INTEGER PRIMARY KEY, group_jid TEXT, user TEXT, rank INTEGER);
        """
    )
    jid = "120363012345678901@g.us" if group else "15551234567@s.whatsapp.net"
    conn.execute("INSERT INTO chat VALUES (1, ?, ?, 1700000000)", (jid, "Test Group" if group else None))
    if group:
        conn.execute(
            "INSERT INTO group_participants VALUES (1, ?, '15559876543@s.whatsapp.net', 0)",
            (jid,),
        )
    for index in range(message_count):
        conn.execute(
            "INSERT INTO message (_id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, forwarded) "
            "VALUES (?, 1, ?, ?, ?, ?, 0, 0)",
            (index + 1, jid, index % 2, f"message {index}", 1700000001000 + index * 1000),
        )
    conn.commit()
    conn.close()


class IndividualChatTests(unittest.TestCase):
    def test_reconstruct_individual_chat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            _build_msgstore(db)
            index = [{"path": "evidence/whatsapp_databases/msgstore.db", "collector": "whatsapp_media", "sha256": "abc"}]
            (device / "evidence_index.json").write_text(json.dumps(index), encoding="utf-8")

            engine = WhatsAppConversationEngine(
                device_root=device,
                evidence_root=evidence,
                case_number="CASE-82",
                device_uid="dev1",
                db_path=str(Path(tmp) / "test.db"),
            )
            result = engine.recover(evidence_index=index)
            self.assertEqual(result.status, "success")
            self.assertGreater(result.messages, 0)


class GroupChatTests(unittest.TestCase):
    def test_reconstruct_group_chat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            _build_msgstore(db, group=True)
            index = [{"path": "evidence/whatsapp_databases/msgstore.db", "collector": "whatsapp_media"}]
            context = RecoveryContext(case_number="CASE-82", device_uid="dev1", evidence_root=str(evidence), device_root=str(device))
            builder = WhatsAppConversationBuilder(context, index)
            parsed = builder.from_sqlite_artifact(
                RecoveryArtifact(path=str(db), parser_ready=True, capability="parse_conversations")
            )
            self.assertEqual(len(parsed.conversations), 1)
            self.assertGreater(len(parsed.conversations[0].messages), 0)


class ReplyAndForwardTests(unittest.TestCase):
    def test_reply_and_forwarded_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            db.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(db)
            conn.executescript(
                """
                CREATE TABLE chat (_id INTEGER PRIMARY KEY, jid TEXT, subject TEXT, created_timestamp INTEGER);
                """
                + MESSAGE_DDL
            )
            conn.execute("INSERT INTO chat VALUES (1, '1555@s.whatsapp.net', NULL, 1700000000)")
            conn.execute(
                "INSERT INTO message (_id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, forwarded) "
                "VALUES (1, 1, '1555@s.whatsapp.net', 0, 'original', 1700000001000, 0, 0)"
            )
            conn.execute(
                "INSERT INTO message (_id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, quoted_row_id, forwarded) "
                "VALUES (2, 1, '1555@s.whatsapp.net', 1, 'reply', 1700000002000, 0, 1, 1)"
            )
            conn.commit()
            conn.close()

            context = RecoveryContext(case_number="C", device_uid="d", evidence_root=str(evidence), device_root=str(device))
            builder = WhatsAppConversationBuilder(context, [])
            parsed = builder.from_sqlite_artifact(RecoveryArtifact(path=str(db), parser_ready=True, capability="parse_conversations"))
            msgs = parsed.conversations[0].messages
            self.assertTrue(any(m.forwarded for m in msgs))
            self.assertTrue(any(m.reply_to_external_id for m in msgs))


class AttachmentLinkingTests(unittest.TestCase):
    def test_media_linked_to_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            media = evidence / "whatsapp_images" / "IMG-001.jpg"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"jpeg")
            index = [{"path": "evidence/whatsapp_images/IMG-001.jpg", "evidence_id": 99, "sha256": "hash99", "collector": "whatsapp_media"}]
            mapper = EvidenceMapper(index, device)
            builder = AttachmentBuilder(mapper, evidence)
            from core.messaging.parsers.whatsapp_db_reader import WhatsAppMessageRow

            row = WhatsAppMessageRow(
                message_id=1, chat_id=1, remote_jid="x", from_me=True, body=None, timestamp_raw=1,
                media_wa_type=1, media_name="IMG-001.jpg", media_mime_type="image/jpeg",
                media_caption=None, latitude=None, longitude=None, quote_row_id=None, forwarded=False, status=None,
            )
            attachments = builder.build_recovery_attachment(row)
            self.assertEqual(attachments[0].evidence_id, 99)


class ExportParsingTests(unittest.TestCase):
    def test_export_txt_parsed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            export = evidence / "whatsapp_documents" / "chat_export.txt"
            export.parent.mkdir(parents=True)
            export.write_text(
                "01/02/2024, 10:15 - Alice: Hello there\n01/02/2024, 10:16 - You: Hi\n",
                encoding="utf-8",
            )
            context = RecoveryContext(case_number="C", device_uid="d", evidence_root=str(evidence), device_root=str(device))
            builder = WhatsAppConversationBuilder(context, [])
            parsed = builder.from_export_artifact(
                RecoveryArtifact(path=str(export), parser_ready=True, capability="parse_export")
            )
            self.assertEqual(len(parsed.conversations[0].messages), 2)


class PartialAcquisitionTests(unittest.TestCase):
    def test_media_only_no_fabrication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            media = evidence / "whatsapp_images" / "only.jpg"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"x")
            index = [{"path": "evidence/whatsapp_images/only.jpg", "collector": "whatsapp_media"}]
            engine = WhatsAppConversationEngine(
                device_root=device,
                evidence_root=evidence,
                case_number="C",
                device_uid="d",
                db_path=str(Path(tmp) / "t.db"),
            )
            result = engine.recover(evidence_index=index)
            self.assertEqual(result.messages, 0)
            self.assertIn("No parser-ready", result.warnings[0])


class LargeDatasetTests(unittest.TestCase):
    def test_many_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            _build_msgstore(db, message_count=200)
            index = [{"path": "evidence/whatsapp_databases/msgstore.db", "collector": "whatsapp_media"}]
            context = RecoveryContext(case_number="C", device_uid="d", evidence_root=str(evidence), device_root=str(device))
            builder = WhatsAppConversationBuilder(context, index)
            parsed = builder.from_sqlite_artifact(RecoveryArtifact(path=str(db), parser_ready=True, capability="parse_conversations"))
            self.assertEqual(len(parsed.conversations[0].messages), 200)


class TimelineTests(unittest.TestCase):
    def test_timeline_events_generated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            _build_msgstore(db)
            context = RecoveryContext(case_number="C", device_uid="d", evidence_root=str(evidence), device_root=str(device))
            builder = WhatsAppConversationBuilder(context, [])
            parsed = builder.from_sqlite_artifact(RecoveryArtifact(path=str(db), parser_ready=True, capability="parse_conversations"))
            self.assertGreater(len(parsed.timeline_events), 0)
            types = {e.event_type for e in parsed.timeline_events}
            self.assertTrue(types & {"message_sent", "message_received"})


class UnknownMessageTypeTests(unittest.TestCase):
    def test_unknown_media_type_handled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            db.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(db)
            conn.executescript(
                "CREATE TABLE chat (_id INTEGER PRIMARY KEY, jid TEXT, subject TEXT, created_timestamp INTEGER);"
                + MESSAGE_DDL
            )
            conn.execute("INSERT INTO chat VALUES (1, '1555@s.whatsapp.net', NULL, 1)")
            conn.execute(
                "INSERT INTO message (_id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type) "
                "VALUES (1, 1, '1555@s.whatsapp.net', 0, 'x', 1, 9999)"
            )
            conn.commit()
            conn.close()
            context = RecoveryContext(case_number="C", device_uid="d", evidence_root=str(evidence), device_root=str(device))
            builder = WhatsAppConversationBuilder(context, [])
            parsed = builder.from_sqlite_artifact(RecoveryArtifact(path=str(db), parser_ready=True, capability="parse_conversations"))
            self.assertEqual(parsed.conversations[0].messages[0].message_type, "unknown")


class NormalizerTests(unittest.TestCase):
    def test_load_artifacts_from_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            _build_msgstore(db)
            index = [{"path": "evidence/whatsapp_databases/msgstore.db", "collector": "whatsapp_media"}]
            artifacts = load_recovery_artifacts(device, index)
            self.assertTrue(any(a.parser_ready for a in artifacts))


if __name__ == "__main__":
    unittest.main()
