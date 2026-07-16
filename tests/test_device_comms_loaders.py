"""Tests for device contacts and SMS loaders."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.device.adb_content_parser import parse_content_query_rows
from core.device.contacts_loader import load_device_contacts
from core.device.sms_loader import load_device_messages


class DeviceCommsLoaderTests(unittest.TestCase):
    def test_parse_content_query_rows(self) -> None:
        text = "Row: 0 _id=1, display_name=Alice, number=+919999999999\nRow: 1 _id=2, address=Bob, body=Hi"
        rows = parse_content_query_rows(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["display_name"], "Alice")

    def test_load_device_contacts_from_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            (evidence / "contacts").mkdir()
            (evidence / "contacts" / "contacts.json").write_text(
                json.dumps(
                    {
                        "contacts": [
                            {"_id": "1", "display_name": "Alice", "number": "+911111111111"},
                            {"_id": "2", "display_name": "Bob", "number": "+912222222222"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            contacts = load_device_contacts(evidence)
            self.assertEqual(len(contacts), 2)
            self.assertEqual(contacts[0].display_name, "Alice")

    def test_load_device_messages_from_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp)
            (evidence / "sms").mkdir()
            (evidence / "sms" / "messages.json").write_text(
                json.dumps(
                    {
                        "messages": [
                            {
                                "_id": "10",
                                "address": "+919999999999",
                                "body": "Hello world",
                                "date": "1700000000000",
                                "type": "1",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            messages = load_device_messages(evidence)
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0].address, "+919999999999")
            self.assertEqual(messages[0].message_type, "Inbox")


if __name__ == "__main__":
    unittest.main()
