"""Tests for cleared-chat helpers and WhatsApp WAL merge."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.messaging.parsers.whatsapp_db_reader import WhatsAppDatabaseReader
from core.messaging.parsers.whatsapp_wal_merge import companion_wal_path, prepare_wal_merged_database
from ui.conversation_viewer import (
    cleared_conversation_label,
    is_cleared_conversation,
)


class ClearedConversationHelperTests(unittest.TestCase):
    def test_empty_chat_is_cleared(self) -> None:
        summary = {"message_count": 0, "total_message_count": 0}
        self.assertTrue(is_cleared_conversation(summary))
        self.assertEqual(cleared_conversation_label(summary), "Cleared — no messages")

    def test_system_only_chat_is_cleared(self) -> None:
        summary = {"message_count": 0, "total_message_count": 2}
        self.assertTrue(is_cleared_conversation(summary))
        self.assertEqual(cleared_conversation_label(summary), "Cleared — system only")

    def test_active_chat_is_not_cleared(self) -> None:
        summary = {"message_count": 3, "total_message_count": 4}
        self.assertFalse(is_cleared_conversation(summary))


class WhatsAppWalMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "msgstore.db"
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE message (_id INTEGER PRIMARY KEY, chat_row_id INTEGER, data TEXT, timestamp INTEGER)")
        conn.execute("INSERT INTO message (_id, chat_row_id, data, timestamp) VALUES (1, 1, 'hello', 100)")
        conn.commit()
        conn.close()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_no_wal_returns_original_path(self) -> None:
        merged, cleanup = prepare_wal_merged_database(self.db_path)
        self.assertEqual(merged, self.db_path)
        cleanup()

    def test_wal_sidecar_is_detected(self) -> None:
        wal = self.db_path.with_name(f"{self.db_path.name}-wal")
        wal.write_bytes(b"\x00" * 32)
        self.assertEqual(companion_wal_path(self.db_path), wal)


class WhatsAppRevokedMessageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "msgstore.db"
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE jid (_id INTEGER PRIMARY KEY, raw_string TEXT)")
        conn.execute("CREATE TABLE chat (_id INTEGER PRIMARY KEY, jid_row_id INTEGER)")
        conn.execute("CREATE TABLE message (_id INTEGER PRIMARY KEY, chat_row_id INTEGER, data TEXT, timestamp INTEGER)")
        conn.execute("CREATE TABLE message_revoked (message_row_id INTEGER, revoked_key_id TEXT, revoke_timestamp INTEGER)")
        conn.execute("INSERT INTO jid (_id, raw_string) VALUES (1, 'user@s.whatsapp.net')")
        conn.execute("INSERT INTO chat (_id, jid_row_id) VALUES (1, 1)")
        conn.execute("INSERT INTO message (_id, chat_row_id, data, timestamp) VALUES (10, 1, 'deleted text', 100)")
        conn.execute(
            "INSERT INTO message_revoked (message_row_id, revoked_key_id, revoke_timestamp) VALUES (10, 'ABC', 200)"
        )
        conn.commit()
        conn.close()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_revoked_messages_are_marked_deleted(self) -> None:
        with WhatsAppDatabaseReader(self.db_path) as reader:
            self.assertIn(10, reader._revoked_message_ids)


if __name__ == "__main__":
    unittest.main()
