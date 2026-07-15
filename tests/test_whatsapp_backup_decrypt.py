"""Tests for WhatsApp backup key storage and resolver."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.messaging.whatsapp_key_resolver import has_encrypted_backups, resolve_backup_key
from core.messaging.whatsapp_key_store import load_hex_key, save_hex_key


class WhatsAppKeyStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.device_root = Path(self._tmp.name) / "devices" / "ZA123"
        self.evidence_root = self.device_root / "evidence"
        self.evidence_root.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_save_and_load_hex_key(self) -> None:
        save_hex_key(self.device_root, "a" * 64)
        self.assertEqual(load_hex_key(self.device_root), "a" * 64)

    def test_resolve_key_from_store(self) -> None:
        save_hex_key(self.device_root, "b" * 64)
        key = resolve_backup_key(self.evidence_root)
        self.assertEqual(key, "b" * 64)

    def test_detect_encrypted_backups(self) -> None:
        crypt = self.evidence_root / "whatsapp_databases" / "msgstore.db.crypt15"
        crypt.parent.mkdir(parents=True)
        crypt.write_bytes(b"encrypted")
        self.assertTrue(has_encrypted_backups(self.evidence_root))


if __name__ == "__main__":
    unittest.main()
