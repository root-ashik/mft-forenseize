"""Tests for Telegram contact and media helpers."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.messaging.telegram_contact_loader import load_telegram_contact_names
from core.messaging.telegram_media_index import TelegramMediaIndex


class TelegramHelperTests(unittest.TestCase):
    def test_load_telegram_contact_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            db_dir = evidence / "telegram_databases"
            db_dir.mkdir(parents=True)
            db_path = db_dir / "cache4.db"
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE users (uid INTEGER PRIMARY KEY, username TEXT, first_name TEXT, last_name TEXT, phone TEXT)"
            )
            conn.execute(
                "INSERT INTO users VALUES (1001, 'alice', 'Alice', 'Smith', '+15551234567')"
            )
            conn.commit()
            conn.close()

            names = load_telegram_contact_names(evidence)
            self.assertEqual(names["tg-1001"], "Alice Smith")
            self.assertEqual(names["1001"], "Alice Smith")

    def test_telegram_media_index_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            db_dir = evidence / "telegram_databases"
            db_dir.mkdir(parents=True)
            db_path = db_dir / "cache4.db"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE message_media (mid INTEGER, file_name TEXT, mime_type TEXT)")
            conn.execute("INSERT INTO message_media VALUES (42, 'photo-42.jpg', 'image/jpeg')")
            conn.commit()
            conn.close()

            index = TelegramMediaIndex(evidence)
            lookup = index.lookup("tg-msg-42")
            self.assertIsNotNone(lookup)
            self.assertEqual(lookup[0], "photo-42.jpg")
            self.assertEqual(lookup[1], "image/jpeg")


if __name__ == "__main__":
    unittest.main()
