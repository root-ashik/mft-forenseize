"""Tests for WhatsApp media linking helpers."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.messaging.media_file_resolver import MediaFileResolver
from core.messaging.whatsapp_media_index import WhatsAppMediaIndex, media_basename


class WhatsAppMediaLinkingTests(unittest.TestCase):
    def test_media_basename_prefers_media_name(self) -> None:
        self.assertEqual(
            media_basename("Media/WhatsApp Images/IMG-20260301-WA0000.jpg", "IMG-20260301-WA0000.jpg"),
            "IMG-20260301-WA0000.jpg",
        )
        self.assertEqual(
            media_basename("Media/WhatsApp Stickers/STK-20260228-WA0001.webp", None),
            "STK-20260228-WA0001.webp",
        )

    def test_whatsapp_media_index_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            decrypted = root / "whatsapp_databases" / "decrypted" / "whatsapp_databases" / "com.whatsapp" / "backup_directory"
            decrypted.mkdir(parents=True)
            db_path = decrypted / "msgstore.db"
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE message_media (message_row_id INTEGER, file_path TEXT, media_name TEXT, mime_type TEXT)"
            )
            conn.execute(
                "INSERT INTO message_media VALUES (5844, 'Media/WhatsApp Images/IMG-20260319-WA0001.jpg', NULL, 'image/jpeg')"
            )
            conn.commit()
            conn.close()

            index = WhatsAppMediaIndex(root)
            lookup = index.lookup("wa-msg-5844")
            self.assertIsNotNone(lookup)
            self.assertEqual(lookup[0], "IMG-20260319-WA0001.jpg")
            self.assertEqual(lookup[1], "image/jpeg")

    def test_media_file_resolver_indexes_evidence_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media_dir = root / "whatsapp_media" / "com.whatsapp" / "media_directory"
            media_dir.mkdir(parents=True)
            file_path = media_dir / "IMG-20260319-WA0001.jpg"
            file_path.write_bytes(b"fake")

            resolver = MediaFileResolver(root)
            resolver._index_evidence_row(
                {
                    "id": 99,
                    "filename": "IMG-20260319-WA0001.jpg",
                    "path": str(file_path),
                    "destination_path": str(file_path),
                    "mime_type": "image/jpeg",
                }
            )
            evidence = resolver.resolve_evidence("IMG-20260319-WA0001.jpg")
            self.assertIsNotNone(evidence)
            self.assertEqual(evidence["id"], 99)
            resolved = resolver.resolve("IMG-20260319-WA0001.jpg")
            self.assertEqual(resolved, file_path)


if __name__ == "__main__":
    unittest.main()
