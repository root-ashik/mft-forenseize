"""Phase 5.4: WhatsApp advanced artifact parsing tests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext
from core.messaging.parsers.whatsapp_parser import WhatsAppParser
from database.repositories.conversation_repository import ConversationRepository
from database.repositories.message_reaction_repository import MessageReactionRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.timeline_repository import TimelineRepository


def _create_advanced_msgstore_db(path: Path, *, user_version: int = 12) -> None:
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {user_version}")
    conn.executescript(
        """
        CREATE TABLE jid (
            _id INTEGER PRIMARY KEY,
            user TEXT,
            server TEXT,
            push_name TEXT,
            display_name TEXT
        );
        CREATE TABLE chat (
            _id INTEGER PRIMARY KEY,
            jid TEXT,
            subject TEXT,
            description TEXT,
            created_timestamp INTEGER,
            archived INTEGER,
            pinned INTEGER,
            muted INTEGER,
            unseen_message_count INTEGER,
            sort_timestamp INTEGER,
            owner TEXT,
            invite_code TEXT,
            is_community INTEGER,
            parent_group_jid TEXT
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
            remote_resource TEXT,
            starred INTEGER,
            edited INTEGER,
            forwarded_score INTEGER,
            view_once INTEGER,
            ephemeral INTEGER,
            expire_timestamp INTEGER,
            received_timestamp INTEGER,
            receipt_server_timestamp INTEGER,
            receipt_device_timestamp INTEGER,
            read_timestamp INTEGER,
            media_duration INTEGER,
            media_file_length INTEGER,
            media_width INTEGER,
            media_height INTEGER,
            thumb_image TEXT,
            location_details TEXT,
            address TEXT,
            accuracy REAL,
            vcard TEXT
        );
        CREATE TABLE group_participants (
            _id INTEGER PRIMARY KEY,
            gjid TEXT,
            jid TEXT,
            admin INTEGER,
            join_time INTEGER,
            leave_time INTEGER
        );
        CREATE TABLE call_log (
            _id INTEGER PRIMARY KEY,
            jid TEXT,
            from_me INTEGER,
            timestamp INTEGER,
            video_call INTEGER,
            duration INTEGER,
            result INTEGER
        );
        CREATE TABLE message_reactions (
            _id INTEGER PRIMARY KEY,
            message_row_id INTEGER,
            sender_jid TEXT,
            reaction TEXT,
            timestamp INTEGER
        );
        CREATE TABLE message_poll (
            _id INTEGER PRIMARY KEY,
            message_row_id INTEGER,
            name TEXT
        );
        CREATE TABLE message_poll_option (
            _id INTEGER PRIMARY KEY,
            message_row_id INTEGER,
            option_text TEXT,
            vote_count INTEGER
        );
        """
    )
    conn.execute(
        "INSERT INTO jid (_id, user, server, push_name, display_name) VALUES (1, '15551234567', 's.whatsapp.net', 'Alice Push', 'Alice')"
    )
    conn.execute(
        """
        INSERT INTO chat (
            _id, jid, subject, description, created_timestamp, archived, pinned, muted,
            unseen_message_count, sort_timestamp, owner, invite_code, is_community, parent_group_jid
        ) VALUES (
            1, '15551234567@s.whatsapp.net', 'Alice', NULL, 1700000000, 0, 1, 1, 2, 1700002000, NULL, NULL, 0, NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO chat (
            _id, jid, subject, description, created_timestamp, archived, pinned, muted,
            unseen_message_count, sort_timestamp, owner, invite_code, is_community, parent_group_jid
        ) VALUES (
            2, '120363001@g.us', 'Ops Team', 'Operations group', 1700000100, 1, 0, 0, 0, 1700002100,
            '15551234567@s.whatsapp.net', 'INVITE123', 0, NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO group_participants (gjid, jid, admin, join_time) VALUES ('120363001@g.us', '15551234567@s.whatsapp.net', 1, 1700000100)"
    )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, starred, edited, status
        ) VALUES (1, 1, '15551234567@s.whatsapp.net', 0, 'Pinned chat hello', 1700001000, 0, 1, 1, 5)
        """
    )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type,
            view_once, media_name, media_mime_type, media_duration, media_width, media_height, status
        ) VALUES (2, 1, '15551234567@s.whatsapp.net', 1, NULL, 1700001100, 1, 1, 'VIEWONCE.jpg', 'image/jpeg', 3, 800, 600, 5)
        """
    )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type,
            latitude, longitude, location_details, address, accuracy, status
        ) VALUES (3, 1, '15551234567@s.whatsapp.net', 0, NULL, 1700001200, 5, 37.77, -122.42, 'Golden Gate', 'San Francisco', 12.5, 4)
        """
    )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, vcard, status
        ) VALUES (4, 1, '15551234567@s.whatsapp.net', 0, NULL, 1700001300, 4,
        'BEGIN:VCARD\\nFN:Jane Doe\\nTEL:+15559876543\\nORG:Example Inc\\nEMAIL:jane@example.com\\nEND:VCARD', 4)
        """
    )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, status
        ) VALUES (5, 1, '15551234567@s.whatsapp.net', 0, 'Unknown payload', 1700001400, 999, 4)
        """
    )
    conn.execute(
        """
        INSERT INTO message (
            _id, chat_row_id, key_remote_jid, key_from_me, data, timestamp, media_wa_type, status
        ) VALUES (6, 1, '15551234567@s.whatsapp.net', 0, NULL, 1700001500, 66, 4)
        """
    )
    conn.execute(
        "INSERT INTO message_reactions (message_row_id, sender_jid, reaction, timestamp) VALUES (1, '15551234567@s.whatsapp.net', '👍', 1700001005)"
    )
    conn.execute("INSERT INTO message_poll (message_row_id, name) VALUES (6, 'Lunch spot?')")
    conn.execute("INSERT INTO message_poll_option (message_row_id, option_text, vote_count) VALUES (6, 'Pizza', 3)")
    conn.execute("INSERT INTO message_poll_option (message_row_id, option_text, vote_count) VALUES (6, 'Sushi', 1)")
    conn.execute(
        "INSERT INTO call_log (jid, from_me, timestamp, video_call, duration, result) VALUES ('15551234567@s.whatsapp.net', 0, 1700001600, 1, 0, 5)"
    )
    conn.execute(
        "INSERT INTO call_log (jid, from_me, timestamp, video_call, duration, result) VALUES ('15551234567@s.whatsapp.net', 1, 1700001700, 0, 55, 0)"
    )
    conn.commit()
    conn.close()


class WhatsAppAdvancedParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = str(self.tmp_dir / "messaging.db")
        self.case_number = "CASE-WA-ADV"
        self.device_uid = "DEV-WA-ADV"
        self.evidence_root = self.tmp_dir / "evidence" / "whatsapp_databases"
        self.evidence_root.mkdir(parents=True)
        self.db_file = self.evidence_root / "msgstore.db"
        _create_advanced_msgstore_db(self.db_file)

        self.parser = WhatsAppParser()
        self.engine = create_messaging_engine(self.db_path)
        self.context = ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.tmp_dir / "evidence"),
        )
        self.engine.execute_parser("whatsapp", self.context, publish_timeline=True)

        self.conversation_repository = ConversationRepository(self.db_path)
        self.message_repository = MessageRepository(self.db_path)
        self.reaction_repository = MessageReactionRepository(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)

    def test_pinned_and_archived_chat_metadata(self) -> None:
        conversations = self.conversation_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        by_name = {row["conversation_name"]: row for row in conversations}
        alice = by_name["Alice"]
        ops = by_name["Ops Team"]
        alice_meta = json.loads(alice["metadata_json"])
        ops_meta = json.loads(ops["metadata_json"])
        self.assertTrue(alice_meta["pinned"])
        self.assertTrue(alice_meta["muted"])
        self.assertEqual(alice_meta["unread_count"], 2)
        self.assertTrue(ops_meta["archived"])
        self.assertEqual(ops_meta["group_description"], "Operations group")
        self.assertEqual(ops_meta["group_creator"], "15551234567@s.whatsapp.net")
        self.assertEqual(ops_meta["invite_link"], "INVITE123")

    def test_starred_and_edited_messages(self) -> None:
        messages = {
            row["external_message_id"]: row
            for row in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        }
        starred = messages["wa-msg-1"]
        self.assertEqual(starred["edited_flag"], 1)
        meta = json.loads(starred["metadata_json"])
        self.assertTrue(meta["starred"])
        edited_events = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="message_edited"
        )
        starred_events = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="message_starred"
        )
        self.assertGreaterEqual(len(edited_events), 1)
        self.assertGreaterEqual(len(starred_events), 1)

    def test_view_once_media_metadata(self) -> None:
        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        view_once = next(row for row in messages if row["external_message_id"] == "wa-msg-2")
        meta = json.loads(view_once["metadata_json"])
        self.assertTrue(meta["view_once"])
        events = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="view_once_media"
        )
        self.assertGreaterEqual(len(events), 1)

    def test_reactions_are_stored(self) -> None:
        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        target = next(row for row in messages if row["external_message_id"] == "wa-msg-1")
        reactions = self.reaction_repository.list_by_message(target["message_id"])
        self.assertEqual(len(reactions), 1)
        events = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="reaction_added"
        )
        self.assertGreaterEqual(len(events), 1)

    def test_poll_parsing(self) -> None:
        messages = self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        poll_message = next(row for row in messages if row["external_message_id"] == "wa-msg-6")
        meta = json.loads(poll_message["metadata_json"])
        self.assertEqual(meta["poll"]["question"], "Lunch spot?")
        self.assertIn("Pizza", meta["poll"]["options"])
        events = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="poll_created"
        )
        self.assertGreaterEqual(len(events), 1)

    def test_group_metadata_and_participant_join(self) -> None:
        events = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="participant_added"
        )
        self.assertGreaterEqual(len(events), 1)

    def test_call_metadata(self) -> None:
        missed = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="call_missed"
        )
        ended = self.timeline_repository.filter(
            case_number=self.case_number, device_uid=self.device_uid, event_type="call_ended"
        )
        self.assertGreaterEqual(len(missed), 1)
        self.assertGreaterEqual(len(ended), 1)

    def test_location_and_contact_and_unknown_types(self) -> None:
        messages = {
            row["external_message_id"]: row
            for row in self.message_repository.filter(case_number=self.case_number, device_uid=self.device_uid)
        }
        self.assertEqual(messages["wa-msg-3"]["message_type"], "location")
        self.assertEqual(messages["wa-msg-4"]["message_type"], "contact")
        self.assertEqual(messages["wa-msg-5"]["message_type"], "unknown")

    def test_schema_version_compatibility(self) -> None:
        alt_db = self.evidence_root / "wa.db"
        _create_advanced_msgstore_db(alt_db, user_version=55)
        parser = WhatsAppParser()
        context = ParserContext(
            case_number=self.case_number,
            device_uid=self.device_uid,
            evidence_root=str(self.tmp_dir / "evidence"),
        )
        source = parser.discover(context)
        v30_source = next(item for item in source if item.path.endswith("wa.db"))
        result = parser.validate_source(context, v30_source)
        self.assertTrue(result.is_valid)
        parsed = parser.parse(context, v30_source)
        self.assertGreater(len(parsed.conversations), 0)
        self.assertTrue(any("Schema user_version 55" in warning for warning in result.warnings))


if __name__ == "__main__":
    unittest.main()
