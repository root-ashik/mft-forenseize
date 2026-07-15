"""Tests for contact resolver LID and phone fallbacks."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.messaging.contact_resolver import ContactResolver, _format_phone_display


class ContactResolverTests(unittest.TestCase):
    def test_format_phone_display_india(self) -> None:
        self.assertEqual(_format_phone_display("919061571016"), "+91 90615 71016")

    def test_lid_resolves_to_phone_when_contact_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            decrypted = (
                root
                / "whatsapp_databases"
                / "decrypted"
                / "whatsapp_databases"
                / "com.whatsapp"
                / "backup_directory"
            )
            decrypted.mkdir(parents=True)
            db_path = decrypted / "msgstore.db"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE jid (_id INTEGER, user TEXT, server TEXT)")
            conn.execute("CREATE TABLE jid_map (lid_row_id INTEGER, jid_row_id INTEGER)")
            conn.execute("INSERT INTO jid VALUES (1, '269994680127689', 'lid')")
            conn.execute("INSERT INTO jid VALUES (2, '919061571016', 's.whatsapp.net')")
            conn.execute("INSERT INTO jid_map VALUES (1, 2)")
            conn.commit()
            conn.close()

            resolver = ContactResolver(
                case_number="CASE-1",
                device_uid="DEV-1",
                evidence_root=root,
            )
            name = resolver.resolve_conversation_name(
                {
                    "external_conversation_id": "269994680127689@lid",
                    "conversation_name": "269994680127689",
                }
            )
            self.assertEqual(name, "+91 90615 71016")


if __name__ == "__main__":
    unittest.main()
