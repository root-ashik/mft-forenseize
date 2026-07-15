"""Tests for WhatsApp wa.db contact name loading."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.messaging.wa_contact_loader import load_wa_contact_names


class WaContactLoaderTests(unittest.TestCase):
    def test_load_wa_contact_names_from_plain_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / "wa.db"
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE wa_contacts (jid TEXT, display_name TEXT)")
            conn.execute(
                "INSERT INTO wa_contacts VALUES ('919061571016@s.whatsapp.net', 'Saved WhatsApp Name')"
            )
            conn.commit()
            conn.close()

            names = load_wa_contact_names(root)
            self.assertEqual(names.get("919061571016"), "Saved WhatsApp Name")
            self.assertEqual(names.get("9061571016"), "Saved WhatsApp Name")


if __name__ == "__main__":
    unittest.main()
